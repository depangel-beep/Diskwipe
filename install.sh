#!/usr/bin/env bash
# ==============================================================================
# Diskwipe 원클릭 서버 설치 스크립트 (Ubuntu 24.04 LTS + Docker + Secure Boot PXE)
#
# 자동 수행 항목:
#   1. 유선 LAN / WiFi 인터페이스 자동 감지
#   2. (선택) WiFi SSID / Password 입력받아 Netplan 자동 반영 (복수 SSID 지원)
#   3. 회사명(Company) / 부서명(Department) 입력받아 config.xml 자동 생성
#   4. (선택) AWS S3 설정 입력받아 .env 자동 생성
#   5. Netplan 고정 IP (192.168.10.10/24, ignore-carrier: true) + WiFi 적용
#   6. UFW 방화벽 (SSH 보호 + 내부 유선 67/69/80 허용 + 내부->외부 포워딩 차단)
#   7. (선택) 노트북 덮개 닫힘 절전 방지 (HandleLidSwitch=ignore)
#   8. Docker & Docker Compose 설치 + pxe/dnsmasq.conf 자동 설정
#   9. 초경량 Secure Boot PXE 이미지 빌드 (pxe/build-initrd.sh)
#  10. Docker Compose 기동 및 헬스체크 / S3 연결 검증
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
# 1. 유선 LAN & WiFi 인터페이스 자동 감지
# ------------------------------------------------------------------------------
echo "[현재 네트워크 인터페이스 목록]"
ip -br a
echo ""

LAN_CANDIDATES=()
WIFI_CANDIDATES=()
for dev_path in /sys/class/net/*; do
    dev="$(basename "${dev_path}")"
    case "${dev}" in
        lo|docker*|br-*|veth*|virbr*) continue ;;
    esac
    if [ -d "${dev_path}/wireless" ] || [[ "${dev}" == wl* ]]; then
        WIFI_CANDIDATES+=("${dev}")
    elif [ -e "${dev_path}/device" ]; then
        LAN_CANDIDATES+=("${dev}")
    fi
done

# 유선 LAN 자동 선택 (1개 감지 시 입력 없이 자동 적용, 여러 개면 선택)
if [ "${#LAN_CANDIDATES[@]}" -eq 1 ]; then
    LAN_NIC="${LAN_CANDIDATES[0]}"
    echo "[자동 감지] 내부 작업망 유선 LAN : ${LAN_NIC} -> ${SERVER_IP}/24"
else
    DEFAULT_LAN_NIC="${LAN_CANDIDATES[0]:-}"
    while true; do
        read -r -p "내부 작업망 유선 LAN 인터페이스명 [${DEFAULT_LAN_NIC:-예: enp0s31f6}]: " LAN_NIC
        LAN_NIC="${LAN_NIC:-${DEFAULT_LAN_NIC}}"
        if [ -n "${LAN_NIC}" ] && [ -d "/sys/class/net/${LAN_NIC}" ] && [ "${LAN_NIC}" != "lo" ]; then
            break
        fi
        echo "  -> 존재하지 않는 인터페이스입니다. 위 'ip -br a' 목록에서 정확한 이름을 입력하세요."
    done
fi

# 외부망(WiFi 또는 기본 라우트) 자동 감지
DEFAULT_EXT_NIC="$(ip route show default 2>/dev/null | awk '/default/ {print $5; exit}' || true)"
WIFI_NIC="${WIFI_CANDIDATES[0]:-}"
if [ -n "${WIFI_NIC}" ]; then
    EXT_NIC="${WIFI_NIC}"
    echo "[자동 감지] 외부망 WiFi 인터페이스 : ${WIFI_NIC}"
elif [ -n "${DEFAULT_EXT_NIC}" ] && [ "${DEFAULT_EXT_NIC}" != "${LAN_NIC}" ]; then
    EXT_NIC="${DEFAULT_EXT_NIC}"
    echo "[자동 감지] 외부망 인터페이스      : ${EXT_NIC}"
else
    EXT_NIC=""
fi

# ------------------------------------------------------------------------------
# 2. WiFi 설정 입력 (SSID / Password -> Netplan 자동 반영)
# ------------------------------------------------------------------------------
WIFI_SSIDS=()
WIFI_PWDS=()
SETUP_WIFI="n"
if [ -n "${WIFI_NIC}" ]; then
    echo ""
    read -r -p "WiFi(${WIFI_NIC}) SSID/비밀번호를 Netplan에 설정할까요? (Y/n) [Y]: " SETUP_WIFI
    SETUP_WIFI="${SETUP_WIFI:-Y}"
    if [[ "${SETUP_WIFI}" =~ ^[Yy]$ ]]; then
        while true; do
            read -r -p "  WiFi SSID: " W_SSID
            if [ -z "${W_SSID}" ]; then
                echo "  -> SSID를 입력해 주세요."
                continue
            fi
            read -r -s -p "  WiFi Password (개방형이면 빈칸 Enter): " W_PWD
            echo ""
            WIFI_SSIDS+=("${W_SSID}")
            WIFI_PWDS+=("${W_PWD}")
            read -r -p "  추가 WiFi를 더 등록할까요? (y/N) [N]: " MORE_WIFI
            MORE_WIFI="${MORE_WIFI:-N}"
            [[ "${MORE_WIFI}" =~ ^[Yy]$ ]] || break
        done
    fi
fi

# ------------------------------------------------------------------------------
# 3. 회사명(Company) 및 부서명(Department) 입력 -> config.xml 생성
# ------------------------------------------------------------------------------
echo ""
echo "[인증서 회사 / 부서 정보 설정]"
read -r -p "  Company    [Coupang Fulfilment Service]: " COMPANY_NAME
COMPANY_NAME="${COMPANY_NAME:-Coupang Fulfilment Service}"
read -r -p "  Department [Technical Support]: " DEPARTMENT_NAME
DEPARTMENT_NAME="${DEPARTMENT_NAME:-Technical Support}"

python3 - "${SCRIPT_DIR}/config.xml" "${COMPANY_NAME}" "${DEPARTMENT_NAME}" <<'PYEOF'
import sys
import xml.etree.ElementTree as ET

cfg_path, company, dept = sys.argv[1], sys.argv[2], sys.argv[3]
root = ET.Element("config")
ET.SubElement(root, "company").text = company
ET.SubElement(root, "department").text = dept
ET.indent(root, space="  ")
ET.ElementTree(root).write(cfg_path, encoding="utf-8", xml_declaration=True)
PYEOF
if [ "${REAL_USER}" != "root" ]; then
    chown "${REAL_USER}:${REAL_USER}" "${SCRIPT_DIR}/config.xml"
fi
echo "  -> config.xml 저장 완료 (${COMPANY_NAME} / ${DEPARTMENT_NAME})"

# ------------------------------------------------------------------------------
# 4. AWS S3 연동 설정 (Fernet AES-128-CBC + HMAC-SHA256 암호화 저장)
# ------------------------------------------------------------------------------
echo ""
S3_ENC_FILE="${SCRIPT_DIR}/secrets/s3.enc"
S3_KEY_FILE="/etc/diskwipe/master.key"
SETUP_S3="n"
S3_BUCKET=""
S3_PREFIX="certificates"
AWS_ACCESS_KEY_ID=""
AWS_SECRET_ACCESS_KEY=""
AWS_DEFAULT_REGION="ap-northeast-2"

if [ -f "${S3_ENC_FILE}" ] && [ -f "${S3_KEY_FILE}" ]; then
    read -r -p "기존 암호화된 S3 설정(secrets/s3.enc)이 있습니다. 새로 설정할까요? (y/N) [N]: " SETUP_S3
    SETUP_S3="${SETUP_S3:-N}"
else
    read -r -p "AWS S3 인증서 자동 업로드를 설정할까요? (암호화 저장) (y/N) [N]: " SETUP_S3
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
    echo "  -> 패키지 설치 직후 secrets/s3.enc로 암호화 저장됩니다 (평문 .env 미생성)"
fi

# 노트북 덮개 닫힘 절전 방지 여부
DEFAULT_LID="n"
if [ -d /proc/acpi/button/lid ]; then
    DEFAULT_LID="y"
fi
echo ""
read -r -p "노트북 덮개를 닫아도 절전되지 않게 설정할까요? (y/n) [${DEFAULT_LID}]: " SETUP_LID
SETUP_LID="${SETUP_LID:-${DEFAULT_LID}}"

echo ""
echo "----------------------------------------------------------------"
echo "  내부 유선 LAN   : ${LAN_NIC} -> ${SERVER_IP}/24"
echo "  외부망 NIC      : ${EXT_NIC:-미지정}"
echo "  WiFi 등록 수    : ${#WIFI_SSIDS[@]}개"
echo "  회사 / 부서     : ${COMPANY_NAME} / ${DEPARTMENT_NAME}"
echo "  AWS S3 설정     : ${SETUP_S3}"
echo "  덮개 절전 방지  : ${SETUP_LID}"
echo "----------------------------------------------------------------"
echo ""

# ------------------------------------------------------------------------------
# 5. Netplan 설정 (유선 고정 IP + 입력받은 WiFi 반영)
# ------------------------------------------------------------------------------
echo "[1/7] Netplan 네트워크 설정 (${LAN_NIC} -> ${SERVER_IP}/24)..."
NETPLAN_FILE="/etc/netplan/01-diskwipe.yaml"
{
    cat <<EOF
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
    if [ "${#WIFI_SSIDS[@]}" -gt 0 ] && [ -n "${WIFI_NIC}" ]; then
        echo "  wifis:"
        echo "    ${WIFI_NIC}:"
        echo "      dhcp4: yes"
        echo "      optional: true"
        echo "      access-points:"
        for i in "${!WIFI_SSIDS[@]}"; do
            python3 - "${WIFI_SSIDS[$i]}" "${WIFI_PWDS[$i]}" <<'PYEOF'
import json, sys
ssid, pwd = sys.argv[1], sys.argv[2]
if pwd:
    print(f"        {json.dumps(ssid)}:")
    print(f"          password: {json.dumps(pwd)}")
else:
    print(f"        {json.dumps(ssid)}: {{}}")
PYEOF
        done
    fi
} > "${NETPLAN_FILE}"
chmod 600 "${NETPLAN_FILE}"

if [ "${#WIFI_SSIDS[@]}" -gt 0 ]; then
    command -v rfkill >/dev/null 2>&1 && rfkill unblock wifi || true
fi
netplan apply || true

if ! ip -4 addr show dev "${LAN_NIC}" | grep -q "${SERVER_IP}/24"; then
    ip addr add "${SERVER_IP}/24" dev "${LAN_NIC}" 2>/dev/null || true
    ip link set "${LAN_NIC}" up 2>/dev/null || true
fi
echo "  -> $(ip -br a show dev "${LAN_NIC}")"

# WiFi가 막 설정된 경우 IP 할당 최대 15초 대기
if [ "${#WIFI_SSIDS[@]}" -gt 0 ] && [ -n "${WIFI_NIC}" ]; then
    echo "  -> WiFi(${WIFI_NIC}) 연결 대기 중..."
    for _ in $(seq 1 15); do
        if ip -4 addr show dev "${WIFI_NIC}" | grep -q "inet "; then
            echo "  -> $(ip -br a show dev "${WIFI_NIC}")"
            break
        fi
        sleep 1
    done
fi

# ------------------------------------------------------------------------------
# 6. 기본 패키지 + Docker & Docker Compose 설치
# ------------------------------------------------------------------------------
echo "[2/7] 기본 패키지 및 Docker 설치 확인..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq ca-certificates curl ufw wpasupplicant python3-cryptography "linux-modules-extra-$(uname -r)" || \
    apt-get install -y -qq ca-certificates curl ufw wpasupplicant python3-cryptography

# 입력받은 S3 자격증명을 Fernet으로 암호화 저장 (stdin 전달로 ps 노출 방지)
mkdir -p /etc/diskwipe "${SCRIPT_DIR}/secrets"
chmod 700 /etc/diskwipe
if [[ "${SETUP_S3}" =~ ^[Yy]$ ]]; then
    S3_BUCKET="${S3_BUCKET}" \
    S3_PREFIX="${S3_PREFIX}" \
    AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID}" \
    AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY}" \
    AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION}" \
    python3 - <<'PYEOF' | python3 "${SCRIPT_DIR}/s3_vault.py" save --key "${S3_KEY_FILE}" --out "${S3_ENC_FILE}"
import json, os
print(json.dumps({
    "S3_BUCKET": os.environ["S3_BUCKET"],
    "S3_PREFIX": os.environ["S3_PREFIX"],
    "AWS_ACCESS_KEY_ID": os.environ["AWS_ACCESS_KEY_ID"],
    "AWS_SECRET_ACCESS_KEY": os.environ["AWS_SECRET_ACCESS_KEY"],
    "AWS_DEFAULT_REGION": os.environ["AWS_DEFAULT_REGION"],
}))
PYEOF
    if [ -f "${SCRIPT_DIR}/.env" ]; then
        rm -f "${SCRIPT_DIR}/.env"
        echo "  -> 기존 평문 .env 삭제 완료 (암호화 볼트로 대체)"
    fi
fi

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
# 7. 방화벽(UFW) 및 노트북 절전 방지 설정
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
# 8. pxe/dnsmasq.conf 인터페이스 자동 설정
# ------------------------------------------------------------------------------
echo "[5/7] pxe/dnsmasq.conf 인터페이스 설정 (${LAN_NIC})..."
sed -i "s/^interface=.*/interface=${LAN_NIC}/" "${SCRIPT_DIR}/pxe/dnsmasq.conf"
echo "  -> $(grep '^interface=' "${SCRIPT_DIR}/pxe/dnsmasq.conf")"

# ------------------------------------------------------------------------------
# 9. 초경량 Secure Boot PXE 이미지 빌드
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
# 10. Docker Compose 기동 및 헬스체크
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
    echo "  - 인증서 정보  : ${COMPANY_NAME} / ${DEPARTMENT_NAME}"

    if [ -f "${S3_ENC_FILE}" ] && [ -f "${S3_KEY_FILE}" ]; then
        if docker compose exec -T api python3 -c "from app import _get_s3_client_and_config; c, cfg = _get_s3_client_and_config(); p = (cfg.get('S3_PREFIX') or '').strip('/'); k = f'{p}/_install_check.txt' if p else '_install_check.txt'; c.put_object(Bucket=cfg['S3_BUCKET'], Key=k, Body=b'ok'); c.delete_object(Bucket=cfg['S3_BUCKET'], Key=k)" >/dev/null 2>&1; then
            echo "  - AWS S3 연결  : OK (암호화 볼트 복호화 + Put/Delete 검증 완료)"
        else
            echo "  - AWS S3 연결  : [경고] 업로드 테스트 실패 (WiFi 연결 및 S3 키/버킷명을 확인하세요)"
        fi
    fi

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
