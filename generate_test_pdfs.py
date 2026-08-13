import sys
import os
from datetime import datetime
from app import generate_pdf_certificate

data = {
    "pc_serial": "TEST_SERIAL_123",
    "pc_model": "Test_Model_X",
    "start_time": "2026-07-20T10:00:00",
    "disk_model": "Samsung SSD",
    "disk_serial": "S12345678",
    "wipe_method": "3 Passes DiskWipe",
    "end_time": "2026-07-20T11:30:00"
}

wiping_pdf = generate_pdf_certificate(data, status='wiping')
completed_pdf = generate_pdf_certificate(data, status='completed')

print(f"Wiping: {wiping_pdf}")
print(f"Completed: {completed_pdf}")
