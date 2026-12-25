from __future__ import annotations

import asyncio
import unittest

from tests.fakes import FakeBackend
from tests.helpers import make_config, make_printer, make_template, wait_for_job
from zplly.config import QueueConfig
from zplly.errors import (
    InvalidFieldValueError,
    JobNotCancellableError,
    JobNotFoundError,
    MissingFieldValueError,
    PrinterNotFoundError,
    QueueFullError,
    RenderedTooLargeError,
    TemplateNotFoundError,
)
from zplly.jobs import BlockedReason, JobStatus
from zplly.manager import PrintManager
from zplly.printers.base import PrinterError, PrinterStatus, SendFailure


class PrintManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.backend = FakeBackend()

    async def asyncTearDown(self) -> None:
        if hasattr(self, "manager"):
            await self.manager.stop()

    def build_manager(
        self,
        *printers: str,
        queue: QueueConfig | None = None,
    ) -> PrintManager:
        printer_ids = printers or ("shipping",)
        self.manager = PrintManager(
            make_config(*(make_printer(printer_id) for printer_id in printer_ids), queue=queue),
            {"shipping": make_template("shipping")},
            {"usb": self.backend},
        )
        return self.manager

    async def test_online_job_renders_and_completes(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager()
        await manager.start()

        submitted = manager.submit(
            printer_id="shipping",
            template_id="shipping",
            data={"name": "Ada"},
            reference="order-1234",
        )
        self.assertIs(submitted.status, JobStatus.QUEUED)
        self.assertIsNone(submitted.blocked_reason)

        completed = await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        self.assertEqual(completed.reference, "order-1234")
        self.assertEqual(completed.bytes_written, completed.total_bytes)
        self.assertIsNotNone(completed.started_at)
        self.assertIsNotNone(completed.finished_at)
        self.assertEqual(
            self.backend.sent[0].data,
            b"^XA^FH_^FDHello Ada^FS^XZ",
        )
        self.assertEqual(
            [call for call in self.backend.probe_calls],
            ["shipping", "shipping"],
        )
        printer = manager.get_printer("shipping")
        assert printer is not None
        self.assertIs(printer.status, PrinterStatus.ONLINE)
        self.assertEqual(printer.pending_jobs, 0)
        self.assertEqual(printer.device_path, "/dev/fake-shipping")

    async def test_offline_printer_holds_jobs_and_resumes_in_order(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager()
        await manager.start()

        printer = manager.get_printer("shipping")
        assert printer is not None
        self.assertIs(printer.status, PrinterStatus.OFFLINE)
        self.assertEqual(printer.error.code if printer.error else None, "device_not_found")

        first = manager.submit(printer_id="shipping", template_id="shipping", data={"name": "Ada"})
        second = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Grace"}
        )
        self.assertIs(first.blocked_reason, BlockedReason.PRINTER_OFFLINE)
        self.assertIs(second.blocked_reason, BlockedReason.PRINTER_OFFLINE)

        await asyncio.sleep(0.05)
        self.assertEqual(self.backend.sent, [])
        first_view = manager.get_job(first.id)
        assert first_view is not None
        self.assertIs(first_view.status, JobStatus.QUEUED)
        printer = manager.get_printer("shipping")
        assert printer is not None
        self.assertEqual(printer.pending_jobs, 2)

        self.backend.set_online("shipping")
        await wait_for_job(manager, first.id, {JobStatus.COMPLETED})
        await wait_for_job(manager, second.id, {JobStatus.COMPLETED})

        self.assertEqual(len(self.backend.sent), 2)
        self.assertIn(b"Ada", self.backend.sent[0].data)
        self.assertIn(b"Grace", self.backend.sent[1].data)
        printer = manager.get_printer("shipping")
        assert printer is not None
        self.assertIs(printer.status, PrinterStatus.ONLINE)
        self.assertEqual(printer.pending_jobs, 0)

    async def test_printer_error_is_reported_and_recovers(self) -> None:
        self.backend.set_error("shipping", "permission_denied", "device is not writable")
        manager = self.build_manager()
        await manager.start()

        submitted = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Ada"}
        )
        self.assertIs(submitted.blocked_reason, BlockedReason.PRINTER_ERROR)
        printer = manager.get_printer("shipping")
        assert printer is not None
        self.assertIs(printer.status, PrinterStatus.ERROR)
        self.assertEqual(printer.error, PrinterError("permission_denied", "device is not writable"))
        self.assertEqual(self.backend.sent, [])

        self.backend.set_online("shipping")
        await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        printer = manager.get_printer("shipping")
        assert printer is not None
        self.assertIs(printer.status, PrinterStatus.ONLINE)
        self.assertIsNone(printer.error)

    async def test_partial_write_becomes_unknown_and_queue_continues(self) -> None:
        self.backend.set_online("shipping")
        self.backend.queue_send_result(
            "shipping",
            SendFailure(
                bytes_written=5,
                error=PrinterError("io_error", "write failed"),
            ),
        )
        manager = self.build_manager()
        await manager.start()

        first = manager.submit(printer_id="shipping", template_id="shipping", data={"name": "Ada"})
        second = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Grace"}
        )
        unknown = await wait_for_job(manager, first.id, {JobStatus.UNKNOWN})
        self.assertEqual(unknown.bytes_written, 5)
        self.assertIsNotNone(unknown.error)
        self.assertEqual(unknown.error.code if unknown.error else None, "io_error")
        self.assertIsNotNone(unknown.finished_at)

        completed = await wait_for_job(manager, second.id, {JobStatus.COMPLETED})
        self.assertIs(completed.status, JobStatus.COMPLETED)
        self.assertEqual(len(self.backend.sent), 2)
        self.assertIn(b"Ada", self.backend.sent[0].data)
        self.assertIn(b"Grace", self.backend.sent[1].data)

    async def test_zero_byte_failure_retries_same_job(self) -> None:
        self.backend.set_online("shipping")
        self.backend.queue_send_result(
            "shipping",
            SendFailure(
                bytes_written=0,
                error=PrinterError("device_busy", "printer is busy"),
            ),
        )
        manager = self.build_manager()
        await manager.start()

        submitted = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Ada"}
        )
        completed = await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        self.assertEqual(completed.id, submitted.id)
        self.assertEqual(completed.bytes_written, completed.total_bytes)
        self.assertEqual(len(self.backend.sent), 2)
        self.assertEqual(self.backend.sent[0].data, self.backend.sent[1].data)
        self.assertEqual(len(manager.list_jobs()), 1)

    async def test_printers_are_independent(self) -> None:
        self.backend.set_offline("shipping")
        self.backend.set_online("returns")
        manager = self.build_manager("shipping", "returns")
        await manager.start()

        shipping = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Ada"}
        )
        returns = manager.submit(
            printer_id="returns", template_id="shipping", data={"name": "Grace"}
        )
        completed = await wait_for_job(manager, returns.id, {JobStatus.COMPLETED})
        self.assertIs(completed.status, JobStatus.COMPLETED)
        shipping_view = manager.get_job(shipping.id)
        assert shipping_view is not None
        self.assertIs(shipping_view.status, JobStatus.QUEUED)
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(self.backend.sent[0].printer_id, "returns")
        self.assertEqual(
            [printer.id for printer in manager.list_printers()],
            ["shipping", "returns"],
        )

    async def test_queue_limits_and_cancel_frees_space(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager(
            "shipping",
            queue=QueueConfig(max_pending_total=10, max_pending_per_printer=1),
        )
        await manager.start()

        first = manager.submit(printer_id="shipping", template_id="shipping", data={"name": "Ada"})
        with self.assertRaises(QueueFullError):
            manager.submit(printer_id="shipping", template_id="shipping", data={"name": "Grace"})
        self.assertEqual(len(manager.list_jobs()), 1)

        cancelled = manager.cancel_job(first.id)
        self.assertIs(cancelled.status, JobStatus.CANCELLED)
        second = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Grace"}
        )
        self.assertIs(second.status, JobStatus.QUEUED)
        self.assertEqual(len(manager.list_jobs()), 2)

    async def test_total_queue_limit(self) -> None:
        self.backend.set_offline("shipping")
        self.backend.set_offline("returns")
        manager = self.build_manager(
            "shipping",
            "returns",
            queue=QueueConfig(max_pending_total=1, max_pending_per_printer=10),
        )
        await manager.start()

        manager.submit(printer_id="shipping", template_id="shipping", data={"name": "Ada"})
        with self.assertRaises(QueueFullError) as caught:
            manager.submit(printer_id="returns", template_id="shipping", data={"name": "Grace"})
        self.assertIn("total limit", str(caught.exception))

    async def test_cancel_queued_job_prevents_printing(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager()
        await manager.start()

        submitted = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Ada"}
        )
        cancelled = manager.cancel_job(submitted.id)
        self.assertIs(cancelled.status, JobStatus.CANCELLED)
        self.assertIs(cancelled.blocked_reason, None)
        printer = manager.get_printer("shipping")
        assert printer is not None
        self.assertEqual(printer.pending_jobs, 0)

        self.backend.set_online("shipping")
        await asyncio.sleep(0.05)
        self.assertEqual(self.backend.sent, [])

        with self.assertRaises(JobNotCancellableError) as caught:
            manager.cancel_job(submitted.id)
        self.assertEqual(caught.exception.status, "cancelled")
        with self.assertRaises(JobNotFoundError):
            manager.cancel_job("missing")

    async def test_sending_job_cannot_be_cancelled(self) -> None:
        self.backend.set_online("shipping")
        self.backend.block_send = True
        manager = self.build_manager()
        await manager.start()

        submitted = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Ada"}
        )
        await asyncio.wait_for(self.backend.send_entered.wait(), timeout=1.0)
        sending = manager.get_job(submitted.id)
        assert sending is not None
        self.assertIs(sending.status, JobStatus.SENDING)
        self.assertEqual(sending.bytes_written, 0)

        with self.assertRaises(JobNotCancellableError) as caught:
            manager.cancel_job(submitted.id)
        self.assertEqual(caught.exception.status, "sending")

        self.backend.send_release.set()
        await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})

    async def test_graceful_stop_drains_in_flight_job_only(self) -> None:
        self.backend.set_online("shipping")
        self.backend.block_send = True
        manager = self.build_manager()
        await manager.start()

        first = manager.submit(printer_id="shipping", template_id="shipping", data={"name": "Ada"})
        second = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Grace"}
        )
        await asyncio.wait_for(self.backend.send_entered.wait(), timeout=1.0)

        stop_task = asyncio.create_task(manager.stop())
        await asyncio.sleep(0.02)
        self.assertFalse(stop_task.done())

        self.backend.send_release.set()
        await asyncio.wait_for(stop_task, timeout=1.0)

        first_done = manager.get_job(first.id)
        second_waiting = manager.get_job(second.id)
        assert first_done is not None and second_waiting is not None
        self.assertIs(first_done.status, JobStatus.COMPLETED)
        self.assertIs(second_waiting.status, JobStatus.QUEUED)
        self.assertEqual(len(self.backend.sent), 1)

        with self.assertRaises(RuntimeError):
            await manager.start()

    async def test_submission_validation_errors_do_not_enqueue(self) -> None:
        manager = self.build_manager()
        self.backend.set_offline("shipping")
        await manager.start()

        with self.assertRaises(PrinterNotFoundError):
            manager.submit(printer_id="missing", template_id="shipping", data={"name": "Ada"})
        with self.assertRaises(TemplateNotFoundError):
            manager.submit(printer_id="shipping", template_id="missing", data={"name": "Ada"})
        with self.assertRaises(MissingFieldValueError):
            manager.submit(printer_id="shipping", template_id="shipping", data={})
        with self.assertRaises(InvalidFieldValueError):
            manager.submit(printer_id="shipping", template_id="shipping", data={"name": ["Ada"]})
        self.assertEqual(len(manager.list_jobs()), 0)
        self.assertEqual(self.backend.sent, [])

    async def test_rendered_size_limit(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager(
            "shipping",
            queue=QueueConfig(max_zpl_bytes=5),
        )
        await manager.start()

        with self.assertRaises(RenderedTooLargeError):
            manager.submit(printer_id="shipping", template_id="shipping", data={"name": "Ada"})
        self.assertEqual(manager.list_jobs(), [])

    async def test_job_list_filters_and_limit(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager()
        await manager.start()

        first = manager.submit(printer_id="shipping", template_id="shipping", data={"name": "Ada"})
        second = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Grace"}
        )
        manager.cancel_job(first.id)

        self.assertEqual(
            [job.id for job in manager.list_jobs()],
            [second.id, first.id],
        )
        self.assertEqual(
            [job.id for job in manager.list_jobs(status=JobStatus.CANCELLED)],
            [first.id],
        )
        self.assertEqual(
            [job.id for job in manager.list_jobs(limit=1)],
            [second.id],
        )
        self.assertEqual(manager.list_jobs(printer_id="missing"), [])

    async def test_missing_backend_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            PrintManager(
                make_config(make_printer("shipping")),
                {"shipping": make_template("shipping")},
                {},
            )


if __name__ == "__main__":
    unittest.main()
