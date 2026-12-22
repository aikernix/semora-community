import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from app import knowledge_center as center
from app.knowledge import WeKnoraClient
from app.auth import required_roles


def setup_engine(monkeypatch, handler):
    client = WeKnoraClient('http://engine/api/v1', 'internal', httpx.MockTransport(handler))
    monkeypatch.setenv('WEKNORA_BASE_URL', client.base_url)
    monkeypatch.setenv('SEMORA_MANAGED_KNOWLEDGE', 'true')
    monkeypatch.setattr(center, 'knowledge_service', client)
    monkeypatch.setattr(center, 'structured_model', SimpleNamespace(
        configured=True, base_url='https://chat.example/v1', model='chat-model', api_key='first-key'))
    return client


def test_wiki_only_creation_and_rotation(monkeypatch):
    import json
    models, updates = [], []

    def handler(req):
        assert req.headers['X-API-Key'] == 'internal'
        path = req.url.path
        if path.endswith('/models'):
            if req.method == 'GET':
                return httpx.Response(200, json={'data': models})
            model = dict(json.loads(req.content), id=str(len(models)+1))
            models.append(model)
            return httpx.Response(201, json={'data': model})
        if path.endswith('/knowledge-bases'):
            body = json.loads(req.content)
            assert body['indexing_strategy'] == dict(vector_enabled=False, keyword_enabled=False,
                                                       graph_enabled=False, wiki_enabled=True)
            assert 'embedding_model_id' not in body and body['summary_model_id'] == '1'
            return httpx.Response(201, json={'data': {'id':'kb'}})
        assert path.endswith('/knowledge-bases/kb')
        if req.method == 'PATCH':
            updates.append(json.loads(req.content))
        return httpx.Response(200, json={'data': {'type':'document', 'summary_model_id':'1'}})

    client = setup_engine(monkeypatch, handler)

    async def run():
        await client.create_knowledge_base('test', '', await center.system_model())
        await center.prepare_upload('kb')
        assert len(models) == 1 and not updates
        center.structured_model.api_key = 'rotated'
        await center.prepare_upload('kb')
        assert updates == [{'summary_model_id':'2'}]
        assert models[1]['parameters']['api_key'] == 'rotated'
        assert models[0]['parameters']['api_key'] == 'first-key'

    asyncio.run(run())


def test_no_model_secret_to_untrusted_service(monkeypatch):
    setup_engine(monkeypatch, lambda req: pytest.fail('unexpected request'))
    monkeypatch.setenv('WEKNORA_BASE_URL', 'http://trusted/api/v1')
    with pytest.raises(HTTPException) as err:
        asyncio.run(center.system_model())
    assert err.value.status_code == 503


def test_bound_base_is_not_deleted(monkeypatch):
    from unittest.mock import AsyncMock
    monkeypatch.setattr(center.ontology_service,'list_drafts',AsyncMock(return_value=[{'domain':'retail'}]))
    monkeypatch.setattr(center.ontology_service,'get_draft',AsyncMock(return_value={'knowledgeBaseIds':['kb']}))
    with pytest.raises(HTTPException) as err:
        asyncio.run(center.remove_base('kb'))
    assert err.value.status_code == 409


def test_readers_can_test_but_cannot_mutate():
    assert 'analyst' in required_roles('POST','/api/v1/knowledge/research')
    assert 'analyst' not in required_roles('DELETE','/api/v1/knowledge-bases/kb')


def test_engine_document_formats(monkeypatch):
    def handler(req):
        assert req.url.path.endswith("/system/parser-engines")
        return httpx.Response(200, json={"data": [
            {"Name": "builtin", "Available": True, "FileTypes": ["pptx", "xmind", "jpg", "sql"]},
            {"Name": "simple", "Available": True, "FileTypes": ["json", "txt", "mp3", "ddl"]},
            {"Name": "anydoc", "Available": False, "FileTypes": ["odt"]},
            {"Name": "cloud", "Available": True, "FileTypes": ["rtf"]},
        ]})
    setup_engine(monkeypatch, handler)
    assert asyncio.run(center.document_formats()) == ["txt", "pptx", "json", "xmind"]


def test_legacy_engine_document_formats(monkeypatch):
    setup_engine(monkeypatch, lambda req: httpx.Response(404))
    assert asyncio.run(center.document_formats()) == center.LEGACY_FORMATS


def test_resource_preview_is_scoped_and_handles_unavailable_attachments(monkeypatch):
    def handler(req):
        assert req.url.path == '/api/v1/knowledge-bases/kb/files'
        assert req.headers['X-API-Key'] == 'internal'
        ref = req.url.params['file_path']
        if ref == 'resource://missing':
            return httpx.Response(404)
        assert ref == 'resource://a_B-1'
        return httpx.Response(200, content=b'image', headers={'content-type': 'image/png'})

    setup_engine(monkeypatch, handler)
    response = asyncio.run(center.wiki_resource('kb', 'a_B-1'))
    assert response.body == b'image'
    assert response.media_type == 'image/png'
    assert 'no-store' in response.headers['cache-control']
    for handle, status in [('missing', 404), ('../other', 422), ('http://other', 422)]:
        with pytest.raises(HTTPException) as exc:
            asyncio.run(center.wiki_resource('kb', handle))
        assert exc.value.status_code == status


def test_external_engine_keeps_its_own_models(monkeypatch):
    calls = []
    def handler(request):
        calls.append(request.url.path)
        assert b"summary_model_id" not in request.content
        return httpx.Response(200, json={"data": {"id": "external"}})
    client = setup_engine(monkeypatch, handler)
    monkeypatch.delenv("SEMORA_MANAGED_KNOWLEDGE")
    assert not center.managed_engine()
    asyncio.run(client.create_knowledge_base("Example", ""))
    asyncio.run(center.prepare_upload("external"))
    assert calls == ["/api/v1/knowledge-bases"]
