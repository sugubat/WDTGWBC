"""Scoate eticheta „remote" de pe anunțurile on-site intrate prin căutările EMEA/globale.

DE CE EXISTĂ: căutările de nivel 4 și 5 cereau LinkedIn/Indeed `is_remote=True` și apoi
scriau `"is_remote": True` pe tot ce venea — nivelul lua valoarea din întrebare, nu din
răspuns. Cauza e reparată în `jobfinder.py`, dar 1.153 de anunțuri strânse înainte
rămăseseră cu eticheta pusă greșit, și nu e un amănunt de contabilitate: pe 3 decembrie
2026 cel mai bine punctat anunț al zilei era un „Office Manager" **on-site în North
Charleston, SC** (75,8), iar singurul job din orașul tău venea al cincilea (57,2).

CUM DECIDE: un anunț e declasat doar dacă există dovadă că nu e remote — adică are
descriere, și nici în titlu, nici în locație, nici în descriere nu apare vreun semn de
muncă la distanță (`atsjobs._REMOTE`, același tipar folosit la boardurile de firmă, în
care „hybrid" NU intră). Anunțurile fără descriere sunt LĂSATE în pace: acolo n-avem
dovadă în nicio direcție, iar costurile greșelilor nu sunt egale — un job bun pierdut
costă mai mult decât un anunț prost citit. Rămân pe nivelul lor până le vine descrierea.

Testul e intenționat îngăduitor: un singur „remote" oriunde în 4.000 de caractere ține
anunțul unde e. Declasăm doar cazurile curate.

Folosire:
    python repara_remote.py              # probă, nu scrie nimic
    python repara_remote.py --scrie
"""
import io
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

import atsjobs
import jobfinder
import sweep

NIVELE_DIN_INTREBARE = (4, 5)      # singurele puse din căutare, nu din locație


def are_semn_de_remote(job):
    """Orice urmă de muncă la distanță în textul propriu al anunțului."""
    text = " ".join(str(job.get(k) or "") for k in
                    ("title", "location", "workmode", "description"))
    return bool(atsjobs._REMOTE.search(text))


def analizeaza(db):
    """(de_reparat, fara_dovada) — ce se declasează și ce rămâne din lipsă de probe."""
    de_reparat, fara_dovada = [], []
    for url, job in db.items():
        if url == "__meta__":
            continue
        if job.get("level") not in NIVELE_DIN_INTREBARE or not job.get("is_remote"):
            continue
        if not (job.get("description") or "").strip():
            fara_dovada.append(job)
            continue
        if are_semn_de_remote(job):
            continue
        nou = sweep.level_of(job.get("location"), False)
        if nou != job.get("level"):
            de_reparat.append((job, nou))
    return de_reparat, fara_dovada


def aplica(de_reparat):
    """Scrie declasările în obiectele primite. Nu salvează: cine o cheamă decide asta.

    Există ca funcție pentru că o cheamă și runda zilnică. Scrisă de două ori, s-ar fi
    desincronizat la prima schimbare — tiparul care a produs chiar bug-ul reparat aici.
    """
    for job, nou in de_reparat:
        job["is_remote"] = False
        job["level"] = nou
        if str(job.get("track") or "").startswith("Nivel "):
            job["track"] = "Nivel %s" % nou
    return len(de_reparat)


def main():
    db = jobfinder.load_db()
    de_reparat, fara_dovada = analizeaza(db)

    print("%d anunțuri de declasat · %d lăsate (fără descriere, deci fără dovadă)"
          % (len(de_reparat), len(fara_dovada)))
    if de_reparat:
        mutari = Counter("%s → %s" % (j.get("level"), n) for j, n in de_reparat)
        for m, c in sorted(mutari.items()):
            print("   nivel %-8s %d anunțuri" % (m, c))
        print("\nexemple:")
        for j, n in de_reparat[:8]:
            print("   %-40s %-18s %-26s %s→%s"
                  % ((j.get("title") or "")[:40], (j.get("company") or "")[:18],
                     (j.get("location") or "")[:26], j.get("level"), n))

    if "--scrie" not in sys.argv:
        print("\n(probă — nimic scris; rulează cu --scrie)")
        return 0

    n = aplica(de_reparat)
    jobfinder.save_db(db)
    print("\nSCRIS: %d anunțuri declasate în jobs.json" % n)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
