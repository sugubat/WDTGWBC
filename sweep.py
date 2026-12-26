"""Măturare completă LinkedIn: toate anunțurile dintr-o zonă, fără cuvinte-cheie.

De ce există: căutările pe titluri (jobfinder) văd doar ce le ceri. Dacă un anunț bun
are un titlu la care nu te-ai gândit, nu îl vezi niciodată. Aici cerem tot ce e
publicat într-o zonă, în ultimele N zile, și lăsăm scorul față de CV să decidă.

Limita LinkedIn: ~975 de anunțuri per căutare (la start=975 răspunde gol, la 1000 dă 400).
De asta feliem după timp: un oraș pe 7 zile și remote din toată țara pe 24h încap de
obicei sub plafon. Dacă o felie îl atinge totuși, o marcăm drept incompletă — micșorează
`days` pentru ea. Rulează `python sweep.py` ca să vezi cifrele pentru zona ta.
"""
import html
import json
import random
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import config
import liveness

API = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
PAGE = "https://www.linkedin.com/jobs/search"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
# LinkedIn întoarce 10 carduri pe cerere, nu 30 (ușor de greșit: "base-card" apare de 3 ori per card).
# Dacă pășești din 30 în 30, pierzi două treimi din anunțuri fără niciun semn de eroare.
PER_PAGE = 10
CAP = 975          # dincolo de atât LinkedIn nu mai dă nimic, oricât ai insista

# FEREASTRA DE TIMP: de la ultima măturare completă, nu mereu 7 zile.
#
# De ce: între 2 și 8 decembrie 2026 TOATE cele 29 de măturări s-au oprit din 429
# (LinkedIn cere pauză), niciuna din plafonul de 975. LinkedIn lasă cam 5-10 pagini,
# apoi refuză. Runda pornește de 2-3 ori pe zi și cerea de fiecare dată ultimele 7 zile,
# deci își consuma răbdarea LinkedIn pe pagini pe care le aveam deja de la runda trecută.
# Acum cerem doar ce a apărut de la ultima măturare COMPLETĂ (plus o marjă), care pentru
# orașul tău înseamnă câteva pagini. O dată pe săptămână încercăm totuși fereastra întreagă,
# ca să prindem ce a scăpat (anunțuri republicate, ore în care n-a rulat nimic).
STARE = Path(__file__).with_name("sweep_state.json")
MARJA_ORE = 2              # suprapunere cu runda trecută: datele LinkedIn nu sunt la secundă
MIN_ORE = 2                # sub atât nu are rost: e oricum o singură pagină
COMPLETA_LA_ZILE = 7       # cât de des încercăm fereastra întreagă a feliei

# Nivelele, de la cel mai aproape de tine la cel mai departe. Fiecare felie trebuie să
# rămână sub CAP ca să fie completă — de asta zonele mari au fereastră de timp mai scurtă.
#
# Nivelele 4 (EMEA remote) și 5 (global remote) NU sunt aici: au 19.000, respectiv 29.000
# de anunțuri pe zi, de 20-30 de ori peste plafon. Filtrul pe funcție (f_F) al LinkedIn,
# care le-ar fi tăiat în felii, e ignorat de endpoint-ul public — am verificat, întoarce
# aceleași rezultate. Acolo rămân căutările pe titluri din config.LOCATIONS.
SWEEPS = [
    {"key": "oras", "level": 1, "label": config.HOME_CITY, "loc": config.HOME_CITY_FULL,
     "days": 7, "remote": False},
    {"key": "judet", "level": 2, "label": "Județul " + config.HOME_REGION,
     "loc": config.HOME_REGION_FULL, "days": 7, "remote": False},
    {"key": "tara_remote", "level": 3, "label": config.HOME_COUNTRY + " remote",
     "loc": config.HOME_COUNTRY, "days": 1, "remote": True,
     # Zona asta nu încape în ce ne lasă LinkedIn: ~500 de anunțuri în 9 ore, iar LinkedIn
     # dă cam 10 pagini și apoi răspunde 429, oricât de lungi ar fi pauzele (pe 10 dec, cu
     # 13s între pagini și 2 x 5 minute de pauză, a adus 113, mai puțin decât cu pauze scurte).
     # Deci nu mai încercăm s-o terminăm. Cerem:
     #   newest  - cele mai noi întâi (sortBy=DD), ca paginile pe care le primim să fie
     #             cele proaspete, nu mereu aceleași anunțuri din topul de relevanță;
     #   advance - fereastra pornește de la ultima ÎNCERCARE, nu de la ultima măturare
     #             completă (care aici n-ar veni niciodată, deci fereastra ar rămâne mereu 24h).
     #   marja_ore - suprapunere mică (15 min): cu mini-runde din oră în oră, marja de 2h
     #             ar tripla fereastra și ar trece iar de cele ~10 pagini permise.
     "newest": True, "advance": True, "marja_ore": 0.25, "min_ore": 1},
]

# Ce rămâne acoperit doar prin căutări pe titluri: îl arătăm în aplicație ca să nu crezi
# că ai totul, când de fapt acolo vezi doar ce am știut să cer.
KEYWORD_ONLY = [
    {"key": "emea_remote", "level": 4, "label": "EMEA remote", "why": "19.000+ anunțuri/zi"},
    {"key": "global_remote", "level": 5, "label": "Global remote", "why": "29.000+ anunțuri/zi"},
]

# Nivelul unui anunț după locație: cât de aproape e de tine.
LEVEL_NAMES = {1: config.HOME_CITY, 2: "Județul " + config.HOME_REGION,
               3: config.HOME_COUNTRY + " remote",
               4: "EMEA remote", 5: "Global remote",
               9: "On-site, altă localitate"}
# Nivelul 8 există doar dacă ai chiar un oraș de rezervă. Altfel level_of() nu-l întoarce
# niciodată, iar interfața ar arăta un filtru care nu poate avea nimic în el.
if config.FALLBACK_CITY:
    LEVEL_NAMES[8] = config.FALLBACK_CITY + " (on-site)"

# Țări europene, ca să separăm "remote din Europa" de "remote de oriunde".
_EUROPE = re.compile(
    r"\b(albania|andorra|austria|belgium|belgique|bosnia|bulgaria|croatia|cyprus|czech|"
    r"denmark|estonia|finland|france|germany|deutschland|greece|hungary|iceland|ireland|"
    r"italy|italia|kosovo|latvia|liechtenstein|lithuania|luxembourg|malta|moldova|monaco|"
    r"montenegro|netherlands|nederland|north macedonia|norway|poland|polska|portugal|"
    r"serbia|slovakia|slovenia|spain|españa|sweden|switzerland|schweiz|suisse|turkey|türkiye|"
    r"ukraine|united kingdom|england|scotland|wales|emea|europe|european union|"
    r"middle east|israel|south africa|egypt|morocco|kenya|nigeria|uae|emirates)\b")


def level_of(location, is_remote):
    """Nivelul (1-5) după textul locației; 9 pentru on-site într-un oraș unde nu te muți.

    Anunțurile din căutările pe titluri nu vin cu nivel, așa că îl deducem aici.
    Atenție la capcana evidentă: un job on-site în alt oraș NU e "județul tău" doar
    pentru că scrie "Romania" în adresă — e un job la care nu poți aplica.
    """
    loc = (location or "").lower()
    if any(a in loc for a in config.HOME_CITY_ALIASES):
        return 1
    if any(a in loc for a in config.HOME_REGION_ALIASES):
        return 2
    if not is_remote:
        # Orașul de rezervă e tot on-site, dar e singurul la care ai zis că te-ai uita
        # dacă nu e nimic mai aproape — deci merită un rang al lui, nu grămada comună.
        if config.FALLBACK_CITY and any(a in loc for a in config.FALLBACK_CITY_ALIASES):
            return 8
        return 9          # on-site altundeva: nu te muți, deci nu e nivelul nimănui
    if config.HOME_COUNTRY.lower() in loc or "românia" in loc:
        return 3
    if _EUROPE.search(loc):
        return 4
    return 5


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")


def _secs(sw):
    """Fereastra în secunde: cea calculată pentru rundă, altfel toată felia."""
    return sw.get("secs") or sw["days"] * 86400


def _params(sw, start=None):
    p = f"keywords=&location={quote(sw['loc'])}&f_TPR=r{_secs(sw)}"
    if sw.get("remote"):
        p += "&f_WT=2"
    if sw.get("newest"):
        p += "&sortBy=DD"
    return p + (f"&start={start}" if start is not None else "")


def reported_total(sw):
    """Câte anunțuri spune LinkedIn că are pentru felia asta. '1,000+' înseamnă că nu știe nici el."""
    try:
        h = _get(f"{PAGE}?{_params(sw)}")
    except Exception:
        return None
    m = re.search(r"results-context-header__job-count[^>]*>([^<]+)<", h)
    if not m:
        return None
    raw = m.group(1).strip()
    n = int(re.sub(r"[^\d]", "", raw) or 0)
    return {"text": raw, "n": n, "exact": "+" not in raw}


def _text(s):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def job_id(url):
    """Linkurile din măturare arată altfel decât cele din JobSpy; le aducem la aceeași formă
    (https://www.linkedin.com/jobs/view/<id>), altfel același anunț ar intra de două ori."""
    m = re.search(r"/jobs/view/(?:[^/?]*-)?(\d+)", url)
    return f"https://www.linkedin.com/jobs/view/{m.group(1)}" if m else url


def parse_cards(page_html):
    """Un card = titlu, firmă, locație, data publicării, link. Descrierea vine abia de pe pagina anunțului."""
    out = []
    for c in re.split(r"(?=<li>)", page_html)[1:]:
        m = re.search(r'base-card__full-link[^>]*href="([^"?]+)', c)
        if not m:
            continue
        title = re.search(r'base-search-card__title">(.*?)</h3>', c, re.S)
        comp = re.search(r'base-search-card__subtitle">(.*?)</h4>', c, re.S)
        loc = re.search(r'job-search-card__location">(.*?)</span>', c, re.S)
        date = re.search(r'datetime="([\d-]+)"', c)
        acum = re.search(r'datetime="[\d-]+"[^>]*>\s*([^<]+?)\s*<', c)
        out.append({
            "url": job_id(html.unescape(m.group(1))),
            "title": _text(title.group(1)) if title else "",
            "company": _text(comp.group(1)) if comp else "",
            "location": _text(loc.group(1)) if loc else "",
            "date_posted": date.group(1) if date else "",
            "ago": acum.group(1) if acum else "",
        })
    return out


def sweep_one(sw, max_pages=100, log=print):
    """Paginează o felie până se termină anunțurile sau până lovim plafonul LinkedIn."""
    total = reported_total(sw)
    if total:
        log(f"  LinkedIn raportează {total['text']} anunțuri pentru {sw['label']} "
            f"(ultimele {_durata(_secs(sw))})")
    jobs, start, pages = {}, 0, 0
    hit_cap = exhausted = False
    stop = "max_pages"              # de ce ne-am oprit; ajunge în log și în coverage.json
    stalls = 0                      # de câte ori ne-a cerut LinkedIn să încetinim
    while pages < max_pages and start < CAP:
        try:
            cards = parse_cards(_get(f"{API}?{_params(sw, start)}"))
        except urllib.error.HTTPError as e:
            max_429 = sw.get("max_429", 6)
            if e.code in (429, 503) and stalls < max_429:
                stalls += 1
                # Zona își poate cere pauza ei (pauza_429); altfel, așteptare tot mai lungă.
                wait = sw.get("pauza_429") or 20 * stalls
                log(f"  LinkedIn cere o pauză ({stalls}/{max_429}); aștept {wait}s")
                time.sleep(wait)
                continue
            log(f"  oprit la start={start}: {e}")
            stop = "429" if e.code in (429, 503) else "eroare"
            break
        except Exception as e:
            log(f"  oprit la start={start}: {e}")
            stop = "eroare"
            break
        pages += 1
        if pages == 1 and sw.get("newest") and cards:
            log("  " + _verifica_ordinea(cards))
        if not cards:
            exhausted = True        # s-au terminat anunțurile: asta e singura dovadă că avem tot
            stop = "gata"
            break
        for c in cards:
            jobs[c["url"]] = c
        start += PER_PAGE
        if start >= CAP:
            hit_cap = True
            stop = "plafon"
        if pages % 10 == 0:
            log(f"  {sw['label']}: {len(jobs)} anunțuri strânse…")
        # Ritmul vine din liveness.PAUZA_SITE, nu dintr-o cifră scrisă aici.
        #
        # De ce: aveam DOUĂ ritmuri diferite pentru același site, în același proiect.
        # Verificarea de activitate merge la 7 secunde și a dus peste 1.300 de cereri
        # fără un singur blocaj. Măturarea mergea la 1,8-3 secunde — și pe 2 decembrie
        # 2026 a fost refuzată de la PRIMA cerere, în toate cele trei zone, pierzând 23
        # de minute în pauze de penalizare și întorcând trei măturări incomplete.
        # Știam deja ce ritm acceptă LinkedIn; partea asta de cod n-aflase.
        #
        # Pare mai lent și nu e: 6 pagini la 7s înseamnă 42 de secunde de așteptare.
        # Ieri am plătit 23 de minute de backoff și tot n-am terminat nicio măturare.
        time.sleep(sw["pauza"] + random.uniform(0, 0.8) if sw.get("pauza")
                   else liveness.pauza("linkedin"))
    return jobs, {
        "label": sw["label"], "days": sw["days"], "level": sw["level"],
        "window_h": round(_secs(sw) / 3600, 1),   # fereastra cerută efectiv în runda asta
        "full": bool(sw.get("full", True)),       # True = toată felia, False = doar ce e nou
        "stop": stop,
        "reported": total["text"] if total else None,
        "collected": len(jobs),
        # Completă DOAR dacă am citit până s-au terminat anunțurile. Dacă ne-am oprit
        # din plafon, din erori sau din max_pages, nu știm ce a rămas pe dinafară —
        # și un "complet" mincinos e mai rău decât niciun indicator.
        "complete": exhausted and not hit_cap,
        "stalls": stalls,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


# Ce înseamnă fiecare motiv de oprire, în cuvinte. Înainte, logul scria „plafon atins”
# la ORICE măturare incompletă, deși plafonul n-a fost atins niciodată: era mereu 429.
MOTIV = {
    "gata": "complet",
    "429": "LinkedIn a refuzat cererile (429) și după pauze, incomplet",
    "plafon": "plafonul LinkedIn de 975 atins, incomplet",
    "eroare": "oprit de o eroare de rețea, incomplet",
    "max_pages": "limita de pagini a scriptului atinsă, incomplet",
}


def _minute_in_urma(txt):
    """'35 minutes ago' -> 35, '2 hours ago' -> 120. None dacă nu înțelegem textul."""
    m = re.match(r"(\d+)\s+(second|minute|hour|day|week|month)", txt or "")
    if not m:
        return None
    mult = {"second": 1 / 60, "minute": 1, "hour": 60, "day": 1440, "week": 10080, "month": 43200}
    return int(m.group(1)) * mult[m.group(2)]


def _verifica_ordinea(cards):
    """Spune în log dacă LinkedIn chiar a respectat sortBy=DD pe prima pagină.

    Nu l-am putut testa înainte (parametrul nu e documentat public), așa că îl verificăm
    la fiecare rundă: dacă vechimea anunțurilor crește pe pagină, ordinea e respectată."""
    v = [x for x in (_minute_in_urma(c.get("ago")) for c in cards) if x is not None]
    if len(v) < 3:
        return "ordine: nu pot verifica (lipsește vechimea pe carduri)"
    if all(a <= b for a, b in zip(v, v[1:])):
        return f"ordine: cele mai noi întâi, respectată ({v[0]:.0f}-{v[-1]:.0f} min pe prima pagină)"
    return f"ordine: NErespectată, LinkedIn pare să ignore sortBy=DD ({', '.join(f'{x:.0f}' for x in v)} min)"


def _durata(secs):
    ore = secs / 3600
    if ore >= 24 and abs(ore / 24 - round(ore / 24)) < 0.05:
        n = round(ore / 24)
        return f"{n} {'zi' if n == 1 else 'zile'}"
    return f"{ore:.0f} ore" if ore >= 2 else f"{ore:.1f} ore"


def _citeste_stare():
    try:
        return json.loads(STARE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _scrie_stare(st):
    try:
        STARE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass                # starea e o optimizare: fără ea, data viitoare cerem fereastra întreagă


def fereastra(sw, stare, acum=None):
    """Ce fereastră cerem pentru felia `sw` acum. Întoarce (secunde, e_completa).

    - Dacă n-am mai încercat fereastra întreagă de COMPLETA_LA_ZILE, o încercăm acum.
    - Altfel cerem de la ultima măturare completă (sau, dacă n-a reușit niciuna, de la
      ultima încercare întreagă), plus MARJA_ORE, dar niciodată peste fereastra feliei.
    O măturare incompletă NU mută reperul înainte: runda următoare cere din nou și ce a scăpat.
    """
    acum = acum or datetime.now()
    tot = sw["days"] * 86400
    s = stare.get(sw["key"], {})
    try:
        ultima_full = datetime.fromisoformat(s["full_at"])
    except Exception:
        ultima_full = None
    if not ultima_full or acum - ultima_full >= timedelta(days=COMPLETA_LA_ZILE):
        return tot, True
    repere = [s.get("ok_at")] + ([s.get("try_at")] if sw.get("advance") else [])
    repere = [r for r in repere if r] or [s["full_at"]]
    try:
        reper = max(datetime.fromisoformat(r) for r in repere)
    except Exception:
        return tot, True
    secs = int((acum - reper).total_seconds() + sw.get("marja_ore", MARJA_ORE) * 3600)
    secs = max(secs, int(sw.get("min_ore", MIN_ORE) * 3600))
    if secs >= tot:
        return tot, True
    return secs, False


def sweep_all(log=print, only=None, levels=None):
    """Feliile cerute. `levels` = lista de nivele bifate (None = toate).

    Feliile nebifate nu se ating: raportul lor de acoperire rămâne cel de data trecută,
    ca indicatorul din header să nu arate brusc „0 anunțuri” pentru o zonă pe care
    doar n-ai mai căutat-o acum.
    """
    jobs, cover = {}, {}
    for sw in KEYWORD_ONLY:
        if levels and sw["level"] not in levels:
            continue
        cover[sw["key"]] = {"label": sw["label"], "level": sw["level"], "collected": None,
                            "complete": False, "keyword_only": True, "why": sw["why"]}
    for sw in SWEEPS:
        if only and sw["key"] not in only:
            continue
        if levels and sw["level"] not in levels:
            continue
        stare = _citeste_stare()
        pornit = datetime.now()
        secs, full = fereastra(sw, stare, pornit)
        sw = dict(sw, secs=secs, full=full)
        log(f"Măturare LinkedIn — {sw['label']}, ultimele {_durata(secs)}"
            + (" (fereastra întreagă)…" if full else
               " (de la ultima încercare)…" if sw.get("advance") else
               " (de la ultima măturare completă)…"))
        got, info = sweep_one(sw, log=log)
        s = stare.setdefault(sw["key"], {})
        if full:
            s["full_at"] = pornit.isoformat(timespec="seconds")
        if info["complete"]:
            s["ok_at"] = pornit.isoformat(timespec="seconds")
        if sw.get("advance"):
            s["try_at"] = pornit.isoformat(timespec="seconds")
        _scrie_stare(stare)
        for c in got.values():
            c["level"] = sw["level"]
        jobs.update(got)
        cover[sw["key"]] = info
        log(f"  {info['collected']} anunțuri · " + ("" if info["complete"] else "⚠ ")
            + MOTIV.get(info["stop"], "incomplet"))
    return jobs, cover


if __name__ == "__main__":
    j, c = sweep_all()
    print(f"\n{len(j)} anunțuri unice.")
    for k, v in c.items():
        print(f"  {v['label']}: {v['collected']} (raportat: {v['reported']}) "
              f"{'complet' if v['complete'] else 'INCOMPLET'}")
