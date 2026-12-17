"""Strict, bounded model output contract utilities."""
import json
from math import isfinite
import re
from datetime import date

from pydantic import BaseModel, ConfigDict, ValidationError


class InvalidParameters(ValueError):
    pass


class ParameterProtocolError(InvalidParameters):
    pass


class NeedsUser(ValueError):
    pass


class Parameters(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


def iso_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Use YYYY-MM-DD.")
    return date.fromisoformat(value)


def parse_parameters(raw, contract):
    def pairs(items):
        values = {}
        for key, value in items:
            if key in values:
                raise ParameterProtocolError("Duplicate key.")
            values[key] = value
        return values

    def nonfinite(_):
        raise ParameterProtocolError("Non-finite number.")

    def floating(value):
        result = float(value)
        if not isfinite(result):
            return nonfinite(value)
        return result

    if not isinstance(raw, str) or not 0 < len(raw) <= 8192:
        raise ParameterProtocolError("Invalid JSON output size.")
    try:
        value = json.loads(raw, object_pairs_hook=pairs, parse_constant=nonfinite, parse_float=floating)
    except (ValueError, RecursionError):
        raise ParameterProtocolError("Invalid JSON object.") from None
    if not isinstance(value, dict):
        raise ParameterProtocolError("Expected one JSON object.")
    try:
        return contract.model_validate(value, strict=True)
    except ValidationError:
        raise InvalidParameters("Invalid parameters.") from None


def provider_schema(name, contract):
    root = contract.model_json_schema()
    references = root.get("$defs", {})
    # Internal validation retains every semantic/bound constraint; only project
    # the provider-supported structural keywords onto the wire.
    def walk(node):
        if "$ref" in node:
            ref = node["$ref"]
            if not ref.startswith("#/$defs/"):
                raise ValueError("Nonlocal schema reference.")
            node = references[ref.removeprefix("#/$defs/")]
        result = {}
        for key in ("type", "enum", "description", "required", "additionalProperties",
                    "minLength", "maxLength", "pattern", "format", "minimum", "maximum",
                    "exclusiveMinimum", "exclusiveMaximum", "minItems", "maxItems"):
            if key in node:
                result[key] = node[key]
        if "const" in node:
            result["enum"] = [node["const"]]
        if "properties" in node:
            result["properties"] = {key: walk(value) for key, value in node["properties"].items()}
        if "items" in node:
            result["items"] = walk(node["items"])
        if "anyOf" in node:
            result["anyOf"] = [walk(item) for item in node["anyOf"]]
        return result
    return {"name": name, "strict": True, "schema": walk(root)}
