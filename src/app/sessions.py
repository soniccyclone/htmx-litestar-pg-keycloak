"""Server-side sessions, stored in the application's own Postgres.

The browser holds an opaque id in a cookie and nothing else. Access and refresh tokens
stay here. Litestar ships file, memory, redis and valkey stores and no Postgres store;
rather than force structured token state through that byte-oriented interface, this is a
typed table, which keeps expiry a real timestamp column that can be indexed and queried.
"""
from __future__ import annotations

import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update

from app import db
from app.models import AppSession

COOKIE_NAME = "app_session"
_REFRESH_SKEW = timedelta(seconds=20)


def _ensure_engine() -> None:
    """Tests and one-off scripts reach these helpers without going through app startup."""
    try:
        db.engine()
    except RuntimeError:
        url = os.environ.get("APP_DATABASE_URL")
        if not url:
            raise
        db.init_engine(url)


def new_session_id() -> str:
    return secrets.token_urlsafe(32)


async def create_session(*, tokens: dict[str, Any], claims: dict[str, Any]) -> str:
    _ensure_engine()
    from app.oidc import roles_from_claims

    now = datetime.now(UTC)
    sid = new_session_id()
    row = AppSession(
        id=sid,
        subject=claims["sub"],
        username=claims.get("preferred_username", ""),
        display_name=" ".join(x for x in (claims.get("given_name"), claims.get("family_name")) if x)
        or claims.get("preferred_username", ""),
        roles=",".join(sorted(roles_from_claims(claims))),
        access_token=tokens["access_token"],
        refresh_token=tokens.get("refresh_token", ""),
        id_token=tokens.get("id_token", ""),
        access_expires_at=now + timedelta(seconds=int(tokens.get("expires_in", 300))),
        created_at=now,
        last_seen_at=now,
    )
    async for s in db.session():
        s.add(row)
        await s.commit()
        break
    return sid


async def read_session_row(sid: str) -> dict[str, Any] | None:
    _ensure_engine()
    async for s in db.session():
        row = (await s.execute(select(AppSession).where(AppSession.id == sid))).scalar_one_or_none()
        if row is None:
            return None
        return {
            "id": row.id, "subject": row.subject, "username": row.username,
            "display_name": row.display_name,
            "roles": set(filter(None, row.roles.split(","))),
            "access_token": row.access_token, "refresh_token": row.refresh_token,
            "id_token": row.id_token, "access_expires_at": row.access_expires_at,
        }
    return None


async def delete_session(sid: str) -> None:
    _ensure_engine()
    async for s in db.session():
        await s.execute(delete(AppSession).where(AppSession.id == sid))
        await s.commit()
        break


async def delete_sessions_for_subject(subject: str) -> int:
    """Used when an admin forces a user's sign-out."""
    _ensure_engine()
    async for s in db.session():
        r = await s.execute(delete(AppSession).where(AppSession.subject == subject))
        await s.commit()
        return r.rowcount or 0
    return 0


async def store_refreshed(sid: str, tokens: dict[str, Any]) -> None:
    _ensure_engine()
    now = datetime.now(UTC)
    async for s in db.session():
        await s.execute(update(AppSession).where(AppSession.id == sid).values(
            access_token=tokens["access_token"],
            refresh_token=tokens.get("refresh_token") or AppSession.refresh_token,
            access_expires_at=now + timedelta(seconds=int(tokens.get("expires_in", 300))),
            last_seen_at=now,
        ))
        await s.commit()
        break


def needs_refresh(access_expires_at: datetime) -> bool:
    exp = access_expires_at if access_expires_at.tzinfo else access_expires_at.replace(tzinfo=UTC)
    return datetime.now(UTC) + _REFRESH_SKEW >= exp


async def force_expire_access_token(sid: str) -> None:
    """Test seam: push the stored expiry into the past so the next request must refresh."""
    _ensure_engine()
    async for s in db.session():
        await s.execute(update(AppSession).where(AppSession.id == sid).values(
            access_expires_at=datetime.now(UTC) - timedelta(minutes=5)))
        await s.commit()
        break
