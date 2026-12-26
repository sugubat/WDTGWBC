"""Importă aplicările din exportul oficial LinkedIn (Settings → Get a copy of your data).

De ce e mai bun decât butonul din browser: datele vin de la LinkedIn, nu citite de pe
ecran. Ai data exactă a aplicării (nu „Applied 3w ago"), firma și titlul separate corect,
linkul anunțului și chiar numele CV-ului trimis. Și le ai pe toate, nu doar ce mai arată
interfața.

Fișierul: Jobs/Job Applications.csv (și _1, _2, … — LinkedIn taie la 200 de rânduri).
Coloane: Application Date, Contact Email, Contact Phone Number, Company Name,
         Job Title, Job Url, Resume Name, Question And Answers

Rulare:  python li_export.py <cale-zip-sau-folder>          (simulare)
         python li_export.py <cale> --apply                 (scrie în evidență)
"""
import csv
import io
import json
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import config

PORT = 8770
# „2/21/24, 3:30 AM” — lună/zi/an, format US
DATA = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2,4}),?\s*(\d{1,2}):(\d{2})\s*([AP]M)?", re.I)


def citeste(sursa):
    """Rândurile din toate fișierele Job Applications*.csv, din ZIP sau din folder."""
    p = Path(sursa)
    out = []
    if p.is_file() and p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            for n in z.namelist():
                if re.search(r"Job Applications(_\d+)?\.csv$", n):
                    txt = z.read(n).decode("utf-8-sig", "replace")
                    out += list(csv.DictReader(io.StringIO(txt)))
    else:
        for f in sorted(p.rglob("Job Applications*.csv")):
            out += list(csv.DictReader(io.open(f, encoding="utf-8-sig")))
    return out


def data_iso(s):
    m = DATA.search(s or "")
    if not m:
        return None
    luna, zi, an, ora, minut, ampm = m.groups()
    an = int(an)
    an += 2000 if an < 100 else 0
    ora = int(ora)
    if ampm:
        ampm = ampm.upper()
        if ampm == "PM" and ora != 12:
            ora += 12
        if ampm == "AM" and ora == 12:
            ora = 0
    try:
        return datetime(an, int(luna), int(zi), ora, int(minut)).strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def canonic(url):
    """http://www.linkedin.com/jobs/view/38347271 → forma folosită în restul aplicației."""
    m = re.search(r"/jobs/view/(?:[^/?]*-)?(\d+)", url or "")
    return f"https://www.linkedin.com/jobs/view/{m.group(1)}" if m else (url or "").strip()


def pregateste(rows):
    """Curăță și deduplică. Întoarce lista gata de scris, cea mai veche prima."""
    vazut, out = set(), []
    for r in rows:
        url = canonic(r.get("Job Url"))
        titlu = (r.get("Job Title") or "").strip()
        if not url or not titlu or url in vazut:
            continue
        vazut.add(url)
        out.append({
            "url": url,
            "title": titlu[:200],
            "company": (r.get("Company Name") or "").strip()[:120],
            "applied_at": data_iso(r.get("Application Date")),
            "cv": (r.get("Resume Name") or "").strip(),
        })
    out.sort(key=lambda x: x["applied_at"] or "")
    return out


def ruleaza(sursa, apply=False):
    rows = pregateste(citeste(sursa))
    if not rows:
        print("  Nu am găsit Job Applications*.csv în sursa dată.")
        return
    aici = Path(__file__).parent
    tr_p, db_p = aici / "tracker.json", aici / "jobs.json"
    tracker = json.loads(io.open(tr_p, encoding="utf-8").read())
    db = json.loads(io.open(db_p, encoding="utf-8").read())

    cunoscute = set(tracker["apps"])
    noi = [r for r in rows if r["url"] not in cunoscute]
    ani = {}
    for r in rows:
        an = (r["applied_at"] or "?")[:4]
        ani[an] = ani.get(an, 0) + 1
    print(f"  {len(rows)} aplicări unice în export ({len(noi)} lipsesc din evidență)")
    print("  pe an: " + " · ".join(f"{a}: {n}" for a, n in sorted(ani.items())))
    if not apply:
        print("\n  (simulare — rulează cu --apply ca să scrie)")
        return

    azi = datetime.now().strftime("%Y-%m-%d")
    adaugate = marcate = sarite = 0
    for r in rows:
        if r["url"] not in db:
            db[r["url"]] = {
                "url": r["url"], "site": "linkedin", "title": r["title"],
                "company": r["company"], "location": "", "is_remote": False,
                "date_posted": "", "description": "", "company_url": "",
                "job_url_direct": "", "emails": "", "track": config.PISTA_IMPLICITA,
                "first_seen": (r["applied_at"] or azi)[:10], "last_seen": azi,
                "manual": True,
            }
            adaugate += 1
        if r["url"] in cunoscute:
            sarite += 1          # deja marcată de tine: nu-i atingem statusul
            continue
        ts = r["applied_at"] or azi + "T12:00:00"
        tracker["apps"][r["url"]] = {
            "status": "aplicat", "applied_at": ts, "cv": None,
            "title": r["title"], "company": r["company"], "site": "linkedin",
            "channel": "LinkedIn",
            "history": [{"ts": ts, "type": "applied",
                         "text": "import din exportul LinkedIn"
                                 + (f", CV: {r['cv']}" if r["cv"] else "")}],
        }
        marcate += 1

    io.open(db_p, "w", encoding="utf-8").write(json.dumps(db, ensure_ascii=False, indent=1))
    io.open(tr_p, "w", encoding="utf-8").write(json.dumps(tracker, ensure_ascii=False, indent=1))
    print(f"  {adaugate} anunțuri adăugate · {marcate} aplicări noi · "
          f"{sarite} sărite (erau deja marcate)")
    print(f"  evidența are acum {len(tracker['apps'])} aplicări")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    ruleaza(sys.argv[1], apply="--apply" in sys.argv)
