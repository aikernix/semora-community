import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from semora_contracts import QueryRun
from app.sql_authoring import Understanding
from app import field_mapping as fm
from app.knowledge import WeKnoraClient


def scenario(monkeypatch, responses, bound=True):
    client = WeKnoraClient()
    monkeypatch.setattr(fm, "knowledge_service", client)
    client._wiki_search = AsyncMock(return_value=[dict(slug="ret", title="退款渠道")])
    client._wiki_page = AsyncMock(return_value=dict(title="退款渠道", content="# 退款渠道\n| 999 | 线上 |",
                                                   source_refs=["refund"], chunk_refs=["chunk"]))
    client.get_knowledge = AsyncMock(side_effect=lambda doc: dict(
        id=doc, knowledge_base_id="kb", title="退款渠道" if doc == "refund" else "下单渠道"))
    async def chunks(method, path, **kwargs):
        doc = path.split("/")[-1]
        text = "# 退款渠道\n| 001 | 线上 |" if doc == "refund" else "下单渠道 002 线上"
        return [dict(id="chunk", knowledge_id=doc, knowledge_base_id="kb", chunk_type="text",
                     is_enabled=True, content=text)], {"total": 1}
    client._request = AsyncMock(side_effect=chunks)
    model = SimpleNamespace(complete_json=AsyncMock(side_effect=responses))
    w = SimpleNamespace(model=model, emit=Mock())
    run = QueryRun(session_id="s", domain="d", question="线上下单和线上退款")
    p = {"objects": [{"object": {"name": "Order", "properties": [
        dict(name="channel", column="order_cd", label="下单渠道"),
        dict(name="refund", column="return_cd", label="退款渠道"),
    ]}}], "knowledge": [dict(title="下单渠道", content="下单渠道 002 线上", knowledge_base_id="kb", source_refs=["order"])]}
    filters = [dict(field_refs=["Order." + name], operator="eq", value="002", description="线上")
               for name in ("channel", "refund")]
    report = Understanding(summary="测试", logical_plan={"filters": filters[:1], "join_filters": filters[1:]})
    asyncio.run(fm.verify_filters(w, run, run.question, {"knowledgeBaseIds": ["kb"] if bound else []},
                                  p, report, {}, []))
    return client, model, run, report


first = dict(id=0, state="mapped", codes=["002"], quotes=["下单渠道 002 线上"])


def test_only_missing_field_supplement_and_verify(monkeypatch):
    client, model, run, report = scenario(monkeypatch, [
        dict(checks=[first, dict(id=1, state="missing")]),
        dict(checks=[dict(id=1, state="mapped", codes=["001"], quotes=["| 001 | 线上 |"])]),
    ])
    assert [c.args for c in client._wiki_search.await_args_list] == [("kb", "return_cd"), ("kb", "退款渠道")]
    assert client._wiki_page.await_count == 1
    assert model.complete_json.await_count == 2
    assert not report.technical_gaps
    assert report.logical_plan.filters[0].value == "002"
    assert report.logical_plan.join_filters[0].value == "001"
    assert len(run.evidence) == 1
    assert client.get_knowledge.await_count == 2
    assert "999" not in model.complete_json.await_args.args[1]
    assert "| 001 | 线上 |" in model.complete_json.await_args.args[1]
    assert run.agent_memory["mapping_sources"][-1]["document_id"] == "refund"


@pytest.mark.parametrize("bad", [
    dict(state="conflict"), dict(state="mapped", codes=["01"], quotes=["| 001 | 线上 |"]),
    dict(state="mapped", codes=["009"], quotes=["| 009 | 线上 |"]),
])
def test_conflict_or_unsupported_code_stops_authoring(monkeypatch, bad):
    client, _, _, report = scenario(monkeypatch, [dict(checks=[first, dict(id=1, **bad)]),
                                                   dict(checks=[dict(id=1, **bad)])])
    assert report.technical_gaps[0].field_refs == ["Order.refund"]
    assert report.logical_plan.join_filters[0].value == "002"


def test_no_library_no_review(monkeypatch):
    client, model, _, _ = scenario(monkeypatch, [], False)
    model.complete_json.assert_not_awaited()
    client._wiki_search.assert_not_awaited()


def test_failure_bounded(monkeypatch):
    client, model, _, report = scenario(monkeypatch, [TimeoutError(), TimeoutError()])
    assert model.complete_json.await_count == 2
    assert report.technical_gaps
    client._wiki_search.assert_not_awaited()


def test_other_fields_real_code_cannot_be_reused(monkeypatch):
    client, _, run, report = scenario(monkeypatch, [
        dict(checks=[first, {**first, "id": 1}]),
        dict(checks=[{**first, "id": 1}]),
    ])
    assert report.technical_gaps[0].field_refs == ["Order.refund"]
    assert run.agent_memory["field_mapping_checks"][1]["supplemented"]


def test_only_use_the_matching_section_of_a_shared_dictionary():
    items = [{"ref": f"Record.{name}", "property": {"name": name, "label": label}}
             for name, label in (("order", "下单渠道"), ("refund", "退款渠道"))]
    doc = {"title": "渠道说明", "content": "## 下单渠道\n| 002 | 线上 |\n## 退款渠道\n| 001 | 线上 |"}
    lines = list(fm.scoped_sources(items[1], [doc], items))
    assert "| 001 | 线上 |" in lines and "| 002 | 线上 |" not in lines


def test_review_batches_by_condition_and_replaces_draft_without_library(monkeypatch):
    import json
    counts = []

    async def extract(prompt, raw):
        batch = json.loads(raw)["filters"]
        counts.append(len(batch))
        assert all("value" not in item for item in batch)
        return {"checks": [dict(id=item["id"], state="mapped", codes=["07"],
                                quotes=["07=到店自取"]) for item in reversed(batch)]}

    search = AsyncMock()
    monkeypatch.setattr(fm, "retrieve_knowledge", search)
    w = SimpleNamespace(model=SimpleNamespace(complete_json=extract), emit=Mock())
    run = QueryRun(session_id="s", domain="d", question="各阶段均为到店自取")
    props = [dict(name=f"stage{i}", description="配送方式：07=到店自取，09=送货上门")
             for i in range(8)]
    props[0].pop("description")
    props[0]["dictionary"] = [{"title": "配送方式", "text": "07=到店自取"}]
    packet = {"objects": [{"object": {"name": "Order", "properties": props}}]}
    filters = [dict(field_refs=["Order." + p["name"]], operator="eq", value="01",
                    description="到店自取") for p in props]
    report = Understanding(summary=run.question, logical_plan={"filters": filters})
    asyncio.run(fm.verify_filters(w, run, run.question, {}, packet, report, {}, []))
    assert counts == [5, 3]
    assert not report.technical_gaps
    assert [f.value for f in report.logical_plan.filters] == ["07"] * 8
    assert [v["value"] for v in packet["verified_filter_values"]] == ["07"] * 8
    restored = QueryRun.model_validate({**run.model_dump(), "agent_memory": run.agent_memory})
    assert restored.agent_memory["dictionary_verified_fields"] == [{"field": "Order.stage0"}]
    search.assert_not_awaited()


def test_no_cross_library_or_synthetic_chunks():
    client = WeKnoraClient()
    client.get_knowledge = AsyncMock(return_value=dict(id="doc", knowledge_base_id="other"))
    client._request = AsyncMock()
    sources = fm.MappingSources(client, ["kb"])
    rows = [dict(knowledge_base_id="kb", source_refs=["doc", "../bad"]),
            dict(knowledge_base_id="other", source_refs=["other_doc"])]
    assert asyncio.run(sources.passages(rows, [], "")) == []
    client.get_knowledge.assert_awaited_once_with("doc")
    client._request.assert_not_awaited()


def test_wiki_alone_cannot_prove_mapping(monkeypatch):
    _, _, _, report = scenario(monkeypatch, [
        dict(checks=[first, dict(id=1, state="missing")]),
        dict(checks=[dict(id=1, state="mapped", codes=["999"], quotes=["| 999 | 线上 |"])]),
    ])
    assert report.technical_gaps[0].field_refs == ["Order.refund"]


def literal_check(monkeypatch, question, value, *, observation=None, attributes=None, result=None, operator="eq"):
    monkeypatch.setattr(fm.dictionary_context, "lookup", lambda *_: {})
    prop = dict(name="shade_ref", column="shade", label="车型颜色", description="车型颜色")
    prop.update(attributes or {})
    packet = {"objects": [{"object": {"name": "Vehicle", "label": "在售车型", "table": "vehicle",
                                       "properties": [prop]}}]}
    if observation is not None:
        packet["field_value_observations"] = [dict(
            {"object": "Vehicle", "field": "shade_ref", "complete": True, "available": True,
             "values": ["红", "蓝"]}, **observation)]
    model = SimpleNamespace(complete_json=AsyncMock(return_value={
        "checks": [{"id": 0, **(result or {"state": "missing"})}]}))
    run = QueryRun(session_id="s", domain="d", question=question)
    report = Understanding(summary=question, logical_plan={"filters": [
        dict(field_refs=["Vehicle.shade_ref"], operator=operator, value=value, description="颜色条件")
    ]})
    asyncio.run(fm.verify_filters(SimpleNamespace(model=model, emit=Mock()), run, question,
                                  {}, packet, report, {}, []))
    return model.complete_json, packet, report, run


def test_computed_membership_uses_no_literal_or_second_lookup(monkeypatch):
    call, packet, report, run = literal_check(
        monkeypatch, "Only include values present on available models", None,
        operator="in", result={"state": "derived_set"})
    call.assert_awaited_once()
    assert not report.technical_gaps
    assert report.logical_plan.filters[0].value is None
    assert "verified_filter_values" not in packet
    assert run.agent_memory["field_mapping_checks"][0]["state"] == "derived_set"


@pytest.mark.parametrize("operator,value,props,codes", [
    ("in", ["03"], {}, []), ("eq", None, {}, []), ("not_in", None, {}, ["03"]),
    ("in", None, {"enum": ["03"]}, []), ("in", None, {"has_dictionary": True}, []),
])
def test_computed_membership_cannot_supply_codes_or_override_dictionary(
        monkeypatch, operator, value, props, codes):
    _, packet, report, _ = literal_check(
        monkeypatch, "Filter by selected categories", value, operator=operator, attributes=props,
        result={"state": "derived_set", "codes": codes})
    assert report.technical_gaps and "verified_filter_values" not in packet


@pytest.mark.parametrize("question,value,observation", [
    ("统计 shade 字段的实际存储值等于字符串“红”的记录", "红", None),
    ("查 shade = '001' 的记录", "001", None),
    ("红颜色且有库存的记录", "红", {}),
    ("车型颜色为蓝。", "蓝", {}),
])
def test_explicit_or_observed_literal_does_not_require_a_codebook(monkeypatch, question, value, observation):
    call, packet, report, run = literal_check(
        monkeypatch, question, value, observation=observation, result={"state": "direct"})
    call.assert_awaited_once()
    assert not report.technical_gaps
    assert run.agent_memory["field_mapping_checks"][0]["state"] == "direct"
    assert report.logical_plan.filters[0].value == value
    assert "verified_filter_values" not in packet


def test_direct_review_keeps_the_original_value_and_operator(monkeypatch):
    call, packet, report, _ = literal_check(
        monkeypatch, "不要查 shade = '红' 的记录", "红", operator="neq",
        observation={}, result={"state": "direct", "codes": ["R"]})
    call.assert_awaited_once()
    assert not report.technical_gaps
    predicate = report.logical_plan.filters[0]
    assert (predicate.operator, predicate.value) == ("neq", "红")
    assert "verified_filter_values" not in packet


@pytest.mark.parametrize("question,observation", [
    ("查 shade = '红' 的记录", None),
    ("红颜色且有库存", {}),
    ("不要查 shade = '红' 的记录", {}),
    ("红颜色且有库存", {"field": "other_ref"}),
    ("红颜色且有库存", {"object": "Other"}),
    ("红颜色且有库存", {"complete": False}),
    ("红颜色且有库存", {"available": False}),
    ("红颜色且有库存", {"values": ["红色", "蓝色"]}),
    ("深红颜色且有库存", {"values": ["红", "深红"]}),
    ("红颜色或蓝颜色且有库存", {}),
    ("红品牌，车型颜色为蓝。", {}),
    ("other_shade = '红'", None),
    ("shade = '红色'", None),
])
def test_unproven_literal_cannot_bypass_review(monkeypatch, question, observation):
    call, packet, report, _ = literal_check(monkeypatch, question, "红", observation=observation)
    call.assert_awaited_once()
    assert report.technical_gaps and "verified_filter_values" not in packet


def test_literal_keeps_conflicts_codebook_and_multiple_values(monkeypatch):
    for attributes in ({"description": "颜色，红=R"}, {"dictionary": [{"text": "红=R"}]}):
        call, packet, report, _ = literal_check(monkeypatch, "红颜色且有库存", "红", observation={},
                                               attributes=attributes, result={"state": "conflict"})
        call.assert_awaited_once()
        assert report.technical_gaps and "verified_filter_values" not in packet
    call, _, report, _ = literal_check(monkeypatch, "红颜色或蓝颜色", ["红", "蓝"],
                                       observation={}, operator="in")
    call.assert_awaited_once()
    assert report.technical_gaps


def test_unmentioned_non_ascii_text_is_not_user_confirmation(monkeypatch):
    _, _, report, _ = literal_check(monkeypatch, "查蓝色记录", "灰", result={"state": "direct"})
    assert report.technical_gaps
    assert not fm.user_literal("灰", "查蓝色", [{"question_id": "灰", "value": "黑"}])
    assert fm.user_literal("2026-02-09", "查2026年2月9日的记录", [])
