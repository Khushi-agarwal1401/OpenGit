"""Tests for webhook signature validation and deduplication."""
import hashlib
import hmac
import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.security import validate_github_signature


def make_signature(payload: bytes, secret: str) -> str:
    mac = hmac.new(secret.encode(), msg=payload, digestmod=hashlib.sha256)
    return f"sha256={mac.hexdigest()}"


def test_valid_signature():
    payload = b'{"action": "opened"}'
    secret = "test-secret"
    sig = make_signature(payload, secret)

    with patch("app.core.config.settings.GITHUB_WEBHOOK_SECRET", secret):
        assert validate_github_signature(payload, sig) is True


def test_invalid_signature():
    payload = b'{"action": "opened"}'
    sig = "sha256=invalidsignature000000000000000000000000000000000000000000000000"

    with patch("app.core.config.settings.GITHUB_WEBHOOK_SECRET", "test-secret"):
        assert validate_github_signature(payload, sig) is False


def test_missing_sha256_prefix():
    payload = b'{"action": "opened"}'
    sig = "invalidsig"
    with patch("app.core.config.settings.GITHUB_WEBHOOK_SECRET", "test-secret"):
        assert validate_github_signature(payload, sig) is False


def test_empty_signature():
    with patch("app.core.config.settings.GITHUB_WEBHOOK_SECRET", "test-secret"):
        assert validate_github_signature(b"payload", "") is False


def test_tampered_payload():
    original = b'{"action": "opened"}'
    tampered = b'{"action": "deleted"}'
    secret = "test-secret"
    sig = make_signature(original, secret)

    with patch("app.core.config.settings.GITHUB_WEBHOOK_SECRET", secret):
        assert validate_github_signature(tampered, sig) is False
