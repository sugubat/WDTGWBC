"""Fișierul de import pentru extensia Formhand (Firefox), generat din profile_data.py.

De ce generat, nu scris de mână: datele tale stau într-un singur loc. Dacă schimbi
numărul de telefon în profile_data.py, reimportezi aici și extensia e la zi.

Formatul e cel pe care îl produce chiar extensia la "Export" (l-am citit din codul ei):
  { format: "job-autofill-export", schemaVersion: 3, profiles: [...],
    activeProfileId, qaBank: {entries}, standardAnswers, settings }

La import, extensia înlocuiește profilul cu același nume și completează banca de
întrebări; nu șterge nimic din ce ai deja.
"""
import json
import time

import profile_data as P
import salary

SCHEMA_VERSION = 3          # versiunea folosită de extensie (core/storage.js)
PROFILE_ID = "default"      # scriem peste profilul "Default" care vine la instalare

# Categoriile de întrebări sensibile, exact cum le numește extensia (core/qa.js).
# Contează: o întrebare marcată sensibilă nu primește niciodată un răspuns
# potrivit „din aproape” — trebuie să se potrivească aproape la literă.
SENS_AUTH = "work-authorization"
SENS_VISA = "sponsorship"
SENS_PRIOR = "prior-employment"
SENS_EEO = "eeo"
SENS_REL = "relationships"


def _profile():
    """Câmpurile profilului, în ordinea și cu numele din EMPTY_PROFILE."""
    p = P.PERSON
    edu = P.EDUCATION[0] if P.EDUCATION else {}
    return {
        "firstName": p["first_name"],
        "middleName": p["middle_name"],
        "lastName": p["last_name"],
        "preferredName": p["first_name"],
        "email": p["email"],
        # Numărul internațional: pe Workday câmpul e adesea unul singur, fără prefix separat.
        "phone": p["phone_full"],
        "phoneType": p["phone_type"],
        "addressLine1": p["address"],
        "addressLine2": "",
        "city": p["city"],
        "state": p["state"],
        "postalCode": p["postal_code"],
        "country": p["country"],
        "linkedin": p["linkedin"],
        "github": p["github"],
        "portfolio": p["website"],
        "school": edu.get("school", ""),
        "degree": edu.get("degree", ""),
        "major": edu.get("field", ""),
        "minor": "",
        "gradMonth": "",            # nu știm luna, doar anul: lăsăm gol, nu inventăm
        "gradYear": edu.get("end", ""),
        "gpa": "",
    }


def _qa():
    """Întrebările pe care le pun formularele, cu răspunsurile tale.

    `aliases` sunt formulări alternative ale aceleiași întrebări: extensia caută
    întâi potrivirea exactă, apoi una apropiată, așa că mai multe formulări
    înseamnă mai multe câmpuri completate singure.
    """
    a = P.ANSWERS
    sal = salary.answers()
    items = [
        (SENS_AUTH, "Are you legally authorized to work in the country of employment?", a["work_authorization"],
         ["are you legally authorised to work in this country",
          "do you have the right to work in the eu",
          "are you eligible to work in romania",
          "do you have a valid work permit"]),
        (SENS_VISA, "Will you now or in the future require visa sponsorship?", a["visa_sponsorship"],
         ["do you require sponsorship for employment visa status",
          "will you require sponsorship now or in the future",
          "do you need immigration sponsorship"]),
        (SENS_PRIOR, "Have you ever been employed by this company?", a["previously_employed"],
         ["have you previously worked for this company",
          "are you a former employee",
          "have you ever worked for us"]),
        (SENS_REL, "Do you have any relatives employed by this company?", "No",
         ["do you know anyone who works here",
          "are you related to an employee of this company"]),
        ("", "How did you hear about us?", a["source"],
         ["how did you hear about this position", "source of application", "referral source"]),
        ("", "Are you willing to relocate?", a["relocate"],
         ["would you relocate for this role", "are you open to relocation"]),
        ("", "What is your notice period?", a["notice_period"],
         ["how much notice do you have to give",
          "when can you start", "what is your availability to start",
          "earliest start date"]),
        # Salariul: o intrare per unitate. Daca am avea una singura, extensia ar pune
        # "net pe luna in RON" intr-un camp care cere "annual gross in EUR" - adica
        # de 20 de ori mai putin decat ceri de fapt. Separat, fiecare formulare
        # primeste cifra ei.
        ("", "What are your annual gross salary expectations?", sal["annual_gross_ron"],
         ["expected annual gross salary", "desired annual salary", "annual salary expectation",
          "what is your expected annual compensation", "expected yearly salary",
          "total annual compensation expectation", "annual base salary expectation"]),
        ("", "What are your annual gross salary expectations in EUR?", sal["annual_gross_eur"],
         ["expected annual salary in eur", "annual gross salary euro",
          "desired salary eur per year", "expected compensation in euros"]),
        ("", "What are your annual gross salary expectations in USD?", sal["annual_gross_usd"],
         ["expected annual salary in usd", "annual gross salary dollars",
          "desired salary usd per year", "expected compensation in dollars"]),
        ("", "What are your monthly gross salary expectations?", sal["monthly_gross_ron"],
         ["expected monthly gross salary", "gross salary per month",
          "salariu brut lunar dorit", "monthly gross expectation"]),
        ("", "What are your monthly net salary expectations?", sal["monthly_net_ron"],
         ["expected monthly net salary", "net salary per month", "salariu net dorit",
          "salariu net lunar", "take home pay expectation"]),
        ("", "What are your monthly gross salary expectations in EUR?", sal["monthly_gross_eur"],
         ["monthly salary in eur", "gross monthly euro expectation"]),
        # Varianta „nu stiu ce vrea”: spune singura unitatea, ca sa nu fie neinteles.
        ("", "What are your salary expectations?", sal["default"],
         ["expected salary", "desired salary", "salary expectation gross",
          "what is your expected compensation", "compensation expectations",
          "salary requirements", "what salary are you looking for",
          "asteptari salariale", "pretentii salariale"]),
        ("", "Do you hold a valid driving licence?", a["driving_licence"],
         ["do you have a driver's license", "driving licence category"]),
        ("", "What languages do you speak?",
         ", ".join(f"{l['name']} ({l['level']})" for l in P.LANGUAGES),
         ["language proficiency", "which languages do you speak"]),
        ("", "Current location", f"{P.PERSON['city']}, {P.PERSON['country']}",
         ["where are you located", "city of residence", "current city"]),
        ("", "Are you currently employed?",
         "Yes" if any(e.get("current") for e in P.EXPERIENCE) else "No",
         ["is your current employer aware", "current employment status"]),
        # Întrebările EEO: răspunsul tău e „nu doresc să răspund”, dar extensia nu
        # completează singură câmpurile sensibile fără o potrivire aproape identică,
        # așa că le vei vedea oricum înainte să trimiți.
        (SENS_EEO, "Gender", a["gender"], ["what is your gender", "gender identity"]),
        (SENS_EEO, "Ethnicity", a["ethnicity"], ["race / ethnicity", "what is your race"]),
        (SENS_EEO, "Disability status", a["disability"],
         ["do you have a disability", "voluntary self identification of disability"]),
        (SENS_EEO, "Veteran status", a["veteran"], ["protected veteran status"]),
    ]
    now = int(time.time() * 1000)
    out = []
    for i, (sens, q, ans, aliases) in enumerate(items):
        out.append({
            "id": f"qa-seed-{i:02d}",
            "question": q.strip().lower(),          # extensia normalizează oricum
            "aliases": [x.strip().lower() for x in aliases],
            "answer": str(ans),
            "sensitive": sens,
            "createdAt": now,
            "updatedAt": now,
        })
    return out


def export():
    return {
        "format": "job-autofill-export",
        "schemaVersion": SCHEMA_VERSION,
        "exportedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "profiles": [{"id": PROFILE_ID, "name": "Default", "data": _profile()}],
        "activeProfileId": PROFILE_ID,
        "qaBank": {"entries": _qa()},
        "standardAnswers": {
            "previouslyEmployed": "no",
            "clientEmployed": "no",
            "relatives": "no",
            "referred": "no",
        },
        "settings": {"learnMode": True, "companies": []},
    }


def as_json():
    return json.dumps(export(), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    from pathlib import Path
    out = Path(__file__).parent / "formhand_import.json"
    out.write_text(as_json(), encoding="utf-8")
    print(f"scris: {out}")
    print(f"  {len(export()['qaBank']['entries'])} întrebări, "
          f"{sum(1 for v in _profile().values() if v)} câmpuri de profil completate")
