import pytest
from fastapi import HTTPException

from de_assistant.api.auth import require_token
from de_assistant.config import settings


@pytest.mark.parametrize("value", ["", "1991", " " * 32])
def test_unconfigured_api_is_closed(monkeypatch, value) -> None:
    monkeypatch.setattr(settings, "app_token", value)
    with pytest.raises(HTTPException) as exc:
        require_token("Bearer " + value)
    assert exc.value.status_code == 503


def test_rejects_missing_or_wrong_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_token", "synthetic-owner-api-token-for-tests")
    for header in (None, "Bearer wrong", "synthetic-owner-api-token-for-tests"):
        with pytest.raises(HTTPException) as exc:
            require_token(header)
        assert exc.value.status_code == 401


def test_accepts_correct_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_token", "synthetic-owner-api-token-for-tests")
    require_token("Bearer synthetic-owner-api-token-for-tests")
