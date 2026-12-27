"""Small deterministic decisions used by the router and authorized API clients."""
from fastapi import HTTPException

MODEL_ID = "tank-decisions"
ROUTE_ID = "local:decisions:rules"
TEXT_APIS = {"chat", "responses", "completions"}
ENDPOINTS = TEXT_APIS | {"vision", "embeddings", "images.generate", "images.edit",
                        "audio.speech", "audio.transcribe", "audio.translate",
                        "video.generate", "video.edit", "decisions"}


def supports_route(endpoint, source):
    if endpoint not in ENDPOINTS:
        return False
    if endpoint == "vision" or endpoint in TEXT_APIS:
        return source in TEXT_APIS
    return endpoint == source


def choose(payload):
    """Return the first matching rule, or the explicitly selected default."""
    if not isinstance(payload, dict):
        raise HTTPException(422, "Supply a decision request.")
    if payload.get("operation", "choose") == "validate_route":
        endpoint, source = payload.get("endpoint"), payload.get("capability")
        if not all(isinstance(item, str) and item in ENDPOINTS for item in (endpoint, source)):
            raise HTTPException(422, "Choose a supported endpoint and source capability.")
        supported = supports_route(endpoint, source)
        return {"decision": "allow" if supported else "reject", "allowed": supported,
                "reason": "Compatible endpoint" if supported else "Choose a compatible source model"}
    if payload.get("operation", "choose") != "choose":
        raise HTTPException(422, "Choose the choose or validate_route operation.")
    text, rules = payload.get("input"), payload.get("rules")
    if not isinstance(text, str) or not text.strip() or len(text) > 32000:
        raise HTTPException(422, "Provide input text of up to 32,000 characters.")
    if not isinstance(rules, list) or not 1 <= len(rules) <= 64:
        raise HTTPException(422, "Provide between 1 and 64 rules.")
    def field(value):
        if not isinstance(value, str) or not value.strip() or len(value) > 256:
            raise HTTPException(422, "Each match, result and default needs 1 to 256 characters.")
        return value.strip()
    default = field(payload.get("default"))
    selected = None
    folded = text.casefold()
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise HTTPException(422, "Each rule needs a match and a result.")
        test = rule.get("operator", "contains")
        if test not in ("contains", "equals", "starts_with"):
            raise HTTPException(422, "Use contains, equals or starts_with.")
        match = field(rule.get("match")).casefold()
        result = field(rule.get("result"))
        matches = ((test == "contains" and match in folded) or
                   (test == "equals" and match == folded) or
                   (test == "starts_with" and folded.startswith(match)))
        if matches and selected is None:
            selected = {"decision": result, "rule_index": index, "reason": "Matched rule " + str(index+1)}
    return selected or {"decision": default, "rule_index": None, "reason": "Used default"}


def evaluate(payload, model):
    return {"model": model, "object": "decision", **choose(payload)}
