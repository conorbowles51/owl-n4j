"""Reading a triage bundle from a folder on this machine into a case, then processing its files in triage order.

Off unless LOUPE_TRIAGE_IMPORT_DIR names the folder that holds bundles (the local installation sets it; the bundles
are only read). One run:

1. checks the list against its hash (services/triage_bundle.py);
2. per file, best first: reads it, compares its hash, copies it into the case and registers it, or adds the new place
   and readings to the file already in the case. A file that is missing or altered is refused and listed, and the
   rest go on;
3. sends the new files to processing in the same order, PROCESS_AT_ONCE at a time, so the highest-ranked are ready
   first. Pictures, recordings and video keep the reading triage made (``supplied_reading``) and are not read again.

Every step is safe to repeat: files are committed in small groups and matched by hash, so a stopped import continues
where it was when it is started again, and a finished one adds nothing.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from uuid import UUID

from sqlalchemy import select, text

from postgres.models.evidence import EvidenceFile
from services import triage_bundle
from services.background_task_storage import TaskStatus, background_task_storage
from services.evidence_db_storage import EvidenceDBStorage

log = logging.getLogger(__name__)
TASK_TYPE = 'triage_import'
COMMIT_EVERY = 20
PROCESS_AT_ONCE = 20
DISK_MARGIN_BYTES = 5 * 1024**3
# A run writes its progress at least once per file. Past this, the run ended without saying so (a restart).
STALE_AFTER = timedelta(minutes=10)
FOLDER = '_triage'
DOCUMENT_FOLDER = 'reading'
CHANGED = 'It has changed since triage: its hash is not the one in the list.'
_running: set = set()  # keeps the tasks of this process from being collected


class ImportProblem(ValueError):
    """The import cannot start. The text is shown to the person."""


def import_root():
    value = os.getenv('LOUPE_TRIAGE_IMPORT_DIR', '').strip()
    return Path(value) if value else None


def bundle_folder(name):
    """The folder of one bundle, which must sit directly in the import folder."""
    root = import_root()
    if root is None:
        raise ImportProblem('Importing from triage is not set up on this installation.')
    if not name or name in ('.', '..') or '/' in name or '\\' in name or '\0' in name:
        raise ImportProblem('Choose a bundle from the list.')
    folder = root / name
    if not folder.is_dir() or folder.is_symlink():
        raise ImportProblem('That bundle is no longer in the import folder.')
    return folder


def bundles():
    """The bundles waiting in the import folder, newest first."""
    root = import_root()
    if root is None or not root.is_dir():
        return []
    found = []
    for folder in root.iterdir():
        listed = folder / triage_bundle.LIST_NAME
        if folder.is_dir() and not folder.is_symlink() and listed.is_file():
            found.append(dict(name=folder.name, made_at=datetime.fromtimestamp(listed.stat().st_mtime, timezone.utc).isoformat()))
    return sorted(found, key=lambda b: b['made_at'], reverse=True)


def _inside(folder, source):
    """The file in the bundle, or FileRefused. A link out of the bundle is never followed."""
    path = folder / source
    try:
        real = path.resolve(strict=True)
        real.relative_to(folder.resolve())
    except (OSError, ValueError, RuntimeError):
        raise triage_bundle.FileRefused('It is in the list but not in the bundle.') from None
    if not real.is_file():
        raise triage_bundle.FileRefused('It is in the list but not in the bundle.')
    return real


def copy_checked(source, target, sha256):
    """Copy ``source`` to ``target``, comparing the bytes with ``sha256`` as they are written. Returns the size."""
    if target.is_file() and triage_bundle.sha256_of(target) == sha256:
        return target.stat().st_size
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.stat().st_size + DISK_MARGIN_BYTES > shutil.disk_usage(target.parent).free:
        raise ImportProblem('The disk that holds the case files is full. Free some space, then continue the import.')
    partial, digest, size = target.with_name('.partial'), hashlib.sha256(), 0
    try:
        with source.open('rb') as src, partial.open('wb') as dst:
            while block := src.read(1024 * 1024):
                digest.update(block)
                size += len(block)
                dst.write(block)
            dst.flush()
            os.fsync(dst.fileno())
        if digest.hexdigest() != sha256:
            raise triage_bundle.FileRefused(CHANGED)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return size


def _in_case(db, case_id, hashes, *, lock=False):
    """The case's live files with these bytes, first one first."""
    query = select(EvidenceFile).where(
        EvidenceFile.case_id == case_id, EvidenceFile.deleted_at.is_(None), EvidenceFile.sha256.in_(hashes)
    ).order_by(EvidenceFile.created_at, EvidenceFile.id)
    found = {}
    for row in db.scalars(query.with_for_update() if lock else query):
        found.setdefault(row.sha256, row)
    return found


def import_files(session, folder, *, case_id, user_id, owner, evidence_root, progress=None):
    """Steps 1 and 2. Returns a dict of counts, the refused files and the ids of this bundle's files in rank order."""
    progress = progress or (lambda **counts: None)
    listed, list_sha256 = triage_bundle.read_list(folder)
    files, refused = triage_bundle.read_files(listed)
    total = len(files)
    result = dict(total=total, added=0, already=0, updated=0, refused=refused, file_ids=[], sources=[], list_sha256=list_sha256,
                  run_id=listed.get('run_id'))
    progress(total=total, done=0, refused=len(refused))
    case_dir = Path(evidence_root) / str(case_id)
    for at in range(0, total, COMMIT_EVERY):
        group = files[at:at + COMMIT_EVERY]
        # The files are read and copied before any row is locked: a group can be many gigabytes.
        with session() as db:
            here = set(_in_case(db, case_id, [f['sha256'] for f in group]))
        ready = []
        for number, file in enumerate(group, 1):
            filed = PurePosixPath(triage_bundle.filed_under(file['record']['places'][0], file['name']))
            target = case_dir / FOLDER / file['sha256'][:2] / file['sha256'] / filed.name
            try:
                source = _inside(Path(folder), file['source'])
                if file['sha256'] in here:
                    # Nothing is copied, but a place or reading is only recorded for bytes that are what the list says.
                    if triage_bundle.sha256_of(source) != file['sha256']:
                        raise triage_bundle.FileRefused(CHANGED)
                    size = None
                else:
                    size = copy_checked(source, target, file['sha256'])
                    if file['document']:
                        kept = target.parent / DOCUMENT_FOLDER / f"{file['document']['sha256']}.json"
                        copy_checked(_inside(Path(folder), file['document']['source']), kept, file['document']['sha256'])
                        file['record']['document'] = dict(path=kept.relative_to(case_dir).as_posix(),
                                                          sha256=file['document']['sha256'])
            except triage_bundle.FileRefused as exc:
                refused.extend(dict(path=place['path'], reason=str(exc)) for place in file['record']['places'])
            else:
                ready.append((file, filed, target, size))
            progress(total=total, done=at + number, refused=len(refused))
        with session() as db:
            rows = _register(db, ready, case_id=case_id, user_id=user_id, owner=owner, result=result)
            db.commit()
            result['file_ids'].extend(str(row.id) for row in rows)
            result['sources'].extend(str(row.id) for row, (file, *_) in zip(rows, ready) if file['source_only'])
    return result


def _register(db, ready, *, case_id, user_id, owner, result):
    """The evidence rows of one group, in order: new ones, and those already in the case with what triage adds."""
    EvidenceDBStorage._lock_case(db, case_id)
    here = _in_case(db, case_id, [file['sha256'] for file, *_ in ready], lock=True)
    rows, entries, folders = [], [], {}
    for file, filed, target, size in ready:
        row = here.get(file['sha256'])
        if row is not None:
            result['already'] += 1
            result['updated'] += triage_bundle.record_on(row, file['record'])
            rows.append(row)
            continue
        if size is None:  # deleted from the case while this group was read
            raise ImportProblem('A file of this bundle was deleted from the case during the import. Continue the import.')
        parent = str(filed.parent)
        if parent not in folders:
            folders[parent] = EvidenceDBStorage.get_or_create_folder_path(
                db, case_id=case_id, relative_path=parent, parent_id=None, created_by_id=user_id).id
        rows.append(None)
        entries.append((folders[parent], dict(
            original_filename=filed.name, stored_path=str(target), sha256=file['sha256'], size=size,
            tags=[triage_bundle.TAG],
            metadata={triage_bundle.KEY: file['record']})))
    added = iter(EvidenceDBStorage.add_files_each(db, case_id=case_id, entries=entries, owner=owner,
                                                  created_by_id=user_id) if entries else [])
    result['added'] += len(entries)
    return [row if row is not None else next(added) for row in rows]


def words(result):
    added, already, refused = result['added'], result['already'], len(result['refused'])
    parts = [f'Added {added:,} {"file" if added == 1 else "files"}.']
    if already:
        parts.append(f'{already:,} {"was" if already == 1 else "were"} already in this case and not added again.')
    if refused:
        parts.append(f'{refused:,} {"was" if refused == 1 else "were"} refused and {"is" if refused == 1 else "are"} listed below.')
    if sources := len(result['sources']):
        parts.append(f'{sources:,} of the files {"is a database or export" if sources == 1 else "are databases or exports"} that conversations were read from: '
                     f'kept as {"the original" if sources == 1 else "originals"}, not read again.')
    return ' '.join(parts)


async def _process(session, result, *, case_id, user_id, progress):
    """Step 3. Sends what is not yet processed, in triage order. A database whose conversations are files of their own is
    not sent: Loupe cannot read it, and it would show as a failed file."""
    from services.evidence_processing_service import process_db_files
    sent, problems = 0, []
    sources = set(result['sources'])
    ids = [UUID(i) for i in result['file_ids'] if i not in sources]
    for at in range(0, len(ids), PROCESS_AT_ONCE):
        group = ids[at:at + PROCESS_AT_ONCE]
        with session() as db:
            waiting = set(db.scalars(select(EvidenceFile.id).where(
                EvidenceFile.id.in_(group), EvidenceFile.status == 'unprocessed')))
            if waiting:
                try:
                    answer = await process_db_files(db, case_id=case_id, requested_by_user_id=user_id,
                                                    file_ids=[i for i in group if i in waiting])
                    sent += answer.get('file_count', 0)
                except Exception as exc:  # one group refused does not stop the rest; its files stay unprocessed
                    log.exception('Triage import: a group could not be sent to processing')
                    db.rollback()
                    detail = getattr(exc, 'detail', None)
                    problems.append(detail if isinstance(detail, str) else 'The processing service did not answer.')
        progress(sent=sent)
    return sent, sorted(set(problems))


def _hold(engine, case_id, name):
    """One import of a bundle into a case at a time, across every worker. Returns the connection holding it, or None."""
    if engine.dialect.name != 'postgresql':
        return engine.connect()
    connection = engine.connect()
    key = dict(k=f'loupe_triage_import:{case_id}:{name}')
    if connection.execute(text('SELECT pg_try_advisory_lock(hashtextextended(:k, 0))'), key).scalar():
        connection.commit()  # the lock belongs to the connection, not to this transaction
        return connection
    connection.close()
    return None


def _release(connection):
    # Closing the real connection drops the lock even when it would otherwise go back to the pool.
    connection.invalidate()
    connection.close()


async def run(task_id, name, *, case_id, user_id, owner, process, session, engine):
    from config import EVIDENCE_DATA_ROOT
    update = background_task_storage.update_task
    held = await asyncio.to_thread(_hold, engine, case_id, name)
    if held is None:
        await asyncio.to_thread(update, task_id, status=TaskStatus.FAILED.value,
                                error='This bundle is already being imported into this case.')
        return
    now = lambda: datetime.now(timezone.utc).isoformat()  # noqa: E731
    try:
        await asyncio.to_thread(update, task_id, status=TaskStatus.RUNNING.value, started_at=now())
        result = await asyncio.to_thread(
            import_files, session, bundle_folder(name), case_id=case_id, user_id=user_id, owner=owner,
            evidence_root=EVIDENCE_DATA_ROOT, progress=lambda total, done, refused: update(
                task_id, progress_total=total, progress_completed=done, progress_failed=refused))
        kept = {key: value for key, value in result.items() if key not in ('file_ids', 'sources')}
        await asyncio.to_thread(update, task_id, metadata=dict(kept, message=words(result), sent=0))
        if process:
            sent, problems = await _process(session, result, case_id=case_id, user_id=user_id,
                                            progress=lambda sent: update(task_id, metadata=dict(sent=sent)))
            await asyncio.to_thread(update, task_id, metadata=dict(sent=sent, processing_problems=problems))
        await asyncio.to_thread(update, task_id, status=TaskStatus.COMPLETED.value, completed_at=now())
    except (triage_bundle.BundleRefused, ImportProblem) as exc:
        await asyncio.to_thread(update, task_id, status=TaskStatus.FAILED.value, error=str(exc), completed_at=now())
    except asyncio.CancelledError:
        raise  # the program is stopping: the import shows as stopped and can be continued
    except Exception:
        log.exception('Triage import %s failed', task_id)
        await asyncio.to_thread(update, task_id, status=TaskStatus.FAILED.value, completed_at=now(), error=(
            'The import stopped because of a fault in Loupe. Files already added are safe. Continue the import to finish it.'))
    finally:
        await asyncio.to_thread(_release, held)


def state(task):
    """A run as the screen shows it. A run that went quiet is stopped, not running."""
    status = task['status']
    if status in ('pending', 'running') and datetime.now(timezone.utc) - datetime.fromisoformat(task['updated_at']) > STALE_AFTER:
        status = 'stopped'
    details = task['metadata']
    return dict(id=task['id'], bundle=details.get('bundle'), status=status, started_at=task['created_at'],
                finished_at=task['completed_at'], progress=task['progress'], error=task['error'],
                message=details.get('message'), refused=details.get('refused') or [], added=details.get('added'),
                already=details.get('already'), sent=details.get('sent'),
                processing_problems=details.get('processing_problems') or [])


def start(name, *, case_id, user, process, session, engine):
    """Create the run's record and start it on the running event loop."""
    bundle_folder(name)
    for task in background_task_storage.list_tasks(case_id=str(case_id)):
        if task['task_type'] == TASK_TYPE and task['metadata'].get('bundle') == name and state(task)['status'] in ('pending', 'running'):
            return state(task)
    task = background_task_storage.create_task(task_type=TASK_TYPE, task_name=f'Import from triage: {name}', owner=user.email,
                                               case_id=str(case_id), metadata=dict(bundle=name, process=process))
    return dict(state(task), coroutine=run(task['id'], name, case_id=case_id, user_id=user.id, owner=user.email,
                                           process=process, session=session, engine=engine))
