"""Streamable HTTP MCP support for both handshake and stateless clients."""
import json
import base64
from urllib.parse import urlsplit
import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response

HANDSHAKE_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
STATELESS_VERSION = "2026-07-28"
PROTOCOLS = (STATELESS_VERSION, *HANDSHAKE_VERSIONS)
PROTOCOL_META_KEY = "io.modelcontextprotocol/protocolVersion"

# Keep returned media inspectable by agents for large, high-resolution outputs.
# 32 MiB covers the currently observed ~18 MiB PNGs while keeping MCP responses
# bounded; larger items keep the existing metadata-only fallback behavior.
MAX_INLINE_MEDIA_BYTES = 32 * 1024 * 1024

def validate_mcp_origin(request):
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc.lower() != request.url.netloc.lower():
        raise HTTPException(403, "Cross-origin MCP requests are not allowed.")


def install_mcp(app, *, authenticate, operations, version, library=None):
    def authorize(request):
        validate_mcp_origin(request)
        try:
            return authenticate(request)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            headers = {"WWW-Authenticate": "Bearer", **(exc.headers or {})}
            raise HTTPException(401, exc.detail, headers=headers) from exc

    @app.get("/mcp", include_in_schema=False)
    @app.get("/mcp/", include_in_schema=False)
    @app.delete("/mcp", include_in_schema=False)
    @app.delete("/mcp/", include_in_schema=False)
    async def no_stream(request: Request):
        authorize(request)
        return Response(status_code=405, headers={"Allow": "POST"})

    @app.post("/mcp", tags=["MCP"])
    @app.post("/mcp/", include_in_schema=False)
    async def mcp(request: Request):
        actor = authorize(request)
        owner = actor.get("id") if isinstance(actor, dict) else getattr(actor, "id", None)
        try:
            message = await request.json()
        except ValueError:
            return JSONResponse({"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Invalid JSON"}},status_code=400)
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return JSONResponse({"jsonrpc":"2.0","id":None,"error":{"code":-32600,"message":"Invalid request"}},status_code=400)
        method, ident = message.get("method"), message.get("id")
        params = message.get("params", {})
        request.state.tank_mcp_operation=str(method or "unknown")[:80]
        if method=="tools/call" and isinstance(params,dict):
            request.state.tank_mcp_operation+=" "+str(params.get("name") or "")[:80]
        header_version = request.headers.get("mcp-protocol-version")
        def error(code, text, *, status=200, data=None):
            request.state.tank_rpc_error=code
            detail = {"code":code, "message":text}
            if data is not None:
                detail["data"] = data
            return JSONResponse({"jsonrpc":"2.0","id":ident,"error":detail}, status_code=status)
        if not isinstance(method, str) or not isinstance(params, dict):
            return error(-32600, "Expected a method and object parameters.", status=400)
        metadata = params.get("_meta")
        body_version = metadata.get(PROTOCOL_META_KEY) if isinstance(metadata, dict) else None
        protocol = header_version or body_version or "2025-03-26"
        modern = protocol == STATELESS_VERSION
        if protocol not in PROTOCOLS:
            return error(-32022, "Unsupported protocol version", status=400,
                        data={"supported":list(PROTOCOLS), "requested":str(protocol)})
        if modern and (
            header_version != protocol
            or body_version != protocol
            or request.headers.get("mcp-method") != method
            or (method == "tools/call" and (
                not request.headers.get("mcp-name") or request.headers["mcp-name"] != params.get("name")
            ))
        ):
            return error(-32020, "MCP headers must match the request method, version, and tool name.", status=400)
        def result(value):
            if modern:
                value = {"resultType":"complete", **value}
            return JSONResponse({"jsonrpc":"2.0","id":ident,"result":value})

        server_info = {"name":"4my-model-router", "version":version}
        capabilities = {"tools":{"listChanged":False}}
        if method == "server/discover" and modern:
            return result({"supportedVersions":list(PROTOCOLS), "capabilities":capabilities,
                           "_meta":{"io.modelcontextprotocol/serverInfo":server_info}})
        if method == "initialize" and not modern:
            requested = params.get("protocolVersion")
            return result({"protocolVersion": requested if requested in HANDSHAKE_VERSIONS else HANDSHAKE_VERSIONS[0],
                           "capabilities":capabilities, "serverInfo":server_info})
        if method.startswith("notifications/"):
            return Response(status_code=202)
        if method == "ping":
            return result({})
        if method == "tools/list":
            return result({"tools":[
                {"name":"view_image","description":"Fetch one actual output by tank_result_id using its issuing key. Compare pixels to the user request. Never regenerate. A missing image means inspection was unavailable.",
                 "inputSchema":{"type":"object","required":["request_id"],"properties":{"request_id":{"type":"string"},"index":{"type":"integer","minimum":0}}}},
                {"name":"model_router.operations","description":"List authorized router operations and their input paths.",
                 "inputSchema":{"type":"object","properties":{}}},
                {"name":"model_router.agent","description":"Read logs, configure mappings, or run a confirmed provider call. No shell execution.",
                 "inputSchema":{"type":"object","required":["operation"],"properties":{
                     "operation":{"type":"string","enum":list(operations)}, "body":{"type":"object"},
                     "query":{"type":"object"}, "path":{"type":"object"}, "change_note":{"type":"object","description":"Required for configuration/source mutations: reason, evidence, validation, rollback."}, "confirm_paid":{"type":"boolean"},
                     "target_user_id":{"type":"integer","description":"Administrator only: operate on this account."}}}}
            ] + (library.definitions(int(owner)) if library and owner else [])})
        if method != "tools/call":
            return error(-32601, "Method not found")
        name, args = params.get("name"), params.get("arguments") or {}
        if not isinstance(args, dict): return error(-32602, "arguments must be an object")
        try:
            selected = library.resolve(int(owner),name,args) if library and owner else None
        except ValueError as exc:
            return error(-32602,str(exc))
        if selected:
            operation,args = selected
            name = "model_router.agent"
        else:
            operation = args.get("operation")
        if name=="view_image" or operation=="media.view":
            import asyncio
            given=args.get("path",{}) if selected else args
            try:
                raw,mime,size=await asyncio.to_thread(app.state.delivered.get,request,str(given["request_id"]),int(given.get("index",0)))
                if len(raw)>MAX_INLINE_MEDIA_BYTES:raise ValueError()
                return result({"content":[{"type":"image","mimeType":mime,"data":base64.b64encode(raw).decode("ascii")}],"isError":False})
            except (ValueError,TypeError,KeyError,HTTPException,AttributeError):
                return result({"content":[{"type":"text","text":"Inspection unavailable. Check the original key, result ID, index, expiry and 32 MiB limit. Do not regenerate."}],"isError":True})
        if selected and operation=="tool.expression":
            from tool_program import run
            import asyncio
            item,params=args["item"],args["arguments"]
            if item.get("llm_model") and params.get("confirm_paid") is not True:
                return error(-32602,"Model calls require confirm_paid=true")
            try:
                answer=await asyncio.wait_for(run(app,request,item["expression"],item["llm_model"],params.get("text")),80)
                return result({"content":[{"type":"text","text":answer}],"isError":False})
            except (HTTPException,ValueError,asyncio.TimeoutError,KeyError,IndexError):
                return error(-32602,"Tool could not complete. Check the input and model permissions.")
        if name not in {"model_router.operations","model_router.agent"}: return error(-32602,"Unknown tool")
        if name == "model_router.agent" and operation not in operations: return error(-32602,"Unknown operation")
        if operation in {"playground.run","images.generate","images.edit","chat","contracts.test","models.assist"} and args.get("confirm_paid") is not True:
            return result({"content":[{"type":"text","text":"Explicit confirm_paid=true is required for this inference call."}],"isError":True})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,client=("tank-mcp",0)),base_url="http://mcp-internal",timeout=960) as client:
            headers={"authorization":request.headers.get("authorization","") or ("Bearer "+request.headers["x-api-key"] if request.headers.get("x-api-key") else "")}
            if name == "model_router.operations":
                reply=await client.get("/api/agent",headers=headers)
            else:
                reply=await client.post("/api/agent/"+operation,headers=headers,json={**{k:args.get(k,{}) for k in ("body","query","path")},
                    "change_note":args.get("change_note",{}),"confirm_paid":args.get("confirm_paid",False),"target_user_id":args.get("target_user_id")})
        media_type=reply.headers.get("content-type","").split(";",1)[0]
        if reply.is_success and operation in {"media.get","maintenance.screenshot"} and media_type.startswith(("image/","audio/")) and len(reply.content)<=MAX_INLINE_MEDIA_BYTES:
            return result({"content":[{"type":"image" if media_type.startswith("image/") else "audio",
                "mimeType":media_type,"data":base64.b64encode(reply.content).decode("ascii")}],"isError":False})
        try: value=reply.json()
        except ValueError: value={"status":reply.status_code,"content_type":reply.headers.get("content-type"),"bytes":len(reply.content)}
        return result({"content":[{"type":"text","text":json.dumps(value)}],"isError":reply.status_code>=400})
