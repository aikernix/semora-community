"""Read-only check of a pending join against the current query-visible ontology."""
from __future__ import annotations

import sqlglot
from sqlglot import exp

from .clarifications import relevant_answers
from .ontology_paths import connect_objects
from .query_table_scope import scope_table_key


def pending_gaps(run, answers):
    draft = run.requirement_draft
    if not draft:
        return []
    gaps = draft.technical_gaps or (run.query_rehearsal.technical_gaps if run.query_rehearsal else [])
    active = relevant_answers(draft.clarifications, answers)
    return [gap for gap in gaps if all(active.get(c.question_id) in c.values for c in gap.depends_on)]


def _columns(obj):
    """Map published property names and physical columns to the same key."""
    props = obj.get("properties") or []
    names = {p["name"]: p.get("column") or p["name"] for p in props}
    names.update({col: col for col in names.values() if col not in names})
    if primary := obj.get("primaryKey"):
        names.setdefault(primary, primary)
        names.setdefault("id", names[primary])
    return names


def _keys(edge, columns):
    """Read actual join predicates, not display labels, direction or SQL spelling."""
    ends = {edge.get("from"), edge.get("to")}
    if (len(ends) != 2 or not ends <= columns.keys() or not edge.get("name")
            or edge.get("evidenceStatus") == "temporary"
            or edge.get("enabled") is False or edge.get("status") in {"disabled", "pending", "rejected"}):
        return set()
    try:
        sql = edge.get("condition") or ""
        dialect = "mysql" if "`" in sql else "tsql" if "[" in sql else "postgres"
        tree = sqlglot.parse_one(sql, read=dialect).unnest()
    except (sqlglot.errors.SqlglotError, ValueError, AttributeError, TypeError, RecursionError):
        return set()
    if any(col.table not in ends or col.name not in columns[col.table] for col in tree.find_all(exp.Column)):
        return set()
    keys = set()
    pending = [tree]
    while pending:
        term = pending.pop().unnest()
        if isinstance(term, exp.And):
            pending.extend((term.this, term.expression))
            continue
        if not isinstance(term, (exp.EQ, exp.NullSafeEQ)):
            continue
        left, right = term.this.unnest(), term.expression.unnest()
        if isinstance(left, exp.Column) and isinstance(right, exp.Column) and {left.table, right.table} == ends:
            keys.add(frozenset((col.table, columns[col.table][col.name]) for col in (left, right)))
    return keys


def relations_ready(ontology, prior, gaps, plan=None):
    """Check each required group independently. Never carry prior edges into a retry."""
    objects = {o["name"]: o for o in ontology.get("objects", [])}
    expected = {row["object"]["name"]: row["object"] for row in prior.get("objects", [])}
    columns = {name: _columns(obj) for name, obj in objects.items()}
    edges = [(edge, keys) for edge in ontology.get("relations", []) if (keys := _keys(edge, columns))]
    # A gap's field_refs can include output columns, not just join keys.
    # Only structured two-field comparisons specify which keys belong together.
    required = {}
    for predicate in plan.join_filters if plan else ():
        if predicate.operator in {"eq", "null_safe_eq"} and len(predicate.field_refs) == 2:
            refs = [ref.rpartition(".") for ref in predicate.field_refs]
            ends = frozenset(owner for owner, _, field in refs)
            if len(ends) == 2:
                pair = frozenset((owner, columns.get(owner, {}).get(field, field)) for owner, _, field in refs)
                required.setdefault(ends, set()).add(pair)
    usable = [edge for edge, _ in edges]
    for gap in gaps:
        names = set(gap.objects)
        if len(names) < 2 or not names <= objects.keys():
            return False
        for name in names:
            old = expected.get(name)
            current = objects[name]
            if old:
                source = current.get("dataSourceId") or ontology.get("dataSourceId")
                if old.get("dataSourceId") and old["dataSourceId"] != source:
                    return False
                if old.get("table") and scope_table_key(old["table"]) != scope_table_key(current["table"]):
                    return False
        # A composite equality must be covered by one relationship. Two
        # competing partial edges, or a detour, cannot satisfy that contract.
        for ends, pairs in required.items():
            if ends <= names and not any(pairs <= keys for _, keys in edges):
                return False
        try:
            connect_objects(names, usable)
        except ValueError:
            return False
    return True


async def check_configuration(workflow, run, answers, current):
    from .database_routes import modeling_service
    from . import query_scope as query_policy
    from .query_table_scope import project_query_tables

    gaps = [gap for gap in pending_gaps(run, answers) if gap.kind == "relation"]
    if not gaps:
        return True
    ref, ontology = await workflow.snapshot_loader(run.domain)
    if ref.domain != run.domain or ontology.get("domain") != run.domain or ref.artifact_version == "draft":
        return False
    restricted = query_policy.restricted(run)
    if restricted and (not current or not set(query_policy.sources(ontology))
                       <= set(current.allowed_data_source_ids or [])):
        raise PermissionError("业务域数据源已变更")
    _, visible = project_query_tables(
        ref, ontology, modeling_service.repository, modeling_service.datasources.repository,
        question=run.question, protected=restricted,
    )
    prior = (run.agent_memory.get("prepared_context") or [{}])[-1].get("packet", {})
    plan = run.requirement_draft.logical_plan
    if not plan and run.query_rehearsal:
        plan = run.query_rehearsal.logical_plan
    return relations_ready(visible, prior, gaps, plan)
