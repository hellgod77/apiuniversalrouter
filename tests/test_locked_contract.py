import importlib
import io
import os
import sys
import unittest
from base64 import b64encode
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
from starlette.requests import Request


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("TANK_AUTO_INSTALL", "0")

image = importlib.import_module("image")


class ReturnDeliveryTests(unittest.TestCase):
    @staticmethod
    def png_bytes():
        stream = io.BytesIO()
        Image.new("RGB", (2, 2), (24, 96, 184)).save(stream, format="PNG")
        return stream.getvalue()

    def test_b64_response_format_emits_b64_before_url_fallback(self):
        policy = image.build_return_policy({}, {}, {"response_format": "b64_json"})
        self.assertEqual(policy["primary"], "b64_json")
        self.assertTrue(policy["include_b64"])
        self.assertTrue(policy["include_url"])

        with patch.object(image, "persist_proxy_image_bytes", return_value="https://proxy.test/image.webp"):
            response = image.normalize_output_for_openai(
                {"b64_json": b64encode(self.png_bytes()).decode("ascii")},
                policy,
                "replicate",
            )

        item = response["data"][0]
        self.assertEqual(list(item)[:2], ["b64_json", "url"])
        self.assertEqual(item["url"], "https://proxy.test/image.webp")

    def test_url_response_format_emits_url_before_b64_fallback(self):
        policy = image.build_return_policy({}, {}, {"response_format": "url"})
        self.assertEqual(policy["primary"], "url")

        with patch.object(image, "persist_proxy_image_bytes", return_value="https://proxy.test/image.webp"):
            response = image.normalize_output_for_openai(
                {"b64_json": b64encode(self.png_bytes()).decode("ascii")},
                policy,
                "replicate",
            )

        item = response["data"][0]
        self.assertEqual(list(item)[:2], ["url", "b64_json"])
        self.assertEqual(item["url"], "https://proxy.test/image.webp")

    def test_unfetchable_provider_url_survives_as_fallback(self):
        policy = image.build_return_policy({}, {}, {"response_format": "b64_json"})
        with (
            patch.dict(os.environ, {"TANK_URL_TO_B64_RETRIES": "1"}),
            patch.object(image.requests, "get", side_effect=RuntimeError("download unavailable")),
        ):
            response = image.normalize_output_for_openai(
                {"url": "https://provider.test/output.png"}, policy, "wavespeed"
            )

        self.assertEqual(response["data"], [{"url": "https://provider.test/output.png"}])


class QueryImageRouteTests(unittest.TestCase):
    def test_query_image_key_with_image_value_is_edit_intent(self):
        controls = image.parse_query_controls({"imgkey": "image_input"})
        self.assertTrue(
            image.request_has_source_image(
                {"image_input": ["data:image/png;base64,dGVzdA=="]}, {}, {}, controls
            )
        )

    def test_query_image_key_without_image_value_is_not_edit_intent(self):
        controls = image.parse_query_controls({"imgkey": "image_input"})
        self.assertFalse(image.request_has_source_image({}, {}, {}, controls))

    def test_unspecified_edit_geometry_preserves_source_aspect_only(self):
        stream = io.BytesIO()
        Image.new("RGB", (1600, 900), (30, 90, 150)).save(stream, format="PNG")
        plan = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer provider-test-key"},
            {"prompt": "keep the composition", "model": "bytedance/seedream-v5.0-lite/edit"},
            {},
            {"image": [stream.getvalue()]},
            query_controls={},
        )
        self.assertEqual(plan["geometry"]["aspect_ratio"], "16:9")
        self.assertTrue(plan["provider_geometry_enabled"])
        self.assertFalse(plan["provider_dimensions_enabled"])
        self.assertEqual(
            image.provider_geometry_payload("wavespeed", plan),
            {"aspect_ratio": "16:9"},
        )


class InflightFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        image.EDIT_REPEAT_GUARD_SECONDS = 0
        image.IMAGE_INFLIGHT_REQUESTS.clear()
        image.RECENT_EDIT_GENERATION_GUARDS.clear()
        image.RECENT_EDIT_REQUEST_RESULTS.clear()

    async def asyncTearDown(self):
        image.EDIT_REPEAT_GUARD_SECONDS = 0
        image.IMAGE_INFLIGHT_REQUESTS.clear()
        image.RECENT_EDIT_GENERATION_GUARDS.clear()
        image.RECENT_EDIT_REQUEST_RESULTS.clear()

    @staticmethod
    def edit_plan(source=b"same-source-image", **overrides):
        plan = {
            "provider": "replicate",
            "mode": "edit",
            "model": "owner/model",
            "token": "provider-key",
            "source_image_count": 1,
            "image_variants": [{"items": [source]}],
            "client_fingerprint": "client-a",
            "query_controls": {},
        }
        plan.update(overrides)
        return plan

    async def test_recent_successful_edit_is_reused_without_new_owner(self):
        image.EDIT_REPEAT_GUARD_SECONDS = 300
        plan = self.edit_plan()
        key, entry, owns = await image.claim_inflight_edit(plan, "first-request")
        self.assertTrue(owns)
        expected = {"created": 1, "data": [{"url": "https://example.test/image.webp"}]}
        entry["future"].set_result({"ok": True, "response": expected})
        await image.release_inflight_edit(key, entry)

        repeated_key, recent, repeated_owns = await image.claim_inflight_edit(
            self.edit_plan(client_fingerprint="client-b"), "automatic-retry"
        )
        self.assertEqual(repeated_key, key)
        self.assertFalse(repeated_owns)
        self.assertTrue(recent["recent_edit_guard"])
        self.assertEqual(recent["outcome"]["response"], expected)

    async def test_recent_failed_edit_blocks_rewritten_prompt_retry(self):
        image.EDIT_REPEAT_GUARD_SECONDS = 300
        plan = self.edit_plan()
        key, entry, owns = await image.claim_inflight_edit(plan, "failed-request")
        self.assertTrue(owns)
        entry["future"].set_result({"ok": False, "error": "prompt exceeds 4000"})
        await image.release_inflight_edit(key, entry)

        _, recent, repeated_owns = await image.claim_inflight_edit(
            self.edit_plan(client_fingerprint="client-b"), "rewritten-retry"
        )
        self.assertFalse(repeated_owns)
        self.assertTrue(recent["recent_edit_guard"])
        self.assertEqual(recent["state"], "recently_failed")
        self.assertEqual(recent["outcome"]["error"], "prompt exceeds 4000")

    async def test_completed_edit_is_new_request_by_default(self):
        plan = self.edit_plan()
        key, entry, owns = await image.claim_inflight_edit(plan, "first-request")
        self.assertTrue(owns)
        entry["future"].set_result({"ok": True, "response": {"data": []}})
        await image.release_inflight_edit(key, entry)

        replacement_key, replacement, replacement_owns = await image.claim_inflight_edit(
            self.edit_plan(client_fingerprint="client-b"), "new-recreate"
        )
        self.assertEqual(replacement_key, key)
        self.assertTrue(replacement_owns)
        replacement["future"].set_result({"ok": False, "error": "test cleanup"})
        await image.release_inflight_edit(replacement_key, replacement)

    async def test_explicit_repeat_edit_authorizes_new_owner(self):
        plan = self.edit_plan()
        key, entry, _ = await image.claim_inflight_edit(plan, "first-request")
        entry["future"].set_result({"ok": False, "error": "provider failed"})
        await image.release_inflight_edit(key, entry)

        repeated_plan = self.edit_plan(query_controls={"allow_repeat_edit": True})
        _, repeated_entry, repeated_owns = await image.claim_inflight_edit(
            repeated_plan, "explicit-repeat"
        )
        self.assertTrue(repeated_owns)
        repeated_entry["future"].set_result({"ok": False, "error": "test cleanup"})
        await image.release_inflight_edit(key, repeated_entry)

    async def test_different_source_is_not_blocked_by_recent_edit(self):
        key, entry, _ = await image.claim_inflight_edit(self.edit_plan(), "first-request")
        entry["future"].set_result({"ok": False, "error": "provider failed"})
        await image.release_inflight_edit(key, entry)

        other_key, other_entry, other_owns = await image.claim_inflight_edit(
            self.edit_plan(source=b"different-source-image"), "different-edit"
        )
        self.assertNotEqual(other_key, key)
        self.assertTrue(other_owns)
        other_entry["future"].set_result({"ok": False, "error": "test cleanup"})
        await image.release_inflight_edit(other_key, other_entry)

    async def test_same_client_generation_never_inherits_an_edit_result(self):
        edit_plan = {
            "provider": "replicate",
            "mode": "edit",
            "model": "owner/model",
            "token": "provider-key",
            "source_image_count": 1,
            "image_variants": [{"items": [b"same-source-image"]}],
            "client_fingerprint": "client-a",
        }
        key, entry, owns = await image.claim_inflight_edit(edit_plan, "edit-request")
        self.assertTrue(owns)

        generation_plan = {
            "provider": "replicate",
            "mode": "create",
            "model": "owner/model",
            "token": "provider-key",
            "client_fingerprint": "client-a",
        }
        active = await image.active_inflight_edit_for_generation(generation_plan)
        self.assertNotIn("future", active)
        self.assertEqual(active["state"], "active_same_client")

        expected = {"created": 1, "data": [{"url": "https://example.test/image.webp"}]}
        entry["future"].set_result({"ok": True, "response": expected})
        completed_active = await image.active_inflight_edit_for_generation(generation_plan)
        self.assertNotIn("future", completed_active)
        with patch.object(image, "EDIT_GENERATION_GUARD_SECONDS", 300):
            await image.release_inflight_edit(key, entry)
        recent = await image.active_inflight_edit_for_generation(generation_plan)
        self.assertEqual(recent["state"], "recently_succeeded")
        self.assertNotIn("outcome", recent)

    async def test_recent_failed_edit_blocks_generation_without_reusing_outcome(self):
        edit_plan = {
            "provider": "replicate",
            "mode": "edit",
            "model": "owner/model",
            "token": "provider-key",
            "source_image_count": 1,
            "image_variants": [{"items": [b"same-source-image"]}],
            "client_fingerprint": "client-a",
        }
        key, entry, _ = await image.claim_inflight_edit(edit_plan, "edit-request")
        entry["future"].set_result({"ok": False, "error": "input.prompt exceeds 4000"})
        with patch.object(image, "EDIT_GENERATION_GUARD_SECONDS", 300):
            await image.release_inflight_edit(key, entry)

        generation_plan = {
            "provider": "replicate",
            "mode": "create",
            "model": "owner/model",
            "token": "provider-key",
            "client_fingerprint": "client-a",
        }
        recent = await image.active_inflight_edit_for_generation(generation_plan)
        self.assertEqual(recent["state"], "recently_failed")
        self.assertNotIn("outcome", recent)
        self.assertEqual(recent["owner_request_id"], "edit-request")

    async def test_completed_edit_does_not_block_new_generation_by_default(self):
        edit_plan = {
            "provider": "wavespeed",
            "mode": "edit",
            "model": "bytedance/seedream-v5.0-lite/edit",
            "token": "provider-key",
            "source_image_count": 1,
            "image_variants": [{"items": [b"source-image"]}],
            "client_fingerprint": "client-a",
        }
        generation_plan = {
            "provider": "wavespeed",
            "mode": "create",
            "model": "bytedance/seedream-v5.0-lite",
            "token": "provider-key",
            "client_fingerprint": "client-a",
        }
        with patch.object(image, "EDIT_GENERATION_GUARD_SECONDS", 0):
            key, entry, owns = await image.claim_inflight_edit(edit_plan, "edit-request")
            self.assertTrue(owns)
            entry["future"].set_result({"ok": False, "error": "previous edit failed"})
            await image.release_inflight_edit(key, entry)
            self.assertIsNone(await image.active_inflight_edit_for_generation(generation_plan))

    async def test_active_edit_still_blocks_ambiguous_simultaneous_generation(self):
        edit_plan = {
            "provider": "wavespeed",
            "mode": "edit",
            "model": "bytedance/seedream-v5.0-lite/edit",
            "token": "provider-key",
            "source_image_count": 1,
            "image_variants": [{"items": [b"source-image"]}],
            "client_fingerprint": "client-a",
        }
        generation_plan = {
            "provider": "wavespeed",
            "mode": "create",
            "model": "bytedance/seedream-v5.0-lite",
            "token": "provider-key",
            "client_fingerprint": "client-b",
        }
        key, entry, owns = await image.claim_inflight_edit(edit_plan, "edit-request")
        self.assertTrue(owns)
        active = await image.active_inflight_edit_for_generation(generation_plan)
        self.assertEqual(active["state"], "active_other_client")
        entry["future"].set_result({"ok": False, "error": "test cleanup"})
        await image.release_inflight_edit(key, entry)

    async def test_generation_fallback_never_reuses_another_client_result(self):
        edit_plan = {
            "provider": "replicate",
            "mode": "edit",
            "model": "owner/model",
            "token": "provider-key",
            "source_image_count": 1,
            "image_variants": [{"items": [b"same-source-image"]}],
            "client_fingerprint": "client-a",
        }
        key, entry, _ = await image.claim_inflight_edit(edit_plan, "edit-request")
        generation_plan = {
            "provider": "replicate",
            "mode": "create",
            "model": "owner/model",
            "token": "provider-key",
            "client_fingerprint": "client-b",
        }
        active = await image.active_inflight_edit_for_generation(generation_plan)
        self.assertEqual(active["state"], "active_other_client")
        self.assertNotIn("future", active)
        entry["future"].set_result({"ok": False, "error": "test cleanup"})
        await image.release_inflight_edit(key, entry)


class LockedGeometryTests(unittest.TestCase):
    @staticmethod
    def source_image(width=1536, height=2048):
        output = io.BytesIO()
        image.Image.new("RGB", (width, height), "black").save(output, format="PNG")
        return output.getvalue()

    def test_default_b64_json_preserves_png_and_converts_webp_for_vision(self):
        policy = {"include_url": False, "include_b64": True, "primary": "b64_json"}
        plan = {
            "model": "example/model",
            "return_passthrough": False,
            "return_b64_format_order": ["webp"],
            "return_b64_format_explicit": False,
        }
        source = self.source_image(3, 2)
        png_response = image.normalize_output_for_openai(
            source, policy, "wavespeed", request=None, plan=dict(plan)
        )
        png_returned = image.base64.b64decode(png_response["data"][0]["b64_json"])
        self.assertEqual(png_returned, source)

        webp_stream = io.BytesIO()
        image.Image.new("RGB", (3, 2), "black").save(webp_stream, format="WEBP")
        webp_response = image.normalize_output_for_openai(
            webp_stream.getvalue(), policy, "wavespeed", request=None, plan=dict(plan)
        )
        webp_returned = image.base64.b64decode(webp_response["data"][0]["b64_json"])
        self.assertTrue(webp_returned.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_source_aspect_is_classified_without_using_source_size(self):
        self.assertEqual(image.target_aspect_code_from_source(1536, 2048), "3:4")
        self.assertEqual(image.target_aspect_code_from_source(1080, 1533), "2:3")
        self.assertEqual(image.target_aspect_code_from_source(1008, 1792), "9:16")

    def test_prompt_ar_replaces_pil_aspect_under_client_pixel_budget(self):
        clean, math_extra, proxy_controls, raw = image.parse_prompt_overrides(
            "reframe this --ar 9:16"
        )
        self.assertEqual(clean, "reframe this")
        self.assertEqual(proxy_controls, {})
        self.assertEqual(raw, {})
        geometry = image.calculate_geometry(4096, 4096, math_extra, [], "create")
        self.assertEqual((geometry["width"], geometry["height"]), (2160, 3840))
        self.assertEqual(geometry["aspect_ratio"], "9:16")
        self.assertLessEqual(max(geometry["width"], geometry["height"]), 4096)

    def test_tag_flag_suppresses_only_proxy_metadata_block(self):
        clean, math_extra, proxy_controls, raw = image.parse_prompt_overrides(
            "restore this --tag"
        )
        self.assertEqual(clean, "restore this")
        self.assertTrue(math_extra["_disable_metadata_block"])
        self.assertEqual(proxy_controls, {})
        self.assertEqual(raw, {})
        geometry = image.calculate_geometry(4096, 4096, {"aspect_ratio": "9:16", **math_extra}, [], "create")
        self.assertEqual((geometry["width"], geometry["height"]), (2160, 3840))

    def test_standard_canvases_are_stable(self):
        expected = {
            "9:16": (2160, 3840),
            "16:9": (3840, 2160),
            "3:4": (2880, 3840),
            "2:3": (2560, 3840),
        }
        for aspect, dimensions in expected.items():
            with self.subTest(aspect=aspect):
                geometry = image.calculate_geometry(
                    4096, 4096, {"aspect_ratio": aspect}, [], "create"
                )
                self.assertEqual(
                    (geometry["width"], geometry["height"]), dimensions
                )

    def test_edit_plan_uses_pil_aspect_then_prompt_ar_replaces_it(self):
        source = self.source_image()
        base = {
            "model": "owner/model",
            "prompt": "test",
            "size": "4096x4096",
        }
        inferred = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            base,
            {"image": [source]},
            {},
        )
        self.assertEqual(inferred["geometry"]["aspect_ratio"], "3:4")
        self.assertEqual(
            (inferred["geometry"]["width"], inferred["geometry"]["height"]),
            (2880, 3840),
        )

        overridden = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {**base, "prompt": "test --ar 9:16"},
            {"image": [source]},
            {},
        )
        self.assertEqual(overridden["geometry"]["aspect_ratio"], "9:16")
        self.assertEqual(
            (overridden["geometry"]["width"], overridden["geometry"]["height"]),
            (2160, 3840),
        )

    def test_missing_client_size_keeps_native_geometry_even_for_max_prompt(self):
        source = self.source_image(576, 1024)
        plan = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {
                "model": "bytedance/seedream-v5.0-lite/edit",
                "prompt": "Reconstruct to the highest megapixel supported by the model --ar 9:16",
            },
            {"image": [source]},
            {},
        )
        geometry = plan["geometry"]
        self.assertEqual(geometry["aspect_ratio"], "9:16")
        self.assertIsNone(geometry["width"])
        self.assertIsNone(geometry["height"])
        self.assertAlmostEqual(geometry["source_megapixels"], 0.5898, places=4)
        self.assertIsNone(geometry["output_megapixels"])
        self.assertTrue(plan["provider_geometry_enabled"])
        self.assertFalse(plan["provider_dimensions_enabled"])
        self.assertEqual(image.provider_geometry_payload("wavespeed", plan), {"aspect_ratio": "9:16"})
        self.assertNotIn('"size":', plan["image_payload"]["prompt"])

    def test_natural_prompt_aspect_overrides_edit_source_aspect(self):
        source = self.source_image(768, 1365)
        plan = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {
                "model": "owner/model",
                "prompt": "Widescreen 16:9 candid couple selfie",
                "size": "4096x4096",
            },
            {"image": [source]},
            {},
        )
        self.assertEqual(plan["geometry"]["aspect_ratio"], "16:9")
        self.assertEqual(
            (plan["geometry"]["width"], plan["geometry"]["height"]),
            (3840, 2160),
        )
        self.assertIn("Widescreen 16:9", plan["image_payload"]["prompt"])

        explicit = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {
                "model": "owner/model",
                "prompt": "Widescreen 16:9, but --ar 1:1 is the final format",
                "size": "4096x4096",
            },
            {"image": [source]},
            {},
        )
        self.assertEqual(explicit["geometry"]["aspect_ratio"], "1:1")

    def test_imb_is_on_for_edits_by_default_and_explicitly_disableable(self):
        source = self.source_image(1024, 1024)
        common = {
            "model": "owner/model",
            "size": "1024x1024",
        }

        same_size = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {**common, "prompt": "same-size edit"},
            {"image": [source]},
            {},
        )
        self.assertEqual(same_size["imb_mode"], "on")
        self.assertTrue(same_size["imb_requested"])
        self.assertTrue(same_size["metadata_block_enabled"])

        resized = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {**common, "prompt": "resize this", "size": "2048x2048"},
            {"image": [source]},
            {},
        )
        self.assertEqual(resized["imb_mode"], "on")
        self.assertTrue(resized["imb_requested"])
        self.assertTrue(resized["metadata_block_enabled"])

        forced_off = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {**common, "prompt": "resize this --imb off", "size": "2048x2048"},
            {"image": [source]},
            {},
        )
        self.assertEqual(forced_off["imb_mode"], "off")
        self.assertFalse(forced_off["imb_requested"])
        self.assertFalse(forced_off["metadata_block_enabled"])

        forced_on = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {**common, "prompt": "same-size edit --imb on"},
            {"image": [source]},
            {},
        )
        self.assertEqual(forced_on["imb_mode"], "on")
        self.assertTrue(forced_on["imb_requested"])
        self.assertTrue(forced_on["metadata_block_enabled"])

        uri_disabled = image.build_plan(
            "wavespeed", "edit", {"authorization":"Bearer test-token"}, {},
            {**common,"prompt":"resize this"}, {"image":[source]},
            {"disable_metadata_block":True},
        )
        self.assertFalse(uri_disabled["metadata_block_enabled"])
        self.assertNotIn('"imb_version"', uri_disabled["image_payload"]["prompt"])

        with patch.object(image.tank_dashboard, "operational_settings",
                          return_value={"values":{"image_metadata_block_enabled":False}}):
            ui_disabled = image.build_plan(
                "wavespeed", "edit", {"authorization":"Bearer test-token"}, {},
                {**common,"prompt":"resize this"}, {"image":[source]}, {},
            )
        self.assertFalse(ui_disabled["metadata_block_enabled"])

    def test_generation_never_receives_imb_and_uri_query_is_disable_only(self):
        controls=image.parse_query_controls({"imb":"off"})
        self.assertTrue(controls["disable_metadata_block"])
        forced_on=image.parse_query_controls({"imb":"on"})
        self.assertFalse(forced_on["disable_metadata_block"])
        plan=image.build_plan(
            "wavespeed","create",{"authorization":"Bearer test-token"},
            {"model":"owner/model","prompt":"create an image","size":"1024x1024"},
            {},{}, {},
        )
        self.assertFalse(plan["metadata_block_enabled"])
        self.assertNotIn('"imb_version"',plan["image_payload"]["prompt"])

    def test_stale_skill_imb_block_is_replaced_once(self):
        source = self.source_image(768, 1365)
        stale_block = (
            "\n# IMB\n## Uploaded Images\n### image1\n"
            "- source_size: 1x1\n## Target\n- target_size: 1x1\n"
        )
        plan = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {
                "model": "owner/model",
                "prompt": "Widescreen 16:9 keep every creative detail" + stale_block,
                "size": "4096x4096",
            },
            {"image": [source]},
            {},
        )
        final_prompt = plan["image_payload"]["prompt"]
        self.assertEqual(final_prompt.count('"imb_version": 1'), 1)
        self.assertNotIn("1x1", final_prompt)
        self.assertIn('"source_size": "768x1365"', final_prompt)
        self.assertIn('"filename": "image-1.png"', final_prompt)
        self.assertEqual(final_prompt.count("```json"), 1)

    def test_edit_without_requested_geometry_sends_source_aspect_only_and_no_imb(self):
        source = self.source_image(768, 1365)
        plan = image.build_plan(
            "wavespeed",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {"model": "owner/model", "prompt": "edit this naturally"},
            {"image": [source]},
            {},
        )
        self.assertTrue(plan["provider_geometry_enabled"])
        self.assertFalse(plan["provider_dimensions_enabled"])
        self.assertEqual(plan["geometry"]["aspect_ratio"], "9:16")
        self.assertEqual(
            image.provider_geometry_payload("wavespeed", plan),
            {"aspect_ratio": "9:16"},
        )
        self.assertFalse(plan["imb_requested"])
        self.assertNotIn('"imb_version"', plan["image_payload"]["prompt"])

    def test_symbolic_edit_size_still_gets_measured_json_imb_target(self):
        source = self.source_image(768, 1365)
        plan = image.build_plan(
            "replicate",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {"model": "owner/model", "prompt": "edit this", "size": "2K"},
            {"image": [source]},
            {},
        )
        self.assertTrue(plan["metadata_block_enabled"])
        self.assertIn('"size": "1152x2048"', plan["geometry_guide"])


class PromptPayloadTests(unittest.TestCase):
    def test_spaced_json_dashes_are_normalized_before_extraction(self):
        for prompt in (
            'test -- {"resolution":"4k"}',
            'test - - {"resolution":"4k"}',
            'test \u2013 \u2013 {"resolution":"4k"}',
        ):
            with self.subTest(prompt=prompt):
                clean, _math_extra, prompt_params, pure_params = image.parse_prompt_overrides(prompt)
                self.assertEqual(clean, "test")
                self.assertEqual(prompt_params, {"resolution": "4k"})
                self.assertEqual(pure_params, {})

        clean, math_extra, prompt_params, pure_params = image.parse_prompt_overrides(
            "test - - ar 9:16"
        )
        self.assertEqual(clean, "test")
        self.assertEqual(math_extra["aspect_ratio"], "9:16")
        self.assertEqual(prompt_params, {})
        self.assertEqual(pure_params, {})

    def test_spaced_double_brace_payload_is_normalized_as_pure_payload(self):
        clean, _math_extra, prompt_params, pure_params = image.parse_prompt_overrides(
            'test -- {{"resolution":"4k"}}'
        )
        self.assertEqual(clean, "test")
        self.assertEqual(prompt_params, {})
        self.assertEqual(pure_params, {"resolution": "4k"})

    def test_skill_params_overlay_is_schema_ready_and_prompt_json_wins(self):
        plan = image.build_plan(
            "wavespeed",
            "create",
            {"authorization": "Bearer test-token"},
            {
                "model": "owner/model",
                "prompt": 'test -- {"resolution":"4k"}',
                "size": "4096x4096",
                "skill_params": {
                    "version": "image-proxy-controller-v2",
                    "aspect_ratio": "16:9",
                    "imb_mode": "off",
                    "provider_params": {
                        "resolution": "2k",
                        "output_megapixels": 4,
                    },
                },
            },
            {},
            {},
            {},
        )
        self.assertEqual(plan["skill_params"]["version"], "image-proxy-controller-v2")
        self.assertEqual(plan["skill_provider_param_payload"], {
            "resolution": "2k",
            "output_megapixels": 4,
        })
        self.assertEqual(plan["math_extra"]["aspect_ratio"], "16:9")
        self.assertEqual(plan["imb_mode"], "off")
        self.assertEqual(plan["prompt_direct_param_payload"], {"resolution": "4k"})
        self.assertNotIn("skill_params", plan["direct_param_payload"])

    def test_explicit_prompt_imb_mode_beats_skill_imb_mode(self):
        plan = image.build_plan(
            "wavespeed",
            "create",
            {"authorization": "Bearer test-token"},
            {
                "model": "owner/model",
                "prompt": "test --imb on",
                "size": "1024x1024",
                "skill_params": {"imb_mode": "off"},
            },
            {},
            {},
            {},
        )
        self.assertEqual(plan["imb_mode"], "off")
        self.assertFalse(plan["imb_requested"])

    def test_single_brace_payload_is_final_overlay(self):
        plan = image.build_plan(
            "wavespeed",
            "create",
            {"authorization": "Bearer test-token"},
            {
                "model": "owner/model",
                "prompt": 'test --{"output_megapixels":"4","output_format":"png"}',
                "size": "4096x4096",
                "response_format": "b64_json",
            },
            {},
            {},
            {
                "provider_params": {
                    "resolution": "4k",
                    "safety_tolerance": 5,
                }
            },
        )
        self.assertFalse(plan["pure_mode"])
        self.assertTrue(plan["provider_geometry_enabled"])
        self.assertEqual(plan["geometry"]["width"], 4096)
        self.assertEqual(plan["query_direct_param_payload"], {"resolution": "4k", "safety_tolerance": 5})
        self.assertEqual(
            plan["prompt_direct_param_payload"],
            {"output_megapixels": "4", "output_format": "png"},
        )

    def test_double_brace_payload_disables_automatic_layers(self):
        plan = image.build_plan(
            "wavespeed",
            "create",
            {"authorization": "Bearer test-token"},
            {
                "model": "owner/model",
                "prompt": 'test --{{"output_megapixels":"4","output_format":"png"}}',
                "size": "4096x4096",
                "response_format": "b64_json",
            },
            {},
            {},
            {"provider_params": {"resolution": "4k", "safety_tolerance": 5}},
        )
        self.assertTrue(plan["pure_mode"])
        self.assertEqual(plan["geometry_payload"], {})
        self.assertFalse(plan["provider_geometry_enabled"])
        self.assertEqual(plan["geometry_guide"], "")
        self.assertEqual(plan["param_payload"], {"output_megapixels": "4", "output_format": "png"})

    def test_malformed_raw_json_fails(self):
        with self.assertRaisesRegex(ValueError, "Malformed"):
            image.parse_prompt_overrides('test --{"size":"4K",}')

    def test_single_brace_payload_can_overlay_explicit_geometry(self):
        clean, math_extra, prompt_params, pure_params = image.parse_prompt_overrides(
            'test --ar 9:16 --{"output_megapixels":4}'
        )
        self.assertEqual(clean, "test")
        self.assertEqual(math_extra["aspect_ratio"], "9:16")
        self.assertEqual(prompt_params, {"output_megapixels": 4})
        self.assertEqual(pure_params, {})

    def test_raw_provider_handoff_contains_no_automatic_fields(self):
        for provider, runner_name, schema_name, transport_name in (
            (
                "wavespeed",
                "run_wavespeed_caller",
                "wavespeed_input_schema",
                "run_wavespeed_rest",
            ),
            (
                "replicate",
                "run_replicate_caller",
                "replicate_input_schema",
                "run_replicate_rest",
            ),
        ):
            with self.subTest(provider=provider):
                plan = image.build_plan(
                    provider,
                    "create",
                    {"authorization": "Bearer test-token"},
                    {
                        "model": "owner/model",
                        "prompt": 'test --{{"output_megapixels":4,"output_format":"png"}}',
                        "size": "4096x4096",
                        "response_format": "b64_json",
                    },
                    {},
                    {},
                    {"provider_params": {"safety_tolerance": 5}},
                )
                plan["request_id"] = f"raw-{provider}"
                plan["provider_runtime_profile"] = {}
                payloads = []

                def fake_run(model, payload, token, timeout):
                    payloads.append(dict(payload))
                    return (
                        {"outputs": ["https://example.invalid/output.png"]}
                        if provider == "wavespeed"
                        else ["https://example.invalid/output.png"]
                    )

                with (
                    patch.object(image, "selected_transport", return_value="rest"),
                    patch.object(image, schema_name, return_value={
                        "model": plan["model"],
                        "properties": {"prompt": {"type": "string"}},
                        "required": ["prompt"],
                    }),
                    patch.object(image, transport_name, side_effect=fake_run),
                    patch.object(image.tank_dashboard, "record_provider_attempt"),
                ):
                    getattr(image, runner_name)(plan)

                self.assertEqual(
                    payloads,
                    [{
                        "prompt": "test",
                        "output_megapixels": 4,
                        "output_format": "png",
                    }],
                )


class ClientModelDefaultTests(unittest.TestCase):
    def test_symbolic_owui_size_becomes_provider_tier_with_core_aspect_math(self):
        plan = image.build_plan(
            "replicate",
            "create",
            {"authorization": "Bearer test-token"},
            {
                "model": "bytedance/seedream-5-pro",
                "prompt": "test",
                "size": "2K",
                "aspect_ratio": "9:16",
                "output_format": "png",
                "n": 1,
            },
            {},
            {},
            {},
        )
        self.assertEqual(
            plan["client_provider_size_set"],
            {"key": "size", "value": "2K", "edge": 2048},
        )
        self.assertEqual(
            plan["query_direct_param_payload"],
            {"size": "2K"},
        )
        self.assertEqual(
            (plan["geometry"]["width"], plan["geometry"]["height"]),
            (1152, 2048),
        )
        self.assertEqual(plan["geometry"]["aspect_ratio"], "9:16")
        self.assertEqual(plan["client_model_default_params"], {"output_format": "png"})

    def test_success_confirms_only_provider_accepted_model_defaults(self):
        plan = {
            "mode": "create",
            "model": "bytedance/seedream-5-pro",
            "client_model_default_params": {
                "output_format": "png",
                "unsupported_option": True,
            },
            "client_provider_size_set": {
                "key": "size",
                "value": "2K",
                "edge": 2048,
            },
        }
        learned = image.remember_successful_client_image_defaults(
            "replicate",
            plan,
            {"size": "2K", "output_format": "png"},
        )
        self.assertEqual(
            learned,
            {
                "controls": {
                    "provider_params": {"output_format": "png"},
                    "provider_size_set": {
                        "key": "size",
                        "value": "2K",
                        "edge": 2048,
                    },
                }
            },
        )

    def test_common_model_defaults_apply_to_prefixed_edit_model(self):
        def runtime_profile(provider, model, capability):
            self.assertEqual(provider, "replicate")
            self.assertEqual(model, "bytedance/seedream-5-pro")
            if capability == "images.common":
                return {
                    "profile": {
                        "controls": {
                            "provider_size_set": {
                                "key": "size",
                                "value": "2K",
                                "edge": 2048,
                            },
                            "provider_params": {"output_format": "png"},
                        }
                    }
                }
            if capability == "images.edit":
                return {
                    "profile": {
                        "controls": {
                            "image_key": "image_input",
                            "provider_input_mode": "b64",
                        }
                    }
                }
            return {}

        with patch.object(
            image.tank_dashboard,
            "provider_runtime_profile_get",
            side_effect=runtime_profile,
        ):
            controls, profile = image.apply_provider_runtime_profile(
                "replicate",
                "edit",
                {},
                {
                    "model": "image_input/bytedance/seedream-5-pro",
                    "size": "4096x4096",
                },
                {},
            )

        self.assertEqual(controls["image_key"], "image_input")
        self.assertEqual(controls["provider_input_mode"], "b64")
        self.assertEqual(controls["provider_params"], {"output_format": "png"})
        self.assertEqual(controls["provider_size_set"]["value"], "2K")
        self.assertIn("controls", profile)

    def test_current_body_parameter_replaces_learned_common_parameter(self):
        def runtime_profile(_provider, _model, capability):
            if capability == "images.common":
                return {
                    "profile": {
                        "controls": {
                            "provider_params": {
                                "output_format": "png",
                                "go_fast": True,
                            }
                        }
                    }
                }
            return {}

        with patch.object(
            image.tank_dashboard,
            "provider_runtime_profile_get",
            side_effect=runtime_profile,
        ):
            controls, _profile = image.apply_provider_runtime_profile(
                "replicate",
                "edit",
                {},
                {
                    "model": "bytedance/seedream-5-pro",
                    "output_format": "webp",
                },
                {},
            )

        self.assertEqual(controls["provider_params"], {"go_fast": True})


class SafetyControlTests(unittest.TestCase):
    def test_params_is_the_single_json_envelope_for_arbitrary_query_fields(self):
        controls = image.parse_query_controls({
            "imgkey": "image_input",
            "params": '{"aspect_ratio":"3:4","output_format":"png","disable_safety_checker":true}',
        })
        self.assertEqual(controls["image_key"], "image_input")
        self.assertEqual(
            controls["provider_params"],
            {
                "aspect_ratio": "3:4",
                "output_format": "png",
                "disable_safety_checker": True,
            },
        )

    def test_params_requires_a_json_object_and_keeps_imgkey_standalone(self):
        with self.assertRaisesRegex(ValueError, "JSON object"):
            image.parse_query_controls({"params": "[1,2]"})
        with self.assertRaisesRegex(ValueError, "use imgkey"):
            image.parse_query_controls({"params": '{"imgkey":"images"}'})

    def test_query_safety_is_opt_in_and_nsfw_is_allowed_by_default(self):
        self.assertNotIn("safety_enabled", image.parse_query_controls({}))
        self.assertTrue(image.parse_query_controls({"safety": "on"})["safety_enabled"])
        self.assertTrue(image.parse_query_controls({"moderation": "true"})["safety_enabled"])
        self.assertTrue(image.parse_query_controls({"nsfw": "off"})["safety_enabled"])
        self.assertFalse(image.parse_query_controls({"nsfw": "on"})["safety_enabled"])

    def test_provider_safety_fields_reverse_only_when_user_opts_in(self):
        permissive = {"query_controls": {}}
        filtered = {"query_controls": {"safety_enabled": True}}

        self.assertEqual(
            image.provider_safety_payload("replicate", permissive),
            {"disable_safety_checker": True},
        )
        self.assertEqual(
            image.provider_safety_payload("replicate", filtered),
            {"disable_safety_checker": False},
        )
        wavespeed_schema = {
            "properties": {"enable_safety_checker": {"type": "boolean"}}
        }
        self.assertEqual(
            image.provider_safety_payload("wavespeed", permissive, wavespeed_schema),
            {"enable_safety_checker": False},
        )
        self.assertEqual(
            image.provider_safety_payload("wavespeed", filtered, wavespeed_schema),
            {"enable_safety_checker": True},
        )
        self.assertEqual(image.provider_safety_payload("wavespeed", permissive, {}), {})
        self.assertEqual(
            image.provider_safety_payload("huggingface", permissive),
            {"disable_safety_checker": True},
        )
        self.assertEqual(
            image.provider_safety_payload("venice", permissive),
            {"safe_mode": False},
        )
        self.assertEqual(
            image.provider_safety_payload("venice", filtered),
            {"safe_mode": True},
        )


class ProviderGeometryTests(unittest.TestCase):
    @staticmethod
    def normal_plan(provider):
        plan = image.build_plan(
            provider,
            "create",
            {"authorization": "Bearer test-token"},
            {
                "model": "owner/model",
                "prompt": "test --ar 9:16",
                "size": "4096x4096",
            },
            {},
            {},
            {},
        )
        plan["request_id"] = f"test-{provider}"
        plan["provider_runtime_profile"] = {}
        return plan

    def test_wavespeed_first_attempt_has_complete_geometry_then_schema_fallback(self):
        plan = self.normal_plan("wavespeed")
        schema = {
            "model": plan["model"],
            "properties": {
                "prompt": {"type": "string"},
                "size": {"type": "string"},
            },
            "required": ["prompt"],
        }
        payloads = []

        def fake_run(model, payload, token, timeout):
            payloads.append(dict(payload))
            if len(payloads) == 1:
                raise RuntimeError(
                    'Invalid request body: field "width" is not allowed'
                )
            return {"outputs": ["https://example.invalid/output.png"]}

        with (
            patch.object(image, "selected_transport", return_value="rest"),
            patch.object(image, "wavespeed_input_schema", return_value=schema),
            patch.object(image, "run_wavespeed_rest", side_effect=fake_run),
            patch.object(image.tank_dashboard, "record_provider_attempt"),
        ):
            image.run_wavespeed_caller(plan)

        # The selected model schema declares only size, so preserve its
        # aspect-fitted target and avoid sending undeclared dimensions.
        self.assertEqual(payloads[0]["size"], "2160*3840")
        self.assertNotIn("width", payloads[0])
        self.assertEqual(payloads[1]["size"], "2160*3840")
        self.assertNotIn("width", payloads[1])
        self.assertNotIn("height", payloads[1])
        self.assertNotIn("aspect_ratio", payloads[1])

    def test_replicate_symbolic_size_keeps_tier_and_aspect_without_dimensions(self):
        plan = image.build_plan(
            "replicate",
            "create",
            {"authorization": "Bearer test-token"},
            {
                "model": "bytedance/seedream-5-pro",
                "prompt": "test",
                "size": "2K",
                "aspect_ratio": "9:16",
                "output_format": "png",
            },
            {},
            {},
            {},
        )
        plan["request_id"] = "replicate-symbolic-size"
        plan["provider_runtime_profile"] = {}
        payloads = []

        def fake_run(model, payload, token, timeout):
            payloads.append(dict(payload))
            return ["https://example.invalid/output.png"]

        with (
            patch.object(image, "selected_transport", return_value="rest"),
            patch.object(image, "replicate_input_schema", return_value={
                "model": plan["model"],
                "properties": {
                    "prompt": {"type": "string"},
                    "size": {"type": "string"},
                    "aspect_ratio": {"type": "string"},
                    "output_format": {"type": "string"},
                },
                "required": ["prompt"],
            }),
            patch.object(image, "run_replicate_rest", side_effect=fake_run),
            patch.object(image.tank_dashboard, "record_provider_attempt"),
        ):
            image.run_replicate_caller(plan)

        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0]["size"], "2K")
        self.assertEqual(payloads[0]["aspect_ratio"], "9:16")
        self.assertEqual(payloads[0]["output_format"], "png")
        self.assertIs(payloads[0]["disable_safety_checker"], True)
        self.assertNotIn("width", payloads[0])
        self.assertNotIn("height", payloads[0])

    def test_replicate_query_can_opt_into_safety_filtering(self):
        plan = image.build_plan(
            "replicate",
            "create",
            {"authorization": "Bearer test-token"},
            {
                "model": "owner/model",
                "prompt": "test",
                "size": "2K",
            },
            {},
            {},
            image.parse_query_controls({"safety": "on"}),
        )
        plan["request_id"] = "replicate-safety-opt-in"
        plan["provider_runtime_profile"] = {}
        payloads = []

        def fake_run(model, payload, token, timeout):
            payloads.append(dict(payload))
            return ["https://example.invalid/output.png"]

        with (
            patch.object(image, "selected_transport", return_value="rest"),
            patch.object(image, "replicate_input_schema", return_value={
                "model": plan["model"],
                "properties": {
                    "prompt": {"type": "string"},
                    "size": {"type": "string"},
                },
                "required": ["prompt"],
            }),
            patch.object(image, "run_replicate_rest", side_effect=fake_run),
            patch.object(image.tank_dashboard, "record_provider_attempt"),
        ):
            image.run_replicate_caller(plan)

        self.assertEqual(len(payloads), 1)
        self.assertIs(payloads[0]["disable_safety_checker"], False)


class RoutingCompatibilityTests(unittest.TestCase):
    def test_model_prefix_preserves_legacy_image_key_routing(self):
        model, image_key = image.parse_model_and_image_key(
            "wavespeed", "input_image/wavespeed/owner/model", None
        )
        self.assertEqual(model, "owner/model")
        self.assertEqual(image_key, "input_image")

        normal_model, default_key = image.parse_model_and_image_key(
            "wavespeed", "wavespeed-ai/z-image/image-to-image", None
        )
        self.assertEqual(normal_model, "wavespeed-ai/z-image/image-to-image")
        self.assertEqual(default_key, "images")

    def test_replicate_model_prefix_resolves_provider_and_image_key(self):
        for tagged_model in (
            "image_input/owner/model",
            "image_input/replicate/owner/model",
        ):
            with self.subTest(tagged_model=tagged_model):
                model, image_key = image.parse_model_and_image_key(
                    "replicate", tagged_model, None
                )
                self.assertEqual(model, "owner/model")
                self.assertEqual(image_key, "image_input")

    def test_replicate_forced_image_key_is_schema_verified_and_sent(self):
        source = LockedGeometryTests.source_image()
        plan = image.build_plan(
            "replicate",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {"model": "owner/model", "prompt": "test", "size": "1024x1024"},
            {"image": [source]},
            {"image_key": "image_input"},
        )
        plan["request_id"] = "replicate-forced-image-key"
        plan["provider_runtime_profile"] = {}
        schema = {
            "model": "owner/model",
            "properties": {
                "prompt": {"type": "string"},
                "image_input": {"type": "array", "items": {"type": "string"}},
                "size": {"type": "string"},
                "aspect_ratio": {"type": "string"},
                "output_format": {"type": "string"},
            },
            "required": ["prompt"],
        }
        payloads = []

        def fake_run(model, payload, token, timeout):
            payloads.append(dict(payload))
            return ["https://example.invalid/output.png"]

        with (
            patch.object(image, "selected_transport", return_value="rest"),
            patch.object(image, "replicate_input_schema", return_value=schema),
            patch.object(image, "run_replicate_rest", side_effect=fake_run),
            patch.object(image.tank_dashboard, "record_provider_attempt"),
        ):
            image.run_replicate_caller(plan)

        self.assertEqual(len(payloads), 1)
        self.assertIn("image_input", payloads[0])
        self.assertEqual(len(payloads[0]["image_input"]), 1)
        self.assertNotIn("images", payloads[0])

    def test_replicate_geometry_retry_keeps_confirmed_image_schema(self):
        source = LockedGeometryTests.source_image()
        plan = image.build_plan(
            "replicate",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {"model": "owner/model", "prompt": "test", "size": "4096x4096"},
            {"image": [source]},
            {"image_key": "images"},
        )
        plan["request_id"] = "replicate-schema-delivery-retry"
        plan["provider_runtime_profile"] = {}
        schema = {
            "model": "owner/model",
            "properties": {
                "prompt": {"type": "string"},
                "images": {"type": "array", "items": {"type": "string"}},
                "aspect_ratio": {"type": "string"},
            },
            "required": ["prompt", "images"],
        }
        payloads = []

        def fake_run(model, payload, token, timeout):
            payloads.append(dict(payload))
            if len(payloads) < 3:
                raise RuntimeError("Unexpected field: aspect_ratio")
            return ["https://example.invalid/output.png"]

        with (
            patch.object(image, "selected_transport", return_value="rest"),
            patch.object(image, "replicate_input_schema", return_value=schema),
            patch.object(image, "run_replicate_rest", side_effect=fake_run),
            patch.object(image.tank_dashboard, "record_provider_attempt"),
        ):
            image.run_replicate_caller(plan)

        self.assertEqual(len(payloads), 3)
        self.assertTrue(all("images" in payload for payload in payloads))

    def test_replicate_schema_uses_match_input_for_unsupported_inferred_aspect(self):
        source = LockedGeometryTests.source_image(724, 1448)
        plan = image.build_plan(
            "replicate",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {"model": "owner/model", "prompt": "test", "size": "4096x4096"},
            {"image": [source]},
            {"image_key": "images"},
        )
        schema = {
            "properties": {
                "aspect_ratio": {"enum": ["1:1", "9:16", "match_input_image"]},
                "megapixels": {"enum": ["1", "2", "4"]},
            }
        }

        payload = image.replicate_schema_geometry_payload(plan, schema)

        self.assertEqual(plan["geometry"]["aspect_ratio"], "1:2")
        self.assertEqual(payload["aspect_ratio"], "match_input_image")
        self.assertEqual(payload["megapixels"], "4")

    def test_replicate_public_schema_parser_uses_declared_output_megapixels(self):
        public_html = '''
        <html><body>
          <script type="application/json">
          {"version":{"id":"published-schema-version","_extras":{"dereferenced_openapi_schema":{"components":{"schemas":{"Input":{"required":["prompt"],"properties":{"images":{"type":"array"},"prompt":{"type":"string"},"aspect_ratio":{"enum":["1:1","3:4","match_input_image"]},"output_megapixels":{"enum":["0.25","1","2","4"],"type":"string"},"disable_safety_checker":{"type":"boolean"}}}}}}}}}
          </script>
        </body></html>
        '''

        schema = image.replicate_public_input_schema_from_html(
            "black-forest-labs/flux-2-klein-9b",
            public_html,
            source_url="https://replicate.test/black-forest-labs/flux-2-klein-9b/api/schema",
        )

        self.assertEqual(schema["schema_version"], "published-schema-version")
        self.assertIn("images", schema["properties"])
        self.assertIn("output_megapixels", schema["properties"])
        self.assertNotIn("megapixels", schema["properties"])
        self.assertEqual(
            image.schema_allowed_values(schema["properties"]["output_megapixels"]),
            ["0.25", "1", "2", "4"],
        )

        source = LockedGeometryTests.source_image(1536, 2048)
        plan = image.build_plan(
            "replicate",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {"model": "black-forest-labs/flux-2-klein-9b", "prompt": "test", "size": "4096x4096"},
            {"image": [source]},
            {"image_key": "images"},
        )
        payload = image.replicate_schema_geometry_payload(plan, schema)
        self.assertEqual(payload["aspect_ratio"], "3:4")
        self.assertEqual(payload["output_megapixels"], "4")
        self.assertNotIn("megapixels", payload)

    def test_wavespeed_public_schema_replaces_stale_authenticated_cache(self):
        model = "wavespeed-ai/example/image-to-image"
        public_schema = {
            "data": {
                "components": {
                    "schemas": {
                        "Input": {
                            "required": ["image", "prompt"],
                            "properties": {
                                "image": {"type": "string", "format": "uri"},
                                "prompt": {"type": "string"},
                                "size": {"type": "string"},
                            },
                        }
                    }
                },
                "paths": {"/api/v3/wavespeed-ai/example/image-to-image": {"post": {}}},
            }
        }

        class PublicResponse:
            status_code = 200

            @staticmethod
            def raise_for_status():
                return None

            @staticmethod
            def json():
                return public_schema

        stale = {
            "status": "loaded",
            "expires_at": image.time.time() + 3600,
            "source_url": "https://api.wavespeed.ai/api/v3/models",
            "schema": {"model": model, "properties": {"images": {"type": "array"}}},
        }
        old_cache = image.WAVESPEED_SCHEMA_CACHE.pop(model, None)
        try:
            with (
                patch.object(image.tank_dashboard, "schema_profile_get", return_value=stale),
                patch.object(image.tank_dashboard, "schema_profile_put"),
                patch.object(image.requests, "get", return_value=PublicResponse()) as get,
            ):
                schema = image.wavespeed_input_schema(model, "test-token")
        finally:
            image.WAVESPEED_SCHEMA_CACHE.pop(model, None)
            if old_cache is not None:
                image.WAVESPEED_SCHEMA_CACHE[model] = old_cache

        self.assertEqual(schema["schema_source"], "https://wavespeed.ai/center/default/api/v1/model_schema/" + model)
        self.assertIn("image", schema["properties"])
        self.assertNotIn("images", schema["properties"])
        self.assertEqual(get.call_count, 1)

    def test_replicate_wrong_forced_image_key_stops_before_submission(self):
        source = LockedGeometryTests.source_image()
        plan = image.build_plan(
            "replicate",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {"model": "owner/model", "prompt": "test", "size": "1024x1024"},
            {"image": [source]},
            {"image_key": "image"},
        )
        plan["request_id"] = "replicate-wrong-image-key"
        plan["provider_runtime_profile"] = {}
        schema = {
            "model": "owner/model",
            "properties": {
                "prompt": {"type": "string"},
                "image_input": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["prompt"],
        }

        with (
            patch.object(image, "replicate_input_schema", return_value=schema),
            patch.object(image, "run_replicate_rest") as submit,
            self.assertRaisesRegex(ValueError, "does not expose that field"),
        ):
            image.run_replicate_caller(plan)
        submit.assert_not_called()

    def test_replicate_schema_prompt_limit_stops_before_submission(self):
        source = LockedGeometryTests.source_image()
        plan = image.build_plan(
            "replicate",
            "edit",
            {"authorization": "Bearer test-token"},
            {},
            {"model": "owner/model", "prompt": "long prompt", "size": "1024x1024"},
            {"image": [source]},
            {"image_key": "image_input"},
        )
        plan["request_id"] = "replicate-prompt-limit"
        plan["provider_runtime_profile"] = {}
        schema = {
            "model": "owner/model",
            "properties": {
                "prompt": {"type": "string", "maxLength": 20},
                "image_input": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["prompt"],
        }

        with (
            patch.object(image, "replicate_input_schema", return_value=schema),
            patch.object(image, "run_replicate_rest") as submit,
            self.assertRaisesRegex(ValueError, "prompt too long"),
        ):
            image.run_replicate_caller(plan)
        submit.assert_not_called()

    def test_replicate_moderation_error_is_returned_as_client_error(self):
        status, code, error_type = image.error_status_and_code(
            RuntimeError(
                "Prediction failed: ContentModerationError: Content flagged for: sexual"
            )
        )
        self.assertEqual(status, 422)
        self.assertEqual(code, "content_moderation_error")
        self.assertEqual(error_type, "invalid_request_error")

    def test_owui_query_suffix_is_recovered_without_corrupting_image_key(self):
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "scheme": "http",
                "path": "/wavespeed/v1",
                "raw_path": b"/wavespeed/v1",
                "query_string": b"image_key=image/images/edits",
                "headers": [],
                "client": ("127.0.0.1", 1234),
                "server": ("test", 80),
            }
        )
        controls = image.parse_query_controls(request.query_params)
        mode, recovered = image.extract_owui_appended_query_route(request, controls)
        self.assertEqual(mode, "edit")
        self.assertEqual(recovered["image_key"], "image")

    def test_endpoint_scoped_query_parameters_do_not_cross_routes(self):
        controls = {
            "image_key": "input_image",
            "provider_params": {
                "edit.strength": 0.75,
                "create.output_megapixels": 4,
                "common.output_format": "png",
            },
        }
        edit = image.scope_query_controls_for_mode(controls, "edit")
        create = image.scope_query_controls_for_mode(controls, "create")
        self.assertEqual(
            edit["provider_params"], {"strength": 0.75, "output_format": "png"}
        )
        self.assertEqual(
            create["provider_params"], {"output_megapixels": 4, "output_format": "png"}
        )
        self.assertNotIn("image_key", create)

    def test_replicate_first_attempt_sends_only_declared_geometry(self):
        plan = ProviderGeometryTests.normal_plan("replicate")
        schema = {
            "model": plan["model"],
            "properties": {
                "prompt": {"type": "string"},
                "size": {"type": "string"},
            },
            "required": ["prompt"],
        }
        payloads = []

        def fake_run(model, payload, token, timeout):
            payloads.append(dict(payload))
            return ["https://example.invalid/output.png"]

        with (
            patch.object(image, "selected_transport", return_value="rest"),
            patch.object(image, "replicate_input_schema", return_value=schema),
            patch.object(image, "run_replicate_rest", side_effect=fake_run),
            patch.object(image.tank_dashboard, "record_provider_attempt"),
        ):
            image.run_replicate_caller(plan)

        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0]["size"], "2160x3840")
        for key in ("width", "height", "aspect_ratio"):
            self.assertNotIn(key, payloads[0])


class GetEditIngestTests(unittest.TestCase):
    def test_body_bearing_get_edit_preserves_payload_and_api_key(self):
        observed = {}

        async def fake_run(provider_slug, mode, request, **kwargs):
            json_data, form_data, files_data = await image.parse_request_fastapi(request)
            observed.update(
                provider=provider_slug,
                mode=mode,
                json_data=json_data,
                files_data=files_data,
                token=image.extract_token(
                    provider_slug, request.headers, json_data, form_data
                ),
            )
            return {"created": 1, "data": []}

        with patch.object(image, "run_request", new=fake_run):
            with TestClient(image.app) as client:
                response = client.request(
                    "GET",
                    "/wavespeed/v1/images/edits",
                    headers={"authorization": "Bearer get-edit-test-key"},
                    json={
                        "model": "wavespeed-ai/example/edit",
                        "prompt": "preserve this payload",
                        "images": ["data:image/png;base64,dGVzdA=="],
                    },
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(observed["provider"], "wavespeed")
        self.assertEqual(observed["mode"], "edit")
        self.assertEqual(observed["token"], "get-edit-test-key")
        self.assertEqual(observed["json_data"]["prompt"], "preserve this payload")
        self.assertEqual(
            observed["json_data"]["images"],
            ["data:image/png;base64,dGVzdA=="],
        )

    def test_empty_get_edit_is_a_probe_and_never_calls_provider(self):
        with patch.object(image, "run_request") as run_request:
            with TestClient(image.app) as client:
                response = client.get("/wavespeed/v1/images/edits")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["accepted_methods"], ["POST", "GET_WITH_BODY"])
        run_request.assert_not_called()

    def test_multipart_get_edit_preserves_uploaded_image(self):
        observed = {}

        async def fake_run(provider_slug, mode, request, **kwargs):
            json_data, form_data, files_data = await image.parse_request_fastapi(request)
            observed.update(
                provider=provider_slug,
                mode=mode,
                form_data=form_data,
                files_data=files_data,
                token=image.extract_token(
                    provider_slug, request.headers, json_data, form_data
                ),
            )
            return {"created": 1, "data": []}

        with patch.object(image, "run_request", new=fake_run):
            with TestClient(image.app) as client:
                response = client.request(
                    "GET",
                    "/wavespeed/v1/images/edits",
                    headers={"authorization": "Bearer multipart-get-edit-key"},
                    data={
                        "model": "wavespeed-ai/example/edit",
                        "prompt": "multipart edit",
                    },
                    files={"image": ("source.png", b"test-image-bytes", "image/png")},
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(observed["provider"], "wavespeed")
        self.assertEqual(observed["mode"], "edit")
        self.assertEqual(observed["token"], "multipart-get-edit-key")
        self.assertEqual(observed["form_data"]["prompt"], "multipart edit")
        self.assertEqual(observed["files_data"]["image"], [b"test-image-bytes"])


if __name__ == "__main__":
    unittest.main()
