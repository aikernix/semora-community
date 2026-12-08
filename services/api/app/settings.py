from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone

import psycopg
from semora_contracts import RuntimeTimeouts, SystemSettings


def deployment_timeouts() -> RuntimeTimeouts:
    values = RuntimeTimeouts().model_dump()
    for key, name, divisor in (
        ("model_request_seconds", "LLM_TIMEOUT_SECONDS", 1),
        ("query_delivery_seconds", "LLM_NO_DELIVERY_SECONDS", 1),
        ("query_agent_seconds", "AGENT_TIMEOUT_SECONDS", 1),
        ("relationship_delivery_seconds", "RELATIONSHIP_NO_DELIVERY_SECONDS", 1),
        ("scan_seconds", "SCAN_TIMEOUT_MS", 1000),
        ("relationship_profile_seconds", "RELATIONSHIP_PROFILE_TIMEOUT_MS", 1000),
        ("model_retries", "LLM_REQUEST_RETRIES", 1),
    ):
        if raw := os.getenv(name):
            try:
                seconds = int(float(raw) / divisor)
            except (ValueError, OverflowError):
                logging.getLogger(__name__).warning("Ignoring invalid timeout default %s", name)
                continue
            spec = RuntimeTimeouts.model_fields[key]
            limits = {attr: value for item in spec.metadata for attr in ("ge", "le")
                      if (value := getattr(item, attr, None)) is not None}
            values[key] = max(limits["ge"], min(limits["le"], seconds))
    for key in ("query_delivery_seconds", "relationship_delivery_seconds"):
        values[key] = min(values[key], values["model_request_seconds"])
    values["query_delivery_seconds"] = min(values["query_delivery_seconds"], values["query_agent_seconds"])
    return RuntimeTimeouts.model_validate(values)


def _policy_version(settings: SystemSettings) -> str:
    payload = settings.model_dump(
        mode="json",
        exclude={"version", "policy_version", "updated_at", "updated_by"},
    )
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:12]
    return f"query-policy-v{settings.version}-{digest}"


class SettingsRepository:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn if dsn is not None else os.getenv("METADATA_DATABASE_URL")
        self._settings = SystemSettings(timeouts=deployment_timeouts())
        self._settings.policy_version = _policy_version(self._settings)
        if self._dsn:
            self._load()

    def _connect(self):
        return psycopg.connect(self._dsn, autocommit=True)

    def _load(self) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT payload FROM semora_meta.system_settings WHERE id=1")
            row = cursor.fetchone()
            if row:
                self._settings = SystemSettings.model_validate({"timeouts": self._settings.timeouts, **row[0]})
                # Recalculate so old or manually edited payloads cannot forge a policy id.
                self._settings.policy_version = _policy_version(self._settings)
            else:
                self._persist(self._settings)

    def _persist(self, settings: SystemSettings) -> None:
        if not self._dsn:
            return
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO semora_meta.system_settings(
                    id,payload,version,policy_version,updated_at,updated_by
                ) VALUES(1,%s::jsonb,%s,%s,%s,%s)
                ON CONFLICT(id) DO UPDATE SET
                    payload=excluded.payload,version=excluded.version,
                    policy_version=excluded.policy_version,updated_at=excluded.updated_at,
                    updated_by=excluded.updated_by""",
                (
                    settings.model_dump_json(),
                    settings.version,
                    settings.policy_version,
                    settings.updated_at,
                    settings.updated_by,
                ),
            )

    def get(self) -> SystemSettings:
        return self._settings.model_copy(deep=True)

    def update(self, value: SystemSettings, actor: str) -> SystemSettings:
        if "relationship_model_concurrency" not in value.model_fields_set:
            value.relationship_model_concurrency = self._settings.relationship_model_concurrency
        if "timeouts" not in value.model_fields_set:
            value.timeouts = self._settings.timeouts
        value.version = self._settings.version + 1
        value.updated_at = datetime.now(timezone.utc)
        value.updated_by = actor
        if value.preview_rows > value.max_result_rows:
            raise ValueError("页面预览行数不能大于最大返回行数")
        value.policy_version = _policy_version(value)
        self._persist(value)
        self._settings = value.model_copy(deep=True)
        return self.get()


settings_service = SettingsRepository()
