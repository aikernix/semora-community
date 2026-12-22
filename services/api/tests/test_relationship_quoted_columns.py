import pytest
import sqlglot
from sqlglot import exp

from app.datasource_modeling import package_objects
from app.sql_column_refs import validate_physical_column_refs
from app.sql_model_context import PhysicalReferences


def _build(names):
    table = {
        "id": "demo.records", "schema": "demo", "name": "records",
        "columns": [{"name": name, "type": "varchar"} for name in names],
        "primary_keys": [{"columns": ["A B"]}],
    }
    objects, maps = package_objects("fixture", [table])
    return objects[0], maps[table["id"]]


def test_quoted_columns_keep_raw_names_and_distinct_stable_references():
    names = ["A B", "A-B", "A_B", "_key", "key", "计量值", "计量值二", "1. share"]
    obj, fields = _build(names)
    assert fields == _build(reversed(names))[1]
    assert fields["A_B"] == _build(["A_B"])[1]["A_B"]
    assert len({fields[name] for name in names}) == len(names)
    assert obj["primaryKey"] == fields["A B"]
    assert [p["column"] for p in obj["properties"]] == names


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "tsql", "oracle"])
@pytest.mark.parametrize("physical", ["Rate ($m.)", "part-2", "列 1", 'a"b'])
def test_mapping_keeps_quoted_column_as_one_identifier(dialect, physical):
    obj, fields = _build([physical])
    refs = PhysicalReferences({"objects": [{"object": obj}]})
    expr = refs.expression(f"{obj['name']}.{fields[physical]}")
    tree = sqlglot.parse_one(f"SELECT {expr} FROM demo.records", read="postgres")
    validate_physical_column_refs(tree, [obj])
    converted = sqlglot.parse_one(tree.sql(dialect=dialect), read=dialect)
    column, = converted.find_all(exp.Column)
    assert column.name == physical
    assert column.this.quoted
