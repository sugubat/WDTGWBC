"""Repară rândurile din evidență rupte de importul din clipboard.

Ce s-a stricat și de ce: `importer.desparte_rand` primește un rând lipit, copiat din
pagina LinkedIn („Office Assistantorașul tău Metropolitan Area • (On-site)"), și încearcă
să-l taie în titlu / firmă / localitate ghicind după ultima trecere minusculă→majusculă.
Când rândul n-are forma așteptată, taie greșit: firma ajunge să fie o bucată din titlu
(„Operations & Client Co…"), sau titlul întreg, sau coada unui nume lipit („HireHero" →
titlu „…Hire", firmă „Hero").

De ce contează acum: statusurile citite din mail se leagă de aplicări după numele firmei.
Un refuz venit pe mail nu-și găsește aplicarea dacă firma din evidență nu mai e un
nume de firmă.

De unde reparăm: din `jobs.json`. Evidența e indexată pe URL, iar `jobs.json` are același
URL cu titlul și firma venite din colectarea structurată, nu din ghicitul pe text lipit.

CE NU FACEM: nu luăm `jobs.json` drept adevăr absolut. Când cele două
fișiere nu sunt de acord, uneori EVIDENȚA e cea corectă —
„Marsh" vs „Marsh Agency", „Marketing Compliance & Operation Specialist" vs același titlu
cu „Job Description" lipit în față, și un caz în care același URL ține azi cu totul alt
anunț („PPC Marketing Specialist" → „Google Ads Media Buyer"). Așa că reparăm doar
rândurile despre care putem arăta că sunt rupte, și le lăsăm pe celelalte în pace.

Rulare:  python repara_evidenta.py           (probă, nu scrie nimic)
         python repara_evidenta.py --scrie
"""
import io
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
TRACKER = ROOT / "tracker.json"
DB = ROOT / "jobs.json"

# Separatorii pe care pagina LinkedIn îi pune între câmpuri. Dacă au ajuns în titlu,
# rândul n-a fost tăiat, a fost copiat întreg.
SEPARATORI = ("·", "•")


def e_rupt(titlu, firma):
    """True dacă rândul poartă semnele unei tăieri greșite.

    Trei forme, toate văzute în evidența reală:
      1. firma e identică cu titlul            („Palta" / „Palta")
      2. firma e începutul titlului            („Operations & Client Co…" în „Operations & Client CoordinatorAProTax…")
      3. titlul conține separatorul de rând    („Office Assistantorașul tău • (On-site)")
    """
    t, f = (titlu or "").strip(), (firma or "").strip()
    if not f:
        return False
    if f == t:
        return True
    if len(f) > 8 and t.startswith(f[:12]):
        return True
    return any(s in t for s in SEPARATORI)


def repara(tracker, db, scrie=False):
    acum = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    reparate, fara_sursa, sarite = [], 0, 0
    for url, app in tracker.get("apps", {}).items():
        t, f = app.get("title") or "", app.get("company") or ""
        if not e_rupt(t, f):
            continue
        j = db.get(url)
        if not j:
            fara_sursa += 1
            continue
        jt, jf = (j.get("title") or "").strip(), (j.get("company") or "").strip()
        if not jt or not jf or (jt == t.strip() and jf == f.strip()):
            sarite += 1
            continue
        reparate.append((url, t, f, jt, jf))
        if scrie:
            app["title"], app["company"] = jt, jf
            app.setdefault("history", []).append({
                "ts": acum, "type": "note",
                "text": "titlu/firmă reparate din jobs.json (rând rupt la import): "
                        "«%s» / «%s» -> «%s» / «%s»" % (t[:70], f[:40], jt[:70], jf[:40]),
            })
    return reparate, fara_sursa, sarite


# Cât de mult „știm" despre o aplicare. La dubluri câștigă starea care spune cel mai mult.
# „ignorat" lipsește dinadins: e o alegere pe care ai făcut-o pe UN rând, nu o informație
# despre post, și n-are de ce să se reverse peste geamăn.
CAT_STIM = {"nou": 0, "salvat": 1, "aplicat": 2, "răspuns": 3, "interviu": 4,
            "ofertă": 5, "respins": 6}


def _cheie_aplicare(app):
    """Firma + cuvintele titlului, normalizate — aceeași cheie pe care o folosește mailul."""
    import mailstatus
    return (mailstatus._cheie_firma(app.get("company")),
            " ".join(sorted(mailstatus._cuvinte(app.get("title")))))


def uniformizeaza_dubluri(tracker, scrie=False):
    """Aceeași aplicare înregistrată de două ori: ducem starea cea mai informată peste tot.

    De ce există dublurile: ai aplicat o dată prin aplicație și o dată prin importul din
    LinkedIn, iar cele două au URL-uri diferite, deci au intrat ca două rânduri. Până acum
    sufixul „(Verified job)" le ținea despărțite și la titlu; după reparația de mai sus se
    văd ca fiind același post.

    De ce contează: 9 dintre rândurile dublate erau deja „respins" pe o copie și încă
    „aplicat" pe cealaltă. Adică refuzuri pe care le știai, dar care îți apăreau în
    continuare ca aplicări în așteptare.

    NU ștergem niciun rând. Un URL șters ar face ca anunțul corespunzător să se întoarcă
    la „nou" în listă, iar istoricul lui s-ar pierde. Doar aliniem starea.
    """
    from collections import defaultdict
    from datetime import datetime
    acum = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    grupuri = defaultdict(list)
    for url, app in tracker.get("apps", {}).items():
        k = _cheie_aplicare(app)
        if k[0] or k[1]:
            grupuri[k].append((url, app))

    schimbate = []
    for k, membri in grupuri.items():
        if len(membri) < 2:
            continue
        stari = [(a.get("status") or "nou") for _, a in membri]
        best = max(stari, key=lambda s: CAT_STIM.get(s, -1))
        if CAT_STIM.get(best, -1) < 0:
            continue
        for url, app in membri:
            vechi = app.get("status") or "nou"
            if vechi == best or vechi == "ignorat":
                continue
            schimbate.append((url, app.get("company", ""), app.get("title", ""), vechi, best))
            if scrie:
                app["status"] = best
                app.setdefault("history", []).append({
                    "ts": acum, "type": "status", "text": best,
                    "note": "aliniat cu cealaltă înregistrare a aceleiași aplicări "
                            "(%d rânduri pentru același post)" % len(membri),
                })
    return schimbate, sum(1 for v in grupuri.values() if len(v) > 1)


def main():
    scrie = "--scrie" in sys.argv
    tracker = json.loads(TRACKER.read_text(encoding="utf-8"))
    db = json.loads(DB.read_text(encoding="utf-8"))
    reparate, fara_sursa, sarite = repara(tracker, db, scrie)

    print("aplicări în evidență: %d" % len(tracker.get("apps", {})))
    print("rânduri rupte reparabile: %d" % len(reparate))
    print("rupte, dar fără anunțul în jobs.json: %d (nu le putem repara)" % fara_sursa)
    print("rupte, dar jobs.json spune același lucru: %d" % sarite)
    print()
    for url, t, f, jt, jf in reparate[:25]:
        print("  %-46s | %-24s" % (t[:46], f[:24]))
        print("  %-46s | %-24s  <-- reparat" % (jt[:46], jf[:24]))
    if len(reparate) > 25:
        print("  ... și încă %d" % (len(reparate) - 25))

    schimbate, grupuri = uniformizeaza_dubluri(tracker, scrie)
    print("\n--- aceeași aplicare, înregistrată de mai multe ori ---")
    print("grupuri: %d · stări aliniate: %d" % (grupuri, len(schimbate)))
    for url, firma, titlu, v, n in schimbate[:20]:
        print("  %-24s %-42s %s -> %s" % (firma[:24], titlu[:42], v, n))
    if len(schimbate) > 20:
        print("  ... și încă %d" % (len(schimbate) - 20))

    if scrie:
        TRACKER.write_text(json.dumps(tracker, ensure_ascii=False, indent=1), encoding="utf-8")
        print("\nSCRIS: %d titluri/firme reparate, %d stări aliniate." % (len(reparate), len(schimbate)))
    else:
        print("\n(probă — nimic scris; rulează cu --scrie)")


if __name__ == "__main__":
    main()
