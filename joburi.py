"""Aplicația de joburi: anunțuri, aplicări, contact, istoric și căutare, dintr-un singur loc.

Rulare:  python joburi.py            (deschide browserul la http://127.0.0.1:8770)
         python joburi.py --no-browser

Datele stau pe disc, lângă script:
  jobs.json     anunțurile găsite (scris de căutare)
  tracker.json  aplicările tale, istoricul fiecărei aplicări și jurnalul de activitate
"""
import gzip
import io
import time
import os
import json
import re
import shutil
import sys
import threading
import webbrowser
from contextlib import redirect_stdout
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import clip
import ats
import importer
import scorepage
import autofill
import config
import calibrare
import intrebari
import jobfinder
import fit
import liveness
import cariere
import profile_data
import reviews
import signals
import sweep

ROOT = Path(__file__).parent
TRACKER = Path(os.environ.get("JOBRADAR_TRACKER") or ROOT / "tracker.json")  # suprascris doar la teste
PORT = 8770
# Repornirea după actualizări (pornire.py, „paznicul”). Ora pornirii: orice .py mai nou de
# atât înseamnă cod pe care serverul ăsta nu-l are încă în memorie.
PORNIT_LA = time.time()
SUB_PAZNIC = "--paznic" in sys.argv
SEMNAL_REPORNIRE = ROOT / "REPORNESTE.txt"
EROARE_REPORNIRE = ROOT / "REPORNESTE_eroare.txt"
DEFAULT_SITES = ["linkedin", "ejobs", "peviitor", "indeed", "olx"]

# Lacătul pentru tracker.json. Lacătul de fir apără firele din server unul de altul;
# fișierul tracker.lock apără și de alte programe (runda zilnică), care nu văd
# lacătul de fir. os.O_EXCL = „creează doar dacă nu există”, deci un singur
# program îl poate crea odată.
LACAT_FISIER = TRACKER.with_suffix(".lock")


def _ia_lacat_fisier(asteapta=10, vechi=30):
    limita = time.time() + asteapta
    while True:
        try:
            fd = os.open(LACAT_FISIER, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, ("%d %s" % (os.getpid(), time.strftime("%H:%M:%S"))).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:   # rămas de la un program căzut: nimeni nu-l ține 30 s în mod normal
                if time.time() - LACAT_FISIER.stat().st_mtime > vechi:
                    os.remove(LACAT_FISIER)
                    continue
            except OSError:
                continue
        except PermissionError:   # Windows: e chiar în clipa în care se șterge
            pass
        if time.time() > limita:
            print("ATENȚIE: tracker.lock e ocupat de %d s, merg mai departe fără el" % asteapta)
            return False
        time.sleep(0.05)


class LacatTracker:
    def __init__(self):
        self._fir = threading.Lock()
        self._am_fisier = False

    def __enter__(self):
        self._fir.acquire()
        self._am_fisier = _ia_lacat_fisier()
        return self

    def __exit__(self, *exc):
        if self._am_fisier:
            try:
                os.remove(LACAT_FISIER)
            except OSError:
                pass
        self._fir.release()


lock = LacatTracker()
# o singură sarcină în fundal odată: căutare ("search") sau verificare de anunțuri ("check")
search_state = {"running": False, "kind": None, "log": [], "sites": [], "started": None, "finished": None,
                "new": None, "closed": None}
rows_cache = {"mtime": None, "rows": [], "reguli": None}
# Numărul fix al fiecărui anunț („#1243”), în ordinea în care a intrat în Job Radar. Stă în
# fișierul lui, nu se recalculează din jobs.json: dacă un anunț vechi dispare din bază, cele
# de după el nu trebuie să-și schimbe numărul, altfel „am ajuns la #800” nu mai înseamnă nimic.
NUMERE = Path(os.environ.get("JOBRADAR_NUMERE") or ROOT / "numere.json")


def numeroteaza(db):
    """{url: nr}. Anunțurile fără număr îl primesc acum, după first_seen, apoi după ordinea
    din jobs.json (care e ordinea în care au fost adăugate: dicționarele păstrează inserția)."""
    nr = json.loads(NUMERE.read_text(encoding="utf-8")) if NUMERE.exists() else {}
    noi = [(j.get("first_seen") or "9999", i, u) for i, (u, j) in enumerate(db.items()) if u not in nr]
    if noi:
        urm = max(nr.values(), default=0)
        for _, _, u in sorted(noi):
            urm += 1
            nr[u] = urm
        tmp = NUMERE.with_suffix(".tmp")
        tmp.write_text(json.dumps(nr, ensure_ascii=False), encoding="utf-8")
        tmp.replace(NUMERE)
    return nr


LAST_SEARCH = ROOT / "last_search.json"


def _last_search():
    """Cand ai cautat ultima oara pe fiecare site. In memorie s-ar pierde la repornire."""
    try:
        return json.loads(LAST_SEARCH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _mark_searched(sites, new_count, quick=False, levels=None):
    d = _last_search()
    for s in sites:
        d[s] = {"at": now(), "new": new_count}
    # Pe lângă „când, pe fiecare site”, ținem minte și ULTIMA căutare ca întreg: ce fel
    # a fost și ce zone a acoperit. Altfel header-ul poate spune doar „acum 3 zile”, nu
    # și „rapidă, doar orașul” — exact diferența care explică de ce au ieșit puține.
    d["__last__"] = {"at": now(), "new": new_count, "sites": list(sites),
                     "quick": bool(quick), "levels": list(levels or [])}
    try:
        LAST_SEARCH.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def _zones():
    """Zonele pe care le poți bifa la căutare, de la cea mai apropiată la cea mai departe."""
    import sweep
    zi = lambda n: f"{n} {'zi' if n == 1 else 'zile'}"       # „1 zile” arată a bug
    out = [{"level": s["level"], "label": s["label"],
            "how": f"măturare completă, ultimele {zi(s['days'])}"} for s in sweep.SWEEPS]
    out += [{"level": s["level"], "label": s["label"],
             "how": f"căutare cu titluri din CV ({s['why']})"} for s in sweep.KEYWORD_ONLY]
    return sorted(out, key=lambda z: z["level"])


def _coverage():
    """Raportul ultimei măturări: cât spune LinkedIn că există vs. cât am strâns."""
    f = ROOT / "coverage.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return {}


def now():
    return datetime.now().isoformat(timespec="seconds")


JURNAL_RUNDA = ROOT / "ruleaza_zilnic.log"
# După atâtea minute fără niciun rând nou, runda e socotită oprită, chiar dacă n-a scris
# „--- gata”. Se întâmplă: runda de seară din 9 decembrie a scris 5 rânduri și s-a oprit.
# Cel mai lung gol măsurat într-o rundă vie e citirea descrierilor (câteva minute).
RUNDA_TACERE_MIN = 20


def _runda_live(n=60):
    """Ce face acum runda programată (ruleaza_zilnic.py), citit din jurnalul ei.

    Runda rulează în alt proces decât aplicația, deci nu-i putem vedea starea din memorie
    ca la căutările pornite din „Caută”. Jurnalul însă se scrie rând cu rând, cu oră, așa
    că ultima rundă e tot ce urmează după ultimul „pornesc”. Citim doar coada fișierului:
    jurnalul crește cu fiecare zi și nu are rost să-l citim tot la fiecare 5 secunde.
    """
    try:
        with open(JURNAL_RUNDA, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 200_000))
            linii = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return {"running": False, "lines": []}
    start = max((i for i, l in enumerate(linii) if "--- rundă" in l and "pornesc" in l), default=None)
    if start is None:
        return {"running": False, "lines": []}
    runda = [l for l in linii[start:] if l.strip()]

    def ora(linie):
        try:
            return datetime.strptime(linie[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None

    gata = any("--- gata în" in l for l in runda)
    ultima = next((ora(l) for l in reversed(runda) if ora(l)), None)
    tacuta = not ultima or (datetime.now() - ultima).total_seconds() > RUNDA_TACERE_MIN * 60
    salvari = [l for l in runda if "salvat după" in l]
    try:
        db_mtime = _jobs_mtime()
    except Exception:
        db_mtime = None
    return {
        "running": not gata and not tacuta,
        "stopped": not gata and tacuta,          # a pornit, n-a terminat, tace de mult
        "started": runda[0][:19], "title": runda[0][21:].strip(" -"),
        "last_at": ultima.isoformat(timespec="seconds") if ultima else None,
        "last_save": salvari[-1] if salvari else None,
        "db_mtime": db_mtime,
        "lines": runda[-n:],
    }


def _ultima_runda_gata(citeste=2_000_000):
    """Când s-a terminat ultima rundă programată și câte anunțuri noi a adus, din jurnal."""
    try:
        with open(JURNAL_RUNDA, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - citeste))
            linii = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for l in reversed(linii):
        m = re.match(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)  --- gata în .*?(\d+) noi", l)
        if m:
            return {"at": f"{m[1]}T{m[2]}", "new": int(m[3])}
    return None


def _jobs_mtime():
    return os.path.getmtime(jobfinder.DB)


# ---------- tracker.json ----------

def load_tracker():
    t = json.loads(TRACKER.read_text(encoding="utf-8")) if TRACKER.exists() else {}
    for k, v in (("apps", {}), ("activity", []), ("prefs", {"sites": DEFAULT_SITES}), ("seen", {}),
                 ("companies", {}),
                 # Verdictele tale din fila „Calibrare": {url: {verdict, ts, scor_atunci, ...}}.
                 # „scor_atunci" se scrie o dată și nu se mai atinge — scorurile sunt relative
                 # la restul bazei și se mișcă, iar un verdict dat la scorul 38 nu mai poate fi
                 # comparat cu scorul 44 pe care îl are același anunț peste o săptămână.
                 ("calibrare", {})):
        t.setdefault(k, v)
    return t


def save_tracker(t):
    tmp = TRACKER.with_suffix(".tmp")
    tmp.write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    # Pe Windows, înlocuirea dă „Access is denied” cât timp altcineva are fișierul
    # deschis (o citire din altă cerere, runda zilnică, antivirusul). Ține câteva
    # milisecunde, așa că mai încercăm, cu pauze tot mai lungi (~3 s în total).
    for incercare in range(12):
        try:
            tmp.replace(TRACKER)
            return
        except PermissionError:
            if incercare == 11:
                raise
            time.sleep(min(0.05 * (incercare + 1), 0.5))


def log_activity(t, kind, text, url=None):
    t["activity"].append({"ts": now(), "type": kind, "text": text, "url": url})


# ---------- răspunsuri din mail, de aprobat ----------
# Runda zilnică (mail_raspunsuri.py) scrie propunerile în mail_propuneri.json. Serverul
# doar le citește; ce decizi tu se scrie în mail_decizii.json, pe care îl scrie doar
# serverul. Așa fiecare fișier are un singur scriitor și nimeni nu calcă peste nimeni.
MAIL_PROPUNERI = ROOT / "mail_propuneri.json"
MAIL_DECIZII = ROOT / "mail_decizii.json"


def _json_sau(cale, implicit):
    try:
        return json.loads(cale.read_text(encoding="utf-8"))
    except Exception:
        return implicit


def mail_propuneri():
    """Propunerile încă nedecise și încă valabile: dacă între timp ai schimbat statusul
    de mână, propunerea nu mai are sens și nu o mai arătăm."""
    date = _json_sau(MAIL_PROPUNERI, {})
    decizii = _json_sau(MAIL_DECIZII, {})
    with lock:
        apps = load_tracker()["apps"]
    lista = [p for p in date.get("propuneri", []) if p.get("key") not in decizii
             and ((apps.get(p.get("url")) or {}).get("status") or "nou") == p.get("from")]
    return {"generat": date.get("generat"), "propuneri": lista}


def mail_decide(keys, aproba):
    """Aprobă (scrie statusul în tracker.json) sau respinge propunerile date. Oricum ar fi,
    decizia se ține minte, ca propunerea să nu mai apară la runda următoare."""
    import mailstatus
    valabile = {p["key"]: p for p in mail_propuneri()["propuneri"]}
    alese = [valabile[k] for k in keys if k in valabile]
    aplicate = 0
    with lock:
        if aproba and alese:
            t = load_tracker()
            aplicate = mailstatus.aplica(t, alese)
            for p in alese:
                log_activity(t, "status", "%s (din mail): %s · %s"
                             % (p["to"], p.get("company", ""), p.get("title", "")), p["url"])
            save_tracker(t)
        decizii = _json_sau(MAIL_DECIZII, {})
        for p in alese:
            decizii[p["key"]] = {"ts": now(), "aprobat": bool(aproba),
                                 "url": p["url"], "to": p["to"]}
        tmp = MAIL_DECIZII.with_suffix(".tmp")
        tmp.write_text(json.dumps(decizii, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(MAIL_DECIZII)
    return {"ok": True, "decise": len(alese), "aplicate": aplicate}


EVENT_LABEL = {"applied": "Aplicat", "email": "Mail trimis", "call": "Apel", "note": "Notă",
               "followup": "Follow-up", "status": "Status", "outreach": "Contactat",
               "cv": "CV ales"}


def company_key(name):
    return jobfinder.group_key({"company": name or "", "title": ""}).rstrip("|")


def update_company(c):
    """Blochează / deblochează o firmă și ține notițe despre ea (salarii, reputație, ce ai aflat)."""
    key = company_key(c["company"])
    with lock:
        t = load_tracker()
        comp = t["companies"].setdefault(key, {"name": c["company"], "contacts": []})
        if "blocked" in c:
            comp["blocked"] = bool(c["blocked"])
            comp["block_reason"] = (c.get("reason") or "").strip()
            log_activity(t, "company", (f"Firmă blocată: {c['company']}" + (f" ({comp['block_reason']})" if comp["block_reason"] else ""))
                         if comp["blocked"] else f"Firmă deblocată: {c['company']}")
        if "note" in c:
            comp["note"] = (c.get("note") or "").strip()
            comp["note_at"] = now()
        save_tracker(t)
        return comp


def add_contact(c):
    """Om contactat la o firmă (HR, recrutor, manager): rămâne la firmă, nu doar la un anunț."""
    key = company_key(c["company"])
    entry = {"ts": now(), "person": c.get("person", "").strip(), "role": c.get("role", "").strip(),
             "channel": c.get("channel", ""), "text": c.get("text", "").strip(), "url": c.get("url")}
    who = " – ".join(x for x in (entry["person"], entry["role"]) if x) or "cineva"
    with lock:
        t = load_tracker()
        comp = t["companies"].setdefault(key, {"name": c["company"], "contacts": []})
        comp["contacts"].append(entry)
        log_activity(t, "outreach", f"Contactat {who} @ {c['company']} prin {entry['channel']}"
                     + (f" ({entry['text']})" if entry["text"] else ""), c.get("url"))
        if c.get("url"):
            app = t["apps"].setdefault(c["url"], {"status": "nou", "history": [], "cv": None, "applied_at": None})
            for k in ("title", "company", "site"):
                if (c.get("job") or {}).get(k):
                    app[k] = c["job"][k]
            app["history"].append({"ts": now(), "type": "outreach", "text": f"{who} prin {entry['channel']}"})
        save_tracker(t)
        return comp


SNAPSHOT_FIELDS = ("description", "location", "salary", "workmode", "applicants", "seniority", "job_url_direct")


def job_snapshot(url):
    """Anunțul așa cum arăta la aplicare. LinkedIn șterge des anunțurile după ce se închid,
    iar invitația la interviu vine adesea după aceea. Dacă descrierea e scurtă, o citim acum."""
    db = jobfinder.load_db()
    job = db.get(url)
    if not job:
        return None
    if len(job.get("description", "")) < 400 and job["site"] in ("linkedin", "ejobs"):
        try:
            (signals.enrich_linkedin if job["site"] == "linkedin" else jobfinder.ro_boards.ejobs_enrich)(job)
        except Exception:
            pass  # fără rețea / blocat: păstrăm ce avem
    snap = {k: job.get(k, "") for k in SNAPSHOT_FIELDS}
    snap["saved_at"] = now()
    return snap


def job_si_rand(url):
    """Anunțul din bază și rândul lui punctat (None dacă nu e în bază)."""
    job = jobfinder.load_db().get(url)
    return job, next((r for r in get_rows() if r["url"] == url), None) if job else None


def intrare_calibrare(job, rand, verdict, motive, nota="", confirmat=False):
    """Forma unui verdict în tracker["calibrare"], aceeași de oriunde ar veni votul."""
    job, rand = job or {}, rand or {}
    return {"verdict": verdict, "ts": now(), "scor_atunci": rand.get("score"),
            "titlu": job.get("title", ""), "firma": job.get("company", ""),
            "site": job.get("site", ""), "familie": rand.get("family", ""),
            "nota": nota[:300], "contra_profil": motive, "confirmat": confirmat}


def verdict_din_ignorat(url, job_ev=None):
    """„Nu mă interesează” e și un „nu” la calibrare. Fără întrebare: dacă votul contrazice
    profilul, calib_context îl ține oricum deoparte de prag."""
    job, rand = job_si_rand(url)
    motive = calibrare.contra_profil(dict(job, url=url), rand, "nu_merita") if job else []
    return dict(intrare_calibrare(job or job_ev, rand, "nu_merita", motive), sursa="anunturi")


# ---------- CV-uri ----------
# Un CV = un nume de fișier din cv/, fără extensie: PDF-ul și Word-ul cu același nume sunt
# același CV. Cele din config.CVS își păstrează cheile de acolo, ca
# aplicările deja salvate să rămână legate de ele. Orice alt fișier pus în cv/ apare
# singur, cu cheia = numele fișierului. Numele afișat și anunțul pentru care l-ai făcut
# stau în tracker.json, la „cv_meta”, ca să le poți schimba din fila „CV-uri”.
CV_EXT = (".pdf", ".docx")
ARHIVA_CV = Path(config.CV_DIR) / "arhiva"


def _fisiere_cv():
    folder, grupe = Path(config.CV_DIR), {}
    for f in (sorted(folder.glob("*")) if folder.exists() else []):
        if f.is_file() and f.suffix.lower() in CV_EXT:
            grupe.setdefault(f.stem, {})[f.suffix.lower()[1:]] = f
    return grupe


def lista_cv(t=None):
    """{cheie: {name, files, versiune, de_baza, pentru, nota, copii}} pentru fiecare CV din cv/."""
    meta = (t if t is not None else load_tracker()).get("cv_meta", {})
    din_config = {Path(c["file"]).stem: k for k, c in config.CVS.items()}
    grupe = _fisiere_cv()
    for k, c in config.CVS.items():          # un CV din config fără fișier tot apare, gol
        grupe.setdefault(Path(c["file"]).stem, {})
    copii = sorted(f.name for f in ARHIVA_CV.glob("*")) if ARHIVA_CV.exists() else []
    out = {}
    for stem, fis in grupe.items():
        key = din_config.get(stem) or stem
        m, cfg = meta.get(key, {}), config.CVS.get(key, {})
        mtime = max((f.stat().st_mtime for f in fis.values()), default=None)
        out[key] = {"name": m.get("name") or cfg.get("name") or stem.replace("_", " "),
                    "files": sorted(fis),
                    "versiune": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else None,
                    "de_baza": key in config.CVS,
                    "pentru": m.get("pentru") or "", "nota": m.get("nota") or "",
                    "copii": [c for c in copii if c.startswith(stem + "_v")]}
    return out


def fisier_cv(key, ext="pdf"):
    stem = next((Path(c["file"]).stem for k, c in config.CVS.items() if k == key), key)
    f = Path(config.CV_DIR) / f"{stem}.{ext}"
    return f if f.parent == Path(config.CV_DIR) and f.exists() else None


def pastreaza_versiunea(key):
    """Copiază CV-ul, exact cum e acum, în cv/arhiva/<nume>_v<data fișierului>.<ext>.
    O singură copie pe versiune: dacă n-ai schimbat fișierul, copia există deja.
    Așa poți deschide oricând documentul trimis unei firme, chiar după ce ai modificat CV-ul.
    Întoarce (versiunea, numele copiei PDF)."""
    versiune, copie = None, None
    for ext in ("pdf", "docx"):
        f = fisier_cv(key, ext)
        if not f:
            continue
        mt = datetime.fromtimestamp(f.stat().st_mtime)
        nume = f"{f.stem}_v{mt.strftime('%Y-%m-%d_%H%M')}.{ext}"
        try:
            ARHIVA_CV.mkdir(exist_ok=True)
            if not (ARHIVA_CV / nume).exists():
                shutil.copy2(f, ARHIVA_CV / nume)
        except OSError:
            continue        # copia e un ajutor: dacă nu merge, aplicarea se salvează oricum
        if ext == "pdf" or not versiune:
            versiune, copie = mt.strftime("%Y-%m-%d %H:%M"), nume if ext == "pdf" else copie
    return versiune, copie


def add_event(ev):
    """Un eveniment pe un anunț: aplicare, mail, apel, notă, schimbare de status."""
    url, kind = ev["url"], ev["type"]
    job = ev.get("job") or {}
    applying = kind == "applied" or kind == "email"
    snap = job_snapshot(url) if applying else None   # în afara lock-ului: poate face o cerere pe rețea
    vot = verdict_din_ignorat(url, job) if kind == "status" and ev["status"] == "ignorat" else None
    with lock:
        t = load_tracker()
        app = t["apps"].setdefault(url, {"status": "nou", "history": [], "cv": None, "applied_at": None})
        era_ignorat = app["status"] == "ignorat"
        for k in ("title", "company", "site"):
            if job.get(k):
                app[k] = job[k]
        if snap and not app.get("snapshot"):
            app["snapshot"] = snap
        text = (ev.get("text") or "").strip()
        if kind == "applied":
            app["applied_at"] = app.get("applied_at") or now()
            app["cv"] = ev.get("cv") or app.get("cv")
            app["channel"] = ev.get("channel", "")
            app["status"] = "aplicat"
            if app["cv"]:
                app["cv_versiune"], app["cv_copie"] = pastreaza_versiunea(app["cv"])
            cv_name = lista_cv(t).get(app["cv"], {}).get("name", "-")
            text = f"cu CV {cv_name}, prin {app['channel'] or 'site'}" + (f". {text}" if text else "")
        elif kind == "status":
            app["status"] = ev["status"]
            if ev["status"] == "aplicat":   # fără dată, aplicarea lipsea din ținte și din pâlnie
                app["applied_at"] = app.get("applied_at") or now()
            text = ev["status"] + (f": {text}" if text else "")
        elif kind == "email" and app["status"] in ("nou", "salvat"):  # mailul direct e o aplicare
            app["status"] = "aplicat"
            app["applied_at"] = app.get("applied_at") or now()
            app["channel"] = "email"
            app["cv"] = ev.get("cv") or app.get("cv")
            if app["cv"]:
                app["cv_versiune"], app["cv_copie"] = pastreaza_versiunea(app["cv"])
        elif kind == "cv":
            # CV-ul ales mai târziu, la o aplicare veche (din importul LinkedIn, din Gmail).
            # Versiunea trimisă atunci nu se mai știe, deci nu inventăm una.
            app["cv"] = ev.get("cv") or None
            app.pop("cv_versiune", None); app.pop("cv_copie", None)
            app.pop("cv_presupus", None)   # l-ai ales tu, deci nu mai e presupus
            text = "CV: " + (lista_cv(t).get(app["cv"], {}).get("name") or "necunoscut")
        if ev.get("contact"):
            app["contact"] = ev["contact"]
        if "next_step" in ev:   # ce urmează și când (interviu, test, revin) — gol = șterge pasul
            step, date_ = (ev.get("next_step") or "").strip(), (ev.get("next_date") or "").strip()
            if step or date_:
                app["next"] = {"what": step, "when": date_, "set_at": now()}
                text = (text + " · " if text else "") + f"pas următor: {step}" + (f" ({date_})" if date_ else "")
            else:
                app.pop("next", None)
        if kind == "status" and ev["status"] in ("respins", "ignorat", "ofertă"):
            app.pop("next", None)   # dosar închis: nu mai are rost un pas următor
        if vot:
            t["calibrare"].setdefault(url, vot)   # un verdict dat din Calibrare rămâne cum e
        elif era_ignorat and app["status"] != "ignorat" \
                and (t["calibrare"].get(url) or {}).get("sursa") == "anunturi":
            del t["calibrare"][url]   # te-ai răzgândit: cade și votul venit din „Nu mă interesează”
        app["history"].append({"ts": now(), "type": kind, "text": text})
        who = f"{app.get('title', '')} @ {app.get('company', '')}".strip(" @")
        log_activity(t, kind, f"{EVENT_LABEL.get(kind, kind)}: {who} ({text})" if text else
                     f"{EVENT_LABEL.get(kind, kind)}: {who}", url)
        save_tracker(t)
        return app


# ---------- anunțuri ----------

# Un singur calcul al listei odată. Fără el, fiecare cerere /api/jobs venită în timpul
# unui calcul (refresh, a doua filă, pregătirea din fundal) pornea încă unul, iar toate
# se încetineau reciproc minute întregi. Cine vine în timpul calculului îl așteaptă pe
# cel pornit și primește același rezultat.
rows_lock = threading.RLock()     # RLock: sigur și dacă ceva din calcul cere iar lista


def get_rows():
    with rows_lock:
        return _get_rows()


_reguli_cache = {"mtime": None, "reguli": []}


def reguli_active():
    """Regulile de scor acceptate de tine în Calibrare și nescoase încă."""
    # Recitim tracker.json doar dacă s-a schimbat de la ultima citire (după data
    # modificării). Mai puține citiri = mai puține ciocniri cu o salvare.
    try:
        mtime = TRACKER.stat().st_mtime
    except OSError:
        mtime = None
    if mtime != _reguli_cache["mtime"]:
        _reguli_cache["reguli"] = [r for r in load_tracker()["prefs"].get("reguli_motive") or []
                                   if r.get("activ")]
        _reguli_cache["mtime"] = mtime
    return _reguli_cache["reguli"]


def _get_rows():
    mtime = jobfinder.DB.stat().st_mtime if jobfinder.DB.exists() else None
    reguli = reguli_active()
    if mtime != rows_cache["mtime"] or reguli != rows_cache["reguli"]:
        db = jobfinder.load_db()
        rows = jobfinder.build_rows(db, reguli=reguli)
        # Indeed cu link spre firmă se poate verifica; interfața află asta de aici, ca să
        # nu existe o a doua regulă scrisă în JS
        nr = numeroteaza(db)
        for r in rows:
            r["verif_direct"] = liveness.url_direct(db.get(r["url"]) or r) is not None
            r["nr"] = nr.get(r["url"])
        # Unde e postul pe site-ul firmei, aflat din celelalte anunțuri ale ei (cariere.py)
        pagini = cariere.pagini(db, rows, lambda j: jobfinder.group_key(j).split("|", 1)[0])
        for r in rows:
            r["cariere"] = pagini.get(r["url"])
            if (r["cariere"] or {}).get("fel") == "anunt":
                r["verif_direct"] = True    # se poate verifica: avem pagina postului la firmă
        rows_cache["rows"] = rows
        rows_cache["reguli"] = reguli
        rows_cache["mtime"] = mtime
    return rows_cache["rows"]


def prepare(url):
    """Pentru dialogul "Pregătește aplicarea": analiza potrivirii + promptul pentru Claude."""
    desc = full_description(url)                     # completă și formatată (o reia de pe site dacă trebuie)
    db = jobfinder.load_db()
    job = db.get(url)
    if not job:
        with lock:
            snap = load_tracker()["apps"].get(url, {})
        job = {"url": url, "title": snap.get("title", ""), "company": snap.get("company", ""),
               "location": (snap.get("snapshot") or {}).get("location", ""), "site": snap.get("site", "")}
        desc = (snap.get("snapshot") or {}).get("description", "")
    job = dict(job, description=desc or job.get("description", ""))
    matcher = fit.get() or fit.build(list(db.values()))   # deja construit de lista de anunțuri
    _, cv_key, _ = matcher.match(job)
    analysis = fit.analyze(job, signals.foreign_languages(job))
    cv_name = config.CVS[cv_key]["name"]
    return {"analysis": analysis, "cv_key": cv_key, "cv_name": cv_name,
            "prompt": fit.build_prompt(job, analysis, cv_key, cv_name), "has_description": bool(desc)}


def save_kit(url, kit, job):
    with lock:
        t = load_tracker()
        app = t["apps"].setdefault(url, {"status": "nou", "history": [], "cv": None, "applied_at": None})
        for k in ("title", "company", "site"):
            if (job or {}).get(k):
                app[k] = job[k]
        app["kit"] = {"text": kit.strip(), "saved_at": now()}
        if app["status"] == "nou":
            app["status"] = "salvat"
        app["history"].append({"ts": now(), "type": "note", "text": "kit de aplicare salvat"})
        log_activity(t, "kit", f"Kit de aplicare pregătit: {app.get('title', '')} @ {app.get('company', '')}", url)
        save_tracker(t)
        return app


def full_description(url):
    """Descrierea completă, pentru citit. Cele salvate înainte pe un singur rând (fără paragrafe)
    le reiau o dată de pe site, formatate, și le păstrez așa."""
    db = jobfinder.load_db()
    job = db.get(url)
    if not job:
        return ""
    desc = job.get("description", "")
    if "\n" not in desc and job["site"] in ("linkedin", "ejobs") and job.get("open") is not False:
        try:
            fresh = dict(job)
            ok = (signals.enrich_linkedin if job["site"] == "linkedin" else jobfinder.ro_boards.ejobs_enrich)(fresh)
            if ok and fresh.get("description"):
                desc = fresh["description"]
                with lock:
                    cur = jobfinder.load_db()
                    if url in cur:
                        cur[url]["description"] = desc
                        jobfinder.save_db(cur)
        except Exception:
            pass  # fără rețea: arătăm ce avem
    return desc


def _intrare_manuala(job):
    """Doar construiește anunțul și îi dă scorul. Nu atinge discul."""
    today = datetime.now().strftime("%Y-%m-%d")
    url = job["url"].strip()
    entry = {
        "url": url, "site": job.get("site") or "manual", "title": job["title"].strip(),
        "company": job.get("company", "").strip(), "location": job.get("location", "").strip() or config.HOME_CITY_FULL,
        "is_remote": "remote" in job.get("location", "").lower(), "date_posted": "",
        "description": job.get("description", "").strip(), "company_url": "", "job_url_direct": "",
        "emails": "", "track": config.PISTA_IMPLICITA, "first_seen": today, "last_seen": today, "manual": True,
    }
    res = jobfinder.score_job(entry)
    if res:
        entry["track"] = res[1]
    return entry


def _pune_in_baza(db, entry):
    """True dacă anunțul e nou. Pe unul știut nu suprascriem: păstrăm doar textul mai bogat."""
    url = entry["url"]
    if url in db:
        if len(entry["description"]) > len(db[url].get("description", "")):
            db[url]["description"] = entry["description"]
        return False
    db[url] = entry
    return True


def add_manual(job):
    """Anunț găsit de tine (OLX, BestJobs, LinkedIn etc.), ca să intre în evidență."""
    entry = _intrare_manuala(job)
    with lock:
        db = jobfinder.load_db()
        _pune_in_baza(db, entry)
        jobfinder.save_db(db)
        t = load_tracker()
        log_activity(t, "manual", f"Anunț adăugat manual: {entry['title']} @ {entry['company']} ({entry['site']})", url=entry["url"])
        save_tracker(t)
    return entry


def add_manual_bulk(jobs):
    """Mai multe anunțuri dintr-o listă (o pagină de pe OLX, de pildă), într-o singură trecere.

    De ce separat de add_manual: baza are 16 MB, iar add_manual o citește și o rescrie
    la fiecare anunț. Pentru 374 de anunțuri ar fi 6 GB de scrieri și câteva minute de
    așteptare, pentru un rezultat identic. Aici citim o dată și scriem o dată.
    Și în jurnal lăsăm un singur rând: 374 de rânduri „adăugat manual" ar îngropa
    activitatea reală dintr-o zi.
    """
    noi, stiute = [], 0
    with lock:
        db = jobfinder.load_db()
        for job in jobs:
            if not (job.get("url") or "").strip() or not (job.get("title") or "").strip():
                continue
            entry = _intrare_manuala(job)
            if _pune_in_baza(db, entry):
                noi.append(entry)
            else:
                stiute += 1
        jobfinder.save_db(db)
        t = load_tracker()
        sursa = (jobs[0].get("site") if jobs else "") or "manual"
        log_activity(t, "manual", f"Import {sursa}: {len(noi)} anunțuri noi, {stiute} erau deja în bază")
        save_tracker(t)
    return {"added": len(noi), "known": stiute,
            "top": sorted(({"title": e["title"], "company": e["company"],
                            "score": (jobfinder.score_job(e) or [0])[0]} for e in noi),
                          key=lambda r: -r["score"])[:15]}


def import_applied(rows, status, cv):
    """Marchează în bloc aplicările citite din pagina LinkedIn „Job tracker”.

    Anunțurile necunoscute intră în bază; cele deja marcate ca aplicate se sar, ca
    reimportul să nu strice datele pe care le-ai completat tu (CV, note, pași).
    """
    today = datetime.now().strftime("%Y-%m-%d")
    added = marked = skipped = 0
    with lock:
        db = jobfinder.load_db()
        t = load_tracker()
        for r in rows:
            url = clip.canonical_url(r.get("url", "").strip())
            if not url or not r.get("title"):
                continue
            if url not in db:
                entry = {
                    "url": url, "site": r.get("site") or "linkedin", "title": r["title"],
                    "company": r.get("company", ""), "location": r.get("location", ""),
                    "is_remote": "remote" in (r.get("location") or "").lower(),
                    "date_posted": "", "description": "", "company_url": "", "job_url_direct": "",
                    "emails": "", "track": config.PISTA_IMPLICITA, "first_seen": today, "last_seen": today,
                    "manual": True,
                }
                res = jobfinder.score_job(entry)
                if res:
                    entry["track"] = res[1]
                if r.get("closed"):
                    entry["open"] = False
                    entry["closed_at"] = today
                db[url] = entry
                added += 1
            app = t["apps"].setdefault(url, {"status": "nou", "history": [], "cv": None, "applied_at": None})
            if app.get("applied_at"):      # deja marcat de tine: nu îl atingem
                skipped += 1
                continue
            app.update({"title": r["title"], "company": r.get("company", ""),
                        "site": r.get("site") or "linkedin",
                        "applied_at": r.get("applied_at") or now(), "cv": cv,
                        "channel": (r.get("site") or "linkedin").title(), "status": status})
            app["history"].append({"ts": app["applied_at"], "type": "applied",
                                   "text": f"import din LinkedIn Job Tracker ({r.get('applied_text', '')})"})
            marked += 1
        jobfinder.save_db(db)
        log_activity(t, "import", f"Import din LinkedIn: {added} anunțuri noi, {marked} aplicări marcate")
        save_tracker(t)
    return {"added": added, "marked": marked, "skipped": skipped}


def linkedin_lookup(q, limit=12):
    """Caută live pe LinkedIn un anunț care nu e în baza ta (ex: ai aplicat direct acolo)."""
    import sweep
    from urllib.parse import quote
    out = []
    for loc in (config.HOME_CITY_FULL, config.HOME_COUNTRY):
        try:
            url = (f"{sweep.API}?keywords={quote(q)}&location={quote(loc)}"
                   f"&f_TPR=r5184000&start=0")     # ultimele 60 de zile
            for c in sweep.parse_cards(sweep._get(url)):
                if not any(o["url"] == c["url"] for o in out):
                    out.append(c)
        except Exception as e:
            print(f"   căutare LinkedIn eșuată: {e}", flush=True)
        if len(out) >= limit:
            break
    return out[:limit]


# ---------- căutare în fundal ----------

class LogWriter(io.TextIOBase):
    def write(self, s):
        for line in s.splitlines():
            if line.strip():
                search_state["log"].append(line.rstrip())
        return len(s)


def calib_context(t, db=None):
    """Verdictele cu ancora pe profil aplicată și pragul de referință de acum.

    Verdictele date înainte să existe ancora n-au câmpul `contra_profil`; îl calculăm
    aici, în memorie (nu se scrie în evidență), ca să nu tragă nici ele pragul.
    """
    db = db if db is not None else jobfinder.load_db()
    rows = {r["url"]: r for r in get_rows()}
    c = {}
    for url, x in (t.get("calibrare") or {}).items():
        x = dict(x)
        # Recalculăm la fiecare citire tot ce n-ai confirmat explicit: când profilul se
        # schimbă (un oraș sau o familie nouă), verdictele vechi trebuie
        # judecate după regula de acum, nu după cea din ziua votului.
        if not x.get("confirmat") and url in db:
            x["contra_profil"] = calibrare.contra_profil(dict(db[url], url=url), rows.get(url),
                                                         x.get("verdict"))
            x["_retro"] = True
        c[url] = x
    pc = (t.get("prefs") or {}).get("prag_calibrat") or {}
    ref = pc.get("valoare")
    if not isinstance(ref, (int, float)):
        ref = taietura_scor(rows, "p90")
    return dict(t, calibrare=c), rows, ref


def taietura_scor(rows, prag):
    """Pragul relativ: „p75" = cele mai bune 25% din baza vie. Un număr rămâne număr.

    De ce relativ: scorul se calculează față de restul bazei (p95 pentru potrivire, IDF
    pe titluri), deci se mută odată cu ea. Aici era scris 60, iar baza a crescut la
    ~9.900 de anunțuri: pragul ăla lăsa 14 anunțuri în total, așa că verificarea părea
    că n-are ce face. Un prag fix pe o scară care se mișcă moare în liniște.

        De ce doar pe familiile tale: „cele mai bune 5%" din toată baza taia la 44, pentru că
    jumatate din bază sunt munci pe care nu le faci — strungari, macaragii, sudori. Mediana
    lor trage pragul în jos, așa că filtrul lăsa să treacă 15 anunțuri de pe OLX cu scorul
    exact pe tăietură. Pe anunțurile cu familie, aceeași cerere taie la 50. Familia doar
    CALCULEAZĂ pragul, nu filtrează lista: „Product Manager", cel mai bine punctat anunț
    din bază, a stat în afara familiilor până azi, iar un filtru l-ar fi scos.
    """
    if not str(prag).startswith("p"):
        return float(prag)
    familie = [r for r in rows.values() if r.get("family")]
    baza = familie if len(familie) >= 20 else list(rows.values())
    scoruri = sorted(r["score"] for r in baza if r.get("open") is not False)
    if len(scoruri) < 20:
        return 0
    return scoruri[int(len(scoruri) * int(str(prag)[1:]) / 100)]


def check_targets(db, t, limit, urls=None, zile=14, prag="p75", nivel=5):
    """Ce verificăm: anunțurile cerute explicit, apoi cele din evidența ta, apoi cele
    care trec filtrele — proaspete pentru site-ul lor și bine punctate.

    De ce filtrăm pe vechime, nu mai măturăm tot: LinkedIn ne lasă un anunț la 7 secunde,
    deci 1.977 de anunțuri neverificate înseamnă 3,8 ore. Aceleași anunțuri care contează,
    tăiate pe ultimele două săptămâni (o săptămână pe LinkedIn) și peste p75, sunt sub 100
    — zece minute. Anunțurile din evidența ta intră oricum, oricât de vechi: acolo te
    interesează ce s-a întâmplat cu aplicarea ta, nu dacă anunțul mai e proaspăt.

    `nivel`: pragul de apropiere, ca în interfață. Lipsea cu totul, așa că verificarea
    cheltuia timp pe anunțuri on-site în alte orașe — 3.596 de anunțuri la care nu poți
    aplica fără să te muți. Nu are rost să afli dacă s-au închis.
    """
    if urls:
        return [db[u] for u in urls if u in db and liveness.verificabil(db[u])][:limit]
    tracked = sorted((db[u] for u, a in t["apps"].items()
                      if u in db and a.get("status") not in ("ignorat", "respins")
                      and liveness.needs_check(db[u])),
                     key=lambda j: j.get("checked_at") or "")   # cele neverificate de cel mai mult timp
    rows = {r["url"]: r for r in get_rows()}
    taietura = taietura_scor(rows, prag)
    good = sorted((j for u, j in db.items()
                   if u in rows and rows[u]["score"] >= taietura and rows[u]["risk"] < 50
                   and (rows[u].get("level") or 9) <= nivel
                   and not liveness.prea_vechi(j, zile, rows[u].get("age"))
                   and u not in t["apps"] and liveness.needs_check(j)),
                  key=lambda j: -rows[j["url"]]["score"])

    # Bugetul se împarte în două, nu se pune cap la cap. Altfel: cu multe aplicări în
    # evidență, câteva sute așteptau o reverificare — singure umpleau limita de 80, iar
    # anunțurile alese de filtre n-ar fi fost verificate NICIODATĂ. Jumătate fiecare, și
    # ce rămâne nefolosit de o parte trece la cealaltă.
    jumatate = limit // 2
    din_evidenta, filtrate = tracked[:jumatate], good[:limit - jumatate]
    if len(din_evidenta) < jumatate:
        filtrate = good[:limit - len(din_evidenta)]
    elif len(filtrate) < limit - jumatate:
        din_evidenta = tracked[:limit - len(filtrate)]
    return din_evidenta + filtrate


def run_check(db, targets, log):
    if not targets:
        log("Nimic de verificat (totul a fost verificat în ultimele 2 zile).")
        return 0
    log(f"Verific dacă mai sunt active {len(targets)} anunțuri...")
    _, closed = liveness.check_many(targets, len(targets), log, pagini_firmei())
    with lock:
        fresh = jobfinder.load_db()   # copiem doar câmpurile noi peste fișierul de pe disc
        for j in targets:
            if j["url"] in fresh:
                for k in ("open", "checked_at", "closed_at", "checked_via"):
                    if k in j:
                        fresh[j["url"]][k] = j[k]
        jobfinder.save_db(fresh)
    return closed


def pagini_firmei():
    """{url: pagina aceluiași post pe site-ul firmei}, doar unde o știm exact."""
    return {r["url"]: r["cariere"]["url"] for r in get_rows()
            if (r.get("cariere") or {}).get("fel") == "anunt"}


def check_one(url):
    """Verifica un singur anunt, acum, si scrie rezultatul. Folosit la butonul Aplica:
    e singurul moment in care chiar conteaza daca mai primeste aplicari."""
    db = jobfinder.load_db()
    job = db.get(url)
    pagina = pagini_firmei().get(url)
    if not job or not (liveness.verificabil(job) or pagina):
        return {"open": None, "why": "nu se poate verifica"}
    rez = liveness.check(job, pagina)
    with lock:
        fresh = jobfinder.load_db()
        if url in fresh:
            for k in ("open", "checked_at", "closed_at", "checked_via"):
                if k in job:
                    fresh[url][k] = job[k]
            jobfinder.save_db(fresh)
    out = {"open": job.get("open"), "checked_at": job.get("checked_at")}
    if rez is None:
        # „nu știu" trebuie să arate altfel decât „activ": butonul spune de ce
        out["why"] = liveness.motiv_necunoscut(job)
    return out


def start_check(urls=None, limit=80, zile=14, prag="p75", nivel=5):
    search_state.update(running=True, kind="check", log=[], sites=[], started=now(), finished=None,
                        new=None, closed=None)
    try:
        with lock:
            t = load_tracker()
        db = jobfinder.load_db()
        closed = run_check(db, check_targets(db, t, limit, urls, zile, prag, nivel),
                           search_state["log"].append)
        search_state["closed"] = closed
        with lock:
            t = load_tracker()
            log_activity(t, "check", f"Verificare anunțuri: {closed} închise")
            save_tracker(t)
    except Exception as e:  # verificarea nu trebuie să oprească aplicația
        search_state["log"].append(f"EROARE: {e}")
    finally:
        search_state.update(running=False, finished=now())


def run_search(sites, quick, levels=None, remember=True):
    """`remember=False`: caută, dar nu schimbă bifele salvate din tab-ul „Caută”.

    Există pentru butonul „remote UE + global”, care cere nivelele 4-5 o singură dată, la
    comandă. Fără asta, o apăsare îți rescria preferințele cu sites=[linkedin, indeed] și
    levels=[4, 5], iar la următoarea deschidere a tab-ului găseai bifate doar zonele
    îndepărtate — adică butonul schimba tăcut ce caută rundele pornite de mână după el.
    """
    auto = [s for s in sites if s in jobfinder.AUTO_SITES]
    search_state.update(running=True, kind="search", log=[], sites=sites, started=now(), finished=None,
                        new=None, closed=None)
    if remember:
        with lock:
            t = load_tracker()
            t["prefs"]["sites"] = sites
            if levels:
                t["prefs"]["levels"] = levels
            save_tracker(t)
    try:
        if auto:
            with redirect_stdout(LogWriter()):
                db = jobfinder.collect(auto, quick=quick, levels=levels)
            search_state["new"] = db.get("__meta__", {}).get("new", 0)
            # după căutare: verifică ce ai în evidență și cele mai bune anunțuri (max 60)
            with lock:
                t = load_tracker()
            fresh = jobfinder.load_db()
            search_state["closed"] = run_check(fresh, check_targets(fresh, t, 60), search_state["log"].append)
        else:
            search_state["log"].append("Niciun site automat bifat.")
            search_state["new"] = 0
    except Exception as e:  # căutarea nu trebuie să oprească aplicația
        search_state["log"].append(f"EROARE: {e}")
    finally:
        _mark_searched(sites, search_state["new"] or 0, quick=quick, levels=levels)
        names = [jobfinder.AUTO_SITES.get(s) or jobfinder.MANUAL_SITES.get(s, s) for s in sites]
        with lock:
            t = load_tracker()
            log_activity(t, "search", f"Căutare pe {', '.join(names)}: {search_state['new'] or 0} anunțuri noi"
                         + (f", {search_state['closed']} închise" if search_state["closed"] else ""))
            save_tracker(t)
        search_state.update(running=False, finished=now())


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        # Compresie pentru răspunsurile mari: lista de anunțuri avea 26 MB necomprimată.
        # Nivelul 1 e cel mai rapid și tot scoate majoritatea câștigului la JSON.
        gz = len(data) > 100_000 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:
            data = gzip.compress(data, 1)
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if gz:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except (ConnectionError, TimeoutError):
            # Clientul a plecat cât timp pregăteam răspunsul: refresh, tab închis, sau
            # ai navigat în altă parte. /api/jobs durează ~10 secunde pe o bază mare,
            # deci fereastra în care se poate întâmpla e largă. Răspunsul n-are unde să
            # ajungă, deci îl lăsăm să cadă în loc să-l ridicăm ca eroare.
            self.close_connection = True

    def _send_jobs(self):
        # Lista e aceeași până se recalculează, deci o serializăm și o comprimăm o singură
        # dată. Fără cache, comprimarea la fiecare deschidere adăuga ~0,5 s pe localhost.
        raw, gz = jobs_payload()
        use_gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
        data = gz if use_gz else raw
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            if use_gz:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    def _file(self, path, ctype):
        if not path.exists():
            return self._send(404, {"error": f"lipsește {path.name}"})
        self._send(200, path.read_bytes(), ctype)

    def do_GET(self):
        p = urlparse(self.path).path
        if p in ("/", "/index.html"):
            return self._file(ROOT / "app.html", "text/html; charset=utf-8")
        if p == "/workday_kit.html":
            tpl = (ROOT / "workday_kit_template.html").read_text(encoding="utf-8")
            kit = [[sec, [[k, v] for k, v in fields]] for sec, fields in profile_data.workday_kit()]
            html = tpl.replace("__KIT__", json.dumps(kit, ensure_ascii=False))
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if p == "/formhand.json":
            # Fișier de import pentru extensia Formhand (Firefox), generat din profile_data.py.
            import formhand
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="formhand_import.json"')
            data = formhand.as_json().encode("utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        if p == "/api/find":
            q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0].strip()
            if len(q) < 3:
                return self._send(400, {"error": "scrie cel puțin 3 litere"})
            return self._send(200, {"jobs": linkedin_lookup(q)})
        if p == "/import":
            return self._send(200, importer.bookmarklet_page(PORT).encode("utf-8"),
                               "text/html; charset=utf-8")
        if p == "/scor":
            return self._send(200, scorepage.page(PORT, fit.CV_PROBLEMS).encode("utf-8"),
                               "text/html; charset=utf-8")
        if p == "/api/score":
            url = (parse_qs(urlparse(self.path).query).get("url") or [""])[0]
            db = jobfinder.load_db()
            job = db.get(url)
            if not job:
                return self._send(404, {"error": "anunț necunoscut"})
            # Modelul e deja construit de lista de anunțuri; reconstruirea la fiecare click
            # făcea dialogul de scor să aștepte ~10 secunde.
            fit.get() or fit.build([v for k, v in db.items() if k != "__meta__"])
            parts = jobfinder.score_parts(job)
            return self._send(200, parts or {"error": "anunț exclus (intern/student)"})
        if p == "/api/cardinfo":
            # Panoul „De ce se potrivește” de pe carduri: defalcarea scorului + ce termeni
            # din anunț ai în CV și ce lipsește. O cerere pentru toată pagina (max 60 de
            # anunțuri), nu câte una pe card.
            urls = (parse_qs(urlparse(self.path).query).get("url") or [])[:60]
            db = jobfinder.load_db()
            fit.get() or fit.build([v for k, v in db.items() if k != "__meta__"])
            out = {}
            for u in urls:
                job = db.get(u)
                if not job:
                    continue
                parts = jobfinder.score_parts(job) or {}
                a = fit.analyze(job) if len(job.get("description") or "") >= 200 else None
                out[u] = {"plus": parts.get("plus", []), "minus": parts.get("minus", []),
                          "priors": parts.get("priors", {}),
                          "have": a["have"] if a else None, "missing": a["missing"] if a else None,
                          "coverage": a["coverage"] if a else None}
            return self._send(200, out)
        if p == "/autofill":
            return self._send(200, autofill.page(PORT).encode("utf-8"), "text/html; charset=utf-8")
        if p.startswith("/cv-arhiva/"):
            # O versiune păstrată la aplicare. Doar nume simple din cv/arhiva/, fără căi.
            nume = unquote(p[len("/cv-arhiva/"):])
            f = ARHIVA_CV / nume
            if "/" in nume or "\\" in nume or not f.is_file():
                return self._send(404, {"error": "copie necunoscută"})
            return self._file(f, "application/pdf" if f.suffix == ".pdf" else
                              "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        if p.startswith("/cv/"):
            ext = (parse_qs(urlparse(self.path).query).get("f") or ["pdf"])[0]
            f = fisier_cv(unquote(p[4:]), "docx" if ext == "docx" else "pdf")
            if not f:
                return self._send(404, {"error": "CV necunoscut"})
            return self._file(f, "application/pdf" if f.suffix == ".pdf" else
                              "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        if p == "/clip":
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            prefill = clip.parse(q)
            with lock:
                t = load_tracker()
            in_db = prefill["url"] in jobfinder.load_db()
            existing = t["apps"].get(prefill["url"], {}).get("status") or ("nou" if in_db else None)
            return self._send(200, clip.page(prefill, existing).encode("utf-8"), "text/html; charset=utf-8")
        if p == "/api/reviews":
            company = parse_qs(urlparse(self.path).query).get("company", [""])[0]
            entry = reviews.lookup(company, force="force" in self.path)
            rows_cache["mtime"] = None          # scorul ține cont de review-uri: recalculăm lista
            return self._send(200, entry)
        if p == "/api/prepare":
            url = parse_qs(urlparse(self.path).query).get("url", [""])[0]
            return self._send(200, prepare(url))
        if p == "/api/description":
            url = parse_qs(urlparse(self.path).query).get("url", [""])[0]
            return self._send(200, {"description": full_description(url)})
        if p == "/api/bookmarklet":
            return self._send(200, {"code": clip.BOOKMARKLET, "autofill": autofill.bookmarklet(),
                                    "profile_missing": profile_data.summary()["missing"]})
        if p == "/api/jobs":
            # Fără „snippet” (începutul descrierii, ~jumătate din volum): lista nu-l
            # afișează, iar „Descriere” cere textul complet la click (/api/description).
            return self._send_jobs()
        if p == "/api/tracker":
            with lock:
                return self._send(200, load_tracker())
        if p == "/api/mail_propuneri":
            return self._send(200, mail_propuneri())
        if p == "/api/calibrare":
            # Ce ține anunțul ăsta de tine: anii ceruți vs anii tăi pe familia rolului,
            # CV-ul mai apropiat, și ce poți scrie sincer. Un singur anunț per cerere:
            # se cheamă când deschizi cardul, nu pentru toată lista.
            url = parse_qs(urlparse(self.path).query).get("url", [""])[0]
            db = jobfinder.load_db()
            job = db.get(url)
            if not job:
                return self._send(404, {"error": "anunțul nu e în bază"})
            job = dict(job, url=url)
            with lock:
                t = load_tracker()
                dat = (t.get("calibrare") or {}).get(url)
                intr = (t.get("intrebari") or {}).get(url, [])
            return self._send(200, {"ani": calibrare.potrivire_ani(job),
                                    "cv": calibrare.cv_potrivit(job),
                                    "verdict": dat, "intrebari": intr})
        if p == "/api/calibrare_raport":
            # Ce se poate învăța din verdictele de până acum. Nu schimbă nimic: propune.
            with lock:
                t = load_tracker()
            tc, _, ref = calib_context(t)
            rap = calibrare.invata(tc, ref)
            rap["prag_calibrat"] = (t.get("prefs") or {}).get("prag_calibrat")
            return self._send(200, rap)
        if p == "/api/calibrare_istoric":
            # Tot ce ai judecat, zi cu zi, cu pragul de atunci, scorul de atunci și de acum,
            # întrebările puse și răspunsurile lor.
            with lock:
                t = load_tracker()
            db = jobfinder.load_db()
            tc, rows, ref = calib_context(t, db)
            ist = calibrare.istoric(tc, list(rows.values()), ref)
            intr = []
            for url, lst in (t.get("intrebari") or {}).items():
                for q in lst:
                    intr.append(dict(q, url=url, titlu=(db.get(url) or {}).get("title", ""),
                                     firma=(db.get(url) or {}).get("company", "")))
            intr.sort(key=lambda q: q.get("ts", ""), reverse=True)
            ist["intrebari"] = intr
            ist["prag_calibrat"] = (t.get("prefs") or {}).get("prag_calibrat")
            return self._send(200, ist)
        if p == "/api/ats":
            with lock:
                return self._send(200, ats.flags(load_tracker()))
        if p == "/api/meta":
            return self._send(200, {
                "auto_sites": jobfinder.AUTO_SITES, "manual_sites": jobfinder.MANUAL_SITES,
                "coverage": _coverage(), "last_search": _last_search(),
                "ultima_runda": _ultima_runda_gata(),
                "zones": _zones(), "cv_problems": fit.CV_PROBLEMS,
                # tiparele de rol, ca statistica „unde se pierde” să grupeze la fel ca punctarea
                "role_families": config.ROLE_FAMILIES,
                "motive_ignorat": [{"k": k, "text": text, "conteaza": c,
                                    "detalii": [{"k": m, "text": d} for m, d in det.items()]}
                                   for k, (text, c, det) in calibrare.MOTIVE_IGNORAT.items()],
                "version": config.VERSION,
                # Nume, semnătură și frazele din mailuri: stau în profile_data.py.
                "profil": profile_data.profil(),
                # Nivelele de apropiere, cu numele lor: cheile vin din config (orașul tău),
                # deci interfața nu are voie să le aibă scrise în ea.
                "levels": {str(k): v for k, v in sorted(sweep.LEVEL_NAMES.items())},
                # Orașul vine din config, ca textele de mail să nu-l aibă scris în ele.
                "home": {"city": config.HOME_CITY, "region": config.HOME_REGION,
                         "country": config.HOME_COUNTRY},
                # Fereastra de vechime pe site: interfața o primește de aici, ca regula
                # să existe într-un singur loc (liveness.FEREASTRA_SITE).
                "fereastra_site": liveness.FEREASTRA_SITE,
                # Site-urile pe care nu se poate verifica dacă un anunț mai e activ.
                # Interfața le primește de aici, nu le are scrise în ea: setul se schimbă
                # (Indeed a intrat după 401 de încercări fără niciun răspuns).
                "neverificabile": sorted(liveness.UNCHECKABLE),
                # Site-urile unde te uiți la tot ce apare, indiferent de scor (OLX).
                # Vine din config, nu scris în interfață: regula stă într-un singur loc.
                "site_fara_prag": sorted(config.SITE_FARA_PRAG),
                # Podeaua de sub scutire: scutite de pragul relativ, dar nu și de minimul ăsta.
                "site_fara_prag_minim": config.SITE_FARA_PRAG_MINIM,
                "site_priority": jobfinder.SITE_PRIORITY,
                "manual_links": jobfinder.manual_links(),
                "cvs": {k: v["name"] for k, v in lista_cv().items()},
                "goals": {"apply": config.DAILY_APPLY_GOAL, "outreach": config.DAILY_OUTREACH_GOAL,
                          "queue": config.TODAY_QUEUE_SIZE},
                "track_cv": {name: next((k for k, c in config.CVS.items() if c["file"] == t["cv"]), config.CV_IMPLICIT)
                             for name, t in config.TRACKS.items()},
            })
        if p == "/api/cvs":
            return self._send(200, lista_cv())
        if p == "/api/search":
            return self._send(200, search_state | {"log": search_state["log"][-80:]})
        if p == "/api/cod":
            return self._send(200, stare_cod())
        if p == "/api/runda":
            return self._send(200, _runda_live())
        self._send(404, {"error": "nu există"})

    def _import(self, p, raw):
        """Pagina de confirmare, apoi importul propriu-zis."""
        form = parse_qs(raw.decode("utf-8", "replace"))
        try:
            rows = json.loads((form.get("payload") or ["[]"])[0])
        except ValueError:
            return self._send(400, {"error": "date invalide"})
        if p == "/import":
            rows = importer.prepare(rows, (form.get("tab") or [""])[0])
            out = importer.page(rows, set(jobfinder.load_db()), PORT)
        else:
            res = import_applied(rows, (form.get("status") or ["aplicat"])[0],
                                 (form.get("cv") or [config.CV_IMPLICIT])[0])
            out = importer.done_page(res, PORT)
        return self._send(200, out.encode("utf-8"), "text/html; charset=utf-8")

    def _de_la_mine(self):
        """Cererea vine din paginile aplicației, nu de pe alt site deschis în browser?
        Browserul pune singur „Origin” (de unde vine cererea); o pagină nu-l poate falsifica.
        Lipsește la programele care nu sunt browsere, deci pe acelea le lăsăm."""
        gazde = {f"{h}:{self.server.server_address[1]}" for h in ("127.0.0.1", "localhost")}
        origine = self.headers.get("Origin")
        return self.headers.get("Host") in gazde and \
            (not origine or origine in {"http://" + g for g in gazde})

    def do_POST(self):
        p = urlparse(self.path).path
        # Singura excepție: /import, trimis din pagina LinkedIn. Doar arată o listă de confirmat.
        if p != "/import" and not self._de_la_mine():
            return self._send(403, {"error": "cerere venită de pe alt site"})
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        # Importul din LinkedIn vine ca formular trimis din pagina lor, nu ca JSON:
        # asa nu trebuie sa deschidem adresa locala catre orice site prin CORS.
        if p in ("/import", "/import/confirm"):
            return self._import(p, raw)
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return self._send(400, {"error": "JSON invalid"})
        if p == "/api/event":
            if not body.get("url") or body.get("type") not in EVENT_LABEL:
                return self._send(400, {"error": "lipsește url sau tip"})
            return self._send(200, add_event(body))
        if p == "/api/manual":
            if not body.get("url") or not body.get("title"):
                return self._send(400, {"error": "link-ul și titlul sunt obligatorii"})
            return self._send(200, add_manual(body))
        if p == "/api/manual-bulk":
            if not isinstance(body.get("jobs"), list) or not body["jobs"]:
                return self._send(400, {"error": "trebuie o listă „jobs” cu cel puțin un anunț"})
            return self._send(200, add_manual_bulk(body["jobs"][:2000]))
        if p == "/api/prefs":
            # Alegerile din interfață (ce zone intră în „Azi”) trebuie să supraviețuiască
            # unui refresh. Merge, nu înlocuiește: altfel un ecran ar șterge ce a scris altul.
            if not isinstance(body, dict):
                return self._send(400, {"error": "trebuie un obiect"})
            with lock:
                t = load_tracker()
                t["prefs"].update(body)
                save_tracker(t)
                return self._send(200, {"ok": True, "prefs": t["prefs"]})
        if p == "/api/calibrare":
            # Verdictul tău pe un anunț: „merită" / „nu merită" / „nu știu".
            #
            # Scriem și SCORUL DE ACUM, nu doar verdictul. Scorul e relativ la restul bazei
            # și se mișcă singur: același anunț avea 38 săptămâna trecută și 44 azi. Fără
            # scorul din clipa verdictului, peste o lună n-am mai putea răspunde la singura
            # întrebare pentru care strângem verdictele — „de la ce scor în sus zici da?".
            url, verdict = body.get("url"), body.get("verdict")
            if not url or verdict not in ("merita", "nu_merita", "nu_stiu"):
                return self._send(400, {"error": "lipsește url sau verdictul nu e valid"})
            job, rand = job_si_rand(url)
            nota = (body.get("nota") or "").strip()
            # Ancora pe profil: un verdict care contrazice profilul cere confirmare. Abia la
            # a doua trimitere, cu `confirmat`, se salvează, și atunci stă deoparte de prag.
            motive = calibrare.contra_profil(dict(job, url=url), rand, verdict) if job else []
            if motive and not body.get("confirmat"):
                return self._send(200, {"ok": False, "confirma": motive})
            if motive and verdict == "nu_merita" and not nota:
                return self._send(200, {"ok": False, "confirma": motive, "cere_nota": True})
            with lock:
                t = load_tracker()
                # O notă cu semn de întrebare e o întrebare: primește răspuns din anunț.
                if job and "?" in nota:
                    t.setdefault("intrebari", {}).setdefault(url, []).append(
                        dict(intrebari.raspunde(dict(job, url=url), nota, rand),
                             intrebare=nota[:300], ts=now()))
                t.setdefault("calibrare", {})[url] = intrare_calibrare(
                    job, rand, verdict, motive, nota, confirmat=bool(motive))
                save_tracker(t)
            return self._send(200, {"ok": True, "cate": len(t["calibrare"]),
                                    "contra_profil": motive})
        if p == "/api/calibrare_motiv":
            # De ce „Nu mă interesează”. Lista motivelor și regula lor stau în calibrare.py.
            url, categorie, motiv = body.get("url"), body.get("categorie"), body.get("motiv")
            text = (body.get("text") or "").strip()
            if not url or motiv not in calibrare.MOTIVE_IGNORAT.get(categorie, ("", False, {}))[2]:
                return self._send(400, {"error": "lipsește url sau motivul nu e valid"})
            if categorie == "altceva" and not text:
                return self._send(400, {"error": "scrie pe scurt motivul"})
            with lock:
                t = load_tracker()
                x = t["calibrare"].get(url)
                if not x or x.get("sursa") != "anunturi":
                    return self._send(404, {"error": "anunțul nu are un vot venit din „Nu mă interesează”"})
                calibrare.aplica_motiv(x, categorie, motiv, text)
                save_tracker(t)
            return self._send(200, {"ok": True})
        if p == "/api/regula_motiv":
            # Accepți sau scoți o regulă de scor. La acceptare recalculăm propunerile pe server:
            # se poate aplica doar o regulă care chiar iese din verdictele tale.
            termen, actiune = body.get("termen"), body.get("actiune")
            with lock:
                t = load_tracker()
                reguli = t["prefs"].setdefault("reguli_motive", [])
                if actiune == "aplica":
                    pr = next((x for x in calibrare.propuneri_motive(list(t["calibrare"].values()), reguli)
                               if x["regula"] and x["regula"]["termen"] == termen), None)
                    if not pr:
                        return self._send(400, {"error": "regula nu mai e printre propuneri"})
                    reguli.append(dict(pr["regula"], motiv=pr["motiv"], verdicte=pr["verdicte"],
                                       sursa="calibrare", ts=now(), activ=True))
                    log_activity(t, "note", f"Regulă de scor: „{termen}” în titlu, -{pr['regula']['puncte']}")
                elif actiune == "scoate":
                    r = next((r for r in reguli if r["termen"] == termen and r.get("activ")), None)
                    if not r:
                        return self._send(404, {"error": "regula nu e activă"})
                    r.update(activ=False, scoasa=now())
                    log_activity(t, "note", f"Regulă de scor scoasă: „{termen}”")
                else:
                    return self._send(400, {"error": "acțiune necunoscută"})
                save_tracker(t)
            return self._send(200, {"ok": True})
        if p == "/api/calibrare_intreb":
            # O întrebare despre un anunț: răspunsul vine din textul anunțului, cu dovezi.
            url, q = body.get("url"), (body.get("intrebare") or "").strip()
            if not url or not q:
                return self._send(400, {"error": "lipsește url sau întrebarea"})
            job = jobfinder.load_db().get(url)
            if not job:
                return self._send(404, {"error": "anunțul nu e în bază"})
            rand = next((r for r in get_rows() if r["url"] == url), None)
            r = dict(intrebari.raspunde(dict(job, url=url), q, rand), intrebare=q[:300], ts=now())
            with lock:
                t = load_tracker()
                t.setdefault("intrebari", {}).setdefault(url, []).append(r)
                save_tracker(t)
            return self._send(200, r)
        if p == "/api/calibrare_raspunde_vechi":
            # Notele cu semn de întrebare scrise înainte să existe răspunsuri primesc
            # răspuns acum, o singură dată.
            db = jobfinder.load_db()
            rows = {r["url"]: r for r in get_rows()}
            cate = 0
            with lock:
                t = load_tracker()
                deja = t.setdefault("intrebari", {})
                for url, x in (t.get("calibrare") or {}).items():
                    nota = (x.get("nota") or "").strip()
                    if not nota or url not in db or any(q.get("intrebare") == nota for q in deja.get(url, [])):
                        continue
                    deja.setdefault(url, []).append(dict(
                        intrebari.raspunde(dict(db[url], url=url), nota, rows.get(url)),
                        intrebare=nota[:300], ts=x.get("ts") or now(), din_nota=True))
                    cate += 1
                if cate:
                    save_tracker(t)
            return self._send(200, {"ok": True, "cate": cate})
        if p == "/api/calibrare_prag":
            # Muți pragul pe ce spun verdictele tale, dar doar când apeși tu și cel mult
            # PAS_MAXIM puncte o dată. Serverul refuză dacă nu sunt destule verdicte.
            with lock:
                t = load_tracker()
            tc, _, ref = calib_context(t)
            rap = calibrare.invata(tc, ref)
            nou = rap.get("prag_aplicabil")
            if nou is None:
                return self._send(400, {"error": "încă nu sunt destule verdicte: " +
                                        " ".join(rap.get("lipsuri") or [])})
            with lock:
                t = load_tracker()
                pc = t["prefs"].get("prag_calibrat") or {"istoric": []}
                pc["istoric"].append({"ts": now(), "de_la": round(ref, 1), "la": nou,
                                      "verdicte": rap["folosibile"]})
                pc["valoare"] = nou
                t["prefs"]["prag_calibrat"] = pc
                log_activity(t, "note", "Prag calibrat mutat de la %s la %s" % (round(ref, 1), nou))
                save_tracker(t)
            return self._send(200, {"ok": True, "prag_calibrat": pc})
        if p == "/api/mail_decizie":
            if not isinstance(body.get("keys"), list):
                return self._send(400, {"error": "lipsește lista „keys”"})
            return self._send(200, mail_decide(body["keys"][:500], bool(body.get("aproba"))))
        if p == "/api/cv_meta":
            # Numele afișat, anunțul pentru care e făcut și o notă, pentru un CV din cv/.
            key = body.get("key") or ""
            with lock:
                t = load_tracker()
                if key not in lista_cv(t):
                    return self._send(404, {"error": "CV necunoscut"})
                m = t.setdefault("cv_meta", {}).setdefault(key, {})
                for k in ("name", "pentru", "nota"):
                    if k in body:
                        m[k] = (body.get(k) or "").strip()
                save_tracker(t)
                return self._send(200, lista_cv(t))
        if p == "/api/seen":
            with lock:
                t = load_tracker()
                t["seen"][body["url"]] = now()
                save_tracker(t)
            return self._send(200, {"ok": True})
        if p == "/api/kit":
            if not body.get("url") or not (body.get("kit") or "").strip():
                return self._send(400, {"error": "lipsește textul kitului"})
            return self._send(200, save_kit(body["url"], body["kit"], body.get("job")))
        if p == "/api/company":
            if not body.get("company"):
                return self._send(400, {"error": "lipsește firma"})
            return self._send(200, update_company(body))
        if p == "/api/contact":
            if not body.get("company") or not body.get("channel"):
                return self._send(400, {"error": "firma și canalul sunt obligatorii"})
            return self._send(200, add_contact(body))
        if p == "/api/check":
            if search_state["running"]:
                return self._send(409, {"error": "o căutare sau verificare rulează deja"})
            threading.Thread(target=start_check,
                             args=(body.get("urls") or None, int(body.get("limit") or 80),
                                   int(body.get("zile") or 14), body.get("prag") or "p75",
                                   int(body.get("nivel") or 5)),
                             daemon=True).start()
            return self._send(200, {"started": True})
        if p == "/api/search":
            if search_state["running"]:
                return self._send(409, {"error": "o căutare rulează deja"})
            sites = [s for s in body.get("sites", []) if s in jobfinder.AUTO_SITES or s in jobfinder.MANUAL_SITES]
            levels = [int(l) for l in body.get("levels", []) if str(l).isdigit()]
            threading.Thread(target=run_search,
                             args=(sites, bool(body.get("quick")), levels,
                                   body.get("remember", True) is not False),
                             daemon=True).start()
            return self._send(200, {"started": True})
        if p == "/api/restart":
            if not SUB_PAZNIC:
                return self._send(409, {"error": "aplicația e pornită fără paznic; pornește-o din joburi.bat"})
            if search_state["running"]:
                return self._send(409, {"error": "rulează o căutare; repornesc după ce termină"})
            SEMNAL_REPORNIRE.write_text("buton din pagină", encoding="utf-8")
            return self._send(200, {"ok": True})
        if p == "/api/check_one":
            # sincron, nu in fundal: raspunsul e nevoie pe loc, inainte sa deschizi anuntul
            return self._send(200, check_one((body or {}).get("url", "")))
        self._send(404, {"error": "nu există"})


class Server(ThreadingHTTPServer):
    # Pe Windows, SO_REUSEADDR lasă două servere pe același port; atunci jumătate din cereri
    # ajung la o versiune veche. Fără el, a doua pornire eșuează clar.
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        """Conexiunile rupte de client nu sunt erori ale aplicației, deci tac.

        Un traceback de 20 de linii pentru „utilizatorul a dat refresh” nu te ajută cu
        nimic, dar îneacă în fereastră erorile adevărate — exact cele pentru care te uiți
        acolo. Orice altceva se afișează ca înainte.
        """
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


_jobs_payload = {"id": None, "raw": b"", "gz": b""}


def stare_cod():
    """Pentru banda „cod nou” din pagină: ce .py s-au schimbat de când rulează serverul,
    dacă un pachet așteaptă restart și dacă ultima probă a codului nou a dat eroare."""
    noi = sorted(f.name for f in ROOT.glob("*.py") if f.stat().st_mtime > PORNIT_LA)
    citeste = lambda f: f.read_text(encoding="utf-8", errors="replace").strip() if f.exists() else None
    return {"pornit_la": datetime.fromtimestamp(PORNIT_LA).isoformat(timespec="seconds"),
            "paznic": SUB_PAZNIC, "fisiere_noi": noi,
            "pachet": citeste(SEMNAL_REPORNIRE), "eroare": citeste(EROARE_REPORNIRE)}


def jobs_payload():
    """/api/jobs gata serializat și comprimat. Fără „snippet” (începutul descrierii,
    ~jumătate din volum): lista nu-l afișează, iar „Descriere” cere textul complet la click."""
    rows = get_rows()
    if _jobs_payload["id"] != id(rows):
        raw = json.dumps([{**{k: v for k, v in r.items() if k != "snippet"},
                           "has_desc": bool(r.get("snippet"))} for r in rows],
                         ensure_ascii=False).encode("utf-8")
        _jobs_payload.update(id=id(rows), raw=raw, gz=gzip.compress(raw, 5))
    return _jobs_payload["raw"], _jobs_payload["gz"]


def _pregateste_lista():
    """Recalculează lista în fundal după ce jobs.json se schimbă (colectare, mini-rundă),
    ca pagina să fie gata când o deschizi. Înainte calculul pornea abia la primul refresh
    după colectare, iar „Se încarcă anunțurile” stătea și 2-3 minute. Așteptăm ca fișierul
    să nu se mai fi schimbat de 60 de secunde, ca să nu recalculăm la fiecare fază."""
    while True:
        time.sleep(20)
        try:
            m = jobfinder.DB.stat().st_mtime
            if m != rows_cache["mtime"] and time.time() - m > 60:
                jobs_payload()
        except Exception as e:      # o eroare aici nu are voie să oprească serverul
            print("Pregătirea listei a eșuat:", e)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else PORT
    url = f"http://127.0.0.1:{port}/"
    # Sub paznic, după un restart, portul poate rămâne ocupat un timp (conexiunile vechi
    # se închid în cel mult 2 minute). Încercăm din nou în loc să renunțăm din prima.
    for _ in range(120 if SUB_PAZNIC else 1):
        try:
            server = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            time.sleep(1)
    else:
        if SUB_PAZNIC:
            print(f"Portul {port} e tot ocupat după 2 minute. Paznicul încearcă din nou.")
            sys.exit(2)
        print(f"Aplicația rulează deja la {url}. O deschid în browser.")
        print("Dacă ai actualizat codul, închide fereastra veche și pornește din nou.")
        webbrowser.open(url)
        return
    print(f"Aplicația rulează la {url}  (Ctrl+C ca s-o oprești)")
    threading.Thread(target=_pregateste_lista, daemon=True).start()
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nOprit.")


if __name__ == "__main__":
    main()
