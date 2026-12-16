"""A reading made in triage takes the place of this service's own model reading, and only that."""
import asyncio
import hashlib
import json

import pytest
from PIL import Image

from app.pipeline import extract_text as reader
from app.pipeline import supplied_reading
from app.pipeline.audio_review import ingestion_document

MADE = dict(model='qwen2.5vl:3b', model_digest='d1', prompt_version='p1')


@pytest.fixture
def no_model(monkeypatch):
    async def refuse(*args, **kwargs):
        raise AssertionError('a model was asked to read the file again')
    for name in ('_describe_image_vision', '_extract_audio', '_read_video_frame'):
        monkeypatch.setattr(reader, name, refuse)
    monkeypatch.setattr(reader, '_extract_text_tesseract', lambda path: (_ for _ in ()).throw(AssertionError('read again')))


def read(supplied, path, name, case='case'):
    return asyncio.run(ingestion_document('job', str(path), name, case, None, supplied=supplied))


def test_an_image_keeps_its_own_data_and_takes_the_words(tmp_path, no_model):
    path = tmp_path / 'a.jpg'
    Image.new('RGB', (40, 30)).save(path)
    doc = read({'description': dict(MADE, text='A till receipt.'), 'image_text': dict(MADE, text='TOTAL 12.40')}, path, 'a.jpg')
    assert doc.text == 'A till receipt.\n\n[Text in the image]\nTOTAL 12.40'
    assert (doc.metadata['width'], doc.metadata['image_provider'], doc.metadata['image_model']) == (40, 'triage', 'qwen2.5vl:3b')
    assert doc.metadata['read_in_triage_by']['description']['model_digest'] == 'd1'


def test_a_recording_takes_the_transcript_with_its_timings(tmp_path, no_model, monkeypatch):
    monkeypatch.setattr(reader, '_probe_media_duration_seconds', lambda path: 4.0)
    path = tmp_path / 'a.opus'
    path.write_bytes(b'OggS' + b'\0' * 60)
    segments = [dict(id='triage_0', start=0.0, end=2.5, speaker='unknown', text='We left at eleven.')]
    doc = read({'transcript': dict(MADE, text='We left at eleven.', segments=segments)}, path, 'a.opus')
    assert doc.text == reader.get_transcription(doc) == 'We left at eleven.'
    assert reader.get_transcription_segments(doc) == segments
    assert doc.metadata['transcription_model'] == 'qwen2.5vl:3b' and doc.metadata['file_type'] == 'audio'


def test_a_video_says_which_part_triage_did_not_read(tmp_path, no_model, monkeypatch):
    monkeypatch.setattr(reader, '_get_video_metadata', lambda path: dict(file_type='video', has_audio=True))
    path = tmp_path / 'a.mp4'
    path.write_bytes(b'\0\0\0\x18ftypmp42' + b'\0' * 40)
    doc = read({'description': dict(MADE, text='00:03 a car at night')}, path, 'a.mp4')
    assert doc.text.startswith('[Not Read]\nThe audio track was not transcribed in triage.')
    assert '[Video Frame Descriptions]\n00:03 a car at night' in doc.text and doc.metadata['extraction_incomplete']


@pytest.mark.parametrize('supplied,name', [(None, 'a.txt'), ({'description': dict(MADE, text='x')}, 'a.txt'),
                                           ({'transcript': dict(MADE, text='x')}, 'a.jpg')])
def test_a_document_or_a_reading_of_another_kind_is_read_as_before(tmp_path, supplied, name):
    path = tmp_path / name
    Image.new('RGB', (4, 4)).save(path) if name.endswith('jpg') else path.write_text('the page itself')
    assert asyncio.run(supplied_reading.document_from(supplied, str(path), name)) is None


def test_a_document_made_in_triage_gives_the_text_this_service_gives(tmp_path, monkeypatch):
    """The same file uploaded directly and imported with its reading: same text, tables and file data."""
    monkeypatch.setattr(supplied_reading.paths, 'data_root', lambda: tmp_path)
    source = tmp_path / 'note.csv'
    source.write_text('date,amount\n2025-06-14,12.40\n')
    direct = asyncio.run(ingestion_document('job', str(source), 'note.csv', 'case-1', None))
    folder = tmp_path / 'case-1' / '_triage'
    folder.mkdir(parents=True)
    layers = {'format': 'loupe-reading', 'version': 1, 'layers': []}

    def kept(name, **changes):  # as app/read_file.py writes it
        made = dict(format='loupe-extracted-document', version=1, state='read', text=direct.text, tables=direct.tables,
                    source={'sha256': hashlib.sha256(source.read_bytes()).hexdigest()}, metadata=direct.metadata,
                    reading=layers, reader={'name': 'Loupe evidence engine', 'models': []})
        raw = json.dumps({**made, **changes}).encode()
        (folder / name).write_bytes(raw)
        return {'document': dict(path=f'_triage/{name}', sha256=hashlib.sha256(raw).hexdigest())}

    refused = kept('refused.json', state='refused', text='', reason='could not be opened')
    assert read(refused, source, 'note.csv', case='case-1').text == direct.text  # read here instead

    def refuse(*args):
        raise AssertionError('the file was read again')
    monkeypatch.setattr(reader, '_extract_csv', refuse)
    supplied = kept('reading.json')
    imported = read(supplied, source, 'note.csv', case='case-1')
    assert (imported.text, imported.tables) == (direct.text, direct.tables)
    assert imported.metadata['reading'] == layers
    assert {k: v for k, v in imported.metadata.items() if k not in ('read_in_triage_by', 'reading')} == direct.metadata
    with pytest.raises(supplied_reading.SuppliedDocumentError, match='has changed'):
        read({'document': dict(supplied['document'], sha256='0' * 64)}, source, 'note.csv', case='case-1')
    with pytest.raises(supplied_reading.SuppliedDocumentError, match='a different file'):
        read(kept('other.json', source={'sha256': '0' * 64}), source, 'note.csv', case='case-1')
    with pytest.raises(Exception):  # never outside the case's folder
        read({'document': dict(supplied['document'], path='../note.csv')}, source, 'note.csv', case='case-1')
