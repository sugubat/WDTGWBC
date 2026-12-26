"""Sursă românească: eJobs. Citim datele pe care paginile de căutare le includ deja (JSON).

robots.txt-ul eJobs permite paginile 1-10 ale unei căutări; noi citim doar 1-2, cu pauze.
BestJobs și OLX blochează scripturile (403), așa că apar doar ca link-uri în dashboard.
"""
import html
import json
import re
import time
import random
from urllib.parse import quote

import requests

import config
import signals


def _city_slug():
    """Cum apare orașul în URL-urile eJobs: litere mici, cratimă, fără diacritice."""
    s = config.HOME_CITY.lower()
    for a, b in (("ă", "a"), ("â", "a"), ("î", "i"), ("ș", "s"), ("ț", "t"), (" ", "-")):
        s = s.replace(a, b)
    return s

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"}


def _slug(term):
    return quote(term.lower().replace(" ", "-"))


def _get(url):
    r = requests.get(url, headers=UA, timeout=25)
    r.raise_for_status()
    return r.text


# ---------- eJobs (Nuxt: datele sunt într-un tablou "devalue" cu referințe prin index) ----------

def _nuxt_resolve(arr):
    memo = {}

    def res(i):
        if not isinstance(i, int) or i < 0 or i >= len(arr):
            return i
        if i in memo:
            return memo[i]
        v = arr[i]
        if isinstance(v, dict):
            out = {}
            memo[i] = out
            for k, x in v.items():
                out[k] = res(x)
            return out
        if isinstance(v, list):
            if v and isinstance(v[0], str) and v[0] in ("Reactive", "ShallowReactive", "Ref", "ShallowRef"):
                memo[i] = res(v[1])
                return memo[i]
            if v and isinstance(v[0], str) and v[0] in ("Date", "Set", "Map", "null", "undefined"):
                memo[i] = v[1] if len(v) > 1 and v[0] == "Date" else None
                return memo[i]
            out = []
            memo[i] = out
            out.extend(res(x) for x in v)
            return out
        memo[i] = v
        return v

    return res


def ejobs_search(term, city=None, page=1):
    city = city or _city_slug()
    url = f"https://www.ejobs.ro/locuri-de-munca/{city}/{_slug(term)}" + (f"/pagina{page}" if page > 1 else "")
    h = _get(url)
    m = re.search(r'id="__NUXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
    if not m:
        return []
    arr = json.loads(m.group(1))
    res = _nuxt_resolve(arr)
    jobs = []
    for i, v in enumerate(arr):
        if isinstance(v, dict) and {"title", "company", "creationDate", "slug"} <= v.keys():
            jobs.append(res(i))
    return jobs


def ejobs_to_job(d, track, today, remote):
    comp = d.get("company") or {}
    locs = d.get("locations") or []
    addr = ", ".join(l.get("address", "") for l in locs if isinstance(l, dict))
    return {
        "url": f"https://www.ejobs.ro/user/locuri-de-munca/{d['slug']}/{d['id']}",
        "site": "ejobs",
        "title": d.get("title", ""),
        "company": comp.get("name", "") if isinstance(comp, dict) else "",
        "location": addr or (f"Remote, {config.HOME_COUNTRY}" if remote else config.HOME_CITY_FULL),
        "is_remote": remote,
        "date_posted": (d.get("creationDate") or "")[:10],
        "expires": (d.get("expirationDate") or "")[:10],
        "company_verified": bool(comp.get("verified")) if isinstance(comp, dict) else False,
        "description": "",
        "company_url": f"https://www.ejobs.ro/company/{comp.get('slug')}/{comp.get('id')}" if isinstance(comp, dict) and comp.get("slug") else "",
        "job_url_direct": "",
        "emails": "",
        "track": track,
        "first_seen": today,
    }


def _html_text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def ejobs_enrich(job):
    """Pagina anunțului are data REALĂ de publicare; în listă apare data reactualizării."""
    h = _get(job["url"])
    m = re.search(r'id="__NUXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
    if not m:
        return False
    arr = json.loads(m.group(1))
    res = _nuxt_resolve(arr)
    for i, v in enumerate(arr):
        if isinstance(v, dict) and "republishDate" in v and "creationDate" in v:
            d = res(i)
            created = (d.get("creationDate") or "")[:10]
            republished = (d.get("republishDate") or "")[:10]
            job["date_posted"] = created or job["date_posted"]
            job["republished_at"] = republished
            job["reposted"] = bool(created and republished and republished != created)
            job["workmode"] = (d.get("workModel") or "").lower()
            job["is_remote"] = job["workmode"] == "remote" or job["is_remote"]
            details = d.get("details") or {}
            job["description"] = signals.html_to_text(details.get("jobDescription", ""))[:6000]
            job["required_languages"] = [l.get("name", "") for l in d.get("languagesNamesWUrl") or []
                                         if isinstance(l, dict)]
            job["enriched"] = True
            return True
    return False


def collect(searches, today, ejobs_pages=2):
    """searches: listă de (pistă, termen). Întoarce {url: job} din eJobs (orașul tău + remote)."""
    out = {}
    for track, term in searches:
        for city, remote in ((_city_slug(), False), ("remote", True)):
            for page in range(1, ejobs_pages + 1):
                try:
                    found = ejobs_search(term, city, page)
                except (requests.RequestException, ValueError) as e:
                    print(f"   ejobs eroare ({term}): {e}")
                    break
                for d in found:
                    j = ejobs_to_job(d, track, today, remote)
                    out.setdefault(j["url"], j)
                time.sleep(random.uniform(1.5, 3))
                if len(found) < 20:
                    break
    return out
