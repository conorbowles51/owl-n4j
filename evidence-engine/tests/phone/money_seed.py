"""Set up the money case's embezzlement review through the app's own routes, as the jobs login (lx-realcase C).

    LX_DEMO_CASE=<money case id> python3 evidence-engine/tests/phone/money_seed.py            # dry run: what is missing
    LX_DEMO_CASE=<money case id> python3 evidence-engine/tests/phone/money_seed.py --apply    # and enter it

The field test's bonus level opens on a review that is already under way, as the original money case was: one matter
with the accurate brief, its reading (one model call) with the owner, the trusted person, the date and the figure
confirmed, the four facts from the planted documents with their pages, the account kinds, Loupe's joint-holder and
address suggestions confirmed, the schedule of loss entered as stated, and the joint account's owners. Each step reads
first and adds only what is missing. The brief reading stays the model's reading; the decisions on it are recorded by
the jobs login, which is named as automated checks, never as a person. Run after the statements and documents are read.
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demo_seed as d  # noqa: E402  (sign-in, token cache and call())

C = d.C
APPLY = "--apply" in sys.argv
BRIEF = ("Edith Varga is 86. She gave her nephew Dale Prentiss power of attorney on 14 March 2025 and moved into a care "
         "home in June. Her checking and savings fell by about $92,000 during 2025. Find out how much of her money "
         "reached him.")
# The schedule of loss, page 1, as it prints (moneycase.planted_documents).
STATED = [("a", "Transfers from Ms Varga's checking to Dale Prentiss, Jan-Dec 2025", 2820000),
          ("b", "Savings moved to the joint account, 8 Jul 2025", 4000000),
          ("c", "Transfers from the joint account to Dale Prentiss, Jul-Nov 2025", 2150000),
          ("d", "Vehicle bought from the joint account, Aug 2025", 980000),
          ("e", "ATM withdrawals in Hadley, Jun-Dec 2025", 1080000),
          ("f", "Dale Prentiss's car loan and water bills paid from her account", 560879),
          ("g", "Checks 2212 and 2221", 550000),
          ("h", "Checks 2228, 2229 and 2230, Dec 2025", 75000)]
# Account kinds by the last four digits each statement prints (moneycase.ACCOUNTS).
KINDS = {"0451": "owner", "0457": "owner", "8812": "trusted_own", "8815": "trusted_own"}
done = []


def get(path):
    s, r = d.call("GET", path)
    if s != 200:
        sys.exit(f"GET {path}: {s} {str(r)[:300]}")
    return r


def post(path, body, what):
    if not APPLY:
        done.append("would " + what); return None
    s, r = d.call("POST", path, body)
    if s not in (200, 201):
        sys.exit(f"{what}: {s} {str(r)[:500]}")
    done.append(what); return r


def matter():
    ms = get(f"/api/financial/matters?case_id={C}")["matters"]
    return ms[0] if ms else None


def change(m, what, **body):
    m = matter() if APPLY else m
    return post(f"/api/financial/matters/{m['id']}/changes?case_id={C}",
                {"expected_revision": m["revision"], "reason": what, **body}, what)


def file_id(name):
    hits = [f for f in get(f"/api/financial/matters/files?case_id={C}&q={name}")["files"]
            if f["name"] == name + ".pdf"]
    if not hits:
        sys.exit(f"{name}.pdf is not in the case")
    return hits[0]["id"]


def main():
    s, case = d.call("GET", f"/api/cases/{C}")
    title = (case or {}).get("title", "") if isinstance(case, dict) else ""
    if "(synthetic" not in title:
        sys.exit(f"refused: case title {title!r} is not synthetic")
    m = matter()
    if m is None:
        post(f"/api/financial/matters?case_id={C}", {"reason": "Started a matter"}, "start the matter")
        m = matter()
        if m is None:
            print("\n".join(done)); return
    if (m.get("brief") or {}).get("text") != BRIEF:
        change(m, "Wrote the brief", brief=BRIEF)

    # The brief's reading (the model's), then a decision on each point it found.
    b = get(f"/api/financial/matters/{m['id']}/brief?case_id={C}")
    version = (matter().get("brief") or {}).get("version") if APPLY else None
    if APPLY and not (b.get("reading") and b["reading"].get("brief_version") == version):
        post(f"/api/financial/matters/{m['id']}/brief/read?case_id={C}", {}, "read the brief (one model call)")
        b = get(f"/api/financial/matters/{m['id']}/brief?case_id={C}")
    if b.get("reading"):
        for item in b["reading"]["items"]:
            if item["kind"] in ("owner", "trusted", "date", "figure") and not item.get("decision"):
                post(f"/api/financial/matters/{m['id']}/brief/items?case_id={C}",
                     {"reading_id": b["reading"]["id"], "item_id": item["id"], "decision": "confirm",
                      "expected_revision": matter()["revision"], "reason": "As the brief says"},
                     f"confirm the brief's {item['kind']}")

    # Facts from the planted documents, each with its page.
    care, poa, adm = file_id("varga-care-agreement"), file_id("varga-power-of-attorney"), file_id("varga-care-home-admission")
    have = {(a["kind"], (a.get("source") or {}).get("evidence_file_id")) for a in matter()["authority"]}
    for item, why in [
            ({"kind": "allowed_pay", "amount_minor": 40000, "currency": "USD", "cadence": "monthly",
              "source": {"evidence_file_id": care, "page": 2}}, "From the care agreement, page 2"),
            ({"kind": "allowed_gifts", "habit_before_date": True, "source": {"evidence_file_id": poa, "page": 2}},
             "From the power of attorney, page 2"),
            ({"kind": "dates", "date_from": "2025-03-14", "what": "power of attorney signed",
              "source": {"evidence_file_id": poa, "page": 1}}, "From the power of attorney, page 1"),
            ({"kind": "life_event", "event": "moved_into_care", "date_from": "2025-06-01",
              "source": {"evidence_file_id": adm, "page": 1}}, "From the admission letter, page 1")]:
        if (item["kind"], item["source"]["evidence_file_id"]) not in have:
            change(m, why, add_authority=item)

    # Whose each account is: Edith's two, Dale's two, by the digits they print.
    accounts = {a["account_id"]: a["kind"] for a in matter()["accounts"]}
    for acct in get(f"/api/financial/ledger-accounts?case_id={C}")["items"]:
        kind = next((k for last4, k in KINDS.items() if str(acct.get("identifier") or "").endswith(last4)), None)
        if kind and accounts.get(acct["id"]) != kind:
            change(m, "From the names and numbers the statements print", account_kind={"account_id": acct["id"], "kind": kind})

    # Loupe's suggestions a person confirms: both names on the joint statements; Edith's mail going to Dale's address.
    sug = post(f"/api/financial/matters/suggestions/rebuild?case_id={C}", {}, "rebuild Loupe's suggestions") \
        or get(f"/api/financial/matters/suggestions?case_id={C}")
    for x in sug["suggestions"]:
        if x["rule_id"] in ("joint_holders", "address_moved") and x["status"] == "open":
            post(f"/api/financial/matters/suggestions/{x['id']}/confirm?case_id={C}",
                 {"matter_id": m["id"], "reason": "Checked against the statements"}, f"confirm suggestion {x['rule_id']}")

    # The schedule of loss, as stated.
    if not matter()["stated"]:
        loss = file_id("varga-schedule-of-loss")
        change(m, "From the schedule of loss, page 1", add_stated=[
            {"text": text, "amount_minor": cents, "currency": "USD", "source": {"evidence_file_id": loss, "page": 1}}
            for _, text, cents in STATED])

    # The joint account's two owners.
    joint = next((a["account_id"] for a in matter()["accounts"] if a["kind"] == "joint"), None)
    if joint:
        names = {o.get("name") for o in matter()["owed"] if o["kind"] == "owner" and o["account_id"] == joint}
        missing = [n for n in ("Edith Varga", "Dale Prentiss") if n not in names]
        if missing:
            change(m, "Both names print on the joint statements", add_owed_many=[
                {"kind": "owner", "account_id": joint, "name": n} for n in missing])
    print("\n".join(done) or "nothing missing")
    print(json.dumps({k: len(matter()[k]) for k in ("roles", "authority", "accounts", "connections", "stated", "owed",
                                                    "brief_points")}))


if __name__ == "__main__":
    main()
