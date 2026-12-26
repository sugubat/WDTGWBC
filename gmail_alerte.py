"""Citește alertele LinkedIn din Gmail prin IMAP și bagă anunțurile în bază.

DE CE EXISTĂ: `li_mail.py` știe deja să scoată anunțurile din textul unui mail de alertă,
dar textul trebuia adus de mână. Runda zilnică pornește din Task Scheduler, fără nimeni
la tastatură, și n-are cum să ajungă la Gmail. Fișierul ăsta e puntea.

CE ADUC ALERTELE, de fapt — măsurat, nu presupus:
  - NU viteză. O alertă poate sosi la 20 de ore după publicare, când anunțul s-a închis deja.
  - DA acoperire. Alerta era pe „office administrator"; titlul anunțului era
    „Administrative & Business Development Assistant". Niciun cuvânt comun. LinkedIn
    potrivește SEMANTIC în alerte și LITERAL în căutarea publică, deci alertele aduc
    anunțuri pe care căutările noastre pe cuvinte nu le pot prinde, oricâți termeni am
    adăuga. De-aia merită citite o dată pe zi — și de-aia nu rezolvă întârzierea.

PAROLA: NU e scrisă nicăieri în proiect și nu trece prin mine. Se citește din variabile
de mediu, pe care le pui tu:

    JOBRADAR_GMAIL_USER          adresa (ex. numele.tau@gmail.com)
    JOBRADAR_GMAIL_APP_PASSWORD  parola de aplicație de 16 caractere

O parolă de aplicație NU e parola contului tău: e un cod separat, pe care Google îl face
pentru un singur program, îl poți revoca oricând din contul tău, și care nu permite
autentificarea în interfața web. Se face la myaccount.google.com → Security →
2-Step Verification → App passwords. Fără cele două variabile, scriptul nu face nimic și
spune asta — nu cere parola, nu o salvează, nu o afișează.

Folosire:
    python gmail_alerte.py            # probă, nu scrie în bază
    python gmail_alerte.py --scrie
"""
import email
import imaplib
import os
import re
import sys
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

import li_mail

GAZDA = "imap.gmail.com"
# De la cine vin alertele. Două adrese, pentru că LinkedIn folosește formate diferite:
# „jobalerts-noreply" pentru o alertă salvată de tine, „jobs-noreply" pentru recomandări.
EXPEDITORI = ("jobalerts-noreply@linkedin.com", "jobs-noreply@linkedin.com")
ZILE = 3            # cât în urmă ne uităm; rulând zilnic, 3 zile e o plasă, nu o povară
ZILE_MAX = 30       # cât de departe mergem după o pauză lungă
MARCAJ = ROOT / "gmail_alerte_ultima.txt"


def _ultima_citire():
    """Când am citit ultima oară alertele, sau None. Nu aruncă niciodată."""
    try:
        return datetime.fromisoformat(MARCAJ.read_text(encoding="utf-8").strip())
    except Exception:
        return None


def zile_de_acoperit(acum=None):
    """Câte zile în urmă căutăm: cât a stat laptopul stins, nu un număr fix.

    Laptopul nu e pornit în fiecare zi, iar Task Scheduler recuperează o rundă ratată
    o singură dată, la revenire — nu câte una pentru fiecare zi pierdută. Pentru
    căutarea pe LinkedIn asta nu contează (config.HOURS_OLD e 720 de ore, deci runda
    de recuperare cere oricum tot ce s-a publicat în ultima lună). Pentru alerte
    contează: ele stau în Gmail și așteaptă, dar o fereastră fixă de 3 zile le-ar lăsa
    acolo după o pauză mai lungă.

    Marginea de +1 zi e pentru că ziua curentă e parțială: dacă ai citit ieri la 23:00
    și citești azi la 08:00, `.days` dă 0, iar fereastra ar fi mai scurtă decât golul.
    """
    acum = acum or datetime.now()
    ultima = _ultima_citire()
    if not ultima:
        return ZILE
    return max(ZILE, min((acum - ultima).days + 1, ZILE_MAX))


def _marcheaza_citirea(acum=None):
    """Scrie momentul citirii reușite. Dacă nu poate scrie, nu oprește runda: data
    viitoare fereastra va fi doar mai largă decât trebuie, ceea ce e partea sigură."""
    try:
        MARCAJ.write_text((acum or datetime.now()).isoformat(timespec="seconds"),
                          encoding="utf-8")
    except Exception:
        pass


def _acreditari():
    """(user, parola) din mediu, sau (None, None). Nu citește și nu scrie niciun fișier."""
    return (os.environ.get("JOBRADAR_GMAIL_USER"),
            os.environ.get("JOBRADAR_GMAIL_APP_PASSWORD"))


def _fara_html(h):
    """Text dintr-un corp HTML, suficient de curat cât să-l poată parsa li_mail.

    li_mail merge înapoi de la linia „View job:" și ia rândurile cu conținut de deasupra,
    deci are nevoie ca fiecare element să stea pe rândul lui. De-aia <br>, </p>, </div>
    și </td> devin linii noi ÎNAINTE de a scoate restul etichetelor: altfel titlul, firma
    și orașul s-ar lipi într-un singur rând și parserul n-ar mai avea ce despărți.
    """
    h = re.sub(r"(?is)<(script|style).*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|td|tr|li|h\d)>", "\n", h)
    h = re.sub(r"(?s)<[^>]+>", "", h)
    h = (h.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
          .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'"))
    return re.sub(r"[ \t]+\n", "\n", h)


def corp(msg):
    """Textul mailului. Preferă text/plain; dacă nu există, curăță HTML-ul."""
    plain, html = [], []
    for p in (msg.walk() if msg.is_multipart() else [msg]):
        ct = p.get_content_type()
        if ct not in ("text/plain", "text/html"):
            continue
        try:
            t = p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "replace")
        except Exception:
            continue
        (plain if ct == "text/plain" else html).append(t)
    if plain:
        return "\n".join(plain)
    return _fara_html("\n".join(html)) if html else ""


def ia_mailuri(user, parola, zile=ZILE, log=print):
    """Corpurile alertelor LinkedIn din ultimele `zile`. Doar citire; nu șterge, nu mută."""
    out = []
    M = imaplib.IMAP4_SSL(GAZDA)
    try:
        M.login(user, parola)
        M.select("INBOX", readonly=True)      # readonly: nu marcăm nimic ca citit
        de_la = (datetime.now() - timedelta(days=zile)).strftime("%d-%b-%Y")
        vazute = set()
        for exp in EXPEDITORI:
            ok, date = M.search(None, '(FROM "%s" SINCE "%s")' % (exp, de_la))
            if ok != "OK":
                continue
            ids = date[0].split()
            log("   %s: %d mailuri" % (exp.split("@")[0], len(ids)))
            for i in ids:
                if i in vazute:
                    continue
                vazute.add(i)
                ok, d = M.fetch(i, "(RFC822)")
                if ok != "OK" or not d or not isinstance(d[0], tuple):
                    continue
                msg = email.message_from_bytes(d[0][1])
                out.append({"subject": str(make_header(decode_header(msg.get("Subject") or ""))),
                            "body": corp(msg)})
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return out


def ruleaza(scrie=False, log=print):
    """Întoarce (câte_anunțuri_noi, mesaj). Nu aruncă: runda zilnică merge mai departe."""
    user, parola = _acreditari()
    if not (user and parola):
        return 0, ("alerte Gmail: sărit (JOBRADAR_GMAIL_USER / "
                   "JOBRADAR_GMAIL_APP_PASSWORD nu sunt puse)")
    zile = zile_de_acoperit()
    try:
        mails = ia_mailuri(user, parola, zile=zile, log=log)
    except Exception as e:
        # Mesajul de eroare IMAP poate conține adresa, dar niciodată parola.
        # Marcajul NU se scrie: o citire eșuată n-are voie să restrângă fereastra
        # următoare, altfel o pană de o zi ar ascunde definitiv alertele din ea.
        return 0, "alerte Gmail EȘUAT: %s: %s" % (type(e).__name__, e)
    if scrie:
        _marcheaza_citirea()

    gasite = []
    for m in mails:
        gasite.extend(li_mail.parse(m.get("body") or ""))
    unice = {g["url"]: g for g in gasite}

    import jobfinder
    db = jobfinder.load_db()
    noi = {u: g for u, g in unice.items() if u not in db}
    if noi and scrie:
        db.update(li_mail.ca_anunturi(noi.values()))
        jobfinder.save_db(db)
    return len(noi), ("alerte Gmail: %d mailuri din ultimele %d zile · %d anunțuri · "
                      "%d noi%s" % (len(mails), zile, len(unice), len(noi),
                                    "" if scrie else " (probă)"))


def main():
    n, msg = ruleaza(scrie="--scrie" in sys.argv)
    print(msg)
    if not _acreditari()[0]:
        print("\n" + __doc__.split("PAROLA:")[1].split("Folosire:")[0].strip())
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
