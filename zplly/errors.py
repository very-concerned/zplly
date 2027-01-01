"""Expected, user-facing error types."""

from __future__ import annotations


class ZpllyError(Exception):
    """Base class for expected errors that can be reported without a traceback."""


class ConfigError(ZpllyError):
    """The configuration file is missing, unreadable, or invalid."""


class TemplateError(ZpllyError):
    """A template file or the templates directory is missing or invalid."""


class RenderError(ZpllyError):
    """Base class for errors while compiling or rendering a ZPL template."""


class ZplSyntaxError(RenderError):
    """The template's ZPL uses unsupported or malformed syntax."""


class MissingFieldValueError(RenderError):
    """A placeholder in the template has no value in the request data."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"missing value for placeholder '${{{name}}}'")


class InvalidFieldValueError(RenderError):
    """A request value cannot be rendered as ZPL field data."""

    def __init__(self, name: str, reason: str) -> None:
        self.name = name
        self.reason = reason
        super().__init__(f"invalid value for placeholder '${{{name}}}': {reason}")


class RenderedTooLargeError(RenderError):
    """The rendered ZPL exceeds the configured byte limit."""

    def __init__(self, actual_bytes: int, max_bytes: int) -> None:
        self.actual_bytes = actual_bytes
        self.max_bytes = max_bytes
        super().__init__(
            f"rendered ZPL is {actual_bytes} bytes, exceeding the {max_bytes}-byte limit"
        )


class PrinterNotFoundError(ZpllyError):
    """The requested printer ID is not configured."""

    def __init__(self, printer_id: str) -> None:
        self.printer_id = printer_id
        super().__init__(f"unknown printer {printer_id!r}")


class TemplateNotFoundError(ZpllyError):
    """The requested template ID does not exist."""

    def __init__(self, template_id: str) -> None:
        self.template_id = template_id
        super().__init__(f"unknown template {template_id!r}")


class TemplateExistsError(ZpllyError):
    """A template with the requested ID already exists."""

    def __init__(self, template_id: str) -> None:
        self.template_id = template_id
        super().__init__(f"template {template_id!r} already exists")


class TemplateValidationError(ZpllyError):
    """A submitted template definition is invalid."""


class TemplateStorageError(ZpllyError):
    """A template file could not be written or removed."""


class QueueFullError(ZpllyError):
    """Accepting another job would exceed a configured queue limit."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class CutterNotEnabledError(ZpllyError):
    """A batch was submitted to a printer without cutter support enabled."""

    def __init__(self, printer_id: str) -> None:
        self.printer_id = printer_id
        super().__init__(
            f"printer {printer_id!r} does not have a cutter enabled; "
            "add [printers.cutter] enabled = true"
        )


class CutterTemplateError(ZpllyError):
    """A template conflicts with server-managed cutter/batch print commands."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class JobNotFoundError(ZpllyError):
    """The requested job ID does not exist or has been pruned."""

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        super().__init__(f"unknown job {job_id!r}")


class JobNotCancellableError(ZpllyError):
    """A job cannot be cancelled because it is no longer queued."""

    def __init__(self, job_id: str, status: str) -> None:
        self.job_id = job_id
        self.status = status
        super().__init__(f"job {job_id!r} cannot be cancelled in state {status!r}")


class MediaProfileMissingError(ZpllyError):
    """An operation needs a configured media profile for the printer."""

    def __init__(self, printer_id: str) -> None:
        self.printer_id = printer_id
        super().__init__(
            f"printer {printer_id!r} has no [printers.media] profile; configure media size, "
            "resolution, and tracking first"
        )


class PrinterUnavailableError(ZpllyError):
    """A printer command could not start because the printer is not usable."""

    def __init__(self, printer_id: str, reason: str) -> None:
        self.printer_id = printer_id
        self.reason = reason
        super().__init__(f"printer {printer_id!r} is unavailable: {reason}")


class ClientConfigError(ZpllyError):
    """The CLI client configuration file is missing, unreadable, or invalid."""


class AuthConfigError(ZpllyError):
    """The API-key file is missing, unreadable, or invalid."""


class AuthenticationError(ZpllyError):
    """An API request is missing a valid bearer API key."""

    def __init__(self) -> None:
        super().__init__("missing or invalid API key")


class PermissionDeniedError(ZpllyError):
    """An authenticated API key does not have the required scope."""

    def __init__(self, required_scope: str) -> None:
        self.required_scope = required_scope
        super().__init__(f"API key lacks required scope {required_scope!r}")


class PrinterCommandFailedError(ZpllyError):
    """A maintenance command failed while talking to the printer."""

    def __init__(
        self,
        printer_id: str,
        code: str,
        reason: str,
        *,
        bytes_written: int = 0,
    ) -> None:
        self.printer_id = printer_id
        self.code = code
        self.bytes_written = bytes_written
        if bytes_written > 0:
            detail = f"{reason} after {bytes_written} byte(s); print state may be unknown"
        else:
            detail = reason
        super().__init__(f"printer command for {printer_id!r} failed ({code}): {detail}")
