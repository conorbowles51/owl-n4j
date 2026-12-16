# The reading format, version 1

One file read by a program or a model gives one reading: the file, and a list of **layers**. A layer is one kind of output
from one producer. Every item in a layer points to the place in the original it was read from.

Everything here is a reading, not a fact. A person confirms or corrects an item in Loupe; the reading stays as it was made.

## Where it travels
Inside the reader's extracted document (`format: "loupe-extracted-document"`, `version: 1`), as the top-level key `reading`:

```json
{"format": "loupe-extracted-document", "version": 1, "source": {}, "text": "...", "metadata": {}, "tables": [],
 "reading": {"format": "loupe-reading", "version": 1, "file": {}, "layers": [], "text_anchors": []}}
```

A document with no `reading` is still valid: it has text only. A version this Loupe does not know is refused in words, never
read in part. Unknown keys are kept and ignored.

## `file`
`kind` (`document`, `image`, `audio`, `video`), `true_type` (MIME, from the bytes), `name`, `sha256`, `md5`, `size`, and what
applies of `pages`, `width`, `height`, `duration_ms`. `source` (optional): where the file came from, as one entry of `places` in
`BUNDLE.md`. `sha256`
may be left out here when the document's own `source` states it. Width and height are those of the picture upright, after its stored rotation is applied.

## A layer

| Key | Meaning |
|---|---|
| `id` | Unique in the reading: the kind and a number, `ocr-1`. Two producers of one kind make two layers; neither replaces the other. |
| `kind` | `text`, `ocr`, `description`, `objects`, `people`, `speech`, `sound`, `scenes`, `metadata`, `embedding`, `events`, `checks` |
| `producer` | `made_by` (`model` or `program`), `name`, `version` (programs), `digest` (models: the full Ollama digest, or the SHA-256 of the model file), `prompt_version`, `settings` |
| `state` | `read`; `partial` (some of it could not be read); `failed`; `not_run` (this kind applies to the file and was not made) |
| `reason` | Plain words. Required unless `state` is `read`. |
| `notes` | Optional list of plain sentences a person must see with the layer, such as "Speakers are not told apart." |
| `items` | Below. An empty list with `state: read` means it was looked for and nothing was found. |

## An item
`id` (unique in the reading: the layer id, a colon and a number, `ocr-1:12`), `anchor`, `confidence` (0 to 1, or left out when
the producer gives none; never invented), and the keys of its kind.

## The anchor
One shape for every kind of file. At least one of page, time or box; `{"whole": true}` when the item is about the whole file.

| Key | Meaning |
|---|---|
| `page` | Page number, from 1 |
| `start_ms`, `end_ms` | Whole milliseconds from the start of the recording, `end_ms` >= `start_ms`. Always both. |
| `frame_ms` | The single frame the item was read from, inside the range. The range is then the stretch that frame stands for. |
| `box` | `[left, top, right, bottom]`, each 0 to 1 of the width and height, from the top left of the upright page, picture or frame. On a recording it holds at `frame_ms`, and needs it. |

Boxes are fractions, so they hold at any size. A model that answers in pixels of a resized picture is converted by the producer.
A box that cannot be trusted (outside the picture, or with no area) is left out and the item kept.

## Items by kind

| Kind | Keys |
|---|---|
| `text` | `text`: the file's own words, one item a page or a block. Left out when `text_anchors` places the item in the document's text. |
| `ocr` | `text`: one printed line. `parsed`: optional list, below. `overlay`: true for words laid over a video by the camera. `reads_again`: the id of the line this one is a second reading of, by another reader; both stay, and `checks` says where they differ. |
| `description` | `text`: what is shown |
| `objects` | `label`: one plain noun. Optional `text`: detail, such as a colour. |
| `people` | `person`: "person 1". `text`: clothing and position. `sightings`: list of `{"anchor"}`. Never a name, an identity, an age or an ethnicity. The item's own anchor spans all sightings. |
| `speech` | `speaker`: "speaker 1", or null when speakers were not told apart. `text`: the words in the language spoken. `language` (ISO 639-1). `translation`: optional `{"language", "text", "producer"}`, always beside the words, never instead of them. |
| `scenes` | `number` (from 1). The anchor is the scene, with `frame_ms` its keyframe. `thumbnail`: optional `{"path", "sha256"}`, relative to the bundle. Loupe makes its own from the video. |
| `metadata` | `field` (`time`, `place`, `device`, `other`), `name` (the source's own field name), `source` (`file system`, `exif`, `container`, `overlay`), `printed` (as written), and where it can be worked out `utc` for a time or `lat`, `lon` for a place. Each source is its own item. They may disagree and are never merged. A clock with no stated zone has no `utc`. |
| `sound` | `label`: what is heard, such as "dog barking", in the words of the model's own list. `confidence` is the model's. |
| `embedding` | `vector`: the picture as numbers for image search, base64 of little-endian 16-bit floats of unit length; `phash`: its perceptual hash, 16 hex digits, for copies and near copies. One item a picture or still. Loupe keeps them apart from the reading, for the search of pictures and of copies, and does not show the numbers. |
| `checks` | `text`: where two readers disagree, or a file's own dates do, in one plain sentence. `rests_on`: the ids that disagree. A program writes them and nothing settles them but a person. |
| `events` | `text`: what happens. `rests_on`: ids of the items it was made from, at least one, each in this reading. |

**`parsed`**: `{"type", "value", "printed"}`. `printed` is the exact part of `text`. `type` and the form of `value`:
`date` (2025-06-14), `time` (23:41 or 23:41:07), `datetime` (2025-06-14T23:41:07), `plate` (capitals, no spaces), `phone`
(digits, with a leading + when printed), `amount` ("12.50 EUR"; the currency only when printed), `speed` ("48 km/h"), `place`
("53.35,-6.26"). A value that cannot be trusted has
`"unclear": true` and no `value`: a date that can be read two ways (04/05/2025) lists both under `could_be`, and a burned-in
clock that does not run with the rest of the clip says why under `why`.

## The text, and how it points back
`text` in the extracted document is what search and entity extraction read. `text_anchors` joins it to the items:
a list of `{"start_char", "end_char", "item"}`, in order. Offsets count Unicode characters (code points) in `text`. A passage may be
covered by several. Text with no anchor (headings, notes on what was not read) is allowed. An item whose words are not in the
text is listed in its layer all the same.

## Rules
1. Nothing is dropped silently: what was not read is a layer with `state` and `reason`.
2. Evidence words are copied, never reworded or corrected.
3. No face recognition and no face matching. People in a picture are numbered.
4. An item that cites another cites it by `id`. A citation to a missing id makes the layer invalid.
5. Several readers of one kind each write a layer, side by side. Where they disagree, both stay and `checks` says so.
6. What a model said and the reader did not keep as a finding is told in the layer's `notes`, in the model's words: a list of
   what a picture does not show, or a printed word it named as an object.

## In the code
`backend/services/readings/reading_format.py` checks a reading (`problems(reading)` gives the faults in words) and builds one
(`layer`, `anchor`, `text_anchors`). It needs only the Python standard library. The reader (`evidence-engine/app/read_file.py`)
returns the reading; nobody else writes per-type reading code.

## Example: a clip

```json
{"format": "loupe-reading", "version": 1,
 "file": {"kind": "video", "true_type": "video/mp4", "name": "clip_0007.mp4", "sha256": "…", "size": 4182230,
          "width": 1280, "height": 720, "duration_ms": 41000},
 "layers": [
  {"id": "scenes-1", "kind": "scenes", "state": "read", "reason": null,
   "producer": {"made_by": "program", "name": "ffmpeg", "version": "7.1", "settings": {"scene_change": 0.3}},
   "items": [{"id": "scenes-1:1", "number": 1, "anchor": {"start_ms": 0, "end_ms": 20000, "frame_ms": 0}}]},
  {"id": "ocr-1", "kind": "ocr", "state": "read", "reason": null,
   "producer": {"made_by": "program", "name": "tesseract", "version": "5.5.0", "settings": {"psm": 11}},
   "items": [{"id": "ocr-1:1", "text": "2025-06-14 23:41:07 48 km/h", "confidence": 0.91, "overlay": true,
              "anchor": {"start_ms": 0, "end_ms": 20000, "frame_ms": 0, "box": [0.02, 0.93, 0.41, 0.98]},
              "parsed": [{"type": "datetime", "value": "2025-06-14T23:41:07", "printed": "2025-06-14 23:41:07"},
                         {"type": "speed", "value": "48 km/h", "printed": "48 km/h"}]}]},
  {"id": "events-1", "kind": "events", "state": "read", "reason": null,
   "producer": {"made_by": "model", "name": "qwen3:4b-instruct", "digest": "…", "prompt_version": "events-1",
                "settings": {"temperature": 0, "seed": 1}},
   "items": [{"id": "events-1:1", "text": "The car drives on a wet road at night.", "rests_on": ["ocr-1:1"],
              "anchor": {"start_ms": 0, "end_ms": 20000}}]}],
 "text_anchors": [{"start_char": 14, "end_char": 41, "item": "ocr-1:1"}]}
```
