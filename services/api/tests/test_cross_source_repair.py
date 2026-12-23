"""Regression coverage for triage, retry budget and namespace isolation."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from semora_agent.sql_prompts import DIRECT_AUTHOR
from semora_contracts import QueryRun, SQLProgram

from app import sql_authoring, sql_dialect
from app.cross_source_repair import EDIT_RULES, RULES
from app.cross_source_validator import validate_cross_source
from app.sql_errors import SQLIssue


def obj(name, source, table, *cols):
    return {"object": {"name": name, "dataSourceId": source, "table": table,
                       "properties": [{"name": c, "column": c} for c in cols]}}


@pytest.fixture
def payload():
    return {
        "request": "按目的地统计有预约的旅客人数",
        "materials": {
            "objects": [obj("a", "one", "svc.booking", "person", "slot"),
                        obj("b", "two", "fleet.people", "pid", "city"),
                        obj("c", "two", "fleet.tickets", "owner")],
            "relations": [
                {"name": "match", "from": "a", "to": "b", "condition": "a.person = b.pid"},
                {"name": "link", "from": "b", "to": "c", "condition": "b.pid = c.owner"},
            ],
        },
        "data_sources": [{"id": "one", "dialect": "postgres"}, {"id": "two", "dialect": "postgres"}],
    }


def plan():
    return {"summary": "统计人数", "steps": [
        {"name": "eligible", "purpose": "查询有预约的旅客", "data_source_id": "one",
         "sql": "SELECT DISTINCT person AS k FROM svc.booking", "output_columns": ["k"]},
        {"name": "counts", "purpose": "按目的地统计", "data_source_id": "two",
         "sql": "SELECT p.city FROM fleet.people p WHERE SEMORA_KEYS_MATCH(:ids, p.pid)",
         "output_columns": ["city"],
         "inputs": [{"source_step": "eligible", "source_columns": ["k"], "parameter": "ids"}]},
    ]}


@pytest.mark.parametrize("change", [
    {"sql": "SELECT city FROM fleet.people JOIN eligible ON pid=k"},
    {"sql": "SELECT city FROM fleet.people WHERE pid IN (SELECT person FROM svc.booking)"},
    {"sql": "SELECT city FROM fleet.people WHERE SEMORA_KEYS_MATCH(:ids, city)"},
    {"sql": "SELECT city FROM fleet.people WHERE pid IN (:wrong)"},
    {"sql": "SELECT city FROM fleet.people WHERE SEMORA_KEYS_MATCH(:missing,pid)"},
    {"sql": "SELECT city FROM fleet.people WHERE pid IN (SELECT * FROM (VALUES (:fake)) v(k))",
     "parameters": {"fake": 0}, "inputs": []},
    {"inputs": [{"source_step": "future", "source_columns": ["k"], "parameter": "ids"}]},
    {"inputs": [{"source_step": "eligible", "source_columns": ["slot"], "parameter": "ids"}]},
    {"parameters": {"ids": 0}},
])
def test_cross_source_diagnostic(payload, change):
    p = plan()
    p["steps"][1].update(change)
    with pytest.raises(SQLIssue) as exc:
        validate_cross_source(p, payload)
    assert exc.value.stage == "cross_source"


def test_composite_and_transitive_keys(payload):
    p = plan()
    validate_cross_source(p, payload)
    p["steps"][1]["sql"] = "SELECT owner FROM fleet.tickets WHERE owner IN (:ids)"
    validate_cross_source(p, payload)
    p = plan()
    payload["materials"]["relations"][0]["condition"] += " AND a.slot = b.city"
    with pytest.raises(SQLIssue, match="完整键"):
        validate_cross_source(p, payload)
    p["steps"][0].update(sql="SELECT person AS k, slot FROM svc.booking", output_columns=["k", "slot"])
    p["steps"][1]["inputs"][0]["source_columns"].append("slot")
    p["steps"][1]["sql"] = "SELECT city FROM fleet.people WHERE SEMORA_KEYS_MATCH(:ids,pid,city)"
    validate_cross_source(p, payload)
    p["steps"][1]["sql"] = "SELECT city FROM fleet.people WHERE SEMORA_KEYS_MATCH(:ids,city,pid)"
    with pytest.raises(SQLIssue, match="完整键"):
        validate_cross_source(p, payload)


def test_scopes_and_local_merge(payload):
    p = plan()
    p["steps"][1].update(sql="WITH eligible AS (SELECT pid FROM fleet.people) SELECT pid FROM eligible",
                         output_columns=["pid"], inputs=[])
    p["steps"].append({"engine": "local", "name": "merged", "purpose": "合并",
                       "sql": "SELECT k FROM eligible JOIN counts ON k=pid", "output_columns": ["k"]})
    validate_cross_source(p, payload)
    p["steps"][2]["sql"] = "SELECT k FROM eligible JOIN fleet.people ON k=pid"
    with pytest.raises(SQLIssue, match="local"):
        validate_cross_source(p, payload)


@pytest.fixture
def invoke(monkeypatch, payload):
    monkeypatch.setattr(sql_dialect, "dialect_for", lambda _: "postgres")
    run = QueryRun(session_id="s", question=payload["request"])
    run.agent_memory["prepared_context"] = [{"packet": payload["materials"]}]
    model = AsyncMock()
    workflow = SimpleNamespace(model=SimpleNamespace(complete_json=model))

    def call(*responses):
        model.side_effect = list(responses)
        return asyncio.run(sql_authoring.structured(workflow, run, DIRECT_AUTHOR, payload, SQLProgram))
    return call, model, run


def test_each_cross_source_failure_uses_specialist_across_calls(invoke):
    call, model, run = invoke
    bad, worse = plan(), plan()
    bad["steps"][1]["sql"] = "SELECT city FROM fleet.people JOIN eligible ON pid=k"
    worse["steps"][1]["inputs"][0]["source_step"] = "missing"
    fixed = call(bad, worse, plan())
    assert len(fixed.steps) == 2
    assert [c.args[0] for c in model.await_args_list] == [DIRECT_AUTHOR] + [DIRECT_AUTHOR + RULES] * 2
    request = json.loads(model.await_args_list[1].args[1])
    assert "eligible" in request["contract_error"] and request["invalid_response"] == bad
    request = json.loads(model.await_args_list[2].args[1])
    assert "missing" in request["contract_error"] and request["invalid_response"] == worse
    assert run.agent_memory["sql_repair_count"] == [{"attempts": 2}]
    call(bad, plan())
    assert model.await_args_list[-1].args[0] == DIRECT_AUTHOR + RULES
    assert run.agent_memory["cross_source_repair"] == [{"attempt": i} for i in (1, 2, 3)]
    assert run.agent_memory["sql_repair_count"] == [{"attempts": 3}]


@pytest.mark.parametrize("ordinary_second", [False, True])
def test_latest_failure_selects_prompt_and_fourth_repair_is_blocked(invoke, ordinary_second):
    call, model, run = invoke
    first, second, third, fourth = (plan() for _ in range(4))
    first["steps"][1]["inputs"][0]["source_step"] = "missing"
    if ordinary_second:
        second["steps"][0]["sql"] = "SELECT person AS k FROM unknown_table"
    else:
        second["steps"][1]["sql"] = "SELECT city FROM fleet.people JOIN eligible ON pid=k"
    third["steps"][1]["inputs"][0]["source_columns"] = ["wrong"]
    fourth["steps"][1]["parameters"] = {"ids": 0}
    with pytest.raises(ValueError, match="SQL 经3轮"):
        call(first, second, third, fourth, plan())
    special = DIRECT_AUTHOR + RULES
    assert [c.args[0] for c in model.await_args_list] == [
        DIRECT_AUTHOR, special, DIRECT_AUTHOR if ordinary_second else special, special,
    ]
    assert run.agent_memory["sql_repair_count"] == [{"attempts": 3}]
    assert [r["attempt"] for r in run.agent_memory["cross_source_repair"]] == (
        [1, 3] if ordinary_second else [1, 2, 3]
    )


def test_cross_source_review_retry_keeps_edit_contract(invoke, payload):
    _, model, run = invoke
    workflow = SimpleNamespace(model=SimpleNamespace(complete_json=model))
    payload["program_steps"] = plan()["steps"]
    bad = {"step": "counts", "sql": "SELECT city FROM fleet.people JOIN eligible ON pid=k",
           "requirement_quote": "目的地", "change_summary": "核对目的地"}
    model.side_effect = [{"edits": [bad]}, {"edits": []}]
    review = asyncio.run(sql_authoring.structured(
        workflow, run, "review", payload, sql_authoring.CoverageReview
    ))
    assert not review.edits
    assert [c.args[0] for c in model.await_args_list] == ["review", "review" + EDIT_RULES]
    assert run.agent_memory["cross_source_repair"] == [{"attempt": 1}]


def test_valid_or_single_source_never_specializes(invoke, payload, monkeypatch):
    call, model, run = invoke
    call(plan())
    single = plan()
    single["steps"].pop()
    call(single)
    payload["data_sources"].pop()
    monkeypatch.setattr("app.cross_source_validator.validate_cross_source",
                        lambda *_: pytest.fail("single source ran preflight"))
    call(single)
    assert [c.args[0] for c in model.await_args_list] == [DIRECT_AUTHOR] * 3
    assert "cross_source_repair" not in run.agent_memory


def test_unknown_table_stays_on_normal_correction(invoke):
    call, model, _ = invoke
    single = plan()
    single["steps"].pop()
    bad = plan()
    bad["steps"] = [{**single["steps"][0], "sql": "SELECT person AS k FROM unknown_table"}]
    call(bad, single)
    assert [c.args[0] for c in model.await_args_list] == [DIRECT_AUTHOR] * 2


def test_foreign_table_in_one_statement_and_repeat_guard(invoke):
    call, model, _ = invoke
    bad = plan()
    bad["steps"].pop()
    bad["steps"][0]["sql"] = "SELECT person AS k FROM svc.booking JOIN fleet.people ON pid=person"
    with pytest.raises(ValueError, match="重复提交"):
        call(bad, bad)
    assert [c.args[0] for c in model.await_args_list] == [DIRECT_AUTHOR, DIRECT_AUTHOR + RULES]
