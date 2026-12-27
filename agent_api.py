"""v15.30 / v16.10: authenticated, discoverable agent access to existing controls.

The allowlist selects existing application endpoints; authorization and ownership
remain enforced by those endpoints. No arbitrary URL or executable evaluation.
"""
from __future__ import annotations

import re
from typing import Any

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field


class AgentCall(BaseModel):
    body: dict[str, Any] = Field(default_factory=dict)
    query: dict[str, Any] = Field(default_factory=dict)
    path: dict[str, str | int] = Field(default_factory=dict)
    target_user_id: int | None = None
    confirm_paid: bool = False
    change_note: dict[str, Any] = Field(default_factory=dict)


def install_agent_api(app, *, version, operations, authenticate, open_session):
    """open_session returns (headers, cleanup); sessions never leave the server."""
    @app.get("/api/agent", tags=["Agent API"])
    async def agent_manifest(request: Request):
        authenticate(request)
        return {"version": version, "authentication": "Bearer Tank router key",
                "call_pattern": "/api/agent/{operation}",
                "operations": [{"name": name, "method": spec[0], "path": spec[1],
                                "description": spec[2]} for name, spec in operations.items()],
                "payload_parameters": {"skill_params": {"provider_params": {
                    "resolution": "2k", "enable_prompt_expansion": False}}}}

    @app.post("/api/agent/{operation}", tags=["Agent API"])
    async def agent_call(operation: str, call: AgentCall, request: Request):
        user = authenticate(request)
        actor_user = user
        control = getattr(app.state, "agent_control", None)
        if control:
            control.check_operation(request, operation)
            from agent_control import is_admin, field, PAID_OPS
            if operation in PAID_OPS and not (call.confirm_paid or call.body.get("confirm_paid") is True):
                raise HTTPException(422, "Explicit confirm_paid=true is required; this call can incur provider charges.")
            if call.target_user_id is not None and call.target_user_id != int(field(user, "id")):
                if not is_admin(user):
                    raise HTTPException(403, "Only administrators may target another account.")
                target = control.native_user(call.target_user_id)
                if not target:
                    raise HTTPException(404, "Target account not found.")
                control.event("agent-target", {"actor_id":field(user,"id"), "target_user_id":call.target_user_id, "operation":operation}, field(user,"id"))
                user = target
        spec = operations.get(operation)
        if not spec:
            raise HTTPException(404, "Unknown agent operation; GET /api/agent lists supported operations.")
        method, target, _ = spec
        maintenance=getattr(control,'repairs',None) if control else None
        if maintenance:
            from maintenance import WRITE_OPS
            if operation in WRITE_OPS and not all(str(call.change_note.get(k) or '').strip() for k in ('reason','evidence','validation','rollback')):
                raise HTTPException(422,'Mutation requires change_note with reason, evidence, validation and rollback. Retrieve maintenance.history and current source/schema first.')
        for path_field in re.findall(r"\{([^}]+)\}", target):
            value = str(call.path.get(path_field, ""))
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", value) or value in {".", ".."}:
                raise HTTPException(422, f"A safe path.{path_field} is required.")
            target = target.replace("{" + path_field + "}", value)
        headers, cleanup = open_session(user)
        # Router calls use the original key; configuration uses a short-lived
        # server-side session so existing role and ownership checks also apply.
        if target.startswith("/v1/"):
            headers["authorization"] = request.headers.get("authorization", "")
        # Management relays use the verified account session. Never re-present a
        # delegated token to an unrelated internal endpoint.
        headers["origin"] = "http://tank-agent"
        headers["x-4my-control"] = "1"
        headers["x-tank-agent"] = operation
        grant = getattr(request.state, 'agent_grant', {}) or {}
        identity = field(actor_user,'router_key_id') or grant.get('id') or field(actor_user,'key_suffix','session')
        channel = 'mcp' if request.client and request.client.host == 'tank-mcp' else 'agent-api'
        actor = f"{channel}:user={field(actor_user,'id')}:credential={identity}"
        if maintenance and operation in WRITE_OPS:
            maintenance.record(actor_user,operation+'.requested',{'target_user_id':call.target_user_id,'change_note':call.change_note},{'state':'pending'},actor=actor)
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://tank-agent", timeout=960) as client:
                response = await client.request(method, target, params=call.query,
                    json=call.body if method != "GET" else None, headers=headers)
            if maintenance:
                try: result=response.json() if operation in WRITE_OPS else {'bytes':len(response.content)}
                except ValueError: result={'content_type':response.headers.get('content-type'),'bytes':len(response.content)}
                maintenance.record(actor_user,operation,{'target_user_id':call.target_user_id,'query':call.query,'path':call.path,'body':call.body,'change_note':call.change_note},{'status':response.status_code,'result':result},actor=actor)
            return Response(response.content, status_code=response.status_code,
                            media_type=response.headers.get("content-type", "application/json"),
                            headers={"Cache-Control": "no-store", "X-Tank-Agent-Version": version})
        finally:
            cleanup()


V15_OPERATIONS = {
    "keys.usage": ("GET", "/api/v15/router-keys/{key_id}/usage", "Read inference usage, 10-minute time buckets, and limits for an owned API key."),
    "status": ("GET", "/api/v15/status", "Live status and provider registry."),
    "providers.list": ("GET", "/api/v15/providers", "List registered provider definitions."),
    "providers.save": ("POST", "/api/v15/admin/providers", "Admin: create or update a provider definition; pass its id to update."),
    "accounts.list": ("GET", "/api/v15/provider-accounts", "List owned accounts without secrets."),
    "accounts.save": ("POST", "/api/v15/provider-accounts", "Save an encrypted provider account."),
    "models.list": ("GET", "/api/v15/model-profiles", "List model bindings and parameters."),
    "models.check": ("GET", "/api/v15/model-checks", "Check saved capabilities, connections, and existing image schemas without sending inference. Optional query.public_id limits the check."),
    "models.learned_routes": ("GET", "/api/v15/learned-routes", "List successful provider routes available to seed a playground model."),
    "models.save": ("POST", "/api/v15/model-profiles", "Save a live model binding; pass its id to update."),
    "logs.list": ("GET", "/api/v15/logs", "Read request details and retained images."),
    "logs.detail": ("GET", "/api/v15/logs/{request_id}", "Read a full owned request trace and retained-media metadata."),
    "media.list": ("GET", "/api/v15/artifacts/{request_id}", "List retained originals for an owned request; admin may set target_user_id."),
    "media.get": ("GET", "/api/v15/artifacts/{request_id}/images/{filename}", "Download an owned retained original; path.request_id and path.filename select it."),
    "logs.detail": ("GET", "/api/v15/logs/{request_id}", "Read a complete sanitized trace and media references."),
    "media.get": ("GET", "/api/v15/artifacts/{request_id}/images/{filename}", "Download an owned retained original."),
    "modules.list": ("GET", "/api/v15/admin/modules", "Admin: list provider and extension files."),
    "modules.read": ("GET", "/api/v15/admin/modules/file", "Admin: read query.area and query.path."),
    "modules.write": ("POST", "/api/v15/admin/modules/file", "Admin: save area, path, content; validates syntax and backs up the previous file."),
    "modules.reload": ("POST", "/api/v15/admin/modules/reload", "Admin: load saved provider files without a core restart."),
    "playground.run": ("POST", "/api/v15/playground/run", "Run a saved local model or a learned provider-route draft. Provider inference requires confirm_paid=true in MCP."),
    "images.generate": ("POST", "/v1/images/generations", "Generate through a saved router model; accepts skill_params.provider_params."),
    "images.edit": ("POST", "/v1/images/edits", "Edit through a saved router model; accepts image URLs/data URIs and skill_params."),
    "chat": ("POST", "/v1/chat/completions", "Call a saved chat model, including an internal helper LLM."),
}

V16_OPERATIONS = {
    "status": ("GET", "/api/v16/status", "Live status and provider registry."),
    "providers.list": ("GET", "/api/v16/providers", "Provider definitions, configured accounts and model counts."),
    "providers.save": ("POST", "/api/v16/provider-definitions", "Admin: upsert a declarative provider definition by slug, immediately available."),
    "accounts.list": ("GET", "/api/v16/provider-accounts", "List owned accounts without secrets."),
    "accounts.save": ("POST", "/api/v16/provider-accounts", "Save an encrypted provider account."),
    "models.list": ("GET", "/api/v16/profiles", "Export owned model files including mapping, polling and schema."),
    "models.save": ("POST", "/api/v16/profiles", "Import a declarative model file; becomes live in router and playground."),
    "models.update": ("PUT", "/api/v16/profiles/{profile_id}", "Update a model file with revision history; live on the next request."),
    "models.revisions": ("GET", "/api/v16/profiles/{profile_id}/revisions", "Read saved model revisions."),
    "models.bind": ("POST", "/api/v16/router/bulk", "Bind a list of models to a provider account and endpoint."),
    "models.inspect": ("POST", "/api/v16/model-builder/inspect", "Build a route from schema or sample code."),
    "models.assist": ("POST", "/api/v16/model-builder/assist", "Use the configured internal LLM to propose a model mapping."),
    "models.schema": ("POST", "/api/v16/profiles/{profile_id}/schema", "Refresh a model's provider schema."),
    "logs.list": ("GET", "/api/v16/requests", "List request IDs and outcomes."),
    "logs.detail": ("GET", "/api/v16/requests/{request_id}", "Full request timeline, payload, polling and provider errors."),
    "logs.events": ("GET", "/api/v16/logs/events", "Incremental events; use query.after as cursor."),
    "playground.run": ("POST", "/api/v16/playground/run", "Test a saved model or route draft; terminal success saves a reusable model."),
    "images.generate": ("POST", "/v1/images/generations", "Generate using a router model and optional skill_params.provider_params."),
    "images.edit": ("POST", "/v1/images/edits", "Edit using a router model and optional skill_params.provider_params."),
    "chat": ("POST", "/v1/chat/completions", "Call a saved chat model, including an internal helper LLM."),
}
