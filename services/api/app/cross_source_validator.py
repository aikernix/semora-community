"""Diagnose cross-source mistakes before source-specific SQL validation.

Only the query-visible catalog is used. Unknown tables, syntax, and permission
checks remain with the existing validators. No SQL is rewritten here.
"""
from collections import defaultdict

from pydantic import ValidationError
from semora_contracts import SQLProgramStep
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import traverse_scope

from .query_relation_readiness import _keys
from .query_table_scope import scope_table_key
from .sql_dialect import parse_query
from .sql_errors import SQLIssue


def _reject(step, reason):
    raise SQLIssue(f"步骤 {step.name}（{step.data_source_id or 'local'}）：{reason}",
                   step=step.name, stage="cross_source")


def _table(table):
    return tuple(part.name.casefold() for part in table.parts)


def _catalog(objects):
    tables = defaultdict(dict)
    for obj in objects:
        try:
            key = tuple(p.casefold() for p in scope_table_key(obj["table"]))
        except (SqlglotError, ValueError):
            continue
        tables[key][obj["dataSourceId"]] = obj["name"]
    return tables


def _key_options(objects, relations, source, target):
    # Treat equalities *within* each source as possible names for an endpoint.
    # Keep different cross-source relationships and composite tuples separate.
    columns, owners = {}, {}
    for obj in objects:
        fields = {p["name"]: p.get("column") or p["name"] for p in obj.get("properties", [])}
        fields.update({v: v for v in fields.values() if v not in fields})
        columns[obj["name"]] = fields
        owners[obj["name"]] = obj["dataSourceId"]
    graph = defaultdict(set)
    options = []
    for edge in relations:
        ends = {owners.get(edge.get(k)) for k in ("from", "to")}
        if not ends <= {source, target}:
            continue
        if len(ends) == 2 and edge.get("evidenceStatus") == "temporary":
            return []  # A query-specific comparison may allow an alternate key.
        pairs = _keys(edge, columns)
        if not pairs:
            continue
        if len(ends) == 2:
            options.append(pairs)
        else:
            for a, b in pairs:
                graph[a].add(b)
                graph[b].add(a)

    def equivalents(key):
        seen, pending = {key}, [key]
        while pending:
            for other in graph[pending.pop()] - seen:
                seen.add(other)
                pending.append(other)
        return {(name, field.casefold()) for name, field in seen}

    return [[(equivalents(a), equivalents(b)) for a, b in pairs] for pairs in options]


def _column(scope, field, source, tables):
    # Only claim a mismatch when both operands resolve to physical columns.
    if not isinstance(field, exp.Column):
        return None
    matches = [node for alias, (_, node) in scope.selected_sources.items()
               if not field.table or alias.casefold() == field.table.casefold()]
    if len(matches) != 1 or not isinstance(matches[0], exp.Table):
        return None
    obj = tables.get(_table(matches[0]), {}).get(source)
    return (obj, field.name.casefold()) if obj else None


def _projection(scopes, step, tables):
    scope = scopes[-1]
    if not isinstance(scope.expression, exp.Select):
        return {}
    return {p.alias_or_name: _column(scope, p.unalias(), step.data_source_id, tables)
            for p in scope.expression.expressions if p.alias_or_name}


def _check_key_order(step, binding, fields, scope, previous, tables, options):
    if not options:
        return
    left = [previous.get(name) for name in binding.source_columns]
    right = [_column(scope, field, step.data_source_id, tables) for field in fields]
    if not all(left + right):
        return
    actual = list(zip(left, right))
    for option in options:
        remaining = list(option)
        for x, y in actual:
            match = next(((a, b) for a, b in remaining
                          if (x in a and y in b) or (x in b and y in a)), None)
            if match is None:
                break
            remaining.remove(match)
        else:
            if not remaining:
                return
    _reject(step, f"来自 {binding.source_step} 的 {binding.source_columns} 与目标列 "
            f"{[f.sql() for f in fields]} 不符合可用关联键，请核对完整键及顺序")


def _check_inputs(step, scopes, previous, projections, tables, options):
    bindings = {}
    for b in step.inputs:
        if b.source_step not in previous:
            _reject(step, f"inputs 引用了未在前序定义的步骤 {b.source_step}")
        parent = previous[b.source_step]
        if not set(b.source_columns) <= set(parent.output_columns):
            _reject(step, f"{parent.name} 未输出所需列 {b.source_columns}，可用列为 {parent.output_columns}")
        if b.parameter in bindings or b.parameter in step.parameters:
            _reject(step, f"动态参数 {b.parameter} 重复或与静态参数冲突")
        bindings[b.parameter] = b

    used = set()
    bound_nodes = set()
    for scope in scopes:
        for node in scope.walk():
            if isinstance(node, exp.Anonymous) and node.name.upper() == "SEMORA_KEYS_MATCH":
                args = node.expressions
                if len(args) < 2 or not isinstance(args[0], exp.Placeholder):
                    _reject(step, "键集函数需要 :参数 和目标列")
                name, fields = args[0].this, args[1:]
                if name not in bindings or not all(isinstance(f, exp.Column) for f in fields):
                    _reject(step, f"键集 {name} 必须对应 inputs 和真实目标列")
            elif (isinstance(node, exp.In) and len(node.expressions) == 1
                  and isinstance(node.expressions[0], exp.Placeholder)
                  and node.expressions[0].this in bindings):
                name = node.expressions[0].this
                fields = node.this.expressions if isinstance(node.this, exp.Tuple) else [node.this]
            else:
                continue
            bound_nodes.add(id(node.expressions[0]))
            used.add(name)
            binding = bindings[name]
            if len(fields) != len(binding.source_columns):
                _reject(step, f"键集 {name} 的目标列数量与前置输出不一致")
            parent = previous[binding.source_step]
            if parent.engine == "source" and parent.data_source_id != step.data_source_id:
                _check_key_order(step, binding, fields, scope, projections[parent.name], tables,
                                 options(parent.data_source_id, step.data_source_id))
    for placeholder in scopes[-1].expression.find_all(exp.Placeholder):
        if placeholder.this in bindings and id(placeholder) not in bound_nodes:
            _reject(step, f"动态参数 {placeholder.this} 只能用于键集条件")
    if missing := bindings.keys() - used:
        _reject(step, f"未通过键集条件使用前步数据 {sorted(missing)}，禁止以固定参数代替")


def validate_cross_source(program, payload):
    # Validate steps individually so a bad reference can be diagnosed before
    # SQLProgram's ordered_dependencies rejects the entire model response.
    if isinstance(program, dict):
        rows = program.get("steps")
        if not isinstance(rows, list) or not 1 <= len(rows) <= 8:
            return
        try:
            steps = [SQLProgramStep.model_validate(row) for row in rows]
        except ValidationError:
            return  # Standard format repair.
    else:
        steps = program.steps

    dialects = {s["id"]: s.get("dialect") or "postgres" for s in payload["data_sources"]}
    sources = {s.data_source_id for s in steps if s.engine == "source"}
    if not sources or not sources <= dialects.keys() or len({s.name for s in steps}) != len(steps):
        return
    packet = payload.get("materials", {})
    objects = [r["object"] for r in packet.get("objects", [])
               if r["object"].get("dataSourceId") in dialects and r["object"].get("table")]
    tables = _catalog(objects)
    previous, projections, dependencies, paths = {}, {}, {}, {}

    def options(source, target):
        if (source, target) not in paths:
            paths[source, target] = _key_options(objects, packet.get("relations", []), source, target)
        return paths[source, target]

    for step in steps:
        local = step.engine == "local"
        source = step.data_source_id
        dialect = "duckdb" if local else dialects[source]
        try:
            scopes = traverse_scope(parse_query(step.sql, dialect))
            refs = [_table(t) for sc in scopes for _, t in sc.selected_sources.values()
                    if isinstance(t, exp.Table) and isinstance(t.this, exp.Identifier)]
        except (SqlglotError, SQLIssue, ValueError):
            return  # Leave syntax and ambiguous aliases to normal validation.
        if not scopes:
            return
        deps = {b.source_step for b in step.inputs}
        for ref in refs:
            owners = tables.get(ref, {})
            prior = next((s for s in previous.values() if (s.name.casefold(),) == ref), None)
            if local:
                if prior:
                    deps.add(prior.name)
                elif owners and len(sources) > 1:
                    _reject(step, f"local 不能读取物理表 {'.'.join(ref)}，只能读取前置结果")
            elif source not in owners:
                if owners:
                    _reject(step, f"表 {'.'.join(ref)} 属于其他数据源 {sorted(owners)}，请拆分为独立步骤")
                if prior and prior.data_source_id != source and len(sources) > 1:
                    _reject(step, f"{prior.name} 是前置结果，不能作物理表，请用 inputs 传递键或用 local 合并")
        if len(sources) > 1 and not local:
            _check_inputs(step, scopes, previous, projections, tables, options)
            projections[step.name] = _projection(scopes, step, tables)
        previous[step.name] = step
        dependencies[step.name] = deps
    if len(sources) > 1:
        # The executor returns only the final step. An entire source absent
        # from its transitive dependencies cannot affect the result.
        needed = {steps[-1].name}
        for step in reversed(steps):
            if step.name in needed:
                needed.update(dependencies[step.name])
        if missing := sources - {s.data_source_id for s in steps if s.name in needed}:
            _reject(steps[-1], f"最终结果未使用数据源 {sorted(missing)} 的前置结果，请检查跨源依赖")
