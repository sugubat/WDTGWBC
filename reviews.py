"""Review-uri despre firme de pe undelucram.ro (robots.txt permite citirea).

Pagina /ro/companii/<nume> e o căutare: listează firmele care se potrivesc, fiecare cu nota (din 5),
procentul care o recomandă și numărul de evaluări. Alegem rezultatul al cărui nume se potrivește
cu firma din anunț; dacă niciunul nu se potrivește clar, nu inventăm o notă.
Rezultatele se păstrează 30 de zile în reviews.json, ca să nu cerem aceeași firmă de mai multe ori.
"""
import json
import re
import time

import config
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).parent
CACHE = ROOT / "reviews.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"}
MAX_AGE_DAYS = 30
# Cuvinte care nu deosebesc o firmă de alta. Orașul și țara ta intră automat.
NOISE = re.compile(
    r"\b(s\.?\s?r\.?\s?l\.?|s\.?\s?a\.?|ltd|gmbh|inc|group|the|company|"
    + "|".join(re.escape(w).replace(r"\-", "[- ]") for w in
               [config.HOME_COUNTRY.lower(), "românia", config.HOME_CITY.lower()]
               + config.HOME_REGION_ALIASES
               + ["bucharest", "bucurești", "bucuresti"])
    + r"|solutions|services|international|europe)\b")


def words(name):
    return [w for w in re.sub(r"[^\w]+", " ", NOISE.sub(" ", (name or "").lower())).split() if len(w) > 1]


def slug(name):
    return "-".join(words(name)[:3])


def _text(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def parse_results(html):
    out = []
    for m in re.finditer(r'<h4 class="text-dark mb-3">(.*?)</h4>', html, re.S):
        name = _text(m.group(1))
        nxt = html.find('<h4 class="text-dark mb-3">', m.end())       # până la următorul rezultat
        before, after = html[max(0, m.start() - 4000):m.start()], html[m.end():nxt if nxt > 0 else m.end() + 15000]
        links = re.findall(r'<a [^>]*href="(https://www\.undelucram\.ro/ro/prezentare-[^"]+)"', before)
        rating = re.search(r'fw-bolder fs-5">\s*(\d+(?:,\d+)?)\s*<', after)
        rec = re.search(r"(\d+)% recomandă", after)
        pos = after.find("page-search-organisations-counts")
        counts = _text(after[pos:pos + 2500]) if pos >= 0 else ""
        nrev = re.search(r"(\d+) Evaluări", counts)
        nsal = re.search(r"(\d+) Salarii", counts)
        out.append({
            "name": name, "url": links[-1] if links else "",
            "rating": float(rating.group(1).replace(",", ".")) if rating else None,
            "recommend": int(rec.group(1)) if rec else None,
            "reviews": int(nrev.group(1)) if nrev else 0,
            "salaries": int(nsal.group(1)) if nsal else 0,
        })
    return out


def best_match(company, results):
    """Rezultatul ale cărui cuvinte se suprapun cel mai mult cu numele firmei din anunț."""
    want = set(words(company))
    if not want:
        return None
    best, best_score = None, 0.0
    for r in results:
        have = set(words(r["name"]))
        if not have:
            continue
        jaccard = len(want & have) / len(want | have)
        # "MDPI" vs "MDPI Open Access Publishing": toate cuvintele noastre sunt în numele lor -> e aceeași firmă
        contained = 0.6 if want <= have else 0.0
        score = max(jaccard, contained)
        if score > best_score:
            best, best_score = r, score
    return best if best_score >= 0.5 else None


def load_cache():
    return json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}


def save_cache(c):
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(CACHE)


def lookup(company, cache=None, force=False):
    """{"found": bool, "rating", "recommend", "reviews", "name", "url", "checked"} pentru o firmă."""
    key = slug(company)
    if not key:
        return {"found": False}
    cache = load_cache() if cache is None else cache
    hit = cache.get(key)
    if hit and not force and (date.today() - date.fromisoformat(hit["checked"])).days < MAX_AGE_DAYS:
        return hit
    try:
        r = requests.get(f"https://www.undelucram.ro/ro/companii/{quote(key)}", headers=UA, timeout=20)
        results = parse_results(r.text) if r.status_code == 200 else None
    except requests.RequestException:
        results = None
    if results is None:
        return hit or {"found": False}           # eroare de rețea: nu suprascriem ce știm
    m = best_match(company, results)
    entry = ({"found": True, **m} if m else {"found": False, "candidates": [x["name"] for x in results[:3]]})
    entry["checked"] = date.today().isoformat()
    entry["search_url"] = f"https://www.undelucram.ro/ro/companii/{quote(key)}"
    cache[key] = entry
    save_cache(cache)
    return entry


def lookup_many(companies, limit=40, log=print):
    """Pentru căutare: completează review-urile firmelor noi (cu pauze, max `limit` cereri)."""
    cache = load_cache()
    todo = []
    for c in dict.fromkeys(companies):
        k = slug(c)
        if k and (k not in cache or (date.today() - date.fromisoformat(cache[k]["checked"])).days >= MAX_AGE_DAYS):
            todo.append(c)
    found = 0
    for c in todo[:limit]:
        found += bool(lookup(c, cache).get("found"))
        time.sleep(1.5)
    if todo:
        log(f"Review-uri undelucram.ro: {min(len(todo), limit)} firme verificate, {found} găsite.")
    return cache


def for_company(company, cache):
    """Doar din cache (rapid, fără rețea), pentru afișare."""
    return cache.get(slug(company))
