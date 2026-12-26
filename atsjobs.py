"""Sursă: boardurile de recrutare ale firmelor, citite direct de la ele.

De ce merită, când ai deja LinkedIn, eJobs, peviitor și Indeed:

  * **Data publicării e reală.** Agregatoarele ți-o dau rar: 897 de rânduri LinkedIn și
    383 peviitor n-au niciuna. Un board de firmă are data în răspuns, pentru că e a lui.
  * **Linkul e al angajatorului.** Aplici unde se aplică, nu pe o pagină de bursă care
    poate fi deja o copie moartă.
  * **Nu te blochează.** Sunt API-uri publice JSON, făcute ca să fie citite — spre
    deosebire de OLX și BestJobs, care dau 403 la orice script.
  * **Id-ul anunțului vine de la sursă**, deci `postkey` îl are garantat, nu ghicit.

De unde știm ce firme să întrebăm: din propria ta bază. `discover()` se uită la linkurile
directe pe care le ai deja și scoate din ele tokenul boardului. Zero liste scrise de mână,
zero ghicit: dacă ai văzut măcar un anunț Endava prin SmartRecruiters, de-acum îi citim
tot boardul. Lista crește singură pe măsură ce colectezi.

Sisteme acoperite: Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Recruitee, Breezy,
BambooHR, Workday. Lipsesc deliberat iCIMS și Jazz HR (n-au endpoint public stabil) și
Teamtailor (cere cheie de API) — pentru ele rămâne linkul direct din anunțul agregat.
"""
import json
import random
import re
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse

import requests

import config
import sweep

HEADERS = {"User-Agent": "job-radar-personal/1.0", "Accept": "application/json"}
TIMEOUT = 25
PAUZA = (0.4, 1.1)          # între cereri: sunt API-uri publice, dar nu le batem

# Un board de firmă e global. Păstrăm doar ce te poate privi: nivelurile 1-5
# (orașul tău, județul, România remote, EMEA remote, global remote). Nivelul 9 —
# on-site în alt oraș — nu intră, exact ca la celelalte surse.
NIVELURI_BUNE = {1, 2, 3, 4, 5}

# „Hybrid" NU intră aici, deși la prima vedere pare rudă cu „remote". Hibrid înseamnă că
# mergi la birou câteva zile pe săptămână — adică e on-site, cu program. Când îl tratam ca
# remote, „ESP Barcelona - C/ de la Selva ... Hybrid" ieșea „Global remote" în loc de
# „on-site în alt oraș", și intra în bază un job la care nu poți ajunge.
_REMOTE = re.compile(r"\b(remote|work from home|telecommut|anywhere|fully distributed)\b", re.I)

# Remote legat de o altă țară. „Remote" singur înseamnă „de unde vrei"; „Remote United
# States" înseamnă „de unde vrei, dacă ai drept de muncă acolo" — adică nu tu. Fără
# filtrul ăsta, 421 din 535 de anunțuri strânse de pe boarduri erau posturi americane.
# Lista ține doar legăturile de țară care te EXCLUD: Europa și România rămân afară din ea
# dinadins, iar un „Remote" fără nicio țară trece mai departe.
_ALTA_TARA = re.compile(
    r"\b(u\.?s\.?a?\.?|united states|usa|us only|americas|amer|north america|latam|"
    r"latin america|canada|canadian|mexico|brazil|brasil|argentina|colombia|chile|"
    r"india|bengaluru|bangalore|hyderabad|pune|gurgaon|noida|chennai|mumbai|"
    r"apac|australia|new zealand|japan|china|singapore|malaysia|philippines|manila|"
    r"indonesia|vietnam|thailand|korea|taiwan|hong kong)\b", re.I)


def _get(url, **kw):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r.json()


def _curata_html(s):
    """Descrierea vine HTML. Scoatem etichetele: punctarea lucrează pe text."""
    s = re.sub(r"(?s)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    s = (s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
          .replace("&gt;", ">").replace("&#39;", "'").replace("&quot;", '"'))
    return " ".join(s.split())


def _data(v):
    """Data publicării în 'YYYY-MM-DD', din oricare din formele pe care le dau boardurile.

    Întoarce '' când nu se poate citi. '' nu e 0: un anunț fără dată nu trebuie să arate
    ca unul publicat azi, iar restul aplicației știe deja să trateze lipsa datei ca lipsă.
    """
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)):          # Lever dă milisecunde
        try:
            sec = v / 1000.0 if v > 1e11 else float(v)
            return datetime.utcfromtimestamp(sec).strftime("%Y-%m-%d")
        except (ValueError, OSError, OverflowError):
            return ""
    s = str(v).strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    # Workday scrie „Posted 5 Days Ago" / „Posted Today" / „Posted 30+ Days Ago".
    m = re.search(r"(\d+)\+?\s*day", s, re.I)
    if m:
        return (datetime.now() - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d")
    if re.search(r"\btoday\b", s, re.I):
        return datetime.now().strftime("%Y-%m-%d")
    if re.search(r"\byesterday\b", s, re.I):
        return (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    m = re.search(r"(\d+)\+?\s*month", s, re.I)
    if m:
        return (datetime.now() - timedelta(days=30 * int(m.group(1)))).strftime("%Y-%m-%d")
    return ""


# Boardurile scriu țara ca pe un cod, nu ca pe un nume: Nagarro dă „Remote, in, Remote",
# Concentrix dă „ESP Barcelona". Fără traducere, `in` nu înseamnă nimic pentru nicio
# regulă de-a noastră — iar 59 de anunțuri din India și 33 din România cădeau amândouă în
# aceeași grămadă „Global remote". Traducem codul ÎNAINTE de orice decizie de nivel.
_TARI = {
    "ro": "Romania", "de": "Germany", "fr": "France", "pl": "Poland", "hu": "Hungary",
    "es": "Spain", "pt": "Portugal", "it": "Italy", "nl": "Netherlands", "be": "Belgium",
    "se": "Sweden", "dk": "Denmark", "no": "Norway", "fi": "Finland", "ie": "Ireland",
    "at": "Austria", "ch": "Switzerland", "cz": "Czechia", "sk": "Slovakia",
    "bg": "Bulgaria", "gr": "Greece", "hr": "Croatia", "rs": "Serbia", "si": "Slovenia",
    "ua": "Ukraine", "md": "Moldova", "tr": "Turkey", "gb": "United Kingdom", "uk": "United Kingdom",
    "us": "United States", "ca": "Canada", "mx": "Mexico", "br": "Brazil", "ar": "Argentina",
    "cl": "Chile", "co": "Colombia", "pe": "Peru", "in": "India", "lk": "Sri Lanka",
    "ph": "Philippines", "my": "Malaysia", "sg": "Singapore", "id": "Indonesia",
    "vn": "Vietnam", "th": "Thailand", "cn": "China", "jp": "Japan", "kr": "Korea",
    "tw": "Taiwan", "hk": "Hong Kong", "au": "Australia", "nz": "New Zealand",
    "za": "South Africa", "eg": "Egypt", "ma": "Morocco", "ke": "Kenya", "il": "Israel",
    "ae": "UAE", "sa": "Saudi Arabia",
    "rou": "Romania", "deu": "Germany", "fra": "France", "pol": "Poland", "hun": "Hungary",
    "esp": "Spain", "prt": "Portugal", "ita": "Italy", "nld": "Netherlands", "bel": "Belgium",
    "swe": "Sweden", "dnk": "Denmark", "nor": "Norway", "fin": "Finland", "irl": "Ireland",
    "aut": "Austria", "che": "Switzerland", "cze": "Czechia", "svk": "Slovakia",
    "bgr": "Bulgaria", "grc": "Greece", "hrv": "Croatia", "srb": "Serbia", "tur": "Turkey",
    "gbr": "United Kingdom", "usa": "United States", "can": "Canada", "mex": "Mexico",
    "bra": "Brazil", "ind": "India", "lka": "Sri Lanka", "phl": "Philippines",
    "sgp": "Singapore", "idn": "Indonesia", "vnm": "Vietnam", "tha": "Thailand",
    "chn": "China", "jpn": "Japan", "kor": "Korea", "twn": "Taiwan", "hkg": "Hong Kong",
    "aus": "Australia", "nzl": "New Zealand", "zaf": "South Africa", "col": "Colombia",
}


def _traduce_loc(loc):
    """„Remote, in, Remote" -> „Remote, India, Remote"; „ESP Barcelona" -> „Spain Barcelona".

    Traducem DOAR un cod care stă singur într-un câmp despărțit de virgule, sau un cod de
    trei litere pus în fața adresei — așa îl scriu boardurile. Un `\\b[a-z]{2,3}\\b` liber
    ar fi mai scurt și greșit: „C/ de la Selva de Mar" ar deveni o adresă din Germania,
    iar „at", „in", „no", „it" apar ca prepoziții în orice text de locație englezesc.
    """
    s = (loc or "").strip()
    m = re.match(r"^([A-Z]{3})\s*[-\s]\s*(?=[A-Z])", s)   # „ESP Barcelona", „ROU - orașul tău"
    if m and m.group(1).lower() in _TARI:
        s = _TARI[m.group(1).lower()] + " " + s[m.end():]
    bucati = [b.strip() for b in s.split(",")]
    return ", ".join(_TARI.get(b.lower(), b) for b in bucati)


def te_exclude(job):
    """True dacă anunțul e remote, dar legat de o țară din care n-ai drept de muncă.

    Se uită la locație ȘI la titlu („Account Manager (MN, WI)"). Un anunț din România
    sau din Europa nu e niciodată exclus, chiar dacă pomenește altă țară în treacăt —
    de-aceea verificăm întâi apartenența, și abia apoi excluderea.
    """
    text = f"{job.get('location', '')} {job.get('title', '')}"
    jos = text.lower()
    if config.HOME_COUNTRY.lower() in jos or "românia" in jos or "romania" in jos:
        return False
    if any(a in jos for a in config.HOME_REGION_ALIASES + config.HOME_CITY_ALIASES):
        return False
    if sweep._EUROPE.search(jos) and not _ALTA_TARA.search(jos):
        return False
    return bool(_ALTA_TARA.search(jos))


def _job(url, titlu, firma, loc, data, desc, sursa_id=""):
    loc = _traduce_loc(loc)
    remote = bool(_REMOTE.search(loc) or _REMOTE.search(titlu or ""))
    return {
        "url": url, "site": "ats", "title": (titlu or "").strip()[:200],
        "company": (firma or "").strip()[:120], "location": loc[:200],
        "is_remote": remote, "workmode": "remote" if remote else "",
        "date_posted": _data(data), "description": _curata_html(desc)[:12000],
        # Linkul boardului E linkul angajatorului: de-aceea am venit aici.
        "job_url_direct": url, "via": "", "emails": "", "company_url": "",
        "ats_id": str(sursa_id or ""), "track": config.PISTA_IMPLICITA,
    }


# ---------------------------------------------------------------- culegătorii

def greenhouse(org, firma):
    d = _get(f"https://boards-api.greenhouse.io/v1/boards/{org}/jobs", params={"content": "true"})
    return [_job(j.get("absolute_url", ""), j.get("title"), firma,
                 (j.get("location") or {}).get("name", ""),
                 j.get("first_published") or j.get("updated_at"),
                 j.get("content", ""), j.get("id"))
            for j in d.get("jobs", []) if j.get("absolute_url")]


def lever(org, firma):
    d = _get(f"https://api.lever.co/v0/postings/{org}", params={"mode": "json"})
    out = []
    for j in d if isinstance(d, list) else []:
        cat = j.get("categories") or {}
        out.append(_job(j.get("hostedUrl", ""), j.get("text"), firma, cat.get("location", ""),
                        j.get("createdAt"), j.get("descriptionPlain") or j.get("description", ""),
                        j.get("id")))
    return [j for j in out if j["url"]]


def ashby(org, firma):
    d = _get(f"https://api.ashbyhq.com/posting-api/job-board/{org}")
    return [_job(j.get("jobUrl", ""), j.get("title"), firma, j.get("location", ""),
                 j.get("publishedAt"), j.get("descriptionPlain") or j.get("descriptionHtml", ""),
                 j.get("id"))
            for j in d.get("jobs", []) if j.get("jobUrl")]


def smartrecruiters(org, firma):
    out, offset = [], 0
    while offset < 400:
        d = _get(f"https://api.smartrecruiters.com/v1/companies/{org}/postings",
                 params={"limit": 100, "offset": offset})
        lot = d.get("content") or []
        for j in lot:
            lc = j.get("location") or {}
            loc = ", ".join(x for x in (lc.get("city"), lc.get("region"), lc.get("country")) if x)
            if lc.get("remote"):
                loc += ", Remote"
            out.append(_job(f"https://jobs.smartrecruiters.com/{org}/{j.get('id')}",
                            j.get("name"), firma, loc, j.get("releasedDate"),
                            (j.get("jobAd") or {}).get("sections", {}).get("jobDescription", {}).get("text", ""),
                            j.get("id")))
        if len(lot) < 100:
            break
        offset += 100
        time.sleep(random.uniform(*PAUZA))
    return out


def workable(org, firma):
    d = _get(f"https://apply.workable.com/api/v1/widget/accounts/{org}", params={"details": "true"})
    return [_job(j.get("url") or j.get("shortlink", ""), j.get("title"), firma,
                 ", ".join(x for x in (j.get("city"), j.get("country")) if x),
                 j.get("published_on") or j.get("created_at"),
                 j.get("description", ""), j.get("shortcode"))
            for j in d.get("jobs", []) if j.get("url") or j.get("shortlink")]


def recruitee(org, firma):
    d = _get(f"https://{org}.recruitee.com/api/offers/")
    return [_job(j.get("careers_url") or j.get("careers_apply_url", ""), j.get("title"), firma,
                 ", ".join(x for x in (j.get("city"), j.get("country")) if x),
                 j.get("published_at"), j.get("description", ""), j.get("id"))
            for j in d.get("offers", []) if j.get("careers_url")]


def breezy(org, firma):
    d = _get(f"https://{org}.breezy.hr/json")
    out = []
    for j in d if isinstance(d, list) else []:
        loc = j.get("location") or {}
        nume = loc.get("name") or ", ".join(
            x for x in ((loc.get("city") or {}).get("name") if isinstance(loc.get("city"), dict) else loc.get("city"),
                        (loc.get("country") or {}).get("name") if isinstance(loc.get("country"), dict) else loc.get("country")) if x)
        out.append(_job(j.get("url") or f"https://{org}.breezy.hr/p/{j.get('id')}",
                        j.get("name"), firma, nume or "", j.get("published_date") or j.get("creation_date"),
                        j.get("description", ""), j.get("id")))
    return out


def bamboohr(org, firma):
    d = _get(f"https://{org}.bamboohr.com/careers/list")
    out = []
    for j in (d.get("result") or []):
        lc = j.get("location") or {}
        loc = ", ".join(x for x in (lc.get("city"), lc.get("state"), lc.get("country")) if x)
        if (j.get("isRemote") or j.get("atsLocation", {}).get("isRemote")):
            loc += ", Remote"
        out.append(_job(f"https://{org}.bamboohr.com/careers/{j.get('id')}",
                        j.get("jobOpeningName"), firma, loc,
                        # BambooHR nu dă data publicării în listă. Nu inventăm una.
                        "", j.get("departmentLabel", ""), j.get("id")))
    return out


def workday(org, firma, gazda="", sit=""):
    """Workday cere POST, iar calea conține numele site-ului de cariere („Careers", „External").

    Și gazda, și numele site-ului se citesc din linkurile directe pe care le ai deja —
    de-aceea `discover()` le întoarce odată cu tokenul, nu le ghicim.
    """
    if not gazda or not sit:
        return []
    url = f"https://{gazda}/wday/cxs/{org}/{sit}/jobs"
    out, offset = [], 0
    while offset < 200:
        r = requests.post(url, headers={**HEADERS, "Content-Type": "application/json"},
                          data=json.dumps({"appliedFacets": {}, "limit": 20,
                                           "offset": offset, "searchText": ""}),
                          timeout=TIMEOUT)
        r.raise_for_status()
        d = r.json()
        lot = d.get("jobPostings") or []
        for j in lot:
            cale = j.get("externalPath") or ""
            out.append(_job(f"https://{gazda}/{sit}{cale}", j.get("title"), firma,
                            j.get("locationsText", ""), j.get("postedOn", ""),
                            "", (j.get("bulletFields") or [""])[0]))
        if len(lot) < 20:
            break
        offset += 20
        time.sleep(random.uniform(*PAUZA))
    return out


def ats_enrich(job):
    """Citește descrierea completă a unui anunț strâns de pe board. True dacă a reușit.

    De ce mai e nevoie: Greenhouse, Lever, Ashby, Workable, Recruitee și Breezy dau textul
    în listă, deci vin gata punctabile. SmartRecruiters și Workday dau doar titlul și
    locația — iar fără descriere anunțul rămâne „provizoriu" și punctat după titlu, adică
    exact capcana pe care o știm. Pentru ele cerem pagina de detaliu, câte una.

    BambooHR lipsește dinadins: n-are endpoint de detaliu public și documentat, iar un
    endpoint ghicit care azi merge e un bug programat pentru luna viitoare.
    """
    u = job.get("url") or ""
    m = re.match(r"https?://jobs\.smartrecruiters\.com/([^/]+)/(\d+)", u)
    if m:
        d = _get(f"https://api.smartrecruiters.com/v1/companies/{m.group(1)}/postings/{m.group(2)}")
        sectiuni = ((d.get("jobAd") or {}).get("sections") or {})
        text = " ".join(_curata_html((sectiuni.get(k) or {}).get("text", ""))
                        for k in ("jobDescription", "qualifications", "additionalInformation"))
        if len(text.strip()) < 80:
            return False
        job["description"] = text[:12000]
        job["date_posted"] = _data(d.get("releasedDate")) or job.get("date_posted", "")
        job["enriched"] = True
        return True
    m = re.match(r"https?://([^/]+\.myworkdayjobs\.com)/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)(/job/.+)$", u)
    if m:
        gazda, sit, cale = m.group(1), m.group(2), m.group(3)
        org = gazda.split(".")[0]
        d = _get(f"https://{gazda}/wday/cxs/{org}/{sit}{cale}")
        info = d.get("jobPostingInfo") or {}
        text = _curata_html(info.get("jobDescription", ""))
        if len(text.strip()) < 80:
            return False
        job["description"] = text[:12000]
        job["date_posted"] = _data(info.get("startDate") or info.get("postedOn")) or job.get("date_posted", "")
        job["enriched"] = True
        return True
    # Restul sistemelor au venit deja cu descrierea; dacă n-au, n-avem de unde s-o luăm.
    return False


CULEGATORI = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby,
              "smartrecruiters": smartrecruiters, "workable": workable,
              "recruitee": recruitee, "breezy": breezy, "bamboohr": bamboohr,
              "workday": workday}


# ---------------------------------------------------------------- descoperirea

def discover(db):
    """{(sistem, org): {firma, gazda, sit, cate}} — boardurile de firmă din propria ta bază.

    Se uită la linkurile directe pe care le-ai strâns deja. Firma cu cele mai multe
    anunțuri dă numele afișat; gazda și numele site-ului (de care are nevoie Workday) se
    rețin din linkul însuși.
    """
    import postkey
    gasite = {}
    for u, j in db.items():
        if u.startswith("__"):
            continue
        rand = dict(j, url=u)
        sis, org = postkey.org_of(rand)
        if not sis or sis not in CULEGATORI:
            continue
        cheie = (sis, org)
        info = gasite.setdefault(cheie, {"firma": "", "gazda": "", "sit": "", "cate": 0,
                                         "nume": {}})
        info["cate"] += 1
        firma = (j.get("company") or "").strip()
        if firma:
            info["nume"][firma] = info["nume"].get(firma, 0) + 1
        if sis == "workday" and not info["sit"]:
            for link in (j.get("job_url_direct"), u):
                m = re.match(r"https?://([^/]*\.myworkdayjobs\.com)/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/job/",
                             str(link or ""))
                if m:
                    info["gazda"], info["sit"] = m.group(1), m.group(2)
                    break
    for info in gasite.values():
        info["firma"] = max(info["nume"], key=info["nume"].get) if info["nume"] else ""
        info.pop("nume")
    return gasite


# ---------------------------------------------------------------- colectarea

def collect(boards, today, log=print, limita_firma=400):
    """{url: anunț} de pe boardurile date. `boards` e ce întoarce `discover()`.

    Un board care cade nu oprește restul: scriem de ce și mergem mai departe. Un token
    greșit sau o firmă care și-a schimbat ATS-ul dă 404, și e o informație, nu o eroare.
    """
    jobs, erori = {}, 0
    for (sis, org), info in sorted(boards.items(), key=lambda kv: -kv[1]["cate"]):
        fn = CULEGATORI.get(sis)
        if not fn:
            continue
        try:
            if sis == "workday":
                lot = fn(org, info["firma"], info.get("gazda", ""), info.get("sit", ""))
            else:
                lot = fn(org, info["firma"])
        except requests.HTTPError as e:
            cod = e.response.status_code if e.response is not None else "?"
            log(f"   {sis}/{org}: {cod}")
            erori += 1
            continue
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            log(f"   {sis}/{org}: {type(e).__name__}")
            erori += 1
            continue
        pastrate = 0
        for j in lot[:limita_firma]:
            if not j["url"] or not j["title"]:
                continue
            if sweep.level_of(j["location"], j["is_remote"]) not in NIVELURI_BUNE:
                continue
            if te_exclude(j):
                continue
            j["first_seen"] = j["last_seen"] = today
            jobs.setdefault(j["url"], j)
            pastrate += 1
        log(f"   {sis}/{org} ({info['firma']}): {len(lot)} anunțuri, {pastrate} te privesc")
        time.sleep(random.uniform(*PAUZA))
    if erori:
        log(f"   {erori} boarduri n-au răspuns (token schimbat sau firma a trecut pe alt ATS)")
    return jobs
