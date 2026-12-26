"""Paznicul Job Radar: pornește joburi.py și îl repornește când i se cere.

Rulare:  python pornire.py      (joburi.bat face asta pentru tine)

De ce există: Python citește codul .py o singură dată, la pornire. După o actualizare,
serverul care rulează are tot codul vechi în memorie. Un program nu se poate reporni
curat singur, așa că paznicul ăsta stă deasupra lui și face restartul.

Când repornește:
  - când apare fișierul REPORNESTE.txt (un pachet de modificări s-a terminat, sau ai
    apăsat butonul „Repornește” din pagină);
  - NU cât rulează o căutare pornită din pagină: ar muri la jumătate. Așteaptă să termine.
  - NU dacă codul nou nu se poate încărca: probează întâi „import joburi” într-un proces
    separat. Dacă dă eroare, versiunea veche rămâne pornită și eroarea apare aici și în pagină.
"""
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
SEMNAL = ROOT / "REPORNESTE.txt"          # îl scrie un pachet terminat sau butonul din pagină
EROARE = ROOT / "REPORNESTE_eroare.txt"   # de ce n-a mers ultima încercare (o citește pagina)
ISTORIC = ROOT / "repornire.log"          # ce restarturi s-au făcut, cu motivul
LACAT = ROOT / "paznic.lock"              # ținut blocat cât trăiește paznicul: un singur paznic
FEREASTRA_CADERI = 15 * 60                # numărăm doar căderile din ultimele 15 minute
MAX_CADERI = 3
PORT = 8770
PAS = 5                                   # secunde între verificări


def ora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def scrie_istoric(text):
    print(f"[paznic] {text}")
    with open(ISTORIC, "a", encoding="utf-8") as f:
        f.write(f"{ora()}  {text}\n")


def ia_lacatul():
    """Un singur paznic odată. Blocăm fișierul paznic.lock cât timp trăim; Windows îl
    deblochează singur când procesul moare, chiar dacă fereastra e închisă brusc.
    Întoarce fișierul deschis (trebuie ținut în viață) sau None dacă alt paznic îl are."""
    f = open(LACAT, "a+")
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def porneste(prima=False):
    """joburi.py în aceeași fereastră, ca mesajele lui să se vadă ca până acum."""
    args = [sys.executable, str(ROOT / "joburi.py"), "--paznic"]
    if not prima:
        args.append("--no-browser")      # pagina deschisă se reîncarcă singură, nu deschidem alta
    return subprocess.Popen(args, cwd=ROOT)


def cautare_in_curs():
    """True dacă rulează o căutare sau verificare pornită din pagină (/api/search)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/search", timeout=5) as r:
            return bool(json.load(r).get("running"))
    except Exception:
        return False      # serverul nu răspunde: n-are ce căutare să piardă


def proba_import():
    """Încarcă codul nou într-un proces separat. Întoarce textul erorii sau None dacă e bun.

    Separat, ca o greșeală în cod să nu atingă serverul care merge acum."""
    try:
        r = subprocess.run([sys.executable, "-c", "import joburi"], cwd=ROOT,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=120)
    except subprocess.TimeoutExpired:
        return "încărcarea codului a durat peste 2 minute"
    if r.returncode != 0:
        return (r.stderr or r.stdout).strip()[-2000:]
    return None


def pid_pe_port():
    """PID-ul procesului care ascultă pe port (doar Windows, din „netstat -ano”)."""
    if sys.platform != "win32":
        return None
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                         errors="replace").stdout
    for linie in out.splitlines():
        parti = linie.split()
        if len(parti) >= 5 and parti[1].endswith(f":{PORT}") and parti[3] == "LISTENING":
            return int(parti[4])
    return None


def preia_serverul_vechi():
    """Dacă Job Radar rulează deja fără paznic (pornit de mână sau de alt thread), îl opresc,
    ca de acum încolo restarturile să treacă toate prin paznic. Nu în timpul unei căutări."""
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/search", timeout=5).close()
    except Exception:
        return True                     # portul e liber
    while cautare_in_curs():
        print("[paznic] Rulează deja o copie Job Radar, cu o căutare în curs. Aștept să termine.")
        time.sleep(30)
    pid = pid_pe_port()
    if not pid:
        print(f"[paznic] Rulează deja o copie Job Radar pe portul {PORT} și nu o pot opri eu. "
              "Închide-o și pornește din nou.")
        return False
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    scrie_istoric(f"am oprit copia veche pornită fără paznic (PID {pid}), ca s-o preiau")
    time.sleep(2)
    return True


def opreste(proc):
    proc.terminate()
    try:
        proc.wait(15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    time.sleep(1)         # lasă Windows să elibereze portul


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    lacat = ia_lacatul()    # noqa: F841 (ținut deschis până la ieșire)
    if lacat is None:
        print("[paznic] Job Radar rulează deja, cu paznicul lui. Deschid pagina și ies.")
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{PORT}/")
        return
    if not preia_serverul_vechi():
        return
    proc = porneste(prima=True)
    asteptam_cautarea = False
    esuat_pentru = None     # data fișierului-semnal la care proba a picat: nu reîncercăm în buclă
    caderi = []             # orele căderilor; numărăm doar ce e în FEREASTRA_CADERI
    try:
        while True:
            time.sleep(PAS)
            cod = proc.poll()
            if cod is not None:
                if cod == 0:
                    print("[paznic] Aplicația s-a oprit. Ies și eu.")
                    return
                acum = time.time()
                caderi = [t for t in caderi if acum - t < FEREASTRA_CADERI] + [acum]
                if len(caderi) > MAX_CADERI:
                    text = (f"aplicația a căzut de {len(caderi)} ori în 15 minute (ultimul cod {cod}). "
                            "Mă opresc. Închide ferestrele Job Radar și pornește joburi.bat.")
                    scrie_istoric(text)
                    EROARE.write_text(f"{ora()}\n{text}\n", encoding="utf-8")
                    return
                if cod == 2:
                    # 2 = portul tot ocupat după 2 minute: îl ține o copie pornită fără paznic.
                    scrie_istoric("portul e ocupat de altă copie Job Radar. Încerc s-o preiau.")
                    if not preia_serverul_vechi():
                        return
                else:
                    scrie_istoric(f"aplicația a căzut (cod {cod}). O pornesc din nou.")
                proc = porneste()
                continue
            if not SEMNAL.exists():
                continue
            semnal_mtime = SEMNAL.stat().st_mtime
            if semnal_mtime == esuat_pentru:
                continue        # codul nu s-a reparat de la ultima probă; așteptăm un semnal nou
            if cautare_in_curs():
                if not asteptam_cautarea:
                    print("[paznic] Restart cerut, dar rulează o căutare. Aștept să termine.")
                    asteptam_cautarea = True
                continue
            asteptam_cautarea = False
            motiv = SEMNAL.read_text(encoding="utf-8", errors="replace").strip() or "fără motiv scris"
            print("[paznic] Probez codul nou înainte de restart...")
            eroare = proba_import()
            if eroare:
                esuat_pentru = semnal_mtime
                EROARE.write_text(f"{ora()}\n{eroare}\n", encoding="utf-8")
                scrie_istoric("codul nou NU se încarcă, rămâne versiunea veche. Eroarea:\n" + eroare)
                continue
            EROARE.unlink(missing_ok=True)
            SEMNAL.unlink(missing_ok=True)
            scrie_istoric("repornesc. Motiv: " + motiv.replace("\n", " | "))
            opreste(proc)
            proc = porneste()
    except KeyboardInterrupt:
        print("\n[paznic] Oprit.")
        opreste(proc)


if __name__ == "__main__":
    main()
