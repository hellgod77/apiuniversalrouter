"""No paid providers: verify actual ASGI transport boundaries."""
import asyncio
import pytest
from delivery_audit import DeliveryAuditMiddleware

@pytest.mark.parametrize("failure", ["none", "before_body", "partial", "disconnect", "cancel"])
def test_delivery_is_not_marked_complete_before_last_send(failure):
    records, messages = [], []
    async def app(scope, receive, send):
        scope.setdefault("state", {})["tank_request_id"] = "test-request"
        await send({"type":"http.response.start", "status":200, "headers":[]})
        if failure == "disconnect":
            await receive()
        if failure == "cancel":
            raise asyncio.CancelledError()
        await send({"type":"http.response.body","body":b"first","more_body":True})
        assert not records
        await asyncio.sleep(.001)
        await send({"type":"http.response.body","body":b"last","more_body":False})
    async def receive():
        if failure == "disconnect":
            return {"type":"http.disconnect"}
        await asyncio.Event().wait()
    async def send(message):
        if message["type"] == "http.response.body":
            if failure == "before_body" or (failure == "partial" and not message.get("more_body")):
                raise OSError("closed transport")
        messages.append(message)
    async def run():
        try:
            await DeliveryAuditMiddleware(app, lambda key,data: records.append((key,data)))({"type":"http","state":{}}, receive, send)
        except (OSError, asyncio.CancelledError):
            pass
    asyncio.run(run())
    assert len(records) == 1
    evidence = records[0][1]
    assert evidence["client_receipt"] == "unknown"
    if failure == "none":
        assert evidence["body_bytes_sent"] == 9 and evidence["body_send_complete"]
    elif failure == "partial":
        assert evidence["body_bytes_sent"] == 5 and not evidence["body_send_complete"]
    elif failure == "disconnect":
        assert evidence["disconnect_observed"]
    else:
        assert not evidence["body_send_complete"]
    assert (b"x-request-id", b"test-request") in messages[0]["headers"]

def test_settings_reject_unknown_or_unsafe_values():
    from operational_settings import validate
    with pytest.raises(ValueError):
        validate({"return_format_order":"webp,exe"})
    with pytest.raises(ValueError):
        validate({"media_download_retries":100})
    with pytest.raises(ValueError):
        validate({"api_key":"do not store secrets here"})
    assert validate({"return_format_order":"png,webp","return_webp_lossless":False})["return_format_order"] == "png,webp"


def test_disconnect_during_provider_wait_is_seen_even_if_server_send_silently_returns():
    async def run():
        records, uploaded = [], []
        source = asyncio.Queue()
        await source.put({"type":"http.request","body":b"input", "more_body":False})
        async def app(scope, receive, send):
            scope["state"]["tank_request_id"] = "disconnected-provider-job"
            uploaded.append((await receive())["body"])
            await source.put({"type":"http.disconnect"})
            await asyncio.sleep(.01)
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b"result"})
        async def send(message):
            pass  # What Uvicorn may do once the client socket has closed.
        await DeliveryAuditMiddleware(app, lambda key,data: records.append(data))(
            {"type":"http","state":{}}, source.get, send)
        assert uploaded == [b"input"]
        assert records[0]["disconnect_observed"] is True
        assert records[0]["client_receipt"] == "unknown"
    asyncio.run(run())
