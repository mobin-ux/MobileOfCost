from __future__ import annotations

import secrets

from fastapi import Header, HTTPException, status

from app.settings import get_settings


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    """Protects mutating endpoints when POM_ADMIN_TOKEN is set (always set it in production)."""
    expected = get_settings().admin_token
    if not expected:
        return
    if not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid admin token")
