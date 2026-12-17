"""A triage bundle entering a case: the files chosen on a drive, where each came from, and what a model read in each.

The bundle is a folder on this machine, made by the triage tool, with ``loupe-triage-bundle.json`` listing every file
it holds. ``services/triage_import.py`` reads it into a case; this module reads and checks the list and keeps its
records. Each file becomes ordinary evidence, filed under the drive image and folder it came from.

What triage recorded is kept on the evidence row under ``metadata['triage']``:

``places``    every place the bytes were found: drive image and its hash, partition, file system address, path,
              whether the file was deleted, the container it was inside, and every time with its source. Times that
              disagree stay side by side.
``judged``    each triage run's rank, group, reason and quoted words for the file, with the model that judged it.
``readings``  what was read in the file, each with the model, its digest, the prompt version and settings, or with
              the program that read it.
``own``       what the file says of itself: its place and device, whether triage wrote it from a database, and what
              could not be read.

A reading is never a finding: nothing here is copied to a date or a place of the file, and every screen labels it as
read by a model and not confirmed. The plain text of documents is not kept: Loupe reads documents itself, because its
citations need page and word positions, and that reading uses no model. The format is triage/BUNDLE.md.

Bytes already in the case are not added again: the existing file gains the new places and readings.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath

LIST_NAME = 'loupe-triage-bundle.json'
LIST_HASH_NAME = LIST_NAME + '.sha256'
FORMAT = 'loupe-triage-bundle'
VERSION = 1
KEY = 'triage'
TAG = 'From triage'
GROUPS = ('fits', 'against', 'outside', 'none')
PLACE_FIELDS = ('image_name', 'image_sha256', 'image_md5', 'partition', 'fs_address', 'path', 'original_path', 'locator',
                'kind', 'deleted', 'parent', 'times')
PLACE_KEY = ('image_sha256', 'partition', 'fs_address', 'path', 'locator')
JUDGED_FIELDS = ('rank', 'group', 'score', 'reason', 'quote', 'frame_ms', 'model', 'model_digest', 'prompt_version',
                 'settings', 'finished')
JUDGED_KEY = ('brief_id', 'rank', 'group', 'reason', 'quote', 'model_digest', 'prompt_version')
MODEL_KINDS = ('transcript', 'description', 'image_text', 'summary', 'judgement')
READING_FIELDS = ('kind', 'made_by', 'text', 'language', 'segments', 'keyframes', 'model', 'model_digest',
                  'prompt_version', 'settings', 'stage_version', 'extractor', 'extractor_version', 'finished')
READING_KEY = ('kind', 'text', 'model_digest', 'prompt_version', 'settings', 'extractor', 'extractor_version')
OWN_FIELDS = ('md5', 'true_type', 'kind', 'derived', 'error', 'lat', 'lon', 'place_source', 'device', 'chosen_by')
HASH = re.compile(r'[0-9a-f]{64}\Z')
NO_RANK = 10**9
# A phone's or browser's database: its conversations are files of their own in the bundle, and it travels as their source.
SOURCE_ONLY = 'with the conversation read from it'
# The processing service takes 1 MB of notes with a file. A longer reading is left out, and Loupe reads the file itself.
MAX_SUPPLIED_BYTES = 700_000


class BundleRefused(ValueError):
    """The bundle's list cannot be trusted, so nothing is read from it. The text is shown to the person."""


class FileRefused(ValueError):
    """One file of the bundle cannot be added. The text is shown beside its path; the other files go on."""


def _text(value):
    return value if isinstance(value, str) and value.strip() else None


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def read_list(folder):
    """The bundle's list, checked against the hash stored beside it. Returns (list, its SHA-256)."""
    path, beside = Path(folder) / LIST_NAME, Path(folder) / LIST_HASH_NAME
    if not path.is_file():
        raise BundleRefused('This folder holds no triage bundle.')
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not beside.is_file():
        raise BundleRefused('The bundle is incomplete: the hash of its file list is missing. Make the bundle again.')
    if beside.read_text(errors='replace').split()[:1] != [digest]:
        raise BundleRefused('The bundle has changed since it was made: its file list does not match its hash.')
    try:
        listed = json.loads(raw)
    except (ValueError, RecursionError):
        raise BundleRefused('The bundle\'s file list is damaged.') from None
    if not isinstance(listed, dict) or listed.get('format') != FORMAT or not isinstance(listed.get('files'), list):
        raise BundleRefused('The bundle\'s file list is not one Loupe knows.')
    if listed.get('version') != VERSION:
        raise BundleRefused(f'The bundle was made by another version of the triage tool (list version '
                            f'{listed.get("version")}; this Loupe reads version {VERSION}).')
    return listed, digest


def _kept(item, fields):
    return {key: item[key] for key in fields if item.get(key) not in (None, '', {}, [])}


def _place(item, images):
    if not isinstance(item, dict) or not _text(item.get('path')) or not HASH.match(str(item.get('image_sha256') or '')):
        raise FileRefused('The list does not say which drive image and path it came from.')
    image = images.get(item['image_sha256']) or {}
    place = _kept(item, PLACE_FIELDS)
    place.setdefault('image_name', image.get('name') or 'Unnamed drive image')
    if image.get('md5'):
        place.setdefault('image_md5', image['md5'])
    place['deleted'] = bool(item.get('deleted'))
    return place


def _by_model(item, what):
    """A model's words must name the model: they could not be labelled otherwise."""
    if not _text(item.get('model')) or not _text(item.get('model_digest')):
        raise FileRefused(f'{what} does not say which model made it.')


def _reading(item, true_type):
    """A reading to keep, or None for the text of a document, which Loupe reads itself."""
    if not isinstance(item, dict) or not _text(item.get('kind')):
        raise FileRefused('One of its readings is damaged.')
    if item['kind'] in MODEL_KINDS or item.get('made_by') != 'program':
        _by_model(item, 'One of its readings')
        return {**_kept(item, READING_FIELDS), 'made_by': 'model'}
    if item['kind'] == 'ocr' and str(true_type or '').startswith('image/'):
        return _kept(item, READING_FIELDS)
    return None


def _judged(item, listed):
    judged = item.get('triage')
    if judged is None:
        return None
    if not isinstance(judged, dict) or judged.get('group') not in GROUPS:
        raise FileRefused('The list puts it in a group Loupe does not know.')
    _by_model(judged, 'Its place in the triage order')
    return {**_kept(judged, JUDGED_FIELDS), **_kept(listed, ('run_id', 'brief_id'))}


def merged(stored, found, key):
    """``stored`` followed by every item of ``found`` not already there. Nothing stored is changed."""
    def identity(item):
        return json.dumps([item.get(name) for name in key], sort_keys=True, default=str)
    seen, result = {identity(item) for item in stored}, list(stored)
    for item in found:
        if identity(item) not in seen:
            seen.add(identity(item))
            result.append(item)
    return result


def _part(part, limit=120):
    """One folder or file name Loupe can store. The path exactly as it was on the drive stays in ``places``."""
    part = re.sub(r'[\x00-\x1f\\:/]', '_', part).strip()
    if part in ('', '.', '..'):
        return '_'
    ending = PurePosixPath(part).suffix[:20]
    return part if len(part) <= limit else part[:limit - len(ending)] + ending


def filed_under(place, name=None):
    """Where the file goes in the case: the drive image, then the folders it was in, then its name."""
    parts = [_part(part) for part in place['path'].replace('!/', '/').split('/') if part] or ['Unnamed file']
    if name:
        parts[-1] = _part(name)
    folders = parts[:-1] if len(parts) <= 13 else [*parts[:6], '_', *parts[-6:-1]]
    return str(PurePosixPath(_part(place['image_name']), *folders, parts[-1]))


def _entry(item, images, listed):
    """One entry of the list, checked. Raises FileRefused."""
    if not isinstance(item, dict):
        raise FileRefused('Its entry in the file list is damaged.')
    if not HASH.match(str(item.get('sha256') or '')):
        raise FileRefused('The list does not give its hash.')
    source = PurePosixPath(_text(item.get('file')) or '/')
    if source.is_absolute() or '..' in source.parts or '\\' in str(source):
        raise FileRefused('The list does not say where in the bundle it is.')
    if not isinstance(item.get('places'), list) or not item['places']:
        raise FileRefused('The list does not say which drive image and path it came from.')
    document = item.get('document')
    if document is not None:
        at = PurePosixPath((_text(document.get('file')) if isinstance(document, dict) else None) or '/')
        if at.is_absolute() or '..' in at.parts or not HASH.match(str(document.get('sha256') or '')):
            raise FileRefused('The list does not say where its reading is.')
        document = dict(source=at, sha256=document['sha256'])
    judged = _judged(item, listed)
    readings = [_reading(reading, item.get('true_type')) for reading in item.get('readings') or []]
    return dict(sha256=item['sha256'], source=source, document=document, name=_text(item.get('name')),
                source_only=item.get('chosen_by') == SOURCE_ONLY,
                rank=judged['rank'] if judged and isinstance(judged.get('rank'), int) else NO_RANK,
                record=dict(places=[_place(place, images) for place in item['places']],
                            judged=[judged] if judged else [],
                            readings=[r for r in readings if r],
                            own=_kept(item, OWN_FIELDS)))


def path_of(item):
    """The words that name an entry to a person, however damaged the entry is."""
    places = item.get('places') if isinstance(item, dict) else None
    first = places[0] if isinstance(places, list) and places and isinstance(places[0], dict) else {}
    return _text(first.get('path')) or (_text(item.get('name')) if isinstance(item, dict) else None)


def read_files(listed):
    """Every file in the list, in triage order (rank 1 first), and the entries refused.

    Returns (files, refused): files are dicts of sha256, source, name, rank and record; refused are dicts of path and
    reason. A content listed twice is one file with every place."""
    images = {i['sha256']: i for i in listed.get('images') or [] if isinstance(i, dict) and i.get('sha256')}
    files, refused = {}, []
    for number, item in enumerate(listed['files'], 1):
        try:
            entry = _entry(item, images, listed)
        except FileRefused as exc:
            refused.append(dict(path=path_of(item) or f'Entry {number:,} of the list', reason=str(exc)))
            continue
        held = files.get(entry['sha256'])
        if held is None:
            files[entry['sha256']] = entry
        else:
            held['record'], held['rank'] = joined(held['record'], entry['record']), min(held['rank'], entry['rank'])
            held['source_only'] = held['source_only'] and entry['source_only']
    return sorted(files.values(), key=lambda f: f['rank']), refused


def joined(kept, new):
    """``kept`` with everything in ``new`` it does not hold. What was kept is never changed."""
    return {**kept,
            'places': merged(kept.get('places') or [], new['places'], PLACE_KEY),
            'judged': merged(kept.get('judged') or [], new['judged'], JUDGED_KEY),
            'readings': merged(kept.get('readings') or [], new['readings'], READING_KEY),
            'own': {**new['own'], **(kept.get('own') or {})}}


def record_on(row, record):
    """Add what triage recorded to a file already in the case. Returns whether anything was new."""
    kept = (row.metadata_ or {}).get(KEY) or {}
    new = joined(kept, record)
    if new == kept:
        return False
    row.metadata_ = {**(row.metadata_ or {}), KEY: new}
    row.tags = sorted({*(row.tags or []), TAG})
    return True


def _segments(reading):
    return [dict(id=f'triage_{n}', start=round((s.get('start_ms') or 0) / 1000, 3), end=round((s.get('end_ms') or 0) / 1000, 3),
                 speaker=str(s.get('speaker') or 'unknown'), text=str(s.get('text') or ''))
            for n, s in enumerate(reading.get('segments') or []) if isinstance(s, dict)]


def supplied_reading(file):
    """What the processing service may use instead of reading the file a second time, or None: the whole document its own
    reader made in triage, or else, for a picture, recording or video, the newest transcript, description and text seen
    in the image, with what made each."""
    record = (getattr(file, 'metadata_', None) or {}).get(KEY) or {}
    if record.get('document'):
        return {'document': record['document']}
    chosen = {}
    for reading in record.get('readings') or []:
        kind = reading.get('kind')
        if kind not in ('transcript', 'description', 'image_text', 'ocr'):
            continue
        held = chosen.get(kind)
        if held is None or str(reading.get('finished') or '') >= str(held.get('finished') or ''):
            chosen[kind] = reading
    words = chosen.pop('ocr', None)  # a program's reading of the image's text stands in only where no model read it
    if words and 'image_text' not in chosen:
        chosen['image_text'] = words
    if not chosen:
        return None
    supplied = {kind: dict(text=reading.get('text') or '',
                           model=reading.get('model') or reading.get('extractor') or 'a program',
                           model_digest=reading.get('model_digest') or reading.get('extractor_version'),
                           prompt_version=reading.get('prompt_version'),
                           **({'segments': _segments(reading)} if kind == 'transcript' else {}))
                for kind, reading in chosen.items()}
    return supplied if len(json.dumps(supplied)) <= MAX_SUPPLIED_BYTES else None


def _words(text):
    """A text without its spacing and time marks, to see whether two readings say the same."""
    return re.sub(r'\[\d[\d:]*\]|\s+', '', text or '')


def detail(file):
    """What the file's panel shows, or None for a file that did not come from triage."""
    record = (file.metadata_ or {}).get(KEY)
    if not isinstance(record, dict):
        return None
    judged = record.get('judged') or []
    # Loupe's reader and the model behind it hand over the same words, and a judgement's words are its reason: once each.
    seen, readings = {_words(item.get('reason')) for item in judged}, []
    for reading in sorted(record.get('readings') or [], key=lambda item: item.get('kind') == 'document'):
        words = _words(reading.get('text'))
        if not words or words not in seen:
            seen.add(words)
            readings.append(reading)
    return dict(sha256=file.sha256, places=record.get('places') or [], judged=judged, readings=readings, own=record.get('own') or {})
