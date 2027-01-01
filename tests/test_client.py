from __future__ import annotations

import unittest

from tests.http_stub import StubHttpServer
from zplly.client import (
    BatchItemInput,
    ServerClient,
    ServerRequestError,
    ServerResponseError,
    ServerUnavailableError,
)


def calibration_payload() -> dict[str, object]:
    return {
        "printer": "shipping",
        "bytes_written": 29,
        "message": "media calibration sent",
    }


def job_payload(*, job_id: str = "job-1", status: str = "completed") -> dict[str, object]:
    terminal = status in {"completed", "failed", "unknown", "cancelled"}
    return {
        "id": job_id,
        "status": status,
        "printer": "shipping",
        "template": "__test_print__",
        "reference": None,
        "created_at": "2026-01-01T00:00:00Z",
        "started_at": "2026-01-01T00:00:01Z" if status != "queued" else None,
        "finished_at": "2026-01-01T00:00:02Z" if terminal else None,
        "bytes_total": 100,
        "bytes_written": 100 if terminal and status == "completed" else None,
        "error": None,
        "blocked_reason": None,
        "kind": "print",
        "item_count": 1,
    }


class ServerClientTests(unittest.TestCase):
    def make_server(
        self,
        responses: dict[tuple[str, str], list[tuple[int, object]]],
    ) -> StubHttpServer:
        server = StubHttpServer(responses)
        self.addCleanup(server.close)
        return server

    def test_calibrate(self) -> None:
        server = self.make_server(
            {("POST", "/api/v1/printers/shipping/calibrate"): [(200, calibration_payload())]}
        )
        client = ServerClient(server.base_url, timeout=2.0)
        result = client.calibrate("shipping")
        self.assertEqual(result.printer, "shipping")
        self.assertEqual(result.bytes_written, 29)
        self.assertEqual(server.requests, [("POST", "/api/v1/printers/shipping/calibrate")])
        self.assertEqual(server.authorization, [None])

    def test_api_key_is_sent_as_bearer_header(self) -> None:
        server = self.make_server(
            {
                ("POST", "/api/v1/print"): [(202, job_payload(status="queued"))],
                ("GET", "/api/v1/jobs/job-1"): [(200, job_payload())],
            }
        )
        client = ServerClient(
            server.base_url,
            api_key="zplly_secret_token",
            timeout=2.0,
        )
        created = client.submit_print(printer="shipping", template="shipping", data={})
        client.get_job(created.id)
        self.assertEqual(
            server.authorization,
            ["Bearer zplly_secret_token", "Bearer zplly_secret_token"],
        )

    def test_test_print_and_get_job(self) -> None:
        server = self.make_server(
            {
                ("POST", "/api/v1/printers/shipping/test-print"): [
                    (202, job_payload(status="queued"))
                ],
                ("GET", "/api/v1/jobs/job-1"): [(200, job_payload())],
            }
        )
        client = ServerClient(server.base_url, timeout=2.0)
        created = client.test_print("shipping")
        self.assertEqual(created.id, "job-1")
        self.assertEqual(created.status.value, "queued")
        job = client.get_job(created.id)
        self.assertEqual(job.status.value, "completed")
        self.assertEqual(
            server.requests,
            [
                ("POST", "/api/v1/printers/shipping/test-print"),
                ("GET", "/api/v1/jobs/job-1"),
            ],
        )

    def test_submit_print_sends_json_body(self) -> None:
        server = self.make_server(
            {("POST", "/api/v1/print"): [(202, job_payload(status="queued"))]}
        )
        client = ServerClient(server.base_url, timeout=2.0)
        job = client.submit_print(
            printer="shipping",
            template="shipping",
            data={"name": "Ada", "count": 3, "ok": True},
            reference="order-1",
        )
        self.assertEqual(job.id, "job-1")
        self.assertEqual(job.status.value, "queued")
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "shipping",
                    "template": "shipping",
                    "data": {"name": "Ada", "count": 3, "ok": True},
                    "reference": "order-1",
                }
            ],
        )

    def test_submit_print_omits_absent_reference(self) -> None:
        server = self.make_server(
            {("POST", "/api/v1/print"): [(202, job_payload(status="queued"))]}
        )
        client = ServerClient(server.base_url, timeout=2.0)
        client.submit_print(printer="shipping", template="shipping", data={})
        self.assertEqual(
            server.bodies,
            [{"printer": "shipping", "template": "shipping", "data": {}}],
        )

    def test_submit_print_cut_flag_is_optional(self) -> None:
        server = self.make_server(
            {("POST", "/api/v1/print"): [(202, job_payload(status="queued"))]}
        )
        client = ServerClient(server.base_url, timeout=2.0)
        client.submit_print(
            printer="shipping",
            template="shipping",
            data={},
            cut=True,
        )
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "shipping",
                    "template": "shipping",
                    "data": {},
                    "cut": True,
                }
            ],
        )

    def test_invalid_job_response(self) -> None:
        server = self.make_server(
            {("POST", "/api/v1/print"): [(202, {"id": "job-1", "status": "bogus"})]}
        )
        client = ServerClient(server.base_url, timeout=2.0)
        with self.assertRaises(ServerResponseError) as caught:
            client.submit_print(printer="shipping", template="shipping", data={})
        self.assertIn("invalid job response", str(caught.exception))

    def test_submit_batch_sends_items_and_cut_flag(self) -> None:
        payload = job_payload(status="queued")
        payload["kind"] = "batch"
        payload["template"] = "__batch__"
        payload["item_count"] = 2
        server = self.make_server({("POST", "/api/v1/print/batch"): [(202, payload)]})
        client = ServerClient(server.base_url, timeout=2.0)
        job = client.submit_batch(
            printer="shipping",
            items=[
                BatchItemInput("shipping", {"name": "Ada"}),
                BatchItemInput("shipping", {"name": "Grace"}),
            ],
            cut=True,
            reference="batch-1",
        )
        self.assertEqual(job.kind.value, "batch")
        self.assertEqual(job.item_count, 2)
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "shipping",
                    "items": [
                        {"template": "shipping", "data": {"name": "Ada"}},
                        {"template": "shipping", "data": {"name": "Grace"}},
                    ],
                    "cut": True,
                    "reference": "batch-1",
                }
            ],
        )

    def test_submit_batch_defaults_to_no_cut_and_no_reference(self) -> None:
        payload = job_payload(status="queued")
        payload["kind"] = "batch"
        payload["template"] = "__batch__"
        server = self.make_server({("POST", "/api/v1/print/batch"): [(202, payload)]})
        client = ServerClient(server.base_url, timeout=2.0)
        client.submit_batch(
            printer="shipping",
            items=[BatchItemInput("shipping", {"name": "Ada"})],
        )
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "shipping",
                    "items": [{"template": "shipping", "data": {"name": "Ada"}}],
                    "cut": False,
                }
            ],
        )

    def test_ids_are_url_quoted(self) -> None:
        server = self.make_server(
            {("POST", "/api/v1/printers/a%2Fb/calibrate"): [(200, calibration_payload())]}
        )
        client = ServerClient(server.base_url, timeout=2.0)
        client.calibrate("a/b")
        self.assertEqual(server.requests, [("POST", "/api/v1/printers/a%2Fb/calibrate")])

    def test_http_error_envelope(self) -> None:
        server = self.make_server(
            {
                ("POST", "/api/v1/printers/shipping/calibrate"): [
                    (
                        503,
                        {
                            "error": {
                                "code": "printer_unavailable",
                                "message": "printer 'shipping' is unavailable: offline",
                            }
                        },
                    )
                ]
            }
        )
        client = ServerClient(server.base_url, timeout=2.0)
        with self.assertRaises(ServerRequestError) as caught:
            client.calibrate("shipping")
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(caught.exception.code, "printer_unavailable")
        self.assertIn("unavailable", str(caught.exception))

    def test_http_error_without_json_falls_back(self) -> None:
        server = self.make_server(
            {("POST", "/api/v1/printers/shipping/calibrate"): [(500, b"boom")]}
        )
        client = ServerClient(server.base_url, timeout=2.0)
        with self.assertRaises(ServerRequestError) as caught:
            client.calibrate("shipping")
        self.assertIn("HTTP 500", str(caught.exception))
        self.assertIsNone(caught.exception.code)

    def test_invalid_json_response(self) -> None:
        server = self.make_server(
            {("POST", "/api/v1/printers/shipping/calibrate"): [(200, b"not json")]}
        )
        client = ServerClient(server.base_url, timeout=2.0)
        with self.assertRaises(ServerResponseError):
            client.calibrate("shipping")

    def test_invalid_response_schema(self) -> None:
        server = self.make_server(
            {("POST", "/api/v1/printers/shipping/calibrate"): [(200, {"unexpected": True})]}
        )
        client = ServerClient(server.base_url, timeout=2.0)
        with self.assertRaises(ServerResponseError) as caught:
            client.calibrate("shipping")
        self.assertIn("invalid calibration response", str(caught.exception))

    def test_unavailable_server(self) -> None:
        server = StubHttpServer({})
        base_url = server.base_url
        server.close()
        client = ServerClient(base_url, timeout=1.0)
        with self.assertRaises(ServerUnavailableError) as caught:
            client.calibrate("shipping")
        self.assertIn("could not reach zplly server", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
