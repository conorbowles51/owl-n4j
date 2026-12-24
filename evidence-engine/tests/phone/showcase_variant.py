"""The showcase variant of the realistic Ruiz case (lx-showcase A1 to A4): what only joined sources show.

The realistic build (``realcase_main``) is not changed: this module takes its phone specs and returns new ones, and writes
new files beside them. Every value is invented (SYNTHETIC banner, 555 numbers, invented banks and businesses).

* A1, meetings: on three evenings before a theft night, three or four of the phones are together for about forty minutes
  at a lot that no document names, and those phones then hold no record for two hours. On ordinary days the phones keep
  the overlaps of ordinary life (the dock, home), and none of them is ever at the lot otherwise.
* A2, the money: Penn's online sales settle through a card processor into an account of a company at Penn's shop address;
  that company sends "consulting" transfers to a savings account of Brianna Cole the day after each theft night; she
  draws cash at bank counters over the next days; Kell then deposits cash just under $10,000 (the existing rows). Amounts
  and dates do not match one to one; fees and ordinary spending sit between them.
* A3, the joined moment (16 May 2024, the evening before N4): a visitor pass issued to nobody opens the south service
  gate; Okafor asks Brianna to pass a message to Kell; Kell's phone goes silent; the prepaid phone is at that gate; and
  Brianna's savings card draws cash at an ATM beside the industrial park while her own phone is at home.
* A4, false leads: the realistic build's own (Quillan's Home Supply on 18 May; Mateo Garza; Carla Ruiz) are kept.

``python3 showcase_variant.py OUT`` writes OUT/phones/PH2..PH6, OUT/statements/showcase/..., OUT/documents/showcase/...
and OUT/showcase-truths.json (the answer key: each fact with the files and strings that carry it).
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import random
from dataclasses import replace
from pathlib import Path

try:
    from . import demo_case as dc
    from . import fixture_builder as fb
    from . import realcase_main as rm
except ImportError:  # pragma: no cover
    import demo_case as dc
    import fixture_builder as fb
    import realcase_main as rm

D = dt.date
T = dt.datetime
L = rm.L
BANNER = dc.BANNER

LOT = (39.244100, -76.638700)          # an empty lot; no document names it or its address
SOUTH_GATE = (39.218900, -76.657700)   # Brightwater's south service gate, Fenwick Ridge Industrial Park
BRI_HOME = (39.28644, -76.60581)       # realcase_main.brianna_life
MEETINGS = [(D(2024, 3, 13), ["PH2", "PH3", "PH4"]), (D(2024, 4, 10), ["PH2", "PH3", "PH4", "PH6"]),
            (D(2024, 5, 15), ["PH2", "PH3", "PH4"])]
MEET_FIXES = [(20, 35), (20, 47), (20, 59), (21, 11)]
QUIET = ((20, 0), (23, 10))            # local: no record but the meeting fixes on a meeting evening
JOIN_DAY = D(2024, 5, 16)
KELL_QUIET = ((18, 20), (20, 10))      # local, on JOIN_DAY

LLC = dict(holder="PENHOLLOW RESALE LLC", account="2208-117730", bank="Ashgrove Harbor Bank",
           address="61 Tessaly Quarry Lane")
SAVINGS = dict(holder="BRIANNA COLE", account="0417-552019", bank="Quillmere Federal Savings")
PROCESSOR = "Varrowpay Merchant Services"
MONTHS = [(2024, m) for m in range(2, 7)]


def _local(day: D, hh: int, mm: int) -> T:
    return L(T.combine(day, dt.time(hh, mm)))


def quiet_windows() -> dict[str, list[tuple[T, T]]]:
    """UTC windows, per phone, in which the variant phone holds nothing but what this module adds."""
    out: dict[str, list] = {}
    for day, phones in MEETINGS:
        for ph in phones:
            out.setdefault(ph, []).append((_local(day, *QUIET[0]), _local(day, *QUIET[1])))
    out.setdefault("PH2", []).append((_local(JOIN_DAY, *KELL_QUIET[0]), _local(JOIN_DAY, *KELL_QUIET[1])))
    out.setdefault("PH3", []).append((_local(JOIN_DAY, 17, 30), _local(JOIN_DAY, 21, 0)))
    return out


def _outside(windows):
    return lambda t: not any(a <= t < b for a, b in windows)


def _time_of_record(rec) -> T | None:
    for _f, kind, value in rec[1]:
        if kind == "TimeStamp" and isinstance(value, T):
            return value
    return None


def _silence(spec: fb.PhoneSpec, windows) -> fb.PhoneSpec:
    keep = _outside(windows)
    s = spec.script
    chats = [replace(c, lines=[ln for ln in c.lines if keep(ln[0])]) for c in s.chats]
    script = replace(s, chats=chats, calls=[c for c in s.calls if keep(c[0])], tracks=[t for t in s.tracks if keep(t[0])],
                     notifications=[n for n in s.notifications if keep(n[0])],
                     emails=[e for e in s.emails if keep(e[0])], files=[f for f in s.files if keep(f.time)],
                     records=[r for r in s.records if (_time_of_record(r) is None or keep(_time_of_record(r)))])
    return replace(spec, script=script)


def _add_tracks(spec, fixes):
    return replace(spec, script=replace(spec.script, tracks=sorted(list(spec.script.tracks) + fixes, key=lambda x: x[0])))


def _add_lines(spec, app, members, lines, name=None):
    chats = list(spec.script.chats)
    for i, c in enumerate(chats):
        if c.app == app and c.members == members:
            chats[i] = replace(c, lines=sorted(list(c.lines) + lines, key=lambda x: x[0]))
            break
    else:
        chats.append(fb.ScriptChat(app, members, sorted(lines, key=lambda x: x[0]), name=name))
    return replace(spec, script=replace(spec.script, chats=chats))


# The joined moment's messages: (local time, phone, chat app, chat members, sender, text)
RELAY = [
    ((18, 9), "PH4", ["brianna"], "owner", "can you tell T the side one works. tried it just now"),
    ((18, 9), "PH5", ["dee"], "dee", "can you tell T the side one works. tried it just now"),
    ((18, 11), "PH4", ["brianna"], "brianna", "ok"),
    ((18, 11), "PH5", ["dee"], "owner", "ok"),
    ((18, 14), "PH5", ["kell"], "owner", "Dee says the side one works"),
    ((18, 14), "PH2", ["brianna"], "brianna", "Dee says the side one works"),
    ((18, 16), "PH2", ["brianna"], "owner", "k"),
    ((18, 16), "PH5", ["kell"], "kell", "k"),
]


def showcase_specs(specs: list[fb.PhoneSpec]) -> list[fb.PhoneSpec]:
    """The six realistic phones with A1 and A3 planted; PH1 is returned unchanged."""
    windows = quiet_windows()
    rng = random.Random(4417)
    out = []
    for spec in specs:
        ph = spec.label
        if ph in windows:
            spec = _silence(spec, windows[ph])
        fixes = []
        for day, phones in MEETINGS:
            if ph in phones:
                for hh, mm in MEET_FIXES:
                    t = _local(day, hh, mm) + dt.timedelta(seconds=rng.randrange(-70, 70))
                    fixes.append((t, LOT[0] + rng.uniform(-9e-5, 9e-5), LOT[1] + rng.uniform(-9e-5, 9e-5),
                                  rng.choice([8, 10, 12, 16])))
        if ph == "PH3":
            for hh, mm in ((18, 41), (19, 3), (19, 22)):
                fixes.append((_local(JOIN_DAY, hh, mm), SOUTH_GATE[0] + rng.uniform(-6e-5, 6e-5),
                              SOUTH_GATE[1] + rng.uniform(-6e-5, 6e-5), 12))
        if ph == "PH5":
            for hh, mm in ((19, 18), (19, 47)):
                fixes.append((_local(JOIN_DAY, hh, mm), BRI_HOME[0] + rng.uniform(-6e-5, 6e-5),
                              BRI_HOME[1] + rng.uniform(-6e-5, 6e-5), 10))
        if fixes:
            spec = _add_tracks(spec, fixes)
        for (hh, mm), phone, members, sender, text in RELAY:
            if phone == ph:
                spec = _add_lines(spec, "Native Messages", members,
                                  [(_local(JOIN_DAY, hh, mm), sender, text, "Intact", None)])
        out.append(spec)
    return out


def showcase_case(voice: bytes | None = None):
    case, made, people = rm.realcase_case(voice)
    return replace(case, phones=showcase_specs(case.phones)), made, people


# ---------------------------------------------------------------------------------------------------------------
# A2: the money


def _amt(rng, lo, hi):
    return round(rng.uniform(lo, hi), 2)


def processor_batches() -> list[dict]:
    """Varrowpay's daily settlements of Penn's online sales: ordinary sales every day, and after each theft night the
    loss-list kinds sold over the next three weeks. Net = gross less 2.9 % and 30 cents a sale."""
    rng = random.Random(4418)
    prices = {"TVN20-": (85, 110), "KLD-CS7-": (60, 80), "LMT55-": (240, 300), "TVN20I-": (55, 75), "KLD-TS10-": (180, 240),
              "LMT65-": (320, 390), "TVNK-": (140, 190), "LMTSB-": (70, 95)}
    stolen: dict[D, list[float]] = {}
    for label, night in dc.NIGHTS:
        for _item, prefix, _start, n in dc.LOSSES[label]:
            for _ in range(int(n * 0.9)):
                day = night + dt.timedelta(days=rng.randrange(4, 26))
                stolen.setdefault(day, []).append(_amt(rng, *prices[prefix]))
    rows, day = [], D(2024, 2, 1)
    while day <= D(2024, 6, 30):
        sales = [_amt(rng, 25, 380) for _ in range(rng.randrange(2, 9))] + stolen.get(day, [])
        if sales:
            gross = round(sum(sales), 2)
            fees = round(sum(s * 0.029 + 0.30 for s in sales), 2)
            settle = day + dt.timedelta(days=1 if day.weekday() < 4 else 7 - day.weekday())
            rows.append({"batch": day, "count": len(sales), "gross": gross, "fees": fees, "net": round(gross - fees, 2),
                         "settled": settle})
        day += dt.timedelta(days=1)
    return rows


# After each theft night (a Friday): the company's transfers to Brianna's savings, and her counter withdrawals.
TRANSFERS = {"N1": [(1, 4800.00), (2, 4650.00)], "N2": [(1, 5100.00), (2, 4300.00)], "N3": [(1, 4950.00), (2, 4700.00)],
             "N4": [(1, 4600.00), (2, 4900.00)], "N5": [(1, 5050.00), (2, 4550.00)]}
WITHDRAWALS = {"N1": [(1, 3000.00, "BR 06 CALDER"), (2, 3500.00, "BR 11 HOBBET MILL"), (3, 2900.00, "BR 02 FERROW")],
               "N2": [(1, 3200.00, "BR 02 FERROW"), (2, 3400.00, "BR 06 CALDER"), (3, 2700.00, "BR 14 TESSALY")],
               "N3": [(1, 3300.00, "BR 11 HOBBET MILL"), (2, 3100.00, "BR 14 TESSALY"), (3, 3150.00, "BR 06 CALDER")],
               "N4": [(1, 2950.00, "BR 14 TESSALY"), (2, 3600.00, "BR 02 FERROW"), (3, 2800.00, "BR 11 HOBBET MILL")],
               "N5": [(1, 3400.00, "BR 06 CALDER"), (2, 3000.00, "BR 11 HOBBET MILL"), (3, 3050.00, "BR 02 FERROW")]}
JOIN_ATM = {"date": JOIN_DAY, "desc": "ATM 05/16 19:34 FENWICK RIDGE RD #0412", "amount": -200.00}


def llc_rows() -> list[dict]:
    rng = random.Random(4419)
    rows = [{"date": b["settled"], "desc": f"VARROWPAY SETTLEMENT {b['batch']:%m%d}", "amount": b["net"]}
            for b in processor_batches()]
    for label, night in dc.NIGHTS:
        for k, amount in TRANSFERS[label]:
            rows.append({"date": night + dt.timedelta(days=k), "desc": "XFER TO B COLE 0417 CONSULTING",
                         "amount": -amount})
    for y, m in MONTHS:
        rows.append({"date": D(y, m, 3), "desc": "SHELFWISE POS SUBSCRIPTION", "amount": -59.00})
        rows.append({"date": D(y, m, 8), "desc": "HOLLOWAY MUTUAL INSURANCE", "amount": -212.40})
        rows.append({"date": D(y, m, 14), "desc": "BENCHYARD SELLER FEES", "amount": -_amt(rng, 40, 130)})
        for _ in range(rng.randint(5, 9)):
            rows.append({"date": D(y, m, rng.randint(1, 28)),
                         "desc": rng.choice(["SHIPQUILL LABELS", "WEXMOOR FUEL 2291", "PAGEWELL OFFICE", "PARCELNEST BOXES"]),
                         "amount": -_amt(rng, 9, 120)})
        rows.append({"date": D(y, m, 26), "desc": "XFER TO OLD FERROW 5518-020931", "amount": -_amt(rng, 600, 1400)})
    # the quarterly estimated tax falls due on 15 June; it also keeps every balance under 100,000, which the general
    # statement reader cannot yet read (a June statement crossing 100,000 had every amount held)
    rows.append({"date": D(2024, 6, 7), "desc": "EST TAX PAYMENT 2024Q2", "amount": -18000.00})
    return sorted(rows, key=lambda r: (r["date"], -r["amount"]))


def savings_rows() -> list[dict]:
    rng = random.Random(4420)
    rows = []
    for label, night in dc.NIGHTS:
        for k, amount in TRANSFERS[label]:
            rows.append({"date": night + dt.timedelta(days=k), "desc": "XFER FROM PENHOLLOW RESALE 2208",
                         "amount": amount})
        for k, amount, branch in WITHDRAWALS[label]:
            rows.append({"date": night + dt.timedelta(days=k), "desc": f"COUNTER WITHDRAWAL {branch}", "amount": -amount})
    rows.append(dict(JOIN_ATM))
    for y, m in MONTHS:
        rows.append({"date": D(y, m, 28), "desc": "INTEREST PAID", "amount": round(rng.uniform(0.4, 2.9), 2)})
        rows.append({"date": D(y, m, rng.randint(5, 12)), "desc": "XFER FROM KESTREL PT 7730-610938", "amount": 100.00})
        if rng.random() < 0.6:
            rows.append({"date": D(y, m, rng.randint(13, 24)), "desc": "XFER TO KESTREL PT 7730-610938",
                         "amount": -_amt(rng, 60, 250)})
    # February otherwise has credits only, which the general statement reader cannot yet read (every amount was held);
    # the pair nets to nothing, so every later month is unchanged
    rows += [{"date": D(2024, 2, 17), "desc": "ATM 02/17 MERIDEN AVE #0127", "amount": -40.00},
             {"date": D(2024, 2, 24), "desc": "CASH DEPOSIT 02/24 BRANCH 07", "amount": 40.00}]
    return sorted(rows, key=lambda r: (r["date"], -r["amount"]))


def _write_statements(out: Path, key: str, acc: dict, rows: list[dict], opening: float) -> list[str]:
    files, balance = [], opening
    for y, m in MONTHS:
        month = [r for r in rows if (r["date"].year, r["date"].month) == (y, m)]
        printed, start_balance = [], balance
        for r in month:
            balance = round(balance + r["amount"], 2)
            if balance < 0:
                raise ValueError(f"{key} goes below zero on {r['date']}")
            printed.append({"Date": r["date"].strftime("%m/%d/%Y"), "Description": r["desc"],
                            "Amount": f"{r['amount']:.2f}", "Balance": f"{balance:.2f}"})
        first, last = D(y, m, 1), (D(y, m + 1, 1) - dt.timedelta(days=1)) if m < 12 else D(y, 12, 31)
        path = out / "statements" / "showcase" / key / f"{key}-{y}-{m:02d}.pdf"
        path.parent.mkdir(parents=True, exist_ok=True)
        fb.write_statement_pdf(printed, path, opening=start_balance, start=first, end=last, holder=acc["holder"],
                               account=acc["account"], bank=acc["bank"], page_mark=BANNER, paginate=True, title_case=False)
        files.append(str(path.relative_to(out)))
    return files


def write_money(out: Path) -> dict:
    out = Path(out)
    info = {"llc": _write_statements(out, "penhollow", LLC, llc_rows(), 14200.00),
            "savings": _write_statements(out, "cole-savings", SAVINGS, savings_rows(), 860.00)}
    path = out / "documents" / "showcase" / "varrowpay-settlement-report-penns-used-tools-online-2024.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([PROCESSOR, "Merchant settlement report", "Merchant: PENN'S USED TOOLS - ONLINE (MID 880-41-2276)",
                    f"Deposit account: {LLC['bank']} {LLC['account']} ({LLC['holder']})", BANNER])
        w.writerow(["Batch date", "Sales", "Gross", "Fees", "Net", "Settled to account on"])
        for b in processor_batches():
            w.writerow([f"{b['batch']:%m/%d/%Y}", b["count"], f"{b['gross']:.2f}", f"{b['fees']:.2f}", f"{b['net']:.2f}",
                        f"{b['settled']:%m/%d/%Y}"])
    info["processor"] = str(path.relative_to(out))
    return info


# ---------------------------------------------------------------------------------------------------------------
# A3: the visitor-pass log


def write_pass_log(out: Path) -> str:
    rng = random.Random(4421)
    visitors = ["Hessler Freight driver", "Kemble Pallet Co.", "Arden Fire Systems inspector", "Sorrell HVAC tech",
                "Duskwater Linen", "Brightwater temp agency", "Coyle Waste Services", "Penwick Vending"]
    rows = []
    day = D(2024, 5, 1)
    while day <= D(2024, 5, 31):
        if day.weekday() < 6:
            for _ in range(rng.randint(2, 6)):
                hh, mm = rng.randint(6, 16), rng.randint(0, 59)
                p = f"V-{rng.randint(200, 380):04d}"
                who = rng.choice(visitors)
                rows.append([f"{day:%Y-%m-%d}", f"{hh:02d}:{mm:02d}", p, rng.choice(["North truck gate", "South service gate"]),
                             "IN", who, "Gatehouse desk"])
                out_t = hh * 60 + mm + rng.randint(20, 140)
                rows.append([f"{day:%Y-%m-%d}", f"{out_t // 60:02d}:{out_t % 60:02d}", p, rows[-1][3], "OUT", who, ""])
        day += dt.timedelta(days=1)
    rows += [["2024-05-16", "18:02", "V-0388", "South service gate", "IN", "", "Gatehouse desk"],
             ["2024-05-16", "19:40", "V-0388", "South service gate", "OUT", "", ""]]
    rows.sort()
    path = Path(out) / "documents" / "showcase" / "brightwater-visitor-passes-2024-05.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Brightwater Logistics", "Visitor and contractor passes, May 2024", "Unit 7, Fenwick Ridge Industrial Park",
                    BANNER])
        w.writerow(["Date", "Time", "Pass", "Gate", "Direction", "Issued to", "Issued by"])
        w.writerows(rows)
    return str(path.relative_to(out))


# ---------------------------------------------------------------------------------------------------------------
# The answer key


def _prefix(x: float) -> str:
    """The first three decimals of a latitude as the report writes it (a prefix, not a rounding)."""
    return f"{int(x * 1000) / 1000:.3f}"


def truths(money: dict, pass_log: str) -> dict:
    def ph(k):
        return f"phones/{k}/Report.xml"
    meet = [{"id": f"S0{n + 1}", "kind": "fact",
             "statement": f"On the evening of {day:%-d %B %Y}, before a theft night, phones {', '.join(phones)} were together at "
                          f"an empty lot ({LOT[0]:.4f}, {LOT[1]:.4f}) from about 20:35 to 21:11 Baltimore time, "
                          "and then held no record until 23:10. No document names the place.",
             "carriers": [{"file": ph(p), "text": _prefix(LOT[0])} for p in phones],
             "modules": ["phone_overlaps", "map", "timeline", "corroborate"], "strength": "strong"}
            for n, (day, phones) in enumerate(MEETINGS)]
    return {"case": "Showcase: State v. Mateo Ruiz (synthetic)", "builds_on": "planted-truths.json (realistic build)",
            "entries": meet + [
                {"id": "S04", "kind": "fact", "statement": "On ordinary days none of these phones is ever at the lot; their "
                 "everyday overlaps are the dock (Kell and Okafor until 19 April) and home.",
                 "carriers": [], "modules": ["phone_overlaps", "corroborate"], "strength": "strong"},
                {"id": "S05", "kind": "fact", "statement": "Penn's online sales settle through Varrowpay into Ashgrove "
                 "Harbor Bank 2208-117730, the account of Penhollow Resale LLC (Penn's shop address). The loss-list kinds "
                 "sell in the three weeks after each theft night.",
                 "carriers": [{"file": money["processor"], "text": "Deposit account: Ashgrove Harbor Bank 2208-117730"},
                              {"file": money["llc"][1], "text": "VARROWPAY SETTLEMENT"}],
                 "modules": ["financial", "documents", "follow_money"], "strength": "strong"},
                {"id": "S06", "kind": "fact", "statement": "The day after and two days after each theft night, Penhollow "
                 "Resale sends Brianna Cole's Quillmere savings two 'consulting' transfers (about $9,400 to $9,650 a "
                 "night in all).",
                 "carriers": [{"file": f, "text": "PENHOLLOW RESALE"} for f in money["savings"][1:5]],
                 "modules": ["financial", "follow_money"], "strength": "strong"},
                {"id": "S07", "kind": "fact", "statement": "Brianna draws the money out as cash at three different branch "
                 "counters over the next three days; Kell deposits $9,650 to $9,900 in cash on the third day (the "
                 "existing F15 rows). Cash breaks the chain: the link is a possibility, shown as such.",
                 "carriers": [{"file": money["savings"][1], "text": "COUNTER WITHDRAWAL"}],
                 "modules": ["financial", "follow_money"], "strength": "moderate"},
                {"id": "S08", "kind": "fact", "statement": "The trail: sales, Varrowpay, Penhollow Resale LLC, Brianna "
                 "Cole's savings, cash, Kell's checking (structured deposits), then Pocketwire to Marsh and Okafor and "
                 "Kell's card to Stowell unit 212: seven steps, four holders, no amount repeated.",
                 "carriers": [], "modules": ["follow_money"], "strength": "moderate"},
                {"id": "S09", "kind": "fact", "statement": "16 May 2024, the evening before N4: visitor pass V-0388, issued to "
                 "nobody, opens the south service gate at 18:02 and leaves at 19:40.",
                 "carriers": [{"file": pass_log, "text": "2024-05-16,18:02,V-0388,South service gate,IN,,Gatehouse desk"}],
                 "modules": ["documents", "timeline"], "strength": "strong"},
                {"id": "S10", "kind": "fact", "statement": "16 May 18:09 Okafor asks Brianna to tell 'T' that 'the side one "
                 "works'; she passes it to Kell at 18:14; Kell answers 'k' at 18:16.",
                 "carriers": [{"file": ph("PH4"), "text": "can you tell T the side one works"},
                              {"file": ph("PH5"), "text": "Dee says the side one works"},
                              {"file": ph("PH2"), "text": "Dee says the side one works"}],
                 "modules": ["phones", "search", "graph"], "strength": "strong"},
                {"id": "S11", "kind": "fact", "statement": "Kell's phone holds no record from 18:20 to 20:10 on 16 May.",
                 "carriers": [], "modules": ["phones", "timeline"], "strength": "strong"},
                {"id": "S12", "kind": "fact", "statement": "The prepaid phone is at the south service gate at 18:41, 19:03 "
                 "and 19:22 on 16 May.",
                 "carriers": [{"file": ph("PH3"), "text": _prefix(SOUTH_GATE[0])}], "modules": ["map", "timeline"],
                 "strength": "strong"},
                {"id": "S13", "kind": "fact", "statement": "Brianna's savings card draws $200 at the Fenwick Ridge Road ATM at "
                 "19:34 on 16 May while her own phone is at home (19:18 and 19:47).",
                 "carriers": [{"file": money["savings"][3], "text": "ATM 05/16 19:34 FENWICK RIDGE RD"}],
                 "modules": ["financial", "map", "corroborate"], "strength": "moderate"},
                {"id": "S14", "kind": "decoy", "statement": "Kept from the realistic build: Quillan's Home Supply on 18 May "
                 "(F06), Mateo Garza (F27), Carla Ruiz (F28). None links to the thefts.", "carriers": [],
                 "modules": ["corroborate", "identities"], "strength": "weak"},
            ]}


def build_showcase(out: Path, *, voice: bool = True) -> dict:
    out = Path(out)
    note = dc._voice_note() if voice else None
    case, made, people = showcase_case(note)
    changed = [s for s in case.phones if s.label != "PH1"]
    manifest = fb.build_case(case, out / "phones")  # all six, so each phone is made as in the realistic build
    money = write_money(out)
    log = write_pass_log(out)
    key = truths(money, log)
    (out / "showcase-truths.json").write_text(json.dumps(key, indent=1, ensure_ascii=False))
    return {"phones": [s.label for s in changed], "money": money, "pass_log": log, "entries": len(key["entries"]),
            "phone_manifest": manifest.get("phones")}


if __name__ == "__main__":  # pragma: no cover
    import sys
    print(json.dumps(build_showcase(Path(sys.argv[1])), indent=1, default=str))
