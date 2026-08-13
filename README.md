# Disk Wipe Certificate System

## 1. 프로젝트 개요

WDS(Windows Deployment Services)로 **Windows PE 환경**에서 부팅된 PC의 디스크 삭제(Wipe) 작업을 자동화하고, 완료 후 **PDF 인증서를 서버에 자동 저장**하는 시스템입니다.

- 클라이언트 PC는 WinPE로 부팅 → 디스크 정보 수집 → 3-Pass 보안 삭제 → 서버에 완료 보고
- 서버는 수신한 데이터로 PDF 인증서를 자동 생성·저장
- 데이터베이스 없이 동작하는 경량 구조 (파일 기반 저장)

---

## 2. 시스템 아키텍처

```
[클라이언트 PC — Windows PE]            [서버 — Windows Server + IIS]
┌──────────────────────────────┐         ┌─────────────────────────────┐
│ startnet.cmd (WinPE 자동실행) │         │ IIS + wfastcgi + Flask      │
│   ↓                          │         │                             │
│ start_wipe.exe               │         │ POST /api/create_certificate│
│   PC/Disk 정보 수집 (WMIC)    │         │   → PDF 생성                │
│   session.json 로컬 저장      │         │   → Certificates/ 저장      │
│   ↓                          │         └─────────────────────────────┘
│ Sdelete64.exe -p 3 -c W:     │                    ↑
│   3-Pass 보안 삭제            │         JSON POST  │
│   ↓                          │─────────────────────
│ end_wipe.exe                 │
│   session.json 읽기           │
│   서버에 완료 보고             │
│   session.json 삭제           │
└──────────────────────────────┘
```

---

## 3. 파일 구성

| 파일 | 역할 |
|------|------|
| `app.py` | Flask 서버 — PDF 인증서 생성 API |
| `start_wipe.py` | [클라이언트] PC/디스크 정보 수집 및 세션 저장 |
| `end_wipe.py` | [클라이언트] 서버에 완료 보고 및 PDF 생성 요청 |
| `startnet.cmd` | [클라이언트] WinPE 자동 실행 배치 파일 |
| `server.ini` | 클라이언트용 서버 URL 설정 파일 |
| `web.config` | IIS FastCGI 연동 설정 |
| `wfastcgi.py` | IIS ↔ Flask 브릿지 |
| `requirements.txt` | Python 의존성 (`Flask`, `reportlab`, `qrcode[pil]`) |
| `static/logo.png` | PDF 하단에 삽입되는 회사 로고 |
| `Certificates/` | 생성된 PDF 인증서 저장 디렉터리 (자동 생성) |

---

## 4. 서버 설치 방법 (Windows Server + IIS)

### 4.1. 사전 준비

- Windows Server 2019 / 2022
- IIS + CGI 기능 활성화
- Python 3.10 이상 설치
- WDS(Windows Deployment Services) 역할 설치 완료

### 4.2. Python 패키지 설치

```cmd
pip install -r requirements.txt
```

> 의존 패키지: `Flask`, `reportlab`

### 4.3. 한글 폰트 (선택)

Windows Server에는 **맑은 고딕** (`malgun.ttf`)이 기본 내장되어 있어 별도 설치 없이 한글 PDF가 생성됩니다.
나눔고딕을 사용하려면 `C:\Windows\Fonts\NanumGothic.ttf`를 설치하세요. (우선순위 1위로 자동 감지)

### 4.4. IIS 설정

1. **wfastcgi 등록**
   ```cmd
   wfastcgi-enable
   ```

2. **IIS 관리자**에서 사이트 추가:
   - 실제 경로: 프로젝트 폴더 경로
   - `web.config`에 Python 경로 및 `WSGI_HANDLER` 설정 확인

3. **Certificates 폴더 권한 부여**:
   - IIS 앱 풀 계정(`IIS AppPool\...`)에 쓰기 권한 추가

### 4.5. 서버 동작 확인

```cmd
curl http://localhost/health
```

정상 응답:
```json
{"font": "MalgunGothic", "status": "ok"}
```

---

## 5. 클라이언트 설정

### 5.1. server.ini 설정

```ini
[server]
url = http://192.168.10.10
```

> WDS 서버 IP로 변경하세요.

### 5.2. WinPE USB/WDS 배포 파일 목록

클라이언트 PE 환경에 포함해야 하는 파일:

```
start_wipe.exe   ← PyInstaller로 빌드된 실행 파일
end_wipe.exe     ← PyInstaller로 빌드된 실행 파일
server.ini       ← 서버 URL 설정
Sdelete64.exe    ← Microsoft Sysinternals (별도 다운로드 필요)
startnet.cmd     ← WinPE 자동 실행 스크립트
```

### 5.3. 클라이언트 빌드 (PyInstaller)

```cmd
pip install pyinstaller
pyinstaller --onefile start_wipe.py
pyinstaller --onefile end_wipe.py
```

---

## 6. API 명세

### `POST /api/create_certificate`

디스크 삭제 완료 데이터를 받아 PDF 인증서를 생성하고 서버에 저장합니다.

**Request Body (JSON)**

| 필드 | 필수 | 설명 |
|------|------|------|
| `pc_serial` | ✅ | PC BIOS 시리얼 번호 |
| `start_time` | ✅ | 작업 시작 시간 (ISO 8601) |
| `end_time` | ✅ | 작업 완료 시간 (ISO 8601) |
| `pc_manufacturer` | - | PC 제조사 |
| `pc_model` | - | PC 모델명 |
| `disk_model` | - | 디스크 모델명 |
| `disk_serial` | - | 디스크 시리얼 번호 |
| `wipe_method` | - | 삭제 방법 (기본값: `3 Passes DiskWipe`) |

**Response**

```json
{
  "status": "success",
  "message": "Certificate for SIM-TEST-001 created.",
  "path": "C:\\...\\Certificates\\2026\\07\\2026-07-16-12-17_OptiPlex 7090_SIM-TEST-001.pdf"
}
```

**저장 경로 규칙**

```
Certificates/
└── YYYY/
    └── MM/
        └── YYYY-MM-DD-HH-mm_<PC모델>_<PC시리얼>.pdf
```

---

### `GET /health`

서버 상태 및 폰트 등록 여부를 확인합니다.

```json
{"status": "ok", "font": "MalgunGothic"}
```

---

## 7. PDF 인증서 구성

| 섹션 | 내용 |
|------|------|
| 헤더 | Certificate of Data Erasure (데이터 삭제 증명서) |
| Certificate ID | `YYYYMMDD-<PC시리얼>` |
| Asset Information | PC 제조사 / 모델 / 시리얼 |
| Erasure Details | 삭제 방법 / 상태 (Success) / 검증 (Verified) |
| Disk Information | 디스크 모델 / 시리얼 / 시작시간 / 완료시간 / 소요시간 |
| Confirmation | 데이터 영구 삭제 확인 문구 (영문) |
| 서명란 | 부서명 + Authorized Signature |
| 하단 로고 | `static/logo.png` (없으면 회사명 텍스트) |

---

## 8. 워크플로우

```
클라이언트 PC 전원 ON
  → PXE/USB로 WinPE 부팅
  → startnet.cmd 자동 실행
      [1] WMIC로 Disk 0 감지
          → RAID 모드 감지 시: 경고 출력 후 30초 뒤 재부팅
          → AHCI 모드 확인 시: 작업 개시
      [2] start_wipe.exe
          - WMIC로 PC/디스크 정보 수집
          - session.json 로컬 저장
      [3] diskpart로 Disk 0 초기화 및 NTFS 포맷 (W: 드라이브)
      [4] Sdelete64.exe -p 3 -c W: (3-Pass 보안 삭제)
      [5] end_wipe.exe
          - session.json 읽기
          - POST /api/create_certificate 전송
          - session.json 삭제
      [6] 5분 후 자동 종료
```

---

## 9. 문제 해결

| 증상 | 원인 | 해결 |
|------|------|------|
| RAID 모드 경고 | BIOS SATA 모드 설정 문제 | BIOS에서 RAID → AHCI 변경 후 재부팅 |
| `server.ini` 파일 없음 오류 | 설정 파일 미포함 | `server.ini`를 실행 파일과 같은 경로에 배치 |
| PDF에 한글이 □□□로 표시 | 한글 폰트 미등록 | `malgun.ttf` 또는 `NanumGothic.ttf` 설치 확인 |
| `/health` 연결 거부 | IIS 미실행 또는 포트 차단 | IIS 서비스 상태 및 방화벽 규칙 확인 |
| Sdelete64 오류 | Sdelete64.exe 미포함 | Microsoft Sysinternals에서 다운로드 후 PE 환경에 포함 |