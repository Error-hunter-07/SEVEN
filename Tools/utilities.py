"""Deterministic local calculations. Never evaluate model text as Python."""
import ast
from datetime import datetime
import math
import operator
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def get_datetime(timezone: str = ""):
    try:
        now = datetime.now(ZoneInfo(timezone)) if timezone else datetime.now().astimezone()
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValueError("Use a valid IANA timezone") from exc
    return {"datetime": now.isoformat(timespec="seconds"), "weekday": now.strftime("%A"),
            "zone": timezone or str(now.tzinfo)}


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: operator.pow}


def calculate(expression: str):
    if len(expression) > 180 or not re.fullmatch(r"[0-9. +*/%()^-]+", expression):
        raise ValueError("Use arithmetic operators and numbers only")

    def resolve(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = node.value
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = resolve(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        elif isinstance(node, ast.BinOp) and type(node.op) in OPS:
            a, b = resolve(node.left), resolve(node.right)
            if isinstance(node.op, ast.Pow) and abs(b) > 100:
                raise ValueError("Exponent too large")
            value = OPS[type(node.op)](a, b)
        else:
            raise ValueError("Unsupported operation")
        if isinstance(value, complex) or abs(value) > 1e100 or not math.isfinite(value):
            raise ValueError("Result outside supported range")
        return value

    try:
        return resolve(ast.parse(expression.strip().replace("^", "**"), mode="eval").body)
    except (SyntaxError, ArithmeticError) as exc:
        raise ValueError("Invalid arithmetic") from exc


# Each family shares a base unit. Temperature requires offset handling.
FAMILIES = (
    {"mm": .001, "cm": .01, "m": 1, "km": 1000, "in": .0254, "ft": .3048, "mi": 1609.344},
    {"g": .001, "kg": 1, "lb": .45359237, "oz": .028349523125},
    {"s": 1, "min": 60, "h": 3600, "day": 86400},
    {"b": 1, "kb": 1000, "mb": 10**6, "gb": 10**9, "tb": 10**12,
     "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4},
)


def convert_units(value: float, source: str, target: str):
    a, b = source.strip().lower(), target.strip().lower()
    if abs(value) > 1e100:
        raise ValueError("Value too large")
    if {a,b} <= {"c","f","k"}:
        c = {"c":value, "f":(value-32)*5/9, "k":value-273.15}[a]
        return {"c":c, "f":c*9/5+32, "k":c+273.15}[b]
    for family in FAMILIES:
        if a in family and b in family:
            return value * family[a] / family[b]
    raise ValueError("Unknown or incompatible units")
