"""Regression coverage for provider shorthand and nested URI mounts."""
import json
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from provider_json import parse_provider_object
from mount_path import MountPathMiddleware

@pytest.mark.parametrize("value", [
    '{"resolution":"2k","enable_prompt_expansion":false}',
    "{resolution:2k, enable_prompt_expansion:false}",
    "{'resolution':'2k', 'enable_prompt_expansion':False}",
    "{\u201cresolution\u201d:\u201c2k\u201d, \u201cenable_prompt_expansion\u201d:false}",
    "{resolution=2k; enable_prompt_expansion=off}",
])
def test_legacy_provider_control_forms(value):
    assert parse_provider_object(value)=={"resolution":"2k","enable_prompt_expansion":False}

def test_nested_provider_parameters():
    assert parse_provider_object("{loras:[{path:'https://example.org/x',scale:0.8}], images:['a','b']}") == {
        "loras":[{"path":"https://example.org/x","scale":0.8}],"images":["a","b"]}

def test_wavespeed_size_range_error_becomes_aspect_preserving_hard_cap():
    from image import provider_error_dimension_max, dimensions_within_provider_limits
    error='field "size" 2880*5120 is out of range: each side must be between 272 and 4096'
    limits=provider_error_dimension_max(error)
    assert limits=={"width":4096.0,"height":4096.0}
    width,height,changed=dimensions_within_provider_limits(2880,5120,limits)
    assert changed and (width,height)==(2304,4096)
    assert abs(width/height-9/16)<0.001

def test_client_square_defaults_to_strict_portrait_edge_cap():
    from image import calculate_geometry
    geometry = calculate_geometry(4096, 4096, {"aspect_ratio":"9:16"}, [], "create")
    assert (geometry["width"], geometry["height"]) == (2160, 3840)
    assert max(geometry["width"], geometry["height"]) <= 4096

def test_client_edges_are_absolute_for_rectangular_clients():
    from image import calculate_geometry
    geometry = calculate_geometry(
        2048, 4096,
        {"aspect_ratio":"16:9", "_hard_edge_lock":True},
        [], "create",
    )
    assert (geometry["width"], geometry["height"]) == (2048, 1152)

def test_explicit_query_can_opt_into_strict_client_edge_cap():
    import image
    controls = image.parse_query_controls({"edge_lock":"1"})
    geometry = image.calculate_geometry(
        4096, 4096,
        {"aspect_ratio":"9:16", "_hard_edge_lock":controls["hard_edge_lock"]},
        [], "create",
    )
    assert (geometry["width"], geometry["height"]) == (2160, 3840)

def test_client_16384_defaults_to_strict_portrait_edge_cap():
    from image import calculate_geometry
    for mode in ("create", "edit"):
        geometry = calculate_geometry(16384, 16384, {"aspect_ratio":"9:16"}, [], mode)
        assert (geometry["width"], geometry["height"]) == (8640, 15360)
        assert max(geometry["width"], geometry["height"]) <= 16384

def test_valid_aspect_survives_stray_dangling_client_flag():
    from image import parse_prompt_overrides
    clean, math_extra, _, _ = parse_prompt_overrides("portrait --ar 9:16. --ar flag")
    assert math_extra["aspect_ratio"] == "9:16"
    assert "--ar flag" not in clean

def test_image_edit_json_imb_passes_its_own_final_handoff_validator():
    from image import geometry_metadata_json_is_complete
    block = "# IMB\n\n```json\n" + json.dumps({
        "imb_version": 1,
        "uploaded_images": [{
            "index": 1,
            "tag": "@image1",
            "filename": "image-1.png",
            "source_size": "1024x1792",
            "source_aspect_ratio": "9:16",
            "source_megapixels": 1.835,
        }],
        "target": {"size": "2160x3840", "aspect_ratio": "9:16", "megapixels": 8.2944},
    }, indent=2) + "\n```"
    assert geometry_metadata_json_is_complete(block)
    assert not geometry_metadata_json_is_complete("## Uploaded Images\n## Target")

def test_default_b64_json_output_uses_vision_compatible_png():
    import base64
    import io
    from PIL import Image
    import image

    source = io.BytesIO()
    Image.new("RGB", (3, 2), (20, 80, 140)).save(source, format="PNG")
    plan = {
        "model": "example/model",
        "return_passthrough": False,
        "return_b64_format_order": ["webp"],
        "return_b64_format_explicit": False,
    }
    policy = {"include_url": False, "include_b64": True, "primary": "b64_json"}
    png_response = image.normalize_output_for_openai(
        source.getvalue(), policy, "wavespeed", request=None, plan=dict(plan)
    )
    png_returned = base64.b64decode(png_response["data"][0]["b64_json"])
    assert png_returned == source.getvalue()

    webp_source = io.BytesIO()
    Image.new("RGB", (3, 2), (20, 80, 140)).save(webp_source, format="WEBP")
    webp_response = image.normalize_output_for_openai(
        webp_source.getvalue(), policy, "wavespeed", request=None, plan=dict(plan)
    )
    webp_returned = base64.b64decode(webp_response["data"][0]["b64_json"])
    assert webp_returned.startswith(b"\x89PNG\r\n\x1a\n")

def test_global_models_merges_catalog_capabilities_without_server_error():
    from unittest.mock import patch
    import image
    catalog = [
        {"model": "org/model", "model_created_at": 10, "task": "text-generation",
         "capability": "chat", "provider_mappings": []},
        {"model": "org/model", "model_created_at": 10, "task": "image-to-text",
         "capability": "vision", "provider_mappings": []},
    ]
    with patch.object(image.tank_dashboard, "route_profiles", return_value=[]), \
         patch.object(image.tank_dashboard, "provider_catalog", return_value=catalog):
        result = image.openai_model_list()
    assert len(result["data"]) == 1
    assert result["data"][0]["id"] == "huggingface:org/model"
    assert set(result["data"][0]["capabilities"]) == {"chat", "vision"}

@pytest.mark.parametrize("value", ['{"size":"4K",}', '{size:}', "{size:4k other:true}", "{x:__import__('os')}", "{x:[1,]}"])
def test_bad_control_rejected(value):
    with pytest.raises((ValueError, json.JSONDecodeError)):
        parse_provider_object(value)

@pytest.mark.parametrize("prefix",["","/api","/tools/router"])
def test_mount_stripped_and_unstripped(prefix):
    inner=FastAPI()
    @inner.get("/health")
    def health(request:Request):return {"path":request.url.path}
    with TestClient(MountPathMiddleware(inner,prefix)) as client:
        assert client.get(prefix+"/health").json()=={"path":"/health"}
        assert client.get("/health").status_code==200
        assert client.get(prefix+"-other/health").status_code==404

def test_v15_parser_and_playground_temporary_key():
    import asyncio
    from unittest.mock import patch
    from types import SimpleNamespace
    import httpx
    import image
    clean, params, pure = image.parse_prompt_json_params("keep all words --{resolution:2k, enable_prompt_expansion:false}")
    assert clean.strip()=="keep all words"
    assert params=={"resolution":"2k","enable_prompt_expansion":False}
    assert not pure
    sent={}
    class RequestBody:
        async def json(self):
            return {"prompt":"test","_playground_route":{"provider_slug":"replicate","temporary_key":"test-only",
                    "provider_model":"test/model","capability":"images.generate"}}
    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def post(self,path,**kwargs):
            sent.update(path=path,**kwargs)
            return httpx.Response(200,json={"data":[]},headers={"x-request-id":"fixture","x-receipt-token":"signed"})
    with patch.object(image.httpx,"AsyncClient",Client):
        result=asyncio.run(image.run_control_plane_playground({"id":1},1,None,RequestBody()))
    assert result.status_code==200
    assert sent["path"]=="/replicate/v1/images/generations"
    assert sent["headers"]["Authorization"]=="Bearer test-only"
    assert "_playground_route" not in sent["json"]
    assert result.headers["x-receipt-token"]=="signed"

def test_v15_draft_api_accepts_no_profile(tmp_path):
    from unittest.mock import patch
    from control_plane.app import ControlPlane, _artifact_safe
    import logging
    plane=ControlPlane()
    plane.initialize(tmp_path,"core","dash","router",None,logging.getLogger("test"))
    seen=[]
    async def callback(user,owner,profile,request):
        seen.append(profile);return {"ok":True}
    plane.playground_callback=callback
    app=FastAPI();plane.mount(app)
    with patch.object(plane,"session_user",return_value={"id":1,"role":"admin"}), patch.object(plane,"owner_for",return_value=1):
        with TestClient(app) as client:
            assert client.post("/api/v15/playground/run",json={}).status_code==200
    assert seen==[None]
    assert _artifact_safe({"temporary_key":"never-store"})["temporary_key"]=="[redacted]"

@pytest.mark.parametrize("prefix", ["/api", "/tools/router"])
def test_v15_mounted_console_and_provider_registry(prefix):
    from unittest.mock import patch
    import os
    import image
    with patch.dict(os.environ, {"TANK_PUBLIC_BASE_PATH":prefix}), patch.object(
        image.tank_control_plane, "session_user", return_value={"id":1,"role":"admin"}
    ):
        with TestClient(MountPathMiddleware(image.app,prefix)) as client:
            page=client.get(prefix+"/")
            assert page.status_code==200 and prefix+"/assets/v15/mount-path.js" in page.text
            assert client.get(prefix+"/assets/v15/mount-path.js").status_code==200
            reply=client.get(prefix+"/api/v15/providers")
            assert reply.status_code==200
            assert len(reply.json()["items"])>=6
