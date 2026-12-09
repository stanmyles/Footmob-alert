import os
import datetime as dt
from zoneinfo import ZoneInfo
import requests

API = "https://api-web.nhle.com/v1"
WEBHOOK = os.environ.get("DISCORD_WEBHOOK_URL")

N_H2H = 10
N_FORME = 10
MIN_H2H = 5
SEUIL = 0.70
POIDS_H2H = 0.6
LIGNES_TOTAL = [x + 0.5 for x in range(0, 10)]
LIGNES_EQUIPE = [x + 0.5 for x in range(0, 7)]
DETAIL = os.environ.get("DETAIL", "0") == "1"


def get(url):
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    return r.json()


def matchs_equipe(team, d):
    debut = d.year if d.month >= 8 else d.year - 1
    out = []
    for s in (debut, debut - 1, debut - 2):
        try:
            data = get(f"{API}/club-schedule-season/{team}/{s}{s + 1}")
        except requests.RequestException:
            continue
        for g in data.get("games", []):
            if g.get("gameType") != 2 or g.get("gameState") not in ("OFF", "FINAL"):
                continue
            h, a = g["homeTeam"], g["awayTeam"]
            out.append({"date": g["gameDate"], "home": h["abbrev"], "away": a["abbrev"],
                        "hs": h.get("score", 0), "as": a.get("score", 0)})
    out.sort(key=lambda m: m["date"], reverse=True)
    return out


def buts(m, team):
    return m["hs"] if m["home"] == team else m["as"]


def p_over(valeurs, ligne):
    return sum(v > ligne for v in valeurs) / len(valeurs) if valeurs else 0.0


def proba(h2h_vals, forme_vals, ligne):
    po = POIDS_H2H * p_over(h2h_vals, ligne) + (1 - POIDS_H2H) * p_over(forme_vals, ligne)
    return po, 1 - po


def meilleures_lignes(h2h_vals, forme_vals, lignes):
    over = under = None
    table = []
    for l in lignes:
        po, pu = proba(h2h_vals, forme_vals, l)
        table.append((l, po, pu))
        if po >= SEUIL:
            over = (l, po)
        if pu >= SEUIL and under is None:
            under = (l, pu)
    return over, under, table


def fmt(res, sens):
    if res:
        return f"{sens} {str(res[0]).replace('.', ',')} ({res[1]:.0%})"
    return f"{sens} aucune ligne ≥{SEUIL:.0%}"


def bloc(titre, h2h_vals, forme_vals, lignes):
    over, under, table = meilleures_lignes(h2h_vals, forme_vals, lignes)
    txt = f"**{titre}** : {fmt(over, 'Plus de')} | {fmt(under, 'Moins de')}"
    if DETAIL:
        txt += "\n```" + "\n".join(
            f"{str(l).replace('.', ','):>4}  +{po:4.0%}  -{pu:4.0%}" for l, po, pu in table) + "```"
    return txt


def analyser(home, away, d):
    mh, ma = matchs_equipe(home, d), matchs_equipe(away, d)
    h2h = [m for m in mh if {m["home"], m["away"]} == {home, away}][:N_H2H]
    if len(h2h) < MIN_H2H:
        return None

    tot_h2h = [m["hs"] + m["as"] for m in h2h]
    tot_forme = [m["hs"] + m["as"] for m in mh[:N_FORME]] + \
                [m["hs"] + m["as"] for m in ma[:N_FORME]]
    h_h2h = [buts(m, home) for m in h2h]
    a_h2h = [buts(m, away) for m in h2h]
    h_forme = [buts(m, home) for m in mh[:N_FORME]]
    a_forme = [buts(m, away) for m in ma[:N_FORME]]

    return "\n".join([
        f"🏒 **{away} @ {home}** ({len(h2h)} confrontations)",
        bloc("Total", tot_h2h, tot_forme, LIGNES_TOTAL),
        bloc(home, h_h2h, h_forme, LIGNES_EQUIPE),
        bloc(away, a_h2h, a_forme, LIGNES_EQUIPE),
    ])


def main():
    now = dt.datetime.now(ZoneInfo("America/New_York"))
    date = now.strftime("%Y-%m-%d")
    data = get(f"{API}/schedule/{date}")
    jeux = []
    for jour in data.get("gameWeek", []):
        if jour["date"] == date:
            jeux = jour["games"]

    blocs = []
    for g in jeux:
        if g.get("gameState") not in ("FUT", "PRE"):
            continue
        b = analyser(g["homeTeam"]["abbrev"], g["awayTeam"]["abbrev"], now)
        if b:
            blocs.append(b)

    if not blocs:
        print("Aucun match analysable aujourd'hui.")
        return

    texte = f"📊 **Indicateur buts NHL – {date}**\n\n" + "\n\n".join(blocs)
    morceaux, cur = [], ""
    for b in texte.split("\n\n"):
        if len(cur) + len(b) > 1800:
            morceaux.append(cur)
            cur = ""
        cur += b + "\n\n"
    morceaux.append(cur)

    for m in morceaux:
        if WEBHOOK:
            requests.post(WEBHOOK, json={"content": m}, timeout=20).raise_for_status()
        else:
            print(m)


if __name__ == "__main__":
    main()
