"""Offline regression checks for OpenAI/Open WebUI image return behavior."""
import asyncio
import base64
import json
import tempfile
import unittest
from pathlib import Path

from starlette.requests import Request

import image as router
from control_plane.app import should_audit_api_path


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/"
    "l1sAAAAASUVORK5CYII="
)


def make_request(method="GET"):
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": "/wavespeed/images/test.png",
        "raw_path": b"/wavespeed/images/test.png",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"router.example"),
            (b"x-forwarded-proto", b"https"),
        ],
        "client": ("127.0.0.1", 12000),
        "server": ("router.example", 443),
        "state": {},
        "tank_public_base": "/custom/tank",
    }
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}
    return Request(scope, receive)


class ReturnImageDeliveryTests(unittest.TestCase):
    def test_openai_response_format_is_honored_and_uri_override_wins(self):
        default_both = router.build_return_policy(
            {"response_format": "b64_json"}, {}, {}, headers={}
        )
        self.assertEqual(default_both["primary"], "b64_json")
        self.assertTrue(default_both["include_b64"])
        self.assertTrue(default_both["include_url"])

        explicit_both = router.build_return_policy(
            {"response_format": "b64_json"}, {}, {},
            query_controls={"ret": "both"},
        )
        self.assertTrue(explicit_both["include_b64"])
        self.assertTrue(explicit_both["include_url"])
        self.assertEqual(explicit_both["mode"], "both")

        url_only = router.build_return_policy(
            {"response_format": "url"}, {}, {}, headers={}
        )
        self.assertTrue(url_only["include_url"])
        self.assertTrue(url_only["include_b64"])

    def test_scoped_media_url_uses_middleware_detected_mount(self):
        request = make_request("POST")
        url = router.public_base_url_from_headers(request=request)
        self.assertEqual(url, "https://router.example/custom/tank")

    def test_media_get_is_repeatable_after_memory_eviction(self):
        original_dir = router.IMAGE_URL_CACHE_DIR
        with tempfile.TemporaryDirectory(prefix="tank-media-test-") as temp:
            router.IMAGE_URL_CACHE_DIR = Path(temp)
            router.IMAGE_MEMORY_CACHE.clear()
            request = make_request("POST")
            url = router.persist_proxy_image_bytes(
                PNG, "wavespeed", headers=request.headers, request=request,
                extension="png", mime="image/png",
            )
            self.assertTrue(url.startswith("https://router.example/custom/tank/wavespeed/images/"))
            filename = url.rsplit("/", 1)[-1]
            metadata = Path(temp) / "wavespeed" / f"{filename}.json"
            encrypted = Path(temp) / "wavespeed" / f"{filename}.fernet"
            self.assertTrue(metadata.is_file())
            self.assertTrue(encrypted.is_file())
            self.assertNotIn("bytes", router.IMAGE_MEMORY_CACHE[filename])
            expires_before = json.loads(metadata.read_text())["expires"]

            async def get(method):
                return await router.serve_image("wavespeed", filename, make_request(method))

            first = asyncio.run(get("GET"))
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.body, PNG)
            self.assertEqual(first.headers["content-type"], "image/png")

            # Simulate another worker: no in-memory entry, same encrypted disk copy.
            router.IMAGE_MEMORY_CACHE.pop(filename, None)
            second = asyncio.run(get("GET"))
            third = asyncio.run(get("GET"))
            self.assertEqual(second.status_code, 200)
            self.assertEqual(second.body, PNG)
            self.assertEqual(third.status_code, 200)
            self.assertEqual(third.body, PNG)
            head = asyncio.run(get("HEAD"))
            self.assertEqual(head.status_code, 200)
            self.assertEqual(head.body, b"")
            self.assertEqual(int(head.headers["content-length"]), len(PNG))
            self.assertTrue(encrypted.is_file())
            self.assertEqual(json.loads(metadata.read_text())["expires"], expires_before)
            router.IMAGE_MEMORY_CACHE.pop(filename, None)
        router.IMAGE_URL_CACHE_DIR = original_dir
        router.IMAGE_MEMORY_CACHE.clear()


    def test_dashboard_polls_are_not_audited_but_client_calls_are(self):
        dashboard_paths = ("/api/v15/status", "/api/v15/logs", "/api/v15/logs/stream")
        client_paths = ("/v1/models", "/v1/images/generations", "/api/v15/providers")
        self.assertEqual([should_audit_api_path(p) for p in dashboard_paths + client_paths], [False] * 3 + [True] * 3)
if __name__ == "__main__":
    unittest.main()
