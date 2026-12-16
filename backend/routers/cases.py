"""
Cases Router - PostgreSQL-backed implementation.

Handles CRUD operations for investigation cases with permission-based access control.
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from postgres.models.case import Case
from postgres.models.enums import CaseMembershipRole, CaseStatus, GlobalRole
from postgres.models.user import User
from postgres.session import get_db
from routers.users import get_current_db_user
from services.case_service import (
    CaseAccessDenied,
    CaseNotFound,
    check_case_access,
    create_case,
    delete_case,
    list_cases_for_user,
    update_case,
    get_case_if_allowed,
    get_user_role_for_case,
    is_super_admin,
)
from services.deadline_service import get_next_deadline_for_cases
from services.processing_profile_service import (
    get_case_processing_config,
    get_processing_profile,
    normalize_instruction_list,
    normalize_special_entity_types,
    upsert_case_processing_config,
)

router = APIRouter(prefix="/api/cases", tags=["cases"])


# --- Pydantic Schemas ---


class CaseCreateRequest(BaseModel):
    """Request model for creating a case."""

    title: str
    description: str | None = None


class CaseUpdateRequest(BaseModel):
    """Request model for updating a case."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    status: CaseStatus | None = None

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Title must not be empty")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @model_validator(mode="after")
    def validate_patch(self):
        if not self.model_fields_set:
            raise ValueError("At least one metadata field is required")
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("Title must not be null")
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("Status must not be null")
        return self


class CaseResponse(BaseModel):
    """Response model for a single case."""

    id: UUID
    title: str
    description: str | None
    status: CaseStatus = CaseStatus.active
    created_by_user_id: UUID
    owner_user_id: UUID
    created_at: datetime
    updated_at: datetime
    # Enriched fields for display
    owner_name: str | None = None  # Display name of case owner
    user_role: str | None = None  # 'owner', 'editor', 'viewer', 'admin_access'
    is_owner: bool = False  # True ONLY if user is actual owner
    archived: bool = False
    # Deadline enrichment
    next_deadline_date: date | None = None
    next_deadline_name: str | None = None

    class Config:
        from_attributes = True


class CaseListResponse(BaseModel):
    """Response model for listing cases."""

    cases: list[CaseResponse]
    total: int


class SpecialEntityType(BaseModel):
    name: str
    description: str | None = None


class CaseProcessingProfileResponse(BaseModel):
    source_profile_name: str | None = None
    source_profile_exists: bool = False
    context_instructions: str | None = None
    mandatory_instructions: list[str] = []
    special_entity_types: list[SpecialEntityType] = []


class CaseProcessingProfileUpdateRequest(BaseModel):
    source_profile_name: str | None = None
    context_instructions: str | None = None
    mandatory_instructions: list[str] = []
    special_entity_types: list[SpecialEntityType] = []


# --- Routes ---


@router.post("", response_model=CaseResponse, status_code=status.HTTP_201_CREATED)
def create_new_case(
    request: CaseCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """
    Create a new case.

    Any authenticated user can create a case (except guests). The creator becomes
    the owner with full permissions.
    """
    # Guests cannot create cases
    if current_user.global_role == GlobalRole.guest:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Guests cannot create cases",
        )

    case = create_case(
        db=db,
        creator=current_user,
        title=request.title,
        description=request.description,
    )
    return case


@router.get("", response_model=CaseListResponse)
def list_cases(
    view_mode: str = Query("my_cases", description="'my_cases' or 'all_cases' (super admins only)"),
    include_archived: bool = Query(False, description="Include archived cases"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """
    List all cases accessible to the current user.

    Query params:
    - view_mode: 'my_cases' (default) shows only cases user is a member of.
                 'all_cases' shows all cases (super admins only).

    Response includes enriched fields:
    - owner_name: Display name of the case owner
    - user_role: 'owner', 'editor', 'viewer', or 'admin_access'
    - is_owner: True only if user is the actual owner (not synthetic admin access)
    """
    user_is_super_admin = is_super_admin(current_user)

    # Only super admins can use "all_cases" mode
    include_all = view_mode == "all_cases" and user_is_super_admin

    case_tuples = list_cases_for_user(db=db, user=current_user, include_all=include_all)
    if not include_archived:
        case_tuples = [
            (case, membership, owner)
            for case, membership, owner in case_tuples
            if not getattr(case, "archived", False)
        ]

    # Batch-fetch next deadlines for all cases
    case_ids = [case.id for case, _, _ in case_tuples]
    next_deadlines = get_next_deadline_for_cases(db, case_ids)

    # Build enriched response
    enriched_cases = []
    for case, membership, owner in case_tuples:
        user_role = get_user_role_for_case(membership, user_is_super_admin)
        is_actual_owner = (
            membership is not None
            and membership.membership_role.value == "owner"
        )

        deadline_info = next_deadlines.get(case.id)
        enriched_case = CaseResponse(
            id=case.id,
            title=case.title,
            description=case.description,
            status=case.status,
            created_by_user_id=case.created_by_user_id,
            owner_user_id=case.owner_user_id,
            created_at=case.created_at,
            updated_at=case.updated_at,
            owner_name=owner.name if owner else None,
            user_role=user_role,
            is_owner=is_actual_owner,
            archived=case.archived,
            next_deadline_date=deadline_info[0] if deadline_info else None,
            next_deadline_name=deadline_info[1] if deadline_info else None,
        )
        enriched_cases.append(enriched_case)

    return CaseListResponse(cases=enriched_cases, total=len(enriched_cases))


@router.get("/deleted")
def list_deleted(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """Deleted items: the deleted cases this person can restore (their own; every case for an admin). ``enabled``
    says whether Deleted items are switched on (config.DELETED_ITEMS_ENABLED); off, the list is empty and the app
    shows no Deleted items, Restore or retention wording."""
    from postgres.soft_delete import enabled
    from services.case_service import DELETED_RETENTION_DAYS, list_deleted_cases
    if not enabled():
        return dict(enabled=False, cases=[], retention_days=None)
    return dict(enabled=True, cases=list_deleted_cases(db, current_user), retention_days=DELETED_RETENTION_DAYS)


@router.get("/{case_id}", response_model=CaseResponse)
def get_case(
    case_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """
    Get a specific case by ID.

    Requires case.view permission. Response is enriched with the same
    fields as the list endpoint (owner_name, user_role, is_owner, next_deadline_*).
    """
    try:
        case, membership = check_case_access(
            db=db, case_id=case_id, user=current_user, required_permission=("case", "view")
        )
    except CaseNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Case not found",
        )
    except CaseAccessDenied:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied",
        )

    user_is_super_admin = is_super_admin(current_user)
    owner = db.query(User).filter(User.id == case.owner_user_id).first()
    is_actual_owner = (
        membership is not None and membership.membership_role.value == "owner"
    )
    deadline_info = get_next_deadline_for_cases(db, [case.id]).get(case.id)

    return CaseResponse(
        id=case.id,
        title=case.title,
        description=case.description,
        status=case.status,
        created_by_user_id=case.created_by_user_id,
        owner_user_id=case.owner_user_id,
        created_at=case.created_at,
        updated_at=case.updated_at,
        owner_name=owner.name if owner else None,
        user_role=get_user_role_for_case(membership, user_is_super_admin),
        is_owner=is_actual_owner,
        archived=case.archived,
        next_deadline_date=deadline_info[0] if deadline_info else None,
        next_deadline_name=deadline_info[1] if deadline_info else None,
    )


@router.patch("/{case_id}", response_model=CaseResponse)
def update_existing_case(
    case_id: UUID,
    request: CaseUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """
    Update a case's title, description, and/or workflow status.

    Requires case.edit permission.
    """
    try:
        case = update_case(
            db=db,
            case_id=case_id,
            user=current_user,
            **request.model_dump(exclude_unset=True),
        )
        return case
    except CaseNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Case not found",
        )
    except CaseAccessDenied:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied - case.edit permission required",
        )


@router.patch("/{case_id}/archive")
def archive_case(
    case_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """Archive a case so it is hidden from the default case list."""
    try:
        case, _ = check_case_access(
            db=db,
            case_id=case_id,
            user=current_user,
            required_permission=("case", "delete"),
        )
    except CaseNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    except CaseAccessDenied:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied - case.delete permission required",
        )

    case.archived = True
    db.commit()
    return {"message": "Case archived", "case_id": str(case_id)}


@router.patch("/{case_id}/unarchive")
def unarchive_case(
    case_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """Unarchive a case so it appears in the default case list again."""
    try:
        case, _ = check_case_access(
            db=db,
            case_id=case_id,
            user=current_user,
            required_permission=("case", "delete"),
        )
    except CaseNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    except CaseAccessDenied:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied - case.delete permission required",
        )

    case.archived = False
    db.commit()
    return {"message": "Case unarchived", "case_id": str(case_id)}


@router.get("/{case_id}/processing-profile", response_model=CaseProcessingProfileResponse)
def get_case_processing_profile(
    case_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    try:
        get_case_if_allowed(db=db, case_id=case_id, user=current_user)
    except CaseNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    except CaseAccessDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    config = get_case_processing_config(db, case_id)
    if config is None:
        return CaseProcessingProfileResponse()

    source_profile_exists = False
    if config.source_profile_name_snapshot:
        source_profile_exists = (
            get_processing_profile(db, config.source_profile_name_snapshot) is not None
        )

    return CaseProcessingProfileResponse(
        source_profile_name=config.source_profile_name_snapshot,
        source_profile_exists=source_profile_exists,
        context_instructions=config.context_instructions,
        mandatory_instructions=normalize_instruction_list(config.mandatory_instructions),
        special_entity_types=normalize_special_entity_types(config.special_entity_types),
    )


@router.put("/{case_id}/processing-profile", response_model=CaseProcessingProfileResponse)
def update_case_processing_profile(
    case_id: UUID,
    request: CaseProcessingProfileUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    try:
        check_case_access(db, case_id, current_user, required_permission=("case", "edit"))
    except CaseNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    except CaseAccessDenied:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied - case.edit permission required",
        )

    try:
        config = upsert_case_processing_config(
            db,
            case_id=case_id,
            source_profile_name=request.source_profile_name,
            context_instructions=request.context_instructions,
            mandatory_instructions=request.mandatory_instructions,
            special_entity_types=[item.model_dump() for item in request.special_entity_types],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    db.commit()
    db.refresh(config)

    return CaseProcessingProfileResponse(
        source_profile_name=config.source_profile_name_snapshot,
        source_profile_exists=bool(config.source_profile_name_snapshot),
        context_instructions=config.context_instructions,
        mandatory_instructions=normalize_instruction_list(config.mandatory_instructions),
        special_entity_types=normalize_special_entity_types(config.special_entity_types),
    )


@router.get("/{case_id}/delete-preview")
def preview_case_delete(
    case_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """What deleting this case removes (the counts the delete records) and, with Deleted items switched on, how long
    it can be restored (``restorable_days``; None when deletes are immediate)."""
    from postgres.soft_delete import enabled
    from services.case_service import DELETED_RETENTION_DAYS, _case_record_counts, check_case_access
    try:
        case, _ = check_case_access(db, case_id, current_user, required_permission=("case", "delete"))
    except CaseNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    except CaseAccessDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Access denied - case.delete permission required")
    return dict(case_id=str(case.id), title=case.title, holds=_case_record_counts(db, case_id),
                restorable_days=DELETED_RETENTION_DAYS if enabled() else None)


@router.delete("/{case_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_existing_case(
    case_id: UUID,
    confirm_title: str | None = Query(None, description="The case title, typed by the person deleting it "
                                                       "(required while Deleted items are switched on)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """
    Delete a case: at once (Deleted items off, the default), or into Deleted items, restorable by its owner or an
    admin for 30 days, then purged (switched on).

    Requires case.delete permission. A typed title (``confirm_title``), when given, must match exactly; with Deleted
    items switched on it is required (the app always sends it).
    """
    try:
        from services.case_service import check_case_access
        case, _ = check_case_access(db, case_id, current_user, required_permission=("case", "delete"))
        from postgres.soft_delete import enabled
        if (confirm_title is not None or enabled()) and (confirm_title or "").strip() != (case.title or "").strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Type the case title exactly to delete it")
        delete_case(db=db, case_id=case_id, user=current_user)
    except CaseNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Case not found",
        )
    except CaseAccessDenied:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied - case.delete permission required",
        )


@router.post("/{case_id}/restore", response_model=CaseResponse)
def restore_deleted_case(
    case_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """Bring a case back from Deleted items, exactly as it was (owner or admin; Deleted items switched on)."""
    from postgres.soft_delete import enabled
    from services.case_service import CaseNotDeleted, restore_case
    if not enabled():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deleted items are switched off")
    try:
        restore_case(db, case_id, current_user)
    except CaseNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    except CaseNotDeleted:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This case is not in Deleted items")
    except CaseAccessDenied as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    return get_case(case_id=case_id, db=db, current_user=current_user)


# --- Address lookup mode (services.address_lookup; Neil 2026-11-04) ---


class AddressLookupModeRequest(BaseModel):
    """'auto', 'flag', or null for the system default."""

    mode: str | None = None

    @field_validator("mode")
    @classmethod
    def _known_mode(cls, value: str | None) -> str | None:
        from services.address_lookup import MODES

        if value is not None and value not in MODES:
            raise ValueError("mode must be 'auto', 'flag' or null (the system default)")
        return value


def _address_lookup_state(case: Case) -> dict:
    from services.address_lookup import MODE_WORDS, default_mode
    from services.geo_rescan_service import no_lookup_reason
    from services.neo4j_service import neo4j_service

    default = default_mode()
    effective = case.address_lookup_mode or default
    try:
        waiting, _ = neo4j_service.addresses_waiting(str(case.id), limit=0)
    except Exception:
        waiting = None  # the graph is not answering; the setting still shows
    return {
        "mode": effective,
        "chosen": case.address_lookup_mode,
        "default_mode": default,
        "words": MODE_WORDS[effective],
        "waiting": waiting,
        # Set where no address can be looked up at all: the reason, in words (an installation that works offline).
        "unavailable": no_lookup_reason(),
    }


@router.get("/{case_id}/address-lookup")
def get_address_lookup_mode(
    case_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """The case's address lookup mode and how many addresses are waiting for a lookup."""
    try:
        case, _ = check_case_access(db, case_id, current_user, required_permission=("case", "view"))
    except CaseNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    except CaseAccessDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return _address_lookup_state(case)


@router.put("/{case_id}/address-lookup")
def set_address_lookup_mode(
    case_id: UUID,
    request: AddressLookupModeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """Set the case's address lookup mode. The case's owner (or an admin) only: switching to automatic sends the
    case's waiting addresses to the outside address service."""
    try:
        case, _ = check_case_access(db, case_id, current_user, required_permission=("case", "delete"))
    except CaseNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    except CaseAccessDenied:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the case's owner or an admin can change how addresses are looked up",
        )
    before = case.address_lookup_mode
    case.address_lookup_mode = request.mode
    db.commit()
    db.refresh(case)
    state = _address_lookup_state(case)
    from services.system_log_service import LogOrigin, LogType, system_log_service

    system_log_service.log(
        log_type=LogType.GRAPH_OPERATION,
        origin=LogOrigin.FRONTEND,
        action="Address Lookup Mode Changed",
        details={"case_id": str(case_id), "from": before, "to": request.mode, "in_force": state["mode"],
                 "waiting": state["waiting"]},
        user=current_user.email,
        success=True,
    )
    return state
