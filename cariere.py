"""Unde e anunțul pe site-ul firmei: un clic direct, fără ocolul prin Google.

De ce (16 dec 2026): butonul „Site / cariere” deschidea o căutare Google, de acolo un
agregator, abia apoi pagina firmei. Treceai prin două
site-uri ca să afli că postul nu mai e. Dar baza știe deja, din ALTE anunțuri ale
aceleiași firme, pe ce sistem își ține firma joburile (Workday, SmartRecruiters etc.). Folosim asta.

Ordinea, de la cel mai precis la cel mai aproximativ:
  1. „anunt”:  alt anunț din ACELAȘI grup (același post, altă sursă) are link la firmă
               → chiar pagina postului.
  2. „cautare”: firma are alte anunțuri cu link la firmă → căutarea titlului pe site-ul
               ei de cariere (Workday, Oracle, SuccessFactors) sau lista ei de joburi.
  3. nimic → interfața rămâne la căutarea Google de până acum.
"""
import re
from collections import Counter
from urllib.parse import quote, urlparse

import postkey
import signals

# Gazde care NU sunt ale firmei: burse, agregatoare, motoare de căutare
_STRAINE = re.compile(r"(^|\.)(olx\.ro|ejobs\.ro|bestjobs\.eu|indeed\.com|linkedin\.com|"
                      r"peviitor\.ro|google\.[a-z.]+|hipo\.ro|jooble\.org)$")
# Sisteme unde lista de joburi a firmei e /<org>, scurtă: o deschidem pe ea
_LISTA_PE_ORG = {"jobs.lever.co", "jobs.ashbyhq.com", "apply.workable.com",
                 "boards.greenhouse.io", "job-boards.greenhouse.io", "jobs.smartrecruiters.com"}


def link_firma(job):
    """Primul link al anunțului care duce la firmă (ATS sau site propriu), sau ''."""
    for u in (job.get("job_url_direct"), job.get("url")):
        u = (u or "").strip()
        if not u.startswith(("http://", "https://")):
            continue
        gazda = (urlparse(u).hostname or "").lower()
        if gazda and not _STRAINE.search(gazda) and not postkey.is_shortlink(u) \
                and not signals.repost_board(u):
            return u
    return ""


def cauta_la_firma(exemplu, titlu):
    """Căutarea titlului pe site-ul de cariere din care vine `exemplu`."""
    p = urlparse(exemplu)
    # Doar cuvintele. Workday citește „ - ” ca „fără” și se încurcă la „&”: un titlu ca
    # „Specialist - S&P - Procurement” dă 0 rezultate, iar „Specialist S P Procurement” le găsește.
    curat = " ".join(re.sub(r"[^\w]+", " ", re.sub(r"\([^)]*\)", " ", titlu or "")).split())
    gazda, q = p.hostname, quote(curat)
    m = re.match(r"/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/job/", p.path)
    if gazda.endswith(".myworkdayjobs.com") and m:                      # Workday
        return f"https://{gazda}/{m.group(1)}?q={q}"
    m = re.match(r"(/hcmUI/CandidateExperience/[^/]+/sites/[^/]+)/", p.path)
    if "oraclecloud.com" in gazda and m:                                # Oracle
        return f"https://{gazda}{m.group(1)}/requisitions?keyword={q}"
    if re.match(r"/job/.+/\d+/?$", p.path):                             # SuccessFactors
        return f"https://{gazda}/search/?q={q}"
    m = re.match(r"/([^/]+)", p.path)
    if gazda in _LISTA_PE_ORG and m:
        return f"https://{gazda}/{m.group(1)}"
    # Site propriu, structură necunoscută: Google, dar DOAR pe site-ul firmei
    return "https://www.google.com/search?q=" + quote(f'"{titlu}" site:{gazda}')


def pagini(db, rows, firma_de):
    """{url: {"url", "fel", "gazda"}} pentru rândurile fără link propriu spre firmă.

    `firma_de(job)`: numele firmei normalizat (jobfinder.group_key, partea dinainte de |).
    """
    pe_grup, pe_firma, exemplu = {}, {}, {}
    for r in rows:
        j = db.get(r["url"]) or r
        l = link_firma(j)
        if not l:
            continue
        pe_grup.setdefault(r.get("group"), l)
        gazda = urlparse(l).hostname
        pe_firma.setdefault(firma_de(j), Counter())[gazda] += 1
        exemplu.setdefault(gazda, l)
    out = {}
    for r in rows:
        j = db.get(r["url"]) or r
        if link_firma(j):
            continue                    # are deja linkul lui; interfața îl folosește
        l = pe_grup.get(r.get("group"))
        if l:
            out[r["url"]] = {"url": l, "fel": "anunt", "gazda": urlparse(l).hostname}
            continue
        gazde = pe_firma.get(firma_de(j))
        if gazde:
            gazda = gazde.most_common(1)[0][0]
            out[r["url"]] = {"url": cauta_la_firma(exemplu[gazda], j.get("title")),
                             "fel": "cautare", "gazda": gazda}
    return out
