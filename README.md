# WDTGWBC

<details>
<summary>De ce WDTGWBC?</summary>

We Decide To Go With a Better Candidate

</details>

Te-ai săturat ca corporațiile și firmele să îți aleagă CV-ul cu AI? Acum e momentul tău să
aplici și tu cu AI.

Acest proiect nu prezintă niciun strop de ură față de corporații sau modul lor de a selecta
„pool-ul” de candidați. Doar să îți câștig măcar 2 ore în plus de viață, cu care să faci
absolut ce vrei, în loc să stai pe LinkedIn.

Hai spor și lasă un feedback, dacă mai ai chef. Succes pe bune și drumuri bune!

## Ce este

Caută joburi pe mai multe site-uri, le punctează față de CV-ul tău, și ține evidența
aplicărilor. Rulează local, pe calculatorul tău. Fără cont, fără cheie API, fără cloud.

Nu automatizează aplicarea și nu trimite nimic în numele tău. Tu apeși Submit.

## Ce face, pe scurt

- **Adună** anunțuri de pe LinkedIn, eJobs, peviitor.ro și Indeed. OLX și BestJobs
  blochează scripturile, deci apar ca linkuri + un buton de browser care trimite
  anunțul în aplicație cu un clic.
- **Măturare completă**, nu căutare pe cuvinte-cheie: pentru orașul tău cere *toate*
  anunțurile publicate, oricare ar fi titlul lor, și lasă potrivirea cu CV-ul să
  decidă ce e relevant. Așa nu ratezi un job bun doar pentru că are titlu ciudat.
- **Punctează** fiecare anunț comparând textul lui cu textul CV-ului tău (TF-IDF +
  similaritate cosinus, fără biblioteci externe), nu doar titlul.
- **Nivele de apropiere**: orașul tău → județ → remote din țară → remote EMEA →
  remote global. Un job bun lângă tine trece înaintea unuia excelent de pe alt
  continent.
- **Ghost jobs**: semnalează firmele cu zeci de anunțuri identice, anunțurile
  republicate la nesfârșit, companiile „confidențiale”, platformele de antrenat AI.
- **Mai e activ?** Verifică pe pagina anunțului dacă mai primește aplicări, și o face
  automat exact când apeși „Aplică”.
- **Review-uri de angajator** de pe undelucram.ro, cu nota și numărul de evaluări.
- **Aplici cu AI**: îți pregătește textul pe care îl lipești în Claude, cu anunțul și CV-ul tău,
  ca să primești un paragraf adaptat pentru CV și o scrisoare scurtă, doar cu fapte din CV.
- **Evidență**: ce ai trimis, când, cu ce CV, ce răspuns ai primit, ce pas urmează.
- **Autofill** pentru Workday și formulare similare: un buton de browser care
  completează câmpurile din datele tale. Nu apasă niciodată Submit.

## Instalare

Ai nevoie de Python 3.10 sau mai nou.

```bash
pip install -r requirements.txt
```

## Configurare — obligatorie înainte de prima rulare

**1. Datele tale** → `profile_data.py`

Copiază `profile_data.example.py` ca `profile_data.py` și completează copia (`joburi.bat` face copia singur la prima pornire). Copia nu urcă pe GitHub.

Nume, email, telefon, adresă, experiență, studii, răspunsurile standard la întrebările
din formulare (autorizație de muncă, preaviz, salariu, relocare). În `MESAJE` scrii fraza
despre tine care apare în mailuri și în mesajele către recrutori.

**2. CV-urile** → `config.py`

```python
CV_DIR = str(Path(__file__).parent / "cv")   # implicit: folderul cv/ din proiect
CVS = {
    "cv1": {"name": "CV principal", "file": "CV_1.pdf"},
    "cv2": {"name": "CV secundar", "file": "CV_2.pdf"},     # șterge-l dacă ai un singur CV
}
```

Pune-le în folderul `cv/` de lângă cod — e calea implicită. Dacă le ții altundeva,
schimbi `CV_DIR`. Trebuie să fie PDF-uri din care se poate extrage text (nu scanări). Punctarea le
citește ca să compare CV-ul cu anunțurile.

**3. Ce cauți** → tot `config.py`

- `TRACKS` — pistele de carieră, titlurile căutate și ce CV se trimite la fiecare. Vin goale:
  scrie titlurile tale, altfel eJobs și peviitor nu au ce căuta
- `ROLE_FAMILIES` — familiile de roluri care ți se potrivesc. Cele din fișier sunt de birou
  (operațiuni, suport, HR, achiziții); șterge ce nu e al tău și adaugă domeniul tău
- `OTHER_FIELDS` — domenii pe care le vrei trimise la coadă (gol la început)
- `HOME_CITY` și `HOME_REGION` — orașul și județul tău, cum apar pe LinkedIn
- `FALLBACK_CITY` — alt oraș în care ai lucra, dacă există
- `LOCATIONS` — unde cauți
- `EXCLUDE_TITLE` / `PENALTY_TITLE` / `PENALTY_TEXT` — ce nu vrei să vezi
- `DAILY_APPLY_GOAL` — câte aplicări pe zi îți propui

**4. Zona de măturare** → `sweep.py`

Zonele se fac singure din orașul și județul puse în `config.py`, deci scrie-le exact cum
apar pe LinkedIn. **Fiecare felie trebuie să rămână sub ~975
de anunțuri** — atât dă LinkedIn la o căutare, indiferent cât insiști. Dacă zona ta e
mai mare, micșorează `days`. Rulează `python sweep.py` ca să vezi câte sunt și dacă
felia iese „complet”.

**5. Salariul** → `profile_data.py`

Schimbi o singură cifră (`SALARIU_NET_RON`) și se calculează toate variantele pe care
le cer formularele: brut/net × lunar/anual × RON/EUR/USD. Cursul vine de la BCE.

> Cotele din `salary.py` sunt cele din România (CAS 25% + CASS 10% + impozit 10%).
> Pentru altă țară, schimbă `NET_FACTOR`.

## Pornire

```bash
python joburi.py
```

Se deschide pe `http://127.0.0.1:8770`. Tab-ul **Caută** pornește colectarea; te
întreabă de fiecare dată pe ce site-uri. Prima rulare completă durează 20-30 de minute
și e normal — măturarea aduce sute de anunțuri și citește descrierile celor promițătoare.

Apoi lucrezi din tab-ul **Azi**: îți arată câte aplicări ai de trimis, ce follow-up-uri
sunt scadente și primele 10 anunțuri, în ordinea apropierii.

## Unelte de browser

Din header:

- **➕ Buton browser** — trimite în aplicație anunțul de pe pagina deschisă (OLX, BestJobs,
  orice site). Îl tragi în bara de marcaje.
- **✍ Autofill** — completează formularele de aplicare din datele tale. Funcționează
  în Chrome și Firefox. Sare peste parole, CAPTCHA și date de card, și nu apasă Submit.
- **🦊 Formhand** — fișier de import pentru extensia Formhand de Firefox, dacă preferi
  o extensie în locul butonului.
- **Workday Kit** — toate datele tale pe o pagină, cu buton de copiere pe fiecare câmp,
  pentru formularele care refuză orice completare automată.

## Fișiere de date (se creează singure)

| | |
|---|---|
| `jobs.json` | anunțurile colectate |
| `tracker.json` | **aplicările tale** — ăsta e cel pe care vrei să-l salvezi |
| `reviews.json` | review-uri de angajator, cache 30 de zile |
| `coverage.json` | cât de completă a fost ultima măturare |
| `last_search.json` | când ai căutat ultima oară, pe fiecare site |
| `fx.json` | cursul valutar, cache o săptămână |

Niciunul nu pleacă nicăieri. Totul stă în folderul proiectului.

## Dacă îl deschizi cu Claude Code

Proiectul e scris ca să poată fi modificat conversațional. Lucruri pe care merită să
i le ceri:

- *„Citește config.py și sweep.py, apoi configurează-le pentru mine: caut [rol] în
  [oraș]."* — e partea care cere cele mai multe decizii.
- *„Citește CV-ul meu din [cale] și completează profile_data.py din el."*
- *„Rulează sweep.py și spune-mi dacă feliile ies complete sau lovesc plafonul."*
- *„Nu înțeleg de ce anunțul ăsta are scor mic"* — `fit.py` are o funcție `analyze()`
  care explică ce cuvinte din CV s-au potrivit și ce lipsește.

Merită citite întâi `config.py` (ce caută), `fit.py` (cum punctează) și `sweep.py`
(cum adună). Comentariile din cod explică și *de ce*, nu doar *ce*.

## Limite, spuse pe față

- **LinkedIn dă maxim ~975 de anunțuri** la o căutare. Nu se poate ocoli. De aceea
  zonele mari se taie în felii de timp, iar „remote global” (zeci de mii de anunțuri
  pe zi) nu se poate mătura deloc — acolo se caută cu titluri scoase din CV-ul tău.
- **OLX și BestJobs blochează scripturile.** Rămân linkuri + butonul de browser.
  Nu încerca să le ocolești protecția.
- **Verificarea „mai e activ?” nu e infailibilă.** Se uită după blocul `.closed-job`
  de pe pagina publică. Un anunț poate fi închis intern fără ca pagina s-o spună.
- Punctarea e un ajutor de triere, nu un verdict. Un scor mic nu înseamnă că nu poți
  aplica.

## Licență

Codul are licența [MIT](LICENSE): îl folosești, îl schimbi și îl dai mai departe cum vrei, cât
timp păstrezi nota de copyright. Fontul Inter și stilurile Tabler din pagină au licențele lor, în
[licente_terti.txt](licente_terti.txt).

Măcar dacă îl iei, să nu uiți că cineva care s-a săturat să aplice 5 ore pe zi timp de doi
ani a zis că face aplicația asta ca să aplice 1 oră pe zi și să pună întrebări 3 ore pe zi.

Eu zic că, dacă v-ați săturat de albastrul de la LinkedIn și de interfață, aceasta este calea.
Să-i aruncați un colț de pâine la creator sau, cum se zice, „Buy me a coffee”.

Cafeaua era la fentă. Dar dacă vreți să aruncați în mine cu 10 lei în monede de 50 de bani, că
alea dor mai tare, scrieți-mi: deschideți un [Issue](../../issues).
