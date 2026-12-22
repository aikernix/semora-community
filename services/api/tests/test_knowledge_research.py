"""The knowledge test page and workbench share one keyword retrieval service."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.knowledge import KnowledgeCoreError, WeKnoraClient
from app.knowledge_retrieval import retrieve_knowledge
from semora_agent import model as model_module


def setup_retrieval(monkeypatch, keywords=None):
    model = SimpleNamespace(complete_json=AsyncMock(return_value={
        'knowledge_keywords': keywords if keywords is not None else ['对象', '状态']}))
    monkeypatch.setattr(model_module, 'structured_model', model)
    requests = []
    def handler(request):
        requests.append((request.url.path, request.url.params.get('q')))
        if request.url.path.endswith('/wiki/pages'):
            return httpx.Response(200, json={'data': {'pages': []}})
        if request.url.path.endswith('/wiki/search'):
            return httpx.Response(200, json={'data': {'pages': [
                {'slug': 'concept/objects', 'title': '对象定义'},
                {'slug': 'concept/status', 'title': '状态定义'}]}})
        slug = request.url.path.split('/wiki/pages/')[-1]
        assert slug in ['concept/objects', 'concept/status']
        return httpx.Response(200, json={'data': {
            'slug': slug, 'title': slug, 'content': '对象按唯一编号统计。状态由记录的生效标记确定。',
            'source_refs': ['doc-1'], 'out_links': ['related/object']}})
    client = WeKnoraClient('https://weknora.example/api/v1', 'test-key', httpx.MockTransport(handler))
    return client, model, requests


def test_retrieval_test_and_workbench_use_identical_searches_and_evidence(monkeypatch):
    client, model, requests = setup_retrieval(monkeypatch)
    shared = asyncio.run(retrieve_knowledge(model, '统计对象', ['kb-a'], client=client))
    expected_requests = requests[:]
    requests.clear()
    test_result = asyncio.run(client.research('统计对象', ['kb-a']))
    assert requests == expected_requests
    assert [q for path, q in requests if path.endswith('/search')] == ['对象', '状态']
    assert [(e.locator, e.summary) for e in test_result.evidence] == [(e.locator, e.summary) for e in shared.evidence]
    assert model.complete_json.await_count == 2  # one keyword extraction per request
    assert all('action_contract' not in json.loads(c.args[1]) for c in model.complete_json.await_args_list)
    assert test_result.agent_id == 'semora-workbench-knowledge-retrieval'
    assert not any('related/object' in path for path, _ in requests)
    assert {'kb_id': 'kb-a', 'kind': 'page', 'ref': 'related/object'} in shared.discoveries
    assert {'kb_id': 'kb-a', 'kind': 'source', 'ref': 'doc-1'} in shared.discoveries


def test_keywords_are_unique_bounded_and_literal(monkeypatch):
    client, model, requests = setup_retrieval(monkeypatch, ['alpha+', 'alpha+', 'beta', 'gamma', 'delta', 'epsilon', 'extra'])
    asyncio.run(client.research('统计对象', ['kb-a']))
    terms = [q for path, q in requests if path.endswith('/search')]
    assert terms == [r'alpha\+', 'beta', 'gamma', 'delta', 'epsilon']
    assert model.complete_json.await_count == 1


def test_keyword_model_failure_retries_once_then_falls_back(monkeypatch):
    client, model, requests = setup_retrieval(monkeypatch)
    model.complete_json.side_effect = RuntimeError('model unavailable')
    result = asyncio.run(client.research('对象 状态', ['kb-a']))
    assert [q for path, q in requests if path.endswith('/search')] == ['对象', '状态']
    assert len(result.evidence) == 2
    assert model.complete_json.await_count == 2
    assert any(s.kind == 'fallback' for s in result.steps)


def test_reading_is_capped_and_never_guesses_identifiers(monkeypatch):
    client, model, requests = setup_retrieval(monkeypatch)
    client._wiki_search = AsyncMock(side_effect=[
        [{'slug': f'p{i}'} for i in range(5)], [{'slug': f'p{i}'} for i in range(5, 10)]])
    client._wiki_page = AsyncMock(side_effect=lambda kb, slug: {'slug': slug, 'content': '对象定义'})
    result = asyncio.run(client.research('统计对象', ['kb-a']))
    assert client._wiki_page.await_count == 3
    assert [call.args for call in client._wiki_page.await_args_list] == [('kb-a', 'p0'), ('kb-a', 'p1'), ('kb-a', 'p5')]
    assert len(result.evidence) == 3


def test_no_hits_and_service_errors_return_inspectable_status(monkeypatch):
    client, _, _ = setup_retrieval(monkeypatch)
    client._wiki_search = AsyncMock(side_effect=[RuntimeError('offline'), RuntimeError('offline'), []])
    result = asyncio.run(client.research('统计对象', ['kb-a']))
    assert result.evidence == []
    assert '未取得可用页面' in result.answer
    assert any(s.status == 'unavailable' for s in result.steps)
    assert any('找到 0 个页面' in s.summary for s in result.steps)


def test_empty_binding_is_not_replaced_with_another_library(monkeypatch):
    client, model, requests = setup_retrieval(monkeypatch)
    with pytest.raises(KnowledgeCoreError, match='选择'):
        asyncio.run(client.research('统计对象', []))
    assert not requests
    model.complete_json.assert_not_awaited()


def test_workbench_delegates_to_the_shared_service(monkeypatch):
    from helpers import harness
    from app import prepared_context
    from semora_contracts import QueryRun
    w, session, *_ = harness(monkeypatch)
    run = QueryRun(session_id=session.id, domain='test', question='统计对象')
    _, ontology = asyncio.run(w.snapshot_loader('test'))
    ontology['knowledgeBaseIds'] = ['kb-a']
    client, model, _ = setup_retrieval(monkeypatch)
    model.complete_json.return_value = {'rules': ['对象', '状态']}
    w.model = model
    monkeypatch.setattr(prepared_context, 'knowledge_service', client)
    shared = AsyncMock(wraps=retrieve_knowledge)
    monkeypatch.setattr(prepared_context, 'retrieve_knowledge', shared)
    prepared = asyncio.run(prepared_context.prepare_context(w, run, run.question, ontology, {}))
    shared.assert_awaited_once()
    assert shared.await_args.kwargs['rules_only'] is True
    assert prepared['packet']['knowledge_keywords'] == ['对象', '状态']
    assert len(run.evidence) == 2 and run.agent_memory['knowledge_discovery']


def test_repeated_codebooks_are_read_once_and_each_condition_keeps_original_codes(monkeypatch):
    client, model, _ = setup_retrieval(monkeypatch, ["客户", "状态", "等级"])
    catalog = [{"slug": "common", "title": "客户码表"}] * 60
    client._wiki_search = AsyncMock(side_effect=[
        catalog,
        [*catalog, {"slug": "status", "title": "状态"}],
        [*catalog, {"slug": "grade", "title": "等级"}],
    ])
    other_codes = "\n".join(f"| X{i:04} | 历史类别{i} |" for i in range(670))
    documents = {
        "common": "# 客户\n客户编号定义",
        "status": f"# 状态\n| 码值 | 含义 |\n| --- | --- |\n{other_codes}\n| 01 | 正常 |",
        "grade": "# 等级\n| 标签 | 值 |\n| --- | --- |\n| 四星 | 04 |\n| 五星 | 05 |",
    }
    client._wiki_page = AsyncMock(side_effect=lambda kb, slug: {
        "slug": slug, "title": slug, "content": documents[slug], "version": 2,
    })
    reviews = []

    async def respond(prompt, user):
        payload = json.loads(user)
        if "passages" not in payload:
            return {"knowledge_keywords": ["客户", "状态", "等级"]}
        reviews.append(payload)
        return {"exclude_ids": [row["id"] for row in payload["passages"] if "正常" not in row["evidence"]]}

    model.complete_json.side_effect = respond
    answer = asyncio.run(retrieve_knowledge(model, "查正常的四星和五星客户", ["kb"], client=client))
    assert client._wiki_page.await_count == 3
    assert len({call.args for call in client._wiki_page.await_args_list}) == 3
    assert len(reviews) > 1
    text = "\n".join(row["content"] for row in answer.packet["knowledge"])
    assert "| 01 | 正常 |" in text
    assert "| 四星 | 04 |" in text and "| 五星 | 05 |" in text
    assert "| 码值 | 含义 |" in text and "| 标签 | 值 |" in text
    assert len(text.encode()) < 12_000


def test_failed_wiki_page_is_skipped_after_one_retry_and_later_pages_are_kept(monkeypatch):
    client, model, _ = setup_retrieval(monkeypatch)
    client._wiki_search = AsyncMock(return_value=[{"slug": "broken"}, {"slug": "available"}])
    client._wiki_page = AsyncMock(side_effect=[
        RuntimeError("broken"), RuntimeError("still broken"),
        {"slug": "available", "content": "状态编码 01 表示正常"},
    ])
    result = asyncio.run(retrieve_knowledge(model, "对象 状态", ["kb"], client=client))
    assert [args.args[1] for args in client._wiki_page.await_args_list] == ["broken", "broken", "available"]
    assert result.packet["knowledge"][0]["content"] == "状态编码 01 表示正常"
    assert result.pages[("kb", "broken")] is None
    assert any(step.status == "unavailable" for step in result.steps)


def test_separate_dimensions_supplement_only_missing_and_reuse_pages(monkeypatch):
    client, model, _ = setup_retrieval(monkeypatch)
    model.complete_json.return_value = {"conditions": [
        {"topic": "下单渠道", "value": "线上", "alt": "下单"},
        {"topic": "退款渠道", "value": "线上", "alt": "退款"},
    ]}
    rows = {"下单渠道": "001", "退款方式": "002", "其他": "003"}
    hits = {"下单渠道": ["下单渠道"], "退款渠道": [], "线上": list(rows), "退款": ["退款方式"]}
    client._wiki_search = AsyncMock(side_effect=lambda kb, q: [
        {"slug": t, "title": t} for t in hits[q]])
    client._wiki_page = AsyncMock(side_effect=lambda kb, t: {
        "title": t, "content": f"# {t}\n| 线上 | {rows[t]} |"})
    r = asyncio.run(retrieve_knowledge(model, "线上下单和线上退款", ["kb"], client=client))
    assert [a.args[1] for a in client._wiki_search.await_args_list] == [
        "下单渠道", "退款渠道", "线上", "退款"]
    assert [e.title for e in r.evidence] == ["下单渠道", "退款方式"]
    assert client._wiki_page.await_count == len(r.pages)
    assert "knowledge_unverified" not in r.packet
    assert any(s.kind == "supplement" for s in r.steps)


def test_unrelated_code_and_generic_search_cannot_supply_missing_condition(monkeypatch):
    client, model, _ = setup_retrieval(monkeypatch)
    model.complete_json.return_value = {"conditions": [
        {"topic": "出库渠道", "value": "007"}, {"topic": "编码"}]}
    client._wiki_search = AsyncMock(return_value=[{"slug": "x", "title": "码表"}])
    client._wiki_page = AsyncMock(return_value={"title": "码表", "content":
        "# 码表\n## 出库渠道\n| 1007 | 自提 |\n## 进货渠道\n| 007 | 代理 |"})
    r = asyncio.run(client.research("出库渠道007对应什么编码", ["kb"]))
    assert not r.evidence and "未核实条件" in r.answer
    assert [a.args[1] for a in client._wiki_search.await_args_list] == ["出库渠道", "007"]
    assert client._wiki_page.await_count == 1
