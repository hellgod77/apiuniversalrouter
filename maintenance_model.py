"""One tool-turn adapter for the router-maintenance model."""
from fastapi import HTTPException


def response_input(messages):
    items = []
    for message in messages:
        role, content = message["role"], message.get("content")
        if role == "tool":
            items.append({"type":"function_call_output","call_id":message["tool_call_id"],"output":str(content or "")})
            continue
        if content:
            if isinstance(content, str):
                parts = content
            else:
                parts = []
                for part in content:
                    if part["type"] == "text":
                        parts.append({"type":"input_text","text":part["text"]})
                    elif part["type"] == "image_url":
                        parts.append({"type":"input_image","image_url":part["image_url"]["url"]})
            if parts:
                items.append({"role":role,"content":parts})
        for call in message.get("tool_calls") or []:
            items.append({"type":"function_call","call_id":call["id"],"name":call["function"]["name"],
                          "arguments":call["function"]["arguments"]})
    return items


async def model_turn(client, cfg, messages, tool):
    responses = cfg.get("endpoint_kind") == "responses"
    path = "/responses" if responses else "/chat/completions"
    secret = str(cfg.get("api_key") or cfg.get("secret") or "").strip()
    headers = {"Authorization":"Bearer "+secret} if secret else {}
    payload = {"model":cfg["model"],"tool_choice":"auto"}
    if responses:
        payload.update(input=response_input(messages),tools=[{"type":"function",**tool["function"]}],store=False)
    else:
        payload.update(messages=messages,tools=[tool])
    reply = await client.post(cfg["base_url"].rstrip("/") + path,headers=headers,json=payload)
    if reply.status_code >= 400:
        raise HTTPException(502,f"Internal assistant returned HTTP {reply.status_code}. Check model/tool support and provider availability.")
    result = reply.json()
    if not responses:
        return result["choices"][0]["message"]
    messages_out, calls = [], []
    for item in result.get("output") or []:
        if item.get("type") == "function_call":
            calls.append({"type":"function","id":item["call_id"],
                          "function":{"name":item["name"],"arguments":item["arguments"]}})
        elif item.get("type") == "message":
            messages_out.extend(part.get("text") or part.get("refusal") or "" for part in item.get("content", [])
                                if part.get("type") in {"output_text","refusal"})
    return {"role":"assistant","content":result.get("output_text") or "\n".join(messages_out),"tool_calls":calls}
