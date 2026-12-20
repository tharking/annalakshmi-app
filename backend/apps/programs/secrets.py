"""Encryption at rest for per-program channel secrets.

WhatsApp/Facebook/Instagram tokens entered by a Program Supervisor in
the app are stored Fernet-encrypted in the database, never in plain
text, and are write-only through the API (responses show only
configured/not-configured + masked last-4).

Key source, in order:
1. PROGRAM_SECRETS_ENCRYPTION_KEY env var — a Fernet key
   (``Fernet.generate_key()``). This is the production setting: set it
   once per deployment, back it up with the rest of the deployment
   secrets, and never rotate it without re-encrypting stored values.
2. Dev fallback derived from DJANGO_SECRET_KEY (SHA-256 -> Fernet key).
   Convenient locally; production validation warns if the dedicated
   key is missing so the fallback is a deliberate choice, not an
   accident.
"""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    key = getattr(settings, "PROGRAM_SECRETS_ENCRYPTION_KEY", "") or ""
    if key:
        return Fernet(key.encode() if isinstance(key, str) else key)
    digest = hashlib.sha256(
        f"program-secrets:{settings.SECRET_KEY}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext):
    """Encrypt a secret for storage. Empty stays empty."""
    if not plaintext:
        return ""
    return _fernet().encrypt(str(plaintext).encode()).decode()


def decrypt_secret(ciphertext):
    """Decrypt a stored secret. Returns '' for empty/undecryptable.

    Undecryptable (key changed) returns '' rather than raising, so a
    key rotation mistake degrades to 'not configured' + provider
    fallback instead of crashing sends; supervisors re-enter secrets.
    """
    if not ciphertext:
        return ""
    try:
        return _fernet().decrypt(str(ciphertext).encode()).decode()
    except (InvalidToken, ValueError):
        return ""


def mask_secret(plaintext):
    """Masked display for API responses: never reveal more than last-4."""
    if not plaintext:
        return ""
    tail = str(plaintext)[-4:]
    return f"••••{tail}" if len(str(plaintext)) > 4 else "••••"
