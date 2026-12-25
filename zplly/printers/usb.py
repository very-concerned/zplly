"""Linux USB printer backend built on sysfs and the kernel ``usblp`` driver."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import logging
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from zplly.config import PrinterConfig
from zplly.printers.base import (
    Device,
    DeviceProbe,
    PrinterError,
    SendFailure,
    SendResult,
    SendSuccess,
    probe_error,
    probe_offline,
    probe_online,
)

logger = logging.getLogger(__name__)
_LP_NAME_PATTERN = re.compile(r"lp[0-9]+")


@dataclass(frozen=True, slots=True)
class UsbDeviceInfo:
    """Identity and device-node information for one ``usblp`` device."""

    node_path: Path
    sysfs_path: Path
    vendor_id: int
    product_id: int
    serial: str | None
    usb_port: str | None
    manufacturer: str | None
    product: str | None


class UsbBackend:
    """Discover ``/dev/usb/lp*`` devices via sysfs and write raw ZPL to them."""

    def __init__(
        self,
        *,
        sysfs_root: Path = Path("/sys"),
        dev_root: Path = Path("/dev"),
    ) -> None:
        self._sysfs_root = sysfs_root
        self._dev_root = dev_root

    def discover_devices(self) -> tuple[UsbDeviceInfo, ...]:
        """Enumerate devices currently exposed by the ``usblp`` driver."""
        usbmisc_dir = self._sysfs_root / "class" / "usbmisc"
        try:
            entries = sorted(usbmisc_dir.iterdir(), key=lambda path: path.name)
        except (FileNotFoundError, NotADirectoryError):
            return ()
        except OSError as exc:
            raise OSError(exc.errno, f"cannot list {usbmisc_dir}: {exc.strerror or exc}") from exc

        devices: list[UsbDeviceInfo] = []
        for entry in entries:
            if _LP_NAME_PATTERN.fullmatch(entry.name) is None:
                continue
            try:
                info = self._read_device(entry)
            except OSError as exc:
                # A device can disappear between listing the directory and
                # reading its files; skip it and let the next poll see it.
                logger.debug("skipping USB device %s while scanning: %s", entry.name, exc)
                continue
            if info is not None:
                devices.append(info)

        devices.sort(key=lambda item: str(item.node_path))
        return tuple(devices)

    async def probe(self, printer: PrinterConfig) -> DeviceProbe:
        return self._probe_sync(printer)

    async def send(
        self,
        printer: PrinterConfig,
        device: Device,
        data: bytes,
        *,
        timeout: float,
    ) -> SendResult:
        del printer
        try:
            fd = os.open(device.path, os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as exc:
            return SendFailure(bytes_written=0, error=_error_for_oserror(exc, "open"))

        try:
            written, error = await _write_all(fd, data, timeout)
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)

        if error is not None:
            return SendFailure(bytes_written=written, error=error)
        return SendSuccess(bytes_written=written)

    def _probe_sync(self, printer: PrinterConfig) -> DeviceProbe:
        try:
            devices = self.discover_devices()
        except OSError as exc:
            return probe_error("io_error", f"could not inspect USB devices: {exc}")

        matches = [
            device
            for device in devices
            if device.vendor_id == printer.vendor_id
            and device.product_id == printer.product_id
            and (printer.serial is None or device.serial == printer.serial)
            and (printer.usb_port is None or device.usb_port == printer.usb_port)
        ]

        if not matches:
            return probe_offline("device_not_found", _not_found_message(printer))
        if len(matches) > 1:
            paths = ", ".join(str(match.node_path) for match in matches)
            return probe_error(
                "ambiguous_match",
                "multiple USB devices match; configure serial or usb_port to "
                f"disambiguate ({paths})",
            )

        match = matches[0]
        node = match.node_path
        if not node.exists():
            return probe_offline(
                "device_not_found",
                f"USB device is present but node {node} does not exist",
            )
        if not os.access(node, os.W_OK):
            return probe_error(
                "permission_denied",
                f"device node {node} is not writable by this process; "
                "check the 'lp' group or udev rules",
            )
        return probe_online(Device(path=node, description=_describe_device(match)))

    def _read_device(self, entry: Path) -> UsbDeviceInfo | None:
        uevent_path = entry / "uevent"
        try:
            uevent = uevent_path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return None

        properties: dict[str, str] = {}
        for line in uevent.splitlines():
            key, separator, value = line.partition("=")
            if separator:
                properties[key] = value

        devname = properties.get("DEVNAME") or f"usb/{entry.name}"
        node_path = self._dev_root / devname.lstrip("/")

        usb_dir = entry.resolve()
        while not (usb_dir / "idVendor").is_file():
            parent = usb_dir.parent
            if parent == usb_dir:
                return None
            usb_dir = parent

        vendor_text = _read_optional_text(usb_dir / "idVendor")
        product_text = _read_optional_text(usb_dir / "idProduct")
        if vendor_text is None or product_text is None:
            return None
        try:
            vendor_id = int(vendor_text, 16)
            product_id = int(product_text, 16)
        except ValueError:
            logger.debug("skipping USB device %s with invalid VID/PID", entry.name)
            return None

        return UsbDeviceInfo(
            node_path=node_path,
            sysfs_path=usb_dir,
            vendor_id=vendor_id,
            product_id=product_id,
            serial=_read_optional_text(usb_dir / "serial"),
            usb_port=usb_dir.name,
            manufacturer=_read_optional_text(usb_dir / "manufacturer"),
            product=_read_optional_text(usb_dir / "product"),
        )


def _read_optional_text(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    return text or None


def _describe_device(device: UsbDeviceInfo) -> str | None:
    parts = [part for part in (device.manufacturer, device.product) if part]
    if not parts:
        return None
    return " ".join(parts)


def _not_found_message(printer: PrinterConfig) -> str:
    criteria = [f"{printer.vendor_id:04x}:{printer.product_id:04x}"]
    if printer.serial is not None:
        criteria.append(f"serial {printer.serial!r}")
    if printer.usb_port is not None:
        criteria.append(f"usb_port {printer.usb_port!r}")
    return "no USB printer matching " + ", ".join(criteria)


async def _write_all(fd: int, data: bytes, timeout: float) -> tuple[int, PrinterError | None]:
    """Write all bytes to a non-blocking fd, returning bytes accepted and any error.

    For character devices, this also waits until the device is writable again
    after the final write. The Linux ``usblp`` driver can return from an
    ``O_NONBLOCK`` write while the USB transfer is still in flight; closing the
    descriptor immediately would abort that transfer. A final writability wait
    lets it drain first.
    """
    total = len(data)
    if total == 0:
        return 0, None

    view = memoryview(data)
    written = 0
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout

    while written < total:
        try:
            count = os.write(fd, view[written:])
        except BlockingIOError:
            wait_error = await _wait_writable(fd, deadline, timeout)
            if wait_error is not None:
                return written, wait_error
            continue
        except OSError as exc:
            return written, _error_for_oserror(exc, "write")
        if count <= 0:
            return written, PrinterError("write_failed", "write to printer returned 0 bytes")
        written += count
        if loop.time() >= deadline and written < total:
            return written, _timeout_error(timeout)

    if stat.S_ISCHR(os.fstat(fd).st_mode):
        wait_error = await _wait_writable(fd, deadline, timeout)
        if wait_error is not None:
            return written, wait_error
        try:
            # A zero-length write is a harmless liveness check for usblp: it
            # reports ENODEV if the device disappeared while draining.
            os.write(fd, b"")
        except OSError as exc:
            return written, _error_for_oserror(exc, "verify")
    return written, None


async def _wait_writable(fd: int, deadline: float, timeout: float) -> PrinterError | None:
    loop = asyncio.get_running_loop()
    if loop.time() >= deadline:
        return _timeout_error(timeout)

    future: asyncio.Future[None] = loop.create_future()

    def on_writable() -> None:
        if not future.done():
            future.set_result(None)

    try:
        loop.add_writer(fd, on_writable)
    except OSError as exc:
        return _error_for_oserror(exc, "wait for")

    try:
        try:
            async with asyncio.timeout_at(deadline):
                await future
        except TimeoutError:
            return _timeout_error(timeout)
    finally:
        loop.remove_writer(fd)
    return None


def _error_for_oserror(exc: OSError, action: str) -> PrinterError:
    number = exc.errno
    if number in {errno.ENOENT, errno.ENODEV, errno.ENXIO}:
        code = "device_not_found"
    elif number in {errno.EACCES, errno.EPERM}:
        code = "permission_denied"
    elif number == errno.EBUSY:
        code = "device_busy"
    elif number == errno.ETIMEDOUT:
        code = "write_timeout"
    else:
        code = "io_error"
    detail = exc.strerror or str(exc)
    return PrinterError(code=code, message=f"could not {action} printer device: {detail}")


def _timeout_error(timeout: float) -> PrinterError:
    return PrinterError(
        code="write_timeout",
        message=f"printer did not accept data within {timeout:g} seconds",
    )
