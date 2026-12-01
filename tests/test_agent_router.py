"""v15.30 first-call routing and agent authorization regressions."""
import json
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import image


def test_public_discovery_aliases_precede_generic_provider_slug():
    catalog={"object":"list","data":[{"id":"replicate:discovery-marker","object":"model"}]}
    with patch.object(image,"request_uses_router_key",return_value=False), patch.object(image,"openai_model_list",return_value=catalog):
        with TestClient(image.app) as client:
            for path in ("/v1/models","/api/v1/models","/api/models"):
                response=client.get(path)
                assert response.status_code==200,response.text
                assert response.json()==catalog,(path,response.text)


def test_first_call_qualified_edit_requires_no_saved_catalog():
    dispatcher = AsyncMock(return_value={"data": [{"url": "https://example.test/image.png"}]})
    with patch.object(image, "request_uses_router_key", return_value=False), \
         patch.object(image.tank_dashboard, "resolve_route_profile", return_value=None), \
         patch.object(image.tank_dashboard, "resolve_provider_catalog", return_value=None), \
         patch.object(image, "run_request", dispatcher):
        with TestClient(image.app) as client:
            response = client.post("/v1/images/edits", json={"model": "wavespeed:owner/new-model", "prompt": "test"})
    assert response.status_code == 200
    assert dispatcher.call_args.args[:2] == ("wavespeed", "edit")
    assert dispatcher.call_args.kwargs["parsed_request"][0]["model"] == "owner/new-model"


def test_explicit_provider_header_and_query_payload():
    dispatcher = AsyncMock(return_value={"data": []})
    with patch.object(image, "request_uses_router_key", return_value=False), \
         patch.object(image, "resolve_unqualified_global_profile", return_value=None), \
         patch.object(image, "run_request", dispatcher):
        with TestClient(image.app) as client:
            response = client.post("/v1/images/edits", headers={"X-Tank-Provider": "wavespeed"},
                params={"imgkey": "images", "params": json.dumps({"resolution": "2k", "enable_prompt_expansion": False})},
                json={"model": "owner/new", "prompt": "test"})
    assert response.status_code == 200
    assert dispatcher.call_args.args[0] == "wavespeed"
    controls = image.parse_query_controls(dispatcher.call_args.args[2].query_params)
    assert controls["provider_params"]["enable_prompt_expansion"] is False
    assert controls["provider_params"]["resolution"] == "2k"
    assert controls["image_key"] == "images"


def test_agent_does_not_accept_an_unauthenticated_caller():
    with TestClient(image.app) as client:
        assert client.get("/api/agent").status_code == 401
        assert client.post("/api/agent/modules.write", json={"body": {}}).status_code == 401
