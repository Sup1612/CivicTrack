"""OWNER: M1. structlog JSON logs, Prometheus /metrics, request metrics, body-size limit, staff access log.
OpenTelemetry tracing is enabled when OTEL_EXPORTER_OTLP_ENDPOINT is set (opentelemetry-instrumentation-fastapi)."""
from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import MutableMapping
from typing import Any

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from app.core.config import settings

REQS = Counter("ct_http_requests_total", "HTTP requests", ["method", "route", "status"])
LAT = Histogram("ct_http_request_seconds", "HTTP latency", ["method", "route"],
                buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2))
TRANSITIONS = Counter("ct_ticket_transitions_total", "Ticket transitions", ["from_state", "to_state"])
EVIDENCE = Counter("ct_evidence_total", "Evidence rows", ["kind", "channel"])

_PHONE = re.compile(r"(?<!\d)(\+?91[\s-]?)?[6-9]\d{9}(?!\d)")


def _scrub(_: Any, __: str, event: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    """Never log phones: mask anything that looks like an Indian mobile number."""
    for k, v in list(event.items()):
        if isinstance(v, str):
            event[k] = _PHONE.sub("<phone>", v)
    return event


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    structlog.configure(processors=[structlog.processors.add_log_level, structlog.processors.TimeStamper(fmt="iso"),
                                    _scrub, structlog.processors.JSONRenderer()])


def install(app: FastAPI) -> None:
    configure_logging()
    log = structlog.get_logger("http")

    @app.middleware("http")
    async def _mw(request: Request, call_next: Any) -> Response:
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > settings.max_body_bytes:
            return JSONResponse({"detail": "request body too large"}, status_code=413)
        t0 = time.perf_counter()
        response: Response = await call_next(request)
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        dt = time.perf_counter() - t0
        REQS.labels(request.method, path, response.status_code).inc()
        LAT.labels(request.method, path).observe(dt)
        p = getattr(request.state, "principal", None)
        if p is not None and p.is_staff and settings.env != "test":
            await _access_log(p, request, response.status_code)
        if dt > 0.4:
            log.info("slow_request", method=request.method, route=path, ms=round(dt * 1000))
        return response

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        try:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            FastAPIInstrumentor.instrument_app(app)
        except Exception:  # pragma: no cover
            log.warning("otel_unavailable")


async def _access_log(p: Any, request: Request, status: int) -> None:
    from app.core.db import sessionmaker
    from app.core.models import StaffAccessLog

    try:
        async with sessionmaker()() as s:
            s.add(StaffAccessLog(user_id=p.id, role=str(p.role), method=request.method,
                                 path=request.url.path[:300], status=status))
            await s.commit()
    except Exception:  # access logging must never break a request
        pass
