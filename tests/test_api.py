from __future__ import annotations

import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient
from httpx2 import Response

from tests.fakes import FakeBackend
from tests.helpers import make_config, make_media, make_printer, make_template
from zplly.api.app import create_app
from zplly.auth import ApiKeyRecord, ApiKeyStore, Scope, hash_api_key
from zplly.batches import combine_batch_zpl
from zplly.config import Config, CutterConfig, QueueConfig, TemplatesConfig
from zplly.manager import PrintManager
from zplly.media import build_calibration_zpl, build_test_label_zpl
from zplly.printers.base import PrinterError, SendFailure
from zplly.rendering import render_zpl
from zplly.templates import Template, load_template

TEST_API_KEY = "zplly_test_admin_key"
TEST_KEY_STORE = ApiKeyStore(
    [
        ApiKeyRecord(
            name="test-admin",
            key_hash=hash_api_key(TEST_API_KEY),
            scopes=(Scope.ADMIN,),
        )
    ]
)


def as_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise AssertionError(f"expected a JSON object, got {type(value).__name__}")
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise AssertionError("expected string JSON object keys")
        item_value: object = item
        result[key] = item_value
    return result


def object_body(response: Response) -> dict[str, object]:
    body: object = response.json()
    return as_object(body)


def list_body(response: Response) -> list[dict[str, object]]:
    body: object = response.json()
    if not isinstance(body, list):
        raise AssertionError(f"expected a JSON list, got {type(body).__name__}")
    items: list[dict[str, object]] = []
    for item in body:
        item_value: object = item
        items.append(as_object(item_value))
    return items


def error_code(body: dict[str, object]) -> str:
    error = as_object(body["error"])
    code = error["code"]
    if not isinstance(code, str):
        raise AssertionError("error code is not a string")
    return code


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = FakeBackend()
        self.backend.set_online("shipping")

    def make_client(
        self,
        *,
        config: Config | None = None,
        templates: dict[str, Template] | None = None,
        api_keys: ApiKeyStore | None = None,
        headers: dict[str, str] | None = None,
        web_assets: Path | None = None,
    ) -> TestClient:
        manager = PrintManager(
            config or make_config(make_printer("shipping")),
            templates if templates is not None else {"shipping": make_template("shipping")},
            {"usb": self.backend},
        )
        app = create_app(
            manager,
            api_keys=TEST_KEY_STORE if api_keys is None else api_keys,
            web_assets=web_assets,
        )
        request_headers = (
            {"Authorization": f"Bearer {TEST_API_KEY}"} if headers is None else headers
        )
        return self.enterContext(TestClient(app, headers=request_headers))

    def wait_for_job(
        self,
        client: TestClient,
        job_id: str,
        status: str = "completed",
    ) -> dict[str, object]:
        deadline = time.monotonic() + 1.0
        last_body: dict[str, object] | None = None
        while time.monotonic() < deadline:
            response = client.get(f"/api/v1/jobs/{job_id}")
            self.assertEqual(response.status_code, 200)
            body = object_body(response)
            last_body = body
            if body["status"] == status:
                return body
            time.sleep(0.005)
        raise AssertionError(f"job did not reach {status}; last body: {last_body}")

    def test_healthz(self) -> None:
        client = self.make_client()
        response = client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(object_body(response), {"status": "ok"})

    def test_ui_static_serving_and_security_headers(self) -> None:
        assets = Path(self.enterContext(tempfile.TemporaryDirectory())) / "web"
        (assets / "assets").mkdir(parents=True)
        (assets / "index.html").write_text(
            "<!doctype html><title>zplly ui test</title>",
            encoding="utf-8",
        )
        (assets / "assets" / "app-abc123.js").write_text(
            "console.log('zplly ui');",
            encoding="utf-8",
        )
        (assets.parent / "secret.txt").write_text("do not serve", encoding="utf-8")
        client = self.make_client(web_assets=assets)

        root = client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertIn("text/html", root.headers.get("content-type", ""))
        self.assertIn("zplly ui test", root.text)
        self.assertIn("default-src 'self'", root.headers.get("content-security-policy", ""))
        self.assertEqual(root.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(root.headers.get("referrer-policy"), "no-referrer")
        self.assertEqual(root.headers.get("x-frame-options"), "DENY")
        self.assertEqual(root.headers.get("cache-control"), "no-cache")

        fallback = client.get("/templates/shipping")
        self.assertEqual(fallback.status_code, 200)
        self.assertIn("zplly ui test", fallback.text)
        self.assertIn("frame-ancestors 'none'", fallback.headers.get("content-security-policy", ""))

        asset = client.get("/assets/app-abc123.js")
        self.assertEqual(asset.status_code, 200)
        self.assertEqual(asset.text, "console.log('zplly ui');")
        self.assertEqual(
            asset.headers.get("cache-control"),
            "public, max-age=31536000, immutable",
        )
        self.assertIn("script-src 'self'", asset.headers.get("content-security-policy", ""))

        missing_asset = client.get("/assets/missing.js")
        self.assertEqual(missing_asset.status_code, 404)
        self.assertEqual(error_code(object_body(missing_asset)), "not_found")
        missing_api = client.get("/api/v1/missing")
        self.assertEqual(missing_api.status_code, 404)
        self.assertEqual(error_code(object_body(missing_api)), "not_found")
        traversal = client.get("/assets/..%2F..%2Fsecret.txt")
        self.assertEqual(traversal.status_code, 404)
        self.assertNotIn("do not serve", traversal.text)

        docs = client.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("swagger", docs.text.lower())
        self.assertNotIn("zplly ui test", docs.text)

    def test_missing_ui_assets_returns_build_hint(self) -> None:
        missing = Path(self.enterContext(tempfile.TemporaryDirectory())) / "missing"
        client = self.make_client(web_assets=missing)
        root = client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertIn("zplly management UI is not built", root.text)
        self.assertIn("/docs", root.text)
        self.assertEqual(root.headers.get("cache-control"), "no-store")
        self.assertEqual(client.get("/api/v1/printers").status_code, 200)

    def test_swagger_docs_are_enabled(self) -> None:
        client = self.make_client()
        docs = client.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("text/html", docs.headers.get("content-type", ""))
        self.assertIn("swagger", docs.text.lower())
        self.assertIn("persistAuthorization", docs.text)

        openapi = client.get("/openapi.json")
        self.assertEqual(openapi.status_code, 200)
        schema = object_body(openapi)
        paths = as_object(schema["paths"])
        self.assertIn("/api/v1/print", paths)
        self.assertIn("/api/v1/auth/me", paths)
        self.assertIn("/healthz", paths)
        self.assertNotIn("/{full_path}", paths)
        components = as_object(schema["components"])
        security_schemes = as_object(components["securitySchemes"])
        scheme = as_object(security_schemes["ZpllyBearer"])
        self.assertEqual(scheme["type"], "http")
        self.assertEqual(scheme["scheme"], "bearer")
        self.assertEqual(scheme["bearerFormat"], "zplly API key")
        print_operation = as_object(as_object(paths["/api/v1/print"])["post"])
        self.assertEqual(print_operation["security"], [{"ZpllyBearer": []}])

    def test_print_success_and_job_status(self) -> None:
        client = self.make_client()
        response = client.post(
            "/api/v1/print",
            json={
                "printer": "shipping",
                "template": "shipping",
                "data": {"name": "Ada"},
                "reference": "order-1234",
            },
        )
        self.assertEqual(response.status_code, 202)
        created = object_body(response)
        self.assertEqual(created["printer"], "shipping")
        self.assertEqual(created["template"], "shipping")
        self.assertEqual(created["reference"], "order-1234")
        self.assertEqual(created["status"], "queued")
        self.assertIsNone(created["blocked_reason"])
        self.assertNotIn("zpl", created)
        self.assertNotIn("data", created)
        job_id = created["id"]
        self.assertIsInstance(job_id, str)
        assert isinstance(job_id, str)

        completed = self.wait_for_job(client, job_id)
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["bytes_written"], completed["bytes_total"])
        self.assertIsNone(completed["error"])
        self.assertIsNone(completed["blocked_reason"])
        self.assertIsNotNone(completed["started_at"])
        self.assertIsNotNone(completed["finished_at"])
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(self.backend.sent[0].data, b"^XA^FH_^FDHello Ada^FS^XZ")

        fetched = client.get(f"/api/v1/jobs/{job_id}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(object_body(fetched), completed)

    def test_print_converts_boolean_data(self) -> None:
        client = self.make_client()
        response = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "shipping", "data": {"name": True}},
        )
        self.assertEqual(response.status_code, 202)
        job_id = object_body(response)["id"]
        assert isinstance(job_id, str)
        self.wait_for_job(client, job_id)
        self.assertEqual(self.backend.sent[0].data, b"^XA^FH_^FDHello true^FS^XZ")

    def test_single_print_with_cut_flag(self) -> None:
        template = make_template("shipping")
        client = self.make_client(
            config=make_config(make_printer("shipping", cutter=CutterConfig(enabled=True))),
            templates={"shipping": template},
        )
        response = client.post(
            "/api/v1/print",
            json={
                "printer": "shipping",
                "template": "shipping",
                "data": {"name": "Ada"},
                "cut": True,
            },
        )
        self.assertEqual(response.status_code, 202)
        created = object_body(response)
        self.assertEqual(created["kind"], "print")
        job_id = created["id"]
        assert isinstance(job_id, str)
        self.wait_for_job(client, job_id)
        expected = combine_batch_zpl(
            [render_zpl(template.compiled, {"name": "Ada"})],
            cut=True,
        )
        self.assertEqual(self.backend.sent[0].data, expected)
        self.assertEqual(expected.count(b"^MMC,N"), 1)
        self.assertNotIn(b"^XB", expected)
        self.assertNotIn(b"^MMT", expected)

    def test_single_print_cut_requires_cutter_enabled(self) -> None:
        client = self.make_client()
        response = client.post(
            "/api/v1/print",
            json={
                "printer": "shipping",
                "template": "shipping",
                "data": {"name": "Ada"},
                "cut": True,
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(error_code(object_body(response)), "cutter_not_enabled")
        self.assertEqual(self.backend.sent, [])
        self.assertEqual(client.get("/api/v1/jobs").json(), [])

    def test_single_print_defaults_to_no_cut(self) -> None:
        client = self.make_client()
        response = client.post(
            "/api/v1/print",
            json={
                "printer": "shipping",
                "template": "shipping",
                "data": {"name": "Ada"},
            },
        )
        self.assertEqual(response.status_code, 202)
        job_id = object_body(response)["id"]
        assert isinstance(job_id, str)
        self.wait_for_job(client, job_id)
        self.assertEqual(
            self.backend.sent[0].data,
            b"^XA^FH_^FDHello Ada^FS^XZ",
        )

    def test_batch_print_completes_with_single_cut(self) -> None:
        printer = make_printer("shipping", cutter=CutterConfig(enabled=True))
        template = make_template("shipping")
        client = self.make_client(
            config=make_config(printer),
            templates={"shipping": template},
        )

        printer_body = object_body(client.get("/api/v1/printers/shipping"))
        self.assertTrue(printer_body["cutter_enabled"])

        response = client.post(
            "/api/v1/print/batch",
            json={
                "printer": "shipping",
                "items": [
                    {"template": "shipping", "data": {"name": "Ada"}},
                    {"template": "shipping", "data": {"name": "Grace"}},
                ],
                "cut": True,
                "reference": "batch-1",
            },
        )
        self.assertEqual(response.status_code, 202)
        created = object_body(response)
        self.assertEqual(created["kind"], "batch")
        self.assertEqual(created["template"], "__batch__")
        self.assertEqual(created["item_count"], 2)
        self.assertEqual(created["reference"], "batch-1")
        job_id = created["id"]
        assert isinstance(job_id, str)

        completed = self.wait_for_job(client, job_id)
        self.assertEqual(completed["kind"], "batch")
        self.assertEqual(completed["item_count"], 2)
        expected = combine_batch_zpl(
            [
                render_zpl(template.compiled, {"name": "Ada"}),
                render_zpl(template.compiled, {"name": "Grace"}),
            ],
            cut=True,
        )
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(self.backend.sent[0].data, expected)
        self.assertEqual(expected.count(b"^MMC,N"), 1)
        self.assertEqual(expected.count(b"^XB"), 1)
        self.assertNotIn(b"^MMT", expected)

    def test_batch_without_cut_allowed_without_cutter(self) -> None:
        template = make_template("shipping")
        client = self.make_client(
            config=make_config(make_printer("shipping")),
            templates={"shipping": template},
        )
        response = client.post(
            "/api/v1/print/batch",
            json={
                "printer": "shipping",
                "items": [
                    {"template": "shipping", "data": {"name": "Ada"}},
                    {"template": "shipping", "data": {"name": "Grace"}},
                ],
            },
        )
        self.assertEqual(response.status_code, 202)
        created = object_body(response)
        job_id = created["id"]
        assert isinstance(job_id, str)
        completed = self.wait_for_job(client, job_id)
        self.assertEqual(completed["kind"], "batch")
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

    def test_batch_cut_requires_cutter_enabled(self) -> None:
        client = self.make_client()
        response = client.post(
            "/api/v1/print/batch",
            json={
                "printer": "shipping",
                "items": [{"template": "shipping", "data": {"name": "Ada"}}],
                "cut": True,
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(error_code(object_body(response)), "cutter_not_enabled")
        self.assertEqual(self.backend.sent, [])
        self.assertEqual(client.get("/api/v1/jobs").json(), [])

    def test_batch_validation_and_template_conflicts(self) -> None:
        templates = {
            "shipping": make_template("shipping"),
            "mode": make_template("mode", zpl="^XA^MMT,N^FDbad^FS^XZ"),
            "multi": make_template("multi", zpl="^XA^FDone^FS^XZ^XA^FDtwo^FS^XZ"),
        }
        client = self.make_client(
            config=make_config(make_printer("shipping", cutter=CutterConfig(enabled=True))),
            templates=templates,
        )

        conflicting = client.post(
            "/api/v1/print/batch",
            json={
                "printer": "shipping",
                "items": [{"template": "mode", "data": {}}],
            },
        )
        self.assertEqual(conflicting.status_code, 422)
        self.assertEqual(error_code(object_body(conflicting)), "invalid_cutter_template")

        multi = client.post(
            "/api/v1/print/batch",
            json={
                "printer": "shipping",
                "items": [{"template": "multi", "data": {}}],
            },
        )
        self.assertEqual(multi.status_code, 422)
        self.assertEqual(error_code(object_body(multi)), "invalid_cutter_template")

        missing_template = client.post(
            "/api/v1/print/batch",
            json={
                "printer": "shipping",
                "items": [{"template": "missing", "data": {}}],
            },
        )
        self.assertEqual(missing_template.status_code, 404)
        self.assertEqual(error_code(object_body(missing_template)), "template_not_found")

        empty = client.post(
            "/api/v1/print/batch",
            json={"printer": "shipping", "items": []},
        )
        self.assertEqual(empty.status_code, 422)
        self.assertEqual(error_code(object_body(empty)), "validation_error")
        self.assertEqual(client.get("/api/v1/jobs").json(), [])
        self.assertEqual(self.backend.sent, [])

    def test_offline_printer_holds_job_then_completes(self) -> None:
        self.backend.set_offline("shipping")
        client = self.make_client()
        response = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "shipping", "data": {"name": "Ada"}},
        )
        self.assertEqual(response.status_code, 202)
        created = object_body(response)
        self.assertEqual(created["blocked_reason"], "printer_offline")
        job_id = created["id"]
        assert isinstance(job_id, str)

        printer_response = client.get("/api/v1/printers/shipping")
        self.assertEqual(printer_response.status_code, 200)
        printer = object_body(printer_response)
        self.assertEqual(printer["status"], "offline")
        self.assertEqual(printer["pending_jobs"], 1)
        self.assertEqual(as_object(printer["error"])["code"], "device_not_found")
        self.assertEqual(self.backend.sent, [])

        self.backend.set_online("shipping")
        self.wait_for_job(client, job_id)
        self.assertEqual(len(self.backend.sent), 1)

    def test_submission_error_envelopes(self) -> None:
        client = self.make_client()

        response = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "shipping", "data": {}},
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(error_code(object_body(response)), "missing_value")

        response = client.post(
            "/api/v1/print",
            json={"printer": "missing", "template": "shipping", "data": {"name": "Ada"}},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(error_code(object_body(response)), "printer_not_found")

        response = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "missing", "data": {"name": "Ada"}},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(error_code(object_body(response)), "template_not_found")

        self.assertEqual(len(client.get("/api/v1/jobs").json()), 0)
        self.assertEqual(self.backend.sent, [])

    def test_request_validation_envelope(self) -> None:
        client = self.make_client()
        invalid_requests: list[object] = [
            {"printer": "shipping", "template": "shipping", "data": {"name": None}},
            {"printer": "shipping", "template": "shipping", "data": {"name": ["Ada"]}},
            {"printer": "shipping", "template": "shipping", "data": {"name": {"first": "Ada"}}},
            {"printer": "shipping", "template": "shipping", "data": [], "extra": 1},
            {"printer": "", "template": "shipping", "data": {"name": "Ada"}},
        ]
        for payload in invalid_requests:
            with self.subTest(payload=payload):
                response = client.post("/api/v1/print", json=payload)
                self.assertEqual(response.status_code, 422)
                body = object_body(response)
                self.assertEqual(error_code(body), "validation_error")
                self.assertEqual(set(body), {"error"})

    def test_rendered_zpl_too_large(self) -> None:
        client = self.make_client(
            config=make_config(
                make_printer("shipping"),
                queue=QueueConfig(max_zpl_bytes=5),
            )
        )
        response = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "shipping", "data": {"name": "Ada"}},
        )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(error_code(object_body(response)), "rendered_zpl_too_large")

    def test_queue_full_returns_429_and_cancel_frees_space(self) -> None:
        self.backend.set_offline("shipping")
        client = self.make_client(
            config=make_config(
                make_printer("shipping"),
                queue=QueueConfig(max_pending_per_printer=1),
            )
        )
        first = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "shipping", "data": {"name": "Ada"}},
        )
        self.assertEqual(first.status_code, 202)
        first_id = object_body(first)["id"]
        assert isinstance(first_id, str)

        second = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "shipping", "data": {"name": "Grace"}},
        )
        self.assertEqual(second.status_code, 429)
        self.assertEqual(error_code(object_body(second)), "queue_full")

        cancelled = client.delete(f"/api/v1/jobs/{first_id}")
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(object_body(cancelled)["status"], "cancelled")

        third = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "shipping", "data": {"name": "Grace"}},
        )
        self.assertEqual(third.status_code, 202)

    def test_job_not_found_cancel_conflict_and_list_filters(self) -> None:
        self.backend.set_offline("shipping")
        client = self.make_client()

        missing = client.get("/api/v1/jobs/missing")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(error_code(object_body(missing)), "job_not_found")
        missing_cancel = client.delete("/api/v1/jobs/missing")
        self.assertEqual(missing_cancel.status_code, 404)

        first = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "shipping", "data": {"name": "Ada"}},
        )
        second = client.post(
            "/api/v1/print",
            json={"printer": "shipping", "template": "shipping", "data": {"name": "Grace"}},
        )
        first_id = object_body(first)["id"]
        second_id = object_body(second)["id"]
        assert isinstance(first_id, str) and isinstance(second_id, str)

        cancelled = client.delete(f"/api/v1/jobs/{first_id}")
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(object_body(cancelled)["status"], "cancelled")
        again = client.delete(f"/api/v1/jobs/{first_id}")
        self.assertEqual(again.status_code, 409)
        again_body = object_body(again)
        self.assertEqual(error_code(again_body), "job_not_cancellable")
        self.assertIsInstance(as_object(again_body["error"])["message"], str)

        all_jobs = list_body(client.get("/api/v1/jobs"))
        self.assertEqual([job["id"] for job in all_jobs], [second_id, first_id])
        cancelled_jobs = list_body(client.get("/api/v1/jobs?status=cancelled"))
        self.assertEqual([job["id"] for job in cancelled_jobs], [first_id])
        limited = list_body(client.get("/api/v1/jobs?limit=1"))
        self.assertEqual([job["id"] for job in limited], [second_id])
        by_printer = list_body(client.get("/api/v1/jobs?printer=shipping"))
        self.assertEqual(len(by_printer), 2)
        self.assertEqual(list_body(client.get("/api/v1/jobs?printer=missing")), [])

        invalid_status = client.get("/api/v1/jobs?status=bogus")
        self.assertEqual(invalid_status.status_code, 422)
        self.assertEqual(error_code(object_body(invalid_status)), "validation_error")
        invalid_limit = client.get("/api/v1/jobs?limit=0")
        self.assertEqual(invalid_limit.status_code, 422)

    def test_printer_and_template_endpoints(self) -> None:
        templates = {
            "shipping": make_template("shipping"),
            "returns": make_template(
                "returns",
                zpl="^XA^FDReturn ${order_id}^FS^XZ",
            ),
        }
        client = self.make_client(templates=templates)

        printers = list_body(client.get("/api/v1/printers"))
        self.assertEqual(len(printers), 1)
        self.assertEqual(printers[0]["id"], "shipping")
        self.assertEqual(printers[0]["status"], "online")
        self.assertEqual(printers[0]["device_path"], "/dev/fake-shipping")
        self.assertEqual(printers[0]["pending_jobs"], 0)
        self.assertIsNone(printers[0]["error"])
        self.assertIsNone(printers[0]["media"])
        self.assertIsNotNone(printers[0]["last_seen_at"])

        missing_printer = client.get("/api/v1/printers/missing")
        self.assertEqual(missing_printer.status_code, 404)
        self.assertEqual(error_code(object_body(missing_printer)), "printer_not_found")

        summaries = list_body(client.get("/api/v1/templates"))
        self.assertEqual([item["id"] for item in summaries], ["returns", "shipping"])
        self.assertEqual(summaries[0]["placeholders"], ["order_id"])
        self.assertNotIn("zpl", summaries[0])

        detail = object_body(client.get("/api/v1/templates/shipping"))
        self.assertEqual(detail["id"], "shipping")
        self.assertEqual(detail["placeholders"], ["name"])
        zpl = detail["zpl"]
        self.assertIsInstance(zpl, str)
        assert isinstance(zpl, str)
        self.assertIn("^FDHello ${name}^FS", zpl)

        missing_template = client.get("/api/v1/templates/missing")
        self.assertEqual(missing_template.status_code, 404)
        self.assertEqual(error_code(object_body(missing_template)), "template_not_found")

    def test_template_crud_persists_files_and_metadata(self) -> None:
        templates_dir = Path(self.enterContext(tempfile.TemporaryDirectory())) / "templates"
        templates_dir.mkdir()
        config = replace(
            make_config(make_printer("shipping")),
            templates=TemplatesConfig(directory=templates_dir),
        )
        client = self.make_client(config=config, templates={})
        zpl = "^XA^FDHello ${name}^FS^XZ"

        created_response = client.post(
            "/api/v1/templates",
            json={
                "id": "shipping",
                "name": "Shipping label",
                "description": "4 x 6 inch label",
                "width_mm": 101.6,
                "height_mm": 152.4,
                "gap_mm": 3.0,
                "zpl": zpl,
            },
        )
        self.assertEqual(created_response.status_code, 201)
        self.assertEqual(created_response.headers.get("location"), "/api/v1/templates/shipping")
        created = object_body(created_response)
        self.assertEqual(created["id"], "shipping")
        self.assertEqual(created["name"], "Shipping label")
        self.assertEqual(created["width_mm"], 101.6)
        self.assertEqual(created["height_mm"], 152.4)
        self.assertEqual(created["gap_mm"], 3.0)
        self.assertEqual(created["placeholders"], ["name"])
        self.assertEqual(created["zpl"], zpl)

        path = templates_dir / "shipping.toml"
        loaded = load_template(path)
        self.assertEqual(loaded.width_mm, 101.6)
        self.assertEqual(loaded.height_mm, 152.4)
        self.assertEqual(loaded.gap_mm, 3.0)

        summaries = list_body(client.get("/api/v1/templates"))
        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0]["width_mm"], 101.6)
        self.assertNotIn("zpl", summaries[0])
        detail = object_body(client.get("/api/v1/templates/shipping"))
        self.assertEqual(detail["zpl"], zpl)

        updated_response = client.put(
            "/api/v1/templates/shipping",
            json={
                "description": None,
                "width_mm": 50.8,
                "height_mm": 25.4,
                "zpl": "^XA^FDUpdated ${name}^FS^XZ",
            },
        )
        self.assertEqual(updated_response.status_code, 200)
        updated = object_body(updated_response)
        self.assertEqual(updated["name"], "shipping")
        self.assertIsNone(updated["description"])
        self.assertEqual(updated["width_mm"], 50.8)
        self.assertEqual(updated["height_mm"], 25.4)
        self.assertIsNone(updated["gap_mm"])
        self.assertEqual(updated["placeholders"], ["name"])
        reloaded = load_template(path)
        self.assertEqual(reloaded.name, "shipping")
        self.assertIsNone(reloaded.description)
        self.assertEqual(reloaded.width_mm, 50.8)
        self.assertEqual(reloaded.height_mm, 25.4)
        self.assertIsNone(reloaded.gap_mm)
        self.assertEqual(reloaded.zpl, "^XA^FDUpdated ${name}^FS^XZ")

        duplicate = client.post(
            "/api/v1/templates",
            json={"id": "shipping", "zpl": "^XA^FDOther^FS^XZ"},
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(error_code(object_body(duplicate)), "template_exists")
        self.assertIn("Updated ${name}", path.read_text(encoding="utf-8"))

        missing_update = client.put(
            "/api/v1/templates/missing",
            json={"zpl": "^XA^XZ"},
        )
        self.assertEqual(missing_update.status_code, 404)
        self.assertEqual(error_code(object_body(missing_update)), "template_not_found")

        deleted = client.delete("/api/v1/templates/shipping")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(deleted.content, b"")
        self.assertFalse(path.exists())
        self.assertEqual(client.get("/api/v1/templates/shipping").status_code, 404)
        self.assertEqual(client.delete("/api/v1/templates/shipping").status_code, 404)

    def test_template_crud_validates_payloads(self) -> None:
        templates_dir = Path(self.enterContext(tempfile.TemporaryDirectory())) / "templates"
        templates_dir.mkdir()
        config = replace(
            make_config(make_printer("shipping")),
            templates=TemplatesConfig(directory=templates_dir),
        )
        client = self.make_client(config=config, templates={})

        cases: list[tuple[dict[str, object], str]] = [
            ({"id": "bad-id", "zpl": "not zpl"}, "invalid_template"),
            ({"id": "Bad ID", "zpl": "^XA^XZ"}, "invalid_template"),
            ({"id": "blank", "name": "   ", "zpl": "^XA^XZ"}, "invalid_template"),
            (
                {"id": "width", "width_mm": 0, "zpl": "^XA^XZ"},
                "invalid_template",
            ),
            (
                {"id": "gap", "gap_mm": -1.0, "zpl": "^XA^XZ"},
                "invalid_template",
            ),
            (
                {"id": "extra", "zpl": "^XA^XZ", "unknown": True},
                "validation_error",
            ),
        ]
        for payload, expected_code in cases:
            with self.subTest(payload=payload):
                response = client.post("/api/v1/templates", json=payload)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(error_code(object_body(response)), expected_code)
        self.assertEqual(list(templates_dir.iterdir()), [])
        self.assertEqual(list_body(client.get("/api/v1/templates")), [])

    def test_printer_media_and_maintenance_endpoints(self) -> None:
        media = make_media()
        printer_config = make_printer("shipping", media=media)
        client = self.make_client(config=make_config(printer_config))

        printer = object_body(client.get("/api/v1/printers/shipping"))
        self.assertEqual(
            printer["media"],
            {
                "tracking": "gap",
                "width_mm": 50.8,
                "height_mm": 25.4,
                "dpmm": 8,
                "gap_mm": 3.0,
                "label_top_dots": 0,
                "left_shift_dots": 0,
            },
        )

        calibration_response = client.post("/api/v1/printers/shipping/calibrate")
        self.assertEqual(calibration_response.status_code, 200)
        calibration = object_body(calibration_response)
        expected_calibration = build_calibration_zpl(printer_config)
        self.assertEqual(calibration["printer"], "shipping")
        self.assertEqual(calibration["bytes_written"], len(expected_calibration))
        message = calibration["message"]
        self.assertIsInstance(message, str)
        assert isinstance(message, str)
        self.assertIn("calibration", message)
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(self.backend.sent[0].data, expected_calibration)

        test_response = client.post("/api/v1/printers/shipping/test-print")
        self.assertEqual(test_response.status_code, 202)
        created = object_body(test_response)
        self.assertEqual(created["template"], "__test_print__")
        self.assertEqual(created["status"], "queued")
        job_id = created["id"]
        assert isinstance(job_id, str)
        completed = self.wait_for_job(client, job_id)
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(len(self.backend.sent), 2)
        self.assertEqual(
            self.backend.sent[1].data,
            build_test_label_zpl(printer_config),
        )

    def test_maintenance_requires_media_profile(self) -> None:
        client = self.make_client()
        for path in [
            "/api/v1/printers/shipping/calibrate",
            "/api/v1/printers/shipping/test-print",
        ]:
            with self.subTest(path=path):
                response = client.post(path)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(error_code(object_body(response)), "media_profile_missing")

    def test_calibrate_offline_returns_503_and_test_print_queues(self) -> None:
        self.backend.set_offline("shipping")
        client = self.make_client(config=make_config(make_printer("shipping", media=make_media())))

        calibrate = client.post("/api/v1/printers/shipping/calibrate")
        self.assertEqual(calibrate.status_code, 503)
        self.assertEqual(error_code(object_body(calibrate)), "printer_unavailable")

        test_print = client.post("/api/v1/printers/shipping/test-print")
        self.assertEqual(test_print.status_code, 202)
        created = object_body(test_print)
        self.assertEqual(created["blocked_reason"], "printer_offline")
        job_id = created["id"]
        assert isinstance(job_id, str)

        self.backend.set_online("shipping")
        self.wait_for_job(client, job_id)

    def test_maintenance_unknown_printer_and_calibration_failure(self) -> None:
        self.backend.set_online("shipping")
        self.backend.queue_send_result(
            "shipping",
            SendFailure(
                bytes_written=0,
                error=PrinterError("device_busy", "printer is busy"),
            ),
        )
        client = self.make_client(config=make_config(make_printer("shipping", media=make_media())))

        unknown_calibrate = client.post("/api/v1/printers/missing/calibrate")
        self.assertEqual(unknown_calibrate.status_code, 404)
        self.assertEqual(error_code(object_body(unknown_calibrate)), "printer_not_found")
        unknown_test = client.post("/api/v1/printers/missing/test-print")
        self.assertEqual(unknown_test.status_code, 404)
        self.assertEqual(error_code(object_body(unknown_test)), "printer_not_found")

        failed = client.post("/api/v1/printers/shipping/calibrate")
        self.assertEqual(failed.status_code, 502)
        body = object_body(failed)
        self.assertEqual(error_code(body), "printer_command_failed")
        error_message = as_object(body["error"])["message"]
        self.assertIsInstance(error_message, str)
        assert isinstance(error_message, str)
        self.assertIn("device_busy", error_message)

    def test_unknown_route_and_method_error_envelopes(self) -> None:
        client = self.make_client()
        not_found = client.get("/api/v1/nope")
        self.assertEqual(not_found.status_code, 404)
        self.assertEqual(error_code(object_body(not_found)), "not_found")

        method_not_allowed = client.post("/healthz")
        self.assertEqual(method_not_allowed.status_code, 405)
        self.assertEqual(error_code(object_body(method_not_allowed)), "method_not_allowed")

    def test_request_body_limit_uses_error_envelope(self) -> None:
        client = self.make_client(
            config=make_config(
                make_printer("shipping"),
                queue=QueueConfig(max_request_bytes=200),
            )
        )
        payload = {
            "printer": "shipping",
            "template": "shipping",
            "data": {"name": "Ada"},
            "reference": "x" * 300,
        }
        response = client.post("/api/v1/print", json=payload)
        self.assertEqual(response.status_code, 413)
        self.assertEqual(error_code(object_body(response)), "request_too_large")

    def test_chunked_request_body_limit(self) -> None:
        client = self.make_client(
            config=make_config(
                make_printer("shipping"),
                queue=QueueConfig(max_request_bytes=200),
            )
        )
        body = b'{"printer":"shipping","template":"shipping","data":{"name":"' + b"x" * 300 + b'"}}'
        chunks = iter([body[:50], body[50:]])
        response = client.post(
            "/api/v1/print",
            content=chunks,
            headers={"content-type": "application/json"},
        )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(error_code(object_body(response)), "request_too_large")


if __name__ == "__main__":
    unittest.main()
