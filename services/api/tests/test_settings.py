import asyncio

import pytest

from app.settings import SettingsRepository
from semora_contracts import SystemSettings


def test_relationship_concurrency_defaults_to_five_and_preserves_legacy_updates():
    repository = SettingsRepository(dsn="")
    assert repository.get().relationship_model_concurrency == 5
    repository.update(SystemSettings(relationship_model_concurrency=3), "admin")
    assert repository.update(SystemSettings(query_timeout_seconds=15), "admin").relationship_model_concurrency == 3


def test_settings_policy_is_versioned_and_hashed():
    repository = SettingsRepository(dsn=None)
    original = repository.get()
    changed = original.model_copy(deep=True)
    changed.query_timeout_seconds = 20

    saved = repository.update(changed, "security.admin")

    assert saved.version == original.version + 1
    assert saved.policy_version != original.policy_version
    assert saved.policy_version.startswith(f"query-policy-v{saved.version}-")
    assert saved.updated_by == "security.admin"


def test_settings_reject_preview_above_result_limit():
    repository = SettingsRepository(dsn=None)
    changed = repository.get()
    changed.max_result_rows = 50
    changed.preview_rows = 100

    with pytest.raises(ValueError, match="预览行数"):
        repository.update(changed, "security.admin")


def test_settings_keep_defaults_and_accept_values_above_former_limits(monkeypatch):
    monkeypatch.setenv("QUERY_TIMEOUT_MS", "12000")
    monkeypatch.setenv("MAX_RESULT_ROWS", "80")
    monkeypatch.setenv("MAX_RESULT_BYTES", str(2 * 1024 * 1024))
    repository = SettingsRepository(dsn="")
    saved = repository.get()
    assert (saved.query_timeout_seconds, saved.max_result_rows, saved.max_result_mb) == (30, 1000, 10)
    assert SystemSettings.model_validate({"query_timeout_seconds": 9}).explain_timeout_seconds == 30
    updated = SystemSettings(query_timeout_seconds=120, explain_timeout_seconds=90,
                             max_result_rows=2500, max_result_mb=64)
    saved = repository.update(updated, "security.admin")
    assert (saved.query_timeout_seconds, saved.explain_timeout_seconds,
            saved.max_result_rows, saved.max_result_mb) == (120, 90, 2500, 64)


def test_query_and_explain_send_policy_values_with_transport_grace(monkeypatch):
    import json
    import httpx
    from app.executor_client import ExecutorClient

    received = []

    def reply(request):
        received.append((json.loads(request.content), request.extensions["timeout"]["read"]))
        if request.url.path.endswith("/estimate"):
            return httpx.Response(200, json={"estimated_rows": 1})
        return httpx.Response(200, json={"columns": ["n"], "rows": [[1]], "row_count": 1, "duration_ms": 1})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(reply), **kwargs))
    client = ExecutorClient()
    monkeypatch.setattr(client, "datasource_payload", lambda source: {"datasource_id": source})
    async def run():
        await client.execute("SELECT 1", {}, [], {
            "query_timeout_seconds": 7, "max_result_rows": 4, "max_result_mb": 2, "data_source_id": "demo",
        })
        await client.estimate("SELECT 1", {}, "demo", 90)

    asyncio.run(run())
    assert [(body["timeout_ms"], timeout) for body, timeout in received] == [(7000, 12), (90000, 95)]
    assert received[0][0]["max_rows"] == 4
    assert received[0][0]["max_bytes"] == 2 * 1024 * 1024


def test_runtime_timeouts_use_deployment_defaults_and_legacy_updates_preserve_snapshot(monkeypatch):
    from semora_contracts import RuntimeTimeouts

    monkeypatch.setenv("LLM_NO_DELIVERY_SECONDS", "120")
    monkeypatch.setenv("SCAN_TIMEOUT_MS", "75000")
    repository = SettingsRepository(dsn="")
    original = repository.get()
    assert original.timeouts.query_delivery_seconds == 120
    assert original.timeouts.scan_seconds == 75

    updated = repository.update(SystemSettings(timeouts=RuntimeTimeouts(query_delivery_seconds=180)), "admin")
    assert updated.timeouts.query_delivery_seconds == 180
    assert original.timeouts.query_delivery_seconds == 120
    assert repository.update(SystemSettings(query_timeout_seconds=50), "old-client").timeouts == updated.timeouts


def test_runtime_timeouts_validate_nested_deadlines():
    from semora_contracts import RuntimeTimeouts

    with pytest.raises(ValueError, match="单次模型请求总时限"):
        RuntimeTimeouts(query_delivery_seconds=401, model_request_seconds=400)


def test_model_probe_settings_are_read_only_for_old_clients_and_saved_policies(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main

    legacy = {"model_test_seconds": 20, "model_test_retries": 0, "model_retries": 2}
    saved = SystemSettings.model_validate({"timeouts": legacy})
    assert (saved.timeouts.model_test_seconds, saved.timeouts.model_test_retries) == (30, 1)

    monkeypatch.setattr(main, "settings_service", SettingsRepository(dsn=""))
    client = TestClient(main.app)
    response = client.put("/api/v1/settings", json={"timeouts": legacy})
    assert response.status_code == 200
    policy = client.get("/api/v1/settings").json()["timeouts"]
    assert (policy["model_test_seconds"], policy["model_test_retries"]) == (30, 1)
    assert policy["model_retries"] == 2




def test_existing_query_and_queued_analysis_keep_their_first_timeout_policy(monkeypatch):
    from types import SimpleNamespace
    from app import settings, workflow
    from app.datasource_modeling import ModelingRepository, ModelingService
    from semora_agent.timeout_policy import task_timeouts
    from semora_contracts import QueryRun, RuntimeTimeouts

    repository = SettingsRepository(dsn="")
    repository.update(SystemSettings(timeouts=RuntimeTimeouts(query_delivery_seconds=120)), "admin")
    monkeypatch.setattr(settings, "settings_service", repository)
    monkeypatch.setattr(workflow, "settings_service", repository)

    async def scenario():
        service = ModelingService(SimpleNamespace(), None, repository=ModelingRepository(dsn=""))
        previous = repository.get().timeouts
        started = asyncio.Event()
        release = asyncio.Event()
        observed = []

        async def delayed_operation():
            started.set()
            await release.wait()
            observed.append(task_timeouts().query_delivery_seconds)

        job = service.repository.create_job("fixture")
        service._schedule(job, delayed_operation())
        await started.wait()
        repository.update(SystemSettings(timeouts=RuntimeTimeouts(query_delivery_seconds=180)), "admin")
        release.set()
        await service.tasks[job["id"]]

        async def graph(*args, **kwargs):
            observed.append(task_timeouts().query_delivery_seconds)

        w = SimpleNamespace(graph=SimpleNamespace(ainvoke=graph))
        run = QueryRun(session_id="s", question="old query")
        run.agent_memory["timeout_policy"] = [previous.model_dump()]
        await workflow.Workflow._invoke_graph(w, run, {}, config={})
        new_run = QueryRun(session_id="s", question="new query")
        await workflow.Workflow._invoke_graph(w, new_run, {}, config={})
        assert job["details"]["runtime_timeouts"]["query_delivery_seconds"] == 120
        assert observed == [120, 120, 180]

    asyncio.run(scenario())
