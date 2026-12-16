# Local triage

Reads disk images read-only, lists every file, sets aside known system files and exact duplicates, orders the rest
and hands it to local models. Every file keeps a plain reason for where it went, and nothing leaves the machine.

- `SCHEMA.md`: the run database that every stage shares.
- `loupe_triage/`: intake, listing, cuts, routing, report and the Loupe bundle.
