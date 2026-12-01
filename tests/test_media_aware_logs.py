import io
from starlette.datastructures import UploadFile
from starlette.requests import Request

import dashboard


def request_for(path):
    return Request({
        "type": "http", "http_version": "1.1", "method": "POST", "scheme": "https",
        "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "headers": [(b"authorization", b"Bearer test-secret")],
        "client": ("127.0.0.1", 1234), "server": ("test.local", 443),
    })


def logged_row(tmp_path, endpoint, plan, json_data=None, form_data=None, files_data=None):
    previous = {name: getattr(dashboard, name) for name in
                ("BASE_DIR", "DB_PATH", "CORE_VERSION", "LOG_PATH", "RETENTION_DAYS", "INITIALIZED")}
    try:
        dashboard.initialize(tmp_path, "v15.44-audio-observability", tmp_path / "image.log")
        request = request_for("/v1/" + endpoint)
        dashboard.record_request_started(request, "test-provider", endpoint, plan,
                                         json_data or {}, form_data or {}, files_data or {})
        return dashboard.rows_all(limit=1)[0]
    finally:
        for name, value in previous.items():
            setattr(dashboard, name, value)


def test_audio_logs_use_audio_fields_and_input_file_metadata(tmp_path):
    upload = UploadFile(file=io.BytesIO(b"audio bytes"), filename="sample.wav", headers={"content-type": "audio/wav"})
    row = logged_row(tmp_path, "audio.transcribe", {
        "model": "moonshine-en", "audio_input": b"audio bytes", "response_format": "verbose_json",
    }, form_data={"language": "en"}, files_data={"file": upload})
    assert row["prompt"] == ""
    assert row["source"] == {"media_type": "audio", "files": {"file": [{
        "filename": "sample.wav", "content_type": "audio/wav", "bytes": len(b"audio bytes"),
    }]}}
    assert row["target"] == {"media_type": "text", "response_format": "verbose_json"}
    assert row["request_capture"]["capability"] == "audio.transcribe"
    assert "images" not in row["source"]


def test_audio_speech_logs_text_and_audio_output_not_image_geometry(tmp_path):
    row = logged_row(tmp_path, "audio.speech", {
        "model": "moonshine-tts", "speech_input": "Say this clearly", "response_format": "wav",
    }, json_data={"input": "Say this clearly", "voice": "kokoro_af_heart"})
    assert row["prompt"] == "Say this clearly"
    assert row["source"]["media_type"] == "audio"
    assert row["target"] == {"media_type": "audio", "response_format": "wav"}
    assert row["request_capture"]["capability"] == "audio.speech"


def test_video_logs_video_parameters_without_image_geometry(tmp_path):
    row = logged_row(tmp_path, "video", {
        "model": "video-model", "image_payload": {"prompt": "A moving landscape"},
        "param_payload": {"duration": 5, "resolution": "720p"},
    }, json_data={"prompt": "A moving landscape", "duration": 5})
    assert row["prompt"] == "A moving landscape"
    assert row["source"] == {"media_type": "text", "has_prompt": True}
    assert row["target"] == {"media_type": "video", "parameters": {"duration": 5, "resolution": "720p"}}
    assert row["request_capture"]["capability"] == "video.generate"


def test_image_logs_keep_existing_geometry_fields(tmp_path):
    row = logged_row(tmp_path, "edit", {
        "model": "image-model", "geometry": {"source_width": 640, "source_height": 480,
        "source_megapixels": .3072, "width": 1280, "height": 960, "output_megapixels": 1.2288},
        "image_variants": [{"value": ["one", "two"]}], "image_payload": {"prompt": "Edit this"},
    }, json_data={"prompt": "Edit this"})
    assert row["prompt"] == "Edit this"
    assert row["source"]["images"] == "[IMAGE_LIST:1]"
    assert row["target"]["width"] == 1280
