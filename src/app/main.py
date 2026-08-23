"""Application entry point."""
from __future__ import annotations

from litestar import Litestar, get
from litestar_htmx import HTMXPlugin, HTMXRequest

from app.config import Settings


@get("/healthz", sync_to_thread=False, opt={"public": True})
def healthz() -> dict[str, str]:
    """Liveness probe. Deliberately does not touch the database or the provider:
    it answers 'this process is serving', not 'the whole system is well'."""
    return {"status": "ok"}


def create_app() -> Litestar:
    settings = Settings.from_env()
    return Litestar(
        route_handlers=[healthz],
        plugins=[HTMXPlugin()],
        request_class=HTMXRequest,
        state={"settings": settings} if False else None,
    )


app = create_app()
