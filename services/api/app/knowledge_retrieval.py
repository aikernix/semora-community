"""Shared workbench knowledge preparation, also used by the retrieval test page."""

import asyncio
from dataclasses import dataclass, field
import json
import logging
import re

from . import rule_retrieval as rules
from .wiki_aliases import aliases
from .knowledge_conditions import (
    KEYWORD_PROMPT, RULE_PROMPT, KnowledgeSelection, Need, RuleSelection, needs_for, schedule, specific,
)
from semora_agent.context_budget import encoded_size
from semora_agent.knowledge_budget import KNOWLEDGE_BYTES, review_evidence
from semora_agent.knowledge_retry import retry_knowledge_step
from semora_agent.timeout_policy import task_timeouts
from semora_agent.model import TaskSupersededError
from .knowledge_passages import passage_pages
from semora_contracts import KnowledgeResearchStep


@dataclass
class KnowledgeRetrieval:
    packet: dict
    evidence: list
    discoveries: list
    steps: list = field(default_factory=list)
    pages: dict = field(default_factory=dict)


async def retrieve_knowledge(model, query, kb_ids, *, client, confirmed_answers=None,
                             evidence=None, discoveries=None, field_needs=None, page_cache=None, rules_only=False):
    rules_only = rules_only and not field_needs
    policy = task_timeouts()
    deadline = asyncio.get_running_loop().time() + policy.query_agent_seconds if policy else None
    packet = {"knowledge": []}
    result = KnowledgeRetrieval(packet, evidence if evidence is not None else [],
                               discoveries if discoveries is not None else [])
    keywords = []
    needs = []
    kb_ids = list(dict.fromkeys(kb_ids or []))
    if kb_ids and field_needs:
        needs = list(dict.fromkeys(field_needs))
        keywords = [t for n in needs for t in n.terms]
    elif kb_ids:
        async def extract_keywords():
            schema = RuleSelection if rules_only else KnowledgeSelection
            raw = await model.complete_json(RULE_PROMPT if rules_only else KEYWORD_PROMPT, json.dumps({
                "request": query, "confirmed_answers": confirmed_answers or [],
                "output_contract": schema.model_json_schema(),
            }, ensure_ascii=False))
            if rules_only:
                return RuleSelection.model_validate(raw)
            if isinstance(raw.get("knowledge_keywords"), list):
                raw = {**raw, "knowledge_keywords": list(dict.fromkeys(
                    t.strip() for t in raw["knowledge_keywords"]
                    if isinstance(t, str) and t.strip() and len(t.strip()) <= 64))[:5]}
            legacy = raw.get("knowledge_keywords")
            return KnowledgeSelection.model_validate(raw), legacy if isinstance(legacy, list) else []

        try:
            async with asyncio.timeout_at(deadline):
                selection = await retry_knowledge_step("extract_keywords", extract_keywords, model_call=True)
        except TimeoutError:
            selection = None
        if rules_only:
            # An empty plan intentionally defers all value lookups to the physical fields.
            if selection is None:
                packet["knowledge_warning"] = "口径提取暂不可用，继续本体分析和字段核对"
            else:
                needs = rules.plan(selection.rules)
                keywords = [n.topic for n in needs]
        elif selection:
            plan, legacy = selection
            needs = needs_for(plan, json.dumps([query, confirmed_answers or []], ensure_ascii=False))
            keywords = [n.topic for n in needs] or [t for t in legacy if specific(t)]
        else:
            packet["knowledge_warning"] = "检索词提取暂不可用，按需求原文检索；辅助知识不阻断规划"
            result.steps.append(KnowledgeResearchStep(kind="fallback", tool="knowledge_keywords",
                summary="检索词提取暂不可用，使用需求原文中的词继续检索"))
        if not keywords and not rules_only:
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
        passage_terms = keywords
        candidates = {}
        ranked_by_term = {}
        async def search(term):
            if term in ranked_by_term:
                return
            ranked = ranked_by_term[term] = []
            for kb in kb_ids:
                rows = await retry_knowledge_step(
                    "wiki_search", lambda: client._wiki_search(kb, re.escape(term)), timeout=10,
                )
                if not isinstance(rows, list):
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
                    slug = row.get("slug") if isinstance(row, dict) else None
                    if not isinstance(slug, str) or not slug or row.get("knowledge_base_id", kb) != kb or row.get("kb_id", kb) != kb:
                        continue
                    if not needs:
                        remember(kb, "page", slug)
                    key = (kb, slug)
                    if key not in candidates:
                        candidates[key] = {"terms": [], "title": row.get("title") or slug,
                                           "preview": str(row.get("summary") or ""), "rank": rank}
                    if term not in candidates[key]["terms"]:
                        candidates[key]["terms"].append(term)
                    if not field_needs:
                        names = candidates[key].setdefault("names", [])
                        names.extend(a for a in aliases(row) if a not in names)
                        if row.get("_related_alias") == term.casefold() and term not in names:
                            names.append(term)
                    preview = str(row.get("title") or "") + " " + str(row.get("summary") or "")
                    ranked.append((term.casefold() not in preview.casefold()
                                   and term.casefold() not in {a.casefold() for a in aliases(row)}, rank, key))

        async def read(key):
            kb, slug = key
            if page_cache is not None and page_cache.get(key) is not None:
                cached = page_cache[key]
                if cached.get("knowledge_base_id", kb) == kb and cached.get("kb_id", kb) == kb:
                    result.pages[key] = cached
                    return
            page = await retry_knowledge_step(
                "wiki_read_page", lambda: client._wiki_page(kb, slug), timeout=10,
            )
            if not isinstance(page, dict) or page.get("knowledge_base_id", kb) != kb or page.get("kb_id", kb) != kb or not isinstance(page.get("content") or page.get("summary") or "", str):
                page = None
            result.pages[(kb, slug)] = page
            if page_cache is not None and page is not None:
                page_cache[key] = page
            if page is None:
                packet["knowledge_warning"] = "部分页面暂不可用，已保留入口供按需补读"
                result.steps.append(KnowledgeResearchStep(kind="page", tool="wiki_read_page",
                    status="unavailable", summary=f"页面“{slug}”暂不可用，保留其他证据"))
                return

        def details(key):
            page = result.pages[key] or {}
            title = page.get("title") or candidates[key]["title"]
            if not field_needs:
                title = "\n".join(dict.fromkeys([title, *aliases(page), *candidates[key].get("names", [])]))
            return (title,
                    page.get("content") or page.get("summary") or "")

        for term in keywords:
            await search(term)
        if needs:
            first_limit = len(needs) if rules_only else max(3, len(needs))
            if rules_only:
                # Keep competing definitions for an alias, within the shared read budget.
                exact = {term.casefold() for term in keywords}
                matches = sum(any(a.strip().casefold() in exact for a in row.get("names", []))
                              for row in candidates.values())
                first_limit = min(rules.MAX_READS, max(first_limit, matches))
            for key in schedule(needs, candidates, set(), first_limit):
                await read(key)
            missing = [n for n in needs if not any(
                result.pages[key] and (n.score(details(key)[0], "") if rules_only
                                       else n.covered(*details(key))) for key in result.pages)]
            if missing and not field_needs:
                result.steps.append(KnowledgeResearchStep(kind="supplement", tool="wiki_search",
                    summary="补充检索：" + "、".join(n.value or n.topic for n in missing)))
                for need in missing:
                    for term in need.terms:
                        await search(term)
                remaining = rules.MAX_READS - len(result.pages) if rules_only else len(missing) + 1
                for key in schedule(missing, candidates, set(result.pages), remaining):
                    await read(key)
            if rules_only:
                selected = rules.rank_pages(needs, result.pages, details)
            else:
                selected = [key for key, page in result.pages.items()
                            if page and any(n.covered(*details(key)) for n in needs)]
                # Prefer evidence covering multiple conditions over unrelated uses of a generic rule.
                matches = {key: {n for n in needs if n.covered(*details(key))} for key in selected}
                selected = [key for key in selected if not any(
                    matches[key] < matches[other] and not any(
                        n.topic in details(key)[0] for n in matches[key]) for other in selected)]
            passage_terms = list(dict.fromkeys(t for n in needs for t in n.terms))
            packet["knowledge_keywords"] = list(ranked_by_term)
        else:
            selected = []
            for ranked in ranked_by_term.values():
                if ranked:
                    best = min(ranked)[2]
                    if best not in selected and len(selected) < 3:
                        selected.append(best)
            for _, _, key in sorted(entry for ranked in ranked_by_term.values() for entry in ranked):
                if key not in selected and len(selected) < 3:
                    selected.append(key)
            for key in candidates:
                if key in selected:
                    await read(key)
        if len(candidates) > len(selected):
            packet["knowledge_candidates_remaining"] = len(candidates) - len(selected)
        hints = []
        for _, _, (kb, slug) in sorted(
            set(entry for ranked in ranked_by_term.values() for entry in ranked)
        ):
            info = {k: candidates[(kb, slug)][k] for k in ("title", "terms")}
            if needs and ((kb, slug) in result.pages and result.pages[(kb, slug)] is not None):
                continue
            hint = {"knowledge_base_id": kb, "slug": slug, **info}
            if (kb, slug) not in selected and hint not in hints and encoded_size([*hints, hint]) <= 2_000:
                hints.append(hint)
                remember(kb, "page", slug)
        if hints:
            packet["knowledge_candidates"] = hints
        for position, (kb, slug) in enumerate(selected):
            page = result.pages[(kb, slug)]
            if not page:
                continue
            try:
                remember(kb, "page", slug)
                for link in (page.get("out_links") or []) + (page.get("in_links") or []):
                    remember(kb, "page", link.get("slug") if isinstance(link, dict) else link)
                for source in page.get("source_refs") or []:
                    if isinstance(source, str):
                        remember(kb, "source", source)
                reference = client._page_evidence(kb, {**page, "slug": slug})
                if not any(e.knowledge_base_id == kb and e.locator == reference.locator for e in result.evidence):
                    result.evidence.append(reference)
                title = page.get("title") or candidates[(kb, slug)]["title"]
                if rules_only:
                    previous = [{"title": r["title"], "content": r["content"]} for r in packet["knowledge"]]
                    snippet, oversized = await asyncio.to_thread(
                        rules.excerpt, title, page.get("content") or page.get("summary") or "",
                        needs, previous, len(selected) - position)
                    if not snippet:
                        packet["knowledge_warning"] = "有口径原文无法完整放入摘要，可按来源补读"
                        continue
                    passages, chosen = [snippet], [0]
                else:
                    passages, oversized = passage_pages(page.get("content") or page.get("summary"), passage_terms)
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
                    "chunk_refs": page.get("chunk_refs") or [],
                }
                admitted = []
                for index in chosen:
                    content = "\n\n".join([*admitted, passages[index]])
                    wire = [{"title": r["title"], "content": r["content"]} for r in packet["knowledge"]]
                    if encoded_size([*wire, {"title": row["title"], "content": content}]) <= KNOWLEDGE_BYTES:
                        admitted.append(passages[index])
                row["content"] = "\n\n".join(admitted)
                if rules_only and oversized:
                    row["pending_confirmation"] = True
                elif oversized or len(admitted) < len(chosen):
                    row["pending_confirmation"] = True
                    packet["knowledge_warning"] = "部分原文片段需要逐项补读；关键编码无法核实时应明确提示"
                packet["knowledge"].append(row)
                result.steps.append(KnowledgeResearchStep(kind="page", tool="wiki_read_page",
                    summary=f"读取“{slug}”，保留相关原文和来源引用"))
            except TaskSupersededError:
                raise
            except Exception:
                logging.getLogger(__name__).exception("Could not process knowledge page")
                packet["knowledge_warning"] = "个别知识页面处理异常，已保留其他页面。"
        if needs:
            missing = [n.topic + (f"（{n.value}）" if n.value else "") for n in needs
                       if not any(n.covered(details((row["knowledge_base_id"], row["slug"]))[0], row["content"])
                                  for row in packet["knowledge"])]
            if missing:
                packet["knowledge_unverified"] = missing
                result.steps.append(KnowledgeResearchStep(kind="coverage", tool="wiki_search",
                    summary="未核实条件：" + "、".join(missing)))
    try:
        async with asyncio.timeout_at(deadline):
            await collect()
    except TimeoutError:
        packet["knowledge_warning"] = "知识检索达到任务等待时限，已保留取得的证据。"
    except TaskSupersededError:
        raise
    except Exception:
        logging.getLogger(__name__).exception("Partial knowledge retrieval")
        packet["knowledge_warning"] = "辅助知识准备未全部完成，保留已取得证据；不阻断基于本体与用户口径的规划"
    return result
