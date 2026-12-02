"""Who may delete an evidence folder or file (services/evidence_delete_rights.py), through the real routes' checks.

A collaborator who may add evidence deletes the folder they made and the files they uploaded; not someone else's,
not a folder holding someone else's files. A Guest account deletes nothing. An owner or super admin deletes anything.
Each refusal says why and who can do it. On the old code a collaborator's own folder was refused (evidence.delete,
owners only) and a Guest uploader could delete anyone's file (evidence.upload was enough)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from postgres.base import Base
from postgres.models.case import Case
from postgres.models.case_membership import CaseMembership
from postgres.models.enums import CaseMembershipRole, GlobalRole
from postgres.models.evidence import EvidenceFile, EvidenceFolder
from postgres.models.user import User
from postgres.permissions import EDITOR_PERMISSIONS, OWNER_PERMISSIONS, VIEWER_PERMISSIONS, clone_permissions


@pytest.fixture()
def world():
    engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[User.__table__, Case.__table__, CaseMembership.__table__,
                                             EvidenceFolder.__table__, EvidenceFile.__table__])
    db = Session(engine)

    def person(name, role=GlobalRole.user):
        u = User(email=f"{name}@example.invalid", name=name.title(), password_hash="x", global_role=role)
        db.add(u)
        db.flush()
        return u

    owner = person("olive")
    staff = person("sam")
    other = person("pat")
    guest = person("gina", GlobalRole.guest)
    viewer = person("vic")
    boss = person("ada", GlobalRole.super_admin)
    case = Case(title="Check case", created_by_user_id=owner.id, owner_user_id=owner.id)
    db.add(case)
    db.flush()
    for u, role, perms in ((owner, CaseMembershipRole.owner, OWNER_PERMISSIONS),
                           (staff, CaseMembershipRole.collaborator, EDITOR_PERMISSIONS),
                           (other, CaseMembershipRole.collaborator, EDITOR_PERMISSIONS),
                           (guest, CaseMembershipRole.collaborator, EDITOR_PERMISSIONS),
                           (viewer, CaseMembershipRole.collaborator, VIEWER_PERMISSIONS)):
        db.add(CaseMembership(case_id=case.id, user_id=u.id, membership_role=role,
                              permissions=clone_permissions(perms), added_by_user_id=owner.id))
    db.commit()
    people = dict(owner=owner, staff=staff, other=other, guest=guest, viewer=viewer, boss=boss)
    yield db, case, people
    db.close()
    engine.dispose()


def _folder(db, case, by, name="Accidental", parent=None):
    f = EvidenceFolder(case_id=case.id, name=name, created_by_id=by.id if by else None,
                       parent_id=parent.id if parent else None)
    db.add(f)
    db.flush()
    return f


def _file(db, case, by, folder=None, name="dup.pdf"):
    f = EvidenceFile(case_id=case.id, original_filename=name, stored_path="/nowhere/" + name, sha256="a" * 64,
                     status="processed", created_by_id=by.id if by else None, folder_id=folder.id if folder else None)
    db.add(f)
    db.flush()
    return f


def _folder_check(db, case, user, folder):
    from routers.evidence_folders import _check_folder_delete
    _check_folder_delete(db, str(case.id), str(folder.id), user)


def _file_check(db, user, record):
    from routers.evidence import _refuse_file_delete
    _refuse_file_delete(db, user, record)


def test_a_collaborator_deletes_the_empty_folder_they_made(world):
    db, case, p = world
    folder = _folder(db, case, p["staff"])
    _folder_check(db, case, p["staff"], folder)  # refused with 403 on the old code


def test_a_collaborator_deletes_their_own_folder_with_their_own_files_and_subfolders(world):
    db, case, p = world
    folder = _folder(db, case, p["staff"])
    sub = _folder(db, case, p["staff"], "inner", folder)
    _file(db, case, p["staff"], sub)
    _folder_check(db, case, p["staff"], folder)


def test_a_folder_someone_else_made_is_refused_with_who_made_it_and_who_can(world):
    db, case, p = world
    folder = _folder(db, case, p["other"])
    with pytest.raises(HTTPException) as e:
        _folder_check(db, case, p["staff"], folder)
    assert e.value.status_code == 403
    assert e.value.detail == ("You can delete only folders you made. Pat added it. "
                              "Ask the case owner, Olive, or a super admin to delete it.")


def test_own_folder_holding_another_persons_file_is_refused_until_it_is_moved_out(world):
    db, case, p = world
    folder = _folder(db, case, p["staff"])
    _file(db, case, p["other"], folder)
    with pytest.raises(HTTPException) as e:
        _folder_check(db, case, p["staff"], folder)
    assert e.value.detail == ("You made this folder, but it holds 1 file someone else added. Move them out first, "
                              "or ask the case owner, Olive, or a super admin to delete it.")


def test_a_guest_deletes_nothing_even_their_own(world):
    db, case, p = world
    folder = _folder(db, case, p["guest"])
    own = _file(db, case, p["guest"])
    for check in (lambda: _folder_check(db, case, p["guest"], folder), lambda: _file_check(db, p["guest"], own)):
        with pytest.raises(HTTPException) as e:
            check()
        assert e.value.status_code == 403
        assert e.value.detail.startswith("Guest accounts can add to a case but cannot delete from it.")


def test_a_view_only_member_is_refused_in_plain_words(world):
    db, case, p = world
    record = _file(db, case, p["owner"])
    with pytest.raises(HTTPException) as e:
        _file_check(db, p["viewer"], record)
    assert "does not include adding or deleting evidence" in e.value.detail
    assert "evidence.upload" not in e.value.detail


def test_a_collaborator_deletes_the_file_they_uploaded_but_not_anothers(world):
    db, case, p = world
    _file_check(db, p["staff"], _file(db, case, p["staff"]))
    theirs = _file(db, case, p["other"], name="theirs.pdf")
    with pytest.raises(HTTPException) as e:
        _file_check(db, p["staff"], theirs)  # allowed on the old code: any uploader deleted any file
    assert e.value.detail == ("You can delete only files you uploaded. Pat added it. "
                              "Ask the case owner, Olive, or a super admin to delete it.")


def test_a_file_with_no_recorded_uploader_is_for_the_owner(world):
    db, case, p = world
    record = _file(db, case, None)
    with pytest.raises(HTTPException) as e:
        _file_check(db, p["staff"], record)
    assert "Nobody is recorded as adding it." in e.value.detail
    _file_check(db, p["owner"], record)


def test_owner_and_super_admin_delete_anything(world):
    db, case, p = world
    folder = _folder(db, case, p["other"])
    _file(db, case, p["other"], folder)
    record = _file(db, case, p["guest"], name="g.pdf")
    for who in ("owner", "boss"):
        _folder_check(db, case, p[who], folder)
        _file_check(db, p[who], record)


def test_the_router_guard_lets_the_file_delete_route_decide():
    from types import SimpleNamespace
    from routers.evidence import _evidence_case_permission
    delete = SimpleNamespace(method="DELETE", path_params={"evidence_id": "x"})
    assert _evidence_case_permission(delete, {}) == ("case", "view")
    job_delete = SimpleNamespace(method="DELETE", path_params={"job_id": "j"})
    assert _evidence_case_permission(job_delete, {}) == ("evidence", "upload")
