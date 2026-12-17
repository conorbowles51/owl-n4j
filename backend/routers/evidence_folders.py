"""
Evidence Folders Router

REST API for folder CRUD, profile management, and processing operations.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List, Optional, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from postgres.session import get_db
from postgres.models.user import User
from postgres.models.evidence import EvidenceFolder
from routers.users import get_current_db_user
from services.evidence_db_storage import EvidenceDBStorage, EvidenceMoveError
from services.evidence_processing_service import process_db_files
from services.financial import UnadmittedFileError
from services.folder_context_service import resolve_effective_profile
from services.processing_profile_service import (
    normalize_instruction_list,
    normalize_special_entity_types,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/evidence-folders", tags=["evidence-folders"])


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class CreateFolderRequest(BaseModel):
    case_id: str
    name: str
    parent_id: Optional[str] = None


class RenameFolderRequest(BaseModel):
    name: str


class MoveFolderRequest(BaseModel):
    new_parent_id: Optional[str] = None


class UpdateProfileRequest(BaseModel):
    context_instructions: Optional[str] = None
    mandatory_instructions: Optional[List[str]] = None
    profile_overrides: Optional[Dict[str, Any]] = None


class ProcessFolderRequest(BaseModel):
    audio_mode: Literal['review_first', 'direct'] | None = None
    case_id: str
    recursive: bool = True
    reprocess_completed: bool = False


class FolderSummary(BaseModel):
    id: str
    name: str
    parent_id: Optional[str] = None
    file_count: int = 0
    subfolder_count: int = 0
    has_profile: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class BreadcrumbItem(BaseModel):
    id: str
    name: str


def _normalize_folder_profile_payload(req: UpdateProfileRequest) -> dict[str, Any]:
    normalized_overrides = None
    if req.profile_overrides:
        special_entity_types = normalize_special_entity_types(
            req.profile_overrides.get("special_entity_types")
        )
        if special_entity_types:
            normalized_overrides = {"special_entity_types": special_entity_types}

    return {
        "context_instructions": req.context_instructions,
        "mandatory_instructions": normalize_instruction_list(req.mandatory_instructions),
        "profile_overrides": normalized_overrides,
    }


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/tree")
def get_folder_tree(
    case_id: str = Query(..., description="Case ID"),
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Return the full folder tree for the sidebar."""
    try:
        _check_case_access(db, case_id, current_user)
        tree = EvidenceDBStorage.get_folder_tree(db, uuid.UUID(case_id))
        return {"tree": tree}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/search")
def search_files(
    case_id: uuid.UUID,
    query: str = Query(..., min_length=1, max_length=1000),
    scope: Literal["case", "subtree"] = Query("case"),
    folder_id: Optional[uuid.UUID] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    type_category: Optional[str] = Query(None, alias="type"),
    sort_by: Literal["name", "date"] = Query("name"),
    sort_direction: Literal["asc", "desc"] = Query("asc"),
    limit: int = Query(250, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    _check_case_access(db, str(case_id), current_user)
    try:
        return EvidenceDBStorage.search_files(
            db, case_id, query, scope=scope, folder_id=folder_id, status=status_filter,
            type_category=type_category, sort_by=sort_by, sort_direction=sort_direction,
            limit=limit, offset=offset,
        )
    except EvidenceMoveError as error:
        raise HTTPException(error.status_code, str(error))


@router.get("/files/{file_id}/location")
def get_file_location(
    file_id: uuid.UUID,
    case_id: uuid.UUID = Query(...),
    sort_by: Literal["name", "date"] = Query("name"),
    sort_direction: Literal["asc", "desc"] = Query("asc"),
    limit: int = Query(250, ge=1, le=1000),
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Resolve the current folder and listing page for an accessible case file."""
    _check_case_access(db, str(case_id), current_user)
    location = EvidenceDBStorage.get_file_location(db, case_id, file_id, limit=limit, sort_by=sort_by, sort_direction=sort_direction)
    if location is None:
        raise HTTPException(status_code=404, detail="Evidence file not found in this case")
    return location


@router.get("/{folder_id}/contents")
def get_folder_contents(
    folder_id: str,
    case_id: str = Query(..., description="Case ID"),
    sort_by: Literal["name", "date"] = Query("name"),
    sort_direction: Literal["asc", "desc"] = Query("asc"),
    limit: int = Query(250, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    search: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    type_category: Optional[str] = Query(None, alias="type"),
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Return contents of a specific folder (or root if folder_id is 'root')."""
    try:
        _check_case_access(db, case_id, current_user)

        fid = None if folder_id == "root" else uuid.UUID(folder_id)
        if fid:
            folder = EvidenceDBStorage.get_folder(db, fid)
            if not folder or folder.case_id != uuid.UUID(case_id):
                raise HTTPException(404, "Folder not found in this case")
        contents = EvidenceDBStorage.list_contents(
            db,
            uuid.UUID(case_id),
            fid,
            limit=limit,
            offset=offset,
            search=search,
            status=status_filter,
            type_category=type_category,
            sort_by=sort_by, sort_direction=sort_direction,
        )

        # Build breadcrumbs
        breadcrumbs: List[Dict[str, str]] = []
        folder_info = None
        if fid:
            crumbs = EvidenceDBStorage.get_folder_breadcrumbs(db, fid)
            breadcrumbs = [{"id": str(f.id), "name": f.name} for f in crumbs]
            folder_obj = EvidenceDBStorage.get_folder(db, fid)
            if folder_obj:
                folder_info = {
                    "id": str(folder_obj.id),
                    "name": folder_obj.name,
                    "parent_id": str(folder_obj.parent_id) if folder_obj.parent_id else None,
                    "has_profile": bool(
                        folder_obj.context_instructions
                        or folder_obj.mandatory_instructions
                        or folder_obj.profile_overrides
                    ),
                }

        return {
            "folder": folder_info,
            "breadcrumbs": breadcrumbs,
            "folders": contents["folders"],
            "files": contents["files"],
            "file_total": contents["file_total"],
            "file_limit": contents["file_limit"],
            "file_offset": contents["file_offset"],
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("", status_code=201)
def create_folder(
    req: CreateFolderRequest,
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Create a new folder."""
    try:
        _check_case_access(db, req.case_id, current_user, permission=("evidence", "upload"))
        parent_id = uuid.UUID(req.parent_id) if req.parent_id else None
        folder = EvidenceDBStorage.create_folder(
            db,
            case_id=uuid.UUID(req.case_id),
            name=req.name,
            parent_id=parent_id,
            created_by_id=current_user.id,
        )
        db.commit()
        return {
            "id": str(folder.id),
            "name": folder.name,
            "parent_id": str(folder.parent_id) if folder.parent_id else None,
        }
    except EvidenceMoveError as e:
        db.rollback()
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The destination changed or a folder name conflicts. Refresh and try again.")
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/{folder_id}")
def rename_folder(
    folder_id: str,
    req: RenameFolderRequest,
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Rename a folder."""
    try:
        folder = EvidenceDBStorage.get_folder(db, uuid.UUID(folder_id))
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found")
        _check_case_access(db, str(folder.case_id), current_user, permission=("evidence", "upload"))

        updated = EvidenceDBStorage.rename_folder(db, uuid.UUID(folder_id), req.name)
        db.commit()
        return {"id": str(updated.id), "name": updated.name}
    except EvidenceMoveError as e:
        db.rollback()
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The destination changed or a folder name conflicts. Refresh and try again.")
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{folder_id}/delete-summary")
def delete_summary(
    folder_id: uuid.UUID,
    case_id: uuid.UUID = Query(..., description="Case ID"),
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """What Delete Folder would remove: every file in the folder and its subfolders, and the subfolders."""
    _check_case_access(db, str(case_id), current_user)
    folder = db.get(EvidenceFolder, folder_id)
    if folder is None or folder.case_id != case_id:
        raise HTTPException(status_code=404, detail="Folder not found. Refresh and try again.")
    from services.evidence_delete_rights import folder_refusal
    counts = dict(EvidenceDBStorage.folder_tree_counts(db, folder_id))
    # Said before the person confirms, so the dialog can tell them who can delete it instead of failing on Delete.
    counts["refused"] = folder_refusal(db, current_user, case_id, folder)
    return counts


@router.delete("/{folder_id}")
def delete_folder(
    folder_id: str,
    case_id: str = Query(..., description="Case ID"),
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Delete a folder and all its contents recursively: at once, as before (Deleted items off, the default), or its
    files into Deleted items (switched on, config.DELETED_ITEMS_ENABLED)."""
    from postgres.soft_delete import enabled
    if enabled():
        return _move_folder_to_deleted_items(folder_id, case_id, current_user, db)
    return _delete_folder_at_once(folder_id, case_id, current_user, db)


def _delete_folder_at_once(folder_id: str, case_id: str, current_user: User, db: Session):
    """Delete a folder and all its contents recursively."""
    try:
        _check_folder_delete(db, case_id, folder_id, current_user)
        from services.financial.import_removal import financial_hold, financial_hold_message
        hold = financial_hold(db, case_id=uuid.UUID(case_id),
                              file_ids=EvidenceDBStorage.folder_tree_file_ids(db, uuid.UUID(folder_id)))
        if hold:
            raise HTTPException(status_code=409, detail=financial_hold_message(hold))
        stored_paths = EvidenceDBStorage.delete_folder(
            db, uuid.UUID(folder_id), uuid.UUID(case_id)
        )

        # Clean up physical files. The folder's rows are already flushed away, so any row still pointing at a path
        # lives outside this folder and keeps its file.
        from pathlib import Path
        deleted_files = 0
        shared = EvidenceDBStorage.stored_paths_in_use(db, stored_paths)
        for path_str in dict.fromkeys(stored_paths):
            if not path_str or path_str in shared:
                continue
            try:
                p = Path(path_str)
                if p.exists():
                    p.unlink()
                    deleted_files += 1
            except Exception as e:
                logger.warning("Failed to delete file %s: %s", path_str, e)

        db.commit()
        return {
            "deleted_files": deleted_files,
            "deleted_folders": 1,  # The root folder
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


def _move_folder_to_deleted_items(folder_id: str, case_id: str, current_user: User, db: Session):
    """Move every file in the folder tree to Deleted items, then delete the folders (Deleted items switched on)."""
    try:
        _check_folder_delete(db, case_id, folder_id, current_user)
        from services.financial.import_removal import financial_hold, financial_hold_message
        tree_ids = EvidenceDBStorage.folder_tree_file_ids(db, uuid.UUID(folder_id))
        hold = financial_hold(db, case_id=uuid.UUID(case_id), file_ids=tree_ids)
        if hold:
            raise HTTPException(status_code=409, detail=financial_hold_message(hold))
        from services.evidence_casebin import ledger_hold
        ledger = ledger_hold(db, uuid.UUID(case_id), tree_ids)
        if ledger:
            raise HTTPException(status_code=409, detail=ledger)
        # Every file in the folder tree goes to Deleted items (services/evidence_casebin.py), restorable for 30 days;
        # files already there are kept. Then the folders go. A restored file goes back to its folder if that folder
        # exists again, else to the top of Evidence.
        from services import evidence_casebin
        from postgres.soft_delete import showing_deleted
        from postgres.models.evidence import EvidenceFile, EvidenceFolder
        folder_uuid = uuid.UUID(folder_id)
        root = db.get(EvidenceFolder, folder_uuid)
        if root is None or str(root.case_id) != case_id:
            raise HTTPException(status_code=404, detail="Folder not found")
        tree, pending, names = [], [folder_uuid], {folder_uuid: root.name}
        while pending:
            fid = pending.pop()
            tree.append(fid)
            for child in db.query(EvidenceFolder).filter(EvidenceFolder.parent_id == fid).all():
                names[child.id] = child.name
                pending.append(child.id)
        with showing_deleted(db):
            files = db.query(EvidenceFile).filter(EvidenceFile.folder_id.in_(tree)).all()
        busy = [f.original_filename for f in files if f.deleted_at is None and f.status == "processing"]
        if busy:
            raise HTTPException(status_code=409, detail="Cannot delete the folder while files in it are being "
                                "processed: " + ", ".join(sorted(busy)[:5]))
        if evidence_casebin.import_in_progress(db, root.case_id, [f.id for f in files if f.deleted_at is None]):
            raise HTTPException(status_code=409, detail="A Financial import is still preparing files in this "
                                "folder. Wait for it to finish, or remove the import, then delete the folder.")
        # One transaction for the whole tree (a 2,000-file folder took 412 s file by file, past the app's 300 s
        # request limit): the files, the folder item and the folders go together or not at all.
        moved_ids, hidden_chunks = evidence_casebin.delete_files(db, files, current_user)
        moved = len(moved_ids)
        # The folder tree itself is one item in Deleted items (lx-deletebin): its rows are kept, parents first, with
        # the files it took, so Restore puts back the folders and then every file in its own folder.
        from services import removed_records
        folders = {fid: db.get(EvidenceFolder, fid) for fid in tree}
        bin_item = removed_records.keep(
            db, kind="evidence_folder", case_id=root.case_id, subject_id=root.id, label=root.name,
            rows=[folders[fid] for fid in tree], user=current_user)
        bin_item.data = dict(bin_item.data, file_ids=[str(i) for i in moved_ids])
        with showing_deleted(db):
            for f in db.query(EvidenceFile).filter(EvidenceFile.id.in_([f.id for f in files])).all():
                state = dict(f.deleted_state or {}, folder_id=str(f.folder_id), folder_name=names.get(f.folder_id))
                if f.id in set(moved_ids):
                    state["folder_item_id"] = str(bin_item.id)
                f.deleted_state = state
                f.folder_id = None
            db.flush()
        from services import activity_trail
        activity_trail.record("evidence_folder_moved_to_deleted_items", db=db, user=current_user,
                              case_id=root.case_id, details=dict(folder_id=str(root.id), folder_name=root.name,
                                                                 folders=len(tree), files=moved,
                                                                 deleted_item_id=str(bin_item.id)))
        db.delete(root)
        try:
            db.commit()
        except Exception:
            db.rollback()
            for file_id in moved_ids:  # nothing was committed: put back the graph and chunks the move hid
                evidence_casebin._undo_graph(case_id, file_id)
            vdb = evidence_casebin._vector_db()
            if vdb is not None and hidden_chunks:
                evidence_casebin.restore_chunks(vdb, hidden_chunks)
            raise
        from postgres import soft_delete
        soft_delete.forget()
        return {
            "deleted_files": moved,
            "deleted_folders": len(tree),
            "deleted_item_id": str(bin_item.id),
            "restorable_days": evidence_casebin.DELETED_RETENTION_DAYS,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))

@router.put("/{folder_id}/move")
def move_folder(
    folder_id: str,
    req: MoveFolderRequest,
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Move a folder to a new parent."""
    try:
        folder = EvidenceDBStorage.get_folder(db, uuid.UUID(folder_id))
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found")
        _check_case_access(db, str(folder.case_id), current_user, permission=("evidence", "upload"))

        new_parent = uuid.UUID(req.new_parent_id) if req.new_parent_id else None

        previous_parent = folder.parent_id
        updated = EvidenceDBStorage.move_folder(db, uuid.UUID(folder_id), new_parent)
        db.commit()
        return {
            "id": str(updated.id),
            "name": updated.name,
            "parent_id": str(updated.parent_id) if updated.parent_id else None,
            "moved": int(previous_parent != updated.parent_id),
        }
    except EvidenceMoveError as e:
        db.rollback()
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The destination changed or a folder name conflicts. Refresh and try again.")
    except HTTPException:
        raise
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, "Invalid file or folder ID") from e
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{folder_id}/profile")
def get_folder_profile(
    folder_id: str,
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Get the folder's own context_instructions and profile_overrides."""
    try:
        folder = EvidenceDBStorage.get_folder(db, uuid.UUID(folder_id))
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found")
        _check_case_access(db, str(folder.case_id), current_user)
        return EvidenceDBStorage.get_folder_profile(db, uuid.UUID(folder_id))
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/{folder_id}/profile")
def update_folder_profile(
    folder_id: str,
    req: UpdateProfileRequest,
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Update folder's context instructions and profile overrides."""
    try:
        folder = EvidenceDBStorage.get_folder(db, uuid.UUID(folder_id))
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found")
        _check_case_access(db, str(folder.case_id), current_user, permission=("evidence", "upload"))

        payload = _normalize_folder_profile_payload(req)
        EvidenceDBStorage.update_folder_profile(
            db,
            uuid.UUID(folder_id),
            context_instructions=payload["context_instructions"],
            mandatory_instructions=payload["mandatory_instructions"],
            profile_overrides=payload["profile_overrides"],
        )
        db.commit()
        return EvidenceDBStorage.get_folder_profile(db, uuid.UUID(folder_id))
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{folder_id}/effective-profile")
def get_effective_profile(
    folder_id: str,
    case_id: str = Query(..., description="Case ID"),
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Compute and return the effective profile by walking the ancestor chain."""
    try:
        _check_case_access(db, case_id, current_user)
        _require_folder_in_case(db, folder_id, case_id)
        result = resolve_effective_profile(db, uuid.UUID(folder_id), uuid.UUID(case_id))
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{folder_id}/process")
async def process_folder(
    folder_id: str,
    req: ProcessFolderRequest,
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Process all files in a folder (optionally recursive)."""
    try:
        # Async for the engine send; the access check and the file selection run in the thread pool.
        def select_files():
            _check_case_access(db, req.case_id, current_user, permission=("evidence", "upload"))

            # Collect file IDs
            if folder_id == "root":
                fid = None
                if req.recursive:
                    from sqlalchemy import select
                    from postgres.models.evidence import EvidenceFile as EF

                    file_ids = list(
                        db.scalars(
                            select(EF.id).where(EF.case_id == uuid.UUID(req.case_id))
                        ).all()
                    )
                else:
                    from sqlalchemy import select
                    from postgres.models.evidence import EvidenceFile as EF

                    file_ids = list(
                        db.scalars(
                            select(EF.id).where(
                                EF.case_id == uuid.UUID(req.case_id),
                                EF.folder_id.is_(None),
                            )
                        ).all()
                    )
            else:
                fid = _require_folder_in_case(db, folder_id, req.case_id)
                if req.recursive:
                    file_ids = EvidenceDBStorage.collect_recursive_file_ids(db, fid)
                else:
                    from sqlalchemy import select
                    from postgres.models.evidence import EvidenceFile as EF

                    file_ids = list(
                        db.scalars(select(EF.id).where(EF.folder_id == fid)).all()
                    )

            if not file_ids:
                return None, None, {"job_ids": [], "file_count": 0, "message": "No files found in folder"}

            # Filter out already-processed files unless reprocess requested
            if not req.reprocess_completed:
                from sqlalchemy import select
                from postgres.models.evidence import EvidenceFile as EF
                pending = db.scalars(
                    select(EF.id).where(
                        EF.id.in_(file_ids),
                        EF.status != "processed",
                    )
                ).all()
                file_ids = list(pending)

            if not file_ids:
                return None, None, {"job_ids": [], "file_count": 0, "message": "All files already processed"}

            return fid, file_ids, None

        fid, file_ids, answer = await run_in_threadpool(select_files)
        if answer is not None:
            return answer
        user_id = await run_in_threadpool(lambda: current_user.id)

        result = await process_db_files(
            db,
            case_id=uuid.UUID(req.case_id),
            file_ids=file_ids,
            force_reprocess=req.reprocess_completed,
            requested_by_user_id=user_id,
            audio_mode=req.audio_mode,
        )
        result["effective_profile"] = await run_in_threadpool(
            resolve_effective_profile, db, fid, uuid.UUID(req.case_id)
        )
        return result
    except HTTPException:
        raise
    except UnadmittedFileError as e:
        # The third and last way into ``process_db_files``, refused the same
        # way as the two on the evidence router.  This one matters most: a
        # folder is processed by asking for the folder, so the caller may
        # never have seen a file list at all, and the body naming each held
        # file is the only account they get of what stopped it.
        raise HTTPException(status_code=409, detail=e.as_dict())
    except Exception as e:
        await run_in_threadpool(db.rollback)
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/files/{file_id}/move")
def move_file(
    file_id: str,
    new_folder_id: Optional[str] = Query(None, description="Target folder ID, or null for root"),
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Move a file to a different folder."""
    try:
        ef = EvidenceDBStorage.get(db, uuid.UUID(file_id))
        if not ef:
            raise HTTPException(status_code=404, detail="File not found")
        _check_case_access(db, str(ef.case_id), current_user, permission=("evidence", "upload"))

        target = uuid.UUID(new_folder_id) if new_folder_id else None
        moved = EvidenceDBStorage.move_files(db, [uuid.UUID(file_id)], target)
        db.commit()
        return {"id": file_id, "folder_id": new_folder_id, "moved": len(moved)}
    except EvidenceMoveError as e:
        db.rollback()
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The destination changed or a folder name conflicts. Refresh and try again.")
    except HTTPException:
        raise
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, "Invalid file or folder ID") from e
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/files/move-batch")
def move_files_batch(
    file_ids: List[str],
    new_folder_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
):
    """Move multiple files to a different folder."""
    try:
        if not file_ids:
            raise HTTPException(status_code=400, detail="No file IDs provided")

        ids = [uuid.UUID(fid) for fid in file_ids]
        files = EvidenceDBStorage.get_files_by_ids(db, ids)
        if len(files) != len(set(ids)):
            raise HTTPException(404, "One or more files no longer exist. Refresh and try again.")
        for case_id in {file.case_id for file in files}:
            _check_case_access(db, str(case_id), current_user, permission=("evidence", "upload"))
        if len({file.case_id for file in files}) != 1:
            raise HTTPException(400, "All files must belong to the same case.")

        target = uuid.UUID(new_folder_id) if new_folder_id else None
        moved = EvidenceDBStorage.move_files(db, ids, target)
        db.commit()
        return {"moved": len(moved), "folder_id": new_folder_id}
    except EvidenceMoveError as e:
        db.rollback()
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The destination changed or a folder name conflicts. Refresh and try again.")
    except HTTPException:
        raise
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, "Invalid file or folder ID") from e
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _check_folder_delete(db: Session, case_id: str, folder_id: str, current_user: User) -> None:
    """403 with the plain reason when this person may not delete the folder (services/evidence_delete_rights.py):
    an owner or super admin deletes any folder; a member who may add evidence deletes the folders they made."""
    from services.evidence_delete_rights import folder_refusal
    _check_case_access(db, case_id, current_user)
    try:
        folder = db.get(EvidenceFolder, uuid.UUID(folder_id))
    except ValueError:
        folder = None
    if folder is None or str(folder.case_id) != str(case_id):
        raise HTTPException(status_code=404, detail="Folder not found. Refresh and try again.")
    reason = folder_refusal(db, current_user, folder.case_id, folder)
    if reason:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)


def _require_folder_in_case(db: Session, folder_id: str, case_id: str) -> uuid.UUID:
    """The folder's id, or 404 when it is not in the case the caller was checked against."""
    folder = EvidenceDBStorage.get_folder(db, uuid.UUID(folder_id))
    if not folder or str(folder.case_id) != str(uuid.UUID(case_id)):
        raise HTTPException(status_code=404, detail="Folder not found in this case")
    return folder.id


def _check_case_access(
    db: Session,
    case_id: str,
    current_user: User,
    permission: tuple | None = None,
) -> None:
    """Check that the user has access to the specified case."""
    from services.case_service import check_case_access, CaseNotFound, CaseAccessDenied
    try:
        check_case_access(
            db, uuid.UUID(case_id), current_user,
            required_permission=permission,
        )
    except (CaseNotFound, CaseAccessDenied) as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
