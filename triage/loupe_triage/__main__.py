from __future__ import annotations

import argparse
import os
import sys

from . import __version__


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("read", "rank"):           # the model stages keep their own options
        from loupe_models import __main__ as models
        return models.main(argv)
    p = argparse.ArgumentParser(prog="triage", description="List, order and report the files on disk images.",
                                epilog="Also: read and rank, the model stages. See 'triage read --help'.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", required=True, help="the run folder")
    common.add_argument("--operator", default=os.environ.get("TRIAGE_OPERATOR"), help="who runs it, for the log")

    r = sub.add_parser("run", parents=[common], help="read the images and order the files; a stopped run continues")
    r.add_argument("--image", action="append", required=True, help="a raw, split or E01 image; repeat for more")
    r.add_argument("--brief", required=True, help="YAML: text, window, people, places, ...")
    r.add_argument("--known", help="folder of known-file hashes")
    r.add_argument("--timezone", help="zone of times that state none (default: the brief's)")
    r.add_argument("--workers", type=int, default=max(1, min(16, (os.cpu_count() or 2) - 2)))
    r.add_argument("--languages", default="eng", help="Tesseract languages, such as eng+spa")
    r.add_argument("--max-file-gb", type=int, default=64)
    r.add_argument("--no-carve", action="store_true", help="skip the search of unused disk space")
    r.add_argument("--no-image-ocr", action="store_true", help="skip reading text in pictures")
    r.add_argument("--force", action="store_true", help="go on when disk space looks short")

    o = sub.add_parser("order", parents=[common], help="order a finished run by another brief")
    o.add_argument("--brief", required=True)
    sub.add_parser("verify", parents=[common], help="hash the images again and check the log and the counts")
    rep = sub.add_parser("report", parents=[common], help="write the review report and the CSV")
    rep.add_argument("--limit", type=int, default=3000, help="most items shown with pictures; the CSV holds every file")
    b = sub.add_parser("send", parents=[common], help="make a bundle for Loupe from a finished run")
    b.add_argument("--pick", help="the selection saved from the report")
    b.add_argument("--top", type=int, help="the first N ranked items of each group")
    b.add_argument("--folder", help="everything under this path, inside archives and mailboxes too")
    b.add_argument("--name", help="part of a file name, or a pattern such as *.jpg")
    b.add_argument("--device", help="camera or phone, as written in the files")
    b.add_argument("--from", dest="since", help="dated from here on, such as 2025-06-14T18:00")
    b.add_argument("--to", dest="until", help="dated up to here")
    b.add_argument("--like", help="most like this file: its path, hash or record id")
    b.add_argument("--most", type=int, default=100, help="with --like: at most this many")
    b.add_argument("--into", dest="to", help="folder for the bundle (default: <run>/bundles/<time>)")
    a = p.parse_args(argv)

    from . import pipeline
    if a.cmd == "run":
        pipeline.triage(a)
    elif a.cmd == "order":
        pipeline.reorder(a)
    elif a.cmd == "verify":
        pipeline.verify(a)
    elif a.cmd == "report":
        from . import report
        report.make(a)
    else:
        from . import bundle
        bundle.make(a)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped. The same command continues the run.", file=sys.stderr)
        raise SystemExit(130)
