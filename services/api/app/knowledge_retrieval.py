"""Shared workbench knowledge preparation, also used by the retrieval test page."""

from dataclasses import dataclass, field
import json
import re

from pydantic import BaseModel, Field
from semora_agent.context_budget import encoded_size
from semora_agent.knowledge_budget import KNOWLEDGE_BYTES, review_evidence
from semora_agent.knowledge_retry import retry_knowledge_step
from semora_agent.model import TaskSupersededError
from .knowledge_passages import passage_pages
from semora_contracts import KnowledgeResearchStep


KEYWORD_PROMPT = "【任务】从需求与确认口径提取需要查询定义的核心词。\n【要求】按需要决定数量，最多5个不同词，不凑数量，每项一个独立检索词，不拼接查询表达式。\n【输出】按给定JSON契约返回knowledge_keywords。"


class KnowledgeSelection(BaseModel):
    knowledge_keywords: list[str] = Field(
        default_factory=list, max_length=5,
        description="按当前需求决定所需数量，最多5个不同的核心检索词，每项单独检索。",
    )


@dataclass
class KnowledgeRetrieval:
    packet: dict
    evidence: list
    discoveries: list
    steps: list = field(default_factory=list)
    pages: dict = field(default_factory=dict)


async def retrieve_knowledge(model, query, kb_ids, *, client, confirmed_answers=None,
                             evidence=None, discoveries=None):
    packet = {"knowledge": []}
    result = KnowledgeRetrieval(packet, evidence if evidence is not None else [],
                               discoveries if discoveries is not None else [])
    keywords = []
    kb_ids = list(dict.fromkeys(kb_ids or []))
    if kb_ids:
        async def extract_keywords():
            raw = await model.complete_json(KEYWORD_PROMPT, json.dumps({
                "request": query, "confirmed_answers": confirmed_answers or [],
                "output_contract": KnowledgeSelection.model_json_schema(),
            }, ensure_ascii=False))
            if isinstance(raw.get("knowledge_keywords"), list):
                raw = {**raw, "knowledge_keywords": list(dict.fromkeys(
                    t.strip() for t in raw["knowledge_keywords"]
                    if isinstance(t, str) and t.strip() and len(t.strip()) <= 64))[:5]}
            return KnowledgeSelection.model_validate(raw).knowledge_keywords

        keywords = await retry_knowledge_step("extract_keywords", extract_keywords, model_call=True)
        if keywords is None:
            packet["knowledge_warning"] = "检索词提取暂不可用，按需求原文检索；辅助知识不阻断规划"
            result.steps.append(KnowledgeResearchStep(kind="fallback", tool="knowledge_keywords",
                summary="检索词提取暂不可用，使用需求原文中的词继续检索"))
        if not keywords:
            keywords = list(dict.fromkeys(re.findall(r"[\u4e00-\u9fffA-Za-z0-9_+-]{2,64}", query)))[:5]
    keywords = list(dict.fromkeys(t.strip() for t in keywords if t.strip() and len(t.strip()) <= 64))
    packet["knowledge_keywords"] = keywords
    packet["knowledge_retrieval"] = []
    result.steps.append(KnowledgeResearchStep(kind="keywords", tool="knowledge_keywords",
        summary="检索词：" + "、".join(keywords) if keywords else "本次没有需要检索的关键词"))

    def remember(kb, kind, ref):
        value = {"kb_id": kb, "kind": kind, "ref": ref}
        if ref and value not in result.discoveries:
            result.discoveries.append(value)

    async def collect():
        candidates = {}
        ranked_by_term = {}
        for term in keywords:
            ranked = ranked_by_term[term] = []
            for kb in kb_ids:
                rows = await retry_knowledge_step(
                    "wiki_search", lambda: client._wiki_search(kb, re.escape(term)), timeout=10,
                )
                if rows is None:
                    packet["knowledge_retrieval"].append({"keyword": term, "knowledge_base_id": kb, "state": "unavailable"})
                    packet["knowledge_warning"] = "部分关键词检索暂不可用；已保留其他检索结果，未将检索失败视为业务缺口"
                    result.steps.append(KnowledgeResearchStep(kind="search", tool="wiki_search", status="unavailable",
                        summary=f"检索“{term}”暂不可用，继续其他关键词"))
                    continue
                packet["knowledge_retrieval"].append({"keyword": term, "knowledge_base_id": kb,
                                                       "state": "completed", "count": len(rows)})
                result.steps.append(KnowledgeResearchStep(kind="search", tool="wiki_search",
                    summary=f"检索“{term}”，找到 {len(rows)} 个页面"))
                for rank, row in enumerate(rows):
                    slug = row.get("slug")
                    if not slug:
                        continue
                    remember(kb, "page", slug)
                    key = (kb, slug)
                    if key not in candidates:
                        candidates[key] = {"terms": [], "title": row.get("title") or slug}
                    if term not in candidates[key]["terms"]:
                        candidates[key]["terms"].append(term)
                    preview = str(row.get("title") or "") + " " + str(row.get("summary") or "")
                    ranked.append((term.casefold() not in preview.casefold(), rank, key))
        selected = []
        for ranked in ranked_by_term.values():
            if ranked:
                best = min(ranked)[2]
                if best not in selected and len(selected) < 3:
                    selected.append(best)
        for _, _, key in sorted(entry for ranked in ranked_by_term.values() for entry in ranked):
            if key not in selected and len(selected) < 3:
                selected.append(key)
        if len(candidates) > len(selected):
            packet["knowledge_candidates_remaining"] = len(candidates) - len(selected)
        hints = []
        for _, _, (kb, slug) in sorted(
            set(entry for ranked in ranked_by_term.values() for entry in ranked)
        ):
            info = candidates[(kb, slug)]
            hint = {"knowledge_base_id": kb, "slug": slug, **info}
            if (kb, slug) not in selected and hint not in hints and encoded_size([*hints, hint]) <= 2_000:
                hints.append(hint)
        if hints:
            packet["knowledge_candidates"] = hints
        for kb, slug in candidates:
            if (kb, slug) not in selected:
                continue
            page = await retry_knowledge_step(
                "wiki_read_page", lambda: client._wiki_page(kb, slug), timeout=10,
            )
            result.pages[(kb, slug)] = page
            if page is None:
                packet["knowledge_warning"] = "部分页面暂不可用，已保留入口供按需补读"
                result.steps.append(KnowledgeResearchStep(kind="page", tool="wiki_read_page",
                    status="unavailable", summary=f"页面“{slug}”暂不可用，保留其他证据"))
                continue
            for link in (page.get("out_links") or []) + (page.get("in_links") or []):
                remember(kb, "page", link.get("slug") if isinstance(link, dict) else link)
            for source in page.get("source_refs") or []:
                if isinstance(source, str):
                    remember(kb, "source", source)
            reference = client._page_evidence(kb, {**page, "slug": slug})
            if not any(e.knowledge_base_id == kb and e.locator == reference.locator for e in result.evidence):
                result.evidence.append(reference)
            passages, oversized = passage_pages(page.get("content") or page.get("summary"), keywords)
            chosen = list(range(len(passages)))
            if len(passages) > 1:
                chosen = await review_evidence(model, passages, query, confirmed_answers or [])
            row = {
                "knowledge_base_id": kb, "slug": slug,
                "title": page.get("title") or candidates[(kb, slug)]["title"],
                "revision": reference.revision,
                "content": "", "excerpted": True,
                "read_more": {"knowledge_base_id": kb, "slug": slug},
                "links": page.get("out_links") or [], "source_refs": page.get("source_refs") or [],
            }
            admitted = []
            for index in chosen:
                content = "\n\n".join([*admitted, passages[index]])
                wire = [{"title": r["title"], "content": r["content"]} for r in packet["knowledge"]]
                if encoded_size([*wire, {"title": row["title"], "content": content}]) <= KNOWLEDGE_BYTES:
                    admitted.append(passages[index])
            row["content"] = "\n\n".join(admitted)
            if oversized or len(admitted) < len(chosen):
                row["pending_confirmation"] = True
                packet["knowledge_warning"] = "部分原文片段需要逐项补读；关键编码无法核实时应明确提示"
            packet["knowledge"].append(row)
            result.steps.append(KnowledgeResearchStep(kind="page", tool="wiki_read_page",
                summary=f"读取“{slug}”，保留相关原文和来源引用"))
    try:
        await collect()
    except TaskSupersededError:
        raise
    except Exception:
        packet["knowledge_warning"] = "辅助知识准备未全部完成，保留已取得证据；不阻断基于本体与用户口径的规划"
    return result
