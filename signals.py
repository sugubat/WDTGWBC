"""Semnale pe anunț: detalii de pe pagina publică LinkedIn și riscul de "ghost job" / țeapă."""
import html as html_mod
import functools
import re
import time
import random
from collections import Counter
from datetime import date, datetime

import requests
from urllib.parse import urlparse

import profile_data

# Tiparul pentru „remote" stă într-un singur loc, în atsjobs: e același tipar cu care se
# citesc boardurile de firmă și cu care repara_remote decide declasările. Copiat aici, s-ar
# fi desincronizat la prima schimbare — iar „hybrid", care NU e remote, e exact genul de
# detaliu care s-ar fi pierdut în copie. (atsjobs nu importă signals, deci nu e ciclu.)
import atsjobs

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"}

# Platforme care postează sute de anunțuri "antrenează AI" (freelance, plătit pe task, rar răspund).
AI_TRAINING_COMPANIES = ["outlier", "dataannotation", "data annotation", "mercor", "alignerr",
                         "turing", "micro1", "remotasks", "crossing hurdles", "braintrust",
                         "toloka", "appen", "invisible", "scale ai", "handshake", "prolific",
                         "xai", "rex.zone", "snorkel", "labelbox", "welocalize", "telus digital"]
AI_TRAINING_TEXT = ["ai trainer", "train ai", "training ai", "ai tutor", "annotat", "rlhf",
                    "ai model training", "evaluate ai", "train large language", "llm training",
                    "ai data trainer", "paid per task", "per hour, remote"]
# Gazde care NU sunt angajatorul: o bursă de joburi sau un agregator care copiază anunțul.
# Contează pentru două lucruri: butonul „Site-ul firmei" nu are voie să ducă acolo, iar
# un răspuns 200 de la ele nu dovedește nimic — anunțul rămâne online și după ce firma
# a terminat recrutarea (pe BestJobs scrie chiar „Poziția nu are o recrutare activă").
REPOST_HOSTS = {
    "bestjobs.eu": "BestJobs", "ejobs.ro": "eJobs", "olx.ro": "OLX",
    "linkedin.com": "LinkedIn", "indeed.com": "Indeed", "hipo.ro": "Hipo",
    "multijobs.ro": "MultiJobs", "anofm.ro": "ANOFM", "jobradar24.ro": "JobRadar24",
    "jobviewtrack.com": "JobViewTrack", "targuldecariere.ro": "Târgul de Cariere",
    "oferimdemunca.ro": "OferimDeMunca", "8ore.ro": "8ore", "undelucram.ro": "Undelucram",
    "jooble.org": "Jooble", "talent.com": "Talent.com", "jobs24.ro": "Jobs24",
    "cariereonline.ro": "CariereOnline", "bursamuncii.ro": "Bursa Muncii",
}


def repost_board(url):
    """Numele bursei, dacă link-ul duce la o bursă/agregator în loc de site-ul firmei."""
    gazda = urlparse(url or "").netloc.lower()
    if gazda.startswith("www."):
        gazda = gazda[4:]
    return next((nume for h, nume in REPOST_HOSTS.items()
                 if gazda == h or gazda.endswith("." + h)), "")


# Re-postatori: anunțul nu e al angajatorului, ci copiat de un agregator.
AGGREGATORS = ["jobgether", "jobs via", "lensa", "dice", "jobot", "confidential", "hiring now",
               "jobleads", "talent.com", "bebee", "jooble", "remote jobs", "jobright",
               "jobrack", "the job portal", "simera"]


# Limbi pe care nu le vorbești: denumirea în engleză -> cum o afișăm.
FOREIGN_LANGS = {
    "german": "germană", "french": "franceză", "dutch": "olandeză", "flemish": "olandeză",
    "spanish": "spaniolă", "italian": "italiană", "portuguese": "portugheză", "polish": "poloneză",
    "hungarian": "maghiară", "swedish": "suedeză", "norwegian": "norvegiană", "danish": "daneză",
    "finnish": "finlandeză", "czech": "cehă", "slovak": "slovacă", "bulgarian": "bulgară",
    "greek": "greacă", "turkish": "turcă", "russian": "rusă", "ukrainian": "ucraineană",
    "hebrew": "ebraică", "arabic": "arabă", "japanese": "japoneză", "korean": "coreeană",
    "mandarin": "chineză", "chinese": "chineză",
}
# Rădăcini românești, ca să prindă "germană", "germane", "germana" etc.
RO_LANGS = {"german": "germană", "francez": "franceză", "olandez": "olandeză", "spaniol": "spaniolă",
            "italian": "italiană", "maghiar": "maghiară", "polonez": "poloneză", "portughez": "portugheză"}
_LANG_RE = "|".join(FOREIGN_LANGS)
# "with German", "fluent in French", "German speaker", "native-level Dutch", "German (C1)" ...
REQUIRE_PATTERNS = [
    rf"\b(?:speaking|speaker of|fluent(?: in)?|native(?:-level)?|proficien(?:t|cy)(?: in)?|"
    rf"knowledge of|command of|advanced|business[- ]level|written and spoken)\s+(?:\w+\s+){{0,2}}?({_LANG_RE})\b",
    # "with German" / "with fluent French", dar nu "with our German clients"
    rf"\bwith\s+(?:(?:fluent|good|excellent|strong|native)\s+)?({_LANG_RE})\b"
    rf"(?!\s+(?:clients?|customers?|markets?|teams?|partners?|colleagues|compan(?:y|ies)|"
    rf"subsidiar(?:y|ies)|offices?|speaking countries))",
    rf"\b({_LANG_RE})\s+(?:speaker|speaking|language skills|is a must|is required|required|mandatory|"
    rf"fluency|\((?:b2|c1|c2)\))",
]
# Cuvinte foarte frecvente, ca să ghicim limba în care e scrisă descrierea.
STOPWORDS = {
    "en": {"and", "the", "for", "with", "you", "our", "will", "are", "your", "of"},
    "ro": {"și", "si", "pentru", "cu", "din", "este", "care", "sau", "vei", "noastre"},
    "germană": {"und", "der", "die", "das", "mit", "für", "wir", "sie", "eine", "ist"},
    "franceză": {"et", "les", "des", "pour", "avec", "nous", "vous", "une", "est", "dans"},
    "olandeză": {"en", "het", "een", "voor", "met", "wij", "jij", "van", "zijn", "bij"},
    "spaniolă": {"y", "los", "las", "para", "con", "una", "del", "por", "que", "nuestro"},
    "italiană": {"il", "per", "della", "che", "sono", "nel", "gli", "nostro", "una", "di"},
}


def foreign_languages(job):
    """Limbile străine pe care anunțul pare să le ceară (listă goală = ok)."""
    title = job["title"].lower()
    desc = job["description"].lower()
    found = []
    for en, ro in FOREIGN_LANGS.items():
        if re.search(rf"\b{en}\b", title):
            found.append(ro)
    if re.search(r"\((?:m|w|f)\s*/\s*(?:m|w|f)\s*/\s*d\)", title):
        found.append("germană")          # (m/w/d) e marca anunțurilor din Germania/Austria
    for pat in REQUIRE_PATTERNS:
        found += [FOREIGN_LANGS[m.lower()] for m in re.findall(pat, desc)]
    # "limba germană", "limbii germane", "cunoașterea limbii franceze"
    for stem in re.findall(r"\blimb(?:a|ii)\s+(" + "|".join(RO_LANGS) + r")\w*", desc):
        found.append(RO_LANGS[stem])
    # eJobs dă limbile ca listă structurată, ex. "Ebraică (avansat)", "Engleză (mediu)"
    for name in job.get("required_languages") or []:
        lang = name.split("(")[0].strip().lower()
        if lang and lang not in ("engleză", "engleza", "română", "romana"):
            found.append(lang)
    words = re.findall(r"[a-zăâîșțäöüßéèàç]+", desc)
    if len(words) > 60:
        counts = {lang: sum(w in sw for w in words) for lang, sw in STOPWORDS.items()}
        foreign = max((l for l in counts if l not in ("en", "ro")), key=counts.get)
        if counts[foreign] > counts["en"] + counts["ro"]:
            found.append(f"{foreign} (descrierea e în {foreign})")
    return list(dict.fromkeys(found))


def _word(needle, hay):
    """Potrivire pe cuvânt întreg: 'turing' să nu prindă 'manufacturing'."""
    return re.search(r"\b" + re.escape(needle) + r"\b", hay) is not None


def _txt(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def html_to_text(s):
    """HTML -> text care păstrează structura: paragrafe, titluri și liste cu •."""
    s = re.sub(r"(?i)<li[^>]*>", "\n• ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|ul|ol|h\d|tr)>", "\n", s)
    s = re.sub(r"(?i)<(p|div|ul|ol|h\d)[^>]*>", "\n", s)
    s = html_mod.unescape(re.sub(r"<[^>]+>", "", s))
    lines = [re.sub(r"[ \t ]+", " ", l).strip() for l in s.split("\n")]
    out = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _first(pattern, html):
    m = re.search(pattern, html, re.S)
    return _txt(m.group(1)) if m else ""


def ago_to_days(s):
    """'9 hours ago' -> 0, '3 weeks ago' -> 21, 'Reposted 1 month ago' -> 30."""
    m = re.search(r"(\d+)\s+(minute|hour|day|week|month|year)", s)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    return n * {"minute": 0, "hour": 0, "day": 1, "week": 7, "month": 30, "year": 365}[unit]


def enrich_linkedin(job):
    """Citește pagina publică a anunțului (fără login) și adaugă detalii."""
    m = re.search(r"/jobs/view/(\d+)", job["url"])
    if not m:
        return False
    r = requests.get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{m.group(1)}",
                     headers=UA, timeout=20)
    if r.status_code != 200:
        return False
    h = r.text
    posted = _first(r'class="posted-time-ago__text[^"]*"[^>]*>(.*?)</span>', h)
    job["posted_ago"] = posted
    job["reposted"] = "repost" in posted.lower()
    job["applicants"] = _first(r'class="num-applicants__caption[^"]*"[^>]*>(.*?)</', h) or \
        _first(r'class="num-applicants__figure[^"]*"[^>]*>(.*?)</', h)
    job["seniority"] = _first(r'Seniority level\s*</h3>\s*<span[^>]*>(.*?)</span>', h)
    m = re.search(r'class="show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>\s*<button', h, re.S) or \
        re.search(r'class="show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', h, re.S)
    desc = html_to_text(m.group(1)) if m else ""
    if desc:
        job["description"] = desc[:5000]
    job["enriched"] = True
    return True


REFUZ_MAX = 10      # atâtea eșecuri la rând înseamnă că site-ul ne-a închis ușa


def enrich_many(jobs, limit, fn=enrich_linkedin, log=print):
    """Citește paginile anunțurilor. Se oprește dacă site-ul începe să refuze.

    Fără oprire, un val de 429 ne-ar ține 20 de minute într-o buclă care nu aduce nimic:
    fiecare cerere eșuează instant, dar pauza dintre ele se respectă oricum.
    """
    done = esecuri = 0
    for i, job in enumerate(jobs[:limit]):
        try:
            if fn(job):
                done += 1
                esecuri = 0
            else:
                esecuri += 1
        except (requests.RequestException, ValueError):
            esecuri += 1
        if esecuri >= REFUZ_MAX:
            log(f"   site-ul refuză cererile; m-am oprit după {i + 1} anunțuri "
                f"({done} citite). Restul rămân pentru data viitoare.")
            break
        time.sleep(random.uniform(1.5, 3.5))
    return done


def date_from_url(url):
    """Data publicării, când anunțul o poartă chiar în adresă: /2017/09/office-manager/.

    peviitor.ro indexează și bloguri de firmă, care nu trimit niciun câmp de dată, dar
    au anul și luna în cale. Fără asta, un anunț din 2017 intră cu vechime necunoscută,
    nicio componentă nu-l penalizează și ajunge să arate ca unul publicat azi.
    """
    m = re.search(r"/(19|20)(\d{2})/(\d{1,2})(?:/|$)", url or "")
    if not m:
        return None
    year, month = int(m.group(1) + m.group(2)), int(m.group(3))
    if not 1 <= month <= 12 or year > date.today().year:
        return None
    return date(year, month, 1)


def age_days(job):
    if job.get("posted_ago"):
        d = ago_to_days(job["posted_ago"])
        if d is not None:
            return d + (date.today() - datetime.strptime(job["first_seen"], "%Y-%m-%d").date()).days
    try:
        return (date.today() - datetime.strptime(job["date_posted"][:10], "%Y-%m-%d").date()).days
    except ValueError:
        pass
    d = date_from_url(job.get("url"))
    return (date.today() - d).days if d else None


_PUNCT = re.compile(r"[^\w]")


def fara_locatie(job):
    """Locația e goală dacă, scoțând punctuația, nu rămâne nicio literă.

    Nu e o subtilitate de formatare: 1.557 de anunțuri din bază (13,5%) au locația exact
    „, " — virgulă și spațiu, ce rămâne dintr-un șablon „oraș, țară" completat cu nimic.
    """
    return not _PUNCT.sub("", job.get("location") or "")


# ---------- „Remote, Romania" care nu e din România ----------
#
# Pe 8 decembrie 2026, 206 din cele 491 de anunțuri de la nivel 3 (42%) veneau de la
# patru firme, unele din același grup.
#
# Anunțurile lor își numesc singure țara, la coada titlului: „Customer Support
# Specialist – Colombia", „Technical Recruiter – Brazil", „Business Analyst – Argentina".
# Descrierea confirmă: 61 din 67 pomenesc un client confidențial, iar exemplul citit era
# scris în turcă pentru un post din Istanbul.
#
# Locația zice totuși „Remote, Romania". Nu e o minciună — e răspunsul la altă întrebare:
# unde a fost PUS anunțul (un board românesc), nu unde e POSTUL. Același tipar care a dat
# bug-ul `is_remote`, doar că venit din afară: cineva a completat un câmp răspunzând la
# „cine poate aplica", iar noi îl citim ca „unde se lucrează".
#
# Ce face regula: NU ascunde nimic și nu șterge nimic. Mută anunțul de la „remote din
# România" la nivelul care i se potrivește (4 dacă țara e în EMEA, 5 altfel), ca să nu mai
# ocupe primele poziții în singura zonă în care chiar poți lucra. Se aplică la afișare, nu
# în bază: dacă se dovedește greșită, dispare ștergând funcția, fără nimic de reparat.
#
# De ce numai sufixul de după linie, și numai dintr-o listă închisă de țări: „German
# Speaking Customer Advisor" e un job din orașul tău, iar „Iberia Account Manager" poate fi
# oriunde. Doar „... – Germany" la capăt e angajatorul care își declară el țara postului.

_TARI_EXTRA = (r"colombia|argentina|brazil|brasil|mexico|peru|chile|uruguay|paraguay|"
               r"bolivia|ecuador|venezuela|costa rica|panama|guatemala|india|pakistan|"
               r"bangladesh|sri lanka|nepal|philippines|vietnam|indonesia|malaysia|"
               r"thailand|singapore|japan|china|korea|australia|new zealand|canada|"
               r"united states|usa|mexic|brazilia|columbia")


def tara_din_titlu(titlu):
    """Țara pe care titlul și-o declară singur la coadă, sau None.

    România nu se întoarce niciodată: un „... – Romania" confirmă nivelul 3, nu-l contrazice.
    """
    import sweep
    m = re.search(r"[-–—]\s*([A-Za-z][A-Za-z .]{2,22}?)\s*[.!]?$", titlu or "")
    if not m:
        return None
    tara = m.group(1).strip().lower()
    if tara in ("romania", "românia", "romania.", "remote"):
        return None
    if re.fullmatch(_TARI_EXTRA, tara) or sweep._EUROPE.fullmatch(tara):
        return tara
    return None


# A doua dovadă, pentru anunțurile care NU-și scriu țara în titlu: șablonul lor are un
# câmp în care angajatorul declară singur unde e postul — „Pozisyonun lokasyonu: İstanbul",
# „Location of the position: ...". Din cele 665 de anunțuri ale grupului, 40 au câmpul, și
# TOATE 40 arată spre orașe din Turcia: İstanbul (23), Ankara (7), İzmir (4), Bursa (3),
# Antalya (2), Kocaeli (1). Niciunul spre România.
#
# E aceeași ierarhie ca la `repara_remote`: descrierea bate eticheta. Diferența față de
# titlu e că aici angajatorul răspunde la exact întrebarea noastră — „unde e postul" — deci
# n-avem de ghicit nimic.
_LOCATIA_POSTULUI = re.compile(
    r"(?:location of the (?:position|role)|position location|pozi[tț]ia[^.:]{0,30}loca[tț]i[ae]|"
    r"pozisyonun lokasyonu|localisation du poste|locatie van de functie|lokacja stanowiska)"
    r"\s*[:：]\s*([^.;\r\n]{2,40})", re.IGNORECASE)

_ACASA = re.compile(r"rom[aâ]nia|cluj|bucure[sș]ti|bucharest|timi[sș]oara|ia[sș]i|bra[sș]ov|"
                    r"constan[tț]a|craiova|sibiu|oradea|arad|pite[sș]ti|gala[tț]i", re.IGNORECASE)

# `sweep._EUROPE` cunoaște ȚĂRI, nu orașe — deci „İstanbul" cădea la nivel 5 (global), în
# timp ce un titlu „... – Turkey" cădea la 4 (EMEA). Același post, două zone, după cum se
# nimerea să fie scris. Lista de mai jos sunt orașele chiar întâlnite în datele tale (toate
# cele 40 de câmpuri de locație arătau spre Turcia) plus câteva capitale evidente.
# Un oraș pe care nu-l putem plasa rămâne la 5: nu-l pierzi, doar nu intră în zona
# implicită până nu ridici filtrul.
_ORASE_EMEA = re.compile(
    r"^(i̇stanbul|istanbul|ankara|i̇zmir|izmir|bursa|antalya|kocaeli|adana|konya|"
    r"warsaw|warszawa|krak[oó]w|wroc[lł]aw|gda[nń]sk|pozna[nń]|"
    r"madrid|barcelona|valencia|lisbon|lisboa|porto|paris|lyon|berlin|m[uü]nchen|munich|"
    r"hamburg|frankfurt|wien|vienna|amsterdam|rotterdam|brussels|bruxelles|milan|milano|"
    r"rome|roma|ath[ei]ns|sofia|budapest|prague|praha|dublin|london|tel aviv|dubai|cairo)$",
    re.IGNORECASE)


def locatia_din_descriere(descriere):
    """Orașul pe care descrierea îl declară ca locație a postului, dacă nu e în România."""
    m = _LOCATIA_POSTULUI.search(descriere or "")
    if not m:
        return None
    loc = m.group(1).strip(" 	-–— ")
    if not loc or _ACASA.search(loc) or re.fullmatch(r"remote|hybrid|hibrid", loc, re.I):
        return None
    return loc


def nivel_dupa_titlu(job, nivel):
    """(nivel, motiv). Declasează un „Romania remote" care se contrazice singur.

    Două dovezi, în ordinea încrederii:
      1. titlul își numește țara la coadă („... – Colombia");
      2. descrierea declară locația postului, și nu e în România.

    Atinge DOAR nivelul 3. Nivelul 1-2 vine dintr-o locație reală în orașul tău, iar 4-5 sunt
    deja departe: n-au ce câștiga din asta. Fără niciuna din cele două dovezi, anunțul
    rămâne unde e — necunoscut nu înseamnă străin.
    """
    import sweep
    if nivel != 3:
        return nivel, ""
    tara = tara_din_titlu(job.get("title"))
    if tara:
        return (4 if sweep._EUROPE.search(tara) else 5), "titlul spune %s, nu România" % tara.title()
    loc = locatia_din_descriere(job.get("description"))
    if loc:
        emea = sweep._EUROPE.search(loc) or _ORASE_EMEA.match(loc.strip())
        return (4 if emea else 5), "anunțul spune că postul e în %s" % loc
    return nivel, ""


def company_stats(db):
    """Câte anunțuri are fiecare firmă, câte dintre ele n-au locație, și titlurile repetate."""
    per_company = Counter(j["company"].lower() for j in db.values() if j["company"])
    per_title = Counter((j["company"].lower(), j["title"].lower(), j["location"].lower())
                        for j in db.values())
    # O firmă care nu scrie locația NICIODATĂ e altceva decât o firmă care postează mult.
    # Una avea 246 din 273 fără locație; alta 27, dintr-un total mult mai mare.
    # Raportul face diferența, nu numărul — de-aia se numără separat, nu se adună la
    # per_company. Altfel penalizarea ar lovi exact angajatorii mari și reali.
    fara_loc = Counter(j["company"].lower() for j in db.values()
                       if j["company"] and fara_locatie(j))
    return per_company, per_title, fara_loc


def days_between(a, b):
    try:
        return (datetime.strptime(b, "%Y-%m-%d") - datetime.strptime(a, "%Y-%m-%d")).days
    except (TypeError, ValueError):
        return 0


# Când o firmă nu scrie locația aproape niciodată, anunțurile ei nu sunt „remote global" —
# sunt anunțuri fără informație, iar noi le tratam ca pe zona cea mai largă.
#
# Constantele, din date: 10 anunțuri e minimul de la care raportul înseamnă ceva (sub
# atât, 4 din 5 e zgomot). 0,8 separă curat populațiile măsurate — 0,81-0,94
# la unele, față de angajatorii mari, care stau mult sub. Iar 35 e ales
# ca să treacă pragul de risc al interfeței (49) împreună cu cele 20 de puncte pe care
# firmele cu multe anunțuri le primeau oricum: 20 singur nu făcea nimic.
MIN_ANUNTURI_JUDECATA = 10
PRAG_FARA_LOCATIE = 0.8
RISC_FARA_LOCATIE = 35


def ghost_risk(job, per_company, per_title, fara_loc=None):
    """Întoarce (risc 0-100, motive). Mare = probabil ghost job, agregator sau țeapă."""
    comp = job["company"].lower()
    text = (job["title"] + " " + job["description"]).lower()
    risk, why = 0, []

    # `fara_loc` lipsă = apelant vechi; atunci sărim peste, nu crăpăm.
    total = per_company.get(comp, 0)
    if fara_loc and total >= MIN_ANUNTURI_JUDECATA:
        parte = fara_loc.get(comp, 0) / total
        # Excepția contează: dacă ANUNȚUL ăsta spune el însuși că e remote, nu-l pedepsim
        # pentru obiceiul firmei. Altfel am ascunde exact joburile remote reale ale unei
        # firme care chiar lucrează distribuit — fix greșeala pe care o evităm peste tot.
        if parte >= PRAG_FARA_LOCATIE and not atsjobs._REMOTE.search(text):
            risk += RISC_FARA_LOCATIE
            why.append("%d din %d anunțuri ale firmei n-au locație"
                       % (fara_loc.get(comp, 0), total))

    if any(_word(c, comp) for c in AI_TRAINING_COMPANIES) or any(k in text for k in AI_TRAINING_TEXT):
        risk += 45
        why.append("job de antrenat AI (freelance, plătit pe task)")
    if any(_word(a, comp) for a in AGGREGATORS):
        risk += 30
        why.append("postat de agregator, nu de angajator")
    if per_company[comp] >= 10:
        risk += 20
        why.append(f"{per_company[comp]} anunțuri de la aceeași firmă")
    copies = per_title[(comp, job["title"].lower(), job["location"].lower())]
    if copies > 1:
        risk += 20 + 5 * min(copies - 2, 4)
        why.append(("re-postat o dată" if copies == 2 else f"re-postat de {copies - 1} ori") + " (același titlu, link nou)")
    elif job["site"] == "ejobs":
        pass  # eJobs reactualizează ~98% din anunțuri zilnic: nu e semnal. Contează vârsta reală (mai jos).
    elif job.get("reposted"):
        risk += 20
        why.append("LinkedIn îl marchează ca re-postat")
    listed = days_between(job["first_seen"], job.get("last_seen", job["first_seen"]))
    if listed >= 45:
        risk += 25
        why.append(f"încă listat după {listed} zile de când îl urmărim")
    days = age_days(job)
    if days is not None and days > 60:
        risk += 30
        why.append(f"vechi de {days} zile")
    elif days is not None and days > 30:
        risk += 15
        why.append(f"vechi de {days} zile")
    if job.get("enriched") and len(job["description"]) < 500:
        risk += 10
        why.append("descriere foarte scurtă / vagă")
    if not job["company"] or comp.strip() in ("confidențial", "confidential", "confidentiala", "confidențială"):
        risk += 15
        why.append("firmă nespecificată")
    return min(risk, 100), why


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.I)
# Mobil RO (07xx xxx xxx, +40 7xx...) și fix (02xx/03xx xxx xxx); separatorii pot fi spațiu, punct, liniuță.
PHONE_RE = re.compile(r"(?<!\d)(?:\+?40|0040|0)[\s.-]?(?:7\d{2}|[23]\d{2})[\s.-]?\d{3}[\s.-]?\d{3}(?!\d)")
OWN_PHONE = profile_data.PERSON["phone"]


def contacts(job):
    """Emailuri și telefoane găsite în anunț, ca să poți scrie sau suna direct."""
    # Același anunț era scanat de 3 ori la o recalculare (~8 s din ~60). Rezultatul
    # depinde doar de text, deci îl ținem minte după text. Copie, ca nimeni să nu
    # modifice rezultatul păstrat.
    r = _contacts_text(job.get("description", "") + " " + job.get("emails", ""))
    return {"emails_found": list(r[0]), "phones": list(r[1])}


@functools.lru_cache(maxsize=50000)
def _contacts_text(text):
    emails = list(dict.fromkeys(e.strip(".").lower() for e in EMAIL_RE.findall(text)
                                if not e.lower().endswith((".png", ".jpg", ".gif"))))
    phones = []
    for p in PHONE_RE.findall(text):
        digits = re.sub(r"\D", "", p)
        local = "0" + digits[-9:]
        if digits[-9:] != OWN_PHONE and local not in phones:
            phones.append(local)
    return tuple(emails[:3]), tuple(phones[:3])
