# Source readers

A collection is anything evidence arrives as: a disk image, a wiretap export, a folder of video. A reader turns one into records.
Everything after that (cuts, routes, models, report, bundle) works on records and does not change.

## The interface (`loupe_triage/readers/__init__.py`)

| | |
|---|---|
| `kind` | Name shown to people |
| `accepts(path)` | True when this reader knows the collection |
| `fingerprint(progress)` | `sha256`, `md5`, `size`, `format`, `stored`. Called before and after the run; a difference stops it. For a folder: the hash of its sorted list of paths, sizes and file hashes. |
| `rows(work, zone)` | Yields every item as a dict of `record` columns (`SCHEMA.md`). `path` is required. `fs_address` defaults to the path, `partition` to `p0@0`, `kind` to `file`. |
| `read(row)` | Yields the bytes of one item. Called from several processes. |
| `volumes`, `unused`, `counts` | Filled by `rows`: parts of the source and the reason any could not be read; space to search for lost files; counts for the log |

A row may also carry:
- `entries`: rows of the `entry` table, for what the source says about the item (a line sheet, a call record);
- `times`: a dict of printed times, each key naming its source (`linesheet:start`, `overlay:time`). Times from different sources stay apart;
- `disposition`, `reason_code`, `reason`: when the reader already knows the item has no content to read.

Register a reader with `readers.register(MyReader)`. `tests/test_readers.py` runs a small folder reader through the whole pipeline.

## Rules a reader keeps
1. Open the source read-only.
2. Yield every item. One that cannot be read gets a row and its reason; one that cannot be matched is listed as unmatched.
3. Yield the same rows in the same order each time.
4. Never turn two times into one.

## Readers to come
- **Wiretap:** one row per call audio file, matched to its line sheet or call record by session number. The line sheet goes in `entries`
  (`kind` `call`, `sender`, `recipients`, `text`), its times in `times` under `linesheet:`. A line sheet with no audio and an audio file with no
  line sheet each get their own row, with the reason. Call records give who called whom, for Loupe's graph.
- **Video folder:** file times in `mtime`, the time inside the file in `internal_at` (filled by the metadata stage), the time burned into the picture
  in `times` under `overlay:`.
- **Bulk audio:** like a folder; the export's index, when there is one, goes in `entries`.
- **Load-file production:** one row per document of the load file, with its production number in `locator` and its fields in `times` and `entries`.
