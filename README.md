# Diskwipe — NVMe 자동 소거 및 인증서 발급 시스템

PXE 네트워크 부팅 환경에서 대상 PC의 NVMe 디스크를 **NIST SP 800-88 Purge (`nvme sanitize`)** 기준으로 자동 소거하고, **영문 PDF 데이터 삭제 인증서**를 로컬(`Certificates/`)과 **AWS S3**에 동시 저장하는 자동화 시스템입니다.

---

## 주요 기능

- **UEFI Secure Boot 지원 초경량 PXE 부팅**: Microsoft 서명된 Ubuntu 24.04 공식 `shim` + `grub` + `vmlinuz`에 필수 도구(`nvme-cli`, `dmidecode`, `curl`, `jq`)와 드라이버만 담은 커스텀 `initrd.img`(약 100~150 MB)를 조합하여 Secure Boot를 유지하면서 10~15초 내 빠르게 부팅합니다.
- **NIST SP 800-88 Purge 자동 소거**: 부팅 직후 `/init`이 DHCP로 IP를 받아 `wipe.sh`를 자동 실행하여 NVMe Block Erase(`nvme sanitize -a 2`)를 수행하고, 미지원 시 Crypto Erase(`-a 4`)로 자동 전환합니다.
- **인증서 라이프사이클 관리**: 소거 시작 시 진행 중 인증서(`_wiping.pdf`, 주황 헤더)를 생성하고, 완료 시 최종 인증서(`.pdf`, 남색 헤더)를 발급한 뒤 `_wiping.pdf`를 로컬 및 S3에서 자동 삭제합니다.
- **이중 NIC 네트워크 격리**: 내부 작업망(`192.168.10.0/24`)에서만 DHCP/TFTP/HTTP(API)에 응답하고, 외부망 NIC로는 서버의 AWS S3 업로드만 수행합니다.
- **Docker 통합 배포**: `api`(Flask + Gunicorn), `web`(Caddy), `pxe`(dnsmasq) 3개 컨테이너로 구성됩니다.
- **레거시 Windows PE / IIS 지원**: 기존 Windows 환경용 클라이언트 및 IIS 설정 파일은 `windows/` 디렉터리에 별도 보관되어 있습니다.

---

## 시스템 아키텍처

```text
[대상 PC — 192.168.10.100~200]              [Ubuntu Docker 서버 — 192.168.10.10]
┌────────────────────────────────────┐      ┌────────────────────────────────────────┐
│ 1. UEFI Secure Boot PXE 부팅       │      │ pxe (dnsmasq, host network)            │
│    bootx64.efi(shim) → grubx64.efi │◄────►│   내부 NIC 전용 DHCP(67) + TFTP(69)    │
│    ↓                               │      ├────────────────────────────────────────┤
│ 2. 초경량 RAM 부팅 (~100~150 MB)   │      │ web (Caddy, 192.168.10.10:80)          │
│    서명 vmlinuz + 커스텀 initrd.img│◄────►│   /sanitize/ 정적 파일 배포            │
│    → /init → /tmp/wipe.sh 자동 실행│      │   / → api:80 리버스 프록시             │
│                                    │      ├────────────────────────────────────────┤
│ 3. wipe.sh 실행 흐름               │      │ api (Flask + gunicorn, :80)            │
│    ① dmidecode + nvme id-ctrl 수집 │      │   영문 PDF 생성 (ReportLab/Helvetica)  │
│    ② POST /api/start_certificate   │─────►│   → ./Certificates/YYYY/MM/*.pdf 저장  │
│    ③ nvme sanitize -a 2 (or -a 4)  │      │   → AWS S3 업로드 (S3_BUCKET 설정 시)  │
│    ④ 완료 폴링 (sanitize-log sstat)│      └────────────────────────────────────────┘
│    ⑤ POST /api/create_certificate  │                         │ (외부망 NIC)
│    ⑥ POST /api/delete_wiping_...   │                         ▼
│    ⑦ poweroff -f                   │                   [AWS S3 Bucket]
└────────────────────────────────────┘
```

---

## 디렉터리 및 파일 구조

| 경로 | 설명 |
|------|------|
| `app.py` | Flask 인증서 API 서버 — 영문 PDF 생성(ReportLab), `config.xml` 로드, AWS S3 업로드/삭제 |
| `Dockerfile` | `api` 컨테이너 이미지 정의 (`python:3.12-slim` + `gunicorn`) |
| `docker-compose.yml` | `api`, `web`, `pxe` 3개 서비스 통합 구성 |
| `requirements.txt` | Python 의존성 (`Flask`, `reportlab`, `boto3`) |
| `static/logo.png` | PDF 인증서 최하단에 삽입되는 회사 로고 이미지 |
| `Certificates/` | 생성된 PDF 인증서 저장 경로 (`YYYY/MM/...pdf`, `.gitignore` 대상) |
| `pxe/Dockerfile.dnsmasq` | `pxe` 컨테이너 이미지 정의 (`alpine:3.21` + `dnsmasq`) |
| `pxe/dnsmasq.conf` | 내부 작업망 NIC 전용 DHCP(`192.168.10.100~200`) + TFTP 설정 |
| `pxe/Caddyfile` | `/sanitize/` 부팅 이미지 배포 및 API 리버스 프록시 설정 (Caddy) |
| `pxe/build-initrd.sh` | Ubuntu 24.04 서명 부트로더·커널 복사 및 초경량 `initrd.img` 빌드 스크립트 |
| `pxe/tftpboot/grub/grub.cfg` | UEFI Secure Boot GRUB 메뉴 및 커널 부팅 파라미터 |
| `pxe/http/sanitize/wipe.sh` | 대상 PC 정보 수집, NVMe Sanitize 실행, API 보고 및 자동 종료 스크립트 (`jq` 기반) |
| `test_api.py` | Flask `test_client()` 기반 API·보안·설정·S3 단위 테스트 |
| `generate_test_pdfs.py` | 로컬 테스트용 Wiping/Completed 샘플 PDF 생성 스크립트 |
| `install.md` | 서버 설치(Docker / systemd) 및 클라이언트 부팅 이미지(Secure Boot PXE) 제작 가이드 |
| `install-linux.md` | 기존 Linux 설치 가이드 (참고용) |
| `checklist.md` | 서버 구축, 부팅 파일 배치, 실전 검증 체크리스트 |
| `windows/` | 레거시 Windows PE 클라이언트(`startnet.cmd`, `start_wipe.py`, `end_wipe.py`, `client_common.py`, `server.ini`) 및 IIS 설정(`web.config`, `wfastcgi.py`) |

---

## 사전 요구사항

### 서버 환경
- **OS**: Ubuntu Server 24.04 LTS 권장 (Docker Engine + Docker Compose v2)
- **네트워크**: 이중 NIC 구성 권장 (예: 내장 유선 LAN + 내장 WiFi)
  - 내부 작업망 NIC (유선 LAN, 예: `enp0s31f6`): 고정 IP `192.168.10.10/24` (게이트웨이·DNS 미설정)
  - 외부망 NIC (WiFi 또는 유선, 예: `wlp0s20f3`): 인터넷(AWS S3) 통신용 (`ufw`로 내부→외부 포워딩 차단, `dnsmasq`에서 `dhcp-option=3`/`6`으로 게이트웨이·DNS 미배포)
- **사전 생성 필요 파일** (Ubuntu 24.04 서버에서 `sudo ./pxe/build-initrd.sh` 1회 실행으로 자동 생성, [install.md](install.md) 참고):
  - `pxe/tftpboot/bootx64.efi`, `pxe/tftpboot/grubx64.efi` (Microsoft 서명 `shim` + `grub`)
  - `pxe/http/sanitize/vmlinuz` (Ubuntu 24.04 공식 서명 커널)
  - `pxe/http/sanitize/initrd.img` (초경량 커스텀 initramfs, 약 100~150 MB)

### 대상 PC (클라이언트)
- **BIOS/UEFI 설정**: Secure Boot `Enabled`, Storage/SATA Mode `AHCI / NVMe` (`RAID/VMD` 모드에서는 `/dev/nvme0` 미인식으로 안내 화면 표시 후 소거 중단), UEFI Network Stack (PXE IPv4) `Enabled`
- **메모리**: 최소 1 GB 이상 (초경량 `initrd.img` 약 100~150 MB만 RAM에 로드)
- **디스크**: 현재 `wipe.sh`는 첫 번째 NVMe 컨트롤러(`/dev/nvme0`)를 대상으로 동작

---

## 설정

### 1. 내부 작업망 NIC 설정 (`pxe/dnsmasq.conf`)
`ip -br a`로 `192.168.10.10`이 할당된 인터페이스명을 확인한 뒤 `pxe/dnsmasq.conf`의 `interface=` 값을 수정합니다.

```ini
interface=eth1
```

### 2. 회사명 / 부서명 설정 (`config.xml`, 선택)
프로젝트 루트에 `config.xml`을 생성하면 인증서에 반영됩니다. 파일이 없으면 기본값(`Coupang Fulfilment Service` / `Technical Support`)이 사용됩니다.

```xml
<?xml version='1.0' encoding='utf-8'?>
<config>
  <company>Your Company Name</company>
  <department>IT Security</department>
</config>
```

> **Docker 사용 시 참고**: 현재 `docker-compose.yml`의 `api` 서비스에는 `config.xml` 볼륨 마운트가 포함되어 있지 않습니다. Docker 환경에서 커스텀 `config.xml`을 적용하려면 `docker-compose.yml`의 `api.volumes`에 `- ./config.xml:/app/config.xml:ro`를 추가해야 합니다.

### 3. AWS S3 연동 (`.env`, 선택)
`docker-compose.yml`과 같은 경로에 `.env` 파일을 생성합니다. `S3_BUCKET`이 비어 있으면 로컬(`Certificates/`)에만 저장됩니다.

```ini
S3_BUCKET=your-bucket-name
S3_PREFIX=certificates
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
AWS_DEFAULT_REGION=ap-northeast-2
```

- `boto3`가 컨테이너 내부에서 직접 S3 API를 호출하므로 호스트에 AWS CLI를 설치할 필요가 없습니다.
- S3 업로드 실패 시 API 요청 자체는 실패시키지 않고(HTTP 200 유지) 경고 로그(`[S3] Warning: ...`)를 출력하므로 `docker compose logs api`로 업로드 성공 여부를 확인하세요.

---

## 빠른 시작 (Docker)

상세한 단계별 설치·클라이언트 이미지 제작 및 검증 절차는 [install.md](install.md)와 [checklist.md](checklist.md)를 참고하세요.

```bash
# 1. 컨테이너 빌드 및 실행
docker compose up -d --build

# 2. API 헬스체크
curl http://192.168.10.10/health
# 기대 응답: {"font":"Helvetica","status":"ok"}

# 3. 로그 확인
docker compose logs -f pxe api
```

---

## API 명세

모든 `POST` 요청은 `Content-Type: application/json` 본문을 받습니다.

| 엔드포인트 | 메서드 | 필수 필드 | 설명 |
|------------|--------|-----------|------|
| `/health` | `GET` | 없음 | 서버 상태 및 폰트 확인 (`{"status": "ok", "font": "Helvetica"}`) |
| `/api/start_certificate` | `POST` | `pc_serial`, `start_time` | 소거 시작 시 진행 중 PDF(`_wiping.pdf`) 생성 및 S3 업로드 |
| `/api/create_certificate` | `POST` | `pc_serial`, `start_time`, `end_time` | 소거 완료 시 최종 PDF 생성 및 S3 업로드 |
| `/api/delete_wiping_certificate` | `POST` | `pc_serial`, `start_time` | 진행 중 PDF(`_wiping.pdf`)를 로컬 및 S3에서 삭제 (파일이 없어도 `200` / `status: "not_found"` 반환) |

### 요청 JSON 예시 (`/api/create_certificate`)

```json
{
  "pc_manufacturer": "Dell Inc.",
  "pc_model": "Latitude 5440",
  "pc_serial": "ABC1234",
  "disk_model": "Samsung PM9B1 NVMe 512GB",
  "disk_serial": "S64XNE0R123456",
  "start_time": "2026-07-20T10:00:00+09:00",
  "end_time": "2026-07-20T10:03:15+09:00",
  "wipe_method": "NIST 800-88 Purge (NVMe Block Erase)"
}
```

- **선택 필드**: `pc_manufacturer`, `pc_model`, `disk_model`, `disk_serial`, `wipe_method` (생략 시 `N/A` 또는 `UnknownModel`로 처리)
- **에러 응답**: JSON 형식 오류, 필수 필드 누락, 잘못된 ISO 8601 타임스탬프는 `400`, 내부 처리 오류는 `500` 반환
- **저장 경로 규칙**: `Certificates/YYYY/MM/YYYY-MM-DD-HH-MM_<PC모델>_<PC시리얼>[_wiping].pdf`
  - 파일명에 경로 탐색 문자(`..`, `/`, `\`)나 특수문자가 포함되어도 `_safe_filename_part()`로 안전하게 치환되며, PDF 출력 시 XML 이스케이프가 적용됩니다.

---

## 테스트

```bash
# 단위 테스트 실행 (API 라이프사이클, 경로 탐색 방어, config.xml, S3 모킹)
python3 -m unittest test_api.py -v

# 샘플 Wiping / Completed PDF 직접 생성
python3 generate_test_pdfs.py
```

---

## 운영 시 주의사항

- **단일 NVMe 대상**: `pxe/http/sanitize/wipe.sh`는 `/dev/nvme0`만 소거합니다. 멀티 NVMe 또는 SATA SSD 장비는 별도 확장이 필요합니다.
- **인증서 타임스탬프 (UTC / BIOS RTC)**: 격리망의 초경량 RAM 부팅 환경은 외부 NTP가 없고 UTC 기준(`date -u`)으로 기록하므로, PDF에 기록되는 시작/종료 시각은 대상 PC의 BIOS RTC 및 UTC 기준이 됩니다.
- **레거시 Windows PE 모드**: `windows/` 디렉터리의 스크립트(`startnet.cmd`, `start_wipe.py`, `end_wipe.py`)는 Windows PE에서 `Sdelete64.exe -p 3 -c W:`를 수행하고 `server.ini`에 지정된 API 서버로 동일한 엔드포인트에 보고하는 구버전 워크플로우입니다.
