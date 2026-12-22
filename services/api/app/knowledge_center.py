"""Knowledge management. Only the server may provision models on the bundled engine."""
import asyncio
import hashlib
import hmac
import os
import re
from copy import copy
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

from .knowledge import KnowledgeCoreError, knowledge_service
from .model_settings import structured_model
from .ontology import OntologyCoreError, ontology_service

router = APIRouter(prefix="/api/v1")
_provision = asyncio.Lock()


# Limit the engine catalog to documents. Image and audio ingestion require
# additional models and are intentionally outside the knowledge center.
DOCUMENT_FORMATS = (
    "doc", "docx", "docm", "odt", "rtf", "pdf", "txt", "md", "markdown",
    "xls", "xlsx", "xlsm", "ods", "csv", "ppt", "pptx", "pptm", "odp",
    "json", "html", "htm", "mhtml", "epub", "xmind",
)
LEGACY_FORMATS = ("doc", "docx", "pdf", "txt", "md", "xls", "xlsx", "csv")


@router.get("/knowledge/document-formats")
async def document_formats():
    try:
        engines, _ = await knowledge_service._request("GET", "/system/parser-engines", timeout=5)
    except KnowledgeCoreError:
        # Older deployments may not expose the engine catalog.
        return LEGACY_FORMATS
    if not isinstance(engines, list):
        return LEGACY_FORMATS
    supported = set()
    for engine in engines:
        if not isinstance(engine, dict) or engine.get("Name") not in {"simple", "builtin", "anydoc"}:
            continue
        if engine.get("Available") is True and isinstance(engine.get("FileTypes"), list):
            supported.update(ext.lower() for ext in engine["FileTypes"] if isinstance(ext, str))
    return [ext for ext in DOCUMENT_FORMATS if ext in supported]


def identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise HTTPException(422, "知识库或文档标识无效")
    return value


async def request(method, path, **kwargs):
    try:
        data, _ = await knowledge_service._request(method, path, **kwargs)
        return data
    except KnowledgeCoreError as exc:
        raise HTTPException(502, str(exc)) from exc


def managed_engine():
    trusted = (os.getenv("WEKNORA_BASE_URL") or "http://semora-knowledge:8080/api/v1").rstrip("/")
    return os.getenv("SEMORA_MANAGED_KNOWLEDGE") == "true" and knowledge_service.base_url == trusted


async def system_model():
    # Never send a system credential to an arbitrary URL entered via settings.
    trusted = (os.getenv("WEKNORA_BASE_URL") or "http://semora-knowledge:8080/api/v1").rstrip("/")
    client = copy(knowledge_service)
    if client.base_url != trusted:
        raise HTTPException(503, "知识服务地址与部署配置不一致，已停止同步模型，请管理员核对服务地址")
    model = structured_model
    if not model.configured or not model.model:
        raise HTTPException(409, "请先在「模型与设置」中保存基础模型")
    url, name, key = model.base_url.rstrip("/"), model.model, model.api_key
    # Use a new binding on rotation. Never mutate a model used by an existing job.
    signature = hmac.new(client.api_key.encode(), f"{url}\0{name}\0{key}".encode(),
                         hashlib.sha256).hexdigest()[:24]
    label = f"Semora-{signature}"
    async with _provision:
        try:
            models, _ = await client._request("GET", "/models")
            if not isinstance(models, list):
                raise KnowledgeCoreError("无效的模型列表")
            for row in models:
                if (row.get("display_name") == label and row.get("type") == "KnowledgeQA"
                        and row.get("name") == name and (row.get("parameters") or {}).get("base_url", "").rstrip("/") == url):
                    return row["id"]
            created, _ = await client._request("POST", "/models", json={
                "type": "KnowledgeQA", "source": "remote", "name": name, "display_name": label,
                "parameters": {"provider": "generic", "interface_type": "openai",
                               "base_url": url, "api_key": key},
            })
            return created["id"]
        except (KnowledgeCoreError, KeyError, TypeError) as exc:
            # Upstream validation errors may echo the submitted model body.
            raise HTTPException(502, "同步基础模型失败，请检查知识服务的模型管理权限和模型地址白名单") from exc


async def prepare_upload(kb_id):
    if not managed_engine():
        return
    path = "/knowledge-bases/" + identifier(kb_id)
    kb = await request("GET", path)
    if kb.get("type") != "document":
        raise HTTPException(409, "仅文档知识库支持文件上传")
    model_id = await system_model()
    if kb.get("summary_model_id") != model_id:
        await request("PATCH", path, json={"summary_model_id": model_id})


class BaseInfo(BaseModel):
    name: str = Field(min_length=1, max_length=200, pattern=r"\S")
    description: str = Field(default="", max_length=2000)


@router.patch("/knowledge-bases/{kb_id}")
async def edit(kb_id: str, body: BaseInfo):
    await request("PATCH", "/knowledge-bases/" + identifier(kb_id), json=body.model_dump())
    return {"id": kb_id}


@router.delete("/knowledge-bases/{kb_id}")
async def remove_base(kb_id: str):
    identifier(kb_id)
    try:
        for domain in await ontology_service.list_drafts():
            draft = await ontology_service.get_draft(domain["domain"])
            if kb_id in (draft.get("knowledgeBaseIds") or []):
                raise HTTPException(409, "请先解除该知识库的业务域绑定")
    except OntologyCoreError as exc:
        raise HTTPException(503, "暂时无法核对业务域绑定，请稍后重试") from exc
    await request("DELETE", "/knowledge-bases/" + kb_id)
    return {"id": kb_id}


@router.delete("/knowledge/{doc_id}")
async def remove_document(doc_id: str):
    await request("DELETE", "/knowledge/" + identifier(doc_id))
    return {"id": doc_id}


@router.get("/knowledge/{doc_id}/chunks")
async def chunks(doc_id: str, page: int = Query(1, ge=1)):
    try:
        data, envelope = await knowledge_service._request("GET", "/chunks/" + identifier(doc_id),
                                                         params={"page": page, "page_size": 20})
        return {"chunks": data or [], "total": envelope.get("total", len(data or []))}
    except KnowledgeCoreError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/knowledge-bases/{kb_id}/wiki")
async def wiki(kb_id: str, page: int = Query(1, ge=1), q: str = Query("", max_length=200)):
    path = "/knowledgebase/" + identifier(kb_id) + "/wiki/"
    if q.strip():
        try:
            return {"pages": await knowledge_service._wiki_search(kb_id, re.escape(q.strip()), limit=50)}
        except KnowledgeCoreError as exc:
            raise HTTPException(502, "知识页面检索暂不可用") from exc
    return await request("GET", path + "pages", params={"page": page, "page_size": 20})


@router.get("/knowledge-bases/{kb_id}/wiki/page")
async def wiki_page(kb_id: str, slug: str):
    if any(segment in ("", ".", "..") for segment in slug.split("/")):
        raise HTTPException(422, "知识页面路径无效")
    return await request("GET", "/knowledgebase/" + identifier(kb_id) + "/wiki/pages/" + quote(slug))


@router.get("/knowledge-bases/{kb_id}/wiki/graph")
async def graph(kb_id: str):
    return await request("GET", "/knowledgebase/" + identifier(kb_id) + "/wiki/graph", params={"limit": 120})


@router.get("/knowledge-bases/{kb_id}/wiki/stats")
async def stats(kb_id: str):
    data = await request("GET", "/knowledgebase/" + identifier(kb_id) + "/wiki/stats")
    return {k: data.get(k) for k in ("total_pages", "pending_tasks", "is_active", "total_links")}


@router.get("/knowledge-bases/{kb_id}/resources/{handle}")
async def wiki_resource(kb_id: str, handle: str):
    """Resolve only opaque references through the knowledge-base scoped file API."""
    client = copy(knowledge_service)
    path = f"/knowledge-bases/{identifier(kb_id)}/files"
    ref = "resource://" + identifier(handle)
    try:
        client._ensure_configured()
        async with httpx.AsyncClient(timeout=30, transport=client._transport) as transport:
            async with transport.stream("GET", client.base_url + path, params={"file_path": ref},
                                        headers={"X-API-Key": client.api_key}) as upstream:
                if upstream.status_code in (403, 404):
                    raise HTTPException(upstream.status_code, "无权访问或附件已移除")
                upstream.raise_for_status()
                media = upstream.headers.get("content-type", "").split(";")[0].lower()
                safe = media in {"image/png", "image/jpeg", "image/webp", "image/gif", "application/pdf"}
                body = bytearray()
                async for chunk in upstream.aiter_bytes(65536):
                    if len(body) + len(chunk) > 32 * 1024 * 1024:
                        raise HTTPException(413, "附件超过预览上限，请下载原文档")
                    body.extend(chunk)
        return Response(bytes(body), media_type=media if safe else "application/octet-stream",
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Disposition": "inline" if safe else "attachment"})
    except (httpx.HTTPError, KnowledgeCoreError) as exc:
        raise HTTPException(502, "无法读取知识库附件") from exc
