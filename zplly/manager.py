"""Print manager: submission, per-printer workers, discovery polling, and status."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from zplly.batches import combine_batch_zpl, prepare_standard_zpl
from zplly.config import Config, MediaConfig, PrinterConfig
from zplly.errors import (
    CutterNotEnabledError,
    PrinterCommandFailedError,
    PrinterNotFoundError,
    PrinterUnavailableError,
    QueueFullError,
    RenderedTooLargeError,
    TemplateNotFoundError,
)
from zplly.jobs import (
    BlockedReason,
    Clock,
    Job,
    JobError,
    JobKind,
    JobStatus,
    JobStore,
    JobView,
    make_job_view,
    utc_now,
)
from zplly.media import build_calibration_zpl, build_test_label_zpl
from zplly.printers.base import (
    Device,
    DeviceProbe,
    PrinterBackend,
    PrinterError,
    PrinterStatus,
    SendResult,
    SendSuccess,
    probe_error,
)
from zplly.rendering import render_zpl
from zplly.templates import Template, TemplateStore

logger = logging.getLogger(__name__)
TEST_PRINT_TEMPLATE_ID = "__test_print__"
BATCH_TEMPLATE_ID = "__batch__"


@dataclass(frozen=True, slots=True)
class BatchItem:
    """One rendered template item in a cut-after-batch submission."""

    template_id: str
    data: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class PrinterView:
    """Read-only printer status exposed to the API and tests."""

    id: str
    name: str
    status: PrinterStatus
    device_path: str | None
    pending_jobs: int
    last_seen_at: datetime | None
    error: PrinterError | None
    media: MediaConfig | None
    cutter_enabled: bool


@dataclass(frozen=True, slots=True)
class CalibrationResult:
    """Result of sending a media calibration/setup payload to a printer."""

    printer_id: str
    bytes_written: int
    message: str


@dataclass(slots=True)
class _PrinterRuntime:
    config: PrinterConfig
    backend: PrinterBackend
    status: PrinterStatus = PrinterStatus.OFFLINE
    device: Device | None = None
    error: PrinterError | None = None
    last_seen_at: datetime | None = None
    updated_at: datetime | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def _apply_probe(runtime: _PrinterRuntime, probe: DeviceProbe, now: datetime) -> None:
    if probe.status is PrinterStatus.ONLINE and probe.device is not None:
        status = PrinterStatus.ONLINE
        device: Device | None = probe.device
        error: PrinterError | None = None
    else:
        device = None
        if probe.status is PrinterStatus.ONLINE:
            status = PrinterStatus.ERROR
            error = PrinterError(
                code="invalid_backend_response",
                message="backend reported online without a device",
            )
        else:
            status = probe.status
            error = probe.error or PrinterError(
                code="unknown_error",
                message="backend did not provide an error reason",
            )

    previous = (runtime.status, runtime.device, runtime.error)
    runtime.status = status
    runtime.device = device
    runtime.error = error
    runtime.updated_at = now
    if status is PrinterStatus.ONLINE:
        runtime.last_seen_at = now

    if previous == (status, device, error):
        return
    printer_id = runtime.config.id
    if error is None:
        logger.info("printer %s is online", printer_id)
    else:
        logger.warning(
            "printer %s is %s: %s (%s)",
            printer_id,
            status.value,
            error.message,
            error.code,
        )


class _PrinterWorker:
    """Polls one printer while idle and drains its queue sequentially when online."""

    def __init__(
        self,
        runtime: _PrinterRuntime,
        store: JobStore,
        clock: Clock,
    ) -> None:
        self._runtime = runtime
        self._store = store
        self._clock = clock
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()
        self._ready = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    @property
    def printer_id(self) -> str:
        return self._runtime.config.id

    def notify(self) -> None:
        """Wake the worker when a new job has been queued."""
        self._wake.set()

    async def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._run(), name=f"zplly-printer-{self.printer_id}")
        await self._ready.wait()

    async def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        task = self._task
        if task is None:
            return
        timeout = max(self._runtime.config.write_timeout_seconds + 5.0, 1.0)
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except TimeoutError:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._task = None

    async def _run(self) -> None:
        try:
            await self._probe_and_update()
        finally:
            self._ready.set()

        while not self._stop.is_set():
            await self._step()

    async def _step(self) -> None:
        if self._store.pending_for(self.printer_id) == 0:
            await self._wait_while_idle()
            return

        runtime = self._runtime
        should_wait = False
        async with runtime.lock:
            if self._stop.is_set():
                return
            await self._probe_and_update()
            if self._stop.is_set():
                return
            if runtime.status is not PrinterStatus.ONLINE or runtime.device is None:
                should_wait = True
            else:
                job = self._store.claim_next(self.printer_id)
                if job is not None:
                    should_wait = await self._send_job(job, runtime.device)

        if should_wait and not self._stop.is_set():
            await self._sleep_or_stop(runtime.config.poll_interval_seconds)

    async def _wait_while_idle(self) -> None:
        self._wake.clear()
        if self._stop.is_set() or self._store.pending_for(self.printer_id) > 0:
            return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(
                self._wake.wait(),
                timeout=self._runtime.config.poll_interval_seconds,
            )

        if self._stop.is_set():
            return
        if self._store.pending_for(self.printer_id) == 0:
            await self._probe_and_update()

    async def _sleep_or_stop(self, delay: float) -> None:
        if self._stop.is_set():
            return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=delay)

    async def _probe_and_update(self) -> None:
        try:
            probe = await self._runtime.backend.probe(self._runtime.config)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("printer %s: backend probe failed", self.printer_id)
            probe = probe_error(
                "probe_failed",
                f"printer backend probe failed: {type(exc).__name__}",
            )
        _apply_probe(self._runtime, probe, self._clock())

    async def _send_job(self, job: Job, device: Device) -> bool:
        """Send a job and return True when the worker should delay before retrying."""
        assert job.zpl is not None
        try:
            result: SendResult = await self._runtime.backend.send(
                self._runtime.config,
                device,
                job.zpl,
                timeout=self._runtime.config.write_timeout_seconds,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("printer %s: unexpected send error", self.printer_id)
            message = (
                f"unexpected printer backend error ({type(exc).__name__}); print state is unknown"
            )
            error = PrinterError(code="internal_error", message=message)
            self._record_error(error)
            self._store.mark_unknown(
                job.id,
                bytes_written=0,
                error=JobError(code=error.code, message=error.message),
            )
            return False

        if isinstance(result, SendSuccess):
            if result.bytes_written != job.total_bytes:
                message = (
                    f"printer backend reported {result.bytes_written} of "
                    f"{job.total_bytes} bytes written"
                )
                error = PrinterError(code="invalid_write_count", message=message)
                self._record_error(error)
                self._store.mark_unknown(
                    job.id,
                    bytes_written=result.bytes_written,
                    error=JobError(code=error.code, message=error.message),
                )
                return False
            self._store.complete(job.id, bytes_written=result.bytes_written)
            logger.info("job %s completed on printer %s", job.id, self.printer_id)
            return False

        failure = result
        if failure.bytes_written <= 0:
            # No bytes reached the device: safe to retry from the head of the queue.
            self._record_error(failure.error)
            self._store.requeue(job.id)
            logger.warning(
                "job %s on printer %s not sent (%s); will retry",
                job.id,
                self.printer_id,
                failure.error.code,
            )
            return True

        self._record_error(failure.error)
        self._store.mark_unknown(
            job.id,
            bytes_written=failure.bytes_written,
            error=JobError(code=failure.error.code, message=failure.error.message),
        )
        logger.error(
            "job %s on printer %s is in an unknown state after %d byte(s) (%s)",
            job.id,
            self.printer_id,
            failure.bytes_written,
            failure.error.code,
        )
        return False

    def _record_error(self, error: PrinterError) -> None:
        runtime = self._runtime
        runtime.status = PrinterStatus.ERROR
        runtime.device = None
        runtime.error = error
        runtime.updated_at = self._clock()


class PrintManager:
    """Coordinates templates, rendering, the job store, and printer workers."""

    def __init__(
        self,
        config: Config,
        templates: Mapping[str, Template],
        backends: Mapping[str, PrinterBackend],
        *,
        clock: Clock = utc_now,
    ) -> None:
        self.config = config
        self._template_store = TemplateStore(config.templates.directory, templates)
        self._clock = clock
        self._store = JobStore(
            retained_jobs=config.queue.retained_jobs,
            retention_seconds=config.queue.retention_seconds,
            clock=clock,
        )
        self._runtimes: dict[str, _PrinterRuntime] = {}
        self._workers: dict[str, _PrinterWorker] = {}

        for printer in config.printers:
            backend = backends.get(printer.backend)
            if backend is None:
                raise ValueError(
                    f"printer {printer.id!r}: no backend registered for {printer.backend!r}"
                )
            runtime = _PrinterRuntime(config=printer, backend=backend)
            worker = _PrinterWorker(runtime, self._store, clock)
            self._runtimes[printer.id] = runtime
            self._workers[printer.id] = worker

        self._started = False
        self._stopped = False

    @property
    def templates(self) -> Mapping[str, Template]:
        """Return a snapshot of the currently configured templates."""
        return self._template_store.snapshot()

    def list_templates(self) -> list[Template]:
        return self._template_store.list_templates()

    def get_template(self, template_id: str) -> Template | None:
        return self._template_store.get(template_id)

    def create_template(
        self,
        template_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        zpl: str,
        width_mm: float | None = None,
        height_mm: float | None = None,
        gap_mm: float | None = None,
    ) -> Template:
        return self._template_store.create_template(
            template_id,
            name=name,
            description=description,
            zpl=zpl,
            width_mm=width_mm,
            height_mm=height_mm,
            gap_mm=gap_mm,
        )

    def update_template(
        self,
        template_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        zpl: str,
        width_mm: float | None = None,
        height_mm: float | None = None,
        gap_mm: float | None = None,
    ) -> Template:
        return self._template_store.update_template(
            template_id,
            name=name,
            description=description,
            zpl=zpl,
            width_mm=width_mm,
            height_mm=height_mm,
            gap_mm=gap_mm,
        )

    def delete_template(self, template_id: str) -> None:
        self._template_store.delete_template(template_id)

    async def start(self) -> None:
        """Start workers and wait for their initial printer probes."""
        if self._stopped:
            raise RuntimeError("print manager cannot be restarted after stop")
        if self._started:
            return
        await asyncio.gather(*(worker.start() for worker in self._workers.values()))
        self._started = True

    async def stop(self) -> None:
        """Stop workers, letting an in-flight write finish within its timeout."""
        if self._stopped:
            return
        self._stopped = True
        await asyncio.gather(*(worker.stop() for worker in self._workers.values()))
        self._started = False

    def submit(
        self,
        *,
        printer_id: str,
        template_id: str,
        data: Mapping[str, object],
        cut: bool = False,
        reference: str | None = None,
    ) -> JobView:
        """Render a template and enqueue a print job.

        On cutter-enabled printers, ``cut=False`` selects tear-off mode and
        ``cut=True`` cuts once after the single label. Cutting requires a
        cutter-enabled printer and a single-label template.
        """
        runtime = self._runtimes.get(printer_id)
        if runtime is None:
            raise PrinterNotFoundError(printer_id)
        if cut and not runtime.config.cutter_enabled:
            raise CutterNotEnabledError(printer_id)

        template = self._template_store.get(template_id)
        if template is None:
            raise TemplateNotFoundError(template_id)

        max_bytes = self.config.queue.max_zpl_bytes
        zpl = render_zpl(
            template.compiled,
            data,
            max_bytes=max_bytes,
        )
        if cut:
            zpl = combine_batch_zpl([zpl], cut=True)
            if len(zpl) > max_bytes:
                raise RenderedTooLargeError(len(zpl), max_bytes)
        elif runtime.config.cutter_enabled:
            zpl = prepare_standard_zpl(zpl)
            if len(zpl) > max_bytes:
                raise RenderedTooLargeError(len(zpl), max_bytes)
        return self._enqueue_job(
            printer_id=printer_id,
            template_id=template_id,
            reference=reference,
            zpl=zpl,
        )

    def submit_batch(
        self,
        *,
        printer_id: str,
        items: Sequence[BatchItem],
        cut: bool = False,
        reference: str | None = None,
    ) -> JobView:
        """Render an ordered batch and enqueue it as one job.

        The batch is printed as one non-interleaved stream. ``cut=True`` adds
        a single cut after the final label and requires a cutter-enabled
        printer; ``cut=False`` prints tear-off labels without cutting.
        """
        runtime = self._runtimes.get(printer_id)
        if runtime is None:
            raise PrinterNotFoundError(printer_id)
        if cut and not runtime.config.cutter_enabled:
            raise CutterNotEnabledError(printer_id)
        if not items:
            raise ValueError("batch must contain at least one item")

        max_bytes = self.config.queue.max_zpl_bytes
        rendered: list[bytes] = []
        for item in items:
            template = self._template_store.get(item.template_id)
            if template is None:
                raise TemplateNotFoundError(item.template_id)
            rendered.append(render_zpl(template.compiled, item.data, max_bytes=max_bytes))

        zpl = combine_batch_zpl(rendered, cut=cut)
        if len(zpl) > max_bytes:
            raise RenderedTooLargeError(len(zpl), max_bytes)
        return self._enqueue_job(
            printer_id=printer_id,
            template_id=BATCH_TEMPLATE_ID,
            reference=reference,
            zpl=zpl,
            kind=JobKind.BATCH,
            item_count=len(items),
        )

    def submit_test_print(self, printer_id: str) -> JobView:
        """Enqueue a generated test label using the printer's media profile."""
        runtime = self._runtimes.get(printer_id)
        if runtime is None:
            raise PrinterNotFoundError(printer_id)
        zpl = build_test_label_zpl(runtime.config)
        if runtime.config.cutter_enabled:
            zpl = prepare_standard_zpl(zpl)
        max_bytes = self.config.queue.max_zpl_bytes
        if len(zpl) > max_bytes:
            raise RenderedTooLargeError(len(zpl), max_bytes)
        return self._enqueue_job(
            printer_id=printer_id,
            template_id=TEST_PRINT_TEMPLATE_ID,
            reference=None,
            zpl=zpl,
        )

    async def calibrate_printer(self, printer_id: str) -> CalibrationResult:
        """Apply the media profile and calibrate the printer's media sensors."""
        runtime = self._runtimes.get(printer_id)
        if runtime is None:
            raise PrinterNotFoundError(printer_id)
        zpl = build_calibration_zpl(runtime.config)

        async with runtime.lock:
            try:
                probe = await runtime.backend.probe(runtime.config)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                raise PrinterUnavailableError(
                    printer_id,
                    f"backend probe failed ({type(exc).__name__})",
                ) from exc

            _apply_probe(runtime, probe, self._clock())
            if probe.status is not PrinterStatus.ONLINE or probe.device is None:
                reason = (
                    probe.error.message if probe.error is not None else "no matching printer device"
                )
                raise PrinterUnavailableError(printer_id, reason)

            try:
                result: SendResult = await runtime.backend.send(
                    runtime.config,
                    probe.device,
                    zpl,
                    timeout=runtime.config.write_timeout_seconds,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                raise PrinterCommandFailedError(
                    printer_id,
                    "internal_error",
                    f"unexpected printer backend error ({type(exc).__name__})",
                ) from exc

        if isinstance(result, SendSuccess):
            if result.bytes_written == len(zpl):
                return CalibrationResult(
                    printer_id=printer_id,
                    bytes_written=result.bytes_written,
                    message=(
                        "media calibration sent; the printer feeds 1-4 labels "
                        "before it is ready for printing"
                    ),
                )
            raise PrinterCommandFailedError(
                printer_id,
                "invalid_write_count",
                f"backend reported {result.bytes_written} of {len(zpl)} bytes written",
                bytes_written=result.bytes_written,
            )

        raise PrinterCommandFailedError(
            printer_id,
            result.error.code,
            result.error.message,
            bytes_written=max(0, result.bytes_written),
        )

    def get_job(self, job_id: str) -> JobView | None:
        job = self._store.get(job_id)
        return None if job is None else self._view_job(job)

    def list_jobs(
        self,
        *,
        printer_id: str | None = None,
        status: JobStatus | None = None,
        limit: int = 50,
    ) -> list[JobView]:
        jobs = self._store.list_jobs(printer_id=printer_id, status=status, limit=limit)
        return [self._view_job(job) for job in jobs]

    def cancel_job(self, job_id: str) -> JobView:
        job = self._store.cancel(job_id)
        return self._view_job(job)

    def list_printers(self) -> list[PrinterView]:
        return [self._printer_view(runtime) for runtime in self._runtimes.values()]

    def get_printer(self, printer_id: str) -> PrinterView | None:
        runtime = self._runtimes.get(printer_id)
        return None if runtime is None else self._printer_view(runtime)

    def _enqueue_job(
        self,
        *,
        printer_id: str,
        template_id: str,
        reference: str | None,
        zpl: bytes,
        kind: JobKind = JobKind.PRINT,
        item_count: int = 1,
    ) -> JobView:
        queue_config = self.config.queue
        if self._store.pending_total >= queue_config.max_pending_total:
            raise QueueFullError(
                f"queue is full: {queue_config.max_pending_total} pending jobs "
                "(total limit reached)"
            )
        printer_pending = self._store.pending_for(printer_id)
        if printer_pending >= queue_config.max_pending_per_printer:
            raise QueueFullError(
                f"queue for printer {printer_id!r} is full: "
                f"{queue_config.max_pending_per_printer} pending jobs"
            )

        job = self._store.create_job(
            printer_id=printer_id,
            template_id=template_id,
            reference=reference,
            zpl=zpl,
            kind=kind,
            item_count=item_count,
        )
        self._workers[printer_id].notify()
        return self._view_job(job)

    def _view_job(self, job: Job) -> JobView:
        reason: BlockedReason | None = None
        if job.status is JobStatus.QUEUED:
            runtime = self._runtimes[job.printer_id]
            if runtime.status is PrinterStatus.OFFLINE:
                reason = BlockedReason.PRINTER_OFFLINE
            elif runtime.status is PrinterStatus.ERROR:
                reason = BlockedReason.PRINTER_ERROR
        return make_job_view(job, blocked_reason=reason)

    def _printer_view(self, runtime: _PrinterRuntime) -> PrinterView:
        return PrinterView(
            id=runtime.config.id,
            name=runtime.config.name,
            status=runtime.status,
            device_path=None if runtime.device is None else str(runtime.device.path),
            pending_jobs=self._store.pending_for(runtime.config.id),
            last_seen_at=runtime.last_seen_at,
            error=runtime.error,
            media=runtime.config.media,
            cutter_enabled=runtime.config.cutter_enabled,
        )
