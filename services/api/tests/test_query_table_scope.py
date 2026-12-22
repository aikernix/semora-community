from types import SimpleNamespace

import pytest
from semora_contracts import OntologySnapshotRef, SQLProgramStep

from app.datasource_modeling import ModelingRepository
from app.query_table_scope import QueryTableOutOfScope, keep_pinned_scope, project_query_tables
from app.sql_dialect import SQLIssue, compile_step


def test_query_pins_scope_for_catalog_joins_and_subsequent_refresh():
    repo = ModelingRepository(dsn="")
    repo.set_relationship_scope("a", ["public.kept"])
    tables = [
        {"id": f"public.{name}", "schema": "public", "name": name}
        for name in ("kept", "excluded")
    ]
    sources = {"a": SimpleNamespace(scan_result={"tables": tables})}
    snapshot = OntologySnapshotRef(domain="demo", version="1", content_hash="original", artifact_version="1",
                                   data_source_id="a")
    base = {
        "dataSourceId": "a",
        "objects": [
            {"name": "allowed", "table": "public.kept", "dataSourceId": "a"},
            {"name": "blocked", "table": "public.excluded", "dataSourceId": "a"},
            {"name": "other_source", "table": "public.excluded", "dataSourceId": "b"},
        ],
        "relations": [
            {"name": "keep_edge", "from": "allowed", "to": "other_source"},
            {"name": "hide_edge", "from": "allowed", "to": "blocked"},
        ],
        "metrics": [
            {"name": "kept", "grain": "allowed", "expression": "count(allowed.id)"},
            {"name": "excluded", "grain": "allowed", "expression": "count(blocked.id)"},
        ],
        "defaultFilters": [{"field": "allowed.id"}, {"field": "blocked.id"}],
        "timeField": "blocked.created_at",
    }

    ref, visible = project_query_tables(snapshot, base, repo, sources)
    assert ref.content_hash != snapshot.content_hash
    assert [o["name"] for o in visible["objects"]] == ["allowed", "other_source"]
    assert [r["name"] for r in visible["relations"]] == ["keep_edge"]
    assert [m["name"] for m in visible["metrics"]] == ["kept"]
    assert visible["defaultFilters"] == [{"field": "allowed.id"}]
    assert "timeField" not in visible
    assert len(base["objects"]) == 3 and len(base["relations"]) == 2

    with pytest.raises(QueryTableOutOfScope, match="public.excluded 不在数据源的选表范围内"):
        project_query_tables(snapshot, {**base, "objects": base["objects"][:2]}, repo, sources,
                             question='只查询 public."excluded" 的记录')

    repo.set_relationship_scope("a", None)
    assert project_query_tables(snapshot, base, repo, sources) == (snapshot, base)
    assert keep_pinned_scope(snapshot, base, visible) == (ref, visible)


def test_query_compiler_rejects_excluded_tables_even_with_case_collision_and_ctes(monkeypatch):
    from app.datasources import DataSourceRecord, DataSourceRepository, datasource_service
    repo = DataSourceRepository()
    repo.save(DataSourceRecord('source', 'Source', 'postgresql', 'TEST_SOURCE'))
    monkeypatch.setattr(datasource_service, "repository", repo)
    ontology = {
        "dataSourceId": "source",
        "queryScopedSources": ["source"],
        "objects": [{"name": "kept", "table": "public.Report", "dataSourceId": "source",
                     "properties": [{"name": "id", "column": "id"}]}],
    }
    step = SQLProgramStep(name="one", purpose="读取记录", engine="source", data_source_id="source",
                          dialect="postgres", sql='SELECT id FROM public."Report"', output_columns=["id"])
    assert 'public."Report"' in compile_step(step, ontology).physical_sql
    for sql in ('SELECT id FROM public.report', 'SELECT id FROM public.excluded',
                'WITH r AS (SELECT id FROM public."report") SELECT id FROM r'):
        with pytest.raises(SQLIssue, match="范围外的表"):
            compile_step(step.model_copy(update={"sql": sql}), ontology)
