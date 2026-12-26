"""Autofill pentru formulare de aplicare (Workday, SmartRecruiters, Workable, Oracle, Greenhouse...).

Cum funcționează: un buton în bara de favorite ("✍ Completează") care conține TOT codul și datele.
Nu cere internet și nu e blocat de regulile de securitate ale site-urilor, pentru că nu încarcă
nimic din afară. Pe pagina formularului:
  - caută fiecare câmp după eticheta lui (label, aria-label, placeholder, name)
  - completează doar câmpurile goale, declanșând evenimentele pe care le așteaptă React/Angular
  - colorează verde ce a completat și arată un rezumat
Nu atinge parole, nu bifează "sunt de acord" și NU trimite formularul.
"""
import json

import profile_data as P


def fields():
    """Regulile: fiecare câmp are tipare de căutat în etichetă și valoarea de pus."""
    p, a = P.PERSON, P.ANSWERS
    exp = P.EXPERIENCE[0] if P.EXPERIENCE else {}
    edu = P.EDUCATION[0] if P.EDUCATION else {}
    # (chei de căutat în etichetă, valoare, [chei care exclud potrivirea])
    rules = [
        (["first name", "given name", "prenume", "forename"], p["first_name"], []),
        (["last name", "surname", "family name", "nume de familie"], p["last_name"], []),
        (["middle name"], p["middle_name"], []),
        (["full name", "your name", "nume complet", "name"], p["full_name"], ["first", "last", "middle", "user", "file", "company", "school", "manager", "referrer"]),
        (["e-mail", "email"], p["email"], ["confirm", "verify"]),
        (["confirm email", "verify email", "repeat email"], p["email"], []),
        (["phone number", "telephone", "mobile", "telefon", "phone"], p["phone_full"], ["country", "type", "extension", "device"]),
        (["phone device type", "phone type"], p["phone_type"], []),
        (["country phone code", "phone country", "dial code"], p["phone_country"], []),
        (["address line 1", "street address", "address", "adresa", "adresă"], p["address"], ["line 2", "email", "e-mail", "ip"]),
        (["postal code", "zip", "cod poștal", "cod postal"], p["postal_code"], []),
        (["city", "town", "oraș", "oras", "localitate"], p["city"], ["birth"]),
        (["state", "province", "region", "county", "județ", "judet"], p["state"], []),
        (["country", "țara", "tara"], p["country"], ["phone", "code", "birth", "citizen"]),
        (["linkedin"], p["linkedin"], []),
        (["github"], p["github"], []),
        (["website", "portfolio", "personal site"], p["website"], []),
        # întrebări frecvente
        (["how did you hear", "source", "referral source", "de unde ai aflat"], a["source"], ["candidate", "name"]),
        (["legally authorized", "authorized to work", "work authorization", "right to work"], a["work_authorization"], []),
        (["sponsorship", "visa support", "require sponsorship"], a["visa_sponsorship"], []),
        (["previously worked", "former employee", "worked for", "ai mai lucrat"], a["previously_employed"], []),
        (["willing to relocate", "relocation", "relocare"], a["relocate"], []),
        (["notice period", "preaviz"], a["notice_period"], []),
        (["salary expectation", "expected salary", "desired salary", "compensation expectation", "salariu"], a["salary_ron"], []),
        (["start date", "available to start", "earliest", "disponibilitate"], a["start_date"], []),
        (["driving licence", "driver's license", "permis"], a["driving_licence"], []),
        (["gender"], a["gender"], []),
        (["ethnicity", "race"], a["ethnicity"], []),
        (["disability"], a["disability"], []),
        (["veteran"], a["veteran"], []),
        (["why do you want", "why are you interested", "motivation", "why this role"], P.TEXTS["why_role"], []),
        (["why are you leaving", "reason for leaving"], P.TEXTS["why_leaving"], []),
        (["cover letter", "scrisoare"], P.TEXTS["cover_letter"], []),
        # primul job și prima școală (restul se copiază din Workday Kit)
        (["job title", "position title", "most recent title", "current title"], exp.get("title", ""), ["desired", "applying"]),
        (["employer", "company name", "most recent employer", "current employer"], exp.get("company", ""), ["school", "previous"]),
        (["school", "university", "institution", "universitate"], edu.get("school", ""), []),
        (["degree", "diplomă", "diploma"], edu.get("degree", ""), []),
        (["field of study", "major", "specializare"], edu.get("field", ""), []),
    ]
    return [{"keys": k, "value": v, "not": n} for k, v, n in rules if v]


SCRIPT = r"""
(function () {
  var DATA = __DATA__;
  var SKIP = /password|parol|captcha|card|cvv|iban|cnp|ssn|social security|search|caut/i;

  // Eticheta vizibilă vine prima: e cea mai descriptivă și o arătăm în rezumat.
  function labelOf(el) {
    var visible = [];
    if (el.labels) for (var i = 0; i < el.labels.length; i++) visible.push(el.labels[i].innerText);
    if (el.getAttribute('aria-labelledby')) {
      el.getAttribute('aria-labelledby').split(/\s+/).forEach(function (id) {
        var n = document.getElementById(id); if (n) visible.push(n.innerText);
      });
    }
    if (!visible.length) {
      var box = el.closest('[data-automation-id], .field, .form-group, li, div');
      for (var k = 0; k < 3 && box; k++) {
        var lab = box.querySelector('label, legend, .label, [class*="label"]');
        if (lab && lab.innerText && lab.innerText.length < 120) { visible.push(lab.innerText); break; }
        box = box.parentElement;
      }
    }
    var bits = visible.concat([el.getAttribute('aria-label'), el.getAttribute('placeholder'),
                               el.name, el.id, el.getAttribute('data-automation-id')]);
    return bits.filter(Boolean).join(' | ').toLowerCase().replace(/\s+/g, ' ');
  }

  // React/Angular ascultă evenimentele native, nu simpla atribuire a valorii.
  function setValue(el, val) {
    var proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    var setter = Object.getOwnPropertyDescriptor(proto, 'value');
    if (setter && setter.set) setter.set.call(el, val); else el.value = val;
    ['input', 'change', 'blur'].forEach(function (t) { el.dispatchEvent(new Event(t, { bubbles: true })); });
  }

  function fillSelect(el, val) {
    var want = String(val).toLowerCase();
    var opts = Array.prototype.slice.call(el.options);
    var hit = opts.find(function (o) { return o.text.trim().toLowerCase() === want || o.value.toLowerCase() === want; })
           || opts.find(function (o) { return o.text.toLowerCase().indexOf(want) >= 0 && o.text.trim(); })
           || (want === 'yes' ? opts.find(function (o) { return /^(yes|da)\b/i.test(o.text.trim()); }) : null)
           || (want === 'no' ? opts.find(function (o) { return /^(no|nu)\b/i.test(o.text.trim()); }) : null);
    if (!hit) return false;
    el.value = hit.value;
    ['input', 'change'].forEach(function (t) { el.dispatchEvent(new Event(t, { bubbles: true })); });
    return true;
  }

  function matches(label, rule) {
    for (var i = 0; i < (rule['not'] || []).length; i++) if (label.indexOf(rule['not'][i]) >= 0) return false;
    for (var j = 0; j < rule.keys.length; j++) if (label.indexOf(rule.keys[j]) >= 0) return true;
    return false;
  }

  var done = [], skipped = [], manual = [];
  var els = document.querySelectorAll('input, textarea, select');
  for (var i = 0; i < els.length; i++) {
    var el = els[i];
    if (el.disabled || el.readOnly || el.offsetParent === null) continue;
    if (/password|hidden|file|checkbox|radio|submit|button/i.test(el.type || '')) continue;
    var label = labelOf(el);
    if (!label || SKIP.test(label)) continue;
    if (el.value && el.value.trim()) { skipped.push(label.split(' | ')[0]); continue; }
    var rule = DATA.fields.find(function (r) { return matches(label, r); });
    if (!rule) continue;
    var ok = el.tagName === 'SELECT' ? fillSelect(el, rule.value) : (setValue(el, rule.value), true);
    var short = label.split(' | ')[0].slice(0, 42);
    if (ok) {
      done.push(short + ' → ' + String(rule.value).slice(0, 40));
      el.style.outline = '2px solid #2f6f4f';
      el.style.background = 'color-mix(in srgb, #2f6f4f 8%, transparent)';
    } else { manual.push(short); el.style.outline = '2px dashed #b5651d'; }
  }

  var old = document.getElementById('jr-autofill-panel'); if (old) old.remove();
  var box = document.createElement('div');
  box.id = 'jr-autofill-panel';
  box.style.cssText = 'position:fixed;z-index:2147483647;right:16px;bottom:16px;max-width:380px;max-height:60vh;' +
    'overflow:auto;background:#fff;color:#1d1d1b;border:1px solid #e3e1dc;border-radius:12px;padding:14px 16px;' +
    'box-shadow:0 8px 28px rgba(0,0,0,.18);font:13px/1.5 system-ui,sans-serif';
  var esc = function (s) { return String(s).replace(/[&<>]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]; }); };
  box.innerHTML =
    '<div style="display:flex;align-items:center;gap:8px;margin-bottom:8px">' +
      '<b style="font-size:14px">Job Radar: ' + done.length + ' câmpuri completate</b>' +
      '<button id="jr-close" style="margin-left:auto;border:1px solid #e3e1dc;background:#fff;border-radius:6px;cursor:pointer;padding:2px 8px">✕</button></div>' +
    (done.length ? '<div style="color:#2f6f4f">' + done.map(function (d) { return '✓ ' + esc(d); }).join('<br>') + '</div>' : '') +
    (manual.length ? '<div style="margin-top:8px;color:#b5651d">⚠ De ales manual (listă specială): ' + manual.map(esc).join(', ') + '</div>' : '') +
    (skipped.length ? '<div style="margin-top:8px;color:#6b6a66">Erau deja completate: ' + skipped.slice(0, 6).map(esc).join(', ') + (skipped.length > 6 ? '…' : '') + '</div>' : '') +
    '<div style="margin-top:10px;color:#6b6a66">Verifică totul înainte de trimitere. Restul câmpurilor (experiență, educație) le copiezi din Workday Kit. Nu am apăsat niciun buton de trimitere.</div>';
  document.body.appendChild(box);
  document.getElementById('jr-close').onclick = function () { box.remove(); };
})();
"""


def build_script():
    data = {"fields": fields()}
    return SCRIPT.replace("__DATA__", json.dumps(data, ensure_ascii=False))


def bookmarklet():
    """Scriptul, împachetat ca adresă javascript: pentru bara de favorite."""
    from urllib.parse import quote
    # Rândurile noi rămân: altfel comentariile "//" ar anula restul codului.
    body = "\n".join(line.strip() for line in build_script().splitlines() if line.strip())
    return "javascript:" + quote(body, safe="")


def page(port):
    bm = bookmarklet()
    missing = P.summary()["missing"]
    warn = ("<p class='warn'>Nu ai completat încă: <b>" + ", ".join(missing) +
            "</b>. Le adaugi în <code>profile_data.py</code>, apoi repornești aplicația și reinstalezi butonul.</p>") if missing else ""
    count = len(fields())
    return f"""<!doctype html><html lang="ro"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Autofill</title>
<style>
 :root {{ --bg:#f6f5f2; --card:#fff; --ink:#1d1d1b; --mute:#6b6a66; --line:#e3e1dc; --acc:#2f6f4f; --warn:#b5651d; }}
 @media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ --bg:#161615; --card:#1f1f1d; --ink:#ecebe7; --mute:#9a9893; --line:#33322f; --acc:#6fbf94; --warn:#e0a060; }} }}
 :root[data-theme="dark"] {{ --bg:#161615; --card:#1f1f1d; --ink:#ecebe7; --mute:#9a9893; --line:#33322f; --acc:#6fbf94; --warn:#e0a060; }}
 html, body {{ color-scheme: light dark; }}
 :root[data-theme="light"] {{ color-scheme: light; }} :root[data-theme="dark"] {{ color-scheme: dark; }}
 * {{ box-sizing:border-box; }}
 body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 system-ui, sans-serif; }}
 main {{ max-width:720px; margin:auto; padding:24px 16px 60px; }}
 h1 {{ font-size:20px; margin:0 0 6px; }} h2 {{ font-size:16px; margin:24px 0 8px; }}
 .meta {{ color:var(--mute); font-size:13px; }}
 a.bm {{ display:inline-block; padding:8px 16px; border-radius:8px; background:var(--acc); color:var(--bg);
         text-decoration:none; font-weight:600; }}
 ol li {{ margin-bottom:8px; }}
 code {{ background:var(--card); padding:1px 5px; border-radius:4px; border:1px solid var(--line); }}
 .warn {{ border-left:3px solid var(--warn); padding:8px 12px; background:color-mix(in srgb, var(--warn) 10%, transparent); border-radius:6px; }}
 .card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; margin:14px 0; }}
</style></head><body>
<script>try {{ const t = localStorage.getItem("theme"); if (t) document.documentElement.dataset.theme = t; }} catch (e) {{}}</script>
<main>
<h1>✍ Autofill pentru formulare</h1>
<p class="meta">Completează automat formularele de aplicare (Workday, SmartRecruiters, Workable, Oracle, Greenhouse și altele) cu datele tale. Știe {count} tipuri de câmpuri.</p>
{warn}
<div class="card">
  <ol>
    <li>Afișează bara de favorite: <b>Ctrl+Shift+B</b>.</li>
    <li><b>Trage</b> butonul ăsta în bară: <a class="bm" href="{bm}">✍ Completează</a></li>
    <li>Pe pagina formularului, apasă <b>✍ Completează</b> din bară.</li>
    <li>Verifică ce a completat (câmpurile verzi), completează restul și abia apoi trimiți.</li>
  </ol>
</div>
<h2>Ce face și ce nu face</h2>
<ul>
  <li>Completează doar câmpurile <b>goale</b>; nu suprascrie ce ai scris deja.</li>
  <li><b>Nu atinge</b> parole, carduri, CNP, coduri de verificare sau casete de tip „sunt de acord”.</li>
  <li><b>Nu apasă</b> niciun buton de trimitere. Tu decizi când trimiți.</li>
  <li>Câmpurile cu listă specială (cele în care scrii și apar sugestii, tipice pentru Workday) le marchează cu portocaliu: pe acelea le alegi tu, din <a href="/workday_kit.html" target="_blank">Workday Kit</a>.</li>
  <li>Experiența și educația completă rămân în Workday Kit, cu copiere dintr-un click.</li>
</ul>
<h2>Dacă nu merge pe un site</h2>
<p class="meta">Unele site-uri blochează butoanele din bara de favorite. Atunci rămâne Workday Kit (copiere dintr-un click) sau extensia Simplify. Spune-mi pe ce site n-a mers și mă uit.</p>
<p class="meta">Datele vin din <code>profile_data.py</code>. După ce le schimbi, repornește aplicația și trage butonul din nou (îl poți înlocui peste cel vechi).</p>
</main></body></html>"""
