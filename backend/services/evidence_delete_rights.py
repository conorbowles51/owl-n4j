"""Who may delete an evidence folder or file, and the plain reason when they may not.

The rule (lx-access, 1 Dec 2026; record and reversal in headless/LX-ACCESS-STATUS.md):
- A super admin, or a member holding evidence.delete (every case owner), deletes any folder or file in the case.
- A member who may add evidence (evidence.upload) deletes the folders they made and the files they uploaded. A folder
  they made that holds files or folders someone else added is refused until those are moved out.
- A Guest account never deletes (the restricted role attorneys receive), whatever its case rights say.
- Everyone else is refused.

Before this rule a folder needed evidence.delete (so a collaborator could never delete the folder they had just
made) while a file needed only evidence.upload (so any uploader, Guests included, could delete anyone's file).
Deleting itself is unchanged: the file goes to Deleted items with its graph entries and search text hidden, and the
activity trail keeps the record.
"""
from __future__ import annotations

import uuid
from typing import Iterable

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from postgres.models.case_membership import CaseMembership
from postgres.models.enums import CaseMembershipRole, GlobalRole
from postgres.models.evidence import EvidenceFile, EvidenceFolder
from postgres.models.user import User
from services.case_service import get_membership, has_permission, is_super_admin


def deletes_anything(db: Session, user: User, case_id: uuid.UUID) -> bool:
    """True for a super admin or a member holding evidence.delete (a case owner)."""
    if is_super_admin(user):
        return True
    return has_permission(get_membership(db, case_id, user.id), "evidence", "delete")


def _who_can(db: Session, case_id: uuid.UUID, lead: str = "Ask") -> str:
    """'Ask the case owner, A, or a super admin to delete it.' with the case's owners by name."""
    rows = db.execute(
        select(User.name, User.email)
        .join(CaseMembership, CaseMembership.user_id == User.id)
        .where(CaseMembership.case_id == case_id,
               CaseMembership.membership_role == CaseMembershipRole.owner,
               User.is_active.is_(True))
        .order_by(User.name)
    ).all()
    names = [name or email for name, email in rows]
    if not names:
        return f"{lead} a super admin to delete it."
    owners = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    noun = "the case owner" if len(names) == 1 else "a case owner"
    return f"{lead} {noun}, {owners}, or a super admin to delete it."


def _member_refusal(db: Session, user: User, case_id: uuid.UUID) -> str | None:
    """Why this account may not delete even its own work in the case, or None when it may."""
    if user.global_role == GlobalRole.guest:
        return "Guest accounts can add to a case but cannot delete from it. " + _who_can(db, case_id)
    if not has_permission(get_membership(db, case_id, user.id), "evidence", "upload"):
        return "Your access to this case does not include adding or deleting evidence. " + _who_can(db, case_id)
    return None


def _person(db: Session, user_id) -> str:
    if user_id is None:
        return "Nobody is recorded as adding it"
    other = db.get(User, user_id)
    return f"{(other.name or other.email) if other else 'Someone else'} added it"


def file_refusal(db: Session, user: User, case_id: uuid.UUID, record: EvidenceFile) -> str | None:
    """Why ``user`` may not delete this file, in plain words, or None when they may."""
    if deletes_anything(db, user, case_id):
        return None
    reason = _member_refusal(db, user, case_id)
    if reason:
        return reason
    if record.created_by_id == user.id:
        return None
    return (f"You can delete only files you uploaded. {_person(db, record.created_by_id)}. "
            + _who_can(db, case_id))


def _tree(db: Session, folder_id: uuid.UUID) -> list[uuid.UUID]:
    out, pending = [], [folder_id]
    while pending:
        fid = pending.pop()
        out.append(fid)
        pending.extend(db.scalars(select(EvidenceFolder.id).where(EvidenceFolder.parent_id == fid)).all())
    return out


def _not_by(column, user_id):
    return or_(column.is_(None), column != user_id)


def folder_refusal(db: Session, user: User, case_id: uuid.UUID, folder: EvidenceFolder) -> str | None:
    """Why ``user`` may not delete this folder (with everything in it), in plain words, or None when they may."""
    if deletes_anything(db, user, case_id):
        return None
    reason = _member_refusal(db, user, case_id)
    if reason:
        return reason
    if folder.created_by_id != user.id:
        return (f"You can delete only folders you made. {_person(db, folder.created_by_id)}. "
                + _who_can(db, case_id))
    tree = _tree(db, folder.id)
    other_folders = db.scalar(
        select(EvidenceFolder.id.is_not(None)).where(EvidenceFolder.id.in_(tree[1:]),
                                                     _not_by(EvidenceFolder.created_by_id, user.id)).limit(1)
    ) if len(tree) > 1 else None
    other_files = db.scalars(
        select(EvidenceFile.id).where(EvidenceFile.folder_id.in_(tree), EvidenceFile.deleted_at.is_(None),
                                      _not_by(EvidenceFile.created_by_id, user.id))
    ).all()
    if not other_files and not other_folders:
        return None
    parts = []
    if other_files:
        n = len(other_files)
        parts.append(f"{n} file{'s' if n != 1 else ''}")
    if other_folders:
        parts.append("folders")
    return (f"You made this folder, but it holds {' and '.join(parts)} someone else added. Move them out first, or "
            + _who_can(db, case_id, lead="ask"))


def refusals_for_files(db: Session, user: User, case_id: uuid.UUID,
                       records: Iterable[EvidenceFile]) -> dict[str, str]:
    """{file id: reason} for each file ``user`` may not delete."""
    out = {}
    for record in records:
        reason = file_refusal(db, user, case_id, record)
        if reason:
            out[str(record.id)] = reason
    return out
