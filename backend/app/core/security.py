"""Security utilities: token creation, verification, encryption, webhook validation."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24  # 24 hours
OAUTH_STATE_MAX_AGE_SECONDS = 10 * 60  # OAuth round-trips start within 10 minutes


class ConfigurationError(RuntimeError):
    """Raised when an optional integration is used but not configured."""


# ------ OAuth state (signed, expiring, stateless) ------

def _state_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt="oauth-state")


def generate_state_token(extra: Optional[dict] = None) -> str:
    """Return a signed OAuth state token that expires server-side."""
    payload = {"nonce": secrets.token_urlsafe(16)}
    if extra:
        payload.update(extra)
    return _state_serializer().dumps(payload)


def verify_state_token(
    token: str, max_age: int = OAUTH_STATE_MAX_AGE_SECONDS
) -> bool:
    """Return True when the OAuth state token is authentic and unexpired."""
    if not token:
        return False
    try:
        _state_serializer().loads(token, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return False
    return True


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


# ------ GitHub token encryption at rest ------

_fernet: Optional[Fernet] = None


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        if not settings.ENCRYPTION_KEY:
            raise ConfigurationError(
                "ENCRYPTION_KEY is not configured. Generate one with: "
                "python -c \"from cryptography.fernet import Fernet; "
                "print(Fernet.generate_key().decode())\""
            )
        try:
            _fernet = Fernet(settings.ENCRYPTION_KEY.encode())
        except (ValueError, TypeError) as exc:
            raise ConfigurationError("ENCRYPTION_KEY is not a valid Fernet key") from exc
    return _fernet


def encrypt_token(token: str) -> str:
    """Encrypt a GitHub access token before storing in the database."""
    return _get_fernet().encrypt(token.encode()).decode()


def decrypt_token(encrypted: str) -> str:
    """Decrypt a stored GitHub access token."""
    return _get_fernet().decrypt(encrypted.encode()).decode()


def decrypt_or_plaintext(value: str) -> str:
    """Support values written before webhook secrets were encrypted.

    This fallback only matters for databases created by an early development
    build. New values are always encrypted before they are persisted.
    """
    try:
        return decrypt_token(value)
    except (InvalidToken, ConfigurationError):
        return value


# ------ GitHub webhook signature validation ------

def validate_github_signature(
    payload_body: bytes,
    signature_header: str,
    secret: Optional[str] = None,
) -> bool:
    """Validate a GitHub webhook payload against an HMAC-SHA256 signature.

    ``secret`` may be supplied for per-repository webhook secrets. If omitted,
    the application-level webhook secret is used.
    """
    if not signature_header or not signature_header.startswith("sha256="):
        return False

    signing_secret = secret if secret is not None else settings.GITHUB_WEBHOOK_SECRET
    if not signing_secret:
        return False

    expected_sig = signature_header[len("sha256="):]
    mac = hmac.new(
        signing_secret.encode(),
        msg=payload_body,
        digestmod=hashlib.sha256,
    )
    computed_sig = mac.hexdigest()
    return hmac.compare_digest(computed_sig, expected_sig)
