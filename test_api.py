import requests
import json
from datetime import datetime

base_url = "http://127.0.0.1:5001"

data = {
    "pc_serial": "TEST_SERIAL_123",
    "pc_model": "Test_Model_X",
    "start_time": "2026-07-20T10:00:00",
    "disk_model": "Samsung SSD",
    "disk_serial": "S12345678",
    "wipe_method": "3 Passes DiskWipe"
}

print("1. Testing /api/start_certificate")
res1 = requests.post(f"{base_url}/api/start_certificate", json=data)
print(res1.status_code, res1.text)

print("\n2. Testing /api/delete_wiping_certificate")
res2 = requests.post(f"{base_url}/api/delete_wiping_certificate", json=data)
print(res2.status_code, res2.text)

print("\n3. Testing /api/create_certificate")
data["end_time"] = "2026-07-20T11:30:00"
res3 = requests.post(f"{base_url}/api/create_certificate", json=data)
print(res3.status_code, res3.text)
