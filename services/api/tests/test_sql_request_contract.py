import asyncio
import json
from copy import deepcopy

from semora_contracts import RequirementDraft, ConfirmedFact
from app import sql_authoring
from app.executor_errors import ExecutorOperationError
from helpers import query_model_calls
from test_sql_native import native_harness


def test_sql_request_includes_complete_rules_but_not_pending_questions(monkeypatch):
    answers = [{"field": "range", "value": "all", "label": "All records"}]
    monkeypatch.setattr(sql_authoring, "context", lambda *args: {
        "request": args[-1], "confirmed_answers": deepcopy(answers), "materials": {},
    })
    draft = RequirementDraft(
        summary="Summarize all records of selected entities",
        analysis_steps=["Select the latest entities", "Then check their complete history"],
        subject="Entity", time_semantics="Current period", grain="One row per entity",
        data_scope={"region": "selected"}, output_fields=["count"],
        aggregation_rules=["Count every entity once"], ordering=["Latest first"],
        assumptions=["No additional state restriction"],
    )
    before = draft.model_dump(mode="json")
    payload = sql_authoring.sql_context(None, None, "Original user text", draft)
    assert payload["original_request"] == "Original user text"
    for key in ("summary", "analysis_steps", "subject", "time_semantics", "grain",
                "data_scope", "output_fields", "aggregation_rules", "ordering", "assumptions"):
        assert payload["request"][key] == before[key]
    assert payload["confirmed_answers"] == answers
    assert not {"clarifications", "technical_gaps", "confidence", "status", "evidence"} & payload["request"].keys()
    assert draft.model_dump(mode="json") == before


def test_repair_reuses_author_contract_and_user_supplements(monkeypatch):
    w, session, _, estimate, model, _ = native_harness(monkeypatch)
    program = deepcopy(model.complete_json.return_value)
    model.complete_json.side_effect = [program, {
        "sql": "SELECT id+0 AS id FROM items", "parameters": {},
        "change_summary": "Correct the expression without changing the requested scope",
    }]
    estimate.side_effect = [ExecutorOperationError("syntax", 1064), {"estimated_rows": 2}]
    run = asyncio.run(w.start(session.id, "List all identifiers", domain="test"))
    assert run.status.value == "completed", run.error
    calls = query_model_calls(model)
    author = json.loads(calls[0].args[1])
    repair = json.loads(calls[1].args[1])
    assert isinstance(author["request"], dict)
    assert repair["request"] == author["request"]
    assert repair["original_request"] == author["original_request"]
    assert repair["confirmed_answers"] == author["confirmed_answers"]
    from app.sql_input_compaction import compact_sql_input
    saved=run.agent_memory["sql_request_context"][-1]["requirement_contract"]
    assert compact_sql_input({'request':saved})['request']==author['request']
    assert 'analysis_steps' in saved and 'analysis_steps' not in author['request']


def test_user_free_text_and_selected_option_meaning_are_in_sql_contract_context(monkeypatch):
    from helpers import harness
    from semora_contracts import QueryRun
    w, session, _, _ = harness(monkeypatch)
    run = QueryRun(session_id=session.id, domain="test", question="Summarize records")
    run.user_answers = [ConfirmedFact(question_id="q1", field="scope", value="Use all records, including unmatched ones", label="Free text")]
    payload = sql_authoring.sql_context(w, run, run.question, RequirementDraft(summary="Summarize records"))
    assert payload["confirmed_answers"][0]["value"] == "Use all records, including unmatched ones"
    assert payload["request"]["summary"] == "Summarize records"


def test_understanding_rules_reach_author_and_survive_persistence(monkeypatch):
    from app.control_state import run_payload, restore_run
    w, session, _, _, model, runner = native_harness(monkeypatch)
    rules = {
        "subject": "Requested entities", "time_semantics": "Current period",
        "grain": "One row per entity", "data_scope": {"range": "all"},
        "output_fields": ["Entity identifier"], "metrics": ["Entity count"],
        "dimensions": ["Entity"], "filters": ["Use the requested period"],
        "aggregation_rules": ["Count each entity once"], "ordering": ["Identifier ascending"],
        "sequence": ["Select entities", "Then return identifiers"],
        "assumptions": ["No additional state restriction"],
    }
    runner.return_value = ({"summary": "List requested identifiers", "target_state": "known",
                            "skeleton": ["Return each entity once"], "requirements": rules}, [])
    run = asyncio.run(w.start(session.id, "List identifiers", domain="test"))
    assert run.status.value == "completed", run.error
    author = json.loads(query_model_calls(model)[0].args[1])
    for key, value in rules.items():
        assert author["request"][key] == value
    restored = restore_run(run_payload(run))
    assert restored.requirement.aggregation_rules == rules["aggregation_rules"]
    assert restored.requirement.sequence == rules["sequence"]
    from app.sql_input_compaction import compact_sql_input
    saved=restored.agent_memory["sql_request_context"][-1]["requirement_contract"]
    assert compact_sql_input({'request':saved})['request']==author['request']


def test_legacy_or_null_business_rules_do_not_break_old_understanding():
    from semora_contracts import QueryUnderstanding
    for value in ({}, {"requirements": None}, {"requirements": {"filters": None, "subject": None, "data_scope": None}}):
        report = QueryUnderstanding.model_validate({"summary": "List records", "target_state": "known", **value})
        assert report.requirements.filters == []
        assert report.requirements.subject == ""
        assert report.requirements.data_scope == {}


def test_confirmed_formula_supersedes_rehearsal_in_author_review_repair_and_history(monkeypatch):
    from app.control_state import restore_run, run_payload
    from semora_agent.sql_prompts import AUTHOR_CONFIRMED, COVERAGE, REPAIR
    from test_requirement_alignment import question

    choice = question("range")
    choice["options"][0]["description"] = "Every record, even outside the suggested range"
    w, session, _, estimate, model, runner = native_harness(monkeypatch, questions=[choice])
    earlier = "Tentative range"
    runner.return_value[0].update(
        summary=earlier, skeleton=[earlier],
        requirements={"filters": [earlier], "assumptions": [earlier], "sequence": [earlier]},
        logical_plan={
            "metrics": [{"id": "total", "label": "Total", "operation": "sum",
                         "scope": earlier, "field_refs": ["item.id"], "calculation_grain": "global"}],
            "output_refs": ["total"],
        },
    )
    model.complete_json.side_effect = [
        {"summary": "All records", "steps": [{
            "name": "q", "purpose": "Total across all records", "data_source_id": "source",
            "sql": "SELECT SUM(amount) AS total FROM items", "output_columns": ["total"],
            "metric_sources": {"total": ["items.amount"]},
        }]},
        {"edits": []},
        {"sql": "SELECT SUM(items.amount) AS total FROM items", "change_summary": "Qualify source"},
        {"conclusion": "Total is 25"},
    ]
    estimate.side_effect = [ExecutorOperationError("syntax", 1064), {"estimated_rows": 1}]

    async def scenario():
        run = await w.start(session.id, "Calculate total", domain="test")
        assert run.status.value == "clarifying"
        assert not query_model_calls(model)
        await w.align(run, "user", {"range": "all"})
        return restore_run(run_payload(run))

    run = asyncio.run(scenario())
    assert run.status.value == "completed", run.error
    assert run.result.rows == [[25]]
    assert runner.await_count == 1
    calls = query_model_calls(model)
    assert [call.args[0] for call in calls] == [AUTHOR_CONFIRMED, COVERAGE, REPAIR]
    author, review, repair = [json.loads(c.args[1]) for c in calls]
    for request in (author, review, repair):
        assert request["request"] == "Calculate total"
        fact = request["confirmed_answers"][0]
        assert fact["label"] == "All items" and fact["clarification_question"] == choice["question"]
        assert fact["selected_option_description"] == choice["options"][0]["description"]
        assert earlier not in json.dumps(request)
    assert author["rehearsal_hints"]["metrics"] == [{"label": "Total", "calculation_grain": "global"}]
    assert author["sql_contract"]["output"] == "single_source_statement"
    assert "result_target" not in author["execution_scope"]
    assert "logical_plan" not in review and "deterministic_alignment_findings" not in review
    assert "confirmed_requirement" not in repair
    assert run.query_rehearsal.logical_plan.metrics[0].scope == earlier
    assert earlier not in run.requirement.model_dump_json()
    assert run.plan.sql_program.steps[0].metric_sources["total"] == ["items.amount"]


def test_confirmed_projection_preserves_verified_codes_and_execution_scope():
    from app.sql_model_context import sql_model_payload
    from test_sql_model_context import material

    packet = material()
    codes = [{"field": "KIND", "values": ["0003", "0005"]}]
    packet["verified_filter_values"] = codes
    payload = {
        "materials": packet, "request": {"summary": "Old choice", "logical_plan": {
            "subject_refs": ["obj_a"], "sequence": ["Old choice"], "limit": 2,
        }},
        "original_request": "List records", "confirmed_answers": [{"value": "Both options"}],
        "data_sources": [{"id": "s1", "dialect": "postgres"}],
    }
    before = deepcopy(payload)
    result = sql_model_payload(payload)
    assert payload == before
    assert result["rehearsal_hints"]["subject_refs"][0]["table"] == "app.records"
    assert "Old choice" not in str(result)
    assert result["materials"]["verified_filter_values"] == codes
    assert result["execution_scope"]["source_targets"][0]["data_source_id"] == "s1"


def test_answer_can_change_range_source_without_creating_a_dictionary_gap(monkeypatch):
    from test_requirement_alignment import question
    from app import prepared_context

    w, session, _, _, model, runner = native_harness(monkeypatch, questions=[question("range")])
    prepare = prepared_context.prepare_context

    async def select(workflow, run, *args, **kwargs):
        state = await prepare(workflow, run, *args, **kwargs)
        obj = state["packet"]["objects"][0]["object"]
        if not run.user_answers:
            obj["name"] = "earlier"
        obj["properties"][0]["has_dictionary"] = True
        return state

    monkeypatch.setattr(prepared_context, "prepare_context", select)
    runner.return_value[0].update(
        requirements={"filters": ["Initial range"]},
        logical_plan={"filters": [{"field_refs": ["earlier.amount"], "operator": "gt",
                                   "description": "Initial range", "value": 10}]},
    )
    program = model.complete_json.return_value
    program["steps"][0]["sql"] = "SELECT id FROM items WHERE amount > 15 ORDER BY id"
    program["summary"] = "Return items above 15"

    async def scenario():
        run = await w.start(session.id, "List identifiers for the selected range", domain="test")
        assert run.requirement_draft.logical_plan.filters[0].value == 10
        await w.align(run, "user", {"range": "Current records above 15"})
        return run

    run = asyncio.run(scenario())
    assert run.status.value == "completed", run.error
    assert run.result.rows == [[2]]
    assert runner.await_count == 1 and len(query_model_calls(model)) == 1
    author = json.loads(query_model_calls(model)[0].args[1])
    assert "earlier.amount" not in str(author)
    assert author["confirmed_answers"][0]["value"] == "Current records above 15"


def test_retired_join_only_preview_is_not_a_missing_constant():
    from test_requirement_alignment import question

    old = {"objects": [{"object": {"name": "earlier"}}]}
    current = {"objects": [{"object": {"name": "selected"}}]}
    for constant in (True, False):
        joins = [{"operator": "eq", "field_refs": ["earlier.id", "other.ref"],
                  "description": "Reference"}]
        if constant:
            joins.append({"operator": "eq", "field_refs": ["other.kind"],
                          "description": "Unresolved category"})
        report = sql_authoring.Understanding(
            summary="Count selected objects", questions=[question("scope")],
            requirements={"filters": ["Pending definition"]},
            logical_plan={"subject_refs": ["earlier"], "join_filters": joins})
        sql_authoring._retire_range_hints(report, old, current)
        assert bool(report.requirements.filters) == constant
        assert len(report.logical_plan.join_filters) == len(joins)


def test_retired_range_does_not_suppress_value_checks_and_unknown_references():
    from app.sql_authoring import Understanding, _retire_range_hints

    conditions = [
        ("earlier.amount", "gt"), ("current.amount", "between"),
        ("earlier.kind", "eq"), ("earlier.code", "like"), ("unknown.key", "lte"),
    ]
    report = Understanding(summary="Items", requirements={"filters": ["Keep codes"]},
                           logical_plan={"filters": [
                               {"field_refs": [ref], "operator": op, "description": "condition"}
                               for ref, op in conditions
                           ]})
    _retire_range_hints(report, {"objects": [{"object": {"name": "earlier"}}]},
                        {"objects": [{"object": {"name": "current"}}]})
    assert [(p.field_refs[0], p.operator) for p in report.logical_plan.filters] == conditions[1:]
    assert report.requirements.filters == ["Keep codes"]


def test_confirmed_author_follows_the_same_prompt_budget():
    from semora_agent.sql_prompts import AUTHOR_CONFIRMED
    assert len(AUTHOR_CONFIRMED) < 1400
    assert "confirmed_answers" in AUTHOR_CONFIRMED
    assert "JSON" in AUTHOR_CONFIRMED


def test_source_preference_only_applies_to_the_first_confirmed_single_source_proposal():
    payload = {"data_sources": [{"id": "one"}], "sql_contract": {"local_dialect": "duckdb"},
               "confirmed_answers": [{"value": "all records"}]}
    first = sql_authoring._author_input(payload, 0)
    assert first["sql_contract"] == {"output": "single_source_statement"}
    assert sql_authoring._author_input(payload, 1) is payload
    assert payload["sql_contract"] == {"local_dialect": "duckdb"}
    for change in ({"confirmed_answers": []}, {"data_sources": []},
                   {"data_sources": [{"id": "one"}, {"id": "two"}]}):
        other = {**payload, **change}
        assert sql_authoring._author_input(other, 0) is other


def test_analysis_uses_evidence_not_generated_keywords_without_replanning(monkeypatch):
    from app import prepared_context
    from semora_agent import model as client

    w, session, _, _, model, runner = native_harness(monkeypatch)
    prepare = prepared_context.prepare_context
    stages = []

    async def retrieve(*args, **kwargs):
        stages.append(client._temperature.get())
        state = await prepare(*args, **kwargs)
        state["packet"].update(
            knowledge_keywords=["invented expansion"],
            knowledge_retrieval=[{"keyword": "invented expansion", "count": 0}],
            knowledge=[{"title": "Approved definition", "content": "Only active items"}],
            knowledge_warning="One source unavailable",
        )
        return state

    async def analyse(*args, **kwargs):
        stages.append(client._temperature.get())
        return runner.return_value

    async def generate(*args, **kwargs):
        stages.append(client._temperature.get())
        return model.complete_json.return_value

    monkeypatch.setattr(prepared_context, "prepare_context", retrieve)
    runner.side_effect = analyse
    model.complete_json.side_effect = generate
    run = asyncio.run(w.start(session.id, "List identifiers", domain="test"))
    assert run.status.value == "completed", run.error
    assert runner.await_count == 1 and len(query_model_calls(model)) == 1
    assert stages[:3] == [0.0, 0.0, 0.3]
    prompt = json.dumps(runner.await_args.args[2])
    assert "invented expansion" not in prompt
    assert "Only active items" in prompt and "One source unavailable" in prompt
    assert run.agent_memory["prepared_context"][-1]["packet"]["knowledge_keywords"] == ["invented expansion"]
