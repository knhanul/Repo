# NUNI Repository 운영 기술구조

## 1. 전체 구성

```text
사용자
  ↓ HTTPS
https://repo.nuni.co.kr
  ↓
Nginx
  ↓ reverse proxy
127.0.0.1:8090
  ↓
Docker Compose
  ├─ app : FastAPI + Uvicorn
  └─ db  : PostgreSQL 16
          └─ Project / Release / Resource / User / Audit metadata

app
  ↓ HTTP WebDAV Digest
WireGuard
  ↓
NAS 192.168.0.250
  ↓
/dav/VOL1/Repo
```

## 2. 애플리케이션 서버

- **Framework**: FastAPI
- **Application Server**: Uvicorn
- **Reverse Proxy**: Nginx
- **External Protocol**: HTTPS
- **Internal Binding**: `127.0.0.1:8090`
- **Container Runtime**: Docker Compose

Nginx가 외부 HTTPS 요청을 받아 내부 Docker 애플리케이션으로 전달합니다.

## 3. 데이터베이스

- **Database**: PostgreSQL 16
- **저장 데이터**:
  - Project 기본 정보 및 유형/플랫폼
  - Stable Storage Slug
  - Release / ReleaseFile metadata
  - ProjectResource metadata
  - User / 권한
  - Audit Log
  - Soft Delete / Trash metadata

실제 파일 본문은 PostgreSQL에 저장하지 않고 Storage 계층에서 관리합니다.

## 4. 파일 저장소

애플리케이션은 `StorageProvider` abstraction을 사용합니다.

```text
Local Storage
WebDAV Storage
```

운영환경에서는 WebDAV Storage를 사용합니다.

```text
STORAGE_TYPE=webdav
WEBDAV_URL=http://<NAS-WIREGUARD-IP>/dav/VOL1/Repo
```

프로젝트 관리 파일 구조:

```text
프로젝트/<project-slug>/
├─ releases/
│  └─ <version>/
├─ resources/
│  ├─ help/
│  ├─ report/
│  ├─ sample/
│  ├─ document/
│  └─ other/
├─ README.md
└─ icon.*
```

## 5. WebDAV 및 네트워크

- WebDAV 인증: HTTP Digest Authentication
- NAS 연결망: WireGuard
- NAS 주소: `192.168.0.250`
- WebDAV 응답: `PROPFIND 207` 확인
- 한글/공백 경로:
  - 애플리케이션 내부에서는 Unicode path 사용
  - 실제 HTTP 요청 시 path를 한 번만 URL encode

운영 애플리케이션이 NAS에 직접 파일시스템 mount하지 않고 WebDAV를 통해 접근합니다.

## 6. 프로젝트와 파일의 책임 분리

```text
Project 화면
├─ Project 정보
├─ Release
├─ ProjectResource
├─ README
├─ Git / Website
└─ Project Delete / Restore

파일 화면
└─ 일반 NAS 파일 탐색
```

프로젝트 관리 root는 Managed Resource로 판단합니다.

```text
프로젝트/<project-slug>/...
```

Managed Resource는 파일 메뉴에서 다음 작업이 제한됩니다.

```text
조회        허용
다운로드    허용

업로드      차단
새 폴더     차단
이름 변경   차단
이동        차단
삭제        차단
```

## 7. 삭제 및 Trash

Project와 ProjectResource는 즉시 영구 삭제하지 않고 Trash로 이동한 뒤 metadata를 변경합니다.

```text
Project Root
  ↓ Storage MOVE
_trash/projects/<project-id>-<slug>-<timestamp>/
```

Project metadata:

```text
is_deleted
deleted_at
deleted_by_id
trash_path
```

DB commit이 실패하면 Storage MOVE를 원래 위치로 rollback합니다.

## 8. 운영 배포 구성

운영 배포 시 일반적인 흐름:

```text
1. 애플리케이션 ZIP 생성
2. 서버의 임시 경로로 업로드
3. 운영 배포 경로에 압축 해제
4. Docker Compose image/build 갱신
5. 애플리케이션 startup 및 DB compatibility migration 확인
6. Nginx를 통한 HTTPS 접속 확인
7. WebDAV/NAS 연결 확인
```

운영 배포 전 확인 항목:

```text
DATABASE_URL
WEBDAV_URL
WEBDAV_USERNAME
WEBDAV_PASSWORD
SECRET_KEY
APP_ENV=production
```

운영 `.env`, DB, NAS 파일은 Git에 커밋하지 않습니다.

## 9. 운영 점검 항목

```text
HTTPS 접속
로그인
프로젝트 목록
기존 Project 상세
Latest Release 다운로드
ProjectResource 다운로드
한글 파일명 조회/다운로드
일반 NAS 파일 관리
Managed Project 파일 변경 차단
Project Delete / Restore
WebDAV 연결
PostgreSQL 연결
Audit Log 기록
```

운영 서버, 운영 DB, NAS 파일 변경은 배포 승인 후 별도로 수행합니다.
