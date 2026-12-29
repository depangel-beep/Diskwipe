#!/bin/sh
set -u

SERVER_URL="http://192.168.10.10"

PC_MFG=$(dmidecode -s system-manufacturer 2>/dev/null | xargs || echo "N/A")
PC_MODEL=$(dmidecode -s system-product-name 2>/dev/null | xargs || echo "UnknownModel")
PC_SERIAL=$(dmidecode -s system-serial-number 2>/dev/null | xargs || echo "UNKNOWN")

DEV="/dev/nvme0"
if [ ! -e "$DEV" ]; then
    clear
    echo "=========================================================="
    echo " [!] WARNING: $DEV not found!"
    echo "     BIOS Storage mode is likely RAID (VMD/RST) or no NVMe."
    echo ""
    echo "     1. Reboot and enter BIOS/UEFI Setup."
    echo "     2. Change Storage/SATA mode from RAID to AHCI/NVMe."
    echo "     3. Save changes and reboot to run Diskwipe again."
    echo "=========================================================="
    while true; do sleep 60; done
fi

CTRL_JSON=$(nvme id-ctrl "$DEV" -o json 2>/dev/null || echo "{}")
DISK_MODEL=$(printf '%s' "$CTRL_JSON" | jq -r '(.mn // "N/A") | gsub("^\\s+|\\s+$"; "")')
DISK_SERIAL=$(printf '%s' "$CTRL_JSON" | jq -r '(.sn // "N/A") | gsub("^\\s+|\\s+$"; "")')

echo "=========================================================="
echo "  PC   : $PC_MFG / $PC_MODEL ($PC_SERIAL)"
echo "  Disk : $DISK_MODEL ($DISK_SERIAL)"
echo "=========================================================="

START_TIME=$(date -u +"%Y-%m-%dT%H:%M:%S+00:00")
if nvme sanitize "$DEV" -a 2 >/dev/null 2>&1; then
    WIPE_METHOD="NIST 800-88 Purge (NVMe Block Erase)"
elif nvme sanitize "$DEV" -a 4 >/dev/null 2>&1; then
    WIPE_METHOD="NIST 800-88 Purge (NVMe Crypto Erase)"
else
    echo "[ERROR] NVMe sanitize (-a 2 / -a 4) is not supported or failed on $DEV."
    while true; do sleep 60; done
fi

echo "  Method: $WIPE_METHOD"

post_json() {
    endpoint="$1"
    payload="$2"
    curl -fsS -m 15 -X POST "${SERVER_URL}${endpoint}" \
        -H "Content-Type: application/json" -d "$payload" >/dev/null || true
}

START_JSON=$(jq -n \
    --arg pc_manufacturer "$PC_MFG" \
    --arg pc_model "$PC_MODEL" \
    --arg pc_serial "$PC_SERIAL" \
    --arg disk_model "$DISK_MODEL" \
    --arg disk_serial "$DISK_SERIAL" \
    --arg start_time "$START_TIME" \
    --arg wipe_method "$WIPE_METHOD" \
    '{pc_manufacturer:$pc_manufacturer, pc_model:$pc_model, pc_serial:$pc_serial,
      disk_model:$disk_model, disk_serial:$disk_serial,
      start_time:$start_time, wipe_method:$wipe_method}')

post_json "/api/start_certificate" "$START_JSON"

echo "  Sanitizing $DEV ... please wait."
# 완료 대기 (구버전 nvme-cli의 숫자 sstat 및 신버전 nvme-cli의 객체 sstat 모두 지원)
# 반환값: 1=완료, 2=진행중, 3=실패
while true; do
    STATE=$(nvme sanitize-log "$DEV" -o json 2>/dev/null | jq -r '
        (.. | objects | .sstat? // empty) |
        if type == "number" then (. % 8)
        elif type == "object" then
            (.status // .sanitize_status // empty) |
            if type == "number" then (. % 8)
            elif type == "string" then
                if test("completed successfully|completed"; "i") then 1
                elif test("failed"; "i") then 3
                else 2 end
            else 2 end
        else empty end
    ' 2>/dev/null | head -n 1)
    if [ "$STATE" = "1" ]; then
        break
    elif [ "$STATE" = "3" ]; then
        echo "[ERROR] NVMe sanitize failed on $DEV"
        while true; do sleep 60; done
    fi
    sleep 3
done

END_TIME=$(date -u +"%Y-%m-%dT%H:%M:%S+00:00")
END_JSON=$(jq -n \
    --arg pc_manufacturer "$PC_MFG" \
    --arg pc_model "$PC_MODEL" \
    --arg pc_serial "$PC_SERIAL" \
    --arg disk_model "$DISK_MODEL" \
    --arg disk_serial "$DISK_SERIAL" \
    --arg start_time "$START_TIME" \
    --arg end_time "$END_TIME" \
    --arg wipe_method "$WIPE_METHOD" \
    '{pc_manufacturer:$pc_manufacturer, pc_model:$pc_model, pc_serial:$pc_serial,
      disk_model:$disk_model, disk_serial:$disk_serial,
      start_time:$start_time, end_time:$end_time, wipe_method:$wipe_method}')

if curl -fsS -m 15 -X POST "${SERVER_URL}/api/create_certificate" \
    -H "Content-Type: application/json" -d "$END_JSON" >/dev/null; then
    post_json "/api/delete_wiping_certificate" "$START_JSON"
fi

echo "  [OK] Sanitize & Certificate completed. Powering off..."
sleep 2
poweroff -f
