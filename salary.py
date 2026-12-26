"""Salariul, în toate formele pe care le cer formularele, calculat dintr-o singură cifră.

Tu ții minte o sumă netă pe lună. Formularele cer brut anual în EUR, net lunar în RON,
annual gross in USD. Aici se calculează toate, o dată, ca să nu mai socotești la 11 noaptea.

Cotele (România 2026, salariat obișnuit, fără deducere personală la acest nivel de venit):
    CAS (pensie)    25% din brut
    CASS (sănătate) 10% din brut
    impozit         10% din (brut − CAS − CASS)
  => net = brut × (1 − 0,25 − 0,10 − 0,065) = brut × 0,585
Verificare: 10.000 brut → 2.500 CAS + 1.000 CASS + 650 impozit → 5.850 net. ✓

Cursul vine de la BCE (bnr.ro servește HTML, nu XML-ul de curs) și se ține în fx.json
o săptămână. Dacă rețeaua pică, folosim ultimul curs știut și spunem din ce zi e.
"""
import json
import re
import time
from pathlib import Path

import requests

ROOT = Path(__file__).parent
FX_CACHE = ROOT / "fx.json"
ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"


def net_dorit():
    """Suma netă pe lună, din profile_data.SALARIU_NET_RON: singura cifră pe care o schimbi."""
    import profile_data      # aici, nu sus: profile_data importă și el salary
    return profile_data.SALARIU_NET_RON


NET_FACTOR = 0.585          # net = brut × 0,585
MONTHS = 12
FX_MAX_AGE_DAYS = 7


def _round(n, step=100):
    """Rotunjim în sus la `step`: cifrele rotunde se citesc mai bine și nu ceri mai puțin."""
    return int(-(-n // step) * step)


def rates():
    """{'RON': 5.3494, 'USD': 1.1052, 'date': '2026-11-13'} — raportate la 1 EUR."""
    try:
        cached = json.loads(FX_CACHE.read_text(encoding="utf-8"))
        if time.time() - cached.get("fetched", 0) < FX_MAX_AGE_DAYS * 86400:
            return cached
    except Exception:
        cached = None
    try:
        h = requests.get(ECB, timeout=20).text
        out = {"fetched": time.time()}
        d = re.search(r"time=['\"]([\d-]+)['\"]", h)
        out["date"] = d.group(1) if d else ""
        for c in ("RON", "USD", "GBP"):
            m = re.search(rf"currency=['\"]{c}['\"] rate=['\"]([\d.]+)", h)
            if m:
                out[c] = float(m.group(1))
        if "RON" not in out:
            raise ValueError("lipsește cursul RON")
        FX_CACHE.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        return out
    except Exception:
        # Mai bine un curs vechi, cu data lui la vedere, decât nicio cifră.
        return cached or {"RON": 5.35, "USD": 1.10, "date": "aproximativ", "fetched": 0}


def grid(net_monthly_ron=None):
    """Toate variantele cerute de formulare, gata de copiat."""
    net_m = net_monthly_ron or net_dorit()
    gross_m = _round(net_m / NET_FACTOR)
    fx = rates()
    eur, usd = fx["RON"], fx["RON"] / fx.get("USD", 1.1)   # RON pentru 1 EUR / 1 USD
    g = {
        "net_monthly_ron": net_m,
        "net_annual_ron": net_m * MONTHS,
        "gross_monthly_ron": gross_m,
        "gross_annual_ron": gross_m * MONTHS,
        "gross_monthly_eur": _round(gross_m / eur, 10),
        "gross_annual_eur": _round(gross_m * MONTHS / eur, 100),
        "net_monthly_eur": _round(net_m / eur, 10),
        "gross_monthly_usd": _round(gross_m / usd, 10),
        "gross_annual_usd": _round(gross_m * MONTHS / usd, 100),
        "fx_date": fx.get("date", ""),
        "eur_ron": round(eur, 4),
        "usd_ron": round(usd, 4),
    }
    return g


def _n(x):
    """123600 -> '123,600'"""
    return f"{x:,}"


def answers(g=None):
    """Răspunsurile gata formulate, pe fiecare fel în care e pusă întrebarea."""
    g = g or grid()
    return {
        # Cele mai cerute, în ordinea în care apar pe formulare
        "annual_gross_ron": f"{_n(g['gross_annual_ron'])} RON gross per year",
        "annual_gross_eur": f"{_n(g['gross_annual_eur'])} EUR gross per year",
        "annual_gross_usd": f"{_n(g['gross_annual_usd'])} USD gross per year",
        "monthly_gross_ron": f"{_n(g['gross_monthly_ron'])} RON gross per month",
        "monthly_gross_eur": f"{_n(g['gross_monthly_eur'])} EUR gross per month",
        "monthly_net_ron": f"{_n(g['net_monthly_ron'])} RON net per month",
        "monthly_net_eur": f"{_n(g['net_monthly_eur'])} EUR net per month",
        # Răspunsul „sigur”, când formularul nu spune ce vrea: spune tu unitatea.
        "default": (f"From {_n(g['gross_annual_ron'])} RON gross per year "
                    f"(about {_n(g['gross_annual_eur'])} EUR), i.e. "
                    f"{_n(g['net_monthly_ron'])} RON net per month. Negotiable depending on "
                    f"the full package."),
        "number_only_ron": str(g["gross_annual_ron"]),     # pentru câmpurile care cer doar cifre
        "number_only_eur": str(g["gross_annual_eur"]),
    }


def lines(g=None):
    """Tabelul pentru Workday Kit / dashboard."""
    g = g or grid()
    return [
        ("Brut anual (RON)", f"{_n(g['gross_annual_ron'])} RON"),
        ("Brut anual (EUR)", f"{_n(g['gross_annual_eur'])} EUR"),
        ("Brut anual (USD)", f"{_n(g['gross_annual_usd'])} USD"),
        ("Brut lunar (RON)", f"{_n(g['gross_monthly_ron'])} RON"),
        ("Brut lunar (EUR)", f"{_n(g['gross_monthly_eur'])} EUR"),
        ("Net lunar (RON)", f"{_n(g['net_monthly_ron'])} RON"),
        ("Net lunar (EUR)", f"{_n(g['net_monthly_eur'])} EUR"),
        ("Curs folosit", f"1 EUR = {g['eur_ron']} RON · 1 USD = {g['usd_ron']} RON ({g['fx_date']})"),
    ]


if __name__ == "__main__":
    g = grid()
    print(f"Pornind de la {_n(g['net_monthly_ron'])} RON net/lună:\n")
    for k, v in lines(g):
        print(f"  {k:20} {v}")
    print("\nRăspunsul implicit:\n  " + answers(g)["default"])
