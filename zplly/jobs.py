"""In-memory job records, FIFO queues, and retention."""

from __future__ import annotations

import contextlib
import math
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from zplly.errors import JobNotCancellableError, JobNotFoundError

type Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """Return the current timezone-aware UTC time."""
    return datetime.now(UTC)


class JobStatus(StrEnum):
    QUEUED = "queued"
    SENDING = "sending"
    COMPLETED = "completed"
    UNKNOWN = "unknown"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self not in {JobStatus.QUEUED, JobStatus.SENDING}


class BlockedReason(StrEnum):
    PRINTER_OFFLINE = "printer_offline"
    PRINTER_ERROR = "printer_error"


class JobKind(StrEnum):
    PRINT = "print"
    BATCH = "batch"


@dataclass(frozen=True, slots=True)
class JobError:
    code: str
    message: str


@dataclass(slots=True)
class Job:
    """Internal mutable job record owned by :class:`JobStore`.

    Rendered ZPL is kept only while the job is pending and cleared on terminal
    transitions.
    """

    id: str
    printer_id: str
    template_id: str
    reference: str | None
    zpl: bytes | None
    total_bytes: int
    created_at: datetime
    status: JobStatus = JobStatus.QUEUED
    started_at: datetime | None = None
    finished_at: datetime | None = None
    bytes_written: int | None = None
    error: JobError | None = None
    kind: JobKind = JobKind.PRINT
    item_count: int = 1


@dataclass(frozen=True, slots=True)
class JobView:
    """Read-only job data exposed to the API and tests."""

    id: str
    printer_id: str
    template_id: str
    reference: str | None
    status: JobStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    total_bytes: int
    bytes_written: int | None
    error: JobError | None
    blocked_reason: BlockedReason | None
    kind: JobKind
    item_count: int


def make_job_view(job: Job, *, blocked_reason: BlockedReason | None = None) -> JobView:
    return JobView(
        id=job.id,
        printer_id=job.printer_id,
        template_id=job.template_id,
        reference=job.reference,
        status=job.status,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        total_bytes=job.total_bytes,
        bytes_written=job.bytes_written,
        error=job.error,
        blocked_reason=blocked_reason if job.status is JobStatus.QUEUED else None,
        kind=job.kind,
        item_count=job.item_count,
    )


class JobStore:
    """Stores jobs in memory with FIFO queues per printer and bounded history.

    All methods are synchronous and intended to be called from the single event
    loop thread that owns this store.
    """

    def __init__(
        self,
        *,
        retained_jobs: int,
        retention_seconds: float,
        clock: Clock = utc_now,
    ) -> None:
        if retained_jobs < 0:
            raise ValueError("retained_jobs must not be negative")
        if not math.isfinite(retention_seconds) or retention_seconds <= 0:
            raise ValueError("retention_seconds must be a finite number greater than 0")

        self._retained_jobs = retained_jobs
        self._retention_seconds = retention_seconds
        self._clock = clock
        self._jobs: dict[str, Job] = {}
        self._queues: dict[str, deque[str]] = {}
        self._pending_total = 0
        self._pending_by_printer: dict[str, int] = {}
        self._terminal_order: deque[str] = deque()

    @property
    def pending_total(self) -> int:
        return self._pending_total

    def pending_for(self, printer_id: str) -> int:
        return self._pending_by_printer.get(printer_id, 0)

    def create_job(
        self,
        *,
        printer_id: str,
        template_id: str,
        reference: str | None,
        zpl: bytes,
        kind: JobKind = JobKind.PRINT,
        item_count: int = 1,
    ) -> Job:
        if item_count < 1:
            raise ValueError("item_count must be at least 1")
        now = self._clock()
        job = Job(
            id=str(uuid.uuid4()),
            printer_id=printer_id,
            template_id=template_id,
            reference=reference,
            zpl=zpl,
            total_bytes=len(zpl),
            created_at=now,
            kind=kind,
            item_count=item_count,
        )
        self._jobs[job.id] = job
        self._queues.setdefault(printer_id, deque()).append(job.id)
        self._pending_total += 1
        self._pending_by_printer[printer_id] = self._pending_by_printer.get(printer_id, 0) + 1
        return job

    def peek_queued(self, printer_id: str) -> Job | None:
        queue = self._queues.get(printer_id)
        if queue is None:
            return None
        while queue:
            job = self._jobs.get(queue[0])
            if job is None or job.status is not JobStatus.QUEUED:
                queue.popleft()
                continue
            return job
        return None

    def claim_next(self, printer_id: str) -> Job | None:
        """Pop the oldest queued job and mark it as sending."""
        queue = self._queues.get(printer_id)
        if queue is None:
            return None
        while queue:
            job_id = queue.popleft()
            job = self._jobs.get(job_id)
            if job is None or job.status is not JobStatus.QUEUED:
                continue
            job.status = JobStatus.SENDING
            job.started_at = self._clock()
            job.bytes_written = 0
            job.error = None
            return job
        return None

    def requeue(self, job_id: str) -> Job:
        """Put a sending job back at the head of its printer's queue."""
        job = self._require_job(job_id)
        if job.status is not JobStatus.SENDING:
            raise RuntimeError(f"cannot requeue job {job_id} in state {job.status.value}")
        job.status = JobStatus.QUEUED
        job.started_at = None
        job.bytes_written = None
        job.error = None
        self._queues.setdefault(job.printer_id, deque()).appendleft(job.id)
        return job

    def complete(self, job_id: str, *, bytes_written: int) -> Job:
        job = self._require_sending(job_id)
        return self._finish(job, JobStatus.COMPLETED, bytes_written=bytes_written, error=None)

    def mark_unknown(self, job_id: str, *, bytes_written: int, error: JobError) -> Job:
        """Finish a sending job whose bytes may have partially reached the printer."""
        job = self._require_sending(job_id)
        return self._finish(job, JobStatus.UNKNOWN, bytes_written=bytes_written, error=error)

    def mark_failed(self, job_id: str, *, error: JobError) -> Job:
        """Finish a sending job that is known to have printed nothing."""
        job = self._require_sending(job_id)
        return self._finish(job, JobStatus.FAILED, bytes_written=0, error=error)

    def cancel(self, job_id: str) -> Job:
        """Cancel a queued job, or raise if it is not cancellable."""
        job = self._require_job(job_id)
        if job.status is not JobStatus.QUEUED:
            raise JobNotCancellableError(job_id, job.status.value)
        queue = self._queues.get(job.printer_id)
        if queue is not None:
            with contextlib.suppress(ValueError):
                queue.remove(job_id)
        return self._finish(job, JobStatus.CANCELLED, bytes_written=None, error=None)

    def get(self, job_id: str) -> Job | None:
        self.prune()
        return self._jobs.get(job_id)

    def list_jobs(
        self,
        *,
        printer_id: str | None = None,
        status: JobStatus | None = None,
        limit: int = 50,
    ) -> list[Job]:
        """Return jobs newest-first with optional filters."""
        self.prune()
        if limit <= 0:
            return []
        result: list[Job] = []
        for job in reversed(self._jobs.values()):
            if printer_id is not None and job.printer_id != printer_id:
                continue
            if status is not None and job.status is not status:
                continue
            result.append(job)
            if len(result) >= limit:
                break
        return result

    def prune(self, now: datetime | None = None) -> None:
        """Drop terminal jobs beyond the configured count or age."""
        current_time = now if now is not None else self._clock()
        while self._terminal_order:
            job = self._jobs.get(self._terminal_order[0])
            if job is None:
                self._terminal_order.popleft()
                continue

            too_many = len(self._terminal_order) > self._retained_jobs
            too_old = (
                job.finished_at is not None
                and (current_time - job.finished_at).total_seconds() > self._retention_seconds
            )
            if not too_many and not too_old:
                break

            self._terminal_order.popleft()
            del self._jobs[job.id]

    def _finish(
        self,
        job: Job,
        status: JobStatus,
        *,
        bytes_written: int | None,
        error: JobError | None,
    ) -> Job:
        job.status = status
        job.finished_at = self._clock()
        job.bytes_written = bytes_written
        job.error = error
        job.zpl = None
        self._pending_total -= 1
        remaining = self._pending_by_printer.get(job.printer_id, 0) - 1
        if remaining > 0:
            self._pending_by_printer[job.printer_id] = remaining
        else:
            self._pending_by_printer.pop(job.printer_id, None)
        self._terminal_order.append(job.id)
        self.prune(now=job.finished_at)
        return job

    def _require_job(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if job is None:
            raise JobNotFoundError(job_id)
        return job

    def _require_sending(self, job_id: str) -> Job:
        job = self._require_job(job_id)
        if job.status is not JobStatus.SENDING:
            raise RuntimeError(f"job {job_id} is not sending (state {job.status.value})")
        return job
