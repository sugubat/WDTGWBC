"""Import în bloc din pagina „Job tracker” de pe LinkedIn.

De ce: LinkedIn știe la ce ai aplicat (poate sute de poziții), Job Radar nu. Căutarea una
câte una ar însemna sute de căutări. Butonul de aici citește lista deschisă în fața ta
și o trimite în aplicație dintr-un click.

Cum, fără să deschidem o portiță: bookmarklet-ul NU face fetch către 127.0.0.1 (ar
cere CORS, adică o adresă locală pe care ar putea-o apela orice site). Construiește un
formular normal și îl trimite într-un tab nou — exact ca un „Submit” de pe o pagină.
Ajungi pe o pagină de confirmare, unde vezi ce urmează să intre și abia apoi apeși.

Nu aplică nicăieri și nu atinge LinkedIn-ul: doar citește ce e pe ecranul tău.
"""
import html
import json
import re
from datetime import datetime, timedelta

import config

PORT = 8770

# Bookmarklet. Citește fiecare rând din listă, apoi trimite totul prin formular.
# Rândurile se recunosc după linkul către /jobs/view/<id>; restul câmpurilor le luăm
# din textul rândului, pentru că numele claselor LinkedIn se schimbă des.
SCRIPT = r"""
(() => {
  const host = location.host;
  // Fiecare site are alt tipar de link catre un anunt.
  const SITES = [
    { m: /linkedin\./,  re: /\/jobs\/view\/(?:[^\/?]*-)?(\d{6,})/,      site: "linkedin" },
    { m: /ejobs\./,     re: /\/(?:user\/)?locuri-de-munca\/[^\/]+\/(\d{4,})/, site: "ejobs" },
    { m: /bestjobs\./,  re: /\/(?:ro\/)?locuri-de-munca\/[^\/?#]+\/(\d{4,})/, site: "bestjobs" },
    // OLX: și anunțul deschis, și conversațiile din /myaccount/answers/
    // OLX: identificatorul e codul ID din numele fișierului (…-IDl7Q4k.html), nu
    // primul segment din cale — acela e mereu "loc-de-munca" și ar face toate
    // anunțurile să pară unul singur.
    { m: /olx\./,       re: /-ID([A-Za-z0-9]{4,})\.html/,                site: "olx" },
  ];
  const cfg = SITES.find(s => s.m.test(host));
  if (!cfg) {
    alert("Butonul merge pe paginile cu aplicarile tale de pe:\n\n" +
          "• LinkedIn  (Applied sau Archived)\n• eJobs  (Aplicarile mele)\n" +
          "• BestJobs  (Aplicarile mele)\n• OLX\n\nAcum esti pe: " + host);
    return;
  }
  const lines0 = el => (el.innerText || "").split("\n").map(s => s.trim()).filter(Boolean);
  const rows = [], seen = new Set();
  for (const a of document.querySelectorAll("a[href]")) {
    const m = a.href.match(cfg.re);
    if (!m || seen.has(m[1])) continue;
    let box = a;
    for (let i = 0; i < 8 && box.parentElement; i++) {
      box = box.parentElement;
      if (box.innerText && box.innerText.length > 40) break;
    }
    const lines = box.innerText.split("\n").map(s => s.trim()).filter(Boolean);
    // LinkedIn pune titlul, firma si locatia intr-un singur bloc, fara rupturi de linie
    // (layout flex), deci innerText vine lipit: "Account ManagerWIN SOURCE · Romania".
    // Daca exista un element doar cu titlul, il folosim; altfel trimitem randul intreg
    // si il desparte serverul dupa structura.
    const tEl = a.querySelector("strong, .sr-only, .visually-hidden");
    let title = ((tEl && tEl.innerText) || a.innerText || "").trim().split("\n")[0];
    // Pe pagina de conversații linkul e adesea doar imaginea anunțului; atunci titlul
    // e prima linie mai lungă din rând.
    if ((!title || title.length < 3) && lines0(box).length)
      title = lines0(box).find(l => l.length > 6) || "";
    if (!title || title.length < 3) continue;
    seen.add(m[1]);
    const meta = lines.find(l => (l.includes("·") || l.includes("•")) && l !== title) || lines[1] || "";
    const parts = meta.split(/[·•]/).map(s => s.trim());
    const applied = lines.find(l => /^Applied|^Aplicat|acum |ago\b/i.test(l)) || "";
    rows.push({
      url: a.href.split("?")[0],
      title: title,
      company: parts[0] || "",
      location: parts.slice(1).join(" · "),
      applied: applied,
      site: cfg.site,
      closed: /No longer accepting|nu mai (accepta|primeste)/i.test(box.innerText),
      viewed: /Application viewed|vizualizat/i.test(box.innerText),
    });
  }
  if (!rows.length) {
    const aici = /127\.0\.0\.1|localhost/.test(host);
    alert(aici
      ? "Butonul asta nu se apasa aici.\n\n1. Trage-l cu mouse-ul in bara de marcaje.\n" +
        "2. Deschide lista ta de aplicari (LinkedIn / eJobs / BestJobs).\n3. Abia acolo il apesi."
      : "Nu am gasit niciun anunt pe pagina asta.\n\nDeschide lista cu aplicarile tale " +
        "si deruleaza pana jos, ca sa se incarce randurile.");
    return;
  }
  // Nu trimitem formular si nu facem fetch: politica de securitate a LinkedIn
  // (default-src 'none') le blocheaza pe amandoua. Deschidem pagina noastra si ii
  // trimitem datele prin postMessage - singurul canal pe care CSP nu-l controleaza.
  const payload = { tip: "job-radar-import", site: cfg.site, rows: rows,
    tab: (document.querySelector('[aria-pressed="true"], .artdeco-pill--selected') || {}).innerText || "" };
  const w = window.open("http://127.0.0.1:__PORT__/import#primeste", "_blank");
  if (!w) { alert("Browserul a blocat fereastra noua. Permite ferestrele pop-up pentru pagina asta si incearca din nou."); return; }
  let n = 0;
  const t = setInterval(() => {
    n++;
    try { w.postMessage(payload, "http://127.0.0.1:__PORT__"); } catch (e) {}
    if (n > 40) { clearInterval(t); }      // ~8 secunde, apoi ne oprim
  }, 200);
  // Pagina noastra confirma primirea; atunci ne oprim din trimis.
  window.addEventListener("message", e => {
    if (e.data === "job-radar-ok") clearInterval(t);
  });
})()
"""


def bookmarklet():
    from urllib.parse import quote
    body = "\n".join(l.strip() for l in SCRIPT.replace("__PORT__", str(PORT)).splitlines() if l.strip())
    return "javascript:" + quote(body, safe="")


# Atenție la ordine: alternativele se încearcă de la stânga, deci „mo” (luni) trebuie
# să vină înaintea lui „m” (minute), altfel „2mo ago” se citește ca 2 minute.
# Atenție la ordine: alternativele se încearcă de la stânga, deci „mo” (luni) trebuie să
# vină înaintea lui „m” (minute), altfel „2mo ago” s-ar citi ca 2 minute.
_AGO = re.compile(r"(\d+)\s*(mo|min|zile|zi|ore|m|h|d|w)\b", re.I)


def applied_date(text):
    """„Applied 2d ago” / „Applied just now” -> data reală, ca vechimea să fie corectă."""
    t = (text or "").lower()
    if "just now" in t or "acum" in t and not _AGO.search(t):
        return datetime.now()
    m = _AGO.search(t)
    if not m:
        return datetime.now()
    n, unit = int(m.group(1)), m.group(2)
    days = {"m": 0, "min": 0, "h": 0, "ore": 0, "d": 1, "zi": 1, "zile": 1, "w": 7, "mo": 30}.get(unit, 0)
    return datetime.now() - timedelta(days=n * days)



# „Account ManagerWIN SOURCE · Romania (Remote)Applied 1w ago(Posted 3w ago)”
# LinkedIn randeaza randul fara rupturi de linie, deci innerText vine lipit. Structura
# e insa constanta, asa ca se poate desface.
_APLICAT = re.compile(r"(Applied|Aplicat)\s+.+$")
_GRANITA = re.compile(r"(?<=[a-zăâîșț0-9)\]])(?=[A-ZĂÂÎȘȚ])")


def desparte_rand(brut):
    """(titlu, firma, locatie) dintr-un rând lipit; None dacă nu are forma așteptată."""
    s = (brut or "").strip()
    m = _APLICAT.search(s)
    if m:
        s = s[:m.start()].strip()
    if " · " not in s:
        return None
    stanga, locatie = s.split(" · ", 1)
    # Firma începe la ULTIMA trecere minusculă→majusculă: titlurile au adesea majuscule
    # în interior, firma vine la final.
    taieri = [mm.start() for mm in _GRANITA.finditer(stanga)]
    if not taieri:
        return None
    i = taieri[-1]
    titlu, firma = stanga[:i].strip(), stanga[i:].strip()
    if len(titlu) < 3 or len(firma) < 2:
        return None
    return titlu, firma, locatie.strip()

def prepare(rows, tab=""):
    """Curăță rândurile venite din pagină și decide statusul."""
    # Fila „Interview” înseamnă că ai primit răspuns: nu e doar „aplicat”.
    interview = "interview" in (tab or "").lower()
    out = []
    for r in rows[:500]:
        title = (r.get("title") or "").strip()
        if not title:
            continue
        d = applied_date(r.get("applied"))
        comp = (r.get("company") or "").strip()
        loc = (r.get("location") or "").strip()
        # Rând lipit: titlul le conține pe toate trei.
        if not comp and " · " in title:
            part = desparte_rand(title)      # „d” e deja data aplicării, mai jos
            if part:
                title, comp, loc = part[0], part[1], part[2] or loc
        # Pe OLX, a doua linie din rând e când firma, când localitatea. O recunoaștem
        # pe cea care arată a firmă: formă juridică sau scrisă cu majuscule.
        if r.get("site") == "olx" and comp and not loc:
            pare_firma = bool(re.search(r"\b(s\.?r\.?l\.?|s\.?a\.?|srl-d|pfa|ltd|gmbh)\b", comp, re.I)) \
                or (comp.isupper() and len(comp) > 4)
            if not pare_firma:
                comp, loc = "", comp
        out.append({
            "url": r.get("url", ""),
            "title": title[:200],
            "company": comp[:120],
            "location": loc[:160],
            "applied_at": d.strftime("%Y-%m-%d %H:%M"),
            "applied_text": (r.get("applied") or "").strip()[:80],
            "closed": bool(r.get("closed")),
            "viewed": bool(r.get("viewed")),
            "site": r.get("site") or "linkedin",
            "status": "interviu" if interview else "aplicat",
        })
    return out


def page(rows, known, port=PORT):
    """Pagina de confirmare: vezi exact ce intră, apoi apeși."""
    e = html.escape
    nou = [r for r in rows if r["url"] not in known]
    deja = len(rows) - len(nou)
    body = "".join(
        f'<tr class="{"known" if r["url"] in known else ""}">'
        f'<td><a href="{e(r["url"])}" target="_blank">{e(r["title"])}</a></td>'
        f'<td>{e(r["company"])}</td><td>{e(r["location"])}</td>'
        f'<td>{e(r["applied_text"])}</td>'
        f'<td>{"deja în evidență" if r["url"] in known else ""}'
        f'{" · închis" if r["closed"] else ""}{" · văzut de ei" if r["viewed"] else ""}</td></tr>'
        for r in rows)
    st = rows[0]["status"] if rows else "aplicat"
    return f"""<!doctype html><html lang="ro"><head><meta charset="utf-8">
<title>Import aplicări LinkedIn</title>
<style>
 :root {{ --bg:#fbfbf9; --card:#fff; --ink:#1a1a1a; --mute:#6b6b6b; --line:#e3e3df; --acc:#1f6b45; }}
 @media (prefers-color-scheme: dark) {{ :root {{ --bg:#16181a; --card:#1e2124; --ink:#e8e8e6;
   --mute:#9a9a97; --line:#30343a; --acc:#4ea87a; }} }}
 body {{ background:var(--bg); color:var(--ink); font:15px/1.6 system-ui, sans-serif; margin:0; padding:28px 20px; }}
 .wrap {{ max-width:1100px; margin:auto; }}
 h1 {{ font-size:22px; margin:0 0 6px; }}
 p.meta {{ color:var(--mute); margin:0 0 18px; }}
 table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--line);
          border-radius:10px; overflow:hidden; }}
 th, td {{ text-align:left; padding:9px 12px; border-bottom:1px solid var(--line); font-size:14px; }}
 th {{ color:var(--mute); font-weight:600; font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
 tr.known td {{ opacity:.5; }}
 a {{ color:var(--acc); }}
 button {{ background:var(--acc); color:#fff; border:0; border-radius:8px; padding:11px 20px;
           font-size:15px; cursor:pointer; }}
 .bar {{ display:flex; gap:14px; align-items:center; margin:18px 0; flex-wrap:wrap; }}
 label {{ color:var(--mute); font-size:14px; }}
 select {{ padding:7px 10px; border-radius:7px; border:1px solid var(--line);
           background:var(--card); color:var(--ink); }}
</style></head><body><div class="wrap">
<h1>{len(rows)} aplicări găsite pe pagina LinkedIn</h1>
<p class="meta">{len(nou)} intră ca anunțuri noi · {deja} sunt deja în Job Radar (li se marchează doar aplicarea).
  Nimic nu se scrie până nu apeși butonul.</p>
<form method="POST" action="http://127.0.0.1:{port}/import/confirm">
  <input type="hidden" name="payload" value="{e(json.dumps(rows, ensure_ascii=False))}">
  <div class="bar">
    <label>Status: <select name="status">
      <option value="aplicat"{" selected" if st == "aplicat" else ""}>aplicat</option>
      <option value="interviu"{" selected" if st == "interviu" else ""}>interviu</option>
      <option value="răspuns">răspuns primit, fără verdict</option>
    </select></label>
    <label>CV trimis: <select name="cv">{"".join(f'<option value="{e(k)}">{e(c["name"])}</option>' for k, c in config.CVS.items())}</select></label>
    <button type="submit">Importă în Job Radar</button>
  </div>
</form>
<table><tr><th>Poziție</th><th>Firmă</th><th>Locație</th><th>Aplicat</th><th></th></tr>{body}</table>
</div></body></html>"""


def done_page(res, port=PORT):
    return f"""<!doctype html><html lang="ro"><head><meta charset="utf-8"><title>Gata</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;margin:0;padding:60px 20px;text-align:center;
 background:#fbfbf9;color:#1a1a1a}}
 @media (prefers-color-scheme: dark){{body{{background:#16181a;color:#e8e8e6}}}}
 a{{color:#1f6b45}}</style></head><body>
<h1>Gata</h1>
<p>{res['added']} anunțuri noi · {res['marked']} aplicări marcate · {res['skipped']} sărite (erau deja marcate).</p>
<p><a href="http://127.0.0.1:{port}/">Înapoi în Job Radar</a></p>
</body></html>"""


RECEIVER_JS = """<script>
// Pagina de pe LinkedIn nu poate trimite direct spre noi: politica lor de securitate
// (default-src 'none') blochează și formularele, și fetch. Dar poate deschide fereastra
// asta și ne poate trimite datele prin postMessage, canal pe care CSP nu-l controlează.
if (location.hash === "#primeste") document.getElementById("asteptare").style.display = "";

function trimite(rows, site, tab) {
  const f = document.createElement("form");
  f.method = "POST"; f.action = "/import";
  const add = (n, v) => { const i = document.createElement("input");
    i.type = "hidden"; i.name = n; i.value = v; f.appendChild(i); };
  add("payload", JSON.stringify(rows)); add("site", site || ""); add("tab", tab || "");
  document.body.appendChild(f); f.submit();
}

window.addEventListener("message", e => {
  const d = e.data;
  if (!d || d.tip !== "job-radar-import" || !Array.isArray(d.rows)) return;
  // Confirmăm, ca fila cealaltă să nu mai retrimită.
  try { e.source.postMessage("job-radar-ok", "*"); } catch (err) {}
  document.getElementById("astText").textContent =
    d.rows.length + " anunțuri primite, le pregătesc…";
  trimite(d.rows, d.site, d.tab);
});

function trimiteManual() {
  const t = document.getElementById("manual").value.trim();
  if (!t) return;
  try {
    const d = JSON.parse(t);
    trimite(Array.isArray(d) ? d : d.rows, d.site || "", d.tab || "");
  } catch (err) { alert("Nu pare JSON valid: " + err.message); }
}
</script>"""


def bookmarklet_page(port=PORT):
    """Pagina de unde tragi butonul în bara de marcaje."""
    return f"""<!doctype html><html lang="ro"><head><meta charset="utf-8">
<title>Importă aplicările din LinkedIn</title>
<style>
 :root {{ --bg:#fbfbf9; --card:#fff; --ink:#1a1a1a; --mute:#6b6b6b; --line:#e3e3df; --acc:#1f6b45; }}
 @media (prefers-color-scheme: dark) {{ :root {{ --bg:#16181a; --card:#1e2124; --ink:#e8e8e6;
   --mute:#9a9a97; --line:#30343a; --acc:#4ea87a; }} }}
 body {{ background:var(--bg); color:var(--ink); font:16px/1.65 system-ui, sans-serif;
         margin:0; padding:36px 20px; }}
 .wrap {{ max-width:760px; margin:auto; }}
 h1 {{ font-size:23px; margin:0 0 4px; }}
 .drag {{ display:inline-block; background:var(--acc); color:#fff; text-decoration:none;
          padding:13px 26px; border-radius:10px; font-weight:600; font-size:16px; cursor:grab; }}
 .card {{ background:var(--card); border:1px solid var(--line); border-radius:12px;
          padding:22px 26px; margin:22px 0; }}
 ol {{ padding-left:22px; }} li {{ margin:9px 0; }}
 code {{ background:var(--bg); border:1px solid var(--line); border-radius:5px; padding:1px 6px;
         font-size:14px; }}
 .mute {{ color:var(--mute); font-size:14.5px; }}
 a {{ color:var(--acc); }}
</style></head><body><div class="wrap">
<h1>Importă aplicările din LinkedIn</h1>
<p class="mute">LinkedIn ține evidența la ce ai aplicat. Butonul de mai jos citește lista
de pe ecranul tău și o aduce aici, în loc să cauți fiecare poziție pe rând.</p>

<div class="card">
  <p><b>Pasul 1 — pune butonul în bara de marcaje</b></p>
  <p class="mute">Nu apăsa pe el aici. <b>Trage-l cu mouse-ul</b> în bara cu dosarele de sub
    adresă (Torrent, Arta, shopping…). Acolo rămâne, ca un marcaj obișnuit.</p>
  <p><a class="drag" href="{bookmarklet()}">📥 Importă în Job Radar</a>
     <span class="mute" style="margin-left:12px">← trage de aici ⤴</span></p>
  <p class="mute">Bara nu e vizibilă? <code>Ctrl+Shift+B</code>.</p>
  <details style="margin-top:14px">
    <summary class="mute" style="cursor:pointer">Nu merge trasul cu mouse-ul? Fă marcajul manual</summary>
    <ol class="mute">
      <li>Click dreapta pe bara de marcaje → <b>Adaugă marcaj / Add bookmark</b>.</li>
      <li>Nume: <code>Importă în Job Radar</code></li>
      <li>La adresă (URL), lipește tot textul de mai jos:</li>
    </ol>
    <textarea readonly onclick="this.select()" style="width:100%; height:90px; font-size:11px;
      font-family:ui-monospace,monospace; border:1px solid var(--line); border-radius:8px;
      background:var(--bg); color:var(--ink); padding:8px">{html.escape(bookmarklet())}</textarea>
    <p class="mute">Click în casetă selectează tot, apoi <code>Ctrl+C</code>.</p>
  </details>
</div>

<div class="card">
  <p><b>Pasul 2 — de unde imporți</b></p>
  <p class="mute">Deschide lista cu aplicările tale, <b>derulează până jos</b> ca să se încarce
    toate rândurile, apoi apasă marcajul. Se deschide o pagină de confirmare: vezi ce intră,
    apoi apeși <b>Importă</b>. Repetă pe fiecare pagină a listei.</p>
  <table style="width:100%; border-collapse:collapse; margin-top:10px">
    <tr><td style="padding:7px 0; border-bottom:1px solid var(--line)"><b>LinkedIn</b><br>
      <span class="mute">fila <b>Applied</b> și fila <b>Archived</b> — arhiva are aplicările
      mai vechi, pe care lista curentă nu le mai arată</span></td>
      <td style="padding:7px 0; border-bottom:1px solid var(--line)">
      <a href="https://www.linkedin.com/my-items/saved-jobs/?cardType=APPLIED" target="_blank">Applied</a> ·
      <a href="https://www.linkedin.com/my-items/saved-jobs/?cardType=ARCHIVED" target="_blank">Archived</a></td></tr>
    <tr><td style="padding:7px 0; border-bottom:1px solid var(--line)"><b>eJobs</b><br>
      <span class="mute">Contul meu → Aplicările mele</span></td>
      <td style="padding:7px 0; border-bottom:1px solid var(--line)">
      <a href="https://www.ejobs.ro/user/aplicari" target="_blank">ejobs.ro/user/aplicari</a></td></tr>
    <tr><td style="padding:7px 0; border-bottom:1px solid var(--line)"><b>BestJobs</b><br>
      <span class="mute">Contul meu → Aplicările mele</span></td>
      <td style="padding:7px 0; border-bottom:1px solid var(--line)">
      <a href="https://www.bestjobs.eu/ro/my/applications" target="_blank">bestjobs.eu/ro/my/applications</a></td></tr>
    <tr><td style="padding:7px 0"><b>OLX</b><br>
      <span class="mute">OLX nu ține o listă de candidaturi — aplicarea trece prin mesaje,
      deci istoricul tău sunt conversațiile. Funcționează și pe un anunț deschis,
      de unde ia firma și telefonul.</span></td>
      <td style="padding:7px 0">
      <a href="https://www.olx.ro/myaccount/answers/" target="_blank">Mesajele mele</a><br>
      <span class="mute">sau orice pagină de anunț</span></td></tr>
  </table>
  <p class="mute" style="margin-top:12px">Aplicările pe care le-ai marcat deja nu sunt atinse,
    deci poți repeta importul oricând fără să pierzi notele sau CV-ul ales.</p>
</div>

<div class="card" id="asteptare" style="display:none">
  <p><b id="astText">Aștept datele din fila cealaltă…</b></p>
  <p class="mute">Dacă nu se întâmplă nimic în câteva secunde, lipește aici ce ți-a dat butonul:</p>
  <textarea id="manual" rows="4" style="width:100%; font-size:11px; font-family:ui-monospace,monospace;
    border:1px solid var(--line); border-radius:8px; background:var(--bg); color:var(--ink); padding:8px"></textarea>
  <p><button onclick="trimiteManual()" style="background:var(--acc); color:#fff; border:0;
     border-radius:8px; padding:9px 18px; cursor:pointer">Trimite</button></p>
</div>

{RECEIVER_JS}

<p class="mute">Butonul doar citește ce e pe ecranul tău. Nu aplică nicăieri, nu trimite nimic
  către LinkedIn și nu folosește contul tău pentru altceva.</p>
<p><a href="http://127.0.0.1:{port}/">Înapoi în Job Radar</a></p>
</div></body></html>"""
