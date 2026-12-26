"""Răspunsuri la întrebările tale despre un anunț, scoase DIN TEXTUL anunțului.

Nu e un chatbot și nu ghicește. Pentru fiecare întrebare face două lucruri:
  1. recunoaște subiectul (mod de lucru, oraș, salariu, ani, limbi, program) și caută
     în anunț frazele care vorbesc despre el, cu regulile aplicației, nu cu altele;
  2. dacă subiectul nu e unul cunoscut, caută frazele care conțin cuvintele întrebării.

Răspunsul vine mereu cu DOVADA: frazele din anunț pe baza cărora a fost dat. Dacă
anunțul nu spune nimic, răspunsul e „anunțul nu spune”, nu o presupunere. Întrebările
de judecată („merită?”, „cât de greu e?”) nu au răspuns în anunț: le spunem asta pe față
și arătăm ce găsim relevant, decizia rămâne a ta.
"""
import re
import unicodedata

import atsjobs
import calibrare
import signals


def _fara_diacritice(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _fraze(text):
    text = re.sub(r"\s+", " ", re.sub(r"[•●▪•]", ".", text or ""))
    bucati = re.split(r"(?<=[.!?;])\s+|\s{2,}", text)
    return [b.strip() for b in bucati if 15 <= len(b.strip()) <= 400]


def _cauta(fraze, tipar, maxim=3):
    return [f for f in fraze if tipar.search(f)][:maxim]


_HIBRID = re.compile(r"\b(hybrid|hibrid|days? (?:per|a) week (?:in|at) (?:the )?office"
                     r"|\d\s*(?:days?|zile)\s*(?:/|per|pe)\s*(?:week|saptam\w*|săptăm\w*)"
                     r"|office[- ]based|partially remote|flexible working)\b", re.I)
_BIROU = re.compile(r"\b(on[- ]?site|onsite|in[- ]office|la birou|la sediu|work from (?:the|our) office"
                    r"|office presence|fully office|100% office)\b", re.I)
_REMOTE_TOT = re.compile(r"\b(fully remote|full remote|100% remote|remote[- ]first|work from anywhere"
                         r"|work from home|wfh|lucru de acas\w*|de la distan\w*|telemunc\w*)\b", re.I)

_SALARIU = re.compile(r"(\b(salary|salariu|compensation|pay range|brut|net|gross|bonus)\b"
                      r"|\d[\d.,\s]*\s*(?:ron|lei|eur|euro|€|\$|usd|aud|gbp|£)\b|[€$£]\s*\d)", re.I)
_PROGRAM = re.compile(r"\b(full[- ]time|part[- ]time|norma|normă|program|shift|ture?|weekend"
                      r"|contract|fixed[- ]term|permanent|temporary|perioad\w* determinat\w*)\b", re.I)
_RELOCARE = re.compile(r"\b(relocat\w*|relocare|mutare|travel\w*|deplas\w*|commut\w*|naveta)\b", re.I)

SUBIECTE = [
    ("mod", re.compile(r"remote|hibrid|hybrid|on.?site|birou|acasa|office|wfh|distanta|sediu")),
    ("ani", re.compile(r"\bani\b|experien|vechime|years?|seniorit|nivel")),
    ("salariu", re.compile(r"salar|bani|plat|pay|castig|leaf|brut|\bnet\b|\bron\b|eur|lei")),
    ("limbi", re.compile(r"limb|engleza|germana|franceza|italiana|spaniola|olandeza|language")),
    ("program", re.compile(r"part.?time|full.?time|program|norma|ture|shift|weekend|contract|perman")),
    ("loc", re.compile(r"\bbuc|bucuresti|cluj|oras|unde\b|locat|relocar|mut\b|ma mut|navet|\bkm\b"
                       r"|tara|iasi|timisoara|brasov|oradea|sibiu|strainatate")),
]
_JUDECATA = re.compile(r"merit|cat de greu|e greu|greu|usor|sanse|ce zici|ar trebui|recomanzi|bun\b")

_STOP = set("""si sau ca de la in pe cu ce cum cat cate e este sunt sa se nu da am ai are au mai
foarte daca dar ori este acest aceasta asta ala aia unde cand care despre pentru prin din spre
un una unui unei the a an of to is are be or and for with what how does do it this that job
anunt anuntul postul post rol rolul firma firmei eu tu el ea ei imi iti lor lui nush stiu""".split())

# Câteva cuvinte românești cu perechea lor din anunțurile în engleză.
_SINONIME = {"echipa": "team", "client": "client", "clienti": "client", "calatorii": "travel",
             "masina": "car", "beneficii": "benefit", "asigurare": "insurance", "concediu": "leave",
             "certificare": "certif", "studii": "degree", "facultate": "degree", "permis": "licen",
             "manager": "manag", "raportez": "report", "sef": "report", "ture": "shift"}


def _mod(job, row, fraze, q):
    loc = job.get("location") or ""
    wm = (job.get("workmode") or (row or {}).get("workmode") or "").lower()
    hib, bir, rem = _cauta(fraze, _HIBRID), _cauta(fraze, _BIROU), _cauta(fraze, _REMOTE_TOT)
    eticheta_remote = bool(job.get("is_remote") or "remote" in wm or atsjobs._REMOTE.search(loc))
    if hib or "hybrid" in wm or re.search(r"hybrid|hibrid", loc, re.I):
        r = "Pare HIBRID, nu full remote." if "full" in q or "remote" in q else "Pare hibrid."
        dov = hib
    elif bir and not rem:
        r, dov = "Pare la BIROU (on-site), nu remote.", bir
    elif rem:
        r, dov = "Pare REMOTE: anunțul o spune explicit.", rem
    elif eticheta_remote:
        r = ("Site-ul îl etichetează remote (locația: „%s”), dar textul anunțului nu o spune "
             "explicit. Merită verificat la interviu sau în anunțul original." % loc)
        dov = _cauta(fraze, atsjobs._REMOTE)
    else:
        r = ("Anunțul nu spune nimic despre remote sau hibrid. Locația e „%s”, deci cel mai "
             "probabil e la birou acolo, dar e o deducție, nu o afirmație a anunțului." % (loc or "nescrisă"))
        dov = []
    return r, dov


_ORASE = {"bucuresti": ("bucurest", "bucharest"), "cluj": ("cluj",), "iasi": ("iasi",),
          "timisoara": ("timisoara",), "brasov": ("brasov",), "oradea": ("oradea",),
          "sibiu": ("sibiu",)}


def _loc(job, row, fraze, q):
    loc = job.get("location") or "nescrisă"
    niv = (row or {}).get("level_name") or ""
    r = "Locația din anunț: %s%s." % (loc, (" (în aplicație: %s)" % niv) if niv else "")
    tot = _fara_diacritice(loc + " " + (job.get("description") or ""))
    for oras, variante in _ORASE.items():
        if re.search(r"\b" + oras[:3], q) and oras[:3] in q:
            if any(v in tot for v in variante):
                r += " Anunțul pomenește %s." % oras.capitalize()
            else:
                r += " Anunțul nu pomenește %s." % oras.capitalize()
    tip = re.compile(r"\b(relocat\w*|relocare|commut\w*|located in|based in|bucure\w*|bucharest"
                     r"|cluj\w*|romania|iasi|timi\w*oara|bra\w*ov|oradea|sibiu)\b"
                     + (r"|\btravel\w*|\bdeplas\w*" if re.search(r"calator|deplas|travel", q) else ""),
                     re.I)
    return r, _cauta(fraze, tip)


def _salariu(job, row, fraze, q):
    s = job.get("salary") or (row or {}).get("salary") or ""
    dov = _cauta(fraze, _SALARIU)
    if s:
        return "Salariul afișat: %s." % s, dov
    if dov:
        return "Nu e un câmp de salariu, dar textul pomenește bani; vezi frazele de mai jos.", dov
    return "Anunțul nu spune salariul.", []


def _ani(job, row, fraze, q):
    a = calibrare.potrivire_ani(job)
    if not a:
        return "Anunțul nu cere un număr anume de ani.", []
    r = "Cere %d ani. %s" % (a["cerut"], a["cum_scrii"])
    tip = re.compile(r"\b%d\s*\+?\s*(?:-\s*\d+\s*)?(?:years?|yrs?|ani)\b" % a["cerut"], re.I)
    return r, _cauta(fraze, tip)


def _limbi(job, row, fraze, q):
    lim = signals.foreign_languages({"title": job.get("title") or "",
                                     "description": job.get("description") or "",
                                     "required_languages": job.get("required_languages")})
    tip = re.compile(r"\b(english|german|french|italian|spanish|dutch|engleză|engleza|germană"
                     r"|franceză|limba|language|fluent|native)\w*", re.I)
    if lim:
        return "Pe lângă engleză/română pare să ceară: %s." % ", ".join(lim), _cauta(fraze, tip)
    return "Nu pare să ceară altă limbă decât engleza/româna.", _cauta(fraze, tip)


def _program(job, row, fraze, q):
    dov = _cauta(fraze, _PROGRAM)
    return (("Ce spune anunțul despre program și contract:" if dov
             else "Anunțul nu spune nimic despre program sau tipul de contract."), dov)


_FUNCTII = {"mod": _mod, "loc": _loc, "salariu": _salariu, "ani": _ani,
            "limbi": _limbi, "program": _program}


def _cuvinte(fraze, q):
    cuv = [w for w in re.findall(r"[a-z0-9+#]{3,}", q) if w not in _STOP]
    cuv += [_SINONIME[w] for w in list(cuv) if w in _SINONIME]
    if not cuv:
        return []
    radacini = {w[:5] for w in cuv}
    scor = []
    for f in fraze:
        ff = _fara_diacritice(f)
        n = sum(1 for r in radacini if re.search(r"\b" + re.escape(r), ff))
        if n:
            scor.append((n, f))
    scor.sort(key=lambda x: -x[0])
    return [f for _, f in scor[:3]]


def raspunde(job, intrebare, row=None):
    """{raspuns, dovezi, subiecte, judecata}. `job` are title/description/location/…"""
    q = _fara_diacritice(intrebare)
    fraze = _fraze(job.get("description") or "")
    subiecte = [nume for nume, tip in SUBIECTE if tip.search(q)]
    parti, dovezi = [], []
    for s in subiecte:
        r, d = _FUNCTII[s](job, row, fraze, q)
        parti.append(r)
        dovezi += [x for x in d if x not in dovezi]
    judecata = bool(_JUDECATA.search(q))
    if not subiecte:
        dovezi = _cuvinte(fraze, q)
        if dovezi:
            parti.append("Nu e o întrebare pe care o recunosc, dar astea sunt frazele din anunț "
                         "care conțin cuvintele tale:")
        elif not fraze:
            parti.append("Anunțul n-are descriere salvată, deci n-am unde căuta. Deschide-l pe site.")
        else:
            parti.append("Anunțul nu pomenește nimic din ce întrebi.")
    if judecata:
        parti.insert(0 if not subiecte else len(parti), "Partea de judecată („merită?”, „e greu?”) n-are răspuns în textul anunțului; "
                     "decizia e a ta, eu îți arăt doar ce scrie.")
    return {"raspuns": " ".join(parti), "dovezi": dovezi[:4], "subiecte": subiecte,
            "judecata": judecata}
