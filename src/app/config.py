"""Configuration, read once at import and validated loudly.

A missing setting aborts startup. A scaffold that serves pages it cannot authenticate
is worse than one that refuses to start, because the failure surfaces later and
somewhere else.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigError(RuntimeError):
    """Raised when required configuration is absent or unusable."""


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(
            f"{name} is not set. The app cannot start without it. "
            f"Copy .env.example to .env, or run `make up` which supplies it."
        )
    return value


@dataclass(frozen=True, slots=True)
class Settings:
    database_url: str
    oidc_issuer: str
    oidc_internal_base: str
    oidc_client_id: str
    oidc_client_secret: str
    base_url: str
    admin_role: str

    @property
    def callback_url(self) -> str:
        return f"{self.base_url}/auth/callback"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=_required("APP_DATABASE_URL"),
            oidc_issuer=_required("APP_OIDC_ISSUER").rstrip("/"),
            oidc_internal_base=_required("APP_OIDC_INTERNAL_BASE").rstrip("/"),
            oidc_client_id=_required("APP_OIDC_CLIENT_ID"),
            oidc_client_secret=_required("APP_OIDC_CLIENT_SECRET"),
            base_url=_required("APP_BASE_URL").rstrip("/"),
            admin_role=os.environ.get("APP_ADMIN_ROLE", "app-admin"),
        )
