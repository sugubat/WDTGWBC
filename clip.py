"""Butonul "Trimite în Job Radar": bookmarklet-ul deschide /clip cu pagina curentă,
iar aici ghicim titlul, firma și site-ul, ca să confirmi dintr-un click."""
import html
import json
import re

import config
from urllib.parse import urlparse

SITE_BY_HOST = {"linkedin.": "linkedin", "olx.": "olx", "bestjobs.": "bestjobs", "ejobs.": "ejobs",
                "indeed.": "indeed", "peviitor.": "peviitor"}
SITE_SUFFIX = re.compile(r"\s*[|\-–]\s*(LinkedIn|OLX\.ro|OLX|Bestjobs(\.eu)?|eJobs(\.ro)?|Indeed.*)\s*$", re.I)

# Bookmarklet: deschide aplicația cu adresa, titlul și textul paginii (sau doar textul selectat).
# Folosim o fereastră nouă (navigare), nu fetch: site-urile nu pot bloca asta prin CORS.
BOOKMARKLET = (
    "javascript:(()=>{const e=encodeURIComponent,h=document.querySelector('h1'),"
    "t=(getSelection().toString()||document.body.innerText).slice(0,4000);"
    "window.open('http://127.0.0.1:8770/clip?url='+e(location.href)+'&title='+e(document.title)"
    "+'&h1='+e(h?h.innerText:'')+'&text='+e(t),'_blank')})()"
)


def detect_site(url):
    host = urlparse(url).netloc.lower()
    return next((s for k, s in SITE_BY_HOST.items() if k in host), "manual")


def canonical_url(url):
    """LinkedIn logat pune jobul în ?currentJobId=..., iar căutarea salvează /jobs/view/ID.
    Aducem totul la /jobs/view/ID, ca anunțul să fie recunoscut dacă e deja în Job Radar."""
    m = re.search(r"linkedin\.[a-z.]+.*?(?:currentJobId=|/jobs/view/(?:[^/?]*-)?)(\d{6,})", url)
    return f"https://www.linkedin.com/jobs/view/{m.group(1)}" if m else url


def parse(q):
    """q: parametrii din /clip. Întoarce câmpurile pentru formularul de confirmare."""
    url = canonical_url(q.get("url", "").strip())
    page_title = SITE_SUFFIX.sub("", re.sub(r"^\(\d+\)\s*", "", q.get("title", ""))).strip()
    h1 = q.get("h1", "").strip()
    site = detect_site(url)
    title, company, location = h1 or page_title, "", ""

    m = re.match(r"(?:\(\d+\)\s*)?(.+?) hiring (.+?) in (.+)$", page_title)   # LinkedIn public
    if site == "linkedin" and m:
        company, title, location = m.group(1), m.group(2), m.group(3)
    elif site == "linkedin" and " | " in page_title:                           # LinkedIn logat
        parts = page_title.split(" | ")
        title, company = parts[0], parts[1] if len(parts) > 1 else ""
    elif " - " in page_title and not h1:
        title, company = page_title.split(" - ", 1)

    # OLX nu are o structură fixă, dar pune etichete în text: "Firma:", "Salariu:".
    # Le citim din textul paginii, pe care bookmarklet-ul îl trimite oricum.
    text = q.get("text", "")
    if site == "olx":
        fm = re.search(r"(?:Firma|Companie|Angajator)\s*:?\s*(.{2,60})", text)
        if fm and not company:
            company = fm.group(1).strip().split("\n")[0]
        # Titlul de pe OLX vine din h1; dacă lipsește, prima linie din text e titlul.
        if not title or title.lower().startswith("olx"):
            title = (text.strip().split("\n") or [""])[0][:200]

    if not location:
        lm = re.search(rf"\b({config.HOME_CITY}|București|Bucuresti|Remote|Timișoara|Iași|Brașov|Oradea|Sibiu)\b",
                       q.get("text", ""), re.I)
        location = lm.group(1) if lm else ""
    # Telefon românesc: 07xx xxx xxx, cu sau fără spații/prefix. Pe OLX e des în anunț
    # și e singurul canal care ocolește complet filtrele automate.
    pm = re.search(r"(?:\+4\s*)?\b0?7\d{2}[\s.-]?\d{3}[\s.-]?\d{3}\b", q.get("text", ""))
    phone = re.sub(r"[\s.-]", "", pm.group(0)) if pm else ""
    return {"url": url, "title": title[:200], "company": company[:120], "site": site,
            "location": location, "phone": phone,
            "description": q.get("text", "")[:6000]}


def page(prefill, existing):
    """Pagina mică deschisă de bookmarklet: confirmi, salvezi, se închide."""
    known = ""
    if existing:
        known = (f'<p class="warn">Deja în Job Radar'
                 + (f' · status: <b>{html.escape(existing)}</b>' if existing != "nou" else "")
                 + '. Dacă salvezi din nou, nu se dublează.</p>')
    sites = ["linkedin", "olx", "bestjobs", "ejobs", "indeed", "peviitor", "manual"]
    opts = "".join(f'<option value="{s}"{" selected" if s == prefill["site"] else ""}>{s}</option>' for s in sites)
    f = {k: html.escape(v) for k, v in prefill.items()}
    return f"""<!doctype html><html lang="ro"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Trimite în Job Radar</title>
<style>
 :root {{ --bg:#f6f5f2; --card:#fff; --ink:#1d1d1b; --mute:#6b6a66; --line:#e3e1dc; --acc:#2f6f4f; --warn:#b5651d; }}
 @media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ --bg:#161615; --card:#1f1f1d; --ink:#ecebe7; --mute:#9a9893; --line:#33322f; --acc:#6fbf94; --warn:#e0a060; }} }}
 * {{ box-sizing:border-box; }} body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.45 system-ui, sans-serif; }}
 main {{ max-width:560px; margin:auto; padding:20px 16px; }} h1 {{ font-size:18px; margin:0 0 12px; }}
 label {{ display:block; font-size:13px; color:var(--mute); margin:10px 0 4px; }}
 input, select, textarea, button {{ width:100%; padding:8px 10px; border:1px solid var(--line); border-radius:8px; background:var(--card); color:var(--ink); font:inherit; }}
 button {{ background:var(--acc); border-color:var(--acc); color:var(--bg); font-weight:600; margin-top:14px; cursor:pointer; }}
 .warn {{ border-left:3px solid var(--warn); padding:6px 10px; background:color-mix(in srgb, var(--warn) 10%, transparent); border-radius:6px; }}
 .ok {{ color:var(--acc); font-weight:600; }} a {{ color:var(--acc); }}
 :root[data-theme="dark"] {{ --bg:#161615; --card:#1f1f1d; --ink:#ecebe7; --mute:#9a9893; --line:#33322f; --acc:#6fbf94; --warn:#e0a060; }}
 html, body {{ color-scheme: light dark; }}
 :root[data-theme="light"] {{ color-scheme: light; }}
 :root[data-theme="dark"] {{ color-scheme: dark; }}
</style></head><body>
<script>try {{ const t = localStorage.getItem("theme"); if (t) document.documentElement.dataset.theme = t; }} catch (e) {{}}</script>
<main>
<h1>Trimite în Job Radar</h1>{known}
<form id="f">
 <label>Titlul postului</label><input name="title" value="{f['title']}" required>
 <label>Firma</label><input name="company" value="{f['company']}">
 <label>Site</label><select name="site">{opts}</select>
 <label>Locație</label><input name="location" value="{f['location']}">
 <label>Telefon (pe OLX e cel mai rapid canal — sună, nu aplica)</label>
 <input name="phone" value="{f['phone']}" placeholder="07xx xxx xxx">
 <label>Descriere (se păstrează, ca s-o ai și după ce anunțul dispare)</label>
 <textarea name="description" rows="6">{f['description']}</textarea>
 <input type="hidden" name="url" value="{f['url']}">
 <button type="submit">Salvează în Job Radar</button>
</form>
<p id="res"></p>
<script>
document.getElementById("f").addEventListener("submit", async e => {{
  e.preventDefault();
  const body = Object.fromEntries(new FormData(e.target));
  const r = await fetch("/api/manual", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify(body) }});
  const out = document.getElementById("res");
  if (r.ok) {{
    e.target.remove();
    out.innerHTML = '<span class="ok">Salvat ✓</span> · <a href="/">Deschide Job Radar</a> · fereastra se închide în 3 secunde';
    setTimeout(() => window.close(), 3000);
  }} else out.textContent = "Eroare: " + ((await r.json()).error || r.status);
}});
</script></main></body></html>"""


def install_html():
    return json.dumps(BOOKMARKLET)
