"""Same-origin static hosting for the built management UI."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

DEFAULT_WEB_ASSETS = Path(__file__).resolve().parent.parent / "web_static"
_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
_UI_SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy": _CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
_BUILD_HINT = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>zplly UI not built</title></head>
<body>
<h1>zplly management UI is not built</h1>
<p>Build the frontend with <code>mise run web-build</code> (or
<code>npm ci &amp;&amp; npm run build</code> in <code>web/</code>) and restart
the server. The API remains available at <a href="/docs">/docs</a>.</p>
</body>
</html>
"""
_RESERVED_UI_PATHS = frozenset(
    {
        "api",
        "docs",
        "docs/oauth2-redirect",
        "healthz",
        "openapi.json",
        "redoc",
    }
)


def resolve_web_assets(path: Path | None = None) -> Path:
    """Return the configured static asset directory (defaulting to the packaged UI)."""
    if path is None:
        return DEFAULT_WEB_ASSETS
    return path.expanduser().resolve()


def add_ui_routes(app: FastAPI, assets_dir: Path) -> None:
    """Register SPA static/fallback routes below the API and docs routes."""
    index_path = assets_dir / "index.html"
    has_ui = index_path.is_file()
    if not has_ui and assets_dir == DEFAULT_WEB_ASSETS:
        logger.warning(
            "management UI assets not found in %s; build them with `mise run web-build`",
            assets_dir,
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_ui(full_path: str) -> Response:
        if _is_reserved_path(full_path):
            raise StarletteHTTPException(status_code=404, detail="Not Found")
        if not has_ui:
            return HTMLResponse(
                _BUILD_HINT,
                headers={**_UI_SECURITY_HEADERS, "Cache-Control": "no-store"},
            )
        if full_path:
            candidate = (assets_dir / full_path).resolve()
            try:
                candidate.relative_to(assets_dir)
            except ValueError as exc:
                raise StarletteHTTPException(status_code=404, detail="Not Found") from exc
            if candidate.is_file():
                headers = dict(_UI_SECURITY_HEADERS)
                if full_path.startswith("assets/"):
                    headers["Cache-Control"] = "public, max-age=31536000, immutable"
                else:
                    headers["Cache-Control"] = "no-cache"
                return FileResponse(candidate, headers=headers)
            if full_path.startswith("assets/") or "." in Path(full_path).name:
                raise StarletteHTTPException(status_code=404, detail="Not Found")
        return FileResponse(
            index_path,
            media_type="text/html",
            headers={**_UI_SECURITY_HEADERS, "Cache-Control": "no-cache"},
        )


def _is_reserved_path(full_path: str) -> bool:
    if full_path in _RESERVED_UI_PATHS:
        return True
    return full_path.startswith("api/")
