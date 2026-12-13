"""Photo routes answer 403/404 (not 500) for a case the user may not open or that does not exist."""
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.photos as photos
from postgres.session import get_db
from routers.users import get_current_db_user
from services.case_service import CaseAccessDenied, CaseNotFound


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(photos.router)
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_current_db_user] = lambda: object()
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("exc,code", [(CaseAccessDenied, 403), (CaseNotFound, 404)])
def test_every_photo_route_refuses_in_words(client, monkeypatch, exc, code):
    def refuse(**_kw):
        raise exc("no")

    monkeypatch.setattr(photos, "get_case_if_allowed", refuse)
    monkeypatch.setattr(photos, "check_case_access", refuse)
    case, f = uuid4(), uuid4()
    for method, url, kw in [("get", "/api/photos/places", {}), ("get", f"/api/photos/{f}", {}),
                            ("get", f"/api/photos/{f}/thumbnail", {}),
                            ("put", f"/api/photos/{f}/caption", {"json": {"caption": "x"}})]:
        r = getattr(client, method)(url, params={"case_id": str(case)}, **kw)
        assert r.status_code == code, (url, r.status_code)
