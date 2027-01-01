"""FastAPI authentication and scope dependencies."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from zplly.auth import ApiKeyIdentity, ApiKeyStore, Scope
from zplly.errors import AuthenticationError, PermissionDeniedError

_bearer = HTTPBearer(
    bearerFormat="zplly API key",
    scheme_name="ZpllyBearer",
    description=(
        "Paste a zplly API key (starts with `zplly_`). Swagger UI adds the "
        "`Bearer` prefix automatically. Create keys with `zplly apikey create`."
    ),
    auto_error=False,
)


def get_api_key_store(request: Request) -> ApiKeyStore:
    store: object = getattr(request.app.state, "api_keys", None)
    if not isinstance(store, ApiKeyStore):
        raise RuntimeError("API key store is not configured on the application")
    return store


def _authenticate_request(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> ApiKeyIdentity:
    if credentials is None:
        raise AuthenticationError()
    identity = get_api_key_store(request).authenticate(credentials.credentials)
    if identity is None:
        raise AuthenticationError()
    return identity


def require_authenticated(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> ApiKeyIdentity:
    """Require any valid API key, regardless of scope."""
    return _authenticate_request(request, credentials)


def require_scope(scope: Scope) -> Callable[..., ApiKeyIdentity]:
    """Return a dependency that requires a valid key with ``scope`` (or admin)."""

    def dependency(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> ApiKeyIdentity:
        identity = _authenticate_request(request, credentials)
        if not identity.allows(scope):
            raise PermissionDeniedError(scope.value)
        return identity

    return dependency
