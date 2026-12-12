import os
import tempfile
import unittest

import app as diskwipe_app


class CertificateApiTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.orig_save_path = diskwipe_app.PDF_SAVE_PATH
        diskwipe_app.PDF_SAVE_PATH = self.tmpdir.name
        self.client = diskwipe_app.app.test_client()

    def tearDown(self):
        diskwipe_app.PDF_SAVE_PATH = self.orig_save_path
        self.tmpdir.cleanup()

    def test_health(self):
        res = self.client.get('/health')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['status'], 'ok')

    def test_certificate_lifecycle(self):
        payload = {
            "pc_serial": "TEST_SERIAL_123",
            "pc_model": "Test_Model_X",
            "start_time": "2026-07-20T10:00:00",
            "disk_model": "Samsung SSD",
            "disk_serial": "S12345678",
            "wipe_method": "3 Passes DiskWipe",
        }

        res1 = self.client.post('/api/start_certificate', json=payload)
        self.assertEqual(res1.status_code, 200)
        wiping_path = res1.get_json()['path']
        self.assertTrue(os.path.exists(wiping_path))

        payload["end_time"] = "2026-07-20T11:30:00"
        res2 = self.client.post('/api/create_certificate', json=payload)
        self.assertEqual(res2.status_code, 200)
        self.assertTrue(os.path.exists(res2.get_json()['path']))

        res3 = self.client.post('/api/delete_wiping_certificate', json=payload)
        self.assertEqual(res3.status_code, 200)
        self.assertEqual(res3.get_json()['status'], 'success')
        self.assertFalse(os.path.exists(wiping_path))

    def test_special_chars_and_path_traversal_stay_safe(self):
        payload = {
            "pc_serial": "../../evil",
            "pc_model": "N/A & <Test>",
            "pc_manufacturer": "A&B <Corp>",
            "start_time": "2026-07-20T10:00:00",
            "end_time": "2026-07-20T11:30:00",
            "disk_model": "WD & <SSD>",
            "disk_serial": "SN<1&2>",
        }
        res = self.client.post('/api/create_certificate', json=payload)
        self.assertEqual(res.status_code, 200)
        created_path = os.path.abspath(res.get_json()['path'])
        self.assertTrue(created_path.startswith(os.path.abspath(self.tmpdir.name) + os.sep))
        self.assertTrue(os.path.exists(created_path))

    def test_invalid_timestamp_returns_400(self):
        payload = {"pc_serial": "SN1", "start_time": "not-a-date"}
        for endpoint in ('/api/start_certificate', '/api/delete_wiping_certificate'):
            res = self.client.post(endpoint, json=payload)
            self.assertEqual(res.status_code, 400)


if __name__ == '__main__':
    unittest.main()
