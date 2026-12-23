"""
Evidence DB Storage Service

Postgres-backed storage for evidence files, folders, and ingestion logs.
Replaces the JSON-based evidence_storage.py and evidence_log_storage.py.
"""

from __future__ import annotations

from services.evidence_failure_words import plain_failure
import uuid
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Sequence

from sqlalchemy import func, select, or_
from sqlalchemy.orm import Session, aliased

from postgres.models.evidence import EvidenceFile, EvidenceFolder, IngestionLog
from services.processing_profile_service import normalize_instruction_list


def _coerce_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None


def _clean_string_list(values: Iterable[Any] | None) -> List[str]:
    if not values:
        return []
    cleaned = []
    for value in values:
        if value is None:
            continue
        item = str(value).strip()
        if item:
            cleaned.append(item)
    return sorted(set(cleaned))


_FILE_TYPE_EXTENSIONS: Dict[str, set[str]] = {
    "Image": {"jpg", "jpeg", "png", "gif", "bmp", "webp", "svg", "tiff", "tif", "ico"},
    "Document": {
        "pdf", "doc", "docx", "txt", "rtf", "odt", "xls", "xlsx", "ppt", "pptx",
        "html", "htm", "md", "eml", "msg",
    },
    "Audio": {"mp3", "wav", "ogg", "flac", "aac", "wma", "m4a", "opus"},
    "Video": {"mp4", "avi", "mov", "mkv", "wmv", "flv", "webm", "m4v"},
    "Data": {"csv", "json", "xml", "tsv", "sql", "db", "sqlite", "parquet"},
}


def _file_type_condition(category: str):
    category = (category or "").strip()
    if not category:
        return None

    filename = func.lower(EvidenceFile.original_filename)
    if category == "Other":
        known_exts = sorted({ext for exts in _FILE_TYPE_EXTENSIONS.values() for ext in exts})
        known = or_(*(filename.like(f"%.{ext}") for ext in known_exts))
        return ~known

    exts = _FILE_TYPE_EXTENSIONS.get(category)
    if not exts:
        return None
    return or_(*(filename.like(f"%.{ext}") for ext in sorted(exts)))


def evidence_ordering(model, sort_by="name", sort_direction="asc"):
    """One deterministic order for browsing, searching and locating a file."""
    name = func.lower(model.original_filename if model is EvidenceFile else model.name)
    primary = model.created_at if sort_by == "date" else name
    ordered = primary.desc() if sort_direction == "desc" else primary.asc()
    return [ordered.nulls_last(), name.asc(), model.id.asc()]


def _file_filters(search=None, status=None, type_category=None):
    conditions = []
    if search:
        conditions.append(func.lower(EvidenceFile.original_filename).contains(search.lower(), autoescape=True))
    if status and status != "all":
        if status in ('awaiting_review', 'ready'):
            conditions.append(EvidenceFile.metadata_['transcript_review']['review_state'].as_string() == status)
            conditions.append(EvidenceFile.status != 'processing')
            if status == 'ready':
                conditions.append(EvidenceFile.status != 'processed')
                conditions.append(EvidenceFile.metadata_['transcript_review']['published_revision_id'].as_string().is_(None))
        else:
            # Deprecated stale filter is treated as processed for older clients.
            conditions.append(EvidenceFile.status == ("processed" if status == "stale" else status))
    type_condition = _file_type_condition(type_category or "")
    if type_condition is not None:
        conditions.append(type_condition)
    return conditions


class EvidenceMoveError(ValueError):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Folder operations
# ---------------------------------------------------------------------------

def _record_upload(db, case_id, folder_id, created_by_id, files, kind=None):
    """One activity-trail event per registration, in the same transaction (every upload path ends here)."""
    if not files:
        return
    from services import activity_trail
    from postgres.models.user import User
    user = db.get(User, created_by_id) if created_by_id else None
    activity_trail.record('evidence_upload', db=db, user=user, case_id=case_id,
        details=dict(folder_id=str(folder_id) if folder_id else None, kind=kind,
                     file_count=len(files), files=activity_trail.file_entries(files)))


def _record_upload_each(db, case_id, created_by_id, files):
    """One activity-trail event per file, the event ``_record_upload`` writes for a one-file registration, all in
    one savepoint. Never raises, as ``activity_trail.record``."""
    if not files:
        return
    from services import activity_trail
    from postgres.models.user import User
    user = db.get(User, created_by_id) if created_by_id else None
    try:
        events = [activity_trail.build('evidence_upload', user=user, case_id=case_id,
            details=dict(folder_id=str(f.folder_id) if f.folder_id else None, kind=None, file_count=1,
                         files=activity_trail.file_entries([f]))) for f in files]
        with db.begin_nested():
            db.add_all(events)
            db.flush()
    except Exception:
        activity_trail.log.exception('Activity trail: could not record evidence_upload (the action itself is '
                                     'unaffected)')
        return
    for event in events:
        activity_trail.log.info('activity %s user=%s address=%s case=%s', event.action, event.user_email or '-',
                                event.source_address or '-', event.case_id or '-')


def _restore_missing(db, case_id, created):
    """A new upload with the bytes of a row marked missing puts that row's file back (evidence_file_check)."""
    if not any(f.is_duplicate for f in created):
        return  # a missing row's bytes, uploaded again, always find that row as their duplicate
    from services.evidence_file_check import restore_from_upload
    restore_from_upload(db, [f for f in created if f.is_duplicate])


def _new_file(case_id, folder_id, fd, is_dup, dup_of_id, owner, created_by_id):
    ef = EvidenceFile(
        case_id=case_id,
        folder_id=folder_id,
        original_filename=fd["original_filename"],
        stored_path=str(fd["stored_path"]),
        size=fd.get("size", 0),
        sha256=fd["sha256"],
        status="unprocessed",
        is_duplicate=is_dup,
        duplicate_of_id=dup_of_id,
        owner=owner,
        created_by_id=created_by_id,
        legacy_id=fd.get("legacy_id"),
        source_type=fd.get("source_type"),
        cellebrite_report_key=fd.get("cellebrite_report_key"),
        cellebrite_file_id=fd.get("cellebrite_file_id"),
        cellebrite_model_id=fd.get("cellebrite_model_id"),
        cellebrite_category=fd.get("cellebrite_category"),
        tags=_clean_string_list(fd.get("tags")),
        metadata_=fd.get("metadata") or {},
    )
    # A PDF waits for the statement check (financial auto-read); a marker only.
    from services.financial.auto_read import mark_registered
    mark_registered(ef)
    # The name's claim against the first bytes; executable content starts held from model reading.
    from services import evidence_malware, evidence_signature
    evidence_signature.stamp(ef, evidence_signature.signature_of_file(ef.original_filename, ef.stored_path))
    evidence_malware.mark_waiting(ef)
    return ef


class EvidenceDBStorage:
    """Postgres-backed evidence storage service. All methods require a db session."""

    # --- Folders ---

    @staticmethod
    def create_folder(
        db: Session,
        case_id: uuid.UUID,
        name: str,
        parent_id: Optional[uuid.UUID] = None,
        created_by_id: Optional[uuid.UUID] = None,
    ) -> EvidenceFolder:
        EvidenceDBStorage._lock_case(db, case_id)
        EvidenceDBStorage._validate_destination(db, case_id, parent_id)
        EvidenceDBStorage._validate_folder_name(db, case_id, parent_id, name)
        folder = EvidenceFolder(
            case_id=case_id,
            name=name,
            parent_id=parent_id,
            created_by_id=created_by_id,
        )
        db.add(folder)
        db.flush()
        return folder

    @staticmethod
    def list_folders(
        db: Session,
        case_id: uuid.UUID,
        parent_id: Optional[uuid.UUID] = None,
    ) -> List[EvidenceFolder]:
        q = select(EvidenceFolder).where(
            EvidenceFolder.case_id == case_id,
            EvidenceFolder.parent_id == parent_id if parent_id else EvidenceFolder.parent_id.is_(None),
        ).order_by(EvidenceFolder.name)
        return list(db.scalars(q).all())

    @staticmethod
    def get_folder(db: Session, folder_id: uuid.UUID) -> Optional[EvidenceFolder]:
        return db.get(EvidenceFolder, folder_id)

    @staticmethod
    def get_folder_breadcrumbs(db: Session, folder_id: uuid.UUID) -> List[EvidenceFolder]:
        """Walk up from folder_id to root, return ancestor list from root → parent (excludes current)."""
        breadcrumbs: List[EvidenceFolder] = []
        current = db.get(EvidenceFolder, folder_id)
        if current and current.parent_id:
            current = db.get(EvidenceFolder, current.parent_id)
            while current:
                breadcrumbs.append(current)
                current = db.get(EvidenceFolder, current.parent_id) if current.parent_id else None
        breadcrumbs.reverse()
        return breadcrumbs

    @staticmethod
    def rename_folder(db: Session, folder_id: uuid.UUID, new_name: str) -> EvidenceFolder:
        folder = db.get(EvidenceFolder, folder_id)
        if not folder:
            raise ValueError(f"Folder {folder_id} not found")
        EvidenceDBStorage._lock_case(db, folder.case_id)
        db.refresh(folder)
        EvidenceDBStorage._validate_folder_name(db, folder.case_id, folder.parent_id, new_name, folder.id)
        folder.name = new_name
        db.flush()
        return folder

    @staticmethod
    def folder_tree_file_ids(db: Session, folder_id: uuid.UUID) -> List[uuid.UUID]:
        """Ids of every file in a folder and its subfolders: what deleting the folder deletes."""
        ids: List[uuid.UUID] = []
        pending = [folder_id]
        while pending:
            fid = pending.pop()
            ids.extend(db.scalars(select(EvidenceFile.id).where(EvidenceFile.folder_id == fid)).all())
            pending.extend(db.scalars(select(EvidenceFolder.id).where(EvidenceFolder.parent_id == fid)).all())
        return ids

    @staticmethod
    def folder_tree_counts(db: Session, folder_id: uuid.UUID) -> Dict[str, int]:
        """What deleting the folder removes, counted: every file in it and its subfolders (the files of
        ``folder_tree_file_ids``), how many of those Evidence lists (the rest are internal copies and phone thread
        documents, 02 section 9.7), and the subfolders. The tree's own count is a folder's direct files only, so a
        folder whose files all sit in subfolders showed none."""
        from services.financial.source_lineage import visible_evidence_condition
        folders, pending = [folder_id], [folder_id]
        while pending:
            children = db.scalars(select(EvidenceFolder.id).where(EvidenceFolder.parent_id == pending.pop())).all()
            folders.extend(children)
            pending.extend(children)
        total = listed = 0
        for at in range(0, len(folders), 500):
            chunk = EvidenceFile.folder_id.in_(folders[at:at + 500])
            total += db.scalar(select(func.count()).select_from(EvidenceFile).where(chunk))
            listed += db.scalar(select(func.count()).select_from(EvidenceFile).where(chunk, visible_evidence_condition()))
        return dict(file_count=total, listed_file_count=listed, subfolder_count=len(folders) - 1)

    @staticmethod
    def delete_folder(db: Session, folder_id: uuid.UUID, case_id: uuid.UUID) -> List[str]:
        """
        Delete a folder and collect stored_paths of all files that will be removed.
        Caller must delete physical files BEFORE committing (cascade will remove DB records).
        Returns list of stored_path strings for disk cleanup.
        """
        stored_paths: List[str] = []
        kept: set = set()

        def _collect_paths(fid: uuid.UUID) -> None:
            # Collect files in this folder. A phone production's own file is never returned for removal.
            files = db.scalars(
                select(EvidenceFile).where(EvidenceFile.folder_id == fid)
            ).all()
            for f in files:
                if EvidenceDBStorage.keeps_file_on_delete(f.source_type):
                    kept.add(f.stored_path)
                else:
                    stored_paths.append(f.stored_path)

            # Recurse into subfolders
            children = db.scalars(
                select(EvidenceFolder).where(EvidenceFolder.parent_id == fid)
            ).all()
            for child in children:
                _collect_paths(child.id)

        _collect_paths(folder_id)

        folder = db.get(EvidenceFolder, folder_id)
        if folder:
            db.delete(folder)
            db.flush()

        return [p for p in stored_paths if p not in kept]

    @staticmethod
    def _lock_case(db, case_id):
        # Serialize hierarchy changes within a case, including concurrent cycle checks.
        # FOR NO KEY UPDATE: not held up by rows being added to the case (services/case_row_lock.py)
        from services.case_row_lock import lock_case_row
        lock_case_row(db, case_id).first()

    @staticmethod
    def _validate_destination(db, case_id, folder_id):
        if folder_id is None:
            return None
        folder = db.scalar(select(EvidenceFolder).where(EvidenceFolder.id == folder_id)
                           .with_for_update().execution_options(populate_existing=True))
        if not folder or folder.case_id != case_id:
            raise EvidenceMoveError("Destination folder not found in this case. Choose another folder.", 404)
        return folder

    @staticmethod
    def _validate_folder_name(db, case_id, parent_id, name, exclude_id=None):
        conflict = db.scalar(select(EvidenceFolder.id).where(
            EvidenceFolder.case_id == case_id, EvidenceFolder.parent_id == parent_id,
            EvidenceFolder.name == name, EvidenceFolder.id != exclude_id,
        ).limit(1))
        if conflict:
            raise EvidenceMoveError("A folder with this name already exists in the destination. Rename it or choose another folder.", 409)

    @staticmethod
    def move_folder(db: Session, folder_id: uuid.UUID, new_parent_id: Optional[uuid.UUID]) -> EvidenceFolder:
        folder = db.get(EvidenceFolder, folder_id)
        if not folder:
            raise EvidenceMoveError("Folder no longer exists. Refresh and try again.", 404)
        EvidenceDBStorage._lock_case(db, folder.case_id)
        folder = db.scalar(select(EvidenceFolder).where(EvidenceFolder.id == folder_id)
                           .with_for_update().execution_options(populate_existing=True))
        if not folder:
            raise EvidenceMoveError("Folder no longer exists. Refresh and try again.", 404)
        target = EvidenceDBStorage._validate_destination(db, folder.case_id, new_parent_id)
        seen = set()
        while target:
            if target.id == folder_id or target.id in seen:
                raise EvidenceMoveError("Cannot move a folder into itself or one of its subfolders.")
            seen.add(target.id)
            target = db.get(EvidenceFolder, target.parent_id) if target.parent_id else None
        if folder.parent_id == new_parent_id:
            return folder
        EvidenceDBStorage._validate_folder_name(db, folder.case_id, new_parent_id, folder.name, folder.id)
        folder.parent_id = new_parent_id
        db.flush()
        return folder

    @staticmethod
    def get_or_create_folder_path(
        db: Session,
        case_id: uuid.UUID,
        relative_path: str,
        created_by_id: Optional[uuid.UUID] = None,
        parent_id: Optional[uuid.UUID] = None,
    ) -> EvidenceFolder:
        """
        Given a path like "wiretaps/batch-01/subfolder", create the chain of
        folders if they don't exist and return the deepest one. When parent_id
        is provided, the path is created under that existing folder.
        """
        EvidenceDBStorage._lock_case(db, case_id)
        parts = [
            part for part in PurePosixPath(relative_path).parts
            if part not in ("", ".", "..")
        ]
        current_parent: Optional[uuid.UUID] = parent_id
        current_folder: Optional[EvidenceFolder] = None

        if not parts and parent_id is not None:
            folder = db.get(EvidenceFolder, parent_id)
            if folder is None or folder.case_id != case_id:
                raise ValueError(f"Parent folder {parent_id} not found for case {case_id}")
            return folder

        for part in parts:
            existing = db.scalars(
                select(EvidenceFolder).where(
                    EvidenceFolder.case_id == case_id,
                    EvidenceFolder.name == part,
                    EvidenceFolder.parent_id == current_parent
                    if current_parent
                    else EvidenceFolder.parent_id.is_(None),
                )
            ).first()

            if existing:
                current_folder = existing
            else:
                current_folder = EvidenceFolder(
                    case_id=case_id,
                    name=part,
                    parent_id=current_parent,
                    created_by_id=created_by_id,
                )
                db.add(current_folder)
                db.flush()

            current_parent = current_folder.id

        if current_folder is None:
            raise ValueError(f"Empty relative_path: {relative_path}")
        return current_folder

    # --- Files ---

    @staticmethod
    def list_files(
        db: Session,
        case_id: uuid.UUID,
        folder_id: Optional[uuid.UUID] = None,
        status: Optional[str] = None,
        owner: Optional[str] = None,
        include_reading_versions: bool = True,
    ) -> List[EvidenceFile]:
        conditions = [EvidenceFile.case_id == case_id]
        if not include_reading_versions:
            from services.financial.source_lineage import visible_evidence_condition
            conditions.append(visible_evidence_condition())
        if folder_id is not None:
            conditions.append(EvidenceFile.folder_id == folder_id)
        if status:
            conditions.append(EvidenceFile.status == status)
        if owner:
            conditions.append(EvidenceFile.owner == owner)

        # Files added in one batch share created_at; the id keeps their order the same from one listing to the next.
        q = select(EvidenceFile).where(*conditions).order_by(EvidenceFile.created_at.desc(), EvidenceFile.id)
        return list(db.scalars(q).all())

    @staticmethod
    def list_contents(
        db: Session,
        case_id: uuid.UUID,
        folder_id: Optional[uuid.UUID] = None,
        *,
        limit: int = 250,
        offset: int = 0,
        search: Optional[str] = None,
        status: Optional[str] = None,
        type_category: Optional[str] = None,
        sort_by: str = "name",
        sort_direction: str = "asc",
    ) -> Dict[str, Any]:
        """Return folders + files at a given level, plus file/subfolder counts."""
        if folder_id:
            folder_cond = EvidenceFolder.parent_id == folder_id
            file_cond = EvidenceFile.folder_id == folder_id
        else:
            folder_cond = EvidenceFolder.parent_id.is_(None)
            file_cond = EvidenceFile.folder_id.is_(None)

        folder_conditions = [
            EvidenceFolder.case_id == case_id,
            folder_cond,
        ]
        file_conditions = [
            EvidenceFile.case_id == case_id,
            file_cond,
        ]
        from services.financial.source_lineage import visible_evidence_condition, reading_history
        file_conditions.append(visible_evidence_condition())

        if search:
            folder_conditions.append(func.lower(EvidenceFolder.name).contains(search.lower(), autoescape=True))
        file_conditions.extend(_file_filters(search, status, type_category))

        folders = list(db.scalars(
            select(EvidenceFolder).where(*folder_conditions).order_by(*evidence_ordering(EvidenceFolder, sort_by, sort_direction))
        ).all())

        safe_limit = max(1, min(int(limit or 250), 1000))
        safe_offset = max(0, int(offset or 0))
        total_files = db.scalar(
            select(func.count()).select_from(EvidenceFile).where(*file_conditions)
        ) or 0

        files = list(db.scalars(
            select(EvidenceFile)
            .where(*file_conditions)
            .order_by(*evidence_ordering(EvidenceFile, sort_by, sort_direction))
            .offset(safe_offset)
            .limit(safe_limit)
        ).all())

        # Enrich folders with counts
        folder_dicts = []
        for f in folders:
            file_count = db.scalar(
                select(func.count()).select_from(EvidenceFile).where(EvidenceFile.folder_id == f.id, visible_evidence_condition())
            ) or 0
            subfolder_count = db.scalar(
                select(func.count()).select_from(EvidenceFolder).where(EvidenceFolder.parent_id == f.id)
            ) or 0
            folder_dicts.append({
                "id": str(f.id),
                "case_id": str(f.case_id),
                "name": f.name,
                "parent_id": str(f.parent_id) if f.parent_id else None,
                "disk_path": f.disk_path,
                "created_at": f.created_at.isoformat() if f.created_at else None,
                "updated_at": f.updated_at.isoformat() if f.updated_at else None,
                "file_count": file_count,
                "subfolder_count": subfolder_count,
                "has_profile": bool(f.context_instructions or f.mandatory_instructions or f.profile_overrides),
            })

        history = reading_history(db, files)
        from services.meaning_search import pending_chunk_counts
        pending = pending_chunk_counts(db, evidence_ids=[ef.id for ef in files])
        from services.evidence_page_text import no_text_ids
        empty = no_text_ids(db, [ef.id for ef in files])
        file_dicts = [{**EvidenceDBStorage._file_to_dict(ef), 'reading_versions': history.get(str(ef.id), []),
                       'search_pending_chunks': pending.get(str(ef.id), 0), 'no_text': str(ef.id) in empty}
                      for ef in files]

        return {
            "folders": folder_dicts,
            "files": file_dicts,
            "file_total": total_files,
            "file_limit": safe_limit,
            "file_offset": safe_offset,
        }

    @staticmethod
    def get_file_location(
        db: Session, case_id: uuid.UUID, file_id: uuid.UUID, *, limit: int = 250,
        sort_by: str = "name", sort_direction: str = "asc",
    ) -> Optional[Dict[str, Any]]:
        """Locate a file in the unfiltered folder listing without loading its siblings."""
        file = db.execute(
            select(EvidenceFile.id, EvidenceFile.folder_id, EvidenceFile.original_filename)
            .where(EvidenceFile.id == file_id, EvidenceFile.case_id == case_id)
        ).first()
        if file is None:
            return None
        from services.financial.source_lineage import lineage_id, visible_evidence_condition
        requested = db.get(EvidenceFile, file_id)
        original = db.get(EvidenceFile, uuid.UUID(lineage_id(requested)))
        anchor_id = file_id
        if original and original.case_id == case_id and original.sha256 == requested.sha256:
            anchor_id = original.id
            file = original
        ranked = select(
            EvidenceFile.id,
            (func.row_number().over(order_by=evidence_ordering(EvidenceFile, sort_by, sort_direction)) - 1).label("position"),
        ).where(EvidenceFile.case_id == case_id, EvidenceFile.folder_id == file.folder_id, visible_evidence_condition()).subquery()
        preceding = db.scalar(select(ranked.c.position).where(ranked.c.id == anchor_id)) or 0
        safe_limit = max(1, min(int(limit), 1000))
        ancestors = (
            EvidenceDBStorage.get_folder_breadcrumbs(db, file.folder_id)
            if file.folder_id else []
        )
        return {
            "file_id": str(file_id),
            "folder_id": str(file.folder_id) if file.folder_id else None,
            "ancestor_ids": [str(folder.id) for folder in ancestors],
            "file_offset": (preceding // safe_limit) * safe_limit,
            "file_limit": safe_limit,
        }

    @staticmethod
    def search_files(db, case_id, query, *, scope="case", folder_id=None,
                     status=None, type_category=None, sort_by="name", sort_direction="asc",
                     limit=250, offset=0):
        # Load the case hierarchy once, both for subtree membership and result paths.
        folders = db.execute(select(EvidenceFolder.id, EvidenceFolder.parent_id, EvidenceFolder.name)
                             .where(EvidenceFolder.case_id == case_id)).all()
        by_id = {folder.id: folder for folder in folders}
        if scope == "subtree" and folder_id is not None and folder_id not in by_id:
            raise EvidenceMoveError("Folder not found in this case", 404)
        from services.financial.source_lineage import visible_evidence_condition, reading_history
        conditions = [EvidenceFile.case_id == case_id, visible_evidence_condition(), *_file_filters(None, status, type_category)]
        if query:
            from services.production_numbers import file_ids_for_query
            named = func.lower(EvidenceFile.original_filename).contains(query.lower(), autoescape=True)
            numbered = file_ids_for_query(db, case_id, query)  # a production number finds its file like its name does
            conditions.append(or_(named, EvidenceFile.id.in_(numbered)) if numbered else named)
        if scope == "subtree" and folder_id is not None:
            children = {}
            for folder in folders:
                children.setdefault(folder.parent_id, []).append(folder.id)
            included, pending = set(), [folder_id]
            while pending:
                current = pending.pop()
                if current not in included:
                    included.add(current)
                    pending.extend(children.get(current, []))
            conditions.append(EvidenceFile.folder_id.in_(included))
        total = db.scalar(select(func.count()).select_from(EvidenceFile).where(*conditions)) or 0
        limit, offset = max(1, min(limit, 1000)), max(0, offset)
        files = db.scalars(select(EvidenceFile).where(*conditions)
                          .order_by(*evidence_ordering(EvidenceFile, sort_by, sort_direction))
                          .limit(limit).offset(offset)).all()
        paths = {None: []}
        def path(folder_id):
            if folder_id not in paths:
                trail, seen, current = [], set(), folder_id
                while current in by_id and current not in seen:
                    seen.add(current)
                    folder = by_id[current]
                    trail.append({"id": str(folder.id), "name": folder.name})
                    current = folder.parent_id
                paths[folder_id] = list(reversed(trail))
            return paths[folder_id]
        history = reading_history(db, files)
        from services.meaning_search import pending_chunk_counts
        pending = pending_chunk_counts(db, evidence_ids=[file.id for file in files])
        from services.evidence_page_text import no_text_ids
        empty = no_text_ids(db, [file.id for file in files])
        return {"files": [{**EvidenceDBStorage._file_to_dict(file), 'reading_versions': history.get(str(file.id), []),
                           'search_pending_chunks': pending.get(str(file.id), 0), 'no_text': str(file.id) in empty,
                           "folder_path": path(file.folder_id)} for file in files],
                "file_total": total, "file_limit": limit, "file_offset": offset}

    @staticmethod
    def get(db: Session, file_id: uuid.UUID) -> Optional[EvidenceFile]:
        return db.get(EvidenceFile, file_id)

    @staticmethod
    def get_by_legacy_id(db: Session, legacy_id: str) -> Optional[EvidenceFile]:
        return db.scalars(
            select(EvidenceFile).where(EvidenceFile.legacy_id == legacy_id)
        ).first()

    @staticmethod
    def add_files(
        db: Session,
        case_id: uuid.UUID,
        files_data: List[Dict[str, Any]],
        owner: Optional[str] = None,
        folder_id: Optional[uuid.UUID] = None,
        created_by_id: Optional[uuid.UUID] = None,
    ) -> List[EvidenceFile]:
        """
        Add file records. Each item in files_data expects:
        {original_filename, stored_path, sha256, size, [is_duplicate, duplicate_of_id, relative_path]}
        """
        created: List[EvidenceFile] = []
        for fd in files_data:
            sha256 = fd["sha256"]

            # Detect duplicates
            is_dup = fd.get("is_duplicate", False)
            dup_of_id = fd.get("duplicate_of_id")
            if not is_dup:
                # A duplicate is of a file in the same case only: a mark naming another case's file points at
                # something a member of this case may not be able to open, and a copied case loses it.
                existing = db.scalars(
                    select(EvidenceFile).where(EvidenceFile.case_id == case_id, EvidenceFile.sha256 == sha256).limit(1)
                ).first()
                if existing:
                    is_dup = True
                    dup_of_id = existing.id
            ef = _new_file(case_id, folder_id, fd, is_dup, dup_of_id, owner, created_by_id)
            db.add(ef)
            created.append(ef)

        db.flush()
        _record_upload(db, case_id, folder_id, created_by_id, created)
        _restore_missing(db, case_id, created)
        return created

    @staticmethod
    def add_files_each(
        db: Session,
        case_id: uuid.UUID,
        entries: Sequence[tuple],
        owner: Optional[str] = None,
        created_by_id: Optional[uuid.UUID] = None,
    ) -> List[EvidenceFile]:
        """The rows and activity events of one ``add_files`` call per ``(folder_id, file_data)`` entry, in order,
        written together: one duplicate lookup per 500 fingerprints, one flush for the rows and one for the events.
        A folder of 5,000 files registered one call at a time made 10 database round trips a file (measured on
        the live schema: per-file duplicate lookup, insert, and an activity event in its own savepoint).

        A file is a duplicate of a row already stored with its fingerprint, or else of the first earlier entry
        here with it (as one call per entry finds the earlier entry's flushed row). Only rows of the same case
        count, as in ``add_files``."""
        stored: Dict[str, uuid.UUID] = {}
        wanted = sorted({fd["sha256"] for _, fd in entries if not fd.get("is_duplicate", False)})
        for at in range(0, len(wanted), 500):
            for file_id, sha256 in db.execute(select(EvidenceFile.id, EvidenceFile.sha256)
                                              .where(EvidenceFile.case_id == case_id,
                                                     EvidenceFile.sha256.in_(wanted[at:at + 500]))):
                stored.setdefault(sha256, file_id)
        created: List[EvidenceFile] = []
        for folder_id, fd in entries:
            sha256 = fd["sha256"]
            is_dup = fd.get("is_duplicate", False)
            dup_of_id = fd.get("duplicate_of_id")
            if not is_dup and sha256 in stored:
                is_dup, dup_of_id = True, stored[sha256]
            ef = _new_file(case_id, folder_id, fd, is_dup, dup_of_id, owner, created_by_id)
            ef.id = uuid.uuid4()
            stored.setdefault(sha256, ef.id)
            db.add(ef)
            created.append(ef)
        db.flush()
        _record_upload_each(db, case_id, created_by_id, created)
        _restore_missing(db, case_id, created)
        return created

    @staticmethod
    def add_tags(db: Session, evidence_ids: Sequence[Any], tags: Sequence[str]) -> int:
        clean = _clean_string_list(tags)
        if not clean:
            return 0
        updated = 0
        for ef in EvidenceDBStorage._files_for_ids(db, evidence_ids):
            merged = _clean_string_list([*(ef.tags or []), *clean])
            if merged != (ef.tags or []):
                ef.tags = merged
                updated += 1
            elif ef.tags is None:
                ef.tags = merged
        if updated:
            db.flush()
        return updated

    @staticmethod
    def remove_tags(db: Session, evidence_ids: Sequence[Any], tags: Sequence[str]) -> int:
        remove = set(_clean_string_list(tags))
        if not remove:
            return 0
        updated = 0
        for ef in EvidenceDBStorage._files_for_ids(db, evidence_ids):
            existing = set(ef.tags or [])
            if existing & remove:
                ef.tags = sorted(existing - remove)
                updated += 1
        if updated:
            db.flush()
        return updated

    @staticmethod
    def set_tags(db: Session, evidence_id: Any, tags: Sequence[str]) -> bool:
        file_id = _coerce_uuid(evidence_id)
        if file_id is None:
            return False
        ef = db.get(EvidenceFile, file_id)
        if not ef:
            return False
        ef.tags = _clean_string_list(tags)
        db.flush()
        return True

    @staticmethod
    def get_tag_counts(db: Session, case_id: uuid.UUID) -> List[Dict[str, Any]]:
        counts: Dict[str, int] = {}
        rows = db.scalars(select(EvidenceFile.tags).where(EvidenceFile.case_id == case_id)).all()
        for tags in rows:
            for tag in tags or []:
                counts[tag] = counts.get(tag, 0) + 1
        return [
            {"tag": tag, "count": count}
            for tag, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ]

    @staticmethod
    def _files_for_ids(db: Session, evidence_ids: Sequence[Any]) -> List[EvidenceFile]:
        ids = [file_id for file_id in (_coerce_uuid(value) for value in evidence_ids) if file_id]
        if not ids:
            return []
        return list(db.scalars(select(EvidenceFile).where(EvidenceFile.id.in_(ids))).all())

    @staticmethod
    def find_by_engine_job_id(db: Session, engine_job_id: str) -> Optional[EvidenceFile]:
        return db.scalars(
            select(EvidenceFile).where(EvidenceFile.engine_job_id == engine_job_id).limit(1)
        ).first()

    @staticmethod
    def rescope_duplicate_marks(db: Session, case_id: Optional[uuid.UUID] = None, apply: bool = False) -> Dict[str, Any]:
        """Marks set before duplicates were looked for within the case only: a file marked a duplicate of a file in
        another case, or of nothing (a copied case drops a target outside it). Each such file becomes a duplicate of
        the earliest other file of its own case with the same fingerprint, or is no longer a duplicate when it is the
        first. Returns counts per case (``apply=False`` writes nothing)."""
        Original = aliased(EvidenceFile)
        q = (select(EvidenceFile).outerjoin(Original, Original.id == EvidenceFile.duplicate_of_id)
             .where(EvidenceFile.is_duplicate.is_(True), EvidenceFile.deleted_at.is_(None),
                    or_(EvidenceFile.duplicate_of_id.is_(None), Original.case_id != EvidenceFile.case_id)))
        if case_id is not None:
            q = q.where(EvidenceFile.case_id == case_id)
        out: Dict[str, Any] = {}
        for ef in db.scalars(q).all():
            first = db.execute(select(EvidenceFile.id).where(
                EvidenceFile.case_id == ef.case_id, EvidenceFile.sha256 == ef.sha256, EvidenceFile.id != ef.id,
                EvidenceFile.deleted_at.is_(None),
                or_(EvidenceFile.created_at < ef.created_at,
                    (EvidenceFile.created_at == ef.created_at) & (EvidenceFile.id < ef.id)))
                .order_by(EvidenceFile.created_at, EvidenceFile.id).limit(1)).scalar()
            c = out.setdefault(str(ef.case_id), {"pointed_at_case_file": 0, "no_longer_duplicate": 0})
            c["pointed_at_case_file" if first else "no_longer_duplicate"] += 1
            if apply:
                ef.duplicate_of_id = first
                ef.is_duplicate = first is not None
        if apply:
            db.flush()
        return out

    @staticmethod
    def find_by_hash(db: Session, sha256: str) -> Optional[EvidenceFile]:
        return db.scalars(
            select(EvidenceFile).where(EvidenceFile.sha256 == sha256).limit(1)
        ).first()

    @staticmethod
    def find_all_by_hash(db: Session, sha256: str) -> List[EvidenceFile]:
        return list(db.scalars(
            select(EvidenceFile).where(EvidenceFile.sha256 == sha256)
        ).all())

    @staticmethod
    def find_all_by_filename(db: Session, filename: str, case_id: uuid.UUID) -> List[EvidenceFile]:
        """Every visible file of the case with this name, oldest first (internal copies and phone thread documents
        are not separate files)."""
        from services.financial.source_lineage import visible_evidence_condition
        return list(db.scalars(select(EvidenceFile).where(
            EvidenceFile.case_id == case_id, EvidenceFile.original_filename == filename,
            visible_evidence_condition()).order_by(EvidenceFile.created_at, EvidenceFile.id)).all())

    @staticmethod
    def find_by_filename(db: Session, filename: str, case_id: uuid.UUID) -> Optional[EvidenceFile]:
        """The file of the case with this name when exactly one visible file has it; None when none or several do.

        A name shared by several files never picks one: callers that can show a choice use find_all_by_filename."""
        found = EvidenceDBStorage.find_all_by_filename(db, filename, case_id)
        return found[0] if len(found) == 1 else None

    @staticmethod
    def filename_candidates(files: Iterable[EvidenceFile]) -> List[dict]:
        """What a person needs to choose between same-named files."""
        return [dict(evidence_file_id=str(f.id), filename=f.original_filename,
                     uploaded_at=f.created_at.isoformat() if f.created_at else None, size=int(f.size or 0),
                     sha256_prefix=(f.sha256 or "")[:12]) for f in files]

    @staticmethod
    def delete_record(db: Session, file_id: uuid.UUID) -> Optional[EvidenceFile]:
        ef = db.get(EvidenceFile, file_id)
        if ef:
            db.delete(ef)
            db.flush()
        return ef

    # Rows whose stored_path is a phone production itself (the uploaded report, a file inside an uploaded report
    # folder) or a pseudo path (phone-text://). The production is the evidence: removing the row from Evidence never
    # removes that file from disk; the phone and its other rows still read from it.
    PRODUCTION_SOURCE_TYPES = frozenset({"phone_extraction", "phone_file", "phone_text", "cellebrite"})

    @staticmethod
    def keeps_file_on_delete(source_type: Optional[str]) -> bool:
        return source_type in EvidenceDBStorage.PRODUCTION_SOURCE_TYPES

    @staticmethod
    def stored_paths_in_use(db: Session, paths: Iterable[Optional[str]],
                            excluding_ids: Iterable[uuid.UUID] = ()) -> set:
        """Stored paths that another evidence row (any case) still points at.

        Two rows can share one file on disk (the same upload recorded twice). Deleting one row must not remove the
        file the other row still serves, so callers unlink only paths not in this set. A row in Deleted items counts:
        a restore must find its file."""
        from postgres.soft_delete import SHOW_DELETED
        wanted = sorted({p for p in paths if p})
        if not wanted:
            return set()
        query = select(EvidenceFile.stored_path).where(EvidenceFile.stored_path.in_(wanted)).execution_options(
            **{SHOW_DELETED: True})
        excluded = [i for i in excluding_ids if i is not None]
        if excluded:
            query = query.where(EvidenceFile.id.notin_(excluded))
        return set(db.scalars(query).all())

    @staticmethod
    def move_file(db: Session, file_id: uuid.UUID, new_folder_id: Optional[uuid.UUID]) -> EvidenceFile:
        EvidenceDBStorage.move_files(db, [file_id], new_folder_id)
        return db.get(EvidenceFile, file_id)

    @staticmethod
    def move_files(db: Session, file_ids: List[uuid.UUID], new_folder_id: Optional[uuid.UUID]) -> List[EvidenceFile]:
        ids = set(file_ids)
        if not ids:
            raise EvidenceMoveError("Select at least one file to move.")
        files = list(db.scalars(select(EvidenceFile).where(EvidenceFile.id.in_(ids))).all())
        if len(files) != len(ids):
            raise EvidenceMoveError("One or more files no longer exist. Refresh and try again.", 404)
        cases = {file.case_id for file in files}
        if len(cases) != 1:
            raise EvidenceMoveError("All files must belong to the same case.")
        case_id = files[0].case_id
        EvidenceDBStorage._lock_case(db, case_id)
        EvidenceDBStorage._validate_destination(db, case_id, new_folder_id)
        files = list(db.scalars(select(EvidenceFile).where(EvidenceFile.id.in_(ids))
                               .order_by(EvidenceFile.id).with_for_update()
                               .execution_options(populate_existing=True)).all())
        if len(files) != len(ids):
            raise EvidenceMoveError("One or more files no longer exist. Refresh and try again.", 404)
        moved = [file for file in files if file.folder_id != new_folder_id]
        for file in moved:
            file.folder_id = new_folder_id
        db.flush()
        return moved

    @staticmethod
    def mark_processing(db: Session, file_ids: List[uuid.UUID], force: bool = False) -> None:
        for fid in file_ids:
            ef = db.get(EvidenceFile, fid)
            if not ef:
                continue
            # Skip files already being processed; skip processed files unless force=True
            if ef.status == "processing":
                continue
            if ef.status == "processed" and not force:
                continue
            ef.status = "processing"
            ef.last_error = None
            ef.engine_job_id = None
            # Preserve machine output, investigator revisions and last successful
            # publication while a new attempt runs (or fails).
        db.flush()

    @staticmethod
    def mark_processed(
        db: Session, file_ids: List[uuid.UUID], error: Optional[str] = None
    ) -> None:
        now = datetime.now()
        for fid in file_ids:
            ef = db.get(EvidenceFile, fid)
            if not ef:
                continue
            if error:
                ef.status = "failed"
                ef.last_error = error
                ef.processed_at = None
            else:
                ef.status = "processed"
                ef.last_error = None
                ef.processing_stale = False
                ef.processed_at = now
        db.flush()
        if not error:
            # Dates the document states about itself, read the moment the file settles, whichever path settles it
            # (the job sync, or the status subscriber that wins the row). A failure costs the dates, not the settle.
            from services.document_date_store import store_for_file_safe
            for fid in file_ids:
                store_for_file_safe(db, fid)

    @staticmethod
    def set_processing_snapshot(
        db: Session,
        file_id: uuid.UUID,
        *,
        profile_snapshot: Dict[str, Any],
        folder_id: Optional[uuid.UUID],
    ) -> None:
        ef = db.get(EvidenceFile, file_id)
        if not ef:
            return
        if (profile_snapshot.get('preparation_mode') == 'pdf_review'
                or (ef.last_processed_profile_snapshot or {}).get('preparation_mode') == 'pdf_review'):
            from services.financial.file_scope import mark_financial_workspace
            mark_financial_workspace(ef)
        ef.last_processed_profile_snapshot = profile_snapshot
        ef.last_processed_folder_id = folder_id
        db.flush()

    @staticmethod
    def get_files_by_ids(db: Session, file_ids: List[uuid.UUID]) -> List[EvidenceFile]:
        if not file_ids:
            return []
        return list(db.scalars(select(EvidenceFile).where(EvidenceFile.id.in_(file_ids))).all())

    @staticmethod
    def set_relevance(
        db: Session, file_ids: List[uuid.UUID], is_relevant: bool
    ) -> int:
        updated = 0
        for fid in file_ids:
            ef = db.get(EvidenceFile, fid)
            if ef:
                ef.is_relevant = is_relevant
                updated += 1
        if updated:
            db.flush()
        return updated

    # --- Logs ---

    @staticmethod
    def add_log(
        db: Session,
        case_id: uuid.UUID,
        level: str,
        message: str,
        filename: Optional[str] = None,
        evidence_file_id: Optional[uuid.UUID] = None,
        extra: Optional[Dict] = None,
    ) -> IngestionLog:
        log = IngestionLog(
            case_id=case_id,
            evidence_file_id=evidence_file_id,
            level=level,
            message=message,
            filename=filename,
            extra=extra or {},
        )
        db.add(log)
        db.flush()
        return log

    @staticmethod
    def list_logs(
        db: Session,
        case_id: uuid.UUID,
        limit: int = 100,
    ) -> List[IngestionLog]:
        q = (
            select(IngestionLog)
            .where(IngestionLog.case_id == case_id)
            .order_by(IngestionLog.created_at.desc())
            .limit(limit)
        )
        return list(db.scalars(q).all())

    # --- Folder tree & profile ---

    @staticmethod
    def get_folder_tree(db: Session, case_id: uuid.UUID) -> List[Dict[str, Any]]:
        """
        Return the complete folder tree for a case as a nested structure.
        Each node includes file_count, subfolder_count, and has_profile.
        """
        # Fetch all folders for this case in one query
        all_folders = list(db.scalars(
            select(EvidenceFolder).where(EvidenceFolder.case_id == case_id)
            .order_by(EvidenceFolder.name)
        ).all())

        if not all_folders:
            return []

        folder_ids = [f.id for f in all_folders]

        # Batch-count files per folder
        file_counts: Dict[uuid.UUID, int] = {}
        from services.financial.source_lineage import visible_evidence_condition
        if folder_ids:
            rows = db.execute(
                select(EvidenceFile.folder_id, func.count())
                .where(EvidenceFile.folder_id.in_(folder_ids), visible_evidence_condition())
                .group_by(EvidenceFile.folder_id)
            ).all()
            file_counts = {row[0]: row[1] for row in rows}

        # Build a lookup and count subfolders
        by_parent: Dict[uuid.UUID | None, List[EvidenceFolder]] = {}
        for f in all_folders:
            by_parent.setdefault(f.parent_id, []).append(f)

        subfolder_counts: Dict[uuid.UUID, int] = {}
        for f in all_folders:
            subfolder_counts[f.id] = len(by_parent.get(f.id, []))

        def _build_node(folder: EvidenceFolder) -> Dict[str, Any]:
            has_profile = bool(folder.context_instructions or folder.mandatory_instructions or folder.profile_overrides)
            children = by_parent.get(folder.id, [])
            return {
                "id": str(folder.id),
                "name": folder.name,
                "parent_id": str(folder.parent_id) if folder.parent_id else None,
                "file_count": file_counts.get(folder.id, 0),
                "subfolder_count": subfolder_counts.get(folder.id, 0),
                "has_profile": has_profile,
                "children": [_build_node(c) for c in children],
            }

        # Root folders (parent_id is None)
        roots = by_parent.get(None, [])
        return [_build_node(r) for r in roots]

    @staticmethod
    def collect_recursive_file_ids(
        db: Session, folder_id: uuid.UUID
    ) -> List[uuid.UUID]:
        """Return all file IDs in a folder and all its descendants."""
        file_ids: List[uuid.UUID] = []

        def _collect(fid: uuid.UUID) -> None:
            files = db.scalars(
                select(EvidenceFile.id).where(EvidenceFile.folder_id == fid)
            ).all()
            file_ids.extend(files)
            children = db.scalars(
                select(EvidenceFolder.id).where(EvidenceFolder.parent_id == fid)
            ).all()
            for child_id in children:
                _collect(child_id)

        _collect(folder_id)
        return file_ids

    @staticmethod
    def update_folder_profile(
        db: Session,
        folder_id: uuid.UUID,
        context_instructions: str | None,
        mandatory_instructions: list[str] | None,
        profile_overrides: dict | None,
    ) -> EvidenceFolder:
        folder = db.get(EvidenceFolder, folder_id)
        if not folder:
            raise ValueError(f"Folder {folder_id} not found")
        folder.context_instructions = context_instructions
        folder.mandatory_instructions = mandatory_instructions or []
        folder.profile_overrides = profile_overrides
        db.flush()
        return folder

    @staticmethod
    def get_folder_profile(db: Session, folder_id: uuid.UUID) -> Dict[str, Any]:
        from services.processing_profile_service import normalize_special_entity_types

        folder = db.get(EvidenceFolder, folder_id)
        if not folder:
            raise ValueError(f"Folder {folder_id} not found")
        overrides = folder.profile_overrides or {}
        normalized_overrides = None
        special_entity_types = normalize_special_entity_types(
            overrides.get("special_entity_types")
        )
        if special_entity_types:
            normalized_overrides = {"special_entity_types": special_entity_types}
        return {
            "context_instructions": folder.context_instructions,
            "mandatory_instructions": normalize_instruction_list(folder.mandatory_instructions),
            "profile_overrides": normalized_overrides,
        }

    # --- Helpers ---

    @staticmethod
    def _file_to_dict(ef: EvidenceFile) -> Dict[str, Any]:
        from services.evidence_file_check import file_missing_since
        from services.evidence_signature import file_check_fields
        return {
            "id": str(ef.id),
            "case_id": str(ef.case_id),
            "folder_id": str(ef.folder_id) if ef.folder_id else None,
            "original_filename": ef.original_filename,
            "stored_path": ef.stored_path,
            "file_missing_since": file_missing_since(ef),
            **file_check_fields(ef),
            "partly_read": (ef.metadata_ or {}).get('partly_read'),
            "from_triage": 'triage' in (ef.metadata_ or {}),
            "size": ef.size,
            "sha256": ef.sha256,
            "status": ef.status,
            "processing_stale": False,
            "is_duplicate": ef.is_duplicate,
            "duplicate_of": str(ef.duplicate_of_id) if ef.duplicate_of_id else None,
            "is_relevant": ef.is_relevant,
            "owner": ef.owner,
            "created_at": ef.created_at.isoformat() if ef.created_at else None,
            "processed_at": ef.processed_at.isoformat() if ef.processed_at else None,
            "last_error": ef.last_error,
            "failure_reason": plain_failure(ef.last_error),
            "legacy_id": ef.legacy_id,
            "summary": ef.summary,
            "transcription": ef.transcription,
            'transcript_review': dict((ef.metadata_ or {}).get('transcript_review') or {}),
            "transcription_segments": list(ef.transcription_segments or []),
            "transcription_speakers": dict(ef.transcription_speakers or {}),
            "transcription_speaker_merges": dict(
                ef.transcription_speaker_merges or {}
            ),
            "entity_count": ef.entity_count,
            "relationship_count": ef.relationship_count,
            "last_processed_folder_id": str(ef.last_processed_folder_id) if ef.last_processed_folder_id else None,
            "source_type": ef.source_type,
            # A phone file used in a dossier: labelled, and linked back to its phone record (07 section 6.4 item 4).
            "source_ref": ef.source_ref,
            "origin_label": (ef.metadata_ or {}).get("origin_label") if ef.source_type == "phone_file" else None,
            "phone_record_id": (ef.metadata_ or {}).get("phone_record_id") if ef.source_type == "phone_file" else None,
            "cellebrite_report_key": ef.cellebrite_report_key,
            "cellebrite_file_id": ef.cellebrite_file_id,
            "cellebrite_model_id": ef.cellebrite_model_id,
            "cellebrite_category": ef.cellebrite_category,
            "capture_time": ef.capture_time,
            "creation_time": ef.creation_time,
            "modify_time": ef.modify_time,
            "latitude": ef.latitude,
            "longitude": ef.longitude,
            "has_geotag": ef.has_geotag,
            "tags": list(ef.tags or []),
            # Every list row carries this: what triage recorded is read from its own route (services/triage_bundle.py).
            "metadata": {key: value for key, value in (ef.metadata_ or {}).items() if key != 'triage'},
        }

    @staticmethod
    def _log_to_dict(log: IngestionLog) -> Dict[str, Any]:
        return {
            "id": str(log.id),
            "case_id": str(log.case_id),
            "evidence_file_id": str(log.evidence_file_id) if log.evidence_file_id else None,
            "level": log.level,
            "message": log.message,
            "filename": log.filename,
            "extra": log.extra,
            "timestamp": log.created_at.isoformat() if log.created_at else None,
        }
