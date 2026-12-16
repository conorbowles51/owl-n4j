# The triage run database

One run writes one folder. Every stage reads and adds to the same SQLite file in it. Owner of stages 0 to 3, the
report and the Loupe bundle: `tr-triage`. Owner of stages 4 and 5 (`reading`, `ranking`): `tr-models`.

```
<run>/
  run.db            the run database (this document)
  run-log.jsonl     append-only, hash-chained log: who, when, tool versions, image hashes, settings, every stage
  store/ab/<sha256> the bytes of every file that a model may read, named by SHA-256 and verified on write
  thumbs/<sha256>.jpg
  keyframes/<sha256>/<milliseconds>.jpg     written by stage 4
  documents/<sha256>.json                   the reader's document of a file, written by stage 4 (READING-FORMAT.md)
  records.jsonl     one line per record, the shape of section 4.5 of the plan (written by `export`)
  report/           review report, CSV
  bundles/          Loupe import bundles (BUNDLE.md)
```

Times are UTC, ISO 8601, ending in `Z`. A time whose zone the source does not state is kept as printed in `times`
and converted with the run's `timezone` setting. The evidence images are opened read-only and hashed before and after.

## `image`
`image_id` (1, 2, ...), `path`, `name`, `format` (raw, ewf), `size` (bytes of media), `sha256`, `md5` (of the media
inside the container, so an E01 and a raw copy of one disk agree), `stored_hashes` (JSON, from the container),
`verified` (0/1), `after_sha256`, `after_ok`.

A source other than a disk image (READERS.md) has its row here too.

## `volume`, `unallocated`
`volume`: `image_id`, `partition`, `start`, `length`, `description`, `fs_type`, `block_size`, `files`, `error` (why no file could be listed, such as
encryption). `unallocated`: the byte ranges no file uses.

## `record`: one row per item, whatever its type

| Column | Meaning |
|---|---|
| `record_id` | Text key. First 20 hex characters of SHA-256 over image hash, partition, file system address, path and `locator`. A rerun gives the same id. |
| `kind` | `file` (on the disk), `deleted` (found through the file system), `carved` (found in unallocated space), `found_text` (one list per partition of the mail addresses, phone numbers and web addresses that lie in its unallocated space, each with the first image byte), `member` (inside an archive, mailbox attachment or phone backup), `mail` (one email), `conversation` (one chat, one day), `browsing` (one profile, one day), `calls` (one call log, one day) |
| `image_id`, `image_hash` | Source image and its SHA-256 |
| `partition` | `p<slot>@<first sector>`; `p0@0` when the image is one file system |
| `fs_address` | The Sleuth Kit address: `<inode>-<type>-<id>` on NTFS, `<inode>` elsewhere, `carved@<byte offset>` |
| `path`, `name` | Full path on the partition. For anything inside a container: `<container path>!/<member path>` |
| `deleted` | 0/1 |
| `parent` | `record_id` of the container, or null |
| `locator` | Where inside the parent: member path, `mbox@<byte offset>`, `<database table>:<row ids>` |
| `depth` | 0 on the disk, 1 inside a container, and so on |
| `sha256`, `md5`, `size` | Of the record's own bytes. For `conversation`, `browsing` and `calls`: of the canonical text in `extract`. |
| `true_type` | MIME type from the content, never from the name |
| `ext_mismatch` | 0/1: the name's extension disagrees with the content |
| `encrypted` | 0/1 |
| `mtime`, `atime`, `ctime`, `crtime` | File system times |
| `taken_at`, `internal_at` | Time taken from EXIF; creation time inside a video, audio file, document or mail |
| `lat`, `lon`, `device` | From EXIF or video metadata |
| `times` | JSON: every time as the source printed it, with its source, for example `{"exif:DateTimeOriginal": "2025:06:14 22:41:07", "exif:OffsetTimeOriginal": null}` |
| `disposition` | `queued`, `known`, `duplicate`, `container`, `set_aside`, `flagged`, `unreadable` (below) |
| `reason_code`, `reason` | Short code, and the plain sentence shown to a person |
| `duplicate_of` | `record_id` of the copy that goes forward |
| `near_group`, `near_of` | Near-identical images: group id, and the representative's `record_id`. Two pictures that look the same but carry other numbers (two receipts of one layout) are not near copies. |
| `priority` | 0 first. 10 normal, 5 dated in the window or naming a term of the brief (a term found in more than 5% of the queue, and in more than 50 files, does not count here), 0 both, 20 outside the date window, 25 small image, program text or app database, 30 near copy of another image that stands at least as high as this one would. Lower number is read earlier. Nothing in the queue is skipped. |
| `priority_reason` | Plain sentence |
| `route` | `document`, `scan`, `mail`, `chat`, `browsing`, `image`, `audio`, `video`, or null when not queued |
| `error` | Text of a read or parse failure, or null |
| `alias` | A better name than the path: the path before the Recycle Bin, or a phone backup's own name for the file |
| `width`, `height`, `duration_ms`, `phash` | Picture size, length of audio or video, perceptual hash of a picture |
| `expanded` | 1 once its contents were looked for |

**Dispositions.** Every record has exactly one, and the counts per reason add up to the number of records.

| | Means | In the model queue |
|---|---|---|
| `queued` | Goes to a model | yes |
| `known` | In the known-file hash set | no |
| `duplicate` | Same SHA-256 as `duplicate_of` | no |
| `container` | Opened; its contents are their own records | no |
| `set_aside` | Program, font, file system metadata, empty file | no |
| `flagged` | A person must look: encrypted, unknown type, too large or too deep to open | no |
| `unreadable` | Could not be read; `error` says why | no |

## The model queue

```sql
SELECT * FROM model_queue ORDER BY priority, record_id;   -- a view: disposition = 'queued'
```
The bytes are at `store/<first two characters>/<sha256>`. SHA-256 is unique in the queue, because duplicates have left it.

## `extract`: text without a model
`sha256`, `kind` (`text`, `ocr`), `text`, `language`, `extractor`, `extractor_version`, `pages` (JSON list of
character offsets where each page starts, or null), `error`. Key: `sha256, kind`.
A `scan` is a PDF or image of a page with no usable text layer: its `ocr` text is here, and the vision model may read it again.
A `mail`, `conversation`, `browsing` or `calls` record has its canonical text here. Evidence text is never reworded.

## `entry`: the messages, visits and calls inside a record
`entry_id`, `record_id` (the mail, conversation, browsing or calls record), `container_id` (the file it came from),
`seq`, `kind` (`message`, `visit`, `search`, `call`, `mail`), `sent_at`, `sent_raw` (as printed), `sender`,
`recipients` (JSON), `thread`, `text`, `url`, `deleted`, `locator`, `attachment_id` (`record_id`), `attachment_name`.

## `hit`: words and patterns from the brief
`record_id`, `term`, `kind` (`name`, `place`, `phone`, `plate`, `amount`, `word`), `count`, `sample` (quoted text
around the first hit), `offset`, `where_found` (`path`, `text`, `ocr`).

## `reading`: stage 4, one row per model pass
`reading_id`, `sha256`, `record_id`, `route`, `kind` (`transcript`, `description`, `image_text`, `summary`,
`judgement`), `content` (the text), `data` (JSON), `keyframes` (JSON list of `{"ms": 1500, "path": "keyframes/..."}`),
`segments` (JSON list of `{"start_ms", "end_ms", "speaker", "text"}`), `language`, `model`, `model_digest`,
`prompt_version`, `settings` (JSON), `stage_version`, `started`, `finished`, `error`.
Unique: `sha256, kind, model_digest, prompt_version, stage_version`. A stopped run continues from the first missing one.

## `ranking`: stage 5
`brief_id`, `record_id`, `position` (1 is first, across all groups), `grp` (`fits`, `against`, `outside`), `score` (0 to 1),
`reason` (one line), `quote` (exact words it rests on, or null), `frame_ms` (video or audio position, or null),
`model`, `model_digest`, `prompt_version`, `settings`, `stage_version`, `created`, `data` (JSON), `error`. Key: `brief_id, record_id`.
A record judged not relevant has `grp = 'none'` and still has a position, so the coverage line adds up.

## `brief`
`brief_id` (first 12 characters of the SHA-256 of the file), `text`, `structured` (JSON), `created`.

A brief is a YAML or JSON file:
```yaml
text: >
  One paragraph: people, places, times, claims.
timezone: Europe/Dublin            # zone of the events and of times with no stated zone
window: {from: "2025-06-14T18:00", to: "2025-06-15T06:00"}   # optional, orders the queue only
people: []      # the rest is optional; phones, plates and amounts in the text are also found by pattern
places: []
phones: []
plates: []
amounts: []
words: []
```

## `run`, `stage`
`run`: key and value (tool versions, settings, operator, schema version).
`stage`: `name`, `image_id`, `version`, `started`, `finished`, `seconds`, `counts` (JSON).

## For a scorer
Match a planted item by `image.name`, `path` and `deleted`, or by `sha256`. It survives the cuts when its record is
`queued`, or is a `duplicate` whose `duplicate_of` is queued, or is a `container` with a queued record inside it.

## Changing this
Schema version 1. Add columns freely; tell `tr-triage` and `tr-models` before renaming or removing one.
