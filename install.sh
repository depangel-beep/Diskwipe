#!/usr/bin/env bash
# ==============================================================================
# Diskwipe 원클릭 서버 설치 스크립트 (Ubuntu 24.04 LTS + Docker + Secure Boot PXE)
#
# 자동 수행 항목:
#   1. 내부 유선 LAN / 외부망 NIC 자동 감지 및 선택
#   2. Netplan 고정 IP (192.168.10.10/24, ignore-carrier: true) 설정 및 적용
#   3. UFW 방화벽 (SSH 보호 + 내부 NIC 67/69/80 허용 + 내부->외부 포워딩 차단)
#   4. (선택) 노트북 덮개 닫힘 절전 방지 (HandleLidSwitch=ignore)
#   5. Docker & Docker Compose 설치 (Ubuntu 기본 저장소 docker.io / docker-compose-v2)
#   6. pxe/dnsmasq.conf 인터페이스 자동 설정 및 (선택) AWS S3 .env 생성
#   7. 초경량 Secure Boot PXE 이미지 빌드 (pxe/build-initrd.sh)
#   8. Docker Compose 기동 및 헬스체크 자동 검증
#
# 사용법:
#   sudo ./install.sh
# ==============================================================================
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "[ERROR] root 권한으로 실행하세요: sudo $0" >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

SERVER_IP="${SERVER_IP:-192.168.10.10}"
REAL_USER="${SUDO_USER:-$USER}"

echo "================================================================"
echo "  Diskwipe 원클릭 서버 설치 (Ubuntu 24.04 + Docker + PXE)"
echo "================================================================"
echo ""

# ------------------------------------------------------------------------------
# 1. 네트워크 인터페이스 자동 감지 및 선택
# ------------------------------------------------------------------------------
echo "[현재 네트워크 인터페이스 목록]"
ip -br a
echo ""

# 기본 라우트 인터페이스(외부망 후보) 및 첫 유선 NIC(내부 작업망 후보) 탐지
DEFAULT_EXT_NIC="$(ip route show default 2>/dev/null | awk '/default/ {print $5; exit}' || true)"
DEFAULT_LAN_NIC=""
for dev_path in /sys/class/net/*; do
    dev="$(basename "${dev_path}")"
    case "${dev}" in
        lo|docker*|br-*|veth*|virbr*|wl*) continue ;;
    esac
    if [ "${dev}" != "${DEFAULT_EXT_NIC}" ]; then
        DEFAULT_LAN_NIC="${dev}"
        break
    fi
done

while true; do
    read -r -p "내부 작업망 유선 LAN 인터페이스명 [${DEFAULT_LAN_NIC:-예: enp0s31f6}]: " LAN_NIC
    LAN_NIC="${LAN_NIC:-${DEFAULT_LAN_NIC}}"
    if [ -n "${LAN_NIC}" ] && [ -d "/sys/class/net/${LAN_NIC}" ] && [ "${LAN_NIC}" != "lo" ]; then
        break
    fi
    echo "  -> 존재하지 않는 인터페이스입니다. 위 'ip -br a' 목록에서 정확한 이름을 입력하세요."
done

read -r -p "외부망(WiFi 등) 인터페이스명 (없으면 'none') [${DEFAULT_EXT_NIC:-none}]: " EXT_NIC
EXT_NIC="${EXT_NIC:-${DEFAULT_EXT_NIC:-none}}"
if [ "${EXT_NIC}" = "none" ] || [ "${EXT_NIC}" = "${LAN_NIC}" ] || [ ! -d "/sys/class/net/${EXT_NIC}" ]; then
    EXT_NIC=""
fi

# 노트북 덮개 닫힘 절전 방지 여부
DEFAULT_LID="n"
if [ -d /proc/acpi/button/lid ]; then
    DEFAULT_LID="y"
fi
read -r -p "노트북 덮개를 닫아도 절전되지 않게 설정할까요? (y/n) [${DEFAULT_LID}]: " SETUP_LID
SETUP_LID="${SETUP_LID:-${DEFAULT_LID}}"

# AWS S3 .env 설정 여부
SETUP_S3="n"
if [ -f "${SCRIPT_DIR}/.env" ]; then
    read -r -p "기존 .env 파일이 있습니다. 유지할까요? (Y/n) [Y]: " KEEP_ENV
    KEEP_ENV="${KEEP_ENV:-Y}"
    if [[ "${KEEP_ENV}" =~ ^[Nn]$ ]]; then
        SETUP_S3="y"
    fi
else
    read -r -p "AWS S3 인증서 자동 업로드를 설정할까요? (생략 시 로컬 Certificates/에만 저장) (y/N) [N]: " SETUP_S3
    SETUP_S3="${SETUP_S3:-N}"
fi

if [[ "${SETUP_S3}" =~ ^[Yy]$ ]]; then
    read -r -p "  S3_BUCKET: " S3_BUCKET
    read -r -p "  S3_PREFIX [certificates]: " S3_PREFIX
    S3_PREFIX="${S3_PREFIX:-certificates}"
    read -r -p "  AWS_ACCESS_KEY_ID: " AWS_ACCESS_KEY_ID
    read -r -s -p "  AWS_SECRET_ACCESS_KEY: " AWS_SECRET_ACCESS_KEY
    echo ""
    read -r -p "  AWS_DEFAULT_REGION [ap-northeast-2]: " AWS_DEFAULT_REGION
    AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-ap-northeast-2}"

    cat > "${SCRIPT_DIR}/.env" <<EOF
S3_BUCKET=${S3_BUCKET}
S3_PREFIX=${S3_PREFIX}
AWS_ACCESS_KEY_ID=${AWS_ACCESS_KEY_ID}
AWS_SECRET_ACCESS_KEY=${AWS_SECRET_ACCESS_KEY}
AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION}
EOF
    chmod 600 "${SCRIPT_DIR}/.env"
    if [ "${REAL_USER}" != "root" ]; then
        chown "${REAL_USER}:${REAL_USER}" "${SCRIPT_DIR}/.env"
    fi
    echo "  -> .env 저장 완료"
fi

echo ""
echo "----------------------------------------------------------------"
echo "  내부 작업망 NIC : ${LAN_NIC} -> ${SERVER_IP}/24"
echo "  외부망 NIC      : ${EXT_NIC:-미지정}"
echo "  덮개 절전 방지  : ${SETUP_LID}"
echo "----------------------------------------------------------------"
echo ""

# ------------------------------------------------------------------------------
# 2. 기본 패키지 + Docker & Docker Compose 설치
# ------------------------------------------------------------------------------
echo "[1/7] 기본 패키지 및 Docker 설치 확인..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq ca-certificates curl ufw

if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
    echo "  -> Docker 및 Docker Compose(v2) 설치 중..."
    apt-get install -y docker.io docker-compose-v2
fi

systemctl enable --now docker
if [ "${REAL_USER}" != "root" ] && id "${REAL_USER}" >/dev/null 2>&1; then
    usermod -aG docker "${REAL_USER}" || true
fi
echo "  -> $(docker --version) / $(docker compose version)"

# ------------------------------------------------------------------------------
# 3. Netplan 고정 IP 설정 (케이블 미연결 시에도 IP 유지: ignore-carrier: true)
# ------------------------------------------------------------------------------
echo "[2/7] Netplan 고정 IP 설정 (${LAN_NIC} -> ${SERVER_IP}/24)..."
NETPLAN_FILE="/etc/netplan/01-diskwipe.yaml"
cat > "${NETPLAN_FILE}" <<EOF
network:
  version: 2
  ethernets:
    ${LAN_NIC}:
      dhcp4: no
      addresses:
        - ${SERVER_IP}/24
      optional: true
      ignore-carrier: true
EOF
chmod 600 "${NETPLAN_FILE}"
netplan apply

if ! ip -4 addr show dev "${LAN_NIC}" | grep -q "${SERVER_IP}/24"; then
    echo "  [WARN] netplan apply 후 ${LAN_NIC}에 ${SERVER_IP}/24가 바로 보이지 않아 수동 보조 할당합니다."
    ip addr add "${SERVER_IP}/24" dev "${LAN_NIC}" 2>/dev/null || true
    ip link set "${LAN_NIC}" up 2>/dev/null || true
fi
echo "  -> $(ip -br a show dev "${LAN_NIC}")"

# ------------------------------------------------------------------------------
# 4. 방화벽(UFW) 및 노트북 절전 방지 설정
# ------------------------------------------------------------------------------
echo "[3/7] UFW 방화벽 및 네트워크 격리 설정..."
ufw allow 22/tcp >/dev/null
ufw allow in on "${LAN_NIC}" to any port 67 proto udp >/dev/null
ufw allow in on "${LAN_NIC}" to any port 69 proto udp >/dev/null
ufw allow in on "${LAN_NIC}" to any port 80 proto tcp >/dev/null

if [ -n "${EXT_NIC}" ]; then
    ufw route deny in on "${LAN_NIC}" out on "${EXT_NIC}" >/dev/null
fi

if ! ufw status | grep -q "^Status: active"; then
    ufw --force enable >/dev/null
fi
echo "  -> UFW 규칙 적용 완료 (SSH 22 허용, ${LAN_NIC} 67/69/80 허용)"

if [[ "${SETUP_LID}" =~ ^[Yy]$ ]]; then
    echo "[4/7] 노트북 덮개 닫힘 절전 방지 설정..."
    if grep -qE '^#?HandleLidSwitch=' /etc/systemd/logind.conf; then
        sed -i 's/^#\?HandleLidSwitch=.*/HandleLidSwitch=ignore/' /etc/systemd/logind.conf
    else
        echo "HandleLidSwitch=ignore" >> /etc/systemd/logind.conf
    fi
    systemctl restart systemd-logind
    echo "  -> HandleLidSwitch=ignore 적용 완료"
else
    echo "[4/7] 노트북 덮개 절전 방지 건너뜀."
fi

# ------------------------------------------------------------------------------
# 5. pxe/dnsmasq.conf 인터페이스 자동 설정
# ------------------------------------------------------------------------------
echo "[5/7] pxe/dnsmasq.conf 인터페이스 설정 (${LAN_NIC})..."
sed -i "s/^interface=.*/interface=${LAN_NIC}/" "${SCRIPT_DIR}/pxe/dnsmasq.conf"
echo "  -> $(grep '^interface=' "${SCRIPT_DIR}/pxe/dnsmasq.conf")"

# ------------------------------------------------------------------------------
# 6. 초경량 Secure Boot PXE 이미지 빌드
# ------------------------------------------------------------------------------
echo "[6/7] 초경량 Secure Boot PXE 부팅 이미지 확인..."
NEED_BUILD="y"
if [ -f "${SCRIPT_DIR}/pxe/tftpboot/bootx64.efi" ] \
    && [ -f "${SCRIPT_DIR}/pxe/tftpboot/grubx64.efi" ] \
    && [ -f "${SCRIPT_DIR}/pxe/http/sanitize/vmlinuz" ] \
    && [ -f "${SCRIPT_DIR}/pxe/http/sanitize/initrd.img" ]; then
    read -r -p "  이미 PXE 부팅 이미지가 존재합니다. 다시 빌드할까요? (y/N) [N]: " NEED_BUILD
    NEED_BUILD="${NEED_BUILD:-N}"
fi

if [[ "${NEED_BUILD}" =~ ^[Yy]$ ]]; then
    SERVER_URL="http://${SERVER_IP}" bash "${SCRIPT_DIR}/pxe/build-initrd.sh"
else
    echo "  -> 기존 PXE 이미지 사용"
fi

# ------------------------------------------------------------------------------
# 7. Docker Compose 기동 및 헬스체크
# ------------------------------------------------------------------------------
echo "[7/7] Docker 컨테이너 기동 및 헬스체크..."
mkdir -p "${SCRIPT_DIR}/Certificates"
docker compose down --remove-orphans >/dev/null 2>&1 || true
docker compose up -d --build

HEALTH_OK=0
for _ in $(seq 1 15); do
    if curl -fsS "http://${SERVER_IP}/health" >/dev/null 2>&1; then
        HEALTH_OK=1
        break
    fi
    sleep 1
done

echo ""
echo "================================================================"
docker compose ps
echo "================================================================"

if [ "${HEALTH_OK}" -eq 1 ]; then
    HEALTH_BODY="$(curl -fsS "http://${SERVER_IP}/health")"
    WIPE_CODE="$(curl -s -o /dev/null -w '%{http_code}' "http://${SERVER_IP}/sanitize/wipe.sh")"
    echo "[성공] Diskwipe 서버 설치 및 기동 완료!"
    echo "  - API 헬스체크 : ${HEALTH_BODY}"
    echo "  - wipe.sh 배포 : HTTP ${WIPE_CODE}"
    echo ""
    echo "다음 단계:"
    echo "  1) 테스트용 NVMe PC를 유선 LAN(${LAN_NIC})에 연결하고 UEFI PXE IPv4로 부팅하세요."
    echo "  2) 실시간 로그 확인: docker compose logs -f pxe api"
    echo "  (참고: 일반 계정에서 sudo 없이 docker를 쓰려면 한 번 재로그인하세요.)"
else
    echo "[경고] 컨테이너는 시작되었지만 http://${SERVER_IP}/health 응답 확인에 실패했습니다."
    echo "아래 명령어로 원인을 확인해 주세요:"
    echo "  docker compose ps -a"
    echo "  docker compose logs --tail=30 web api pxe"
    exit 1
fi
