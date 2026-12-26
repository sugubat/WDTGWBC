"""Mini-rundă: doar măturarea LinkedIn pe Romania remote, gândită să ruleze din oră în oră.

DE CE: Romania remote are ~500 de anunțuri în 9 ore, iar LinkedIn dă cam 10 pagini la rând
și apoi răspunde 429, oricât de lungi ar fi pauzele (măsurat pe 10 decembrie 2026). Două
runde pe zi nu au cum s-o acopere. Într-o oră apar însă ~55 de anunțuri, adică ~6 pagini,
sub pragul la care LinkedIn blochează. Deci în loc de două cereri mari, multe cereri mici.

E UN TEST: fiecare rulare scrie un rând în mini_runda.jsonl, iar `python mini_runda.py
--raport` pune cifrele lângă cele ale rundelor mari (10:00/17:00) din ruleaza_zilnic.log.

CE NU FACE: nu caută pe titluri, nu citește eJobs/peviitor, nu verifică anunțuri.
Sare peste rulare dacă merge runda mare sau o căutare din aplicație: amândouă țin baza în
memorie și o rescriu la fiecare fază, deci ce ar salva mini-runda între timp s-ar pierde,
iar cererile la LinkedIn s-ar aduna și ar grăbi blocajul pentru amândouă.

Folosire:
    python mini_runda.py            rulează o dată
    python mini_runda.py --raport   comparația pe zile
"""
import json
import re
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
DB = ROOT / "jobs.json"
COVERAGE = ROOT / "coverage.json"
JURNAL_MARE = ROOT / "ruleaza_zilnic.log"
JURNAL = ROOT / "mini_runda.log"
ISTORIC = ROOT / "mini_runda.jsonl"
CHEIE = "tara_remote"
TACERE_MIN = 20          # la fel ca banda live din aplicație: runda mare tace cel mult atât


def spune(msg):
    linie = "%s  %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(linie, flush=True)
    with open(JURNAL, "a", encoding="utf-8") as f:
        f.write(linie + "\n")


def runda_mare_activa():
    """True dacă ruleaza_zilnic.py pare să ruleze: a pornit, n-a scris „gata” și nu tace de mult."""
    try:
        if (datetime.now().timestamp() - JURNAL_MARE.stat().st_mtime) > TACERE_MIN * 60:
            return False
        linii = JURNAL_MARE.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]
    except OSError:
        return False
    for l in reversed(linii):
        if "--- gata în" in l:
            return False
        if "--- rundă" in l and "pornesc" in l:
            return True
    return False


def cautare_in_aplicatie():
    """True dacă aplicația (joburi.py) rulează chiar acum o căutare. Aplicația oprită = nu."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:8770/api/search", timeout=3) as r:
            return bool(json.loads(r.read().decode("utf-8")).get("running"))
    except Exception:
        return False


def salveaza(got):
    """Adaugă anunțurile noi în jobs.json. Recitește fișierul chiar înainte de scriere,
    ca să nu calce peste ce a scris altcineva între timp, și scrie atomic, ca jobfinder."""
    today = datetime.now().strftime("%Y-%m-%d")
    db = json.loads(DB.read_text(encoding="utf-8")) if DB.exists() else {}
    new = 0
    for url, c in got.items():
        if url in db:
            db[url]["last_seen"] = today
            continue
        # Aceleași câmpuri ca în jobfinder.collect(), la măturare.
        db[url] = {"url": url, "site": "linkedin", "title": c["title"], "company": c["company"],
                   "location": c["location"], "is_remote": "remote" in c["location"].lower(),
                   "date_posted": c["date_posted"], "description": "", "company_url": "",
                   "job_url_direct": "", "emails": "", "track": "Măturare",
                   "first_seen": today, "last_seen": today}
        new += 1
    tmp = DB.with_suffix(".tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DB)
    return new


def ruleaza():
    if runda_mare_activa():
        spune("sar peste: rulează runda mare (ruleaza_zilnic.py)")
        return
    if cautare_in_aplicatie():
        spune("sar peste: rulează o căutare pornită din aplicație")
        return
    import sweep                     # abia aici: importul citește config și e mai lent
    ordine = []
    def log(m):
        if "ordine:" in m:
            ordine.append(m.strip())
        spune(m)
    got, cover = sweep.sweep_all(log=log, only=[CHEIE])
    info = cover.get(CHEIE, {})
    new = salveaza(got) if got else 0
    try:                             # păstrăm raportul celorlalte zone, ca jobfinder
        old = json.loads(COVERAGE.read_text(encoding="utf-8"))
    except Exception:
        old = {}
    old[CHEIE] = info
    COVERAGE.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
    rand = {"at": datetime.now().isoformat(timespec="seconds"), "window_h": info.get("window_h"),
            "reported": info.get("reported"), "collected": info.get("collected"), "new": new,
            "complete": info.get("complete"), "stop": info.get("stop"),
            "stalls": info.get("stalls"), "ordine": ordine[0] if ordine else None}
    with open(ISTORIC, "a", encoding="utf-8") as f:
        f.write(json.dumps(rand, ensure_ascii=False) + "\n")
    spune(f"mini-rundă gata: {info.get('collected')} strânse, {new} noi în aplicație")


def raport():
    zile = defaultdict(lambda: {"runde": 0, "complete": 0, "strânse": 0, "noi": 0, "429": 0})
    try:
        for l in ISTORIC.read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            z = zile[r["at"][:10]]
            z["runde"] += 1
            z["complete"] += bool(r.get("complete"))
            z["strânse"] += r.get("collected") or 0
            z["noi"] += r.get("new") or 0
            z["429"] += r.get("stop") == "429"
    except OSError:
        print("Nicio mini-rundă încă.")
    mari = defaultdict(list)         # zi -> [anunțuri strânse de Romania remote în runda mare]
    try:
        zona = False
        for l in JURNAL_MARE.read_text(encoding="utf-8", errors="replace").splitlines():
            if "Măturare LinkedIn" in l:
                zona = "Romania remote" in l
            m = re.match(r"(\d{4}-\d\d-\d\d) .*?(\d+) anunțuri ·", l)
            if zona and m:
                mari[m.group(1)].append(int(m.group(2)))
                zona = False
    except OSError:
        pass
    print("zi          | mini: runde complete strânse noi 429 | runde mari: strânse")
    for zi in sorted(set(zile) | set(mari)):
        z = zile.get(zi, {"runde": 0, "complete": 0, "strânse": 0, "noi": 0, "429": 0})
        print(f"{zi}  |       {z['runde']:>3} {z['complete']:>8} {z['strânse']:>7} {z['noi']:>4} "
              f"{z['429']:>3} | {' + '.join(map(str, mari.get(zi, []))) or '-'}")


if __name__ == "__main__":
    if "--raport" in sys.argv:
        sys.stdout.reconfigure(encoding="utf-8")
        raport()
    else:
        ruleaza()
