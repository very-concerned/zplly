"""Small stdlib HTTP client used by maintenance CLI commands."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from pydantic import BaseModel, ValidationError

from zplly.api.schemas import CalibrationResponse, JobResponse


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
    def __init__(self, base_url: str, *, timeout: float = 10.0) -> None:
        if not base_url:
            raise ValueError("base_url must not be empty")
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    def calibrate(self, printer_id: str) -> CalibrationResponse:
        raw = self._request_json("POST", f"/api/v1/printers/{_quote_id(printer_id)}/calibrate")
        return _validate(CalibrationResponse, raw, "calibration")

    def test_print(self, printer_id: str) -> JobResponse:
        raw = self._request_json("POST", f"/api/v1/printers/{_quote_id(printer_id)}/test-print")
        return _validate(JobResponse, raw, "test print job")

    def get_job(self, job_id: str) -> JobResponse:
        raw = self._request_json("GET", f"/api/v1/jobs/{_quote_id(job_id)}")
        return _validate(JobResponse, raw, "job")

    def _request_json(self, method: str, path: str) -> object:
        request = urllib.request.Request(self._base_url + path, method=method)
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


def _validate[ModelT: BaseModel](model: type[ModelT], raw: object, what: str) -> ModelT:
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        raise ServerResponseError(f"zplly server returned an invalid {what} response") from exc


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
