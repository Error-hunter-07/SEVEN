"""Build JSON Schema definitions for the registered LLM tools."""

import inspect
import types
from typing import Any, Union, get_args, get_origin, get_type_hints


def _annotation_schema(annotation):
    """Return a JSON Schema fragment for a Python parameter annotation."""
    if annotation is inspect.Parameter.empty or annotation is Any:
        return {}

    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin in (Union, types.UnionType):
        non_null = [arg for arg in args if arg is not type(None)]
        if len(non_null) == 1:
            return _annotation_schema(non_null[0])
        return {"anyOf": [_annotation_schema(arg) for arg in non_null]}
    if origin in (list, tuple, set):
        item_type = args[0] if args else Any
        return {"type": "array", "items": _annotation_schema(item_type) or {}}
    if origin is dict or annotation is dict:
        return {"type": "object"}
    if annotation is bool:
        return {"type": "boolean"}
    if annotation is int:
        return {"type": "integer"}
    if annotation is float:
        return {"type": "number"}
    if annotation is str:
        return {"type": "string"}
    return {}


def build_tool_schema(parameters: dict, func=None) -> dict:
    """Build a schema from callable annotations, with description fallback."""
    if not parameters:
        return {"type": "object", "properties": {}, "additionalProperties": False}

    signature = None
    type_hints = {}
    if func is not None:
        try:
            signature = inspect.signature(func)
            try:
                type_hints = get_type_hints(func)
            except (TypeError, NameError):
                type_hints = {}
        except (TypeError, ValueError):
            pass

    properties = {}
    fallback_types = {
        "bool": "boolean", "boolean": "boolean",
        "int": "integer", "integer": "integer",
        "float": "number", "number": "number",
        "str": "string", "string": "string",
        "list": "array", "array": "array",
        "dict": "object", "object": "object",
    }
    for name, desc in parameters.items():
        desc_str = str(desc)
        annotation = type_hints.get(name)
        if annotation is None and signature is not None and name in signature.parameters:
            annotation = signature.parameters[name].annotation

        property_schema = _annotation_schema(annotation)
        if not property_schema:
            type_name = desc_str.split(" - ", 1)[0].strip().lower()
            if type_name in fallback_types:
                property_schema = {"type": fallback_types[type_name]}
                if property_schema["type"] == "array":
                    property_schema["items"] = {}
        property_schema["description"] = desc_str
        properties[name] = property_schema

    required = list(parameters)
    if signature is not None:
        required = [
            name for name in parameters
            if name in signature.parameters
            and signature.parameters[name].default is inspect.Parameter.empty
            and signature.parameters[name].kind not in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            )
        ]

    return {"type": "object", "properties": properties, "additionalProperties": False, "required": required}
