#!/usr/bin/env bash
# ==============================================================================
# Diskwipe 초경량 Secure Boot PXE 이미지 빌더 (Ubuntu 24.04 LTS 전용)
#
# - Microsoft 서명된 Ubuntu 24.04 공식 shim + grub + vmlinuz 유지 (Secure Boot O)
# - 3GB ISO 대신 ~100~150MB 초경량 커스텀 initrd.img 생성
# - 포함 도구: busybox, modprobe(kmod), nvme-cli, dmidecode, curl, jq
# - 포함 드라이버: NVMe, Ethernet, USB-Ethernet, USB/HID + 의존성 모듈 자동 해결
#
# 사용법 (Ubuntu 24.04 서버에서 실행):
#   sudo ./pxe/build-initrd.sh
# ==============================================================================
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "[ERROR] root 권한으로 실행하세요: sudo $0" >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TFTP_DIR="${SCRIPT_DIR}/tftpboot"
HTTP_DIR="${SCRIPT_DIR}/http/sanitize"
SERVER_URL="${SERVER_URL:-http://192.168.10.10}"

echo "[1/6] Installing required packages..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq \
    shim-signed grub-efi-amd64-signed \
    busybox-static nvme-cli dmidecode curl jq kmod cpio zstd gzip

echo "[2/6] Copying Secure Boot bootloaders (shim, grub)..."
mkdir -p "${TFTP_DIR}" "${HTTP_DIR}"
cp /usr/lib/shim/shimx64.efi.signed "${TFTP_DIR}/bootx64.efi"
cp /usr/lib/grub/x86_64-efi-signed/grubnetx64.efi.signed "${TFTP_DIR}/grubx64.efi"
chmod 644 "${TFTP_DIR}/bootx64.efi" "${TFTP_DIR}/grubx64.efi"

KVER="${KVER:-$(uname -r)}"
VMLINUZ="/boot/vmlinuz-${KVER}"
MOD_SRC="/lib/modules/${KVER}"
if [ ! -f "${VMLINUZ}" ] || [ ! -d "${MOD_SRC}" ]; then
    echo "[ERROR] Kernel (${VMLINUZ}) or modules (${MOD_SRC}) not found." >&2
    exit 1
fi

echo "[3/6] Copying signed kernel (${KVER})..."
cp "${VMLINUZ}" "${HTTP_DIR}/vmlinuz"
chmod 644 "${HTTP_DIR}/vmlinuz"

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT

mkdir -p "${WORK}"/{bin,sbin,usr/bin,usr/sbin,etc,proc,sys,dev,tmp,run,lib,lib64}

echo "[4/6] Copying binaries and shared libraries..."
copy_bin_with_libs() {
    local bin_path="$1"
    local dest_path="${2:-${bin_path}}"
    local target="${WORK}${dest_path}"
    mkdir -p "$(dirname "${target}")"
    cp -L "${bin_path}" "${target}"
    chmod 755 "${target}"

    (ldd "${bin_path}" 2>/dev/null || true) | awk '
        /=> \// { print $3 }
        /^\t\// { print $1 }
    ' | while read -r lib; do
        [ -f "${lib}" ] || continue
        local lib_dest="${WORK}${lib}"
        if [ ! -e "${lib_dest}" ]; then
            mkdir -p "$(dirname "${lib_dest}")"
            cp -L "${lib}" "${lib_dest}"
        fi
    done
}

copy_bin_with_libs /bin/busybox /bin/busybox
# BusyBox 애플릿 심볼릭 링크 생성 (busybox 자체를 덮어쓰지 않도록 제외)
for cmd in $(/bin/busybox --list); do
    [ "${cmd}" = "busybox" ] && continue
    ln -sf /bin/busybox "${WORK}/bin/${cmd}"
done
ln -sf /bin/busybox "${WORK}/bin/sh"

# kmod (Ubuntu 24.04 .ko.zst 압축 모듈 로드용)
KMOD_BIN="$(command -v kmod)"
copy_bin_with_libs "${KMOD_BIN}" "/sbin/kmod"
rm -f "${WORK}/bin/modprobe" "${WORK}/bin/insmod" "${WORK}/bin/rmmod" "${WORK}/bin/lsmod" "${WORK}/bin/depmod"
for tool in modprobe insmod rmmod lsmod depmod; do
    ln -sf /sbin/kmod "${WORK}/sbin/${tool}"
done

# 핵심 유틸리티
copy_bin_with_libs "$(command -v nvme)" "/usr/sbin/nvme"
copy_bin_with_libs "$(command -v dmidecode)" "/usr/sbin/dmidecode"
copy_bin_with_libs "$(command -v curl)" "/usr/bin/curl"
copy_bin_with_libs "$(command -v jq)" "/usr/bin/jq"

# CA 인증서는 내부 HTTP 전용이므로 생략, 기본 /etc 파일 생성
cat > "${WORK}/etc/passwd" << 'EOF'
root:x:0:0:root:/root:/bin/sh
EOF
cat > "${WORK}/etc/group" << 'EOF'
root:x:0:
EOF

echo "[5/6] Copying kernel modules (NVMe, Ethernet, USB-Ethernet, HID)..."
MOD_DST="${WORK}/lib/modules/${KVER}"
mkdir -p "${MOD_DST}"
for meta in modules.order modules.builtin modules.builtin.modinfo modules.softdep; do
    [ -f "${MOD_SRC}/${meta}" ] && cp "${MOD_SRC}/${meta}" "${MOD_DST}/"
done

# 포함할 드라이버 카테고리
MOD_DIRS=(
    "kernel/drivers/nvme"
    "kernel/drivers/net/ethernet"
    "kernel/drivers/net/phy"
    "kernel/drivers/net/mdio"
    "kernel/drivers/net/pcs"
    "kernel/drivers/net/usb"
    "kernel/drivers/usb/core"
    "kernel/drivers/usb/common"
    "kernel/drivers/usb/host"
    "kernel/drivers/hid"
    "kernel/drivers/pci"
)

# 대상 모듈 목록 추출 후 modules.dep 기반 의존성까지 일괄 복사
python3 - "${MOD_SRC}" "${MOD_DST}" "${MOD_DIRS[@]}" << 'PYEOF'
import os
import shutil
import sys

mod_src, mod_dst = sys.argv[1], sys.argv[2]
mod_dirs = sys.argv[3:]

deps = {}
dep_file = os.path.join(mod_src, "modules.dep")
with open(dep_file, "r", encoding="utf-8") as f:
    for line in f:
        if ":" not in line:
            continue
        mod, reqs = line.split(":", 1)
        deps[mod.strip()] = [r for r in reqs.strip().split() if r]

selected = set()
for rel_dir in mod_dirs:
    full_dir = os.path.join(mod_src, rel_dir)
    if not os.path.isdir(full_dir):
        continue
    for root, _, files in os.walk(full_dir):
        for fn in files:
            if ".ko" in fn:
                rel = os.path.relpath(os.path.join(root, fn), mod_src)
                selected.add(rel)

# 전이적 의존성 해결
queue = list(selected)
while queue:
    m = queue.pop()
    for r in deps.get(m, []):
        if r not in selected:
            selected.add(r)
            queue.append(r)

for rel in sorted(selected):
    src = os.path.join(mod_src, rel)
    dst = os.path.join(mod_dst, rel)
    if os.path.isfile(src):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

print(f"    -> Copied kernel modules: {len(selected)}")
PYEOF

depmod -b "${WORK}" "${KVER}"

# Realtek / Intel 유선 NIC 펌웨어 복사 (존재 시)
for fw_dir in rtl_nic e100 tigon bnx2; do
    if [ -d "/lib/firmware/${fw_dir}" ]; then
        mkdir -p "${WORK}/lib/firmware"
        cp -a "/lib/firmware/${fw_dir}" "${WORK}/lib/firmware/"
    fi
done

# udhcpc 콜백 스크립트
cat > "${WORK}/etc/udhcpc.script" << 'EOF'
#!/bin/sh
case "$1" in
    deconfig)
        ip addr flush dev "$interface" 2>/dev/null || true
        ip link set dev "$interface" up 2>/dev/null || true
        ;;
    bound|renew)
        ip addr flush dev "$interface" 2>/dev/null || true
        ip addr add "$ip/$mask" dev "$interface"
        ip link set dev "$interface" up
        if [ -n "${router:-}" ]; then
            ip route replace default via "$router" dev "$interface" 2>/dev/null || true
        fi
        ;;
esac
EOF
chmod 755 "${WORK}/etc/udhcpc.script"

# PID 1 초기화 스크립트 (/init)
cat > "${WORK}/init" << EOF
#!/bin/sh
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
mount -t tmpfs tmpfs /tmp
mount -t tmpfs tmpfs /run

clear
echo "=========================================================="
echo "  Diskwipe Lightweight Secure Boot Environment"
echo "=========================================================="
echo "[1/3] Loading NVMe & Network drivers..."

modprobe -q nvme 2>/dev/null || true
for _ in 1 2; do
    find /sys/devices -name modalias -type f -exec cat {} + 2>/dev/null | sort -u | while read -r alias; do
        modprobe -b -q "\$alias" 2>/dev/null || true
    done
    sleep 2
done

echo "[2/3] Acquiring IP via DHCP..."
ip link set lo up 2>/dev/null || true

SERVER_URL="${SERVER_URL}"
NET_OK=0
for attempt in 1 2 3 4 5 6; do
    for iface in \$(ls /sys/class/net 2>/dev/null); do
        [ "\$iface" = "lo" ] && continue
        ip link set "\$iface" up 2>/dev/null || true
        udhcpc -n -q -t 4 -T 2 -i "\$iface" -s /etc/udhcpc.script >/dev/null 2>&1 || true
        if curl -fsS -m 3 "\${SERVER_URL}/health" >/dev/null 2>&1; then
            echo "  -> Connected via \$iface (attempt \$attempt)"
            NET_OK=1
            break
        fi
    done
    [ "\$NET_OK" -eq 1 ] && break
    sleep 2
done

if [ "\$NET_OK" -ne 1 ]; then
    echo "[ERROR] Cannot reach Diskwipe server (\${SERVER_URL})."
    echo "        Check Ethernet cable, switch VLAN, and DHCP server."
    exec /bin/sh
fi

echo "[3/3] Fetching and running wipe.sh..."
if curl -fsSL -m 15 "\${SERVER_URL}/sanitize/wipe.sh" -o /tmp/wipe.sh; then
    chmod +x /tmp/wipe.sh
    /tmp/wipe.sh
else
    echo "[ERROR] Failed to download \${SERVER_URL}/sanitize/wipe.sh"
    exec /bin/sh
fi

# wipe.sh가 종료된 뒤에도 PID 1 종료로 인한 커널 패닉 방지
echo "[INFO] Execution finished. System halted."
while true; do sleep 60; done
EOF
chmod 755 "${WORK}/init"

echo "[6/6] Verifying rootfs and packaging initrd.img (gzip)..."
chmod 755 "${WORK}"
chroot "${WORK}" /bin/sh -c 'nvme --version >/dev/null && jq --version >/dev/null && curl --version >/dev/null && dmidecode --version >/dev/null'
OUT_INITRD="${HTTP_DIR}/initrd.img"
(
    cd "${WORK}"
    find . -print0 | cpio --null -ov --format=newc 2>/dev/null | gzip -9 > "${OUT_INITRD}"
)
gzip -t "${OUT_INITRD}"
chmod 644 "${OUT_INITRD}"

echo ""
echo "=========================================================="
echo "  Build complete!"
ls -lh "${TFTP_DIR}/bootx64.efi" "${TFTP_DIR}/grubx64.efi" "${HTTP_DIR}/vmlinuz" "${OUT_INITRD}"
echo "=========================================================="
