"""Fault injection with real workflow nodes, a local database and mock HTTP."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app import prepared_context
from app.executor_errors import ExecutorOperationError
from app.field_mapping import review, user_literal
from app.mapping_sources import MappingSources
from helpers import harness
from semora_agent.knowledge_retry import retry_knowledge_step
from semora_agent.model import ModelError, TaskSupersededError
from semora_agent.timeout_policy import bind_timeouts
from semora_contracts import QueryRun, RuntimeTimeouts, RunStatus
from test_model_requests import client_with_transport
from test_sql_native import native_harness


@pytest.mark.parametrize("fault", [429, 502, 503, 504, httpx.ConnectTimeout, httpx.ReadError, "partial"])
def test_only_transient_request_replayed(monkeypatch, fault):
    calls = []
    sleep = AsyncMock()
    monkeypatch.setattr("semora_agent.model.retry_sleep", sleep)
    def respond(request):
        calls.append(request.content)
        if len(calls) == 1:
            if fault == "partial":
                return httpx.Response(200, headers={"content-type": "text/event-stream"},
                    text='data: {"choices":[{"delta":{"content":"discard"}}]}\n\n')
            if isinstance(fault, int):
                return httpx.Response(fault, headers={"Retry-After": "4"} if fault == 429 else {})
            raise fault("injected")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok":true}'}}]})
    model = client_with_transport(monkeypatch, respond)
    with bind_timeouts(RuntimeTimeouts(model_retries=1)):
        assert asyncio.run(model.complete_json("test", "q")) == {"ok": True}
    assert len(calls) == 2 and calls[0] == calls[1]
    sleep.assert_awaited_once_with(4 if fault == 429 else 1)


@pytest.mark.parametrize("status,retries,expected", [(401, 2, 1), (403, 2, 1), (503, 0, 1), (503, 2, 3)])
@pytest.mark.parametrize("wrapped", [True, False])
def test_retry_limits_not_multiplied(monkeypatch, status, retries, expected, wrapped):
    calls = []
    def respond(request):
        calls.append(1)
        return httpx.Response(status)
    model = client_with_transport(monkeypatch, respond)
    monkeypatch.setattr("semora_agent.model.retry_sleep", AsyncMock())
    monkeypatch.setattr("semora_agent.knowledge_retry.retry_sleep", AsyncMock())
    with bind_timeouts(RuntimeTimeouts(model_retries=retries)):
        if wrapped:
            assert asyncio.run(retry_knowledge_step("verify", lambda: model.complete_json("t", "q"),
                                                    model_call=True)) is None
        else:
            with pytest.raises(ModelError):
                asyncio.run(model.complete_json("t", "q"))
    assert len(calls) == expected


@pytest.mark.parametrize("stage", ["explain", "execution"])
@pytest.mark.parametrize("kind", ["timeout", "connect", "transient", "permission", "auth"])
def test_statement_local_recovery(monkeypatch, stage, kind):
    monkeypatch.setattr("app.sql_execution.retry_sleep", AsyncMock())
    w, session, execute, estimate, _, agent = native_harness(monkeypatch)
    op = estimate if stage == "explain" else execute
    original = op.side_effect
    async def inject(*args):
        if op.await_count == 1:
            raise ExecutorOperationError(kind)
        return await original(*args) if original else {"estimated_rows": 1}
    op.side_effect = inject
    run = asyncio.run(w.start(session.id, "List items", domain="test"))
    if kind in {"permission", "auth"}:
        assert run.status == RunStatus.FAILED and op.await_count == 1
        if stage == "explain":
            execute.assert_not_awaited()
    else:
        assert run.status == RunStatus.COMPLETED and run.result.rows == [[1], [2]]
        assert op.await_count == 2 and op.await_args_list[0] == op.await_args_list[1]
        assert (execute if stage == "explain" else estimate).await_count == 1
    agent.assert_awaited_once()


def test_bad_middle_page_and_bad_ref_keep_other_pages(monkeypatch):
    monkeypatch.setattr("semora_agent.knowledge_retry.retry_sleep", AsyncMock())
    async def fetch(*args, params):
        page = params["page"]
        if page == 2:
            raise TimeoutError()
        return [None, dict(knowledge_base_id="kb", knowledge_id="doc", chunk_type="text",
                    is_enabled=True, id=str(page), content=f"row {page}")], {"total": 21}
    client = SimpleNamespace(get_knowledge=AsyncMock(return_value={"knowledge_base_id": "kb", "id": "doc"}),
                             _request=AsyncMock(side_effect=fetch))
    source = MappingSources(client, ["kb"])
    rows = [dict(knowledge_base_id="kb", source_refs=["doc"], chunk_refs=[{}, {"chunk_id": "3"}])]
    for _ in range(2):
        assert {r["content"] for r in asyncio.run(source.passages(rows, [], "row"))} == {"row 1", "row 3"}
    assert [c.kwargs["params"]["page"] for c in client._request.await_args_list] == [1, 2, 2, 3]
    assert source.failed_pages == {("kb", "doc", 2)}


@pytest.mark.parametrize("retries", [0, 1, 2])
def test_selection_invalid_then_ranked_fallback(monkeypatch, retries):
    w, session, *_ = harness(monkeypatch)
    _, ontology = asyncio.run(w.snapshot_loader("test"))
    ontology["objects"].append(dict(ontology["objects"][0], name="other"))
    w.model = SimpleNamespace(complete_json=AsyncMock(return_value={"objects": "invalid"}))
    run = QueryRun(session_id=session.id, domain="test", question="List items")
    with bind_timeouts(RuntimeTimeouts(model_retries=retries)):
        state = asyncio.run(prepared_context.prepare_context(w, run, run.question, ontology, {}))
    assert w.model.complete_json.await_count == retries + 1
    assert set(state["packet"]["selected_objects"]) == {"item", "other"}
    assert run.delivery_warnings


@pytest.mark.parametrize("code", ["01", 2, "F", ["01", "02"]])
def test_no_unconfirmed_codes(code):
    item = dict(id=0, ref="order.method", meaning="自提", property={"column": "method"}, operator="eq", value=code)
    model = SimpleNamespace(complete_json=AsyncMock(return_value={"checks": [{"id": 0, "state": "direct"}]}))
    checks = asyncio.run(review(model, "2025-01-02 统计自提订单", [{"question_id": 2}], [item], [], [item]))
    assert checks[0].state == "missing"
    assert user_literal(30, "数量为30件", [])
    assert user_literal("01", "", [{"value": "01"}])
    assert user_literal("20250731", "2025年7月31日", [])


@pytest.mark.parametrize("error", [TaskSupersededError, asyncio.CancelledError])
def test_cancel_is_never_retried(error):
    call = AsyncMock(side_effect=error())
    with pytest.raises(error):
        asyncio.run(retry_knowledge_step("stop", call))
    call.assert_awaited_once()


def test_error_kept_in_log_not_delivery(monkeypatch, caplog):
    w, session, execute, _, _, agent = native_harness(monkeypatch)
    agent.side_effect = RuntimeError("INTERNAL_TEST_MARKER")
    run = asyncio.run(w.start(session.id, "List items", domain="test"))
    assert run.status == RunStatus.FAILED and run.id in run.error
    assert "INTERNAL_TEST_MARKER" not in run.error and "INTERNAL_TEST_MARKER" in caplog.text
    execute.assert_not_awaited()


@pytest.mark.parametrize("error", [TimeoutError(), RuntimeError("fault")])
def test_invalid_mapping_batch_does_not_drop_next(monkeypatch, error):
    from app import field_mapping as fm
    from app.sql_authoring import Understanding
    from unittest.mock import Mock

    run = QueryRun(session_id="s", domain="test", question="自提")
    props = [dict(name=f"p{i}", description="方式 07=自提") for i in range(6)]
    filters = [dict(operator="eq", field_refs=["Order." + prop["name"]], value="99",
                    description="自提") for prop in props]
    report = Understanding(summary=run.question, logical_plan={"filters": filters})
    packet = {"objects": [{"object": {"name": "Order", "properties": props}}]}
    monkeypatch.setattr(fm.MappingSources, "passages", AsyncMock(side_effect=[error, []]))
    model = SimpleNamespace(complete_json=AsyncMock(return_value=dict(checks=[
        dict(id=5, state="mapped", codes=["07"], quotes=["07=自提"])])))
    asyncio.run(fm.verify_filters(SimpleNamespace(model=model, emit=Mock()), run, run.question,
                                  {}, packet, report, {}, []))
    assert report.technical_gaps and report.logical_plan.filters[5].value == "07"
    assert len(report.technical_gaps[0].field_refs) == 5


def test_summary_crash_preserves_rows(monkeypatch):
    w, session, execute, *_ = native_harness(monkeypatch)
    monkeypatch.setattr("app.result_summary.summarize_result", AsyncMock(side_effect=RuntimeError("test")))
    run = asyncio.run(w.start(session.id, "List items", domain="test"))
    assert run.status == RunStatus.COMPLETED and run.result.rows == [[1], [2]]
    assert run.delivery_warnings
    execute.assert_awaited_once()


def test_explain_exhaustion_is_terminal_only_for_this_query(monkeypatch):
    monkeypatch.setattr("app.sql_execution.retry_sleep", AsyncMock())
    w, session, execute, estimate, *_ = native_harness(monkeypatch)
    estimate.side_effect = ExecutorOperationError("connect")
    run = asyncio.run(w.start(session.id, "List items", domain="test"))
    assert run.status == RunStatus.FAILED and estimate.await_count == 2
    execute.assert_not_awaited()
    assert run.agent_memory["execution_failure"][0]["attempts"] == 2


def test_no_delivery_uses_separate_limit(monkeypatch):
    from semora_agent.model import NoDeliveryError
    monkeypatch.setattr("semora_agent.knowledge_retry.retry_sleep", AsyncMock())
    call = AsyncMock(side_effect=NoDeliveryError())
    with bind_timeouts(RuntimeTimeouts(model_retries=2, delivery_retries=0)):
        assert asyncio.run(retry_knowledge_step("test", call, model_call=True)) is None
    call.assert_awaited_once()


def test_retrieval_deadline_returns_partial_status(monkeypatch):
    from app.knowledge_retrieval import retrieve_knowledge

    async def slow(*args):
        await asyncio.sleep(5)
    client = SimpleNamespace(_wiki_search=AsyncMock(side_effect=slow))
    model = SimpleNamespace(complete_json=AsyncMock(return_value={"knowledge_keywords": ["method"]}))
    policy = RuntimeTimeouts().model_copy(update={"query_agent_seconds": 0.025})
    with bind_timeouts(policy):
        result = asyncio.run(retrieve_knowledge(model, "method", ["kb"], client=client))
    assert "时限" in result.packet["knowledge_warning"]
    client._wiki_search.assert_awaited_once()
