import os
import sys
import requests
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

KEY = os.environ.get("HIGHLIGHTLY_API_KEY", "")
WEBHOOK = os.environ.get("DISCORD_WEBHOOK_URL", "")
BASE = "https://hockey.highlightly.net"
H = {"x-rapidapi-key": KEY}
TZ = "Europe/Paris"

LIGUES = [("NHL", "US"), ("AHL", "US"), ("Liiga", "FI"),
          ("SHL", "SE"), ("KHL", "RU"), ("DEL", "DE")]
MAX_MATCHS = 25
BUDGET = 95
SEUIL = 70
POIDS_H2H = 0.6
POIDS_FORME = 0.4

REQ = 0
CACHE_FORME = {}
PLAN_AFFICHE = False


def get(path, **params):
    global REQ, PLAN_AFFICHE
    REQ += 1
    r = requests.get(f"{BASE}/{path}", headers=H, params=params, timeout=30)
    rest = r.headers.get("x-ratelimit-requests-remaining")
    print(f"[API] {path} {params} -> HTTP {r.status_code}, restant={rest} (requête n°{REQ})")
    if r.status_code != 200:
        print("   détail:", r.text[:200])
        return None
    data = r.json()
    if isinstance(data, dict) and not PLAN_AFFICHE and data.get("plan"):
        print("   plan:", data["plan"])
        PLAN_AFFICHE = True
    return data


def liste(data):
    if data is None:
        return []
    if isinstance(data, dict):
        return data.get("data", [])
    return data


def score(g):
    s = g.get("state", {}).get("score", {}).get("current")
    try:
        h, a = [int(x) for x in s.split("-")]
        return h, a
    except Exception:
        return None


def termine(g):
    return g.get("state", {}).get("description", "").startswith("Finished") and score(g)


def heure(g):
    try:
        d = datetime.fromisoformat(g["date"].replace("Z", "+00:00")).astimezone(ZoneInfo(TZ))
        return d.strftime("%d/%m %H:%M")
    except Exception:
        return str(g.get("date", ""))


def matchs_ligue(nom, pays, jour):
    rep = liste(get("matches", leagueName=nom, countryCode=pays,
                    date=jour, timezone=TZ, limit=100))
    print(nom, jour, "ligues vues:", {g.get("league", {}).get("name") for g in rep})
    return [g for g in rep
            if g.get("league", {}).get("name", "").lower() == nom.lower()
            and g.get("state", {}).get("description") == "Not started"]


def forme(tid):
    if tid not in CACHE_FORME:
        jeux = [g for g in liste(get("last-five-games", teamId=tid)) if termine(g)]
        tot, pers = [], []
        for g in jeux:
            h, a = score(g)
            tot.append(h + a)
            pers.append(h if g["homeTeam"]["id"] == tid else a)
        CACHE_FORME[tid] = (tot, pers)
    return CACHE_FORME[tid]


def melange(h2h, fm):
    if h2h and fm:
        return ([(v, POIDS_H2H / len(h2h)) for v in h2h]
                + [(v, POIDS_FORME / len(fm)) for v in fm])
    base = h2h or fm
    if not base:
        return []
    return [(v, 1 / len(base)) for v in base]


def seuils_pond(paires):
    if not paires:
        return None
    res = {"plus": None, "moins": None}
    for x in range(0, 15):
        ligne = x + 0.5
        p = sum(w for v, w in paires if v > ligne)
        if p * 100 >= SEUIL:
            res["plus"] = (ligne, p)
        if (1 - p) * 100 >= SEUIL and res["moins"] is None:
            res["moins"] = (ligne, 1 - p)
    return res


def fmt(nom, r):
    if not r:
        return f"**{nom}** : n/a"
    pl = (f"Plus de {str(r['plus'][0]).replace('.', ',')} ({r['plus'][1] * 100:.0f}%)"
          if r["plus"] else "Plus de : -")
    mo = (f"Moins de {str(r['moins'][0]).replace('.', ',')} ({r['moins'][1] * 100:.0f}%)"
          if r["moins"] else "Moins de : -")
    return f"**{nom}** : {pl} | {mo}"


def analyse(g, nom):
    dom, ext = g["homeTeam"], g["awayTeam"]
    idd, ide = dom["id"], ext["id"]
    t_h2h, d_h2h, e_h2h = [], [], []
    for m in liste(get("head-2-head", teamIdOne=idd, teamIdTwo=ide)):
        if not termine(m):
            continue
        bh, ba = score(m)
        t_h2h.append(bh + ba)
        d_h2h.append(bh if m["homeTeam"]["id"] == idd else ba)
        e_h2h.append(bh if m["homeTeam"]["id"] == ide else ba)
    fd_t, fd_p = forme(idd)
    fe_t, fe_p = forme(ide)
    tot = seuils_pond(melange(t_h2h, fd_t + fe_t))
    rd = seuils_pond(melange(d_h2h, fd_p))
    re_ = seuils_pond(melange(e_h2h, fe_p))
    return (f"🏒 **{ext['name']} @ {dom['name']}** — {heure(g)} "
            f"({nom}, {len(t_h2h)} confrontations)\n"
            f"{fmt('Total', tot)}\n{fmt(dom['name'], rd)}\n{fmt(ext['name'], re_)}")


def envoyer(blocs):
    msg = ""
    for b in blocs:
        if len(msg) + len(b) + 2 > 1900:
            r = requests.post(WEBHOOK, json={"content": msg}, timeout=30)
            print("Discord:", r.status_code)
            msg = ""
        msg += b + "\n\n"
    if msg.strip():
        r = requests.post(WEBHOOK, json={"content": msg}, timeout=30)
        print("Discord:", r.status_code)


def main():
    print("HIGHLIGHTLY_API_KEY:", "présent" if KEY else "ABSENT")
    print("DISCORD_WEBHOOK_URL:", "présent" if WEBHOOK else "ABSENT")
    if not KEY or not WEBHOOK:
        print("Secret manquant (HIGHLIGHTLY_API_KEY ou DISCORD_WEBHOOK_URL)")
        sys.exit(1)

    now = datetime.now(ZoneInfo(TZ))
    jours = [now.strftime("%Y-%m-%d"), (now + timedelta(days=1)).strftime("%Y-%m-%d")]
    a_venir = []
    for jour in jours:
        for nom, pays in LIGUES:
            try:
                a_venir += [(g, nom) for g in matchs_ligue(nom, pays, jour)]
            except Exception as e:
                print("Erreur", nom, jour, e)
    a_venir.sort(key=lambda x: x[0].get("date", ""))

    blocs = [f"📊 **Indicateur buts hockey — matchs à venir ({jours[0]} / {jours[1]})**"]
    for g, nom in a_venir[:MAX_MATCHS]:
        if REQ + 3 > BUDGET:
            print("Budget de requêtes atteint, arrêt.")
            break
        try:
            blocs.append(analyse(g, nom))
        except Exception as e:
            print("Erreur match", e)

    if len(blocs) == 1:
        blocs.append("Aucun match à venir trouvé.")
    print("\n\n".join(blocs))
    print("Requêtes utilisées:", REQ)
    envoyer(blocs)


if __name__ == "__main__":
    main()
