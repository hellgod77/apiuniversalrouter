"""Offline checks for the Decisions API and saved model bindings."""
import pytest
from fastapi import HTTPException
from local_decisions import choose, evaluate, supports_route


def test_rule_priority_and_default():
    request = {"input": "Code review", "default": "general", "rules": [
        {"operator": "starts_with", "match": "code", "result": "developer"},
        {"match": "review", "result": "reviewer"}]}
    assert evaluate(request, "my-router") == {
        "model": "my-router", "object": "decision", "decision": "developer",
        "rule_index": 0, "reason": "Matched rule 1"}
    assert choose(dict(request, input="hello"))["decision"] == "general"


@pytest.mark.parametrize("field,value", [
    ("default",""), ("input",["code"]), ("rules",[None]),
    ("rules",[{"operator":"eval","match":"x","result":"y"}]),
    ("rules",[{"match":"hi","result":"ok"}]*65)
])
def test_malformed_decisions(field, value):
    body = {"input": "hello", "default": "other", "rules": [{"match":"hello","result":"ok"}]}
    body[field] = value
    with pytest.raises(HTTPException) as failure:
        choose(body)
    assert failure.value.status_code == 422


@pytest.mark.parametrize("endpoint,profile,expected", [
    ("images.edit","images.generate",False), ("images.edit","images.edit",True),
    ("chat","responses",True), ("decisions","decisions",True), ("chat","embeddings",False)
])
def test_saved_binding_compatibility(endpoint,profile,expected):
    result = choose({"operation":"validate_route","endpoint":endpoint,"capability":profile})
    assert result["allowed"] is expected
    assert supports_route(endpoint,profile) is expected
