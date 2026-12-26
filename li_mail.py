"""Anunțuri LinkedIn luate din mailurile de alertă, nu de pe site.

De ce există: LinkedIn te lasă să-i citești paginile cu ~7 secunde între cereri, și chiar
și așa, pe 2 decembrie 2026 a refuzat de la PRIMA cerere a rundei de dimineață — toate
cele trei măturări s-au oprit incomplete, 23 de minute pierdute în pauze, 48 de anunțuri
strânse în loc de câteva sute.

Dar LinkedIn îți trimite singur anunțurile pe mail. Opt alerte în trei zile, cu titlu,
firmă, oraș și linkul anunțului, într-o structură fixă. Canalul ăsta **nu are limită de
cereri**, pentru că nu facem nicio cerere: ei trimit, noi citim ce a ajuns deja la tine.

Și aduce lucruri pe care colectarea le ratează: din patru anunțuri verificate în prima
alertă citită, două nu existau în bază, printre care un „Administrative Assistant, Remote,
Romania" potrivit cu CV-ul.

CE NU FACE: nu deschide linkurile, nu cere nimic de la LinkedIn, nu se autentifică nicăieri.
Primește textul mailurilor și întoarce anunțuri. Descrierea nu vine în mail, deci anunțurile
intră „provizorii" și se îmbogățesc mai târziu ca oricare altele.

Folosire:
    python li_mail.py mailuri.json            # probă, nu scrie
    python li_mail.py mailuri.json --scrie
unde mailuri.json e o listă de {"body": "<textul mailului>"}.
"""
import io
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent

# Linia care ancorează un anunț. Tot ce-l descrie stă DEASUPRA ei, în ordinea
# titlu / firmă / oraș — așa construiește LinkedIn mailul, în toate variantele văzute
# („jobalerts-noreply" pentru o alertă salvată, „jobs-noreply" pentru recomandări).
_VIEW = re.compile(r"^View job:\s*(https://www\.linkedin\.com/comm/jobs/view/(\d+))", re.M)

# Rânduri care apar între descriere și link și nu sunt nici titlu, nici firmă, nici oraș.
# LinkedIn are cel puțin două formate de alertă, și al doilea m-a prins pe picior greșit:
#   „jobs-noreply"      titlu / firmă / oraș / „Apply with resume" / View job
#   „jobalerts-noreply" titlu / firmă / oraș / (rând gol) / „This company is actively
#                       hiring" / View job
# Fără rândul ăla în listă, mergând înapoi de la link ieșea titlu=„Vertiv",
# firmă=„orașul tău", oraș=„This company is actively hiring". Lista de mai jos e singurul
# lucru care ține parserul corect, deci când LinkedIn schimbă formatul, aici se repară.
_ZGOMOT = re.compile(
    r"^\s*(-{5,}"
    r"|Apply with resume( & profile)?|Easy Apply|Be an early applicant"
    r"|Actively recruiting|This company is actively hiring|Promoted|Viewed|Reposted"
    r"|Your job alert for .*|Your profile matches.*|See all jobs on LinkedIn.*"
    r"|Expand your search|Recommendations based on your activity\.?"
    r"|\d+ (connections?|alumni).*|Is this email helpful\?)\s*$",
    re.I)


def _curat(linie):
    return re.sub(r"\s+", " ", linie).strip()


def parse(text):
    """[{url, title, company, location}] din textul unui mail de alertă LinkedIn.

    Merge înapoi de la linia „View job:" și ia primele trei rânduri cu conținut dinaintea
    ei. De ce înapoi și nu înainte: un mail conține mai multe secțiuni („Remote jobs",
    „Business Operations jobs"), fiecare cu titlul ei, iar mersul înainte ar lipi titlul
    secțiunii de primul anunț. Ancora e linkul, singurul element care apare exact o dată
    per anunț.
    """
    linii = text.split("\n")
    # Indexul fiecărei linii „View job:" în lista de linii.
    out, vazut = [], set()
    for i, linie in enumerate(linii):
        m = _VIEW.match(linie.strip())
        if not m:
            continue
        ident = m.group(2)
        if ident in vazut:
            continue
        camp = []
        j = i - 1
        while j >= 0 and len(camp) < 3:
            L = _curat(linii[j])
            j -= 1
            if not L or _ZGOMOT.match(L):
                continue
            # Un link înseamnă că am ieșit din anunț și am dat de secțiunea de deasupra.
            if L.startswith("http") or L.startswith("View all jobs"):
                break
            camp.append(L)
        if len(camp) < 2:
            continue           # fără titlu + firmă nu avem ce înregistra
        camp.reverse()         # erau în ordine inversă: oraș, firmă, titlu
        titlu = camp[0] if len(camp) == 2 else camp[0]
        firma = camp[1]
        locatie = camp[2] if len(camp) > 2 else ""
        vazut.add(ident)
        out.append({
            # Forma canonică, aceeași pe care o folosește restul bazei — altfel același
            # anunț ar intra a doua oară, cu tot tracking-ul din linkul de mail după el.
            "url": "https://www.linkedin.com/jobs/view/%s" % ident,
            "title": titlu[:200], "company": firma[:120], "location": locatie[:160],
        })
    return out


def ca_anunturi(gasite, azi=None):
    """Transformă rezultatele parse() în rânduri de bază, gata de pus în jobs.json."""
    import sweep
    azi = azi or datetime.now().strftime("%Y-%m-%d")
    out = {}
    for g in gasite:
        loc = g["location"]
        remote = "remote" in (loc + " " + g["title"]).lower()
        out[g["url"]] = {
            "url": g["url"], "site": "linkedin", "title": g["title"],
            "company": g["company"], "location": loc,
            "is_remote": remote, "workmode": "remote" if remote else "",
            # Mailul nu spune când a fost publicat anunțul. Nu inventăm o dată: fără ea,
            # filtrele de vechime îl tratează ca „nu știu", ceea ce e adevărat.
            "date_posted": "", "description": "", "company_url": "", "job_url_direct": "",
            "emails": "", "track": "Alertă LinkedIn", "via": "",
            "level": sweep.level_of(loc, remote),
            "first_seen": azi, "last_seen": azi,
        }
    return out


def main():
    if len(sys.argv) < 2:
        print(__doc__.strip().split("Folosire:")[-1])
        return 1
    mails = json.loads(io.open(sys.argv[1], encoding="utf-8").read())
    gasite = []
    for m in mails:
        gasite.extend(parse(m.get("body") or ""))
    # Același anunț apare în mai multe alerte; păstrăm o singură copie.
    unice = {g["url"]: g for g in gasite}
    import jobfinder
    db = jobfinder.load_db()
    noi = {u: g for u, g in unice.items() if u not in db}
    print("%d mailuri · %d anunțuri găsite · %d unice · %d NU sunt în bază"
          % (len(mails), len(gasite), len(unice), len(noi)))
    for g in noi.values():
        print("   %-52s @ %-24s %s" % (g["title"][:52], g["company"][:24], g["location"][:24]))
    if "--scrie" in sys.argv:
        randuri = ca_anunturi(noi.values())
        db.update(randuri)
        jobfinder.save_db(db)
        print("\nSCRIS: %d anunțuri adăugate în jobs.json" % len(randuri))
    else:
        print("\n(probă — nimic scris; rulează cu --scrie)")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
