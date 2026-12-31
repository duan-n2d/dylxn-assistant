import hmac

from fastapi import Header, HTTPException

from de_assistant.config import settings


def require_token(authorization: str | None = Header(default=None)) -> None:
    """Separate machine credential for the private FastAPI server."""
    token = settings.app_token
    if len(token) < 32 or not token.isascii() or not token.isprintable() or token.strip() != token:
        raise HTTPException(status_code=503, detail="API authentication is not configured")
    expected = f"Bearer {token}"
    if (
        not authorization
        or not authorization.isascii()
        or not hmac.compare_digest(authorization, expected)
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing token")
