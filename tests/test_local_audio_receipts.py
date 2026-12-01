"""v15.32 / v16.12 local audio and response receipt safety regressions."""
import copy
import io
import json
import wave
from pathlib import Path
from unittest.mock import patch
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from local_audio import LocalAudio
from client_receipts import ReceiptService
from delivery_audit import DeliveryAuditMiddleware

def recording(seconds=3):
    buf=io.BytesIO()
    with wave.open(buf,"wb") as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(16000)
        audio.writeframes(b"\0\0"*int(16000*seconds))
    return buf.getvalue()

@pytest.fixture
def fixture(tmp_path):
    state={}
    def store(value=None):
        nonlocal state
        if value is not None: state=copy.deepcopy(value)
        return copy.deepcopy(state)
    def auth(request,admin=False):
        value=request.headers.get("authorization","")
        uid={"Bearer test-admin":1,"Bearer test-user":2}.get(value)
        if not uid: raise HTTPException(401,"Test key required")
        if admin and uid!=1: raise HTTPException(403,"Administrator required")
        return uid
    box=Fernet(Fernet.generate_key())
    audio=LocalAudio(tmp_path/"audio",tmp_path,store,auth,box.encrypt,box.decrypt)
    app=FastAPI();audio.install_routes(app)
    @app.post("/v1/audio/transcriptions")
    async def transcribe(request:Request):
        reply=await audio.maybe_handle(request,"transcribe")
        return reply if reply is not None else {"fallback_body_bytes":len(await request.body())}
    @app.post("/v1/audio/speech")
    async def speak(request:Request): return await audio.maybe_handle(request,"speech")
    events=[]
    receipt=ReceiptService(lambda ident,data:events.append((ident,data)),b"test-secret")
    receipt.install(app);app.add_middleware(DeliveryAuditMiddleware,record=lambda i,d:events.append((i,d)),receipts=receipt)
    with TestClient(app) as client:
        client.headers["authorization"]="Bearer test-admin"
        yield audio,client,events
    audio.close()

def test_defaults_and_install_readiness(fixture):
    audio,client,_=fixture
    value=client.get("/api/local-audio").json()
    assert value["settings"]["stt_model"]=="moonshine-en"
    assert value["settings"]["tts_model"]=="moonshine-tts"
    assert all(not model["ready"] for model in value["models"])
    assert client.get("/api/local-audio",headers={"authorization":""}).status_code==401
    assert client.put("/api/local-audio/settings",headers={"authorization":"Bearer test-user"},json={"threads":1}).status_code==403
    assert client.put("/api/local-audio/settings",json={"threads":99}).status_code==422
    assert client.put("/api/local-audio/settings",json={"threads":1}).status_code==200
    assert audio.values()["threads"]==1

def test_transcription_uses_default_and_returns_receipt(fixture):
    audio,client,events=fixture
    with patch.object(audio,"call",return_value={"text":"local transcription","segments":[]}) as worker:
        result=client.post("/v1/audio/transcriptions",files={"file":("sample.wav",recording(),"audio/wav")})
    assert result.status_code==200,result.text
    assert result.json()=={"text":"local transcription"}
    assert worker.call_args.args[0]["operation"]=="transcribe"
    assert "x-receipt-token" in result.headers
    receipt={"request_id":result.headers["x-request-id"],"receipt_token":result.headers["x-receipt-token"],"stage":"received"}
    assert client.post("/v1/receipts",json=receipt).status_code==200
    assert any(e[1].get("kind")=="client_receipt" for e in events)
    receipt["request_id"]="some-other-request"
    assert client.post("/v1/receipts",json=receipt).status_code==403

def test_transcription_audit_records_file_and_worker_timings(fixture):
    audio,client,_=fixture
    audits=[]
    audio.audit=lambda ident,uid,model,kind,stage,data,request:(audits.append((stage,data.copy())) or ident)
    with patch.object(audio,"call",return_value={"text":"timed transcript","segments":[],"duration":3.0,
                                                  "language":"en","timings_ms":{"model_load":8,"inference":12}}):
        result=client.post("/v1/audio/transcriptions",files={"file":("clip.wav",recording(),"audio/wav")})
    assert result.status_code==200
    completed=next(data for stage,data in audits if stage=="completed")
    assert completed["input_file"]["filename"]=="clip.wav"
    assert completed["input_file"]["bytes"]==len(recording())
    assert completed["audio_duration_seconds"]==3.0
    assert completed["engine_timings_ms"]=={"model_load":8,"inference":12}
    assert all(value>=0 for value in completed["timings_ms"].values())

def test_speech_is_binary_and_default_voice_is_valid(fixture):
    audio,client,_=fixture
    def work(job):
        assert job["engine"]=="moonshine"
        assert job["voice"]=="kokoro_af_heart"
        Path(job["output_path"]).write_bytes(recording())
        return {"sample_rate":16000}
    with patch.object(audio,"call",side_effect=work):
        result=client.post("/v1/audio/speech",json={"input":"Test","response_format":"wav"})
    assert result.status_code==200
    assert result.headers["content-type"]=="audio/wav"
    assert result.content==recording()

@pytest.mark.parametrize("body",[
    {"model":"moonshine-en","input":"Test","response_format":"wav"},
    {"input":"Test","response_format":"invalid"},
    {"input":"Test","voice":"not-a-voice","response_format":"wav"},
    {"input":"Test","speed":"broken","response_format":"wav"},
    {"model":"pocket-tts","input":"Test","voice":"alba","speed":2,"response_format":"wav"},
])
def test_invalid_speech_never_runs_worker(fixture,body):
    audio,client,_=fixture
    with patch.object(audio,"call") as worker:
        result=client.post("/api/local-audio/speech",json=body)
    assert result.status_code==422,result.text
    worker.assert_not_called()

def test_remote_audio_body_can_still_be_read(fixture):
    _,client,_=fixture
    response=client.post("/v1/audio/transcriptions",data={"model":"remote-audio"},files={"file":("source.wav",recording(),"audio/wav")})
    assert response.status_code==200
    assert response.json()["fallback_body_bytes"]>len(recording())
    assert client.post("/api/local-audio/speech",json={"model":"remote","input":"test"}).status_code==422

def test_private_voice_encrypted_owned_and_used(fixture):
    audio,client,_=fixture
    assert client.post("/api/local-audio/voices",files={"file":("reference.wav",recording())}).status_code==422
    result=client.post("/api/local-audio/voices",data={"consent":"true","label":"Owned reference"},files={"file":("reference.wav",recording())})
    assert result.status_code==200,result.text
    ident=result.json()["id"]
    state=audio.store()["voices"][0]
    assert (audio.root/"voices"/state["stored_name"]).read_bytes()!=recording()
    assert client.get("/api/local-audio/voices/"+ident).content==recording()
    assert client.get("/api/local-audio/voices/"+ident,headers={"authorization":"Bearer test-user"}).status_code==404
    assert not any(v["id"]==ident for v in client.get("/api/local-audio",headers={"authorization":"Bearer test-user"}).json()["voices"])
    def work(job):
        assert Path(job["reference_path"]).read_bytes()==recording()
        Path(job["output_path"]).write_bytes(recording())
        return {"sample_rate":16000}
    with patch.object(audio,"call",side_effect=work):
        result=client.post("/api/local-audio/speech",json={"input":"Test","voice":ident,"response_format":"wav"})
    assert result.status_code==200
    assert not list((audio.root/"jobs").iterdir())

def test_catalog_is_saved_and_can_be_selected(fixture):
    audio,client,_=fixture
    catalog={"tts_voices":{"de-de":[{"id":"test-german","state":"missing"}]}}
    with patch.object(audio,"call",return_value=catalog):
        assert client.post("/api/local-audio/catalog").status_code==200
    assert any(v["id"]=="test-german" for v in client.get("/api/local-audio").json()["voices"])
    def work(job):
        assert job["language"]=="de-de"
        Path(job["output_path"]).write_bytes(recording())
        return {"sample_rate":16000}
    with patch.object(audio,"call",side_effect=work):
        assert client.post("/api/local-audio/speech",json={"voice":"test-german","input":"Hallo","response_format":"wav"}).status_code==200

def test_invalid_receipts_and_expiry(fixture):
    _,client,_=fixture
    assert client.post("/v1/receipts",json=[]).status_code==422
    assert client.post("/v1/receipts",content=b"not json").status_code==400
    receipts=ReceiptService(lambda *args:None,b"test")
    token=receipts.issue("job")
    assert receipts.verify("job",token)
    with patch("client_receipts.time.time",return_value=10**12):
        assert not receipts.verify("job",token)

def test_audio_size_limit_before_worker(fixture):
    audio,client,_=fixture
    client.put("/api/local-audio/settings",json={"max_upload_mb":1})
    with patch.object(audio,"call") as worker:
        result=client.post("/v1/audio/transcriptions",files={"file":("large.wav",b"x"*(2*1024*1024))})
    assert result.status_code==413
    worker.assert_not_called()
