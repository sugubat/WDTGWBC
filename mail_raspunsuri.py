"""Citește răspunsurile firmelor din Gmail și pregătește propuneri de status, de aprobat.

DE CE EXISTĂ: `mailstatus.py` știe să recunoască un refuz sau o invitație la interviu și
să lege mailul de aplicarea potrivită, dar mailurile trebuiau aduse de mână. Fișierul ăsta
le aduce singur, la fiecare rundă zilnică (10:00 și 16:00), prin aceeași conexiune IMAP
și aceeași parolă de aplicație ca `gmail_alerte.py`.

CE NU FACE: nu schimbă niciun status. Scrie doar propunerile în `mail_propuneri.json`.
Statusul se schimbă abia când apeși „Aprobă" în fila „Aplicările mele". Motivul: un refuz
și o invitație la interviu pot avea același subiect („Update"), iar o greșeală aici te
poate face să ratezi un interviu.

DE CE UN FIȘIER SEPARAT, nu direct tracker.json: runda zilnică e alt program decât
serverul, iar două programe care scriu în același fișier își pot șterge una alteia
modificările. Aici fiecare fișier are un singur scriitor:
    mail_propuneri.json   îl scrie doar runda (fișierul ăsta)
    mail_decizii.json     îl scrie doar serverul, când apeși Aprobă / Nu e corect
    tracker.json          îl scrie doar serverul; runda doar îl citește

Folosire:
    python mail_raspunsuri.py            # probă: arată ce ar propune, nu scrie nimic
    python mail_raspunsuri.py --scrie    # scrie mail_propuneri.json
"""
import email
import hashlib
import imaplib
import json
import sys
import time
from datetime import datetime
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

import gmail_alerte
import mailstatus

TRACKER = ROOT / "tracker.json"
PROPUNERI = ROOT / "mail_propuneri.json"
DECIZII = ROOT / "mail_decizii.json"
MARCAJ = ROOT / "mail_raspunsuri_ultima.txt"
ZILE = 3            # aceeași plasă ca la alerte
ZILE_MAX = 30
MAX_MAILURI = 400   # o limită de siguranță, ca o pauză lungă să nu țină runda o oră

# Căutarea se face cu sintaxa Gmail, prin extensia IMAP X-GM-RAW: aceeași căutare pe care
# ai scrie-o în bara Gmail. Fără ea ar trebui să descărcăm TOATE mailurile din fereastră
# (newslettere, facturi) și să le citim noi. Frazele sunt cele din regulile din
# mailstatus.py; Gmail le caută și în corp, nu doar în subiect. Alertele de joburi
# LinkedIn sunt scoase: le citește deja gmail_alerte.py și nu sunt răspunsuri.
CAUTARE = (
    '-from:jobalerts-noreply@linkedin.com -in:sent ('
    '"decided not to" OR "other candidates" OR "not to proceed" OR "move forward" OR '
    '"not been selected" OR "not selected" OR "has been filled" OR "unable to offer" OR '
    'interview OR "next steps" OR assessment OR "action required" OR '
    '"am decis" OR interviu OR candidatura OR "pasii urmatori" OR "urmatorii pasi")'
)


# ----------------------------------------------------------------- citirea din Gmail

def _citeste_json(cale, implicit):
    """Citește un JSON; pe Windows, dacă serverul tocmai îl înlocuiește, mai încearcă."""
    for incercare in range(10):
        try:
            return json.loads(cale.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return implicit
        except (PermissionError, ValueError):
            time.sleep(0.2 * (incercare + 1))
    return implicit


def zile_de_acoperit(acum=None):
    """Cât a stat PC-ul fără să citească, plus o zi de margine. Ca la gmail_alerte."""
    acum = acum or datetime.now()
    try:
        ultima = datetime.fromisoformat(MARCAJ.read_text(encoding="utf-8").strip())
    except Exception:
        return ZILE
    return max(ZILE, min((acum - ultima).days + 1, ZILE_MAX))


def ia_raspunsuri(user, parola, zile, log=print):
    """Mailurile care pot fi răspunsuri, ca {subject, body, sender, sender_name, date}.

    Doar citire: cutia e deschisă `readonly`, deci nu marcăm nimic ca citit, nu mutăm,
    nu ștergem. Căutăm în „[Gmail]/All Mail", nu doar în Inbox, ca să prindem și
    răspunsurile pe care Gmail le-a pus la „Promoții" sau pe care le-ai arhivat deja.
    """
    out = []
    M = imaplib.IMAP4_SSL(gmail_alerte.GAZDA)
    try:
        M.login(user, parola)
        ok, _ = M.select('"[Gmail]/All Mail"', readonly=True)
        if ok != "OK":                 # Gmail în altă limbă poate numi altfel dosarul
            M.select("INBOX", readonly=True)
        q = "newer_than:%dd %s" % (zile, CAUTARE)
        ok, date = M.search(None, "X-GM-RAW", '"%s"' % q.replace('"', '\\"'))
        ids = date[0].split() if ok == "OK" and date and date[0] else []
        log("   răspunsuri: %d mailuri găsite în ultimele %d zile" % (len(ids), zile))
        for i in ids[-MAX_MAILURI:]:
            ok, d = M.fetch(i, "(RFC822)")
            if ok != "OK" or not d or not isinstance(d[0], tuple):
                continue
            msg = email.message_from_bytes(d[0][1])
            nume, adresa = parseaddr(str(make_header(decode_header(msg.get("From") or ""))))
            try:
                cand = parsedate_to_datetime(msg.get("Date")).strftime("%Y-%m-%dT%H:%M:%S")
            except Exception:
                cand = ""
            out.append({"subject": str(make_header(decode_header(msg.get("Subject") or ""))),
                        "body": gmail_alerte.corp(msg)[:20000],
                        "sender": adresa, "sender_name": nume, "date": cand})
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return out


# ----------------------------------------------------------------- propunerile

def cheie(p):
    """Un nume stabil pentru o propunere: aceeași aplicare, același status, același mail.
    Cu el ținem minte ce ai aprobat sau ai respins, ca să nu ți-o arătăm din nou."""
    s = "%s|%s|%s|%s" % (p["url"], p["to"], p.get("subject", ""), p.get("date", "")[:10])
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


def imbina(vechi, noi, decizii):
    """Lista de așteptare nouă: ce era deja în așteptare + ce a venit acum, fără ce ai
    decis deja. O singură propunere per aplicare, cea mai avansată (la fel ca propune)."""
    pe_url = {}
    for p in list(vechi) + list(noi):
        p = dict(p, key=p.get("key") or cheie(p))
        if p["key"] in decizii:
            continue
        v = pe_url.get(p["url"])
        if not v or ((mailstatus.RANG.get(p["to"], 0), p["confidence"])
                     > (mailstatus.RANG.get(v["to"], 0), v["confidence"])):
            pe_url[p["url"]] = p
    return sorted(pe_url.values(), key=lambda p: (-p["confidence"], p["company"]))


def ruleaza(scrie=False, log=print):
    """Întoarce (câte_propuneri_în_așteptare, mesaj). Nu aruncă: runda merge mai departe."""
    user, parola = gmail_alerte._acreditari()
    if not (user and parola):
        return 0, ("răspunsuri mail: sărit (JOBRADAR_GMAIL_USER / "
                   "JOBRADAR_GMAIL_APP_PASSWORD nu sunt puse)")
    zile = zile_de_acoperit()
    try:
        mails = ia_raspunsuri(user, parola, zile, log=log)
    except Exception as e:
        # Marcajul nu se scrie: o citire eșuată nu are voie să micșoreze fereastra viitoare.
        return 0, "răspunsuri mail EȘUAT: %s: %s" % (type(e).__name__, e)

    tracker = _citeste_json(TRACKER, {})
    noi, sarite = mailstatus.propune(mails, tracker)
    decizii = _citeste_json(DECIZII, {})
    vechi = (_citeste_json(PROPUNERI, {}) or {}).get("propuneri", [])
    lista = imbina(vechi, noi, decizii)

    if scrie:
        tmp = PROPUNERI.with_suffix(".tmp")
        tmp.write_text(json.dumps({"generat": datetime.now().isoformat(timespec="seconds"),
                                   "propuneri": lista}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(PROPUNERI)
        try:
            MARCAJ.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
        except Exception:
            pass
    return len(lista), ("răspunsuri mail: %d mailuri citite · %d propuneri noi · %d de aprobat "
                        "în aplicație · sărite %s%s"
                        % (len(mails), len(noi), len(lista),
                           ", ".join("%s %d" % kv for kv in sarite.items() if kv[1]) or "0",
                           "" if scrie else " (probă)"))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    n, mesaj = ruleaza(scrie="--scrie" in sys.argv)
    print(mesaj)
