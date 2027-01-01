"""FastAPI application factory and exception handling."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from zplly import __version__
from zplly.api.errors import error_response, map_domain_error
from zplly.api.middleware import RequestSizeLimitMiddleware
from zplly.api.routes import router
from zplly.api.schemas import ErrorResponse
from zplly.api.static import add_ui_routes, resolve_web_assets
from zplly.auth import ApiKeyStore, load_key_store
from zplly.config import AuthConfig, Config, QueueConfig, ServerConfig, TemplatesConfig
from zplly.errors import AuthenticationError, ZpllyError
from zplly.manager import PrintManager

logger = logging.getLogger(__name__)

# Descriptions are explicit so the generated OpenAPI schema is deterministic
# across Python versions (HTTPStatus phrases changed between releases).
_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    400: {"model": ErrorResponse, "description": "Bad Request"},
    401: {"model": ErrorResponse, "description": "Unauthorized"},
    403: {"model": ErrorResponse, "description": "Forbidden"},
    404: {"model": ErrorResponse, "description": "Not Found"},
    409: {"model": ErrorResponse, "description": "Conflict"},
    413: {"model": ErrorResponse, "description": "Payload Too Large"},
    422: {"model": ErrorResponse, "description": "Unprocessable Entity"},
    429: {"model": ErrorResponse, "description": "Too Many Requests"},
    500: {"model": ErrorResponse, "description": "Internal Server Error"},
    502: {"model": ErrorResponse, "description": "Bad Gateway"},
    503: {"model": ErrorResponse, "description": "Service Unavailable"},
}


def create_app(
    manager: PrintManager,
    *,
    api_keys: ApiKeyStore | None = None,
    web_assets: Path | None = None,
) -> FastAPI:
    """Build the FastAPI application around a print manager."""
    if api_keys is None:
        api_keys = load_key_store(manager.config.auth.keys_file)
        if len(api_keys) == 0:
            logger.warning(
                "no API keys configured in %s; all /api/v1 requests will be rejected",
                manager.config.auth.keys_file,
            )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        await manager.start()
        try:
            yield
        finally:
            await manager.stop()

    app = FastAPI(
        title="zplly",
        version=__version__,
        description="Render ZPL templates and print them to local USB label printers.",
        lifespan=lifespan,
        responses=_ERROR_RESPONSES,
        swagger_ui_parameters={"persistAuthorization": True},
    )
    app.state.manager = manager
    app.state.api_keys = api_keys
    app.add_middleware(
        RequestSizeLimitMiddleware,
        max_bytes=manager.config.queue.max_request_bytes,
    )
    app.include_router(router)
    add_ui_routes(app, resolve_web_assets(web_assets))

    app.add_exception_handler(ZpllyError, _handle_zplly_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    return app


def build_openapi_schema() -> dict[str, object]:
    """Build the FastAPI OpenAPI schema without loading config or starting workers."""
    config = Config(
        source_path=Path("zplly.toml").resolve(),
        server=ServerConfig(),
        templates=TemplatesConfig(directory=Path("templates").resolve()),
        queue=QueueConfig(),
        auth=AuthConfig(keys_file=Path("api_keys.toml").resolve()),
        printers=(),
    )
    manager = PrintManager(config, {}, {})
    app = create_app(manager, api_keys=ApiKeyStore())
    return cast("dict[str, object]", app.openapi())


async def _handle_zplly_error(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ZpllyError):
        return error_response(500, "internal_error", "An unexpected error occurred")
    if isinstance(exc, AuthenticationError):
        return error_response(
            401,
            "unauthorized",
            str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        )
    status_code, code, message = map_domain_error(exc)
    return error_response(status_code, code, message)


async def _handle_validation_error(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        return error_response(422, "validation_error", "Request validation failed")

    messages: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ()))
        detail = str(error.get("msg", "invalid value"))
        messages.append(f"{location}: {detail}" if location else detail)
    return error_response(
        422,
        "validation_error",
        "; ".join(messages) if messages else "Request validation failed",
    )


async def _handle_http_exception(_request: Request, exc: Exception) -> Response:
    if not isinstance(exc, StarletteHTTPException):
        return error_response(500, "internal_error", "An unexpected error occurred")
    codes = {404: "not_found", 405: "method_not_allowed"}
    code = codes.get(exc.status_code, "http_error")
    message = exc.detail if isinstance(exc.detail, str) else "HTTP error"
    return error_response(exc.status_code, code, message, headers=exc.headers)
