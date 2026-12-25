from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from zplly.config import PrinterConfig
from zplly.printers.base import (
    Device,
    DeviceProbe,
    SendResult,
    SendSuccess,
    probe_error,
    probe_offline,
    probe_online,
)


@dataclass(frozen=True, slots=True)
class SentJob:
    printer_id: str
    device_path: Path
    data: bytes


class FakeBackend:
    """Scriptable printer backend for queue and API tests."""

    def __init__(self) -> None:
        self._probes: dict[str, DeviceProbe] = {}
        self._send_results: dict[str, deque[SendResult]] = {}
        self.sent: list[SentJob] = []
        self.probe_calls: list[str] = []
        self.block_send = False
        self.send_entered = asyncio.Event()
        self.send_release = asyncio.Event()

    def set_online(self, printer_id: str, path: str | None = None) -> None:
        device_path = path or f"/dev/fake-{printer_id}"
        self._probes[printer_id] = probe_online(Device(path=Path(device_path)))

    def set_offline(
        self,
        printer_id: str,
        *,
        code: str = "device_not_found",
        message: str = "no matching USB printer found",
    ) -> None:
        self._probes[printer_id] = probe_offline(code, message)

    def set_error(self, printer_id: str, code: str, message: str) -> None:
        self._probes[printer_id] = probe_error(code, message)

    def queue_send_result(self, printer_id: str, result: SendResult) -> None:
        self._send_results.setdefault(printer_id, deque()).append(result)

    def reset_blocking(self) -> None:
        self.block_send = False
        self.send_entered.clear()
        self.send_release.clear()

    async def probe(self, printer: PrinterConfig) -> DeviceProbe:
        self.probe_calls.append(printer.id)
        return self._probes.get(
            printer.id,
            probe_offline("device_not_found", "no fake device configured"),
        )

    async def send(
        self,
        printer: PrinterConfig,
        device: Device,
        data: bytes,
        *,
        timeout: float,
    ) -> SendResult:
        del timeout
        self.sent.append(SentJob(printer_id=printer.id, device_path=device.path, data=data))
        self.send_entered.set()
        if self.block_send:
            await self.send_release.wait()
        results = self._send_results.get(printer.id)
        if results:
            return results.popleft()
        return SendSuccess(bytes_written=len(data))
