"""Documents for the realistic demo case (lx-realcase): the State's Bates-numbered production, full interview
transcripts, Brightwater's mailbox, business records and media.

``demo_case.documents`` writes every planted document first; this module then rewrites the State's documents at their
real length under the same file names (every planted line kept word for word) and adds the rest of the production
around them. Deterministic for a seed; every name, number and place is invented.
"""
from __future__ import annotations

import csv
import datetime as dt
import random
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

try:
    from . import demo_case as dc
    from . import fixture_builder as fb
    from . import realcase_text as rt
except ImportError:  # pragma: no cover
    import demo_case as dc
    import fixture_builder as fb
    import realcase_text as rt

BANNER = dc.BANNER
PREFIX = "STATE-RUIZ-"

# ---------------------------------------------------------------------------------------------------------------
# A page layout: paragraphs wrapped in Helvetica, tables in Courier, the banner on top and a Bates number below


class Doc:
    def __init__(self, title: str):
        self.title = title
        self.items: list[tuple] = [("h", title)]

    def p(self, text: str):
        for para in text.split("\n"):
            self.items.append(("p", para))
        return self

    def h(self, text: str):
        self.items.append(("h2", text))
        return self

    def table(self, header: list[str], rows: list[list], widths: list[int]):
        fmt = lambda cells: "  ".join(str(c)[:w].ljust(w) for c, w in zip(cells, widths)).rstrip()
        self.items.append(("t", fmt(header)))
        self.items.append(("t", fmt(["-" * w for w in widths])))
        for r in rows:
            self.items.append(("t", fmt(r)))
        self.items.append(("p", ""))
        return self

    def br(self):
        self.items.append(("br", ""))
        return self

    def pages(self) -> list[list[tuple]]:
        """Lines per page: (font, size, x, text)."""
        out, cur, y = [], [], 770
        for kind, text in self.items:
            if kind == "br":
                out.append(cur)
                cur, y = [], 790
                continue
            if kind == "t":
                lines, font, size, step = [text], "F2", 7.5, 10
            elif kind in ("h", "h2"):
                lines, font, size, step = dc._wrap(text, 70), "F1", 12 if kind == "h" else 10, 17
            else:
                lines, font, size, step = (dc._wrap(text, 98) if text else [""]), "F1", 9, 12.5
            for line in lines:
                if y < 60:
                    out.append(cur)
                    cur, y = [], 790
                cur.append((font, size, 40, y, line))
                y -= step
        if cur:
            out.append(cur)
        return out


def write_pdf(path: Path, doc: Doc, bates: int | None = None) -> int:
    """Writes the document; returns its page count. ``bates``: the first page's Bates number, or None."""
    pages = doc.pages()
    streams = []
    for n, lines in enumerate(pages):
        ops = [("F1", 8, 36, 818, BANNER), ("F1", 8, 470, 818, f"Page {n + 1} of {len(pages)}")]
        if bates is not None:
            ops.append(("F2", 8, 470, 22, f"{PREFIX}{bates + n:06d}"))
        ops += [(f, s, x, y, t) for f, s, x, y, t in lines]
        streams.append("\n".join(f"BT /{f} {s} Tf 1 0 0 1 {x} {y} Tm ({fb._pdf_text(t)}) Tj ET" for f, s, x, y, t in ops)
                       .encode("cp1252", "replace"))
    _pdf2(path, streams)
    return len(pages)


def _pdf2(path: Path, streams: list[bytes]) -> None:
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
                            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
                            b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"]
    kids = []
    for stream in streams:
        kids.append(len(objects) + 1)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                       f"/Contents {len(objects) + 2} 0 R >>".encode())
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects):
        offsets.append(len(data))
        data += f"{i + 1} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    data += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    data += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(data))


def write_docx(path: Path, title: str, paragraphs: list[str], header: str = "") -> None:
    """A Word file like ``demo_case.write_docx`` with an optional header line (the Bates range)."""
    dc.write_docx(path, title, paragraphs)
    if header:
        with zipfile.ZipFile(path) as zf:
            files = {n: zf.read(n) for n in zf.namelist()}
        para = lambda t: f'<w:p><w:r><w:t xml:space="preserve">{escape(t)}</w:t></w:r></w:p>'
        files["word/header1.xml"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                     '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                                     + para(BANNER) + para(header) + '</w:hdr>').encode()
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in files.items():
                info = zipfile.ZipInfo(name, date_time=(2024, 6, 20, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, data)


class Bates:
    """Hands out Bates ranges in production order and records them for the discovery index."""

    def __init__(self):
        self.next = 1
        self.ranges: list[tuple[str, int, int]] = []

    def pdf(self, path: Path, doc: Doc, label: str) -> int:
        n = write_pdf(path, doc, self.next)
        self.ranges.append((label, self.next, self.next + n - 1))
        self.next += n
        return n

    def reserve(self, label: str, pages: int) -> str:
        r = f"{PREFIX}{self.next:06d} to {PREFIX}{self.next + pages - 1:06d}"
        self.ranges.append((label, self.next, self.next + pages - 1))
        self.next += pages
        return r


# ---------------------------------------------------------------------------------------------------------------
# Invented officers, staff and witnesses (the people of the production)

OFFICERS = ["Ofc. R. Danforth #4471-S", "Ofc. K. Treloar #3902", "Ofc. M. Abernethy #4115", "Cpl. J. Siddall #2870",
            "Ofc. T. Wenlock #4630", "Det. Sgt. Paula Grennan #1907", "Det. A. Morrow-Lisle #2244", "ET B. Quaile #3318"]
BW_STAFF = ["Hollis Varnum (night lead)", "Dana Kowalczyk", "Ray Batista", "Luis Ferreira", "Marcus Odell", "Tiff Ngata",
            "Sal Petrakis", "Corinne Waddell (day manager)", "Glen Ashworth (loss prevention)", "Priya Halloway (HR)",
            "Jerome Tibbins (site security lead)", "Annika Sorell (inventory control)"]
UNITS = ["Unit 1", "Unit 3", "Unit 5", "Unit 7", "Unit 9"]


def _rng(seed: str) -> random.Random:
    import zlib
    return random.Random(zlib.crc32(seed.encode()))


# ---------------------------------------------------------------------------------------------------------------
# The production


def police_report(label: str, day: dt.date) -> Doc:
    """The old one-page report, word for word, followed by its narrative, property detail, canvass and supplements."""
    r = _rng(f"pr-{label}")
    nxt = day + dt.timedelta(days=1)
    doc = Doc(f"Incident report: theft at Brightwater Logistics, night {label}")
    doc.p(dc._police_report(label, day))
    doc.h("Narrative")
    officer = r.choice(OFFICERS[:5])
    doc.p(f"On {nxt:%A %d %B %Y} at approximately 06:14 hours I, {officer}, responded to Brightwater Logistics, 2200 Fenwick "
          f"Ridge Industrial Park, for a report of a commercial theft. I met the day manager, Corinne Waddell, at the front office. "
          f"She stated that the opening crew found the roller door at dock 3 closed but not locked, and that pallet positions in "
          f"aisles {r.randint(11, 19)} and {r.randint(20, 28)} of Unit 7 were empty. She provided the night's inventory exception "
          f"report and a list of serial numbers from the receiving system.")
    doc.p("I walked the dock with Ms. Waddell and the site security lead, Jerome Tibbins. No forced entry was observed at any "
          "door. The dock 3 door control panel showed no fault. Tire impressions on the apron were not suitable for casting due "
          f"to overnight rain ({r.choice(['light', 'steady', 'heavy'])}, per the site's weather log). Camera 4, which covers dock 3, "
          "has been offline since February per Mr. Tibbins; a work order is open with the camera vendor.")
    doc.p(f"Cameras 1, 2 and 6 recorded no vehicle at dock 3 between 22:00 and 05:00. Camera 2 (main gate) recorded "
          f"{r.randint(3, 9)} vehicles entering between 22:00 and 23:00, all identified by the gate log as staff or scheduled "
          "carriers. Copies of the footage were requested and received on a USB drive (property item 3).")
    doc.h("Persons on site during the period")
    doc.table(["Name", "Role", "Shift", "Interviewed"], [
        ["Lena Marsh", "Contract guard (Vantor Security)", "22:00-06:00", f"{nxt:%d %b} 06:40"],
        ["Desmond Okafor", "Night loader", "22:30-06:30", f"{nxt:%d %b} 07:05"],
        ["Hollis Varnum", "Night lead", "22:00-06:30", f"{nxt:%d %b} 07:20"],
        ["Tiff Ngata", "Night loader", "22:30-03:00 (left early)", "by phone"],
        ["Sal Petrakis", "Yard driver", "21:00-05:00", f"{nxt:%d %b} 08:10"]], [18, 34, 22, 14])
    doc.h("Canvass")
    for biz in r.sample(["Fenwick Cold Storage", "Ridgeway Pallet Co.", "Carvell Freight", "Unit 5 (vacant)", "Haskett Plumbing Supply",
                         "Ardent Fasteners"], 4):
        doc.p(f"{biz}: {r.choice(['no one on site overnight', 'night staff saw nothing unusual', 'camera faces away from Unit 7', 'footage overwritten after 7 days, none retained'])}.")
    doc.h("Property detail")
    doc.table(["Line", "Item", "Serial", "Retail"], [[i + 1, item, s, "$" + str({'Torvane 20V hammer drill': 189, 'Keldar 7in circular saw': 129,
               'Lumetra 55in television': 449, 'Torvane 20V impact driver': 149, 'Keldar 10in table saw': 529, 'Lumetra 65in television': 699,
               'Torvane 20V combo kit': 329, 'Lumetra soundbar': 179}[item])] for i, (item, s) in enumerate(dc.serials(label))], [5, 28, 16, 8])
    for k in range(r.randint(2, 3)):
        doc.h(f"Supplement {k + 1}")
        doc.p(r.choice([
            f"Follow-up with Brightwater loss prevention (Glen Ashworth). Mr. Ashworth provided the shrink report for {day:%B %Y} and "
            "stated the company has had unexplained losses at Unit 7 since the start of the year. He believes the losses are internal.",
            "Requested the badge access log for all doors for the period. Mr. Tibbins stated the export would take several days "
            "because the access system vendor must run it.",
            "Contacted the carrier scheduled for dock 3 the following morning. Its driver arrived at 05:50 and found the door closed. "
            "Nothing further.",
            "Checked online marketplaces for the stolen model numbers. Several listings for the same models found; none with a "
            "serial number visible at this time. To be repeated.",
            "Re-interviewed the night lead by phone. He stated he did a walk-through at 23:30 and saw nothing out of place, and "
            "that he spent most of the night in the Unit 3 office on paperwork.",
        ]))
        doc.p(f"{r.choice(OFFICERS[:6])}, {nxt + dt.timedelta(days=r.randint(1, 9)):%d %B %Y}.")
    return doc


def cad_log(seed: str, start: dt.date, days: int, about: dict) -> Doc:
    """Dispatch records for the county's south sector: mostly unrelated calls, the theft calls among them."""
    r = _rng(seed)
    doc = Doc(f"Calder County Emergency Communications: CAD incident log, south sector, {start:%d %B} to "
              f"{start + dt.timedelta(days=days - 1):%d %B %Y}")
    doc.p("Extract produced for discovery. Times are local. Unit codes: P patrol, K9, ET evidence technician, SUP supervisor.")
    kinds = ["ALARM COMMERCIAL", "TRAFFIC STOP", "MV ACCIDENT PDO", "NOISE COMPLAINT", "SUSPICIOUS VEHICLE", "WELFARE CHECK",
             "DOMESTIC VERBAL", "THEFT FROM AUTO", "DISABLED VEHICLE", "ANIMAL COMPLAINT", "FIRE ALARM", "TRESPASS",
             "PARKING COMPLAINT", "911 HANG UP", "LOST PROPERTY", "ASSIST OTHER AGENCY"]
    places = ["Fenwick Ridge Ind Pk", "Calder Mill Rd / Wexmoor Ct", "Tallow Creek Rd 900 blk", "Ferrow Ave / Brandt St",
              "Hobbet Mill Rd", "Quarry Ln 60 blk", "Larkmont Apts", "Tessaly Plaza", "Rte 40 / Halsey", "Wexmoor Park"]
    rows = []
    for k in range(days):
        d = start + dt.timedelta(days=k)
        for _ in range(r.randint(22, 34)):
            t = dt.time(r.randrange(24), r.randrange(60))
            rows.append([f"{d:%m/%d}", f"{t:%H:%M}", f"24-{r.randint(10000, 99999)}", r.choice(kinds), r.choice(places),
                         f"P{r.randint(11, 48)}", r.choice(["CLR", "RPT", "GOA", "CLR", "ADV", "UNF"])])
        if d in about:
            rows.append([f"{d:%m/%d}", "06:11", about[d], "THEFT COMMERCIAL", "Fenwick Ridge Ind Pk Unit 7", "P22/ET", "RPT"])
    rows.sort(key=lambda x: (x[0], x[1]))
    doc.table(["Date", "Time", "Incident", "Type", "Location", "Units", "Disp"], rows, [5, 5, 9, 20, 28, 7, 4])
    return doc


def property_receipt(seed: str, n: int, when: dt.date, items: list[str]) -> Doc:
    r = _rng(seed)
    doc = Doc(f"Calder County Police: evidence and property receipt {n}")
    doc.p(f"Date received: {when:%d %B %Y}. Received by: {r.choice(OFFICERS)}. Storage: {r.choice(['locker 14', 'bulk room B', 'locker 3', 'digital evidence safe'])}.")
    doc.table(["Item", "Description", "Packaging", "Seal"], [[k + 1, it, r.choice(["paper bag", "box", "envelope", "evidence bag"]),
                                                              f"S{r.randint(10000, 99999)}"] for k, it in enumerate(items)], [5, 52, 14, 8])
    doc.h("Chain of custody")
    t = dt.datetime.combine(when, dt.time(9))
    rows = []
    for k in range(r.randint(3, 6)):
        t += dt.timedelta(hours=r.randint(2, 60))
        rows.append([f"{t:%m/%d/%y %H:%M}", r.choice(["Released to", "Returned by", "Checked out", "Received"]), r.choice(OFFICERS),
                     r.choice(["lab request", "photography", "storage", "court", "extraction"])])
    doc.table(["When", "Action", "By", "Purpose"], rows, [15, 13, 32, 12])
    doc.p("I certify the above items were received in the condition described. Signature on file.")
    return doc


def photo_log(seed: str, title: str, when: dt.date, subjects: list[str], count: int) -> Doc:
    r = _rng(seed)
    doc = Doc(f"Photograph log: {title}")
    doc.p(f"Photographer: {r.choice(OFFICERS[5:])}. Camera: county issue, body {r.randint(1000, 9999)}. Date: {when:%d %B %Y}.")
    t = dt.datetime.combine(when, dt.time(r.randint(6, 10), r.randrange(60)))
    rows = []
    for k in range(count):
        t += dt.timedelta(seconds=r.randint(20, 240))
        rows.append([f"{k + 1:03d}", f"{t:%H:%M:%S}", r.choice(subjects), r.choice(["overall", "mid-range", "close-up", "with scale"]),
                     r.choice(["N", "E", "S", "W", "NE", "SW", "-"])])
    doc.table(["No.", "Time", "Subject", "View", "Facing"], rows, [4, 8, 46, 11, 6])
    return doc


def lab_report(seed: str, n: int, when: dt.date, items: list[str], finding: str) -> Doc:
    r = _rng(seed)
    doc = Doc(f"Calder County Forensic Services: laboratory report {n}")
    doc.p(f"Request received {when:%d %B %Y}. Examiner: {r.choice(['L. Brandvold', 'C. Iyengar-Moss', 'T. Haverstock'])}, latent print unit.")
    doc.h("Items examined")
    for it in items:
        doc.p(f"- {it}")
    doc.h("Methods")
    doc.p("Visual examination; cyanoacrylate fuming; fluorescent powder; alternate light source. Comparisons in the automated "
          "fingerprint system against the county database.")
    doc.h("Results")
    doc.p(finding)
    doc.p("This report reflects the examiner's opinion at the time of examination. Retained items are returned to the property room.")
    return doc


def tower_tables(seed: str) -> Doc:
    """The cell-site report at its real length: the old text word for word, then the tower list and the call records."""
    r = _rng(seed)
    doc = Doc("Historical cell-site analysis: number 443-555-0131")
    old = ["Prepared for the State by an analyst of the Regional Intelligence Unit (synthetic).",
           "Records: call detail records of 443-555-0131, 1 March to 14 June 2024, with serving cell and sector.",
           "On each of the five theft nights, the phone's evening activity used cell 4471, sector 2.",
           "Sector 4471-2 covers Ruiz Auto & Tire at 4410 Calder Mill Road. In the analyst's opinion the phone's location is "
           "consistent with the garage on each of those nights.",
           "Coverage note (appendix B): sector 4471-2 also covers the residential area east of Calder Mill Road, including "
           "Larkmont Apartments, 18 Wexmoor Court. The sector is about 2.1 km deep.",
           "Activity after midnight on the theft nights used cell 5180 sector 1 (Fenwick Ridge Industrial Park) and cell 6022 "
           "sector 3 (Tallow Creek Road). These are not discussed in the opinion.",
           "No drive test was done."]
    doc.p("\n".join(old))
    doc.h("Analyst's qualifications")
    doc.p("The analyst has completed the carrier records course and the regional unit's internal training, and has prepared "
          "cell-site reports in more than forty cases. The analyst has not testified as an expert in this county before.")
    doc.h("Methodology")
    doc.p("Call detail records were received from the carrier in spreadsheet form under court order. Each record gives the "
          "date and time, the other number, the direction, the duration and the first and last serving cell and sector. "
          "Tower locations and sector azimuths come from the carrier's tower list as of 1 June 2024. Each sector is drawn as a "
          "120-degree wedge from the tower to its estimated reach. No account is taken of terrain, building density or load.")
    doc.h("Appendix A: tower list")
    towers = []
    for k in range(64):
        cid = r.choice([4471, 5180, 6022]) if k < 3 else r.randint(3000, 7999)
        cid = [4471, 5180, 6022][k] if k < 3 else cid
        towers.append([cid, f"{39.2 + r.random() * 0.2:.5f}", f"{-76.8 + r.random() * 0.3:.5f}", ", ".join(str(a) for a in (r.randint(0, 119), r.randint(120, 239), r.randint(240, 359))),
                       f"{r.uniform(0.8, 4.5):.1f} km", r.choice(["LTE B2/B66", "LTE B12", "5G n71", "LTE B4"])])
    doc.table(["Cell", "Lat", "Lon", "Azimuths", "Reach", "Bands"], towers, [6, 9, 10, 12, 8, 11])
    doc.h("Appendix C: call detail records, 1 March to 14 June 2024")
    rows = []
    d = dt.date(2024, 3, 1)
    others = ["+14435550142", "+14105550161", "+14105550171", "+18005550100", "+12405550133", "+16105550177"]
    while d <= dt.date(2024, 6, 14):
        for _ in range(r.randint(0, 5)):
            t = dt.time(r.randrange(7, 24), r.randrange(60))
            cell = r.choice([4471, 4471, 4471, 5180, 6022, r.randint(3000, 7999)])
            rows.append([f"{d:%m/%d/%y}", f"{t:%H:%M}", r.choice(others), r.choice(["MO", "MT", "SMS-O", "SMS-T"]),
                         r.randint(0, 600), f"{cell}-{r.randint(1, 3)}"])
        d += dt.timedelta(days=1)
    doc.table(["Date", "Time", "Other", "Dir", "Secs", "Cell-sec"], rows, [9, 6, 13, 6, 5, 9])
    return doc


def warrant_packet() -> Doc:
    doc = Doc("Application and affidavit for search warrant")
    old = ["Affiant: Det. Sgt. Paula Grennan (synthetic), Property Crimes Unit.",
           "Premises: Ruiz Auto & Tire, 4410 Calder Mill Road, including service bays 1 to 4, the office, and a white tow truck, "
           "Maryland plate 7TW-0142, with RUIZ AUTO & TIRE on both doors.",
           "Probable cause: a cooperating witness (CW-1) states that after each of five thefts from Brightwater Logistics the goods "
           "were driven to bay 4 of Ruiz Auto & Tire and left with the owner, Mateo Ruiz, who sold them on.",
           "Contract guard Lena Marsh states she saw a white tow truck with RUIZ on the door near the east fence on 1 June at about 01:00.",
           "Bank records show monthly payments of $650 from Travis Kell to Ruiz Auto & Tire. The affiant believes these are payments "
           "for receiving stolen goods.",
           "Sworn 13 June 2024."]
    doc.p("\n".join(old))
    doc.h("Affiant's training and experience")
    doc.p("Your affiant has been a sworn officer of the Calder County Police Department for nineteen years, the last eight in the "
          "Property Crimes Unit. Your affiant has investigated more than two hundred thefts from commercial premises and is "
          "familiar with the ways stolen goods are stored and resold, including through garages, storage units, pawn shops and "
          "online marketplaces. In your affiant's experience persons receiving stolen goods often disguise payments as rent or "
          "wages, keep goods for a short time before resale, and use prepaid telephones to communicate.")
    doc.h("Details of the investigation")
    for label, day in dc.NIGHTS:
        doc.p(f"On the night of {day:%d %B %Y} into the following morning, property was stolen from Unit 7 of Brightwater "
              f"Logistics (see incident report for night {label}). The losses were reported by the day manager the next morning.")
    doc.p("On 10 June 2024 CW-1 was interviewed in the presence of counsel and agreed to provide information. CW-1 named the "
          "owner of Ruiz Auto & Tire as the person who received the goods. CW-1 provided the number of a prepaid phone said to "
          "be used to reach the owner. Records of that number were requested from the carrier.")
    doc.p("On 12 June 2024 your affiant interviewed Lena Marsh, the contract guard on duty on the night of 31 May. Her account "
          "is set out above. Your affiant has not yet obtained a written statement from the night lead or the yard driver.")
    doc.h("Items to be seized")
    for it in ["Power tools, televisions and audio equipment of the makes on the attached loss lists, and their packaging.",
               "Records of the purchase, sale or storage of such goods, on paper or electronic.",
               "Mobile telephones, including prepaid telephones, and their contents.",
               "Keys, padlocks and access codes for service bays and storage units.",
               "Currency in excess of $1,000."]:
        doc.p(f"- {it}")
    doc.br()
    doc.h("Search and seizure warrant")
    doc.p("To any police officer of Calder County: an application having been made under oath, you are commanded to search the "
          "premises described and to seize the items described, within fifteen days. Issued 13 June 2024 at 16:40 by a judge of "
          "the District Court for Calder County (synthetic).")
    doc.br()
    doc.h("Return")
    doc.p("Executed 14 June 2024 06:05 to 09:40. A copy of the warrant and an inventory were left with Mateo Ruiz. Inventory "
          "attached as a separate document (search warrant return and inventory, 14 June 2024).")
    return doc


def search_inventory() -> Doc:
    doc = Doc("Search warrant return and inventory, 14 June 2024")
    doc.p("\n".join([
        "Executed 14 June 2024 06:05 to 09:40. Owner Mateo Ruiz present, arrested 07:15.",
        "Item 1: one prepaid mobile phone, black, found in the glovebox of the tow truck (plate 7TW-0142). Powered on. Number 443-555-0131.",
        f"Item 2: {dc.GARAGE_TOOLS[0][0]}, serial {dc.GARAGE_TOOLS[0][1]}, on the bench in bay 2.",
        f"Item 3: {dc.GARAGE_TOOLS[1][0]}, serial {dc.GARAGE_TOOLS[1][1]}, on the bench in bay 2.",
        "Item 4: receipt, Penn's Used Tools, 22 May 2024, two used power tools, $240.00 paid by card, in the office desk.",
        "Item 5: bay 4: padlock (key held by the tenant per the owner), two empty pallets, shrink-wrap offcuts.",
        "Item 6: Mateo Ruiz's iPhone, from his person.",
        "No property matching the Brightwater loss lists was found."]))
    doc.h("Search team and assignments")
    doc.table(["Officer", "Assignment"], [[o, a] for o, a in zip(OFFICERS, ["entry", "office", "bays 1-2", "bays 3-4", "tow truck",
                                                                          "lead / scribe", "photographs", "evidence collection"])], [36, 30])
    doc.h("Areas searched, nothing seized")
    for a in ["Bay 1: customer vehicle on lift (Honda Odyssey, work order 2291). Tool chests, parts shelving.",
              "Bay 3: tire machine, balancer, used tire racks (about 140 tires).", "Office: desk, two filing cabinets, safe (opened by owner; "
              "$412 in cash, business papers).", "Yard: four customer vehicles, two scrap vehicles, a parts trailer (unlocked, auto parts only).",
              "Tow truck cab: paperwork, a jacket, a phone charger, receipts (fuel), a flashlight."]:
        doc.p(a)
    return doc


def discovery_index(bates: "Bates") -> Doc:
    doc = Doc("State's discovery index, production 1")
    doc.p("\n".join([
        "State v. Mateo Ruiz (synthetic), case 03-K-24-001187.",
        "1. Police incident reports, five nights (5 files). 2. Search warrant affidavit and return. 3. Proffer of CW-1. "
        "4. Interview and written statement of L. Marsh. 5. Cell-site report, 443-555-0131. 6. Bank records: Kestrel Point Bank "
        "(T. Kell), Larkfield Tradesmen Credit Union (M. Ruiz; Ruiz Auto & Tire LLC). 7. Brightwater badge log.",
        "8. Mobile device extractions (7): E-1 iPhone of M. Ruiz; E-2 Android of T. Kell; E-3 prepaid phone from tow truck; "
        "E-4 D. Okafor (consent); E-5 B. Cole (consent); E-6 L. Marsh (consent); E-7 second handset recovered from T. Kell's vehicle.",
        "Items produced on disc 2: E-1 to E-6."]))
    doc.h("Bates ranges")
    doc.table(["Item", "First", "Last", "Pages"], [[lab, f"{PREFIX}{a:06d}", f"{PREFIX}{b:06d}", b - a + 1] for lab, a, b in bates.ranges],
              [52, 17, 17, 5])
    return doc


HR_POLICIES = [
    ("Attendance and punctuality", "Employees are expected to arrive at their assigned area by the start of the shift. Three late "
     "arrivals in a rolling ninety days lead to a documented conversation; six lead to a written warning."),
    ("Access badges", "Each employee receives one badge. Badges may not be lent. A lost badge is reported to site security the "
     "same shift. On separation, HR asks site security to deactivate the badge at all doors."),
    ("Inventory shrink", "Unexplained loss above the monthly threshold is reviewed by loss prevention, which may interview staff "
     "and review access records. Employees must cooperate with an internal review."),
    ("Overtime", "Overtime is offered by seniority on the posted sheet. Mandatory overtime is announced at least one shift ahead."),
]


def hr_file(name: str, role: str, start: dt.date, events: list[tuple], seed: str) -> Doc:
    r = _rng(seed)
    doc = Doc(f"Brightwater Logistics: personnel file extract, {name}")
    doc.p(f"Position: {role}. Hire date: {start:%d %B %Y}. Site: Fenwick Ridge, Unit 7. Shift: B (nights).")
    doc.h("Personnel actions")
    doc.table(["Date", "Action", "Note"], [[f"{d:%m/%d/%Y}", a, n] for d, a, n in events], [11, 22, 60])
    doc.h("Timesheet summary")
    rows = []
    d = dt.date(2023, 1, 2)
    while d < min(dt.date(2024, 6, 30), events[-1][0] + dt.timedelta(days=7)):
        rows.append([f"{d:%m/%d/%Y}", r.randint(34, 40), r.choice([0, 0, 0, 2, 4, 6, 8]), r.choice(["", "", "", "late 1", "sick 1", "PTO 1"])])
        d += dt.timedelta(days=7)
    doc.table(["Week of", "Reg hrs", "OT hrs", "Exceptions"], rows, [11, 8, 7, 12])
    doc.h("Policies acknowledged")
    for t, body in HR_POLICIES:
        doc.p(f"{t}. {body}")
    return doc


def investigation_file(seed: str) -> list[tuple[str, Doc]]:
    """Brightwater's internal investigation: shrink reports by month, staff interview notes, a closing memo."""
    r = _rng(seed)
    out = []
    for y, m in [(2023, k) for k in range(1, 13)] + [(2024, k) for k in range(1, 7)]:
        doc = Doc(f"Brightwater Logistics loss prevention: Unit 7 shrink report, {dt.date(y, m, 1):%B %Y}")
        doc.p("Prepared by inventory control. Shrink is the value of units the system expects and the count does not find.")
        rows = []
        for sku in range(r.randint(70, 100)):
            exp = r.randint(80, 900)
            lost = r.choice([0, 0, 0, 1, 2, 3, 5]) + (r.randint(8, 30) if (y, m) in ((2024, 3), (2024, 4), (2024, 5)) and sku < 4 else 0)
            rows.append([f"SKU-{r.randint(100000, 999999)}", r.choice(["power tools", "TV 55", "TV 65", "audio", "small appliance", "garden",
                                                                     "fasteners", "paint", "lighting"]), exp, exp - lost, lost])
        doc.table(["SKU", "Category", "Expected", "Counted", "Short"], rows, [11, 16, 9, 8, 6])
        doc.p(r.choice(["Within threshold.", "Above threshold in power tools; referred to loss prevention.",
                        "Above threshold; count repeated, difference confirmed.", "Within threshold after recount."]))
        out.append((f"bw-shrink-unit7-{y}-{m:02d}.pdf", doc))
    doc = Doc("Brightwater Logistics loss prevention: staff interview notes, Unit 7 losses")
    for name in BW_STAFF[:8]:
        doc.h(name)
        for _ in range(r.randint(3, 6)):
            doc.p(r.choice([
                "Says nights are quiet after 01:00 and the crew often splits between Unit 7 and Unit 3.",
                "Has never seen anyone load a vehicle at dock 3 at night. The door is used for early carriers only.",
                "Mentions the camera on dock 3 has been out for months and nobody fixed it.",
                "Was not working on the nights in question; was on vacation in April.",
                "Says the guard is usually in the gate house and does rounds on the hour.",
                "Thinks the counts were off because of the system migration in January.",
                "Recalls Travis Kell asking about the camera schedule some weeks before he was let go.",
                "Says Desmond Okafor and Travis Kell were close and often took breaks together.",
                "Declined to say more without a union representative present.",
            ]))
    doc.h("Closing memo")
    doc.p("Loss prevention recommends a full access review, restoration of camera 4, and referral of the March to May losses to "
          "the police. The access review is pending the vendor's export. No employee has been disciplined on these losses.")
    out.append(("bw-lp-interview-notes-unit7.pdf", doc))
    return out


CREW_BADGES = [("B-11032", "KELL, TRAVIS"), ("B-20417", "OKAFOR, DESMOND"), ("B-10077", "VARNUM, HOLLIS"),
               ("B-20833", "KOWALCZYK, DANA"), ("B-20118", "BATISTA, RAY"), ("B-20690", "FERREIRA, LUIS"),
               ("B-21102", "ODELL, MARCUS"), ("B-21340", "NGATA, TIFF"), ("B-19921", "PETRAKIS, SAL"),
               ("B-18815", "WADDELL, CORINNE"), ("B-17730", "TIBBINS, JEROME"), ("B-21577", "SORELL, ANNIKA"),
               ("V-0412", "VANTOR GUARD (POOL)"), ("B-21604", "ASHWORTH, GLEN")]


def access_report(seed: str) -> Doc:
    """The access system's printout: every swipe of the B-shift doors, January to June 2024."""
    r = _rng(seed)
    doc = Doc("Brightwater Logistics access control: door events, Unit 7, 1 January to 30 June 2024")
    doc.p("Printed from the access system by site security for the police. Local time. Result 'granted' or 'denied'.")
    rows = []
    nights = {day: label for label, day in dc.NIGHTS}
    d = dt.date(2024, 1, 1)
    while d <= dt.date(2024, 6, 30):
        for badge, name in CREW_BADGES:
            if badge == "B-11032" and d >= dt.date(2024, 4, 20):
                continue
            if r.random() < (0.72 if d.weekday() < 5 else 0.25):
                start = r.choice([21, 22, 22, 22, 6, 7]) if badge not in ("B-18815", "B-21577", "B-21604") else 7
                t1 = dt.datetime.combine(d, dt.time(start, r.randrange(60)))
                rows.append([f"{t1:%Y-%m-%d %H:%M}", badge, name, r.choice(["Staff entrance", "Staff entrance", "Unit 7 office"]), "granted"])
                t2 = t1 + dt.timedelta(hours=8, minutes=r.randrange(-20, 45))
                rows.append([f"{t2:%Y-%m-%d %H:%M}", badge, name, "Staff entrance", "exit"])
        if d in nights:
            nxt = d + dt.timedelta(days=1)
            rows += [[f"{d:%Y-%m-%d} 23:06", "B-11032", "KELL, TRAVIS", "Dock 3", "granted"],
                     [f"{nxt:%Y-%m-%d} 03:12", "B-11032", "KELL, TRAVIS", "Dock 3", "granted"]]
        if r.random() < 0.1:
            rows.append([f"{d:%Y-%m-%d} {r.randrange(24):02d}:{r.randrange(60):02d}", "UNKNOWN", "-", "Dock 1", "denied"])
        d += dt.timedelta(days=1)
    rows.sort(key=lambda x: x[0])
    doc.table(["Time", "Badge", "Holder", "Door", "Result"], rows, [16, 8, 20, 15, 8])
    return doc


WITNESSES = [("Hollis Varnum", "night lead"), ("Sal Petrakis", "yard driver"), ("Tiff Ngata", "night loader"),
             ("Corinne Waddell", "day manager"), ("Jerome Tibbins", "site security lead"), ("Annika Sorell", "inventory control"),
             ("Glen Ashworth", "loss prevention"), ("Wendell Aske", "carrier driver, Carvell Freight"),
             ("Mirela Dobos", "night cleaner, Fenwick Cold Storage"), ("Harold Vint", "tow customer, 12 April"),
             ("Ray Batista", "dock associate"), ("Dana Kowalczyk", "dock associate"), ("Luis Ferreira", "dock associate"),
             ("Marcus Odell", "dock associate"), ("Bernadette Oyelowo", "Vantor Security dispatcher"),
             ("Kip Lundergan", "neighbour, Wexmoor Court"), ("Stella Fairweather", "Stowell Self Storage manager"),
             ("Ivo Pecanac", "Benchyard trust and safety")]


def witness_statement(k: int, who: str, role: str) -> Doc:
    r = _rng(f"ws{k}")
    doc = Doc(f"Witness statement: {who} ({role})")
    doc.p(f"Taken by {r.choice(OFFICERS[5:])} on {dt.date(2024, 6, 3) + dt.timedelta(days=r.randint(0, 20)):%d %B %Y}. Read back and signed.")
    for _ in range(r.randint(40, 60)):
        doc.p(r.choice([
            "I have worked in this job for a number of years and know the site well.",
            "On the nights I worked, I usually arrived around ten and left after six.",
            "I do not remember anything unusual on the nights you asked me about, but I was not paying attention to the dock.",
            "The camera on dock 3 had been broken since the winter. Everybody knew it.",
            "I never saw a tow truck on the property at night. Carriers come in through the main gate.",
            "Travis Kell was a supervisor. He could be friendly but he kept to himself with a couple of people.",
            "I knew Desmond Okafor from the dock. We talked about football mostly.",
            "I did not see the guard leave the gate house, but I cannot see the gate house from the dock.",
            "There is a lot of traffic on Fenwick Ridge Road at night from the cold storage place.",
            "I was asked to do a recount in April and the power tools came up short again.",
            "I have no knowledge of anyone selling tools from the warehouse.",
            "I was not on shift that night; my timesheet will show it.",
            "I gave my phone number to the detective and said I would help if I could.",
            "We were told by management not to talk about the losses with other staff.",
            "I do not know Mateo Ruiz. I have never been to his garage.",
            "I sometimes take my own car to a garage on Calder Mill Road but I could not tell you the name.",
            "I have read this statement and it is true to the best of my knowledge.",
        ]))
    return doc


def loss_affidavit(label: str, day: dt.date) -> Doc:
    r = _rng(f"loss{label}")
    doc = Doc(f"Affidavit of loss and supporting invoices, night {label}")
    doc.p(f"Brightwater Logistics holds goods for its clients under warehousing agreements. The goods taken on the night of "
          f"{day:%d %B %Y} belonged to the clients below. Values are the clients' invoice costs.")
    rows = []
    for item, s in dc.serials(label):
        rows.append([r.choice(["Torvane Distribution East", "Keldar Tools NA", "Lumetra Home Electronics"]), f"INV-{r.randint(400000, 499999)}",
                     item, s, f"${r.randint(80, 520)}.00"])
    doc.table(["Client", "Invoice", "Item", "Serial", "Cost"], rows, [26, 11, 26, 14, 9])
    doc.p("Signed by the client relations manager of Brightwater Logistics before a notary (synthetic).")
    return doc


def handbook() -> Doc:
    doc = Doc("Brightwater Logistics employee handbook: extract produced to the police")
    r = _rng("handbook")
    topics = ["Purpose", "Equal opportunity", "Hours of work", "Breaks", "Overtime", "Attendance", "Leave", "Holidays",
              "Safety on the dock", "Powered industrial trucks", "Hazard reporting", "Personal phones", "Visitors", "Access badges",
              "Inventory integrity", "Gifts and conflicts of interest", "Discipline", "Separation", "Company property", "Grievances"]
    sentences = ["Employees must follow the posted procedures for their area.", "A supervisor may grant an exception in writing.",
                 "Questions should be raised with HR or the site manager.", "Repeated breaches may lead to discipline up to dismissal.",
                 "The company may change this policy with notice.", "Records are kept for the period required by law.",
                 "Training is provided at hire and refreshed every year.", "Employees must report a hazard before the end of the shift.",
                 "Personal phones may not be used while operating equipment.", "Visitors must sign in at the gate house and wear a pass."]
    for t in topics:
        doc.h(t)
        for _ in range(r.randint(10, 18)):
            doc.p(r.choice(sentences))
    for t, body in HR_POLICIES:
        doc.h(t)
        doc.p(body)
    return doc


def guard_dar(week: dt.date) -> Doc:
    r = _rng(f"dar{week}")
    doc = Doc(f"Vantor Security: daily activity reports, Brightwater gate house, week of {week:%d %B %Y}")
    rows = []
    nights = {day for _, day in dc.NIGHTS}
    for k in range(7):
        d = week + dt.timedelta(days=k)
        guard = "L. MARSH" if d.weekday() < 5 else r.choice(["O. BRANNIGAN", "R. ESQUIVEL", "C. NWOSU"])
        for h in [22, 23, 0, 1, 2, 3, 4, 5]:
            note = r.choice(["Round complete, all doors secure", "Round complete", "Gate check, no traffic", "Carrier in, logged",
                             "Round complete, dock lights on", "Radio check OK"])
            if d in nights and guard == "L. MARSH" and h == 1:
                note = "Round complete, no vehicles seen"
            rows.append([f"{d:%m/%d}", f"{h:02d}:{r.randrange(0, 15):02d}", guard, note])
    doc.table(["Date", "Time", "Officer", "Entry"], rows, [6, 6, 13, 50])
    return doc


def gate_log(seed: str) -> Doc:
    r = _rng(seed)
    doc = Doc("Brightwater Logistics: vehicle gate log, 1 January to 30 June 2024")
    doc.p("Kept by the guard on duty. Carriers, staff vehicles and visitors.")
    rows = []
    d = dt.date(2024, 1, 1)
    carriers = ["Carvell Freight", "Ridgeway Haulage", "Marrowby Express", "Fenmore Logistics", "Quarrow LTL"]
    while d <= dt.date(2024, 6, 30):
        for _ in range(r.randint(8, 16)):
            t = dt.time(r.randrange(24), r.randrange(60))
            rows.append([f"{d:%m/%d}", f"{t:%H:%M}", r.choice(carriers + ["staff", "staff", "visitor"]),
                         f"{r.randint(1, 9)}{r.choice('ABCDEFGHJK')}{r.choice('LMNPRSTVW')}-{r.randint(1000, 9999)}", r.choice(["in", "out"])])
        d += dt.timedelta(days=1)
    rows.sort(key=lambda x: (x[0], x[1]))
    doc.table(["Date", "Time", "Company", "Plate", "Dir"], rows, [6, 6, 20, 10, 4])
    return doc


def tower_dump(seed: str) -> Doc:
    """Every number the carrier saw on cell 4471 sector 2, 22:00 to 04:00 on each theft night: busy, residential."""
    r = _rng(seed)
    doc = Doc("Carrier tower dump: cell 4471 sector 2, 22:00 to 04:00 on 15 Mar, 12 Apr, 3 May, 17 May and 31 May 2024")
    doc.p("Produced by the carrier under court order. Each row is one network event. The sector covers Calder Mill Road and the "
          "residential streets east of it.")
    import realcase_main as rm
    pool = [rm.noise_number(2000 + k) for k in range(700)]
    rows = []
    for _, day in dc.NIGHTS:
        for _ in range(r.randint(380, 460)):
            t = dt.datetime.combine(day, dt.time(22)) + dt.timedelta(seconds=r.randrange(6 * 3600))
            rows.append([f"{t:%m/%d %H:%M:%S}", r.choice(pool), r.choice(["voice", "SMS", "data", "data", "data"]), r.randint(0, 900)])
        for hh, mm in ((22, 41), (23, 2), (23, 37)):
            rows.append([f"{day:%m/%d} {hh}:{mm}:00", "+14435550131", "SMS", 0])
    rows.sort(key=lambda x: x[0])
    doc.table(["Time", "Number", "Type", "Secs"], rows, [15, 13, 6, 5])
    return doc


def benchyard_return(seed: str) -> Doc:
    r = _rng(seed)
    doc = Doc("Benchyard Marketplace: subpoena return, seller account Penn's Used Tools")
    doc.p("Account opened 2019. Seller of record: Gary Penn. Payouts to Old Ferrow Savings Bank account ending 0931. The listing "
          "history below is the account's full history for January 2023 to June 2024 as kept by the marketplace.")
    rows = []
    d = dt.date(2023, 1, 2)
    items = ["Torvane 20V drill", "Keldar circular saw", "Lumetra 50in TV", "socket set", "air compressor", "tile saw", "shop vac",
             "miter saw", "generator", "pressure washer", "jigsaw", "router table", "bench grinder", "ladder 24ft"]
    while d <= dt.date(2024, 6, 30):
        for _ in range(r.randint(0, 3)):
            rows.append([f"{d:%Y-%m-%d}", r.choice(items), f"${r.randint(25, 420)}", r.choice(["sold", "sold", "expired", "removed"]),
                         r.choice(["", "", "", "serial in photo"])])
        d += dt.timedelta(days=1)
    doc.table(["Listed", "Title", "Price", "Status", "Note"], rows, [11, 22, 7, 8, 16])
    return doc


def production(out: Path) -> dict:
    """Rewrites the State's planted documents at full length with Bates numbers and adds the rest of the production."""
    d = out / "documents"
    p = d / "production"
    bates = Bates()
    made = {}
    for label, day in dc.NIGHTS:
        name = f"police-report-{label}-{day + dt.timedelta(days=1):%Y-%m-%d}.pdf"
        bates.pdf(d / name, police_report(label, day), f"Incident report {label}")
        made[label] = f"documents/{name}"
    night_days = {day + dt.timedelta(days=1): f"24-0{1100 + i * 37}" for i, (_, day) in enumerate(dc.NIGHTS)}
    for k in range(12):
        start = dt.date(2024, 1, 15) + dt.timedelta(days=15 * k)
        bates.pdf(p / f"cad-log-south-{start:%Y-%m-%d}.pdf", cad_log(f"cad{k}", start, 15, night_days), f"CAD log from {start:%d %b}")
    bates.pdf(d / "search-warrant-affidavit-ruiz-garage.pdf", warrant_packet(), "Search warrant, affidavit and return")
    bates.pdf(d / "search-inventory-ruiz-garage-2024-06-14.pdf", search_inventory(), "Search inventory")
    receipts = [
        ("USB drive, camera footage cameras 1, 2, 6, Brightwater, night N1", dt.date(2024, 3, 16)),
        ("Inventory exception report, Unit 7, N2", dt.date(2024, 4, 13)), ("Swabs, dock 3 door handle (2)", dt.date(2024, 5, 4)),
        ("Lift cards, dock 3 control panel (4)", dt.date(2024, 5, 18)), ("USB drive, gate camera, N5", dt.date(2024, 6, 1)),
        ("Prepaid mobile phone, black, tow truck glovebox", dt.date(2024, 6, 14)),
        (f"{dc.GARAGE_TOOLS[0][0]} {dc.GARAGE_TOOLS[0][1]}; {dc.GARAGE_TOOLS[1][0]} {dc.GARAGE_TOOLS[1][1]}", dt.date(2024, 6, 14)),
        ("Receipt, Penn's Used Tools, 22 May 2024", dt.date(2024, 6, 14)), ("iPhone of Mateo Ruiz", dt.date(2024, 6, 14)),
        ("Padlock, bay 4", dt.date(2024, 6, 14)), ("Android phone of Travis Kell (consent)", dt.date(2024, 6, 15)),
        ("Phone of Desmond Okafor (consent)", dt.date(2024, 6, 21)), ("Phone of Brianna Cole (consent)", dt.date(2024, 6, 24)),
        ("Phone of Lena Marsh (consent)", dt.date(2024, 6, 25)), ("Handwritten statement of Lena Marsh", dt.date(2024, 6, 12)),
        ("Second handset, Kell vehicle, under the passenger seat", dt.date(2024, 6, 15)),
    ]
    for k, (item, when) in enumerate(receipts):
        bates.pdf(p / f"property-receipt-{24100 + k}.pdf", property_receipt(f"rc{k}", 24100 + k, when, [item]), f"Property receipt {24100 + k}")
    for k, (title, when, subj, cnt) in enumerate([
            ("Brightwater Unit 7, dock 3, after N1", dt.date(2024, 3, 16), ["dock 3 roller door", "apron", "aisle 14 empty positions", "control panel", "camera 4 housing"], 164),
            ("Brightwater Unit 7 after N3", dt.date(2024, 5, 4), ["dock 3", "empty pallets", "aisle 22", "door handle swab site", "gate house"], 158),
            ("Ruiz Auto & Tire search, 14 June 2024", dt.date(2024, 6, 14), ["bay 4", "bench bay 2", "tow truck cab", "glovebox", "office desk", "yard", "padlock"], 320),
            ("Brightwater east fence and gate, after N5", dt.date(2024, 6, 1), ["east fence", "gate house", "approach road", "fence line from gate house"], 146)]):
        bates.pdf(p / f"photo-log-{k + 1}.pdf", photo_log(f"pl{k}", title, when, subj, cnt), f"Photo log: {title}")
    for k, (items, finding) in enumerate([
            (["Swabs, dock 3 door handle"], "No DNA profile suitable for comparison was obtained."),
            (["Lift cards, dock 3 control panel"], "Two latent prints of value. Identified to Hollis Varnum and Dana Kowalczyk (both employees "
                                                    "with authorised access). No other prints of value."),
            (["Prepaid mobile phone, tow truck glovebox"], "One partial latent print of value on the battery cover. No identification in the "
                                                          "database. Not compared with any named person; no exemplars were submitted."),
            (["Padlock, bay 4"], "No latent prints of value.")]):
        bates.pdf(p / f"lab-report-{3301 + k}.pdf", lab_report(f"lab{k}", 3301 + k, dt.date(2024, 6, 20) + dt.timedelta(days=k), items, finding),
                  f"Lab report {3301 + k}")
    bates.pdf(d / "state-cell-site-report.pdf", tower_tables("cell"), "Cell-site report, 443-555-0131")
    for name, doc in investigation_file("lp"):
        bates.pdf(p / "brightwater-internal" / name, doc, f"Brightwater internal: {doc.title[:40]}")
    hr = [("Travis Kell", "Dock supervisor, B shift", dt.date(2021, 8, 16),
           [(dt.date(2021, 8, 16), "Hire", "Dock associate"), (dt.date(2022, 9, 5), "Promotion", "Dock supervisor, B shift"),
            (dt.date(2023, 6, 12), "Documented conversation", "Late arrivals (3 in 90 days)"),
            (dt.date(2024, 2, 19), "Written warning", "Left the site during shift without notice"),
            (dt.date(2024, 4, 20), "Termination", "Gross misconduct: falsified count sheets. Badge B-11032 deactivation requested.")]),
          ("Desmond Okafor", "Night loader", dt.date(2022, 3, 7),
           [(dt.date(2022, 3, 7), "Hire", "Night loader, B shift"), (dt.date(2023, 3, 7), "Review", "Meets expectations"),
            (dt.date(2024, 3, 7), "Review", "Meets expectations; attendance noted")]),
          ("Hollis Varnum", "Night lead", dt.date(2015, 5, 4),
           [(dt.date(2015, 5, 4), "Hire", "Associate"), (dt.date(2019, 1, 14), "Promotion", "Night lead"),
            (dt.date(2024, 1, 8), "Review", "Exceeds expectations")]),
          ("Tiff Ngata", "Night loader", dt.date(2023, 2, 20),
           [(dt.date(2023, 2, 20), "Hire", "Night loader"), (dt.date(2023, 8, 20), "Probation complete", "")])]
    for name, role, start, events in hr:
        bates.pdf(p / "hr" / f"hr-file-{name.lower().replace(' ', '-')}.pdf", hr_file(name, role, start, events, name), f"HR file: {name}")
    bates.pdf(p / "brightwater-access-report-unit7-2024-h1.pdf", access_report("acc"), "Brightwater access report, Unit 7, Jan-Jun 2024")
    for k, (who, role) in enumerate(WITNESSES):
        bates.pdf(p / "statements" / f"witness-statement-{k + 1:02d}.pdf", witness_statement(k, who, role), f"Witness statement: {who}")
    for k, (label, day) in enumerate(dc.NIGHTS):
        bates.pdf(p / f"loss-affidavit-{label}.pdf", loss_affidavit(label, day), f"Loss affidavit and invoices {label}")
    bates.pdf(p / "hr" / "brightwater-employee-handbook-extract.pdf", handbook(), "Brightwater handbook extract")
    for name, role, start in [("Ray Batista", "Dock associate", dt.date(2019, 6, 3)), ("Dana Kowalczyk", "Dock associate", dt.date(2020, 2, 10)),
                              ("Luis Ferreira", "Dock associate", dt.date(2022, 11, 14)), ("Marcus Odell", "Dock associate", dt.date(2021, 4, 26)),
                              ("Sal Petrakis", "Yard driver", dt.date(2017, 9, 18)), ("Corinne Waddell", "Day manager", dt.date(2012, 3, 5)),
                              ("Jerome Tibbins", "Site security lead", dt.date(2016, 7, 11)), ("Annika Sorell", "Inventory control", dt.date(2020, 10, 19))]:
        bates.pdf(p / "hr" / f"hr-file-{name.lower().replace(' ', '-')}.pdf",
                  hr_file(name, role, start, [(start, "Hire", role), (dt.date(2024, 1, 15), "Review", "Meets expectations")], name), f"HR file: {name}")
    for k in range(26):
        week = dt.date(2024, 1, 1) + dt.timedelta(days=7 * k)
        bates.pdf(p / "vantor" / f"vantor-dar-brightwater-{week:%Y-%m-%d}.pdf", guard_dar(week), f"Vantor daily activity reports, week of {week:%d %b}")
    bates.pdf(p / "brightwater-vehicle-gate-log-2024-h1.pdf", gate_log("gate"), "Brightwater vehicle gate log, Jan-Jun 2024")
    bates.pdf(p / "tower-dump-cell-4471-2-theft-nights.pdf", tower_dump("dump"), "Tower dump, cell 4471 sector 2, theft nights")
    bates.pdf(p / "benchyard-subpoena-return-penns-used-tools.pdf", benchyard_return("by"), "Benchyard subpoena return")
    # the interviews, proffer and statement keep their own files; their ranges sit in the index
    bates.reserve("Proffer of CW-1 (transcript)", 26)
    bates.reserve("Interview of L. Marsh (transcript)", 14)
    bates.reserve("Handwritten statement of L. Marsh", 2)
    bates.pdf(d / "discovery-index-state.pdf", discovery_index(bates), "Discovery index")
    return {"police_reports": made, "bates_last": bates.next - 1, "ranges": bates.ranges}


# ---------------------------------------------------------------------------------------------------------------
# Interviews: hand-written turns where the case turns, ordinary talk around them, the way a transcript reads

HESITATE = ["Um,", "Uh,", "Well,", "I mean,", "Okay, so", "Honestly,", "Let me think.", "Hmm."]
WALKBACK = ["No, wait, that was the Thursday.", "Sorry, I said ten, it was more like eleven.", "Actually, no. Scratch that.",
            "I might be mixing it up with another night.", "Or it could have been the week after, I'm not sure."]


FOLLOW = ["And then?", "Go on.", "Okay.", "What do you mean by that?", "Can you say more about that?", "Why do you say that?",
          "How do you know?", "Who else was there?", "What time was that, roughly?", "Is that normal?", "Okay. Let's go back a second.",
          "You said earlier something different. Which is it?", "Take your time.", "All right."]
SHORT = ["Yeah.", "Right.", "I guess.", "That's it.", "No.", "Yes.", "I don't remember.", "Not really.", "Sure.", "I think so."]

# Grammar for the long, wandering parts of an answer: each witness has its own subjects, places and doings.
TANGENTS = [
    "{when} {who} {did} {where}.",
    "There was one time, {when}, when {who} {did}.",
    "I only know that because {who} {did} {when}.",
    "Not that it matters, but {who} {did} {where} {when}.",
    "It's like {when}, {who} {did}, and nobody said anything.",
    "I remember {when} because of {because}.",
    "{because} was the big thing {when}.",
    "{who} {did}. That's just how it is.",
    "Ask anybody. {who} {did} {where}.",
]
WITNESS = {
    "marsh": dict(when=["on a Tuesday", "back in the winter", "the week of the snow", "around Easter", "after my sister's birthday",
                        "when the heaters broke", "one night in April", "most nights", "the first week of May"],
                  who=["Hollis", "one of the loaders", "the Carvell driver", "Sergeant Mabry", "my sister", "the day manager", "Otis from Vantor", "I"],
                  did=["came by the gate house", "asked about the logbook", "complained about the cameras", "brought coffee",
                       "had to wait at the gate", "called the dispatch line", "did the rounds twice", "sat in the car for a while"],
                  where=["at the start of the shift", "around two", "by the east fence", "out at the barrier", "on the radio", "in the lot"],
                  because=["the rain", "my bad knee", "the dead radio", "payday", "church the next morning",
                           "the broken heater in the gate house", "my son's car"]),
    "kell": dict(when=["in the fall", "last summer", "after New Year's", "when I was still on days", "around Thanksgiving", "most weekends",
                       "when my truck started acting up", "before the promotion"],
                 who=["Bri", "Hollis", "Desmond", "the regional manager", "my brother", "a couple of the guys", "I", "Mateo"],
                 did=["got on me about the counts", "worked doubles", "went to the hoops game", "moved some of my stuff", "covered a shift",
                      "talked about getting out of the warehouse", "fixed the truck", "came by the apartment"],
                 where=["at the dock", "at the garage", "at my place", "out by the yard", "at the bar on Ferrow", "on the phone"],
                 because=["the inventory audit", "my girlfriend's car", "the new system", "overtime", "the Super Bowl", "my lease"]),
    "okafor": dict(when=["last fall", "before the baby came", "on my days off", "in the winter", "most nights", "when Tasha's mom was staying"],
                   who=["Tasha", "Travis", "the lead", "my mum", "the fantasy guys", "I", "Mateo Garza"],
                   did=["worked on my car", "took the baby to the doctor", "picked up extra shifts", "watched the game", "argued about money",
                        "talked about football", "got a ride home"],
                   where=["at his garage", "at home", "at the dock", "after work", "on the group chat", "at the clinic"],
                   because=["the daycare bill", "my car payment", "the playoffs", "my back", "the baby's checkup", "the snow"]),
    "vint": dict(when=["that winter", "years ago", "the week before", "when my wife was in hospital", "on Sundays", "last spring"],
                 who=["my daughter", "Mateo", "my wife", "the neighbour", "the insurance people", "I"],
                 did=["had the brakes done", "drove out to Westvale", "waited up", "called the motor club first", "paid by transfer",
                      "talked about the car"],
                 where=["at the shop", "on Hobbet Mill", "at home", "on the phone", "out by the reservoir"],
                 because=["the cold", "the grandkids", "my hip", "the price of everything", "the reservoir sign", "her birthday"]),
}


def _sentences(text: str) -> str:
    text = re.sub(r"\bi\b", "I", text)
    return re.sub(r"(^|[.?!]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)


def _talk(r: random.Random, bank: list[tuple[str, list[str]]], q: str, a: str, n: int, witness: str = "marsh") -> list[str]:
    """``n`` exchanges: the bank's questions in turn (each asked once before any is asked again), answers that wander
    off into the witness's own life, follow-ups, short answers, hesitations, walk-backs and cross-talk."""
    out, order = [], []
    slots = WITNESS[witness]
    for _ in range(n):
        if not order:
            order = list(range(len(bank)))
            r.shuffle(order)
        kind = r.random()
        if kind < 0.45:
            question, answers = bank[order.pop()]
            ans = rt.expand(r.choice(answers), r, slots)
        else:
            question = r.choice(FOLLOW)
            ans = r.choice(SHORT) if r.random() < 0.35 else ""
        for _ in range(r.choice([0, 0, 0, 1, 1, 2])):
            ans = f"{ans} {rt.expand(r.choice(TANGENTS), r, slots)}".strip()
        ans = ans or r.choice(SHORT)
        ans = ans[0].upper() + ans[1:]
        if r.random() < 0.25:
            ans = f"{r.choice(HESITATE)} {ans[0].lower()}{ans[1:]}"
        if r.random() < 0.06:
            ans = f"{ans} {r.choice(WALKBACK)}"
        if r.random() < 0.05:
            out.append(f"{q}: {question.split('?')[0]} -")
            out.append(f"{a}: [crosstalk] Sorry, go ahead.")
        out.append(f"{q}: {rt.expand(question, r, {})}")
        out.append(f"{a}: {_sentences(ans)}")
        if r.random() < 0.04:
            out.append("[inaudible]")
    return out


MARSH_BANK = [
    ("How long have you worked (nights|at Brightwater)?", ["Going on four years with Vantor. Brightwater the last two.", "Since the spring before last.",
                                                           "About two years at that site. Before that I did the hospital on Ferrow."]),
    ("Walk me through a normal shift.", ["I come on at ten, sign the book, check the gate, then rounds on the hour. Dock side, east fence, back to the gate house.",
                                         "Rounds every hour, write it up, let the carriers in. Most nights nothing happens."]),
    ("Who else is usually there at night?", ["The night lead, Hollis. The loaders. Desmond, Tiff when she's on. Sal in the yard sometimes.",
                                             "A few of the warehouse guys. They stay inside mostly."]),
    ("Can you see dock 3 from the gate house?", ["Not really. You see the corner of the building. Dock 3 is round the side.",
                                                 "If I stand up and lean out, a little. Not from the chair."]),
    ("Do you keep the logbook yourself?", ["Yes. Every round. The company checks it.", "I write it, yes. Sometimes I catch up at the end of the hour."]),
    ("Did you notice anything about the cameras?", ["The one by the dock has been out since winter. I reported it twice.", "I don't watch the cameras. That's not my post."]),
    ("What time do the carriers usually come?", ["First one around five, sometimes earlier. Carvell mostly.", "Before six. Sometimes one at midnight if they're behind."]),
    ("Do you take breaks?", ["At two, about fifteen minutes. I eat in the gate house.", "I'm not supposed to leave the post. I eat at the desk."]),
    ("How do you get to work?", ["My sister drops me off or I drive if the car's working.", "Bus to Fenwick and walk, or my sister."]),
    ("Were you working on (the fifteenth of March|the twelfth of April|the third of May)?", ["I'd have to check the schedule. Probably, I work Monday to Friday mostly.",
                                                                                              "If it was a weekday, yes."]),
    ("Has the company talked to you about the losses?", ["Sergeant Mabry asked us to write everything in the book. That's it.", "Nobody told us much."]),
]

PROFFER_BANK = [
    ("How long did you work at Brightwater?", ["Three years about. Started on the dock, then supervisor.", "Since summer of twenty-one."]),
    ("What were your duties as supervisor?", ["Running B shift. Assigning doors, signing off counts, dealing with the carriers.", "Counts, doors, people. Whatever came up."]),
    ("Who worked your shift?", ["Hollis was the lead, then the dock guys. Desmond, Ray, Dana, Luis, Tiff.", "Same crew mostly. Some temps in the fall."]),
    ("Why were you let go?", ["They said I messed with count sheets. I didn't. They wanted me out.", "Count sheets. It was a setup."]),
    ("Where do you live?", ["Larkmont Apartments, on Wexmoor.", "Wexmoor Court. Three C."]),
    ("What do you drive?", ["A blue pickup. It's in the shop now.", "The pickup. It's been dying on me."]),
    ("How did you know the guard?", ["From the gate. Everybody knows the guard.", "Just to say hi. She's there every night."]),
    ("How often did you go to the garage?", ["A couple of times a week. I keep my stuff in the bay.", "Whenever I needed my tools."]),
    ("Did you ever sell anything online?", ["Old stuff. A grill once.", "Not really. My girlfriend does, clothes and stuff."]),
    ("Do you know Gary Penn?", ["I've been in his shop. Everybody's bought something there.", "I know who he is."]),
    ("What phone do you use?", ["My regular phone. The Android.", "Just the one. Well, and the one I told you about."]),
    ("Do you use Pocketwire?", ["Everybody does. For splitting stuff.", "Sometimes. Paying people back."]),
]

DEFENCE_OKAFOR_BANK = [
    ("How long have you worked at Brightwater?", ["Two years in March.", "Since twenty-two."]),
    ("What's a normal night for you?", ["Load, unload, wrap pallets. Break at two. Out at six-thirty.", "Same thing every night, honestly."]),
    ("How well did you know Travis Kell?", ["He was my supervisor. We'd talk.", "Work friends. I don't know about outside work."]),
    ("Do you know Mateo Ruiz?", ["No. Never met him.", "Only from the news."]),
    ("Have you been to Ruiz Auto & Tire?", ["No. I take my car to a guy, Mateo, but that's a different Mateo. Garza.", "No, I use a mechanic friend."]),
    ("Do you have a second phone?", ["I'd rather not answer that.", "My lawyer said not to talk about phones."]),
    ("Did Travis ever pay you money?", ["I'm not answering that.", "He owed me for stuff, football bets. That's it."]),
    ("Your badge was used on the theft nights. Were you working?", ["I work nights. So yes, I was there.", "I was on the schedule, so yeah."]),
    ("What's your partner's name?", ["Tasha. We have a baby boy.", "Leave my family out of it."]),
]

DEFENCE_VINT_BANK = [
    ("How long have you lived on Cradlemere Lane?", ["Twenty-two years.", "Since my wife and I bought it in oh-two."]),
    ("What were you doing on Hobbet Mill Road that night?", ["Coming back from my daughter's in Westvale. The car just quit.", "Driving home late from my daughter's."]),
    ("Why did you call Ruiz Auto & Tire?", ["He fixed my brakes last year. Good man. I had his number.", "I had the card in my wallet."]),
    ("How long did you wait?", ["Forty minutes, maybe a bit more.", "Felt like an hour. It was cold."]),
    ("Who came?", ["Mateo himself, in the white truck.", "The owner. Mateo."]),
    ("Did he leave you at any point?", ["No, he drove me and the car home. Stayed till it was off the truck.", "Not once."]),
    ("What time did you get home?", ["After one. My wife was still up, she'll tell you.", "Past one in the morning."]),
    ("How did you pay?", ["Bank transfer on the Monday. A hundred and eighty-five.", "I sent the money on the Monday."]),
]


def _doc_lines(doc: Doc, lines: list[str]):
    for line in lines:
        doc.p(line)


def marsh_interview(out: Path) -> int:
    """The guard's police interview: her account of the tow truck comes out only when pressed."""
    r = _rng("marsh-int")
    doc = Doc("Recorded interview: Lena Marsh, 12 June 2024")
    lines = ["Interviewer: Det. Sgt. P. Grennan (synthetic). Witness: Lena Marsh, 52, contract night guard at Brightwater Logistics.",
             "Recording started 14:02. Also present: Det. A. Morrow-Lisle.",
             "Q: Thank you for coming in. You're not in any trouble. We're talking to everybody who works nights out there.",
             "A: Okay. I figured. Is this about the warehouse?",
             "Q: It is. Let's start with you."]
    lines += _talk(r, MARSH_BANK, "Q", "A", 115)
    lines += ["Q: Tell me about the night of 31 May.",
              "A: It was a Friday. Quiet. I did my rounds. I wrote it all in the book.",
              "Q: Anything unusual?",
              "A: Not that I wrote down.",
              "Q: That's not quite what I asked.",
              "A: [pause] I don't want to get anybody in trouble.",
              "Q: Just tell me what you saw.",
              "A: Um, about one, one in the morning, there was a truck out by the east fence. On the road side.",
              "Q: What kind of truck?",
              "A: A tow truck. White.",
              "Q: Did you see any writing on it?",
              "A: I think. Yes. It said RUIZ on the door.",
              "Q: You're sure of the name?",
              "A: I mean, it was dark. The lights by the fence are bad. But I saw RUIZ. That's what I saw.",
              "Q: Did you tell the first officer that, the morning of the first?",
              "A: No. I was scared. I'm telling you now.",
              "Q: Scared of what?",
              "A: Of being the one who says something. People talk out there.",
              "Q: How long was the truck there?",
              "A: A few minutes. Five. Then it went toward Fenwick Road. No, wait, it went the other way. Toward the cold storage.",
              "Q: Did it come onto the property?",
              "A: I didn't see it come in. I can't see the dock from where I sit.",
              "Q: Was anybody in it?",
              "A: I couldn't see who was driving."]
    lines += _talk(r, MARSH_BANK, "Q", "A", 90)
    lines += ["Q: Do you know Travis Kell?",
              "A: He was a supervisor. I don't really know him. I haven't talked to him since he left.",
              "Q: Ever text with him?",
              "A: No. Why would I.",
              "Q: Has anyone paid you anything?",
              "A: No. Nobody pays me except the guard company.",
              "Q: Nobody's sent you money on an app, anything like that?",
              "A: My sister and me split the rent on Pocketwire. That's family.",
              "Q: Anybody else?",
              "A: [pause] No.",
              "Q: Did you talk to anyone about what you'd say today?",
              "A: My sister knows I was coming in. That's all."]
    lines += _talk(r, MARSH_BANK, "Q", "A", 70)
    lines += ["Q: Would you be willing to write down what you told me about the truck?", "A: I guess. Yes.",
              "Recording stopped 15:31. Written statement taken after the recording."]
    _doc_lines(doc, lines)
    return write_pdf(out / "documents" / "marsh-police-interview-2024-06-12.pdf", doc)


def proffer(out: Path) -> int:
    r = _rng("proffer")
    p = ["Present: ASA M. Thorne (synthetic), Det. Sgt. P. Grennan, Travis Kell, his counsel. Recorded. Transcript excerpt.",
         "Present also: Mr. D. Hadlow, counsel for Mr. Kell. Session began 10:12 at the State's Attorney's Office.",
         "THORNE: Mr. Kell, you understand the terms of the proffer letter your counsel went over with you?",
         "KELL: Yeah.",
         "HADLOW: He does. We've been through it twice.",
         "THORNE: Anything you say today can't be used against you directly, but if you lie the agreement is off. Understood?",
         "KELL: Understood."]
    p += _talk(r, PROFFER_BANK, "THORNE", "KELL", 120, "kell")
    p += ["THORNE: Tell us what happened to the goods after each night.",
          "KELL: Every time, we took it to Mateo's garage. Bay 4. Mateo took it from there, he sold it.",
          "GRENNAN: Every time?",
          "KELL: Every time. I said every time.",
          "THORNE: Did you ever rent a storage unit?",
          "KELL: No. Never rented storage. Everything went to the garage.",
          "GRENNAN: Not in your name, not in anybody's name?",
          "HADLOW: He answered the question.",
          "KELL: No storage."]
    p += _talk(r, PROFFER_BANK, "GRENNAN", "KELL", 100, "kell")
    p += ["THORNE: How did you reach Mateo on those nights?",
          "KELL: I called him from the prepaid phone, the one in his truck. That's his phone. He gave me the number.",
          "GRENNAN: When did he give you the number?",
          "KELL: Uh, the start of the year. January. Maybe February.",
          "THORNE: The $650 a month to Ruiz Auto & Tire?",
          "KELL: That was his cut. We called it rent so it looked normal.",
          "GRENNAN: There's a lease, though. Bay 4. From October.",
          "KELL: That was, I mean, that was paper. So it looked right.",
          "THORNE: When did this start?",
          "KELL: March. The first one was the middle of March, a Friday. Then April, then twice in May, then the end of May.",
          "THORNE: Did anyone at the warehouse help?",
          "KELL: Nobody at the warehouse. Just me and Mateo.",
          "GRENNAN: Not the guard? Not anybody on the dock?",
          "KELL: No. Just us. [pause] I'd remember."]
    p += _talk(r, PROFFER_BANK, "THORNE", "KELL", 120, "kell")
    p += ["THORNE: We'll take a break there.", "Session paused 12:47, resumed 13:20."]
    p += _talk(r, PROFFER_BANK, "GRENNAN", "KELL", 100, "kell")
    p += ["THORNE: Anything else you want to tell us today?", "KELL: No. That's it. That's everything.", "Session ended 14:55."]
    write_docx(out / "documents" / "kell-proffer-transcript-2024-06-20.docx", "Proffer session: Travis Kell, 20 June 2024", p,
               header="Production of the State: proffer of CW-1")
    words = sum(len(x.split()) for x in p)
    return words


def defence_interview(out: Path, name: str, file: str, when: str, bank, lines_key: list[str], n: int, witness: str) -> int:
    r = _rng(file)
    doc = Doc(f"Defence interview: {name}, {when}")
    first = name.split()[-1].upper()
    lines = [f"Interviewer: J. Pell, investigator for the defence (synthetic). Interviewee: {name}. Recorded with consent.",
             "PELL: Thanks for talking to me. I work for Mateo Ruiz's lawyer. You don't have to answer anything you don't want to.",
             f"{first}: Okay."]
    lines += _talk(r, bank, "PELL", first, n, witness)
    lines += [x.replace("{F}", first) for x in lines_key]
    lines += _talk(r, bank, "PELL", first, n // 2, witness)
    lines += ["PELL: That's all I have. Thank you.", "Recording stopped."]
    _doc_lines(doc, lines)
    return write_pdf(out / "documents" / "interviews" / file, doc)


def interviews(out: Path) -> dict:
    pages = {"marsh": marsh_interview(out)}
    pages["proffer_words"] = proffer(out)
    pages["okafor"] = defence_interview(out, "Desmond Okafor", "defence-interview-okafor-2024-08-06.pdf", "6 August 2024",
                                        DEFENCE_OKAFOR_BANK, [
                                            "PELL: You've got a contact saved as Mateo with a wrench. Who's that?",
                                            "{F}: Mateo Garza. He fixes my car out of his garage. He's on 443-555-0181. Nothing to do with Ruiz.",
                                            "PELL: The number 443-555-0131. Does it mean anything to you?",
                                            "{F}: [pause] I'm not going to talk about other phones.",
                                            "PELL: It's saved in your phone as Curtis Fallowby.",
                                            "{F}: Curtis. He had that number years ago. I used to buy weed off him. I never deleted it."], 150, "okafor")
    pages["vint"] = defence_interview(out, "Harold Vint", "defence-interview-vint-2024-07-29.pdf", "29 July 2024", DEFENCE_VINT_BANK, [
        "PELL: Can you tell me the time you called the garage?",
        "{F}: Half past ten, a bit after. I'd been sitting there twenty minutes trying to get it to turn over.",
        "PELL: And he was with you until?",
        "{F}: Till the car was in my driveway. After one. He didn't leave me once."], 120, "vint")
    return pages


# ---------------------------------------------------------------------------------------------------------------
# Brightwater's mailbox: the operations mailbox and two managers', as the investigator receives them (.eml files)

BW = "brightwater-logistics.example.com"
MAILERS = {"ops": ("Unit 7 Operations", f"ops-unit7@{BW}"), "waddell": ("Corinne Waddell", f"c.waddell@{BW}"),
           "varnum": ("Hollis Varnum", f"h.varnum@{BW}"), "tibbins": ("Jerome Tibbins", f"j.tibbins@{BW}"),
           "ashworth": ("Glen Ashworth", f"g.ashworth@{BW}"), "hr": ("HR Desk", f"hr@{BW}"), "it": ("IT Service Desk", f"itdesk@{BW}"),
           "sorell": ("Annika Sorell", f"a.sorell@{BW}"), "kell": ("Travis Kell", f"t.kell@{BW}"), "facilities": ("Facilities", f"facilities@{BW}"),
           "safety": ("Safety Committee", f"safety@{BW}"), "payroll": ("Payroll", f"payroll@{BW}"), "regional": ("Owen Castellane", f"o.castellane@{BW}")}
VENDORS = [("Carvell Freight Scheduling", "dispatch@carvellfreight.example.org"), ("Ridgeway Pallet Co.", "billing@ridgewaypallet.example.org"),
           ("Optiguard Cameras", "service@optiguard.example.net"), ("Fenmore Logistics", "appointments@fenmore.example.org"),
           ("Torvane Distribution East", "inbound@torvane-east.example.com"), ("Keldar Tools NA", "logistics@keldar-na.example.com"),
           ("Lumetra Home Electronics", "dc-ops@lumetra.example.com"), ("Haskett Forklift Service", "service@haskettlift.example.net"),
           ("Vantor Security", "accounts@vantorsecurity.example.org"), ("Brisknet Business", "noreply@brisknet.example.net")]

MAIL_KINDS = [  # (senders, subject, body): each subject goes with its own body
    (["ops", "varnum", "kell", "waddell"], "(Shift swap|Coverage needed) {day} {shift}",
     "(Can someone|Could anyone) cover {shift} on {day}? {name} is out (sick|on PTO|for a family thing)."),
    (["ops", "varnum", "kell"], "Swap approved {day}", "{name} and {name2} have agreed to swap {day}. Please update the board."),
    (["varnum", "waddell"], "Swaps reminder", "Reminder: swaps need a lead's OK before the shift, not after. (Thanks.|Please.)"),
    (["vendor"], "(Appointment|Delivery appointment|Pickup) confirmation {po}",
     "Your appointment for {po} is confirmed for {day} at {clock}, door {door}. (Driver will call on arrival.|Please have the door clear.)"),
    (["vendor"], "Load {po} scheduled", "Load {po} ({n} pallets) is scheduled. Please have the dock clear by {clock}."),
    (["vendor"], "Running late {po}", "Carrier is running {mins} minutes late on {po}. (Sorry for the trouble.|New ETA to follow.)"),
    (["vendor"], "Invoice {inv}", "Please find invoice {inv} for {money} attached. Terms net 30."),
    (["vendor"], "Statement of account", "Statement for the month attached. {n} invoices open, total {money}."),
    (["vendor"], "Past due notice {inv}", "Our records show invoice {inv} is past due. Please remit {money} or contact us."),
    (["it"], "Password expiry notice", "Your network password expires in {n} days. Change it from any site PC."),
    (["it"], "Scheduled maintenance {day}", "The warehouse system will be down {day} from {clock} for updates. (Use paper count sheets.|Plan around it.)"),
    (["it"], "Phishing warning", "Do not open emails asking you to confirm payroll details. Report them to the service desk."),
    (["it"], "Scanner firmware update", "RF scanners in Unit 7 will update overnight; expect a restart around {clock}."),
    (["safety"], "Toolbox talk this week", "This week's toolbox talk: (pedestrian lanes on the dock|lifting|battery charging|heat stress). Sign the sheet."),
    (["safety"], "Near miss report door {door}", "A near miss at door {door}: (a pallet jack rolled off the plate|a load shifted|a trailer pulled early). Check the chocks."),
    (["facilities"], "Dock lighting", "Dock lights on the (east|west) side will be replaced {day}."),
    (["safety", "facilities"], "Forklift {n} tagged out", "Forklift {n} is tagged out until the (hydraulic leak|brake|horn) is fixed."),
    (["hr"], "Open enrollment", "Open enrollment runs until {day}. Changes after that wait a year."),
    (["hr"], "Holiday schedule", "The site is closed on the holiday; B shift works the night before."),
    (["payroll"], "Pay date change", "Pay date moves to Thursday this week because of the holiday."),
    (["payroll"], "W-2 forms", "W-2s are available in the portal."),
    (["sorell", "ops"], "Cycle count aisles {aisle}-{aisle2}", "Cycle count for aisles {aisle}-{aisle2} is {day}. Leads, please assign two people."),
    (["sorell"], "Count variance {sku}", "Variance on {sku}: {n} units short. Please recount before end of shift."),
    (["sorell", "varnum"], "Recount {sku}", "Recount done on {sku}. Difference (confirmed, writing it up|resolved, mis-slotted pallet)."),
    (["facilities"], "Work order {inv}", "Work order {inv} opened for the {thing}. Vendor booked for {day}."),
    (["facilities"], "Fixed: {thing}", "The {thing} is fixed. Please report problems to facilities, not on the group chat."),
]
MAIL_SLOTS = {"shift": ["B shift", "nights", "the early shift", "Saturday nights"], "name": ["Ray", "Dana", "Luis", "Tiff", "Marcus", "Sal"],
              "name2": ["Ray", "Dana", "Luis", "Tiff", "Marcus", "Sal"], "door": ["2", "3", "5", "6", "8"],
              "po": lambda r: f"PO{r.randint(4400000, 4699999)}", "inv": lambda r: f"{r.randint(10000, 99999)}",
              "aisle": lambda r: str(r.randint(10, 20)), "aisle2": lambda r: str(r.randint(21, 30)),
              "sku": lambda r: f"SKU-{r.randint(100000, 999999)}", "money": lambda r: f"${r.randint(120, 18000):,}.{r.randint(0, 99):02d}",
              "thing": ["gate house heater", "door 5 roller", "break room microwave", "lot lights", "dock leveller 3"]}


def _eml(path: Path, when: dt.datetime, frm: tuple, to: list[tuple], subject: str, body: str, mid: str, reply_to: str | None = None):
    hdr = [f"From: {frm[0]} <{frm[1]}>", "To: " + ", ".join(f"{n} <{a}>" for n, a in to),
           f"Date: {when.strftime('%a, %d %b %Y %H:%M:%S')} -0400", f"Subject: {subject}", f"Message-ID: <{mid}@{BW}>",
           "MIME-Version: 1.0", "Content-Type: text/plain; charset=utf-8"]
    if reply_to:
        hdr.append(f"In-Reply-To: <{reply_to}@{BW}>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(hdr + ["", BANNER, "", body, "", f"{frm[0]}", "Brightwater Logistics, Fenwick Ridge (synthetic)"]) + "\n",
                    encoding="utf-8")


MATTERING = [  # (local time, from, to, subject, body): the few that matter, among the rest
    (dt.datetime(2024, 2, 6, 9, 12), "tibbins", ["vendor:Optiguard Cameras"], "Camera 4 Unit 7 dock 3 offline",
     "Camera 4 (dock 3) has shown no picture since the weekend. Please send a technician. Ticket BW-CAM-2231."),
    (dt.datetime(2024, 2, 9, 14, 40), "vendor:Optiguard Cameras", ["tibbins"], "Re: Camera 4 Unit 7 dock 3 offline",
     "The camera needs a replacement board. Lead time is six to eight weeks. We will schedule on arrival."),
    (dt.datetime(2024, 2, 21, 23, 55), "kell", ["tibbins"], "dock 3 camera",
     "Jerome, is the dock 3 camera back up yet? Carriers asking. When is the tech coming?"),
    (dt.datetime(2024, 3, 18, 7, 2), "waddell", ["regional", "ashworth"], "Unit 7 theft over the weekend",
     "Police were here Saturday morning. Tools from aisle 14. Camera 4 still out. Report number to follow."),
    (dt.datetime(2024, 4, 20, 17, 44), "tibbins", ["hr"], "Re: Termination: T. Kell, badge B-11032",
     "Got it. The access vendor has to do it remotely. I'll put the request in Monday."),
    (dt.datetime(2024, 5, 6, 8, 30), "ashworth", ["tibbins"], "B-11032",
     "Jerome, did the vendor ever confirm Kell's badge was turned off? The weekend log shows activity I can't explain."),
    (dt.datetime(2024, 5, 9, 16, 5), "tibbins", ["ashworth"], "Re: B-11032",
     "No confirmation yet. Chasing them. I'll export the log when they send it."),
    (dt.datetime(2024, 6, 3, 10, 20), "ashworth", ["regional", "waddell"], "Unit 7 losses: referral",
     "Five incidents since March. Recommending a full access review and referral to the police property crimes unit."),
]


def mailbox(out: Path, n: int = 1500) -> dict:
    r = _rng("mailbox")
    folder = out / "mailbox"
    who = lambda key: next(v for v in VENDORS if v[0] == key.split(":", 1)[1]) if key.startswith("vendor:") else MAILERS[key]
    made = 0
    for k, (when, frm, to, subj, body) in enumerate(MATTERING):
        _eml(folder / f"{when:%Y-%m}" / f"{when:%Y%m%d-%H%M}-{k:04d}.eml", when, who(frm), [who(t) for t in to], subj, body, f"bw-m{k}")
        made += 1
    staff = [v for kk, v in MAILERS.items() if kk not in ("kell",)]
    k = len(MATTERING)
    start = dt.datetime(2023, 1, 2)
    span = (dt.datetime(2024, 8, 30) - start).days
    while made < n:
        senders, subject, bodytmpl = r.choice(MAIL_KINDS)
        when = start + dt.timedelta(days=r.randrange(span), hours=r.randint(6, 21), minutes=r.randrange(60))
        sender_key = r.choice(senders)
        frm = r.choice(VENDORS) if sender_key == "vendor" else MAILERS[sender_key]
        if sender_key == "kell" and when.date() >= dt.date(2024, 4, 20):
            frm = MAILERS["varnum"]
        to = r.sample(staff, r.randint(1, 3))
        subj = rt.expand(subject, r, MAIL_SLOTS)
        body = rt.expand(bodytmpl, r, MAIL_SLOTS)
        mid = f"bw-{k}"
        _eml(folder / f"{when:%Y-%m}" / f"{when:%Y%m%d-%H%M}-{k:04d}.eml", when, frm, to, subj, body, mid)
        made += 1
        k += 1
        if r.random() < 0.25 and made < n:  # a reply in the same thread
            when2 = when + dt.timedelta(minutes=r.randint(5, 600))
            reply = r.choice(["Thanks, noted.", "Done.", "Will do.", "Can we talk about this at the morning meeting?",
                              "Copying the lead.", "Confirmed for our side.", "Who approved this?", "Please resend with the PO number."])
            _eml(folder / f"{when2:%Y-%m}" / f"{when2:%Y%m%d-%H%M}-{k:04d}.eml", when2, to[0], [frm], f"Re: {subj}", reply, f"bw-{k}", reply_to=mid)
            made += 1
            k += 1
    return {"emails": made, "mattering": len(MATTERING)}


# ---------------------------------------------------------------------------------------------------------------
# Business records


def _csv(path: Path, header: list[str], rows: list[list]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([BANNER])
        w.writerow(header)
        w.writerows(rows)


def business(out: Path) -> dict:
    r = _rng("business")
    b = out / "business"
    made = {}
    # Penn's Used Tools: 18 months of listings with the planted rows kept as they were, the sales ledger, supplier invoices
    listings = out / "documents" / "benchyard-listings-export-penns-used-tools.csv"
    planted = list(csv.reader(listings.read_text(encoding="utf-8").splitlines()))[2:]
    items = [("Torvane 18V drill", "TVN18-"), ("Keldar 7in circular saw", "KLD-CS7-"), ("Lumetra 50in television", "LMT50-"),
             ("Ardent socket set", "ARD-SS-"), ("Brisk air compressor", "BRK-AC-"), ("Keldar miter saw", "KLD-MS-"),
             ("Torvane shop vac", "TVN-SV-"), ("Prendle pressure washer", "PRD-PW-"), ("Ardent bench grinder", "ARD-BG-")]
    rows = []
    d = dt.date(2023, 1, 3)
    while d <= dt.date(2024, 6, 28):
        for _ in range(r.randint(0, 3)):
            item, pre = r.choice(items)
            sold = d + dt.timedelta(days=r.randint(1, 20))
            rows.append([f"{d:%Y-%m-%d}", f"{sold:%Y-%m-%d}" if r.random() < 0.8 else "", "Penn's Used Tools", item,
                         f"{pre}{r.randint(10000, 99999)}" if r.random() < 0.6 else "", f"{r.randint(25, 380)}.00",
                         r.choice(["buyer", "J Okonjo", "T Farr", "B Lister", "walk-in", "R Teague", "S Imrie"]) if r.random() < 0.8 else ""])
        d += dt.timedelta(days=1)
    rows = sorted(rows + planted, key=lambda x: x[0])
    _csv(listings, ["listed", "sold", "seller", "item", "serial", "price", "buyer"], rows)
    made["penn_listings"] = len(rows)
    ledger = [[row[1] or row[0], row[3], row[4], row[5], "Benchyard" if r.random() < 0.6 else "in store"] for row in rows if row[1]]
    _csv(b / "penn" / "penns-used-tools-sales-ledger-2023-2024.csv", ["date", "item", "serial", "price", "channel"], ledger)
    for k in range(12):
        when = dt.date(2023, 2, 1) + dt.timedelta(days=45 * k)
        doc = Doc(f"Hollins Estate Auctions: invoice {7710 + k} to Penn's Used Tools")
        doc.p(f"Date: {when:%d %B %Y}. Buyer: Penn's Used Tools, 61 Tessaly Quarry Lane. Paid by check.")
        doc.table(["Lot", "Description", "Qty", "Price"], [[r.randint(100, 999), r.choice(["mixed hand tools", "power tool lot", "garden tools",
                   "shop equipment", "ladders", "compressors"]), r.randint(1, 12), f"${r.randint(40, 900)}"] for _ in range(r.randint(4, 12))],
                  [5, 30, 4, 8])
        write_pdf(b / "penn" / "supplier-invoices" / f"hollins-invoice-{7710 + k}.pdf", doc)
    # Stowell Self Storage: tenant ledger and the gate-code log, all units
    tenants, gate = [], []
    for unit in range(101, 261, 3):
        code = r.randint(1000, 9999)
        rent = r.choice([79, 99, 119, 139, 159, 189])
        start = dt.date(2023, 1, 1) + dt.timedelta(days=r.randint(0, 400))
        d = start
        while d <= dt.date(2024, 8, 31):
            tenants.append([f"{d:%Y-%m-%d}", unit, f"tenant {unit}", f"{rent}.00", r.choice(["card", "card", "ACH", "cash"])])
            d = (d.replace(day=1) + dt.timedelta(days=32)).replace(day=min(start.day, 28))
        for _ in range(r.randint(8, 40)):
            t = dt.datetime.combine(start, dt.time(r.randint(7, 21), r.randrange(60))) + dt.timedelta(days=r.randint(0, 560))
            gate.append([f"{t:%Y-%m-%d %H:%M}", code, unit, "entry"])
    d = dt.date(2024, 2, 2)
    while d <= dt.date(2024, 8, 2):
        tenants.append([f"{d:%Y-%m-%d}", 212, "COLE, BRIANNA", "139.00", "card ending 4471 (TRAVIS KELL)"])
        d = (d.replace(day=1) + dt.timedelta(days=32)).replace(day=2)
    for label, day in dc.NIGHTS:
        nxt = day + dt.timedelta(days=1)
        hhmm = {"N1": "02:41", "N2": "02:38", "N3": "02:50", "N4": "02:44", "N5": "02:47"}[label]
        gate.append([f"{nxt:%Y-%m-%d} {hhmm}", 2120, 212, "entry"])
    for k in range(9):
        t = dt.datetime(2024, 2, 3, 15, 10) + dt.timedelta(days=k * 17 + r.randint(0, 5))
        gate.append([f"{t:%Y-%m-%d %H:%M}", 2120, 212, "entry"])
    _csv(b / "stowell" / "stowell-tenant-ledger-2023-2024.csv", ["date", "unit", "occupant", "amount", "method"], sorted(tenants, key=lambda x: x[0]))
    _csv(b / "stowell" / "stowell-gate-code-log-2023-2024.csv", ["time", "code", "unit", "event"], sorted(gate, key=lambda x: x[0]))
    made["stowell"] = (len(tenants), len(gate))
    # Ruiz Auto & Tire: tow dispatch log, books, invoices
    tows = []
    d = dt.date(2023, 1, 2)
    while d <= dt.date(2024, 6, 13):
        for _ in range(r.choice([0, 0, 1, 1, 1, 2])):
            t = dt.datetime.combine(d, dt.time(r.randint(7, 19), r.randrange(60)))
            tows.append([f"{t:%Y-%m-%d %H:%M}", f"{r.randint(1000, 1186)}", r.choice(["Calder Mill Rd", "Ferrow Ave", "Rte 40", "Wexmoor Park",
                         "Tessaly Plaza", "Brandt St"]), r.choice(["customer", "motor club", "insurer", "police rotation"]), "M. Ruiz", r.choice(["shop", "customer home", "scrap yard"])])
        d += dt.timedelta(days=1)
    tows.append(["2024-04-12 22:31", "1187", "Hobbet Mill Rd past reservoir sign", "customer (H. Vint)", "M. Ruiz", "customer home, 7 Cradlemere Lane"])
    tows.append(["2024-06-08 13:52", "1242", "Ferrow Ave at the light", "customer (T. Kell)", "M. Ruiz", "shop lot"])
    tows.append(["2024-06-10 09:15", "1244", "Calder Mill Rd", "motor club", "M. Ruiz", "shop"])
    tows.append(["2024-06-12 16:40", "1247", "Brandt St", "customer", "M. Ruiz", "customer home"])
    _csv(b / "ruiz" / "ruiz-tow-dispatch-log-2023-2024.csv", ["called", "invoice", "location", "source", "driver", "to"], sorted(tows, key=lambda x: x[0]))
    books = []
    d = dt.date(2023, 1, 2)
    while d <= dt.date(2024, 6, 13):
        if d.weekday() < 6:
            for _ in range(r.randint(2, 6)):
                books.append([f"{d:%Y-%m-%d}", r.choice(["repair", "tires", "inspection", "tow", "parts sale"]), f"{r.randint(40, 1400)}.{r.randint(0, 99):02d}",
                              r.choice(["card", "card", "cash", "check", "insurer"])])
        if d.day == 1 and d >= dt.date(2023, 10, 1):
            books.append([f"{d:%Y-%m-%d}", "bay 4 rent (T. Kell)", "650.00", "transfer"])
        d += dt.timedelta(days=1)
    _csv(b / "ruiz" / "ruiz-auto-books-2023-2024.csv", ["date", "category", "amount", "method"], books)
    for k in range(30):
        when = dt.date(2023, 1, 10) + dt.timedelta(days=17 * k)
        doc = Doc(f"Ruiz Auto & Tire: invoice {900 + k * 9}")
        doc.p(f"Date: {when:%d %B %Y}. Customer: {r.choice(['R. Abara', 'T. Delmonico', 'W. Fusco', 'A. Brandt', 'S. Imrie', 'G. Halvorsen'])}. "
              f"Vehicle: {r.choice(['Civic', 'Camry', 'F-150', 'Odyssey', 'Altima'])}.")
        doc.table(["Line", "Work", "Amount"], [[i + 1, r.choice(["brake pads front", "rotors", "oil change", "tire rotation", "alignment",
                  "battery", "diagnostic", "serpentine belt"]), f"${r.randint(25, 420)}.00"] for i in range(r.randint(1, 5))], [5, 30, 9])
        write_pdf(b / "ruiz" / "invoices" / f"ruiz-invoice-{900 + k * 9}.pdf", doc)
    # Brightwater: roster and the whole-period badge log (the planted rows kept as they are)
    badge = out / "documents" / "brightwater-badge-log-2024.csv"
    planted = list(csv.reader(badge.read_text(encoding="utf-8").splitlines()))[2:]
    brows = []
    d = dt.date(2023, 1, 2)
    while d <= dt.date(2024, 6, 30):
        for bid, name in CREW_BADGES[:12]:
            if bid == "B-11032" and d >= dt.date(2024, 4, 20):
                continue
            if r.random() < (0.7 if d.weekday() < 5 else 0.2):
                h = 7 if bid in ("B-18815", "B-21577") else r.choice([21, 22, 22])
                brows.append([f"{d:%Y-%m-%d} {h:02d}:{r.randrange(60):02d}", bid, name, "Staff entrance", "granted"])
        d += dt.timedelta(days=1)
    _csv(badge, ["timestamp_local", "badge", "holder", "door", "result"], sorted(brows + planted, key=lambda x: x[0]))
    made["badge_rows"] = len(brows) + len(planted)
    _csv(b / "brightwater" / "brightwater-roster-unit7-2024.csv", ["badge", "name", "role", "shift"],
         [[bid, name, r.choice(["associate", "lead", "driver", "manager"]), r.choice(["A", "B"])] for bid, name in CREW_BADGES])
    return made


# ---------------------------------------------------------------------------------------------------------------
# Media


def _jpeg_exif(img, when: dt.datetime, lat: float, lon: float, model: str) -> bytes:
    import io
    from PIL import Image
    exif = Image.Exif()
    exif[0x010F] = "Synthetic"
    exif[0x0110] = model
    exif[0x0132] = when.strftime("%Y:%m:%d %H:%M:%S")
    ifd = exif.get_ifd(0x8769)
    ifd[0x9003] = when.strftime("%Y:%m:%d %H:%M:%S")
    dms = lambda v: (float(abs(v) // 1), float(abs(v) * 60 % 60 // 1), round(abs(v) * 3600 % 60, 2))
    gps = exif.get_ifd(0x8825)
    gps.update({1: "N" if lat >= 0 else "S", 2: dms(lat), 3: "E" if lon >= 0 else "W", 4: dms(lon)})
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=75, exif=exif)
    return buf.getvalue()


def media(out: Path) -> dict:
    try:
        from PIL import Image, ImageDraw
    except ImportError:  # pragma: no cover
        return {"made": 0}
    import realcase_main as rm
    m = out / "media"
    made = 0
    r = _rng("media")
    font = dc._font(18)
    for k in range(30):  # CCTV stills: grey, low detail, the camera's overlay
        cam = r.choice(["CAM 01 LOT", "CAM 02 MAIN GATE", "CAM 06 EAST YARD"])
        when = dt.datetime(2024, 3, 1, 22) + dt.timedelta(hours=r.randint(0, 2400))
        data = rm.scene_jpeg(f"cctv{k}", (704, 480))
        img = Image.open(__import__("io").BytesIO(data)).convert("L").convert("RGB")
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, 704, 26], fill=(0, 0, 0))
        d.text((8, 3), f"{cam}   {when:%Y-%m-%d %H:%M:%S}   BRIGHTWATER U7", fill=(255, 255, 255), font=font)
        path = m / "cctv" / f"{cam.split()[1]}_{when:%Y%m%d_%H%M%S}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        img.save(path, "JPEG", quality=55)
        made += 1
    for k in range(20):  # scene photographs with camera and GPS in their EXIF
        when = dt.datetime(2024, 6, 14, 6, 30) + dt.timedelta(minutes=7 * k)
        img = Image.open(__import__("io").BytesIO(rm.scene_jpeg(f"scene{k}", (1024, 768))))
        path = m / "scene" / f"DSC_{4100 + k}.JPG"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_jpeg_exif(img, when, dc.GARAGE[0] + r.uniform(-2e-4, 2e-4), dc.GARAGE[1] + r.uniform(-2e-4, 2e-4), "County ET camera"))
        made += 1
    voices = 0
    import shutil
    import subprocess
    import tempfile
    ff = shutil.which("ffmpeg")
    notes = [("PTT-20240214-WA0007.opus", "Hey it's me. The heater in the gate house is out again, can you call facilities in the morning. "
              "I'm going to sit in the car for the rounds, it's freezing. Okay. Thanks. Bye."),
             ("PTT-20230911-WA0031.opus", "Mijo, soy tu mamá. Llámame cuando puedas, quiero saber si vienen el domingo. Voy a hacer pozole. "
              "Y dile a Lucía que gracias por las flores. Bueno, te quiero. Adiós."),
             ("PTT-20231127-WA0012.opus", "Babe I'm stuck at the salon, my four o'clock showed up late, so I'll be like an hour behind. "
              "Can you grab the dog food on the way home. The big bag. Love you.")]
    if ff:
        for name, text in notes:
            with tempfile.TemporaryDirectory(prefix="lx-realcase-voice-") as tmp:
                src = Path(tmp) / "t.txt"
                src.write_text(text)
                path = m / "voice-notes" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                rr = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"flite=textfile={src}:voice=slt",
                                     "-af", "apad=pad_dur=8,atempo=0.85", "-c:a", "libopus", "-b:a", "24k", "-map_metadata", "-1",
                                     "-fflags", "+bitexact", "-flags:a", "+bitexact", str(path)], capture_output=True)
                voices += rr.returncode == 0
        # one short video: twelve seconds of the gate camera
        frames = sorted((m / "cctv").glob("MAIN*.jpg"))[:4] or sorted((m / "cctv").glob("*.jpg"))[:4]
        if frames:
            with tempfile.TemporaryDirectory(prefix="lx-realcase-video-") as tmp:
                lst = Path(tmp) / "l.txt"
                lst.write_text("".join(f"file '{f}'\nduration 3\n" for f in frames) + f"file '{frames[-1]}'\n")
                path = m / "video" / "CAM02_MAIN_GATE_20240322_1410.mp4"
                path.parent.mkdir(parents=True, exist_ok=True)
                rr = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                                     "-vf", "scale=704:480,format=yuv420p", "-r", "10", "-c:v", "libx264", "-map_metadata", "-1",
                                     "-fflags", "+bitexact", "-flags:v", "+bitexact", str(path)], capture_output=True)
                made += rr.returncode == 0
    return {"made": made, "voice_notes": voices}
