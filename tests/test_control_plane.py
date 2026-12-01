import base64
import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import image
import dashboard as tank_dashboard
import control_plane.database as control_database
from control_plane.database import ControlDatabase
from control_plane.module_manager import ModuleManager
from control_plane.app import ControlPlane, _artifact_image_bytes
from control_plane.router import _join_provider_url, _rewrite_json_image_field


class ControlDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = ControlDatabase(self.root)
        self.database.initialize()

    def tearDown(self):
        self.temporary.cleanup()

    def bootstrap(self):
        token = self.database._bootstrap_token()
        return self.database.bootstrap_admin(
            token,
            "admin",
            "a-strong-admin-password",
            "Administrator",
        )

    def test_bootstrap_hashes_credentials_and_generates_router_key(self):
        result = self.bootstrap()
        self.assertTrue(result["router_key"].startswith("tank_sk_"))
        self.assertFalse(self.database.bootstrap_required())
        self.assertEqual(
            self.database.authenticate_password("admin", "a-strong-admin-password")["role"],
            "admin",
        )
        raw_database = self.database.path.read_bytes()
        self.assertNotIn(result["router_key"].encode("utf-8"), raw_database)
        self.assertNotIn(b"a-strong-admin-password", raw_database)
        identity = self.database.authenticate_router_key(result["router_key"])
        self.assertEqual(identity["username"], "admin")
        self.assertTrue(self.database.list_router_keys(result["user"]["id"])[0]["recoverable"])
        self.assertEqual(
            self.database.reveal_router_key(result["user"]["id"])["router_key"],
            result["router_key"],
        )

    def test_password_minimum_is_eight_characters(self):
        admin = self.bootstrap()
        accepted = self.database.create_user(
            admin["user"]["id"], "eight", "12345678", "user", "Eight"
        )
        self.assertEqual(
            self.database.authenticate_password("eight", "12345678")["id"],
            accepted["user"]["id"],
        )
        with self.assertRaisesRegex(ValueError, "at least 8"):
            self.database.create_user(
                admin["user"]["id"], "short", "1234567", "user", "Short"
            )

    def test_permanent_router_key_is_not_retired_by_idle_window(self):
        result = self.bootstrap()
        with self.database.connect() as connection:
            connection.execute(
                "UPDATE router_keys SET last_used_at=? WHERE user_id=?",
                (0, result["user"]["id"]),
            )
        with patch.object(control_database, "ROUTER_KEY_IDLE_DAYS", 1):
            self.assertIsNotNone(self.database.authenticate_router_key(result["router_key"]))
        self.assertTrue(self.database.list_router_keys(result["user"]["id"])[0]["active"])

    def test_router_keys_support_independent_scope_and_expiration(self):
        result = self.bootstrap()
        created = self.database.create_router_key(
            result["user"]["id"], result["user"]["id"], "readonly", "read", 1
        )
        identity = self.database.authenticate_router_key(created["router_key"])
        self.assertEqual(identity["access_scope"], "read")
        self.assertIsNotNone(identity["expires_at"])
        with self.database.connect() as connection:
            connection.execute("UPDATE router_keys SET expires_at=0 WHERE id=?", (created["id"],))
        self.assertIsNone(self.database.authenticate_router_key(created["router_key"]))

    def test_api_request_ledger_filters_and_expires(self):
        self.database.record_api_request(
            user_id=None, method="GET", path="/v1/models", status_code=200,
            outcome="success", elapsed_ms=12.5, client_ip="192.0.2.10",
            user_agent="test", provider="replicate", model="example/model",
        )
        self.database.record_api_request(
            user_id=None, method="POST", path="/v1/images/edits", status_code=422,
            outcome="failed", elapsed_ms=20, client_ip="192.0.2.11",
            user_agent="test", provider="replicate", model="example/model",
        )
        self.assertEqual(len(self.database.list_api_requests(outcome="success")), 1)
        failed = self.database.list_api_requests(outcome="failed")[0]
        self.assertEqual(failed["client_ip"], "192.0.2.11")
        self.assertEqual(failed["status_code"], 422)

    def test_artifact_extractor_accepts_base64_and_urls_without_retaining_text(self):
        sample = b"\x89PNG\r\n\x1a\nartifact-bytes-that-are-long-enough"
        encoded = __import__("base64").b64encode(sample).decode("ascii")
        found = _artifact_image_bytes({"data": [{"b64_json": encoded}]})
        self.assertEqual(found[0][1], sample)

    def test_legacy_hash_only_router_key_stays_valid_but_cannot_be_revealed(self):
        result = self.bootstrap()
        with self.database.connect() as connection:
            connection.execute(
                "UPDATE router_keys SET key_encrypted='' WHERE user_id=?",
                (result["user"]["id"],),
            )
        self.assertEqual(
            self.database.authenticate_router_key(result["router_key"])["username"],
            "admin",
        )
        self.assertFalse(self.database.list_router_keys(result["user"]["id"])[0]["recoverable"])
        with self.assertRaisesRegex(ValueError, "legacy API key"):
            self.database.reveal_router_key(result["user"]["id"])

    def test_initialize_migrates_hash_only_router_key_schema(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "legacy.sqlite3"
            connection = sqlite3.connect(path)
            try:
                connection.execute(
                    """
                    CREATE TABLE router_keys (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        name TEXT NOT NULL DEFAULT 'default',
                        key_hash TEXT NOT NULL UNIQUE,
                        key_prefix TEXT NOT NULL,
                        key_suffix TEXT NOT NULL,
                        active INTEGER NOT NULL DEFAULT 1,
                        created_at REAL NOT NULL,
                        last_used_at REAL
                    )
                    """
                )
                connection.commit()
            finally:
                connection.close()
            migrated = ControlDatabase(root, path)
            migrated.initialize()
            with migrated.connect() as connection:
                columns = {
                    row["name"]
                    for row in connection.execute("PRAGMA table_info(router_keys)").fetchall()
                }
            self.assertIn("key_encrypted", columns)

    def test_image_artifact_retention_is_opt_in_and_user_scoped(self):
        admin = self.bootstrap()
        user_id = admin["user"]["id"]
        self.assertFalse(self.database.image_artifact_preferences(user_id)["retain_image_artifacts"])
        self.database.set_image_artifact_preferences(user_id, user_id, True)
        self.database.save_request_artifact(
            user_id,
            {
                "request_id": "retention-test",
                "provider": "replicate",
                "model": "example/model",
                "files": [{"name": "image-1.png", "bytes": 123}],
            },
        )
        self.assertTrue(self.database.image_artifact_preferences(user_id)["retain_image_artifacts"])
        self.assertEqual(
            self.database.request_artifact(user_id, "retention-test")["files"][0]["name"],
            "image-1.png",
        )

    def test_direct_provider_request_uses_single_enabled_account_for_retention(self):
        admin = self.bootstrap()
        user_id = admin["user"]["id"]
        self.database.set_image_artifact_preferences(user_id, user_id, True)
        plane = ControlPlane()
        plane.base_dir = self.root
        plane.database = self.database
        request = SimpleNamespace(state=SimpleNamespace())

        self.assertEqual(plane.retention_owner_for_request(request), user_id)
        self.assertEqual(request.state.tank_router_user_id, user_id)
        self.assertEqual(
            request.state.tank_retention_owner_source,
            "single_enabled_account",
        )

        second = self.database.create_user(
            user_id, "second", "a-strong-second-password", "user", "Second"
        )
        self.database.set_image_artifact_preferences(
            user_id, second["user"]["id"], True
        )
        ambiguous = SimpleNamespace(state=SimpleNamespace())
        self.assertIsNone(plane.retention_owner_for_request(ambiguous))

    def test_retained_image_ciphertext_does_not_expose_image_bytes(self):
        sample = b"\x89PNG\r\n\x1a\nretained-test-image"
        encrypted = self.database.secret_box.encrypt_bytes(sample)
        self.assertNotEqual(encrypted, sample)
        self.assertNotIn(sample, encrypted)
        self.assertEqual(self.database.secret_box.decrypt_bytes(encrypted), sample)

    def test_retained_media_migrates_to_persistent_data_directory(self):
        plane = ControlPlane()
        plane.base_dir = self.root
        plane.database = self.database
        plane.router = object()
        plane.services = object()
        plane.modules = object()
        plane.web_dir = self.root / "web"
        legacy = self.root / "runtime" / "retained" / "7" / "request-1"
        legacy.mkdir(parents=True)
        (legacy / "image.png.fernet").write_bytes(b"encrypted-pixels")

        self.assertEqual(plane.migrate_legacy_retained_artifacts(), 1)
        destination = plane.retained_artifact_dir(7, "request-1") / "image.png.fernet"
        self.assertEqual(destination.read_bytes(), b"encrypted-pixels")
        self.assertTrue((legacy / "image.png.fernet").is_file())

    def test_transient_return_media_is_available_to_same_request_ai_review(self):
        self.bootstrap()
        plane = ControlPlane()
        plane.base_dir = self.root
        plane.database = self.database
        plane.router = object()
        plane.services = object()
        plane.modules = object()
        plane.web_dir = self.root / "web"
        cache = self.root / "runtime" / "url-media" / "wavespeed"
        cache.mkdir(parents=True)
        raw = b"encrypted-output-image"
        encrypted = self.database.secret_box.encrypt_bytes(raw)
        (cache / "output.webp.fernet").write_bytes(encrypted)
        (cache / "output.webp.json").write_text(
            json.dumps({"request_id": "req-owned", "provider": "wavespeed",
                        "mime": "image/webp", "expires": time.time() + 600}),
            encoding="utf-8",
        )
        (cache / "other.webp.fernet").write_bytes(encrypted)
        (cache / "other.webp.json").write_text(
            json.dumps({"request_id": "req-other", "provider": "wavespeed",
                        "mime": "image/webp", "expires": time.time() + 600}),
            encoding="utf-8",
        )
        with patch.dict(os.environ, {"TANK_IMAGE_URL_CACHE_DIR": str(cache.parent)}):
            matches = plane.transient_request_images("req-owned")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["mime"], "image/webp")
        self.assertEqual(base64.b64decode(matches[0]["data"]), raw)
        with patch.dict(os.environ, {"TANK_IMAGE_URL_CACHE_DIR": str(cache.parent)}):
            self.assertEqual(plane.transient_request_images("req-other")[0]["name"], "other.webp")

    def test_playground_endpoint_requires_a_signed_in_session(self):
        plane = ControlPlane()
        app = FastAPI()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            plane.initialize(root, "core", "dash", "image", None, __import__("logging").getLogger("test"))
            plane.mount(app)
            client = TestClient(app)
            response = client.post("/api/v15/playground/run?profile_id=1", json={"prompt": "test"})
        self.assertEqual(response.status_code, 401)

    def test_control_plane_api_request_is_added_to_short_lived_ledger(self):
        plane = ControlPlane()
        app = FastAPI()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            plane.initialize(root, "core", "dash", "image", None, __import__("logging").getLogger("test"))
            plane.mount(app)
            client = TestClient(app)
            response = client.get("/api/v15/query-reference", headers={"x-forwarded-for": "192.0.2.40"})
            self.assertEqual(response.status_code, 200)
            items = plane.database.list_api_requests()
        self.assertTrue(items)
        self.assertEqual(items[0]["path"], "/api/v15/query-reference")
        self.assertEqual(items[0]["client_ip"], "192.0.2.40")

    def test_provider_secret_and_model_profile_are_user_scoped(self):
        admin = self.bootstrap()
        user = self.database.create_user(
            admin["user"]["id"],
            "client",
            "a-strong-client-password",
            "user",
            "Client",
        )
        provider = self.database.get_provider_definition("wavespeed")
        account = self.database.save_provider_account(
            user["user"]["id"],
            user["user"]["id"],
            {
                "provider_id": provider["id"],
                "label": "primary",
                "secret": "provider-secret-value",
                "config": {"region": "auto"},
            },
        )
        profile = self.database.save_model_profile(
            user["user"]["id"],
            user["user"]["id"],
            {
                "provider_account_id": account["id"],
                "public_id": "wavespeed:test-model",
                "provider_model": "owner/test-model",
                "capability": "images.edit",
                "image_key": "images",
                "query_controls": {"ret": "b64"},
                "provider_params": {"output_format": "png"},
            },
        )
        resolved = self.database.resolve_model_profile(
            user["user"]["id"], profile["public_id"], "images.edit"
        )
        self.assertEqual(resolved["provider_secret"], "provider-secret-value")
        self.assertEqual(resolved["image_key"], "images")
        self.assertNotIn(b"provider-secret-value", self.database.path.read_bytes())
        self.assertIsNone(
            self.database.resolve_model_profile(
                admin["user"]["id"], profile["public_id"], "images.edit"
            )
        )


class ModuleManagerTests(unittest.TestCase):
    def test_managed_files_are_validated_and_cannot_escape(self):
        with tempfile.TemporaryDirectory() as temporary:
            manager = ModuleManager(Path(temporary))
            saved = manager.write("providers", "sample.py", "VALUE = 1\n")
            self.assertEqual(saved["content"], "VALUE = 1\n")
            with self.assertRaises(SyntaxError):
                manager.write("providers", "broken.py", "def broken(:\n")
            with self.assertRaises(ValueError):
                manager.write("providers", "../outside.py", "VALUE = 1\n")


class PublicConsoleTests(unittest.TestCase):
    def test_console_and_status_are_no_cache(self):
        with TestClient(image.app) as client:
            root = client.get("/")
            self.assertEqual(root.status_code, 200)
            self.assertIn("4My Model Router Proxy", root.text)
            self.assertIn('data-page="status"', root.text)
            self.assertIn('id="authDialog"', root.text)
            self.assertIn('id="themeToggle"', root.text)
            self.assertIn("no-store", root.headers.get("cache-control", ""))
            status = client.get("/api/v15/status")
            self.assertEqual(status.status_code, 200)
            self.assertEqual(status.json()["versions"]["control"], "control-v15.6.3-r5.20.8")

    def test_invalid_router_key_is_openai_error(self):
        with TestClient(image.app) as client:
            response = client.get(
                "/v1/models", headers={"authorization": "Bearer tank_sk_invalid"}
            )
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["error"]["type"], "authentication_error")

    def test_cloud_router_alias_requires_a_tank_key(self):
        with TestClient(image.app) as client:
            for path in ("/cloud/v1/models", "/proxy/v1/models"):
                response = client.get(path)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["error"]["code"], "authentication_error")


class CloudRelayContractTests(unittest.TestCase):
    def test_provider_url_join_does_not_duplicate_v1(self):
        self.assertEqual(
            _join_provider_url("https://provider.example/v1", "/images/edits"),
            "https://provider.example/v1/images/edits",
        )
        self.assertEqual(
            _join_provider_url("https://provider.example/v1", "/v1/audio/speech"),
            "https://provider.example/v1/audio/speech",
        )

    def test_saved_image_key_rewrites_openai_json_field(self):
        payload = {"prompt": "edit", "images": ["data:image/png;base64,abc"]}
        _rewrite_json_image_field(payload, "image_input")
        self.assertNotIn("images", payload)
        self.assertEqual(payload["image_input"], ["data:image/png;base64,abc"])


class AutomaticRouteProfileTests(unittest.TestCase):
    def test_successful_requests_reuse_first_automatic_recipe(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "dashboard.sqlite3"
            old_path = tank_dashboard.DB_PATH
            tank_dashboard.DB_PATH = path
            try:
                with tank_dashboard.db() as connection:
                    connection.execute(
                        """
                        CREATE TABLE route_profiles (
                            profile_id TEXT PRIMARY KEY,
                            alias TEXT NOT NULL,
                            provider TEXT NOT NULL,
                            model TEXT NOT NULL,
                            capability TEXT NOT NULL,
                            endpoint TEXT NOT NULL,
                            image_key TEXT,
                            controls_json TEXT,
                            provider_params_json TEXT,
                            transport TEXT,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL,
                            success_count INTEGER NOT NULL DEFAULT 1,
                            last_request_id TEXT,
                            enabled INTEGER NOT NULL DEFAULT 1,
                            UNIQUE(provider, alias)
                        )
                        """
                    )
                first = tank_dashboard.remember_successful_route(
                    "one", "replicate", "edit", {
                        "model": "owner/model",
                        "query_controls": {"provider_params": {"output_megapixels": "4"}, "ar": "9:16"},
                        "image_key": "images",
                        "selected_transport": "sdk",
                    },
                )
                second = tank_dashboard.remember_successful_route(
                    "two", "replicate", "edit", {
                        "model": "owner/model",
                        "query_controls": {"provider_params": {"output_megapixels": "1"}, "ar": "1:1"},
                        "image_key": "image_input",
                        "selected_transport": "sdk",
                    },
                )
                profiles = tank_dashboard.route_profiles()
            finally:
                tank_dashboard.DB_PATH = old_path
            self.assertEqual(first["profile_id"], second["profile_id"])
            self.assertTrue(second["reused"])
            self.assertEqual(len(profiles), 1)
            self.assertEqual(profiles[0]["controls"], {"ar": "9:16"})
            self.assertEqual(profiles[0]["provider_params"], {"output_megapixels": "4"})


class ControlPlaneMountTests(unittest.TestCase):
    @staticmethod
    def make_plane(root):
        class DashboardStub:
            def stats(self):
                return {}

            def rows(self, suffix, status, sort, limit):
                return []

            def rows_all(self, status="", sort="newest", limit=500):
                return []

            def set_readable(self, suffix, enabled):
                return None

        web = root / "web"
        web.mkdir()
        (web / "index.html").write_text(
            "<!doctype html><title>Tank v15 test</title>", encoding="ascii"
        )
        plane = ControlPlane()
        with patch.dict(
            "os.environ",
            {"TANK_CONTROL_DB": str(root / "tank.v15.control.sqlite3")},
        ):
            plane.initialize(
                base_dir=root,
                core_version="test-core",
                dashboard_version="test-dashboard",
                image_core_version="test-image-core",
                dashboard=DashboardStub(),
                logger=image.logger,
            )
        return plane

    def test_shared_control_plane_mounts_each_fastapi_instance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            plane = self.make_plane(root)
            first = FastAPI()
            second = FastAPI()
            plane.mount(first)
            plane.mount(second)
            with TestClient(first) as first_client, TestClient(second) as second_client:
                self.assertEqual(first_client.get("/").status_code, 200)
                self.assertEqual(second_client.get("/").status_code, 200)
                self.assertEqual(second_client.get("/api/v15/status").status_code, 200)

    def test_admin_can_manage_selected_user_and_viewer_cannot_mutate(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            plane = self.make_plane(root)
            app = FastAPI()
            plane.mount(app)
            with TestClient(app) as client:
                bootstrap_token = plane.database._bootstrap_token()
                setup = client.post(
                    "/api/v15/setup",
                    json={
                        "bootstrap_token": bootstrap_token,
                        "username": "admin",
                        "display_name": "Administrator",
                        "password": "a-strong-admin-password",
                    },
                )
                self.assertEqual(setup.status_code, 200)
                login = client.post(
                    "/api/v15/auth/login",
                    json={"username": "admin", "password": "a-strong-admin-password"},
                )
                admin_csrf = login.json()["csrf_token"]
                admin_headers = {"x-csrf-token": admin_csrf}
                created = client.post(
                    "/api/v15/admin/users",
                    headers=admin_headers,
                    json={
                        "username": "viewer",
                        "display_name": "Viewer",
                        "role": "viewer",
                        "password": "a-strong-viewer-password",
                    },
                )
                self.assertEqual(created.status_code, 200)
                viewer_id = created.json()["user"]["id"]
                provider_id = plane.database.get_provider_definition("replicate")["id"]
                account = client.post(
                    "/api/v15/provider-accounts",
                    headers=admin_headers,
                    json={
                        "user_id": viewer_id,
                        "provider_id": provider_id,
                        "label": "managed-by-admin",
                        "secret": "test-provider-secret",
                    },
                )
                self.assertEqual(account.status_code, 200)
                selected = client.get(
                    f"/api/v15/provider-accounts?user_id={viewer_id}"
                )
                self.assertEqual(selected.status_code, 200)
                self.assertEqual(selected.json()["items"][0]["label"], "managed-by-admin")

                client.post("/api/v15/auth/logout", headers=admin_headers, json={})
                viewer_login = client.post(
                    "/api/v15/auth/login",
                    json={"username": "viewer", "password": "a-strong-viewer-password"},
                )
                viewer_headers = {"x-csrf-token": viewer_login.json()["csrf_token"]}
                forbidden = client.post(
                    "/api/v15/provider-accounts",
                    headers=viewer_headers,
                    json={"provider_id": provider_id, "label": "forbidden"},
                )
                self.assertEqual(forbidden.status_code, 403)

    def test_router_key_reveal_and_rotation_require_password_confirmation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            plane = self.make_plane(root)
            app = FastAPI()
            plane.mount(app)
            with TestClient(app) as client:
                bootstrap_token = plane.database._bootstrap_token()
                setup = client.post(
                    "/api/v15/setup",
                    json={
                        "bootstrap_token": bootstrap_token,
                        "username": "admin",
                        "display_name": "Administrator",
                        "password": "12345678",
                    },
                )
                original_key = setup.json()["router_key"]
                login = client.post(
                    "/api/v15/auth/login",
                    json={"username": "admin", "password": "12345678"},
                )
                headers = {"x-csrf-token": login.json()["csrf_token"]}

                wrong = client.post(
                    "/api/v15/router-keys/reveal",
                    headers=headers,
                    json={"password": "not-the-password"},
                )
                self.assertEqual(wrong.status_code, 403)

                revealed = client.post(
                    "/api/v15/router-keys/reveal",
                    headers=headers,
                    json={"password": "12345678"},
                )
                self.assertEqual(revealed.status_code, 200)
                self.assertEqual(revealed.json()["router_key"], original_key)
                self.assertIn("no-store", revealed.headers.get("cache-control", ""))

                missing_password = client.post(
                    "/api/v15/router-keys/rotate", headers=headers, json={}
                )
                self.assertEqual(missing_password.status_code, 403)

                rotated = client.post(
                    "/api/v15/router-keys/rotate",
                    headers=headers,
                    json={"password": "12345678"},
                )
                self.assertEqual(rotated.status_code, 200)
                self.assertNotEqual(rotated.json()["router_key"], original_key)
                self.assertIsNone(plane.database.authenticate_router_key(original_key))
                self.assertEqual(
                    plane.database.authenticate_router_key(rotated.json()["router_key"])["username"],
                    "admin",
                )


if __name__ == "__main__":
    unittest.main()
