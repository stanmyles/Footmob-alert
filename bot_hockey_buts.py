import os, sys, requests
from datetime import datetime, timezone

KEY = os.environ.get("HOCKEY_API_KEY", "")
WEBHOOK = os.environ.get("DISCORD_WEBHOOK_URL", "")
BASE = "https://v1.hockey.api-sports.io"
H = {"x-apisports-key": KEY}
LIGUES = {57: "NHL", 58: "AHL", 13: "Liiga", 47: "SHL", 35: "KHL", 19: "DEL"}
FINIS = {"FT", "AOT", "AP"}
SEUIL = 70
NB_FORME = 10

def get(path, **params):
    r = requests.get(f"{BASE}/{path}", headers=H, params=params, timeout=30)
    r.raise_for_status()
    data = r.json()
    if data.get("errors"):
        print("Erreur API:", data["errors"])
    return data.get("response", [])

def saison_courante(lid):
    for l in get("leagues", id=lid):
        for s in l.get("seasons", []):
            if s.get("current"):
                return s["season"]
    return None

def buts(g):
    sc = g.get("scores", {})
    h, a = sc.get("home"), sc.get("away")
    if h is None or a is None:
        return None
    return h, a

def seuils(vals):
    n = len(vals)
    if n == 0:
        return None
    res = {"plus": None, "moins": None}
    for x in range(0, 15):
        ligne = x + 0.5
        p = sum(1 for v in vals if v > ligne) / n
        if p * 100 >= SEUIL:
            res["plus"] = (ligne, p)
        if (1 - p) * 100 >= SEUIL and res["moins"] is None:
            res["moins"] = (ligne, 1 - p)
    return res

def fmt(nom, r):
    if not r:
        return f"**{nom}** : n/a"
    pl = f"Plus de {str(r['plus'][0]).replace('.', ',')} ({r['plus'][1]*100:.0f}%)" if r["plus"] else "Plus de : -"
    mo = f"Moins de {str(r['moins'][0]).replace('.', ',')} ({r['moins'][1]*100:.0f}%)" if r["moins"] else "Moins de : -"
    return f"**{nom}** : {pl} | {mo}"

def melange(h2h, forme):
    if h2h and forme:
        return [(v, 0.6 / len(h2h)) for v in h2h] + [(v, 0.4 / len(forme)) for v in forme]
    return [(v, 1 / len(x)) for x in (h2h or forme) for v in x]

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

def analyse_ligue(lid, nom, aujourdhui):
    matchs = get("games", league=lid, season=saison_courante(lid), date=aujourdhui) if False else None
    jour = get("games", league=lid, date=aujourdhui)
    if not jour:
        return []
    saison = jour[0].get("league", {}).get("season") or saison_courante(lid)
    hist = [g for g in get("games", league=lid, season=saison)
            if g.get("status", {}).get("short") in FINIS and buts(g)]
    hist.sort(key=lambda g: g.get("date", ""))
    blocs = []
    for g in jour:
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
        txt = (f"🏒 **{ext['name']} @ {dom['name']}** ({nom}, {len(t_h2h)} confrontations)\n"
               f"{fmt('Total', tot)}\n{fmt(dom['name'], rd)}\n{fmt(ext['name'], re_)}")
        blocs.append(txt)
    return blocs

def envoyer(texte):
    for i in range(0, len(texte), 1900):
        r = requests.post(WEBHOOK, json={"content": texte[i:i+1900]}, timeout=30)
        print("Discord:", r.status_code)

def main():
    if not KEY or not WEBHOOK:
        print("Secret manquant (HOCKEY_API_KEY ou DISCORD_WEBHOOK_URL)")
        sys.exit(1)
    st = requests.get(f"{BASE}/status", headers=H, timeout=30).json()
    print("Test cle:", st.get("errors") or "OK")
    aujourdhui = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    blocs = [f"📊 **Indicateur buts hockey — {aujourdhui}**"]
    for lid, nom in LIGUES.items():
        try:
            blocs += analyse_ligue(lid, nom, aujourdhui)
        except Exception as e:
            print("Erreur", nom, e)
    if len(blocs) == 1:
        blocs.append("Aucun match trouvé aujourd'hui.")
    texte = "\n\n".join(blocs)
    print(texte)
    envoyer(texte)

if __name__ == "__main__":
    main()
