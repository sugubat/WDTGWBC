"""Mai e activ anunțul? Verifică pagina lui, pe fiecare site, fără login.

LinkedIn: pagina publică are blocul CSS .closed-job când anunțul s-a închis
          (textul se schimbă și se traduce, clasa nu).
eJobs:    datele paginii au jobType "inactive" (sau data de expirare a trecut).
Altele:   doar dacă link-ul mai răspunde (404/410 = închis); altfel "necunoscut".
OLX și BestJobs nu le verificăm (blochează scripturile).
Indeed: nu răspunde; verificăm în schimb linkul direct spre site-ul firmei, dacă există.
"""
import html
import json
import re
import time
import random
from datetime import date, datetime
from urllib.parse import urlparse

import requests

import ro_boards
import signals

# Doua motive diferite, acelasi efect. Le tinem separat pentru ca doar unul e o alegere
# de-a noastra:
#
#   PROTEJATE: raspund 403 la orice script si NU incercam sa le ocolim protectia.
#   REFUZA:    ne refuza orice facem. Pe Indeed: 401 de verificari incercate, 0 raspunsuri.
#              Nu e o hotarare de-a noastra, e o constatare - daca incep sa raspunda,
#              se scoate de aici si verificarea merge mai departe.
PROTEJATE = {"olx", "bestjobs"}
REFUZA = {"indeed"}
UNCHECKABLE = PROTEJATE | REFUZA


def url_direct(job):
    """Linkul spre site-ul firmei, pentru anunțurile de pe un site care ne refuză.

    Indeed nu răspunde, dar aproape fiecare anunț de acolo are `job_url_direct` spre
    pagina de cariere a firmei (Workday, SmartRecruiters, site propriu). Pe Indeed nu
    trimitem nimic; verificăm doar pagina firmei. Întoarce None dacă nu e cazul.
    """
    if job.get("site") not in REFUZA:
        return None
    u = (job.get("job_url_direct") or "").strip()
    if not u.startswith(("http://", "https://")):
        return None
    gazda = (urlparse(u).hostname or "").lower()
    if not gazda or any(gazda == s or gazda.endswith("." + s) or s + "." in gazda for s in REFUZA):
        return None                 # un „link direct” care tot pe Indeed duce nu ajută
    return u


def verificabil(job):
    """Putem afla ceva despre anunțul ăsta? O singură regulă, folosită peste tot."""
    return job.get("site") not in UNCHECKABLE or url_direct(job) is not None

# Cat de vechi e prea vechi, pe fiecare site. Acelasi numar de zile nu inseamna acelasi
# lucru peste tot: din anunturile pe care le-am verificat chiar noi, 64% dintre cele de
# pe LinkedIn erau deja inchise, fata de 30% de pe eJobs. Pe LinkedIn fereastra se
# injumatateste.
# Doar LinkedIn are abatere, pentru ca doar la el avem masuratoare. Pe Indeed n-am reusit
# sa verificam niciun anunt (403 la toate cererile), iar peviitor republica anunturi de pe
# alte burse, cu date de care nu ne putem lega. Acolo nu inventam un coeficient: o
# fereastra ghicita ar ascunde anunturi bune si ar parea tot atat de precisa.
#
# Interfata NU are regula asta scrisa in ea: o primeste prin /api/meta, ca sa nu existe
# doua adevaruri care pot ajunge sa nu mai fie la fel.
FEREASTRA_SITE = {"linkedin": 0.5}


def fereastra(site, limita):
    """Câte zile de vechime acceptăm pe site-ul ăsta, la o limită aleasă."""
    return round(limita * FEREASTRA_SITE.get(site, 1))


def prea_vechi(job, limita, varsta=None):
    """`varsta`: zilele deja calculate, dacă le ai (rândurile din interfață le au)."""
    if limita >= 999:
        return False
    zile = varsta
    if zile is None:
        # age_days se așteaptă la câmpurile unui anunț întreg; o înregistrare ciuntită
        # n-are voie să oprească verificarea.
        try:
            zile = signals.age_days(job)
        except (KeyError, TypeError, ValueError):
            zile = None
    if zile is None:
        return False          # fără dată, nu ghicim: mai bine îl verifici
    return zile > fereastra(job.get("site", ""), limita)


def _linkedin(job):
    m = re.search(r"/jobs/view/(\d+)", job["url"])
    if not m:
        return None
    r = requests.get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{m.group(1)}",
                     headers=signals.UA, timeout=20)
    if r.status_code in (404, 410):
        return False
    if r.status_code != 200:
        return None                      # blocat temporar / eroare: nu tragem concluzii
    t = r.text
    # Pe pagina publica, un anunt inchis are blocul .closed-job. Clasa CSS e mai sigura
    # decat propozitia: LinkedIn schimba textul ("No longer accepting applications",
    # "Not currently accepting applications") si il traduce dupa limba vizitatorului.
    if "closed-job" in t or "No longer accepting" in t or "Not currently accepting" in t:
        return False
    # Al treilea semn (16 dec 2026): „Not currently accepting applications"
    # apare doar pentru cine e logat. Pagina publica nu are nici .closed-job, nici textul,
    # are descrierea intreaga - dar zona de sus cu butoane e GOALA. Masurat pe 6 anunturi
    # reale: toate cele active aveau butonul „apply-button" (si cele cu aplicare pe site-ul
    # firmei); cel inchis si cel care nu mai primea aplicari nu-l aveau.
    if "top-card-layout__cta-container" in t and "apply-button" not in t:
        return False
    # Al doilea semn, independent de text: pagina unui anunt inchis e mult mai scurta,
    # pentru ca LinkedIn nu mai trimite descrierea (~19 KB, fata de 45-70 KB la unul activ).
    if len(t) < 25000 and "description" not in t:
        return False
    return True


def _ejobs(job):
    r = requests.get(job["url"], headers=ro_boards.UA, timeout=20)
    if r.status_code in (404, 410):
        return False
    if r.status_code != 200:
        return None
    m = re.search(r'id="__NUXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
    if not m:
        return None
    arr = json.loads(m.group(1))
    res = ro_boards._nuxt_resolve(arr)
    for i, v in enumerate(arr):
        if isinstance(v, dict) and "jobType" in v and "expirationDate" in v:
            d = res(i)
            exp = (d.get("expirationDate") or "")[:10]
            expired = bool(exp) and exp < date.today().isoformat()
            return d.get("jobType") == "active" and not expired
    return None


def _generic(job):
    r = requests.get(job["url"], headers=signals.UA, timeout=20, allow_redirects=True)
    if r.status_code in (404, 410):
        return False
    if r.status_code != 200:
        return None
    if _redirect_mort(r, job["url"]):
        return False
    # Pe o bursă, pagina rămâne online la nesfârșit: 200 înseamnă „anunțul există",
    # nu „firma mai angajează". Mai bine „nu știu" decât un „activ" fals.
    return None if signals.repost_board(job["url"]) else True


# Fraze cu care paginile de cariere spun că postul s-a închis (engleză și română)
FRAZE_INCHIS = (
    "no longer accepting applications", "not accepting applications",
    "position has been filled", "this position is filled", "job is no longer available",
    "this job is no longer available", "job posting is no longer available",
    "this job has expired", "job has been closed", "posting has been closed",
    "the job you are looking for is no longer", "no longer open",
    "nu mai este disponibil", "nu mai este activ", "anunțul a expirat", "anuntul a expirat",
    "postul a fost ocupat",
)
# Pagini generice spre care te trimite un ATS când anunțul a dispărut
_LISTA = re.compile(r"/(jobs|careers|cariere|search|job-search|joblist|positions|openings)/?$"
                    r"|[?&](q|keywords?|search)=", re.I)


# Pagini „nu există” spre care te trimite un ATS când anunțul a dispărut. Workable trimite
# un anunț închis la apply.workable.com/oops cu 200, nu cu 404 (16 dec 2026:
# rămânea marcat „activ"). Unul viu ajunge la /<firma>/j/<cod>.
_MORT = re.compile(r"/(oops|404|not-?found|page-?not-?found|error)/?$", re.I)


def _redirect_mort(r, url):
    """Am fost redirecționați de pe anunț spre o pagină de eroare, spre listă sau spre prima
    pagină? Atunci anunțul nu mai există, chiar dacă serverul răspunde 200."""
    if not r.history or r.url.rstrip("/") == url.rstrip("/"):
        return False
    cale = urlparse(r.url)
    return (cale.path in ("", "/") or bool(_MORT.search(cale.path))
            or bool(_LISTA.search(cale.path + ("?" + cale.query if cale.query else ""))))


def _norm(t):
    # &amp; din pagină trebuie să se potrivească cu „&” din titlu
    return re.sub(r"\s+", " ", html.unescape(t or "").lower()).strip()


_SR = re.compile(r"https?://jobs\.smartrecruiters\.com/([^/?#]+)/(\d+)")
_WD = re.compile(r"https?://([^/]+\.myworkdayjobs\.com)/(?:[a-z]{2}-[A-Z]{2}/)?([^/?#]+)(/job/[^?#]+)")


def _ats_api(url):
    """SmartRecruiters și Workday își încarcă pagina doar cu JavaScript: scriptul vede o
    pagină goală și răspunsul ieșea mereu „nu știu" (dec 2026: ~200 de anunțuri Indeed fără
    niciun verdict). Întrebăm direct serverul lor de date public, același pe care
    atsjobs.ats_enrich îl folosește pentru descrieri.

    Prudent: 404/410 = închis, titlul postului în răspuns = activ, orice altceva = None.
    Întoarce "nu e ATS" dacă linkul nu e de pe unul din cele două sisteme.
    """
    m = _SR.match(url)
    if m:
        api = f"https://api.smartrecruiters.com/v1/companies/{m.group(1)}/postings/{m.group(2)}"
    else:
        m = _WD.match(url)
        if not m:
            return "nu e ATS"
        gazda, sit, cale = m.groups()
        api = f"https://{gazda}/wday/cxs/{gazda.split('.')[0]}/{sit}{cale}"
    r = requests.get(api, headers={**signals.UA, "Accept": "application/json"}, timeout=20)
    if r.status_code in (404, 410):
        return False
    if r.status_code != 200:
        return None
    d = r.json()
    titlu = d.get("name") or (d.get("jobPostingInfo") or {}).get("title")
    return True if titlu else None


def motiv_necunoscut(job):
    """De ce n-am aflat nimic, în cuvinte pe care le poți citi pe card."""
    d = url_direct(job)
    if d:
        return f"pagina firmei ({urlparse(d).hostname}) nu spune clar dacă postul mai e deschis"
    return "site-ul n-a dat un răspuns clar (blocat temporar sau pagină fără semne)"


def _firma(job, url):
    """Verificare prudentă pe site-ul firmei. Doar semnele clare decid; restul e None."""
    rez = _ats_api(url)
    if rez != "nu e ATS":
        return rez
    r = requests.get(url, headers=signals.UA, timeout=20, allow_redirects=True)
    if r.status_code in (404, 410):
        return False
    if r.status_code != 200:
        return None                      # 403, 429, 5xx: nu tragem concluzii
    if _redirect_mort(r, url):
        return False
    text = _norm(r.text)
    if any(f in text for f in FRAZE_INCHIS):
        return False
    # Titlul jobului în pagină = activ. Tăiem coada de tip „(Remote)” sau „ - orașul tău”.
    titlu = _norm(re.split(r"\s[-|(–]\s?|\(", job.get("title") or "")[0])
    if len(titlu) >= 6 and titlu in text:
        return True
    return None                          # pagină goală (JS) sau titlu schimbat: nu știm


CHECKERS = {"linkedin": _linkedin, "ejobs": _ejobs}


def check(job, pagina_firmei=None):
    """Actualizează job['open'] (True/False/None), job['checked_at'] și job['closed_at'].

    `pagina_firmei`: linkul ACELUIAȘI post pe site-ul firmei, aflat dintr-un alt anunț din
    grup (cariere.pagini, felul „anunt”). O bursă ține anunțul online până la data de
    expirare, chiar dacă firma a închis postul (Alstom pe eJobs, dec 2026). De aceea firma
    are ultimul cuvânt: „închis" la firmă bate „activ" pe bursă.
    """
    direct = url_direct(job)
    fara_bursa = direct is None and (job["site"] in UNCHECKABLE or _gazda_blocata(job["url"])
                                     or not _are_pagina(job["url"]))
    if fara_bursa and not pagina_firmei:
        return None
    try:
        if fara_bursa:
            is_open = None
        else:
            is_open = _firma(job, direct) if direct else CHECKERS.get(job["site"], _generic)(job)
    except (requests.RequestException, ValueError):
        is_open = None
    prin_firma = bool(direct)
    if pagina_firmei and not direct and is_open is not False:
        try:
            la_firma = _firma(job, pagina_firmei)
        except (requests.RequestException, ValueError):
            la_firma = None
        if la_firma is False or (la_firma is True and is_open is None):
            is_open, prin_firma = la_firma, True
    # Cu ora si minutul: pe LinkedIn un anunt se poate inchide in cursul zilei, deci
    # "verificat azi" nu spune destul - conteaza daca a fost acum 10 minute sau azi-dimineata.
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    if is_open is not None:
        job["checked_at"] = stamp
        if is_open is False and job.get("open") is not False:
            job["closed_at"] = stamp
        job["open"] = is_open
        # Ca să se vadă de unde vine verdictul: de pe Indeed n-avem niciodată unul
        job["checked_via"] = "site-ul firmei" if prin_firma else ""
    return is_open


def _gazda_blocata(url):
    """Gazde care răspund 403 la orice script. Nu insistăm: nu ocolim protecțiile lor."""
    return signals.repost_board(url) in ("BestJobs", "OLX")


def _are_pagina(url):
    """Un anunț venit din Gmail are link „mail://...": nu există nicio pagină de deschis.

    Fără asta, requests arunca o excepție la fiecare, iar „nu știu" la rând era citit de
    siguranța din check_many ca „site-ul ne refuză": 64 de înregistrări din Gmail opreau
    toată verificarea după 11 anunțuri. Al treilea fel de „nu știu" care arată la fel ca
    un refuz — primele două erau bursele și 429-urile.
    """
    return (url or "").startswith(("http://", "https://"))


def needs_check(job, max_age_days=2):
    if not verificabil(job) or job.get("open") is False:
        return False
    if url_direct(job) is None and (_gazda_blocata(job["url"]) or not _are_pagina(job["url"])):
        return False
    last = job.get("checked_at")
    if not last:
        return True
    try:                                     # inregistrarile vechi au doar data
        return (date.today() - date.fromisoformat(last[:10])).days >= max_age_days
    except ValueError:
        return True


# Ritmul, pe site. Masurat pe LinkedIn: la 1,2-2,5 secunde intre cereri ne-a blocat dur
# dupa 136 de cereri (87 de raspunsuri bune); la 7 secunde am trecut 1.300 de cereri fara
# niciun blocaj, cu 22% de 429 razlete care se refac imediat. Limita lor e pe RITM, nu pe
# numar: incetinirea aduce mai multe raspunsuri, nu mai putine.
PAUZA_SITE = {"linkedin": 7.0}


def pauza(site):
    baza = PAUZA_SITE.get(site)
    return baza + random.uniform(0, 0.8) if baza else random.uniform(1.2, 2.5)


def check_many(jobs, limit=80, log=print, pagini=None):
    """Verifică până la `limit` anunțuri, cu pauze. Întoarce (verificate, închise).

    `pagini`: {url: linkul postului pe site-ul firmei}, vezi check()."""
    done = closed = necunoscute = 0
    for i, job in enumerate(jobs[:limit]):
        res = check(job, (pagini or {}).get(job["url"]))
        if res is None:
            # Două feluri de „nu știu", și doar unul e un semn rău:
            #   - pe o bursă (MultiJobs, Undelucram) răspunsul corect CHIAR e „nu știu",
            #     pentru că anunțul rămâne online după ce firma a încheiat recrutarea;
            #   - pe site-ul firmei, „nu știu" la rând înseamnă că am fost refuzați (429).
            # Numărăm doar al doilea fel, altfel zece anunțuri de pe aceeași bursă
            # opresc toată verificarea degeaba.
            # Linkurile directe de la Indeed duc pe zeci de site-uri diferite: un 403 de la
            # un ATS nu spune nimic despre următorul, deci nu le numărăm ca refuz.
            if (not signals.repost_board(job["url"]) and _are_pagina(job["url"])
                    and url_direct(job) is None):
                necunoscute += 1
            if necunoscute >= 10:
                log(f"Site-ul refuză cererile; m-am oprit după {i + 1} verificări.")
                break
        else:
            necunoscute = 0
            done += 1
            closed += res is False
        time.sleep(pauza(job["site"]))
    log(f"Verificat {done} anunțuri: {closed} închise.")
    return done, closed
