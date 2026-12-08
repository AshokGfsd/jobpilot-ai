"""FastAPI entry point shared by the local and self-hosted deployment."""
import json
import logging
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.datastructures import Headers

from . import application_api, auth, automation, career_api, memory, providers, oauth_mcp, browser_bridge
from .db import SessionLocal
from .model_client import IntelligenceUnavailable


app = FastAPI(title="JobPilot AI", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json",
              redoc_url=None)
for router in (auth.router, career_api.router, application_api.router, providers.router, memory.router, automation.router, oauth_mcp.router, browser_bridge.router):
    app.include_router(router, prefix="/api")


class BodyLimit:
    """Cap incoming body bytes, including chunked uploads."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            return await self.app(scope, receive, send)
        limit = 6 * 1024 * 1024 if scope["path"] == "/api/profile/import" else 1024 * 1024
        length = Headers(scope=scope).get("content-length", "0")
        error = JSONResponse({"detail": "Request body too large"}, status_code=413)
        if not length.isdigit() or len(length) > 10 or int(length) > limit:
            return await error(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > limit:
                return await error(scope, receive, send)
            if not message.get("more_body", False):
                break
        delivered = False
        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}
        await self.app(scope, replay, send)


app.add_middleware(BodyLimit)
log = logging.getLogger("uvicorn.error")


@app.middleware("http")
async def record_request(request: Request, call_next):
    start = monotonic()
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    # Matched route templates exclude user data, query strings and URL identifiers.
    route = request.scope.get("route")
    log.info(json.dumps({"event": "http_request", "route": getattr(route, "path", "unmatched"),
                         "method": request.method, "status": response.status_code,
                         "duration_ms": round((monotonic() - start) * 1000)}))
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(_request, exc):
    return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}, status_code=422)


@app.exception_handler(ValueError)
async def invalid_value(_request, exc):
    return JSONResponse({"detail": str(exc)[:600]}, status_code=422)


@app.exception_handler(IntelligenceUnavailable)
async def unavailable(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=503)


@app.exception_handler(IntegrityError)
async def conflict(_request, _exc):
    return JSONResponse({"detail": "Record changed concurrently. Reload and try again"}, status_code=409)


@app.exception_handler(SQLAlchemyError)
async def database_failure(_request, _exc):
    return JSONResponse({"detail": "Database unavailable"}, status_code=503)


@app.get("/health")
@app.get("/api/health")
def health():
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok"}
