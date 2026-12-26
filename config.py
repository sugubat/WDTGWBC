"""Ce caută sistemul și cum decide ce e relevant pentru tine."""

from pathlib import Path

import profile_data

# Versiunea aplicației, afișată în header. O urci manual când schimbi ceva de fond.
VERSION = "2.7"

# Ce titluri caută, pe fiecare "pistă" de carieră, și ce CV se trimite.
# Numele pistelor sunt ale tale: le poți schimba, șterge sau adăuga. Fiecare arată spre un CV
# din CVS. Cu "searches" gol, orașul tău se caută tot, iar termenii se scot din CV; eJobs,
# peviitor, OLX și BestJobs caută însă DOAR cu titlurile scrise aici.
TRACKS = {
    "Rolul principal": {
        "cv": "CV_1.pdf",
        "searches": [],          # ex: ["contabil", "accountant"]
        "title_keywords": [],    # ex: ["contabil", "accountant", "financiar"]
    },
    "Rolul secundar": {
        "cv": "CV_2.pdf",
        "searches": [],
        "title_keywords": [],
    },
}

# Căutări largi: roluri pe care le poți face după CV, căutate doar acasă (plus eJobs și peviitor),
# ca rularea să nu dureze prea mult. Ce e relevant decide apoi potrivirea cu CV-ul, nu titlul.
BROAD_SEARCHES = {
    # "Rolul principal": ["alt titlu apropiat"],
}

# CV-urile tale: aplicația le servește ca să le deschizi/atașezi și ține minte ce ai trimis.
CV_DIR = str(Path(__file__).parent / "cv")   # CV-urile stau în folderul proiectului
CVS = {
    "cv1": {"name": "CV principal", "file": "CV_1.pdf"},
    "cv2": {"name": "CV secundar", "file": "CV_2.pdf"},     # ai un singur CV? șterge rândul și „Rolul secundar”
}
# Ce folosește aplicația când nu știe pista sau CV-ul: primele din listă.
PISTA_IMPLICITA = next(iter(TRACKS))
CV_IMPLICIT = next(iter(CVS))

# Familii de roluri pe care le poate face după CV, chiar dacă titlul nu e cel "clasic".
# Regex pe titlul în litere mici (engleză + română).
ROLE_FAMILIES = {
    "operațiuni / administrativ": r"operat|office|administrat|\badmin\b|back[- ]?office|front[- ]?office|facilit|business support",
    "coordonare": r"coordinat|coordonator|project (assistant|coordinator|support)|planner|planning|scheduler",
    "asistent / executive": r"assistant|asistent|secretar|receptio|recepție|receptie|personal assistant|chief of staff",
    "achiziții / furnizori": r"procure|purchas|buyer|achizit|sourcing|vendor|supplier|category",
    "supply chain / comenzi": r"supply|logistic|order (processing|management|desk|administrat)|inventory|stock|expedit|import|export",
    "clienți / suport": r"customer|client|support|service desk|helpdesk|help desk|success|onboarding|implementation|relatii cu clientii|relații cu clienții",
    "cont / vânzări B2B": r"account (manager|coordinator|executive|specialist)|key account|b2b",
    "HR / recrutare": r"\bhr\b|human resources|resurse umane|recruit|recrut|talent|people|payroll|salariz",
    "finanțe operaționale": r"billing|invoic|factur|accounts (payable|receivable)|credit control|contabil primar|economist",
    "date / raportare": r"data entry|reporting|report specialist|business analyst|requirements|qa tester|quality assurance",
    # O listă de familii care nu-ți cuprinde rolul cel mai bine
    # punctat dă un prag greșit, pentru că pragul se calculează acum pe familii.
    "produs": r"product (manager|owner|lead|specialist)|manager de produs|product marketing",
    # Fără ea, rolurile de project management ies fără familie
    # („Freelance Project Manager”), iar calibrarea le pune deoparte ca rol străin. Stă
    # ULTIMA: ce prindea deja altă familie („Project Manager Operations” la operațiuni,
    # „Project Coordinator” la coordonare) rămâne acolo. „Product” nu intră aici.
    "project management": r"project (manager|management|lead|leader|director|officer)|program(me)? manager|\bpmo\b|manager (de )?proiect|coordonator (de )?proiect|delivery manager",
    # Automatizare, mobilitate, biotech. Stau la final, ca să nu fure
    # anunțuri de la familiile vechi.
    "automatizare / procese": r"process (improvement|excellence|analyst|specialist|owner|automation|manager|coordinator)|business process|continuous improvement|operational excellence|\brpa\b|automation (specialist|analyst|consultant|coordinator|expert)|power (platform|automate|apps)|sharepoint|microsoft 365 (specialist|administrator)|business systems|systems analyst|low[- ]?code|no[- ]?code|\bai (operations|automation)",
    "mobilitate / imigrare": r"global mobility|mobility (specialist|coordinator|consultant|advisor|partner|manager)|immigration|imigr|work permit|permis(e)? de munc|\bvisa\b|\bviz[ae]\b|relocation (specialist|coordinator|consultant|manager)|\bexpat",
    "biotech / agri": r"biotech|biotehnolog|\blaborator|laboratory|food safety|siguran[țt]a aliment|quality control|controlul calit|haccp|agribusiness|agronom|zootehn|\bferm[ăa]\b",
}
# Domenii în care CV-ul nu are nimic: scad mult scorul (titlul decide).
OTHER_FIELDS = {
    # "medical": r"nurse|asistent medical|medic|doctor|farmacist",
    # "transport": r"driver|șofer|sofer|curier|courier",
}

# Cuvinte din descriere care arată potrivire cu experiența ta (bonus la scor).
# Se iau din profile_data.SKILLS.
SKILL_KEYWORDS = [s.lower() for s in profile_data.SKILLS]

# ---------------------------------------------------------------- unde stai
# Orașul tău. De aici îl iau punctarea, nivelele de apropiere și textele de mail,
# ca să nu fie scris prin cod. Dacă te muți, schimbi doar aici.
HOME_CITY = "Orașul tău"       # ex: "Timișoara"
HOME_REGION = "(completează)"            # județul / regiunea, cum apare pe LinkedIn
HOME_COUNTRY = "Romania"
# Cum scrie LinkedIn locația: folosit de sweep.py pentru măturare.
HOME_CITY_FULL = f"{HOME_CITY}, {HOME_REGION}, {HOME_COUNTRY}"
HOME_REGION_FULL = f"{HOME_REGION} County, {HOME_COUNTRY}"
def _variante(nume):
    """„Târgu Mureș” -> cu și fără diacritice, cu cratimă și cu spațiu."""
    import unicodedata
    n = nume.lower()
    simplu = "".join(c for c in unicodedata.normalize("NFKD", n) if not unicodedata.combining(c))
    return sorted({n, simplu, simplu.replace("-", " "), simplu.replace(" ", "-")})


# Variante scrise diferit ale aceluiași oraș (fără diacritice, prescurtat).
HOME_CITY_ALIASES = _variante(HOME_CITY)     # adaugă altele cu: + ["alt nume"]
HOME_REGION_ALIASES = _variante(HOME_REGION)

# Unde caută: (locație, doar remote?)
# (nivel, locație, doar remote?) — nivelul decide ce se caută când bifezi zonele
# în tab-ul „Caută”. Vezi sweep.LEVEL_NAMES pentru ce înseamnă fiecare.
LOCATIONS = [
    (1, HOME_CITY_FULL, False),        # hibrid / on-site, acasă
    (3, HOME_COUNTRY, True),           # remote din țară
    (4, "European Union", True),       # remote UE
]

# Nivelele 4 si 5: prea multe anunturi ca sa le maturi (19.000-29.000 pe zi), asa ca aici
# cautam cu termeni. Termenii NU sunt scrisi de mana: fit.cv_search_terms ii scoate din
# titlurile reale ale anunturilor deja strinse, ordonate dupa potrivirea cu CV-urile.
CV_SEARCH_LOCATIONS = [
    (4, "European Union"),
    (5, "Worldwide"),
]
CV_SEARCH_TERMS = 16        # cite titluri folosim in zonele indepartate (nivel 4-5)
# Cite titluri scoase din CV adaugam la zonele apropiate (orașul tău, Romania). Mai multe decit
# la zonele indepartate: aici cautarile sunt ieftine ca relevanta - orice gaseste e un job
# la care chiar poti ajunge - iar faza pe orașul tău ruleaza prima, deci nu fura din bugetul ei.
CV_TERMS_APROAPE = 25
CV_SEARCH_RESULTS = 25      # rezultate per termen per zona

SITES = ["linkedin", "indeed"]
# Ritmul care aduce rezultate (~10-15 aplicări bune pe săptămână
# plus contact direct cu oameni din firme). Tab-ul "Azi" îți arată cât mai ai.
DAILY_APPLY_GOAL = 3
DAILY_OUTREACH_GOAL = 2
TODAY_QUEUE_SIZE = 10
HOURS_OLD = 720        # ultimele 30 de zile (vechimea apare în dashboard, poți sorta după ea)
RESULTS_PER_SEARCH = 25
ENRICH_MIN_SCORE = 40   # citește pagina completă doar pentru anunțurile peste acest scor
ENRICH_LIMIT = 400      # maxim pe rulare (~1,5s fiecare = ~10 min din bugetul de 30)
# Review-uri angajator (undelucram.ro): sub REVIEW_BAD scade scorul cu 15, peste REVIEW_GOOD crește cu 5.
# Contează doar firmele cu cel puțin REVIEW_MIN_COUNT evaluări (altfel o notă poate fi de la 2 oameni).
REVIEW_BAD = 3.0
REVIEW_GOOD = 4.0
REVIEW_MIN_COUNT = 20
# Orașul în care ai lucra on-site, dar numai dacă nu e nimic mai aproape. Primește
# nivelul 8: după tot ce e remote, înaintea lui „orice alt oraș” (9). Fără asta ar cădea
# în aceeași grămadă cu orașele în care oricum nu te-ai muta, și n-ai putea să-l alegi
# separat. Lasă FALLBACK_CITY gol dacă toate celelalte orașe îți sunt la fel.
FALLBACK_CITY = ""              # ex: "București"
FALLBACK_CITY_ALIASES = []

# Peste câte zile un anunț e considerat mort. Nu-l ascunde, dar îi scade scorul:
# anunțurile vechi de luni de zile sunt fie ocupate, fie uitate pe site.
STALE_AFTER_DAYS = 120
STALE_PENALTY = 30

LANGUAGE_PENALTY = 40   # cât scade scorul când anunțul cere o limbă străină (germană, franceză...)

# Ce NU vrei. Comparația ignoră majusculele și prinde și bucăți de cuvânt ("intern" prinde "internship").
# Ascunse complet: de exemplu roluri pentru studenți, dacă ai deja experiență.
EXCLUDE_TITLE = []      # ex: ["intern", "trainee", "stagiar", "practică"]
# -25 de puncte, dar rămân vizibile: posturi peste nivelul tău
# și ture, pe care le poți lua în calcul doar dacă restul e foarte bun.
PENALTY_TITLE = []      # ex: ["senior", "principal", "night"]
# -15 de puncte dacă apare în descriere: vânzare pe comision, apeluri la rece, ture de noapte.
PENALTY_TEXT = ["commission only", "commission-based", "doar comision", "cold calling", "cold-calling",
                "door to door", "door-to-door", "night shift", "ture de noapte", "tura de noapte",
                "rotating shifts", "lucru în ture", "lucru in ture"]

# BestJobs blochează și el scripturile, așa că apare doar ca link-uri în dashboard.
BESTJOBS_SEARCHES = [t for p in TRACKS.values() for t in p["searches"]]

# Căutări OLX (OLX blochează scripturile, așa că apar ca link-uri în dashboard).
# Site-uri unde te uiți la TOT ce apare, indiferent de scor.
#
# OLX e canalul tău de „iau orice": anunțurile sunt locale, imediate, iar acolo nu cauți
# rolul potrivit, cauți de lucru. Pragul relativ („cele mai bune 5%") e construit pentru
# piața de birou — pe OLX ar ascunde exact ce vrei să vezi.
#
# Atenție la ce NU face: site-urile de aici trec PESTE prag, dar nu intră în calculul
# lui. Dacă ar intra, cele ~370 de anunțuri OLX ar trage mediana în jos și ar strica
# tăietura pentru restul bazei — aceeași greșeală pe care o repara pragul pe familie.
SITE_FARA_PRAG = {"olx"}

# ...dar nu chiar fără NICIUN prag. Scutirea de mai sus a fost măsurată pe 8 decembrie
# 2026: din 278 de anunțuri în listă, 243 veneau de pe OLX, iar dintre ele doar 26 aveau
# peste 30 de puncte. Restul de 217 erau șoferi de TIR, sudori, bucătari, curieri și
# operatori CNC. Prețul: derulezi 243 de carduri ca să ajungi la
# celelalte 35.
#
# 30 nu e un număr din burtă: scorurile OLX sunt bimodale. Cele de birou stau între 37,5
# și 41,1; primul de sub ele are 26,4. Între 26,4 și 37,5 nu e NIMIC, deci tăietura stă
# într-un gol de 11 puncte și nu e sensibilă la unde anume o pui.
#
# Nu se pierde nimic: pune filtrul de scor pe „Toate" și pragul dispare cu totul, OLX
# inclusiv — toate cele 243 revin pe ecran.
SITE_FARA_PRAG_MINIM = 30

OLX_SEARCHES = [t for p in TRACKS.values() for t in p["searches"]]

# Cuvinte din titlurile tale (profile_data.EXPERIENCE) care nu trebuie să ridice scorul
# titlului: cuvinte din titlurile tale care aduc anunțuri pe care nu le vrei.
TITLE_WORDS_NOT_MINE = set()      # ex: {"business", "development"}
