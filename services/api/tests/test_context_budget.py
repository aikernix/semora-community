import copy
import json

import pytest

from semora_agent import token_budget
from semora_agent.context_budget import prepare_context
from semora_agent.model import ContextLimitError, ModelError


def test_repeated_evidence_is_referenced_without_changing_history_or_tool_pairs():
    evidence = json.dumps({'definition': '不包含已结清记录，金额单位为元。' * 300})
    messages = [{'role': 'system', 'content': '不得绕过机构权限'},
                {'role': 'user', 'content': '原来查全年，现在只查九月，机构限定1。'}]
    for i in range(10):
        messages += [{'role': 'assistant', 'content': '', 'tool_calls': [{'id': str(i), 'type': 'function', 'function': {'name': 'read_wiki', 'arguments': '{}'}}]},
                     {'role': 'tool', 'tool_call_id': str(i), 'content': evidence}]
    before = copy.deepcopy(messages)
    compact, stats = prepare_context(messages, [])
    assert messages == before
    assert compact[:2] == messages[:2]
    assert len(compact) == len(messages)
    assert json.loads(compact[3]['content']) == json.loads(evidence)
    assert json.loads(compact[-1]['content'])['identical_result_reference'] == '0'
    assert stats['reused_observations'] == 9
    assert stats['request_bytes'] < stats['original_bytes'] / 4


def test_precision_strings_and_conflicting_facts_are_preserved():
    content = '{ "amount": 1234567890.1234567890123456789, "unit": "万 元", "escaped": "a\\\" b" }'
    messages = [{'role': 'tool', 'tool_call_id': 'a', 'content': content},
                {'role': 'tool', 'tool_call_id': 'b', 'content': '{"amount":0,"unit":"元"}'}]
    compact, stats = prepare_context(messages, [])
    assert '1234567890.1234567890123456789' in compact[0]['content']
    assert json.loads(compact[0]['content'])['unit'] == '万 元'
    assert json.loads(compact[0]['content'])['escaped'] == 'a" b'
    assert stats['reused_observations'] == 0


def test_budget_includes_tool_schema_and_never_truncates_facts():
    messages = [{'role': 'user', 'content': '必须保留的用户口径'}]
    with pytest.raises(ModelError, match='未截断关键事实'):
        prepare_context(messages, [{'description': 'schema' * 300}], limit_bytes=1000)
    assert messages[0]['content'] == '必须保留的用户口径'


def test_oversized_sql_knowledge_review_uses_bounded_transport_and_keeps_code_conflicts(monkeypatch):
    import asyncio

    import httpx
    from test_model_requests import client_with_transport

    calls = []
    request_text = "查询正常且为四星的客户，保留已确认的客户范围"
    knowledge = [
        {"ref": f"noise-{i}", "content": "历史分类资料，当前客户不适用。" * 130}
        for i in range(60)
    ]
    knowledge.extend([
        {"ref": "status-1", "content": "| 01 | 正常 | 零售 |"},
        {"ref": "status-2", "content": "| 1 | 正常 | 历史版本 |"},
        {"ref": "grade", "content": "| 四星 | 04 |"},
    ])
    user = json.dumps({
        "request": {"predicate": request_text}, "original_request": request_text,
        "confirmed_answers": [{"scope": "零售"}], "materials": {"knowledge": knowledge},
    }, ensure_ascii=False)
    # Exercise the same reduction with either the tokenizer or its byte-based fallback.
    original_tokens = token_budget.estimate({"messages": [{"role": "user", "content": user}]})
    monkeypatch.setattr(token_budget, "INPUT", original_tokens * 3 // 4)

    def response(request):
        body = json.loads(request.content)
        calls.append(body)
        payload = json.loads(body["messages"][-1]["content"])
        if "passages" in payload:
            value = {"exclude_ids": [
                row["id"] for row in payload["passages"] if row["evidence"]["source"]["ref"].startswith("noise-")
            ]}
        else:
            assert payload["confirmed_answers"] == [{"scope": "零售"}]
            rows = {row["ref"]: row["content"] for row in payload["materials"]["knowledge"]}
            assert rows["status-1"] == "| 01 | 正常 | 零售 |"
            assert rows["status-2"] == "| 1 | 正常 | 历史版本 |"
            assert rows["grade"] == "| 四星 | 04 |"
            value = {"sql": "SELECT id FROM customer WHERE status = '01' AND grade = '04'"}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(value)}}]})

    monkeypatch.setenv("LLM_STREAM_ENABLED", "false")
    client = client_with_transport(monkeypatch, response)
    output = asyncio.run(client.complete_json("生成查询", user))
    assert "status = '01' AND grade = '04'" in output["sql"]
    assert len(calls) > 2
    assert all(token_budget.estimate(body) <= token_budget.INPUT for body in calls)
    excluded = set()
    for body in calls[:-1]:
        payload = json.loads(body["messages"][-1]["content"])
        assert payload["request"]["original"] == request_text
        for passage in payload["passages"]:
            ref = passage["evidence"]["source"]["ref"]
            if ref.startswith("noise-"):
                excluded.add(ref)
    final = json.loads(calls[-1]["messages"][-1]["content"])
    retained = {row["ref"]: row["content"] for row in final["materials"]["knowledge"] if row["content"]}
    assert retained == {row["ref"]: row["content"] for row in knowledge if row["ref"] not in excluded}


def test_final_limit_counts_envelope_and_splits_only_divisible_requests(monkeypatch):
    import asyncio

    import httpx
    from test_model_requests import client_with_transport

    monkeypatch.setenv("LLM_STREAM_ENABLED", "false")
    user = "x" * 4096
    messages = [{"role": "system", "content": "system"}, {"role": "user", "content": user}]
    # The messages fit exactly, but the complete request exceeds this token budget.
    monkeypatch.setattr(token_budget, "INPUT", token_budget.estimate({"messages": messages}))
    sent = []

    def response(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    client = client_with_transport(monkeypatch, response)
    flag = token_budget.splittable.set(True)
    try:
        with pytest.raises(ContextLimitError, match="分批核对"):
            asyncio.run(client.complete_json("system", user))
        assert not sent
    finally:
        token_budget.splittable.reset(flag)

    # Mandatory content must survive a soft limit without truncation.
    assert asyncio.run(client.complete_json("system", user)) == {}
    assert len(sent) == 1
    assert token_budget.estimate(sent[0]) > token_budget.INPUT
    assert sent[0]["messages"] == messages


def test_knowledge_review_retries_only_bad_batch_and_keeps_unreviewed_evidence():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from semora_agent.knowledge_budget import review_evidence

    rows = ["normal code 01 " + "甲" * 4000, "premium code 04 " + "乙" * 4000]
    call = AsyncMock(side_effect=[RuntimeError("unavailable"), {"exclude_ids": [99]}, {"exclude_ids": []}])
    kept = asyncio.run(review_evidence(SimpleNamespace(complete_json=call), rows, "normal premium", []))
    assert kept == [0, 1]
    batches = [json.loads(args.args[1])["passages"] for args in call.await_args_list]
    assert [[item["id"] for item in batch] for batch in batches] == [[0], [0], [1]]


def test_relevant_passages_are_compacted_again_when_first_review_leaves_them_over_budget(monkeypatch):
    import asyncio

    import httpx
    from test_model_requests import client_with_transport

    scope = "仅适用于零售业务，历史版本独立保留"
    background = "这是一段只介绍资料编辑过程的背景说明，与本次查询无关。" * 65
    evidence = "\n".join(["# 零售状态", scope, "| 01 | 正常 |", background, "| 1 | 正常（历史版本） |"])
    original = {
        "request": "查询正常客户",
        "confirmed_answers": [{"scope": "零售业务"}],
        "materials": {
            "schemas": [{"comment": "x" * 254_500}],
            "knowledge": [{"ref": "source-status", "content": evidence}],
        },
    }
    stages = []
    events = []
    calls = []

    # Leave space for the verified lines, but not the long background paragraph.
    schema = original["materials"]["schemas"][0]["comment"]
    base = token_budget.estimate({"messages": [{"role": "user", "content": schema}]})
    monkeypatch.setattr(token_budget, "INPUT", base + 600)

    def response(request):
        body = json.loads(request.content)
        calls.append(body)
        messages = body["messages"]
        payload = json.loads(messages[-1]["content"])
        if "passages" not in payload:
            stages.append("final")
            row = payload["materials"]["knowledge"][0]
            assert row["ref"] == "source-status"
            assert row["content"].splitlines() == [
                "# 零售状态", scope, "| 01 | 正常 |", "| 1 | 正常（历史版本） |",
            ]
            assert payload["materials"]["schemas"] == original["materials"]["schemas"]
            assert payload["confirmed_answers"] == original["confirmed_answers"]
            value = {"sql": "SELECT id FROM customer WHERE status = '01'"}
        elif "原文行" not in messages[0]["content"]:
            stages.append("passages")
            value = {"exclude_ids": []}
        else:
            stages.append("lines")
            value = {"exclude_ids": [99]} if stages.count("lines") == 1 else {"exclude_ids": [0]}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(value)}}]})

    monkeypatch.setenv("LLM_STREAM_ENABLED", "false")
    client = client_with_transport(monkeypatch, response)
    output = asyncio.run(client.complete_json(
        "生成查询", json.dumps(original, ensure_ascii=False),
        on_request_event=lambda name, data: events.append((name, data)),
    ))
    assert stages == ["passages", "lines", "lines", "final"]
    assert all(token_budget.estimate(body) <= token_budget.INPUT for body in calls)
    for stage, body in zip(stages, calls, strict=True):
        if stage == "lines":
            payload = json.loads(body["messages"][-1]["content"])
            assert [row["evidence"]["line"] for row in payload["passages"]] == [background]
    assert "status = '01'" in output["sql"]
    assert any(name == "agent.context.knowledge_line_compacted" for name, _ in events)
    assert background in original["materials"]["knowledge"][0]["content"]


def test_line_review_retries_then_preserves_original_text_of_failed_batch():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from semora_agent.knowledge_budget import compact_evidence_lines

    keep = "原文定义必须完整保留" * 430
    removable = "与查询无关的资料编辑背景" * 430
    message = f"# 状态\r\n{keep}  \r\n\r\n| 01 | 正常 |\r\n{removable}\n| 04 | 关闭 |  \r\n"
    parts = [message]
    model = SimpleNamespace(complete_json=AsyncMock(side_effect=[
        RuntimeError("unavailable"), RuntimeError("still unavailable"), {"exclude_ids": [1]},
    ]))
    asyncio.run(compact_evidence_lines(model, [({}, {"ref": "kb"}, (), parts)], "查询状态", []))
    assert model.complete_json.await_count == 3
    assert parts == [message.replace(removable + "\n", "")]
