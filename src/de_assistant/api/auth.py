import hmac

from fastapi import Header, HTTPException

from de_assistant.config import settings


def require_token(authorization: str | None = Header(default=None)) -> None:
    """Protect endpoints with APP_TOKEN when it is set (public deployments)."""
    if not settings.app_token:
        return
    expected = f"Bearer {settings.app_token}"
    if not authorization or not hmac.compare_digest(authorization, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing token")
