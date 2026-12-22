"""First-stage metric contracts, before SQL authoring."""

import asyncio
import json

from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import create_model

from app.control_state import restore_run, run_payload
from app.query_alignment import (
    align_metric_outputs,
    normalize_plan_refs,
    recover_plan,
    validate_logical_refs,
)
from app.sql_authoring import Understanding
from app.sql_model_context import sql_model_payload
from helpers import query_model_calls
from semora_agent.runtime import AgentSubmission
from semora_agent.sql_prompts import AUTHOR, COVERAGE
from semora_contracts import LogicalQueryPlan
from test_sql_model_context import material
from test_sql_native import native_harness


def test_metric_sources_and_output_lists_are_not_truncated():
    schema = create_model("Submission", __base__=AgentSubmission, payload=(Understanding, ...))
    tool = convert_to_openai_tool(schema)["function"]["parameters"]
    plan_schema = tool["properties"]["payload"]["properties"]["logical_plan"]
    if "anyOf" in plan_schema:
        plan_schema = next(item for item in plan_schema["anyOf"] if "properties" in item)
    fields = plan_schema["properties"]
    assert "maxItems" not in fields["metrics"]["items"]["properties"]["field_refs"]
    assert "maxItems" not in fields["output_refs"]
    refs = [f"item.part{i}" for i in range(48)]
    report = Understanding(summary="明细和合计", logical_plan={
        "output_refs": refs,
        "metrics": [{"id": "total", "label": "合计", "operation": "sum", "field_refs": refs}],
    })
    align_metric_outputs(report)
    restored = Understanding.model_validate_json(report.model_dump_json()).logical_plan
    assert restored.metrics[0].field_refs == refs
    assert restored.output_refs == [*refs, "total"]


def test_outputs_keep_order_hide_helpers_and_do_not_rewrite_history():
    plan = LogicalQueryPlan(
        output_refs=["obj_a.key_internal", "rank_key", "value", "value"],
        metrics=[
            {"id": "value", "label": "数量", "operation": "count"},
            {"id": "rank_key", "label": "排序权重", "operation": "sum", "is_output": False},
            {"id": "overall", "label": "全量", "operation": "count", "calculation_grain": "global"},
        ],
        sort=[{"target_ref": "rank_key", "direction": "desc"}],
    )
    original = plan.model_dump()
    report = Understanding(summary="全量与分组", logical_plan=original,
                           requirements={"output_fields": ["名称", "排序权重", "数量"]})
    assert report.logical_plan.output_refs == original["output_refs"]
    for _ in range(2):
        align_metric_outputs(report)
        assert report.logical_plan.output_refs == ["obj_a.key_internal", "value", "overall"]
        assert report.requirements.output_fields == ["名称", "数量", "全量"]
        assert report.logical_plan.sort == plan.sort
        assert report.logical_plan.metrics == plan.metrics


def test_requested_metric_wins_only_on_a_unique_label_match():
    names = ["合计", "合计占比", "均值", "均值"]
    report = Understanding(
        summary="跨粒度统计",
        requirements={"metrics": [" 合计 ", "均值", "比率"]},
        logical_plan={"metrics": [
            {"id": f"m{i}", "label": name, "operation": "derived", "is_output": False}
            for i, name in enumerate(names)
        ]},
    )
    align_metric_outputs(report)
    assert [m.is_output for m in report.logical_plan.metrics] == [True, False, False, False]
    assert report.logical_plan.output_refs == ["m0"]
    assert report.requirements.output_fields == ["合计"]
    assert report.requirements.metrics == [" 合计 ", "均值", "比率"]


def test_grain_uses_catalog_references_and_scope_remains_business_text():
    packet = material()
    plan = LogicalQueryPlan(metrics=[{
        "id": "n", "label": "数量", "operation": "count", "calculation_grain": "group",
        "grain_refs": ["records.KEY", "missing.key"], "field_refs": ["records.KIND"],
        "scope": "仅统计选中对象的全部记录",
    }])
    normalize_plan_refs(plan, packet)
    assert validate_logical_refs(plan, packet) == ["未知属性引用：missing.key"]
    recovered = recover_plan(plan, packet)
    assert validate_logical_refs(recovered, packet) == []
    physical = sql_model_payload({"logical_plan": recovered.model_dump(), "materials": packet})
    metric = physical["logical_plan"]["metrics"][0]
    assert metric["grain_refs"] == [{"dataSourceId": "s1", "table": "app.records", "column": "KEY"}]
    assert metric["field_refs"][0]["column"] == "KIND"
    assert metric["scope"] == plan.metrics[0].scope


def test_mixed_grain_draft_reaches_author_without_extra_model_calls(monkeypatch):
    program = {"summary": "每组和整体", "steps": [{
        "name": "q", "purpose": "每组和整体", "data_source_id": "source",
        "sql": "SELECT id, SUM(amount) AS subtotal, (SELECT COUNT(*) FROM items) AS n "
               "FROM items GROUP BY id ORDER BY id",
        "output_columns": ["id", "subtotal", "n"],
    }]}
    w, session, _, _, model, runner = native_harness(monkeypatch, program=program)
    model.complete_json.side_effect = [program, {"edits": []}, {"conclusion": "完成"}]
    report = runner.return_value[0]
    report["requirements"] = {"output_fields": ["编号", "小计"]}
    report["logical_plan"] = {
        "output_refs": ["item.id", "subtotal"], "grain_refs": ["item.id"],
        "metrics": [
            {"id": "subtotal", "label": "小计", "operation": "sum", "field_refs": ["item.amount"],
             "calculation_grain": "group", "grain_refs": ["item.id"], "scope": "同一编号"},
            {"id": "n", "label": "总数", "operation": "count", "calculation_grain": "global",
             "scope": "全部记录"},
        ],
    }
    run = asyncio.run(w.start(session.id, "按编号合计并返回整体记录数", domain="test"))
    assert run.status.value == "completed", run.error
    assert runner.await_count == 1
    calls = query_model_calls(model)
    assert [c.args[0] for c in calls] == [AUTHOR, COVERAGE]
    request = json.loads(calls[0].args[1])["request"]
    assert request["output_fields"] == ["编号", "小计", "总数"]
    assert request["logical_plan"]["output_refs"][-2:] == ["subtotal", "n"]
    assert request["logical_plan"]["metrics"][0]["grain_refs"][0]["column"] == "id"
    restored = restore_run(run_payload(run))
    assert restored.requirement.logical_plan.metrics[1].scope == "全部记录"
    assert restored.requirement.logical_plan.output_refs == ["item.id", "subtotal", "n"]
