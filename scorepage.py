"""Pagina /scor: cum se calculează scorul, cu cifrele reale din cod.

E generată din aceleași constante pe care le folosește punctarea, ca să nu se despartă
de realitate. Dacă schimbi o pondere în jobfinder.py, se schimbă și aici.
"""
import html

import config

MAX = [
    ("Rolul l-ai mai făcut", 40,
     "Titlul anunțului, comparat cu titlurile rolurilor din CV-ul tău. Se numără pe "
     "cuvinte, nu pe rol întreg: „Office Assistant” iese bine pentru că „office” vine "
     "din Office Manager, iar „assistant” din Executive Assistant — chiar dacă niciun "
     "rol al tău nu se numește exact așa.",
     ["Fiecare cuvânt cântărește cât e de specific. „manager” apare în mii de anunțuri, "
      "deci valorează puțin; „office”, „procurement”, „onboarding” valorează mult.",
      "Un rol făcut 4 ani cântărește mai mult decât unul de 3 luni, dar cu randament "
      "descrescător: 5 ani nu înseamnă de 20 de ori cât 3 luni.",
      "Un titlu format doar din cuvinte generice („MANAGER”) nu poate lua maximul, "
      "oricât s-ar „potrivi” — nu e o dovadă că ți se potrivește.",
      "Dacă titlul nu seamănă cu rolurile tale dar e din aceeași familie de muncă "
      "(achiziții, suport clienți, HR…), primește un minim, nu zero."]),
    ("Descrierea se potrivește cu CV-ul", 30,
     "Tot textul anunțului, comparat cu textul complet al CV-urilor tale (TF-IDF + "
     "similaritate cosinus). Se alege automat CV-ul care se potrivește mai bine.",
     ["Se compară cu amândouă CV-urile; câștigă cel cu potrivirea mai mare, iar "
      "aplicația îți propune apoi exact pe acela.",
      "Potrivirea e raportată la cele mai bune anunțuri din baza ta, nu la un ideal "
      "teoretic: 100% înseamnă „la fel de potrivit ca cele mai bune din listă”.",
      "Nu se poate măsura dacă anunțul n-are descrierea citită — vezi mai jos."]),
    ("Cerințe pe care le ai", 15,
     "Cuvinte-cheie din descriere pe care CV-ul tău le acoperă, de exemplu SQL, ERP, CRM, SLA, "
     "payroll, procurement, onboarding, Microsoft 365 și celelalte din "
     "<code>config.SKILL_KEYWORDS</code>.",
     ["3 puncte pentru fiecare, maximum 15.",
      "Nu se poate măsura fără descriere."]),
    ("Șanse de răspuns", 15,
     "Partea care încearcă să răspundă la întrebarea care contează: <b>ai șanse să fii "
     "chemat la interviu?</b> Nu „e un job bun”, ci „merită timpul tău acum”.",
     ["Publicat de cel mult 3 zile: +6. De cel mult 7 zile: +3. "
      "Un anunț vechi are deja sute de aplicanți înaintea ta.",
      "Sub 25 de aplicanți: +5. Peste 100: −3.",
      "Are mail sau telefon de contact în anunț: +4 — poți sări peste filtrul automat "
      "și scrie unui om."]),
]

MINUS = [
    ("Cere o limbă pe care n-o vorbești", -config.LANGUAGE_PENALTY,
     "Germană, franceză, italiană, spaniolă… Dacă anunțul o cere, nu contează cât de "
     "bine te potrivești în rest."),
    ("Alt domeniu", -35,
     "Programare, inginerie tehnică, medical, HoReCa, transport/construcții — domenii "
     "în care CV-ul tău nu are nimic."),
    ("Nivel de conducere prea înalt", -20,
     "Head of, Director, VP, Chief, Principal. Excepție: rolurile de asistent pentru ei."),
    ("Titlu nedorit", -25,
     "Ce ai trecut în <code>config.PENALTY_TITLE</code>: senior, principal, ture de "
     "noapte, 24/7."),
    ("Text nedorit", -15,
     "Ce ai trecut în <code>config.PENALTY_TEXT</code>: doar comision, cold calling, "
     "ture rotative, door-to-door."),
]


def page(port=8770, problems=()):
    e = html.escape
    plus_rows = "".join(
        f'<div class="comp"><div class="head"><b>{e(n)}</b><span class="max">până la {mx} p</span></div>'
        f'<p>{d}</p><ul>' + "".join(f"<li>{x}</li>" for x in bullets) + '</ul></div>'
        for n, mx, d, bullets in MAX)
    minus_rows = "".join(
        f'<tr><td><b>{e(n)}</b></td><td class="pts">{p}</td><td>{d}</td></tr>'
        for n, p, d in MINUS)
    warn = ""
    if problems:
        warn = ('<div class="warn"><b>Atenție: un CV nu poate fi citit.</b><ul>'
                + "".join(f"<li>{e(p)}</li>" for p in problems)
                + '</ul><p>Până îl repari, scorurile sunt calculate doar față de celălalt CV '
                  'și ies mai mici decât ar trebui.</p></div>')
    return f"""<!doctype html><html lang="ro"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cum se calculează scorul</title>
<style>
 :root {{ --bg:#fbfbf9; --card:#fff; --ink:#1a1a1a; --mute:#6b6b6b; --line:#e3e3df;
          --acc:#1f6b45; --bad:#a33; --warn:#fdf0d5; --warnline:#e8c37a; }}
 @media (prefers-color-scheme: dark) {{ :root {{ --bg:#16181a; --card:#1e2124; --ink:#e8e8e6;
   --mute:#9a9a97; --line:#30343a; --acc:#4ea87a; --bad:#e08585; --warn:#3a2f12; --warnline:#6b5520; }} }}
 body {{ background:var(--bg); color:var(--ink); font:16px/1.65 system-ui, sans-serif;
         margin:0; padding:34px 20px 70px; }}
 .wrap {{ max-width:860px; margin:auto; }}
 h1 {{ font-size:25px; margin:0 0 6px; }}
 h2 {{ font-size:18px; margin:34px 0 10px; }}
 .lead {{ color:var(--mute); margin:0 0 6px; }}
 .card {{ background:var(--card); border:1px solid var(--line); border-radius:12px;
          padding:20px 24px; margin:16px 0; }}
 .comp {{ border-bottom:1px solid var(--line); padding:14px 0; }}
 .comp:last-child {{ border-bottom:0; }}
 .head {{ display:flex; justify-content:space-between; align-items:baseline; gap:12px; }}
 .max {{ color:var(--acc); font-size:14px; white-space:nowrap; }}
 .comp p {{ margin:6px 0; }}
 .comp ul {{ margin:6px 0 0; padding-left:20px; color:var(--mute); font-size:14.5px; }}
 .comp li {{ margin:4px 0; }}
 table {{ width:100%; border-collapse:collapse; }}
 td {{ padding:9px 10px; border-bottom:1px solid var(--line); vertical-align:top; font-size:14.5px; }}
 tr:last-child td {{ border-bottom:0; }}
 .pts {{ color:var(--bad); font-weight:600; white-space:nowrap; text-align:right; }}
 code {{ background:var(--bg); border:1px solid var(--line); border-radius:5px;
         padding:1px 5px; font-size:13.5px; }}
 .warn {{ background:var(--warn); border:1px solid var(--warnline); border-radius:10px;
          padding:14px 18px; margin:16px 0; }}
 .warn ul {{ margin:8px 0; }}
 a {{ color:var(--acc); }}
 .note {{ color:var(--mute); font-size:14.5px; }}
 .formula {{ background:var(--bg); border:1px solid var(--line); border-radius:8px;
             padding:12px 16px; font-family:ui-monospace,monospace; font-size:13.5px;
             white-space:pre-wrap; margin:10px 0; }}
</style></head><body><div class="wrap">

<h1>Cum se calculează scorul</h1>
<p class="lead">Scorul răspunde la o singură întrebare: <b>dacă aplic aici, am șanse
  să fiu chemat la interviu?</b> Nu „e un job bun”, nu „e un job pentru cineva”.
  Rostul lui e să-ți economisească timpul, nu să-ți ascundă anunțuri.</p>
{warn}

<h2>Ce adună puncte</h2>
<div class="card">{plus_rows}</div>

<h2>Ce scade</h2>
<div class="card"><table>{minus_rows}</table></div>

<h2>Cum se adună</h2>
<div class="card">
  <div class="formula">scor = puncte măsurate + puncte estimate − penalizări</div>
  <p>Trei din patru anunțuri ajung în bază fără descriere (LinkedIn n-o dă în lista de
    rezultate, trebuie deschisă pagina fiecăruia). Pentru ele, două componente din patru
    nu se pot calcula. Dacă le-am socoti zero, orice anunț necitit ar părea slab și l-ai
    rata exact pe cel bun.</p>
  <p>Așa că fiecare componentă lipsă primește <b>media ei</b>, măsurată pe anunțurile
    cărora chiar le-am citit descrierea. Nu nota componentelor care s-au putut măsura:
    pe datele din această bază, cât de bine se potrivește <i>titlul</i> corelează 0,09 cu
    restul componentelor — adică aproape deloc. Din titlu nu poți ghici descrierea.</p>
  <p class="note">Anunțurile pentru care încă n-am citit descrierea sunt marcate
    <b>scor provizoriu</b>, iar componentele estimate au bara hașurată. Un anunț necitit
    nu poate trece de ~64 de puncte oricât de potrivit i-ar fi titlul — restul trebuie
    citit ca să fie câștigat. După o căutare nouă, descrierile se completează și scorul
    devine definitiv.</p>
</div>

<h2>Ce NU intră în scor, deliberat</h2>
<div class="card">
  <p><b>Locația.</b> De ea se ocupă <i>nivelul de apropiere</i> (1 = {e(config.HOME_CITY)},
    2 = județul, 3 = remote din țară, 4 = EMEA remote, 5 = global remote, 9 = on-site în
    alt oraș), care are filtrul lui în listă.</p>
  <p class="note">A fost odată în scor și a produs exact problema pe care o eviți acum:
    un Executive Assistant cu 77% potrivire la CV, în București, ieșea cu 46 — sub prag —
    și dispărea din listă chiar și atunci când ceruseai explicit să vezi alte orașe.
    Geografia se număra de două ori. Scorul spune <b>cât de potrivit</b>, nivelul spune
    <b>cât de aproape</b>. Sunt întrebări diferite.</p>
</div>

<h2>Scorul nu ascunde nimic când cauți</h2>
<div class="card">
  <p>Când scrii ceva în căsuța de căutare din <b>Anunțuri</b>, filtrele de scor, zonă și
    risc se dezactivează automat. Atunci cauți un anume anunț, nu mai triezi — iar un
    prag n-are ce să-ți ascundă exact ce ai cerut.</p>
  <p class="note">Pragul din listă e doar un ajutor de triere. Îl pui pe „Orice scor”
    oricând vrei să vezi tot.</p>
</div>

<h2>Unde se schimbă</h2>
<div class="card">
  <p class="note">Ponderile sunt în <code>jobfinder.py</code>, funcția
    <code>score_parts</code>. Ce consideri „alt domeniu”, ce titluri și ce texte nu vrei,
    și cât scade o limbă străină — în <code>config.py</code>.
    Rolurile tale, din care se calculează prima componentă, în
    <code>profile_data.py</code> (<code>EXPERIENCE</code>).</p>
</div>

<p><a href="http://127.0.0.1:{port}/">Înapoi în Job Radar</a></p>
</div></body></html>"""
