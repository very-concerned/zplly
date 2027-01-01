from __future__ import annotations

import asyncio
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from pathlib import Path

from zplly.config import (
    AuthConfig,
    Config,
    CutterConfig,
    MediaConfig,
    MediaTracking,
    PrinterConfig,
    QueueConfig,
    ServerConfig,
    TemplatesConfig,
)
from zplly.jobs import JobStatus, JobView
from zplly.manager import PrintManager
from zplly.rendering import compile_zpl
from zplly.templates import Template


def make_media(
    *,
    tracking: MediaTracking = MediaTracking.GAP,
    width_mm: float = 50.8,
    height_mm: float = 25.4,
    dpmm: int = 8,
    gap_mm: float | None = 3.0,
    label_top_dots: int | None = 0,
    left_shift_dots: int | None = 0,
) -> MediaConfig:
    return MediaConfig(
        tracking=tracking,
        width_mm=width_mm,
        height_mm=height_mm,
        dpmm=dpmm,
        gap_mm=gap_mm,
        label_top_dots=label_top_dots,
        left_shift_dots=left_shift_dots,
    )


def make_printer(
    printer_id: str = "shipping",
    *,
    poll_interval_seconds: float = 0.01,
    write_timeout_seconds: float = 1.0,
    media: MediaConfig | None = None,
    cutter: CutterConfig | None = None,
) -> PrinterConfig:
    return PrinterConfig(
        id=printer_id,
        name=f"{printer_id.title()} printer",
        backend="usb",
        vendor_id=0x0A5F,
        product_id=0x0084,
        serial="TEST-SERIAL-01",
        usb_port=None,
        poll_interval_seconds=poll_interval_seconds,
        write_timeout_seconds=write_timeout_seconds,
        media=media,
        cutter=cutter,
    )


def make_config(
    *printers: PrinterConfig,
    queue: QueueConfig | None = None,
) -> Config:
    return Config(
        source_path=Path("/tmp/zplly-test.toml"),
        server=ServerConfig(),
        templates=TemplatesConfig(directory=Path("/tmp/zplly-test-templates")),
        queue=queue or QueueConfig(),
        auth=AuthConfig(keys_file=Path("/tmp/zplly-test-api-keys.toml")),
        printers=printers,
    )


def make_template(
    template_id: str = "shipping",
    *,
    zpl: str = "^XA^FDHello ${name}^FS^XZ",
    description: str | None = None,
    width_mm: float | None = None,
    height_mm: float | None = None,
    gap_mm: float | None = None,
) -> Template:
    return Template(
        id=template_id,
        name=template_id.title(),
        description=description,
        zpl=zpl,
        compiled=compile_zpl(zpl),
        source_path=Path(f"/tmp/{template_id}.toml"),
        width_mm=width_mm,
        height_mm=height_mm,
        gap_mm=gap_mm,
    )


async def wait_for_job(
    manager: PrintManager,
    job_id: str,
    statuses: Collection[JobStatus],
    *,
    timeout: float = 1.0,
) -> JobView:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    last_status: JobStatus | None = None
    while loop.time() < deadline:
        view = manager.get_job(job_id)
        if view is not None:
            last_status = view.status
            if view.status in statuses:
                return view
        await asyncio.sleep(0.005)
    raise AssertionError(f"job {job_id} did not reach {statuses}; last status: {last_status}")


class MutableClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
