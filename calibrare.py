"""Cât de aproape ești de ce cere anunțul — pe ani, nu pe impresie. Și ce poți scrie sincer.

Problema: anunțurile cer ani („5+ years of experience"), iar aplicația
compara până acum cerința cu o constantă scrisă de mână în `fit.py` — `TOTAL_YEARS`.
Două lucruri greșite deodată:

  * O constantă rămâne în urmă: anii se numără din rolurile din CV.
  * Totalul nu e cifra potrivită. Un anunț care cere „5 ani în operațiuni" nu întreabă
    de totalul carierei tale, ci de partea relevantă.

Contează mai ales la limită: „cere 5 ani, ai 4 ani și 5 luni, îți lipsesc 7 luni".

CE FACE MODULUL ĂSTA, ȘI CE NU FACE:
  face     numără anii pe familii de roluri, din datele CV-ului, nu dintr-o constantă;
           dă experienței adiacente credit parțial, declarat;
           spune în ce bandă ești (acoperi / aproape / departe);
           scrie PROPOZIȚIA ADEVĂRATĂ pe care o poți pune în CV sau la screening.
  nu face  nu inventează ani, nu rotunjește în sus, nu-ți spune să scrii „5 ani" când ai
           mai puțin. Propoziția pe care o produce e verificabilă rând cu rând din CV. Dacă
           ești departe, scrie că ești departe.
"""
import re

import fit
import jobfinder

# Cât din experiența din ALTE familii contează pentru o cerință dintr-o familie anume.
#
# Nu e 0 și nu e 1. Nu e 0 pentru că rolurile tale se hrănesc unele pe altele: munca de
# Executive Assistant e muncă de operațiuni cu alt nume, iar un recrutor o numără. Nu e 1
# pentru că „5 ani în achiziții" chiar înseamnă achiziții, iar 5 ani de altceva n-ar trece
# nici la un interviu, nici la tine în conștiință.
#
# 0,5 e o alegere, nu o măsurătoare — n-am cum s-o calibrez până nu strângi verdicte în
# fila „Calibrare". De-aia apare explicit în răspuns (`ani_adiacenti`), ca să vezi din ce
# e făcută cifra și s-o poți contesta.
CREDIT_ADIACENT = 0.5

# Sub atât, lipsa e o chestiune de formulare, nu de fond. 12 luni, pentru că un anunț care
# cere „5+ ani" și primește un candidat cu 4 ani și 5 luni nu pierde nimic real — dar un
# filtru automat îl taie, iar tu nici nu afli.
LUNI_APROAPE = 12

# Cât din cerință trebuie să fie vechime CHIAR în domeniul cerut, ca experiența adiacentă
# să mai aibă voie să închidă restul. Sub jumătate, nu mai e „aproape", e „ai început".
PRAG_SERIOS = 0.5

# Numărul de ani contează doar dacă e lângă un cuvânt despre experiență. „max(toți anii
# din text)" lua și „10 years of company history" sau „3-year contract" și te declara
# necalificat pentru o cerință pe care anunțul n-a formulat-o niciodată.
_CERINTA_ANI = re.compile(
    r"(?:(?:minimum|min\.?|at least|cel pu[țt]in|peste|over)\s*)?"
    r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years?|yrs?|ani)\b"
    r"(?:[^.;\n]{0,60}?\b(?:experien|background|working|lucr|vechime|activitate)\w*)?",
    re.I)
_LANGA_EXPERIENTA = re.compile(
    r"\b(experien\w*|background|track record|vechime|lucrat|activitate"
    r"|similar role|a role|the role|position|rol similar|pozi[țt]ie)\b", re.I)
# Marcaje care arată că numărul chiar e o CERINȚĂ pusă candidatului, nu o cifră despre
# firmă. Când într-un anunț apar mai multe numere de ani, cel marcat astfel câștigă —
# altfel „over 20 years of experience serving clients" (despre firmă) bătea „3+ years"
# (despre tine) doar pentru că e mai mare.
_MARCAJ_CERINTA = re.compile(
    r"\b(minimum|min\.?|at least|required|require|must have|cel pu[țt]in|necesar|obligatoriu)\b",
    re.I)
# Peste atât, nu mai e o cerință de angajare, e o cifră despre firmă sau despre industrie.
MAX_ANI_PLAUZIBIL = 15


def _ani_cv():
    """{familie: ani} + totalul, din rolurile reale ale CV-ului."""
    pe_familie, total = {}, 0.0
    for _, ani, eticheta in fit.my_titles():
        total += ani
        f = jobfinder.role_family(eticheta)
        if f:
            pe_familie[f] = pe_familie.get(f, 0.0) + ani
    return pe_familie, round(total, 2)


_cache = {}


def ani_pe_familie():
    if "v" not in _cache:
        _cache["v"] = _ani_cv()
    return _cache["v"]


def cerinta_ani(text):
    """Câți ani cere anunțul, sau None. Ia cerința cea mai mare *formulată ca experiență*.

    Se uită la fiecare potrivire și o păstrează doar dacă în jurul ei se vorbește despre
    experiență. Altfel „a 3-year project" sau „10 years on the market" ar deveni cerințe.
    """
    t = text or ""
    gasite = []
    for m in _CERINTA_ANI.finditer(t):
        n = int(m.group(1))
        if not (0 < n <= 20):
            continue
        # Fereastra se OPREȘTE la capătul frazei. Fără asta, „Our company has 10 years on
        # the market. 2+ years experience required." dădea 10: cuvântul „experience" din
        # fraza următoare legitima numărul din fraza precedentă.
        st = max((t.rfind(c, max(0, m.start() - 160), m.start()) for c in ".;\n!?"), default=-1)
        en_rel = min((p for p in (t.find(c, m.end(), m.end() + 160) for c in ".;\n!?") if p != -1),
                     default=min(len(t), m.end() + 160))
        fereastra = t[st + 1: en_rel]
        if not _LANGA_EXPERIENTA.search(fereastra) or n > MAX_ANI_PLAUZIBIL:
            continue
        marcat = bool(_MARCAJ_CERINTA.search(fereastra) or "+" in m.group(0))
        gasite.append((1 if marcat else 0, n))
    if not gasite:
        return None
    # Întâi cerințele marcate explicit; între ele, cea mai mare. Dacă niciuna nu e
    # marcată, ne întoarcem la cea mai mare dintre cele rămase.
    marcate = [n for mk, n in gasite if mk]
    return max(marcate) if marcate else max(n for _, n in gasite)


def _luni(ani):
    return int(round(ani * 12))


def _fraza_durata(ani):
    a, l = int(ani), _luni(ani) % 12
    sa = "1 an" if a == 1 else "%d ani" % a
    sl = "1 lună" if l == 1 else "%d luni" % l
    if a and l:
        return sa + " și " + sl
    return sa if a else sl


def potrivire_ani(job):
    """Cât de aproape ești de anii ceruți, și ce poți scrie sincer despre asta.

    Întoarce None când anunțul nu cere ani (nu e o lipsă de informație — e o cerință care
    nu există, iar o cerință inexistentă nu trebuie să producă nicio avertizare).
    """
    text = (job.get("title") or "") + " " + (job.get("description") or "")
    cerut = cerinta_ani(text)
    if cerut is None:
        return None

    pe_familie, total = ani_pe_familie()
    familie = jobfinder.role_family(job.get("title"))
    in_familie = round(pe_familie.get(familie, 0.0), 2) if familie else 0.0
    adiacent = round(total - in_familie, 2)
    # Creditul adiacent nu poate împinge peste totalul real: nu ai mai mulți ani decât ai.
    relevant = round(min(total, in_familie + CREDIT_ADIACENT * adiacent), 2)

    lipsa_luni = max(0, _luni(cerut) - _luni(relevant))
    # „Aproape" cere să ai MĂCAR CEVA în familia cerută. Fără condiția asta, creditul
    # adiacent te punea „la 9 luni" de un post de Payroll unde ai zero vechime în HR — iar
    # propoziția generată suna ca și cum ai avea 6 ani de HR. Zero ani în domeniu nu e o
    # lipsă de formulare, e o schimbare de direcție, și are nevoie de alt text.
    if not familie:
        # Nu știm în ce familie cade titlul — deci nu știm nici ce ar trebui să numărăm.
        # Atunci comparăm cu totalul și spunem pe față că e o comparație grosieră. „Nu
        # recunosc rolul" nu e totuna cu „n-ai lucrat în el", iar până acum ieșeau la fel.
        lipsa_luni = max(0, _luni(cerut) - _luni(total))
        banda = ("acoperi" if total >= cerut
                 else "aproape" if lipsa_luni <= LUNI_APROAPE else "departe")
    elif in_familie >= cerut:
        banda = "acoperi"
    elif in_familie <= 0:
        banda = "alt domeniu"
    elif in_familie < PRAG_SERIOS * cerut:
        # Ai ceva în domeniu, dar sub jumătate din cât se cere. Creditul adiacent putea
        # ridica 1 an și 7 luni de asistență la „4,08 relevant" și scria „acoperi" pentru
        # o cerință de 4 ani. Experiența din alte roluri ajută, dar nu poate ține locul
        # unei majorități din cea cerută — altfel banda nu mai înseamnă nimic.
        banda = "parțial"
    elif relevant >= cerut:
        banda = "acoperi"
    elif lipsa_luni <= LUNI_APROAPE:
        banda = "aproape"
    else:
        banda = "departe"

    return {
        "cerut": cerut, "familie": familie or "",
        "in_familie": in_familie, "adiacent": adiacent,
        "relevant": relevant, "total": total,
        "banda": banda, "lipsa_luni": lipsa_luni,
        "cum_scrii": _cum_scrii(banda, cerut, familie, in_familie, adiacent, total, lipsa_luni),
    }


def _cum_scrii(banda, cerut, familie, in_familie, adiacent, total, lipsa_luni):
    """Propoziția adevărată pentru CV / screening. Fiecare cifră e verificabilă din CV.

    Regula pe care o respectă toate ramurile: nu atribuim niciodată ani unei familii în
    care nu i-ai lucrat. Totalul se scrie ca total („experiență profesională"), anii dintr-o
    familie se scriu cu numele familiei, iar cele două nu se amestecă într-o singură cifră.
    """
    if not familie:
        # Titlu pe care nu-l recunoaștem: singura cifră onestă e totalul.
        if banda == "acoperi":
            return ("Cere %d ani, tu ai %s de experiență profesională — acoperi. "
                    "(Nu recunosc rolul ca fiind dintr-una din familiile tale, deci am "
                    "comparat cu totalul; verifică tu dacă anii ceruți sunt dintr-un "
                    "domeniu anume.)" % (cerut, _fraza_durata(total)))
        return ("Cere %d ani, tu ai %s în total — îți lipsesc %d luni. Rolul nu intră în "
                "familiile tale, deci n-am cum să-ți spun câtă experiență *relevantă* ai; "
                "citește anunțul și judecă tu."
                % (cerut, _fraza_durata(total), lipsa_luni))
    f = familie
    if banda == "acoperi":
        if in_familie >= cerut:
            return ("Scrie direct: %s în %s. Acoperi cerința fără nicio nuanță."
                    % (_fraza_durata(in_familie), f))
        return ("Scrie-le pe amândouă, în ordinea asta: «%s de experiență profesională, "
                "din care %s în %s». Totalul acoperă cei %d ani ceruți, iar partea din "
                "domeniu e declarată separat, deci nimeni nu se poate simți indus în eroare."
                % (_fraza_durata(total), _fraza_durata(in_familie), f, cerut))
    if banda == "aproape":
        return ("Îți lipsesc %d luni din cei %d ceruți — exact banda în care un filtru "
                "automat te taie fără să afli vreodată. NU scrie %d ani în %s. "
                "Scrie: «%s de experiență profesională, din care %s în %s». E adevărat "
                "rând cu rând și răspunde la întrebarea pusă. Pune fraza în primul paragraf "
                "al CV-ului, nu doar în istoricul rolurilor: filtrul citește de sus."
                % (lipsa_luni, cerut, cerut, f, _fraza_durata(total),
                   _fraza_durata(in_familie), f))
    if banda == "parțial":
        return ("Ai %s în %s, dar se cer %d ani — sub jumătate din cerință. Nu e o "
                "chestiune de formulare. Dacă aplici, scrie «%s de experiență profesională, "
                "din care %s în %s» și pune greutatea pe ce ai făcut concret, nu pe durată."
                % (_fraza_durata(in_familie), f, cerut, _fraza_durata(total),
                   _fraza_durata(in_familie), f))
    if banda == "alt domeniu":
        return ("În %s n-ai vechime formală, deci cei %d ani ceruți nu se pot acoperi cu o "
                "formulare — ai %s de experiență, dar în alte roluri. Nu scrie niciodată "
                "totalul ca și cum ar fi în domeniul lor. Dacă aplici, scrie pe față: «%s de "
                "experiență în operațiuni și asistență executivă; în %s am lucrat punctual, "
                "nu ca rol principal» și leagă-te de 2-3 cerințe concrete pe care chiar le ai."
                % (f, cerut, _fraza_durata(total), _fraza_durata(total), f))
    return ("Ești la %d luni de cerință — asta nu mai e o chestiune de formulare. "
            "Aplică doar dacă restul anunțului ți se potrivește foarte bine, și spune pe față "
            "că ai %s în %s, nu încerca s-o ascunzi."
            % (lipsa_luni, _fraza_durata(in_familie), f))


def cv_potrivit(job):
    """Care dintre CV-urile tale e mai aproape de anunț, cu cât și de ce.

    Folosește exact motorul care punctează anunțurile (`fit.Matcher.match`), ca să nu
    existe două păreri diferite în aplicație despre care CV ți se potrivește.
    """
    import config
    m = fit.get()
    if not m:
        return None
    sim, cv_key, comune = m.match(job)
    return {"cv": cv_key, "nume": config.CVS.get(cv_key, {}).get("name", cv_key),
            "potrivire": round(sim * 100), "comune": comune[:8]}


# ---------------------------------------------------------------- ce învăț de la tine

# Sub atât, orice „tipar" găsit e zgomot. Nu e o cifră aleasă de mine: cu mai puține
# verdicte, un singur anunț neobișnuit mută pragul recomandat cu 10 puncte.
MIN_VERDICTE = 25


# Ancora pe profil. Un sistem care învață din verdicte poate
# fi tras într-o parte de câteva verdicte date în grabă: zece „merită” la rând pe
# anunțuri de lângă tăietură coboară pragul propus cu câte un punct pe zi, fără ca tu să
# fi vrut asta. Ancora sunt lucrurile pe care le-ai spus deja despre tine: orașul tău sau
# remote, cele două trasee, anii pe care îi ai, engleza/româna. Un verdict care le
# contrazice ÎȚI CERE CONFIRMARE și, chiar confirmat, NU intră în calculul pragului. Dacă
# același fel de contrazicere se repetă, raportul îți propune să schimbi profilul — tu,
# pe față, nu modelul pe ascuns.
MIN_NU = 5              # fără destule „nu”, pragul învățat ar coborî la orice
PAS_MAXIM = 5           # cu cât se poate muta pragul la o apăsare
NU_SUSPECT_DE_LA = 50   # un „nu” peste scorul ăsta, pe un anunț care bifează tot, cere motiv
NIVELURI_OK = {1, 2, 3, 4, 5, 8}   # orașul tău, județ, România remote, EMEA remote, global remote, București (oraș de rezervă)


# De ce „Nu mă interesează”: {categorie: (text, contează la prag?, {motiv: text})}. Contează
# doar motivele despre potrivire, pentru că pe ele le măsoară scorul. Salariul sau programul
# pot fi greșite la un anunț cu scor perfect, deci nu au voie să mute pragul.
MOTIVE_IGNORAT = {
    "rol": ("Rol", True, {
        "alt_domeniu": "alt domeniu", "prea_tehnic": "prea tehnic (cod)",
        "vanzari": "vânzări pure", "sub_nivel": "sub nivelul meu",
        "peste_nivel": "peste nivelul meu", "produs": "produs (PM/PO)"}),
    "cerinte": ("Cerințe", True, {
        "limba": "limbă străină", "ani": "prea mulți ani",
        "tehnologie": "tehnologie/certificare anume (SAP etc.)"}),
    "loc": ("Loc", False, {
        "departe": "prea departe", "birou": "birou prea des (hibrid)", "tara": "altă țară"}),
    "firma": ("Firmă", False, {
        "recenzii": "recenzii slabe", "agentie": "agenție/outsourcing", "blocata": "blocată"}),
    "program": ("Program", False, {
        "ture": "ture/weekend", "orar": "orar SUA/Asia", "partial": "part-time/contract scurt"}),
    "salariu": ("Salariu", False, {"salariu": "prea mic / nespus"}),
    "anunt": ("Anunț", False, {"fals": "pare fals sau vechi"}),
    "altceva": ("Altceva", False, {"altceva": "altceva"}),
}
REPETARE_MOTIV = 3      # câte refuzuri cu același motiv, ca să-ți propun ceva
PUNCTE_REGULA = 10      # cât scade o regulă acceptată de tine
# Vorbe prea largi ca să fie singure o regulă: ar lovi jumătate din listă.
VORBE_LARGI = {"manager", "senior", "junior", "specialist", "coordinator", "assistant", "lead",
               "engineer", "expert", "analyst", "associate", "officer", "representative", "remote",
               "hybrid", "english", "romania", "romanian", "cluj", "napoca", "bucharest", "bucuresti"}


def eticheta_motiv(cod):
    """„rol:prea_tehnic” -> „Rol: prea tehnic (cod)”. Voturile vechi au doar categoria („rol”)."""
    cat, _, motiv = (cod or "").partition(":")
    if cat not in MOTIVE_IGNORAT:
        return cod or ""
    nume, _, detalii = MOTIVE_IGNORAT[cat]
    return nume + (": " + detalii[motiv] if motiv in detalii else "")


def aplica_motiv(x, categorie, motiv, text=""):
    """Pune motivul pe un vot venit din „Nu mă interesează”. Schimbă `x`."""
    eticheta = eticheta_motiv(categorie + ":" + motiv)
    if MOTIVE_IGNORAT[categorie][1]:
        # Un job din altă localitate rămâne deoparte, orice motiv ai alege.
        contra = [m for m in x.get("contra_profil") or [] if m.startswith("Locul:")]
    else:
        contra = ["Motiv: %s. Refuzat pentru asta, nu pentru scor, deci nu contează la prag."
                  % (text if categorie == "altceva" else eticheta)]
    # „confirmat” oprește recalcularea din calib_context, care ar șterge motivul.
    x.update(motiv_ignorat=categorie + ":" + motiv, nota=(text or eticheta)[:300],
             contra_profil=contra, confirmat=True)


def _termeni(titlu):
    """Vorbele și perechile de vorbe vecine din titlu care pot deveni o regulă."""
    v = re.findall(r"\w+", (titlu or "").lower())
    bune = [len(w) > 2 and not w.isdigit() and w not in fit.STOP for w in v]
    return ({w for w, ok in zip(v, bune) if ok and w not in VORBE_LARGI}
            | {v[i] + " " + v[i + 1] for i in range(len(v) - 1) if bune[i] and bune[i + 1]
               and not (v[i] in VORBE_LARGI and v[i + 1] in VORBE_LARGI)})


def propuneri_motive(verdicte, reguli=()):
    """Ce au în comun refuzurile cu același motiv (minimum REPETARE_MOTIV) și ce regulă ar ieși.

    Doar propune. O regulă nu se oferă dacă ar lovi și ceva ce vrei: un titlu pe care ai zis
    „merită” sau un rol din CV-ul tău. Atunci spune de ce."""
    vreau = [x.get("titlu") or "" for x in verdicte if x.get("verdict") == "merita"]
    cv = [t for _, _, t in fit.my_titles()]
    active = {r["termen"] for r in reguli if r.get("activ")}
    pe = {}
    for x in verdicte:
        if x.get("verdict") == "nu_merita" and x.get("motiv_ignorat"):
            # Același titlu la aceeași firmă, postat de trei ori, e un singur refuz.
            cheie = ((x.get("titlu") or "").lower(), (x.get("firma") or "").lower())
            pe.setdefault(x["motiv_ignorat"], {})[cheie] = x
    out = []
    for cod, grup in sorted(pe.items(), key=lambda kv: -len(kv[1])):
        lista = list(grup.values())
        if cod.startswith("altceva") or len(lista) < REPETARE_MOTIV:
            continue
        cate = {}
        for x in lista:
            for w in _termeni(x.get("titlu")):
                cate[w] = cate.get(w, 0) + 1
        comune = sorted((w for w, n in cate.items() if n >= REPETARE_MOTIV),
                        key=lambda w: (-cate[w], -len(w.split()), w))
        fapte = ["„%s” în %d titluri" % (w, cate[w]) for w in comune[:3]]
        for cheie, nume in (("familie", "familia"), ("firma", "firma")):
            for v in sorted({x.get(cheie) for x in lista if x.get(cheie)}):
                n = sum(x.get(cheie) == v for x in lista)
                if n >= REPETARE_MOTIV:
                    fapte.append("%s „%s” de %d ori" % (nume, v, n))
        regula, text = None, "Ai refuzat %d anunțuri cu motivul „%s”. " % (len(lista), eticheta_motiv(cod))
        text += "În comun: " + ", ".join(fapte) + "." if fapte else "N-au nimic evident în comun."
        if MOTIVE_IGNORAT.get(cod.split(":")[0], ("", False))[1] and comune:
            def ciocnire(w):
                return next((t for t in cv + vreau if jobfinder.titlu_are(t, w)), None)
            if any(a in comune for a in active):
                text += " Ai deja o regulă pentru asta."
            else:
                liber = next((w for w in comune if not ciocnire(w)), None)
                if liber:
                    regula = {"termen": liber, "puncte": PUNCTE_REGULA}
                else:
                    text += (" Nu propun o scădere pentru „%s”: ar lovi și „%s”, care e în CV-ul tău sau "
                             "pe care ai zis „merită”." % (comune[0], ciocnire(comune[0])[:60]))
        out.append({"motiv": cod, "text": text, "regula": regula, "verdicte": len(lista),
                    "exemple": [(x.get("titlu") or "")[:60] for x in lista[-3:]]})
    return out


def contra_profil(job, row, verdict):
    """Motivele (text) pentru care verdictul contrazice profilul tău. Listă goală = ok."""
    row = row or {}
    motive = []
    nivel = row.get("level")
    a = potrivire_ani(job) if job else None
    limbi = []
    if job:
        import signals
        limbi = signals.foreign_languages({"title": job.get("title") or "",
                                           "description": job.get("description") or "",
                                           "required_languages": job.get("required_languages")})
    if verdict == "merita":
        if nivel is not None and nivel not in NIVELURI_OK:
            motive.append("Locul: %s (%s). Profilul tău spune orașul tău sau remote."
                          % (row.get("level_name") or "altă localitate", job.get("location") or "?"))
        if not row.get("family"):
            motive.append("Rolul nu e din familiile tale (vezi ROLE_FAMILIES în config.py).")
        # Project management: rar îl poartă cineva în titlu, deci anii pe familie ies 0,
        # deși munca seamănă. Lipsa anilor nu e o contrazicere aici. Anii NU se inventează: textul „cum
        # scrii” rămâne cel onest, doar verdictul contează la prag.
        if (a and a["banda"] in ("departe", "alt domeniu")
                and row.get("family") != "project management"):
            motive.append("Anii: cere %d, iar tu ești în banda „%s”." % (a["cerut"], a["banda"]))
        if limbi:
            motive.append("Limba: pare să ceară %s." % ", ".join(limbi))
    elif verdict == "nu_merita":
        # Un „nu” pe un job la birou în altă țară spune ceva despre loc, nu despre scor:
        # strânse la un loc, ar trage pragul. Stau deoparte.
        if nivel == 9:
            motive.append("Locul: la birou în altă localitate (%s). Refuzat pentru loc, nu pentru "
                          "scor, deci nu contează la prag." % (job.get("location") or "?"))
        elif ((row.get("score") or 0) >= NU_SUSPECT_DE_LA and nivel in NIVELURI_OK
                and row.get("family") and not limbi
                and not (a and a["banda"] in ("departe", "alt domeniu", "parțial"))):
            motive.append("Anunțul bifează tot din profil (loc, rol, ani, limbă) și are scor "
                          "%s. Ca „nu” să conteze, scrie de ce." % row.get("score"))
    return motive


def invata(tracker, referinta=None):
    """Ce spun verdictele tale despre punctare. Întoarce un raport — nu schimbă nimic.

    Deliberat NU aplică singur pragul învățat. Scorul e deja relativ la bază și se mișcă
    sub tine; dacă s-ar mișca și pragul automat, n-ai mai avea nicio cifră fixă de care să
    te ții, și n-ai mai putea spune dacă ai primit alte anunțuri fiindcă s-a schimbat
    piața sau fiindcă s-a schimbat regula. Raportul propune, tu muți.

    Raportul spune și CE DATE ÎI LIPSESC. Un sistem care învață de la tine trebuie să poată
    cere ce-i trebuie: dacă ai spus doar „da", nu are cum să afle unde e granița.
    """
    c = (tracker.get("calibrare") or {})
    toate = [x for x in c.values() if x.get("verdict") in ("merita", "nu_merita")
             and isinstance(x.get("scor_atunci"), (int, float))]
    # Verdictele care contrazic profilul stau deoparte: se văd în istoric, dar nu mută pragul.
    exclusi = [x for x in toate if x.get("contra_profil")]
    v = [x for x in toate if not x.get("contra_profil")]
    da = [x for x in v if x["verdict"] == "merita"]
    nu = [x for x in v if x["verdict"] == "nu_merita"]

    rap = {"total": len(c), "folosibile": len(v), "da": len(da), "nu": len(nu),
           "min_verdicte": MIN_VERDICTE, "min_nu": MIN_NU, "pas_maxim": PAS_MAXIM,
           "prag_propus": None, "prag_orientativ": None, "prag_aplicabil": None,
           "exclusi": len(exclusi), "lipsuri": [], "tipare": [], "propuneri_profil": []}
    reguli = (tracker.get("prefs") or {}).get("reguli_motive") or []
    rap["propuneri_motive"] = propuneri_motive(list(c.values()), reguli)
    rap["reguli_motive"] = [r for r in reguli if r.get("activ")]

    if not da:
        rap["lipsuri"].append("Niciun „merită” încă — nu am de unde ști ce cauți.")
    if not nu:
        rap["lipsuri"].append(
            "Niciun „nu merită” încă. Fără exemple de NU, pragul învățat ar fi 0: "
            "orice anunț ar părea bun. Judecă și câteva pe care le-ai refuza.")
    elif len(nu) < MIN_NU:
        rap["lipsuri"].append(
            "%d „nu merită” din minimum %d. Cu prea puține exemple de NU, pragul ar tot "
            "coborî la fiecare „da”." % (len(nu), MIN_NU))
    if len(v) < MIN_VERDICTE:
        rap["lipsuri"].append(
            "%d din %d verdicte. Sub atât, un singur anunț neobișnuit mută pragul cu 10 puncte."
            % (len(v), MIN_VERDICTE))

    if da and nu:
        # Zona de suprapunere: între cel mai mic „da" și cel mai mare „nu" e locul unde
        # scorul nu mai desparte nimic. Lățimea ei spune cât de bine lucrează formula.
        min_da = min(x["scor_atunci"] for x in da)
        max_nu = max(x["scor_atunci"] for x in nu)
        rap["min_da"], rap["max_nu"] = round(min_da, 1), round(max_nu, 1)
        rap["suprapunere"] = round(max(0.0, max_nu - min_da), 1)
        # Pragul propus: valoarea care desparte cel mai bine da de nu, aleasă ca să nu
        # piardă „da"-uri — a rata un job bun te costă mai mult decât a citi unul prost.
        praguri = sorted({round(x["scor_atunci"], 1) for x in v})
        best, best_scor = None, -1
        for t in praguri:
            peste_da = sum(1 for x in da if x["scor_atunci"] >= t)
            peste_nu = sum(1 for x in nu if x["scor_atunci"] >= t)
            # Recuperarea „da"-urilor contează dublu față de curățenia față de „nu".
            scor = 2 * (peste_da / len(da)) - (peste_nu / len(nu))
            if scor > best_scor:
                best, best_scor = t, scor
        rap["prag_orientativ"] = best
        if len(v) >= MIN_VERDICTE and len(nu) >= MIN_NU:
            rap["prag_propus"] = best
            if isinstance(referinta, (int, float)):
                # Cel mult PAS_MAXIM puncte față de pragul de acum, la o apăsare. Dacă
                # verdictele chiar vor mai departe, mai apeși o dată după alte verdicte.
                rap["referinta"] = round(referinta, 1)
                rap["prag_aplicabil"] = round(
                    max(referinta - PAS_MAXIM, min(referinta + PAS_MAXIM, best)), 1)
        if len(v) >= MIN_VERDICTE:
            rap["tipare"].append(
                "Pragul care îți prinde cele mai multe „merită” fără să adune „nu merită” e %s."
                % best)

    # Tipare pe familie și pe site — utile chiar și cu puține verdicte, ca observație.
    for cheie, nume in (("familie", "familia"), ("site", "site-ul")):
        pe = {}
        for x in v:
            k = x.get(cheie) or "—"
            pe.setdefault(k, [0, 0])
            pe[k][0 if x["verdict"] == "merita" else 1] += 1
        for k, (d, n) in sorted(pe.items(), key=lambda kv: -(kv[1][0] + kv[1][1])):
            if d + n >= 3 and (d == 0 or n == 0):
                rap["tipare"].append(
                    "Pe %s „%s” ai spus %s de %d ori din %d." %
                    (nume, k, "DA" if n == 0 else "NU", max(d, n), d + n))
    # Când aceeași contrazicere se repetă, poate profilul e cel greșit, nu verdictele.
    pe_motiv = {}
    # Doar „merită”: un „nu” exclus (ex. la birou în altă țară) nu e un semn că profilul
    # e greșit, iar textul de mai jos spune „ai spus merită”.
    for x in exclusi:
        if x.get("verdict") != "merita":
            continue
        for m in x.get("contra_profil") or []:
            k = m.split(":")[0]
            pe_motiv.setdefault(k, []).append(x.get("titlu", ""))
    for k, titluri in pe_motiv.items():
        if len(titluri) >= 3:
            rap["propuneri_profil"].append(
                "Ai spus de %d ori „merită” deși „%s” nu se potrivea cu profilul (ex: %s). "
                "Dacă asta chiar vrei, schimbăm profilul pe față, nu pe ascuns."
                % (len(titluri), k, "; ".join(t[:40] for t in titluri[:3])))
    return rap


# ---------------------------------------------------------------- istoricul calibrării

def istoric(tracker, rows=None, referinta=None):
    """Ce ai judecat până acum, zi cu zi, și ce a ieșit din asta.

    Pentru fiecare zi: câte verdicte ai dat, câte în total până atunci și pragul pe care
    l-ar fi propus `invata` DOAR cu verdictele de până în ziua aia. Așa vezi dacă pragul
    s-a așezat sau încă sare de la o zi la alta (semn că verdictele sunt încă prea puține).

    Pentru fiecare anunț judecat: scorul din clipa verdictului și scorul de acum. Scorul e
    relativ la bază și se mișcă singur; diferența arată cât s-a mișcat sub tine.
    """
    c = tracker.get("calibrare") or {}
    acum = {r["url"]: r.get("score") for r in (rows or [])}
    lista = []
    for url, x in c.items():
        s0, s1 = x.get("scor_atunci"), acum.get(url)
        lista.append({
            "url": url, "ts": x.get("ts") or "", "zi": (x.get("ts") or "")[:10],
            "verdict": x.get("verdict"), "titlu": x.get("titlu", ""),
            "firma": x.get("firma", ""), "site": x.get("site", ""),
            "familie": x.get("familie", ""), "nota": x.get("nota", ""),
            "contra_profil": x.get("contra_profil") or [], "confirmat": bool(x.get("confirmat")),
            "retro": bool(x.get("_retro")),
            "scor_atunci": s0, "scor_acum": s1,
            "diferenta": (round(s1 - s0, 1) if isinstance(s0, (int, float))
                          and isinstance(s1, (int, float)) else None),
        })
    lista.sort(key=lambda z: z["ts"])

    zile, vazute = [], {}
    for zi in sorted({z["zi"] for z in lista if z["zi"]}):
        for z in lista:
            if z["zi"] == zi:
                vazute[z["url"]] = c[z["url"]]
        r = invata({"calibrare": dict(vazute)})
        azi = [z for z in lista if z["zi"] == zi]
        zile.append({
            "zi": zi, "azi": len(azi),
            "da": sum(1 for z in azi if z["verdict"] == "merita"),
            "nu": sum(1 for z in azi if z["verdict"] == "nu_merita"),
            "sari": sum(1 for z in azi if z["verdict"] == "nu_stiu"),
            "pana_acum": len(vazute), "prag_propus": r.get("prag_orientativ"),
        })

    dif = [z["diferenta"] for z in lista if z["diferenta"] is not None]
    rez = invata(tracker, referinta)
    return {
        "total": len(lista),
        "da": sum(1 for z in lista if z["verdict"] == "merita"),
        "nu": sum(1 for z in lista if z["verdict"] == "nu_merita"),
        "sari": sum(1 for z in lista if z["verdict"] == "nu_stiu"),
        "cu_nota": sum(1 for z in lista if (z["nota"] or "").strip()),
        "prag_propus": rez.get("prag_propus"), "min_verdicte": MIN_VERDICTE,
        "prag_orientativ": rez.get("prag_orientativ"), "exclusi": rez.get("exclusi"),
        "raport": rez,
        "folosibile": rez.get("folosibile"),
        "miscare_medie": round(sum(dif) / len(dif), 1) if dif else None,
        "miscare_max": max(dif, key=abs) if dif else None,
        "disparute": sum(1 for z in lista if z["scor_acum"] is None),
        "zile": zile, "verdicte": list(reversed(lista)),
    }
