"""Sursă: peviitor.ro, agregator românesc open-source care ia anunțurile direct de pe site-urile firmelor."""
import html
import time
import random

import requests

import config
import signals

API = "https://api.peviitor.ro/v1/search/"
HEADERS = {"User-Agent": "job-radar-personal/1.0"}


def _search(term, city=None, page=1):
    """Anunțurile pentru un termen. `city` e ignorat: API-ul nu-l mai acceptă.

    Un 404 de la peviitor nu e o eroare, e „n-am găsit nimic" — îl tratăm ca listă goală,
    altfel fiecare căutare fără rezultate ar apărea ca eroare și ar opri bucla.
    """
    r = requests.get(API, params={"q": term, "page": page}, headers=HEADERS, timeout=20)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    try:
        return r.json()["response"]["docs"]
    except (ValueError, KeyError):
        return []


def _as_list(v):
    return v if isinstance(v, list) else [v] if v else []


def to_job(d, track, today):
    # peviitor spune că ia anunțurile de pe site-urile firmelor. Pentru ~40% nu e așa:
    # link-ul duce la altă bursă. Dacă e cazul, reținem care, și nu mai pretindem că
    # avem link-ul angajatorului.
    via = signals.repost_board(d["url"])
    city = ", ".join(dict.fromkeys(_as_list(d.get("city")) or _as_list(d.get("location"))))
    mode = (d.get("remote") or d.get("workmode") or "").lower()
    return {
        "url": d["url"],
        "site": "peviitor",
        "title": html.unescape(d.get("title") or ""),
        "company": html.unescape(d.get("company") or ""),
        "location": city + (", Romania" if "romania" not in city.lower() and "românia" not in city.lower() else ""),
        "is_remote": mode == "remote",
        "workmode": mode,
        # câmpul "date" al lor e data ultimei colectări, nu a publicării: nu-l folosim ca vechime
        "date_posted": "",
        "description": " ".join(_as_list(d.get("tags"))),
        "cif": d.get("cif") or "",
        "company_url": "",
        # Doar când chiar e site-ul firmei. Altfel rămâne gol, iar butonul
        # „Site-ul firmei" caută firma în loc să te trimită înapoi pe bursă.
        "job_url_direct": "" if via else d["url"],
        "via": via,
        "emails": "",
        "track": track,
        "first_seen": today,
    }


def collect(searches, today, pages_city=3, pages_remote=2):
    """searches: listă de (pistă, termen). Anunțurile din orașul tău + cele remote din toată țara."""
    jobs = {}
    for track, term in searches:
        plan = [(config.HOME_CITY, p) for p in range(1, pages_city + 1)] + \
               [(None, p) for p in range(1, pages_remote + 1)]
        for city, page in plan:
            try:
                docs = _search(term, None, page)
            except (requests.RequestException, ValueError, KeyError) as e:
                print(f"   peviitor eroare ({term}): {e}")
                break
            if not docs:
                break
            for d in docs:
                if not d.get("url"):
                    continue
                job = to_job(d, track, today)
                cities = job["location"].lower()
                # Fără filtru de oraș păstrăm doar remote-ul; API-ul ignoră parametrul de remote.
                if city is None and not job["is_remote"]:
                    continue
                if city and city.split("-")[0].lower() not in cities and not job["is_remote"]:
                    continue
                jobs.setdefault(job["url"], job)
            if len(docs) < 12:
                break
            time.sleep(random.uniform(0.5, 1.5))
    return jobs
