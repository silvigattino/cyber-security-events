"""Step 18: passwords from Azure Key Vault instead of .env.

If KEYVAULT_URL is set, the passwords are read from the vault when the program starts and put
in the environment, so the rest of the code (db.connect, notify) keeps reading DB_PASSWORD etc.
If the vault cannot be reached, whatever is in .env is used (if anything) and the error is
printed once: a vault outage never stops the detection by itself.

The server is not an Azure machine, so it signs in to Azure with a service principal and a
certificate (PEM file, private key included), readable only inside the containers:
    KEYVAULT_URL=https://<vault>.vault.azure.net/
    AZURE_TENANT_ID=...   AZURE_CLIENT_ID=...
    AZURE_CLIENT_CERTIFICATE_PATH=/app/secrets/kv-intrusos.pem
The certificate expires (2 years): cert_days_left() feeds the warning in the daily email and the
dashboard from CERT_WARN_DAYS before.
"""
import datetime as dt
import os
from pathlib import Path

from dotenv import load_dotenv

from .config import ROOT

# Environment variable  <-  secret name in the vault (names in a vault use hyphens)
SECRETS = {
    "DB_PASSWORD": "db-password",
    "DASHBOARD_PASSWORD": "dashboard-password",
    "SMTP_PASSWORD": "smtp-password",
}
CERT_WARN_DAYS = 30
_status = {"loaded": False, "source": ".env", "error": None}


def load() -> dict:
    """Put the vault's passwords in os.environ (once per process). Returns where they came from."""
    if _status["loaded"]:
        return _status
    _status["loaded"] = True
    load_dotenv(ROOT / ".env")
    url = os.getenv("KEYVAULT_URL", "").strip()
    if not url:
        return _status
    try:
        from azure.identity import CertificateCredential
        from azure.keyvault.secrets import SecretClient
        credential = CertificateCredential(os.environ["AZURE_TENANT_ID"], os.environ["AZURE_CLIENT_ID"],
                                           certificate_path=os.environ["AZURE_CLIENT_CERTIFICATE_PATH"])
        client = SecretClient(vault_url=url, credential=credential)
        found = 0
        for var, name in SECRETS.items():
            try:
                os.environ[var] = client.get_secret(name).value
                found += 1
            except Exception as e:                       # one missing secret: keep the .env value
                if type(e).__name__ != "ResourceNotFoundError":
                    raise
        _status["source"] = f"Key Vault ({found} of {len(SECRETS)} secrets)"
        print(f"Passwords from {_status['source']}", flush=True)
    except Exception as e:
        _status["error"] = f"{type(e).__name__}: {str(e).splitlines()[0][:300]}"
        print(f"Key Vault not reached, using .env instead: {_status['error']}", flush=True)
    return _status


def cert_days_left(path: str | None = None) -> int | None:
    """Days until the Key Vault certificate expires, or None if there is no certificate."""
    path = path or os.getenv("AZURE_CLIENT_CERTIFICATE_PATH", "").strip()
    if not path or not Path(path).exists():
        return None
    from cryptography import x509
    cert = x509.load_pem_x509_certificate(Path(path).read_bytes())   # the first certificate in the PEM
    return (cert.not_valid_after_utc - dt.datetime.now(dt.timezone.utc)).days


def cert_warning() -> str | None:
    """Text of the expiry warning, or None while there are more than CERT_WARN_DAYS days left."""
    try:
        days = cert_days_left()
    except Exception as e:
        return f"The Key Vault certificate cannot be read ({type(e).__name__}). Check secrets/ on the server."
    if days is None or days > CERT_WARN_DAYS:
        return None
    if days < 0:
        return ("The Key Vault certificate EXPIRED: passwords come from .env (if any). "
                "Renew it: see 'Renew the Key Vault certificate' in guia_despliegue.md.")
    return (f"The Key Vault certificate expires in {days} days. "
            "Renew it: see 'Renew the Key Vault certificate' in guia_despliegue.md.")
