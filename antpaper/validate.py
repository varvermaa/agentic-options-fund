"""Check JSON written by an agent against a generated contract type."""

import typing
from typing import Annotated, Any, Literal, NotRequired, TypeAliasType, get_args, get_origin, is_typeddict

from antpaper.contract import Range

_JSON_TYPES: dict[Any, tuple[type, ...]] = {str: (str,), bool: (bool,), int: (int,), float: (int, float)}


def _field_problems(value: Any, expected: Any, name: str) -> list[str]:
    if isinstance(expected, TypeAliasType):
        expected = expected.__value__
    origin, args = get_origin(expected), get_args(expected)
    if expected is Any:
        return []
    if origin is NotRequired:
        return _field_problems(value, args[0], name)
    if origin is Annotated:
        found = _field_problems(value, args[0], name)
        limits = next(a for a in args[1:] if isinstance(a, Range))
        return found or ([] if limits.min <= value <= limits.max else [f"'{name}' must be {limits.min:g}-{limits.max:g}"])
    if origin is Literal:
        return [] if value in args else [f"'{name}' must be one of {', '.join(args)}"]
    if origin is list:
        if not isinstance(value, list):
            return [f"'{name}' must be a list"]
        return [p for i, item in enumerate(value) for p in _field_problems(item, args[0], f"{name}[{i}]")]
    if type(None) in args:
        return [] if value is None else _field_problems(value, args[0], name)
    if is_typeddict(expected):
        return contract_problems(value, expected, f"{name}.")
    is_bool_posing_as_number = isinstance(value, bool) and expected is not bool
    return [f"'{name}' has the wrong type"] if is_bool_posing_as_number or not isinstance(value, _JSON_TYPES[expected]) else []


def contract_problems(value: Any, contract: Any, prefix: str = "") -> list[str]:
    if not isinstance(value, dict):
        return [f"{prefix.rstrip('.') or contract.__name__} is not a JSON object"]
    fields = typing.get_type_hints(contract, include_extras=True)
    missing = [f"'{prefix}{k}' is missing" for k in fields if k in contract.__required_keys__ and k not in value]
    unknown = [f"unknown key '{prefix}{k}'" for k in value if k not in fields]
    return missing + unknown + [p for k, t in fields.items() if k in value for p in _field_problems(value[k], t, prefix + k)]
