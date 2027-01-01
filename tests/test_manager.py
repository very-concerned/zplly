from __future__ import annotations

import asyncio
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tests.fakes import FakeBackend
from tests.helpers import make_config, make_media, make_printer, make_template, wait_for_job
from zplly.batches import combine_batch_zpl
from zplly.config import CutterConfig, MediaConfig, QueueConfig, TemplatesConfig
from zplly.errors import (
    CutterNotEnabledError,
    CutterTemplateError,
    InvalidFieldValueError,
    JobNotCancellableError,
    JobNotFoundError,
    MediaProfileMissingError,
    MissingFieldValueError,
    PrinterCommandFailedError,
    PrinterNotFoundError,
    PrinterUnavailableError,
    QueueFullError,
    RenderedTooLargeError,
    TemplateNotFoundError,
)
from zplly.jobs import BlockedReason, JobKind, JobStatus
from zplly.manager import (
    BATCH_TEMPLATE_ID,
    TEST_PRINT_TEMPLATE_ID,
    BatchItem,
    PrintManager,
)
from zplly.media import build_calibration_zpl, build_test_label_zpl
from zplly.printers.base import PrinterError, PrinterStatus, SendFailure
from zplly.rendering import render_zpl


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
        media: MediaConfig | None = None,
        cutter: CutterConfig | None = None,
    ) -> PrintManager:
        printer_ids = printers or ("shipping",)
        self.manager = PrintManager(
            make_config(
                *(
                    make_printer(printer_id, media=media, cutter=cutter)
                    for printer_id in printer_ids
                ),
                queue=queue,
            ),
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

    async def test_template_edits_apply_to_new_jobs_only(self) -> None:
        self.backend.set_offline("shipping")
        templates_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = replace(
            make_config(make_printer("shipping")),
            templates=TemplatesConfig(directory=templates_dir),
        )
        self.manager = PrintManager(config, {}, {"usb": self.backend})
        await self.manager.start()
        self.manager.create_template(
            "shipping",
            zpl="^XA^FDHello ${name}^FS^XZ",
        )

        first = self.manager.submit(
            printer_id="shipping",
            template_id="shipping",
            data={"name": "Ada"},
        )
        self.manager.update_template(
            "shipping",
            zpl="^XA^FDUpdated ${name}^FS^XZ",
        )
        second = self.manager.submit(
            printer_id="shipping",
            template_id="shipping",
            data={"name": "Ada"},
        )

        self.backend.set_online("shipping")
        await wait_for_job(self.manager, first.id, {JobStatus.COMPLETED})
        await wait_for_job(self.manager, second.id, {JobStatus.COMPLETED})
        self.assertEqual(
            self.backend.sent[0].data,
            b"^XA^FH_^FDHello Ada^FS^XZ",
        )
        self.assertEqual(
            self.backend.sent[1].data,
            b"^XA^FH_^FDUpdated Ada^FS^XZ",
        )

        self.manager.delete_template("shipping")
        with self.assertRaises(TemplateNotFoundError):
            self.manager.submit(
                printer_id="shipping",
                template_id="shipping",
                data={"name": "Ada"},
            )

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

    async def test_calibrate_printer_sends_profile_payload(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager(media=make_media())
        await manager.start()
        printer = manager.config.printers[0]

        result = await manager.calibrate_printer("shipping")
        expected = build_calibration_zpl(printer)
        self.assertEqual(result.printer_id, "shipping")
        self.assertEqual(result.bytes_written, len(expected))
        self.assertIn("calibration", result.message)
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(self.backend.sent[0].data, expected)

    async def test_calibrate_unknown_printer_and_missing_media(self) -> None:
        manager = self.build_manager(media=make_media())
        await manager.start()
        with self.assertRaises(PrinterNotFoundError):
            await manager.calibrate_printer("missing")

        await manager.stop()
        no_media_manager = self.build_manager()
        await no_media_manager.start()
        with self.assertRaises(MediaProfileMissingError):
            await no_media_manager.calibrate_printer("shipping")

    async def test_calibrate_offline_printer_is_unavailable(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager(media=make_media())
        await manager.start()
        with self.assertRaises(PrinterUnavailableError) as caught:
            await manager.calibrate_printer("shipping")
        self.assertIn("unavailable", str(caught.exception))
        self.assertEqual(self.backend.sent, [])

    async def test_calibrate_send_failures(self) -> None:
        self.backend.set_online("shipping")
        self.backend.queue_send_result(
            "shipping",
            SendFailure(bytes_written=0, error=PrinterError("device_busy", "printer is busy")),
        )
        self.backend.queue_send_result(
            "shipping",
            SendFailure(bytes_written=3, error=PrinterError("io_error", "write failed")),
        )
        manager = self.build_manager(media=make_media())
        await manager.start()

        with self.assertRaises(PrinterCommandFailedError) as first:
            await manager.calibrate_printer("shipping")
        self.assertEqual(first.exception.code, "device_busy")
        self.assertEqual(first.exception.bytes_written, 0)

        with self.assertRaises(PrinterCommandFailedError) as second:
            await manager.calibrate_printer("shipping")
        self.assertEqual(second.exception.code, "io_error")
        self.assertEqual(second.exception.bytes_written, 3)
        self.assertIn("unknown", str(second.exception))

    async def test_calibration_is_exclusive_with_print_jobs(self) -> None:
        self.backend.set_online("shipping")
        self.backend.block_send = True
        manager = self.build_manager(media=make_media())
        await manager.start()
        printer = manager.config.printers[0]

        submitted = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Ada"}
        )
        await asyncio.wait_for(self.backend.send_entered.wait(), timeout=1.0)

        calibrate_task = asyncio.create_task(manager.calibrate_printer("shipping"))
        await asyncio.sleep(0.02)
        self.assertFalse(calibrate_task.done())
        self.assertEqual(len(self.backend.sent), 1)

        self.backend.send_release.set()
        result = await asyncio.wait_for(calibrate_task, timeout=1.0)
        self.assertEqual(result.printer_id, "shipping")
        await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        self.assertEqual(len(self.backend.sent), 2)
        self.assertEqual(self.backend.sent[1].data, build_calibration_zpl(printer))

    async def test_submit_test_print_online(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager(media=make_media())
        await manager.start()
        printer = manager.config.printers[0]

        submitted = manager.submit_test_print("shipping")
        self.assertEqual(submitted.template_id, TEST_PRINT_TEMPLATE_ID)
        completed = await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        self.assertEqual(completed.template_id, TEST_PRINT_TEMPLATE_ID)
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(self.backend.sent[0].data, build_test_label_zpl(printer))

    async def test_submit_test_print_offline_and_errors(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager(media=make_media())
        await manager.start()

        submitted = manager.submit_test_print("shipping")
        self.assertEqual(submitted.blocked_reason, BlockedReason.PRINTER_OFFLINE)
        self.backend.set_online("shipping")
        completed = await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        self.assertIs(completed.status, JobStatus.COMPLETED)

        with self.assertRaises(PrinterNotFoundError):
            manager.submit_test_print("missing")

        await manager.stop()
        no_media_manager = self.build_manager()
        await no_media_manager.start()
        with self.assertRaises(MediaProfileMissingError):
            no_media_manager.submit_test_print("shipping")

    async def test_submit_test_print_size_limit(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager(
            media=make_media(),
            queue=QueueConfig(max_zpl_bytes=10),
        )
        await manager.start()
        with self.assertRaises(RenderedTooLargeError):
            manager.submit_test_print("shipping")
        self.assertEqual(manager.list_jobs(), [])

    async def test_regular_print_on_cutter_printer_selects_tear_off(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager(cutter=CutterConfig(enabled=True))
        await manager.start()

        submitted = manager.submit(
            printer_id="shipping", template_id="shipping", data={"name": "Ada"}
        )
        self.assertIs(submitted.kind, JobKind.PRINT)
        self.assertEqual(submitted.item_count, 1)
        completed = await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        self.assertIs(completed.kind, JobKind.PRINT)
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(
            self.backend.sent[0].data,
            b"^XA\n^MMT,N^FH_^FDHello Ada^FS^XZ",
        )

    async def test_single_print_cut_on_cutter_printer(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager(cutter=CutterConfig(enabled=True))
        await manager.start()
        template = make_template("shipping")

        submitted = manager.submit(
            printer_id="shipping",
            template_id="shipping",
            data={"name": "Ada"},
            cut=True,
        )
        self.assertIs(submitted.kind, JobKind.PRINT)
        completed = await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        self.assertIs(completed.kind, JobKind.PRINT)
        expected = combine_batch_zpl(
            [render_zpl(template.compiled, {"name": "Ada"})],
            cut=True,
        )
        self.assertEqual(self.backend.sent[0].data, expected)
        self.assertEqual(expected.count(b"^MMC,N"), 1)
        self.assertNotIn(b"^XB", expected)
        self.assertNotIn(b"^MMT", expected)

    async def test_single_print_cut_requires_cutter_and_single_label(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager()
        await manager.start()
        with self.assertRaises(CutterNotEnabledError):
            manager.submit(
                printer_id="shipping",
                template_id="shipping",
                data={"name": "Ada"},
                cut=True,
            )
        self.assertEqual(manager.list_jobs(), [])
        await manager.stop()

        self.manager = PrintManager(
            make_config(make_printer("shipping", cutter=CutterConfig(enabled=True))),
            {"shipping": make_template("shipping", zpl="^XA^FDone^FS^XZ^XA^FDtwo^FS^XZ")},
            {"usb": self.backend},
        )
        await self.manager.start()
        with self.assertRaises(CutterTemplateError):
            self.manager.submit(
                printer_id="shipping",
                template_id="shipping",
                data={},
                cut=True,
            )
        self.assertEqual(self.manager.list_jobs(), [])
        self.assertEqual(self.backend.sent, [])

    async def test_test_print_on_cutter_printer_selects_tear_off(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager(
            media=make_media(),
            cutter=CutterConfig(enabled=True),
        )
        await manager.start()

        submitted = manager.submit_test_print("shipping")
        await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        sent = self.backend.sent[0].data
        self.assertEqual(sent.count(b"^MMT,N"), 1)
        self.assertNotIn(b"^MMC", sent)
        self.assertNotIn(b"^XB", sent)

    async def test_cutter_printer_rejects_managed_template_commands(self) -> None:
        self.backend.set_online("shipping")
        self.manager = PrintManager(
            make_config(make_printer("shipping", cutter=CutterConfig(enabled=True))),
            {"shipping": make_template("shipping", zpl="^XA^MMT,N^FDHello ${name}^FS^XZ")},
            {"usb": self.backend},
        )
        await self.manager.start()

        with self.assertRaises(CutterTemplateError) as caught:
            self.manager.submit(printer_id="shipping", template_id="shipping", data={"name": "Ada"})
        self.assertIn("managed by the server", str(caught.exception))
        self.assertEqual(self.manager.list_jobs(), [])
        self.assertEqual(self.backend.sent, [])

    async def test_submit_batch_sends_single_cut_after_batch(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager(cutter=CutterConfig(enabled=True))
        await manager.start()
        template = make_template("shipping")

        submitted = manager.submit_batch(
            printer_id="shipping",
            items=[
                BatchItem("shipping", {"name": "Ada"}),
                BatchItem("shipping", {"name": "Grace"}),
            ],
            cut=True,
            reference="batch-1",
        )
        self.assertIs(submitted.kind, JobKind.BATCH)
        self.assertEqual(submitted.item_count, 2)
        self.assertEqual(submitted.template_id, BATCH_TEMPLATE_ID)
        self.assertEqual(submitted.reference, "batch-1")

        completed = await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        self.assertIs(completed.kind, JobKind.BATCH)
        expected = combine_batch_zpl(
            [
                render_zpl(template.compiled, {"name": "Ada"}),
                render_zpl(template.compiled, {"name": "Grace"}),
            ],
            cut=True,
        )
        self.assertEqual(self.backend.sent[0].data, expected)
        self.assertEqual(expected.count(b"^MMC,N"), 1)
        self.assertEqual(expected.count(b"^XB"), 1)
        self.assertNotIn(b"^MMT", expected)

    async def test_submit_batch_without_cut_works_without_cutter(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager()
        await manager.start()
        template = make_template("shipping")

        submitted = manager.submit_batch(
            printer_id="shipping",
            items=[
                BatchItem("shipping", {"name": "Ada"}),
                BatchItem("shipping", {"name": "Grace"}),
            ],
        )
        completed = await wait_for_job(manager, submitted.id, {JobStatus.COMPLETED})
        self.assertIs(completed.kind, JobKind.BATCH)
        expected = combine_batch_zpl(
            [
                render_zpl(template.compiled, {"name": "Ada"}),
                render_zpl(template.compiled, {"name": "Grace"}),
            ],
            cut=False,
        )
        self.assertEqual(self.backend.sent[0].data, expected)
        self.assertEqual(expected.count(b"^MMT,N"), 2)
        self.assertNotIn(b"^MMC", expected)
        self.assertNotIn(b"^XB", expected)

    async def test_submit_batch_cut_requires_cutter_and_known_printer(self) -> None:
        self.backend.set_online("shipping")
        manager = self.build_manager()
        await manager.start()

        with self.assertRaises(CutterNotEnabledError) as caught:
            manager.submit_batch(
                printer_id="shipping",
                items=[BatchItem("shipping", {"name": "Ada"})],
                cut=True,
            )
        self.assertIn("cutter", str(caught.exception))
        with self.assertRaises(PrinterNotFoundError):
            manager.submit_batch(
                printer_id="missing",
                items=[BatchItem("shipping", {"name": "Ada"})],
            )
        self.assertEqual(manager.list_jobs(), [])

    async def test_submit_batch_rejects_bad_templates_and_data(self) -> None:
        self.backend.set_online("shipping")
        self.manager = PrintManager(
            make_config(make_printer("shipping", cutter=CutterConfig(enabled=True))),
            {
                "shipping": make_template("shipping"),
                "mode": make_template("mode", zpl="^XA^MMT,N^FDbad^FS^XZ"),
                "multi": make_template("multi", zpl="^XA^FDone^FS^XZ^XA^FDtwo^FS^XZ"),
            },
            {"usb": self.backend},
        )
        await self.manager.start()

        with self.assertRaises(TemplateNotFoundError):
            self.manager.submit_batch(
                printer_id="shipping",
                items=[BatchItem("missing", {"name": "Ada"})],
            )
        with self.assertRaises(CutterTemplateError):
            self.manager.submit_batch(
                printer_id="shipping",
                items=[BatchItem("mode", {})],
            )
        with self.assertRaises(CutterTemplateError):
            self.manager.submit_batch(
                printer_id="shipping",
                items=[BatchItem("multi", {})],
            )
        with self.assertRaises(MissingFieldValueError):
            self.manager.submit_batch(
                printer_id="shipping",
                items=[BatchItem("shipping", {})],
            )
        self.assertEqual(self.manager.list_jobs(), [])
        self.assertEqual(self.backend.sent, [])

    async def test_offline_batch_holds_and_counts_as_one_pending_job(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager(
            cutter=CutterConfig(enabled=True),
            queue=QueueConfig(max_pending_per_printer=1),
        )
        await manager.start()

        batch = manager.submit_batch(
            printer_id="shipping",
            items=[
                BatchItem("shipping", {"name": "Ada"}),
                BatchItem("shipping", {"name": "Grace"}),
            ],
        )
        self.assertIs(batch.blocked_reason, BlockedReason.PRINTER_OFFLINE)
        printer = manager.get_printer("shipping")
        assert printer is not None
        self.assertEqual(printer.pending_jobs, 1)
        with self.assertRaises(QueueFullError):
            manager.submit_batch(
                printer_id="shipping",
                items=[BatchItem("shipping", {"name": "Ada"})],
            )

        self.backend.set_online("shipping")
        await wait_for_job(manager, batch.id, {JobStatus.COMPLETED})
        self.assertEqual(len(self.backend.sent), 1)

    async def test_submit_batch_size_limit(self) -> None:
        self.backend.set_offline("shipping")
        manager = self.build_manager(
            cutter=CutterConfig(enabled=True),
            queue=QueueConfig(max_zpl_bytes=10),
        )
        await manager.start()
        with self.assertRaises(RenderedTooLargeError):
            manager.submit_batch(
                printer_id="shipping",
                items=[BatchItem("shipping", {"name": "Ada"})],
            )
        self.assertEqual(manager.list_jobs(), [])

    async def test_missing_backend_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            PrintManager(
                make_config(make_printer("shipping")),
                {"shipping": make_template("shipping")},
                {},
            )


if __name__ == "__main__":
    unittest.main()
