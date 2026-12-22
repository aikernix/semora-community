from __future__ import annotations

import asyncio
import re
import hashlib
import os
from typing import Any
from urllib.parse import quote

import httpx
from semora_contracts import EvidenceRef, KnowledgeResearchResult, KnowledgeResearchStep


class KnowledgeCoreError(RuntimeError):
    pass


class WeKnoraClient:
    provider = "weknora"

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("WEKNORA_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.getenv("WEKNORA_API_KEY", "")
        self._transport = transport

    def _ensure_configured(self) -> None:
        if not self.base_url or not self.api_key:
            raise KnowledgeCoreError("知识服务尚未初始化，请联系管理员检查联合安装配置")

    @staticmethod
    def _unwrap(payload: Any) -> Any:
        if not isinstance(payload, dict):
            raise KnowledgeCoreError("WeKnora 返回了无效响应")
        if payload.get("success") is False:
            error = payload.get("error")
            if isinstance(error, dict):
                message = error.get("message") or error.get("code")
            else:
                message = payload.get("message") or error
            raise KnowledgeCoreError(f"WeKnora 请求失败：{message or 'unknown error'}")
        return payload.get("data") if "data" in payload else payload

    async def _request(self, method: str, endpoint: str, **kwargs: Any) -> Any:
        self._ensure_configured()
        headers = dict(kwargs.pop("headers", {}))
        headers.update({"X-API-Key": self.api_key, "Accept": "application/json"})
        from semora_agent.timeout_policy import task_timeouts
        policy = task_timeouts()
        try:
            async with httpx.AsyncClient(timeout=policy.model_request_seconds if policy else 60,
                                         transport=self._transport) as client:
                response = await client.request(
                    method,
                    f"{self.base_url}/{endpoint.lstrip('/')}",
                    headers=headers,
                    **kwargs,
                )
                response.raise_for_status()
                if response.status_code == 204:
                    return {}, {}
                payload = response.json()
                return self._unwrap(payload), payload
        except KnowledgeCoreError:
            raise
        except httpx.HTTPStatusError as exc:
            detail = ""
            try:
                body = exc.response.json()
                error = body.get("error") if isinstance(body, dict) else None
                if isinstance(error, dict):
                    detail = str(error.get("message") or error.get("code") or "")
                elif isinstance(body, dict):
                    detail = str(body.get("message") or "")
            except ValueError:
                pass
            raise KnowledgeCoreError(f"WeKnora HTTP {exc.response.status_code} {detail}".strip()) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise KnowledgeCoreError(f"WeKnora 请求失败：{type(exc).__name__}") from exc

    async def status(self) -> dict[str, Any]:
        rows = await self.list_knowledge_bases()
        return {
            "provider": self.provider,
            "status": "ready",
            "knowledge_bases": len(rows),
            "instance_url": self.base_url.removesuffix("/api/v1"),
            "agent_id": "semora-workbench-knowledge-retrieval",
            "api_key_configured": bool(self.api_key),
        }

    async def list_knowledge_bases(self) -> list[dict[str, Any]]:
        data, _ = await self._request("GET", "/knowledge-bases")
        rows = data if isinstance(data, list) else []
        return [
            {
                "id": str(row.get("id", "")),
                "name": row.get("name") or "未命名知识库",
                "description": row.get("description") or "",
                "documents": row.get("knowledge_count", 0),
                "wiki": bool((row.get("indexing_strategy") or {}).get("wiki_enabled")),
                "type": row.get("type", "document"),
                "chunks": row.get("chunk_count", 0),
                "status": "processing" if row.get("is_processing") else "ready",
                "provider": self.provider,
            }
            for row in rows
            if isinstance(row, dict)
        ]

    async def create_knowledge_base(self, name: str, description: str, model_id: str | None = None) -> dict[str, Any]:
        if not model_id:
            data, _ = await self._request("POST", "/knowledge-bases", json={
                "name": name, "description": description,
            })
            return data if isinstance(data, dict) else {}
        data, _ = await self._request(
            "POST", "/knowledge-bases", json={
                "name": name, "description": description, "type": "document",
                "summary_model_id": model_id, "wiki_config": {"auto_generate": True},
                "indexing_strategy": {"wiki_enabled": True, "graph_enabled": False,
                                      "keyword_enabled": False, "vector_enabled": False},
            }
        )
        return data if isinstance(data, dict) else {}

    async def list_knowledge(self, kb_id: str, page: int, page_size: int) -> dict[str, Any]:
        data, envelope = await self._request(
            "GET",
            f"/knowledge-bases/{kb_id}/knowledge",
            params={"page": page, "page_size": page_size},
        )
        return {
            "documents": data if isinstance(data, list) else [],
            "total": envelope.get("total", len(data) if isinstance(data, list) else 0),
            "page": envelope.get("page", page),
            "page_size": envelope.get("page_size", page_size),
        }

    async def get_knowledge(self, document_id: str) -> dict[str, Any]:
        data, _ = await self._request("GET", f"/knowledge/{document_id}")
        return data if isinstance(data, dict) else {}

    async def get_document_chunks(self, document_id: str) -> dict[str, Any]:
        document = await self.get_knowledge(document_id)
        data, _ = await self._request(
            "GET", f"/chunks/{document_id}", params={"page": 1, "page_size": 1000}
        )
        return {"document": document, "chunks": data if isinstance(data, list) else []}

    async def retry_document(self, document_id: str) -> dict[str, Any]:
        data, _ = await self._request("POST", f"/knowledge/{document_id}/reparse")
        return data if isinstance(data, dict) else {"document_id": document_id, "state": "queued"}

    async def download_document(self, document_id: str) -> tuple[bytes, str, str, str]:
        document = await self.get_knowledge(document_id)
        try:
            async with httpx.AsyncClient(timeout=60, transport=self._transport) as client:
                response = await client.get(f"{self.base_url}/knowledge/{document_id}/download",
                                            headers={"X-API-Key": self.api_key})
                response.raise_for_status()
                content = response.content
        except httpx.HTTPError as exc:
            raise KnowledgeCoreError("无法下载该文档") from exc
        return (content, document.get("file_name") or "document", "application/octet-stream",
                hashlib.sha256(content).hexdigest())

    async def upload_document(self, kb_id: str, filename: str, content: bytes, content_type: str) -> dict[str, Any]:
        data, _ = await self._request(
            "POST",
            f"/knowledge-bases/{kb_id}/knowledge/file",
            files={"file": (filename, content, content_type or "application/octet-stream")},
            data={"enable_multimodel": "false"},
        )
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _map_evidence(rows: list[Any], selected_ids: list[str]) -> list[EvidenceRef]:
        evidence: list[EvidenceRef] = []
        seen: set[str] = set()
        for index, item in enumerate(rows):
            if not isinstance(item, dict):
                continue
            metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
            chunk_index = int(item.get("chunk_index") or 0)
            chunk_id = str(item.get("id") or item.get("chunk_id") or f"weknora-result-{index}")
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            evidence.append(
                EvidenceRef(
                    knowledge_base_id=str(
                        item.get("knowledge_base_id")
                        or item.get("kb_id")
                        or (selected_ids[0] if len(selected_ids) == 1 else "weknora")
                    ),
                    document_id=str(item.get("knowledge_id") or item.get("document_id") or ""),
                    chunk_id=chunk_id,
                    locator=str(item.get("locator") or f"分块 {chunk_index + 1}"),
                    revision=str(metadata.get("revision") or item.get("updated_at") or "current"),
                    title=str(item.get("knowledge_title") or item.get("knowledge_filename") or "知识文档"),
                    summary=str(item.get("content") or item.get("excerpt") or "")[:1200],
                )
            )
        return evidence

    async def _wiki_search(self, kb_id: str, query: str, limit: int = 10) -> list[dict[str, Any]]:
        from .wiki_aliases import aliases

        # Callers escape the literal for the core regex endpoint. The page list
        # uses SQL literal matching instead and includes the aliases column.
        term = re.sub(r"\\(.)", r"\1", query).strip().casefold()
        path = f"/knowledgebase/{kb_id}/wiki/"
        async def by_alias():
            try:
                data, _ = await self._request("GET", path + "pages", timeout=3, params={
                    "query": term, "status": "published", "page": 1, "page_size": 50})
                return data.get("pages", []) if isinstance(data, dict) else []
            except KnowledgeCoreError:
                return []

        full, extra = await asyncio.gather(
            self._request("GET", path + "search", params={"q": query, "limit": limit}),
            by_alias(), return_exceptions=True)
        if isinstance(full, BaseException):
            if not isinstance(full, KnowledgeCoreError) or not extra:
                raise full
            data = []
        else:
            data, _ = full
        rows = (data.get("pages") or data.get("results") or []) if isinstance(data, dict) else data
        ranked = {}
        for group, alias_only in ((rows, False), (extra, True)):
            for item in group if isinstance(group, list) else []:
                if (not isinstance(item, dict) or not item.get("slug")
                        or item.get("knowledge_base_id", kb_id) != kb_id or item.get("kb_id", kb_id) != kb_id
                        or item.get("status", "published") != "published" or item.get("deleted_at")):
                    continue
                title = (item.get("title") or "").strip().casefold()
                names = [x.strip().casefold() for x in aliases(item)]
                score = (4 if term == title else 3 if term in names else 2 if term in title
                         else 1 if any(term in x for x in names) else 0)
                if alias_only and not score:
                    continue
                slug = item["slug"]
                if slug not in ranked or score > ranked[slug][0]:
                    ranked[slug] = (score, item)
        # One bounded hop from an entity alias to its companion definitions.
        # Only use a canonical name explicitly present in both the title and aliases.
        stems = []
        for score, page in ranked.values():
            if score == 3 and page.get("page_type") == "entity":
                stems.extend(a for a in aliases(page) if 3 <= len(a) <= 32
                             and page["title"].startswith(a) and a.casefold() != term)
        for stem in sorted(set(stems), key=lambda s: (-len(s), s))[:2]:
            try:
                related, _ = await self._request("GET", path + "search", timeout=2,
                                                 params={"q": re.escape(stem), "limit": 10})
            except KnowledgeCoreError:
                continue
            for page in related.get("pages", []) if isinstance(related, dict) else []:
                if (not isinstance(page, dict) or page.get("page_type") != "concept"
                        or not (page.get("title") or "").startswith(stem)
                        or page.get("knowledge_base_id", kb_id) != kb_id or page.get("kb_id", kb_id) != kb_id
                        or page.get("status", "published") != "published" or page.get("deleted_at")
                        or not page.get("slug")):
                    continue
                if ranked.get(page["slug"], (0,))[0] < 3:
                    ranked[page["slug"]] = (3, {**page, "_related_alias": term})

        order = sorted(ranked.values(), key=lambda pair: (-pair[0], pair[1].get("page_type") != "concept"))
        return [row for _, row in order[:limit]]

    async def _wiki_page(self, kb_id: str, slug: str) -> dict[str, Any]:
        if any(segment in ("", ".", "..") for segment in slug.split("/")):
            raise KnowledgeCoreError("知识页面路径无效")
        data, _ = await self._request(
            "GET",
            f"/knowledgebase/{kb_id}/wiki/pages/{quote(slug, safe='/')}",
        )
        if isinstance(data, dict) and (data.get("knowledge_base_id", kb_id) != kb_id or data.get("kb_id", kb_id) != kb_id):
            raise KnowledgeCoreError("知识页面归属不一致")
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _page_evidence(kb_id: str, page: dict[str, Any]) -> EvidenceRef:
        source_refs = page.get("source_refs") if isinstance(page.get("source_refs"), list) else []
        chunk_refs = page.get("chunk_refs") if isinstance(page.get("chunk_refs"), list) else []
        slug = str(page.get("slug") or "unknown")
        content = str(page.get("content") or page.get("summary") or "")
        return EvidenceRef(
            knowledge_base_id=kb_id,
            document_id=str(source_refs[0] if source_refs else page.get("id") or slug),
            chunk_id=str(chunk_refs[0] if chunk_refs else page.get("id") or slug),
            locator=f"Wiki: {slug}",
            revision=f"v{page.get('version') or 'current'}",
            title=str(page.get("title") or slug),
            summary=content[:1200],
        )

    async def research(self, query: str, kb_ids: list[str] | None = None) -> KnowledgeResearchResult:
        from semora_agent.model import structured_model
        from .knowledge_retrieval import retrieve_knowledge

        selected_ids = list(dict.fromkeys(kb_ids or []))
        if not selected_ids:
            raise KnowledgeCoreError("请先选择需要检索的知识库")
        from semora_agent.timeout_policy import bind_timeouts, task_timeouts
        from .settings import settings_service

        with bind_timeouts(task_timeouts() or settings_service.get().timeouts):
            result = await retrieve_knowledge(structured_model, query, selected_ids, client=self)
        keywords = result.packet["knowledge_keywords"]
        pages = result.packet["knowledge"]
        summary = f"使用 {len(keywords)} 个检索词逐词搜索，读取 {len(pages)} 个相关页面。"
        if missing := result.packet.get("knowledge_unverified"):
            summary += " 未核实条件：" + "、".join(missing) + "。"
        if not pages:
            summary += "本次未取得可用页面，不据此判断知识库没有相关资料。"
        if result.packet.get("knowledge_warning"):
            summary += " 部分检索或读取未完成，已保留其他结果。"
        result.steps.append(KnowledgeResearchStep(kind="completed", summary=summary))
        excerpts = {(item["knowledge_base_id"], f"Wiki: {item['slug']}"): item["content"] for item in pages}
        evidence = [item.model_copy(update={"summary": excerpts.get((item.knowledge_base_id, item.locator), item.summary)[:1200]}) for item in result.evidence]
        return KnowledgeResearchResult(provider=self.provider, agent_id="semora-workbench-knowledge-retrieval",
                                       session_id="", answer=summary, steps=result.steps, evidence=evidence)

    async def search_evidence(self, query: str, kb_ids: list[str] | None = None) -> list[EvidenceRef]:
        selected_ids = kb_ids or []
        data, _ = await self._request(
            "POST",
            "/knowledge-search",
            json={"query": query, "knowledge_base_ids": selected_ids},
        )
        rows = data if isinstance(data, list) else []
        return self._map_evidence(rows, selected_ids)


knowledge_service = WeKnoraClient()
