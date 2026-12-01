import time
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import image
from starlette.requests import Request


def test_internal_tank_media_url_resolves_from_local_retention_store():
    filename = "20261012_replicate_model_0123456789abcdef.png"
    raw = b"stored-image-bytes"
    retained = {
        filename: {
            "bytes": raw,
            "mime": "image/png",
            "created": time.time(),
            "expires": time.time() + 300,
            "provider": "replicate",
        }
    }
    internal_url = f"http://image-proxy:7555/replicate/images/{filename}"

    with patch.object(image, "IMAGE_MEMORY_CACHE", retained):
        assert image.load_retained_proxy_media(internal_url) == raw
        assert image.coerce_image_item(internal_url) == raw


def test_retained_media_url_is_canonicalized_to_forwarded_public_origin_and_slug():
    internal_url = "http://image-proxy:7555/replicate/images/generated.png"
    headers = {
        "host": "image-proxy:7555",
        "x-forwarded-host": "rtr.4my.us",
        "x-forwarded-proto": "https",
    }
    with patch.dict("os.environ", {"TANK_PUBLIC_BASE_PATH": "/api"}):
        assert image.canonical_public_proxy_media_url(internal_url, headers=headers) == (
            "https://rtr.4my.us/api/replicate/images/generated.png"
        )


def test_non_tank_provider_url_is_not_rewritten():
    assert image.canonical_public_proxy_media_url(
        "https://provider.example/output.png",
        headers={"host": "rtr.4my.us", "x-forwarded-proto": "https"},
    ) is None


def test_retained_media_resolves_from_encrypted_disk_after_memory_cache_eviction(tmp_path):
    filename = "20261012_replicate_model_fedcba9876543210.png"
    slug_dir = tmp_path / "replicate"
    slug_dir.mkdir()
    (slug_dir / f"{filename}.json").write_text(json.dumps({
        "provider": "replicate",
        "expires": time.time() + 300,
    }), encoding="utf-8")
    (slug_dir / f"{filename}.fernet").write_bytes(b"encrypted-payload")

    class SecretBox:
        @staticmethod
        def decrypt_bytes(value):
            assert value == b"encrypted-payload"
            return b"recovered-image-bytes"

    url = f"http://old-internal-host/replicate/images/{filename}"
    with (
        patch.object(image, "IMAGE_MEMORY_CACHE", {}),
        patch.object(image, "IMAGE_URL_CACHE_DIR", tmp_path),
        patch.object(image.tank_control_plane, "database", SimpleNamespace(secret_box=SecretBox())),
    ):
        assert image.load_retained_proxy_media(url) == b"recovered-image-bytes"


def test_output_url_from_internal_hostname_is_resolved_and_returned_through_public_slug():
    filename = "20261012_replicate_model_abcdef0123456789.png"
    raw = b"stored-image-bytes"
    internal_url = f"http://image-proxy:7555/replicate/images/{filename}"
    public_url = f"https://rtr.4my.us/replicate/images/{filename}"
    retained = {
        filename: {
            "bytes": raw,
            "mime": "image/png",
            "created": time.time(),
            "expires": time.time() + 300,
            "provider": "replicate",
        }
    }
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/replicate/v1/images/generations",
        "headers": [
            (b"host", b"image-proxy:7555"),
            (b"x-forwarded-host", b"rtr.4my.us"),
            (b"x-forwarded-proto", b"https"),
        ],
        "scheme": "http",
        "server": ("image-proxy", 7555),
        "client": ("127.0.0.1", 10000),
        "query_string": b"",
        "root_path": "",
    }
    request = Request(scope)
    with (
        patch.object(image, "IMAGE_MEMORY_CACHE", retained),
        patch.object(image, "normalize_return_image_bytes", side_effect=lambda data, **kwargs: (data, "png")),
        patch.object(image, "persist_proxy_image_bytes", return_value=public_url) as persist,
        patch.object(image.requests, "get", side_effect=AssertionError("must not fetch internal URL")),
    ):
        result = image.normalize_output_for_openai(
            {"data": [{"url": internal_url}]},
            {"include_url": True, "include_b64": False, "primary": "url"},
            "replicate",
            request=request,
        )

    assert result["data"][0]["url"] == public_url
    persist.assert_called_once()
    assert persist.call_args.args[1] == "replicate"
