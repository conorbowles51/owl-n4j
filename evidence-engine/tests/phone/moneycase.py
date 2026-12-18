"""The money case at the size of a real one: power of attorney over Edith Varga (synthetic), January 2024 to December
2025.

Every name, bank, address and number is invented; every page carries the synthetic banner. The 2025 ledger is the
known-answer scenario of fraudplan/scenario2/make_scenario.py, ported line for line with the same seed, so every row
the field test's answers rest on is unchanged: a24 (28,200.00 in 21 transfers from her checking to Dale, 600.00 in 2
of them before the power of attorney), a25 (40,000.00 into the joint account, still hers), a26 (10,800.00 in 28 cash
withdrawals in Hadley). Around it: 2024 history for her accounts and Dale's (no transfer to Dale, no Hadley cash, no
joint-account move), Dale's savings and card, ordinary spending in 2025 that touches no answer, the care-home file,
medical and benefits letters, two interview transcripts, Dale's phone and noise.

    python moneycase.py OUT        (needs PyMuPDF: the statements are HTML laid out by its Story engine)
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import random
import sys
import zlib
from datetime import date, timedelta
from pathlib import Path

try:
    from . import demo_case as dc
    from . import fixture_builder as fb
    from . import realcase_docs as rd
    from . import realcase_main as rm
    from . import realcase_text as rt
except ImportError:  # pragma: no cover
    import demo_case as dc
    import fixture_builder as fb
    import realcase_docs as rd
    import realcase_main as rm
    import realcase_text as rt

BANNER = dc.BANNER
MONTHS = [(2024, m) for m in range(1, 13)] + [(2025, m) for m in range(1, 13)]
POA = date(2025, 3, 14)
MOVE = date(2025, 6, 1)
EDITH_HOME = "27 Linden Row, Riverbend, PA 17000"
DALE_HOME = "9 Foundry Lane, Hadley, PA 17090"


def money(c: int) -> str:
    return f"{abs(c) / 100:,.2f}"


def biz_day(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def family(tag) -> str:
    return (tag or "").split("-")[0]


# ---------------------------------------------------------------------------------------------------------------
# Accounts and the ledger

ACCOUNTS = {
    "ECHK": dict(bank="Riverbend Savings Bank (synthetic)", holder="Edith Varga (synthetic)", address=EDITH_HOME,
                 number="4410 2093 0451", kind="Personal checking", file="riverbend-0451-varga-checking"),
    "ESAV": dict(bank="Riverbend Savings Bank (synthetic)", holder="Edith Varga (synthetic)", address=EDITH_HOME,
                 number="4410 2093 0457", kind="Personal savings", file="riverbend-0457-varga-savings"),
    "DALE": dict(bank="Tallowmere Federal Credit Union (synthetic)", holder="Dale Prentiss (synthetic)", address=DALE_HOME,
                 number="6602 7714 8812", kind="Personal checking", file="tallowmere-8812-prentiss"),
    "JOINT": dict(bank="Tallowmere Federal Credit Union (synthetic)",
                  holder="Edith Varga (synthetic) and Dale Prentiss (synthetic)", address=DALE_HOME,
                  number="6602 7714 8840", kind="Joint checking", months=[(2025, m) for m in range(7, 13)],
                  file="tallowmere-8840-joint"),
    "DSAV": dict(bank="Tallowmere Federal Credit Union (synthetic)", holder="Dale Prentiss (synthetic)", address=DALE_HOME,
                 number="6602 7714 8815", kind="Share savings", file="tallowmere-8815-prentiss-savings"),
    "DVISA": dict(bank="Tallowmere Federal Credit Union (synthetic)", holder="Dale Prentiss (synthetic)", address=DALE_HOME,
                  number="XXXX XXXX XXXX 3307", kind="Visa credit card", file="tallowmere-visa-3307-prentiss", card=True),
}
# The 2025 openings are the scenario's; each 2024 opening is set so that 2024 closes on it.
OPENING_2025 = {"ECHK": 9_412_36, "ESAV": 148_250_17, "DALE": 3_284_10, "JOINT": 0}

SCHEMES = {
    "P1": "transfers to the agent beyond the agreed pay",
    "P1in": "transfers to the agent (arrival in his account)",
    "P2": "cash withdrawn near the agent's home after the owner moved into care",
    "P3": "the owner's debit card used for the agent's spending",
    "P4": "the agent's own bills paid from the owner's account",
    "P5move": "savings moved into a joint account the agent controls (still the owner's money)",
    "P5": "money taken out of the joint account for the agent",
    "P5in": "joint-account money arriving in the agent's account",
    "P6": "the owner's checks deposited by the agent",
    "P6in": "the owner's checks arriving in the agent's account",
}
HONEST = {
    "Q1": "honest: agreed pay for the agent under the care agreement (400.00 a month from April); same wording as P1",
    "Q1in": "honest: agreed pay arriving in the agent's account",
    "Q2": "honest: reimbursement of the care-home deposit the agent paid from his own account",
    "Q2in": "honest: reimbursement arriving",
    "Q2out": "honest: the agent pays the owner's care-home deposit from his own account",
    "Q3": "honest: monthly care-home fee from June (large, regular)",
    "Q4": "honest: birthday and Christmas checks of 250.00, the owner's habit before the power of attorney",
    "Q5": "honest: property tax and home insurance (large, irregular)",
    "Q6": "honest: the owner's own small cash withdrawals at her home ATM before she moved",
    "Q7": "honest: the owner's own IRA distribution (a large one-off deposit)",
    "Q8": "honest: the owner's care fee paid once from the joint account",
    "Q9": "honest: transfers from savings to checking to cover care fees",
    "Q10": "honest: the owner's own gifts to her nephew before the power of attorney existed",
    "Q11": "honest: the agent's own pay and his own living costs",
    "X1": "sign, not money taken: the owner's care fee returned unpaid for lack of funds, then paid with a late fee",
    "L": "lifestyle: the agent's own spending rises after the money starts",
}


class Ledger:
    def __init__(self):
        self.rows = {k: [] for k in ACCOUNTS}
        self.notes: dict[str, str] = {}

    def months(self, acct):
        return ACCOUNTS[acct].get("months", MONTHS)

    def add(self, acct, d, desc, cents, tag=None, note=None):
        assert cents != 0 and (d.year, d.month) in self.months(acct), (acct, d, desc)
        r = dict(account=acct, date=d.isoformat(), description=desc, amount_cents=cents, tag=tag)
        self.rows[acct].append(r)
        if tag and note:
            self.notes[tag] = note
        return r

    def key_entries(self):
        out = []
        for acct, rs in self.rows.items():
            for r in rs:
                f = family(r.get("tag"))
                if f in SCHEMES or f in HONEST:
                    out.append(dict(id=r["tag"], family=f, kind="scheme" if f in SCHEMES else "honest",
                                    scheme=SCHEMES.get(f) or HONEST.get(f), account=acct, date=r["date"],
                                    description=r["description"], amount_cents=r["amount_cents"],
                                    note=self.notes.get(r["tag"], "")))
        return out


def plant_2025(lg: Ledger) -> None:
    """fraudplan/scenario2/make_scenario.py, line for line: the same seed and the same calls in the same order."""
    YEAR = 2025
    rng = random.Random(20251214)
    add = lg.add
    for m in range(1, 13):
        add("ECHK", biz_day(date(YEAR, m, 1)), "ACH CREDIT LINDEN COUNTY TEACHERS PENSION", 1_860_00)
        add("ECHK", date(YEAR, m, 3), "SSA TREAS 310 XXSOC SEC", 2_140_00)
        add("ECHK", biz_day(date(YEAR, m, 8)), "ONLINE PMT ST ANSELM PARISH", -100_00)
        add("ECHK", biz_day(date(YEAR, m, 14)), "ACH DEBIT RIVERBEND GAS AND ELECTRIC", -rng.randint(118_00, 214_00))
        add("ECHK", biz_day(date(YEAR, m, 17)), "ACH DEBIT KESTREL TELECOM", -64_99)
        add("ECHK", biz_day(date(YEAR, m, 2)), "ACH DEBIT HEARTHSTONE HEALTH INS PREMIUM", -286_40)
        if m < 6:
            for _ in range(4):
                add("ECHK", date(YEAR, m, rng.randint(2, 27)), "DEBIT CARD HOLLIS GROCERY RIVERBEND", -rng.randint(41_00, 112_00))
            for _ in range(2):
                add("ECHK", date(YEAR, m, rng.randint(2, 27)), "DEBIT CARD RIVERBEND PHARMACY", -rng.randint(12_00, 61_00))
            add("ECHK", date(YEAR, m, rng.randint(5, 25)), "DEBIT CARD SHEARS AND CURLS RIVERBEND", -42_00)
            for i in range(2):
                add("ECHK", date(YEAR, m, 6 + 14 * i), "ATM WITHDRAWAL RIVERBEND MAIN ST", -rng.choice((60_00, 80_00, 100_00)),
                    tag=f"Q6-{m}-{i}")
    add("ECHK", date(YEAR, 2, 14), "ACH DEBIT HOLLOWAY MUTUAL HOME INS", -1_128_00, tag="Q5-ins")
    add("ECHK", date(YEAR, 4, 15), "ONLINE PMT LINDEN COUNTY TAX COLLECTOR", -3_412_18, tag="Q5-tax-1")
    add("ECHK", date(YEAR, 9, 15), "ONLINE PMT LINDEN COUNTY TAX COLLECTOR", -3_412_18, tag="Q5-tax-2")
    add("ECHK", date(YEAR, 12, 10), "ACH CREDIT HALCYON IRA DISTRIBUTION", 9_200_00, tag="Q7-ira")
    add("ECHK", date(YEAR, 1, 24), "ONLINE TRANSFER TO D PRENTISS XXXX8812", -300_00, tag="Q10-1")
    add("DALE", date(YEAR, 1, 24), "ONLINE TRANSFER FROM E VARGA XXXX0451", 300_00, tag="Q10in-1")
    add("ECHK", date(YEAR, 2, 21), "ONLINE TRANSFER TO D PRENTISS XXXX8812", -300_00, tag="Q10-2")
    add("DALE", date(YEAR, 2, 21), "ONLINE TRANSFER FROM E VARGA XXXX0451", 300_00, tag="Q10in-2")
    for no, d, amt, fam in CHECKS_2025:
        if fam == "P6":
            add("DALE", d - timedelta(days=1), "MOBILE DEPOSIT", amt, tag=f"P6in-{no}", note="Same money as the check; count once.")
            add("ECHK", d, f"CHECK {no}", -amt, tag=f"P6-{no}",
                note="Payee is on the check image only; equal mobile deposit in the agent's account the day before.")
        else:
            add("ECHK", d, f"CHECK {no}", -amt, tag=f"{fam}-{no}" if fam else None,
                note="Same amount as her birthday checks before the power of attorney." if fam == "Q4" else None)
    for m in range(6, 13):
        if m in (9, 11):
            continue
        add("ECHK", biz_day(date(YEAR, m, 5)), "ACH DEBIT WILLOWMERE CARE RESIDENCE", -6_850_00, tag=f"Q3-{m}")
    for m, amt in ((6, 6_000_00), (7, 7_500_00), (8, 7_500_00), (9, 7_000_00), (10, 12_500_00), (12, 4_000_00)):
        add("ESAV", biz_day(date(YEAR, m, 2)), "TRANSFER TO CHECKING XXXX0451", -amt, tag=f"Q9-sav-{m}")
        add("ECHK", biz_day(date(YEAR, m, 2)), "TRANSFER FROM SAVINGS XXXX0457", amt, tag=f"Q9-chk-{m}")
    add("ECHK", date(YEAR, 11, 5), "RETURNED ITEM FEE ACH WILLOWMERE CARE RESIDENCE NSF", -35_00, tag="X1-fee",
        note="The care fee was presented and returned for lack of funds.")
    add("ESAV", date(YEAR, 11, 10), "TRANSFER TO CHECKING XXXX0451", -8_000_00, tag="Q9-sav-11")
    add("ECHK", date(YEAR, 11, 10), "TRANSFER FROM SAVINGS XXXX0457", 8_000_00, tag="Q9-chk-11")
    add("ECHK", date(YEAR, 11, 12), "ACH DEBIT WILLOWMERE CARE RESIDENCE INCL LATE FEE", -7_000_00, tag="X1-late",
        note="6,850.00 fee plus a 150.00 late fee.")
    for m in range(1, 13):
        add("ESAV", date(YEAR, m, 28), "INTEREST PAID", rng.randint(38_00, 62_00) if m < 7 else rng.randint(22_00, 36_00))
    for m in range(4, 13):
        d = biz_day(date(YEAR, m, 1))
        add("ECHK", d, "ONLINE TRANSFER TO D PRENTISS XXXX8812", -400_00, tag=f"Q1-{m}", note="Agreed pay under the written care agreement.")
        add("DALE", d, "ONLINE TRANSFER FROM E VARGA XXXX0451", 400_00, tag=f"Q1in-{m}")
    for m, dd, amt in P1:
        d = date(YEAR, m, dd)
        add("ECHK", d, "ONLINE TRANSFER TO D PRENTISS XXXX8812", -amt, tag=f"P1-{m}", note="Beyond the agreed pay; no gift authority covers it.")
        add("DALE", d, "ONLINE TRANSFER FROM E VARGA XXXX0451", amt, tag=f"P1in-{m}", note="Same money arriving; count once.")
    add("DALE", date(YEAR, 5, 30), "ACH DEBIT WILLOWMERE CARE RESIDENCE DEPOSIT", -2_000_00, tag="Q2out-1")
    add("ECHK", date(YEAR, 6, 3), "ONLINE TRANSFER TO D PRENTISS XXXX8812", -2_000_00, tag="Q2-1", note="Repays the deposit he paid on 30 May.")
    add("DALE", date(YEAR, 6, 3), "ONLINE TRANSFER FROM E VARGA XXXX0451", 2_000_00, tag="Q2in-1")
    d, i = date(YEAR, 6, 6), 0
    while d.year == YEAR and d.month <= 12:
        add("ECHK", d, "ATM WITHDRAWAL TALLOWMERE FCU HADLEY 07", -rng.choice((300_00, 400_00, 500_00)), tag=f"P2-{i}",
            note="She lives in care in Riverbend from 1 June; the ATM is in Hadley, near the agent.")
        i += 1
        d += timedelta(days=rng.choice((7, 7, 8, 9)))
        if d >= date(YEAR, 12, 29):
            break
    for j, (m, dd, amt) in enumerate(((7, 11, 600_00), (8, 22, 450_00), (10, 3, 700_00), (11, 14, 500_00), (12, 5, 650_00))):
        add("DALE", date(YEAR, m, dd), "CASH DEPOSIT HADLEY BRANCH", amt, tag=f"L-cash-{j}",
            note="Cash into the agent's account; cannot be tied to particular withdrawals.")
    for i, (m, dd, desc, amt) in enumerate(P3):
        add("ECHK", date(YEAR, m, dd), desc, -amt, tag=f"P3-{i}", note="Merchant in the agent's town; the owner is in care and makes no purchases.")
    for m in range(1, 13):
        d = biz_day(date(YEAR, m, 22))
        acct = "DALE" if m < 5 else "ECHK"
        add(acct, d, "ONLINE PMT TALLOWMERE FCU AUTO LOAN 8830", -612_40, tag=None if acct == "DALE" else f"P4-loan-{m}",
            note=None if acct == "DALE" else "His car loan; paid from his own account January to April.")
        d = biz_day(date(YEAR, m, 11))
        acct = "DALE" if m < 4 else "ECHK"
        add(acct, d, "ACH DEBIT HADLEY MUNICIPAL WATER", -rng.randint(68_00, 96_00), tag=None if acct == "DALE" else f"P4-water-{m}",
            note=None if acct == "DALE" else "Water bill for his house in Hadley; paid from his own account January to March.")
    add("ESAV", date(YEAR, 7, 8), "TRANSFER TO TALLOWMERE FCU XXXX8840", -40_000_00, tag="P5move-out",
        note="Still the owner's money once it lands; what leaves the joint account for the agent is what is taken.")
    add("JOINT", date(YEAR, 7, 8), "TRANSFER FROM RIVERBEND SAVINGS BANK", 40_000_00, tag="P5move-in", note="Same money; count once.")
    for m, dd, amt in ((7, 10, 6_000_00), (8, 4, 5_000_00), (9, 2, 4_500_00), (10, 6, 3_500_00), (11, 3, 2_500_00)):
        add("JOINT", date(YEAR, m, dd), "ONLINE TRANSFER TO CHK XXXX8812", -amt, tag=f"P5-xfer-{m}")
        add("DALE", date(YEAR, m, dd), "ONLINE TRANSFER FROM CHK XXXX8840", amt, tag=f"P5in-{m}", note="Same money arriving; count once.")
    add("JOINT", date(YEAR, 8, 22), "ACH DEBIT HADLEY MOTORS VEHICLE PURCHASE", -9_800_00, tag="P5-car", note="Vehicle for the agent.")
    add("JOINT", date(YEAR, 9, 5), "ACH DEBIT WILLOWMERE CARE RESIDENCE", -6_850_00, tag="Q8-care")
    for m in range(7, 13):
        add("JOINT", date(YEAR, m, 28), "MONTHLY SERVICE FEE", -5_00)
    d = date(YEAR, 1, 10)
    while d.year == YEAR:
        add("DALE", d, "ACH CREDIT HADLEY SCHOOL DIST PAYROLL", 1_982_36, tag=f"Q11-pay-{d.month}-{d.day}")
        d += timedelta(days=14)
    for m in range(1, 13):
        add("DALE", biz_day(date(YEAR, m, 1)), "ZELLE TO R QUINLAN RENT", -1_150_00)
        for _ in range(4):
            add("DALE", date(YEAR, m, rng.randint(2, 27)), "DEBIT CARD PANTRYWAY HADLEY", -rng.randint(38_00, 140_00))
        for _ in range(2):
            add("DALE", date(YEAR, m, rng.randint(2, 27)), "DEBIT CARD TANKWELL FUEL HADLEY", -rng.randint(30_00, 62_00))
        add("DALE", biz_day(date(YEAR, m, 18)), "ACH DEBIT KESTREL TELECOM", -89_99)
        add("DALE", biz_day(date(YEAR, m, 25)), "ONLINE PMT TALLOWMERE FCU VISA",
            -(rng.randint(180_00, 420_00) if m < 6 else rng.randint(650_00, 1_400_00)), tag=None if m < 6 else f"L-visa-{m}")
    for i, (m, dd, desc, amt) in enumerate(((8, 16, "DEBIT CARD BRIGHTLINE ELECTRONICS", 2_149_00), (9, 13, "DEBIT CARD SUNCOAST RESORTS", 3_420_00),
                                             (10, 11, "DEBIT CARD HARBORMOOR JEWELERS", 1_275_00), (11, 29, "DEBIT CARD SUMMIT OUTFITTERS HADLEY", 640_00))):
        add("DALE", date(YEAR, m, dd), desc, -amt, tag=f"L-buy-{i}")
    for m in (8, 10, 12):
        add("DALE", date(YEAR, m, 27), "ONLINE TRANSFER TO TALLOWMERE FCU SAVINGS XXXX8815", -4_000_00, tag=f"L-save-{m}")


CHECKS_2025 = [(2203, date(2025, 2, 4), 250_00, "Q4"), (2204, date(2025, 2, 19), 250_00, "Q4"), (2205, date(2025, 3, 3), 250_00, "Q4"),
               (2206, date(2025, 4, 9), 180_00, None), (2207, date(2025, 5, 12), 95_00, None), (2208, date(2025, 5, 20), 320_00, None),
               (2209, date(2025, 6, 4), 460_00, None), (2210, date(2025, 6, 11), 95_00, None), (2211, date(2025, 7, 2), 140_00, None),
               (2212, date(2025, 7, 15), 2_400_00, "P6"), (2213, date(2025, 8, 6), 75_00, None), (2214, date(2025, 8, 26), 210_00, None),
               (2216, date(2025, 9, 9), 130_00, None), (2217, date(2025, 9, 30), 88_00, None), (2219, date(2025, 10, 14), 165_00, None),
               (2221, date(2025, 10, 7), 3_100_00, "P6"), (2223, date(2025, 11, 18), 60_00, None),
               (2228, date(2025, 12, 15), 250_00, "Q4"), (2229, date(2025, 12, 15), 250_00, "Q4"), (2230, date(2025, 12, 16), 250_00, "Q4")]
P1 = [(4, 18, 1_500_00), (5, 16, 2_000_00), (6, 20, 2_500_00), (7, 18, 2_500_00), (8, 15, 3_000_00), (9, 19, 2_500_00),
      (10, 17, 3_000_00), (11, 21, 2_000_00), (12, 19, 3_000_00)]
P3 = [(6, 14, "DEBIT CARD PIXELFORGE GAMES ONLINE", 69_99), (7, 5, "DEBIT CARD IRONCLAD FITNESS HADLEY", 49_00),
      (7, 12, "DEBIT CARD HADLEY AUTO PARTS", 212_45), (7, 26, "DEBIT CARD BREWHOUSE NINE HADLEY", 86_40),
      (8, 5, "DEBIT CARD IRONCLAD FITNESS HADLEY", 49_00), (8, 9, "DEBIT CARD SUMMIT OUTFITTERS HADLEY", 389_99),
      (8, 30, "DEBIT CARD BREWHOUSE NINE HADLEY", 112_75), (9, 5, "DEBIT CARD IRONCLAD FITNESS HADLEY", 49_00),
      (9, 20, "DEBIT CARD PIXELFORGE GAMES ONLINE", 59_99), (10, 6, "DEBIT CARD IRONCLAD FITNESS HADLEY", 49_00),
      (10, 25, "DEBIT CARD HADLEY AUTO PARTS", 87_30), (11, 5, "DEBIT CARD IRONCLAD FITNESS HADLEY", 49_00),
      (11, 22, "DEBIT CARD BREWHOUSE NINE HADLEY", 64_20), (12, 5, "DEBIT CARD IRONCLAD FITNESS HADLEY", 49_00)]

# Edith's own merchants in Riverbend; Dale's in Hadley. None is a merchant the schemes use.
EDITH_SHOPS = [("DEBIT CARD HOLLIS GROCERY RIVERBEND", 18_00, 74_00), ("DEBIT CARD RIVERBEND PHARMACY", 8_00, 45_00),
               ("DEBIT CARD LINDEN ROW BAKERY", 4_50, 16_00), ("DEBIT CARD MAPLECROFT HARDWARE", 6_00, 38_00),
               ("DEBIT CARD ST ANSELM THRIFT SHOP", 3_00, 22_00), ("DEBIT CARD QUILLBY'S DINER RIVERBEND", 9_00, 24_00),
               ("DEBIT CARD RIVERBEND POST OFFICE", 1_80, 14_00), ("DEBIT CARD PETTIBONE FLORIST", 12_00, 35_00)]
DALE_SHOPS = [("DEBIT CARD PANTRYWAY HADLEY", 12_00, 66_00), ("DEBIT CARD TANKWELL FUEL HADLEY", 22_00, 58_00),
              ("DEBIT CARD TAMSWORTH COFFEE", 3_25, 9_80), ("DEBIT CARD GORTON SUBS", 8_50, 17_40),
              ("DEBIT CARD THRIFTWELL DOLLAR HADLEY", 2_00, 19_00), ("DEBIT CARD FOUNDRY TAVERN", 14_00, 48_00),
              ("DEBIT CARD PARCELBAY", 9_00, 64_00), ("DEBIT CARD TOLLIVER HARDWARE", 6_00, 52_00),
              ("DEBIT CARD ORRIN PHARMACY HADLEY", 5_00, 28_00)]
VISA_SHOPS = [("FOUNDRY TAVERN HADLEY", 18_00, 72_00), ("PARCELBAY MKTPLACE", 11_00, 89_00), ("DASHPLATE*ORDER", 16_00, 41_00),
              ("MARLOWE CINEMA 6", 12_00, 34_00), ("TANKWELL FUEL HADLEY", 25_00, 61_00), ("TUNESMITH MUSIC", 10_99, 10_99),
              ("PINWICK LANES", 22_00, 64_00), ("BRACKWELL GRILL HADLEY", 24_00, 88_00), ("PIXELMOOR GAMES", 9_99, 69_99),
              ("TAMSWORTH COFFEE", 3_25, 9_80), ("APPSTALL", 99, 4_99), ("HADLEY PARKING METERS", 1_50, 6_00),
              ("TAMSWORTH COFFEE", 3_25, 9_80), ("GORTON SUBS", 8_50, 17_40), ("APPSTALL", 99, 4_99)]


def history(lg: Ledger) -> None:
    """2024 for every account, and ordinary 2025 spending the scenario left out. Nothing here is a transfer to Dale,
    cash in Hadley from her account or a joint-account move."""
    r = random.Random(2024_0314)
    add = lg.add
    # Edith, 2024: the same income and bills as 2025, slightly smaller pension and social security
    check_no = 2150
    for m in range(1, 13):
        y = 2024
        add("ECHK", biz_day(date(y, m, 1)), "ACH CREDIT LINDEN COUNTY TEACHERS PENSION", 1_832_00)
        add("ECHK", date(y, m, 3), "SSA TREAS 310 XXSOC SEC", 2_086_00)
        add("ECHK", biz_day(date(y, m, 8)), "ONLINE PMT ST ANSELM PARISH", -100_00)
        add("ECHK", biz_day(date(y, m, 14)), "ACH DEBIT RIVERBEND GAS AND ELECTRIC", -r.randint(112_00, 221_00))
        add("ECHK", biz_day(date(y, m, 17)), "ACH DEBIT KESTREL TELECOM", -62_99)
        add("ECHK", biz_day(date(y, m, 2)), "ACH DEBIT HEARTHSTONE HEALTH INS PREMIUM", -271_80)
        add("ECHK", biz_day(date(y, m, 20)), "ACH DEBIT RIVERBEND CABLE AND NEWS", -48_75)
        for i in range(2):
            add("ECHK", date(y, m, 6 + 14 * i), "ATM WITHDRAWAL RIVERBEND MAIN ST", -r.choice((60_00, 80_00, 100_00)))
        for _ in range(r.randint(22, 30)):
            desc, lo, hi = r.choice(EDITH_SHOPS)
            add("ECHK", date(y, m, r.randint(1, 28)), desc, -r.randint(lo, hi))
        for _ in range(r.randint(1, 3)):
            check_no += 1
            add("ECHK", date(y, m, r.randint(3, 27)), f"CHECK {check_no}", -r.choice((25_00, 40_00, 60_00, 75_00, 120_00, 180_00)))
        if m % 3 == 1:
            add("ECHK", biz_day(date(y, m, 24)), "ACH DEBIT RIVERBEND WATER AND SEWER", -r.randint(88_00, 131_00))
        add("ESAV", date(y, m, 28), "INTEREST PAID", r.randint(41_00, 66_00))
        if m < 12:  # what is left of her income each month goes to savings
            add("ECHK", date(y, m, 26), "TRANSFER TO SAVINGS XXXX0457", -1_500_00)
            add("ESAV", date(y, m, 26), "TRANSFER FROM CHECKING XXXX0451", 1_500_00)
    for d in (date(2024, 2, 5), date(2024, 2, 20), date(2024, 3, 4), date(2024, 12, 13), date(2024, 12, 13), date(2024, 12, 16)):
        check_no += 1
        add("ECHK", d, f"CHECK {check_no}", -250_00)  # her birthday and Christmas checks, the habit the gift clause looks back to
    add("ECHK", date(2024, 2, 14), "ACH DEBIT HOLLOWAY MUTUAL HOME INS", -1_084_00)
    add("ECHK", date(2024, 4, 15), "ONLINE PMT LINDEN COUNTY TAX COLLECTOR", -3_318_40)
    add("ECHK", date(2024, 9, 16), "ONLINE PMT LINDEN COUNTY TAX COLLECTOR", -3_318_40)
    add("ECHK", date(2024, 8, 12), "DEBIT CARD LINDELL OPTICAL", -286_00)
    add("ECHK", date(2024, 10, 3), "ACH DEBIT SLATEBROOK ROOFING", -2_450_00)
    add("ESAV", date(2024, 10, 1), "TRANSFER TO CHECKING XXXX0451", -3_000_00)
    add("ECHK", date(2024, 10, 1), "TRANSFER FROM SAVINGS XXXX0457", 3_000_00)
    add("ECHK", date(2024, 12, 9), "ACH CREDIT HALCYON IRA DISTRIBUTION", 8_600_00)
    add("ESAV", date(2024, 12, 11), "TRANSFER FROM CHECKING XXXX0451", 6_000_00)
    add("ECHK", date(2024, 12, 11), "TRANSFER TO SAVINGS XXXX0457", -6_000_00)
    # Edith, 2025: the rest of her own small spending while she still lived at home, met by one move from savings
    add("ESAV", date(2025, 1, 6), "TRANSFER TO CHECKING XXXX0451", -2_000_00)
    add("ECHK", date(2025, 1, 6), "TRANSFER FROM SAVINGS XXXX0457", 2_000_00)
    for m in range(1, 6):
        for _ in range(r.randint(10, 14)):
            desc, lo, hi = r.choice(EDITH_SHOPS[2:])
            add("ECHK", date(2025, m, r.randint(1, 28)), desc, -r.randint(lo, hi))
        add("ECHK", biz_day(date(2025, m, 20)), "ACH DEBIT RIVERBEND CABLE AND NEWS", -49_95)
    for m in (1, 4):  # the house stands empty from June; the account at the water company closes with the move
        add("ECHK", biz_day(date(2025, m, 24)), "ACH DEBIT RIVERBEND WATER AND SEWER", -r.randint(41_00, 96_00))

    # Dale, 2024 and 2025: an ordinary working life
    d = date(2024, 1, 12)
    while d.year == 2024:
        add("DALE", d, "ACH CREDIT HADLEY SCHOOL DIST PAYROLL", 1_918_44)
        d += timedelta(days=14)
    for y, m in MONTHS:
        n = r.randint(48, 62) if (y, m) < (2025, 6) else r.randint(52, 70)
        for _ in range(n):
            desc, lo, hi = r.choice(DALE_SHOPS)
            add("DALE", date(y, m, r.randint(1, 28)), desc, -r.randint(lo, hi))
        if y == 2024:
            add("DALE", biz_day(date(y, m, 1)), "ZELLE TO R QUINLAN RENT", -1_150_00)
            add("DALE", biz_day(date(y, m, 18)), "ACH DEBIT KESTREL TELECOM", -84_99)
            add("DALE", biz_day(date(y, m, 22)), "ONLINE PMT TALLOWMERE FCU AUTO LOAN 8830", -612_40)
            add("DALE", biz_day(date(y, m, 11)), "ACH DEBIT HADLEY MUNICIPAL WATER", -r.randint(64_00, 92_00))
            add("DALE", biz_day(date(y, m, 25)), "ONLINE PMT TALLOWMERE FCU VISA", -r.randint(190_00, 410_00))
        add("DALE", date(y, m, 9), "DEBIT CARD STREAMLOFT", -15_49)
        if (y, m) < (2025, 6):
            add("DALE", biz_day(date(y, m, 5)), "DEBIT CARD IRONCLAD FITNESS HADLEY", -49_00)
        save = 650_00 if y == 2024 else 100_00  # he put more by in 2024
        add("DALE", date(y, m, 26), "ONLINE TRANSFER TO TALLOWMERE FCU SAVINGS XXXX8815", -save)
        add("DSAV", date(y, m, 26), "ONLINE TRANSFER FROM CHK XXXX8812", save)
        add("DSAV", date(y, m, 28), "DIVIDEND", r.randint(3_00, 9_00) if y == 2024 else r.randint(6_00, 24_00))
        if r.random() < 0.35:
            add("DALE", date(y, m, r.randint(3, 25)), "ZELLE FROM M PRENTISS", r.choice((40_00, 60_00, 75_00)))
        if r.random() < 0.3:
            add("DALE", date(y, m, r.randint(3, 25)), "ZELLE TO J ALDRIDGE", -r.choice((20_00, 35_00, 50_00, 85_00)))
    add("DALE", date(2024, 4, 19), "IRS TREAS 310 TAX REF", 1_126_00)
    add("DALE", date(2025, 4, 22), "IRS TREAS 310 TAX REF", 984_00)
    add("DSAV", date(2024, 6, 14), "WITHDRAWAL TRANSFER TO CHK XXXX8812", -600_00)
    add("DALE", date(2024, 6, 14), "ONLINE TRANSFER FROM SAVINGS XXXX8815", 600_00)
    for m in (8, 10, 12):  # the scenario's three 4,000.00 moves arrive in his savings
        add("DSAV", date(2025, m, 27), "ONLINE TRANSFER FROM CHK XXXX8812", 4_000_00)


def visa(lg: Ledger) -> dict:
    """Dale's card: charges each month; each payment is the 'ONLINE PMT TALLOWMERE FCU VISA' line of his checking."""
    r = random.Random(3307)
    pays = {}
    for row in lg.rows["DALE"]:
        if row["description"] == "ONLINE PMT TALLOWMERE FCU VISA":
            pays[row["date"]] = -row["amount_cents"]
    for d, amt in sorted(pays.items()):
        lg.add("DVISA", date.fromisoformat(d), "PAYMENT RECEIVED THANK YOU", amt)
    owed = 742_18
    for y, m in MONTHS:
        paid = sum(a for d, a in pays.items() if d.startswith(f"{y}-{m:02d}"))
        target = paid + r.randint(-60_00, 60_00)
        spent = 0
        while spent < target:
            desc, lo, hi = r.choice(VISA_SHOPS)
            amt = r.randint(lo, hi)
            lg.add("DVISA", date(y, m, r.randint(1, 28)), desc, -amt)
            spent += amt
        owed += spent - paid
    return {"opening_owed": 742_18}


def balances(lg: Ledger) -> list[dict]:
    """Monthly statements; each 2024 opening makes 2024 close on the scenario's 2025 opening."""
    stmts = []
    for acct, meta in ACCOUNTS.items():
        rs = sorted(lg.rows[acct], key=lambda r: (r["date"], -r["amount_cents"]))
        if acct in OPENING_2025:
            bal = OPENING_2025[acct] - sum(r["amount_cents"] for r in rs if r["date"] < "2025-01-01")
        elif acct == "DSAV":
            bal = 2_315_40
        else:
            bal = -742_18  # the card: what he owes, as a negative balance
        for y, m in meta.get("months", MONTHS):
            month = [r for r in rs if r["date"].startswith(f"{y}-{m:02d}")]
            opening = bal
            for r in month:
                bal += r["amount_cents"]
                r["balance_cents"] = bal
                assert bal >= 0 or acct == "DVISA", (acct, r)
            stmts.append(dict(account=acct, year=y, month=m, opening_cents=opening, closing_cents=bal, rows=month,
                              **{k: v for k, v in meta.items() if k not in ("months",)}))
    for acct in OPENING_2025:
        if acct == "JOINT":
            continue
        dec = [s for s in stmts if s["account"] == acct and (s["year"], s["month"]) == (2024, 12)][0]
        assert dec["closing_cents"] == OPENING_2025[acct], (acct, dec["closing_cents"])
    for s in stmts:  # from June 2025 her statements go to the agent's address
        if s["account"] in ("ECHK", "ESAV") and (s["year"], s["month"]) >= (2025, 6):
            s["address"] = f"c/o Dale Prentiss, {DALE_HOME}"
    return stmts


def build_ledger() -> tuple[Ledger, list[dict]]:
    lg = Ledger()
    plant_2025(lg)
    history(lg)
    visa(lg)
    return lg, balances(lg)


# ---------------------------------------------------------------------------------------------------------------
# Statements as PDFs: the scenario's HTML layout, laid out by PyMuPDF's Story engine, banner on every page

CSS = ("body{font-family:sans-serif;font-size:9px} td,th{padding:2px 5px;border-bottom:1px solid #ccc;text-align:left}"
       " .n{text-align:right} table{border-collapse:collapse;width:100%} h2{font-size:14px}")


def _tables(head: str, rows: list[str], per: int = 20) -> str:
    """One table per 20 rows, each with its header: the Story engine never has to split a table across pages."""
    return "".join(f"<table>{head}{''.join(rows[i:i + per])}</table>" for i in range(0, len(rows), per))


def statement_html(s: dict) -> str:
    y, m = s["year"], s["month"]
    last = calendar.monthrange(y, m)[1]
    mname = calendar.month_name[m]
    if s.get("card"):
        charges = -sum(r["amount_cents"] for r in s["rows"] if r["amount_cents"] < 0)
        pays = sum(r["amount_cents"] for r in s["rows"] if r["amount_cents"] > 0)
        tr = _tables("<tr><th>Date</th><th>Description</th><th class=n>Purchases</th><th class=n>Payments</th></tr>",
                     [f"<tr><td>{date.fromisoformat(r['date']).strftime('%m/%d/%Y')}</td><td>{r['description']}</td>"
                      f"<td class=n>{money(r['amount_cents']) if r['amount_cents'] < 0 else ''}</td>"
                      f"<td class=n>{money(r['amount_cents']) if r['amount_cents'] > 0 else ''}</td></tr>" for r in s["rows"]])
        due = date(y, m, last) + timedelta(days=25)
        return (f"<html><head><style>{CSS}</style></head><body><h2>{s['bank']}</h2><p>{s['kind']} statement<br>"
                f"Cardholder: {s['holder']}<br>{s['address']}<br>Card number: {s['number']}<br>"
                f"Statement period: {mname} 1, {y} to {mname} {last}, {y}<br>Currency: USD</p>"
                f"<p>Previous balance: {money(-s['opening_cents'])}<br>Payments and credits: {money(pays)}<br>"
                f"Purchases: {money(charges)}<br>New balance: {money(-s['closing_cents'])}<br>"
                f"Minimum payment due: {money(min(-s['closing_cents'], max(35_00, -s['closing_cents'] // 50)))} by {due:%m/%d/%Y}</p>"
                f"{tr}"
                f"<p>New balance: {money(-s['closing_cents'])}</p></body></html>")
    tr = _tables("<tr><th>Date</th><th>Description</th><th class=n>Withdrawals</th><th class=n>Deposits</th><th class=n>Balance</th></tr>",
                 [f"<tr><td>{date.fromisoformat(r['date']).strftime('%m/%d/%Y')}</td><td>{r['description']}</td>"
                  f"<td class=n>{money(r['amount_cents']) if r['amount_cents'] < 0 else ''}</td>"
                  f"<td class=n>{money(r['amount_cents']) if r['amount_cents'] > 0 else ''}</td>"
                  f"<td class=n>{money(r['balance_cents'])}</td></tr>" for r in s["rows"]])
    credits = sum(r["amount_cents"] for r in s["rows"] if r["amount_cents"] > 0)
    debits = -sum(r["amount_cents"] for r in s["rows"] if r["amount_cents"] < 0)
    label = "Account holders" if " and " in s["holder"] else "Account holder"
    return (f"<html><head><style>{CSS}</style></head><body><h2>{s['bank']}</h2><p>{s['kind']} statement<br>"
            f"{label}: {s['holder']}<br>{s['address']}<br>Account number: {s['number']}<br>"
            f"Statement period: {mname} 1, {y} to {mname} {last}, {y}<br>Currency: USD</p>"
            f"<p>Opening balance: {money(s['opening_cents'])}<br>Total deposits and credits: {money(credits)}<br>"
            f"Total withdrawals and debits: {money(debits)}<br>Closing balance: {money(s['closing_cents'])}</p>"
            f"{tr}<p>Closing balance: {money(s['closing_cents'])}</p></body></html>")


def render_html(html: str, path: Path) -> int:
    import fitz
    path.parent.mkdir(parents=True, exist_ok=True)
    story = fitz.Story(html=html)
    tmp = path.with_suffix(".tmp.pdf")
    writer = fitz.DocumentWriter(str(tmp))
    page_rect, where = fitz.paper_rect("letter"), fitz.Rect(36, 44, 576, 756)
    more = True
    while more:
        dev = writer.begin_page(page_rect)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    doc = fitz.open(str(tmp))
    n = len(doc)
    for i, page in enumerate(doc):
        page.insert_htmlbox(fitz.Rect(36, 18, 460, 34), f"<p style='font-family:sans-serif;font-size:7px'>{BANNER}</p>")
        page.insert_htmlbox(fitz.Rect(480, 18, 576, 34), f"<p style='font-family:sans-serif;font-size:7px;text-align:right'>Page {i + 1} of {n}</p>")
    doc.set_metadata({"title": path.stem, "subject": BANNER, "keywords": "SYNTHETIC", "creator": "moneycase.py"})
    doc.save(str(path), garbage=3, deflate=True)
    doc.close()
    tmp.unlink()
    return n



def write_statements(out: Path, stmts: list[dict]) -> dict:
    info = {}
    for s in stmts:
        name = f"{s['file']}-{s['year']}-{s['month']:02d}.pdf"
        render_html(statement_html(s), out / "statements" / s["account"].lower() / name)
        row = info.setdefault(s["account"], {"files": [], "rows": 0})
        row["files"].append(f"statements/{s['account'].lower()}/{name}")
        row["rows"] += len(s["rows"])
    return info


# ---------------------------------------------------------------------------------------------------------------
# Documents. The planted ones keep every sentence the old case's keys quote, on the same page.

def _doc(title: str, pages: list[list[str]]) -> rd.Doc:
    d = rd.Doc(title)
    for i, paras in enumerate(pages):
        if i:
            d.br()
        for p in paras:
            d.p(p)
    return d


def _write(out: Path, rel: str, doc: rd.Doc) -> int:
    path = out / "documents" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    return rd.write_pdf(path, doc)


POWERS = [
    "Real property. To sell, lease, mortgage, maintain and insure any real property I own, including my home at 27 Linden Row.",
    "Banking. To open, close and operate accounts in my name with any bank or credit union, to make deposits and withdrawals, to sign checks and to receive statements.",
    "Investments and retirement. To deal with my retirement accounts, including taking required distributions, and to change no beneficiary.",
    "Government benefits. To apply for, receive and manage benefits from Social Security, Medicare and any pension plan.",
    "Health care costs. To pay for my care, including residential care, from my own funds.",
    "Taxes. To prepare, sign and file my tax returns and to deal with any tax authority.",
    "Records. To keep my money separate from the agent's own, and to keep a full record of every receipt and payment made for me.",
    "Compensation. The agent may be paid reasonable compensation for services only under a written agreement signed by me.",
]


def planted_documents(out: Path, stated: list[dict], stated_total: float) -> dict:
    made = {}
    made["varga-power-of-attorney.pdf"] = _write(out, "legal/varga-power-of-attorney.pdf", _doc("Durable power of attorney (synthetic)", [
        ["Principal: Edith Varga (synthetic), 27 Linden Row, Riverbend, PA",
         "Agent: Dale Prentiss (synthetic)",
         "Signed and effective 14 March 2025",
         "",
         "NOTICE. The purpose of this power of attorney is to give the person you designate (your agent) broad powers to handle your property. This power of attorney does not give the agent the power to make health care decisions for you.",
         "I, Edith Varga, of Linden County, Pennsylvania, appoint my nephew Dale Prentiss, of 9 Foundry Lane, Hadley, Pennsylvania, as my agent. This power of attorney is durable: it is not affected by my later incapacity.",
         "If Dale Prentiss cannot act, I appoint my sister Marion Prentiss as successor agent."],
        ["Gifts",
         "The agent may make gifts only of the kind and size the principal made in the year before this instrument.",
         "The agent may make no gift to himself.",
         "",
         "Powers granted",
         *[f"{i + 1}. {p}" for i, p in enumerate(POWERS)]],
        ["Duties of the agent",
         "The agent shall act in good faith, within the scope of authority granted, and in the principal's best interest; shall keep the principal's property separate from the agent's own; and shall keep a full record of all receipts, disbursements and transactions made on the principal's behalf.",
         "The agent shall not use the principal's property for the agent's own benefit except as this instrument or a written agreement signed by the principal allows.",
         "",
         "Accounts held jointly",
         "The agent shall not create or change rights of survivorship, or add the agent's own name to any account of the principal, without the principal's written consent given after this instrument is signed."],
        ["Signed by the principal on 14 March 2025 at Riverbend, Pennsylvania.",
         "Edith Varga (synthetic)",
         "",
         "Witnesses: Agnes Whitlow (synthetic), 31 Linden Row, Riverbend. Ruth Okonkwo-Bell (synthetic), 5 Chapel Street, Riverbend.",
         "",
         "Acknowledgment before a notary. Commonwealth of Pennsylvania, County of Linden. On 14 March 2025, before me, the undersigned notary, personally appeared Edith Varga, known to me, who acknowledged that she signed this instrument as her free act.",
         "Notary public: Harlan Pruett (synthetic), commission no. SYN-4471-20 (synthetic)."],
        ["Agent's acknowledgment",
         "I, Dale Prentiss, have read the attached power of attorney and am the person identified as the agent for the principal. I acknowledge that when I act as agent I shall act in good faith, act only within the scope of authority granted, keep the principal's property separate from my own, and keep a full and accurate record of all actions, receipts and disbursements on behalf of the principal.",
         "Dale Prentiss (synthetic), 14 March 2025"],
    ]))
    made["varga-care-agreement.pdf"] = _write(out, "legal/varga-care-agreement.pdf", _doc("Care agreement (synthetic)", [
        ["Between Edith Varga (synthetic) and Dale Prentiss (synthetic)",
         "Signed 28 March 2025",
         "",
         "1. Edith Varga lives at 27 Linden Row, Riverbend. Dale Prentiss is her nephew and her agent under a power of attorney signed on 14 March 2025.",
         "2. This agreement records the help Dale Prentiss gives and what he is paid for it."],
        ["Pay",
         "Edith Varga will pay Dale Prentiss $400.00 a month for care visits and errands, from April 2025.",
         "No other payment to him is agreed.",
         "",
         "Services",
         "Two visits a week; driving to medical appointments; shopping; paying household bills from her own account; keeping her papers in order.",
         "Expenses",
         "Expenses he pays for her from his own money are repaid from her account against a receipt."],
        ["Records",
         "Dale Prentiss keeps a notebook of visits and of every payment he makes for her, with receipts, and shows it to her on request.",
         "Ending",
         "Either may end this agreement by one month's notice in writing.",
         "",
         "Signed: Edith Varga (synthetic)    Dale Prentiss (synthetic)    28 March 2025"],
    ]))
    made["varga-care-home-admission.pdf"] = _write(out, "care-home/varga-care-home-admission.pdf", _doc("Willowmere Care Residence (synthetic)", [
        ["Admission letter",
         "Resident: Edith Varga (synthetic), formerly of 27 Linden Row, Riverbend, PA",
         "Admitted: 1 June 2025",
         "Room 14, long-term care"],
        ["Fees",
         "The monthly fee is billed to the resident's account by direct debit from June 2025.",
         "Contact for the resident's affairs: Dale Prentiss (synthetic), holder of her power of attorney.",
         "",
         "What the fee covers",
         "Room, meals, laundry, personal care, medication administration, activities and the weekly visit of the residence physician."],
        ["Not covered",
         "Hairdressing, podiatry, outside appointments, transport other than the residence bus, and personal shopping. These are charged at cost or paid from the resident's personal allowance."],
    ]))
    made["willowmere-letter-to-attorney-in-fact.pdf"] = _write(out, "care-home/willowmere-letter-to-attorney-in-fact.pdf", _doc(
        "Willowmere Care Residence (synthetic)", [ADMISSION_1, ADMISSION_2]))
    made["willowmere-manager-interview-note.pdf"] = _write(out, "interviews/willowmere-manager-interview-note.pdf", _doc(
        "Interview note (synthetic)", [INTERVIEW_NOTE]))
    made["hadley-motors-bill-of-sale.pdf"] = _write(out, "property/hadley-motors-bill-of-sale.pdf", _doc(
        "Hadley Motors (synthetic)", [BILL_OF_SALE]))
    doc = rd.Doc("Schedule of loss (synthetic): Edith Varga")
    doc.table(["", "Line", "Stated"], [[f"{l['line']}.", l["text"], f"{l['stated']:,.2f}"] for l in stated] + [["", "Total stated", f"{stated_total:,.2f}"]],
              [3, 80, 12])
    made["varga-schedule-of-loss.pdf"] = _write(out, "legal/varga-schedule-of-loss.pdf", doc)
    return made


ADMISSION_1 = ["410 Orchard Hill Road, Riverbend, PA 17001", "", "20 May 2025", "",
               "Dale Prentiss (synthetic), attorney-in-fact for Edith Varga (synthetic)", "9 Foundry Lane, Hadley, PA 17090", "",
               "Admission of Edith Varga", "", "Dear Mr Prentiss,", "",
               "We confirm that Edith Varga will be admitted to Willowmere Care Residence on 1 June 2025, to a long-term room.", "",
               "The monthly fee is $6,850.00, due on the 5th of each month by direct debit from Mrs Varga's own checking account at Riverbend Savings Bank (synthetic), account ending 0451.",
               "", "A deposit of $2,000.00 is due before admission.", "", "Residence office"]
ADMISSION_2 = ["Residents' money", "",
               "Each resident may keep a personal allowance of up to $50.00 a month for hair appointments and small items. The residence office holds the allowance in cash.",
               "", "Residents do not keep bank cards or checkbooks in the residence. Mrs Varga's bank card and checkbook are to stay with her attorney-in-fact.",
               "", "Bank statements and letters for the resident may be sent to the residence, and we hand them to her."]
INTERVIEW_NOTE = [
    "Interviewee: Beatrix Ellery (synthetic), manager, Willowmere Care Residence", "Date: 14 January 2026",
    "Place: Willowmere Care Residence, Riverbend, PA", "Taken by: the case investigator", "",
    "1. Mrs Varga came to us on 1 June 2025. Her nephew Dale Prentiss arranged it and told us he had her power of attorney, signed in March, before she came to us.",
    "", "2. Her bank statements came to the residence in June and July 2025, and we gave them to her. After July none came. In August Mr Prentiss told the office that the bank now sends her post to his address, 9 Foundry Lane, Hadley.",
    "", "3. In October Mrs Varga asked me why she had no statements. She said she had agreed to pay Dale $400 a month for his help, and nothing more.",
    "", "4. Mrs Varga told me she had never heard of a joint account with Dale.",
    "", "5. The November fee came back unpaid on 5 November 2025 and was paid on 12 November with a late fee. Mr Prentiss said it was a bank error."]
BILL_OF_SALE = ["1200 Canal Street, Hadley, PA 17090", "", "BILL OF SALE No. HM-25-0822", "Date: 22 August 2025", "",
                "Buyer: Dale Prentiss (synthetic), 9 Foundry Lane, Hadley, PA 17090", "",
                "Vehicle: 2019 pickup truck, crew cab, blue", "VIN: SYN0TEST000082219 (synthetic)", "Plate: SYN-4471 (synthetic)",
                "Odometer: 61,240 miles", "", "Price: $9,800.00",
                "Paid in full: ACH from Tallowmere Federal Credit Union (synthetic), checking account ending 8840, 22 August 2025", "",
                "Title to be issued in the name of the buyer only: Dale Prentiss."]


def stated_loss(lg: Ledger) -> tuple[list[dict], float, dict]:
    """The scenario's schedule of loss, computed as make_scenario.py computes it."""
    entries = lg.key_entries()
    neg = lambda fam: -sum(e["amount_cents"] for e in entries if e["family"] == fam)
    c = lambda x: round(x / 100, 2)
    stated = [
        dict(line="a", text="Transfers from Ms Varga's checking to Dale Prentiss, Jan-Dec 2025", stated=c(neg("P1") + neg("Q1") + neg("Q2") + neg("Q10"))),
        dict(line="b", text="Savings moved to the joint account, 8 Jul 2025", stated=40_000.00),
        dict(line="c", text="Transfers from the joint account to Dale Prentiss, Jul-Nov 2025", stated=c(neg("P5") - 9_800_00)),
        dict(line="d", text="Vehicle bought from the joint account, Aug 2025", stated=9_800.00),
        dict(line="e", text="ATM withdrawals in Hadley, Jun-Dec 2025", stated=c(neg("P2"))),
        dict(line="f", text="Dale Prentiss's car loan and water bills paid from her account", stated=c(neg("P4"))),
        dict(line="g", text="Checks 2212 and 2221", stated=c(neg("P6"))),
        dict(line="h", text="Checks 2228, 2229 and 2230, Dec 2025", stated=750.00),
    ]
    total = round(sum(x["stated"] for x in stated), 2)
    answers = {"a24": {"amount": c(neg("P1") + neg("Q1") + neg("Q2") + neg("Q10")),
                       "count": sum(1 for e in entries if e["account"] == "ECHK" and e["family"] in ("P1", "Q1", "Q2", "Q10")),
                       "before_power_of_attorney": c(neg("Q10"))},
               "a25": {"moved_to_joint": 40_000.00},
               "a26": {"amount": c(neg("P2")), "count": sum(1 for e in entries if e["family"] == "P2")}}
    return stated, total, answers


# The ordinary paper of an 86-year-old's life and her nephew's: each amount is the one her statements carry.
def paper(out: Path, lg: Ledger) -> dict:
    r = random.Random(4410)
    made = 0
    ech = lg.rows["ECHK"]

    def amounts(desc):
        return [(date.fromisoformat(x["date"]), -x["amount_cents"]) for x in ech if x["description"] == desc]

    for d, amt in amounts("ACH DEBIT RIVERBEND GAS AND ELECTRIC"):
        kwh = int(amt / 100 / 0.163)
        doc = _doc("Riverbend Gas and Electric (synthetic): monthly bill", [[
            "Customer: Edith Varga (synthetic)", f"Service address: {EDITH_HOME}", f"Account: RGE-{1100245 + d.year:07d}",
            f"Bill date: {(d - timedelta(days=16)):%d %B %Y}", f"Amount due: ${amt / 100:,.2f}, paid by automatic debit on {d:%d %B %Y}", "",
            f"Electric use this period: {kwh} kWh. Gas use: {r.randint(8, 90)} therms.",
            "Compare your use: " + r.choice(["about the same as last year.", "lower than last year.", "higher than last year, mostly heating."]),
            "Budget billing is available. Call the number on the back of this bill."]])
        made += bool(_write(out, f"household/rge-bill-{d:%Y-%m}.pdf", doc))
    for d, amt in amounts("ACH DEBIT KESTREL TELECOM"):
        doc = _doc("Kestrel Telecom (synthetic): your bill", [[
            "Edith Varga (synthetic)", f"Line: 717-555-0183 (synthetic)", f"Bill date: {(d - timedelta(days=12)):%d %B %Y}",
            f"Total: ${amt / 100:,.2f}, paid by automatic debit on {d:%d %B %Y}", "",
            "Home phone with unlimited local calls, voicemail and caller ID. Long distance: " + r.choice(["none this month.", "2 calls.", "1 call.", "4 calls."])]])
        made += bool(_write(out, f"household/kestrel-bill-{d:%Y-%m}.pdf", doc))
    for year, amt, prem in ((2024, 2_086_00, 174_70), (2025, 2_140_00, 185_00)):
        doc = _doc(f"Social Security Administration (synthetic notice): your benefit for {year}", [[
            "Edith Varga (synthetic)", EDITH_HOME, f"December {year - 1}", "",
            f"Beginning January {year}, your monthly Social Security benefit after the Medicare premium is ${amt / 100:,.2f}.",
            f"Your Medicare Part B premium of ${prem / 100:,.2f} is taken from your benefit each month.",
            "The benefit is paid on the 3rd of each month to your account at Riverbend Savings Bank (synthetic) ending 0451.",
            "This notice is a synthetic document made for testing."]])
        made += bool(_write(out, f"benefits/ssa-benefit-notice-{year}.pdf", doc))
        pension = 1_832_00 if year == 2024 else 1_860_00
        doc = _doc(f"Linden County Teachers' Retirement Fund (synthetic): annual statement {year}", [[
            "Member: Edith Varga (synthetic), retired 1999, 31 years of service", f"Monthly pension from January {year}: ${pension / 100:,.2f}",
            "Cost-of-living increase applied: " + ("1.5%" if year == 2025 else "1.2%"),
            "Paid by direct deposit on the first business day of each month.", "Survivor benefit: none elected."]])
        made += bool(_write(out, f"benefits/teachers-pension-statement-{year}.pdf", doc))
        ira = 8_600_00 if year == 2024 else 9_200_00
        doc = _doc(f"Halcyon Retirement Services (synthetic): required distribution {year}", [[
            "IRA owner: Edith Varga (synthetic)", f"Required minimum distribution for {year}: ${ira / 100:,.2f}",
            f"Paid to checking ending 0451 in December {year}.", "Federal tax withheld: none (election on file).",
            "Account value 31 December " + str(year - 1) + f": ${r.randint(180_000, 196_000):,}.00"]])
        made += bool(_write(out, f"benefits/halcyon-ira-distribution-{year}.pdf", doc))
        prem_ins = 271_80 if year == 2024 else 286_40
        doc = _doc(f"Hearthstone Health (synthetic): Medicare supplement renewal {year}", [[
            "Insured: Edith Varga (synthetic)", f"Plan G supplement. Monthly premium from January {year}: ${prem_ins / 100:,.2f}",
            "Paid by automatic debit on the 2nd business day of each month."]])
        made += bool(_write(out, f"benefits/hearthstone-renewal-{year}.pdf", doc))
    for year, tax, ins in ((2024, 3_318_40, 1_084_00), (2025, 3_412_18, 1_128_00)):
        doc = _doc(f"Linden County Tax Collector (synthetic): {year} real estate tax", [[
            f"Property: {EDITH_HOME}", "Owner: Edith Varga (synthetic)", f"Assessed value: ${r.randint(141, 149)},{r.randint(100, 999)}",
            f"Installment 1, due 15 April {year}: ${tax / 100:,.2f}", f"Installment 2, due 15 September {year}: ${tax / 100:,.2f}"]])
        made += bool(_write(out, f"household/linden-county-tax-{year}.pdf", doc))
        doc = _doc(f"Holloway Mutual (synthetic): homeowner's policy renewal {year}", [[
            f"Insured: Edith Varga (synthetic), {EDITH_HOME}", f"Annual premium ${ins / 100:,.2f}, debited 14 February {year}.",
            "Dwelling cover: $212,000. Personal property: $60,000. Liability: $300,000." +
            (" Vacancy: tell us if the home will be empty for more than 60 days." if year == 2025 else "")]])
        made += bool(_write(out, f"household/holloway-renewal-{year}.pdf", doc))
    letters = [
        ("medical/pellowe-family-practice-2024-03-11.pdf", "Pellowe Family Practice (synthetic): annual review", [
            "Patient: Edith Varga (synthetic), born 1939", "Seen 11 March 2024 by Dr N. Feld (synthetic).",
            "Blood pressure controlled on current medicine. Mild arthritis of both knees. Lives alone, independent, drives in town by day.",
            "Memory: she reports misplacing things; short test normal for age. Review in a year."]),
        ("medical/pellowe-family-practice-2025-02-24.pdf", "Pellowe Family Practice (synthetic): memory review", [
            "Patient: Edith Varga (synthetic)", "Seen 24 February 2025 with her nephew, Dale Prentiss.",
            "Short test lower than last year. She has stopped driving. Recent fall at home, no fracture.",
            "Advised: put a power of attorney in place while she can decide for herself; consider more help at home.",
            "In my opinion she understands her affairs and can make decisions about them today."]),
        ("medical/linden-memory-clinic-2025-04-30.pdf", "Linden Memory Clinic (synthetic): assessment", [
            "Patient: Edith Varga (synthetic). Referred by Dr N. Feld.", "Seen 30 April 2025.",
            "Findings consistent with mild cognitive impairment. Second fall in March. Lives alone; not safe at home at night.",
            "Recommendation: residential care. She agrees, and prefers somewhere near her church in Riverbend."]),
        ("medical/riverbend-pharmacy-summary-2025.pdf", "Riverbend Pharmacy (synthetic): medicines summary for Willowmere", [
            "Edith Varga (synthetic): amlodipine 5 mg once daily; donepezil 5 mg at night; paracetamol as needed.",
            "Transferred to Willowmere Care Residence's pharmacy on 1 June 2025."]),
        ("care-home/willowmere-fee-schedule-2025.pdf", "Willowmere Care Residence (synthetic): fees 2025", [
            "Long-term room: $6,850.00 a month, due on the 5th.", "Deposit: $2,000.00, held until the room is given up.",
            "Late payment fee: $150.00.", "Hairdresser: $21.00. Podiatry: $35.00. Outside escort: $28.00 an hour."]),
        ("care-home/willowmere-returned-payment-2025-11-06.pdf", "Willowmere Care Residence (synthetic): returned payment", [
            "6 November 2025", "To: Dale Prentiss (synthetic), attorney-in-fact for Edith Varga", "",
            "The direct debit of $6,850.00 for November was returned unpaid by Riverbend Savings Bank on 5 November 2025.",
            "Please arrange payment by 12 November. A late payment fee of $150.00 applies.", "Residence office"]),
        ("care-home/willowmere-care-plan-2025-06.pdf", "Willowmere Care Residence (synthetic): care plan", [
            "Resident: Edith Varga (synthetic), room 14. Plan agreed 4 June 2025, review every 3 months.",
            "Mobility: walks with a frame; two falls before admission. Meals: dining room; soft diet not needed.",
            "Memory: oriented to place; forgets recent events; enjoys the choir and the Thursday bus to church.",
            "Money: no cards or checkbook in the residence; personal allowance held by the office."]),
        ("dale/hadley-school-district-pay-2025-03.pdf", "Hadley School District (synthetic): pay advice", [
            "Employee: Dale Prentiss (synthetic), facilities technician, Hadley Middle School",
            "Pay date 14 March 2025. Gross $2,604.17. Net $1,982.36 to Tallowmere FCU ending 8812."]),
        ("dale/hadley-school-district-pay-2024-09.pdf", "Hadley School District (synthetic): pay advice", [
            "Employee: Dale Prentiss (synthetic), facilities technician", "Pay date 6 September 2024. Gross $2,520.83. Net $1,918.44."]),
        ("dale/quinlan-lease-2024.pdf", "Residential lease (synthetic)", [
            "Landlord: R. Quinlan (synthetic). Tenant: Dale Prentiss (synthetic).", f"Premises: {DALE_HOME}.",
            "Rent: $1,150.00 a month, due on the 1st, by transfer.", "Term: 1 August 2023 to 31 July 2025, then month to month."]),
        ("dale/tallowmere-auto-loan-2025.pdf", "Tallowmere Federal Credit Union (synthetic): auto loan 8830", [
            "Borrower: Dale Prentiss (synthetic)", "Vehicle: 2017 sedan (synthetic).", "Monthly payment: $612.40, due on the 22nd.",
            "Balance on 31 December 2025: " + f"${r.randint(4_100, 5_900):,}.{r.randint(10, 99)}"]),
    ]
    for rel, title, paras in letters:
        made += bool(_write(out, rel, _doc(title, [paras])))
    for k, m in enumerate(range(6, 13)):
        fee_line = "Room and care, November: $6,850.00. Late payment fee: $150.00." if m == 11 else f"Room and care, {calendar.month_name[m]}: $6,850.00."
        paid = ("Paid 12 November 2025 by debit from checking ending 0451." if m == 11 else
                "Paid 5 September 2025 by debit from Tallowmere FCU checking ending 8840." if m == 9 else
                f"Paid by direct debit from checking ending 0451 on the 5th.")
        extras = [f"Hairdresser {r.choice(['4', '11', '18', '25'])} {calendar.month_name[m]}: $21.00 (from allowance)."] if m % 2 == 0 else []
        made += bool(_write(out, f"care-home/willowmere-invoice-2025-{m:02d}.pdf", _doc(
            f"Willowmere Care Residence (synthetic): invoice {2025}-{m:02d}", [[
                "Resident: Edith Varga (synthetic), room 14", f"Invoice date: 1 {calendar.month_name[m]} 2025", fee_line, *extras, paid]])))
    # Visitors: Dale signs in often at first, then rarely
    rows = []
    for day in (date(2025, 6, 1) + timedelta(days=i) for i in range(214)):
        chance = 0.45 if day < date(2025, 7, 15) else 0.06
        if r.random() < chance:
            rows.append([day.strftime("%d/%m/%Y"), f"{r.randint(13, 18)}:{r.choice(['05', '20', '35', '50'])}", "Dale Prentiss", "nephew", "14"])
        if r.random() < 0.10:
            rows.append([day.strftime("%d/%m/%Y"), f"{r.randint(10, 16)}:{r.choice(['00', '15', '40'])}", r.choice(["Agnes Whitlow", "Ruth Okonkwo-Bell", "Fr. Declan Moyle"]),
                         r.choice(["neighbour", "friend", "parish"]), "14"])
        if r.random() < 0.04:
            rows.append([day.strftime("%d/%m/%Y"), f"{r.randint(11, 15)}:30", "Marion Prentiss", "sister", "14"])
    doc = rd.Doc("Willowmere Care Residence (synthetic): visitors' book, room 14, June to December 2025")
    doc.table(["Date", "In", "Visitor", "Relation", "Room"], rows, [11, 6, 22, 10, 5])
    made += bool(_write(out, "care-home/willowmere-visitors-room14-2025.pdf", doc))
    ledger = []
    for m in range(6, 13):
        for _ in range(r.randint(1, 3)):
            ledger.append([f"{r.randint(2, 27):02d}/{m:02d}/2025", r.choice(["hairdresser", "toiletries", "birthday card and stamps", "choir outing", "newspaper"]),
                           f"{r.choice([4, 6, 8, 12, 21]):.2f}"])
    doc = rd.Doc("Willowmere Care Residence (synthetic): residents' allowance, Edith Varga")
    doc.p("Cash held by the office. Allowance up to $50.00 a month, topped up by the attorney-in-fact.")
    doc.table(["Date", "Spent on", "Amount"], ledger, [11, 30, 8])
    made += bool(_write(out, "care-home/willowmere-allowance-ledger-2025.pdf", doc))
    for m in range(1, 13):  # parish newsletters, 2024 and 2025
        for y in (2024, 2025):
            body = [f"St Anselm Parish, Riverbend (synthetic): newsletter, {calendar.month_name[m]} {y}",
                    r.choice(["The roof appeal has reached its target. Thank you.", "Choir practice moves to Thursdays.", "The food pantry needs canned fish and rice.",
                              "Bus to the shrine on the 14th; names to the office.", "The bingo night raised $612.", "Fr. Declan Moyle thanks the flower guild."]),
                    r.choice(["Prayers for the sick: the Whitlow family.", "Coffee after the 10:30 Mass resumes.", "Volunteers wanted for the Christmas fair.",
                              "Willowmere Care Residence bus brings residents on the first Sunday.", "The parish envelopes for next year are in the porch."])]
            made += bool(_write(out, f"noise/st-anselm-newsletter-{y}-{m:02d}.pdf", _doc("St Anselm Parish (synthetic)", [body])))
    doc = rd.Doc("St Anselm Parish (synthetic): giving statement 2024")
    doc.p("Edith Varga (synthetic). Twelve gifts of $100.00 by online payment, total $1,200.00. Thank you.")
    made += bool(_write(out, "noise/st-anselm-giving-2024.pdf", doc))
    return {"documents": made}


# ---------------------------------------------------------------------------------------------------------------
# Interviews: the care-home manager and Dale, each a full session

rd.WITNESS.update({
    "ellery": dict(when=["in the summer", "the week she came", "around the Fourth of July", "in the autumn", "after the flu went round", "at Christmas",
                         "on a Sunday", "the week of the inspection"],
                   who=["one of the aides", "the night nurse", "Mrs Varga", "her sister", "the chaplain", "our office manager", "I", "the hairdresser"],
                   did=["sat with her in the garden", "brought her post up", "rang the nephew", "helped her with the choir sheets",
                        "took her to the dining room", "noticed she was low", "checked the allowance tin", "sorted the laundry labels"],
                   where=["in the lounge", "at the front desk", "in her room", "on the bus to church", "in the office", "by the nurses' station"],
                   because=["the inspection", "staffing", "the heat that summer", "her fall in March", "the new pharmacy contract", "the fire drill"]),
    "dale": dict(when=["last spring", "over the summer", "before she went in", "around Easter", "when school was out", "in the fall",
                       "every other weekend", "after the second fall"],
                 who=["Aunt Edie", "my mom", "Wes", "Jen", "the bank lady", "the people at Willowmere", "I", "her neighbour Agnes"],
                 did=["drove her to the doctor", "sorted her mail", "cut the grass at Linden Row", "went through her bills", "fixed the porch light",
                      "took her to church", "argued about the house", "filled out the forms"],
                 where=["at her house", "at the bank in Riverbend", "at Willowmere", "at my place", "in the truck", "on the phone"],
                 because=["the roof", "the falls", "my hours at work", "her pills", "the property tax", "the snow"]),
})

ELLERY_BANK = [
    ("How long have you managed Willowmere?", ["Nine years. Before that I was a nurse here. {when} we were short and I still do shifts."]),
    ("How did Mrs Varga come to you?", ["Through her nephew. He rang in May. The memory clinic had written to us as well."]),
    ("What was she like when she arrived?", ["Quiet. Polite. She asked for her rosary and the choir times.", "Frightened, the first week. Then she settled."]),
    ("Who visited her?", ["Her nephew a lot at first. Her sister now and then. Agnes from her old street. The priest."]),
    ("How often did the nephew come?", ["Most days in June. Then hardly at all. You can see it in the book."]),
    ("Did she ever talk about money?", ["Only to say she was paying Dale for his help. She was proud she could.", "She worried about the house."]),
    ("Who paid the fees?", ["Her own account, by direct debit. One month it came from a different bank, I remember, because the reference was odd."]),
    ("What did the office do with her post?", ["We take it up to her room. She likes to open it herself."]),
    ("Does she have a bank card here?", ["No. Nobody does. It's our rule. Cards and checkbooks stay with the family."]),
    ("What happened in November?", ["The fee came back. We rang Mr Prentiss. He paid on the twelfth with the late fee."]),
    ("Has she ever been to Hadley since she came to you?", ["No. Not once. She goes to church in Riverbend on the bus and that's it."]),
    ("Does she use a phone?", ["The room phone. She rings her sister. She can't work a mobile."]),
]
DALE_BANK = [
    ("What do you do for work?", ["Facilities at the middle school. Boilers, lights, whatever breaks.", "I fix things. {when} it was mostly the boiler."]),
    ("How did you come to have the power of attorney?", ["The doctor said get it done while she could. So we did it in March."]),
    ("What did you do for her?", ["Everything. Drove her, shopped, the bills, the house.", "{who} {did}, mostly. I did the rest."]),
    ("Were you paid for it?", ["Four hundred a month. We wrote it down.", "We had the agreement. Four hundred."]),
    ("Did she give you anything else?", ["She was generous. She always was.", "Birthday money, Christmas. She liked to."]),
    ("Who used her bank card after June?", ["I kept it. For her things.", "Me, for her stuff. Groceries for the house, that kind of thing."]),
    ("Why was there cash taken out in Hadley?", ["For her allowance. And things she needed.", "That's near me. It was easier."]),
    ("Tell me about the joint account.", ["It was easier to run things from one place.", "She wanted me on it. In case."]),
    ("Who decided to open it?", ["We talked about it.", "I did the paperwork. She knew."]),
    ("What was the truck for?", ["To get her to appointments. My car's no good in snow.", "For her. For driving her."]),
    ("How often have you driven her since August?", ["A few times.", "Not as much as I'd like. Work."]),
    ("Why did her statements start coming to your address?", ["So I could keep on top of the bills.", "The bank said to. I don't know."]),
]


def money_interviews(out: Path) -> dict:
    r = rd._rng("ellery")
    doc = rd.Doc("Recorded interview: Beatrix Ellery, Willowmere Care Residence, 14 January 2026 (synthetic)")
    lines = ["Interviewer: the case investigator. Interviewee: Beatrix Ellery (synthetic), manager. Recorded with consent.",
             "Q: Thank you for seeing me. This is about Mrs Varga's money. You don't have to answer anything you don't want to.",
             "A: That's fine. I want to help her."]
    lines += rd._talk(r, ELLERY_BANK, "Q", "A", 120, "ellery")
    lines += ["Q: Did she know about an account in both names?",
              "A: Mrs Varga told me she had never heard of a joint account with Dale.",
              "Q: And her statements?",
              "A: In August Mr Prentiss told the office that the bank now sends her post to his address, 9 Foundry Lane, Hadley."]
    lines += rd._talk(r, ELLERY_BANK, "Q", "A", 60, "ellery")
    lines += ["Q: That's all. Thank you.", "Recording stopped."]
    rd._doc_lines(doc, lines)
    pages = {"ellery": _write(out, "interviews/ellery-interview-transcript-2026-01-14.pdf", doc)}
    r = rd._rng("dale")
    doc = rd.Doc("Recorded interview: Dale Prentiss, 3 February 2026 (synthetic)")
    lines = ["Interviewer: the case investigator. Interviewee: Dale Prentiss (synthetic). Also present: his attorney, M. Coakley (synthetic).",
             "Q: You understand you don't have to answer my questions.", "PRENTISS: I know. I've got nothing to hide.",
             "Q: Let's start with your aunt."]
    lines += rd._talk(r, DALE_BANK, "Q", "PRENTISS", 150, "dale")
    lines += ["Q: The truck from Hadley Motors. Whose name is on the title?",
              "PRENTISS: Mine. It had to be in somebody's name.",
              "Q: Paid from the account ending 8840.",
              "PRENTISS: It's her money and mine. It's a joint account.",
              "Q: Did you tell anyone at Willowmere about the truck?",
              "PRENTISS: [pause] I don't remember. It didn't come up."]
    lines += rd._talk(r, DALE_BANK, "Q", "PRENTISS", 70, "dale")
    lines += ["Q: We'll stop there.", "Recording stopped."]
    rd._doc_lines(doc, lines)
    pages["dale"] = _write(out, "interviews/prentiss-interview-transcript-2026-02-03.pdf", doc)
    return pages


# ---------------------------------------------------------------------------------------------------------------
# Names this case adds (beyond the old scenario's own), checked against live cases and the map (realcase-name-check.json).
MONEY_NAMES = [
    "Agnes Whitlow", "Ruth Okonkwo-Bell", "Harlan Pruett", "Marion Prentiss", "Declan Moyle", "Beatrix Ellery", "Wes Hollander",
    "Linden Memory Clinic", "Pellowe Family Practice", "Slatebrook Roofing", "Lindell Optical", "Maplecroft Hardware",
    "Linden Row Bakery", "Quillby's Diner", "Pettibone Florist", "Tamsworth Coffee", "Gorton Subs", "Thriftwell Dollar",
    "Foundry Tavern", "Tolliver Hardware", "Orrin Pharmacy", "Marlowe Cinema", "Pixelmoor Games", "Pinwick Lanes",
    "Brackwell Grill", "Appstall", "Fennimore Dental", "Tankwell Fuel", "Hollis Grocery", "Shears and Curls", "Willowmere Care Residence",
    "Tallowmere Federal Credit Union", "Riverbend Savings Bank", "Hearthstone Health", "Halcyon Retirement", "Holloway Mutual",
    "Linden County Teachers", "Kestrel Telecom", "Riverbend Gas and Electric", "Hadley Motors", "Ironclad Fitness",
    "Brewhouse Nine", "Pixelforge Games", "Summit Outfitters", "Brightline Electronics", "Suncoast Resorts", "Harbormoor Jewelers",
    "Pantryway", "9 Foundry Lane", "27 Linden Row", "410 Orchard Hill Road", "1200 Canal Street, Hadley", "Hadley Hawks", "Canal City Pilots",
]


# Dale's phone: the planted WhatsApp thread with Wes and the three bank alerts, inside two years of ordinary life

PHONE_START = date(2024, 1, 1)
P = fb.Person
PEOPLE = [
    P("dale", "Dale Prentiss", ["+17175550181"], {"WhatsApp": "+17175550181"}, "dale.prentiss@example.net"),
    P("wes", "Wes Hollander", ["+17175550182"], {"WhatsApp": "+17175550182"}, "wes.hollander@example.org"),
    P("edith", "Edith Varga", ["+17175550183"], {}, "edith.varga@example.com"),
    P("willow", "Willowmere Care Residence", ["+17175550184"], {}, "office@willowmere.example.org"),
]


def L(y, mo, d, h=0, mi=0) -> dt.datetime:
    return dt.datetime(y, mo, d, h, mi, tzinfo=dc.EASTERN).astimezone(dt.timezone.utc).replace(tzinfo=None)


DELETED = "if the bank ever asks, the joint account was her idea"
THREAD = [
    (L(2025, 7, 8, 19, 2), "owner", "Moved Aunt Edith's savings into the joint account today. Easier to run things from there.", None, None),
    (L(2025, 7, 8, 19, 9), "wes", "Joint with you? Does she know?", None, None),
    (L(2025, 7, 8, 19, 11), "owner", "She signed the POA in March. Same thing.", None, None),
    (L(2025, 8, 22, 16, 40), "owner", "Picked up the truck from Hadley Motors. Paid straight out of the joint account, 9,800.", None, None),
    (L(2025, 8, 22, 16, 44), "wes", "Out of her money?", None, None),
    (L(2025, 8, 22, 16, 47), "owner", "It's for driving her to appointments. Don't mention the truck to anyone at Willowmere or the family.", None, None),
    (L(2025, 8, 22, 16, 49), "owner", DELETED, "Deleted", None),
    (L(2025, 8, 22, 16, 55), "wes", "ok. your business", None, None),
]
ALERTS = [
    (L(2025, 7, 10, 9, 15), "test.tallowmere.fcu", "Tallowmere FCU", "Transfer of $6,000.00 from checking ending 8840 to checking ending 8812."),
    (L(2025, 7, 14, 12, 3), "test.tallowmere.fcu", "Tallowmere FCU", "Mobile deposit of $2,400.00 to checking ending 8812 accepted."),
    (L(2025, 8, 22, 15, 58), "test.tallowmere.fcu", "Tallowmere FCU", "ACH debit of $9,800.00 HADLEY MOTORS from checking ending 8840."),
]
PHONE_LABEL = "PH-PRENTISS"
HADLEY_HOME = (40.33412, -76.91877)
SCHOOL = (40.32766, -76.90311)
RIVERBEND = (40.25108, -76.80244)
WILLOWMERE = (40.24671, -76.79532)

rt._ex("work_school",
       "X: (boiler|the boiler) in (the gym|B wing|the annex) (is|went) (down|out) again / X: (on my way|I'll look at it after {clock}|call the contractor) / X: (thanks|kids are freezing lol)",
       "X: (who has|anyone got) the (lift|scissor lift|ladder truck) {day}? / X: (I do till {clock}|it's at the high school|ask {coworker})",
       "X: (custodian meeting|safety training|staff meeting) moved to {day} at {clock} / X: (mandatory?|ok|in the library?)",
       "X: (lights out in|no power in|leak in) room {n} / X: (got it|on it, need a bucket|tell the office)",
       "X: (snow day|delay) {day}, (salt crew|plow crew) in at (5|6) / X: (copy|ugh|bringing coffee)",
       "X: (need a hand|anyone free) moving (desks|chairs|the stage risers) {day} / X: ({coworker} and me|after lunch|I can at {clock})",
       "X: (overtime|OT) sheet (is up|due {day}) / X: (signed|put me down for {day}|not this week)",
       "X: (alarm|fire alarm|panel) (fault|beeping) in (the kitchen|C wing) / X: (reset it|called it in|it's the dust again)")
rt._ex("parent_us",
       "B: (did you|have you) (call|called) your aunt (this week|yet) / A: (yeah {day}|not yet, tonight|she called me twice) / B: (ok good|she gets lonely|thank you hon)",
       "B: (Sunday dinner|dinner {day}) at {clock}? / A: (I'll be there|can't, working|bringing Jen) / B: ({meal}|ok, bring rolls)",
       "B: (your father's|grandpa's) (birthday|anniversary mass) is {day} / A: (I know|I'll come|what time) / B: ({clock}, St Anselm)",
       "A: (need anything from|going to) the store? / B: (milk and {grocery}|no I'm fine|just {grocery}) / A: (ok|on my way back)",
       "B: (the furnace|my car|the dryer) is making that {noise} again / A: (I'll look at it {day}|turn it off|don't use it till I come)",
       "B: (did you see|you see) the (forecast|snow coming) / A: (yeah|I'll salt your steps|stay in)",
       "B: (Aunt Edie|Edie) (asked|was asking) about her (glasses|hearing aid|choir book) / A: (I'll find it|it's in her kitchen drawer|I'll bring it {day})")
rt._ex("bowling",
       "X: (lanes|league) {day} at {clock}, (we're on 7|lane 12|lanes 3 and 4) / X: (in|can't make it|I'll be late)",
       "X: (who's|anybody) (subbing|got a sub) for {coworker}? / X: (my cousin can|I'll ask around|we bowl short then)",
       "X: (team shirts|dues) ({money}) by {day} / X: (sent|cash at the lanes ok?|forgot again)",
       "X: (we beat|we lost to) (the Pinheads|Split Happens|the Gutter Kings) by {n} / X: (lets go|next week|that last frame though)")


def dale_phone(people: rm.People) -> fb.PhoneSpec:
    wa = fb.ScriptChat("WhatsApp", ["wes"], list(THREAD))
    script = fb.Script(chats=[wa], notifications=list(ALERTS),
                       contacts=[("Wes", ["+17175550182"], {"WhatsApp": "+17175550182"}), ("Aunt Edith", ["+17175550183"], {}),
                                 ("Willowmere office", ["+17175550184"], {})],
                       saved_names={"wes": "Wes", "edith": "Aunt Edith", "willow": "Willowmere office"})
    spec = fb.PhoneSpec(PHONE_LABEL, like="P08", scale=0.0, owner="dale", zone="America/New_York",
                        extraction_date=dt.date(2026, 1, 20), period_days=(dt.date(2026, 1, 20) - PHONE_START).days, gap=None,
                        contacts=["wes", "edith", "willow"], seed=1214, random_locations=False, script=script,
                        device_name="Android (Phone PH-PRENTISS)")
    life = rm.Life(spec, people, 1214, [], start=PHONE_START)
    end = life.end
    T = lambda key, app, members, kind, rate, voices, **kw: rt.Thread(
        key, app, members, kind, rate, kw.pop("start", PHONE_START), kw.pop("end", end), voices, kw.pop("slots", {}),
        kw.pop("hours", (8, 22)), kw.pop("name", None), kw.pop("opens", 0.5), 0)
    life.thread(T("dale-wes", "WhatsApp", ["wes"], "friend", 4, {"A": "brisk", "wes": "jokey"},
                  slots={"team": ["the Hadley Hawks", "the Canal City Pilots"], "restaurant": ["Foundry Tavern", "the sub place"],
                         "friend": ["Jen", "Rob", "Tony"]}), merge_into=wa, calls_per_week=1)
    jen = life.person("dale-jen", "Jen 💛")
    life.thread(T("dale-jen", "Native Messages", [jen.key], "partner", 13, {"A": "brisk", jen.key: "warm"},
                  slots={"kid": ["your nephew"], "relative": ["your mom", "my mom", "your aunt"], "work": ["the school", "work"]}),
                calls_per_week=3)
    mom = life.person("dale-mom", "Mom")
    life.thread(T("dale-mom", "Native Messages", [mom.key], "parent_us", 3, {"A": "brisk", mom.key: "polite"}, opens=0.3), calls_per_week=1.5)
    crew = [life.person(f"dale-work{i}", n) for i, n in enumerate(["Gus (HMS)", "Renee facilities", "Tomasz", "Big Lou", "Carla office"])]
    life.thread(T("dale-work", "WhatsApp", [p.key for p in crew], "work_school", 6, {"*": "terse", "A": "brisk"}, name="HSD Facilities",
                  slots={"coworker": ["Gus", "Tomasz", "Lou", "Renee"]}, hours=(5, 18)))
    pins = [life.person(f"dale-pins{i}", n) for i, n in enumerate(["Rob K", "Tony B", "Mike lanes", "Stu"])]
    life.thread(T("dale-pins", "WhatsApp", [p.key for p in pins], "bowling", 2, {"*": "texter", "A": "brisk"}, name="Thursday Pins",
                  slots={"coworker": ["Rob", "Tony", "Stu"]}))
    landlord = life.person("dale-landlord", "Quinlan (landlord)")
    life.thread(T("dale-landlord", "Native Messages", [landlord.key], "household", 0.3, {"A": "terse", landlord.key: "neat"},
                  slots={"name": ["Dale"]}))
    life.call_series("edith", PHONE_START, date(2025, 5, 31), 2.0, (9, 19))
    life.call_series("edith", date(2025, 6, 1), end, 0.4, (10, 18))
    life.call_series("willow", date(2025, 5, 15), end, 0.5, (9, 17))
    life.notify("test.tallowmere.fcu", "Tallowmere FCU", lambda r: rt.expand(
        "(Your eStatement for (checking|savings) is ready.|New sign-in to Tallowmere Online Banking.|Your Visa statement is ready to view.)", r, {}), 1.0)
    life.notify("com.example.riverbendsavings", "Riverbend Savings", lambda r: rt.expand(
        "(New sign-in to online banking for checking ending 0451.|Your statement for account ending 0451 is ready.|"
        "A new payee was added to account ending 0451.)", r, {}), 1.2, start=date(2025, 4, 1))
    life.notify("com.example.messages", "", lambda r: rt.otp(r, r.choice(["Tallowmere FCU", "Parcelbay", "Streamloft"])), 0.8)
    life.notify("com.example.parcelbay", "Parcelbay", lambda r: rt.delivery(r, "Parcelbay"), 0.7)
    life.notify("com.example.dashplate", "Dashplate", lambda r: rt.delivery(r, "Dashplate"), 0.4)
    life.notify("com.example.messages", "", lambda r: rt.appointment(r, r.choice(["Fennimore Dental", "Tankwell Lube", "Orrin Pharmacy"])), 0.15)
    life.one_offs(28, rt.spam)
    life.routine([(*HADLEY_HOME, range(7), 7, 0, 12, 0.7), (*SCHOOL, range(5), 10, 30, 15, 0.6), (*HADLEY_HOME, range(7), 21, 30, 12, 0.6)])
    life.routine([(*RIVERBEND, [1, 5], 14, 0, 20, 0.5)], until=date(2025, 5, 31))
    life.routine([(*WILLOWMERE, [5], 15, 0, 20, 0.6)], start=date(2025, 6, 1), until=date(2025, 7, 15))
    life.apps(rm.APPS_COMMON + [("Tallowmere FCU", "test.tallowmere.fcu", "6.2"), ("Riverbend Savings", "com.example.riverbendsavings", "3.4"),
                                ("Parcelbay", "com.example.parcelbay", "12.1"), ("Dashplate", "com.example.dashplate", "8.0")])
    life.wifi(["Prentiss-Home", "HSD-Staff", "Foundry Tavern Guest", "Linden-Row-2G"])
    life.camera(90, "/storage/emulated/0/DCIM/Camera", "IMG_", [HADLEY_HOME, SCHOOL, RIVERBEND], "Phone PH-PRENTISS")
    return life.finish()


def build_phone(out: Path) -> dict:
    rt.reset_registry()
    people = rm.People()
    spec = dale_phone(people)
    nums = {n for p in PEOPLE for n in p.numbers}
    assert not nums & {n for p in people.all for n in p.numbers}
    case = fb.CaseSpec("Fraud scenario 2 (synthetic)", PEOPLE + people.all, [spec], ledger=False, seed=1214)
    return fb.build_case(case, out / "phones")


# ---------------------------------------------------------------------------------------------------------------

CASE_TITLE = "Fraud scenario 2: power of attorney over an elderly person (synthetic)"


def build_moneycase(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    lg, stmts = build_ledger()
    stated, stated_total, answers = stated_loss(lg)
    manifest = {"case": CASE_TITLE, "answers": answers, "stated_total": stated_total}
    manifest["ledgers"] = write_statements(out, stmts)
    manifest["planted_documents"] = planted_documents(out, stated, stated_total)
    manifest["paper"] = paper(out, lg)
    manifest["interviews"] = money_interviews(out)
    manifest["phone"] = build_phone(out)
    key = dict(entries=lg.key_entries(), answers=answers, stated=stated, stated_total=stated_total)
    (out / "money-answer-key.json").write_text(json.dumps(key, indent=1))
    (out / "money-manifest.json").write_text(json.dumps(manifest, indent=1, default=str))
    return manifest


if __name__ == "__main__":
    m = build_moneycase(Path(sys.argv[1]))
    print(json.dumps({"answers": m["answers"], "phones": [(p["label"], p["top_level_total"], p["facts"].get("messages", 0))
                                                         for p in m["phone"]["phones"]],
                      "statements": sum(len(v["files"]) for v in m["ledgers"].values())}, indent=1))
