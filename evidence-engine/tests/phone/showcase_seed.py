"""The showcase case's investigator work, through the app's own routes, as the jobs login (lx-showcase).

    LX_DEMO_CASE=<showcase case id> python3 evidence-engine/tests/phone/showcase_seed.py clean [--apply]

clean: the showcase case is a copy of the demo case, whose seeded items say "Seed entry for the demo case." and carry
the tag demo-seed. On the showcase they are the investigator's own work, so the label and the tag go: dossier
summaries, assessments (no edit route: each is made again with the same category, date and supporting links, then
the old one removed), interview notes, tasks, notes, theories, findings and the case objective. Dry run without
--apply. Refuses to run on the demo case or a tester's copy.

Signs in once with the jobs login (demo_seed's token cache), never printing it. No model is called.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("LX_DEMO_TOKEN", os.path.expanduser("~/.cache/lx-showcase-token.json"))
import demo_seed as D  # noqa: E402

C = D.C
# The demo case, the money case and the testers' copies are never written by this script.
PROTECTED = ("83554f38", "914265f8", "eb4b70b2", "cb25ddcf", "795aaf5e", "c9a0c798")
LABELS = (" Seed entry for the demo case (lx-demo).", " Seed entry for the demo case.", "Seed entry for the demo case.")
SEED_TAGS = ("demo-seed",)


def unlabel(value):
    """The text without the seed label, or None when it has none."""
    if not isinstance(value, str):
        return None
    new = value
    for label in LABELS:
        new = new.replace(label, "")
    new = new.strip()
    return new if new != value.strip() or new != value else None


def untag(tags):
    """The tags without the seed tag, or None when there is none to remove."""
    if not tags or not any(t in SEED_TAGS for t in tags):
        return None
    return [t for t in tags if t not in SEED_TAGS]


def clean_plan(dossiers, details, tasks, notes, entries, mandate):
    """(what, method, path, body) for every item that still carries the seed label or tag. Pure: tests feed it lists.
    An assessment has no edit route, so its plan is two steps: make it again, then remove the old one."""
    plan = []
    for d in dossiers:
        new = unlabel(d.get("summary"))
        if new:
            plan.append((f"dossier {d.get('display_name')}", "PATCH", f"/api/dossiers/{d['id']}", {"summary": new}))
        full = details.get(d["id"]) or {}
        for i in full.get("interviews", []) or []:
            new = unlabel(i.get("working_notes"))
            if new:
                plan.append((f"interview on {d.get('display_name')}", "PATCH",
                             f"/api/dossiers/{d['id']}/interviews/{i['id']}", {"working_notes": new}))
        for a in full.get("assessments", []) or []:
            new = unlabel(a.get("content"))
            if new:
                links = [{k: l.get(k) for k in ("target_type", "target_id", "relationship_type", "label", "source_anchor")
                          if l.get(k) is not None} for l in a.get("supporting_links", []) or []]
                plan.append((f"assessment {a.get('category')} on {d.get('display_name')}", "POST",
                             f"/api/dossiers/{d['id']}/assessments",
                             {"category": a["category"], "content": new, "assessment_date": a.get("assessment_date"),
                              "supporting_links": links}))
                plan.append((f"old assessment {a.get('category')} on {d.get('display_name')}", "DELETE",
                             f"/api/dossiers/{d['id']}/assessments/{a['id']}", None))
    for t in tasks:
        new = unlabel(t.get("description"))
        if new:
            plan.append((f"task {t.get('title')}", "PATCH", f"/api/workspace/{C}/tasks/{t['id']}", {"description": new}))
    for n in notes:
        body, tags = unlabel(n.get("body")), untag(n.get("tags"))
        if body or tags is not None:
            change = {k: v for k, v in (("body", body), ("tags", tags)) if v is not None}
            plan.append((f"note {n.get('title')}", "PATCH", f"/api/notebook/{C}/notes/{n['id']}", change))
    seen = {n["id"] for n in notes}  # a notebook note is also listed as a workspace note: edit it once
    for e in entries:
        if e["id"] in seen:
            continue
        body, title, tags = unlabel(e.get("body")), unlabel(e.get("title")), untag(e.get("tags"))
        if body or title or tags is not None:
            change = {k: v for k, v in (("title", title), ("body", body), ("tags", tags)) if v is not None}
            plan.append((f"{e.get('entry_type', 'entry')} {e.get('title')}", "PATCH",
                         f"/api/workspace/{C}/entries/{e['id']}", {**change, "expected_version": e.get("version")}))
    if mandate and unlabel(mandate.get("objective")):
        fields = ("objective", "key_questions", "in_scope", "out_of_scope", "perspective", "success_criteria", "constraints")
        body = {k: mandate.get(k) for k in fields if mandate.get(k) is not None}
        body["objective"] = unlabel(mandate["objective"])
        plan.append(("case objective", "POST", f"/api/workspace/{C}/context/mandates", body))
    return plan


def _guard():
    if any(C.startswith(p) for p in PROTECTED):
        raise SystemExit(f"refused: {C[:8]} is the demo case, the money case or a tester's copy")
    title = D.ok(*D.call("GET", f"/api/cases/{C}"), "case")[1].get("title", "")
    if "(synthetic)" not in title or not title.startswith("Showcase"):
        raise SystemExit(f"refused: the case title is not a showcase title: {title!r}")


def _entries():
    out = []
    for kind in ("theory", "finding", "note"):
        got = D.ok(*D.call("GET", f"/api/workspace/{C}/entries?entry_type={kind}"), kind)[1]
        out += got.get("entries", []) if isinstance(got, dict) else got
    return out


def clean():
    _guard()
    dossiers = D.ok(*D.call("GET", f"/api/dossiers?case_id={C}"), "dossiers")[1].get("dossiers", [])
    details = {d["id"]: D.ok(*D.call("GET", f"/api/dossiers/{d['id']}"), "dossier")[1] for d in dossiers}
    tasks = D.ok(*D.call("GET", f"/api/workspace/{C}/tasks"), "tasks")[1].get("tasks", [])
    notes = D.ok(*D.call("GET", f"/api/notebook/{C}/notes"), "notes")[1].get("notes", [])
    context = D.ok(*D.call("GET", f"/api/workspace/{C}/context"), "context")[1]
    plan = clean_plan(dossiers, details, tasks, notes, _entries(), (context or {}).get("active_mandate"))
    apply = "--apply" in sys.argv
    for what, method, path, body in plan:
        if apply:
            s, r = D.call(method, path, body)
            if s not in (200, 201, 204):
                raise SystemExit(f"{what}: {s} {str(r)[:300]}")
        print(("done: " if apply else "would: ") + f"{method} {what}")
    print(f"{len(plan)} step(s) {'done' if apply else 'planned (dry run)'}")


if __name__ == "__main__":
    {"clean": clean}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
