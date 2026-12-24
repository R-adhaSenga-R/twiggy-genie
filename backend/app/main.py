"""One application that serves the REST API and the MCP endpoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api import accounts, chat, commerce
from app.config import get_settings
from app.errors import AppError
from app.mcp_server import build_mcp


class McpRoute:
    """Send /mcp to the MCP app and everything else to FastAPI.

    A normal mount would redirect /mcp to /mcp/, which some MCP clients do not follow.
    """

    def __init__(self, app: ASGIApp, mcp_app: ASGIApp) -> None:
        self.app = app
        self.mcp_app = mcp_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp":
            scope = {**scope, "path": "/mcp", "raw_path": b"/mcp"}
            await self.mcp_app(scope, receive, send)
        else:
            await self.app(scope, receive, send)


def create_app() -> FastAPI:
    mcp = build_mcp()
    mcp_app = mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        # This check protects servers without login. Every call here needs a secret token.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Twiggy Commerce API", version="0.1.0", lifespan=lifespan)
    app.include_router(accounts.router)
    app.include_router(commerce.router)
    app.include_router(chat.router)
    app.add_middleware(McpRoute, mcp_app=mcp_app)

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        error = {"code": exc.code, "message": exc.message, **exc.details}
        return JSONResponse({"error": error}, status_code=exc.status)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    web_dir = get_settings().web_dir
    if web_dir.is_dir():  # built by `npm run build`; the API also works without it
        app.mount("/", StaticFiles(directory=web_dir, html=True))
    return app


app = create_app()
