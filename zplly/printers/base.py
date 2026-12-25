"""Typed protocol shared by printer backends (USB now, network later)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from zplly.config import PrinterConfig


class PrinterStatus(StrEnum):
    ONLINE = "online"
    OFFLINE = "offline"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class PrinterError:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class Device:
    """A device selected by a backend for one configured printer."""

    path: Path
    description: str | None = None


@dataclass(frozen=True, slots=True)
class DeviceProbe:
    """Result of checking whether a configured printer currently has a usable device."""

    status: PrinterStatus
    device: Device | None = None
    error: PrinterError | None = None


@dataclass(frozen=True, slots=True)
class SendSuccess:
    bytes_written: int


@dataclass(frozen=True, slots=True)
class SendFailure:
    """A failed write and how many bytes were accepted before the failure.

    ``bytes_written == 0`` means the job can safely be retried. A positive value
    means the printer may have received a partial label and the job must not be
    retried automatically.
    """

    bytes_written: int
    error: PrinterError


type SendResult = SendSuccess | SendFailure


def probe_online(device: Device) -> DeviceProbe:
    return DeviceProbe(status=PrinterStatus.ONLINE, device=device)


def probe_offline(code: str, message: str) -> DeviceProbe:
    return DeviceProbe(
        status=PrinterStatus.OFFLINE,
        error=PrinterError(code=code, message=message),
    )


def probe_error(code: str, message: str) -> DeviceProbe:
    return DeviceProbe(
        status=PrinterStatus.ERROR,
        error=PrinterError(code=code, message=message),
    )


class PrinterBackend(Protocol):
    """Discovery and raw-job sending for one kind of printer connection."""

    async def probe(self, printer: PrinterConfig) -> DeviceProbe:
        """Check whether ``printer`` currently has exactly one usable device."""
        ...

    async def send(
        self,
        printer: PrinterConfig,
        device: Device,
        data: bytes,
        *,
        timeout: float,
    ) -> SendResult:
        """Send the complete job bytes or report how many bytes were accepted."""
        ...
