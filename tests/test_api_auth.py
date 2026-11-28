import pytest
from fastapi import HTTPException

from de_assistant.api.auth import require_token
from de_assistant.config import settings


def test_open_when_no_token_configured(monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_token", "")
    require_token(None)


def test_rejects_missing_or_wrong_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_token", "secret")
    for header in (None, "Bearer wrong", "secret"):
        with pytest.raises(HTTPException) as exc:
            require_token(header)
        assert exc.value.status_code == 401


def test_accepts_correct_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_token", "secret")
    require_token("Bearer secret")
