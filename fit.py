"""Cât de bine se potrivește un anunț cu CV-urile tale, pe tot textul, nu doar pe titlu.

Metoda: TF-IDF + similaritate cosinus între anunț și fiecare CV (citit direct din PDF).
Cuvintele rare în anunțuri (ex. "payroll", "procurement") contează mai mult decât cele
comune ("team", "work"). Câștigă CV-ul cu potrivirea mai mare; el e cel recomandat.
"""
import math
from datetime import datetime
import re
from collections import Counter
from pathlib import Path

import config

STOP = set("""a an and are as at be been but by can for from has have in into is it its of on or our
that the their this to we will with you your they them who what which when where while all any each
other more most such than too very also may must should would could about above after again before
being both during few further here how just only own same so some then there these those through under
until up was were well work working team role job position company us new years year experience strong
good great excellent ability able looking join including based within across across per via etc
si sau cu de la in pe din pentru care este sunt mai un o al ale lui le ca fi ai vei vom noi nostru
noastra ne iti ti se nu""".split())

WORD = re.compile(r"[a-zăâîșțşţ][a-zăâîșțşţ+#.-]{2,}")


def tokens(text):
    words = [w.strip(".-") for w in WORD.findall((text or "").lower())]
    words = [w for w in words if len(w) > 2 and w not in STOP]
    # perechi de cuvinte: "supplier management", "root cause", "customer success"
    return words + [a + " " + b for a, b in zip(words, words[1:])]


_cv_cache = {}
CV_PROBLEMS = []        # ce CV nu s-a putut citi și de ce — îl arătăm în aplicație


def _find_cv(name):
    """Găsește fișierul CV-ului chiar dacă l-ai redenumit cu spații în loc de underscore.

    Căutăm în ordine: numele exact din config, apoi orice PDF din același folder (sau din
    cv/ din proiect) al cărui nume, ignorând spațiile/underscore-urile și majusculele,
    e identic. Un CV redenumit nu trebuie să rupă punctarea în tăcere.
    """
    want = re.sub(r"[\s_]+", "", name.lower())
    for folder in (Path(config.CV_DIR), Path(__file__).parent / "cv"):
        if not folder.is_dir():
            continue
        exact = folder / name
        if exact.exists():
            return exact
        for p in folder.glob("*.pdf"):
            if re.sub(r"[\s_]+", "", p.name.lower()) == want:
                return p
    return None


def cv_texts():
    """Textul CV-urilor, citit o singură dată din PDF. Ce nu se poate citi ajunge în
    CV_PROBLEMS, ca să apară în aplicație în loc să strice scorurile pe tăcute."""
    if not _cv_cache:
        from pypdf import PdfReader
        for key, cv in config.CVS.items():
            path = _find_cv(cv["file"])
            if path is None:
                _cv_cache[key] = ""
                CV_PROBLEMS.append(f"{cv['file']}: nu l-am găsit în {config.CV_DIR}")
                continue
            try:
                text = " ".join(p.extract_text() or "" for p in PdfReader(path).pages)
            except Exception as e:
                text = ""
                CV_PROBLEMS.append(f"{path.name}: nu l-am putut citi ({e})")
            if len(text.strip()) < 200:
                CV_PROBLEMS.append(f"{path.name}: PDF-ul nu conține text "
                                   f"({len(text.strip())} caractere). E scanat ca imagine?")
            _cv_cache[key] = text
        if CV_PROBLEMS:
            print("ATENȚIE — CV-uri cu probleme (scorurile ies greșit fără ele):", flush=True)
            for p in CV_PROBLEMS:
                print("   " + p, flush=True)
    return _cv_cache


class Matcher:
    """Construit o dată pe tot setul de anunțuri (pentru IDF), apoi punctează fiecare anunț."""

    def __init__(self, jobs):
        docs = [set(tokens(self._job_text(j))) for j in jobs]
        n = max(len(docs), 1)
        df = Counter(t for d in docs for t in d)
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}
        self.default_idf = math.log(n + 1) + 1
        self.cvs = {k: self._vec(tokens(t)) for k, t in cv_texts().items()}
        # Vectorul fiecărui anunț se calculează o singură dată: aici, pentru scalare, și
        # rezultatul comparației se păstrează pentru match(). Înainte se calcula de două ori
        # pe anunț (~10 s din cele ~60 ale unei recalculări). Cheia e textul anunțului,
        # deci un anunț schimbat între timp se calculează din nou, la fel ca înainte.
        self._rez = {}
        for j in jobs:
            self._rez[self._job_text(j)] = self._compara(self._job_vec(j))
        sims = sorted(self._rez[self._job_text(j)][0] for j in jobs) or [0.0]
        # scalăm față de anunțurile cele mai potrivite din bază (percentila 95), nu față de 1.0
        self.top = max(sims[int(len(sims) * 0.95) - 1] if len(sims) > 1 else sims[0], 0.05)

    @staticmethod
    def _job_text(j):
        return (j["title"] + " ") * 3 + j.get("description", "")   # titlul cântărește mai mult

    def _vec(self, toks):
        tf = Counter(toks)
        v = {t: (1 + math.log(c)) * self.idf.get(t, self.default_idf) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def _job_vec(self, j):
        return self._vec(tokens(self._job_text(j)))

    @staticmethod
    def _cos(a, b):
        if len(a) > len(b):
            a, b = b, a
        return sum(x * b.get(t, 0.0) for t, x in a.items())

    def _compara(self, jv):
        """(similitudinea brută maximă, CV-ul cel mai apropiat, primii 5 termeni comuni).
        Maximul e același ca în scalarea veche: max peste toate CV-urile."""
        best_key, best, mx = next(iter(self.cvs), config.CV_IMPLICIT), 0.0, None
        for key, cv in self.cvs.items():
            s = self._cos(jv, cv)
            mx = s if mx is None else max(mx, s)
            if s > best:
                best_key, best = key, s
        shared = sorted(((jv[t] * self.cvs[best_key][t], t) for t in jv if t in self.cvs[best_key] and " " not in t),
                        reverse=True)
        return (mx if mx is not None else 0.0), best, best_key, [t for _, t in shared[:5]]

    def match(self, job):
        """(potrivire 0-1 față de cele mai bune anunțuri, cheia CV-ului recomandat, termeni comuni)."""
        r = self._rez.get(self._job_text(job)) or self._compara(self._job_vec(job))
        _, best, best_key, shared = r
        return min(best / self.top, 1.0), best_key, shared


_matcher = {"m": None}


def build(jobs):
    learn_title_words(jobs)
    _matcher["m"] = Matcher(jobs)
    return _matcher["m"]


def get():
    return _matcher["m"]


# ---------- analiza unui anunț: ce ai, ce lipsește, verdict ----------

# Competențe și unelte care apar des în anunțuri. Le căutăm în anunț și apoi în CV-uri.
SKILL_VOCAB = [
    # unelte
    "sql", "excel", "power bi", "tableau", "sap", "salesforce", "hubspot", "zendesk", "servicenow", "jira",
    "confluence", "erp", "crm", "microsoft 365", "office 365", "google workspace", "sharepoint", "python",
    "workday", "oracle", "netsuite", "dynamics", "quickbooks", "asana", "trello", "ticketing",
    # operațiuni, finanțe, achiziții
    "procurement", "purchasing", "sourcing", "supplier", "vendor", "contract", "negotiation", "budget",
    "forecasting", "payroll", "invoicing", "billing", "accounts payable", "accounts receivable",
    "reconciliation", "financial reporting", "reporting", "kpi", "inventory", "logistics", "warehouse",
    "shipping", "supply chain", "order management", "pricing", "e-commerce", "market analysis",
    # clienți și suport
    "customer service", "customer support", "customer success", "account management", "onboarding",
    "implementation", "training", "stakeholder", "sla", "root cause", "troubleshooting", "technical support",
    "escalation", "qa", "testing", "documentation",
    # oameni și administrativ
    "recruitment", "hiring", "employee relations", "policy", "compliance", "gdpr", "facilities",
    "office management", "event", "travel", "calendar", "scheduling", "executive support", "board",
    "presentations", "team leadership", "mentoring", "performance", "process improvement",
    "project management", "change management", "agile", "scrum", "lean", "six sigma", "data analysis",
    "data entry", "b2b", "saas", "real estate", "property management", "iot", "manufacturing",
]


def total_ani():
    """Anii de experiență: suma rolurilor din profile_data.EXPERIENCE."""
    return round(sum(ani for _, ani, _ in my_titles()), 1)


# Același lucru spus altfel în CV: dacă anunțul cere cheia și CV-ul are unul din sinonime, o ai.
SYNONYMS = {
    "billing": ["invoicing", "invoice"], "purchasing": ["procurement"], "sourcing": ["procurement", "supplier"],
    "vendor": ["supplier"], "supplier": ["vendor"], "implementation": ["rollout", "patches", "storefront"],
    "supply chain": ["logistics", "warehouse", "shipments"], "customer support": ["end users", "support teams"],
    "technical support": ["end users", "support teams", "issue resolution"], "troubleshooting": ["diagnose", "root-cause"],
    "root cause": ["root-cause"], "process improvement": ["rebuilt", "standardized", "workflow efficiency"],
    "hiring": ["recruited", "recruitment"], "recruitment": ["recruited", "hiring"], "team leadership": ["led the", "mentored"],
    "people management": ["led the", "performance evaluations"], "calendar": ["diary"], "scheduling": ["diary", "calendar"],
    "executive support": ["executive assistant"], "presentations": ["presentation"], "reporting": ["reports"],
    "contract": ["contracts", "agreements"], "negotiation": ["negotiat"], "stakeholder": ["stakeholders", "c-level"],
    "accounts payable": ["vendor payments"], "event": ["events"], "travel": ["travel"],
    "excel": ["microsoft 365"], "office 365": ["microsoft 365"], "customer service": ["end users", "customer satisfaction"],
    "account management": ["account manager"], "training": ["training sessions", "software adoption"],
}

_YEARS = re.compile(r"(?<![\d.])(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years|yrs|ani)\b", re.I)


def _has(term, text):
    return re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", text) is not None


def analyze(job, languages=()):
    """Ce cere anunțul și cât acoperă CV-ul. Întoarce un dict pentru dialogul "Pregătește aplicarea"."""
    text = (job["title"] + " " + job.get("description", "")).lower()
    cv = " ".join(cv_texts().values()).lower()
    asked = [t for t in SKILL_VOCAB if _has(t, text)]
    have = [t for t in asked if _has(t, cv) or any(s in cv for s in SYNONYMS.get(t, []))]
    missing = [t for t in asked if t not in have]
    years = [int(y) for y in _YEARS.findall(text) if 0 < int(y) <= 20]
    need_years = max(years) if years else None
    coverage = round(100 * len(have) / len(asked)) if asked else None

    blockers, notes = [], []
    if languages:
        blockers.append("cere " + ", ".join(languages))
    if need_years and need_years > total_ani():
        blockers.append(f"cere {need_years}+ ani de experiență (tu ai {total_ani()})")
    elif need_years and need_years >= 4:
        notes.append(f"cere {need_years}+ ani: verifică dacă e în domeniul exact al rolului")
    if re.search(r"\b(degree|bachelor|licen[țt]ă)\b[^.]{0,60}\b(finance|accounting|economics|business|computer science|engineering)\b", text):
        notes.append("cere studii într-un domeniu anume: verifică dacă ale tale se potrivesc, altfel pune accent pe experiență")

    if blockers or (coverage is not None and coverage < 35):
        verdict = ("skip", "Probabil nu merită: " + "; ".join(blockers or [f"acoperi doar {coverage}% din ce cere"]))
    elif coverage is None or coverage >= 60:
        verdict = ("go", "Aplică acum: acoperi bine ce cere anunțul")
    else:
        verdict = ("explain", f"Aplică, dar explică ce lipsește (acoperi {coverage}%)")
    return {"asked": asked, "have": have, "missing": missing, "coverage": coverage,
            "need_years": need_years, "blockers": blockers, "notes": notes, "verdict": verdict}


def build_prompt(job, analysis, cv_key, cv_name):
    """Promptul pe care îl lipești în claude.ai ca să primești kitul de aplicare."""
    cv = cv_texts().get(cv_key, "")
    ro = bool(re.search(r"\b(și|pentru|cerințe|responsabilități|oferim|experiență)\b", job.get("description", "").lower()))
    lang = "română" if ro else "engleză"
    miss = ", ".join(analysis["missing"]) or "nimic evident"
    import profile_data
    return f"""Ajută-mă să aplic la acest job. Sunt {profile_data.PERSON["full_name"]}, din {config.HOME_CITY}.

REGULI
- Folosește DOAR fapte din CV-ul de mai jos. Nu inventa experiență, cifre, unelte sau certificări.
- Scrie natural, ca un om, nu ca un AI: fără clișee ("passionate", "dynamic", "I am excited to"), fără superlative goale.
- Textele pentru angajator le scrii în {lang} (limba anunțului). Explicațiile pentru mine, în română.
- Unde îmi lipsește ceva ({miss}), nu mă prezenta ca expert; arată experiența cea mai apropiată și că învăț repede, cu un exemplu concret din CV.

CE VREAU (cu titluri clare, în ordinea asta)
1. Verdict sincer (2-3 rânduri, în română): merită să aplic? Ce m-ar putea respinge?
2. Paragraf de deschidere adaptat (3-4 rânduri), pentru începutul CV-ului / profilul LinkedIn / câmpul "summary".
3. Scrisoare de intenție scurtă (max 180 de cuvinte), legată direct de 2-3 cerințe din anunț.
4. Mesaj pentru recruiter pe LinkedIn (max 300 de caractere).
5. Răspunsuri la 5 întrebări probabile de screening pentru acest rol (inclusiv "De ce pleci de la jobul actual?" și "De ce ai avut joburi scurte după 2024?" - răspuns onest, pozitiv, scurt).
6. 3 povești pentru interviu în format STAR, construite doar din CV, potrivite cu cerințele anunțului.
7. Ce cuvinte cheie din anunț să mă asigur că apar în CV (pentru filtrele ATS), dacă sunt adevărate pentru mine.

ANALIZA AUTOMATĂ (din aplicația mea, poate greși)
- Acopăr {analysis['coverage'] if analysis['coverage'] is not None else '?'}% din competențele detectate în anunț.
- Am: {", ".join(analysis['have']) or '-'}
- Îmi lipsesc: {miss}
- Ani ceruți: {analysis['need_years'] or 'nespecificat'} (eu am ~{total_ani()})
{chr(10).join('- ' + n for n in analysis['blockers'] + analysis['notes'])}

ANUNȚUL
Titlu: {job['title']}
Firma: {job.get('company', '')}
Locație: {job.get('location', '')}
Link: {job['url']}

{job.get('description', '')[:7000]}

CV-UL MEU ({cv_name})
{cv}
"""


# ---------- termeni de căutare scoși din CV-uri ----------
# Pentru EMEA și global remote nu se poate mătura (19.000-29.000 de anunțuri pe zi, peste
# plafonul LinkedIn de 975). Acolo căutăm cu cuvinte — dar nu cu cele imaginate de mine.
# Luăm titlurile REALE din anunțurile deja strânse, le punctăm față de CV-uri cu același
# motor care punctează anunțurile, și căutăm cu cele mai potrivite. Dacă piața inventează
# un titlu nou care i se potrivește, intră singur în listă la următoarea rulare.
def _cuvinte_proprii():
    """Numele tău și firmele tale, ca să nu ajungă termeni de căutare."""
    import profile_data as p
    cuv = [p.PERSON["first_name"], p.PERSON["last_name"]] + [e["company"].split()[0] for e in p.EXPERIENCE]
    return "".join(re.escape(c.lower()) + "|" for c in cuv if c)


_TERM_NOISE = re.compile(
    r"\b(" + _cuvinte_proprii() + r"intern|internship|trainee|student|stagiar)\b")

# Cât de departe de cel mai bun titlu mai merită căutat. Cosinusul titlu-CV e mic în
# valoare absolută (un titlu de 3 cuvinte față de un CV întreg), deci pragul e RELATIV
# la vârf, nu un număr fix: dacă mâine CV-urile se schimbă, pragul se mută singur.
# 0,35 e ales din date, nu din simetrie: la 0,50 rămân 11 termeni și pierdem „payroll
# specialist" și „team assistant"; la 0,25 intră „store manager" și „applied ai engineer".
PRAG_TERMEN = 0.35
# Curățăm titlul de tot ce nu e rolul: paranteze, coduri de gen, ce vine după separator.
_TITLE_CLEAN = re.compile(
    r"[(\[].*?[)\]]|\s[-–—|:]\s.*$|,.*$|\b(m/f/d|h/f|w/m/d|f/m/d|remote|hybrid|onsite|on-site|"
    r"full[- ]?time|part[- ]?time|contract|freelance|internship|fluent|native)\b", re.I)
_SENIORITY = re.compile(
    r"\b(senior|junior|sr|jr|lead|principal|staff|entry[- ]level|mid|graduate|global|"
    r"international|new|experienced)\b")


def normalize_title(t):
    """'Senior Account Manager (m/f/d) - Remote, Berlin' -> 'account manager'."""
    t = _TITLE_CLEAN.sub(" ", (t or "").lower())
    t = _SENIORITY.sub(" ", t)
    t = re.sub(r"[^a-zăâîșț& ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip(" .-&")


def cv_search_terms(jobs, n=16, min_count=3):
    """Titlurile de job cele mai apropiate de CV-urile lui, gata de folosit ca termeni de căutare.

    `min_count`: un titlu trebuie să apară de cel puțin atâtea ori în bază, altfel e o
    invenție a unei singure firme, nu un termen după care are rost să cauți.
    Domeniile în care CV-ul nu are nimic (programare, medical, HoReCa...) sunt scoase:
    cuvinte ca "systems" sau "technical" apar și în CV-ul lui, dar un software engineer
    tot nu e un job la care poate aplica.
    """
    m = Matcher(jobs)
    other = [re.compile(p) for p in config.OTHER_FIELDS.values()]
    groups = {}
    for j in jobs:
        t = normalize_title(j.get("title"))
        if not (4 < len(t) < 40) or not (2 <= len(t.split()) <= 4):
            continue
        if _TERM_NOISE.search(t) or any(r.search(t) for r in other):
            continue
        if any(x.lower() in t for x in config.EXCLUDE_TITLE):
            continue
        groups.setdefault(t, []).append(j)
    scored = []
    for title, js in groups.items():
        if len(js) < min_count:
            continue
        # punctăm titlul singur, fără descriere: căutarea se face tot pe titlu
        v = m._vec(tokens((title + " ") * 3))
        scored.append((max(m._cos(v, cv) for cv in m.cvs.values()), len(js), title))
    scored.sort(reverse=True)
    if not scored:
        return []
    # Taiem dupa SCOR, nu dupa numar. `n` ramane doar plafon.
    #
    # Lista era taiata la al n-lea termen, oricat de prost ar fi fost. Scorurile cad de la
    # 0,050 la ZERO exact pe locul 29 — iar codul mergea linistit mai departe, luand inca
    # 30 de termeni cu scor 0,000, ordonati dupa nimic. Asa au intrat in cautarile tale
    # „scrum master", „penetration tester", „vopsitor industrial" si „muncitor necalificat
    # la asamblarea". Nu erau potriviri slabe; erau zerouri.
    prag = scored[0][0] * PRAG_TERMEN
    out = []
    for s, _, title in scored:
        if s < prag:
            break
        # Nu cautam de doua ori acelasi lucru — dar „acelasi lucru" inseamna o expresie
        # care o contine pe cealalta („executive assistant" / „executive assistant to
        # ceo"), nu orice titlu care imparte UN cuvant.
        #
        # Regula veche interzicea orice cuvant deja folosit. Dupa „technical account
        # manager" erau blocate automat „office manager" (0,030, in 122 de anunturi),
        # „assistant manager" (0,044), „account manager"
        # (0,027), „administrative assistant" (0,023). In locul lor intrau, cu scoruri de
        # 3-6 ori mai mici, „software architect" (0,008) si „systems administrator"
        # (0,007). O regula pusa ca sa nu cautam degeaba arunca exact potrivirile bune si
        # umple lista cu meserii straine.
        if any(title in o or o in title for o in out):
            continue
        out.append(title)
        if len(out) >= n:
            break
    return out

# ---------- potrivirea titlului cu rolurile tale ----------
# Cuvintele care chiar definesc un rol. Restul ("senior", "global", "specialist") sunt
# decor: apar peste tot si nu spun nimic despre potrivire.
_TITLE_FILLER = re.compile(
    r"\b(senior|junior|sr|jr|lead|principal|staff|entry|level|mid|graduate|global|"
    r"international|new|experienced|specialist|officer|professional|consultant|"
    r"with|and|for|the|to|of|in|at|m|f|d|w|h)\b")


def _title_words(t):
    t = _TITLE_CLEAN.sub(" ", (t or "").lower())
    t = _TITLE_FILLER.sub(" ", t)
    return {w for w in re.findall(r"[a-zăâîșț]{3,}", t)}


_title_idf = {"v": {}, "default": 1.0}


def learn_title_words(jobs):
    """Cât de rar e fiecare cuvânt în titlurile din bază. Rar = informativ."""
    df = Counter()
    for j in jobs:
        for w in _title_words(j.get("title")):
            df[w] += 1
    n = max(len(jobs), 1)
    _title_idf["v"] = {w: math.log(n / (c + 1)) for w, c in df.items()}
    _title_idf["default"] = math.log(n)


def _word_weight(w):
    """Greutatea unui cuvânt din titlu: între 0,15 (foarte generic) și 1 (foarte specific)."""
    idf = _title_idf["v"].get(w, _title_idf["default"])
    hi = _title_idf["default"] or 1.0
    return max(0.15, min(1.0, idf / hi))


_my_titles = {"v": None}


def my_titles():
    """Titlurile rolurilor tale, ca seturi de cuvinte, plus de câți ani le-ai făcut."""
    if _my_titles["v"] is None:
        import profile_data
        out = []
        for e in profile_data.EXPERIENCE:
            # Cuvinte din titlurile tale care NU ridică scorul titlului (ex: „Business
            # Development” dintr-un titlu urcă anunțurile de vânzări cu până la 25 p).
            w = _title_words(e.get("title")) - set(getattr(config, "TITLE_WORDS_NOT_MINE", ()))
            if not w:
                continue
            ani = _years(e.get("start"), e.get("end"), e.get("current"))
            out.append((w, ani, e.get("title", "")))
        _my_titles["v"] = out
    return _my_titles["v"]


def _years(start, end, current):
    """Durata rolului în ani (minim 0.25). Un rol de 5 ani cântărește mai mult decât unul de 3 luni."""
    def parse(x):
        m = re.match(r"(\d{1,2})/(\d{4})", str(x or ""))
        if m:
            return int(m.group(2)) + int(m.group(1)) / 12
        m = re.match(r"(\d{4})", str(x or ""))
        return int(m.group(1)) if m else None
    a = parse(start)
    b = datetime.now().year + datetime.now().month / 12 if current or not end else parse(end)
    if a is None or b is None:
        return 1.0
    return max(0.25, round(b - a, 2))


def title_fit(job_title):
    """(0-1, explicație) — cât de aproape e titlul anunțului de ce ai făcut tu.

    Numărăm pe cuvinte, nu pe rol: fiecare cuvânt din titlul anunțului primește cea mai
    bună „greutate” dintre rolurile tale care îl conțin. Așa „Office Assistant” iese
    aproape de maxim — „office” îl ai din Office Manager (4 ani), „assistant” din
    Executive Assistant — chiar dacă niciun rol al tău nu se numește exact așa.

    Funcționează fără descriere, adică în 3 cazuri din 4.
    """
    jw = _title_words(job_title)
    if not jw:
        return 0.0, ""
    per_word, sources = {}, {}
    for words, ani, label in my_titles():
        # Experiența lungă contează, dar cu randament descrescător: 5 ani ≠ de 20 de ori 3 luni.
        weight = min(1.0, 0.55 + 0.15 * min(ani, 5))
        for w in jw & words:
            if weight > per_word.get(w, 0):
                per_word[w] = weight
                sources[w] = (label, ani)
    if not per_word:
        return 0.0, ""
    # Fiecare cuvânt contează cât e de specific: "manager" aproape deloc, "office" mult.
    tot = sum(_word_weight(w) for w in jw) or 1.0
    score = sum(_word_weight(w) * v for w, v in per_word.items()) / tot
    # Un titlu format doar din cuvinte generice nu spune mare lucru, oricat de bine
    # s-ar "potrivi": un anunt intitulat doar "MANAGER" nu e dovada ca ti se potriveste.
    # Pragul 0,6 inseamna ca doua cuvinte obisnuite sau unul specific ajung la maxim.
    score *= min(1.0, tot / 0.6)
    # Explicăm cu rolul cel mai relevant, cel care acoperă cele mai multe cuvinte.
    best = {}
    for w, (label, ani) in sources.items():
        best.setdefault(label, [0, ani])
        best[label][0] += 1
    # Câte cuvinte acoperă, apoi câți ani: "Office Manager (4 ani)" spune mai mult
    # decât "Assistant Manager (1 an)" când amândouă acoperă un singur cuvânt.
    label, (_, ani) = max(best.items(), key=lambda kv: (kv[1][0], kv[1][1]))
    durata = ("1 an" if round(ani) == 1 else f"{ani:.0f} ani") if ani >= 1 else f"{round(ani * 12)} luni"
    altele = len(best) - 1
    why = f"ai fost {label}, {durata}" + (f" și încă {altele} rol similar" if altele == 1
                                           else f" și încă {altele} roluri similare" if altele > 1 else "")
    return round(min(score, 1.0), 3), why
