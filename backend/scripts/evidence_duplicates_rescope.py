"""Re-mark duplicate marks that point outside their case, through EvidenceDBStorage.rescope_duplicate_marks.

A file marked a duplicate of another case's file, or of nothing (a copied case drops a target outside it), becomes a
duplicate of the earliest copy in its own case, or is no longer a duplicate when it is the case's first copy. Dry run
by default: it counts, writing nothing.

    set -a; . <app>/.env; set +a; PYTHONPATH=. python scripts/evidence_duplicates_rescope.py [--case <uuid>] [--apply]
"""
from __future__ import annotations

import argparse
import uuid


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    from postgres.session import _get_session_local
    from services.evidence_db_storage import EvidenceDBStorage

    with _get_session_local()() as db:
        out = EvidenceDBStorage.rescope_duplicate_marks(
            db, uuid.UUID(args.case) if args.case else None, apply=args.apply)
        if args.apply:
            db.commit()
        else:
            db.rollback()
    done = "changed" if args.apply else "would change"
    for case, c in sorted(out.items()):
        print(f"{case}: {c['pointed_at_case_file']} pointed at a file of the case, "
              f"{c['no_longer_duplicate']} no longer duplicates ({done})")
    print(f"all: {sum(c['pointed_at_case_file'] for c in out.values())} pointed at a file of the case, "
          f"{sum(c['no_longer_duplicate'] for c in out.values())} no longer duplicates in {len(out)} cases ({done})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
