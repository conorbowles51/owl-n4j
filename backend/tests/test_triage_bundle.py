"""A triage bundle entering a case (services/triage_bundle.py, services/triage_import.py)."""
import asyncio
import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from postgres.base import Base
from postgres.models.case import Case
from postgres.models.evidence import EvidenceFile, EvidenceFolder
from postgres.models.user import User
from services import evidence_processing_service, triage_bundle, triage_import
from services.evidence_db_storage import EvidenceDBStorage

IMAGE = 'a' * 64
sha = lambda content: hashlib.sha256(content).hexdigest()  # noqa: E731
READING = dict(made_by='model', kind='description', text='A till receipt on a counter.', model='qwen2.5vl:3b', model_digest='d1',
               prompt_version='image-1', settings=dict(temperature=0, seed=7))
A, B, C = b'receipt bytes', b'note bytes', b'clip bytes'


JUDGE = dict(score=0.9, model='qwen3:4b', model_digest='d2', prompt_version='rank-1')


def line(content, path, *, rank=None, group='fits', reason='', readings=(), file=None, more=(), **place):
    """One entry of the list: ``more`` are further places of the same bytes."""
    where = dict(dict(image_name='laptop.E01', image_sha256=IMAGE, partition='p1@2048', fs_address='812-128-1',
                      path=path, deleted=False), **place)
    return dict(file=file or f'files/{sha(content)}', sha256=sha(content), size=len(content), name=None,
                true_type='image/jpeg', places=[where, *more], readings=list(readings),
                triage=rank and dict(JUDGE, rank=rank, group=group, reason=reason))


@pytest.fixture
def made(tmp_path, monkeypatch):
    """A case, an import folder, and a way to put a bundle in it and read it."""
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    Base.metadata.create_all(engine, tables=[t.__table__ for t in (User, Case, EvidenceFolder, EvidenceFile)])
    f = SimpleNamespace(engine=engine, case=uuid4(), user=SimpleNamespace(id=uuid4(), email='synthetic@example.test'))
    root = tmp_path / 'imports'
    root.mkdir()
    monkeypatch.setenv('LOUPE_TRIAGE_IMPORT_DIR', str(root))
    f.imports = root

    def bundle(lines, contents, name='run-1', **changes):
        folder = root / name
        shutil.rmtree(folder, ignore_errors=True)
        (folder / 'files').mkdir(parents=True)
        for content in contents:
            (folder / 'files' / sha(content)).write_bytes(content)
        raw = json.dumps(dict(dict(format='loupe-triage-bundle', version=1, run_id='run-1', files=lines,
                                   images=[dict(name='laptop.E01', sha256=IMAGE, md5='b' * 32)]), **changes)).encode()
        (folder / triage_bundle.LIST_NAME).write_bytes(raw)
        (folder / triage_bundle.LIST_HASH_NAME).write_text(f'{sha(raw)}  {triage_bundle.LIST_NAME}\n')
        return folder
    f.bundle = bundle
    f.read = lambda folder, **more: triage_import.import_files(
        sessionmaker(bind=f.engine), folder, case_id=f.case, user_id=f.user.id, owner=f.user.email,
        evidence_root=tmp_path / 'evidence', **more)
    return f


def rows(f):
    with Session(f.engine) as db:
        folders = {r.id: r for r in db.scalars(select(EvidenceFolder))}

        def where(identity):
            return (where(folders[identity].parent_id) + folders[identity].name + '/') if identity else ''
        found = list(db.scalars(select(EvidenceFile).order_by(EvidenceFile.original_filename)))
        for row in found:
            row.where = where(row.folder_id)
        db.expunge_all()
        return found


def test_each_file_is_evidence_with_its_place_its_reason_and_labelled_readings(made):
    folder = made.bundle([line(B, '/$Recycle.Bin/$R1.txt', deleted=True, rank=2),
                          line(A, '/Users/Sam/Pictures/till.jpg', rank=1, group='against', reason='Names the premises.',
                               readings=[READING])], [A, B])
    result = made.read(folder)
    assert triage_import.words(result) == 'Added 2 files.'
    note, receipt = rows(made)
    assert (receipt.original_filename, receipt.where) == ('till.jpg', 'laptop.E01/Users/Sam/Pictures/')
    assert Path(receipt.stored_path).read_bytes() == A and Path(receipt.stored_path).name == 'till.jpg'
    assert result['file_ids'] == [str(receipt.id), str(note.id)]  # triage order, not list order
    detail = triage_bundle.detail(receipt)
    assert detail['places'] == [dict(image_name='laptop.E01', image_sha256=IMAGE, image_md5='b' * 32,
        partition='p1@2048', fs_address='812-128-1', path='/Users/Sam/Pictures/till.jpg', deleted=False)]
    assert detail['judged'] == [dict(JUDGE, rank=1, group='against', reason='Names the premises.', run_id='run-1')]
    assert detail['readings'] == [READING]
    assert not (receipt.summary or receipt.transcription or receipt.capture_time or receipt.has_geotag)
    assert receipt.status == 'unprocessed' and receipt.tags == ['From triage']
    assert triage_bundle.detail(note)['places'][0]['deleted'] is True
    listed = EvidenceDBStorage._file_to_dict(receipt)
    assert listed['from_triage'] is True and 'triage' not in listed['metadata']


def test_the_same_bundle_twice_adds_nothing_and_a_file_already_there_keeps_both_places(made):
    with Session(made.engine) as db:
        EvidenceDBStorage.add_files(db, case_id=made.case, files_data=[dict(
            original_filename='own.jpg', stored_path='/own.jpg', sha256=sha(A), size=len(A), metadata={'kept': 1})])
        db.commit()
    folder = made.bundle([line(A, '/one/till.jpg', readings=[READING], more=[dict(
        image_sha256=IMAGE, image_name='laptop.E01', partition='p1@2048', fs_address='5', path='/two/copy.jpg')]),
                          line(B, '/note.txt')], [A, B])
    first = made.read(folder)
    assert (first['added'], first['already'], first['updated']) == (1, 1, 1)
    before = [(r.id, r.metadata_, r.stored_path) for r in rows(made)]
    again = made.read(folder)
    assert (again['added'], again['already'], again['updated']) == (0, 2, 0)
    assert [(r.id, r.metadata_, r.stored_path) for r in rows(made)] == before
    own = rows(made)[1]
    assert own.original_filename == 'own.jpg' and own.metadata_['kept'] == 1
    assert [p['path'] for p in triage_bundle.detail(own)['places']] == ['/one/till.jpg', '/two/copy.jpg']


def test_a_broken_file_is_refused_and_listed_and_the_rest_go_in(made):
    folder = made.bundle([line(A, '/till.jpg'), line(B, '/note.txt'), line(C, '/clip.mp4'),
                          line(b'd', '/d', readings=[{**READING, 'model_digest': ''}]),
                          line(b'e', '/e', image_sha256=None), line(b'f', '/f', file='../../etc/passwd')], [A, B])
    (folder / 'files' / sha(A)).write_bytes(b'other bytes')
    result = made.read(folder)
    assert result['added'] == 1 and [r.original_filename for r in rows(made)] == ['note.txt']
    assert {r['path']: r['reason'] for r in result['refused']} == {
        '/till.jpg': triage_import.CHANGED, '/clip.mp4': 'It is in the list but not in the bundle.',
        '/d': 'One of its readings does not say which model made it.',
        '/e': 'The list does not say which drive image and path it came from.',
        '/f': 'The list does not say where in the bundle it is.'}
    assert triage_import.words(result) == 'Added 1 file. 5 were refused and are listed below.'
    assert not list((made.imports.parent / 'evidence').rglob('.partial'))
    # Mended, the same import takes what was left.
    (folder / 'files' / sha(A)).write_bytes(A)
    assert made.read(folder)['added'] == 1


def test_altered_bytes_add_nothing_to_a_file_already_in_the_case(made):
    folder = made.bundle([line(A, '/till.jpg')], [A])
    made.read(folder)
    folder = made.bundle([line(A, '/other/place.jpg')], [A], name='run-2')
    (folder / 'files' / sha(A)).write_bytes(b'other bytes')
    assert len(made.read(folder)['refused']) == 1
    assert len(triage_bundle.detail(rows(made)[0])['places']) == 1


def test_a_list_that_cannot_be_trusted_refuses_the_bundle(made):
    folder = made.bundle([line(A, '/till.jpg')], [A])
    listed = folder / triage_bundle.LIST_NAME
    listed.write_bytes(listed.read_bytes().replace(b'till.jpg', b'bill.jpg'))
    with pytest.raises(triage_bundle.BundleRefused, match='does not match its hash'):
        made.read(folder)
    with pytest.raises(triage_bundle.BundleRefused, match='list version 2; this Loupe reads version 1'):
        made.read(made.bundle([], [], version=2))
    (folder / triage_bundle.LIST_HASH_NAME).unlink()
    with pytest.raises(triage_bundle.BundleRefused, match='incomplete'):
        made.read(folder)
    assert rows(made) == []


def test_a_stopped_import_continues_where_it_was(made, monkeypatch):
    contents = [b'file %d' % n for n in range(45)]
    folder = made.bundle([line(c, f'/{n:02}.txt', rank=n + 1) for n, c in enumerate(contents)], contents)

    def stop(total, done, refused):
        if done == 30:
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        made.read(folder, progress=stop)
    assert len(rows(made)) == triage_import.COMMIT_EVERY
    result = made.read(folder)
    assert (result['added'], result['already'], len(rows(made))) == (25, 20, 45)
    assert len(list((made.imports.parent / 'evidence').rglob('*.txt'))) == 45


def test_only_a_folder_in_the_import_folder_can_be_read(made, monkeypatch, tmp_path):
    made.bundle([], [])
    (made.imports / 'link').symlink_to(tmp_path)
    assert [b['name'] for b in triage_import.bundles()] == ['run-1']
    for name in ('..', '../x', 'link', '', 'a/b', 'gone'):
        with pytest.raises(triage_import.ImportProblem):
            triage_import.bundle_folder(name)
    monkeypatch.delenv('LOUPE_TRIAGE_IMPORT_DIR')
    assert triage_import.bundles() == []


def test_names_loupe_cannot_store_are_filed_safely_and_kept_as_they_were(made):
    odd = '/Users/Sam/a:b/..hidden/box.zip!/inner\\x/' + 'n' * 300 + '.jpg'
    made.read(made.bundle([line(A, odd)], [A]))
    [row] = rows(made)
    assert row.where == 'laptop.E01/Users/Sam/a_b/..hidden/box.zip/inner_x/'
    assert len(row.original_filename) == 120 and row.original_filename.endswith('n.jpg')
    assert triage_bundle.detail(row)['places'][0]['path'] == odd


def test_processing_gets_the_newest_readings_in_triage_order_and_one_refused_group_does_not_stop_it(made, monkeypatch):
    old = dict(kind='transcript', text='old', model='w', model_digest='1', finished='2026-12-18T10:00:00Z')
    new = {**old, 'text': 'new', 'finished': '2026-12-19T10:00:00Z', 'segments': [dict(start_ms=0, end_ms=1500, text='new')]}
    contents = [b'f%d' % n for n in range(45)]
    result = made.read(made.bundle([line(c, f'/{n:02}.opus', rank=n + 1, readings=[new, old])
                                    for n, c in enumerate(contents)], contents))
    supplied = triage_bundle.supplied_reading(rows(made)[0])
    assert supplied == {'transcript': dict(text='new', model='w', model_digest='1', prompt_version=None, segments=[
        dict(id='triage_0', start=0.0, end=1.5, speaker='unknown', text='new')])}
    sent = []

    async def process(db, *, case_id, file_ids, **options):
        sent.append([str(i) for i in file_ids])
        if len(sent) == 2:
            raise RuntimeError('engine away')
        return dict(file_count=len(file_ids))
    monkeypatch.setattr(evidence_processing_service, 'process_db_files', process)
    count, problems = asyncio.run(triage_import._process(sessionmaker(bind=made.engine), result, case_id=made.case,
                                                         user_id=made.user.id, progress=lambda sent: None))
    assert [len(group) for group in sent] == [20, 20, 5] and sum(sent, []) == result['file_ids']
    assert count == 25 and problems == ['The processing service did not answer.']


def test_a_database_whose_conversations_are_files_of_their_own_is_kept_and_not_sent_to_processing(made, monkeypatch):
    chat, database = line(A, '/sms.db!/Theo/2025-06-14', rank=1), dict(line(B, '/sms.db'), chosen_by=triage_bundle.SOURCE_ONLY)
    result = made.read(made.bundle([chat, database], [A, B]))
    assert result['added'] == 2 and 'kept as the original, not read again' in triage_import.words(result)
    sent = []

    async def process(db, *, case_id, file_ids, **options):
        sent.extend(str(i) for i in file_ids)
        return dict(file_count=len(file_ids))
    monkeypatch.setattr(evidence_processing_service, 'process_db_files', process)
    count, problems = asyncio.run(triage_import._process(sessionmaker(bind=made.engine), result, case_id=made.case,
                                                         user_id=made.user.id, progress=lambda sent: None))
    assert (count, problems, sent) == (1, [], result['file_ids'][:1])


def test_a_documents_text_is_left_to_loupe_and_a_programs_image_text_stands_in_for_a_model(made):
    words = dict(made_by='program', kind='ocr', text='TOTAL 12.40', extractor='tesseract', extractor_version='5.3')
    page = dict(line(B, '/page.pdf', readings=[words, dict(words, kind='text')]), true_type='application/pdf')
    made.read(made.bundle([line(A, '/till.jpg', readings=[words, dict(words, kind='text')]), page], [A, B]))
    pdf, image = rows(made)
    assert triage_bundle.detail(pdf)['readings'] == [] and triage_bundle.supplied_reading(pdf) is None
    assert triage_bundle.supplied_reading(image) == {'image_text': dict(
        text='TOTAL 12.40', model='tesseract', model_digest='5.3', prompt_version=None)}


def test_the_document_the_reader_made_travels_with_the_file_and_is_handed_to_processing(made):
    document = b'{"format": "loupe-extracted-document", "version": 1, "text": "x"}'
    entry = dict(line(A, '/till.jpg', readings=[READING]), document=dict(file=f'files/{sha(document)}', sha256=sha(document)))
    made.read(made.bundle([entry], [A, document]))
    [row] = rows(made)
    supplied = triage_bundle.supplied_reading(row)
    assert list(supplied) == ['document'] and supplied['document']['sha256'] == sha(document)
    assert (made.imports.parent / 'evidence' / str(made.case) / supplied['document']['path']).read_bytes() == document
    bad = dict(line(B, '/note.txt'), document=dict(file=f'files/{sha(document)}', sha256='0' * 64))
    assert made.read(made.bundle([bad], [B, document]))['refused'] == [dict(path='/note.txt', reason=triage_import.CHANGED)]


def test_a_very_long_reading_is_not_sent_and_loupe_reads_the_file_itself():
    file = EvidenceFile(metadata_={'triage': dict(readings=[dict(READING, text='x' * 800_000)])})
    assert triage_bundle.supplied_reading(file) is None
    assert triage_bundle.supplied_reading(EvidenceFile(metadata_={})) is None


def test_the_panel_shows_the_same_words_once():
    readings = [dict(kind='document', extractor='Loupe evidence engine', text='Still at the party. Home late.'),
                dict(kind='transcript', model='whisper', text='[00:00] Still at the party.\n[00:03] Home late.'),
                dict(kind='judgement', model='qwen3', text='Names the party.'), dict(kind='ocr', extractor='tesseract', text='TOTAL 8')]
    record = dict(places=[], judged=[dict(reason='Names the party.')], readings=readings)
    shown = triage_bundle.detail(EvidenceFile(sha256='a', metadata_={'triage': record}))['readings']
    assert [reading['kind'] for reading in shown] == ['transcript', 'ocr']
    assert len(record['readings']) == 4  # what triage recorded stays whole
