"""Validate ordinary numeric predicates without treating integer codes as quantities."""

from decimal import Decimal, InvalidOperation
import re

from pydantic import BaseModel, ConfigDict, Field
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from semora_contracts import LogicalFilter, LogicalQueryPlan

from .sql_dialect import parse_query


_NUMERIC_TYPES = {
    "integer", "smallint", "bigint", "tinyint", "int", "int2", "int4", "int8",
    "numeric", "decimal", "number", "real", "float", "float4", "float8", "double",
    "double precision",
}
_QUANTITY = re.compile(
    r"天数|日数|月数|年数|时长|次数|数量|件数|笔数|金额|余额|比率|比例|百分比|"
    r"\b(?:duration|count|quantity|amount|balance|ratio|percentage)\b|"
    r"(?:单位|计量单位)\s*[:：]?\s*[^\s，。；]+",
    re.IGNORECASE,
)
_CATEGORY = re.compile(r"编码|代码|码值|枚举|状态位|标志位|\b(?:code|enum|identifier|flag)\b", re.IGNORECASE)
_COMPARISONS = {
    exp.EQ: ("eq", "eq"), exp.NEQ: ("neq", "neq"),
    exp.GT: ("gt", "lt"), exp.GTE: ("gte", "lte"),
    exp.LT: ("lt", "gt"), exp.LTE: ("lte", "gte"),
}


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() else None
    except InvalidOperation:
        return None


def quantity_definition(prop):
    if any(prop.get(key) for key in ("has_dictionary", "dictionary", "enum", "enumValues", "expression")):
        return None
    kind = str(prop.get("type") or "").split("(", 1)[0].strip().lower()
    definition = str(prop.get("description") or "").strip()
    terms = " ".join(str(prop.get(key) or "") for key in ("label", "description"))
    if kind not in _NUMERIC_TYPES or not definition or _CATEGORY.search(terms):
        return None
    return definition if prop.get("unit") or _QUANTITY.search(definition) else None


def is_documented_zero(item, decision):
    """A direct zero comparison on a documented measure needs no code mapping."""
    if not quantity_definition(item["property"]):
        return False
    if item["operator"] not in {"eq", "neq", "null_safe_eq", "null_safe_neq"}:
        return False
    # The review saw the request and independently classified this predicate as
    # direct. When it supplied a value, it must agree with the planned zero.
    return (decision.state == "direct" and number(item["value"]) == 0
            and (not decision.codes or
                 (len(decision.codes) == 1 and number(decision.codes[0]) == 0)))


class ConfirmedNumericFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)

    answer_id: str = Field(min_length=1)
    table: str = Field(min_length=1)
    column: str = Field(min_length=1)
    data_source_id: str = Field(min_length=1)
    operator: str
    value: int | float
    description: str = Field(min_length=1, max_length=300)


def _conjuncts(expression):
    if isinstance(expression, exp.Paren):
        yield from _conjuncts(expression.this)
    elif isinstance(expression, exp.And):
        yield from _conjuncts(expression.left)
        yield from _conjuncts(expression.right)
    else:
        yield expression


def _operand_value(node, parameters):
    if isinstance(node, exp.Placeholder):
        return number(parameters.get(node.name))
    if isinstance(node, exp.Neg):
        value = _operand_value(node.this, parameters)
        return -value if value is not None else None
    if isinstance(node, exp.Literal) and not node.is_string:
        try:
            value = Decimal(node.this)
            return value if value.is_finite() else None
        except InvalidOperation:
            return None
    return None


def _declared_comparisons(program):
    """Recognize ordinary comparisons in row filters, including inside CTEs."""
    for step in program.steps:
        if step.engine != "source":
            continue
        tree = parse_query(step.sql, dialect=step.dialect or "postgres")
        for scope in traverse_scope(tree):
            where = scope.expression.args.get("where")
            if where is None:
                continue
            sources = {alias: node for alias, (_, node) in scope.selected_sources.items()}
            for comparison in _conjuncts(where.this):
                ops = _COMPARISONS.get(type(comparison))
                if ops is None:
                    continue
                for column, operand, operator in (
                    (comparison.left, comparison.right, ops[0]),
                    (comparison.right, comparison.left, ops[1]),
                ):
                    if not isinstance(column, exp.Column):
                        continue
                    source = sources.get(column.table) if column.table else (
                        next(iter(sources.values())) if len(sources) == 1 else None)
                    value = _operand_value(operand, step.parameters)
                    if isinstance(source, exp.Table) and value is not None:
                        table = ".".join(part.name for part in source.parts)
                        yield step.data_source_id, table, column.name, operator, value


def confirmed_numeric_plan(program, proposals, packet, answers):
    """Keep only unambiguous, documented predicates present in the authorized SQL."""
    answer_ids = {a.get("question_id") for a in answers}
    if not proposals or not answer_ids:
        return None
    fields = {}
    for item in packet.get("objects", []):
        obj = item["object"]
        for prop in obj.get("properties", []):
            if quantity_definition(prop):
                key = obj.get("dataSourceId"), obj.get("table"), prop.get("column") or prop["name"]
                fields.setdefault(key, set()).add(f"{obj['name']}.{prop['name']}")
    comparisons = set(_declared_comparisons(program))
    predicates = []
    seen = set()
    for proposal in proposals:
        key = (proposal.data_source_id, proposal.table, proposal.column)
        refs = fields.get(key, set())
        signature = (*key, proposal.operator, number(proposal.value))
        if proposal.answer_id not in answer_ids or len(refs) != 1 or signature not in comparisons or signature in seen:
            continue
        seen.add(signature)
        predicates.append(LogicalFilter(field_refs=list(refs), operator=proposal.operator,
                                        value=proposal.value, description=proposal.description))
    return LogicalQueryPlan(filters=predicates) if predicates else None
