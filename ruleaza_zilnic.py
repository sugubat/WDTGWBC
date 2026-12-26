"""Runda zilnică, pornită de Task Scheduler. Fără AI, fără interfață, fără nimic interactiv.

Ce face, în ordine:
  1. colectează anunțuri noi (LinkedIn, eJobs, peviitor, Indeed, boardurile firmelor)
  2. verifică ce s-a închis dintre anunțurile care contează
  3. repară rândurile rupte din evidență
  4. scrie o linie în jurnal

De ce zilnic: nu pentru că anunțurile se închid repede — pe datele tale asta nu se poate
încă măsura — ci pentru că le vezi târziu. Mediana întârzierii de detecție e de 2 zile, și
doar 24% din anunțuri ajung la tine în ziua publicării. Studiul NBER pe 125 de milioane de
aplicări de pe Dice arată că aproape jumătate din aplicări sosesc în primele 48 de ore de
la publicare: nu te grăbești ca să prinzi anunțul deschis, te grăbești ca să nu fii al
180-lea în teanc.

Ce NU face, niciodată: nu aplică nicăieri, nu trimite mailuri, nu creează conturi, nu
atinge OLX și BestJobs (dau 403 la scripturi și nu le ocolim).

Rulare manuală:  python ruleaza_zilnic.py
                 python ruleaza_zilnic.py --fara-verificare
"""
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
JURNAL = ROOT / "ruleaza_zilnic.log"

SITES = ["linkedin", "ejobs", "peviitor", "indeed", "ats"]
# Câte anunțuri verificăm într-o rundă. LinkedIn ne lasă unul la ~7 secunde, deci 120 ≈ 15
# minute. Mai mult n-are rost: verificarea alege oricum cele mai importante întâi.
LIMITA_VERIFICARE = 120


_STDOUT = sys.stdout        # ieșirea reală, ca `spune` să nu se cheme pe ea însăși


def spune(msg):
    linie = "%s  %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(linie, file=_STDOUT, flush=True)
    with open(JURNAL, "a", encoding="utf-8") as f:
        f.write(linie + "\n")


class Jurnal:
    """Prinde tot ce se printează și trimite fiecare rând în jurnal, cu oră.

    De ce: colectarea își scrie progresul cu `print` — câte căutări pe fiecare site, ce
    board a răspuns, cine a dat 403. Task-ul din Windows nu redirectează stdout nicăieri,
    deci toate rândurile alea se pierdeau, iar jurnalul tăcea 40 de minute și apoi scria
    doar totalul. Dacă o sursă cădea, nu se vedea care.

    Mai bine decât să trec un `log=` prin toate modulele: prinde și ce printează
    bibliotecile pe care nu le-am scris eu.
    """

    def __init__(self):
        self._rest = ""

    def write(self, s):
        self._rest += s
        while "\n" in self._rest:
            linie, self._rest = self._rest.split("\n", 1)
            if linie.strip():
                spune(linie.rstrip())
        return len(s)

    def flush(self):
        if self._rest.strip():
            spune(self._rest.strip())
            self._rest = ""

    def isatty(self):
        return False


def zone_cerute():
    """`--zone 1` sau `--zone 1,2` → [1] / [1,2]. Fără argument: toate zonele.

    Există pentru runda de seară, care caută DOAR în orașul tău. Motivul e măsurat: un
    anunț publicat pe la 17:40 e căutat de runda de dimineață abia a doua zi, iar în 17 ore
    poate strânge destui aplicanți ca să se închidă. Atunci nu-l mai găsește nicio căutare, fiindcă LinkedIn scoate din index anunțurile închise. Nu-l ratează un filtru;
    îl ratează ora.
    """
    if "--zone" not in sys.argv:
        return None
    i = sys.argv.index("--zone")
    if i + 1 >= len(sys.argv):
        return None
    try:
        return sorted({int(x) for x in sys.argv[i + 1].split(",") if x.strip()}) or None
    except ValueError:
        return None


def main():
    t0 = time.time()
    zone = zone_cerute()
    spune("--- rundă %s: pornesc ---"
          % ("pe zonele %s" % ",".join(map(str, zone)) if zone else "zilnică (toate zonele)"))
    noi = inchise = reparate = 0

    # Copia de siguranță, prima: chiar dacă restul rundei cade, evidența de azi e salvată.
    try:
        import copie
        spune(copie.copia_zilnica())
    except Exception as e:
        spune("copie de siguranță EȘUATĂ: %s: %s" % (type(e).__name__, e))

    # Alertele LinkedIn din Gmail, ÎNAINTE de colectare: anunțurile intrate acum prind
    # și citirea descrierilor din aceeași rundă, nu abia mâine.
    # Nu sunt un canal rapid — o alertă a sosit la 20 de ore după publicare, pentru un
    # post deja închis. Sunt un canal cu altă acoperire: LinkedIn potrivește semantic în
    # alerte („office administrator" → „Administrative & Business Development Assistant")
    # și literal în căutarea publică. Fără acreditări în mediu, pasul se sare singur.
    try:
        import gmail_alerte
        _, mesaj = gmail_alerte.ruleaza(scrie=True, log=spune)
        spune(mesaj)
    except Exception as e:
        spune("alerte Gmail EȘUATE: %s: %s" % (type(e).__name__, e))

    # Răspunsurile firmelor (refuz / interviu), cu aceeași parolă de aplicație. Doar
    # PROPUNE: scrie mail_propuneri.json, nu atinge tracker.json. Statusul se schimbă abia
    # când apeși „Aprobă" în „Aplicările mele".
    try:
        import mail_raspunsuri
        _, mesaj = mail_raspunsuri.ruleaza(scrie=True, log=spune)
        spune(mesaj)
    except Exception as e:
        spune("răspunsuri mail EȘUATE: %s: %s" % (type(e).__name__, e))

    try:
        import jobfinder
        db = jobfinder.collect(SITES, levels=zone)
        noi = (db.get("__meta__") or {}).get("new", 0)
        spune("colectare: %d anunțuri noi, %d în total" % (noi, len(db) - 1))
    except Exception as e:
        spune("colectare EȘUATĂ: %s: %s" % (type(e).__name__, e))
        traceback.print_exc()

    if "--fara-verificare" not in sys.argv:
        try:
            import joburi
            import liveness
            import jobfinder
            db = jobfinder.load_db()
            tracker = joburi.load_tracker()
            tinte = joburi.check_targets(db, tracker, LIMITA_VERIFICARE)
            if tinte:
                ver, inchise = liveness.check_many(tinte, LIMITA_VERIFICARE, log=spune)
                jobfinder.save_db(db)
                spune("verificare: %d anunțuri verificate, %d închise" % (ver, inchise))
            else:
                spune("verificare: nimic de verificat")
        except Exception as e:
            spune("verificare EȘUATĂ: %s: %s" % (type(e).__name__, e))
            traceback.print_exc()

    try:
        import repara_evidenta
        import joburi
        db = __import__("json").loads(repara_evidenta.DB.read_text(encoding="utf-8"))
        with joburi.lock:   # serverul așteaptă cât lucrăm (sub o secundă)
            tracker = joburi.load_tracker()
            rep, _, _ = repara_evidenta.repara(tracker, db, scrie=True)
            schimbate, _ = repara_evidenta.uniformizeaza_dubluri(tracker, scrie=True)
            if rep or schimbate:
                joburi.save_tracker(tracker)   # prin .tmp, cu reîncercare
        reparate = len(rep) + len(schimbate)
        spune("evidență: %d rânduri reparate/aliniate" % reparate)
    except Exception as e:
        spune("reparare EȘUATĂ: %s: %s" % (type(e).__name__, e))

    # Eticheta „remote" pusă greșit de căutările EMEA/globale. Cauza e reparată în
    # jobfinder.py, deci pe anunțurile noi n-are ce găsi. Rămâne în rundă pentru cele 368
    # care aveau eticheta dar n-aveau descriere: cum le vine descrierea la îmbogățire,
    # apare și dovada, și abia atunci pot fi declasate. Fără rețea, idempotent.
    try:
        import jobfinder
        import repara_remote
        db = jobfinder.load_db()
        de_reparat, fara_dovada = repara_remote.analizeaza(db)
        if de_reparat:
            repara_remote.aplica(de_reparat)
            jobfinder.save_db(db)
        spune("etichetă remote: %d declasate, %d fără dovadă (lăsate)"
              % (len(de_reparat), len(fara_dovada)))
    except Exception as e:
        spune("etichetă remote EȘUATĂ: %s: %s" % (type(e).__name__, e))

    spune("--- gata în %d minute · %d noi, %d închise, %d reparate ---"
          % (round((time.time() - t0) / 60), noi, inchise, reparate))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    _STDOUT = sys.stdout
    sys.stdout = Jurnal()       # de aici, orice print din orice modul ajunge în jurnal
    try:
        main()
    finally:
        sys.stdout.flush()
        sys.stdout = _STDOUT
