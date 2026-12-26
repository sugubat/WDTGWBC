"""Care firme te resping automat, fără ca un om să-ți vadă CV-ul.

De ce contează: la o firmă care respinge în 100 de minute, aplicarea prin portal e
timp pierdut — te taie o regulă din sistemul lor de recrutare (ani de experiență,
un răspuns la screening), nu o persoană care ți-a citit CV-ul. Acolo singura cale
care funcționează e să ajungi la un om, nu să trimiți mai bine.

Două semnale, în ordinea încrederii:
  1. VITEZA — refuz în mai puțin de 24 de ore de la aplicare. Semnalul cel mai tare:
     niciun recrutor nu deschide, citește și respinge un CV atât de repede.
  2. ORA — refuz în weekend, înainte de 08:00 sau după 19:00, ora României. Mai slab,
     pentru că unele ATS-uri trimit în lot la ore fixe, dar util când nu știm viteza.
"""
from datetime import datetime, timedelta, timezone

FAST_HOURS = 24          # sub atât, nu l-a citit un om
OFFICE_START, OFFICE_END = 8, 19

ZILE = ["luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică"]


def _parse(s):
    """Acceptă '2026-11-13T17:33:49Z' sau '2026-11-13T17:33:49' (ora locală)."""
    if not s:
        return None
    s = str(s).strip()
    try:
        if s.endswith("Z"):
            return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return datetime.fromisoformat(s[:19]).replace(tzinfo=_ro_tz(datetime.fromisoformat(s[:19])))
    except ValueError:
        return None


def _ro_tz(naive):
    """România: UTC+3 vara (ultima duminică din martie → ultima din octombrie), altfel UTC+2."""
    y = naive.year
    start = datetime(y, 3, 31 - ((datetime(y, 3, 31).weekday() + 1) % 7), 3)
    end = datetime(y, 10, 31 - ((datetime(y, 10, 31).weekday() + 1) % 7), 4)
    return timezone(timedelta(hours=3 if start <= naive < end else 2))


def ro_local(dt):
    """Un moment, în ora României."""
    if dt is None:
        return None
    naive = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.astimezone(_ro_tz(naive))


def classify(applied_at, reply_at):
    """(verdict, explicație). verdict: 'ats' | 'uman' | 'necunoscut'."""
    a, r = _parse(applied_at), _parse(reply_at)
    if r is None:
        return "necunoscut", ""
    loc = ro_local(r)
    if a is not None:
        ore = (r - a).total_seconds() / 3600
        if ore < 0:
            return "necunoscut", ""
        if ore < FAST_HOURS:
            h = f"{ore:.0f} ore" if ore >= 1 else f"{ore * 60:.0f} minute"
            return "ats", f"refuz în {h} de la aplicare"
        zile = ore / 24
        return "uman", f"răspuns în {zile:.0f} zile"
    # Fără data aplicării rămâne doar ora la care au trimis.
    if loc.weekday() >= 5:
        return "ats", f"refuz trimis {ZILE[loc.weekday()]} la {loc:%H:%M}"
    if loc.hour < OFFICE_START or loc.hour >= OFFICE_END:
        return "ats", f"refuz trimis la {loc:%H:%M}, în afara programului"
    return "necunoscut", f"refuz {ZILE[loc.weekday()]} la {loc:%H:%M}"


def company_key(name):
    return "".join(c for c in (name or "").lower() if c.isalnum())


WALL_MIN = 3             # de la atâtea refuzuri fără niciun progres, e un zid


def flags(tracker):
    """{cheie firmă: {name, verdict, why, when}} — ce știm despre fiecare firmă.

    O firmă marcată 'ats' o dată rămâne marcată: regula lor nu se schimbă de la o
    aplicare la alta. Un interviu, oriunde la firma aia, șterge marcajul.
    """
    out = {}
    # Câte refuzuri și câte interviuri ai per firmă — pentru semnalul „zid”.
    refuz, progres, nume = {}, set(), {}
    for app in tracker.get("apps", {}).values():
        k = company_key(app.get("company"))
        if not k:
            continue
        nume[k] = app.get("company")
        if app.get("status") == "respins":
            refuz[k] = refuz.get(k, 0) + 1
        # „A ajuns la interviu” include și cazurile respinse DUPĂ interviu: firma aia
        # te-a citit, chiar dacă răspunsul final a fost nu.
        if app.get("status") in ("interviu", "ofertă") or app.get("reached_interview"):
            progres.add(k)

    for app in tracker.get("apps", {}).values():
        if app.get("status") != "respins":
            continue
        mail = app.get("mail") or {}
        # DOAR mail.applied_at, nu app.applied_at: la aplicările importate unde știam
        # numai data refuzului, data aplicării a fost dedusă din ea, iar diferența ar
        # ieși aproape zero — un „refuz în 2 ore” inventat. Fără confirmarea citită,
        # trecem pe semnalul de oră, care nu depinde de când ai aplicat.
        verdict, why = classify(mail.get("applied_at"), mail.get("reply_at"))
        if verdict == "necunoscut":
            continue
        k = company_key(app.get("company"))
        if not k:
            continue
        prev = out.get(k)
        # 'ats' bate 'uman': dacă te-au tăiat automat măcar o dată, asta contează.
        if prev and prev["verdict"] == "ats" and verdict != "ats":
            continue
        out[k] = {"name": app.get("company"), "verdict": verdict, "why": why,
                  "title": app.get("title", ""), "when": mail.get("reply_at", "")}

    # Semnalul „zid”: multe refuzuri, niciun interviu. Nu suprascrie un 'ats' deja găsit.
    for k, n in refuz.items():
        if n >= WALL_MIN and k not in progres and (out.get(k) or {}).get("verdict") != "ats":
            out[k] = {"name": nume[k], "verdict": "ats",
                      "why": f"{n} refuzuri, niciun interviu — portalul lor nu te trece",
                      "title": "", "when": ""}
    # Un interviu la firma aia înseamnă că te citesc: scoatem marcajul.
    for k in progres:
        out.pop(k, None)
    return out
