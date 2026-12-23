"""Step 18: Key Vault loading falls back to .env, and the certificate expiry warning."""
import datetime as dt

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from intrusos import secrets


def _pem(tmp_path, days: int):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - dt.timedelta(days=30))
            .not_valid_after(now + dt.timedelta(days=days, hours=1)).sign(key, hashes.SHA256()))
    path = tmp_path / "kv.pem"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM))
    return str(path)


def test_cert_days_and_warning(tmp_path, monkeypatch):
    monkeypatch.setenv("AZURE_CLIENT_CERTIFICATE_PATH", _pem(tmp_path, 700))
    assert secrets.cert_days_left() == 700
    assert secrets.cert_warning() is None
    monkeypatch.setenv("AZURE_CLIENT_CERTIFICATE_PATH", _pem(tmp_path, 12))
    assert "expires in 12 days" in secrets.cert_warning()
    monkeypatch.setenv("AZURE_CLIENT_CERTIFICATE_PATH", _pem(tmp_path, -3))
    assert "EXPIRED" in secrets.cert_warning()


def test_no_certificate_no_warning(monkeypatch):
    monkeypatch.delenv("AZURE_CLIENT_CERTIFICATE_PATH", raising=False)
    assert secrets.cert_days_left() is None and secrets.cert_warning() is None


def test_unreachable_vault_keeps_env(monkeypatch):
    monkeypatch.setitem(secrets._status, "loaded", False)
    monkeypatch.setenv("KEYVAULT_URL", "https://does-not-exist.invalid/")
    monkeypatch.setenv("AZURE_TENANT_ID", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setenv("AZURE_CLIENT_ID", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setenv("AZURE_CLIENT_CERTIFICATE_PATH", "/nonexistent.pem")
    monkeypatch.setenv("DB_PASSWORD", "from-env")
    status = secrets.load()
    assert status["error"] and status["source"] == ".env"
    import os
    assert os.environ["DB_PASSWORD"] == "from-env"
