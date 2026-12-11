"""Environment-backed settings for the local MedChain simulation."""

import os
from urllib.parse import urlsplit


MONGODB_URL = os.getenv("MONGODB_URL", "mongodb://mongo:27017")
MONGODB_DB_NAME = os.getenv("MONGODB_DB_NAME", "medchain")
WEB_ORIGIN = os.getenv("WEB_ORIGIN", "http://localhost:5173")
MEDCHAIN_SIGNING_KEY_ID = os.getenv("MEDCHAIN_SIGNING_KEY_ID", "medchain-demo-key-01")
MEDCHAIN_SIGNING_PRIVATE_KEY_B64 = os.getenv("MEDCHAIN_SIGNING_PRIVATE_KEY_B64", "")
MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON = os.getenv("MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON", "{}")
MEDCHAIN_ENCRYPTION_KEY_ID = os.getenv("MEDCHAIN_ENCRYPTION_KEY_ID", "medchain-local-01")
MEDCHAIN_ENCRYPTION_KEYS_JSON = os.getenv("MEDCHAIN_ENCRYPTION_KEYS_JSON", "{}")
CHECKPOINT_DIR = os.getenv("CHECKPOINT_DIR", "/app/checkpoints")
DEMO_MODE = os.getenv("DEMO_MODE", "true").strip().lower() in {"1", "true", "yes"}
MEDCHAIN_DEMO_USERS_JSON = os.getenv("MEDCHAIN_DEMO_USERS_JSON", "{}")
MEDCHAIN_PUBLIC_BASE_URL = os.getenv("MEDCHAIN_PUBLIC_BASE_URL", "http://localhost:5173")
MONGODB_SERVER_SELECTION_TIMEOUT_MS = int(
    os.getenv("MONGODB_SERVER_SELECTION_TIMEOUT_MS", "2000")
)


def validate_web_origin(origin: str) -> str:
    """Accept one exact browser origin, never a wildcard or URL with a path."""
    parsed = urlsplit(origin)
    if (
        not origin
        or any(character.isspace() for character in origin)
        or parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or "*" in parsed.netloc
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or origin == "*"
    ):
        raise ValueError("WEB_ORIGIN must be a single HTTP(S) origin")
    try:
        parsed.port
    except ValueError:
        raise ValueError("WEB_ORIGIN must be a single HTTP(S) origin") from None
    return origin.rstrip("/")
