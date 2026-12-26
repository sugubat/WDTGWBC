"""Colectează anunțuri (LinkedIn, Indeed, peviitor.ro, eJobs), le punctează față de CV-uri și generează dashboard.html.

Rulare:  python joburi.py                     (aplicația: anunțuri, aplicări, istoric, căutare)
         python jobfinder.py                  (căutare din terminal; te întreabă pe ce site-uri)
         python jobfinder.py --sites linkedin,ejobs   (fără întrebare)
         python jobfinder.py --quick          (doar câteva căutări, pentru test)
         python jobfinder.py --enrich         (doar completează detaliile anunțurilor existente)
         python jobfinder.py --dashboard-only (doar regenerează dashboard-ul)
"""
import hashlib
import json
import re
import sys
import time
import random
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from jobspy import scrape_jobs

import atsjobs
import config
import peviitor
import postkey
import ro_boards
import fit
import reviews
import signals
import sweep

ROOT = Path(__file__).parent
DB = ROOT / "jobs.json"
DASHBOARD = ROOT / "dashboard.html"
COVERAGE = ROOT / "coverage.json"   # cât de complet e ce ai strâns de pe LinkedIn


def load_db():
    return json.loads(DB.read_text(encoding="utf-8")) if DB.exists() else {}


def clean(v):
    """pandas pune NaN în celulele goale; le transformăm în string gol."""
    return "" if v is None or (isinstance(v, float) and v != v) else str(v)


def score_job(job):
    """Cât de probabil e să ajungi la interviu dacă aplici. (scor 0-100, pistă, motive).
    None doar dacă anunțul e exclus complet (intern, student).

    Scorul e suma unor componente cu nume, nu o cifră scoasă dintr-o formulă opacă.
    `score_parts(job)` întoarce defalcarea, iar pagina /scor din aplicație o explică.

    PLUSURI                                              max
      Rolul l-ai mai făcut   titlul vs rolurile din CV    40
      Descrierea se potrivește cu CV-ul (TF-IDF)          30
      Cerințe pe care le ai (skill-uri regăsite)          15
      Șanse de răspuns (proaspăt, puțini aplicanți,
                        contact direct)                   15

    MINUSURI (se scad după)
      cere o limbă pe care n-o vorbești                  -40
      alt domeniu (programare, medical, HoReCa...)       -35
      nivel de conducere prea înalt                      -20
      titlu nedorit (senior, ture de noapte...)          -25
      text nedorit (doar comision, cold calling...)      -15

    Ce NU intră, deliberat: **locația**. De ea se ocupă nivelul de apropiere
    (1 = orașul tău … 9 = on-site în alt oraș), care are filtru propriu. Dacă ar conta
    și aici, geografia s-ar număra de două ori și un rol perfect potrivit în alt oraș
    ar dispărea sub prag chiar când ceri explicit să vezi acel oraș.

    Când anunțul n-are descriere citită (3 din 4 la prima colectare), componentele care
    au nevoie de ea nu se pot măsura. Atunci scorul se calculează din ce se poate și se
    marchează drept **provizoriu**, ca să nu ratezi un rol bun doar pentru că încă nu
    i-am citit pagina.
    """
    parts = score_parts(job)
    return (parts["score"], parts["track"], parts["reasons"]) if parts else None


# Cât câștigă în medie fiecare componentă, la anunțurile CĂRORA le-am citit descrierea.
# Măsurat pe 1321 de anunțuri îmbogățite din propriul tău jobs.json (noiembrie 2026).
#
# Cifra care contează nu e media, ci asta: „Rolul l-ai mai făcut" corelează 0,09 cu
# suma celorlalte trei componente. Adică din cât de bine se potrivește TITLUL nu poți
# ghici aproape nimic despre cât de bine se potrivește DESCRIEREA. Vechea formulă
# (earned / possible * 100) presupunea exact invers — că restul iese în aceeași
# proporție — și de-aceea un titlu perfect pe un anunț despre care nu știam nimic
# altceva ieșea 100 din 100.
COMPONENT_PRIOR = {
    "Rolul l-ai mai făcut":              0.31,
    "Descrierea se potrivește cu CV-ul":  0.51,
    "Cerințe pe care le ai":              0.48,
    "Șanse de răspuns":                   0.07,
}


def combine_score(plus, minus):
    """Scorul final: ce s-a măsurat + o estimare pentru ce n-a putut fi măsurat.

    plus   [(nume, puncte|None, maxim, explicație)]  — puncte None = nemăsurabilă
    minus  [(nume, puncte_negative, explicație)]

    Întoarce (scor 0-100, puncte_măsurate) — a doua cifră e cât din cele 100 de puncte
    s-a sprijinit pe date reale, ca interfața să poată arăta cât de sigur e scorul.
    """
    measured = [(n, pts, mx) for n, pts, mx, _ in plus if pts is not None]
    missing = [(n, mx, COMPONENT_PRIOR.get(n, 0.3)) for n, pts, mx, _ in plus if pts is None]
    penalty = sum(pts for _, pts, _ in minus)
    confidence = sum(mx for _, _, mx in measured)

    # Fiecare componentă lipsă primește media ei, nu nota componentelor măsurate.
    # De ce media și nu ceva mai pesimist: fiindcă titlul nu corelează cu restul
    # (0,09), media e cea mai bună estimare pe care o poți face fără să citești
    # anunțul — orice altceva adaugă o eroare pe care tocmai ai ales-o singur.
    # Pesimismul l-ar plăti anunțurile bune: măsurat, 47% dintre ele ieșeau
    # subevaluate cu peste 10 puncte sub vechea formulă, nu supraevaluate.
    estimated = sum(mx * prior for _, mx, prior in missing)
    score = sum(pts for _, pts, _ in measured) + estimated + penalty
    # O zecimală, nu un întreg. Rotunjirea la întreg arunca singura rezoluție pe care
    # componentele continue (prospețimea, potrivirea titlului, nota firmei) o produc:
    # 92% din anunțuri stăteau pe un scor împărțit cu cel puțin alte 50. Nu e precizie
    # fabricată — zecimala apare doar unde o componentă măsurată chiar variază continuu;
    # anunțurile despre care nu știm nimic rămân, corect, egale între ele.
    return max(0.0, min(100.0, round(score, 1))), confidence


def numar_aplicanti(text):
    """„Over 200 applicants” → 200, „26 applicants” → 26, „Be among the first 25” → 25."""
    m = re.search(r"\d+", str(text or "").replace(",", ""))
    return int(m.group()) if m else None


def score_parts(job):
    """Defalcarea scorului: fiecare componentă cu numele, punctele și explicația ei."""
    title = job["title"].lower()
    desc = job.get("description") or ""
    has_desc = len(desc) >= 200
    text = (job["title"] + " " + desc).lower()

    if any(x.lower() in title for x in config.EXCLUDE_TITLE):
        return None

    best_track, best_hits = job["track"], 0
    for name, t in config.TRACKS.items():
        hits = sum(k in title for k in t["title_keywords"])
        if hits > best_hits:
            best_track, best_hits = name, hits

    plus, minus, reasons = [], [], []
    m = fit.get()

    # ---- 1. Rolul l-ai mai făcut (max 40) ----------------------------------
    tfit, twhy = fit.title_fit(job["title"])
    family = role_family(job["title"])
    if family and tfit < 0.35:
        # Titlul nu seamănă cu rolurile tale, dar e din aceeași familie de muncă.
        # Ridicare, nu podea. `max(tfit, 0.35)` dădea exact aceeași valoare titlului care
        # se potrivea 0,34 și celui care nu se potrivea deloc — iar 8.947 de anunțuri din
        # 9.717 cad sub 0,35, deci podeaua ștergea o ordine pe care o aveam deja măsurată.
        # Formula e monotonă și niciodată sub vechea podea: 0 → 0,35, 0,34 → 0,47.
        tfit = 0.35 + 0.35 * tfit
        twhy = f"rol de tip {family}" + (f"; {twhy}" if twhy else "")
    pts = round(tfit * 40, 1)
    plus.append(("Rolul l-ai mai făcut", pts, 40, twhy or "titlul nu seamănă cu rolurile tale"))
    if twhy:
        reasons.append(twhy)

    # ---- 2. Descrierea vs CV (max 30, doar dacă avem descriere) ------------
    cv_key = job.get("_cv_key") or config.CV_IMPLICIT
    if m:
        sim, cv_key, shared = m.match(job)
        job["_cv_key"] = cv_key
        if has_desc:
            plus.append(("Descrierea se potrivește cu CV-ul", round(sim * 30), 30,
                         f"{round(sim * 100)}% potrivire" + (": " + ", ".join(shared[:4]) if shared else "")))
            if sim >= 0.35:
                reasons.append(f"se potrivește cu CV-ul {config.CVS[cv_key]['name']} ({round(sim * 100)}%)"
                               + (": " + ", ".join(shared[:4]) if shared else ""))
        else:
            plus.append(("Descrierea se potrivește cu CV-ul", None, 30, "descrierea încă necitită"))
        if not best_hits:
            best_track = next((n for n, t in config.TRACKS.items() if t["cv"] == config.CVS[cv_key]["file"]),
                              config.PISTA_IMPLICITA)

    # ---- 3. Cerințe pe care le ai (max 15) ---------------------------------
    if has_desc:
        skills = [k for k in config.SKILL_KEYWORDS if k in text]
        plus.append(("Cerințe pe care le ai", min(len(skills) * 3, 15), 15,
                     ", ".join(skills[:6]) if skills else "niciuna regăsită"))
        if skills and not m:
            reasons.append("skill-uri: " + ", ".join(skills[:5]))
    else:
        plus.append(("Cerințe pe care le ai", None, 15, "descrierea încă necitită"))

    # ---- 4. Șanse de răspuns (max 15) --------------------------------------
    # Scopul scorului e un interviu, nu o aplicare. Astea trei chiar prezic răspunsul.
    sig, why = 0.0, []
    age = signals.age_days(job)
    if age is not None:
        # Prospețimea scade continuu, cu înjumătățire la 7 zile: 6 puncte în ziua
        # publicării, 3 la 7 zile — exact cât dădea și treapta veche — 1,5 la 14, 0,4 la 30.
        # De ce continuu: treptele (≤3 → 6, ≤7 → 3, altfel 0) puneau pe aceeași valoare un
        # anunț de 8 zile și unul de 86, iar vechimea e singurul semnal pe care-l avem la
        # 909 din cele 949 de anunțuri îngrămădite pe scorul 36.
        sig += round(6 * 0.5 ** (age / 7.0), 2)
        if age <= 21:
            why.append("publicat azi" if age <= 1 else f"publicat acum {age} zile")
    ap = numar_aplicanti(job.get("applicants"))
    if isinstance(ap, int):
        if ap <= 25:
            sig += 5
            why.append(f"cel mult {ap} aplicanți")
        elif ap >= 100:
            sig -= 3
            why.append(f"{ap}+ aplicanți")
    if signals.contacts(job).get("emails_found") or signals.contacts(job).get("phones"):
        sig += 4
        why.append("are contact direct")
    # „Nu știm” nu e totuna cu „zero”. Dacă n-avem nici vechimea, nici numărul de
    # aplicanți, nici descrierea din care să scoatem contacte, componenta nu se poate
    # măsura — la fel ca descrierea necitită.
    stim = age is not None or isinstance(ap, int) or has_desc
    plus.append(("Șanse de răspuns", round(max(sig, 0.0), 1) if stim else None, 15,
                 ", ".join(why) or ("fără semnale" if stim else "încă nu știm nimic despre anunț")))
    if why:
        reasons.extend(why[:2])

    # ---- minusuri ----------------------------------------------------------
    other = next((f for f, pat in config.OTHER_FIELDS.items() if re.search(pat, title)), None)
    if other:
        minus.append(("Alt domeniu", -35, other))
        reasons.append(f"alt domeniu ({other})")
    if re.search(r"\b(head of|director|vp|vice president|chief|principal|c-level)\b", title) \
            and "assistant" not in title:
        minus.append(("Nivel de conducere prea înalt", -20, title[:40]))
        reasons.append("nivel de conducere prea înalt")
    langs = signals.foreign_languages(job)
    if langs:
        minus.append(("Cere o limbă străină", -config.LANGUAGE_PENALTY, ", ".join(langs)))
        reasons.append("cere " + ", ".join(langs))
    if age is not None and age > config.STALE_AFTER_DAYS:
        minus.append(("Anunț vechi", -config.STALE_PENALTY, f"publicat acum {age // 30} luni"))
        reasons.append(f"vechi de {age // 30} luni")
    for p in config.PENALTY_TITLE:
        if p.lower() in title:
            minus.append(("Titlu nedorit", -25, p))
            reasons.append(f"titlu: {p}")
            break
    for p in config.PENALTY_TEXT:
        if p.lower() in text:
            minus.append(("Text nedorit", -15, p))
            reasons.append(f"în descriere: {p}")
            break

    # ---- adunarea ----------------------------------------------------------
    # Componentele nemăsurabile nu se mai reproporționează (asta scotea 100 dintr-un
    # titlu potrivit și nimic altceva); se estimează din COMPONENT_PRIOR. Vezi
    # combine_score() pentru regula exactă.
    earned = sum(p for _, p, _, _ in plus if p is not None)
    possible = sum(mx for _, p, mx, _ in plus if p is not None) or 1
    score, confidence = combine_score(plus, minus)

    loc = job["location"].lower()
    if any(a in loc for a in config.HOME_REGION_ALIASES):
        reasons.append(config.HOME_CITY)
    elif job["is_remote"] or "remote" in (title + " " + loc):
        reasons.append("remote")

    return {"score": score, "track": best_track, "reasons": reasons, "cv_key": cv_key,
            "plus": plus, "minus": minus, "provisional": not has_desc,
            "earned": earned, "possible": possible, "confidence": confidence,
            "priors": COMPONENT_PRIOR}

# Site-uri pe care scriptul le poate citi singur. OLX și BestJobs blochează scripturile:
# pentru ele aplicația deschide căutările în browser (vezi manual_links).
# Ordinea e prioritatea lui: de aici vine si ordinea chip-urilor din tab-ul "Caută".
AUTO_SITES = {"linkedin": "LinkedIn", "ejobs": "eJobs", "peviitor": "peviitor.ro",
              "indeed": "Indeed", "ats": "Boarduri de firmă"}
MANUAL_SITES = {"olx": "OLX", "bestjobs": "BestJobs"}
# Prioritatea de parcurgere: secțiunile din header apar în aceasta ordine.
SITE_PRIORITY = ["linkedin", "ejobs", "ats", "peviitor", "olx", "indeed", "bestjobs"]


def collect(sites=None, quick=False, levels=None):
    """`levels`: zonele bifate (1 = orașul tău ... 5 = remote global). None = toate."""
    sites = list(AUTO_SITES) if sites is None else [s for s in sites if s in AUTO_SITES]
    jobspy_sites = [s for s in sites if s in ("linkedin", "indeed")]
    levels = sorted(levels) if levels else None
    print("Caut pe: " + ", ".join(AUTO_SITES[s] for s in sites)
          + (" · zone: " + ", ".join(sweep.LEVEL_NAMES.get(l, str(l)) for l in levels)
             if levels else ""), flush=True)
    db = load_db()
    today = datetime.now().strftime("%Y-%m-%d")
    locs = sorted(((lvl, loc, rem) for lvl, loc, rem in config.LOCATIONS
                   if not levels or lvl in levels), key=lambda x: x[0])
    # Căutările pe titluri, grupate în FAZE, o fază per zonă, de la cea mai apropiată.
    #
    # Înainte, bucla era invers imbricată — termenul pe dinafară, zona pe dinăuntru — și
    # ieșea o listă intercalată: „operations manager @ orașul tău", „operations manager @ Romania
    # remote", „operations manager @ UE remote", „office manager @ orașul tău"... Pe hârtie e
    # același set de căutări. În practică nu: când LinkedIn se oprește pe la a 30-a cerere,
    # rămâi cu orașul tău acoperit doar pentru primii 10 termeni din 23, deși orașul tău e singura
    # zonă pe care o vrei la zi în fiecare zi. Zona pe dinafară schimbă ce pierzi: se taie
    # de la coadă, adică din zonele la care te uiți „când mai am timp".
    #
    # Căutarea pe oraș NU filtrează după mod de lucru, deci aduce on-site, hibrid ȘI remote
    # din orașul tău în aceeași fază — nu e nevoie de trei faze pentru oraș.
    termeni = [(track, term) for track, t in config.TRACKS.items() for term in t["searches"]]
    # Termenii scoși din CV-uri intrau DOAR în zonele îndepărtate (UE, global) — adică
    # exact acolo unde contează cel mai puțin. orașul tău și România, singurele zone pe care
    # le vrei la zi, căutau numai cu termenii scriși de mână în config. Acum intră în toate.
    #
    # Lista de mână NU se înlocuiește, se completează: ea conține termenii românești
    # („achiziții", „asistent manager", „relații clienți", „secretară") care n-au cum să
    # iasă dintr-un corpus de titluri majoritar englezești, dar care pe eJobs și pe
    # orașul tău aduc exact ce cauți.
    scrise = {t for _, t in termeni} | {t for ts in config.BROAD_SEARCHES.values() for t in ts}
    try:
        din_cv = [t for t in fit.cv_search_terms([v for k, v in db.items() if k != "__meta__"],
                                                 n=config.CV_TERMS_APROAPE)
                  if t not in scrise]
    except Exception as e:                   # fără termeni din CV se poate; fără căutări, nu
        print(f"   (nu am putut scoate termeni din CV: {e})", flush=True)
        din_cv = []
    # Doar zonele pe care blocul de nivel 4-5 NU le caută deja cu termeni din CV. Altfel
    # UE ar primi aceiași termeni de două ori, în aceeași rundă, din două locuri diferite.
    acoperite_de_cv = {lvl for lvl, _ in config.CV_SEARCH_LOCATIONS}
    if din_cv:
        print(f"Termeni din CV adăugați la zonele apropiate ({len(din_cv)}): "
              f"{', '.join(din_cv[:5])}...", flush=True)
    faze = []
    for lvl, loc, remote in locs:
        tz = termeni + ([("Din CV", t) for t in din_cv] if lvl not in acoperite_de_cv else [])
        pasi = [(track, term, loc, remote) for track, term in tz]
        if lvl == config.LOCATIONS[0][0]:      # căutările largi au sens doar acasă
            pasi += [(track, term, loc, remote)
                     for track, terms in config.BROAD_SEARCHES.items() for term in terms]
        faze.append((sweep.LEVEL_NAMES.get(lvl, str(lvl)), pasi))
    if quick:
        faze = [(faze[0][0], faze[0][1][:3])] if faze else []
    if not jobspy_sites:
        faze = []

    new = 0
    # Faza 1: măturarea. Cerem tot ce e publicat în zonă, fără cuvinte-cheie, ca să nu
    # depindem de ce titluri ne-am imaginat noi. Faza 2 (căutările pe titluri) rămâne
    # plasa de siguranță pentru remote UE, unde o măturare completă nu încape sub plafon.
    if "linkedin" in sites and not quick:
        got, cover = sweep.sweep_all(log=lambda m: print(m, flush=True), levels=levels)
        for url, c in got.items():
            if url in db:
                db[url]["last_seen"] = today
                continue
            db[url] = {"url": url, "site": "linkedin", "title": c["title"], "company": c["company"],
                       "location": c["location"], "is_remote": "remote" in c["location"].lower(),
                       "date_posted": c["date_posted"], "description": "", "company_url": "",
                       "job_url_direct": "", "emails": "", "track": "Măturare",
                       "first_seen": today, "last_seen": today}
            new += 1
        print(f"LinkedIn (măturare): gata, {new} anunțuri noi.", flush=True)
        cover["new_from_sweep"] = new
        try:                      # zonele nebifate își păstrează raportul anterior
            old = json.loads(COVERAGE.read_text(encoding="utf-8"))
            old.update(cover)
            cover = old
        except Exception:
            pass
        COVERAGE.write_text(json.dumps(cover, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Măturare: {new} anunțuri noi.", flush=True)
        print("", flush=True)
        salveaza_faza(db, "măturare LinkedIn")

    # Dacă LinkedIn începe să refuze (429), JobSpy întoarce liniștit zero rânduri.
    # După atâtea căutări goale la rând ne oprim: nu are rost să mai așteptăm.
    GOALE_MAX = 8
    for eticheta, pasi in faze:
        if not pasi:
            continue
        print(f"\n— Faza {eticheta}: {len(pasi)} căutări —", flush=True)
        inainte = new
        # Contorul de căutări goale repornește la fiecare fază. Cu zona pe dinafară, opt
        # căutări goale la rând pot veni toate din aceeași zonă — iar o zonă în care chiar
        # nu e nimic nou nu e o dovadă că LinkedIn refuză, și n-are voie să oprească
        # zonele de după ea. Când refuzul e real, faza următoare se oprește și ea, după
        # opt cereri, adică vreo 40 de secunde pierdute.
        goale = 0
        for i, (track, term, loc, remote) in enumerate(pasi, 1):
            if goale >= GOALE_MAX:
                print(f"   oprit după {i - 1} din {len(pasi)}: {GOALE_MAX} căutări goale "
                      f"la rând (LinkedIn refuză sau zona e goală). Trec la faza următoare.",
                      flush=True)
                break
            print(f"[{i}/{len(pasi)}] {term} @ {loc}{' (remote)' if remote else ''}", flush=True)
            try:
                df = scrape_jobs(
                    site_name=jobspy_sites,
                    search_term=term,
                    location=loc,
                    is_remote=remote,
                    results_wanted=config.RESULTS_PER_SEARCH,
                    hours_old=config.HOURS_OLD,
                    country_indeed="Romania",
                    verbose=0,
                )
            except Exception as e:
                print(f"   eroare: {e}")
                goale += 1
                continue
            # Aici scria `goale = goale + 1 if df is None or not len(df) else 0`, și apoi
            # mergea direct la `df.iterrows()`. Paza și dereferențierea se contraziceau:
            # dacă `df` chiar venea None, contorul creștea și rândul următor crăpa cu
            # AttributeError. Nu e teoretic — `try` acoperă doar apelul la scrape_jobs,
            # deci excepția ieșea din collect(), iar runda zilnică o prindea ca
            # „colectare EȘUATĂ" și pierdea tot ce urma după măturare. Că cineva a scris
            # verificarea `df is None` arată că se aștepta la ea; doar că n-a oprit bucla.
            if df is None or not len(df):
                goale += 1
                continue
            goale = 0
            for _, r in df.iterrows():
                url = clean(r.get("job_url"))
                if not url:
                    continue
                if url in db:
                    db[url]["last_seen"] = today   # încă listat: semnal de ghost job dacă durează prea mult
                    continue
                db[url] = {
                    "url": url,
                    "site": clean(r.get("site")),
                    "title": clean(r.get("title")),
                    "company": clean(r.get("company")),
                    "location": clean(r.get("location")),
                    "is_remote": bool(r.get("is_remote")),
                    "date_posted": clean(r.get("date_posted")),
                    "description": clean(r.get("description"))[:4000],
                    "company_url": clean(r.get("company_url")),
                    "job_url_direct": clean(r.get("job_url_direct")),
                    "emails": clean(r.get("emails")),
                    "track": track,
                    "first_seen": today,
                    "last_seen": today,
                }
                new += 1
            time.sleep(random.uniform(2, 5))  # politicos cu site-urile, evită blocarea IP-ului
        print(f"Faza {eticheta}: gata, {new - inainte} anunțuri noi.", flush=True)
        salveaza_faza(db, f"faza {eticheta}")

    # Faza 3: nivelele 4 si 5 (EMEA + global remote). Acolo nu se poate matura, deci cautam
    # cu termeni - dar scosi din CV-uri, nu imaginati de mine. Se reimprospateaza singuri:
    # titlurile vin din anuntrile deja strinse, punctate fata de CV.
    far = [(lvl, loc) for lvl, loc in config.CV_SEARCH_LOCATIONS if not levels or lvl in levels]
    if jobspy_sites and not quick and far:
        pool = [v for k, v in db.items() if k != "__meta__"]
        terms = fit.cv_search_terms(pool, n=config.CV_SEARCH_TERMS)
        print(f"\nNivel {'-'.join(str(l) for l, _ in far)}: caut {len(terms)} titluri "
              f"scoase din CV-uri ({', '.join(terms[:4])}...)", flush=True)
        for lvl, loc in far:
            inainte_zona = new
            goale = 0            # aceeași pază ca la faze: aici nu exista niciuna
            for k, term in enumerate(terms, 1):
                if goale >= GOALE_MAX:
                    print(f"     oprit după {k - 1} din {len(terms)}: {GOALE_MAX} căutări "
                          f"goale la rând.", flush=True)
                    break
                print(f"  [{k}/{len(terms)}] {term} @ {loc} (remote)", flush=True)
                try:
                    df = scrape_jobs(site_name=jobspy_sites, search_term=term, location=loc,
                                     is_remote=True, results_wanted=config.CV_SEARCH_RESULTS,
                                     hours_old=config.HOURS_OLD, country_indeed="Romania", verbose=0)
                except Exception as e:
                    print(f"     eroare: {e}")
                    goale += 1
                    continue
                # Aici nu era nici măcar verificarea `df is None` din bucla de sus: un
                # singur None oprea toată colectarea cu AttributeError, după măturare.
                if df is None or not len(df):
                    goale += 1
                    continue
                goale = 0
                for _, r in df.iterrows():
                    url = clean(r.get("job_url"))
                    if not url:
                        continue
                    if url in db:
                        db[url]["last_seen"] = today
                        continue
                    # Căutarea a CERUT remote; asta nu înseamnă că ce a venit ESTE remote.
                    # Aici scria `"is_remote": True` — nivelul venea din întrebare, nu din
                    # răspuns. Un „Office Manager" on-site în North Charleston, SC intra ca
                    # „global remote, nivel 5", iar pe 3 decembrie 2026 a fost anunțul cu
                    # cel mai mare scor al zilei (75,8), peste singurul job din orașul tău (57,2).
                    # 1.153 de anunțuri stocate purtau eticheta asta; din cele cu descriere,
                    # 91% n-aveau niciun semn de remote — Milmort, Brescia, Helsinki.
                    # Cu 40 de rânduri mai sus, pentru EXACT aceeași sursă, scrie corect
                    # `bool(r.get("is_remote"))`. Două citiri ale aceluiași câmp, în același
                    # fișier; cea greșită n-a dat nicio eroare, doar a urcat gunoiul în vârf.
                    loc_txt = clean(r.get("location"))
                    remote = bool(r.get("is_remote"))
                    # Nivelul cerut se păstrează doar dacă jobul e chiar remote. Dacă nu e,
                    # îl decide locația: un oraș în care nu te muți e nivel 9, nu 4.
                    niv = lvl if remote else sweep.level_of(loc_txt, False)
                    db[url] = {
                        "url": url, "site": clean(r.get("site")), "title": clean(r.get("title")),
                        "company": clean(r.get("company")), "location": loc_txt,
                        "is_remote": remote, "date_posted": clean(r.get("date_posted")),
                        "description": clean(r.get("description"))[:4000],
                        "company_url": clean(r.get("company_url")),
                        "job_url_direct": clean(r.get("job_url_direct")),
                        "emails": clean(r.get("emails")), "track": "Nivel " + str(niv),
                        "level": niv, "first_seen": today, "last_seen": today,
                    }
                    new += 1
                time.sleep(random.uniform(2, 5))
            print(f"  Faza {loc} (remote): gata, {new - inainte_zona} anunțuri noi.", flush=True)
            salveaza_faza(db, f"faza {loc}")

    searches = [(track, term) for track, t in config.TRACKS.items() for term in t["searches"]]
    searches += [(track, term) for track, terms in config.BROAD_SEARCHES.items() for term in terms]
    searches = searches[:2] if quick else searches
    for key, name, source in (("peviitor", "peviitor.ro", peviitor), ("ejobs", "eJobs", ro_boards)):
        if key not in sites:
            continue
        print(f"{name}: {len(searches)} căutări...", flush=True)
        inainte = new
        for url, job in source.collect(searches, today).items():
            if url in db:
                db[url]["last_seen"] = today
            else:
                job["last_seen"] = today
                db[url] = job
                new += 1
        # O linie per sursă, când termină. Fără ea, jurnalul rundei zilnice tace 40 de
        # minute și apoi scrie doar totalul: dacă o sursă cade, nu se vede care.
        print(f"{name}: gata, {new - inainte} anunțuri noi.", flush=True)
        salveaza_faza(db, name)

    # Boardurile firmelor, la final: lista de firme se citește din ce-ai strâns până acum,
    # deci cu cât baza e mai mare, cu atât întreabă mai multe boarduri. Nu caută după
    # cuvinte — cere tot ce are firma publicat și păstrează ce te privește.
    if "ats" in sites:
        boards = atsjobs.discover(db)
        print(f"Boarduri de firmă: {len(boards)} descoperite din propria bază...", flush=True)
        inainte = new
        for url, job in atsjobs.collect(boards, today,
                                        log=lambda m: print(m, flush=True)).items():
            if url in db:
                db[url]["last_seen"] = today
            else:
                db[url] = job
                new += 1
        print(f"Boarduri de firmă: gata, {new - inainte} anunțuri noi.", flush=True)
        salveaza_faza(db, "boarduri de firmă")

    print(f"\n{new} anunțuri noi, {len(db)} în total.", flush=True)
    save_db(db)
    enrich(db, sites)
    save_db(db)
    # review-uri pentru firmele cu anunțuri bune (max 40 de firme noi pe rulare)
    good = [r["company"] for r in build_rows(db) if r["score"] >= 60 and r["company"]]
    reviews.lookup_many(good, limit=40)
    db["__meta__"] = {"new": new}
    return db


def save_db(db):
    """Scriere atomică: aplicația poate citi fișierul în timp ce căutarea rulează."""
    # Anunțurile adăugate de tine cât timp lucra runda: ea ține în memorie lista citită la
    # început, deci fără asta le-ar șterge la prima salvare.
    try:
        disc = load_db()
    except Exception:
        disc = {}
    for url, job in disc.items():
        if url != "__meta__" and job.get("manual") and url not in db:
            db[url] = job
    data = {k: v for k, v in db.items() if k != "__meta__"}
    tmp = DB.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DB)


def salveaza_faza(db, eticheta):
    """Scrie baza după fiecare fază, ca anunțurile să apară în aplicație la refresh, nu abia după 60-80 de minute. Dacă o fază de mai târziu e blocată de LinkedIn, ce s-a strâns înainte e deja salvat. Aplicația recitește jobs.json când i se schimbă data (rows_cache în joburi.py)."""
    try:
        save_db(db)
        print(f"   salvat după {eticheta}: {len([k for k in db if k != '__meta__'])} anunțuri în aplicație", flush=True)
    except Exception as e:
        print(f"   salvarea după {eticheta} a eșuat ({e}); continui, se salvează la final", flush=True)


def pick_for_enrich(pool, site):
    """Cine merită să i se citească descrierea completă, și în ce ordine.

    Contează mult: un anunț necitit e punctat doar după titlu, iar titlul minte des.
    "Spare Parts Order Processing Specialist" a sărit de la 30 la 73 abia după ce i-am
    citit descrierea. Dar o citire durează ~1,5 secunde, iar măturarea aduce sute de
    anunțuri pe zi, deci nu le putem citi pe toate.

    Primește lista de anunțuri necitite de pe un site; întoarce lista celor de citit,
    în ordinea în care să fie citite. `signals.enrich_many` oprește oricum la
    config.ENRICH_LIMIT.

    Regulile, în ordinea importanței:

    1. Anunțurile fără descriere (cele din măturare) au prag mult mai jos decât cele cu
       descriere. Un titlu sec nu are de unde să adune puncte, deci pragul normal de 40
       le-ar șterge pe toate — exact filtrarea pe titlu pe care măturarea o elimină.
    2. Ordinea e: nivelul (orașul tău înaintea remote-ului global), apoi vechimea, apoi scorul.
       Nivelul bate scorul pentru că un job bun lângă tine valorează mai mult decât unul
       excelent la care oricum nu poți ajunge.
    3. Maximum PER_COMPANY anunțuri de la aceeași firmă. Un singur outsourcer cu 200 de
       anunțuri ți-ar mânca tot bugetul și n-ai vedea restul pieței.
    """
    PER_COMPANY = 6
    NO_DESC_MIN = 20      # prag pentru cele fără descriere: jos, dar nu „orice titlu”
    cand = []
    for j in pool:
        res = score_job(j)
        if res is None:          # intern / student: nu ne interesează deloc
            continue
        score = res[0]
        blank = len(j.get("description") or "") < 200
        if score < (NO_DESC_MIN if blank else config.ENRICH_MIN_SCORE):
            continue
        lvl = j.get("level") or sweep.level_of(j.get("location"), j.get("is_remote"))
        if lvl == 9:         # on-site în alt oraș: nu te muți, deci nu merită cele 1,5 secunde
            continue
        age = signals.age_days(j)
        cand.append((lvl, age if age is not None else 99, -score, j))

    cand.sort(key=lambda c: c[:3])
    seen_company, out = Counter(), []
    for lvl, age, negscore, j in cand:
        key = (j.get("company") or "").strip().lower()
        if key and seen_company[key] >= PER_COMPANY:
            continue
        seen_company[key] += 1
        out.append(j)
    return out


def enrich(db, sites=None):
    """Pentru anunțurile promițătoare, citește pagina anunțului: vechime reală, aplicanți, descriere."""
    fit.build([v for k, v in db.items() if k != "__meta__"])   # scorul pe CV are nevoie de tot setul
    for site, fn in (("linkedin", signals.enrich_linkedin), ("ejobs", ro_boards.ejobs_enrich),
                     ("ats", atsjobs.ats_enrich)):
        if sites is not None and site not in sites:
            continue
        pool = [j for j in db.values() if j["site"] == site and not j.get("enriched")]
        todo = pick_for_enrich(pool, site)
        if todo:
            print(f"{site}: citesc detaliile pentru {min(len(todo), config.ENRICH_LIMIT)} anunțuri promițătoare...")
            print(f"{signals.enrich_many(todo, config.ENRICH_LIMIT, fn)} completate.")



def _sanse_inchis(zile):
    """Procentul de anunțuri închise la vechimea asta, măsurat pe cele verificate."""
    if zile is None:
        return 0
    if zile <= 14:
        return 0
    if zile <= 30:
        return 11
    if zile <= 60:
        return 50
    return 90


# ---------- recalculare incrementală ----------
# Scorul unui anunț (score_job) e partea scumpă a listei: ~25 s pe 15.000 de anunțuri,
# plus ~20 s pentru construirea comparației cu CV-urile (fit.build). Între două
# recalculări din aceeași zi se schimbă doar câteva sute de anunțuri, așa că păstrăm
# scorurile celorlalte. Regula, ca să nu rămână nimic vechi:
#   - un anunț se repunctează dacă s-a schimbat ORICE câmp al lui (amprentă pe tot rândul);
#   - totul se recalculează de la zero la prima recalculare dintr-o zi nouă (vechimea
#     intră în scor), după orice modificare în cod, config sau CV-uri, și când peste
#     20% din anunțuri sunt noi sau schimbate;
#   - anunțurile noi se compară cu CV-urile pe baza statisticii de cuvinte de la ultima
#     recalculare completă: diferența e neglijabilă la câteva sute din 15.000 și dispare
#     la recalcularea completă de a doua zi.
_inc = {"gen": None, "scores": {}}


def _generatie():
    root = Path(__file__).resolve().parent
    fisiere = [root / f for f in ("config.py", "profile_data.py", "fit.py", "jobfinder.py", "signals.py")]
    cv = sorted((f.name, f.stat().st_mtime) for f in (root / "cv").glob("*") if f.is_file()) if (root / "cv").exists() else []
    return (datetime.now().date().isoformat(), tuple(f.stat().st_mtime for f in fisiere if f.exists()), tuple(cv))


def _amprenta(job):
    return hashlib.md5(json.dumps(job, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).digest()


def titlu_are(titlu, termen):
    """Titlul conține termenul ca vorbe întregi? („technical manager” nu prinde „managerial”)"""
    def vorbe(s):
        return " %s " % " ".join(re.findall(r"\w+", (s or "").lower()))
    return vorbe(termen).strip() != "" and vorbe(termen) in vorbe(titlu)


def build_rows(db, complet=False, reguli=()):
    """Anunțurile punctate, gata de afișat (folosit de aplicație și de dashboard-ul static).
    complet=True ignoră scorurile păstrate și recalculează tot.
    reguli: scăderile acceptate de tine în Calibrare, [{termen, puncte}]."""
    db = {k: v for k, v in db.items() if k != "__meta__"}
    per_company, per_title, fara_loc = signals.company_stats(db)
    gen = _generatie()
    amprente = {u: _amprenta(j) for u, j in db.items()}
    vechi = _inc["scores"] if (not complet and _inc["gen"] == gen and fit.get() is not None) else {}
    if vechi and sum(1 for u, a in amprente.items() if u in vechi and vechi[u][0] == a) < 0.8 * len(amprente):
        vechi = {}
    if not vechi:
        fit.build(list(db.values()))
    noi = {}
    rows = []
    for url, job in db.items():
        hit = vechi.get(url)
        if hit and hit[0] == amprente[url]:
            res, cvk = hit[1], hit[2]
            if cvk:
                job["_cv_key"] = cvk
        else:
            res = score_job(job)
            cvk = job.get("_cv_key")
        noi[url] = (amprente[url], res, cvk)
        if res is None:
            continue
        score, track, reasons = res
        reasons = list(reasons)          # copie: apply_reviews adaugă motive pe rând
        # Regulile tale se scad aici, DUPĂ scorul păstrat în _inc, nu în el. Așa o regulă
        # nouă sau scoasă nu cere repunctarea celor 15.000 de anunțuri.
        for r in reguli:
            if titlu_are(job["title"], r["termen"]):
                score = round(max(0.0, score - r["puncte"]), 1)
                reasons.append("regula ta: „%s” în titlu, -%d" % (r["termen"], r["puncte"]))
        risk, risk_why = signals.ghost_risk(job, per_company, per_title, fara_loc)
        # Nivelul stocat vine din măturare. Pe 9 („orice alt oraș”) îl recalculăm mereu:
        # e singurul care se poate rafina ulterior, când apare un oraș de rezervă în
        # config. Altfel anunțurile vechi din București ar rămâne pe veci în grămadă.
        # Și pe cele ne-remote: un nivel 4/5 stocat însemna „a venit din căutarea EMEA /
        # globală", nu „se poate lucra de acasă". Dacă jobul nu e remote, locația decide,
        # oricare ar fi nivelul stocat — altfel o etichetă greșită rămânea pentru totdeauna,
        # fiindcă singura valoare recalculată era 9.
        lvl = job.get("level") or sweep.level_of(job.get("location"), job.get("is_remote"))
        if lvl == 9 or not job.get("is_remote"):
            lvl = sweep.level_of(job.get("location"), job.get("is_remote"))
        # „Remote, Romania" cu o altă țară scrisă în titlu: locația spune unde a fost PUS
        # anunțul, titlul spune unde e POSTUL. Se aplică aici, la afișare, nu în bază —
        # nimic nu se pierde, iar regula se poate scoate fără să fie ceva de reparat.
        lvl, motiv_nivel = signals.nivel_dupa_titlu(job, lvl)
        rows.append({k: job.get(k, "") for k in ("url", "site", "title", "company", "location",
                                                 "date_posted", "first_seen", "applicants",
                                                 "seniority", "company_url", "job_url_direct",
                                                 "emails", "cif", "workmode", "salary",
                                                 "checked_at", "closed_at", "via")}
                    | signals.contacts(job)
                    | {"score": score, "track": track, "reasons": reasons, "manual": bool(job.get("manual")),
                       "risk": risk, "risk_why": risk_why, "age": signals.age_days(job),
                       "open": job.get("open"), "group": group_key(job),
                       # Familia de roluri, ca interfata si verificarea sa nu-si scrie
                       # fiecare varianta proprie. "" = titlul nu e din muncile tale.
                       "family": role_family(job["title"]) or "",
                       "company": angajator(job),   # „Bosch Romania”, nu „Undelucram.ro”
                       "company_key": group_key({"company": angajator(job), "title": ""}).rstrip("|"),
                       "cv_key": job.get("_cv_key") or config.CV_IMPLICIT,
                       "cv": config.TRACKS.get(track, config.TRACKS[config.PISTA_IMPLICITA])["cv"], "snippet": job["description"][:1500],
                       # nivelul de apropiere: 1 orașul tău ... 5 global remote
                       # Scor calculat fără descriere: interfața îl marchează cu „~”.
                       "provisional": len(job.get("description") or "") < 200,
                       # Cât de probabil e să fie deja închis, când nu l-am verificat.
                       # Procentele vin din anunțurile pe care chiar le-am verificat.
                       "likely_closed": (0 if job.get("open") is not None else
                                         _sanse_inchis(signals.age_days(job))),
                       "level": lvl, "level_name": sweep.LEVEL_NAMES.get(lvl, ""),
                       "level_why": motiv_nivel})
    # Același job pe mai multe site-uri: fiecare rând știe de celelalte, ca să nu aplici de două ori.
    # `group` pus la construirea rândului e doar cheia pe nume; aici o unim cu cea pe id.
    _grupeaza(rows, db)
    groups = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)
    for r in rows:
        r["dups"] = [{"site": o["site"], "url": o["url"]} for o in groups[r["group"]] if o is not r]
    apply_reviews(rows)
    # Apropierea bate scorul: un job bun in orasul tau valoreaza mai mult decat unul
    # excelent pe alt continent. Ordinea e nivel crescator (1 = orasul tau), apoi scor.
    rows.sort(key=lambda r: r["first_seen"], reverse=True)   # la egalitate, cele mai noi întâi
    rows.sort(key=lambda r: (r["level"], -r["score"]))       # sortare stabilă: păstrează ordinea de sus
    _inc.update(gen=gen, scores=noi)
    return rows


def apply_reviews(rows):
    """Nota firmei pe undelucram.ro (doar din cache, fără rețea). Contează doar cu destule evaluări."""
    cache = reviews.load_cache()
    for r in rows:
        rev = reviews.for_company(r["company"], cache)
        r["review"] = rev if rev and rev.get("found") else None
        if not r["review"] or r["review"]["rating"] is None or r["review"]["reviews"] < config.REVIEW_MIN_COUNT:
            continue
        rating, rec = r["review"]["rating"], r["review"]["recommend"]
        # Pragurile rămân neatinse (sub 3,00 scade, peste 4,00 crește) și la prag efectul
        # e tot -15 / +5 ca înainte. Ce se adaugă e o înclinare înăuntrul benzii: o firmă
        # de 1,5 pierde mai mult decât una de 2,9, una de 4,9 câștigă mai mult decât una
        # de 4,1. Treapta plată punea 480 de anunțuri pe exact aceeași corecție.
        if rating < config.REVIEW_BAD:
            r["score"] = round(max(0.0, r["score"] - 15 - 3 * (config.REVIEW_BAD - rating)), 1)
            r["reasons"].append(f"review-uri slabe: {rating:.2f}/5, {rec}% recomandă")
        elif rating >= config.REVIEW_GOOD:
            r["score"] = round(min(100.0, r["score"] + 5 + 2 * (rating - config.REVIEW_GOOD)), 1)
            r["reasons"].append(f"angajator bine cotat: {rating:.2f}/5")


# Cuvinte care nu deosebesc o firmă de alta când comparăm nume ("Acme SRL orașul tău" = "Acme").
# Orașul tău intră automat, ca să nu fie nevoie să-l scrii aici.
_COMPANY_NOISE = re.compile(
    r"\b(s\.?\s?r\.?\s?l\.?|s\.?\s?a\.?|ltd|gmbh|inc|development|group|"
    # Orașul scris cu cratimă sau cu spațiu e același oraș ("orașul tău" / "orașul tău").
    + "|".join(re.escape(w).replace(r"\-", "[- ]") for w in
               [config.HOME_COUNTRY.lower(), "românia", config.HOME_CITY.lower()]
               + config.HOME_REGION_ALIASES
               + ["bucharest", "bucurești", "bucuresti"])
    + r")\b")


# Familiile de roluri se cer in trei locuri: la punctare (ridica potrivirea titlului),
# la pragul relativ din interfata si la selectia pentru verificare. Regexurile se compileaza
# o data: `build_rows` le-ar fi rulat de 9.717 x 11 ori la fiecare reconstruire.
_FAMILII = [(nume, re.compile(model, re.I)) for nume, model in config.ROLE_FAMILIES.items()]


def role_family(titlu):
    """Numele familiei de roluri din care face parte titlul, sau None.

    None nu inseamna "job prost" - inseamna "nu e o munca pe care o faci tu". Un strungar
    bun si un sudor bun primesc tot None. De-aia pragul relativ se calculeaza doar pe
    anunturile CU familie: altfel cele 3.000 de posturi la care nu poti aplica trag mediana
    in jos si "cele mai bune 5%" ajunge sa insemne "peste strungari".
    """
    t = (titlu or '').lower()
    for nume, rx in _FAMILII:
        if rx.search(t):
            return nume
    return None


def _titlu_norm(titlu):
    """Titlul fără paranteze, fără modul de lucru și fără orașul tău: variante ale aceluiași post."""
    orase = "|".join(re.escape(a) for a in config.HOME_CITY_ALIASES + config.HOME_REGION_ALIASES)
    t = re.sub(rf"\([^)]*\)|\b(hybrid|remote|on-?site|{orase})\b", " ", (titlu or "").lower())
    # Cuvintele în ordine alfabetică: firmele republică același post cu titlul întors
    # („Administrator Salesforce Platform” / „Salesforce Administrator
    # Platform”). Aceleași cuvinte = același titlu, oricum ar fi așezate.
    return " ".join(sorted(re.sub(r"[^\w]+", " ", t).split()))


# Bursele care publică pe LinkedIn „în numele” angajatorului: firma afișată e bursa, iar
# angajatorul real e scris în prima linie a descrierii (dec 2026: 219 anunțuri cu firma
# „Undelucram.ro”, printre ele Bosch, Capgemini, Lidl — nu se uneau cu anunțurile firmei).
_BURSE = ({re.sub(r"[^\w]+", "", n.lower()) for n in signals.REPOST_HOSTS.values()}
          | {re.sub(r"[^\w]+", "", h.lower()) for h in signals.REPOST_HOSTS})
_IN_NUMELE = re.compile(r"^\s*[^\n]{2,60}?\s+on behalf of:?\s*\n+\s*([^\n]{2,80})", re.I)


def e_bursa(firma):
    """„Undelucram.ro”, „eJobs” etc. scrise în locul angajatorului."""
    return re.sub(r"[^\w]+", "", (firma or "").lower()) in _BURSE


def angajator(job):
    """Firma reală a anunțului. Fără descriere, rămâne ce a scris sursa."""
    firma = job.get("company") or ""
    if e_bursa(firma):
        m = _IN_NUMELE.match(job.get("description") or "")
        if m:
            return m.group(1).strip()
    return firma


def _loc_cuvinte(job):
    """Cuvintele din locație, fără țară: „Jucu, orașul tău, Romania” -> {jucu, cluj}."""
    t = re.sub(r"[^\w]+", " ", (job.get("location") or "").lower()).split()
    return {w for w in t if len(w) > 2 and w not in ("romania", "românia", "remote", "hybrid")}


def group_key(job):
    """Firmă + titlu normalizate: 'ROBERT BOSCH SRL' + 'Buyer (m/f/d)' == 'Robert Bosch' + 'Buyer'."""
    comp = angajator(job).lower()
    # Firma scrisă ca domeniu („accesa.eu”, „www.endava.com”) e aceeași firmă (dec 2026:
    # „accesa.eu” pe LinkedIn nu se întâlnea cu „Accesa” de pe Indeed).
    comp = re.sub(r"^www\.|\.(eu|com|ro|io|net|org|co|tech)\b", " ", comp)
    # Paranteza e o poreclă a firmei, nu altă firmă: „Copyright Clearance Center (CCC)” pe
    # LinkedIn = „Copyright Clearance Center” pe Indeed. La fel „S.C.” din față (dec 2026).
    comp = re.sub(r"\([^)]*\)|^\s*s\.?\s?c\.?\s", " ", comp)
    comp = _COMPANY_NOISE.sub(" ", comp)
    return " ".join(re.sub(r"[^\w]+", " ", comp).split()) + "|" + _titlu_norm(job.get("title"))


def posting_group_key(job):
    """Id-ul anunțului la angajator + titlul normalizat, sau None dacă linkul nu-l arată.

    E a DOUA definiție a lui „același anunț”, nu o înlocuitoare pentru prima. Vezi
    `_grupeaza` pentru de ce sunt două și cum se combină.
    """
    pk = postkey.posting_key(job)
    return (pk + "|" + _titlu_norm(job.get("title"))) if pk else None


def org_group_key(job):
    """Organizația din ATS + titlul normalizat, fără id: „smartrecruiters:accesa|titlu”.

    A TREIA cheie. Firmele republică același rol cu id nou (Accesa: trei id-uri SmartRecruiters
    pentru același „Talent Performance & Development Manager”), iar numele firmei diferă de
    la o bursă la alta („ACCESA IT SYSTEMS SRL” / „Accesa”), deci nici cheia pe nume, nici
    cea pe id nu le leagă. Organizația din link e aceeași peste tot.
    """
    sis, org = postkey.org_of(job)
    return f"{sis}:{org.lower()}|{_titlu_norm(job.get('title'))}" if sis and org else None


# Primul cuvânt din numele firmei care NU spune ce firmă e: „Senior Software” și „Global
# Logic” n-au voie să se lege doar pentru că încep la fel.
_PRIM_GENERIC = {"the", "global", "first", "new", "best", "smart", "top", "euro", "senior",
                 "romanian", "international", "grup", "grupul", "compania", "firma"}


def firm_word_key(job):
    """Primul cuvânt al firmei + titlul normalizat: „ntt|java team leader”.

    A PATRA cheie. Bursele scriu aceeași firmă cu coadă diferită: „NTT DATA” / „NTT DATA
    Europe & Latam”, „Marsh” / „Marsh Agency”, „Veeam” / „Veeam Software”. Pe 16 dec 2026
    asta lăsa 167 de perechi nelegate în bază (57 doar în ultimele două săptămâni). Titlul
    întreg rămâne în cheie, deci se leagă doar același post, nu orice post al firmei.
    """
    comp = group_key(job).split("|", 1)[0].split()
    if not comp or comp[0] in _PRIM_GENERIC or len(comp[0]) < 2:
        return None
    return "prim:" + comp[0] + "|" + _titlu_norm(job.get("title"))


def _grupeaza(rows, db):
    """Stabilește `group` pentru fiecare rând, unind DOUĂ definiții ale aceluiași anunț.

    Niciuna singură nu e de ajuns, și fiecare greșește exact unde cealaltă nimerește:

      după NUME (firmă + titlu)  ratează „ROBERT BOSCH SRL" vs „DEN BOSCH GROUP SRL" —
                                 aceeași postare, firma scrisă altfel de fiecare bursă.
      după ID   (id + titlu)     ratează cele două cereri Wolters Kluwer `R0061578` și
                                 `R0061576`: același rol, același oraș, dar angajatorul
                                 a deschis două poziții, deci două id-uri. Pentru tine e
                                 un singur anunț la care aplici o dată.

    Așa că le unim: două rânduri ajung în același grup dacă le leagă ORICARE din cele
    două. Un rând poartă ambele chei, iar cheile se unesc între ele (union-find).

    Ce NU unește: cele două anunțuri Broadridge cu ACELAȘI id `JR1086182` dar titluri
    diferite („International Payroll Manager" / „Senior Payroll Specialist"). Titlul intră
    în amândouă cheile tocmai ca fuziunea să se oprească acolo unde sursa se contrazice.
    """
    parinte = {}

    def radacina(x):
        parinte.setdefault(x, x)
        while parinte[x] != x:
            parinte[x] = parinte[parinte[x]]
            x = parinte[x]
        return x

    def uneste(a, b):
        ra, rb = radacina(a), radacina(b)
        if ra != rb:
            parinte[ra] = rb

    chei = []
    for r in rows:
        job = db.get(r["url"]) or r
        kn = group_key(job)
        ki = posting_group_key(job)
        ko = org_group_key(job)
        kp = firm_word_key(job)
        chei.append((kn, ki))
        radacina(kn)
        for k in (ki, ko, kp):
            if k:
                uneste(kn, k)
    # Anunț pus de o bursă și FĂRĂ descriere (nu știm angajatorul): îl legăm de un anunț cu
    # același titlu, în același loc, doar dacă exact O firmă are un astfel de anunț. Titlurile
    # scurte („Contabil”) nu intră: acolo două firme diferite se întâlnesc prea des.
    reale = {}
    for r, (kn, _) in zip(rows, chei):
        job = db.get(r["url"]) or r
        if not e_bursa(angajator(job)):
            reale.setdefault(_titlu_norm(job.get("title")), []).append((_loc_cuvinte(job), kn))
    for r, (kn, _) in zip(rows, chei):
        job = db.get(r["url"]) or r
        titlu = _titlu_norm(job.get("title"))
        if e_bursa(angajator(job)) and len(titlu) >= 15 and " " in titlu:
            loc = _loc_cuvinte(job)
            gasite = {radacina(k) for l, k in reale.get(titlu, []) if l & loc}
            if len(gasite) == 1:
                uneste(kn, gasite.pop())
    for r, (kn, _) in zip(rows, chei):
        r["group"] = radacina(kn)


def manual_links():
    slug = lambda q: quote(q.replace(" ", "-"))
    return [  # site-uri care blochează scripturile: le deschizi tu, din browser
        {"group": f"OLX {config.HOME_CITY}", "links": [{"q": q, "url": f"https://www.olx.ro/locuri-de-munca/{slug(config.HOME_CITY)}/q-{slug(q)}/"}
                                        for q in config.OLX_SEARCHES]},
        {"group": "OLX România", "links": [{"q": q, "url": f"https://www.olx.ro/locuri-de-munca/q-{slug(q)}/"}
                                           for q in config.OLX_SEARCHES]},
        {"group": f"BestJobs {config.HOME_CITY}", "links": [{"q": q, "url": f"https://www.bestjobs.eu/locuri-de-munca-in-{slug(config.HOME_CITY)}/{slug(q)}"}
                                             for q in config.BESTJOBS_SEARCHES]},
        {"group": "BestJobs remote", "links": [{"q": q, "url": f"https://www.bestjobs.eu/locuri-de-munca/{slug(q)}?location=remote"}
                                               for q in config.BESTJOBS_SEARCHES]},
    ]


def build_dashboard(db):
    rows, olx = build_rows(db), manual_links()
    sablon = ROOT / "dashboard_template.html"
    if not sablon.exists():     # pagina statică veche; aplicația din joburi.py nu are nevoie de ea
        return
    template = sablon.read_text(encoding="utf-8")
    html = (template.replace("__JOBS__", json.dumps(rows, ensure_ascii=False))
                    .replace("__OLX__", json.dumps(olx, ensure_ascii=False))
                    .replace("__UPDATED__", datetime.now().strftime("%d.%m.%Y %H:%M")))
    DASHBOARD.write_text(html, encoding="utf-8")
    print(f"Dashboard: {DASHBOARD}")


def ask_sites():
    """--sites a,b sau întrebare în terminal. Fără terminal (task programat): toate."""
    for i, a in enumerate(sys.argv):
        if a == "--sites" and i + 1 < len(sys.argv):
            return [s.strip().lower() for s in sys.argv[i + 1].split(",")]
    if not sys.stdin.isatty():
        return list(AUTO_SITES)
    keys = list(AUTO_SITES)
    print("Pe ce site-uri caut?")
    for n, k in enumerate(keys, 1):
        print(f"  {n}. {AUTO_SITES[k]}")
    print("  (OLX și BestJobs nu pot fi citite automat: le găsești ca link-uri în aplicație)")
    ans = input("Numerele separate prin virgulă, Enter = toate: ").strip()
    if not ans:
        return keys
    return [keys[int(x) - 1] for x in ans.replace(" ", "").split(",") if x.isdigit() and 0 < int(x) <= len(keys)]

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--dashboard-only" in sys.argv:
        db = load_db()
    elif "--enrich" in sys.argv:
        db = load_db()
        enrich(db)
        save_db(db)
    else:
        db = collect(ask_sites(), quick="--quick" in sys.argv)
    build_dashboard(db)
