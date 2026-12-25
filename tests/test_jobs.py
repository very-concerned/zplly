from __future__ import annotations

import unittest

from tests.helpers import MutableClock
from zplly.errors import JobNotCancellableError, JobNotFoundError
from zplly.jobs import JobError, JobStatus, JobStore


class JobStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = MutableClock()
        self.store = JobStore(retained_jobs=10, retention_seconds=100, clock=self.clock)

    def enqueue(self, printer_id: str = "shipping", template_id: str = "shipping") -> str:
        job = self.store.create_job(
            printer_id=printer_id,
            template_id=template_id,
            reference=None,
            zpl=b"^XA^FDhello^FS^XZ",
        )
        return job.id

    def test_create_claim_complete(self) -> None:
        job_id = self.enqueue()
        self.assertEqual(self.store.pending_total, 1)
        self.assertEqual(self.store.pending_for("shipping"), 1)

        claimed = self.store.claim_next("shipping")
        self.assertIsNotNone(claimed)
        assert claimed is not None
        self.assertEqual(claimed.id, job_id)
        self.assertIs(claimed.status, JobStatus.SENDING)
        self.assertIsNotNone(claimed.started_at)
        self.assertEqual(claimed.bytes_written, 0)
        self.assertIsNone(self.store.claim_next("shipping"))

        completed = self.store.complete(job_id, bytes_written=len(b"^XA^FDhello^FS^XZ"))
        self.assertIs(completed.status, JobStatus.COMPLETED)
        self.assertEqual(completed.bytes_written, len(b"^XA^FDhello^FS^XZ"))
        self.assertIsNone(completed.zpl)
        self.assertIsNotNone(completed.finished_at)
        self.assertEqual(self.store.pending_total, 0)
        self.assertEqual(self.store.pending_for("shipping"), 0)

    def test_fifo_order_and_requeue_to_head(self) -> None:
        first = self.enqueue()
        second = self.enqueue()
        claimed = self.store.claim_next("shipping")
        assert claimed is not None
        self.assertEqual(claimed.id, first)

        requeued = self.store.requeue(first)
        self.assertIs(requeued.status, JobStatus.QUEUED)
        self.assertIsNone(requeued.started_at)
        self.assertIsNone(requeued.bytes_written)

        claimed_again = self.store.claim_next("shipping")
        assert claimed_again is not None
        self.assertEqual(claimed_again.id, first)
        self.assertEqual(self.store.pending_total, 2)
        self.store.complete(first, bytes_written=5)
        claimed_second = self.store.claim_next("shipping")
        assert claimed_second is not None
        self.assertEqual(claimed_second.id, second)

    def test_mark_unknown_and_failed(self) -> None:
        first = self.enqueue()
        self.store.claim_next("shipping")
        unknown = self.store.mark_unknown(
            first,
            bytes_written=3,
            error=JobError(code="io_error", message="write failed"),
        )
        self.assertIs(unknown.status, JobStatus.UNKNOWN)
        self.assertEqual(unknown.bytes_written, 3)
        self.assertIsNotNone(unknown.error)
        self.assertIsNone(unknown.zpl)
        self.assertEqual(self.store.pending_total, 0)

        second = self.enqueue()
        self.store.claim_next("shipping")
        failed = self.store.mark_failed(
            second,
            error=JobError(code="disabled", message="printer disabled"),
        )
        self.assertIs(failed.status, JobStatus.FAILED)
        self.assertEqual(failed.bytes_written, 0)

    def test_cancel_queued_job(self) -> None:
        first = self.enqueue()
        second = self.enqueue()
        cancelled = self.store.cancel(first)
        self.assertIs(cancelled.status, JobStatus.CANCELLED)
        self.assertIsNotNone(cancelled.finished_at)
        self.assertIsNone(cancelled.zpl)
        self.assertEqual(self.store.pending_total, 1)

        claimed = self.store.claim_next("shipping")
        assert claimed is not None
        self.assertEqual(claimed.id, second)

        with self.assertRaises(JobNotCancellableError) as caught:
            self.store.cancel(second)
        self.assertEqual(caught.exception.status, "sending")

        with self.assertRaises(JobNotFoundError):
            self.store.cancel("missing")

    def test_list_jobs_newest_first_filters_and_limit(self) -> None:
        first = self.enqueue("shipping", "a")
        second = self.enqueue("returns", "a")
        third = self.enqueue("shipping", "b")
        self.store.claim_next("shipping")
        self.store.complete(first, bytes_written=1)

        self.assertEqual(
            [job.id for job in self.store.list_jobs()],
            [third, second, first],
        )
        self.assertEqual(
            [job.id for job in self.store.list_jobs(printer_id="shipping")],
            [third, first],
        )
        self.assertEqual(
            [job.id for job in self.store.list_jobs(status=JobStatus.COMPLETED)],
            [first],
        )
        self.assertEqual(
            [job.id for job in self.store.list_jobs(limit=1)],
            [third],
        )
        self.assertEqual(self.store.list_jobs(limit=0), [])

    def test_retention_by_count(self) -> None:
        store = JobStore(retained_jobs=2, retention_seconds=100, clock=self.clock)
        ids: list[str] = []
        for index in range(3):
            job = store.create_job(
                printer_id="shipping",
                template_id="shipping",
                reference=str(index),
                zpl=b"zpl",
            )
            ids.append(job.id)
            store.claim_next("shipping")
            store.complete(job.id, bytes_written=3)
            self.clock.advance(1)

        self.assertIsNone(store.get(ids[0]))
        self.assertIsNotNone(store.get(ids[1]))
        self.assertIsNotNone(store.get(ids[2]))
        self.assertEqual(len(store.list_jobs()), 2)

    def test_retention_by_age(self) -> None:
        store = JobStore(retained_jobs=10, retention_seconds=10, clock=self.clock)
        job = store.create_job(
            printer_id="shipping",
            template_id="shipping",
            reference=None,
            zpl=b"zpl",
        )
        store.claim_next("shipping")
        store.complete(job.id, bytes_written=3)
        self.assertIsNotNone(store.get(job.id))

        self.clock.advance(11)
        self.assertIsNone(store.get(job.id))
        self.assertEqual(store.list_jobs(), [])

    def test_retention_zero_removes_terminal_jobs_immediately(self) -> None:
        store = JobStore(retained_jobs=0, retention_seconds=100, clock=self.clock)
        job = store.create_job(
            printer_id="shipping",
            template_id="shipping",
            reference=None,
            zpl=b"zpl",
        )
        store.claim_next("shipping")
        store.complete(job.id, bytes_written=3)
        self.assertIsNone(store.get(job.id))
        self.assertEqual(store.pending_total, 0)

    def test_invalid_retention_settings(self) -> None:
        with self.assertRaises(ValueError):
            JobStore(retained_jobs=-1, retention_seconds=10)
        with self.assertRaises(ValueError):
            JobStore(retained_jobs=1, retention_seconds=0)
        with self.assertRaises(ValueError):
            JobStore(retained_jobs=1, retention_seconds=float("inf"))


if __name__ == "__main__":
    unittest.main()
