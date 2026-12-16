"""A picture, recording or video whose reading was already made in triage is not read by a model again.

The backend sends the reading with the file (``supplied_reading`` in its processing metadata): the transcript, the
description and the text seen in the image, each with the model that made it. It takes the place of this service's own
transcription or image reading and nothing else: the file's own data (date taken, place, size, length) is still read
here, and the text goes through the same extraction, grounding and checks as any other. Documents are never read this
way: their citations need page and word positions, and reading them uses no model.

A file may instead travel with the whole document this service's reader made of it in triage (``document``: a path in
the case's folder and its SHA-256; made by app/read_file.py). That is used as it is for any type of file, so a file gives the same text whichever
way it enters Loupe.
"""
import asyncio
import hashlib
import json
import os

from app.phone import paths
from app.pipeline import extract_text as reader

FORMAT, VERSION = 'loupe-extracted-document', 1


class SuppliedDocumentError(ValueError):
    """The document that came with the file cannot be used; the file fails with this reason."""


def _read_document(supplied, case_id, file_path):
    _, path = paths.resolve(str(case_id), supplied.get('path'), expect='file')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != supplied.get('sha256'):
        raise SuppliedDocumentError('The reading made in triage has changed since it was imported')
    made = json.loads(raw)
    if made.get('format') != FORMAT or made.get('version') != VERSION or not isinstance(made.get('text'), str):
        raise SuppliedDocumentError('The reading made in triage is not in a form this version of Loupe knows')
    if made.get('state') == 'refused':
        return None
    with open(file_path, 'rb') as original:
        if hashlib.file_digest(original, 'sha256').hexdigest() != (made.get('source') or {}).get('sha256'):
            raise SuppliedDocumentError('The reading made in triage is of a different file')
    metadata = dict(made.get('metadata') or {})
    if made.get('reading') is not None:
        metadata['reading'] = made['reading']
    metadata['read_in_triage_by'] = made.get('reader')
    return reader.ExtractedDocument(text=made['text'], metadata=metadata, tables=made.get('tables') or [])


def _text(supplied, kind):
    return ((supplied.get(kind) or {}).get('text') or '').strip()


def _made_by(supplied):
    """Which model read what, kept with the document's text."""
    return {kind: {key: value for key, value in reading.items() if key in ('model', 'model_digest', 'prompt_version')}
            for kind, reading in supplied.items()}


async def document_from(supplied, file_path, file_name, case_id=None):
    """The document made from a supplied reading, or None when this service must read the file itself."""
    if not isinstance(supplied, dict) or not supplied:
        return None
    if supplied.get('document'):
        document = await asyncio.to_thread(_read_document, supplied['document'], case_id, file_path)
        if document is None:
            return None  # triage could not read it either: this service tries, and reports its own reason
        return reader._sanitize_extracted(document)
    kind = reader._sniffed_media_kind(file_path, os.path.splitext(file_name)[1].lower())
    transcript, seen = supplied.get('transcript'), [k for k in ('description', 'image_text') if supplied.get(k)]
    if kind == 'image' and seen:
        metadata = await asyncio.to_thread(reader._extract_image_metadata, file_path)
        metadata['image_provider'] = 'triage'
        metadata['image_model'] = supplied[seen[0]]['model']
        text = _pictured(supplied)
    elif kind == 'audio' and transcript:
        metadata = {'file_type': 'audio', 'file_size': os.path.getsize(file_path)}
        duration = await asyncio.to_thread(reader._probe_media_duration_seconds, file_path)
        if duration is not None:
            metadata['duration_seconds'] = duration
        text = _text(supplied, 'transcript')
        _transcribed(metadata, transcript, text)
    elif kind == 'video' and (transcript or seen):
        metadata = await asyncio.to_thread(reader._get_video_metadata, file_path)
        parts, gaps = [], []
        spoken = _text(supplied, 'transcript')
        if spoken:
            parts.append('[Audio Transcription]\n' + spoken)
            metadata.update(has_transcription=True, transcription_status='transcribed')
            _transcribed(metadata, transcript, spoken)
        elif transcript:
            metadata['transcription_status'] = 'no_speech'
        elif metadata.get('has_audio'):
            metadata['transcription_status'] = 'failed'
            gaps.append('The audio track was not transcribed in triage.')
        if seen:
            parts.append('[Video Frame Descriptions]\n' + _pictured(supplied))
            metadata['frame_provider'] = 'triage'
        else:
            gaps.append('The pictures of this video were not read in triage.')
        if gaps:
            metadata.update(extraction_incomplete=True, extraction_gaps=gaps)
            parts.insert(0, '[Not Read]\n' + '\n'.join(gaps))
        text = '\n\n'.join(parts)
    else:
        return None
    metadata['read_in_triage_by'] = _made_by(supplied)
    return reader._sanitize_extracted(reader.ExtractedDocument(text=text, metadata=metadata))


def _pictured(supplied):
    described, written = _text(supplied, 'description'), _text(supplied, 'image_text')
    if described and written and written not in described:
        return f'{described}\n\n[Text in the image]\n{written}'
    return described or written


def _transcribed(metadata, transcript, text):
    metadata['transcription'] = text
    metadata['transcription_segments'] = transcript.get('segments') or []
    metadata['transcription_model'] = transcript['model']
