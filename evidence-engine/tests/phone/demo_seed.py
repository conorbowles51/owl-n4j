"""Seed the demo case's person-built items through the app's own routes, as the jobs login (lx-demo D).

    python3 evidence-engine/tests/phone/demo_seed.py stage1                 # dossiers, tasks, deadline, notes
    python3 evidence-engine/tests/phone/demo_seed.py stage2 [--draft]       # theories, pins, the proffer interview
                                                                            # (--draft: AI claim drafting from it)
    python3 evidence-engine/tests/phone/demo_seed.py machine-text           # the Media screen's batch reading:
                                                                            # image text and voice-note transcripts
    python3 evidence-engine/tests/phone/demo_seed.py photos <out>/documents  # the three drawn exhibit photos, when absent
    python3 evidence-engine/tests/phone/demo_seed.py fund <out>/statements/rosa/rosa-fondos-2024-05.pdf  # when absent
    python3 evidence-engine/tests/phone/demo_seed.py stage3 [--apply]       # the case in progress: dossiers linked to
                                                                            # the graph with collected work, media and
                                                                            # assessments; places put on the map; the
                                                                            # Significant layer; findings (dry run
                                                                            # without --apply)
    python3 evidence-engine/tests/phone/demo_seed.py stage4 [--apply]       # the tools a case uses as it goes: key
                                                                            # dates, a keyword list, a saved subset,
                                                                            # a watched question, instructions on a
                                                                            # folder, an RSMF export
    python3 evidence-engine/tests/phone/demo_seed.py challenge [--apply]    # model readings, paid for: the red cell on
                                                                            # T1 and a capped disconfirm run on T2
    python3 evidence-engine/tests/phone/demo_seed.py retag [--apply]        # rewrite the seed label on items an older
                                                                            # seed wrote (it named the job); dry run
                                                                            # without --apply

Stage 1 needs nothing uploaded; stage 2 runs after the documents, statements and phones are read. Each step reads
first and adds only what is missing, so a rerun changes nothing. Every item is labelled as a seed entry. Drafted
claims and machine text stay labelled as model readings: nothing here confirms anything.

Signs in once with /root/.config/loupe-jobs/login (never printed) and keeps the token in a mode-600 file
($LX_DEMO_TOKEN, default ~/.cache/lx-demo-token.json), signing in again once on a 401. Demo case only.
"""
import json, os, sys, time, uuid, urllib.parse, urllib.request, urllib.error

LOGIN = "/root/.config/loupe-jobs/login"
CACHE = os.environ.get("LX_DEMO_TOKEN", os.path.expanduser("~/.cache/lx-demo-token.json"))
C = os.environ.get("LX_DEMO_CASE", "83554f38-9560-48e6-b5d7-caed2f9df6dd")  # CASES.demo in frontend_v2/journeys/lib.mjs
SEED = "Seed entry for the demo case."
# Older seeds wrote the job's name into the label; anyone walking the demo case saw it (23 Nov). retag() rewrites it.
OLD_SEED = "Seed entry for the demo case (lx-demo)"
# One state file per case: stage 2 reads stage 1's dossier ids, and a copy of the case has its own.
STATE = os.environ.get("LX_DEMO_SEED_STATE", os.path.expanduser(f"~/.cache/lx-demo-seed-{C[:8]}.json"))
def login_fields():
    f = {}
    for line in open(LOGIN):
        if "=" in line:
            k, v = line.split("=", 1); f[k.strip()] = v.strip()
    return f

BASE = (os.environ.get("LX_DEMO_URL") or login_fields()["url"]).rstrip("/")

def _signin():
    f = login_fields()
    req = urllib.request.Request(BASE + "/api/auth/login", data=json.dumps({"username": f["email"], "password": f["password"]}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    body = json.load(urllib.request.urlopen(req, timeout=60))
    tok = body.get("access_token")
    if not tok:
        raise SystemExit("sign-in gave no token (second step?)")
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    fd = os.open(CACHE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, json.dumps({"token": tok}).encode()); os.close(fd)
    return tok

def token():
    try:
        return json.load(open(CACHE))["token"]
    except Exception:
        return _signin()

def call(method, path, body=None, raw=None, ctype="application/json", retry=True):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + token(), **({"Content-Type": ctype} if data is not None else {})})
    try:
        r = urllib.request.urlopen(req, timeout=600)
        txt = r.read()
        return r.status, (json.loads(txt) if txt and txt[:1] in b"[{" else txt.decode(errors="replace"))
    except urllib.error.HTTPError as e:
        if e.code == 401 and retry:
            _signin(); return call(method, path, body, raw, ctype, retry=False)
        return e.code, e.read().decode(errors="replace")[:2000]

def ok(s, r, what):
    if s not in (200, 201):
        raise SystemExit(f"{what}: {s} {str(r)[:300]}")
    return s, r


def stage1():
    out = {}
    # Dossiers: one per person, with numbers, e-mails and addresses (all invented)
    people = [
        ("Mateo Ruiz", "Defendant. Owner of Ruiz Auto & Tire (garage and tow truck).",
         [("phone", "Mobile", "+1 443 555 0112"), ("email", "Personal", "mateo.ruiz@example.com"),
          ("address", "Garage", "Ruiz Auto & Tire, 4410 Calder Mill Road"), ("phone", "Garage", "+1 410 555 0110")]),
        ("Travis Kell", "State's cooperator (CW-1). Former shift supervisor at Brightwater Logistics, fired 20 April 2024. Tenant of bay 4.",
         [("phone", "Mobile", "+1 410 555 0121"), ("email", "Personal", "travis.kell@example.net"),
          ("address", "Home", "Larkmont Apartments 3C, 18 Wexmoor Court")]),
        ("Desmond Okafor", "Night loader at Brightwater Logistics. Two numbers and a Telegram account.",
         [("phone", "Mobile 1", "+1 410 555 0141"), ("phone", "Mobile 2", "+1 443 555 0142"), ("email", "Personal", "d.okafor@example.org")]),
        ("Brianna Cole", "Travis Kell's girlfriend. Storage unit 212 at Stowell Self Storage is in her name.",
         [("phone", "Mobile", "+1 443 555 0151"), ("email", "Personal", "bri.cole@example.com")]),
        ("Lena Marsh", "Contract night guard at Brightwater Logistics; the State's eyewitness.",
         [("phone", "Mobile", "+1 410 555 0161"), ("email", "Personal", "lena.marsh@example.net")]),
        ("Gary Penn", "Owner of Penn's Used Tools, Tessaly Quarry Lane.",
         [("phone", "Mobile", "+1 410 555 0171"), ("email", "Shop", "penn.tools@example.com"),
          ("address", "Shop", "Penn's Used Tools, 61 Tessaly Quarry Lane")]),
    ]
    s, r = ok(*call("GET", f"/api/dossiers?case_id={C}"), "list dossiers")
    have = {d.get("display_name"): d["id"] for d in r.get("dossiers", [])}
    out["dossiers"] = {}
    for name, summary, contacts in people:
        if name not in have:
            s, r = ok(*call("POST", "/api/dossiers", {"case_id": C, "display_name": name, "summary": summary + " " + SEED,
                                                       "contacts": [{"kind": k, "label": l, "value": v} for k, l, v in contacts]}),
                      f"dossier {name}")
            have[name] = r["id"]
        out["dossiers"][name] = have[name]

    # Tasks
    s, r = ok(*call("GET", f"/api/workspace/{C}/tasks"), "list tasks")
    titles = {t["title"] for t in r.get("tasks", [])}
    for title, desc in [("Subpoena Stowell Self Storage for unit 212", "Rental file, gate log and card on file. " + SEED),
                        ("Interview Harold Vint about the 12 April tow", "Confirm call time 22:31 and that Mateo stayed until 01:15. " + SEED),
                        ("Request the seventh extraction (E-7) from the State", "The discovery index lists E-7, a second handset from Kell's vehicle; disc 2 holds E-1 to E-6. " + SEED)]:
        if title not in titles:
            ok(*call("POST", f"/api/workspace/{C}/tasks", {"title": title, "description": desc}), f"task {title}")

    # Deadline
    s, r = ok(*call("GET", f"/api/cases/{C}/deadlines"), "list deadlines")
    if not any(d["name"].startswith("Motion to suppress") for d in r.get("deadlines", [])):
        ok(*call("POST", f"/api/cases/{C}/deadlines", {"name": "Motion to suppress and discovery motion due", "due_date": "2024-08-16"}), "deadline")

    # The case's mandate: the Workspace assistants (claim drafting among them) start only once a case has one
    context = ok(*call("GET", f"/api/workspace/{C}/context"), "case context")[1]
    if not ((context or {}).get("active_mandate") or (context or {}).get("mandate")):
        ok(*call("POST", f"/api/workspace/{C}/context/mandates", {
            "objective": "Defence investigation for Mateo Ruiz: test the State's case that he stored and sold goods stolen from "
                         "Brightwater Logistics, and establish who ran the thefts. " + SEED + " Every person and record in "
                         "this case is invented.",
            "key_questions": ["Where was Mateo Ruiz on each of the five theft nights?",
                              "Whose phone was the prepaid phone found in the tow truck, and when did it enter the truck?",
                              "What are the $650 monthly payments from Travis Kell to Ruiz Auto & Tire?",
                              "Which of the cooperator's claims do the records contradict?",
                              "Was the night guard paid, and when did her account change?"],
            "in_scope": "The State's discovery: six phone extractions, bank records, police reports, the proffer, the "
                        "guard's statements, the cell-site report, Brightwater's mailbox and the businesses' own records.",
            "perspective": "Defence"}), "mandate")

    # Notes
    s, r = ok(*call("GET", f"/api/notebook/{C}/notes"), "list notes")
    bodies = {n.get("title") for n in r.get("notes", [])}
    for title, body in [("Bay 4 lease predates the thefts", "Kell has rented bay 4 since 1 October 2023 at $650 a month. The State calls these payments Mateo's share of the proceeds. " + SEED),
                        ("Glovebox phone timing", "Check where the prepaid phone was before 8 June, the day Mateo towed Kell's car with Kell in the cab. " + SEED)]:
        if title not in bodies:
            ok(*call("POST", f"/api/notebook/{C}/notes", {"title": title, "body": body, "tags": ["demo-seed"]}), f"note {title}")

    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(out, open(STATE, "w"), indent=1)
    print(json.dumps(out))


def stage2():
    D = json.load(open(STATE))["dossiers"]
    log = {}
    s, r = call("GET", f"/api/evidence?case_id={C}")
    ev = {f["original_filename"]: f["id"] for f in r["files"]}
    def E(name):
        return next(v for k, v in ev.items() if k.endswith(name))
    # the ledger route has no paging: one call returns every admitted row (11,453 on the realistic build)
    s, r = call("GET", f"/api/financial/ledger?case_id={C}")
    rows = r.get("transactions", [])
    def T(desc, date=None):
        for t in rows:
            if desc in (t.get("description") or "") and (date is None or t.get("transaction_date", "").startswith(date)):
                return str(t["key"])
        return None
    s, r = call("GET", f"/api/phones?case_id={C}")
    PH = {p["device"]["model"].split("PH")[1][0]: p["extraction_id"] for p in r["phones"]}

    def link(tt, tid, rel, label):
        return {"target_type": tt, "target_id": tid, "relationship": rel, "target_label": label} if tid else None

    theories = [
        ("T1 State's theory: Mateo Ruiz stored the stolen goods in bay 4",
         "The State says the goods went to bay 4 of Ruiz Auto & Tire after each theft and Mateo sold them on; the $650 monthly payments were his share of the proceeds; the glovebox phone was his. " + SEED,
         [link("evidence", E("kell-proffer-transcript-2024-06-20.docx"), "supports", "Kell's proffer"),
          link("evidence", E("marsh-handwritten-statement-2024-06-12.pdf"), "supports", "Marsh's written statement"),
          link("evidence", E("state-cell-site-report.pdf"), "supports", "Cell-site opinion"),
          link("financial_transaction", T("KELL T BAY 4 RENT", "2024-04"), "supports", "$650 credit, 1 April"),
          link("evidence", E("bay4-lease-2023-10-01.pdf"), "contradicts", "Bay 4 lease from October 2023"),
          link("evidence", E("tow-invoice-1187-2024-04-12.pdf"), "contradicts", "Tow job on night N2"),
          link("evidence", E("er-discharge-2024-05-04.pdf"), "contradicts", "Emergency department on night N3"),
          link("evidence", E("search-inventory-ruiz-garage-2024-06-14.pdf"), "contradicts", "No stolen property in the garage"),
          link("phone_extraction", PH.get("1"), "contradicts", "Mateo's phone: no contact with Okafor")]),
        ("T2 Defence theory: Kell's operation; the glovebox phone entered the truck on 8 June",
         "Kell ran the thefts with Okafor and paid the guard; the goods went to storage unit 212 and through Penn's shop. The prepaid phone was Kell's: it sat with his phone in May and June and reached the tow truck when Mateo towed Kell's car on 8 June. " + SEED,
         [link("phone_extraction", PH.get("3"), "supports", "Glovebox phone"),
          link("phone_extraction", PH.get("2"), "supports", "Kell's phone"),
          link("evidence", E("tow-invoice-1242-2024-06-08.pdf"), "supports", "Tow of Kell's car, 8 June"),
          link("evidence", E("stowell-rental-agreement-unit-212.pdf"), "supports", "Unit 212 paid by Kell's card"),
          link("financial_transaction", T("CASH DEPOSIT BR 031"), "supports", "Cash deposit after N3"),
          link("financial_transaction", T("POCKETWIRE TO LENA MARSH", "2024-06"), "supports", "Payment to Marsh after N5"),
          link("phone_extraction", PH.get("5"), "supports", "Brianna's photos in unit 212"),
          link("evidence", E("state-cell-site-report.pdf"), "context", "Sector also covers Kell's apartment"),
          link("evidence", E("kell-proffer-transcript-2024-06-20.docx"), "contradicts", "Kell says the phone was Mateo's")]),
        ("T3 Desmond Okafor as the inside man",
         "Okafor's badge was in on every theft night, he set each night with Kell in the 'night crew' group and received $1,200 two days after each. " + SEED,
         [link("evidence", E("brightwater-badge-log-2024.csv"), "supports", "Badge B-20417 on every night"),
          link("phone_extraction", PH.get("4"), "supports", "Okafor's phone"),
          link("financial_transaction", T("POCKETWIRE TO DESMOND OKAFOR", "2024-03"), "supports", "$1,200 after N1"),
          link("dossier", D["Desmond Okafor"], "context", "Okafor's dossier"),
          link("evidence", E("kell-proffer-transcript-2024-06-20.docx"), "contradicts", "Kell: nobody at the warehouse helped")]),
    ]
    s, r = call("GET", f"/api/workspace/{C}/entries?entry_type=theory")
    have = {e.get("title") for e in r.get("entries", [])}
    log["theories"] = []
    for title, body, links in theories:
        links = [l for l in links if l]
        if title in have:
            continue
        s, r = call("POST", f"/api/workspace/{C}/entries", {"entry_type": "theory", "title": title, "body": body, "tags": ["demo-seed"], "links": links})
        log["theories"].append((title[:3], s, len(links), str(r)[:200] if s >= 300 else r.get("id")))

    # pins
    s, r = call("GET", f"/api/workspace/{C}/pinned")
    pinned = {str(p.get("item_id") or p.get("id")) for p in r.get("pinned_items", [])}
    for name in ("discovery-index-state.pdf", "state-cell-site-report.pdf", "kell-proffer-transcript-2024-06-20.docx"):
        if E(name) not in pinned:
            log.setdefault("pins", []).append(call("POST", f"/api/workspace/{C}/pinned?item_id={E(name)}")[0])

    # the proffer as an interview on Kell's dossier, then AI claim drafting from the document
    s, d = call("GET", f"/api/dossiers/{D['Travis Kell']}")
    interviews = d.get("interviews", []) if isinstance(d, dict) else []
    if not interviews:
        s, r = call("POST", f"/api/dossiers/{D['Travis Kell']}/interviews", {"interview_date": "2024-06-20", "participants": ["ASA M. Thorne", "Det. Sgt. P. Grennan", "Travis Kell", "counsel"],
                     "status": "completed", "working_notes": "Proffer session; transcript in evidence. " + SEED,
                     "evidence_links": [{"target_type": "evidence", "target_id": E("kell-proffer-transcript-2024-06-20.docx")}]})
        log["interview"] = (s, str(r)[:300])
        interviews = [r] if s in (200, 201) else []
    if interviews and "--draft" in sys.argv:
        s, r = call("POST", f"/api/pattern/{C}/claim-drafts", {"dossier_id": D["Travis Kell"], "subject": {"kind": "dossier", "dossier_id": D["Travis Kell"]},
                     "document_ids": [E("kell-proffer-transcript-2024-06-20.docx")]})
        log["draft"] = (s, str(r)[:600])
    print(json.dumps(log, indent=1, default=str))


# Photos whose printed text the field test reads (F20: the serial labels in unit 212). On the realistic case the whole
# batch of 1,055 pictures takes days, so these are asked for one by one, which draws them ahead of the batch.
OCR_FIRST = ["IMG_2041.JPG", "IMG_2188.JPG"]


def machine_text():
    files = Finder().files
    for name in OCR_FIRST:
        if name in files:
            s, r = call("POST", f"/api/phones/media/{files[name]}/derive", {"case_id": C, "kind": "ocr"})
            print("ocr", name, s, json.dumps(r)[:200])
        else:
            print("ocr", name, "not on any phone in this case")
    for kind in ("transcript", "ocr"):
        s, r = call("POST", "/api/phones/media/derive-batches/describe", {"case_id": C, "kind": kind})
        print(kind, s, json.dumps(r)[:300])
        if s == 200 and r.get("eligible"):
            s, r = call("POST", "/api/phones/media/derive-batches",
                        {"case_id": C, "kind": kind, "scope_words": "All phones in the demo case"})
            print(kind, s, json.dumps(r)[:300])


# ---- stage 3: the case in progress -----------------------------------------------------------------------------------
# Everything is found by name in the case it runs on, so the same step serves a copy of the demo case. Nothing here
# confirms a model reading, and T2 is never touched (its six items for and one against are in the answer key).

# The graph item each dossier is about. No document names Gary Penn, so his is added by hand from Mateo's phone contact.
ENTITIES = {
    "Mateo Ruiz": ("Mateo Ruiz", "Person"), "Travis Kell": ("Travis Kell", "Person"),
    "Desmond Okafor": ("Desmond Okafor", "Person"), "Brianna Cole": ("Brianna Cole", "Person"),
    "Lena Marsh": ("Lena Marsh", "Person"), "Gary Penn": ("Gary Penn", "Person"),
}

GARY = ("Saved as \"Gary Penn tools\" on Mateo's phone and \"Gary P\" on Travis Kell's: +1 410 555 0171, penn.tools@example.com. "
        "Added by hand: no document names him.")

# The same thing as the realistic build's reading names it (measured on 83554f38, 18 Dec 2026). The planned name is
# tried first, so the small build keeps its own items.
ALIASES = {
    ("Prepaid phone from tow truck", "Device"): [("Prepaid mobile phone, tow truck glovebox", "Device")],
    ("Ruiz Auto & Tire LLC", "Company"): [("Ruiz Auto & Tire", "Company")],
    ("Penn's Used Tools", "Organization"): [("Penn's Used Tools", "Company")],
    ("Brightwater Logistics", "Company"): [("Brightwater Logistics", "Organization")],
    ("2200 Fenwick Ridge Industrial Park", "Location"): [("Fenwick Ridge Ind Pk", "Location")],
    ("Larkmont Apartments, 18 Wexmoor Court", "Location"): [("Larkmont Apartments", "Location")],
    ("Hobbet Mill Road past the reservoir sign", "Location"): [("Hobbet Mill Rd past reservoir sign", "Location")],
    ("Badge B-11032", "PhysicalEvidence"): [("B-11032", "PhysicalEvidence"), ("Badge B-11032", "Other")],
}

# Places put on the map by hand: (name, type, latitude, longitude, the phones whose own positions give the spot).
PLACES = [
    ("2200 Fenwick Ridge Industrial Park", "Location", 39.220478, -76.660215, "Okafor's and Marsh's phones"),
    ("Ruiz Auto & Tire", "Location", 39.261512, -76.689034, "Mateo's phone"),
    ("Stowell Self Storage, 900 Tallow Creek Road", "Location", 39.317206, -76.553018, "Kell's and Brianna's phones"),
    ("Larkmont Apartments, 18 Wexmoor Court", "Location", 39.266840, -76.679512, "Kell's phone"),
    ("Hobbet Mill Road past the reservoir sign", "Location", 39.438012, -76.810544, "Mateo's phone"),
    ("Ferrow Avenue at the light", "Location", 39.240210, -76.645522, "Mateo's and Kell's phones"),
    ("Ferrowmere Medical Center", "Organization", 39.288503, -76.623911, "Mateo's phone"),
    ("Penn's Used Tools", "Organization", 39.339011, -76.541027, "Kell's phone"),
]

# The Significant layer beyond the six dossier subjects (linking a dossier marks its graph item).
SIGNIFICANT = [
    ("Prepaid phone from tow truck", "Device"), ("Ruiz Auto & Tire LLC", "Company"), ("Ruiz Auto & Tire", "Location"),
    ("Bay 4", "Location"), ("Lease of service bay 4", "Document"), ("Stowell Self Storage", "Company"),
    ("Stowell Self Storage, 900 Tallow Creek Road", "Location"),
    ("Self-storage rental agreement: unit 212", "Document"), ("Penn's Used Tools", "Organization"),
    ("Brightwater Logistics", "Company"), ("2200 Fenwick Ridge Industrial Park", "Location"),
    ("Larkmont Apartments, 18 Wexmoor Court", "Location"), ("Ferrowmere Medical Center", "Organization"),
    ("Hobbet Mill Road past the reservoir sign", "Location"), ("Ferrow Avenue at the light", "Location"),
    ("Badge B-11032", "PhysicalEvidence"),
]
# Dated items for the Timeline in the Significant layer: every event with one of these names, and these payments.
SIGNIFICANT_EVENTS = ("Theft at Brightwater Logistics", "Gate access on", "Tow service call for Travis Kell",
                      "Lucía Ruiz Emergency Department Visit", "Search warrant execution at Ruiz garage",
                      "Sighting of white tow truck near east fence")
SIGNIFICANT_PAYMENTS = ("POCKETWIRE TO LENA MARSH", "POCKETWIRE TO DESMOND OKAFOR", "CASH DEPOSIT", "VINT H TOW INV")
SIGNIFICANT_LINKS = [  # (from, type, to); payments to Marsh and Okafor run through their payment items
    ("Travis Kell", "SENT_PAYMENT", "Ruiz Auto & Tire LLC"), ("Travis Kell", "SENT_PAYMENT", "Stowell Self Storage"),
    ("Travis Kell", "COMMUNICATED_WITH", "Lena Marsh"), ("Travis Kell", "COMMUNICATED_WITH", "Desmond Okafor"),
]


def dossier_plan(E, T, M, F):
    """Per dossier: collected work, media and an assessment. E: evidence id by file name; T: payment id; M: message id;
    F: phone file id. Pure, so the test can read it."""
    ev = lambda name, label, rel: ("evidence", E(name), label, rel)
    pay = lambda desc, day, label: ("financial_transaction", T(desc, day), label, "payment")
    msg = lambda text, phone, label: ("phone_record", M(text, phone), label, "message")
    return {
        "Travis Kell": dict(
            links=[ev("kell-proffer-transcript-2024-06-20.docx", "Kell's proffer, 20 June", "his account"),
                   ev("brightwater-badge-log-2024.csv", "Badge B-11032 opened dock 3 on all five theft nights", "contradicts his account"),
                   ev("brightwater-hr-termination-kell-2024-04-20.eml", "Fired 20 April; HR asks for the badge to be switched off", "background"),
                   ev("stowell-rental-agreement-unit-212.pdf", "Unit 212: the card on file is Kell's, ending 4471", "contradicts his account"),
                   pay("STOWELL SELF STORAGE U212", "2024-02", "Storage unit 212, $139, 2 February"),
                   pay("STOWELL SELF STORAGE U212", "2024-04", "Storage unit 212, $139, 2 April"),
                   pay("POCKETWIRE TO LENA MARSH", "2024-03", "$500 to Lena Marsh, 16 March"),
                   msg("left something in the tow truck", "2", "Deleted message to Okafor, 9 June: \"left something in the tow truck, need it back\"")],
            media=[("IMG-20240316-WA0003.jpg", "Photo Kell sent Brianna at 02:05 on 16 March. His phone took it; its position is the warehouse.")],
            assessment=("Credibility", "Kell trades testimony for a deal, and five of his proffer statements do not survive the records: no storage unit, every load to the garage, calls to Mateo from the prepaid phone, the $650 as Mateo's cut, and no help inside the warehouse.",
                        ["kell-proffer-transcript-2024-06-20.docx", "stowell-rental-agreement-unit-212.pdf", "bay4-lease-2023-10-01.pdf"])),
        "Lena Marsh": dict(
            links=[ev("police-report-N5-2024-06-01.pdf", "First report: no vehicles seen; the tow truck is added on 3 June", "her first account"),
                   ev("marsh-handwritten-statement-2024-06-12.pdf", "Handwritten statement, 12 June", "her later account"),
                   ev("marsh-police-interview-2024-06-12.pdf", "Police interview, 12 June", "her later account"),
                   pay("POCKETWIRE TO LENA MARSH", "2024-03", "$500 from Kell, 16 March"),
                   pay("POCKETWIRE TO LENA MARSH", "2024-04", "$500 from Kell, 13 April"),
                   pay("POCKETWIRE TO LENA MARSH", "2024-06", "$500 from Kell, 1 June"),
                   msg("I'll say I saw a tow truck", "6", "Text to her sister, 11 June: \"I'll say I saw a tow truck\"")],
            media=[("scene-photo-gate-house-east-fence-2024-06-03.jpg", "The gate house where Marsh worked, and the east fence where she says she saw the truck.")],
            assessment=("Credibility", "Her account changed after the first report, she told her sister the evening before the interview what she would say, and Kell paid her the day after each theft night. Put the payments to her before the hearing.",
                        ["police-report-N5-2024-06-01.pdf", "marsh-police-interview-2024-06-12.pdf"])),
        "Mateo Ruiz": dict(
            links=[ev("bay4-lease-2023-10-01.pdf", "Bay 4 lease to Kell from 1 October 2023", "explains the $650"),
                   ev("tow-invoice-1187-2024-04-12.pdf", "Tow job for Harold Vint, 12 April", "alibi, second theft night"),
                   ev("er-discharge-2024-05-04.pdf", "Emergency department, 3 May", "alibi, third theft night"),
                   ev("search-inventory-ruiz-garage-2024-06-14.pdf", "Search inventory: nothing from the loss lists", "search"),
                   pay("VINT H TOW INV 1187", "2024-04", "Vint pays the tow invoice, 15 April"),
                   pay("FERROWMERE MEDICAL CENTER", "2024-05", "Emergency department co-pay, 6 May"),
                   msg("estamos en urgencias", "1", "Message to his mother from the hospital, 3 May")],
            media=[("IMG_4410.JPG", "Photo taken at the hospital at 23:24 on 3 May, with the position his phone recorded.")],
            assessment=("Alibi", "Independent records place Mateo elsewhere on the second and third theft nights. On the other three nights his phone's positions put him at home.",
                        ["tow-invoice-1187-2024-04-12.pdf", "er-discharge-2024-05-04.pdf"])),
        "Desmond Okafor": dict(
            links=[ev("brightwater-badge-log-2024.csv", "Badge B-20417 was in on every theft night", "access"),
                   pay("POCKETWIRE TO DESMOND OKAFOR", "2024-03", "$1,200 from Kell, 17 March"),
                   pay("POCKETWIRE TO DESMOND OKAFOR", "2024-04", "$1,200 from Kell, 14 April"),
                   msg("they let me go today", "4", "Kell to Okafor, 20 April: his badge still works"),
                   msg("left something in the tow truck", "4", "Okafor's copy of the message Kell deleted")],
            media=[("scene-photo-staff-entrance-dock-3-2024-06-03.jpg", "The staff entrance Okafor's badge opened, beside dock 3, which Kell's badge opened.")],
            assessment=("Role", "Okafor was on shift, in the group chat that set each night, and paid two days later. He is the likely inside man, which Kell's proffer denies.",
                        ["brightwater-badge-log-2024.csv"])),
        "Brianna Cole": dict(
            links=[ev("stowell-rental-agreement-unit-212.pdf", "Unit 212 is rented in her name", "tenant on paper"),
                   msg("can you rent a unit at Stowell", "2", "Kell asks her to rent the unit in her name, 1 February"),
                   msg("signed for the unit", "5", "Her reply, 2 February: signed for unit 212")],
            media=[("IMG_2041.JPG", "Her photo inside unit 212, 16 March. Two serial labels match the first loss list."),
                   ("IMG_2188.JPG", "Her photo inside unit 212, 4 May, the day after the third theft.")],
            assessment=("Role", "Her messages show Kell asked for the unit and paid for it. Her photos show stolen serial numbers inside. Treat her as a witness to the storage, and ask what she was told.",
                        ["stowell-rental-agreement-unit-212.pdf"])),
        "Gary Penn": dict(
            links=[ev("benchyard-listings-export-penns-used-tools.csv", "Marketplace listings: ten serials are on the loss lists", "sale of stolen goods"),
                   ev("penn-used-tools-old-ferrow-2024.csv", "Shop account: five checks to Kell", "payments"),
                   pay("MOBILE DEP CHK 1043", "2024-03", "Check 1043 to Kell, $3,400, 22 March")],
            media=[("defense-photo-penns-used-tools-2024-07-01.jpg", "The shop front on 1 July 2024.")],
            assessment=("Role", "Penn sold goods from the loss lists and paid Kell by check after each theft. He also sold Mateo the two tools found in the garage, so his records help the defence.",
                        ["benchyard-listings-export-penns-used-tools.csv"])),
    }


FINDING_RENAMES = {"Client report check: rent of 650 a month for bay 4"}  # an older check's finding, taken over by the first


def findings_plan(E, T, M, F):
    """(title, body, significance, [(type, id, relationship, label)]). Four findings a casework report can carry."""
    return [
        ("The $650 a month is rent for bay 4, agreed before the thefts",
         "Travis Kell leased bay 4 from 1 October 2023 at $650 a month. The first payment reached the garage that day, five months before the first theft.",
         "high", [("evidence", E("bay4-lease-2023-10-01.pdf"), "supports", "Bay 4 lease"),
                  ("financial_transaction", T("KELL T BAY 4 RENT", "2023-10"), "supports", "First rent, 1 October 2023"),
                  ("financial_transaction", T("KELL T BAY 4 RENT", "2024-03"), "supports", "Rent, 1 March 2024"),
                  ("evidence", E("kell-proffer-transcript-2024-06-20.docx"), "contradicts", "Kell calls it Mateo's cut")]),
        ("Kell paid the State's eyewitness after each theft night",
         "Lena Marsh's phone shows $500 from Travis Kell the morning after each of the five theft nights. Kell's bank statements show three of the five; the other two fall in May, where the bank's second page was not produced. She told police nobody paid her.",
         "high", [("financial_transaction", T("POCKETWIRE TO LENA MARSH", "2024-03"), "supports", "$500, 16 March"),
                  ("financial_transaction", T("POCKETWIRE TO LENA MARSH", "2024-04"), "supports", "$500, 13 April"),
                  ("financial_transaction", T("POCKETWIRE TO LENA MARSH", "2024-06"), "supports", "$500, 1 June"),
                  ("phone_record", M("I'll say I saw a tow truck", "6"), "supports", "Her text to her sister, 11 June"),
                  ("evidence", E("marsh-police-interview-2024-06-12.pdf"), "contradicts", "She denies any payment")]),
        ("The stolen goods went to storage unit 212, which Kell paid for",
         "Unit 212 at Stowell Self Storage is in Brianna Cole's name and on Kell's card. Her photos from inside the unit show serial numbers from the police loss lists.",
         "high", [("evidence", E("stowell-rental-agreement-unit-212.pdf"), "supports", "Rental agreement and gate log"),
                  ("financial_transaction", T("STOWELL SELF STORAGE U212", "2024-02"), "supports", "Kell's first payment, 2 February"),
                  ("phone_file", F("IMG_2041.JPG"), "supports", "Brianna's photo, 16 March"),
                  ("evidence", E("police-report-N1-2024-03-16.pdf"), "supports", "Loss list, first theft"),
                  ("evidence", E("kell-proffer-transcript-2024-06-20.docx"), "contradicts", "Kell: never rented storage")]),
        ("Mateo was elsewhere on the second and third theft nights",
         "On 12 April he was on a tow job across the county until 01:15. On 3 May he was at the Ferrowmere emergency department with his wife until 03:40. Documents, payments and his phone's positions agree on both nights.",
         "high", [("evidence", E("tow-invoice-1187-2024-04-12.pdf"), "supports", "Tow invoice, 12 April"),
                  ("financial_transaction", T("VINT H TOW INV 1187", "2024-04"), "supports", "Vint's payment, 15 April"),
                  ("evidence", E("er-discharge-2024-05-04.pdf"), "supports", "Emergency department discharge"),
                  ("financial_transaction", T("FERROWMERE MEDICAL CENTER", "2024-05"), "supports", "Co-pay, 6 May"),
                  ("phone_record", M("estamos en urgencias", "1"), "supports", "Message to his mother, 3 May"),
                  ("evidence", E("kell-proffer-transcript-2024-06-20.docx"), "contradicts", "Kell: to the garage every time")]),
    ]


class Finder:
    """Look each planned item up by name in the case. A name that matches nothing stops the step."""

    def __init__(self):
        files = ok(*call("GET", f"/api/evidence?case_id={C}"), "evidence")[1]["files"]
        self.ev = {f["original_filename"]: f["id"] for f in files}
        # the ledger route has no paging: one call returns every admitted row
        self.rows = ok(*call("GET", f"/api/financial/ledger?case_id={C}"), "ledger")[1].get("transactions", [])
        phones = ok(*call("GET", f"/api/phones?case_id={C}"), "phones")[1]["phones"]
        self.phone = {p["device"]["model"].split("PH")[1][0]: p["extraction_id"] for p in phones}
        self.files, off = {}, 0
        while True:  # the realistic build's phones hold thousands of media items
            items = ok(*call("POST", "/api/phones/media/window", {"filter": {"case_id": C}, "offset": off, "limit": 500}), "media")[1]["items"]
            self.files.update({i["filename"]: i["file_uid"] for i in items})
            off += 500
            if len(items) < 500:
                break
        self.seen = {}
        self.thin = set()

    def E(self, name):
        return next(v for k, v in self.ev.items() if k.endswith(name))

    def T(self, desc, day):
        got = [t for t in self.rows if desc in (t.get("description") or "") and (t.get("transaction_date") or "").startswith(day)]
        if not got:
            raise SystemExit(f"no payment {desc} {day}")
        return str(got[0]["key"])

    def M(self, text, phone):
        if (text, phone) not in self.seen:
            f = {"case_id": C, "phones": [self.phone[phone]], "threads": [], "text": {"query": text, "exact_characters": False},
                 "deleted_states": [], "kinds": [], "collapse_copies": False}
            index = ok(*call("POST", "/api/phones/streams/index", f), "messages")[1]
            rows = []
            for day in index["items"]:
                rows += ok(*call("POST", "/api/phones/streams/window", {"filter": f, "snapshot": index["snapshot"], "day": day["day"],
                                                                       "offset": 0, "limit": 50}), "messages")[1]["items"]
            if not rows:
                raise SystemExit(f"no message {text!r} on PH{phone}")
            self.seen[(text, phone)] = rows[0]["record_uid"]
        return self.seen[(text, phone)]

    def F(self, name):
        return self.files[name]

    def graph(self, name, kind, missing=SystemExit):
        for n, k in [(name, kind)] + ALIASES.get((name, kind), []):
            got = self._graph(n, k)
            if got is not None:
                return got
        if missing is not SystemExit:
            return missing
        raise SystemExit(f"no graph item {name} ({kind})")

    def _graph(self, name, kind):
        q = urllib.parse.quote(name.split(" (")[0])
        r = ok(*call("GET", f"/api/graph/search?q={q}&case_id={C}&limit=100"), "graph search")[1]
        nodes = r if isinstance(r, list) else r.get("nodes") or r.get("results") or []
        got = list(dict.fromkeys(n["key"] for n in nodes if n.get("name") == name and n.get("type") == kind))
        if len(got) < 2:
            return got[0] if got else None
        # The realistic case's reading leaves some people as several items of one name (Travis Kell: 3, 11, 121 and
        # 499 links). The one with the most links is the person; the others are kept to be unmarked (self.thin).
        links = {k: len(ok(*call("GET", f"/api/graph/node/{urllib.parse.quote(k)}/neighbours?case_id={C}&depth=1"),
                           "graph neighbours")[1].get("links") or []) for k in got}
        best = max(got, key=lambda k: links[k])
        self.thin.update(k for k in got if k != best)
        return best


def _send(paths, kind):
    """Upload the files the case lacks and have them read like any other file. Returns {name: file id} of those sent."""
    have = {f["original_filename"] for f in ok(*call("GET", f"/api/evidence?case_id={C}"), "evidence")[1]["files"]}
    sent = {}
    for path in paths:
        name = os.path.basename(path)
        if name in have:
            continue
        mark = "demo-file-" + os.urandom(8).hex()
        part = lambda head, body: f"--{mark}\r\n{head}\r\n\r\n".encode() + body + b"\r\n"
        raw = (part('Content-Disposition: form-data; name="case_id"', C.encode())
               + part(f'Content-Disposition: form-data; name="files"; filename="{name}"\r\nContent-Type: {kind}',
                      open(path, "rb").read()) + f"--{mark}--\r\n".encode())
        sent[name] = ok(*call("POST", "/api/evidence/upload", raw=raw, ctype=f"multipart/form-data; boundary={mark}"), name)[1]["files"][0]["id"]
    if sent:
        s, r = call("POST", "/api/evidence/process/background", {"case_id": C, "file_ids": list(sent.values())})
        if s not in (200, 201, 202):
            raise SystemExit(f"process: {s} {str(r)[:200]}")
    print(f"{len(sent)} file(s) sent")
    return sent


def photos():
    """Send the three drawn exhibit photos that the case lacks, and have them read like any other file."""
    import demo_case as dc
    folder = sys.argv[2] if len(sys.argv) > 2 else sys.exit("photos <out>/documents")
    _send([os.path.join(folder, name) for name, _caption, _kind in dc.EXHIBIT_PHOTOS], "image/jpeg")


def fund():
    """Send Rosa Ruiz's fund statement, have it read, and put it in Financial. Its units show on Trades & holdings."""
    path = sys.argv[2] if len(sys.argv) > 2 else sys.exit("fund <out>/statements/rosa/rosa-fondos-2024-05.pdf")
    name = os.path.basename(path)
    _send([path], "application/pdf")
    def read():
        return next(f for f in ok(*call("GET", f"/api/evidence?case_id={C}"), "evidence")[1]["files"] if f["original_filename"] == name)
    row = _wait(name, read, lambda f: f["status"] in ("processed", "failed"))
    if row["status"] == "failed":
        raise SystemExit(f"{name}: reading failed")
    found = ok(*call("POST", f"/api/financial/statement-import/selection/resolve?case_id={C}",
                     {"file_ids": [row["id"]], "folder_ids": [], "include_other_formats": True}), "resolve")[1]
    chosen = next(f for f in found["files"] if f["id"] == row["id"])
    ok(*call("POST", f"/api/financial/statement-import/selection/include?case_id={C}",
             {"files": [{"evidence_file_id": row["id"], "expected_revision": chosen["financial_visibility_revision"]}]}), "include")
    ok(*call("POST", f"/api/financial/statement-import/batches?case_id={C}",
             {"file_ids": [row["id"]], "request_id": str(uuid.uuid4())}), "add statements")
    units = lambda: ok(*call("GET", f"/api/financial/security-rows?case_id={C}&kind=trade"), "trades")[1]["total"]
    print(f"{name} is in Financial; {_wait('its trades', units, bool, 300)} trades on Trades & holdings")


def stage3():
    apply = "--apply" in sys.argv
    f = Finder()
    done = []

    def act(what, method, path, body=None):
        if apply:
            r = ok(*call(method, path, body), what)[1]
        else:
            r = None
        done.append(what)
        print(("" if apply else "would: ") + what)
        return r

    # dossiers
    listed = ok(*call("GET", f"/api/dossiers?case_id={C}"), "dossiers")[1]["dossiers"]
    plan = dossier_plan(f.E, f.T, f.M, f.F)
    if f.graph(*ENTITIES["Gary Penn"], missing=None) is None:
        made = act("graph: add Gary Penn", "POST", "/api/graph/create-node",
                   {"name": "Gary Penn", "type": "Person", "case_id": C, "summary": GARY + " " + SEED})
        if made is not None and not made.get("success"):
            raise SystemExit(f"Gary Penn: {made}")
        if made is not None:
            act("graph: link Gary Penn to his shop", "POST", "/api/graph/relationships",
                {"case_id": C, "relationships": [{"from_key": made["node_key"], "to_key": f.graph("Penn's Used Tools", "Organization"),
                                                  "type": "OWNS", "notes": "His phone contact and e-mail name the shop. " + SEED}]})
    keys = {name: f.graph(*ENTITIES[name], missing="(added first)") for name in plan}
    by_key = {d.get("canonical_entity_key"): d for d in listed}
    for name, items in plan.items():
        d = next((x for x in listed if x["display_name"] == name), None) or by_key.get(keys[name])
        if d is None:
            raise SystemExit(f"no dossier {name}")
        full = ok(*call("GET", f"/api/dossiers/{d['id']}"), name)[1]
        if full.get("linkage_state") != "linked":
            act(f"link {name} to the graph", "POST", f"/api/dossiers/{d['id']}/link", {"entity_key": keys[name]})
        elif full.get("canonical_entity_key") != keys[name]:  # linked to a thinner item of the same name
            act(f"link {name} to the item with the most links", "POST", f"/api/dossiers/{d['id']}/link", {"entity_key": keys[name]})
        have = {(x["target_type"], x["target_id"]) for x in full.get("links", [])}
        new = [dict(target_type=t, target_id=i, label=label, relationship_type=rel) for t, i, label, rel in items["links"] if (t, i) not in have]
        if new:
            act(f"{name}: {len(new)} items of collected work", "POST", f"/api/dossiers/{d['id']}/links:add", {"links": new, "origin": "demo-seed"})
        captions = {m.get("caption") for m in full.get("media", [])}
        for k, (file, caption) in enumerate(items["media"]):
            if caption not in captions:
                source = {"evidence_file_id": f.ev[file]} if file in f.ev else {"phone_file_id": f.F(file)}
                act(f"{name}: image {file}", "POST", f"/api/dossiers/{d['id']}/media", dict(source, caption=caption, is_cover=k == 0 and not captions))
        category, content, support = items["assessment"]
        if not any(a["category"] == category for a in full.get("assessments", [])):
            act(f"{name}: assessment", "POST", f"/api/dossiers/{d['id']}/assessments",
                {"category": category, "content": content + " " + SEED, "assessment_date": "2024-07-01",
                 "supporting_links": [{"target_type": "evidence", "target_id": f.E(s), "label": s} for s in support]})
        if name == "Lena Marsh" and not full.get("interviews"):
            act("Lena Marsh: police interview", "POST", f"/api/dossiers/{d['id']}/interviews",
                {"interview_date": "2024-06-12", "participants": ["Det. Sgt. P. Grennan", "Lena Marsh"], "status": "completed",
                 "working_notes": "The tow truck appears here and not in her first report. " + SEED,
                 "evidence_links": [{"target_type": "evidence", "target_id": f.E("marsh-police-interview-2024-06-12.pdf")},
                                    {"target_type": "evidence", "target_id": f.E("marsh-handwritten-statement-2024-06-12.pdf")}]})

    # places, put on the map by hand at the spot the phones recorded
    on_map = {n["key"] for n in ok(*call("GET", f"/api/graph/locations?case_id={C}"), "map")[1]}
    for name, kind, lat, lon, phones in PLACES:
        key = f.graph(name, kind, missing=None)
        if key is None:  # the reading named the place otherwise (the realistic build: "Fenwick Ridge Ind Pk")
            made = act(f"graph: add {name}", "POST", "/api/graph/create-node",
                       {"name": name, "type": kind, "case_id": C,
                        "summary": f"Put on the map by hand at the spot {phones} recorded. " + SEED})
            if made is not None and not made.get("success"):
                raise SystemExit(f"{name}: {made}")
            key = made["node_key"] if made is not None else None
        if key is not None and key not in on_map:
            act(f"map: {name}", "PUT", f"/api/graph/node/{key}/location", {"case_id": C, "location_name": name, "latitude": lat, "longitude": lon})

    # the Significant layer
    # Month by month, so a case with more than 2,000 dated items still yields every planted event of the theft season
    events = []
    for start, end in (("2023-09-01", "2023-12-31"), ("2024-01-01", "2024-02-29"), ("2024-03-01", "2024-03-31"),
                       ("2024-04-01", "2024-04-30"), ("2024-05-01", "2024-05-31"), ("2024-06-01", "2024-06-30")):
        events += ok(*call("GET", f"/api/timeline?case_id={C}&start_date={start}&end_date={end}&limit=2000"), "timeline")[1]["events"]
    found = {item: f.graph(*item, missing=None) for item in SIGNIFICANT}
    for item, key in found.items():
        if key is None:  # said out loud, never dropped silently: the walk names what each missing mark costs
            print(f"NOT MARKED, no graph item: {item[0]} ({item[1]})")
    marks = [k for k in found.values() if k is not None]
    marks += [e["key"] for e in events if e.get("type") == "Event" and (e.get("name") or "").startswith(SIGNIFICANT_EVENTS)]
    marks += [e["key"] for e in events if e.get("type") == "FinancialTransaction" and any(p in (e.get("name") or "") for p in SIGNIFICANT_PAYMENTS)]
    marks += list(keys.values())
    now = ok(*call("GET", f"/api/significant/{C}"), "significant")[1]
    stale = sorted(k for k in now["entity_keys"] if k in f.thin and k not in marks)
    if stale:  # marked by an earlier run, or by linking a dossier, on a thinner item of the same name
        act(f"Significant: unmark {len(stale)} thinner items of the same names", "POST", f"/api/significant/{C}/entities:remove",
            {"entity_keys": stale})
    new = [k for k in dict.fromkeys(marks) if k not in now["entity_keys"]]
    if new:
        act(f"Significant: {len(new)} items", "POST", f"/api/significant/{C}/entities:batch", {"entity_keys": new, "source": "manual", "context": {"seed": True}})
    named = {"Ruiz Auto & Tire LLC": f.graph("Ruiz Auto & Tire LLC", "Company"), "Stowell Self Storage": f.graph("Stowell Self Storage", "Company"), **keys}
    have = {(r["source_key"], r["type"], r["target_key"]) for r in now["relationships"]}
    rels, edges = [], {}
    for a, t, b in SIGNIFICANT_LINKS:
        if named[a] not in edges:
            got = ok(*call("GET", f"/api/graph/node/{urllib.parse.quote(named[a])}/neighbours?case_id={C}&depth=1"), "graph neighbours")[1]
            edges[named[a]] = {(x["source"], x["type"], x["target"]) for x in got.get("links") or []}
        there = (sorted(e for e in edges[named[a]] if e[0] == named[a] and e[2] == named[b])
                 or sorted(e for e in edges[named[a]] if e[0] == named[b] and e[2] == named[a]))
        # the planned type where the reading has it; otherwise every link the reading drew from one to the other
        pick = [e for e in there if e[1] == t] or there
        if not pick:
            print(f"NOT LINKED, the graph has no link between {a} and {b}")
        rels += [e for e in pick if e not in have and e not in rels]
    if rels:
        act(f"Significant: {len(rels)} links", "POST", f"/api/significant/{C}/relationships:batch",
            {"relationships": [{"source_key": a, "type": t, "target_key": b} for a, t, b in rels], "source": "manual", "context": {"seed": True}})

    # findings
    entries = ok(*call("GET", f"/api/workspace/{C}/entries?entry_type=finding"), "findings")[1]["entries"]
    titles = {e["title"]: e for e in entries}
    for k, (title, body, significance, links) in enumerate(findings_plan(f.E, f.T, f.M, f.F)):
        if title in titles:
            continue
        links = [{"target_type": t, "target_id": i, "relationship": rel, "target_label": label} for t, i, rel, label in links]
        old = next((e for e in entries if e["title"] in FINDING_RENAMES), None) if k == 0 else None
        if old:
            act(f"finding reworded: {title}", "PATCH", f"/api/workspace/{C}/entries/{old['id']}",
                {"title": title, "body": body + " " + SEED, "tags": ["demo-seed"], "links": links, "expected_version": old["version"]})
        else:
            act(f"finding: {title}", "POST", f"/api/workspace/{C}/entries",
                {"entry_type": "finding", "title": title, "body": body + " " + SEED, "tags": ["demo-seed"], "significance": significance, "links": links})
    print(f"{len(done)} change(s) {'made' if apply else 'to make (dry run)'}")


# The five nights as the police reports print them: (label, from, until, report). New York time, daylight saving on.
THEFT_NIGHTS = [
    ("First theft", "2024-03-15T23:00:00-04:00", "16 March 2024 03:30", "police-report-N1-2024-03-16.pdf"),
    ("Second theft", "2024-04-12T23:00:00-04:00", "13 April 2024 03:30", "police-report-N2-2024-04-13.pdf"),
    ("Third theft", "2024-05-03T23:00:00-04:00", "4 May 2024 03:30", "police-report-N3-2024-05-04.pdf"),
    ("Fourth theft", "2024-05-17T23:00:00-04:00", "18 May 2024 03:30", "police-report-N4-2024-05-18.pdf"),
    ("Fifth theft", "2024-05-31T23:00:00-04:00", "1 June 2024 03:30", "police-report-N5-2024-06-01.pdf"),
]
KEYWORDS = ("Bay 4 and the rent", ["bay 4", "rent", "lease", "Ruiz Auto"])
SUBSET = ("Kell, Okafor and their phones", ["Travis Kell", "Desmond Okafor"], ["2", "4"])
WATCHED = ("payment", ["Travis Kell", "Mateo Ruiz"], "BAY 4 RENT")  # kind, people, words in the payments asked about
FOLDERS = [  # the first that the case has gets instructions; the realistic build keeps its statements at the top level
    ("statements", "Bank and account statements from the prosecution's production, invented for this demo. Read every "
                   "printed balance, and name the account holder as the page prints it. " + SEED),
    ("business", "Business records from the defence and the prosecution, invented for this demo: the shops' books, the "
                 "storage company's ledger and gate log, and Brightwater's badge log and rosters. Name the business that "
                 "kept each record, and read every date and unit or badge number as printed. " + SEED),
]
CHALLENGE_READS = 3  # of the reads the disconfirm plan counts; the result says how many were left unread


def _people():
    listed = ok(*call("GET", f"/api/dossiers?case_id={C}"), "dossiers")[1]["dossiers"]
    return {d["display_name"]: d["id"] for d in listed}


def _phone_ids():
    phones = ok(*call("GET", f"/api/phones?case_id={C}"), "phones")[1]["phones"]
    return {p["device"]["model"].split("PH")[1][0]: p["extraction_id"] for p in phones}


def _wait(what, read, done, seconds=900):
    end = time.time() + seconds
    while time.time() < end:
        got = read()
        if done(got):
            return got
        time.sleep(5)
    raise SystemExit(f"{what}: not finished after {seconds} s")


def stage4():
    apply, made = "--apply" in sys.argv, []

    def act(what, method, path, body):
        made.append(what)
        print(("" if apply else "would: ") + what)
        if not apply:
            return None
        s, r = call(method, path, body)
        if s not in (200, 201, 202):
            raise SystemExit(f"{what}: {s} {str(r)[:300]}")
        return r

    people, phones = _people(), _phone_ids()
    dates = ok(*call("GET", f"/api/pattern/{C}/key-dates?kind=date"), "key dates")[1]
    have = {k["label"] for k in (dates if isinstance(dates, list) else dates.get("items") or dates.get("key_dates") or [])}
    for label, start, until, report in THEFT_NIGHTS:
        if label not in have:
            act(f"key date: {label}", "POST", f"/api/pattern/{C}/key-dates",
                {"kind": "date", "label": label, "instant": start, "zone": "America/New_York",
                 "note": f"The police report gives 23:00 that night to {until} ({report}). " + SEED})
    lists = ok(*call("GET", f"/api/search/keyword-lists?case_id={C}"), "keyword lists")[1]["items"]
    if not any(k.get("name") == KEYWORDS[0] for k in lists):
        act(f"keyword list: {KEYWORDS[0]}", "POST", "/api/search/keyword-lists",
            {"case_id": C, "name": KEYWORDS[0], "terms": KEYWORDS[1], "note": "Words about the unit Kell rented. " + SEED})
    subsets = ok(*call("GET", f"/api/cases/{C}/corroborate/subsets"), "saved subsets")[1]["subsets"]
    if not any(x.get("name") == SUBSET[0] for x in subsets):
        members = [{"type": "person", "id": people[n], "label": n} for n in SUBSET[1]]
        members += [{"type": "phone", "id": phones[p], "label": f"Phone PH{p}"} for p in SUBSET[2]]
        act(f"saved subset: {SUBSET[0]}", "POST", f"/api/cases/{C}/corroborate/subsets", {"name": SUBSET[0], "members": members})
    watches = ok(*call("GET", f"/api/cases/{C}/corroborate/watches"), "watches")[1]["watches"]
    if not any((w.get("question") or {}).get("kind") == WATCHED[0] for w in watches):
        rent = [t for t in Finder().rows if WATCHED[2] in (t.get("description") or "")]
        members = [{"type": "person", "id": people[n], "label": n} for n in WATCHED[1]]
        members += [{"type": "financial_transaction", "id": str(t["key"]), "label": t["description"]} for t in rent]
        r = act(f"question to watch: are the {len(rent)} rent payments connected?", "POST", f"/api/cases/{C}/corroborate/run",
                {"members": members, "question": {"kind": WATCHED[0]}})
        if r is not None:
            run = r["run"]["id"]
            _wait("the Corroborate run", lambda: ok(*call("GET", f"/api/cases/{C}/relation-runs/{run}"), "run")[1],
                  lambda v: v["status"] not in ("queued", "running"))
            act("keep watching it", "POST", f"/api/cases/{C}/corroborate/watches", {"run_id": run})
    root = ok(*call("GET", f"/api/evidence-folders/root/contents?case_id={C}&limit=1"), "folders")[1]
    by_name = {folder["name"]: folder for folder in root["folders"]}
    name, words = next(((n, w) for n, w in FOLDERS if n in by_name), (None, None))
    if name is None:
        print("NO FOLDER for instructions: the case has none of " + ", ".join(n for n, _ in FOLDERS))
    else:
        path = f"/api/evidence-folders/{by_name[name]['id']}/profile"
        own = ok(*call("GET", path), "folder instructions")[1]
        if not (own or {}).get("context_instructions"):
            act(f"instructions on the folder: {name}", "PUT", path,
                {"context_instructions": words, "mandatory_instructions": [], "profile_overrides": None})
    exports = ok(*call("GET", f"/api/phones/exports?case_id={C}"), "phone exports")[1]
    exports = exports if isinstance(exports, list) else exports.get("items") or exports.get("exports") or []
    # A failed export (a fresh copy's phones still settling: StaleSnapshot) is tried again, not counted as made.
    if not any(x.get("format") == "rsmf" and x.get("state") != "failed" for x in exports):
        act("RSMF export of Mateo Ruiz's phone", "POST", "/api/phones/exports",
            {"case_id": C, "format": "rsmf", "source": "stream", "filter": {"phones": [phones["1"]]}})
    print(f"{len(made)} change(s) {'made' if apply else 'to make (dry run)'}")


def challenge():
    """Model readings on two theories, each a proposal waiting for a person. T1 takes the red cell; the disconfirm run
    goes on T2, so the field test's own objective (What breaks this theory, on T1) still starts from nothing."""
    apply = "--apply" in sys.argv
    theories = ok(*call("GET", f"/api/workspace/{C}/entries?entry_type=theory"), "theories")[1]["entries"]
    t = {e["title"][:2]: e["id"] for e in theories}
    old = ok(*call("GET", f"/api/workspace/{C}/proposals?status=all&output_type=alternative_explanation"), "proposals")[1]
    if not (old.get("proposals") or old.get("items") or old.get("outputs")):
        print(("" if apply else "would: ") + "red cell on T1")
        if apply:
            r = ok(*call("POST", f"/api/workspace/{C}/proposals/red-cell", {"theory_id": t["T1"]}), "red cell")[1]
            print(json.dumps(r)[:600])
    last = ok(*call("GET", f"/api/workspace/{C}/proposals/disconfirm?theory_id={t['T2']}"), "disconfirm")[1]["sweep"]
    if last is None or last["job_status"] in ("failed", "cancelled"):  # a plan a restart stopped holds no readings
        print(("" if apply else "would: ") + f"disconfirm on T2, first {CHALLENGE_READS} reads")
        if apply:
            sweep = ok(*call("POST", f"/api/workspace/{C}/proposals/disconfirm", {"theory_id": t["T2"]}), "disconfirm plan")[1]
            read = lambda: ok(*call("GET", f"/api/workspace/{C}/proposals/disconfirm?theory_id={t['T2']}"), "disconfirm")[1]["sweep"]
            plan = _wait("the plan", read, lambda v: v["job_status"] not in ("queued", "running", "planning"), 5400)
            print("plan:", plan["job_status"], json.dumps(plan)[:600])
            ok(*call("POST", f"/api/workspace/{C}/proposals/disconfirm/{sweep['id']}/start", {"limit": CHALLENGE_READS}), "start reads")
            got = _wait("the reads", read, lambda v: v["job_status"] not in ("queued", "running", "reading"), 1800)
            print("reads:", got["job_status"], json.dumps(got)[:900])
    elif last.get("stage") == "planned" and last["job_status"] == "completed":
        # a plan that finished after the wait above gave up (the realistic case: over 90 minutes) has no reads yet
        print(("" if apply else "would: ") + f"start the first {CHALLENGE_READS} reads of the finished plan on T2")
        if apply:
            read = lambda: ok(*call("GET", f"/api/workspace/{C}/proposals/disconfirm?theory_id={t['T2']}"), "disconfirm")[1]["sweep"]
            ok(*call("POST", f"/api/workspace/{C}/proposals/disconfirm/{last['id']}/start", {"limit": CHALLENGE_READS}), "start reads")
            got = _wait("the reads", read, lambda v: v["job_status"] not in ("queued", "running", "reading"), 1800)
            print("reads:", got["job_status"], json.dumps(got)[:900])


# Older seed wording and its plain replacement (Neil 23 Dec 2026: no slang such as "fence" or "cut" in seeded text).
# Evidence text (quotes in the proffer) is never seeded here and never rewritten.
REWORDS = [
    (OLD_SEED, SEED.rstrip(".")),
    ("Mateo Ruiz fenced the goods in bay 4", "Mateo Ruiz stored the stolen goods in bay 4"),
    ("the $650 monthly payments were his cut", "the $650 monthly payments were his share of the proceeds"),
    ("The State calls these payments the cooperator's cut", "The State calls these payments Mateo's share of the proceeds"),
    ("that he fenced goods stolen from", "that he stored and sold goods stolen from"),
]


def relabel(value):
    """The text with older seed wording rewritten, or None when it holds none."""
    if not isinstance(value, str):
        return None
    new = value
    for old, plain in REWORDS:
        new = new.replace(old, plain)
    return new if new != value else None


def retag_plan(dossiers, details, tasks, notes, theories, mandate):
    """(what, method, path, body) for every seeded item whose text still names the job. Pure: tests feed it lists."""
    plan = []
    for d in dossiers:
        new = relabel(d.get("summary"))
        if new:
            plan.append((f"dossier {d.get('display_name')}", "PATCH", f"/api/dossiers/{d['id']}", {"summary": new}))
        for i in (details.get(d["id"]) or {}).get("interviews", []):
            new = relabel(i.get("working_notes"))
            if new:
                plan.append((f"interview on {d.get('display_name')}", "PATCH",
                             f"/api/dossiers/{d['id']}/interviews/{i['id']}", {"working_notes": new}))
    for t in tasks:
        new = relabel(t.get("description"))
        if new:
            plan.append((f"task {t.get('title')}", "PATCH", f"/api/workspace/{C}/tasks/{t['id']}", {"description": new}))
    for n in notes:
        new = relabel(n.get("body"))
        if new:
            plan.append((f"note {n.get('title')}", "PATCH", f"/api/notebook/{C}/notes/{n['id']}", {"body": new}))
    for e in theories:
        body, title = relabel(e.get("body")), relabel(e.get("title"))
        if body or title:
            change = {k: v for k, v in (("title", title), ("body", body)) if v}
            plan.append((f"theory {e.get('title')}", "PATCH", f"/api/workspace/{C}/entries/{e['id']}",
                         {**change, "expected_version": e.get("version")}))
    if mandate and relabel(mandate.get("objective")):
        # A mandate is versioned: the new version carries every field of the current one; the old stays in history.
        fields = ("objective", "key_questions", "in_scope", "out_of_scope", "perspective", "success_criteria", "constraints")
        body = {k: mandate.get(k) for k in fields if mandate.get(k) is not None}
        body["objective"] = relabel(mandate["objective"])
        plan.append(("case objective", "POST", f"/api/workspace/{C}/context/mandates", body))
    return plan


def retag():
    s, r = ok(*call("GET", f"/api/dossiers?case_id={C}"), "list dossiers")
    dossiers = r.get("dossiers", [])
    details = {d["id"]: ok(*call("GET", f"/api/dossiers/{d['id']}"), "dossier")[1] for d in dossiers}
    tasks = ok(*call("GET", f"/api/workspace/{C}/tasks"), "list tasks")[1].get("tasks", [])
    notes = ok(*call("GET", f"/api/notebook/{C}/notes"), "list notes")[1].get("notes", [])
    theories = ok(*call("GET", f"/api/workspace/{C}/entries?entry_type=theory"), "list theories")[1]
    theories = theories.get("entries", []) if isinstance(theories, dict) else theories
    context = ok(*call("GET", f"/api/workspace/{C}/context"), "case context")[1]
    mandate = (context or {}).get("active_mandate") or (context or {}).get("mandate")
    plan = retag_plan(dossiers, details, tasks, notes, theories, mandate)
    for what, method, path, body in plan:
        if "--apply" in sys.argv:
            ok(*call(method, path, body), what)
        print(("rewrote " if "--apply" in sys.argv else "would rewrite ") + what)
    print(f"{len(plan)} item(s) {'rewritten' if '--apply' in sys.argv else 'to rewrite (dry run)'}")


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else ""
    {"stage1": stage1, "stage2": stage2, "machine-text": machine_text, "photos": photos, "fund": fund, "stage3": stage3, "stage4": stage4, "challenge": challenge, "retag": retag}.get(step, lambda: sys.exit(__doc__))()
