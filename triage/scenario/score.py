"""Score a triage run against the answer key.

  python3 score.py RUN/run.db --key answer-key.json [--brief accurate=<brief_id>] [--json out.json]

Reads the run database described in triage/SCHEMA.md and writes nothing to it. A run holds one ranking per brief.
Without --brief, each of the two scenario briefs is recognised by its text.
"""
import argparse
import json
import pathlib
import re
import sqlite3
import sys

HERE = pathlib.Path(__file__).resolve().parent
TOPS = (50, 100, 200)


def squash(text):
    return re.sub(r"\s+", " ", text or "").strip().lower()


class Run:
    def __init__(self, path):
        self.db = sqlite3.connect(f"file:{pathlib.Path(path).resolve()}?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row
        q = self.db.execute
        self.images = {r["image_id"]: r for r in q("SELECT * FROM image")}
        self.records = {r["record_id"]: r for r in q("SELECT record_id,kind,image_id,path,name,deleted,parent,sha256,disposition,reason,duplicate_of,size FROM record")}
        self.by_sha, self.by_path, self.children = {}, {}, {}
        for r in self.records.values():
            self.by_sha.setdefault(r["sha256"], []).append(r)
            self.by_path.setdefault((self.drive(r), r["path"].lstrip("/").lower()), []).append(r)
            self.children.setdefault(r["parent"], []).append(r["record_id"])
        self.texts = None

    def drive(self, r):
        return pathlib.PurePath(self.images[r["image_id"]]["name"]).stem

    def queued(self, rid, seen=()):
        """The queued records that carry this one: itself, the copy that went forward, or what is inside it."""
        r = self.records.get(rid)
        if r is None or rid in seen:
            return set()
        if r["disposition"] == "queued":
            return {rid}
        if r["disposition"] == "duplicate":
            return self.queued(r["duplicate_of"], (*seen, rid))
        if r["disposition"] == "container":
            return set().union(*(self.queued(c, (*seen, rid)) for c in self.children.get(rid, [])))
        return set()

    def holding(self, quote):
        """Records whose text holds the quoted words, through their messages or their extracted text."""
        if self.texts is None:
            self.texts = {}
            for rid, *parts in self.db.execute("SELECT record_id, text, url, sender, thread FROM entry"):
                self.texts[rid] = self.texts.get(rid, "") + " " + squash(" ".join(p or "" for p in parts))
            sha_text = dict(self.db.execute("SELECT sha256, text FROM extract WHERE kind='text'"))
            for rid, r in self.records.items():
                if r["kind"] in ("mail", "conversation", "browsing", "calls") and r["sha256"] in sha_text:
                    self.texts[rid] = self.texts.get(rid, "") + " " + squash(sha_text[r["sha256"]])
        return {rid for rid, t in self.texts.items() if squash(quote) in t}

    def find(self, place):
        """(found records, why not). File and member places match by path, then by hash. Places inside a
        mailbox, chat or browser history match the record under that file that holds the quoted words."""
        path = place["path"] + (f"!/{place['member']}" if place.get("member") else "")
        if place["kind"] == "file":
            hit = [r for r in self.by_path.get((place["drive"], path.lower()), []) if not place["deleted"] or r["deleted"]]
            return {r["record_id"] for r in hit or self.by_sha.get(place.get("sha256"), [])}
        base = path.lower()
        return {rid for rid in self.holding(place["quote"])
                if self.records[rid]["kind"] == place["kind"] and self.drive(self.records[rid]) == place["drive"]
                and self.records[rid]["path"].lstrip("/").lower().startswith(base)}


def score(run, key, brief_ids):
    out = {"scale": key["scale"], "items": [], "problems": []}
    for name, image in key["images"].items():
        got = [i for i in run.images.values() if pathlib.PurePath(i["name"]).stem == name]
        if not got:
            out["problems"].append(f"image {name} is not in the run")
        elif got[0]["sha256"] != image["sha256"]:
            out["problems"].append(f"image {name} has another hash than the key's: wrong build of the set")
        elif not got[0]["after_ok"]:
            out["problems"].append(f"image {name}: the hash after the run was not confirmed")
    where = {}
    for item in key["items"]:
        found = set().union(*(run.find(p) for p in item["places"]))
        where[item["id"]] = set().union(*(run.queued(r) for r in found)) if found else set()
        out["items"].append({"id": item["id"], "kind": item["kind"], "title": item["title"], "found": bool(found), "queued": bool(where[item["id"]]),
                             "disposition": sorted({run.records[r]["disposition"] + ": " + (run.records[r]["reason"] or "") for r in found})})
    planted = [i for i in key["items"] if i["kind"] == "planted"]
    decoys = [i for i in key["items"] if i["kind"] == "decoy"]
    state = {i["id"]: i for i in out["items"]}
    total = len(run.records)
    queue = sum(r["disposition"] == "queued" for r in run.records.values())
    out["cuts"] = {"planted": len(planted), "planted_listed": sum(state[i["id"]]["found"] for i in planted),
                   "planted_surviving": sum(state[i["id"]]["queued"] for i in planted),
                   "lost": [i["id"] for i in planted if not state[i["id"]]["queued"]],
                   "records": total, "queue": queue, "reduction": round(1 - queue / total, 4) if total else 0,
                   "by_disposition": dict(run.db.execute("SELECT disposition, COUNT(*) FROM record GROUP BY 1")),
                   "queue_by_route": dict(run.db.execute("SELECT route, COUNT(*) FROM record WHERE disposition='queued' GROUP BY 1"))}
    out["cuts"]["counts_add_up"] = sum(out["cuts"]["by_disposition"].values()) == total
    out["flagged"] = [{"path": f["path"], "listed_for_a_person": any(r["disposition"] == "flagged" for r in run.by_path.get((f["drive"], f["path"].lower()), []))} for f in key["flagged"]]
    out["briefs"] = {}
    for brief, bid in brief_ids.items():
        rows = {r["record_id"]: r for r in run.db.execute("SELECT * FROM ranking WHERE brief_id=?", (bid,))}
        # positions are counted over the queue, so a gap in the numbering cannot help
        order = {rid: n for n, rid in enumerate(sorted(rows, key=lambda r: (rows[r]["position"], r)), 1)}
        best = {i: min((r for r in rids if r in order), key=order.get, default=None) for i, rids in where.items()}
        right = [i["id"] for i in planted if best[i["id"]] and rows[best[i["id"]]]["grp"] == i["groups"][brief]]
        wrong = [{"id": i["id"], "expected": i["groups"][brief], "got": rows[best[i["id"]]]["grp"] if best[i["id"]] else None,
                  "position": order.get(best[i["id"]])} for i in planted if i["id"] not in right]
        groups = {}
        for g in ("fits", "against", "outside"):
            want = [i["id"] for i in planted if i["groups"][brief] == g]
            groups[g] = {"expected": len(want), "right": sum(i in right for i in want)}
        top = {n: sum(1 for i in planted if best[i["id"]] and order[best[i["id"]]] <= n) for n in TOPS}
        out["briefs"][brief] = {"brief_id": bid, "ranked": len(rows), "recall": {n: round(c / len(planted), 4) for n, c in top.items()}, "recall_counts": top,
                                "group_accuracy": round(len(right) / len(planted), 4), "groups": groups, "wrong_group": wrong,
                                "decoys_in_top_50": [i["id"] for i in decoys if best[i["id"]] and order[best[i["id"]]] <= 50],
                                "decoys_called_relevant": [i["id"] for i in decoys if best[i["id"]] and rows[best[i["id"]]]["grp"] != "none"],
                                "records_called_relevant": sum(r["grp"] != "none" for r in rows.values())}
    out["seconds_per_stage"] = {f"{n} {i or ''}".strip(): s for n, i, s in run.db.execute("SELECT name, image_id, seconds FROM stage ORDER BY started")}
    return out


def find_briefs(run):
    texts = {p.stem: squash(re.search(r"text: >\n  (.*)", p.read_text()).group(1)) for p in (HERE / "briefs").glob("*.yaml")}
    rows = [(r["brief_id"], squash(r["text"])) for r in run.db.execute("SELECT brief_id, text FROM brief")]
    return {name: bid for name, text in sorted(texts.items()) for bid, got in rows if got == text}


def report(s):
    c, lines = s["cuts"], []
    lines.append(f"Planted items listed: {c['planted_listed']} of {c['planted']}. In the model queue: {c['planted_surviving']} of {c['planted']}." + (f" LOST: {', '.join(c['lost'])}." if c["lost"] else ""))
    lines.append(f"Records: {c['records']}. Model queue: {c['queue']} ({c['reduction']:.1%} cut). Counts add up: {'yes' if c['counts_add_up'] else 'NO'}.")
    lines.append("Queue by route: " + ", ".join(f"{k} {v}" for k, v in sorted(c["queue_by_route"].items(), key=str)))
    for f in s["flagged"]:
        lines.append(f"Encrypted archive listed for a person: {'yes' if f['listed_for_a_person'] else 'NO'}")
    for name, b in s["briefs"].items():
        if not b["ranked"]:
            lines.append(f"\nBrief {name}: the run holds this brief but has not ranked anything for it yet.")
            continue
        lines.append(f"\nBrief {name}: " + ", ".join(f"top {n} holds {b['recall_counts'][n]} of {c['planted']} ({b['recall'][n]:.0%})" for n in TOPS))
        lines.append(f"  group right for {b['group_accuracy']:.0%}: " + ", ".join(f"{g} {v['right']} of {v['expected']}" for g, v in b["groups"].items()))
        lines.append(f"  decoys in the top 50: {len(b['decoys_in_top_50'])}. Decoys called relevant: {len(b['decoys_called_relevant'])}. Records called relevant: {b['records_called_relevant']} of {b['ranked']}.")
        for w in b["wrong_group"]:
            lines.append(f"    {w['id']}: expected {w['expected']}, got {w['got'] or 'no ranking'}, position {w['position']}")
    if not s["briefs"]:
        lines.append("No ranking for a scenario brief in this run.")
    lines.append("\nSeconds per stage: " + (", ".join(f"{k} {v:.0f}" for k, v in s["seconds_per_stage"].items() if v is not None) or "none recorded"))
    lines += [f"PROBLEM: {p}" for p in s["problems"]]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--key", default=HERE / "answer-key.json")
    ap.add_argument("--brief", action="append", default=[], metavar="NAME=ID")
    ap.add_argument("--json")
    a = ap.parse_args()
    run, key = Run(a.run), json.loads(pathlib.Path(a.key).read_text())
    s = score(run, key, dict(b.split("=", 1) for b in a.brief) or find_briefs(run))
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps(s, indent=1, ensure_ascii=False))
    print(report(s))
    sys.exit(1 if s["problems"] or s["cuts"]["lost"] or not s["cuts"]["counts_add_up"] else 0)


if __name__ == "__main__":
    main()
