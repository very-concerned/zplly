"""Small stdlib HTTP client used by CLI client commands.

This module intentionally has no third-party dependencies so the CLI can be
installed with the ``client`` extra alone.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from zplly.jobs import BlockedReason, JobKind, JobStatus

type Scalar = str | int | float | bool


@dataclass(frozen=True, slots=True)
class BatchItemInput:
    template: str
    data: Mapping[str, Scalar]


@dataclass(frozen=True, slots=True)
class ErrorInfo:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class JobInfo:
    """Client-side representation of a server job response."""

    id: str
    status: JobStatus
    printer: str
    template: str
    reference: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    bytes_total: int
    bytes_written: int | None
    error: ErrorInfo | None
    blocked_reason: BlockedReason | None
    kind: JobKind
    item_count: int


@dataclass(frozen=True, slots=True)
class CalibrationInfo:
    """Client-side representation of a calibration response."""

    printer: str
    bytes_written: int
    message: str


class ServerClientError(Exception):
    """Base class for errors talking to a running zplly server."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class ServerUnavailableError(ServerClientError):
    """The zplly server could not be reached."""


class ServerRequestError(ServerClientError):
    """The server answered with an HTTP error or error envelope."""


class ServerResponseError(ServerClientError):
    """The server's response body could not be interpreted."""


class ServerClient:
    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        if not base_url:
            raise ValueError("base_url must not be empty")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout

    def submit_print(
        self,
        *,
        printer: str,
        template: str,
        data: Mapping[str, Scalar],
        cut: bool = False,
        reference: str | None = None,
    ) -> JobInfo:
        payload: dict[str, object] = {
            "printer": printer,
            "template": template,
            "data": dict(data),
        }
        if cut:
            payload["cut"] = True
        if reference is not None:
            payload["reference"] = reference
        raw = self._request_json("POST", "/api/v1/print", json_body=payload)
        return _parse_job(raw)

    def submit_batch(
        self,
        *,
        printer: str,
        items: Sequence[BatchItemInput],
        cut: bool = False,
        reference: str | None = None,
    ) -> JobInfo:
        payload_items: list[dict[str, object]] = [
            {"template": item.template, "data": dict(item.data)} for item in items
        ]
        payload: dict[str, object] = {
            "printer": printer,
            "items": payload_items,
            "cut": cut,
        }
        if reference is not None:
            payload["reference"] = reference
        raw = self._request_json("POST", "/api/v1/print/batch", json_body=payload)
        return _parse_job(raw)

    def calibrate(self, printer_id: str) -> CalibrationInfo:
        raw = self._request_json("POST", f"/api/v1/printers/{_quote_id(printer_id)}/calibrate")
        return _parse_calibration(raw)

    def test_print(self, printer_id: str) -> JobInfo:
        raw = self._request_json("POST", f"/api/v1/printers/{_quote_id(printer_id)}/test-print")
        return _parse_job(raw)

    def get_job(self, job_id: str) -> JobInfo:
        raw = self._request_json("GET", f"/api/v1/jobs/{_quote_id(job_id)}")
        return _parse_job(raw)

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_body: object | None = None,
    ) -> object:
        body: bytes | None = None
        headers: dict[str, str] = {}
        if self._api_key is not None:
            headers["Authorization"] = f"Bearer {self._api_key}"
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = urllib.request.Request(
            self._base_url + path,
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw_body = response.read()
        except urllib.error.HTTPError as exc:
            message, code = _error_details(exc)
            raise ServerRequestError(message, status_code=exc.code, code=code) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            raise ServerUnavailableError(
                f"could not reach zplly server at {self._base_url}: {reason}; "
                "is `zplly serve` running?"
            ) from exc

        try:
            parsed: object = json.loads(raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ServerResponseError("zplly server returned invalid JSON") from exc
        return parsed


def _quote_id(value: str) -> str:
    return urllib.parse.quote(value, safe="")


def _parse_calibration(raw: object) -> CalibrationInfo:
    obj = _require_object(raw, "calibration")
    return CalibrationInfo(
        printer=_require_str(obj, "printer", "calibration"),
        bytes_written=_require_int(obj, "bytes_written", "calibration"),
        message=_require_str(obj, "message", "calibration"),
    )


def _parse_job(raw: object) -> JobInfo:
    obj = _require_object(raw, "job")
    status_text = _require_str(obj, "status", "job")
    try:
        status = JobStatus(status_text)
    except ValueError as exc:
        raise ServerResponseError("zplly server returned an invalid job response") from exc

    blocked_reason: BlockedReason | None = None
    raw_blocked = obj.get("blocked_reason")
    if raw_blocked is not None:
        if not isinstance(raw_blocked, str):
            raise ServerResponseError("zplly server returned an invalid job response")
        try:
            blocked_reason = BlockedReason(raw_blocked)
        except ValueError as exc:
            raise ServerResponseError("zplly server returned an invalid job response") from exc

    kind = JobKind.PRINT
    raw_kind = obj.get("kind")
    if raw_kind is not None:
        if not isinstance(raw_kind, str):
            raise ServerResponseError("zplly server returned an invalid job response")
        try:
            kind = JobKind(raw_kind)
        except ValueError as exc:
            raise ServerResponseError("zplly server returned an invalid job response") from exc

    item_count = _optional_int(obj, "item_count", "job") if "item_count" in obj else 1
    if item_count is None or item_count < 1:
        raise ServerResponseError("zplly server returned an invalid job response")

    return JobInfo(
        id=_require_str(obj, "id", "job"),
        status=status,
        printer=_require_str(obj, "printer", "job"),
        template=_require_str(obj, "template", "job"),
        reference=_optional_str(obj, "reference", "job"),
        created_at=_require_datetime(obj, "created_at", "job"),
        started_at=_optional_datetime(obj, "started_at", "job"),
        finished_at=_optional_datetime(obj, "finished_at", "job"),
        bytes_total=_require_int(obj, "bytes_total", "job"),
        bytes_written=_optional_int(obj, "bytes_written", "job"),
        error=_optional_error(obj.get("error")),
        blocked_reason=blocked_reason,
        kind=kind,
        item_count=item_count,
    )


def _require_object(value: object, what: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise ServerResponseError(f"zplly server returned an invalid {what} response")
        item_value: object = item
        result[key] = item_value
    return result


def _require_str(obj: dict[str, object], key: str, what: str) -> str:
    if key not in obj:
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    value = obj[key]
    if not isinstance(value, str):
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    return value


def _optional_str(obj: dict[str, object], key: str, what: str) -> str | None:
    if key not in obj:
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    value = obj[key]
    if value is None:
        return None
    if not isinstance(value, str):
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    return value


def _require_int(obj: dict[str, object], key: str, what: str) -> int:
    if key not in obj:
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    value = obj[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    return value


def _optional_int(obj: dict[str, object], key: str, what: str) -> int | None:
    if key not in obj:
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    value = obj[key]
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    return value


def _require_datetime(obj: dict[str, object], key: str, what: str) -> datetime:
    value = _require_str(obj, key, what)
    parsed = _parse_datetime(value)
    if parsed is None:
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    return parsed


def _optional_datetime(obj: dict[str, object], key: str, what: str) -> datetime | None:
    value = _optional_str(obj, key, what)
    if value is None:
        return None
    parsed = _parse_datetime(value)
    if parsed is None:
        raise ServerResponseError(f"zplly server returned an invalid {what} response")
    return parsed


def _parse_datetime(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _optional_error(value: object) -> ErrorInfo | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ServerResponseError("zplly server returned an invalid job response")
    code = value.get("code")
    message = value.get("message")
    if not isinstance(code, str) or not isinstance(message, str):
        raise ServerResponseError("zplly server returned an invalid job response")
    return ErrorInfo(code=code, message=message)


def _error_details(exc: urllib.error.HTTPError) -> tuple[str, str | None]:
    fallback = f"zplly server returned HTTP {exc.code}"
    try:
        raw_body = exc.read()
    except OSError:
        return fallback, None
    finally:
        exc.close()

    try:
        parsed: object = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return fallback, None

    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict):
            raw_message = error.get("message")
            raw_code = error.get("code")
            message = raw_message if isinstance(raw_message, str) else fallback
            code = raw_code if isinstance(raw_code, str) else None
            return message, code
    return fallback, None
