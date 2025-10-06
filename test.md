### 작업 시작 (start_wipe) 테스트

curl -X POST http://127.0.0.1:5000/api/start_wipe \
-H "Content-Type: application/json" \
-d '{
    "pc_serial": "CURL_TEST_PC_001",
    "mac_address": "00:1A:2B:3C:4D:EE",
    "start_time": "'$(date -u +'%Y-%m-%dT%H:%M:%SZ')'",
    "pc_manufacturer": "TestCorp",
    "pc_model": "Virtual-Machine",
    "disk_manufacturer": "TestDrive",
    "disk_model": "Test-SSD-1TB",
    "disk_serial": "TEST_DRV_SN_001",
    "wipe_method": "3-Pass DoD (via cURL)"
}'

### 작업 완료 (end_wipe) 테스트

curl -X POST http://127.0.0.1:5000/api/end_wipe \
-H "Content-Type: application/json" \
-d '{
    "pc_serial": "CURL_TEST_PC_001",
    "pc_manufacturer": "TestCorp",
    "pc_model": "Virtual-Machine",
    "disk_manufacturer": "TestDrive",
    "disk_model": "Test-SSD-1TB",
    "disk_serial": "TEST_DRV_SN_001",
    "wipe_method": "3-Pass DoD (via cURL)",
    "end_time": "'$(date -u +'%Y-%m-%dT%H:%M:%SZ')'",
    "message": "Wipe process completed successfully (via cURL)."
}'
