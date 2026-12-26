"""Ce s-a ales de aplicările tale, citit din răspunsurile primite pe mail.

Problema pe care o rezolvă: cele mai multe aplicări stau la „aplicat" — nu pentru că
n-ai primit răspuns, ci pentru că nimeni n-a mutat statusul de mână. Răspunsurile sunt în
Gmail, dar nu le-a citit nimeni în aplicație.

DISTINCȚIA CARE FACE SAU STRICĂ TOTUL: confirmarea automată nu e un răspuns.
„We've Received Your Application", „Thank you for applying" sunt trimise de robot în secunda în care apeși Submit. Dacă le-am
socoti răspunsuri, ai afla mâine că 900 de firme ți-au răspuns și n-ar fi adevărat niciuna.
Confirmarea dovedește doar că aplicarea a ajuns — și atât îi și lăsăm să însemne.

Ce chiar e răspuns, cu exemple:
  refuz    „we have decided to move forward with other candidates"
           „we have decided not to proceed with your application"
           „we've decided not to move forward with your application"
  interviu „Interview Confirmation: ...", „Updated Slots for Prenume Nume"

De ce se citește CORPUL, nu subiectul: toate trei refuzurile de mai sus au în subiect
cuvântul „Update". Un refuz și o invitație la interviu arată identic din subiect. Iar
un mail de refuz poate conține „portfolio companies hiring" — o regulă care
caută „hiring" l-ar trece drept veste bună.

Modulul nu atinge Gmail și nu scrie nimic: primește mailuri, întoarce propuneri. Scrierea
se face din aplicație, după ce vezi lista și o aprobi — la fel ca importul de pe LinkedIn.
"""
import re
import unicodedata

# ----------------------------------------------------------------- clasificarea

def _norm(s):
    """Fără diacritice și fără spații duble: „am decis să nu" == „am decis sa nu"."""
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join(s.lower().split())


# Ordinea e regula, nu o listă oarecare. Un refuz după interviu conține „interview";
# un refuz conține aproape mereu și „thank you for applying". Deci întâi hotărârea
# (refuz), apoi invitația, apoi cererea de acțiune, abia la urmă confirmarea automată.
REGULI = [
    ("respins", r"(decided|decide[mt]?) (not to|against) (proceed|move|continue|go)"
                # Fără „decided to" în față: fraza asta ajunge aici și ca fragment de
                # căutare („move forward with other candidates"), nu doar ca propoziție
                # întreagă din corpul mailului. Multe mailuri vin
                # exact așa, și toate cădeau în „necunoscut" cât timp ceream verbul.
                r"|(move|moving|go|going) forward with (other|another|different) candidate"
                r"|not (be )?(moving|proceeding) (forward|ahead) with your"
                r"|will not be (moving|proceeding|progressing)"
                r"|unable to (offer|progress|proceed) (you )?(a position|further|with)"
                r"|not (been )?(selected|shortlisted) for"
                r"|position has been filled|role has been filled"
                r"|am decis sa (nu|mergem mai departe cu alti)"
                r"|nu (am|ati fost) (selectat|ales|retinut)"
                r"|candidatura (ta |dumneavoastra )?nu a fost (selectata|retinuta)"
                r"|regretam sa (va|iti) (anuntam|comunicam)",
     "firma a răspuns nu"),
    ("interviu", r"\binterview (confirmation|invitation|scheduled|with|slots?)"
                 r"|invit(e|ing) you (to|for) (an?n? )?(interview|call|conversation|chat)"
                 r"|schedule (a|an|your) (call|interview|chat|conversation)"
                 r"|book (a|your) (slot|interview|time)"
                 r"|(te|va) invitam la (un )?(interviu|discutie)"
                 r"|programare interviu|propunere de interviu",
     "invitație la interviu"),
    ("răspuns", r"\b(assessment|test|questionnaire|case study|take[- ]home)\b.{0,40}\b(complete|invite|link)"
                r"|next steps? (in|of) (the|our) (process|recruitment)"
                r"|(we|i) would like to (learn|know) more about"
                r"|action required"
                r"|te rugam sa (completezi|raspunzi)|urmatorii pasi",
     "firma cere ceva de la tine"),
    ("confirmare", r"(we.?ve|we have) received your application"
                   r"|thank(s| you) (so much )?for (applying|your application|your interest)"
                   r"|thanks for applying"
                   r"|your application (has been|was) (received|submitted)"
                   r"|am primit (aplicarea|candidatura)|multumim pentru (aplicare|candidatura|interes)",
     "doar confirmarea automată că aplicarea a ajuns"),
]
REGULI = [(st, re.compile(rx), why) for st, rx, why in REGULI]

# Mailuri care vorbesc despre recrutare, dar nu despre o aplicare de-a ta.
ZGOMOT = re.compile(
    r"can we keep your (information|data|cv)|candidate purge|data retention"
    r"|welcome to|newsletter|job alert|noi locuri de munca|conditii de utilizare"
    r"|unsubscribe confirmation|verify your (email|account)|reset your password")


def clasifica(subiect, corp, gasit_prin=""):
    """(status, motiv). status: respins | interviu | răspuns | confirmare | necunoscut.

    `confirmare` și `necunoscut` NU sunt statusuri de aplicare — vezi `propune()`.

    `gasit_prin` e fraza după care o căutare în cutia poștală a găsit mailul, și e un drum
    separat către aceeași dovadă. Conectorul de Gmail întoarce doar expeditorul și
    subiectul, nu și corpul — iar toate refuzurile reale din cutia ta au în subiect doar
    „Update" sau „Thank you for your interest", adică nimic. Dar căutarea a potrivit fraza
    ÎN CORP. Deci „Gmail a găsit «we have decided not to proceed» în mailul ăsta" e exact
    aceeași informație pe care am fi scos-o citind corpul, doar obținută prin indexul lor.
    O trecem prin aceleași reguli de mai jos, ca să nu existe două definiții ale refuzului.
    """
    text = _norm(subiect) + " \n " + _norm(corp)
    if ZGOMOT.search(text):
        return "necunoscut", "nu e despre o aplicare anume"
    for status, rx, why in REGULI:
        if rx.search(text):
            return status, why
    if gasit_prin:
        gp = _norm(gasit_prin)
        for status, rx, why in REGULI:
            if rx.search(gp):
                return status, f"{why} (fraza «{gasit_prin}», găsită de căutare în corpul mailului)"
    return "necunoscut", "n-am recunoscut nicio formulă"


# ----------------------------------------------------------------- potrivirea

# Doar cuvinte de legătură. „specialist", „manager", „analyst", „coordinator" au fost aici
# la prima variantă, ca să nu producă potriviri generice — și a fost greșit: tocmai ele
# deosebesc rolurile din aceeași firmă. „Invoicing Operations Analyst" și „Invoicing
# Operations Supervisor" se despart EXACT prin ultimul cuvânt. Fără el, mai multe aplicări
# la aceeași firmă ajung toate la egalitate și niciun refuz nu se mai poate lega de vreuna.
# Generalitatea o rezolvăm prin proporție, nu prin ștergere: vezi `potriveste`.
_CUVINTE_GOALE = {"and", "the", "for", "with", "of", "to", "at", "on", "job", "position",
                  "role", "application", "your", "our", "we", "la", "de", "si", "cu",
                  "in", "pe", "un", "o", "a", "al", "ale", "din", "pentru", "postul"}


def _cuvinte(s):
    return {w for w in re.findall(r"[a-z0-9]{3,}", _norm(s)) if w not in _CUVINTE_GOALE}


def _cheie_firma(s):
    return re.sub(r"[^a-z0-9]", "", _norm(s))


# Domenii de furnizori de recrutare. Mailul vine prin ei, dar firma NU e ei: un refuz
# poate pleca de pe `firma-a@myworkday.com`, iar altul de pe `firma-b@talent.icims.eu`. Dacă am lua domeniul drept firmă, toate aplicările la firme de
# pe Workday ar părea să fie la aceeași firmă.
_VANZATORI_ATS = {
    "myworkday", "icims", "greenhouse-mail", "greenhouse", "ashbyhq", "workablemail",
    "teamtailor-mail", "teamtailor", "breezy-mail", "breezy", "recruitee", "bamboohr",
    "softgarden", "adp", "oraclecloud", "successfactors", "erecruiter", "join", "comeet",
    "hibob", "phenomscheduling", "smartrecruiters", "lever", "jobvite", "indeed",
    "workday", "cloud", "taleo", "avature", "eightfold", "jazzhr", "applytojob",
}


def _domeniu_firma(expeditor):
    """Partea din domeniu care chiar numește firma, sau '' dacă domeniul e al unui ATS.

    Se ia eticheta înregistrabilă (penultima), nu prima. Prima e aproape mereu generică —
    `careers.`, `talent.`, `jobs.`, `no-reply.` — iar pe datele tale exact asta a produs o
    potrivire falsă: `careers.loreal-group.com` s-a lipit de o firmă numită
    „Global **Careers** Recruitment", pentru că „careers" se regăsea în numele ei.
    """
    gazda = _norm(re.sub(r".*@", "", expeditor or ""))
    parti = [p for p in gazda.split(".") if p]
    if len(parti) < 2:
        return ""
    eticheta = parti[-2]
    # Domeniile de țară compuse („example.co.uk") mută numele cu o poziție la stânga.
    if eticheta in ("co", "com", "org", "net") and len(parti) >= 3:
        eticheta = parti[-3]
    return "" if eticheta in _VANZATORI_ATS else eticheta


def potriveste(mail, apps):
    """(url_aplicare, încredere 0-1, motiv) sau (None, 0, motiv).

    Două dovezi, și contează amândouă:
      TITLUL din subiect — cea mai tare. Subiectele chiar îl poartă: „Update Regarding
        Your Application - Payroll Specialist", „Interview ... Junior Global Benefits
        Management Account Specialist".
      FIRMA — din numele expeditorului, din domeniu sau din subiect. Singură nu ajunge
        când ai aplicat de mai multe ori la aceeași firmă: 8x8 are trei aplicări.

    Cu firma potrivită dar titlul ambiguu, întoarcem aplicarea cea mai recentă dinaintea
    mailului și o încredere mică — ca să apară în listă marcată, nu aplicată în tăcere.
    """
    subiect = mail.get("subject") or ""
    expeditor = (mail.get("sender") or "") + " " + (mail.get("sender_name") or "")
    data = (mail.get("date") or "")[:10]
    cs = _cuvinte(subiect)
    dom = _domeniu_firma(mail.get("sender") or "")

    scoruri = []
    for url, app in apps.items():
        if not isinstance(app, dict):
            continue
        firma, titlu = app.get("company") or "", app.get("title") or ""
        kf = _cheie_firma(firma)
        # Minimum 4 caractere. Unele firme din evidență sunt rupte de importul din
        # LinkedIn, care taie rândul la ultima trecere minusculă→majusculă: „RateHawk" a
        # ajuns titlu „...Rate" + firmă „Hawk", „Delivery Hero" → „Hero", „...Co". Un
        # fragment de două litere se regăsește în orice subiect și ar lega mailuri la
        # întâmplare — tocmai genul de potrivire care arată convingător și e falsă.
        # Un rând rupt de import are firma egală cu titlul sau conținută în el
        # („Romanian-Speaking Sales Closer" ca nume de firmă). Pe acela nu ne bazăm.
        rupt = kf and (kf == _cheie_firma(titlu) or kf in _cheie_firma(titlu))
        firma_ok = (len(kf) >= 4 and _norm(firma) not in _FIRME_GENERICE and not rupt
                    and (kf in _cheie_firma(expeditor) or kf in _cheie_firma(subiect)
                         or (len(dom) > 3 and dom in kf)))
        ct = _cuvinte(titlu)
        comun = len(cs & ct)
        # Proporția din titlul aplicării regăsită în subiect, nu numărul brut. Un titlu
        # lung prinde ușor 2 cuvinte la întâmplare; unul scurt nu are cum. Proporția
        # pune pe picior de egalitate „Payroll Specialist" cu „Senior Executive Assistant
        # to the Chief Executive Officer" și e ce desparte două roluri la aceeași firmă.
        acoperire = comun / len(ct) if ct else 0.0
        titlu_ok = acoperire >= 0.5 or comun >= 3
        if not firma_ok and not titlu_ok:
            continue
        # Mailul trebuie să vină DUPĂ aplicare. O aplicare făcută săptămâna asta nu poate
        # fi răspunsul la un mail de luna trecută.
        aplicat = (app.get("applied_at") or "")[:10]
        if aplicat and data and aplicat > data:
            continue
        scor = (0.45 if firma_ok else 0) + 0.5 * acoperire
        scoruri.append((round(scor, 4), aplicat, url, firma_ok, comun,
                        (_cheie_firma(firma), " ".join(sorted(ct)))))

    if not scoruri:
        return None, 0.0, "nicio aplicare nu seamănă"
    # Cea mai bine potrivită; la scor egal, aplicarea cea mai recentă dinaintea mailului.
    best = max(scoruri, key=lambda x: (x[0], x[1] or ""))
    la_fel = [s for s in scoruri if abs(s[0] - best[0]) < 1e-9]
    scor, _, url, firma_ok, comun, _ = best
    if not firma_ok:
        # Numai titlul nu ajunge. Titluri ca „Auditor",
        # „Consultant" sau „Financial Controller" se repetă între firme — iar mailul de la
        # o firmă despre „Junior Auditor" se lipea frumos de un „Auditor" la alta.
        # Potrivirea pe titlu rafinează alegerea între aplicările de la aceeași firmă;
        # nu poate să decidă singură despre care firmă e vorba.
        return None, 0.0, "se potrivește titlul, dar firma nu se confirmă din mail"
    motiv = "firma și %d cuvinte din titlu" % comun if comun else "firma"
    # Egalitate între rânduri care sunt ACELAȘI post, nu posturi diferite: aceeași firmă,
    # același titlu normalizat. Ai multe astfel de perechi fiindcă unele aplicări au intrat
    # de două ori — o dată din import („Service Support Specialist (Verified job)") și o
    # dată din aplicație („Service Support Specialist"). Nu e o alegere între două roluri,
    # e un rol scris de două ori: luăm unul și mergem mai departe.
    if len(la_fel) > 1 and len({s[5] for s in la_fel}) == 1:
        motiv += " (%d înregistrări ale aceleiași aplicări)" % len(la_fel)
        return url, round(min(scor, 0.95), 2), motiv
    if len(la_fel) > 1:
        # Mai multe aplicări la fel de plauzibile: nu alegem. Varianta „o iau pe cea mai
        # recentă" a fost încercată și măsurată pe datele tale: TOATE propunerile
        # ieșite așa erau greșite. Un refuz pus pe aplicarea
        # greșită e mai rău decât unul lipsă: cea bună rămâne „aplicat" și o mai aștepți.
        return None, 0.0, "%d aplicări la fel de plauzibile — nu pot alege" % len(la_fel)
    return url, round(min(scor, 0.95), 2), motiv


# ----------------------------------------------------------------- propunerile

# Statusuri pe care un mail le poate aduce, și cât de „departe" sunt. Nu dăm niciodată
# înapoi: un refuz după interviu nu șterge faptul că ai fost la interviu, iar o confirmare
# automată sosită târziu nu readuce o aplicare respinsă la „aplicat".
RANG = {"nou": 0, "salvat": 1, "aplicat": 2, "răspuns": 3, "interviu": 4,
        "ofertă": 5, "respins": 6, "ignorat": 7}

# Statusuri pe care un mail nu le poate răsturna cu o potrivire slabă. Un refuz DUPĂ
# interviu e real și trebuie să treacă — dar „firma seamănă" nu e destul ca să ștergi un
# interviu sau o ofertă, mai ales când ai aplicat de patru ori la aceeași firmă.
PROTEJATE = {"interviu", "ofertă"}
PRAG_PROTEJATE = 0.9

# Nume de firmă care nu identifică pe nimeni. Apar în evidență fiindcă importul din
# LinkedIn taie rândul la ultima trecere minusculă→majusculă: „Delivery Hero" → „Hero",
# „RateHawk" → „Hawk", „... Co". Un astfel de cuvânt se potrivește cu zeci de mailuri.
_FIRME_GENERICE = {"group", "hero", "hawk", "team", "tech", "jobs", "careers", "talent",
                   "company", "corp", "holding", "services", "solutions", "global",
                   "international", "consulting", "romania", "europe"}


def propune(mails, tracker, prag=0.45):
    """[{url, firma, titlu, status_vechi, status_nou, motiv, incredere, mail}] — ce s-ar schimba.

    Nu scrie nimic. Lasă pe dinafară:
      * confirmările automate (nu sunt răspunsuri);
      * mailurile pe care nu le putem lega de nicio aplicare;
      * potrivirile sub prag;
      * cazurile în care statusul propus e mai înapoi decât cel pe care-l are deja.
    """
    apps = tracker.get("apps", {})
    out, sarite = [], {"confirmare": 0, "necunoscut": 0, "nepotrivit": 0,
                       "slab": 0, "deja": 0}
    for m in mails:
        status, why = clasifica(m.get("subject"), m.get("body"), m.get("found_by", ""))
        if status == "confirmare":
            sarite["confirmare"] += 1
            continue
        if status == "necunoscut":
            sarite["necunoscut"] += 1
            continue
        url, incredere, motiv = potriveste(m, apps)
        if not url:
            sarite["nepotrivit"] += 1
            continue
        if incredere < prag:
            sarite["slab"] += 1
            continue
        vechi = (apps[url] or {}).get("status") or "nou"
        if RANG.get(status, 0) <= RANG.get(vechi, 0):
            sarite["deja"] += 1
            continue
        if vechi in PROTEJATE and incredere < PRAG_PROTEJATE:
            sarite["protejat"] = sarite.get("protejat", 0) + 1
            continue
        out.append({
            "url": url, "company": apps[url].get("company", ""),
            "title": apps[url].get("title", ""), "from": vechi, "to": status,
            "why": why, "match": motiv, "confidence": incredere,
            "subject": m.get("subject", ""), "sender": m.get("sender", ""),
            "date": m.get("date", ""),
        })
    # O singură propunere per aplicare: cea mai avansată, apoi cea mai sigură.
    pe_url = {}
    for p in out:
        v = pe_url.get(p["url"])
        if not v or (RANG[p["to"]], p["confidence"]) > (RANG[v["to"]], v["confidence"]):
            pe_url[p["url"]] = p
    return sorted(pe_url.values(), key=lambda p: (-p["confidence"], p["company"])), sarite


def aplica(tracker, propuneri, cine="mail"):
    """Scrie propunerile în evidență. Întoarce câte s-au aplicat.

    Fiecare schimbare lasă o urmă în `history` cu subiectul mailului și cu regula care a
    decis — ca peste o lună să poți vedea de ce o aplicare e „respins" fără să ghicești.
    """
    from datetime import datetime
    acum = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    n = 0
    for p in propuneri:
        app = tracker.get("apps", {}).get(p["url"])
        if not app or (app.get("status") or "nou") != p["from"]:
            continue       # s-a schimbat între timp: nu călcăm peste
        app["status"] = p["to"]
        app.setdefault("history", []).append({
            "ts": acum, "type": "status", "text": p["to"],
            "note": "din mail: %s · %s · potrivit prin %s (%.2f)"
                    % (p["subject"][:120], p["why"], p["match"], p["confidence"]),
        })
        app.setdefault("mail", {})
        app["mail"]["reply_subject"] = p["subject"]
        app["mail"]["reply_from"] = p["sender"]
        if p.get("date"):
            app["mail"]["reply_at"] = p["date"]
        n += 1
    return n


if __name__ == "__main__":
    import io
    import json
    import sys
    from pathlib import Path

    if len(sys.argv) < 2:
        print("folosire: python mailstatus.py mailuri.json [--scrie]")
        sys.exit(1)
    mails = json.loads(io.open(sys.argv[1], encoding="utf-8").read())
    cale = Path(__file__).parent / "tracker.json"
    tracker = json.loads(cale.read_text(encoding="utf-8"))
    prop, sarite = propune(mails, tracker)
    print("%d mailuri · %d propuneri" % (len(mails), len(prop)))
    print("sărite: %s" % sarite)
    for p in prop:
        print("  %.2f  %-9s -> %-9s  %-24s %-40s"
              % (p["confidence"], p["from"], p["to"], p["company"][:24], p["title"][:40]))
        print("        %s" % p["subject"][:100])
    if "--scrie" in sys.argv:
        n = aplica(tracker, prop)
        cale.write_text(json.dumps(tracker, ensure_ascii=False, indent=1), encoding="utf-8")
        print("\n%d aplicări actualizate în tracker.json" % n)
    else:
        print("\n(probă — nimic scris; rulează cu --scrie)")
