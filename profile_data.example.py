# Copiază fișierul ăsta ca profile_data.py și completează-l. Copia nu urcă pe GitHub.
"""Datele tale, într-un singur loc: le folosesc și Workday Kit, și autofill-ul din browser.

Când schimbi ceva aici (adresă, salariu, un job nou), repornești aplicația și se actualizează
peste tot. Autofill-ul trebuie reinstalat doar dacă îți spune pagina /autofill că s-a schimbat.
"""
import salary

PERSON = {
    "first_name": "Prenume",
    "middle_name": "",
    "last_name": "Nume",
    "full_name": "Prenume Nume",
    "email": "numele.tau@example.com",
    "phone": "7xxxxxxxx",             # fără prefix, cum cer multe formulare
    "phone_full": "+407xxxxxxxx",
    "phone_pretty": "+40 7xx xxx xxx",
    "phone_country": "Romania (+40)",
    "phone_type": "Mobile",
    "country": "Romania",
    "country_code": "RO",
    "city": "Orașul tău",
    "state": "Județul tău",                   # județ / region
    "address": "",
    "postal_code": "",           # verifică pe posta-romana.ro dacă e exact pentru numărul tău
    "linkedin": "https://www.linkedin.com/in/profilul-tau",
    "website": "",
    "github": "",
}

# Răspunsuri standard la întrebările din formulare.
ANSWERS = {
    "work_authorization": "Yes",       # autorizat să lucreze în UE/România
    "visa_sponsorship": "No",          # nu are nevoie de sponsorizare
    "previously_employed": "No",       # nu a lucrat la firma respectivă
    "source": "LinkedIn",              # de unde a aflat de post
    "relocate": "",
    "notice_period": "",
    # Lăsate pentru compatibilitate; cifrele reale se calculează în salary.py
    # (o singură cifră acolo -> toate variantele aici).
    "salary_ron": "",
    "salary_eur": "",        # pentru roluri remote plătite în euro
    "start_date": "",
    "driving_licence": "",
    "gender": "I don't wish to answer",
    "ethnicity": "I don't wish to answer",
    "disability": "I don't wish to answer",
    "veteran": "I am not a protected veteran",
}

# Experiența, cea mai recentă prima. Datele sunt în format MM/YYYY.
EXPERIENCE = [
    # Rolurile tale, cel mai recent primul. Datele sunt LL/AAAA. La rolul curent: "end": "", "current": True.
    # {"title": "Titlul rolului", "company": "Firma", "location": "Oraș, Romania",
    #  "start": "01/2024", "end": "06/2026", "current": False,
    #  "description": "O propoziție despre rol.\n- Ce ai făcut, cu o cifră dacă ai una."},
]

EDUCATION = [
    # {"school": "Universitatea", "degree": "Bachelor's Degree", "field": "Domeniul",
    #  "start": "2018", "end": "2022"},
]

LANGUAGES = [
    {"name": "Romanian", "level": "Native"},
    {"name": "English", "level": "Fluent"},
]

SKILLS = [
    # "Excel", "SQL", ... exact cum le-ai scrie pe LinkedIn
]

# Texte lungi, pentru câmpurile deschise din formulare.
TEXTS = {
    "why_role": "",
    "why_leaving": "",
    "cover_letter": "",   # îl completezi din kitul generat pentru fiecare anunț
}


# Salariul net dorit, pe lună, în RON. salary.py calculează din el toate variantele cerute.
SALARIU_NET_RON = 5000      # EXEMPLU: pune suma ta

# Fraza despre tine din mailuri și din mesajele către recrutori. Cheile sunt pistele din
# config.TRACKS; „implicit” se folosește când o pistă nu are fraza ei. În română, fraza vine
# după „Pe scurt: ”, deci începe cu literă mică.
MESAJE = {
    "en": {"implicit": ""},     # ex: "I spent 5 years running operations at a software company"
    "ro": {"implicit": ""},     # ex: "am condus 5 ani operațiunile unei firme de software"
}


def profil():
    """Ce primește interfața despre tine, prin /api/meta."""
    scoala = EDUCATION[0]["school"] if EDUCATION else ""
    if "(" in scoala:                       # „Universitatea X (UX)” -> UX
        scoala = scoala.split("(")[1].rstrip(") ")
    return {"nume": PERSON["full_name"], "prenume": PERSON["first_name"],
            "telefon": PERSON["phone_pretty"],
            "linkedin": PERSON["linkedin"].replace("https://www.", ""),
            "scoala": scoala, "pe_scurt": MESAJE}


# Câmpuri care pot rămâne goale fără probleme (nu le ai sau nu te interesează).
OPTIONAL = {"middle_name", "website", "github", "cover_letter"}

# Eticheta prietenoasă pentru câmpurile pe care chiar ar trebui să le completezi.
LABELS = {"address": "adresa", "postal_code": "codul poștal", "relocate": "dacă accepți relocarea",
          "notice_period": "preavizul", "salary_ron": "salariul dorit (RON)",
          "salary_eur": "salariul dorit (EUR)", "start_date": "data de început"}


def summary():
    """Ce lipsește încă (fără câmpurile opționale), ca să te anunțe aplicația."""
    missing = [LABELS.get(k, k) for k, v in {**PERSON, **ANSWERS}.items()
               if v == "" and k not in OPTIONAL]
    return {"missing": missing}


def workday_kit():
    """Secțiunile din Workday Kit, în ordinea în care le cere Workday."""
    p, a = PERSON, ANSWERS
    info = [("First Name", p["first_name"]), ("Last Name", p["last_name"]), ("Email", p["email"]),
            ("Phone Device Type", p["phone_type"]), ("Country Phone Code", p["phone_country"]),
            ("Phone Number", p["phone"]), ("Country", p["country"]), ("City", p["city"]),
            ("County / Region", p["state"]),
            ("Address Line 1", p["address"] or "TODO: adresa"),
            ("Postal Code", p["postal_code"] or "TODO: cod poștal"),
            ("How did you hear about us?", a["source"]),
            ("Previously worked for this company?", a["previously_employed"])]

    exp = []
    for e in EXPERIENCE:
        exp += [("#" + e["company"] + " – " + e["title"], None),
                ("Job Title", e["title"]), ("Company", e["company"]), ("Location", e["location"]),
                ("From", e["start"]), ("To", "Present" if e["current"] else e["end"]),
                ("Role Description", e["description"])]

    edu = []
    for d in EDUCATION:
        edu += [("#" + d["degree"], None), ("School", d["school"]), ("Degree", d["degree"])]
        if d["field"]:
            edu.append(("Field of Study", d["field"]))
        edu += [("From", d["start"]), ("To", d["end"])]

    skills = [(f"Language {i}", f"{l['name']} – {l['level']}") for i, l in enumerate(LANGUAGES, 1)]
    skills += [("Skills (tag cu tag)", ", ".join(SKILLS)), ("LinkedIn", p["linkedin"])]

    questions = [("Authorized to work in EU / Romania?", a["work_authorization"]),
                 ("Require visa sponsorship?", a["visa_sponsorship"]),
                 ("Willing to relocate?", a["relocate"] or "TODO: Yes / No"),
                 ("Notice period / earliest start", a["notice_period"] or a["start_date"] or "TODO"),
                 ("Salary — răspunsul scurt, când formularul nu zice ce unitate vrea",
                  salary.answers()["default"]),
                 ("Driving licence", a["driving_licence"]),
                 ("Why are you interested in this role? (bază)", TEXTS["why_role"]),
                 ("Why did you leave your last role? (bază)", TEXTS["why_leaving"])]

    # Salariul merită secțiunea lui: e singurul lucru pe care formularele îl cer în
    # șase feluri (brut/net × lunar/anual × RON/EUR/USD), iar tu ții minte unul singur.
    bani = salary.lines()

    voluntary = [("Gender", a["gender"]), ("Ethnicity", a["ethnicity"]), ("Disability", a["disability"]),
                 ("Veteran status", a["veteran"]), ("Terms & Conditions", "Citește și bifează tu")]

    return [("My Information", info), ("My Experience", exp), ("Education", edu),
            ("Languages & Skills", skills), ("Application Questions (răspunsuri standard)", questions),
            ("Salariu — toate variantele cerute", bani),
            ("Voluntary Disclosures", voluntary)]
