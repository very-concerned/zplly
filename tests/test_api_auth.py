from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from tests.fakes import FakeBackend
from tests.helpers import make_config, make_media, make_printer, make_template
from zplly.api.app import create_app
from zplly.auth import (
    ApiKeyRecord,
    ApiKeyStore,
    Scope,
    hash_api_key,
    write_key_records,
)
from zplly.config import AuthConfig, CutterConfig
from zplly.errors import AuthConfigError
from zplly.manager import PrintManager

ADMIN_TOKEN = "zplly_admin_test_token"
PRINT_TOKEN = "zplly_print_test_token"
READ_TOKEN = "zplly_read_test_token"


def make_key_store() -> ApiKeyStore:
    return ApiKeyStore(
        [
            ApiKeyRecord("admin", hash_api_key(ADMIN_TOKEN), (Scope.ADMIN,)),
            ApiKeyRecord("print", hash_api_key(PRINT_TOKEN), (Scope.PRINT,)),
            ApiKeyRecord("read", hash_api_key(READ_TOKEN), (Scope.READ,)),
        ]
    )


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def error_code(body: dict[str, object]) -> str:
    error = body.get("error")
    if not isinstance(error, dict):
        raise AssertionError(f"missing error envelope: {body!r}")
    code = error.get("code")
    if not isinstance(code, str):
        raise AssertionError(f"missing error code: {body!r}")
    return code


class ApiAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = FakeBackend()
        self.backend.set_online("shipping")

    def make_client(
        self,
        *,
        token: str | None = None,
        api_keys: ApiKeyStore | None = None,
        media: bool = True,
        cutter: bool = False,
        headers: dict[str, str] | None = None,
    ) -> TestClient:
        printer = make_printer(
            "shipping",
            media=make_media() if media else None,
            cutter=CutterConfig(enabled=cutter) if cutter else None,
        )
        manager = PrintManager(
            make_config(printer),
            {"shipping": make_template("shipping")},
            {"usb": self.backend},
        )
        app = create_app(
            manager,
            api_keys=make_key_store() if api_keys is None else api_keys,
        )
        if headers is None:
            headers = auth_header(token) if token is not None else {}
        return self.enterContext(TestClient(app, headers=headers))

    def test_healthz_is_public_and_api_requires_valid_key(self) -> None:
        client = self.make_client()
        self.assertEqual(client.get("/healthz").status_code, 200)

        protected_requests: list[tuple[str, str, dict[str, object] | None]] = [
            ("GET", "/api/v1/auth/me", None),
            ("GET", "/api/v1/jobs", None),
            ("GET", "/api/v1/jobs/missing", None),
            ("DELETE", "/api/v1/jobs/missing", None),
            ("GET", "/api/v1/printers", None),
            ("GET", "/api/v1/printers/shipping", None),
            ("GET", "/api/v1/templates", None),
            ("GET", "/api/v1/templates/shipping", None),
            (
                "POST",
                "/api/v1/templates",
                {"id": "new", "zpl": "^XA^XZ"},
            ),
            (
                "PUT",
                "/api/v1/templates/shipping",
                {"zpl": "^XA^XZ"},
            ),
            ("DELETE", "/api/v1/templates/shipping", None),
            (
                "POST",
                "/api/v1/print",
                {
                    "printer": "shipping",
                    "template": "shipping",
                    "data": {"name": "Ada"},
                },
            ),
            (
                "POST",
                "/api/v1/print/batch",
                {
                    "printer": "shipping",
                    "items": [{"template": "shipping", "data": {"name": "Ada"}}],
                },
            ),
            ("POST", "/api/v1/printers/shipping/calibrate", None),
            ("POST", "/api/v1/printers/shipping/test-print", None),
        ]
        for method, path, payload in protected_requests:
            with self.subTest(method=method, path=path):
                response = client.request(method, path, json=payload)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(error_code(response.json()), "unauthorized")
                self.assertEqual(response.headers.get("www-authenticate"), "Bearer")
                self.assertNotIn("zplly_", response.text)
        self.assertEqual(self.backend.sent, [])

        bad_token = client.get(
            "/api/v1/jobs",
            headers={"Authorization": "Bearer not-a-real-key"},
        )
        self.assertEqual(bad_token.status_code, 401)
        self.assertEqual(error_code(bad_token.json()), "unauthorized")

        bad_scheme = client.get(
            "/api/v1/jobs",
            headers={"Authorization": "Basic dXNlcjpwYXNz"},
        )
        self.assertEqual(bad_scheme.status_code, 401)

    def test_auth_me_returns_identity_for_any_scope(self) -> None:
        cases = [
            (ADMIN_TOKEN, "admin", ["admin"]),
            (PRINT_TOKEN, "print", ["print"]),
            (READ_TOKEN, "read", ["read"]),
        ]
        for token, expected_name, expected_scopes in cases:
            with self.subTest(token=expected_name):
                client = self.make_client(token=token)
                response = client.get("/api/v1/auth/me")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.json(),
                    {"name": expected_name, "scopes": expected_scopes},
                )

    def test_print_scope(self) -> None:
        self.backend.set_offline("shipping")
        client = self.make_client(token=PRINT_TOKEN)

        submitted = client.post(
            "/api/v1/print",
            json={
                "printer": "shipping",
                "template": "shipping",
                "data": {"name": "Ada"},
            },
        )
        self.assertEqual(submitted.status_code, 202)
        job_id = submitted.json()["id"]
        self.assertIsInstance(job_id, str)
        assert isinstance(job_id, str)

        for path in [
            "/api/v1/jobs",
            "/api/v1/jobs/" + job_id,
            "/api/v1/printers",
            "/api/v1/printers/shipping",
            "/api/v1/templates",
            "/api/v1/templates/shipping",
        ]:
            with self.subTest(path=path):
                denied = client.get(path)
                self.assertEqual(denied.status_code, 403)
                self.assertEqual(error_code(denied.json()), "insufficient_scope")
                self.assertNotIn(PRINT_TOKEN, denied.text)

        for path in [
            "/api/v1/printers/shipping/calibrate",
            "/api/v1/printers/shipping/test-print",
        ]:
            with self.subTest(path=path):
                denied_post = client.post(path)
                self.assertEqual(denied_post.status_code, 403)
                self.assertEqual(error_code(denied_post.json()), "insufficient_scope")
        template_requests: list[tuple[str, str, dict[str, object]]] = [
            ("POST", "/api/v1/templates", {"id": "new", "zpl": "^XA^XZ"}),
            ("PUT", "/api/v1/templates/shipping", {"zpl": "^XA^XZ"}),
            ("DELETE", "/api/v1/templates/shipping", {}),
        ]
        for method, path, payload in template_requests:
            with self.subTest(method=method, path=path):
                denied = client.request(method, path, json=payload)
                self.assertEqual(denied.status_code, 403)
                self.assertEqual(error_code(denied.json()), "insufficient_scope")
        self.assertEqual(self.backend.sent, [])

        cancelled = client.delete(f"/api/v1/jobs/{job_id}")
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["status"], "cancelled")

    def test_print_scope_can_submit_cutter_batches(self) -> None:
        client = self.make_client(token=PRINT_TOKEN, cutter=True)
        response = client.post(
            "/api/v1/print/batch",
            json={
                "printer": "shipping",
                "items": [{"template": "shipping", "data": {"name": "Ada"}}],
            },
        )
        self.assertEqual(response.status_code, 202)
        body: object = response.json()
        assert isinstance(body, dict)
        self.assertEqual(body.get("kind"), "batch")
        self.assertEqual(body.get("item_count"), 1)

    def test_read_scope(self) -> None:
        client = self.make_client(token=READ_TOKEN)
        for path in [
            "/api/v1/auth/me",
            "/api/v1/jobs",
            "/api/v1/printers",
            "/api/v1/printers/shipping",
            "/api/v1/templates",
            "/api/v1/templates/shipping",
        ]:
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 200)

        print_denied = client.post(
            "/api/v1/print",
            json={
                "printer": "shipping",
                "template": "shipping",
                "data": {"name": "Ada"},
            },
        )
        self.assertEqual(print_denied.status_code, 403)
        self.assertEqual(error_code(print_denied.json()), "insufficient_scope")

        for path in [
            "/api/v1/printers/shipping/calibrate",
            "/api/v1/printers/shipping/test-print",
        ]:
            with self.subTest(path=path):
                denied = client.post(path)
                self.assertEqual(denied.status_code, 403)
                self.assertEqual(error_code(denied.json()), "insufficient_scope")

        template_requests: list[tuple[str, str, dict[str, object]]] = [
            ("POST", "/api/v1/templates", {"id": "new", "zpl": "^XA^XZ"}),
            ("PUT", "/api/v1/templates/shipping", {"zpl": "^XA^XZ"}),
            ("DELETE", "/api/v1/templates/shipping", {}),
        ]
        for method, path, payload in template_requests:
            with self.subTest(method=method, path=path):
                denied = client.request(method, path, json=payload)
                self.assertEqual(denied.status_code, 403)
                self.assertEqual(error_code(denied.json()), "insufficient_scope")

    def test_admin_scope_is_a_superset(self) -> None:
        client = self.make_client(token=ADMIN_TOKEN)
        self.assertEqual(client.get("/api/v1/jobs").status_code, 200)
        self.assertEqual(client.get("/api/v1/printers").status_code, 200)
        self.assertEqual(client.get("/api/v1/templates").status_code, 200)

        submitted = client.post(
            "/api/v1/print",
            json={
                "printer": "shipping",
                "template": "shipping",
                "data": {"name": "Ada"},
            },
        )
        self.assertEqual(submitted.status_code, 202)
        calibrated = client.post("/api/v1/printers/shipping/calibrate")
        self.assertEqual(calibrated.status_code, 200)
        test_print = client.post("/api/v1/printers/shipping/test-print")
        self.assertEqual(test_print.status_code, 202)

    def test_empty_key_store_locks_api_but_health_works(self) -> None:
        client = self.make_client(api_keys=ApiKeyStore())
        self.assertEqual(client.get("/healthz").status_code, 200)
        denied = client.get("/api/v1/jobs")
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(error_code(denied.json()), "unauthorized")

    def test_create_app_loads_key_file_from_config(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            keys_path = directory / "api_keys.toml"
            write_key_records(
                keys_path,
                [
                    ApiKeyRecord(
                        "reader",
                        hash_api_key(READ_TOKEN),
                        (Scope.READ,),
                    )
                ],
            )
            config = replace(
                make_config(make_printer("shipping", media=make_media())),
                auth=AuthConfig(keys_file=keys_path),
            )
            manager = PrintManager(
                config,
                {"shipping": make_template("shipping")},
                {"usb": self.backend},
            )
            with TestClient(create_app(manager), headers=auth_header(READ_TOKEN)) as client:
                self.assertEqual(client.get("/api/v1/printers").status_code, 200)

            missing_config = replace(
                config,
                auth=AuthConfig(keys_file=directory / "missing.toml"),
            )
            missing_manager = PrintManager(
                missing_config,
                {"shipping": make_template("shipping")},
                {"usb": self.backend},
            )
            with self.assertRaises(AuthConfigError):
                create_app(missing_manager)


if __name__ == "__main__":
    unittest.main()
