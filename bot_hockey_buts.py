import os
import sys
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

KEY = os.environ.get("HOCKEY_API_KEY", "")
WEBHOOK = os.environ.get("DISCORD_WEBHOOK_URL", "")
BASE = "https://v1.hockey.api-sports.io"
H = {"x-apisports-key": KEY}

LIGUES = {57: "NHL", 58: "AHL", 13: "Liiga", 47: "SHL", 35: "KHL", 19: "DEL"}
FINIS = {"FT", "AOT", "AP"}
SEUIL = 70
NB_FORME = 10
POIDS_H2H = 0.6
POIDS_FORME = 0.4

TOUS = None


def get(path, **params):
    r = requests.get(f"{BASE}/{path}", headers=H, params=params, timeout=30)
    data = r.json()
    rest = r.headers.get("x-ratelimit-requests-remaining")
    print(f"[API] {path} {params} -> HTTP {r.status_code}, "
          f"résultats={data.get('results')}, erreurs={data.get('errors')}, restant={rest}")
    r.raise_for_status()
    return data.get("response", [])


def matchs_du_jour(lid, jour):
    global TOUS
    if TOUS is None:
        TOUS = get("games", date=jour)
    return [g for g in TOUS if g.get("league", {}).get("id") == lid]


def buts(g):
    sc = g.get("scores", {})
    h, a = sc.get("home"), sc.get("away")
    if h is None or a is None:
        return None
    return h, a


def heure(g):
    try:
        d = datetime.fromisoformat(g["date"]).astimezone(ZoneInfo("Europe/Paris"))
        return d.strftime("%d/%m %H:%M")
    except Exception:
        return str(g.get("date", ""))


def melange(h2h, forme):
    if h2h and forme:
        return ([(v, POIDS_H2H / len(h2h)) for v in h2h]
                + [(v, POIDS_FORME / len(forme)) for v in forme])
    base = h2h or forme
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
    if r["plus"]:
        pl = f"Plus de {str(r['plus'][0]).replace('.', ',')} ({r['plus'][1] * 100:.0f}%)"
    else:
        pl = "Plus de : -"
    if r["moins"]:
        mo = f"Moins de {str(r['moins'][0]).replace('.', ',')} ({r['moins'][1] * 100:.0f}%)"
    else:
        mo = "Moins de : -"
    return f"**{nom}** : {pl} | {mo}"


def analyse_ligue(lid, nom, jour):
    matchs = matchs_du_jour(lid, jour)
    if not matchs:
        return []
    saison = matchs[0].get("league", {}).get("season")
    brut = get("games", league=lid, season=saison)
    print(nom, "saison", saison, "matchs reçus:", len(brut),
          "statuts:", {g.get("status", {}).get("short") for g in brut})
    hist = [g for g in brut
            if g.get("status", {}).get("short") in FINIS and buts(g)]
    print(nom, "matchs terminés exploitables:", len(hist))
    hist.sort(key=lambda g: g.get("date", ""))

    blocs = []
    for g in matchs:
        dom, ext = g["teams"]["home"], g["teams"]["away"]
        idd, ide = dom["id"], ext["id"]
        t_h2h, d_h2h, e_h2h = [], [], []
        for m in hist:
            ih, ia = m["teams"]["home"]["id"], m["teams"]["away"]["id"]
            if {ih, ia} == {idd, ide}:
                bh, ba = buts(m)
                t_h2h.append(bh + ba)
                d_h2h.append(bh if ih == idd else ba)
                e_h2h.append(bh if ih == ide else ba)

        def forme(tid):
            out_t, out_p = [], []
            for m in reversed(hist):
                ih, ia = m["teams"]["home"]["id"], m["teams"]["away"]["id"]
                if tid in (ih, ia):
                    bh, ba = buts(m)
                    out_t.append(bh + ba)
                    out_p.append(bh if ih == tid else ba)
                    if len(out_t) >= NB_FORME:
                        break
            return out_t, out_p

        fd_t, fd_p = forme(idd)
        fe_t, fe_p = forme(ide)
        tot = seuils_pond(melange(t_h2h, fd_t + fe_t))
        rd = seuils_pond(melange(d_h2h, fd_p))
        re_ = seuils_pond(melange(e_h2h, fe_p))
        blocs.append(
            f"🏒 **{ext['name']} @ {dom['name']}** — {heure(g)} ({nom}, {len(t_h2h)} confrontations)\n"
            f"{fmt('Total', tot)}\n"
            f"{fmt(dom['name'], rd)}\n"
            f"{fmt(ext['name'], re_)}"
        )
    return blocs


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
    print("HOCKEY_API_KEY:", "présent" if KEY else "ABSENT")
    print("DISCORD_WEBHOOK_URL:", "présent" if WEBHOOK else "ABSENT")
    if not KEY or not WEBHOOK:
        print("Secret manquant (HOCKEY_API_KEY ou DISCORD_WEBHOOK_URL)")
        sys.exit(1)

    jour = datetime.now(ZoneInfo("Europe/Paris")).strftime("%Y-%m-%d")
    blocs = [f"📊 **Indicateur buts hockey — {jour}**"]
    for lid, nom in LIGUES.items():
        try:
            blocs += analyse_ligue(lid, nom, jour)
        except Exception as e:
            print("Erreur", nom, e)

    if len(blocs) == 1:
        blocs.append("Aucun match trouvé aujourd'hui.")
    print("\n\n".join(blocs))
    envoyer(blocs)


if __name__ == "__main__":
    main()
