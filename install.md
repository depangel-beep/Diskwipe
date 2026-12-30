# Diskwipe 설치 및 클라이언트 이미지 제작 가이드

이 문서는 **Diskwipe 서버 설치 방법**과 **클라이언트 부팅 이미지 제작 및 배치 방법**을 다룹니다.  
아키텍처 다이어그램은 [architecture.pdf](architecture.pdf), 구축 완료 후 단계별 점검은 [checklist.md](checklist.md)를 참고하세요.

---

## 목차

1. [서버 설치 (방식 A: Ubuntu 24.04 + Docker 통합 설치 — 권장)](#1-서버-설치-방식-a-ubuntu-2404--docker-통합-설치--권장)
2. [서버 설치 (방식 B: API 서버 단독 설치 — systemd)](#2-서버-설치-방식-b-api-서버-단독-설치--systemd)
3. [클라이언트 이미지 제작 (Ubuntu 24.04 초경량 Secure Boot PXE)](#3-클라이언트-이미지-제작-ubuntu-2404-초경량-secure-boot-pxe)
4. [서버 IP를 `192.168.10.10`이 아닌 값으로 변경할 때](#4-서버-ip를-1921681010이-아닌-값으로-변경할-때)

---

## 1. 서버 설치 (방식 A: Ubuntu 24.04 + Docker 통합 설치 — 권장)

`api`(Flask + Gunicorn), `web`(Caddy), `pxe`(dnsmasq DHCP/TFTP) 3개 컨테이너를 한 번에 띄우는 표준 구성입니다.

### ⚡ 원클릭 자동 설치 (권장)
Ubuntu 24.04 서버에 저장소를 받은 뒤 `install.sh`를 실행하면 아래 과정이 대화형으로 한 번에 완료됩니다.

- **유선 LAN / WiFi 자동 감지**: 물리 유선 NIC가 1개면 입력 없이 `192.168.10.10/24` 고정 IP(`ignore-carrier: true`) 및 `pxe/dnsmasq.conf`에 자동 반영
- **WiFi Netplan 자동 설정**: SSID / 비밀번호(복수 등록 가능)를 입력받아 `/etc/netplan/01-diskwipe.yaml`에 자동 반영 및 연결
- **인증서 회사 / 부서 설정**: `Company` / `Department`를 입력받아 `config.xml` 자동 생성 (`docker-compose.yml`에 마운트되어 컨테이너에 즉시 반영)
- **AWS S3 암호화 저장 (Vault 방식)**: 사용 여부(`y/N`) 선택 시 `S3_BUCKET`, `S3_PREFIX`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`을 입력받아 평문 `.env` 대신 **`secrets/s3.enc`**(`Fernet` AES-128-CBC + HMAC-SHA256)로 암호화 저장하고, 마스터 키는 `/etc/diskwipe/master.key`(`chmod 600`)에 분리 보관 후 S3 Put/Delete 자동 검증
- **방화벽 · Docker · PXE 이미지 빌드 · 기동**: UFW 격리 규칙, Docker 설치, `build-initrd.sh` 빌드, `docker compose up -d --build` 및 헬스체크까지 자동 수행

```bash
sudo apt update && sudo apt install -y git
sudo git clone https://github.com/depangel-beep/Diskwipe.git /opt/diskwipe
sudo chown -R "$USER:$USER" /opt/diskwipe
cd /opt/diskwipe
sudo ./install.sh
```

> 아래 1.1~1.4절은 수동 설치하거나 개별 설정을 직접 변경할 때 참고하세요.

### 1.1 OS 및 네트워크 설정 (유선 LAN + WiFi / 이중 NIC)
- **권장 OS**: Ubuntu Server 24.04 LTS (`Ubuntu Server (minimized)` 최소 설치 가능, 테스트 서버 예: Dell Latitude 5520 내장 유선 LAN + 내장 WiFi)
  - 최소 설치 시 설치 마법사에서 **내장 WiFi 연결** 및 **Install OpenSSH server** 체크 권장
  - 최초 부팅 후 기본 패키지 설치:
    ```bash
    sudo apt update
    sudo apt install -y git curl ufw wpasupplicant linux-modules-extra-$(uname -r)
    ```
- **내부 작업망 NIC (유선 LAN)**: 작업용 스위치 또는 테스트 PC와 직결(기가비트 Auto-MDIX 지원), 고정 IP `192.168.10.10/24` 할당 (**게이트웨이·DNS 미설정**)
- **외부망 NIC (내장 WiFi 또는 별도 유선)**: 인터넷 및 AWS S3 업로드 통신용

1. 유선 LAN / WiFi 인터페이스명 확인:
   ```bash
   ip -br a
   # 예시: 유선 LAN = enp0s31f6, 내장 WiFi = wlp2s0 (또는 wlp0s20f3)
   ```
2. Netplan 고정 IP 및 WiFi 설정 예시 (`/etc/netplan/01-diskwipe.yaml`, 복수 SSID 등록 가능):
   > 최소 설치(`minimized`)에서 `nano`/`vim`이 없다면 `sudo tee /etc/netplan/01-diskwipe.yaml > /dev/null << 'EOF'`로 바로 작성할 수 있습니다.
   ```yaml
   network:
     version: 2
     ethernets:
       enp0s31f6:                # 실제 유선 LAN 이름으로 변경
         dhcp4: no
         addresses:
           - 192.168.10.10/24
         optional: true          # 케이블 미연결 시 부팅 지연 방지
         ignore-carrier: true    # 케이블 미연결 시에도 고정 IP 유지 (80 포트 바인딩)
     wifis:
       wlp2s0:                   # ip -br a 로 확인한 실제 내장 WiFi 이름으로 변경
         dhcp4: yes
         optional: true
         access-points:
           "회사_와이파이_SSID":
             password: "비밀번호"
           "보조_와이파이_SSID":
             password: "비밀번호"
   ```
   ```bash
   sudo chmod 600 /etc/netplan/01-diskwipe.yaml
   sudo rfkill unblock wifi
   sudo netplan apply
   ```
   > 노트북을 테스트 서버로 쓰는 경우 `/etc/systemd/logind.conf`에서 `HandleLidSwitch=ignore` 설정 후 `sudo systemctl restart systemd-logind` 하면 덮개를 닫아도 절전되지 않습니다.
3. 내부 작업망 → 외부망 포워딩 차단 (`ufw` 활성화 상태에서 Docker 컨테이너의 S3 통신을 위해 `net.ipv4.ip_forward`는 Docker 기본값 `1`을 유지하고, 작업 PC의 외부망 통과만 차단):
   ```bash
   sudo ufw route deny in on <유선NIC> out on <외부NIC>
   ```
4. 호스트 포트 충돌 확인 (`67/udp`, `69/udp`, `80/tcp`를 사용하는 호스트 `caddy`/`nginx`/`dnsmasq`가 있다면 중지):
   ```bash
   sudo ss -tulnp | grep -E ':(67|69|80)\b'
   ```
5. 방화벽(`ufw`)을 내부 유선 NIC에만 허용 (`<유선NIC>`를 실제 이름 예: `enp0s31f6`으로 변경):
   ```bash
   sudo ufw allow in on <유선NIC> to any port 67 proto udp   # DHCP
   sudo ufw allow in on <유선NIC> to any port 69 proto udp   # TFTP
   sudo ufw allow in on <유선NIC> to any port 80 proto tcp   # HTTP (API + 부팅 이미지)
   ```

### 1.2 Docker Engine 및 Docker Compose 설치
```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
# 재로그인 후 확인
docker compose version
```

### 1.3 프로젝트 배치 및 설정
```bash
sudo git clone https://github.com/depangel-beep/Diskwipe.git /opt/diskwipe
sudo chown -R "$USER:$USER" /opt/diskwipe
cd /opt/diskwipe
```

1. **내부 NIC 지정 (`pxe/dnsmasq.conf`)**:
   `interface=eth1`을 `ip -br a`로 확인한 실제 내부 작업망 NIC 이름으로 수정합니다. (외부망으로 DHCP가 새어나가지 않도록 반드시 지정)

2. **회사명 / 부서명 설정 (`config.xml`, 선택)**:
   생략 시 기본값(`Coupang Fulfilment Service` / `Technical Support`)이 사용됩니다.
   ```xml
   <?xml version='1.0' encoding='utf-8'?>
   <config>
     <company>Your Company Name</company>
     <department>Technical Support</department>
   </config>
   ```
   > `docker-compose.yml`에 `./config.xml:/app/config.xml:ro`가 기본 마운트되어 있어 컨테이너 재빌드 없이 바로 반영됩니다.

3. **AWS S3 연동 설정 (`.env`, 선택)**:
   - **S3 버킷 권장 설정**: 범용 버킷 / 리전 `ap-northeast-2` / ACL 비활성화 / **모든 퍼블릭 액세스 차단** / 버전 관리 비활성화 / 기본 암호화 `SSE-S3`
   - **IAM 최소 권한 정책** (전용 업로더 사용자):
     ```json
     {
       "Version": "2012-10-17",
       "Statement": [
         {
           "Effect": "Allow",
           "Action": ["s3:PutObject", "s3:DeleteObject"],
           "Resource": "arn:aws:s3:::<버킷이름>/*"
         }
       ]
     }
     ```
   - **암호화 저장 (권장 — 평문 `.env` 미사용)**: `sudo ./install.sh`에서 자동 설정하거나, 설치 후 언제든 아래 명령으로 대화형 등록/교체할 수 있습니다 (`secrets/s3.enc` 암호화 + `/etc/diskwipe/master.key` 분리 저장, 컨테이너 재시작 불필요):
     ```bash
     cd /opt/diskwipe
     sudo mkdir -p /etc/diskwipe && sudo chmod 700 /etc/diskwipe
     read -r -p "S3_BUCKET: " B
     read -r -p "S3_PREFIX [certificates]: " P; P="${P:-certificates}"
     read -r -p "AWS_ACCESS_KEY_ID: " K
     read -r -s -p "AWS_SECRET_ACCESS_KEY: " S; echo ""
     read -r -p "AWS_DEFAULT_REGION [ap-northeast-2]: " R; R="${R:-ap-northeast-2}"
     printf '{"S3_BUCKET":"%s","S3_PREFIX":"%s","AWS_ACCESS_KEY_ID":"%s","AWS_SECRET_ACCESS_KEY":"%s","AWS_DEFAULT_REGION":"%s"}\n' \
       "$B" "$P" "$K" "$S" "$R" | \
       sudo python3 s3_vault.py save --key /etc/diskwipe/master.key --out secrets/s3.enc
     ```
   > 컨테이너 내부에서 `s3_vault.py`가 메모리에서만 복호화해 `boto3`에 전달하며, S3를 미설정하면 로컬 `Certificates/`에만 저장됩니다. 추후 사내 HashiCorp Vault 연동 시 `s3_vault.py`의 `load_s3_config()`만 교체하면 됩니다.

4. **클라이언트 부팅 이미지 생성**:
   컨테이너 실행 전 [3절](#3-클라이언트-이미지-제작-ubuntu-2404-초경량-secure-boot-pxe)의 `sudo ./pxe/build-initrd.sh`를 실행하여 `bootx64.efi`, `grubx64.efi`, `vmlinuz`, `initrd.img`를 생성합니다.

### 1.4 Docker 서비스 실행 및 확인
```bash
docker compose up -d --build

# 헬스체크
curl http://192.168.10.10/health
# 정상 응답: {"font":"Helvetica","status":"ok"}

# 정적 부팅 스크립트 배포 확인
curl -I http://192.168.10.10/sanitize/wipe.sh

# (S3 사용 시) 암호화 볼트 복호화 + S3 업로드 연결 1초 테스트
docker compose exec api python3 -c "from app import _get_s3_client_and_config; c, cfg = _get_s3_client_and_config(); c.put_object(Bucket=cfg['S3_BUCKET'], Key='certificates/test.txt', Body=b'ok'); print('S3_OK')"

# 로그 확인
docker compose logs -f pxe api
```

---

## 2. 서버 설치 (방식 B: API 서버 단독 설치 — systemd)

PXE 없이 인증서 PDF 발급 API 서버만 Ubuntu 24.04(또는 Debian 12)에 직접 설치할 때 사용합니다. Gunicorn이 80 포트로 직접 바인딩합니다.

### 2.1 필수 패키지 및 가상환경 구성
```bash
sudo apt update
sudo apt install -y python3-venv python3-pip

sudo mkdir -p /opt/diskwipe
sudo chown -R $USER:$USER /opt/diskwipe
# 프로젝트 파일을 /opt/diskwipe 로 복사 후 이동
cd /opt/diskwipe

python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt gunicorn
mkdir -p /opt/diskwipe/Certificates
```

### 2.2 systemd 서비스 등록 (80 포트 직접 바인딩)
`/etc/systemd/system/diskwipe.service` 생성:
```ini
[Unit]
Description=Diskwipe Certificate API Server
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/opt/diskwipe
# S3 연동 시 EnvironmentFile=/opt/diskwipe/.env 추가
AmbientCapabilities=CAP_NET_BIND_SERVICE
ExecStart=/opt/diskwipe/venv/bin/gunicorn -w 2 -b 0.0.0.0:80 app:app
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

서비스 활성화 및 확인:
```bash
sudo chown -R www-data:www-data /opt/diskwipe/Certificates
sudo systemctl daemon-reload
sudo systemctl enable --now diskwipe
sudo systemctl status diskwipe
sudo ufw allow 80/tcp

curl http://localhost/health
# 정상 응답: {"font":"Helvetica","status":"ok"}
```

---

## 3. 클라이언트 이미지 제작 (Ubuntu 24.04 초경량 Secure Boot PXE)

Diskwipe는 3 GB짜리 Ubuntu Live ISO 대신, **Microsoft 서명된 Ubuntu 24.04 공식 부트로더(`shim` + `grub`)와 서명 커널(`vmlinuz`, 약 17 MB)**을 그대로 유지하고, 필수 유틸리티(`busybox`, `kmod`, `nvme-cli`, `dmidecode`, `curl`, `jq`)와 하드웨어 드라이버(NVMe, 유선 LAN, USB-Ethernet, HID)만 담은 **약 29 MB 초경량 `initrd.img`**(`gzip -9` 압축 + `chroot` 자가 검증)를 빌드합니다.

- **UEFI Secure Boot 유지**: `shim` → `grub` → `vmlinuz` 서명 체인이 그대로 유지되며, `initrd.img`는 서명 검증 대상이 아닙니다.
  - **최신 Secured-core PC(HP / Lenovo / 일부 Dell) BIOS 참고**: 출고 시 3rd-party UEFI CA가 꺼져 있어 `Selected boot image did not authenticate`가 뜰 수 있으며, HP `Enable MS UEFI CA key` / Lenovo `Allow Microsoft 3rd Party UEFI CA`를 켜면 Secure Boot를 유지한 채 정상 부팅됩니다.
- **빠른 부팅**: 총 약 46 MB만 전송되어 커널 부팅 후 약 12초 만에 `wipe.sh`가 바로 실행됩니다.

### 3.1 원클릭 빌드 실행 (Ubuntu 24.04 서버)
Ubuntu 24.04 서버에서 `pxe/build-initrd.sh`를 실행하면 필요한 패키지 설치, 서명 부트로더·커널 복사, `initrd.img` 패키징까지 한 번에 완료됩니다.

```bash
cd /opt/diskwipe
sudo ./pxe/build-initrd.sh
```

> 기본 서버 주소는 `http://192.168.10.10`입니다. 다른 서버 IP를 사용한다면 `sudo SERVER_URL=http://<서버IP> ./pxe/build-initrd.sh`로 지정하세요.

### 3.2 자동 실행 흐름 확인
- `pxe/tftpboot/grub/grub.cfg`: `vmlinuz`와 `initrd.img`를 HTTP로 내려받아 부팅
- `initrd.img` 내부 `/init`: NVMe·네트워크 드라이버 자동 로드(`modalias`) → `udhcpc`로 IP 획득 → `http://192.168.10.10/sanitize/wipe.sh` 다운로드 및 실행
- `pxe/http/sanitize/wipe.sh`: `dmidecode`/`nvme id-ctrl` 수집 → `/api/start_certificate` → `nvme sanitize -a 2` (미지원 시 `-a 4`) → 완료 대기 → `/api/create_certificate` → `/api/delete_wiping_certificate` → `poweroff -f`

### 3.3 최종 클라이언트 부팅 파일 트리 확인
```text
pxe/
├── build-initrd.sh                # 초경량 initrd.img 빌드 스크립트 (저장소 포함)
├── tftpboot/
│   ├── bootx64.efi                # shimx64.efi.signed (빌드 시 자동 복사)
│   ├── grubx64.efi                # grubnetx64.efi.signed (빌드 시 자동 복사)
│   └── grub/
│       └── grub.cfg               # 저장소 포함
└── http/
    └── sanitize/
        ├── vmlinuz                # Ubuntu 24.04 서명 커널 (~17 MB, 빌드 시 자동 복사)
        ├── initrd.img             # 초경량 커스텀 initramfs (~29 MB, 빌드 시 생성)
        └── wipe.sh                # 저장소 포함
```

확인 명령:
```bash
ls -lh pxe/tftpboot/bootx64.efi pxe/tftpboot/grubx64.efi pxe/tftpboot/grub/grub.cfg \
       pxe/http/sanitize/vmlinuz pxe/http/sanitize/initrd.img pxe/http/sanitize/wipe.sh
```

---

## 4. 서버 IP를 `192.168.10.10`이 아닌 값으로 변경할 때

기본 IP(`192.168.10.10`)를 다른 대역으로 바꾸려면 아래 파일들을 모두 동일하게 수정한 뒤 `build-initrd.sh`를 다시 실행하세요.

| 파일 | 수정 항목 |
|------|-----------|
| `docker-compose.yml` | `web.ports`의 `"192.168.10.10:80:80"` |
| `pxe/dnsmasq.conf` | `dhcp-range=192.168.10.100,192.168.10.200,...` |
| `pxe/tftpboot/grub/grub.cfg` | `(http,192.168.10.10)` (2곳) |
| `pxe/build-initrd.sh` | 실행 시 `sudo SERVER_URL=http://<서버IP> ./pxe/build-initrd.sh` (또는 스크립트 내 기본값 수정) |
| `pxe/http/sanitize/wipe.sh` | `SERVER_URL="http://192.168.10.10"` |
