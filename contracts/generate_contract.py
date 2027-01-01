"""Generate contracts/contract.py and cloud/tables.json from contracts/schema.graphql: `python3 fund.py contract`."""

import json
from pathlib import Path
from typing import Any

import graphql as gql

ROOT = Path(__file__).resolve().parent.parent
SCHEMA, CONTRACT, TABLE_SCHEMAS = ROOT / "contracts/schema.graphql", ROOT / "contracts/contract.py", ROOT / "cloud/tables.json"
TABLES = {"fund-trades": (("order_id",), "TradeRow"), "fund-positions": (("date", "symbol"), "PositionRow"), "fund-exits": (("order_id",), "ExitRow"),
          "fund-decisions": (("date", "ticker"), "DecisionRow"), "fund-backtests": (("experiment_id", "run"), "BacktestRow"),
          "fund-experiments": (("experiment_id",), "ExperimentRow"), "fund-expenses": (("order_id",), "ExpenseRow"),
          "fund-days": (("date",), "DayRow"), "fund-paper-trades": (("trade_id",), "PaperTradeRow"),
          "fund-missed": (("trade",), "MissedRow"), "fund-bills": (("read_on",), "BillRow"),
          "fund-alerts": (("alert_id",), "AlertRow"), "fund-lessons": (("agent", "lesson_id"), "LessonRow"),
          "fund-ai-calls": (("call_id",), "AiCallRow"), "fund-events": (("event_id",), "EventRow"), "fund-scores": (("date", "evaluation"), "ScoreRow")}
JSON_SCALARS: dict[str, dict[str, str]] = {"String": {"type": "string"}, "Float": {"type": "number"}, "Int": {"type": "integer"}, "Boolean": {"type": "boolean"},
                                           "Json": {}}
SCALARS = {"String": "str", "Float": "float", "Int": "int", "Boolean": "bool", "Json": "Any"}
HEADER = '''"""Generated from contracts/schema.graphql by contracts/generate_contract.py; edit the schema instead."""

from typing import Annotated, Any, Literal, NamedTuple, NotRequired, TypedDict


class Range(NamedTuple):
    min: float
    max: float
'''


def python_type(node: gql.TypeNode) -> str:
    if isinstance(node, gql.NonNullTypeNode):
        return python_type(node.type)
    if isinstance(node, gql.ListTypeNode):
        return f"list[{python_type(node.type)}]"
    assert isinstance(node, gql.NamedTypeNode)
    return SCALARS.get(node.name.value, node.name.value)


def field_line(field: gql.FieldDefinitionNode) -> str:
    annotation = python_type(field.type)
    for directive in field.directives:
        bounds = {a.name.value: gql.value_from_ast_untyped(a.value) for a in directive.arguments}
        annotation = f"Annotated[{annotation}, Range({bounds['min']}, {bounds['max']})]"
    if not isinstance(field.type, gql.NonNullTypeNode):
        annotation = f"NotRequired[{annotation} | None]"
    return f"    {field.name.value}: {annotation}"


def used_first(schema_text: str) -> list[gql.DefinitionNode]:
    """The definitions with enums first and every type after the types its fields use, so that each name exists when it is read."""
    nodes = sorted(gql.parse(schema_text).definitions, key=lambda n: not isinstance(n, gql.EnumTypeDefinitionNode))
    objects = {n.name.value: n for n in nodes if isinstance(n, gql.ObjectTypeDefinitionNode)}
    ordered: list[gql.DefinitionNode] = []

    def place(node: gql.DefinitionNode) -> None:
        if node in ordered:
            return
        for field in node.fields if isinstance(node, gql.ObjectTypeDefinitionNode) else ():
            named = field.type
            while not isinstance(named, gql.NamedTypeNode):
                named = named.type  # type: ignore[attr-defined]
            if named.name.value in objects:
                place(objects[named.name.value])
        ordered.append(node)

    for node in nodes:
        place(node)
    return ordered


def generate(schema_text: str) -> str:
    gql.build_schema(schema_text)
    blocks = [HEADER.rstrip()]
    for node in used_first(schema_text):
        if isinstance(node, gql.EnumTypeDefinitionNode):
            values = ", ".join(f'"{v.name.value}"' for v in node.values)
            blocks.append(f"type {node.name.value} = Literal[{values}]")
        elif isinstance(node, gql.ObjectTypeDefinitionNode) and node.name.value != "Query":
            blocks.append("\n".join([f"class {node.name.value}(TypedDict):", *map(field_line, node.fields)]))
    return "\n\n\n".join(blocks) + "\n"


def json_type(node: gql.TypeNode, types: dict[str, gql.DefinitionNode], defs: dict[str, Any]) -> dict[str, Any]:
    if isinstance(node, gql.NonNullTypeNode):
        return json_type(node.type, types, defs)
    if isinstance(node, gql.ListTypeNode):
        return {"type": "array", "items": json_type(node.type, types, defs)}
    assert isinstance(node, gql.NamedTypeNode)
    name = node.name.value
    if name in JSON_SCALARS:
        return dict(JSON_SCALARS[name])
    found = types[name]
    if name not in defs:
        if isinstance(found, gql.EnumTypeDefinitionNode):
            defs[name] = {"type": "string", "enum": [v.name.value for v in found.values]}
        else:
            assert isinstance(found, gql.ObjectTypeDefinitionNode)
            defs[name] = json_object(found, types, defs)
    return {"$ref": f"#/$defs/{name}"}


def json_object(node: gql.ObjectTypeDefinitionNode, types: dict[str, gql.DefinitionNode], defs: dict[str, Any]) -> dict[str, Any]:
    properties, required = {}, []
    for field in node.fields:
        shape = json_type(field.type, types, defs)
        for directive in field.directives:
            bounds = {a.name.value: gql.value_from_ast_untyped(a.value) for a in directive.arguments}
            shape |= {"minimum": bounds["min"], "maximum": bounds["max"]}
        if isinstance(field.type, gql.NonNullTypeNode):
            required.append(field.name.value)
        else:
            shape = {"anyOf": [shape, {"type": "null"}]}
        properties[field.name.value] = shape
    return {"type": "object", "additionalProperties": False, "required": required, "properties": properties}


def table_schemas(schema_text: str) -> str:
    types: dict[str, gql.DefinitionNode] = {node.name.value: node for node in gql.parse(schema_text).definitions if hasattr(node, "name") and node.name}
    out = {}
    for table, (key, kind) in TABLES.items():
        defs: dict[str, Any] = {}
        row = types[kind]
        assert isinstance(row, gql.ObjectTypeDefinitionNode)
        schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": kind, **json_object(row, types, defs)}
        out[table] = {"key": list(key), "schema": schema | ({"$defs": defs} if defs else {})}
    return json.dumps(out, indent=1) + "\n"


def stale() -> list[str]:
    schema = SCHEMA.read_text()
    wanted = ((CONTRACT, generate(schema)), (TABLE_SCHEMAS, table_schemas(schema)))
    return [f"{path.relative_to(ROOT)} is stale: python3 fund.py contract" for path, text in wanted if not path.exists() or path.read_text() != text]


if __name__ == "__main__":
    CONTRACT.write_text(generate(SCHEMA.read_text()))
    TABLE_SCHEMAS.write_text(table_schemas(SCHEMA.read_text()))
