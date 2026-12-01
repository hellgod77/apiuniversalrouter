"""v15.35 / v17 beta.3: audio slug routing and owned voice lifecycle."""
import copy
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from test_local_audio_receipts import fixture, recording


def add_voice(client, name="Narrator", **kwargs):
    return client.post("/api/local-audio/voices", data={"consent": "true", "label": name},
                       files={"file": ("voice.wav", recording(), "audio/wav")}, **kwargs)


def test_duplicate_names_and_user_isolation(fixture):
    audio, client, _ = fixture
    ident = add_voice(client).json()["id"]
    assert add_voice(client, "  NARRATOR  ").status_code == 409
    assert add_voice(client, headers={"authorization": "Bearer test-user"}).status_code == 200
    for method in ("delete", "patch"):
        kwargs = {"json": {"label": "Wrong user"}} if method == "patch" else {}
        assert getattr(client, method)("/api/local-audio/voices/" + ident,
            headers={"authorization": "Bearer test-user"}, **kwargs).status_code == 404
    assert client.patch("/api/local-audio/voices/" + ident, json={"label": "Clear name"}).status_code == 200
    assert len(list((audio.root / "voices").iterdir())) == 2


def test_voice_changes_participate_in_delivery_audit(fixture):
    audio, client, events = fixture
    calls = []
    def audit(ident, uid, model, kind, stage, data, request):
        calls.append((ident, kind, stage)); return ident
    audio.audit = audit
    ident = add_voice(client).json()["id"]
    removed = client.delete("/api/local-audio/voices/" + ident)
    assert removed.status_code == 200 and removed.headers.get("x-request-id")
    assert any(row[1:]==("voice.removed", "completed") for row in calls)
    assert any(row[0]==removed.headers["x-request-id"] and row[1].get("body_send_complete") for row in events)


def test_legacy_duplicate_removal_and_restore(fixture):
    audio, client, _ = fixture
    first = add_voice(client).json()["id"]
    second = add_voice(client, "Other").json()["id"]
    state = audio.store(); state["voices"][1]["label"] = "Narrator"; audio.store(state)
    result = client.delete("/api/local-audio/voices/" + second)
    assert result.json() == {"id": second, "deleted": True, "recoverable": True}
    view = client.get("/api/local-audio").json()
    assert first in {v["id"] for v in view["voices"]}
    assert second not in {v["id"] for v in view["voices"]}
    assert view["removed_voices"][0]["id"] == second
    assert client.get("/api/local-audio/voices/" + second).status_code == 404
    with patch.object(audio, "call") as worker:
        assert client.post("/api/local-audio/speech", json={"voice": second, "input": "Test", "response_format": "wav"}).status_code == 422
    worker.assert_not_called()
    assert len(list((audio.root / "voices").iterdir())) == 2
    assert client.post("/api/local-audio/voices/" + second + "/restore").status_code == 409
    assert client.patch("/api/local-audio/voices/" + first, json={"label": "Narrator two"}).status_code == 200
    assert client.post("/api/local-audio/voices/" + second + "/restore").status_code == 200


def test_voice_catalog_model_mapping_and_auth(fixture):
    audio, client, _ = fixture
    ident = add_voice(client).json()["id"]
    for path in ("/v1/audio/voices", "/api/v1/voices", "/moonshine/v1/voices"):
        anonymous = client.get(path, headers={"authorization": ""})
        if path == "/moonshine/v1/voices":
            assert anonymous.status_code == 401
        else:
            assert anonymous.status_code == 200
        value = client.get(path + "?model=pocket-tts").json()
        assert ident in {v["id"] for v in value["data"]}
        assert "stored_name" not in json.dumps(value)
        assert "reference_text" not in json.dumps(value)
    values = client.get("/v1/audio/voices?model=pocket-tts").json()["data"]
    assert all("pocket-tts" in v["models"] for v in values)
    assert ident not in {v["id"] for v in client.get("/v1/audio/voices?model=pocket-tts", headers={"authorization": "Bearer test-user"}).json()["data"]}


@pytest.mark.parametrize("slug", ["edgetts", "whisper", "moonshine", "pockettts"])
def test_public_model_catalog_and_authenticated_inference(fixture, slug):
    _, client, _ = fixture
    response = client.get(f"/{slug}/v1/models", headers={"authorization": ""})
    assert response.status_code == 200
    assert response.json()["data"]
    assert client.post(f"/{slug}/v1/audio/speech", headers={"authorization": ""}, json={"input": "Test"}).status_code == 401


def test_gateway_binary_and_multipart_forwarding(fixture):
    audio, client, events = fixture
    upstream = AsyncMock(return_value=(AsyncMock(), httpx.Response(200, content=recording(), headers={"content-type": "audio/wav"})))
    with patch.object(audio.gateway, "open_upstream_stream", upstream):
        result = client.post("/edgetts/v1/audio/speech", json={"model": "edge-tts", "input": "Exact text", "voice": "alloy", "response_format": "wav"})
    assert result.status_code == 200 and result.content == recording()
    assert result.headers["content-type"] == "audio/wav"
    assert "x-receipt-token" in result.headers
    assert upstream.call_args.kwargs["json"] == {"model": "tts-1", "input": "Exact text", "voice": "alloy", "response_format": "wav"}
    upstream = AsyncMock(return_value=httpx.Response(200, json={"text": "recognition works"}))
    with patch.object(audio.gateway, "upstream", upstream):
        result = client.post("/whisper/v1/audio/transcriptions", data={"model": "faster-whisper", "language": "en"}, files={"file": ("test.wav", recording(), "audio/wav")})
    assert result.json() == {"text": "recognition works"}
    assert upstream.call_args.kwargs["files"]["file"][1] == recording()
    assert upstream.call_args.kwargs["data"]["model"] == "whisper-1"
    assert any(e[1].get("body_send_complete") for e in events)


def test_edge_voices_and_failures_do_not_retry(fixture):
    audio, client, _ = fixture
    with patch.object(audio.gateway, "upstream", AsyncMock(return_value=httpx.Response(200, json={"voices": [{"id": "alloy", "name": "Jenny"}]}))):
        values = client.get("/edgetts/v1/audio/voices").json()["data"]
        assert values[0]["models"] == ["edge-tts", "tts-1", "tts-1-hd"]
        # Open WebUI/Nextcloud may send a provider credential (or stale Tank
        # credential) to read-only voice discovery. The public catalog must
        # still load; inference remains protected by Tank authentication.
        wrong_key_values = client.get("/edgetts/v1/audio/voices", headers={"authorization": "Bearer provider-key"})
        assert wrong_key_values.status_code == 200
        assert wrong_key_values.json()["voices"] == ["alloy"]
        catalog = client.get("/v1/audio/voices").json()
        assert any(v["id"] == "alloy" for v in catalog["data"])
        assert "alloy" in catalog["voices"]
        assert all(isinstance(voice, str) for voice in catalog["voices"])
    upstream = AsyncMock(return_value=(AsyncMock(), httpx.Response(401, text="secret service text")))
    with patch.object(audio.gateway, "open_upstream_stream", upstream):
        reply = client.post("/edgetts/v1/audio/speech", json={"input": "Test", "voice": "alloy"})
    assert reply.status_code == 401 and "secret service text" not in reply.text
    upstream.assert_awaited_once()
    with patch.object(audio.gateway, "upstream", AsyncMock(side_effect=HTTPException(503, "Engine offline"))):
        assert client.get("/v1/audio/voices").json()["warnings"][0]["engine"] == "edgetts"


def test_openwebui_voice_catalog_returns_string_ids_and_rich_records(fixture):
    _, client, _ = fixture
    response = client.get("/moonshine/v1/audio/voices")
    assert response.status_code == 200
    body = response.json()
    assert "kokoro_af_heart" in body["voices"]
    assert any(item["id"] == "kokoro_af_heart" for item in body["data"])
    assert all(isinstance(item, str) for item in body["voices"])


def test_openwebui_audio_model_catalog_has_display_names(fixture):
    _, client, _ = fixture
    response = client.get("/moonshine/v1/models")
    assert response.status_code == 200
    models = {item["id"]: item for item in response.json()["data"]}
    assert models["moonshine-tts"]["name"] == "Moonshine speech"
    assert models["moonshine-en"]["name"] == "Moonshine speech recognition"


def test_edge_speech_is_streamed_to_client(fixture):
    audio, client, _ = fixture
    upstream = httpx.Response(200, content=b"audio-chunk-oneaudio-chunk-two", headers={"content-type": "audio/mpeg"})
    upstream_client = AsyncMock()
    with patch.object(audio.gateway, "open_upstream_stream", AsyncMock(return_value=(upstream_client, upstream))) as opened:
        result = client.post("/edgetts/v1/audio/speech", json={"input": "Stream this", "voice": "alloy"})
    assert result.status_code == 200
    assert result.content == b"audio-chunk-oneaudio-chunk-two"
    assert result.headers["content-type"] == "audio/mpeg"
    assert result.headers["x-request-id"]
    opened.assert_awaited_once()
    upstream_client.aclose.assert_awaited_once()


def test_audio_engines_are_internal_and_have_no_remote_route_editor(fixture):
    audio, client, _ = fixture
    audio.gateway.service_lookup = lambda slug: {"base_url": "http://0.0.0.0:5050/v1", "api_key": "engine-only"}
    base, headers = audio.gateway.backend("edgetts")
    assert base == "http://127.0.0.1:5050/v1"
    assert headers == {"Authorization": "Bearer engine-only"}
    assert client.get("/api/local-audio/connections").status_code == 404
    assert client.put("/api/local-audio/connections/edgetts", json={"base_url": "https://remote.test/v1"}).status_code == 404
    assert audio.gateway.backend("edgetts") == ("http://127.0.0.1:5050/v1", {"Authorization": "Bearer engine-only"})


def test_huggingface_access_encryption_and_cloning_error(fixture):
    audio, client, _ = fixture
    token = "hf_test_read_token"
    assert client.put("/api/local-audio/huggingface-access", json={"token": token}, headers={"authorization": "Bearer test-user"}).status_code == 403
    result = client.put("/api/local-audio/huggingface-access", json={"token": token})
    assert result.status_code == 200
    assert token not in json.dumps(audio.store())
    assert audio.environment()["HF_TOKEN"] == token
    assert token not in client.get("/api/local-audio").text
    audio.lock.acquire()
    try: assert client.put("/api/local-audio/huggingface-access", json={"token": ""}).status_code == 409
    finally: audio.lock.release()
    with patch.object(audio, "call", side_effect=HTTPException(502, "We could not download the weights for the model with voice cloning")):
        reply = client.post("/pockettts/v1/audio/speech", json={"input": "Test", "voice": "alba", "response_format": "wav"})
    assert reply.status_code == 503
    assert "Hugging Face" in reply.text
    assert client.get("/api/local-audio").json()["huggingface_access"]["cloning_error"]


def test_nested_mount_and_legacy_catchall_priority(fixture):
    audio, _, _ = fixture
    inner = FastAPI()
    @inner.api_route("/{provider}/v1/{tail:path}", methods=["GET", "POST"])
    async def old_route(provider: str, tail: str):
        return {"wrong": True}
    audio.install_routes(inner)
    outer = FastAPI(); outer.mount("/my/nested/api", inner)
    with TestClient(outer) as client:
        result = client.get("/my/nested/api/whisper/v1/models")
    assert result.status_code == 200 and "data" in result.json()


def test_default_external_engines_route_without_explicit_model(fixture):
    audio, client, _ = fixture
    assert client.put("/api/local-audio/settings", json={"stt_model": "faster-whisper", "tts_model": "edge-tts", "voice": "alloy"}).status_code == 200
    with patch.object(audio.gateway, "open_upstream_stream", AsyncMock(return_value=(AsyncMock(), httpx.Response(200, content=recording(), headers={"content-type": "audio/wav"})))) as upstream:
        assert client.post("/api/local-audio/speech", json={"input": "Test", "response_format": "wav"}).status_code == 200
    assert upstream.call_args.kwargs["json"]["voice"] == "alloy"
