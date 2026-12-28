"""The shape of an answer, learned from real answers, as JSON Schema.

The API's serializers write plain values, so they cannot say what type a field has. Real
answers can: the tests' answers (and, with `learn_api_schema`, the live ones) are merged into
answers.json, one shape for each address. Merging only ever widens a shape, so an answer fits
exactly when merging it changes nothing. That is how CI notices a changed answer.
"""

from __future__ import annotations

import re
from typing import Any

Shape = dict[str, Any]

# Fields whose value can be anything (the ledger holds every kind of value; a map's shape).
ANYTHING = frozenset({"old_value", "new_value", "geometry", "coordinates"})
# Objects whose keys are data, not field names: {"q0": ...}, {"2025": ...}.
DATA_KEY = re.compile(r".*\d.*")


def shape_of(value: Any) -> Shape:
    if value is None:
        return {"type": ["null"]}
    if isinstance(value, bool):
        return {"type": ["boolean"]}
    if isinstance(value, int):
        return {"type": ["integer"]}
    if isinstance(value, float):
        return {"type": ["number"]}
    if isinstance(value, str):
        return {"type": ["string"]}
    if isinstance(value, list):
        out: Shape = {"type": ["array"]}
        for item in value:
            shape = shape_of(item)
            out["items"] = merge(out["items"], shape) if "items" in out else shape
        return out
    if value and all(DATA_KEY.fullmatch(k) for k in value):
        shapes = [shape_of(v) for v in value.values()]
        merged = shapes[0]
        for shape in shapes[1:]:
            merged = merge(merged, shape)
        return {"type": ["object"], "additionalProperties": merged}
    return {
        "type": ["object"],
        "properties": {k: {} if k in ANYTHING else shape_of(v) for k, v in value.items()},
        "required": sorted(value),
    }


def merge(a: Shape, b: Shape) -> Shape:
    """The narrowest shape that both fit."""
    if not a or not b:  # {} is "anything"
        return {}
    kinds = {*a["type"], *b["type"]}
    if "number" in kinds:
        kinds.discard("integer")
    out: Shape = {"type": sorted(kinds)}
    if "items" in a or "items" in b:
        both = "items" in a and "items" in b
        out["items"] = merge(a["items"], b["items"]) if both else a.get("items", b.get("items"))
    objects = [s for s in (a, b) if "object" in s["type"]]
    if objects:
        out.update(_merge_objects(objects))
    return out


def _merge_objects(shapes: list[Shape]) -> Shape:
    if len(shapes) == 1:
        return {
            k: shapes[0][k]
            for k in ("additionalProperties", "properties", "required")
            if k in shapes[0]
        }
    a, b = shapes
    if "additionalProperties" in a or "additionalProperties" in b:
        values = [s["additionalProperties"] for s in shapes if "additionalProperties" in s]
        values += [v for s in shapes for v in s.get("properties", {}).values()]
        merged = values[0]
        for value in values[1:]:
            merged = merge(merged, value)
        return {"additionalProperties": merged}
    left, right = a["properties"], b["properties"]
    return {
        "properties": {
            k: merge(left[k], right[k]) if k in left and k in right else left.get(k, right.get(k))
            for k in sorted({*left, *right})
        },
        "required": sorted({*a["required"]} & {*b["required"]}),
    }


def misfits(shape: Shape, value: Any, at: str = "answer") -> list[str]:
    """Where an answer does not fit its shape, in plain words."""
    if not shape:
        return []
    kind = shape_of(value)["type"][0]
    allowed = shape["type"]
    if kind not in allowed and not (kind == "integer" and "number" in allowed):
        return [f"{at} is {kind}, expected {' or '.join(allowed)}"]
    out: list[str] = []
    if isinstance(value, list) and value:
        if "items" not in shape:
            return [f"{at} was always empty before"]
        for number, item in enumerate(value):
            out += misfits(shape["items"], item, f"{at}[{number}]")
    elif isinstance(value, dict):
        if "additionalProperties" in shape:
            for key, item in value.items():
                out += misfits(shape["additionalProperties"], item, f"{at}.{key}")
            return out
        out += [f"{at}.{k} is missing" for k in shape["required"] if k not in value]
        for key, item in value.items():
            known = key in shape["properties"]
            out += (
                misfits(shape["properties"][key], item, f"{at}.{key}")
                if known
                else [f"{at}.{key} is new"]
            )
    return out
