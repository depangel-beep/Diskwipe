# Diskwipe 구축 및 테스트 체크리스트

## 1. Ubuntu 서버 네트워크 · 보안 설정 (유선 LAN + WiFi / 이중 NIC)
- [ ] `ip -br a`로 내부 유선 NIC(예: `enp0s31f6`)와 외부망 NIC/WiFi(예: `wlp0s20f3`) 이름 확인
- [ ] 내부 유선 NIC에 고정 IP `192.168.10.10/24` 할당 확인 (**게이트웨이·DNS 미설정**, `optional: true`)
- [ ] 외부망 NIC(WiFi 등)가 인터넷(AWS S3)과 통신 가능한지 확인
- [ ] (노트북 테스트 서버 시) `/etc/systemd/logind.conf`의 `HandleLidSwitch=ignore` 설정으로 덮개 닫힘 절전 방지
- [ ] 호스트에서 포트 `67/udp`, `69/udp`, `80/tcp`를 이미 사용 중인 서비스(예: 호스트 `caddy`, `nginx`, `dnsmasq`)가 없는지 확인
  ```bash
  sudo ss -tulnp | grep -E ':(67|69|80)\b'
  ```
- [ ] 내부 유선망 → 외부망(WiFi 등) 포워딩 차단 확인 (`ufw` 활성화 시 기본 포워딩은 `DROP`이며, Docker 컨테이너의 S3 통신을 위해 `net.ipv4.ip_forward=1`은 Docker 기본값 유지)
  ```bash
  sudo ufw route deny in on <유선NIC> out on <외부NIC>
  ```
- [ ] 방화벽(`ufw`)을 내부 유선 NIC에만 허용 (`<유선NIC>`를 실제 이름으로 변경)
  ```bash
  sudo ufw allow in on <유선NIC> to any port 67 proto udp
  sudo ufw allow in on <유선NIC> to any port 69 proto udp
  sudo ufw allow in on <유선NIC> to any port 80 proto tcp
  ```

---

## 2. 프로젝트 설정 파일 준비
- [ ] `pxe/dnsmasq.conf`의 `interface=eth1`을 실제 내부 작업망 NIC 이름으로 수정
- [ ] 회사명 · 부서명 설정 (`config.xml` — 생략 시 기본값 `Coupang Fulfilment Service` / `Technical Support` 사용)
  - 프로젝트 루트에 `config.xml` 직접 작성:
    ```xml
    <?xml version='1.0' encoding='utf-8'?>
    <config>
      <company>Your Company Name</company>
      <department>Technical Support</department>
    </config>
    ```
  - **중요 (Docker 사용 시)**: `docker-compose.yml`의 `api.volumes`에 `- ./config.xml:/app/config.xml:ro` 마운트가 추가되어 있는지 확인 (미마운트 시 컨테이너에서 기본값이 적용됨)
- [ ] AWS S3 연동용 `.env` 파일 생성 (`docker-compose.yml`과 같은 폴더, 로컬 저장만 사용할 경우 생략 가능)
  ```ini
  S3_BUCKET=your-bucket-name
  S3_PREFIX=certificates
  AWS_ACCESS_KEY_ID=AKIA...
  AWS_SECRET_ACCESS_KEY=...
  AWS_DEFAULT_REGION=ap-northeast-2
  ```
  > 참고: `boto3`가 컨테이너 안에서 직접 업로드하므로 서버에 **AWS CLI를 따로 설치할 필요는 없습니다.**

---

## 3. 초경량 Secure Boot PXE 부팅 이미지 생성
Ubuntu 24.04 서버에서 빌드 스크립트를 1회 실행해 서명 부트로더(`bootx64.efi`, `grubx64.efi`), 서명 커널(`vmlinuz`), 초경량 `initrd.img`(약 100~150 MB)를 생성합니다.

- [ ] 초경량 부팅 이미지 빌드 실행
  ```bash
  sudo ./pxe/build-initrd.sh
  ```
- [ ] 필수 파일 생성 및 용량 확인
  ```bash
  ls -lh pxe/tftpboot/bootx64.efi pxe/tftpboot/grubx64.efi pxe/tftpboot/grub/grub.cfg \
         pxe/http/sanitize/vmlinuz pxe/http/sanitize/initrd.img pxe/http/sanitize/wipe.sh
  ```

---

## 4. Docker 서버 기동 및 사전 검증
- [ ] Docker 및 Docker Compose 설치 확인 (`docker compose version`)
- [ ] 컨테이너 빌드 및 실행
  ```bash
  docker compose up -d --build
  ```
- [ ] API 헬스체크 및 정적 파일 배포 확인
  ```bash
  curl http://192.168.10.10/health
  # 정상 응답: {"font":"Helvetica","status":"ok"}

  curl -I http://192.168.10.10/sanitize/wipe.sh
  # 정상 응답: HTTP/1.1 200 OK
  ```
- [ ] (선택) API 단위 테스트 실행 (`python3 -m unittest test_api.py -v`)
- [ ] PXE 및 API 로그 대기 상태 확인 (`docker compose logs -f pxe api`)

---

## 5. 테스트 PC 1대로 실전 검증 (중요: 폐기용 테스트 장비 사용)
- [ ] 대상 PC 사양 및 BIOS 설정 확인:
  - **RAM**: 최소 1 GB 이상 (초경량 `initrd.img` 약 100~150 MB 로드)
  - **디스크**: NVMe 드라이브 장착 확인 (`wipe.sh`는 `/dev/nvme0` 대상)
  - **Secure Boot**: `Enabled` (켜진 상태 유지)
  - **SATA / Storage Mode**: `AHCI / NVMe` (`RAID On` / VMD이면 `/dev/nvme0` 미인식으로 BIOS 변경 안내 화면이 고정 표시됨 — 소거는 실행되지 않음)
  - **UEFI Network Stack (PXE IPv4)**: `Enabled`
  - **BIOS 시간(RTC)**: 격리망에서는 외부 NTP 동기화가 없으므로 인증서 타임스탬프(UTC 기준) 정확도를 위해 확인
- [ ] 작업용 스위치(`192.168.10.X`) 또는 서버 유선 LAN 포트에 직접 연결 후 PXE 부팅 실행
- [ ] 확인 항목:
  - [ ] Secure Boot 경고 없이 GRUB 메뉴 및 초경량 RAM 부팅 진행 (약 10~15초 내 `wipe.sh` 실행)
  - [ ] `Certificates/YYYY/MM/`에 `_wiping.pdf` 생성 후 완료 시 최종 `.pdf`로 교체됨
  - [ ] `docker compose logs api`에서 `[S3] Uploaded:` 및 `[S3] Deleted:` 로그 확인 (S3 오류 시 HTTP 200을 유지하고 경고만 출력하므로 로그 확인 필수)
  - [ ] AWS S3 버킷에 최종 `.pdf` 업로드 및 `_wiping.pdf` 삭제 확인
  - [ ] 생성된 PDF 열어서 회사명/부서명, PC/디스크 모델·시리얼, 소거 방식, 시각 정상 표시 확인
  - [ ] 작업 완료 후 테스트 PC 자동 종료(`poweroff`)
