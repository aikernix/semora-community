"""Direct authoring, independent review and interactive clarification."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from semora_agent.sql_prompts import DIRECT_AUTHOR, DIRECT_COVERAGE, RESULT_SUMMARY
from semora_contracts import RunStatus

from app import datasources, dictionary_context, field_value_probe
from helpers import harness


def setup_workflow(monkeypatch, *responses):
    workflow, session, execute, _ = harness(monkeypatch)
    source = datasources.datasource_service.repository.get("source")
    source.scan_result = {
        "tables": [{"id": "items", "columns": [{"name": "id"}, {"name": "amount"}]}],
        "capabilities": {"query": "verified"},
    }
    datasources.datasource_service.repository.save(source)
    model = AsyncMock(side_effect=[*responses, {"conclusion": "完成查询。"}])
    workflow.model = SimpleNamespace(configured=True, complete_json=model)
    return workflow, session, execute, model


def program():
    return {"summary": "列出金额", "steps": [{
        "name": "items_query", "purpose": "列出金额", "data_source_id": "source",
        "sql": "SELECT amount FROM items ORDER BY amount", "output_columns": ["amount"],
    }]}


def test_projection_is_reviewed_with_original_dictionary_and_observations(monkeypatch):
    def entries(source, columns, labels, *, content=False):
        assert source == "source"
        return [("items", "amount", "金额", "计量单位为元" if content else None)]

    monkeypatch.setattr(dictionary_context, "entries", entries)
    probe = AsyncMock(wraps=field_value_probe.inspect_values)
    monkeypatch.setattr(field_value_probe, "inspect_values", probe)
    wf, session, _, model = setup_workflow(monkeypatch, program(), {"decision": "pass"})
    run = asyncio.run(wf.start(session.id, "列出金额", domain="test"))
    assert run.status == RunStatus.COMPLETED, run.error
    assert run.result.rows == [[5], [20]]
    assert [call.args[-1] for call in probe.await_args_list] == ["amount"]
    assert [call.args[0] for call in model.await_args_list] == [DIRECT_AUTHOR, DIRECT_COVERAGE, RESULT_SUMMARY]
    author, review = [json.loads(call.args[1]) for call in model.await_args_list[:2]]
    assert author["raw_dictionary"] == review["raw_dictionary"]
    assert author["raw_dictionary"][0]["entries"][0]["text"] == "计量单位为元"
    assert author["materials"]["field_value_observations"][0]["values"] == [5, 20]


@pytest.mark.parametrize("review", [False, True])
def test_clarification_pauses_before_execution_and_resumes_with_answer(monkeypatch, review):
    question = "需要哪个范围的金额？"
    initial = [program(), {"decision": "clarify", "question": question}] if review else [{"need_info": question}]
    wf, session, execute, model = setup_workflow(monkeypatch, *initial, program(), {"decision": "pass"})
    monkeypatch.setattr(field_value_probe, "inspect_values", AsyncMock(side_effect=TimeoutError()))

    async def scenario():
        run = await wf.start(session.id, "列出金额", domain="test")
        assert run.status == RunStatus.CLARIFYING, run.error
        assert run.requirement_draft.clarifications[0].question == question
        assert model.await_count == len(initial)
        execute.assert_not_called()
        await wf.align(run, "test", {"business_scope": "全部金额"})
        return run

    run = asyncio.run(scenario())
    assert run.status == RunStatus.COMPLETED, run.error
    assert model.await_count == len(initial) + 3
    for call in model.await_args_list[-3:-1]:
        assert json.loads(call.args[1])["confirmed_answers"][0]["value"] == "全部金额"


def test_correction_changes_executed_sql_without_regeneration(monkeypatch):
    correction = {"decision": "correct", "edits": [{
        "step": "items_query", "sql": "SELECT amount FROM items ORDER BY amount DESC",
        "requirement_quote": "从高到低", "change_summary": "按金额降序排列",
    }]}
    wf, session, _, model = setup_workflow(monkeypatch, program(), correction)
    run = asyncio.run(wf.start(session.id, "从高到低列出金额", domain="test"))
    assert run.status == RunStatus.COMPLETED, run.error
    assert run.result.rows == [[20], [5]]
    assert model.await_count == 3


def test_permission_failure_during_probe_stops_generation(monkeypatch):
    wf, session, execute, model = setup_workflow(monkeypatch)
    monkeypatch.setattr(field_value_probe, "inspect_values", AsyncMock(side_effect=PermissionError()))
    run = asyncio.run(wf.start(session.id, "列出金额", domain="test"))
    assert run.status == RunStatus.FAILED
    execute.assert_not_called()
    model.assert_not_called()


def test_repair_keeps_dictionary_and_revalidates(monkeypatch):
    from app.executor_errors import ExecutorOperationError
    from semora_agent.sql_prompts import REPAIR

    repair = {"sql": "SELECT amount AS amount FROM items ORDER BY amount",
              "parameters": {}, "change_summary": "保留金额列名称"}
    wf, session, execute, model = setup_workflow(monkeypatch, program(), {"decision": "pass"}, repair)
    monkeypatch.setattr(field_value_probe, "inspect_values", AsyncMock(side_effect=TimeoutError()))
    query = execute.side_effect

    async def fail_once(*args):
        if execute.await_count == 1:
            raise ExecutorOperationError("schema", "42883", {"message": "function not found"})
        return await query(*args)

    execute.side_effect = fail_once
    run = asyncio.run(wf.start(session.id, "列出金额", domain="test"))
    assert run.status == RunStatus.COMPLETED, run.error
    assert execute.await_count == 2
    assert [call.args[0] for call in model.await_args_list] == [DIRECT_AUTHOR, DIRECT_COVERAGE, REPAIR, RESULT_SUMMARY]
    assert "raw_dictionary" in json.loads(model.await_args_list[2].args[1])
