import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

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
        self.assertNotIn(' ', os.path.basename(created_path))
        self.assertEqual(diskwipe_app._safe_filename_part('Latitude 5520', 'UnknownModel'), 'Latitude_5520')

    def test_invalid_timestamp_returns_400(self):
        payload = {"pc_serial": "SN1", "start_time": "not-a-date"}
        for endpoint in ('/api/start_certificate', '/api/delete_wiping_certificate'):
            res = self.client.post(endpoint, json=payload)
            self.assertEqual(res.status_code, 400)

    def test_load_config_prompts_and_reloads(self):
        cfg_path = os.path.join(self.tmpdir.name, 'config.xml')
        with patch('builtins.input', side_effect=['Acme & Co', 'IT Infra']):
            company, dept = diskwipe_app.load_config(cfg_path, allow_prompt=True)
        self.assertEqual((company, dept), ('Acme & Co', 'IT Infra'))
        self.assertTrue(os.path.exists(cfg_path))

        # 저장된 config.xml에서 다시 읽는지 확인
        self.assertEqual(diskwipe_app.load_config(cfg_path, allow_prompt=False), ('Acme & Co', 'IT Infra'))

    def test_s3_upload_and_delete(self):
        fake_s3 = MagicMock()
        fake_boto3 = MagicMock()
        fake_boto3.client.return_value = fake_s3

        payload = {
            "pc_serial": "S3_SN_1",
            "pc_model": "ModelS3",
            "start_time": "2026-12-12T10:00:00",
            "end_time": "2026-12-12T10:30:00",
        }
        with patch.dict(os.environ, {"S3_BUCKET": "my-wipe-bucket", "S3_PREFIX": "certs"}):
            with patch.dict(sys.modules, {"boto3": fake_boto3}):
                res1 = self.client.post('/api/start_certificate', json=payload)
                self.assertEqual(res1.status_code, 200)
                fake_s3.upload_file.assert_called_once()
                _, bucket, key = fake_s3.upload_file.call_args[0]
                self.assertEqual(bucket, "my-wipe-bucket")
                self.assertEqual(key, "certs/2026/12/2026-12-12-10-00_ModelS3_S3_SN_1_wiping.pdf")

                res2 = self.client.post('/api/delete_wiping_certificate', json=payload)
                self.assertEqual(res2.status_code, 200)
                fake_s3.delete_object.assert_called_once_with(
                    Bucket="my-wipe-bucket",
                    Key="certs/2026/12/2026-12-12-10-00_ModelS3_S3_SN_1_wiping.pdf",
                )

    def test_encrypted_s3_vault_roundtrip(self):
        import s3_vault
        key_path = os.path.join(self.tmpdir.name, 'master.key')
        enc_path = os.path.join(self.tmpdir.name, 's3.enc')
        cfg = {
            "S3_BUCKET": "enc-bucket",
            "S3_PREFIX": "certs",
            "AWS_ACCESS_KEY_ID": "AKIA_TEST",
            "AWS_SECRET_ACCESS_KEY": "SECRET_TEST",
            "AWS_DEFAULT_REGION": "ap-northeast-2",
        }
        s3_vault.encrypt_s3_config(cfg, enc_path, key_path)
        with open(enc_path, 'rb') as f:
            raw = f.read()
        self.assertNotIn(b"SECRET_TEST", raw)
        self.assertNotIn(b"enc-bucket", raw)

        loaded = s3_vault.load_s3_config(enc_path=enc_path, key_path=key_path)
        self.assertEqual(loaded, cfg)


if __name__ == '__main__':
    unittest.main()
