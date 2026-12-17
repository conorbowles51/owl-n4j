"""The practice test's second half, run inside Loupe's backend (hooks/practice.sh sends it there).

  python - BUNDLE ANSWER-KEY-AS-JSON-TEXT [MINUTES]

With 0 MINUTES nothing is sent to the models. Makes a case called Practice, imports the bundle through Loupe's own import, waits until its files are processed, then
looks for every planted item as a person would: the file is in the case, with its drive, path and hash, the reason it
was picked, and the text Loupe holds for it. Prints one line per item and exits 1 when a planted item that was sent is
not there."""
import asyncio
import email
import email.policy
import json
import logging
import re
import sys
import time
from pathlib import Path

from sqlalchemy import select

import main  # noqa: F401 - every table is registered, as in the running backend
from postgres.models.evidence import EvidenceDocumentText, EvidenceFile
from postgres.models.user import User
from postgres.session import _get_session_local
from services import triage_bundle, triage_import
from services.background_task_storage import background_task_storage
from services.case_service import create_case
from services.evidence_job_sync import reconcile_case_jobs

logging.disable(logging.WARNING)  # the report is for a person
SessionLocal = _get_session_local()
BUSY = ('queued', 'processing', 'unprocessed')


def squash(text):
    return re.sub(r'\s+', ' ', text or '').strip().lower()


def mail(raw):
    message = email.message_from_bytes(raw, policy=email.policy.default)
    body = message.get_body(('plain', 'html'))
    return f"{message['subject']} {re.sub('<[^>]+>', ' ', body.get_content()) if body else ''}"


async def imported(name, case_id, user, process):
    with SessionLocal() as db:
        started = triage_import.start(name, case_id=case_id, user=user, process=process, session=SessionLocal, engine=db.get_bind())
    await started.pop('coroutine')
    return triage_import.state(background_task_storage.get_task(started['id']))


async def processed(case_id, minutes):
    """Waits until no file is waiting, or the time is over. Returns {status: how many}."""
    until, said = time.monotonic() + minutes * 60, 0
    while True:
        with SessionLocal() as db:
            await reconcile_case_jobs(db, str(case_id))
            statuses = [status for status, extra in db.execute(select(EvidenceFile.status, EvidenceFile.metadata_).where(
                EvidenceFile.case_id == case_id, EvidenceFile.deleted_at.is_(None)))
                if ((extra or {}).get(triage_bundle.KEY, {}).get('own') or {}).get('chosen_by') != triage_bundle.SOURCE_ONLY]  # kept, never read
        counts = {s: statuses.count(s) for s in sorted(set(statuses))}
        if not any(counts.get(s) for s in BUSY) or time.monotonic() > until:
            return counts
        if time.monotonic() - said > 60:
            print('  reading:', ', '.join(f'{n} {s}' for s, n in counts.items()), flush=True)
            said = time.monotonic()
        await asyncio.sleep(10)


def found(item, rows, texts):
    """(the file that shows this item, its record, whether Loupe's text holds the quoted words), or None."""
    for place in item['places']:
        path = place['path'].strip('/').lower()
        for row in rows:
            for at in row.metadata_[triage_bundle.KEY]['places']:
                here = (at.get('path') or '').strip('/').lower()
                if place['kind'] == 'file':
                    if row.sha256 == place.get('sha256') and here.startswith(path):
                        return row, at, None
                elif here.startswith(path) and squash(place.get('quote')) in texts.get(row.id, ''):
                    return row, at, True
    return None


async def run(name, key, minutes):
    with SessionLocal() as db:
        user = db.scalars(select(User).order_by(User.created_at)).first()
        db.expunge(user)
        case_id = create_case(db, db.merge(user), 'Practice', 'Invented evidence. Made by the install test.').id
        db.commit()
    began = time.monotonic()
    state = await imported(name, case_id, user, minutes > 0)
    if state['status'] != 'completed':
        raise SystemExit(f"NOT IMPORTED: {state['error']}")
    print(f"Import: {state['message']} {time.monotonic() - began:.0f} s.")
    for file in state['refused']:
        print(f"  refused: {file['path']}: {file['reason']}")
    for problem in state['processing_problems']:
        print(f'  not sent to processing: {problem}')
    counts = await processed(case_id, minutes) if minutes else {}
    unread = 0
    if counts:
        total, unread = sum(counts.values()), sum(counts.values()) - counts.get('processed', 0)
        print(f"Loupe has read {total - unread} of {total} files in {(time.monotonic() - began) / 60:.0f} minutes"
              + (f" ({', '.join(f'{n} {s}' for s, n in counts.items())})." if unread else '.'))
    with SessionLocal() as db:
        rows = [r for r in db.scalars(select(EvidenceFile).where(EvidenceFile.case_id == case_id, EvidenceFile.deleted_at.is_(None)))
                if triage_bundle.KEY in (r.metadata_ or {})]
        texts = {i: squash(t) for i, t in db.execute(select(EvidenceDocumentText.evidence_file_id, EvidenceDocumentText.content)
                                                     .where(EvidenceDocumentText.evidence_file_id.in_([r.id for r in rows])))}
        for row in rows:  # a chat, mailbox or browsing history: triage wrote it as plain text, readable before Loupe has read it
            own = row.metadata_[triage_bundle.KEY].get('own', {})
            if row.id not in texts and own.get('kind') == 'mail':
                texts[row.id] = squash(mail(Path(row.stored_path).read_bytes()))
            elif row.id not in texts and own.get('derived'):
                texts[row.id] = squash(Path(row.stored_path).read_text('utf-8', 'replace'))
        lost, planted = [], [i for i in key['items'] if i['kind'] == 'planted']
        for item in planted:
            hit = found(item, rows, texts)
            if hit is None:
                lost.append(item['id'])
                print(f"  MISSING {item['id']} {item['title']}")
                continue
            row, at, _ = hit
            judged = (row.metadata_[triage_bundle.KEY].get('judged') or [{}])[0]
            print(f"  found   {item['id']} {item['title']}: {at.get('image_name')} {at.get('path')}, rank {judged.get('rank') or 'none'}, "
                  f"{'text held' if texts.get(row.id) else 'no text'}")
    print(f'Planted items in Loupe: {len(planted) - len(lost)} of {len(planted)}. Case: {case_id}')
    if counts.get('failed') or (counts and unread == sum(counts.values())):
        print('Loupe could not read every file it was given. Open Practice in Loupe, then Evidence: each file says why.')
        return 1
    if unread:
        print(f'{unread} files are still being read. Loupe goes on with them.')
    return 1 if lost else 0


if __name__ == '__main__':
    answers = json.loads(sys.argv[2])
    sys.exit(asyncio.run(run(sys.argv[1], answers, float(sys.argv[3]) if len(sys.argv) > 3 else 120)))
