"""Encrypted S3 credential store (Fernet: AES-128-CBC + HMAC-SHA256).

Separates the encrypted credential blob (secrets/s3.enc) from the master key
(/etc/diskwipe/master.key on host -> /run/secrets/master.key:ro in container),
avoiding plaintext AWS keys in .env or docker-compose.yml.

Designed as a single provider module so swapping to HashiCorp Vault or
AWS Secrets Manager later only requires updating load_s3_config().
"""
import argparse
import json
import os
import sys

DEFAULT_ENC_PATH = os.environ.get('S3_ENC_PATH', '/app/secrets/s3.enc')
DEFAULT_KEY_PATH = os.environ.get('S3_KEY_PATH', '/run/secrets/master.key')


def _fernet_cls():
    from cryptography.fernet import Fernet
    return Fernet


def ensure_key(key_path: str) -> bytes:
    """Load existing Fernet master key or generate a new 256-bit key (chmod 600)."""
    if os.path.isfile(key_path):
        with open(key_path, 'rb') as f:
            return f.read().strip()

    key_dir = os.path.dirname(os.path.abspath(key_path))
    os.makedirs(key_dir, mode=0o700, exist_ok=True)
    key = _fernet_cls().generate_key()
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(key + b'\n')
    os.chmod(key_path, 0o600)
    return key


def encrypt_s3_config(cfg: dict, enc_path: str, key_path: str) -> None:
    """Encrypt S3 credential dict with Fernet and write to enc_path (chmod 600)."""
    key = ensure_key(key_path)
    token = _fernet_cls()(key).encrypt(json.dumps(cfg).encode('utf-8'))

    enc_dir = os.path.dirname(os.path.abspath(enc_path))
    os.makedirs(enc_dir, exist_ok=True)
    fd = os.open(enc_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(token + b'\n')
    os.chmod(enc_path, 0o600)


def decrypt_s3_config(enc_path: str, key_path: str) -> dict:
    """Decrypt S3 credential dict in memory."""
    with open(key_path, 'rb') as f:
        key = f.read().strip()
    with open(enc_path, 'rb') as f:
        token = f.read().strip()
    raw = _fernet_cls()(key).decrypt(token)
    data = json.loads(raw.decode('utf-8'))
    if not isinstance(data, dict):
        raise ValueError('Decrypted S3 config must be a JSON object.')
    return data


def load_s3_config(
    enc_path: str = DEFAULT_ENC_PATH,
    key_path: str = DEFAULT_KEY_PATH,
) -> dict:
    """Load S3 config from encrypted vault first, falling back to env vars."""
    if os.path.isfile(enc_path) and os.path.isfile(key_path):
        try:
            return decrypt_s3_config(enc_path, key_path)
        except Exception as e:
            print(f"[Vault] Warning: Failed to decrypt {enc_path} ({e}).")
            return {}

    bucket = os.environ.get('S3_BUCKET', '').strip()
    if not bucket:
        return {}
    return {
        'S3_BUCKET': bucket,
        'S3_PREFIX': os.environ.get('S3_PREFIX', '').strip(),
        'AWS_ACCESS_KEY_ID': os.environ.get('AWS_ACCESS_KEY_ID', '').strip(),
        'AWS_SECRET_ACCESS_KEY': os.environ.get('AWS_SECRET_ACCESS_KEY', '').strip(),
        'AWS_DEFAULT_REGION': os.environ.get('AWS_DEFAULT_REGION', 'ap-northeast-2').strip() or 'ap-northeast-2',
    }


def _cli() -> int:
    parser = argparse.ArgumentParser(description='Encrypt/verify Diskwipe S3 credentials.')
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_save = sub.add_parser('save', help='Read JSON config from stdin and write encrypted file.')
    p_save.add_argument('--key', required=True, help='Path to master key file')
    p_save.add_argument('--out', required=True, help='Path to encrypted output file')

    p_check = sub.add_parser('check', help='Verify encrypted file can be decrypted (prints bucket only).')
    p_check.add_argument('--key', required=True, help='Path to master key file')
    p_check.add_argument('--in', dest='inp', required=True, help='Path to encrypted file')

    args = parser.parse_args()
    if args.cmd == 'save':
        payload = json.loads(sys.stdin.read())
        encrypt_s3_config(payload, args.out, args.key)
        print(f"[Vault] Encrypted S3 config saved to {args.out} (key: {args.key})")
        return 0
    if args.cmd == 'check':
        cfg = decrypt_s3_config(args.inp, args.key)
        print(f"[Vault] OK (bucket={cfg.get('S3_BUCKET', '')}, region={cfg.get('AWS_DEFAULT_REGION', '')})")
        return 0
    return 1


if __name__ == '__main__':
    raise SystemExit(_cli())
