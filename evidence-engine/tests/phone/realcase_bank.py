"""Bank records for the realistic demo case (lx-realcase): eight accounts, January 2023 to August 2024.

Every planted row of ``demo_case.py`` is kept as it is; around it come the ordinary payments of each holder (pay,
rent, groceries, fuel, food, subscriptions, refunds, a card dispute, cash, fees), so a planted row is one line among a
hundred. Running balances are computed row by row, so every page adds up. A few months arrive as scans. Kell's May 2024
statement still lacks its page 2 and his March 2024 deposit is still printed in two pieces.
"""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import io
import random
from pathlib import Path

try:
    from . import demo_case as dc
    from . import fixture_builder as fb
except ImportError:  # pragma: no cover
    import demo_case as dc
    import fixture_builder as fb

MONTHS = [(2023, m) for m in range(1, 13)] + [(2024, m) for m in range(1, 9)]
BANNER = dc.BANNER

# Invented merchants and payers (checked against the live cases and the map with the other names).
GROCERY = ["PELLBROOK MARKET", "QUENBY FOODS", "GREENHOLLOW GROCERS", "HALVERING FRESH"]
FUEL = ["WEXMOOR FUEL", "TARNWICK GAS", "BRISCO FUEL STOP"]
FOOD = ["BRAMBLE CAFE", "OLLERY COFFEE", "FENNICK BURGER", "LANTERN WOK", "TULLIMORE PIZZA", "WINGROVE WINGS",
        "SPARROWGATE DELI", "TALLOW CREEK MART"]
SUBS = [("STREAMLOFT", 15.49), ("TUNESMITH MUSIC", 10.99), ("CLOUDNOOK STORAGE", 2.99), ("KINETRACK GYM", 34.00)]
ONLINE = ["PARCELBAY", "PARCELBAY MKTPLACE", "DASHPLATE"]
MISC = ["PENNYWICK DOLLAR", "CALDER CITY PARKING", "MTA FARE CALDER", "CORDER PHARMACY", "VENDLINE KIOSK", "BRISKWASH LAUNDRY",
        "PAGEWELL BOOKS", "HALVERING FRESH EXPRESS", "QUICKPAY TOLLS"]


def _day(rng, y, m, lo=1, hi=None):
    hi = hi or calendar.monthrange(y, m)[1]
    return dt.date(y, m, rng.randint(lo, hi))


def _amt(rng, lo, hi):
    return round(rng.uniform(lo, hi), 2)


def _clamp(day: dt.date, y: int, m: int) -> dt.date:
    last = calendar.monthrange(y, m)[1]
    return dt.date(y, m, min(day.day, last))


def personal_noise(rng: random.Random, y: int, m: int, *, card: str, scale: float = 1.0, food=1.0, online=1.0,
                   rent: tuple | None = None, phone=("FERROWTEL WIRELESS", 78.40), car_ins=("HAVERLOCK AUTO INS", 142.00),
                   subs=SUBS, pocketwire=(), atm=2) -> list[dict]:
    rows = []
    add = lambda d, desc, a: rows.append({"date": d, "desc": desc, "amount": round(a, 2)})
    if rent:
        add(dt.date(y, m, 1), rent[0], -rent[1])
    add(_clamp(dt.date(y, m, 9), y, m), f"CALDER GAS & ELECTRIC", -_amt(rng, 68, 190))
    add(_clamp(dt.date(y, m, 14), y, m), phone[0], -phone[1])
    add(_clamp(dt.date(y, m, 18), y, m), "BRISKNET INTERNET", -59.99)
    add(_clamp(dt.date(y, m, 21), y, m), car_ins[0], -car_ins[1])
    for name, price in subs:
        add(_clamp(dt.date(y, m, 3 + len(name) % 20), y, m), name, -price)
    for _ in range(int(rng.randint(8, 12) * scale)):
        add(_day(rng, y, m), f"{rng.choice(GROCERY)} {rng.randint(100, 999)}", -_amt(rng, 18, 165))
    for _ in range(int(rng.randint(5, 8) * scale)):
        add(_day(rng, y, m), f"{rng.choice(FUEL)} {rng.randint(1000, 9999)}", -_amt(rng, 28, 74))
    for _ in range(int(rng.randint(22, 34) * food)):
        add(_day(rng, y, m), f"{rng.choice(FOOD)} {rng.randint(10, 99)}", -_amt(rng, 4.5, 38))
    for _ in range(int(rng.randint(6, 12) * online)):
        add(_day(rng, y, m), f"{rng.choice(ONLINE)} {card}", -_amt(rng, 9, 120))
    for _ in range(int(rng.randint(8, 16) * scale)):
        add(_day(rng, y, m), f"{rng.choice(MISC)} {rng.randint(10, 999)}", -_amt(rng, 1.5, 42))
    if rng.random() < 0.35:
        add(_day(rng, y, m), f"REFUND {rng.choice(ONLINE)}", _amt(rng, 9, 60))
    for _ in range(atm):
        add(_day(rng, y, m), f"ATM WITHDRAWAL {rng.choice(['BR 014', 'BR 031', 'NONBANK 77', 'BR 008'])}", -rng.choice([40, 60, 80, 100, 120, 200]))
    if rng.random() < 0.15:
        add(_day(rng, y, m), "NON-NETWORK ATM FEE", -3.00)
    if rng.random() < 0.1:
        add(_day(rng, y, m), "CORDER PHARMACY", -_amt(rng, 5, 45))
    for who, lo, hi, n in pocketwire:
        for _ in range(n):
            a = _amt(rng, lo, hi)
            add(_day(rng, y, m), f"POCKETWIRE {'FROM' if a > 0 else 'TO'} {who}", a)
    return rows


def _balance_fix(rows: list[dict], opening: float, floor: float, saver: str) -> list[dict]:
    """Where a month would run below ``floor``, the holder moves money in from savings first, as people do."""
    rows = sorted(rows, key=lambda r: (r["date"], -r["amount"]))
    out, bal = [], opening
    for r in rows:
        if bal + r["amount"] < floor:
            need = round((floor - (bal + r["amount"])) / 100 + 1) * 100 + 200
            out.append({"date": r["date"], "desc": saver, "amount": float(need)})
            bal += need
        out.append(r)
        bal = round(bal + r["amount"], 2)
    return out


# ---------------------------------------------------------------------------------------------------------------
# The eight accounts


def kell_rows_real() -> list[dict]:
    rng = random.Random(9101)
    planted = dc.kell_rows()
    rows = list(planted)
    for y, m in MONTHS:
        noise = personal_noise(rng, y, m, card="4471", food=1.3, online=1.2,
                               pocketwire=[("JALEN WEBB", -60, -15, 2), ("CODY KELL", -80, 40, 1)],
                               subs=SUBS[:3] + [("GRIDIRON FANTASY", 9.99)])
        if (y, m) < (2024, 1):  # 2024 rent, groceries and fuel are planted already; 2023 gets its own
            noise.append({"date": dt.date(y, m, 1), "desc": "LARKMONT APTS RENT 3C", "amount": -1295.00})
            pay = [d for d in _fridays(y, m) if (d - dt.date(2023, 1, 6)).days % 14 == 0]
            for d in pay:
                noise.append({"date": d, "desc": "BRIGHTWATER LOGISTICS PAYROLL", "amount": 1790.00 if y == 2023 and m < 7 else 1840.00})
            if (y, m) >= (2023, 10):
                noise.append({"date": dt.date(y, m, 1), "desc": "ACH RUIZ AUTO & TIRE BAY 4 RENT", "amount": -650.00})
        if (y, m) >= (2024, 7):  # after the planted months: unemployment, rent, the storage unit
            noise.append({"date": dt.date(y, m, 1), "desc": "LARKMONT APTS RENT 3C", "amount": -1350.00})
            noise.append({"date": dt.date(y, m, 2), "desc": "STOWELL SELF STORAGE U212", "amount": -139.00})
            for d in _fridays(y, m)[::2]:
                noise.append({"date": d, "desc": "MD LABOR UI BENEFIT", "amount": 430.00})
        if (y, m) == (2023, 8):
            noise.append({"date": dt.date(2023, 8, 11), "desc": "CARD DISPUTE CREDIT PARCELBAY", "amount": 89.99})
        if (y, m) == (2023, 11):
            noise.append({"date": dt.date(2023, 11, 17), "desc": "OVERDRAFT ITEM FEE", "amount": -34.00})
        rows += [r for r in noise if not _same_kind_as_planted(r)]
    return _balance_fix(rows, 2210.35 - 1800, 40.0, "TRANSFER FROM SAV 554480")


def _same_kind_as_planted(r: dict) -> bool:
    """Noise never makes a row that looks like a planted kind: no cash deposit near $10,000, no Pocketwire to Marsh or
    Okafor, no check from Penn, no second storage payment in a planted month."""
    d = r["desc"]
    return ("CASH DEPOSIT" in d) or ("LENA MARSH" in d) or ("DESMOND OKAFOR" in d) or ("PENN" in d)


def _fridays(y, m):
    return [dt.date(y, m, d) for d in range(1, calendar.monthrange(y, m)[1] + 1) if dt.date(y, m, d).weekday() == 4]


def shop_rows_real() -> list[dict]:
    rng = random.Random(9102)
    planted = dc.shop_rows()
    rows = list(planted)
    have = {(r["date"].year, r["date"].month) for r in planted}
    for y, m in MONTHS:
        add = lambda d, desc, a: rows.append({"date": d, "desc": desc, "amount": round(a, 2)})
        days = [dt.date(y, m, d) for d in range(1, calendar.monthrange(y, m)[1] + 1) if dt.date(y, m, d).weekday() < 6]
        for d in days:  # card batches every trading day, a cash deposit about weekly
            add(d, "CARD SETTLEMENT DAILY", _amt(rng, 180, 1450))
            add(d, "AMEX SETTLEMENT", _amt(rng, 40, 600)) if rng.random() < 0.6 else None
            for _ in range(rng.randint(1, 3)):
                add(d, f"POS {rng.choice(['DRUMMOND TIRE', 'CORBEL COUNTER', 'QUILLANS PRO DESK', 'HALVERING FRESH'])} {rng.randint(100, 999)}",
                    -_amt(rng, 8, 240))
            if d.weekday() == 0:
                add(d, "BRANCH DEPOSIT CASH", _amt(rng, 240, 1650))
        for _ in range(rng.randint(10, 16)):
            add(_day(rng, y, m), f"{rng.choice(['DRUMMOND TIRE SUPPLY', 'CORBEL AUTO PARTS', 'KESTLE LUBRICANTS', 'ARVANE PAINT SUPPLY'])} INV {rng.randint(20000, 89999)}",
                -_amt(rng, 85, 1900))
        for d in _fridays(y, m)[::2]:
            add(d, "PAYSTRIDE PAYROLL", -_amt(rng, 3100, 3600))
            add(d, "PAYSTRIDE TAX IMPOUND", -_amt(rng, 640, 780))
        add(_clamp(dt.date(y, m, 5), y, m), "CALDER MILL PROPERTIES RENT", -2850.00)
        add(_clamp(dt.date(y, m, 11), y, m), "CALDER GAS & ELECTRIC", -_amt(rng, 310, 690))
        add(_clamp(dt.date(y, m, 16), y, m), "FERROWTEL BUSINESS LINES", -184.30)
        add(_clamp(dt.date(y, m, 23), y, m), "SHOPTICKET SOFTWARE", -129.00)
        add(_clamp(dt.date(y, m, 27), y, m), "CARD PROCESSING FEES", -_amt(rng, 280, 520))
        for _ in range(rng.randint(5, 9)):
            add(_day(rng, y, m), f"{rng.choice(FUEL)} {rng.randint(1000, 9999)} TOW", -_amt(rng, 70, 190))
        for _ in range(rng.randint(3, 7)):
            add(_day(rng, y, m), f"ACH {rng.choice(['ELKMERE INS CLAIMS', 'ROADLINK MOTOR CLUB', 'HAVERLOCK CLAIM PMT'])}", _amt(rng, 95, 640))
        if (y, m) not in have:  # the planted months carry their own draws and rent; the rest get theirs
            add(dt.date(y, m, 15), "OWNER DRAW TO M RUIZ", -2500.00)
            add(_clamp(dt.date(y, m, 28), y, m), "OWNER DRAW TO M RUIZ", -2500.00)
            add(dt.date(y, m, 20), "ELKMERE INSURANCE TOW TRUCK", -312.00)
        if rng.random() < 0.3:
            add(_day(rng, y, m), "CHARGEBACK CARD SALE", -_amt(rng, 60, 380))
    return _balance_fix(rows, 14250.00, 1500.0, "TRANSFER FROM 0042-118851 RESERVE")


def mateo_rows_real() -> list[dict]:
    rng = random.Random(9103)
    planted = dc.mateo_rows()
    rows = list(planted)
    have = {(r["date"].year, r["date"].month) for r in planted}
    for y, m in MONTHS:
        noise = personal_noise(rng, y, m, card="8830", food=0.9, online=1.1,
                               pocketwire=[("INES RUIZ", -60, -20, 1)], phone=("FERROWTEL WIRELESS", 162.80),
                               car_ins=("ELKMERE INSURANCE AUTO", 188.00), subs=SUBS[:2] + [("KICKLINE SOCCER", 25.00)])
        noise += [{"date": _day(random.Random(y * 100 + m), y, m), "desc": "TINDLE KIDSWEAR", "amount": -_amt(rng, 20, 90)},
                  {"date": dt.date(y, m, 7), "desc": "PARROQUIA DONATION", "amount": -40.00}]
        if (y, m) not in have:
            noise += [{"date": dt.date(y, m, 15), "desc": "OWNER DRAW RUIZ AUTO & TIRE", "amount": 2500.00},
                      {"date": _clamp(dt.date(y, m, 28), y, m), "desc": "OWNER DRAW RUIZ AUTO & TIRE", "amount": 2500.00},
                      {"date": dt.date(y, m, 2), "desc": "ELKMERE HOME LENDING MORTGAGE", "amount": -1980.00}]
        rows += [r for r in noise if "QUILLAN" not in r["desc"] and "PENN" not in r["desc"]]
    return _balance_fix(rows, 6310.80 - 900, 150.0, "TRANSFER FROM SAV 118833")


def marsh_rows() -> list[dict]:
    rng = random.Random(9104)
    rows = []
    for y, m in MONTHS:
        rows += personal_noise(rng, y, m, card="7719", scale=1.1, food=0.8, online=0.8, rent=None,
                               phone=("FERROWTEL WIRELESS", 55.00), car_ins=("HAVERLOCK AUTO INS", 96.00),
                               subs=[("STREAMLOFT", 15.49), ("VERSEWELL PLUS", 4.99)], atm=1)
        for d in _fridays(y, m)[1::2]:
            rows.append({"date": d, "desc": "VANTOR SECURITY PAYROLL", "amount": 1188.40 if y == 2023 else 1224.10})
        rows.append({"date": _clamp(dt.date(y, m, 6), y, m), "desc": "HALLOWMERE CHAPEL TITHE", "amount": -60.00})
        rows.append({"date": _clamp(dt.date(y, m, 27), y, m), "desc": "POCKETWIRE ADD MONEY", "amount": -(412.50 if y == 2023 else 437.50)})
        if rng.random() < 0.5:
            rows.append({"date": _day(rng, y, m), "desc": "POCKETWIRE CASH OUT", "amount": _amt(rng, 40, 140)})
    # Kell's $500 arrives in her Pocketwire wallet; she moves each one to the bank days later, among her other cash-outs
    for _, night in dc.NIGHTS:
        rows.append({"date": night + dt.timedelta(days=4), "desc": "POCKETWIRE CASH OUT", "amount": 500.00})
    return _balance_fix(rows, 1840.22, 25.0, "TRANSFER FROM SAV 7722")


def marsh_wallet_rows() -> list[dict]:
    """Her Pocketwire wallet: Joan's rent splits every month, Kell's five payments among them."""
    rng = random.Random(9105)
    rows = []
    for y, m in MONTHS:
        amount = 412.50 if y == 2023 else 437.50
        rows.append({"date": _clamp(dt.date(y, m, 27), y, m), "desc": "ADD MONEY FROM OLD FERROW 7719", "amount": amount})
        rows.append({"date": _clamp(dt.date(y, m, 28), y, m) + dt.timedelta(days=0), "desc": "SENT TO JOAN MARSH RENT HALF", "amount": -amount})
        if m % 3 == 2:
            rows.append({"date": _clamp(dt.date(y, m, 10), y, m), "desc": "FROM JOAN MARSH LIGHTS BILL", "amount": _amt(rng, 55, 95)})
        for _ in range(rng.randint(1, 4)):
            who = rng.choice(["WANDA PELL", "ANDRE MARSH", "OTIS BRANNIGAN", "HALLOWMERE CHAPEL"])
            a = _amt(rng, 10, 60) * rng.choice([1, -1])
            rows.append({"date": _day(rng, y, m), "desc": f"{'FROM' if a > 0 else 'SENT TO'} {who}", "amount": a})
    for _, night in dc.NIGHTS:
        rows.append({"date": night + dt.timedelta(days=1), "desc": "FROM TRAVIS KELL", "amount": 500.00})
        rows.append({"date": night + dt.timedelta(days=4), "desc": "CASH OUT TO OLD FERROW 7719", "amount": -500.00})
    # her other cash-outs mirror the bank rows of the same name
    return _balance_fix(rows, 22.10, 0.0, "ADD MONEY FROM OLD FERROW 7719")


def brianna_rows() -> list[dict]:
    rng = random.Random(9106)
    rows = []
    for y, m in MONTHS:
        rows += personal_noise(rng, y, m, card="0938", food=1.1, online=1.8, rent=("HESSELY GARDENS APTS", 1180.00),
                               pocketwire=[("KAYLA COLE", -70, 70, 2), ("NIA OYELARAN", -40, -10, 1)],
                               subs=SUBS[:2] + [("GLOWCART BEAUTY BOX", 29.00)])
        for d in _fridays(y, m):
            rows.append({"date": d, "desc": "GLOSSMERE STUDIO PAYROLL", "amount": _amt(rng, 610, 880)})
        for _ in range(rng.randint(3, 6)):
            rows.append({"date": _day(rng, y, m), "desc": "CHAIRBOOK PAYOUT TIPS", "amount": _amt(rng, 40, 210)})
    return _balance_fix(rows, 940.00, 30.0, "TRANSFER FROM SAV 0941")


def okafor_rows() -> list[dict]:
    rng = random.Random(9107)
    rows = []
    for y, m in MONTHS:
        rows += personal_noise(rng, y, m, card="2093", food=0.9, online=1.0, rent=("PENNOCK ROW RENTALS", 1420.00),
                               pocketwire=[("TASHA BELLAMY", -150, -40, 2), ("FEMI OSHO", -50, 50, 1)],
                               subs=SUBS[:2] + [("GRIDIRON FANTASY", 9.99)])
        for d in _fridays(y, m):
            if (d - dt.date(2023, 1, 6)).days % 14 == 0:
                rows.append({"date": d, "desc": "BRIGHTWATER LOGISTICS PAYROLL", "amount": 1655.00 if y == 2023 else 1702.00})
        if (y, m) >= (2023, 9):  # the baby starts daycare
            rows.append({"date": _clamp(dt.date(y, m, 12), y, m), "desc": "PEBBLEFIELD DAYCARE", "amount": -240.00})
            rows.append({"date": _day(rng, y, m), "desc": "DIAPERDOOR SUBSCRIPTION", "amount": -48.99})
    # Kell's $1,200 by Pocketwire, two days after each night, moved to the bank the day after
    for _, night in dc.NIGHTS:
        rows.append({"date": night + dt.timedelta(days=3), "desc": "POCKETWIRE TRANSFER IN", "amount": 1200.00})
    return _balance_fix(rows, 610.45, 25.0, "TRANSFER FROM SAV 2097")


def penn_rows_real() -> list[dict]:
    rng = random.Random(9108)
    rows = list(dc.penn_rows())
    used_checks = {n for _, n, _ in dc.PENN_CHECKS}
    check = 1001
    for y, m in MONTHS:
        for d in [dt.date(y, m, k) for k in range(1, calendar.monthrange(y, m)[1] + 1) if dt.date(y, m, k).weekday() != 6]:
            if rng.random() < 0.8:
                rows.append({"date": d, "desc": "CARD SALES BATCH", "amount": _amt(rng, 60, 780)})
        for _ in range(rng.randint(40, 60)):
            rows.append({"date": _day(rng, y, m), "desc": f"{rng.choice(['SHIPQUILL LABELS', 'PENNYWICK DOLLAR', 'WEXMOOR FUEL', 'PAGEWELL OFFICE', 'BRISKNET'])} {rng.randint(10, 99)}",
                         "amount": -_amt(rng, 4, 95)})
        for _ in range(rng.randint(4, 8)):
            rows.append({"date": _day(rng, y, m), "desc": "BENCHYARD MARKETPLACE PAYOUT", "amount": _amt(rng, 140, 1300)})
        for _ in range(rng.randint(3, 6)):
            while check in used_checks:
                check += 1
            payee = rng.choice(["ESTATE LOT HOLLINS AUCTION", "R TEAGUE TOOL LOT", "PAWN ROW WHOLESALE", "D MERCER LOT", "TRADE-IN PURCHASE"])
            rows.append({"date": _day(rng, y, m), "desc": f"CHECK {check} {payee}", "amount": -_amt(rng, 80, 1400)})
            check += 1
        if (y, m) != (2024, 4):
            rows.append({"date": dt.date(y, m, 1), "desc": "TESSALY PROPERTIES RENT", "amount": -2100.00})
        rows.append({"date": _clamp(dt.date(y, m, 15), y, m), "desc": "CALDER GAS & ELECTRIC", "amount": -_amt(rng, 140, 260)})
        rows.append({"date": _clamp(dt.date(y, m, 25), y, m), "desc": "OWNER DRAW G PENN", "amount": -_amt(rng, 5200, 7400)})
        rows.append({"date": _clamp(dt.date(y, m, 20), y, m), "desc": "BENCHYARD SELLER FEES", "amount": -_amt(rng, 60, 240)})
        for _ in range(rng.randint(2, 5)):
            rows.append({"date": _day(rng, y, m), "desc": f"CARD SALE {rng.choice(['WALK-IN', 'J OKONJO', 'T FARR', 'B LISTER', 'WALK-IN'])}",
                         "amount": _amt(rng, 25, 320)})
    return _balance_fix(rows, 7420.00 - 2500, 400.0, "TRANSFER FROM SAV 5518-020940")


ACCOUNTS = {
    "kell": dict(holder="TRAVIS KELL", account="7730-554471", bank="Kestrel Point Bank", opening=2210.35 - 1800, rows=kell_rows_real),
    "shop": dict(holder="RUIZ AUTO & TIRE LLC", account="0042-118847", bank="Larkfield Tradesmen Credit Union", opening=14250.00,
                 rows=shop_rows_real),
    "mateo": dict(holder="MATEO RUIZ", account="0042-118830", bank="Larkfield Tradesmen Credit Union", opening=6310.80 - 900,
                  rows=mateo_rows_real),
    "marsh": dict(holder="LENA MARSH", account="3301-447719", bank="Old Ferrow Savings Bank", opening=1840.22, rows=marsh_rows),
    "marsh-pocketwire": dict(holder="LENA MARSH", account="PW-88213067", bank="Pocketwire Wallet Services", opening=22.10,
                             rows=marsh_wallet_rows),
    "brianna": dict(holder="BRIANNA COLE", account="7730-610938", bank="Kestrel Point Bank", opening=940.00, rows=brianna_rows),
    "okafor": dict(holder="DESMOND OKAFOR", account="0042-202093", bank="Larkfield Tradesmen Credit Union", opening=610.45,
                   rows=okafor_rows),
}
# Months that arrive as scans (a photocopied production): skewed, with reading noise; never a planted-trap month.
SCANNED = {("shop", 2023, 2), ("shop", 2023, 9), ("mateo", 2023, 4), ("marsh", 2023, 6), ("marsh", 2024, 1),
           ("okafor", 2023, 11), ("brianna", 2023, 3), ("kell", 2023, 5)}


def write_scan(pdf_path: Path, seed: str) -> bool:
    """Re-render a text statement as a skewed greyscale scan (one JPEG per page, the banner as the only text)."""
    try:
        import fitz  # PyMuPDF renders the page as a reader would see the paper
        from PIL import Image, ImageFilter
    except ImportError:  # pragma: no cover
        return False
    rng = random.Random(seed)
    doc = fitz.open(pdf_path)
    images = []
    for page in doc:
        pix = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY)
        img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        img = img.rotate(rng.uniform(-1.4, 1.4), fillcolor=250, expand=False, resample=Image.BICUBIC)
        noise = Image.effect_noise(img.size, rng.uniform(14, 26))
        img = Image.blend(img, noise, 0.08).filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.7)))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=rng.randint(45, 65))
        images.append((buf.getvalue(), img.width, img.height))
    doc.close()
    streams = [(f"q 612 0 0 818 0 0 cm /Im1 Do Q\nBT /F1 7 Tf 1 0 0 1 30 832 Tm ({fb._pdf_text(BANNER)}) Tj ET").encode("cp1252")
               for _ in images]
    dc._pdf(pdf_path, streams, images=images)
    return True


def write_statements(out: Path) -> dict:
    info = {}
    for key, acc in ACCOUNTS.items():
        rows, balance, files, scans = acc["rows"](), acc["opening"], [], 0
        for y, m in MONTHS:
            month = dc._month_rows(rows, y, m)
            printed, opening = [], balance
            for r in month:
                balance = round(balance + r["amount"], 2)
                printed.append({"Date": r["date"].strftime("%m/%d/%Y"), "Description": r["desc"],
                                "Amount": f"{r['amount']:.2f}", "Balance": f"{balance:.2f}"})
            first = dt.date(y, m, 1)
            last = dt.date(y, m, calendar.monthrange(y, m)[1])
            path = out / "statements" / key / f"{key}-{y}-{m:02d}.pdf"
            path.parent.mkdir(parents=True, exist_ok=True)
            opts = dict(opening=opening, start=first, end=last, holder=acc["holder"], account=acc["account"],
                        bank=acc["bank"], page_mark=BANNER, paginate=True, title_case=False)
            if key == "kell" and (y, m) == (2024, 3):
                opts["split_amounts"] = (dc.MISREAD_AMOUNT,)
            if key == "kell" and (y, m) == (2024, 5):
                opts["omit_pages"] = (2,)
            fb.write_statement_pdf(printed, path, **opts)
            if (key, y, m) in SCANNED and write_scan(path, f"{key}{y}{m}"):
                scans += 1
            files.append(str(path.relative_to(out)))
            if key == "kell" and (y, m) == (2024, 4):
                dup = out / "statements" / "state-exhibits" / "states-exhibit-14-kell-april-2024.pdf"
                dup.parent.mkdir(parents=True, exist_ok=True)
                fb.write_statement_pdf(printed, dup, **dict(opts, page_mark=BANNER + "   STATE'S EXHIBIT 14"))
                files.append(str(dup.relative_to(out)))
        info[key] = {"files": files, "rows": len(rows), "closing": balance, "scans": scans}
    path = out / "statements" / "penn" / "penn-used-tools-old-ferrow-2024.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    balance = 7420.00 - 2500
    prow = sorted(penn_rows_real(), key=lambda r: (r["date"], -r["amount"]))
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([BANNER])
        w.writerow(["Old Ferrow Savings Bank", "PENN'S USED TOOLS LLC", "Account 5518-020931"])
        w.writerow(["Date", "Description", "Amount", "Balance"])
        for r in prow:
            balance = round(balance + r["amount"], 2)
            w.writerow([r["date"].strftime("%m/%d/%Y"), r["desc"], f"{r['amount']:.2f}", f"{balance:.2f}"])
    info["penn"] = {"files": [str(path.relative_to(out))], "rows": len(prow), "closing": balance}
    fund = out / "statements" / "rosa" / "rosa-fondos-2024-05.pdf"
    info["rosa"] = dict(dc.write_fund_statement(fund), files=[str(fund.relative_to(out))])
    return info
