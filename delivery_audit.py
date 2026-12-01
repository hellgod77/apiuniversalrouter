"""Transport evidence, not a claim that a client decoded or displayed a response."""
import asyncio
import logging
import time

class DeliveryAuditMiddleware:
    def __init__(self, app, record, receipts=None):
        self.app, self.record = app, record
        self.receipts = receipts

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = time.monotonic()
        status, sent, complete, disconnected, error = None, 0, False, False, ""
        request_id = ""
        messages = asyncio.Queue(maxsize=1)
        async def receive_pump():
            # Monitor the connected peer after upload while the provider is busy.
            # Uvicorn can silently discard sends after a disconnect; send() alone
            # cannot prove that a socket remained open. Forward every body chunk.
            nonlocal disconnected
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    if not complete:
                        disconnected = True
                    await messages.put(message)
                    return
                await messages.put(message)
        reader = asyncio.create_task(receive_pump())
        async def observed_receive():
            if disconnected and messages.empty():
                return {"type": "http.disconnect"}
            return await messages.get()
        async def observed_send(message):
            nonlocal status, sent, complete, request_id
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers", []))
                request_id = str(scope.get("state", {}).get("tank_request_id") or "")
                for key, value in headers:
                    if key.lower() == b"x-request-id":
                        request_id = value.decode("latin1")
                if request_id and not any(k.lower() == b"x-request-id" for k, _ in headers):
                    headers.append((b"x-request-id", request_id.encode("ascii")))
                if request_id and self.receipts and not scope.get("state", {}).get("tank_media_parent_id"):
                    headers.append((b"x-receipt-token", self.receipts.issue(request_id).encode("ascii")))
                    # A relative endpoint also works behind an arbitrary URI prefix.
                    headers.append((b"x-receipt-protocol", b"4my-receipt-v1"))
                message = dict(message, headers=headers)
            await send(message)
            if message["type"] == "http.response.body":
                sent += len(message.get("body", b""))
                if not message.get("more_body", False):
                    complete = True
        try:
            await self.app(scope, observed_receive, observed_send)
        except asyncio.CancelledError:
            error = "request_cancelled"
            raise
        except Exception as exc:
            error = type(exc).__name__
            raise
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
            media_parent = str(scope.get("state", {}).get("tank_media_parent_id") or "")
            request_id = request_id or str(scope.get("state", {}).get("tank_request_id") or "") or media_parent
            if request_id:
                evidence = {
                    "kind": "media_download" if media_parent else "inference_response",
                    "http_status": status, "body_bytes_sent": sent,
                    "body_send_complete": complete,
                    "disconnect_observed": disconnected, "error_type": error,
                    "elapsed_ms": round((time.monotonic() - started) * 1000),
                    "client_receipt": "unknown",
                    "meaning": "Send completion is to the connected transport, not confirmation of client decoding or display.",
                }
                try:
                    self.record(request_id, evidence)
                except Exception:
                    logging.getLogger("tank.delivery").exception("Delivery audit failed request_id=%s", request_id)
