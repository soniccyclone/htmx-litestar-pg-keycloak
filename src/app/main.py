"""Application entry point.

Startup is deliberately strict: missing configuration, an unreachable database, or an
unreachable identity provider all abort before the server begins serving. A scaffold
that renders pages it cannot authenticate hides the failure until later and elsewhere.
"""
from __future__ import annotations

import logging
from pathlib import Path

from litestar import Litestar
from litestar.contrib.jinja import JinjaTemplateEngine
from litestar.datastructures import State
from litestar.exceptions import NotAuthorizedException, PermissionDeniedException
from litestar.static_files import create_static_files_router
from litestar.template.config import TemplateConfig
from litestar_htmx import HTMXPlugin, HTMXRequest

from app import db
from app.auth import forbidden_handler, require_session, unauthorized_handler
from app.config import ConfigError, Settings
from app.kcadmin import KeycloakAdmin
from app.oidc import OidcClient, OidcError
from app.routes import auth_routes, pages
from app.routes.admin import AdminController

logger = logging.getLogger("app")
HERE = Path(__file__).parent


async def _verify_dependencies(app: Litestar) -> None:
    settings: Settings = app.state.settings
    client: OidcClient = app.state.oidc

    from sqlalchemy import text
    try:
        async with db.engine().connect() as conn:
            await conn.execute(text("select 1"))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"cannot reach the database at {settings.database_url.split('@')[-1]}: {exc}"
        ) from exc

    try:
        client.discover()
    except OidcError as exc:
        raise RuntimeError(str(exc)) from exc

    logger.info("startup checks passed: database and identity provider reachable")


def create_app() -> Litestar:
    settings = Settings.from_env()
    db.init_engine(settings.database_url)
    oidc = OidcClient.from_settings(settings)
    kcadmin = KeycloakAdmin.from_settings(settings)

    from app.routes.pages import healthz

    return Litestar(
        route_handlers=[
            healthz,
            pages.index, pages.dashboard, pages.greeting_fragment,
            auth_routes.login, auth_routes.callback, auth_routes.logout,
            AdminController,
            create_static_files_router(path="/static", directories=[HERE / "static"],
                                       opt={"public": True}, name="static"),
        ],
        guards=[require_session],
        exception_handlers={
            NotAuthorizedException: unauthorized_handler,
            PermissionDeniedException: forbidden_handler,
        },
        template_config=TemplateConfig(directory=HERE / "templates", engine=JinjaTemplateEngine),
        plugins=[HTMXPlugin()],
        request_class=HTMXRequest,
        on_startup=[_verify_dependencies],
        state=State({"settings": settings, "oidc": oidc, "kcadmin": kcadmin}),
    )


def app_factory() -> Litestar:
    """Entry point for the Litestar CLI.

    Deliberately a factory rather than a module-level `app = create_app()`: building the
    application at import time gives the module a side effect, so anything that imports
    it -- a test, a script, `alembic` -- pays for full construction and dies with
    SystemExit when configuration is absent.
    """
    try:
        return create_app()
    except ConfigError as exc:
        raise SystemExit(f"[fatal] {exc}") from exc
