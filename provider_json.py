"""Safe provider-control objects: JSON plus legacy quoted/bare-key shorthand.

No expressions, imports or executable code are evaluated. Valid JSON is unchanged.
"""
import ast
import json
import re

_QUOTES = {'"': '"', "'": "'", '\u201c': '\u201d', '\u2018': '\u2019'}


class _Reader:
    def __init__(self, text):
        self.text, self.pos = text, 0

    def fail(self, message):
        raise json.JSONDecodeError(message, self.text, self.pos)

    def ws(self):
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def peek(self):
        self.ws()
        return self.text[self.pos:self.pos + 1]

    def string(self):
        start = self.pos
        opening = self.text[self.pos]
        closing = _QUOTES[opening]
        self.pos += 1
        escaped = False
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 1
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == closing:
                raw = self.text[start:self.pos]
                try:
                    if opening == '"':
                        return json.loads(raw)
                    if opening == "'":
                        return ast.literal_eval(raw)
                    return raw[1:-1]
                except (SyntaxError, ValueError):
                    self.fail("Invalid quoted string")
        self.fail("Unterminated quoted string")

    def value(self, depth=0):
        if depth > 32:
            self.fail("Provider parameters are nested too deeply")
        char = self.peek()
        if char in _QUOTES:
            return self.string()
        if char == "{":
            return self.object(depth + 1)
        if char == "[":
            self.pos += 1
            result = []
            if self.peek() == "]":
                self.pos += 1
                return result
            while True:
                result.append(self.value(depth + 1))
                char = self.peek()
                if char == "]":
                    self.pos += 1
                    return result
                if char != ",":
                    self.fail("Expected comma or closing bracket")
                self.pos += 1
                if self.peek() == "]":
                    self.fail("Trailing comma is not allowed")
        match = re.match(r"[A-Za-z0-9_./:+@%\-]+", self.text[self.pos:])
        if not match:
            self.fail("Expected a parameter value")
        raw = match.group()
        self.pos += len(raw)
        constants = {"true": True, "yes": True, "on": True, "false": False,
                     "no": False, "off": False, "null": None, "none": None}
        if raw.lower() in constants:
            return constants[raw.lower()]
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw

    def object(self, depth=0):
        if self.peek() != "{":
            self.fail("Expected an object")
        self.pos += 1
        result = {}
        if self.peek() == "}":
            self.pos += 1
            return result
        while True:
            char = self.peek()
            if char in _QUOTES:
                key = self.string()
            else:
                match = re.match(r"[A-Za-z_][A-Za-z0-9_.-]*", self.text[self.pos:])
                if not match:
                    self.fail("Expected a parameter name")
                key = match.group()
                self.pos += len(key)
            before_ws = self.pos
            char = self.peek()
            if char in (":", "="):
                self.pos += 1
                value = self.value(depth + 1)
            elif char in (",", ";", "}"):
                value = True
            elif self.pos > before_ws:
                value = self.value(depth + 1)
            else:
                self.fail("Expected colon or equals after parameter name")
            result[key] = value
            char = self.peek()
            if char == "}":
                self.pos += 1
                return result
            if char not in (",", ";"):
                self.fail("Expected comma between parameters")
            self.pos += 1
            if self.peek() == "}":
                self.fail("Trailing comma is not allowed")


def parse_provider_object(text):
    raw = str(text).strip()
    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        if len(raw) > 65536:
            raise ValueError("Legacy provider control block exceeds 64 KiB")
        reader = _Reader(raw)
        result = reader.object()
        if reader.peek():
            reader.fail("Unexpected text after provider parameters")
    if not isinstance(result, dict):
        raise ValueError("Provider parameters must be an object")
    return result
