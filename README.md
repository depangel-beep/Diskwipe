# Diskwipe — NVMe 자동 소거 및 인증서 발급 시스템

UEFI Secure Boot 환경에서 대상 PC의 NVMe 디스크를 **NIST SP 800-88 Purge (`nvme sanitize`)** 기준으로 자동 소거하고, **영문 PDF 데이터 삭제 인증서**를 로컬(`Certificates/`)과 **AWS S3**에 동시 저장하는 자동화 시스템입니다.

> **보안 리뷰용 아키텍처 다이어그램**: 시스템·네트워크 격리 구성도는 [architecture.pdf](architecture.pdf)를 참고하세요.

---

## 1. 주요 기능

- **UEFI Secure Boot 초경량 PXE 부팅 (~12초)**: Microsoft 서명된 Ubuntu 24.04 공식 `shim` + `grub` + 서명 커널(`vmlinuz`, 약 17 MB)에 필수 도구(`busybox`, `kmod`, `nvme-cli`, `dmidecode`, `curl`, `jq`)와 하드웨어 드라이버만 담은 초경량 `initrd.img`(약 29 MB)를 조합합니다. Secure Boot를 끄지 않고 부팅하며, 별도 ISO 없이 약 46 MB만 전송합니다.
- **NIST SP 800-88 Purge 자동 소거**: 부팅 직후 `/init`이 DHCP로 IP를 받아 `wipe.sh`를 자동 실행하고, NVMe Block Erase(`nvme sanitize -a 2`)를 수행합니다(미지원 드라이브는 Crypto Erase `-a 4`로 자동 전환). 512 GB NVMe 기준 약 4~10초 내 물리적 블록 소거를 완료하고 자동 종료(`poweroff -f`)합니다.
- **인증서 라이프사이클 및 감사 추적**: 소거 시작 시 진행 중 인증서(`_wiping.pdf`, 주황 헤더)를 생성하고, 완료 시 최종 인증서(`.pdf`, 남색 헤더)를 로컬 및 AWS S3에 저장한 뒤 `_wiping.pdf`를 양쪽에서 자동 삭제합니다.
- **메모리 안전 웹서버 + Docker 통합 배포**: C 기반 Nginx 대신 Go 기반 **`caddy:2-alpine`** (`web`), `Flask + Gunicorn` (`api`), `dnsmasq` (`pxe`) 3개 컨테이너로 구성되며, HTTP/API 모두 80 포트로 통일되어 있습니다.
- **이중 NIC 네트워크 격리**: 내부 유선 작업망(`192.168.10.0/24`)에서만 PXE/HTTP/API를 제공하고, 외부망 NIC(WiFi 또는 별도 유선)로는 서버의 AWS S3 HTTPS 업로드만 수행합니다.

---

## 2. 시스템 아키텍처

상세 다이어그램은 [architecture.pdf](architecture.pdf)에 포함되어 있습니다.

```text
[대상 PC — 192.168.10.100~200]              [Ubuntu 24.04 Docker 서버 — 192.168.10.10]
  (게이트웨이 없음 / DNS 없음 / 외부 차단)      ┌────────────────────────────────────────┐
┌────────────────────────────────────┐      │ pxe (dnsmasq, host network)            │
│ 1. UEFI Secure Boot PXE 부팅       │◄────►│   내부 유선 NIC 전용 DHCP(67)/TFTP(69) │
│    bootx64.efi(shim) → grubx64.efi │      │   port=0 / dhcp-option=3,6 (GW·DNS X)  │
│    ↓                               │      ├────────────────────────────────────────┤
│ 2. 초경량 RAM 부팅 (~46 MB, ~12초) │◄────►│ web (caddy:2-alpine, 192.168.10.10:80) │
│    vmlinuz(17MB) + initrd.img(29MB)│      │   auto_https off / admin off           │
│    → /init → /tmp/wipe.sh 자동 실행│      │   /sanitize/* 정적 배포, / → api:80    │
│                                    │      ├────────────────────────────────────────┤
│ 3. wipe.sh 실행 흐름               │      │ api (Flask + gunicorn, :80)            │
│    ① dmidecode + nvme id-ctrl 수집 │      │   영문 PDF 생성 (ReportLab/Helvetica)  │
│    ② POST /api/start_certificate   │─────►│   → ./Certificates/YYYY/MM/*.pdf 저장  │
│    ③ nvme sanitize -a 2 (or -a 4)  │      │   → AWS S3 업로드 (boto3, TLS 443)     │
│    ④ 완료 폴링 (sanitize-log sstat)│      └───────────────────┬────────────────────┘
│    ⑤ POST /api/create_certificate  │                          │ [ufw route deny: 유선 ✕ 외부]
│    ⑥ POST /api/delete_wiping_...   │                          ▼ (외부망 NIC — HTTPS 443 Outbound)
│    ⑦ poweroff -f                   │                 [AWS S3 Bucket (Private)]
└────────────────────────────────────┘                 Block Public Access / SSE-S3
```

---

## 3. 보안 아키텍처 및 통제 항목 (Security Review)

| 보안 영역 | 적용 통제 내용 |
|-----------|----------------|
| **네트워크 격리** | • 이중 NIC 물리/논리 분리: 내부 유선 작업망(`192.168.10.0/24`, 게이트웨이·DNS 미설정) vs 외부망(WiFi/WAN)<br>• `dnsmasq` `interface=<유선NIC>` + `bind-interfaces`로 외부망 DHCP/TFTP 유출 원천 차단<br>• `dhcp-option=3` / `dhcp-option=6` 빈 값 설정으로 대상 PC에 기본 게이트웨이·DNS 미배포<br>• `ufw allow in on <유선NIC>` (67/udp, 69/udp, 80/tcp) 및 `ufw route deny in on <유선NIC> out on <외부NIC>`로 대상 PC의 외부망 통과 차단<br>• Caddy를 `192.168.10.10:80` 단일 내부 IP에만 바인딩하여 외부망 포트 노출 없음 |
| **부팅 무결성** | • 대상 PC의 **UEFI Secure Boot를 `Enabled` 상태로 유지**<br>• Microsoft 서명 `shimx64.efi.signed` → `grubnetx64.efi.signed` → Ubuntu 공식 서명 `vmlinuz` 체인 검증 |
| **데이터 소거 표준** | • **NIST SP 800-88 Purge** 준수: `nvme sanitize -a 2` (Block Erase) 우선 실행, 미지원 시 `-a 4` (Crypto Erase)<br>• BIOS Storage 모드가 RAID/VMD여서 `/dev/nvme0` 미인식 시 안전 중단 및 안내 화면 표시 |
| **웹/애플리케이션 보안** | • 메모리 안전한 Go 기반 **`caddy:2-alpine`** 사용 (`admin off`, `auto_https off`)<br>• API 입력값 검증: ISO 8601 타임스탬프 검증, `_safe_filename_part()` 경로 탐색(`..`, `/`, `\`) 방어, ReportLab `xml.sax.saxutils.escape()` 적용 |
| **클라우드 및 자격증명** | • S3 버킷 **모든 퍼블릭 액세스 차단(Block Public Access)** + **SSE-S3 기본 암호화** 적용<br>• IAM 최소 권한 원칙: 단일 버킷(`arn:aws:s3:::<버킷>/*`)에 `s3:PutObject`, `s3:DeleteObject`만 허용<br>• **평문 `.env` 미사용**: S3 자격증명을 `Fernet`(AES-128-CBC + HMAC-SHA256)으로 암호화(`secrets/s3.enc`)하고 마스터 키는 호스트 `/etc/diskwipe/master.key`(`chmod 600`)에 분리 보관 → 컨테이너 내 메모리에서만 복호화 (`s3_vault.py` 단일 추상화로 추후 사내 HashiCorp Vault 연동 용이) |
| **감사 추적 (Audit)** | • 소거 시작(`_wiping.pdf`) → 완료(최종 `.pdf`) → 진행 중 파일 삭제의 전체 라이프사이클 기록<br>• 인증서에 PC 제조사/모델/시리얼, 디스크 모델/시리얼, 소거 방식, 시작/종료/소요시간, 담당 팀 및 서명란 기재 |

---

## 4. 디렉터리 및 파일 구조

| 경로 | 설명 |
|------|------|
| `app.py` | Flask 인증서 API 서버 (포트 80) — 영문 PDF 생성(ReportLab), `config.xml` 로드, 암호화 볼트 복호화 후 AWS S3 업로드/삭제 |
| `s3_vault.py` | S3 자격증명 암호화 저장·메모리 복호화 모듈 (`Fernet` AES-128-CBC + HMAC-SHA256, 추후 Vault 교체 인터페이스) |
| `Dockerfile` | `api` 컨테이너 이미지 (`python:3.12-slim` + `gunicorn`, 포트 80) |
| `docker-compose.yml` | `api`, `web`(Caddy), `pxe`(dnsmasq) 3개 서비스 통합 구성 |
| `requirements.txt` | Python 의존성 (`Flask`, `reportlab`, `boto3`, `cryptography`) |
| `config.xml` | 인증서 회사명(`company`)·부서명(`department`) 설정 (`docker-compose.yml` 읽기 전용 마운트) |
| `static/logo.png` | PDF 인증서 최하단에 삽입되는 회사 로고 이미지 |
| `Certificates/` | 생성된 PDF 인증서 저장 경로 (`YYYY/MM/...pdf`, `.gitignore` 대상) |
| `pxe/Dockerfile.dnsmasq` | `pxe` 컨테이너 이미지 (`alpine:3.21` + `dnsmasq`) |
| `pxe/dnsmasq.conf` | 내부 유선 NIC 전용 DHCP(`192.168.10.100~200`) + TFTP 설정 (`port=0`, `dhcp-option=3,6`) |
| `pxe/Caddyfile` | `/sanitize/*` 정적 파일 배포 및 `/` → `api:80` 리버스 프록시 (`auto_https off`, `admin off`) |
| `pxe/build-initrd.sh` | Ubuntu 24.04 서명 부트로더·커널 복사 및 초경량 `initrd.img` 빌드(`gzip -9` + `chroot` 자가 검증) |
| `pxe/tftpboot/grub/grub.cfg` | UEFI Secure Boot GRUB 메뉴 (`vmlinuz` + `initrd.img`, `rdinit=/init`) |
| `pxe/http/sanitize/wipe.sh` | 대상 PC 정보 수집, NVMe Sanitize 실행, `nvme-cli` v2.11+ 호환 상태 폴링, API 보고 및 자동 종료 |
| `architecture.pdf` | 보안 리뷰용 시스템·네트워크 격리 아키텍처 다이어그램 PDF (1페이지) |
| `install.md`, `install.sh` | 서버 설치 및 초경량 클라이언트 이미지 제작 가이드 및 설치 스크립트 |
| `checklist.md` | 구축·보안·실전 검증 체크리스트 |
| `test_api.py`, `generate_test_pdfs.py` | API·보안·설정·S3 단위 테스트 및 샘플 PDF 생성 스크립트 |

---

## 5. 사전 요구사항

### 서버 환경
- **OS**: Ubuntu Server 24.04 LTS (`minimized` 최소 설치 지원) + Docker Engine / Docker Compose v2
- **네트워크**: 이중 NIC 구성 (예: Dell Latitude 5520 내장 유선 LAN `enp0s31f6` + 내장 WiFi `wlp2s0`)
  - 내부 유선 NIC: 고정 IP `192.168.10.10/24` (게이트웨이·DNS 미설정, `optional: true`)
  - 외부망 NIC(WiFi/유선): 인터넷(AWS S3) 통신용
- **사전 생성 파일** (Ubuntu 서버에서 `sudo ./pxe/build-initrd.sh` 1회 실행으로 자동 생성):
  - `pxe/tftpboot/bootx64.efi`, `pxe/tftpboot/grubx64.efi`
  - `pxe/http/sanitize/vmlinuz` (~17 MB), `pxe/http/sanitize/initrd.img` (~29 MB)

### 대상 PC (클라이언트)
- **BIOS/UEFI 설정**:
  - **Secure Boot**: `Enabled` 유지
  - **Microsoft 3rd-Party UEFI CA**: 최신 Secured-core PC(HP / Lenovo / 일부 Dell)는 출고 시 꺼져 있으므로 활성화 필요
    - HP: `Secure Boot Key Management` → `Enable MS UEFI CA key` 체크
    - Lenovo: `Security` → `Secure Boot` → `Allow Microsoft 3rd Party UEFI CA` Enabled
    - Dell: `Secure Boot` → `Enable Microsoft UEFI CA` Enabled
  - **Storage / SATA Mode**: `AHCI / NVMe` (`RAID/VMD` 모드에서는 `/dev/nvme0` 미인식으로 안내 화면 표시 후 안전 중단)
  - **UEFI Network Stack (PXE IPv4)**: `Enabled`
- **메모리**: 최소 1 GB 이상 (초경량 `initrd.img` 약 29 MB만 RAM에 로드)
- **디스크**: 첫 번째 NVMe 컨트롤러(`/dev/nvme0`) 대상

---

## 6. 빠른 시작 (Docker)

상세 설치 및 검증 절차는 [install.md](install.md)와 [checklist.md](checklist.md)를 참고하세요.

```bash
# 원클릭 자동 설치 (유선 NIC 자동 감지, config.xml, S3 암호화 볼트, PXE 빌드, Docker 기동)
sudo apt update && sudo apt install -y git wpasupplicant net-tools
sudo git clone https://github.com/depangel-beep/Diskwipe.git /opt/diskwipe
sudo chown -R "$USER:$USER" /opt/diskwipe
cd /opt/diskwipe && sudo ./install.sh
```

---

## 7. API 명세

모든 `POST` 요청은 `Content-Type: application/json` 본문을 받습니다.

| 엔드포인트 | 메서드 | 필수 필드 | 설명 |
|------------|--------|-----------|------|
| `/health` | `GET` | 없음 | 서버 상태 및 폰트 확인 (`{"status": "ok", "font": "Helvetica"}`) |
| `/api/start_certificate` | `POST` | `pc_serial`, `start_time` | 소거 시작 시 진행 중 PDF(`_wiping.pdf`) 생성 및 S3 업로드 |
| `/api/create_certificate` | `POST` | `pc_serial`, `start_time`, `end_time` | 소거 완료 시 최종 PDF 생성 및 S3 업로드 |
| `/api/delete_wiping_certificate` | `POST` | `pc_serial`, `start_time` | 진행 중 PDF(`_wiping.pdf`)를 로컬 및 S3에서 삭제 (`not_found`도 `200` 반환) |

- **선택 필드**: `pc_manufacturer`, `pc_model`, `disk_model`, `disk_serial`, `wipe_method`
- **저장 경로 규칙**: `Certificates/YYYY/MM/YYYY-MM-DD-HH-MM_<PC모델>_<PC시리얼>[_wiping].pdf` (모델명 공백은 `_`로 자동 치환, 예: `2026-12-30-10-38_HP_EliteBook_660_16_inch_G11_Notebook_PC_5CD5328YXB.pdf`)
- **단위 테스트**: `python3 -m unittest test_api.py -v`
