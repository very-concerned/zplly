from __future__ import annotations

import os
import pty
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tests.helpers import make_printer
from zplly.printers.base import (
    Device,
    PrinterStatus,
    SendFailure,
    SendSuccess,
)
from zplly.printers.usb import UsbBackend, _write_all


class UsbFixture:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.sys_root = root / "sys"
        self.dev_root = root / "dev"
        (self.sys_root / "class" / "usbmisc").mkdir(parents=True)
        (self.dev_root / "usb").mkdir(parents=True)

    def add_device(
        self,
        *,
        index: int = 0,
        port: str = "3-4",
        vendor: str = "0a5f",
        product: str = "0084",
        serial: str | None = "TEST-SERIAL-01",
        manufacturer: str | None = "Zebra Technologies",
        product_name: str | None = "ZTC GX420d",
        node_exists: bool = True,
        node_mode: int | None = None,
    ) -> Path:
        usb_dir = self.sys_root / "devices" / "pci0000:00" / "usb3" / port
        usb_dir.mkdir(parents=True, exist_ok=True)
        (usb_dir / "idVendor").write_text(vendor + "\n", encoding="ascii")
        (usb_dir / "idProduct").write_text(product + "\n", encoding="ascii")
        if serial is not None:
            (usb_dir / "serial").write_text(serial + "\n", encoding="ascii")
        if manufacturer is not None:
            (usb_dir / "manufacturer").write_text(manufacturer + "\n", encoding="ascii")
        if product_name is not None:
            (usb_dir / "product").write_text(product_name + "\n", encoding="ascii")

        usbmisc = usb_dir / f"{port}:1.0" / "usbmisc"
        lp_dir = usbmisc / f"lp{index}"
        lp_dir.mkdir(parents=True)
        (lp_dir / "uevent").write_text(
            f"MAJOR=180\nMINOR={index}\nDEVNAME=usb/lp{index}\n",
            encoding="ascii",
        )
        (self.sys_root / "class" / "usbmisc" / f"lp{index}").symlink_to(
            lp_dir,
            target_is_directory=True,
        )

        node = self.dev_root / "usb" / f"lp{index}"
        if node_exists:
            node.write_bytes(b"")
            if node_mode is not None:
                node.chmod(node_mode)
        return node

    def backend(self) -> UsbBackend:
        return UsbBackend(sysfs_root=self.sys_root, dev_root=self.dev_root)


class UsbBackendTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self.fixture = UsbFixture(Path(self._temp_dir.name))
        self.backend = self.fixture.backend()

    async def test_discover_and_probe_online_device(self) -> None:
        node = self.fixture.add_device()
        devices = self.backend.discover_devices()
        self.assertEqual(len(devices), 1)
        info = devices[0]
        self.assertEqual(info.node_path, node)
        self.assertEqual(info.vendor_id, 0x0A5F)
        self.assertEqual(info.product_id, 0x0084)
        self.assertEqual(info.serial, "TEST-SERIAL-01")
        self.assertEqual(info.usb_port, "3-4")
        self.assertEqual(info.manufacturer, "Zebra Technologies")
        self.assertEqual(info.product, "ZTC GX420d")

        probe = await self.backend.probe(make_printer("shipping"))
        self.assertIs(probe.status, PrinterStatus.ONLINE)
        self.assertIsNotNone(probe.device)
        assert probe.device is not None
        self.assertEqual(probe.device.path, node)
        self.assertEqual(probe.device.description, "Zebra Technologies ZTC GX420d")
        self.assertIsNone(probe.error)

    async def test_missing_usbmisc_directory_is_offline(self) -> None:
        (self.fixture.sys_root / "class" / "usbmisc").rmdir()
        probe = await self.backend.probe(make_printer("shipping"))
        self.assertIs(probe.status, PrinterStatus.OFFLINE)
        self.assertIsNone(probe.device)
        self.assertIsNotNone(probe.error)
        assert probe.error is not None
        self.assertEqual(probe.error.code, "device_not_found")
        self.assertIn("0a5f:0084", probe.error.message)

    async def test_missing_device_node_is_offline(self) -> None:
        self.fixture.add_device(node_exists=False)
        probe = await self.backend.probe(make_printer("shipping"))
        self.assertIs(probe.status, PrinterStatus.OFFLINE)
        self.assertIsNotNone(probe.error)
        assert probe.error is not None
        self.assertEqual(probe.error.code, "device_not_found")
        self.assertIn("node", probe.error.message)

    async def test_wrong_serial_does_not_match(self) -> None:
        self.fixture.add_device(serial="OTHER")
        probe = await self.backend.probe(make_printer("shipping"))
        self.assertIs(probe.status, PrinterStatus.OFFLINE)
        self.assertIsNotNone(probe.error)
        assert probe.error is not None
        self.assertIn("serial 'TEST-SERIAL-01'", probe.error.message)

    async def test_missing_device_serial_does_not_match_configured_serial(self) -> None:
        self.fixture.add_device(serial=None)
        probe = await self.backend.probe(make_printer("shipping"))
        self.assertIs(probe.status, PrinterStatus.OFFLINE)

    async def test_serial_can_be_omitted_for_a_single_device(self) -> None:
        node = self.fixture.add_device(index=1, port="1-1.4", serial=None)
        printer = replace(make_printer("shipping"), serial=None)
        probe = await self.backend.probe(printer)
        self.assertIs(probe.status, PrinterStatus.ONLINE)
        assert probe.device is not None
        self.assertEqual(probe.device.path, node)

    async def test_ambiguous_devices_are_an_error(self) -> None:
        self.fixture.add_device(index=0, port="3-4", serial="ONE")
        self.fixture.add_device(index=1, port="3-5", serial="TWO")
        printer = replace(make_printer("shipping"), serial=None)
        probe = await self.backend.probe(printer)
        self.assertIs(probe.status, PrinterStatus.ERROR)
        self.assertIsNone(probe.device)
        self.assertIsNotNone(probe.error)
        assert probe.error is not None
        self.assertEqual(probe.error.code, "ambiguous_match")

    async def test_serial_disambiguates_identical_devices(self) -> None:
        self.fixture.add_device(index=0, port="3-4", serial="ONE")
        node = self.fixture.add_device(index=1, port="3-5", serial="TWO")
        printer = replace(make_printer("shipping"), serial="TWO")
        probe = await self.backend.probe(printer)
        self.assertIs(probe.status, PrinterStatus.ONLINE)
        assert probe.device is not None
        self.assertEqual(probe.device.path, node)

    async def test_usb_port_disambiguates_devices_without_serial(self) -> None:
        self.fixture.add_device(index=0, port="3-4", serial=None)
        node = self.fixture.add_device(index=1, port="3-5", serial=None)
        printer = replace(make_printer("shipping"), serial=None, usb_port="3-5")
        probe = await self.backend.probe(printer)
        self.assertIs(probe.status, PrinterStatus.ONLINE)
        assert probe.device is not None
        self.assertEqual(probe.device.path, node)

    async def test_serial_and_port_must_both_match(self) -> None:
        self.fixture.add_device(index=0, port="3-4", serial="ONE")
        self.fixture.add_device(index=1, port="3-5", serial="TWO")
        printer = replace(make_printer("shipping"), serial="ONE", usb_port="3-5")
        probe = await self.backend.probe(printer)
        self.assertIs(probe.status, PrinterStatus.OFFLINE)

    async def test_unwritable_node_is_permission_error(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root can write files regardless of permission bits")
        self.fixture.add_device(node_mode=0o000)
        probe = await self.backend.probe(make_printer("shipping"))
        self.assertIs(probe.status, PrinterStatus.ERROR)
        self.assertIsNotNone(probe.error)
        assert probe.error is not None
        self.assertEqual(probe.error.code, "permission_denied")

    async def test_send_writes_exact_bytes(self) -> None:
        node = self.fixture.add_device()
        data = b"^XA^FDHello^FS^XZ"
        result = await self.backend.send(
            make_printer("shipping"),
            Device(path=node),
            data,
            timeout=1.0,
        )
        self.assertIsInstance(result, SendSuccess)
        assert isinstance(result, SendSuccess)
        self.assertEqual(result.bytes_written, len(data))
        self.assertEqual(node.read_bytes(), data)

    async def test_send_missing_node_reports_zero_bytes(self) -> None:
        result = await self.backend.send(
            make_printer("shipping"),
            Device(path=self.fixture.dev_root / "usb" / "lp9"),
            b"^XA^XZ",
            timeout=1.0,
        )
        self.assertIsInstance(result, SendFailure)
        assert isinstance(result, SendFailure)
        self.assertEqual(result.bytes_written, 0)
        self.assertEqual(result.error.code, "device_not_found")

    async def test_send_permission_error_reports_zero_bytes(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root can write files regardless of permission bits")
        node = self.fixture.add_device(node_mode=0o000)
        result = await self.backend.send(
            make_printer("shipping"),
            Device(path=node),
            b"^XA^XZ",
            timeout=1.0,
        )
        self.assertIsInstance(result, SendFailure)
        assert isinstance(result, SendFailure)
        self.assertEqual(result.bytes_written, 0)
        self.assertEqual(result.error.code, "permission_denied")

    async def test_send_io_error_on_open_reports_zero_bytes(self) -> None:
        result = await self.backend.send(
            make_printer("shipping"),
            Device(path=self.fixture.root),
            b"^XA^XZ",
            timeout=1.0,
        )
        self.assertIsInstance(result, SendFailure)
        assert isinstance(result, SendFailure)
        self.assertEqual(result.bytes_written, 0)
        self.assertEqual(result.error.code, "io_error")

    async def test_write_all_times_out_without_blocking(self) -> None:
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        os.set_blocking(write_fd, False)
        while True:
            try:
                os.write(write_fd, b"x" * 4096)
            except BlockingIOError:
                break

        written, error = await _write_all(write_fd, b"hello", timeout=0.05)
        self.assertEqual(written, 0)
        self.assertIsNotNone(error)
        assert error is not None
        self.assertEqual(error.code, "write_timeout")

    async def test_write_all_nonblocking_success(self) -> None:
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        os.set_blocking(write_fd, False)

        written, error = await _write_all(write_fd, b"hello", timeout=0.5)
        self.assertEqual(written, 5)
        self.assertIsNone(error)
        self.assertEqual(os.read(read_fd, 5), b"hello")

    async def test_write_all_empty_payload(self) -> None:
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        written, error = await _write_all(write_fd, b"", timeout=0.5)
        self.assertEqual(written, 0)
        self.assertIsNone(error)

    async def test_write_all_character_device_drains(self) -> None:
        master_fd, slave_fd = pty.openpty()
        self.addCleanup(os.close, master_fd)
        self.addCleanup(os.close, slave_fd)
        os.set_blocking(master_fd, False)

        written, error = await _write_all(master_fd, b"hello", timeout=0.5)
        self.assertEqual(written, 5)
        self.assertIsNone(error)


if __name__ == "__main__":
    unittest.main()
