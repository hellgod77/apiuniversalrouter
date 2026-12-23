import asyncio
import base64
import json

import httpx
from fastapi import FastAPI
from starlette.requests import Request

from control_plane.router import RouterContext, forward_profile_request


def make_request(path, payload, query=""):
    body = json.dumps(payload).encode()
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request({
        "app": FastAPI(), "type": "http", "http_version": "1.1", "method": "POST", "scheme": "https",
        "path": path, "raw_path": path.encode(), "query_string": query.encode(),
        "root_path": "", "headers": [(b"content-type", b"application/json"),
                                      (b"authorization", b"Bearer client-key")],
        "client": ("127.0.0.1", 1234), "server": ("router.test", 443),
    }, receive)


def context_for(capability, query_controls=None):
    path = {"audio.speech": "/audio/speech", "video.generate": "/videos/generations",
            "images.generate": "/images/generations"}[capability]
    return RouterContext(user={"id": 7}, profile={
        "provider_slug": "test-provider", "provider_model": "provider/model-v2",
        "provider_secret": "provider-secret", "driver": "openai_compatible",
        "base_url": "https://upstream.test/v1", "endpoint_path": path,
        "provider_params": {"quality": "high"}, "query_controls": query_controls or {},
    })


async def _test_generic_audio_payload_is_traced_and_streamed(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer provider-secret"
        return httpx.Response(200, content=b"first-second", headers={"content-type": "audio/mpeg"})

    original_client = httpx.AsyncClient
    monkeypatch.setattr("control_plane.router.httpx.AsyncClient",
                        lambda **kwargs: original_client(transport=httpx.MockTransport(handler), **kwargs))
    request = make_request("/v1/audio/speech", {
        "model": "client-model", "input": "Speak clearly", "voice": "kokoro_af_heart",
    })
    response = await forward_profile_request(request, context_for("audio.speech"), "audio.speech")
    chunks = [chunk async for chunk in response.body_iterator]
    assert b"".join(chunks) == b"first-second"
    assert len(calls) == 1
    trace = request.state.tank_request_trace
    assert trace["capability"] == "audio.speech"
    assert trace["client_request"]["input"] == "Speak clearly"
    assert trace["provider_payload"] == {
        "model": "provider/model-v2", "input": "Speak clearly",
        "voice": "kokoro_af_heart", "quality": "high",
    }
    assert trace["provider_response"]["streamed"] is True
    assert trace["provider_response"]["content_type"] == "audio/mpeg"
    assert "provider-secret" not in json.dumps(trace)


async def _test_generic_video_trace_records_provider_translation_and_result(monkeypatch):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "job-1", "status": "completed", "video_url": "https://media.test/out.mp4?token=private"})

    original_client = httpx.AsyncClient
    monkeypatch.setattr("control_plane.router.httpx.AsyncClient",
                        lambda **kwargs: original_client(transport=httpx.MockTransport(handler), **kwargs))
    request = make_request("/v1/videos/generations", {
        "model": "client-model", "prompt": "A moving landscape", "duration": 5,
    })
    response = await forward_profile_request(request, context_for("video.generate"), "video.generate")
    assert response.status_code == 200
    trace = request.state.tank_request_trace
    assert trace["capability"] == "video.generate"
    assert trace["client_request"]["prompt"] == "A moving landscape"
    assert trace["provider_payload"]["model"] == "provider/model-v2"
    assert calls[0]["quality"] == "high"
    assert trace["provider_response"]["http_status"] == 200
    assert "token=private" not in json.dumps(trace)


def test_generic_audio_payload_is_traced_and_streamed(monkeypatch):
    asyncio.run(_test_generic_audio_payload_is_traced_and_streamed(monkeypatch))


def test_generic_video_trace_records_provider_translation_and_result(monkeypatch):
    asyncio.run(_test_generic_video_trace_records_provider_translation_and_result(monkeypatch))


async def _test_saved_profile_image_return_emits_both_client_representations(monkeypatch):
    # A valid, tiny PNG keeps this relay-level test fully offline and unbilled.
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/"
        "l1sAAAAASUVORK5CYII="
    )
    encoded = base64.b64encode(png).decode("ascii")
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"created": 123, "data": [{"b64_json": encoded}]})

    original_client = httpx.AsyncClient
    monkeypatch.setattr("control_plane.router.httpx.AsyncClient",
                        lambda **kwargs: original_client(transport=httpx.MockTransport(handler), **kwargs))
    import image as image_app
    monkeypatch.setattr(image_app, "persist_proxy_image_bytes", lambda *args, **kwargs: "/test-provider/images/result.png")
    context = context_for("images.generate", {"client_return_mode": "both", "client_return_order": "url_first"})
    request = make_request("/v1/images/generations", {"model": "saved-profile", "prompt": "test"})
    response = await forward_profile_request(request, context, "images.generate")
    result = json.loads(response.body)
    assert response.status_code == 200
    assert result["data"][0]["url"].endswith("/test-provider/images/result.png")
    assert result["data"][0]["b64_json"] == encoded
    assert list(result["data"][0])[:2] == ["url", "b64_json"]
    assert calls[0]["model"] == "provider/model-v2"
    assert request.state.tank_request_trace["image_delivery"]["mode"] == "both"


async def _test_image_return_uri_override_and_provider_passthrough(monkeypatch):
    original = {"outputs": ["https://cdn.example.test/output.png"], "provider_metadata": {"id": "keep"}}
    original_client = httpx.AsyncClient
    monkeypatch.setattr("control_plane.router.httpx.AsyncClient", lambda **kwargs: original_client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=original)), **kwargs))
    request = make_request("/v1/images/generations", {"model": "client", "prompt": "test"},
                           "ret=provider")
    response = await forward_profile_request(
        request, context_for("images.generate", {"client_return_mode": "both"}), "images.generate"
    )
    assert json.loads(response.body) == original


def test_saved_profile_image_return_emits_both_client_representations(monkeypatch):
    asyncio.run(_test_saved_profile_image_return_emits_both_client_representations(monkeypatch))


def test_image_return_uri_override_and_provider_passthrough(monkeypatch):
    asyncio.run(_test_image_return_uri_override_and_provider_passthrough(monkeypatch))
