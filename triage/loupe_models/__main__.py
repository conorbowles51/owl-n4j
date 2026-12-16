from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import signal
import sys
from pathlib import Path

from . import RANK_VERSION, READ_VERSION


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="loupe_models", description="Read the files a triage run queued and rank them against the brief.")
    p.add_argument("--models", default=os.environ.get("LOUPE_MODELS"), help="models.cpu.yaml or models.rocm.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="are the servers up and the pinned models there")
    c.add_argument("--speech-files", help="folder holding the whisper.cpp model file, to check its hash")
    w = sub.add_parser("list", help="write the list of files for Loupe's own reader")
    w.add_argument("--seen-at", help="the run folder's path inside the engine container")
    r = sub.add_parser("read", help="read every queued file; a stopped run continues")
    r.add_argument("--route", action="append", help="only this kind; repeat for more")
    r.add_argument("--limit", type=int, help="only the first N files of each lane")
    k = sub.add_parser("rank", help="rank the queue against the run's brief")
    k.add_argument("--brief-id")
    v = sub.add_parser("coverage", help="the line of counts")
    v.add_argument("--brief-id")
    for s in (w, r, k, v):
        s.add_argument("--out", required=True, help="the run folder")
        s.add_argument("--operator", default=os.environ.get("TRIAGE_OPERATOR"))
    b = sub.add_parser("bench", help="time every role on sample files")
    b.add_argument("--samples", required=True, help="a finished triage run, or a folder of pictures, pages, sound, video and text")
    b.add_argument("--report", help="write the result here as JSON")
    b.add_argument("--seconds", type=int, default=120, help="stop a role after about this long")
    q = sub.add_parser("compare", help="which readings and places in the queue two runs over the same evidence share")
    q.add_argument("runs", nargs=2, help="two run folders")
    a = p.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))

    if a.cmd == "compare":
        from .compare import compare
        print(json.dumps(compare(*map(Path, a.runs)), indent=2))
        return 0
    if a.cmd == "coverage":
        from .rank import coverage
        print(coverage(Path(a.out), a.brief_id))
        return 0
    if not a.models:
        p.error("name the models file with --models or LOUPE_MODELS")
    from . import config as settings
    config = settings.load(a.models)
    if a.cmd == "check":
        lines = settings.check(config, a.speech_files)
        for line in lines:
            print(f"{'ok  ' if line['ok'] else 'FAIL'} {line['role']:8} {line['model']:32} {line['url']}  {line['why']}")
        return 0 if all(x["ok"] for x in lines) else 1
    if a.cmd == "bench":
        from .bench import bench
        result = bench(config, Path(a.samples), a.seconds)
        if a.report:
            Path(a.report).write_text(json.dumps(result, indent=2) + "\n")
        return 0 if not result["failed"] else 1

    if a.cmd == "list":
        from loupe_triage import db

        from .engine import work_list
        from .read import too_small
        con = db.connect(Path(a.out) / "run.db")
        rows = con.execute("SELECT * FROM model_queue ORDER BY priority, record_id").fetchall()
        print(f"{work_list(Path(a.out), rows, a.seen_at, lambda r: too_small(r, config))} files for the reader")
        return 0

    from loupe_triage import db, guard
    from loupe_triage.runlog import RunLog
    run = Path(a.out)
    if not (run / "run.db").exists():
        raise SystemExit(f"{run} holds no triage run.")
    guard.require()
    log = RunLog(run / "run-log.jsonl", a.operator or os.environ.get("USER") or "unknown")
    roles = ("image", "page", "summary", "speech") if a.cmd == "read" else ("embed", "judge")
    settings.require_pinned(config, roles)

    def note(event: str, **data) -> None:
        body = log.add(event, **data)
        con = db.connect(run / "run.db")
        db.put_run(con, "log_seq", body["seq"])
        db.put_run(con, "log_head", body["hash"])
        con.commit()
        con.close()

    version = READ_VERSION if a.cmd == "read" else RANK_VERSION
    note(f"{a.cmd} started", version=version, profile=config.profile, limits=config.limits,
         models={n: {"model": config.role(n)["model"], "digest": config.role(n)["digest"]} for n in roles})
    started = dt.datetime.now(dt.timezone.utc)
    try:
        if a.cmd == "read":
            from .read import read_all
            result = read_all(run, config, routes=a.route, limit=a.limit, guard=lambda: guard.require(60))
        else:
            from .rank import coverage, rank
            result = rank(run, config, a.brief_id, guard=lambda: guard.require(60))
    except BaseException as error:
        note(f"{a.cmd} stopped", why=str(error)[:300] or type(error).__name__)
        raise
    ended = dt.datetime.now(dt.timezone.utc)
    con = db.connect(run / "run.db")
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    db.put(con, "stage", {"name": a.cmd, "image_id": 0, "version": version, "started": started.strftime(stamp),
                          "finished": ended.strftime(stamp), "seconds": round((ended - started).total_seconds(), 1),
                          "counts": result}, replace=True)
    con.commit()
    con.close()
    note(f"{a.cmd} finished", **result)
    print(json.dumps(result, indent=2))
    if a.cmd == "rank":
        print(coverage(run, a.brief_id))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Stopped. The same command continues the run.", file=sys.stderr)
        raise SystemExit(130)
