# The Loupe import bundle, version 1

Made by `triage send`, read by Loupe's import. A folder:

```
loupe-triage-bundle.json            the list: every file, its places, times and readings
loupe-triage-bundle.json.sha256     "<sha256>  loupe-triage-bundle.json". The list names the hash of everything else,
                                    so this one hash covers the whole bundle.
files/<sha256>                      each original once, byte for byte, hashed again after the copy
documents/<sha256>.json             the reader's full document of that original: text with its pages, timed segments and layers
keyframes/<sha256>.jpg              video frames the readings cite
run-log.jsonl                       the triage run log, hash-chained
```

Refuse the bundle when the list does not match its hash. Refuse a single file whose hash differs, list it, and go on with the rest.

## The list
`format` ("loupe-triage-bundle"), `version` (1), `run_id`, `made_at`, `tool_version`, `timezone`, `brief_id`, `brief_sha256`,
`asked_for` (what the person chose by), `images` (`name`, `format`, `sha256`, `md5`, `size`), `other_files` (path to SHA-256),
`left_out` (`record_id`, `path`, `reason`: chosen items with no content) and `files`.

## One entry of `files`
One per SHA-256, in rank order.

| Field | Meaning |
|---|---|
| `file`, `sha256`, `md5`, `size`, `name`, `true_type` | The copy, and the name to show |
| `record_id`, `kind` | As in `SCHEMA.md` |
| `derived` | true: the triage tool wrote this text from a chat, call or browsing database. That database is in the bundle too. |
| `error` | What could not be read, or null |
| `lat`, `lon`, `place_source`, `device` | As written inside the file |
| `triage` | `rank` (1 is first), `group` (`fits`, `against`, `outside`, `none`), `score`, `reason`, `quote`, `frame_ms`, and the `model`, `model_digest`, `prompt_version`, `settings`, `finished` that judged it. Null when no model ranked it. |
| `chosen_by` | `selection`, or `with the conversation read from it` |
| `places` | Every place the file was found: `record_id`, `image_name`, `image_sha256`, `partition`, `fs_address`, `path`, `original_path` (before the Recycle Bin, or a phone backup's own name), `locator`, `kind`, `deleted`, `parent` (`path`, `sha256`) and `times` |
| `document` | `{"file": "documents/<sha256>.json", "sha256"}`, or null when no model has read the file. Loupe starts after its own extraction when this is here. Its shape is READING-FORMAT.md; the bundle copies it unchanged, with the scene thumbnails it names, at the same paths. |
| `readings` | Below |

`times`: a list of `{"source", "field", "utc", "printed"}`. Each names its source. They may disagree and are never merged:
a file copied later has a later file system time than the time inside it.

## Readings
`kind`: `text` and `ocr` (`made_by` "program", with `extractor`, `extractor_version`, `pages`), or `transcript`, `description`,
`image_text`, `summary`, `judgement` (`made_by` "model", with `model`, `model_digest`, `prompt_version`, `settings`, `stage_version`,
`finished`). Also `text`, `language`, `data`, `segments` (`start_ms`, `end_ms`, `speaker`, `text`) and `keyframes` (`ms`, `path`, `sha256`).
A model reading stays a suggestion until a person confirms it.

## Going back for more
`triage send --out <run>` with `--pick`, `--top`, `--folder`, `--name`, `--device`, `--from`, `--to` or `--like` writes a new bundle from the run
database. A program or other file the run did not keep is read again from its address on the image, and its hash is checked.
