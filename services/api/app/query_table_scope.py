"""Pin the configured physical table scope to a new query run."""

import re

import sqlglot
from sqlglot import exp

from .run_state import digest


class QueryTableOutOfScope(ValueError):
    pass


def scope_table_key(name, dialect="postgres"):
    if not any(quote in name for quote in ('"', '`', '[')):
        return tuple(name.split("."))
    read = "mysql" if '`' in name else "tsql" if '[' in name else dialect
    table = sqlglot.parse_one(name, into=exp.Table, read=read)
    return tuple(part.name for part in table.parts)


def statement_table_key(table, dialect):
    def name(part):
        if part.quoted:
            return part.name
        if dialect in {"postgres", "postgresql", "hive"}:
            return part.name.lower()
        if dialect == "oracle":
            return part.name.upper()
        return part.name

    return tuple(name(part) for part in table.parts)


def project_query_tables(reference, ontology, scope_repository, datasource_repository, *, question="", protected=False):
    default = ontology.get("dataSourceId")
    source_ids = {obj.get("dataSourceId") or default for obj in ontology.get("objects", [])}
    scopes = scope_repository.relationship_scopes(sorted(source_ids - {None, ""}))
    if not scopes:
        return reference, ontology
    allowed = {}
    for source_id, ids in scopes.items():
        selected = set(ids)
        try:
            tables = datasource_repository.get(source_id).scan_result.get("tables", [])
        except KeyError:
            tables = []
        allowed[source_id] = {
            tuple(str(table[key]) for key in ("schema", "name") if table.get(key))
            for table in tables if table["id"] in selected
        }
    kept, removed, excluded_tables = [], set(), set()
    for obj in ontology["objects"]:
        source_id = obj.get("dataSourceId") or default
        if source_id in allowed and scope_table_key(obj["table"]) not in allowed[source_id]:
            removed.add(obj["name"])
            excluded_tables.add(obj["table"])
        else:
            kept.append({**obj, "dataSourceId": source_id})
    if question:
        check_named_tables(question, excluded_tables, {obj["table"] for obj in kept}, protected=protected)
    return _pin(reference, ontology, kept, removed, scopes)


def check_named_tables(question, excluded, included, *, protected=False):
    """Identify explicit qualified names. Business-language requests still use normal selection."""
    def mentioned(table):
        parts = scope_table_key(table)
        if len(parts) < 2:
            return False
        def segment(part):
            return r'["`\[]?' + re.escape(part) + r'["`\]]?'
        qualified = r'\s*\.\s*'.join(map(segment, parts))
        return re.search(r'(?<![A-Za-z0-9_$\.])' + qualified + r'(?![A-Za-z0-9_$\.])', question) is not None

    blocked = sorted(table for table in excluded - included if mentioned(table))
    if blocked and protected:
        raise QueryTableOutOfScope("查询涉及当前业务域范围外的数据表，请检查查询范围。")
    if blocked and not any(mentioned(table) for table in included):
        raise QueryTableOutOfScope(
            f'{blocked[0]} 不在数据源的选表范围内。请在「关联分析范围」加入该表后重新查询。')


def keep_pinned_scope(reference, latest, previous):
    scoped_sources = previous.get("queryScopedSources")
    if not scoped_sources:
        return reference, latest

    def identity(obj, ontology):
        return (obj.get("dataSourceId") or ontology.get("dataSourceId"), obj["name"], scope_table_key(obj["table"]))

    allowed = {identity(obj, previous) for obj in previous["objects"]}
    kept, removed = [], set()
    for obj in latest["objects"]:
        source_id, name, table = identity(obj, latest)
        if (source_id, name, table) in allowed:
            kept.append({**obj, "dataSourceId": source_id})
        else:
            removed.add(name)
    return _pin(reference, latest, kept, removed, scoped_sources)


def _pin(reference, ontology, kept, removed, scoped_sources):
    if not kept:
        raise ValueError("当前关联分析范围内没有可查询的表")
    default = ontology.get("dataSourceId")
    names = {obj["name"] for obj in kept}

    def visible(expression):
        if not expression:
            return True
        if expression in removed:
            return False
        try:
            parsed = sqlglot.parse_one(expression, read="postgres")
        except sqlglot.errors.SqlglotError:
            return False
        return parsed is None or not any(col.table in removed for col in parsed.find_all(exp.Column))

    data_source_id = default if any(obj["dataSourceId"] == default for obj in kept) else kept[0]["dataSourceId"]
    filtered = {
        **ontology, "dataSourceId": data_source_id, "objects": kept, "queryScopedSources": sorted(scoped_sources),
        "relations": [r for r in ontology.get("relations", [])
                      if {r["from"], r["to"]} <= names and visible(r.get("condition"))],
        "metrics": [m for m in ontology.get("metrics", [])
                    if all(visible(expr) for expr in [m.get("grain"), m.get("expression"), *m.get("dimensions", [])])],
    }
    if "defaultFilters" in ontology:
        filtered["defaultFilters"] = [item for item in ontology["defaultFilters"] if visible(item.get("field"))]
    if not visible(ontology.get("timeField")):
        filtered.pop("timeField", None)
    pin = reference.model_copy(update={"data_source_id": data_source_id, "content_hash": "sha256:" + digest(filtered)})
    return pin, filtered
