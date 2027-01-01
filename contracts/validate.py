"""Read, tidy and check JSON written by an agent against a generated contract type."""

import datetime as dt
import json
import math
import re
import typing
from typing import Annotated, Any, Literal, NotRequired, TypeAliasType, get_args, get_origin, is_typeddict

from contracts.contract import Idea, Range, Source

_JSON_TYPES: dict[Any, tuple[type, ...]] = {str: (str,), bool: (bool,), int: (int,), float: (int, float)}
DATE_FIELDS = ("date", "registered", "run", "retest", "checked")
MAY_BE_EMPTY: tuple[tuple[Any, str], ...] = ((Idea, "note"), (Idea, "rule"), (Source, "url"))
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATE_TIME = re.compile(r"\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?")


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


def _no_repeats(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [k for k, _ in pairs]
    repeated = next((k for k in keys if keys.count(k) > 1), None)
    if repeated is not None:
        raise ValueError(f"repeated key '{repeated}'")
    return dict(pairs)


def _finite(text: str) -> float:
    if not math.isfinite(float(text)):
        raise ValueError(f"{text} is not a number that JSON allows")
    return float(text)


_DECODER = json.JSONDecoder(object_pairs_hook=_no_repeats, parse_constant=_finite, parse_float=_finite)


def strict_json(text: str) -> Any:
    """json.loads that refuses repeated keys, NaN and Infinity."""
    return _DECODER.decode(text.strip())


def read_answer(text: str) -> dict[str, Any]:
    """The one JSON object in an agent's text; words and code fences around it are ignored."""
    found: dict[str, dict[str, Any]] = {}
    start = text.find("{")
    while start >= 0:
        end = start + 1
        if re.match(r'\{\s*["}]', text[start:]):
            try:
                value, end = _DECODER.raw_decode(text, start)
            except json.JSONDecodeError as broken:
                raise ValueError(f"broken JSON: {broken}") from None
            found[json.dumps(value, sort_keys=True)] = value
        start = text.find("{", end)
    if len(found) != 1:
        raise ValueError("more than one JSON object in the answer" if found else "no JSON object in the answer")
    return next(iter(found.values()))


def _bare(expected: Any) -> Any:
    if isinstance(expected, TypeAliasType):
        return _bare(expected.__value__)
    if get_origin(expected) in (NotRequired, Annotated):
        return _bare(get_args(expected)[0])
    args = get_args(expected)
    return _bare(next(a for a in args if a is not type(None))) if type(None) in args else expected


def _is_date(text: str, pattern: re.Pattern[str] = _DATE) -> bool:
    if not pattern.fullmatch(text):
        return False
    try:
        dt.datetime.fromisoformat(text)
    except ValueError:
        return False
    return True


def standard(value: Any, contract: Any) -> Any:
    """The tidy form: contract key order, trimmed text and plain dates; no type or meaning changes."""
    expected = _bare(contract)
    if is_typeddict(expected) and isinstance(value, dict):
        fields = typing.get_type_hints(expected, include_extras=True)
        ordered = {k: standard(value[k], t) for k, t in fields.items() if k in value}
        dates = {k: v[:10] for k, v in ordered.items() if k in DATE_FIELDS and isinstance(v, str) and _is_date(v, _DATE_TIME)}
        return ordered | dates | {k: v for k, v in value.items() if k not in fields}
    if get_origin(expected) is list and isinstance(value, list):
        return [standard(item, get_args(expected)[0]) for item in value]
    return value.strip() if isinstance(value, str) and expected is not Any else value


def _content_problems(value: Any, contract: Any, name: str = "") -> list[str]:
    expected = _bare(contract)
    if get_origin(expected) is list and isinstance(value, list):
        item_type = get_args(expected)[0]
        return [p for i, item in enumerate(value) for p in ([f"'{name}[{i}]' is empty"] if item == "" else _content_problems(item, item_type, f"{name}[{i}]"))]
    if not is_typeddict(expected) or not isinstance(value, dict):
        return []
    found = []
    for key, field in typing.get_type_hints(expected, include_extras=True).items():
        item, label = value.get(key), f"{name}.{key}" if name else key
        if isinstance(item, str) and not item.strip() and key in expected.__required_keys__ and (expected, key) not in MAY_BE_EMPTY:
            found.append(f"'{label}' is empty")
        elif isinstance(item, str) and key in DATE_FIELDS and not _is_date(item):
            found.append(f"'{label}' is not a real date written YYYY-MM-DD")
        else:
            found += _content_problems(item, field, label)
    return found


def record_faults(value: Any, contract: Any) -> list[str]:
    """Contract problems plus empty required text and impossible dates."""
    return contract_problems(value, contract) + _content_problems(value, contract)
