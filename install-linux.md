# Linux 서버 설치 가이드 (Ubuntu Server 24.04 LTS)

## 1. 권장 배포판
- **Ubuntu Server 24.04 LTS** (또는 **Debian 12**)
  - 장기 지원(LTS)과 `python3-venv`·`nginx`·`systemd` 구성이 단순하고 안정적입니다.

---

## 2. 필수 패키지 설치
```bash
sudo apt update
sudo apt install -y python3-venv python3-pip nginx
```

---

## 3. 애플리케이션 및 가상환경 설정
프로젝트를 `/opt/diskwipe`에 배치한 뒤 가상환경과 의존성을 설치합니다.

```bash
sudo mkdir -p /opt/diskwipe
sudo chown -R $USER:$USER /opt/diskwipe
# 프로젝트 파일 복사 후 이동
cd /opt/diskwipe

python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt gunicorn
```

PDF 저장 디렉터리 생성:
```bash
mkdir -p /opt/diskwipe/Certificates
```

---

## 4. systemd 서비스 등록
`/etc/systemd/system/diskwipe.service` 파일을 생성합니다. (`User`와 `Group`은 실제 운영 계정에 맞게 수정하세요.)

```ini
[Unit]
Description=Diskwipe Certificate API Server
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/opt/diskwipe
ExecStart=/opt/diskwipe/venv/bin/gunicorn -w 2 -b 127.0.0.1:5000 app:app
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

권한 부여 및 서비스 시작:
```bash
sudo chown -R www-data:www-data /opt/diskwipe/Certificates
sudo systemctl daemon-reload
sudo systemctl enable --now diskwipe
sudo systemctl status diskwipe
```

---

## 5. Nginx 리버스 프록시 설정 (80 포트)
클라이언트의 `server.ini`(`http://<서버IP>`)와 맞추기 위해 80 포트를 Flask(5000)로 전달합니다.

`/etc/nginx/sites-available/diskwipe` 생성:
```nginx
server {
    listen 80;
    server_name _;

    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

설정 활성화 및 재시작:
```bash
sudo ln -sf /etc/nginx/sites-available/diskwipe /etc/nginx/sites-enabled/diskwipe
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl restart nginx
```

---

## 6. 방화벽 및 동작 확인
```bash
sudo ufw allow 80/tcp
curl http://localhost/health
```

정상 응답 예시:
```json
{"font":"Helvetica","status":"ok"}
```

---

## 7. Docker 통합 실행 (API 서버 + DHCP/PXE 부팅)
Ubuntu 서버 IP가 `192.168.10.10`이고 **격리된 작업 네트워크**에서 DHCP(`192.168.10.100 ~ 200`)까지 함께 띄우려면 `docker-compose.yml`을 사용합니다.

1. **내부 작업망 NIC 지정 및 격리 확인 (이중 NIC 환경)**
   - `ip -br a`로 `192.168.10.10`이 할당된 **내부 작업망 NIC 이름**(예: `eth1`, `enp2s0`)을 확인해 `pxe/dnsmasq.conf`의 `interface=`에 입력합니다. (외부망으로 DHCP가 새어나가지 않도록 반드시 지정)
   - Ubuntu 커널 IP 포워딩이 꺼져 있는지 확인합니다(`0`이어야 클라이언트가 외부망으로 직접 나가지 못함):
     ```bash
     sysctl net.ipv4.ip_forward
     ```

2. **Ubuntu 24.04 Secure Boot PXE 부팅 파일 배치**
   Ubuntu 서버에서 아래 패키지와 ISO(Ubuntu 24.04 Live Server)를 받아 파일을 배치합니다.
   - `pxe/tftpboot/`:
     - `bootx64.efi`: `shim-signed` 패키지의 `/usr/lib/shim/shimx64.efi.signed` (Microsoft 서명)
     - `grubx64.efi`: `grub-efi-amd64-signed` 패키지의 `/usr/lib/grub/x86_64-efi-signed/grubnetx64.efi.signed`
     - `grub/grub.cfg`: 이미 포함됨
   - `pxe/http/sanitize/`:
     - `ubuntu-live-server.iso`: `ubuntu-24.04-live-server-amd64.iso`
     - `vmlinuz`, `initrd`: ISO의 `casper/vmlinuz`, `casper/initrd` 추출
     - `debs/libnvme1.deb`, `debs/nvme-cli.deb`: 오프라인 설치용 (`apt download`로 받아 이름 맞춰 배치)
     - `wipe.sh`, `autoinstall/`: 이미 포함됨

3. **방화벽 포트 허용(내부 NIC 한정) 및 실행**
   ```bash
   # <내부NIC>를 실제 인터페이스명(예: eth1)으로 바꾸세요
   sudo ufw allow in on <내부NIC> to any port 67 proto udp   # DHCP
   sudo ufw allow in on <내부NIC> to any port 69 proto udp   # TFTP
   sudo ufw allow in on <내부NIC> to any port 80 proto tcp   # HTTP (API + 부팅 이미지)
   docker compose up -d --build
   ```

3. **확인**
   ```bash
   curl http://192.168.10.10/health
   docker compose logs -f pxe
   ```
