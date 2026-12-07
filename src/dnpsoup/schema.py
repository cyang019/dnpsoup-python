"""Export the JSON Schema (draft 2020-12) shared by the C++ engine, GUI and SDK.

The schema accepts every spelling the engine reads (``H`` and ``H1``, ``t1`` and ``T1``,
``Magnet`` and ``b0``, ...) and rejects what the engine would ignore: unknown keys, and
the same thing given twice in two spellings. Optional fields are omitted rather than
``null``, except a channel ``offset``, which the engine reads as 0.

Rules that span several objects (an interaction must name an existing spin, a scan must
name an existing component, ...) cannot be written in JSON Schema. They are listed in
``schema/README.md`` and enforced by the Python models; other implementations should
apply the same list.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter
from pydantic.json_schema import GenerateJsonSchema

from .input import DnpsoupInput
from .pulseseq import PulseSequence
from .settings import Settings
from .spinsys import SpinSystem

SCHEMA_VERSION = "2.1.1"
BASE_ID = f"https://github.com/cyang019/dnpsoup-python/schema/v{SCHEMA_VERSION.split('.')[0]}"


class _CanonicalSchema(GenerateJsonSchema):
    """Optional fields are omitted on disk, not ``null``."""

    def nullable_schema(self, schema: Any) -> Any:
        return self.generate_inner(schema["schema"])

    def default_schema(self, schema: Any) -> Any:
        js = super().default_schema(schema)
        if js.get("default", 0) is None:
            js.pop("default")
        return js


def _tighten(node: Any) -> Any:
    """Fix object size keywords and keep validation errors inside typed maps."""
    if isinstance(node, dict):
        if node.get("type") == "object":
            for old, new in (("minLength", "minProperties"), ("maxLength", "maxProperties")):
                if old in node:
                    node[new] = node.pop(old)
            # jsoncons reports errors inside additionalProperties as an invalid map entry.
            # A start-of-string pattern matches every key and reports each nested error.
            values = node.get("additionalProperties")
            if isinstance(values, dict) and not {"properties", "patternProperties"} & node.keys():
                node["patternProperties"] = {"^": values}
                node["additionalProperties"] = False
            if "patternProperties" in node and "additionalProperties" not in node:
                node["additionalProperties"] = False
        for v in node.values():
            _tighten(v)
    elif isinstance(node, list):
        for v in node:
            _tighten(v)
    return node


_PARTS: dict[str, tuple[Any, str, str]] = {
    "dnpsoup-input": (DnpsoupInput, "DNPSOUP input",
                      "Complete input for dnpsoup_exec: spin system, pulse sequence and settings."),
    "spinsys": (SpinSystem, "DNPSOUP spin system", "Spins, interactions and relaxation."),
    "pulseseq": (PulseSequence, "DNPSOUP pulse sequence",
                 "Radiation components, sections and their order."),
    "settings": (Settings, "DNPSOUP settings", "Hardware, powder averaging and task."),
}


def json_schema(part: str = "dnpsoup-input") -> dict[str, Any]:
    model, title, description = _PARTS[part]
    body = TypeAdapter(model).json_schema(by_alias=True, schema_generator=_CanonicalSchema)
    _tighten(body)
    body.pop("title", None)
    body.pop("description", None)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"{BASE_ID}/{part}.schema.json",
        "title": title,
        "description": description,
        "x-dnpsoup-schema-version": SCHEMA_VERSION,
        **body,
    }


def write_schemas(directory: str | Path) -> list[Path]:
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for part in _PARTS:
        path = out / f"{part}.schema.json"
        path.write_text(json.dumps(json_schema(part), indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written
