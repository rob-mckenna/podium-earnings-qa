"""Minimal JSON Schema (draft 2020-12 subset) validator for the M6 live contract tests.

`jsonschema` is not pinned in requirements*.txt, so this covers only the keywords the files in
tests/contracts/ use: type, const, enum, properties, required, additionalProperties, items, minItems,
minimum, maximum, minLength, maxLength, pattern, format (date-time), oneOf, anyOf, allOf, $ref
(same file `#/$defs/...` or a sibling file `name.json#/$defs/...`). Any other keyword is an error, so a
schema can never silently rely on something this validator ignores.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

CONTRACTS_DIR = Path(__file__).parent

_KNOWN = {
    "$schema", "$id", "$defs", "$comment", "title", "description",
    "type", "const", "enum", "properties", "required", "additionalProperties", "items", "minItems",
    "minimum", "maximum", "minLength", "maxLength", "pattern", "format", "oneOf", "anyOf", "allOf", "$ref",
}  # fmt: skip
_DATE_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


class SchemaError(Exception):
    pass


def load(name: str) -> dict[str, Any]:
    return json.loads((CONTRACTS_DIR / name).read_text(encoding="utf-8"))


def errors(
    instance: Any, schema: dict[str, Any], *, doc: dict[str, Any] | None = None, path: str = "$"
) -> list[str]:
    """Return every validation error (an empty list means valid)."""
    doc = schema if doc is None else doc
    unknown = set(schema) - _KNOWN
    if unknown:
        raise SchemaError(f"unsupported keyword(s) {sorted(unknown)} at {path}")
    out: list[str] = []
    if "$ref" in schema:
        target, target_doc = _resolve(schema["$ref"], doc)
        out += errors(instance, target, doc=target_doc, path=path)
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_TYPES[t](instance) for t in types):
            return out + [f"{path}: expected {types}, got {type(instance).__name__}"]
    if "const" in schema and instance != schema["const"]:
        out.append(f"{path}: expected const {schema['const']!r}")
    if "enum" in schema and instance not in schema["enum"]:
        out.append(f"{path}: {instance!r} not in {schema['enum']}")
    if isinstance(instance, str):
        if len(instance) < schema.get("minLength", 0):
            out.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            out.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            out.append(f"{path}: {instance!r} does not match {schema['pattern']}")
        if schema.get("format") == "date-time" and not _DATE_TIME.match(instance):
            out.append(f"{path}: {instance!r} is not a UTC RFC 3339 timestamp")
    if _TYPES["number"](instance):
        if "minimum" in schema and instance < schema["minimum"]:
            out.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            out.append(f"{path}: above maximum {schema['maximum']}")
    if isinstance(instance, list):
        if len(instance) < schema.get("minItems", 0):
            out.append(f"{path}: fewer than {schema['minItems']} items")
        if "items" in schema:
            for i, item in enumerate(instance):
                out += errors(item, schema["items"], doc=doc, path=f"{path}[{i}]")
    if isinstance(instance, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in instance:
                out.append(f"{path}: missing required {key!r}")
        extra = schema.get("additionalProperties", True)
        for key, value in instance.items():
            if key in props:
                out += errors(value, props[key], doc=doc, path=f"{path}.{key}")
            elif extra is False:
                out.append(f"{path}: unexpected key {key!r}")
            elif isinstance(extra, dict):
                out += errors(value, extra, doc=doc, path=f"{path}.{key}")
    for sub in schema.get("allOf", []):
        out += errors(instance, sub, doc=doc, path=path)
    if "anyOf" in schema and all(errors(instance, s, doc=doc, path=path) for s in schema["anyOf"]):
        out.append(f"{path}: matches none of anyOf")
    if "oneOf" in schema:
        hits = sum(not errors(instance, s, doc=doc, path=path) for s in schema["oneOf"])
        if hits != 1:
            out.append(f"{path}: matches {hits} of oneOf (need exactly 1)")
    return out


def _resolve(ref: str, doc: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    file_part, _, pointer = ref.partition("#")
    target_doc = load(file_part) if file_part else doc
    node: Any = target_doc
    for token in [t for t in pointer.split("/") if t]:
        node = node[token]
    return node, target_doc
