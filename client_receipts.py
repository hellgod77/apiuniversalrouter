"""v15.32 / v16.12: optional, signed client delivery acknowledgements.

No router key is exposed and no client is required to implement this extension.
The response-specific token authorizes only a receipt, never access to logs/media.
"""
import hashlib
import hmac
import secrets
import time
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

class ReceiptService:
    def __init__(self, record, secret=None):
        self.record = record
        self.secret = secret or secrets.token_bytes(32)

    def issue(self, request_id):
        expires = str(int(time.time()) + 86400)
        value = request_id + ":" + expires
        signature = hmac.new(self.secret, value.encode(), hashlib.sha256).hexdigest()
        return expires + "." + signature

    def verify(self, request_id, token):
        try:
            expires, signature = token.split(".", 1)
            if int(expires) < time.time() or int(expires) > time.time() + 86460:
                return False
            expected = hmac.new(self.secret, (request_id + ":" + expires).encode(), hashlib.sha256).hexdigest()
            return hmac.compare_digest(expected, signature)
        except (ValueError, TypeError, AttributeError):
            return False

    def install(self, app):
        while not hasattr(app, "router"):
            app = app.app
        @app.post("/v1/receipts", tags=["Delivery"])
        async def receipt(request: Request):
            try:
                body = await request.json()
            except ValueError:
                raise HTTPException(400, "A JSON receipt is required.")
            if not isinstance(body, dict):
                raise HTTPException(422, "A JSON object is required.")
            request_id = str(body.get("request_id") or "")
            if not self.verify(request_id, body.get("receipt_token")):
                raise HTTPException(403, "Invalid or expired response receipt token.")
            stage = body.get("stage", "received")
            if stage not in {"received", "media_loaded"}:
                raise HTTPException(422, "stage must be received or media_loaded.")
            self.record(request_id, {
                "kind": "client_receipt", "client_receipt": stage,
                "confirmed_at": time.time(),
                "meaning": "The response holder reports receipt; this does not attest to image quality.",
            })
            return JSONResponse({"request_id": request_id, "client_receipt": stage},
                                headers={"Cache-Control": "no-store"})
        # Register ahead of generic /v1 and arbitrary-URI passthrough routes.
        app.router.routes.insert(0, app.router.routes.pop())
