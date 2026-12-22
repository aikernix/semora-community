"""Source-managed text fragments; imports are additive and never overwrite edits."""

import asyncio
import hashlib
import logging
import os
import time
from uuid import UUID

from fastapi import HTTPException, UploadFile
from psycopg import DataError, IntegrityError
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field
from semora_agent.model import structured_model
from semora_agent.timeout_policy import bind_timeouts

import psycopg
from .database_routes import router, source
from .dictionary_analysis import analyze, dump
from .excel_reader import MAX_BYTES, read_excel
from .settings import settings_service

PREFIX = "/datasources/{identifier}/dictionary"
jobs = {}
tasks = set()
log = logging.getLogger(__name__)
TABLE = "semora_meta.datasource_dictionary"


class Entry(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, ignored_types=(type(lambda: None),))
    title: str = Field(min_length=1, max_length=200)
    table_name: str | None = Field(None, max_length=512)
    column_name: str | None = Field(None, max_length=512)
    content: str = Field(min_length=1)

    def values(self):
        return (
            self.title,
            self.table_name or None,
            self.column_name or None,
            self.content,
        )


def connect():
    return psycopg.connect(os.environ["METADATA_DATABASE_URL"], row_factory=dict_row)


@router.get(PREFIX)
def dictionary_list(identifier: str, q: str = "", page: int = 1):
    source(identifier)
    with connect() as db:
        where = """ WHERE datasource_id=%s AND strpos(lower(concat_ws(' ',title,table_name,column_name,content,source_location)),lower(%s))>0"""
        args = (identifier, q.strip())
        count = db.execute(f"SELECT count(*) n FROM {TABLE}" + where, args).fetchone()["n"]
        rows = db.execute(
            f"""SELECT id,title,table_name,column_name,left(content,110) preview,
                          source_file,source_location FROM {TABLE}"""
            + where
            + " ORDER BY updated_at DESC,source_location,title,id LIMIT 20 OFFSET %s",
            (*args, max(page - 1, 0) * 20),
        ).fetchall()
        return dict(total=count, items=rows)


@router.post(PREFIX)
def dictionary_add(identifier: str, body: Entry):
    source(identifier)
    with connect() as db:
        return db.execute(
            f"""INSERT INTO {TABLE} (datasource_id,title,table_name,column_name,content)
            VALUES (%s,%s,%s,%s,%s) RETURNING id""",
            (identifier, *body.values()),
        ).fetchone()


@router.get(PREFIX + "/progress")
def dictionary_progress(identifier: str):
    return jobs.get(identifier, {"state": "idle"})


@router.get(PREFIX + "/{entry_id}")
def dictionary_detail(identifier: str, entry_id: UUID):
    with connect() as db:
        return required(
            db.execute(
                f"SELECT id,title,table_name,column_name,content,source_file,source_location FROM {TABLE} WHERE datasource_id=%s AND id=%s",
                (identifier, entry_id),
            ).fetchone()
        )


def required(row):
    if not row:
        raise HTTPException(404, "字典片段不存在")
    return row


@router.put(PREFIX + "/{entry_id}")
def dictionary_edit(identifier: str, entry_id: UUID, body: Entry):
    with connect() as db:
        return required(
            db.execute(
                f"""UPDATE {TABLE} SET title=%s,table_name=%s,column_name=%s,
            content=%s,updated_at=now() WHERE datasource_id=%s AND id=%s RETURNING id""",
                (*body.values(), identifier, entry_id),
            ).fetchone()
        )


@router.delete(PREFIX + "/{entry_id}")
def dictionary_remove(identifier: str, entry_id: UUID):
    with connect() as db:
        return required(
            db.execute(
                f"DELETE FROM {TABLE} WHERE datasource_id=%s AND id=%s RETURNING id",
                (identifier, entry_id),
            ).fetchone()
        )


def save(identifier, filename, rows):
    added = 0
    failures = []
    with connect() as db, db.transaction():
        for r in rows:
            try:
                # PostgreSQL savepoint: roll back only the rejected fragment.
                with db.transaction():
                    # Stable across uploads, including after the user edits a fragment.
                    key = hashlib.sha256(
                        dump(
                            [
                                r[k]
                                for k in ("source_location", "table_name", "column_name", "content")
                            ]
                        ).encode()
                    ).hexdigest()
                    inserted = db.execute(
                        f"""INSERT INTO {TABLE}
                      (datasource_id,title,table_name,column_name,content,source_file,source_location,import_key,original_name)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                        (
                            identifier,
                            r["title"],
                            r["table_name"],
                            r["column_name"],
                            r["content"],
                            filename,
                            r["source_location"],
                            key,
                            r["original_name"],
                        ),
                    ).fetchone()
            except (DataError, IntegrityError, ValueError, TypeError) as exc:
                log.warning("Dictionary record rejected: %s", type(exc).__name__)
                sheet, _, location = r["source_location"].rpartition("!")
                start, end = location.split("#")[0].split("-")
                failures.append(
                    dict(
                        sheet=sheet,
                        row=int(start),
                        end_row=int(end),
                        field=r["title"],
                        reason="该片段写入失败，请检查内容",
                    )
                )
                continue
            if inserted:
                added += 1
    return dict(added=added, duplicates=len(rows) - added - len(failures), failures=failures)


async def run_import(identifier, filename, raw, progress, policy):
    try:
        try:
            sheets = await asyncio.to_thread(read_excel, raw, filename)
        except Exception:
            progress.update(state="error", message="无法读取 Excel，请检查文件格式或是否已加密")
            return
        with bind_timeouts(policy):
            rows = await analyze(structured_model, sheets, progress)
        if not rows:
            if progress["failed"] or any(i.get("error") for i in progress["sheets"]):
                progress.update(state="error", message="部分内容解析失败，未导入码值，请重试")
            else:
                progress.update(
                    state="done",
                    added=0,
                    duplicates=0,
                    message="没有可导入的码值映射"
                    if progress.get("issues")
                    else "未发现明确的码值映射，已跳过",
                )
            return
        stats = await asyncio.to_thread(save, identifier, filename, rows)
        failures = stats.pop("failures")
        progress["issues"].extend(failures)
        if len(failures) == len(rows):
            progress.update(state="error", message="全部片段写入失败，已保留原有字典", **stats)
            return
        partial = (
            bool(failures) or progress["failed"] or any(i.get("error") for i in progress["sheets"])
        )
        progress.update(state="partial" if partial else "done", **stats)
    except Exception:
        log.exception("Excel import failed for source %s", identifier)
        progress.update(state="error", message="导入失败，已保留原有字典，请重试")


@router.post(PREFIX + "/import", status_code=202)
async def dictionary_import(identifier: str, file: UploadFile):
    await asyncio.to_thread(source, identifier)
    filename = file.filename or ""
    if not filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(422, "仅支持 Excel 文件（.xlsx、.xls）")
    raw = await file.read(MAX_BYTES + 1)
    if not raw or len(raw) > MAX_BYTES:
        raise HTTPException(413, "请上传不超过 12 MB 的非空 Excel")
    if not structured_model.configured:
        raise HTTPException(409, "请先配置模型")
    policy = settings_service.get().timeouts
    # The upload yielded to other requests. Recheck before registering the import.
    source(identifier)
    if jobs.get(identifier, {}).get("state") == "running":
        raise HTTPException(409, "该数据源正在导入，请稍后重试")
    if len(tasks) >= 3:
        raise HTTPException(429, "当前导入任务较多，请稍后重试")
    progress = jobs[identifier] = dict(state="running", file=filename, started=time.time())
    task = asyncio.create_task(run_import(identifier, filename, raw, progress, policy))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return progress
