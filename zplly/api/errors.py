"""Consistent error envelopes for the HTTP API."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi.responses import JSONResponse

from zplly.errors import (
    AuthenticationError,
    CutterNotEnabledError,
    CutterTemplateError,
    InvalidFieldValueError,
    JobNotCancellableError,
    JobNotFoundError,
    MediaProfileMissingError,
    MissingFieldValueError,
    PermissionDeniedError,
    PrinterCommandFailedError,
    PrinterNotFoundError,
    PrinterUnavailableError,
    QueueFullError,
    RenderedTooLargeError,
    TemplateExistsError,
    TemplateNotFoundError,
    TemplateStorageError,
    TemplateValidationError,
    ZpllyError,
)


def error_payload(code: str, message: str) -> dict[str, object]:
    return {"error": {"code": code, "message": message}}


def error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=error_payload(code, message),
        headers=headers,
    )


def map_domain_error(exc: ZpllyError) -> tuple[int, str, str]:
    """Map an expected application error to HTTP status, code, and message."""
    if isinstance(exc, AuthenticationError):
        return 401, "unauthorized", str(exc)
    if isinstance(exc, PermissionDeniedError):
        return 403, "insufficient_scope", str(exc)
    if isinstance(exc, PrinterNotFoundError):
        return 404, "printer_not_found", str(exc)
    if isinstance(exc, TemplateNotFoundError):
        return 404, "template_not_found", str(exc)
    if isinstance(exc, TemplateExistsError):
        return 409, "template_exists", str(exc)
    if isinstance(exc, TemplateValidationError):
        return 422, "invalid_template", str(exc)
    if isinstance(exc, TemplateStorageError):
        return 500, "template_storage_error", str(exc)
    if isinstance(exc, MissingFieldValueError):
        return 422, "missing_value", str(exc)
    if isinstance(exc, InvalidFieldValueError):
        return 422, "invalid_value", str(exc)
    if isinstance(exc, RenderedTooLargeError):
        return 413, "rendered_zpl_too_large", str(exc)
    if isinstance(exc, QueueFullError):
        return 429, "queue_full", str(exc)
    if isinstance(exc, JobNotFoundError):
        return 404, "job_not_found", str(exc)
    if isinstance(exc, JobNotCancellableError):
        return 409, "job_not_cancellable", str(exc)
    if isinstance(exc, MediaProfileMissingError):
        return 409, "media_profile_missing", str(exc)
    if isinstance(exc, CutterNotEnabledError):
        return 409, "cutter_not_enabled", str(exc)
    if isinstance(exc, CutterTemplateError):
        return 422, "invalid_cutter_template", str(exc)
    if isinstance(exc, PrinterUnavailableError):
        return 503, "printer_unavailable", str(exc)
    if isinstance(exc, PrinterCommandFailedError):
        return 502, "printer_command_failed", str(exc)
    return 500, "internal_error", "An unexpected error occurred"
