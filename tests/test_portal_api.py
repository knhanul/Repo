import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import portal_api
from app.config import settings
from app.db import Base, get_db
from app.main import app
from app.models import AuditLog, Project, Release, ReleaseFile
from app.services.storage import LocalStorageProvider

KEY = "k" * 32
DATA = b"MZ installer"


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    storage = LocalStorageProvider(str(tmp_path))
    with Session(engine) as db:
        for name, deleted in (("Player", False), ("Old", True)):
            root = tmp_path / name
            root.mkdir()
            (root / "setup.exe").write_bytes(DATA)
            db.add(Project(name=name, slug=name.lower(), is_deleted=deleted, releases=[Release(version="1.2.0", is_latest=True, release_notes="메모", files=[
                ReleaseFile(original_filename="setup.exe", storage_path=f"{name}/setup.exe", file_size=len(DATA), file_type="installer", sha256=hashlib.sha256(DATA).hexdigest(), is_primary_download=True),
            ])]))
        db.commit()

    def override():
        with Session(engine) as db:
            yield db

    monkeypatch.setattr(settings, "portal_api_key", KEY)
    monkeypatch.setattr(portal_api, "get_storage", lambda: storage)
    app.dependency_overrides[get_db] = override
    c = TestClient(app)
    c.engine = engine
    yield c
    app.dependency_overrides.clear()


def auth(key=KEY):
    return {"Authorization": f"Bearer {key}"}


def test_closed_without_key(client, monkeypatch):
    for key in ("", "short"):
        monkeypatch.setattr(settings, "portal_api_key", key)
        assert client.get("/api/portal/programs", headers=auth(key)).status_code == 404


def test_rejects_wrong_key(client):
    for headers in ({}, auth("x" * 32), {"Authorization": KEY}, {"Authorization": "Bearer 한글".encode()}):
        assert client.get("/api/portal/programs", headers=headers).status_code == 403
        assert client.get("/api/portal/files/1", headers=headers).status_code == 403


def test_lists_active_programs_without_storage_paths(client):
    res = client.get("/api/portal/programs", headers=auth())
    assert res.status_code == 200
    [program] = res.json()["programs"]
    assert program["name"] == "Player"
    [release] = program["releases"]
    assert (release["version"], release["notes"], release["latest"]) == ("1.2.0", "메모", True)
    assert release["created_at"].endswith("+00:00")
    assert release["files"][0]["sha256"] == hashlib.sha256(DATA).hexdigest()
    assert "storage" not in res.text


def test_downloads_file_and_records_it(client):
    ids = {}
    with Session(client.engine) as db:
        for f in db.scalars(select(ReleaseFile)):
            ids[f.storage_path] = f.id
    res = client.get(f"/api/portal/files/{ids['Player/setup.exe']}", headers=auth())
    assert res.content == DATA
    assert client.get(f"/api/portal/files/{ids['Old/setup.exe']}", headers=auth()).status_code == 404
    with Session(client.engine) as db:
        assert [a.action for a in db.scalars(select(AuditLog))] == ["PORTAL_DOWNLOAD"]
