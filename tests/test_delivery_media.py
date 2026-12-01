import base64
import io
import threading
import time
from unittest.mock import patch
from PIL import Image
import image
from test_control_plane import ControlPlaneMountTests


def picture(format="PNG"):
    buffer = io.BytesIO()
    Image.new("RGB", (96, 64), "blue").save(buffer, format)
    return buffer.getvalue()


def test_normalizer_keeps_original_bytes_once_for_retention():
    original = picture()
    plan = {"model": "mock", "return_b64_format_order": ["webp"], "return_b64_format_explicit": True, "return_quality": 80}
    response = image.normalize_output_for_openai({"b64_json": base64.b64encode(original).decode()},
                {"include_b64": True, "include_url": False}, "replicate", plan=plan)
    assert plan["_provider_originals"] == [("provider", original)]
    assert base64.b64decode(response["data"][0]["b64_json"]) != original
    assert plan["client_media"][0]["channels"] == ["b64_json"]


def test_retention_does_not_fetch_url_again_or_store_client_copy(tmp_path):
    plane = ControlPlaneMountTests.make_plane(tmp_path)
    setup = plane.database.bootstrap_admin("", "admin", "test-password-long")
    owner = setup["user"]["id"]
    plane.database.set_image_artifact_preferences(owner, owner, True)
    original = picture()
    with patch("control_plane.app._artifact_image_bytes", side_effect=AssertionError("must use downloaded original")):
        plane.retain_image_artifact(owner, "test-one", {"model":"mock", "_provider_originals":[("provider",original)]},
                                    {"url":"https://invalid.test/image"}, {"b64_json":base64.b64encode(picture("WEBP")).decode()})
    detail = plane.artifact_detail(owner, "test-one")
    assert len(detail["files"]) == 1
    assert detail["files"][0]["name"].endswith(".png")
    assert detail["files"][0]["width"] == 96


def test_background_retention_does_not_block_response_work():
    release, entered = threading.Event(), threading.Event()
    def retain(*args, **kwargs):
        entered.set()
        release.wait(2)
    with patch.object(image.tank_control_plane, "retain_image_artifact", side_effect=retain):
        started = time.monotonic()
        future = image.retain_result_later(1, "test", {}, {}, {})
        assert time.monotonic() - started < .2
        assert entered.wait(1)
        assert not future.done()
        release.set()
        future.result(timeout=2)


def test_passthrough_preserves_exact_original_and_base64_is_independent():
    original = picture()
    plan = {"return_passthrough": True}
    result = image.normalize_output_for_openai({"b64_json": base64.b64encode(original).decode()},
        {"include_b64": True, "include_url": False}, "mock", plan=plan)
    assert base64.b64decode(result["data"][0]["b64_json"]) == original
    assert len(plan["_provider_originals"]) == 1
    assert plan["client_media"][0]["passthrough"] is True


def test_query_formats_override_saved_passthrough_and_global_passthrough():
    query = image.parse_query_controls({"fmt":"png"})
    assert query["return_passthrough"] is False
    assert image.parse_query_controls({"passthrough":"false"})["return_passthrough"] is False
    assert image.parse_query_controls({"normalize":"on"})["return_passthrough"] is False
    assert image.parse_query_controls({"fmt":"png","passthrough":"true"})["return_passthrough"] is True
    original = picture("WEBP")
    with patch.object(image, "RETURN_FORMAT_NORMALIZER_ENABLED", False):
        plan = image.build_plan("replicate", "create", {"authorization":"Bearer test"},
            {"model":"owner/model","prompt":"test","size":"1024x1024"}, {}, {}, query)
        result = image.normalize_output_for_openai({"b64_json":base64.b64encode(original).decode()},
            {"include_b64":True,"include_url":False}, "mock", plan=plan)
    assert base64.b64decode(result["data"][0]["b64_json"]).startswith(b"\x89PNG")
    assert plan["_provider_originals"][0][1] == original


def test_legacy_converted_previews_are_hidden_without_changing_storage():
    from control_plane.app import ControlPlane
    artifact = {"files":[{"name":"image-1.jpg"},{"name":"image-2.webp"}],
                "client_response":{"data":[{"b64_json":"redacted"}]}}
    assert ControlPlane._display_artifact_files(artifact) == [{"name":"image-1.jpg"}]
    assert len(artifact["files"]) == 2


def test_quad_response_marks_the_actual_webp_bytes_and_filename():
    original = picture("PNG")
    plan = {
        "return_b64_format_order": ["webp"],
        "return_url_format_order": ["webp"],
        "return_b64_format_explicit": True,
        "return_policy": {"mode": "quad"},
    }
    with patch.object(image, "persist_proxy_image_bytes",
                      return_value="/mock/images/tankimage-101826_120000-abcd1234.webp"):
        response = image.normalize_output_for_openai(
            {"b64_json": base64.b64encode(original).decode()},
            {"include_b64": True, "include_url": True, "primary": "b64_json"},
            "mock", plan=plan,
        )
