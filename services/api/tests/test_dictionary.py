import asyncio
import io
import json
from unittest.mock import AsyncMock

from app import dictionary_context as context
from app.dictionary_analysis import LIMIT, analyze
from app.excel_reader import Sheet, read_excel
from openpyxl import Workbook


def test_sheets_and_format():
    book = Workbook()
    book.active["C4"] = 1
    book.active["C4"].number_format = "00"
    book.create_sheet("next")["A1"] = "  X=开通；Y=关闭"
    book.create_sheet("empty")
    buf = io.BytesIO()
    book.save(buf)
    sheets = read_excel(buf.getvalue(), "source.xlsx")
    assert [s.rows for s in sheets] == [{4: {"C": "01"}}, {1: {"A": "  X=开通；Y=关闭"}}, {}]


def test_field_scope(monkeypatch):
    obj = dict(
        name="thing", table="x.t", dataSourceId="s", properties=[dict(name="c", column="code")]
    )

    def entries(source, columns, labels, *, content):
        assert source == "s" and columns == {"code"} and content
        return [
            ("other.t", " CoDe ", "状态", "02=启用"),
            (None, " code ", "状态", "03=启用"),
            (None, "db.t.CODE", "状态", "04=启用"),
            (None, "code_x", "状态", "不匹配"),
            (None, "co de", "状态", "不匹配"),
            ("x.t", "code", "状态", "01=启用"),
        ]

    monkeypatch.setattr(context, "entries", entries)
    fields = {"thing.c": (obj, obj["properties"][0])}
    assert context.lookup(fields, ["thing.c"], None)["thing.c"] == [
        {"title": "状态", "source_table": "other.t", "text": "02=启用"},
        {"title": "状态", "source_table": None, "text": "03=启用"},
        {"title": "状态", "source_table": "db.t", "text": "04=启用"},
        {"title": "状态", "source_table": "x.t", "text": "01=启用"},
    ]


def test_large_snippet():
    lines = [f"{i:05}=其他" for i in range(1999)] + ["01999=目标"]
    records = [{"title": "类别", "text": "；".join(lines)}]
    pages = list(context.pages(records, "目标", "统计目标", byte_limit=2048))
    assert len(pages) > 1
    assert "01999=目标" in pages[0][0]["text"].splitlines()
    recovered = [
        line
        for page in pages
        for row in page
        for line in row["text"].removeprefix(context.PARTIAL).splitlines()
    ]
    assert sorted(recovered) == lines


def extract(*items, skip=()):
    return dict(action="extract", items=items, skip_rows=list(skip))


def item(a, b, code="B", meaning=None, **refs):
    refs.update(code_cell=f"{code}{a}", meaning_cell=f"{meaning or code}{a}")
    return dict(start_row=a, end_row=b, **refs)


def run(sheet, *plans):
    model = AsyncMock()
    model.complete_json.side_effect = plans
    stats = {}
    rows = asyncio.run(analyze(model, [sheet], stats))
    return rows, stats, [json.loads(call.args[1]) for call in model.complete_json.call_args_list]


def test_long_original_and_unmapped():
    content = "001=开通；" * 4000
    records, stats, calls = run(
        Sheet("demo", {5: {"F": "状态", "G": content}}), extract(item(5, 5, "G", title="状态"))
    )
    assert stats["requests"] == 1 and content not in str(calls)
    assert all(len(r["content"].encode()) <= LIMIT for r in records)
    assert "".join(r["content"] for r in records) == "状态 | " + content
    assert len({r["source_location"] for r in records}) == len(records)
    assert all(r["column_name"] is r["table_name"] is None for r in records)


def test_empty_and_non_dictionary():
    assert run(Sheet("empty", {}))[2] == []
    rows, stats, _ = run(Sheet("a", {1: {"A": "修订记录"}}), dict(action="skip", reason="版本目录"))
    assert not rows and stats["sheets"][0]["status"] == "已跳过"


def test_possible_pair_rechecked_before_skip():
    plan = dict(action="skip", reason="导航")
    rows, stats, _ = run(Sheet("a", {1: {"A": "01", "B": "开"}}), plan, plan)
    assert stats["requests"] == 2 and stats["failed"] == 0
    assert not rows


def test_failed_batch_cannot_publish_unverified_rows():
    rows, stats, _ = run(Sheet("x", {1: {"B": "00=保留"}}), TimeoutError(), TimeoutError())
    assert stats["failed"] == 1 and not rows


def test_parallel_codebooks_title_correction():
    sheet = Sheet(
        "codes",
        {
            1: {"A": "库存状态", "D": "审核结果"},
            2: {"A": "01", "B": "有货", "D": "01", "E": "通过"},
            3: {"A": "02", "B": "缺货", "D": "02", "E": "驳回"},
        },
    )

    def plan(left, right):
        return extract(
            item(2, 3, "A", "B", title=left, columns=["A", "B"]),
            item(2, 3, "D", "E", title=right, columns=["D", "E"]),
            skip=[1],
        )

    rows, stats, _ = run(sheet, plan("审核结果", "库存状态"), plan("库存状态", "审核结果"))
    assert stats["requests"] == 2
    assert [(r["title"], r["content"]) for r in rows] == [
        ("库存状态", "01 | 有货\n02 | 缺货"),
        ("审核结果", "01 | 通过\n02 | 驳回"),
    ]


def test_merged_label_across_batch_boundary():
    book = Workbook()
    ws = book.active
    ws["A1"] = "渠道"
    ws.merge_cells("A1:A125")
    for i in range(1, 127):
        ws.cell(i, 2, f"{i:03}")
    buf = io.BytesIO()
    book.save(buf)
    (sheet,) = read_excel(buf.getvalue(), "labels.xlsx")
    assert sheet.rows[121] == {"B": "121"} and sheet.effective(121)["A"] == "渠道"
    assert "A" not in sheet.effective(126)
    rows, _, calls = run(
        sheet,
        extract(item(1, 120, title="渠道")),
        extract(item(121, 125, inherit=True), item(126, 126)),
    )
    assert calls[1]["previous"][0]["title"] == "渠道"
    assert rows[0]["content"].endswith("125") and len(rows) == 2


def test_hidden_dictionary_after_skipped_batch():
    data = {i: {"A": "修订"} for i in range(1, 121)}
    data[121] = {"A": "db.s.t.mode", "B": "渠道", "C": "01=到店"}
    rows, stats, _ = run(
        Sheet("目录", data),
        dict(action="skip", reason="修订"),
        extract(item(121, 121, "C", title="渠道", column_name="db.s.t.mode")),
    )
    assert stats["requests"] == 2
    assert (rows[0]["original_name"], rows[0]["column_name"], rows[0]["table_name"]) == (
        "db.s.t.mode",
        "mode",
        "db.s.t",
    )


def test_header_and_distinct_fields():
    sheet = Sheet(
        "sheet",
        {
            1: {"A": "字段", "B": "名称"},
            2: {"A": "code", "B": "状态", "C": "1=可用"},
            3: {"A": "code", "B": "状态", "C": "0=不可用"},
        },
    )
    rows, _, _ = run(sheet, extract(item(2, 3, "C", title="状态", column_name="code"), skip=[1]))
    assert rows[0]["title"] == "状态" and rows[0]["column_name"] == "code"


def test_mixed_descriptions_are_verified_not_stored_as_identifiers():
    sheet = Sheet(
        "表",
        {
            1: {"A": "表名：cus.customer_info（客户基本信息表）"},
            2: {"A": "字段名称：gender_cd（客户性别）", "B": "M-男；F-女"},
            3: {"A": "客户等级对应数据库字段为 LVL", "B": "001=普通；002=其他"},
        },
    )
    plan = extract(
        item(2, 2, title="客户性别", column_name="gender_cd", table_name="cus.customer_info"),
        item(3, 3, title="客户等级", column_name="LVL", table_name="cus.customer_info"),
        skip=[1],
    )
    rows, stats, _ = run(sheet, plan)
    assert stats["requests"] == 1
    assert [(r["title"], r["table_name"], r["column_name"]) for r in rows] == [
        ("客户性别", "cus.customer_info", "gender_cd"),
        ("客户等级", "cus.customer_info", "LVL"),
    ]
    assert rows[1]["content"] == "客户等级对应数据库字段为 LVL | 001=普通；002=其他"


def test_rejected_identifiers_do_not_replace_original():
    sheet = Sheet(
        "状态",
        {
            1: {"A": "demo.items.order_state", "B": "订单状态", "C": "02=发货"},
            2: {"A": "users.state", "B": "用户状态", "C": "01=正常"},
        },
    )
    plan = extract(
        item(1, 1, title="用户状态", table_name="users", column_name="state"),
        item(2, 2, title="用户状态", column_name="state"),
    )
    rows, stats, _ = run(sheet, plan, plan)
    assert stats["requests"] == 2
    assert rows[0]["title"] == "状态" and rows[0]["column_name"] is rows[0]["table_name"] is None
    assert rows[0]["content"].endswith("02=发货")
    assert rows[1]["original_name"] == "users.state"


def test_full_width_description_without_spaces():
    sheet = Sheet("x", {1: {"A": "字段名为gender_cd（客户性别）", "B": "F=女"}})
    rows, _, _ = run(sheet, extract(item(1, 1, title="客户性别", column_name="gender_cd")))
    assert rows[0]["column_name"] == "gender_cd"


def test_isolated_declarations_and_natural_language():
    sheet = Sheet(
        "x",
        {
            1: {"A": "字段：a.kind（发货方式）", "C": "字段：b.kind（支付方式）"},
            2: {"A": "01", "B": "快递", "C": "01", "D": "现金"},
        },
    )
    plan = extract(
        item(2, 2, "A", "B", columns=["A", "B"], title="发货方式", column_name="a.kind"),
        item(2, 2, "C", "D", columns=["C", "D"], title="支付方式", column_name="b.kind"),
        skip=[1],
    )
    rows, _, _ = run(sheet, plan)
    assert [(r["content"], r["table_name"]) for r in rows] == [
        ("01 | 快递", "a"),
        ("01 | 现金", "b"),
    ]


def test_generic_qualified_and_shared_fields(monkeypatch):
    objects = [
        dict(name=n, table=n, properties=[dict(name="code", column="code")])
        for n in ("a", "b")
    ]

    def entries(source, columns, labels, *, content):
        assert source == "s" and columns == labels == {"code"} and content
        return [(None, "code", "类别", "01=通用"), (None, None, "code", "含义不明确")]

    monkeypatch.setattr(context, "entries", entries)
    fields = {obj["name"] + ".code": (obj, obj["properties"][0]) for obj in objects}
    result = context.lookup(fields, ["a.code", "b.code", "a.code"], "s")
    shared = [{"title": "类别", "source_table": None, "text": "01=通用"}]
    assert result == {"a.code": shared, "b.code": shared}


def test_sheet_heading_is_shared_but_sample_and_other_sheet_are_not():
    data = {1: {"A": "表名：shop.orders（订单）"}}
    data.update({i: {"A": "status_cd", "B": f"{i}"} for i in range(2, 122)})
    name = dict(title="", table_name="shop.orders", column_name="status_cd")
    rows, stats, _ = run(
        Sheet("test", data),
        extract(item(2, 120, **name), skip=[1]),
        extract(item(121, 121, **name)),
    )
    assert stats["requests"] == 2 and rows[-1]["table_name"] == "shop.orders"
    plan = extract(item(1, 1, **name))
    rows, _, _ = run(Sheet("other", {1: {"A": "status_cd", "B": "1=正常"}}), plan, plan)
    assert rows[0]["table_name"] is None


def test_mixed_cell_embedded_field_and_previews_do_not_change_codes():
    text = "分类字段：demo.product.kind（产品种类）"
    choices = "；".join(f"{i:04}=分类{i}" for i in range(1800))
    rows, _, _ = run(
        Sheet("sheet", {1: {"A": text, "B": choices}}),
        extract(item(1, 1, title="产品种类", column_name="kind")),
    )
    assert all(
        r["original_name"] == "demo.product.kind" and r["table_name"] == "demo.product"
        for r in rows
    )
    assert "".join(r["content"] for r in rows) == text + " | " + choices


def test_five_concurrent_sheets_with_ordered_batches():
    active = set()
    starts = {}
    peak = 0

    async def respond(prompt, data):
        nonlocal peak
        batch = json.loads(data)
        name = batch["sheet"]
        starts.setdefault(name, []).append(batch["rows"][0][0])
        assert name not in active
        active.add(name)
        peak = max(peak, len(active))
        await asyncio.sleep(0)
        active.remove(name)
        return {"action": "skip", "reason": "目录"}

    sheets = [Sheet(str(i), {n: {"A": "目录"} for n in range(1, 122)}) for i in range(8)]
    model = AsyncMock()
    model.complete_json.side_effect = respond
    progress = {}
    asyncio.run(analyze(model, sheets, progress))
    assert peak == 5
    assert starts == {s.name: [1, 121] for s in sheets}
    assert progress["verified"] == progress["requests"] == 16


def test_only_mapped_rows_with_original_values():
    sheet = Sheet(
        "fields",
        {
            1: {"A": "日期", "B": "YYYYMMDD"},
            2: {"A": "日期", "B": "99991231=长期有效"},
            3: {"A": "名称"},
        },
    )
    rows, stats, _ = run(sheet, extract(item(2, 2, title="日期"), skip=[1, 3]))
    assert stats["failed"] == 0
    assert [r["content"] for r in rows] == ["日期 | 99991231=长期有效"]


def test_missing_evidence_and_uncertain_batch_do_not_publish():
    sheet = Sheet("fields", {1: {"A": "价格"}, 2: {"A": "双列", "B": "01=是"}})
    for plan in [
        extract(item(1, 1), skip=[2]),
        extract(item(1, 1, code="A2"), skip=[2]),
        dict(action="uncertain", items=[item(1, 2)]),
    ]:
        rows, stats, _ = run(sheet, *([plan] * 6))
        assert not rows and stats["failed"] == 2


def test_declaration_at_batch_end_is_context_only():
    data = {i: {"A": "历史"} for i in range(1, 120)}
    data[120] = {"A": "字段：mode_cd（渠道）"}
    data[121] = {"A": "01", "B": "自提"}
    rows, stats, _ = run(
        Sheet("x", data),
        dict(action="skip", reason="仅声明"),
        extract(item(121, 121, "A", "B", title="渠道", column_name="mode_cd")),
    )
    assert stats["failed"] == 0
    assert [(r["column_name"], r["content"]) for r in rows] == [("mode_cd", "01 | 自提")]


def test_report_only_skipped_mappings_and_ignore_invalid_references():
    sheet = Sheet(
        "分类", {1: {"A": "金额"}, 2: {"A": "方式", "B": "0=注销"}, 3: {"A": "类型", "B": "1=通过"}}
    )
    issue = dict(row=2, field="方式", mapping_cell="B2", reason="原文注明该映射已停用")
    plan = extract(item(3, 3, title="类型"), skip=[1, 2])
    plan["issues"] = [
        issue,
        issue,
        dict(issue, row=1, field="金额", mapping_cell="B1"),
        dict(issue, row=3, field="类型", mapping_cell="B3"),
        dict(issue, field="不存在"),
        dict(issue, mapping_cell="B3"),
        None,
    ]
    rows, stats, _ = run(sheet, plan)
    assert [r["title"] for r in rows] == ["类型"]
    assert stats["requests"] == 1
    assert stats["issues"] == [dict(sheet="分类", row=2, field="方式", reason=issue["reason"])]


def test_report_for_skipped_batch_and_clean_import():
    sheet = Sheet("清单", {5: {"A": "状态", "B": "A=可用"}})
    plan = dict(
        action="skip",
        reason="异常",
        issues=[dict(row=5, field="状态", mapping_cell="B5", reason="定义冲突")],
    )
    rows, stats, _ = run(sheet, plan)
    assert not rows and len(stats["issues"]) == 1
    assert (
        run(Sheet("普通", {1: {"A": "日期"}}), dict(action="skip", reason="无映射"))[1]["issues"]
        == []
    )


def test_invalid_field_does_not_lose_neighbors():
    sheet = Sheet("产品", {i: {"A": f"类型{i}", "B": "0=正常"} for i in [1, 2, 3]})
    plan = extract(item(1, 1), item(2, 2, "Z", title="类型2"), item(3, 3))
    rows, stats, _ = run(sheet, plan, plan)
    assert [r["source_location"] for r in rows] == ["产品!1-1", "产品!3-3"]
    assert stats["failed"] == 1 and stats["issues"][0]["row"] == 2


def test_bad_json_splits_once_and_recovers_one_half():
    from semora_agent.model import ModelError

    sheet = Sheet("颜色", {i: {"A": "颜色", "B": "R=红"} for i in range(1, 5)})
    bad = ModelError("invalid json")
    rows, stats, calls = run(sheet, bad, bad, bad, bad, extract(item(3, 4)))
    assert [len(x["rows"]) for x in calls] == [4, 4, 2, 2, 2]
    assert len(rows) == 1 and rows[0]["source_location"] == "颜色!3-4"
    assert stats["failed"] == 1 and stats["verified"] == 1
    assert stats["done"] == stats["total"] == 2
    assert stats["issues"][0]["end_row"] == 2


def test_transport_exhausted_next_batch_runs():
    from semora_agent.model import ModelTimeoutError

    sheet = Sheet("状态", {i: {"A": "状态", "B": "Y=是"} for i in range(1, 122)})
    rows, stats, calls = run(sheet, ModelTimeoutError("failed"), extract(item(121, 121)))
    assert len(calls) == 2 and not calls[1]["previous"]
    assert rows[0]["source_location"] == "状态!121-121"
    assert "超时" in stats["issues"][0]["reason"]


def test_sheet_failures_isolated(monkeypatch):
    from app import dictionary_analysis as analysis

    chunks, merge = analysis.chunks, analysis.merge

    def fault(sheet):
        if sheet.name == "坏页":
            raise RuntimeError()
        return chunks(sheet)

    def fault_merge(sheet, rows):
        if sheet.name == "坏合并":
            raise ValueError()
        return merge(sheet, rows)

    monkeypatch.setattr(analysis, "chunks", fault)
    monkeypatch.setattr(analysis, "merge", fault_merge)
    model = AsyncMock()
    model.complete_json.return_value = extract(item(1, 1))
    sheets = [Sheet(name, {1: {"B": "01=绿"}}) for name in ("坏页", "坏合并", "正常")]
    stats = {}
    rows = asyncio.run(analyze(model, sheets, stats))
    assert [r["source_location"] for r in rows] == ["正常!1-1"]
    assert [i["sheet"] for i in stats["issues"]] == ["坏页", "坏合并"]


def test_model_retry_limits_with_real_client(monkeypatch):
    import httpx
    from semora_agent import model as client
    from semora_agent.timeout_policy import bind_timeouts
    from semora_contracts import RuntimeTimeouts

    original = httpx.AsyncClient
    calls = []

    def respond(request):
        calls.append(request.extensions["timeout"]["read"])
        if failure == "timeout":
            raise httpx.ReadTimeout("slow")
        if failure == "disconnect":
            raise httpx.ReadError("disconnect")
        if failure == "invalid" or (failure == "mixed" and len(calls) == 1):
            return httpx.Response(200, json={"choices": [{"message": {"content": "invalid"}}]})
        return httpx.Response(503 if failure == "mixed" else failure)

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    monkeypatch.setattr(client, "retry_sleep", AsyncMock())
    model = client.StructuredModel()
    model.base_url = "http://example.invalid"
    model.api_key = "fake"
    for failure in ("timeout", "disconnect", 502, 503, 504, 401, "invalid", "mixed"):
        for retries in (0, 1, 2):
            calls.clear()
            stats = {}
            with bind_timeouts(
                RuntimeTimeouts(
                    model_retries=retries,
                    model_request_seconds=90,
                    relationship_delivery_seconds=90,
                )
            ):
                result = asyncio.run(analyze(model, [Sheet("x", {1: {"A": "00=待定"}})], stats))
            assert not result and stats["failed"] == 1
            assert calls == [90] * (1 if failure == 401 else 1 + retries), (failure, retries, calls)
            assert len(calls) == stats["requests"]
