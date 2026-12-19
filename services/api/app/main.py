"""OWNER: M1. DO NOT EDIT TO ADD ROUTES. Routers are auto-discovered from app/domains/<domain>/router.py.
Each domain exposes `router = APIRouter(...)`; mounted under /v1. Platform routes (ledger, evidence packs, SSE)
live in app/core/router.py (M1)."""
import importlib
import pkgutil

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import domains
from app.core import all_models, telemetry  # noqa: F401  (all_models: complete metadata)
from app.core.config import settings


def create_app() -> FastAPI:
    app = FastAPI(title="CivicTrack API", version="0.1.0")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=True,
                       allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "Last-Event-ID", "X-CT-Webhook-Secret"],
                       expose_headers=["Idempotent-Replay", "X-CT-Stub", "X-CT-Ticket-Id", "X-CT-Pack-Sha256"])
    telemetry.install(app)

    @app.get("/healthz", tags=["core"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    from app.core.router import router as core_router

    app.include_router(core_router, prefix="/v1")
    for m in pkgutil.iter_modules(domains.__path__):
        name = f"app.domains.{m.name}.router"
        try:
            mod = importlib.import_module(name)
        except ModuleNotFoundError as e:
            if e.name != name:
                raise
            continue
        app.include_router(mod.router, prefix="/v1")
    return app


app = create_app()
