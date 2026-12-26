"""Identitatea unui anunț, citită din link.

De ce: până acum două anunțuri erau „același job” dacă aveau firma și titlul la fel după
normalizare. Asta ratează exact cazurile care te costă — „Raiffeisen Bank” pe LinkedIn și
aceeași postare oglindită pe Undelucram.ro, unde numele firmei diferă cu un cuvânt — și,
mai rar, lipește două posturi diferite cu același titlu la aceeași firmă.

Linkul știe mai bine. Aproape fiecare anunț serios trăiește într-un sistem de recrutare
(Greenhouse, Lever, Workday, SmartRecruiters…), iar acolo are un id al angajatorului.
Același id apare oriunde e republicat anunțul. Două linkuri cu același id sunt același
post, indiferent cum e scris numele firmei.

REGULA CARE CONTEAZĂ: întoarcem o cheie DOAR pentru sistemele angajatorului, niciodată
pentru id-ul unui site de anunțuri. `linkedin.com/jobs/view/4476294291` și pagina eJobs a
aceluiași post au fiecare id-ul lor, iar dacă le-am folosi drept cheie am face exact
invers decât vrem: am garanta că cele două copii NU se mai întâlnesc niciodată. Pentru
ele rămâne potrivirea pe firmă + titlu, care și-a făcut treaba.

`posting_key(job)` se uită și la `url`, și la `job_url_direct`: pe LinkedIn linkul listei
e al LinkedIn-ului, dar linkul „Apply” duce în ATS-ul firmei — acolo e identitatea.
"""
import re
from urllib.parse import urlparse, parse_qs, unquote

# (nume sistem, tipar pe gazdă, tipar pe cale) -> cheia e grupul 'id', plus 'org' dacă există.
# Tiparele sunt deliberat strânse: o cheie greșită lipește două posturi diferite, ceea ce e
# mai rău decât nicio cheie. La îndoială, nu întoarcem nimic.
_SISTEME = [
    # Greenhouse: boards.greenhouse.io/firma/jobs/4512345, job-boards.greenhouse.io/...
    ("greenhouse", r"(^|\.)(job-)?boards(\.eu)?\.greenhouse\.io$",
     r"^/(?P<org>[^/]+)/jobs/(?P<id>\d+)"),
    # Lever: jobs.lever.co/firma/<uuid>
    ("lever", r"^jobs\.(eu\.)?lever\.co$",
     r"^/(?P<org>[^/]+)/(?P<id>[0-9a-f]{8}-[0-9a-f-]{20,})"),
    # Ashby: jobs.ashbyhq.com/firma/<uuid>
    ("ashby", r"^jobs\.ashbyhq\.com$",
     r"^/(?P<org>[^/]+)/(?P<id>[0-9a-f]{8}-[0-9a-f-]{20,})"),
    # SmartRecruiters: jobs.smartrecruiters.com/Firma/743999123456789-titlu
    ("smartrecruiters", r"^(jobs|careers)\.smartrecruiters\.com$",
     r"^/(?P<org>[^/]+)/(?P<id>\d{9,})"),
    # Workable: apply.workable.com/firma/j/A1B2C3D4E5/
    ("workable", r"^apply\.workable\.com$",
     r"^/(?P<org>[^/]+)/j/(?P<id>[0-9A-F]{8,})"),
    # Recruitee: firma.recruitee.com/o/titlu-postului
    ("recruitee", r"^(?P<org>[^.]+)\.recruitee\.com$", r"^/o/(?P<id>[^/?#]+)"),
    # Teamtailor: firma.teamtailor.com/jobs/123456-titlu
    ("teamtailor", r"^(?P<org>[^.]+)\.teamtailor\.com$", r"^/jobs/(?P<id>\d+)"),
    # Personio: firma.jobs.personio.de/job/123456
    ("personio", r"^(?P<org>[^.]+)\.jobs\.personio\.(de|com)$", r"^/job/(?P<id>\d+)"),
    # BambooHR: firma.bamboohr.com/careers/123
    ("bamboohr", r"^(?P<org>[^.]+)\.bamboohr\.com$", r"^/careers/(?P<id>\d+)"),
    # Breezy: firma.breezy.hr/p/<hex>-titlu
    ("breezy", r"^(?P<org>[^.]+)\.breezy\.hr$", r"^/p/(?P<id>[0-9a-f]{8,})"),
    # JazzHR: firma.applytojob.com/apply/<cod>/titlu
    ("jazzhr", r"^(?P<org>[^.]+)\.applytojob\.com$", r"^/apply/(?P<id>[0-9A-Za-z]{6,})"),
    # Jobvite: jobs.jobvite.com/firma/job/<cod>
    ("jobvite", r"^jobs\.jobvite\.com$", r"^/(?P<org>[^/]+)/job/(?P<id>[0-9A-Za-z]{6,})"),
    # iCIMS: careers-firma.icims.com/jobs/12345/titlu
    ("icims", r"^(?P<org>[^.]+)\.icims\.com$", r"^/jobs/(?P<id>\d+)"),
    # Workday: tenant.wd3.myworkdayjobs.com/.../job/Locatie/Titlu_R-12345
    # Id-ul de cerere e la finalul ultimului segment, după ultima liniuță de subliniere.
    ("workday", r"^(?P<org>[^.]+)\.wd\d+\.myworkdayjobs\.com$",
     r"/job/[^/]+/[^/]*?_(?P<id>[A-Z]{1,4}-?\d{3,}[A-Za-z0-9-]*)$"),
    # SuccessFactors: careers.firma.com/.../job/123456/
    ("successfactors", r"\.successfactors\.(com|eu)$", r"/job/(?P<id>\d{4,})"),
]
_SISTEME = [(n, re.compile(h, re.I), re.compile(p)) for n, h, p in _SISTEME]

# Scurtături care nu arată id-ul: le recunoaștem ca să nu le confundăm cu altceva,
# dar nu putem scoate o cheie din ele fără să urmărim redirectarea (nu facem rețea aici).
_SCURTATURI = re.compile(r"^(grnh\.se|t\.gohiring\.com|bit\.ly|lnkd\.in)$", re.I)


def _din_url(u):
    """(sistem, cheie) sau None. Cheia include organizația când sistemul o are în link."""
    if not u or "://" not in str(u):
        return None
    try:
        p = urlparse(str(u))
    except ValueError:
        return None
    gazda = (p.netloc or "").lower().split(":")[0]
    gazda = gazda[4:] if gazda.startswith("www.") else gazda
    cale = unquote(p.path or "")
    for nume, rxh, rxp in _SISTEME:
        mh = rxh.search(gazda)
        if not mh:
            continue
        mp = rxp.search(cale)
        if not mp:
            continue
        g = mp.groupdict()
        org = (g.get("org") or mh.groupdict().get("org") or "").lower()
        ident = g["id"]
        # Workday scrie același id cu și fără liniuță (R-12345 / R12345).
        if nume == "workday":
            ident = ident.replace("-", "")
        return nume, f"{nume}:{org}:{ident.lower()}" if org else f"{nume}:{ident.lower()}"
    # Oracle Cloud / Taleo țin id-ul cererii în parametri, nu în cale.
    q = parse_qs(p.query or "")
    for cheie in ("jobId", "job_id", "requisitionId", "rid"):
        if cheie in q and re.fullmatch(r"[0-9A-Za-z_-]{3,}", q[cheie][0] or ""):
            if "oraclecloud.com" in gazda or "taleo.net" in gazda:
                sis = "oracle" if "oracle" in gazda else "taleo"
                return sis, f"{sis}:{gazda.split('.')[0]}:{q[cheie][0].lower()}"
    return None


def posting_key(job):
    """Cheia anunțului la angajator, sau None dacă linkurile nu o arată.

    Se uită întâi la linkul direct (pe LinkedIn acolo e ATS-ul firmei), apoi la link-ul
    principal. None nu e un eșec: înseamnă doar că pentru anunțul ăsta rămâne potrivirea
    pe firmă + titlu.
    """
    for u in (job.get("job_url_direct"), job.get("url"), job.get("job_url")):
        gasit = _din_url(u)
        if gasit:
            return gasit[1]
    return None


def system_of(job):
    """Numele sistemului de recrutare al angajatorului ('greenhouse', 'workday'…) sau ''.

    Folosit de colectarea direct din ATS: dacă știm că firma e pe Greenhouse, îi putem
    citi tot boardul, cu date de publicare reale și linkuri ale angajatorului.
    """
    for u in (job.get("job_url_direct"), job.get("url"), job.get("job_url")):
        gasit = _din_url(u)
        if gasit:
            return gasit[0]
    return ""


def org_of(job):
    """(sistem, organizație) din link — tokenul cu care se cere boardul firmei."""
    for u in (job.get("job_url_direct"), job.get("url"), job.get("job_url")):
        gasit = _din_url(u)
        if gasit and gasit[1].count(":") == 2:
            sis, org, _ = gasit[1].split(":", 2)
            return sis, org
    return "", ""


def is_shortlink(u):
    """Link scurtat care ascunde ATS-ul (grnh.se, gohiring). Îl putem desface doar cu rețea."""
    try:
        gazda = urlparse(str(u or "")).netloc.lower().split(":")[0]
    except ValueError:
        return False
    return bool(_SCURTATURI.match(gazda[4:] if gazda.startswith("www.") else gazda))
