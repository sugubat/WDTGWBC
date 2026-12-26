"""Copia de siguranță zilnică: evidența ta, într-un zip cu data în nume.

De ce: tracker.json e singurul fișier care nu se poate reface. Anunțurile se pot aduna din
nou, istoricul aplicărilor nu. Runda zilnică cheamă copia_zilnica() înainte de orice altceva.

Unde: folderul „Job Radar copii” din folderul tău de utilizator, în afara proiectului. Îl
muți cu COPII_DIR în config.py. Se păstrează ultimele 30 de zile.

Rulare manuală:  python copie.py
"""
import json
import zipfile
from datetime import datetime
from pathlib import Path

import config

ROOT = Path(__file__).resolve().parent
FISIERE = ["tracker.json", "mail_decizii.json", "numere.json", "config.py", "profile_data.py"]
PASTREAZA = 30


def copia_zilnica(sursa=ROOT, dest=None):
    """Scrie copia de azi (o înlocuiește pe cea făcută mai devreme azi). Întoarce un mesaj."""
    sursa = Path(sursa)
    dest = Path(dest or getattr(config, "COPII_DIR", "") or Path.home() / "Job Radar copii")
    # Citim întâi și verificăm: o evidență stricată nu are voie să ia locul copiei bune.
    date = {n: (sursa / n).read_bytes() for n in FISIERE if (sursa / n).exists()}
    apps = json.loads(date["tracker.json"].decode("utf-8"))["apps"]
    if not apps:
        raise ValueError("evidența e goală, nu o copiez peste una bună")
    dest.mkdir(parents=True, exist_ok=True)
    tinta = dest / f"job-radar-{datetime.now():%Y-%m-%d}.zip"
    tmp = tinta.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for nume, continut in date.items():
            z.writestr(nume, continut)
    tmp.replace(tinta)          # abia când e scris complet ia numele final
    for vechi in sorted(dest.glob("job-radar-????-??-??.zip"))[:-PASTREAZA]:
        vechi.unlink()
    return f"copie de siguranță: {len(apps)} aplicări, în {tinta}"


if __name__ == "__main__":
    print(copia_zilnica())
