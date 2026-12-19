"""OWNER: M1. DO NOT EDIT TO ADD ROUTES. Routers are auto-discovered from app/domains/<domain>/router.py.
Each domain exposes `router = APIRouter(prefix="/<path>", tags=["<domain>"])`; mounted under /v1."""
import importlib
import pkgutil

from fastapi import FastAPI

from app import domains


def create_app() -> FastAPI:
    app = FastAPI(title="CivicTrack API", version="0.1.0")

    @app.get("/healthz", tags=["core"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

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
