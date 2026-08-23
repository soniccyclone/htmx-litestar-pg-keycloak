"""Tables, as typed descriptions of literal rows.

No `relationship()` anywhere, deliberately. Where a foreign key exists it is declared so
the database enforces it, but traversing one is always an explicit join written where it
is needed. That keeps every query the code issues visible at the call site and makes an
invisible N+1 impossible to write by accident.

Note that neither table below carries a foreign key: both reference users, and users live
in the identity provider, not here.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class AppSession(Base):
    """A signed-in browser session. Tokens live here, on the server, never in the browser.

    The browser holds only `id`, in an opaque cookie. Refresh tokens in particular must
    not leave the server.
    """

    __tablename__ = "app_session"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject: Mapped[str] = mapped_column(String(64), index=True)
    username: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(255), default="")
    roles: Mapped[str] = mapped_column(Text, default="")  # comma-separated; read via role_set()

    access_token: Mapped[str] = mapped_column(Text)
    refresh_token: Mapped[str] = mapped_column(Text)
    id_token: Mapped[str] = mapped_column(Text)
    access_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Note(Base):
    """An example of application data keyed by the provider's user id.

    Present to demonstrate the rule rather than because the scaffold needs notes: the
    subject column is a foreign key to nothing local, because users live in the identity
    provider and are never mirrored here.
    """

    __tablename__ = "note"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    subject: Mapped[str] = mapped_column(String(64), index=True)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


Index("ix_app_session_subject_seen", AppSession.subject, AppSession.last_seen_at)
