"""Generate antpaper/contract.py from schema.graphql: `python3 ops/generate_contract.py`."""

from pathlib import Path

import graphql as gql

ROOT = Path(__file__).resolve().parent.parent
SCHEMA, CONTRACT = ROOT / "schema.graphql", ROOT / "antpaper" / "contract.py"
SCALARS = {"String": "str", "Float": "float", "Int": "int", "Boolean": "bool", "Json": "Any"}
HEADER = '''"""Generated from schema.graphql by ops/generate_contract.py; edit the schema instead."""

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


def generate(schema_text: str) -> str:
    gql.build_schema(schema_text + "\ntype Query { unused: Boolean }")
    blocks = [HEADER.rstrip()]
    for node in gql.parse(schema_text).definitions:
        if isinstance(node, gql.EnumTypeDefinitionNode):
            values = ", ".join(f'"{v.name.value}"' for v in node.values)
            blocks.append(f"type {node.name.value} = Literal[{values}]")
        elif isinstance(node, gql.ObjectTypeDefinitionNode):
            blocks.append("\n".join([f"class {node.name.value}(TypedDict):", *map(field_line, node.fields)]))
    return "\n\n\n".join(blocks) + "\n"


if __name__ == "__main__":
    CONTRACT.write_text(generate(SCHEMA.read_text()))
