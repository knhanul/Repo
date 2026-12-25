"""누니 포탈(www.nuni.co.kr)이 프로그램 목록과 설치 파일을 읽어 가는 읽기 전용 API.

PORTAL_API_KEY 를 비우면 주소 자체가 없는 것처럼 404 로 답한다.
"""
from __future__ import annotations

import hmac
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from .audit import add_audit
from .config import settings
from .db import get_db
from .models import Project, Release, ReleaseFile
from .services.storage import StorageError, get_storage

MIN_KEY_LENGTH = 32


def require_portal_key(request: Request) -> None:
    key = settings.portal_api_key.strip()
    if len(key) < MIN_KEY_LENGTH:
        raise HTTPException(status_code=404)
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), key.encode()):
        raise HTTPException(status_code=403, detail="연결 키가 맞지 않습니다.")


router = APIRouter(prefix="/api/portal", dependencies=[Depends(require_portal_key)])


def _iso(value: datetime) -> str:
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


@router.get("/programs")
def programs(db: Session = Depends(get_db)):
    projects = db.scalars(
        select(Project)
        .where(Project.is_deleted.is_(False))
        .options(selectinload(Project.releases).selectinload(Release.files))
        .order_by(desc(Project.updated_at))
    ).all()
    return {
        "programs": [
            {
                "id": p.id,
                "name": p.name,
                "slug": p.slug,
                "description": p.description or "",
                "type": p.project_type or "OTHER",
                "platforms": p.platforms or [],
                "releases": [
                    {
                        "id": r.id,
                        "version": r.version,
                        "notes": r.release_notes or "",
                        "latest": bool(r.is_latest),
                        "prerelease": bool(r.is_prerelease),
                        "created_at": _iso(r.created_at),
                        "files": [
                            {"id": f.id, "name": f.original_filename, "size": f.file_size, "sha256": f.sha256, "primary": bool(f.is_primary_download)}
                            for f in sorted(r.files, key=lambda f: (not f.is_primary_download, f.original_filename))
                        ],
                    }
                    for r in sorted(p.releases, key=lambda r: r.created_at, reverse=True)
                ],
            }
            for p in projects
        ]
    }


@router.get("/files/{file_id}")
def download(file_id: int, db: Session = Depends(get_db)):
    rf = db.scalar(
        select(ReleaseFile)
        .join(ReleaseFile.release)
        .join(Release.project)
        .where(ReleaseFile.id == file_id, Project.is_deleted.is_(False))
    )
    if not rf:
        raise HTTPException(status_code=404, detail="파일을 찾을 수 없습니다.")
    try:
        data = get_storage().read_bytes(rf.storage_path)
    except StorageError as exc:
        raise HTTPException(status_code=502, detail="저장소에서 파일을 읽지 못했습니다.") from exc
    add_audit(db, None, "PORTAL_DOWNLOAD", rf.storage_path)
    db.commit()
    return Response(data, media_type="application/octet-stream", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(rf.original_filename)}"})
