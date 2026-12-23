"""Author and review SQL from authorized evidence, with interactive clarification."""

from copy import deepcopy
import asyncio
from semora_agent.timeout_policy import model_stage_budget
from datetime import datetime, timedelta, timezone
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model, field_validator
from semora_agent.model import ModelError, TaskSupersededError, analysis_sampling
from .query_models import AnalysisOutcome
from .query_alignment import (
    align_metric_outputs,
    normalize_plan_refs,
    predicate_errors,
    recover_plan,
    validate_logical_refs,
)
from semora_agent.runtime import AgentSubmission, run_agent
from semora_agent.sql_prompts import (
    UNDERSTAND, AUTHOR, AUTHOR_CONFIRMED, REPAIR, COVERAGE, DIRECT_AUTHOR, DIRECT_COVERAGE,
)
from semora_contracts import (
    SQLProgram,
    ClarificationQuestion,
    QueryPlan,
    RequirementDraft,
    QueryConfigurationGap,
    QueryUnderstanding,
)

from .numeric_filter_evidence import ConfirmedNumericFilter, confirmed_numeric_plan


class ConfirmedSQLProgram(SQLProgram):
    confirmed_numeric_filters: list[ConfirmedNumericFilter] = Field(
        default_factory=list, max_length=24,
        description=(
            "只记录由用户确认且落实到SQL的普通数值比较。同一字段的上下界分别记录。"
            "answer_id引用confirmed_answers.question_id。table、column、data_source_id使用给定物理标识。"
            "operator使用eq、neq、gt、gte、lt、lte。value按字段单位换算。"
            "编码、枚举、布尔、日期、身份标识及未确认推测留空。"
        ),
    )

    @field_validator("confirmed_numeric_filters", mode="before")
    @classmethod
    def keep_valid_descriptions(cls, value):
        # Supplemental planning metadata must not trigger another model request.
        if not isinstance(value, list):
            return []
        valid = []
        for item in value[:24]:
            try:
                valid.append(ConfirmedNumericFilter.model_validate(item))
            except ValidationError:
                continue
        return valid


class Understanding(QueryUnderstanding):
    """Model boundary shares the persisted understanding contract."""

    model_config = ConfigDict(extra="forbid")
    target_state: Literal["known", "needs_direction"] = Field(
        default="known", description="能说明用户要得到的结果就填known，统计口径待确认也填known。只有目标不明才填needs_direction。",
    )
    technical_gaps: list[QueryConfigurationGap] = Field(default_factory=list, max_length=16)


def validate_mapping_handoff(report, packet, question=""):
    """Request a corrected submission, never discard a clarification or invent a filter."""
    if report.target_state != "known":
        return
    def asks_for_storage(q):
        return bool(re.search(
            r"(?:提供|告知|输入|填写|给出).{0,16}(?:编码|码值|代码)|"
            r"(?:编码|码值|代码)(?:值)?(?:是|为|具体是)(?:什么|多少)|"
            r"(?:名称|中文).{0,16}还是.{0,12}(?:编码|代码)|"
            r"(?:编码|代码).{0,16}还是.{0,12}(?:名称|中文)|"
            r"(?:编码|代码|码值|存储值).{0,64}(?:哪个|哪一个|哪一项|哪种|确认|选择)",
            q.question,
        ))

    # Storage probes establish possible values, never their business meanings.
    sampled_codes = {
        str(value) for observation in packet.get("field_value_observations", [])
        for value in observation.get("values", []) if value is not None
        and re.fullmatch(r"[A-Za-z0-9_.-]+", str(value))
    }
    incomplete_name = re.search(r"简称|全名不确定|只记得|名字不全|名称不全|记不清", question)

    def needs_candidates(q):
        if asks_for_storage(q):
            return True
        if any(o.value in sampled_codes for o in q.options):
            return True
        if not incomplete_name:
            return False
        return bool(re.search(r"对应|匹配|全名|名称|哪一|具体指|选哪|指的是", q.question + q.reason))

    # Hand off technical options only when a corresponding predicate is already
    # present. Never discard dependent questions or business choices.
    coded = {
        obj["name"] + "." + prop["name"]: prop
        for row in packet.get("objects", []) for obj in [row.get("object", row)]
        for prop in obj.get("properties", []) if prop.get("has_dictionary")
    }
    protected = {c.question_id for q in [*report.questions, *report.technical_gaps]
                 for c in getattr(q, "depends_on", [])}
    if coded and report.logical_plan:
        for q in list(report.questions):
            if q.id in protected or q.depends_on or not needs_candidates(q):
                continue
            linked = [
                f for f in report.logical_plan.filters
                if len(f.field_refs) == 1 and f.field_refs[0] in coded
                and f.operator in {"eq", "in", "like", "neq", "not_in"}
                and q.field in {f.field_refs[0], coded[f.field_refs[0]].get("name"),
                                coded[f.field_refs[0]].get("column"), coded[f.field_refs[0]].get("label")}
            ]
            if len(linked) == 1:
                linked[0].value = None
                report.questions.remove(q)
    requests_code = any(asks_for_storage(q) for q in report.questions)
    sample_miss = any(
        re.search(r"未发现|未查到|找不到|没有找到|未找到|未匹配|未命中|不存在",
                  q.question + " " + getattr(q, "reason", ""))
        and re.search(r"名称|取值|编码|码表|字典|样本|枚举|对应值",
                      q.question + " " + getattr(q, "reason", ""))
        for q in report.questions
    )
    if sample_miss:
        raise ValueError("样本或初次检索未命中不能要求用户改选其他取值。保留原始名称，"
                         "按对应属性提交筛选计划，value 填 null，由字段核对查码。")
    mapping_gap = any(
        gap.kind == "field" and gap.required_for == "filter"
        and re.search(r"码值|编码映射|编码对照|取值映射|对应编码|对应的编码|字典|码表", gap.summary)
        for gap in report.technical_gaps
    )
    code_options = any(
        any(option.label.strip() in sampled_codes and re.search(r"\d", option.label)
               and not option.label.strip().isdigit() for option in getattr(q, "options", []))
        for q in report.questions
    )
    if requests_code or mapping_gap or code_options:
        raise ValueError("请将对象简称原样写入 filters.description，定位属性，value 留空，questions 不列样本或编码选项。字段核对将查字典并展示真实业务名称，保留其他业务选择。")
    if report.questions or report.technical_gaps or not report.requirements.filters:
        return
    plan = report.logical_plan
    if not plan or not (plan.filters or plan.join_filters):
        raise ValueError("筛选条件必须提交逻辑计划及对应属性引用，码值未知可填null，保留业务原意。")
    errors = predicate_errors(plan, packet)
    for condition in [*plan.filters, *plan.join_filters]:
        if condition.operator in {"eq", "neq", "in", "not_in", "null_safe_eq", "null_safe_neq"} and not condition.field_refs:
            errors.append("筛选条件缺少对象.属性引用：" + condition.description)
    if errors:
        raise ValueError("请修正计划中的引用：" + "；".join(errors))


class StepRepair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=100000, description="修复后的完整SQL，使用当前步骤指定方言，参数使用:name。")
    parameters: dict = Field(default_factory=dict)
    change_summary: str = Field(
        min_length=1,
        max_length=500,
        description="执行记录：简短说明改了什么、为什么改，可使用表列名、函数名和SQL表达式；不声称尚未完成的校验或执行已成功。",
    )


class CoverageEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: str
    sql: str = Field(min_length=1, max_length=100000, description="业务冲突修正后的完整SQL，使用该步骤指定方言，参数使用:name。")
    parameters: dict | None = None
    requirement_quote: str = Field(min_length=1, max_length=500)
    change_summary: str = Field(
        min_length=1,
        max_length=500,
        description="用业务语言说明原先和现在的含义差别，不出现表列名或SQL；具体修改放sql。",
    )


class CoverageReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edits: list[CoverageEdit] = Field(default_factory=list, max_length=4)
    summary: str = Field(
        default="",
        max_length=1200,
        description="修正后最终查询的业务说明，不是修复过程。不含字段标识、SQL或技术实现，不编造未执行的数据结论。",
    )


class DirectReview(CoverageReview):
    decision: Literal["pass", "correct", "clarify"]
    question: str | None = None


class NeedsClarification(Exception):
    """A business question is a valid model response, never a format repair."""


def apply_coverage_edits(program, review):
    candidate = program.model_copy(deep=True)
    seen = set()
    for edit in review.edits:
        step = next((s for s in candidate.steps if s.name == edit.step), None)
        if step is None or edit.step in seen:
            raise ValueError("修正必须指向已有且不重复的步骤name")
        seen.add(edit.step)
        step.sql = edit.sql
        if edit.parameters is not None:
            step.parameters = edit.parameters
    if review.edits and review.summary:
        candidate.summary = review.summary
    return candidate


def material(run):
    """One copy of definitions, without the retired compiler's instructions."""
    from .model_context import project_knowledge

    packet = deepcopy((run.agent_memory.get("prepared_context") or [{}])[-1].get("packet", {}))
    # Physical scan comments duplicate published descriptions. Keep types and
    # nullability, including information not yet represented in the ontology.
    for schema in packet.get("schemas", []):
        obj = next(
            (
                o["object"]
                for o in packet.get("objects", [])
                if o["object"]["name"] == schema["object"]
            ),
            {},
        )
        columns = {p.get("column", p["name"]) for p in obj.get("properties", [])}
        for table in schema.get("tables", []):
            table["columns"] = [
                {k: c[k] for k in ("name", "type", "nullable", "primary_key") if k in c}
                for c in table.get("columns", [])
                if c.get("name") in columns
            ]
    return project_knowledge(packet, run)


def context(workflow, run, question):
    from .prepared_context import confirmed_fact_context
    from .datasources import datasource_service

    packet = material(run)
    ids = {o["object"].get("dataSourceId") for o in packet.get("objects", [])}
    sources = []
    for source_id in ids - {None, ""}:
        source = datasource_service.repository.get(source_id)
        from .database_profile import source_profile

        from .sql_dialect import dialect_for
        sources.append({"id": source_id, "name": source.name, **source_profile(source), "dialect": dialect_for(source_id)})
    return {
        "sql_contract": {"authoring_dialect":"per_step","local_dialect":"duckdb","parameter_style":":name"},
        "request": question,
        "confirmed_answers": confirmed_fact_context(workflow, run),
        "materials": packet,
        "data_sources": sources,
        "current_time": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "timezone": "Asia/Shanghai",
    }


def _apply_evidence_rules(payload):
    if any(r.get("evidenceStatus") == "temporary" for r in payload["materials"].get("relations", [])):
        payload["sql_contract"]["temporary_relations"] = True
    if payload["materials"].get("verified_filter_values"):
        payload["sql_contract"]["filter_mapping"] = (
            "严格按 materials.verified_filter_values 中逐字段核实的值、类型和运算符生成条件，保留前导零。"
            "汇总说明和条件描述中的编码不得覆盖已核实取值。"
        )


def sql_context(workflow, run, question, requirement):
    """Give authoring a complete business contract, with user facts kept distinct."""
    payload = context(workflow, run, question)
    value = requirement.model_dump(mode="json") if hasattr(requirement, "model_dump") else dict(requirement or {})
    payload["request"] = {
        key: value[key]
        for key in value
        if key not in {"evidence", "confidence", "clarifications", "technical_gaps", "status",
                       "clarification_stage", "clarification_round", "confirmed_facts",
                       "confirmed_by", "confirmed_at", "content_hash"}
    }
    _apply_evidence_rules(payload)
    payload["original_request"] = question
    return payload


MAX_SQL_REPAIRS = 3


def reserve_sql_repair(run, issue):
    count = int((run.agent_memory.get("sql_repair_count") or [{}])[-1].get("attempts", 0))
    if count >= MAX_SQL_REPAIRS:
        raise ValueError(f"SQL 经{MAX_SQL_REPAIRS}轮定向修复仍未通过：" + str(issue))
    run.agent_memory["sql_repair_count"] = [{"attempts": count + 1}]
    return count + 1


_TEMPORARY_JOIN_RULES = """
【本次查询临时关联的生成与核对】
仅按给出的完整键与附加条件关联，不假设唯一或全覆盖。仅作存在性筛选用 EXISTS，统计前按需分别聚合。
仅补充属性时保留每条主记录，未命中保留空值。主体 Top N 先在子查询中排序限行，再 LEFT JOIN。
排序字段可能并列且存在主键时，按用户排序后追加主键作稳定次序，内外层保持相同顺序和方向。
属性端未证明唯一时，先在独立子查询按完整键归并到每键一行，禁止连接后才去重。
没有指定单值规则时，保留所有不同的属性值。多值文本按目标方言使用去重字符串聚合（如 MySQL 的 GROUP_CONCAT(DISTINCT ...)）。
MAX、MIN、ANY_VALUE 或取任意一行都会丢失不同值，不得用来代替归并。核对时发现丢值或改变主体范围应在当前步骤修正。
"""


def _author_input(payload, attempt):
    """Prefer one source statement when recomputing a confirmed single-source query."""
    contract = payload.get("sql_contract", {})
    if (attempt or not payload.get("confirmed_answers") or contract.get("output")
            or len(payload.get("data_sources", [])) != 1):
        return payload
    # Request the existing source-only output shape on the first proposal.
    # A correction may still need local computation for a dialect limitation.
    source_only = {**contract, "output": "single_source_statement"}
    source_only.pop("local_dialect", None)
    return {**payload, "sql_contract": source_only}


async def structured(workflow, run, prompt, payload, schema):
    """A malformed response gets one format correction, never a fresh ReAct."""
    from .run_state import revision
    from .sql_model_context import sql_model_payload
    from .sql_execution_scope import program_output_contract
    from .sql_input_compaction import compact_output_schema

    if payload.get("sql_contract", {}).get("temporary_relations"):
        prompt += _TEMPORARY_JOIN_RULES
    initial = revision(run)
    is_program = issubclass(schema, SQLProgram)
    multi_source = len(payload.get("data_sources", [])) > 1
    specialist = False
    value = None
    contract_error = ""
    format_corrections = 0
    from .sql_errors import SQLIssue
    from .query_scope import restricted
    for attempt in range(MAX_SQL_REPAIRS + 2):
        previous_value = value
        repair_number = reserve_sql_repair(run, contract_error) if attempt else 0
        try:
            model_input = _author_input(payload, attempt) if is_program else payload
            request_prompt = prompt
            if specialist:
                from .cross_source_repair import correction_prompt

                request_prompt = correction_prompt(run, prompt, repair_number, full_program=is_program)
                specialist = False
            raw = await workflow.model.complete_json(
                request_prompt,
                json.dumps(
                    {
                        **sql_model_payload(model_input, reference_materials=material(run)),
                        "output_contract": compact_output_schema(program_output_contract(model_input, schema.model_json_schema())
                        if is_program else schema.model_json_schema()),
                        **(
                            {
                                "invalid_response": value,
                                "contract_error": contract_error,
                                "correction_required": "前次响应不可执行。按错误修正完整结构，不得原样重复提交。",
                            }
                            if attempt
                            else {}
                        ),
                    },
                    ensure_ascii=False,
                    default=str,
                ),
            )
            if revision(run) != initial:
                raise TaskSupersededError("需求已更新，丢弃过期模型响应")
            if is_program and "raw_dictionary" in payload and isinstance(raw, dict) and raw.get("need_info"):
                raise NeedsClarification(str(raw["need_info"]))
            value = raw
            if multi_source and is_program and isinstance(raw, dict):
                from .cross_source_validator import validate_cross_source

                validate_cross_source(raw, payload)
            parsed = schema.model_validate(raw)
            candidate = parsed if is_program else None
            if schema is StepRepair:
                candidate = SQLProgram.model_validate(payload["program"])
                step = next(s for s in candidate.steps if s.name == payload["current_step"])
                step.sql, step.parameters = parsed.sql, parsed.parameters
            if isinstance(parsed, CoverageReview) and parsed.edits:
                original = SQLProgram(
                    summary="SQL核对",
                    steps=[{**s, "purpose": "原步骤"} for s in payload["program_steps"]],
                )
                candidate = apply_coverage_edits(original, parsed)
            if candidate is not None:
                allowed = {s["id"] for s in payload.get("data_sources", [])}
                if any(
                    s.engine == "source" and s.data_source_id not in allowed
                    for s in candidate.steps
                ):
                    if restricted(run):
                        raise PermissionError("SQL 使用了范围外的数据源")
                    raise ValueError("source步骤必须使用资料中给定的完整data_source_id")
                from .sql_dialect import readonly_tree, validate_grouping

                if multi_source and not is_program:
                    # Review edits and in-flight step repairs cannot replan executed steps.
                    from .cross_source_validator import validate_cross_source

                    validate_cross_source(candidate, payload)
                previous = []
                objects = [o["object"] for o in payload.get("materials", {}).get("objects", [])]
                for step in candidate.steps:
                    if schema is StepRepair and step.name != payload["current_step"]:
                        previous.append(step.name)
                        continue
                    tables = (
                        previous
                        if step.engine == "local"
                        else [
                            o["table"]
                            for o in objects
                            if o.get("dataSourceId") == step.data_source_id
                        ]
                    )
                    try:
                        from .sql_dialect import step_dialect
                        step.dialect = step_dialect(step)
                        tree = readonly_tree(step.sql, tables, step.dialect,
                                             strict_tables=restricted(run) and step.engine == "source",
                                             protected=restricted(run))
                        if step.engine == "source":
                            from .sql_column_refs import validate_physical_column_refs

                            validate_physical_column_refs(tree, [o for o in objects
                                if o.get("dataSourceId") == step.data_source_id])
                        validate_grouping(tree, objects)
                        if step.engine == "source":
                            from .database_profile import validate_features

                            profile = next(
                                s for s in payload["data_sources"] if s["id"] == step.data_source_id
                            )
                            validate_features(tree, profile)
                    except ValueError as exc:
                        raise SQLIssue(
                            f"步骤{step.name}的{step.engine}查询校验未通过：{exc}。"
                            f"本步骤可用表：{tables}。保持确认目标，针对错误修正完整SQLProgram；"
                            "同源关联直接在source SQL中完成，local不能访问物理表。"
                        ) from exc
                    previous.append(step.name)
            if candidate is not None and is_program:
                parsed = candidate
            return parsed
        except TaskSupersededError:
            raise
        except (ValueError, ModelError) as exc:
            # Transport timeouts/auth failures are not malformed JSON.
            if isinstance(exc, ModelError) and str(exc) not in {
                "模型返回的 JSON 无法解析",
                "模型返回必须是 JSON 对象",
                "模型未返回 JSON 文本",
            }:
                raise
            if isinstance(exc, SQLIssue):
                if exc.kind != "sql":
                    raise
                specialist = multi_source and exc.stage == "cross_source"
                diagnostic = {"attempt": attempt + 1, "error_stage": exc.stage,
                              "error_type": exc.kind, "reason": str(exc)[:1600]}
                run.agent_memory.setdefault("sql_validation_rejections", []).append(diagnostic)
                run.agent_memory["sql_validation_rejections"] = run.agent_memory["sql_validation_rejections"][-8:]
                if callable(getattr(workflow, "emit", None)):
                    workflow.emit(run, "sql.validation.rejected", run.status,
                                  {**diagnostic, "summary": "SQL未通过程序校验：" + str(exc)[:1600]}, "sql_author")
                if previous_value is not None and value == previous_value:
                    raise ValueError("模型重复提交相同无效SQL，已停止重复修复；校验原因：" + str(exc)[:1600]) from exc
            elif format_corrections:
                raise
            else:
                format_corrections += 1
            contract_error = str(exc)[:1600]


def _retire_range_hints(understood, previous_packet, packet):
    """An answered question may select a different set of objects.

    Drop only provisional range tests on objects no longer selected. Otherwise
    recovery discards the entire plan and treats a numeric range as a missing
    dictionary. Never remap names, equality codes or join keys across objects.
    """
    plan = understood.logical_plan
    if not plan:
        return
    retired = {row["object"]["name"] for row in previous_packet.get("objects", [])}
    retired.difference_update(row["object"]["name"] for row in packet["objects"])
    if not retired:
        return
    if not plan.filters:
        # A partial rehearsal can contain only a provisional join and a
        # description of the pending choice. Neither supplies a literal to map.
        if (understood.questions and retired.intersection(plan.subject_refs)
                and plan.join_filters and all(
                    len(f.field_refs) == 2 and f.value is None for f in plan.join_filters
                )):
            understood.requirements.filters = []
        return
    retained = []
    for condition in plan.filters:
        owners = {ref.rpartition(".")[0] for ref in condition.field_refs}
        if (condition.operator in {"gt", "gte", "lt", "lte", "between"}
                and not condition.relation_ref and owners and owners <= retired):
            continue
        retained.append(condition)
    if not retained:
        # This is the old descriptive list, not the original request or answers.
        understood.requirements.filters = []
    plan.filters = retained


async def _load_dictionary(run):
    from .dictionary_context import raw_dictionary

    packet = run.agent_memory["prepared_context"][-1]["packet"]
    return await asyncio.to_thread(raw_dictionary, packet)


async def _probe_fields(workflow, run, ontology, packet, initial):
    """Sample eligible fields sequentially through the existing read-only executor."""
    from .field_value_probe import inspect_values
    from .run_state import revision

    observations = []
    packet["field_value_observations"] = observations
    for row in packet["objects"]:
        obj = row["object"]
        for prop in obj.get("properties", []):
            if prop["name"] == obj.get("primaryKey"):
                continue
            if run.agent_memory.get("user_cancelled") or revision(run) != initial:
                raise TaskSupersededError("取值探查期间需求已更新")
            try:
                sample = await inspect_values(workflow, run, ontology, packet, obj["name"], prop["name"])
            except (TaskSupersededError, PermissionError):
                raise
            except Exception:
                # Optional samples may be unavailable, including restricted columns.
                continue
            observations.append(sample)


async def _direct_sql(workflow, run, question, ontology, packet, initial):
    """Generate from original evidence and independently review every proposed program."""
    from .clarifications import clarification_policy
    from .run_state import revision

    await _probe_fields(workflow, run, ontology, packet, initial)
    payload = context(workflow, run, question)
    _apply_evidence_rules(payload)
    payload["original_request"] = question
    payload["raw_dictionary"] = await _load_dictionary(run)
    if run.agent_memory.get("user_cancelled") or revision(run) != initial:
        raise TaskSupersededError("取值探查期间需求已更新")
    run.agent_memory["sql_request_context"] = [
        {"request": question, "requirement_contract": {"summary": question}, "direct": True}
    ]
    try:
        program = await structured(workflow, run, DIRECT_AUTHOR, payload, SQLProgram)
        check = {**payload, "request": {"summary": question}}
        program = await check_coverage(workflow, run, check, program, direct=True)
    except NeedsClarification as issue:
        policy = clarification_policy(run)
        count = policy["answered_rounds"]
        if count >= policy["max_rounds"]:
            raise ValueError(f"已达到澄清轮次上限，仍需确认：{issue}") from issue
        item = ClarificationQuestion(
            id="business_scope" if not count else f"business_scope_{count + 1}",
            field="business_scope", question=str(issue), reason="需要确认影响查询结果的业务口径。",
        )
        draft = RequirementDraft(summary=question, status="awaiting_clarification", clarifications=[item])
        return AnalysisOutcome(plan=None, requirement=draft, model_mode="sql-native")

    draft = RequirementDraft(
        status="ready", summary=program.summary, analysis_steps=[step.purpose for step in program.steps],
        output_fields=list(program.steps[-1].output_columns), assumptions=program.assumptions, evidence=run.evidence,
    )
    plan = QueryPlan(
        domain=run.domain, intent=program.summary, sql_program=program,
        execution_mode="sequential_queries" if len(program.steps) > 1 else "single_query",
        assumptions=program.assumptions, evidence=run.evidence,
    )
    return AnalysisOutcome(plan=plan, requirement=draft, model_mode="sql-native")


def _missing_joins(report, packet, recheck=()):
    """Only require paths between objects identified as necessary, never all catalog candidates."""
    from .ontology_paths import connect_objects

    if report.questions or report.technical_gaps:
        return
    groups = list(recheck)
    if packet.get("gaps") and not groups:
        groups.append([use.object for use in report.required_object_uses])
    for group in groups:
        names = set(group)
        try:
            connect_objects(names, packet.get("relations", []))
        except ValueError:
            # Gap objects share the selection contract's eight-object limit.
            anchor, *others = sorted(names)
            for name in others:
                try:
                    connect_objects({anchor, name}, packet.get("relations", []))
                except ValueError:
                    report.technical_gaps.append(QueryConfigurationGap(
                        kind="relation", objects=[anchor, name], required_for="join", evidence_refs=["ontology"],
                        summary="当前配置中仍缺少所需的关联关系。",
                        resolution="请技术人员补齐关联条件并使其生效，再继续本次查询。",
                    ))


async def analyse(workflow, run, question, ontology, scope, *, direct=True):
    from .prepared_context import prepare_full_context, prepare_context, ready_for_sql
    from .clarifications import validate_questions
    from .clarifications import (
        clarification_policy,
        prune_answered_questions,
        route_business_definitions,
    )
    from .run_state import revision

    initial = revision(run)
    # Reuse and supplementary tools must agree on the authoritative revision.
    from .prepared_context import confirmed_fact_context

    confirmed_fact_context(workflow, run)
    knowledge_pages = {}
    previous_packet = (run.agent_memory.get("prepared_context") or [{}])[-1].get("packet", {})
    # A configuration retry must recover the original objects before authoring.
    rechecking = (run.continuation or {}).get("configuration_recheck")
    saved = await prepare_full_context(workflow, run, question, ontology) if direct and not rechecking else None
    if saved is None:
        # Large catalogs need selection first. Keep the existing gap and relation
        # recovery workflow if the selected objects still lack a physical path.
        with analysis_sampling():
            saved = await prepare_context(
                workflow, run, question, ontology, scope, knowledge_pages=knowledge_pages
            )
    # Root dataSourceId is inherited by objects in single-source domains.
    for obj in saved["packet"].get("objects", []):
        obj["object"].setdefault("dataSourceId", ontology.get("dataSourceId", ""))
    if revision(run) != initial:
        raise TaskSupersededError("资料准备期间需求已更新")
    if direct and (not rechecking or saved.get("relation_only")) and ready_for_sql(saved["packet"]):
        return await _direct_sql(workflow, run, question, ontology, saved["packet"], initial)
    policy = clarification_policy(run)
    previous = run.agent_memory.get("sql_understanding", [])
    if not policy["business_allowed"]:
        legacy = run.query_rehearsal or (run.continuation or {}).get("query_rehearsal")
        legacy = legacy.model_dump(mode="json") if hasattr(legacy, "model_dump") else legacy or {}
        snapshot = (
            previous[-1]
            if previous
            else {k: v for k, v in legacy.items() if k in Understanding.model_fields}
        )
        understood = Understanding.model_validate(snapshot or {"summary": question})
        normalize_plan_refs(understood.logical_plan, saved["packet"])
        if run.user_answers:
            _retire_range_hints(understood, previous_packet, saved["packet"])
        understood.questions = []
        understood.technical_gaps = [
            g
            for g in understood.technical_gaps
            if all(
                any(
                    f.question_id == c.question_id and f.value in c.values for f in run.user_answers
                )
                for c in g.depends_on
            )
        ]
        for gap in understood.technical_gaps:
            gap.depends_on = []
    else:
        from .research_tools import ResearchTools

        toolkit = ResearchTools(workflow, run, ontology, scope)
        toolkit.start_phase("需求理解与口径确认")
        toolkit.context_state = saved
        toolkit.knowledge_pages = knowledge_pages

        def guard():
            if revision(run) != initial:
                raise TaskSupersededError("需求已更新，停止旧分析")

        toolkit.task_guard = guard
        task = context(workflow, run, question)
        # Generated search terms and per-term hit counts are diagnostics, not
        # evidence of the user's intent. Keep the actual evidence and warnings.
        analyst_materials = task.get("materials", {})
        analyst_materials.pop("knowledge_keywords", None)
        analyst_materials.pop("knowledge_retrieval", None)
        # A numeric ceiling can be mistaken for a target by the planner.
        task["clarification_policy"] = {
            key: policy[key] for key in ("direction_allowed", "business_allowed")
        }
        from .prepared_context import lightweight_object_catalog
        available_catalog = {obj["name"]: obj for obj in ontology.get("objects", [])}
        bounded_catalog = lightweight_object_catalog(
            available_catalog,
            ontology.get("relations", []),
            question + " " + " ".join(str(item.get("value", "")) for item in confirmed_fact_context(workflow, run)),
        )
        task["object_catalog"] = [
            {k: o.get(k) for k in ("name", "label", "description")}
            for o in bounded_catalog.values()
        ]
        task["knowledge_base_ids"] = ontology.get("knowledgeBaseIds", [])
        check_codes = bool(task["knowledge_base_ids"]) or any(
            prop.get("has_dictionary") for row in saved["packet"].get("objects", [])
            for prop in row["object"].get("properties", [])
        )
        if check_codes:
            task["dictionary_requirements"] = (
                "已启用字段核对。你负责定位筛选属性与业务含义，后续系统负责查码。"
                "缺少具体编码仍须提交逻辑计划，不要追问或报配置缺口。"
            )
        if task["knowledge_base_ids"]:
            task["knowledge_evidence_requirements"] = (
                "首轮检索已完成。只用明确适用的业务定义补足口径。"
                "多个可选标准或计算方式会改变结果时，第一步直接提交带问题的 AgentSubmission。"
                "即使能探查多个字段，也不要用 inspect_field_values 或 search_wiki 替用户选标准。"
                "仅缺少必要的文档事实才补读。"
                "普通筛选值、简称和码值映射交给后续字段核对。"
            )
        submission = create_model(
            "AgentSubmission", __base__=AgentSubmission, payload=(Understanding, ...)
        )

        def parse(value):
            report = Understanding.model_validate(value)
            # Reuse form dependency validation, not the query compiler.
            validate_questions(report.questions)
            from .query_alignment import validate_required_object_gaps

            normalize_plan_refs(report.logical_plan, toolkit.context_state["packet"])
            if direct:
                _missing_joins(report, toolkit.context_state["packet"])
            if check_codes:
                validate_mapping_handoff(report, toolkit.context_state["packet"], run.question)
            errors = validate_required_object_gaps(report, toolkit.context_state["packet"])
            if errors:
                raise ValueError("；".join(errors) + "。重新核对最小必要对象；移除可省略关联的缺口，保留有依据的真实障碍。")
            return report

        from .query_context_wire import encode_payload

        tools = toolkit.tools()
        with analysis_sampling():
            value, memory = await run_agent(
                workflow.model,
                UNDERSTAND,
                encode_payload(task),
                tools,
                [],
                toolkit.event,
                parse,
                submission,
                max_models=12,
                max_tools=10,
                task_guard=guard,
                bounded_protocol=True,
                track_progress=False,
            )
        understood = parse(value)
        run.agent_memory["analyst"] = memory
    report = QueryUnderstanding(**understood.model_dump(mode="json"))
    if policy["business_allowed"] and not run.user_answers:
        from .field_value_probe import numeric_grouping_question

        grouping = numeric_grouping_question(question, report, saved["packet"])
        if grouping:
            report.questions.append(grouping)
    from .query_relation_repair import supplement
    if direct:
        _missing_joins(report, saved["packet"], saved.get("recheck_relations", []))
    repaired = await supplement(workflow, run, question, ontology, scope, saved, report)
    route_business_definitions(report)
    prune_answered_questions(report, run.user_answers)
    validate_questions(report.questions)
    from .business_copy import polish_public_text

    await polish_public_text(workflow, run, report)
    logical_plan_errors = validate_logical_refs(report.logical_plan, saved["packet"])
    if logical_plan_errors:
        # Keep valid filters for dictionary checks even if a projection hint was invalid.
        run.agent_memory["logical_plan_validation"] = [{"errors": logical_plan_errors}]
        report.logical_plan = recover_plan(report.logical_plan, saved["packet"])
    if (
        report.questions
        and not policy["business_allowed"]
        and report.target_state != "needs_direction"
    ):
        raise ValueError("已提交业务答案，生成过程不能再次新增同阶段问题")
    from .field_mapping import field_diagnostic, verify_filters

    field_diagnostic(
        "filter_plan", run_id=run.id, question=run.question,
        confirmed_answers=confirmed_fact_context(workflow, run),
        requirement_filters=report.requirements.filters,
        filters=report.logical_plan.filters if report.logical_plan else [],
        join_filters=report.logical_plan.join_filters if report.logical_plan else [],
        plan_reference_errors=logical_plan_errors,
        questions=[q.id for q in report.questions],
        existing_gaps=report.technical_gaps,
    )
    # A join-only rehearsal need not invent a filter plan. Once its path is
    # proven, D+ has the same raw evidence as an already connected query.
    if not report.questions and not report.technical_gaps and not (direct and repaired and not report.logical_plan):
        await verify_filters(workflow, run, question, ontology, saved["packet"], report,
                             knowledge_pages, confirmed_fact_context(workflow, run))
        if revision(run) != initial or run.agent_memory.get("user_cancelled"):
            raise TaskSupersededError("字段核对期间需求已更新")
    align_metric_outputs(report)
    run.query_rehearsal = report
    run.agent_memory["sql_understanding"] = [report.model_dump(mode="json")]
    draft = RequirementDraft(
        summary=report.summary,
        analysis_steps=report.skeleton,
        **report.requirements.model_dump(mode="json"),
        evidence=run.evidence,
        clarifications=report.questions,
        technical_gaps=report.technical_gaps,
        clarification_stage="direction" if report.target_state == "needs_direction" else "business",
        clarification_round=policy["answered_rounds"],
        status="awaiting_clarification" if report.questions or report.technical_gaps else "ready",
        logical_plan=report.logical_plan,
    )
    workflow.emit(
        run,
        "rehearsal.ready",
        run.status,
        {
            "summary": report.summary,
            "questions": len(report.questions),
            "technical_gaps": len(report.technical_gaps),
            "skeleton": report.skeleton,
        },
        "analyst",
    )
    if report.questions or report.technical_gaps:
        return AnalysisOutcome(plan=None, requirement=draft, model_mode="sql-native")
    # Retrieval needs the expanded question. SQL receives the original turn and
    # the complete, structured answers separately (including option meanings).
    original = workflow._analysis_question(run) if run.user_answers else question
    if direct:
        # Keep the recovery report for the UI. Author only from current
        # evidence, the original question and explicit user confirmations.
        return await _direct_sql(workflow, run, original, ontology, saved["packet"], initial)

    # The staged author uses the confirmed planning contract.
    payload = sql_context(workflow, run, original, draft)
    run.agent_memory["sql_request_context"] = [{
        "request": original,
        "requirement_contract": deepcopy(payload["request"]),
    }]
    confirmed = bool(payload.get("confirmed_answers"))
    authored = await structured(
        workflow, run, AUTHOR_CONFIRMED if confirmed else AUTHOR, payload,
        ConfirmedSQLProgram if confirmed else SQLProgram,
    )
    proposals = getattr(authored, "confirmed_numeric_filters", [])
    program = (SQLProgram.model_validate(authored.model_dump(exclude={"confirmed_numeric_filters"}))
               if isinstance(authored, ConfirmedSQLProgram) else authored)
    confirmed_plan = confirmed_numeric_plan(program, proposals, payload["materials"], payload["confirmed_answers"])
    if confirmed_plan:
        payload["confirmed_numeric_plan"] = confirmed_plan.model_dump(mode="json")
    program = await check_coverage(workflow, run, payload, program)
    confirmed_plan = confirmed_numeric_plan(program, proposals, payload["materials"], payload["confirmed_answers"])
    await polish_public_text(workflow, run, program)
    if confirmed:
        # Keep provisional planning in the rehearsal. Publish only resolved
        # comparisons tied to the confirmed response and the final SQL.
        draft = RequirementDraft(
            version=draft.version,
            status="ready",
            clarification_stage=draft.clarification_stage,
            clarification_round=draft.clarification_round,
            evidence=draft.evidence,
            data_scope=draft.data_scope,
            summary=program.summary,
            analysis_steps=[s.purpose for s in program.steps],
            output_fields=list(program.steps[-1].output_columns),
            assumptions=program.assumptions,
            logical_plan=confirmed_plan,
        )
        if confirmed_plan:
            run.agent_memory["sql_request_context"][-1]["requirement_contract"]["logical_plan"] = (
                confirmed_plan.model_dump(mode="json")
            )
            field_diagnostic("confirmed_numeric_plan", run_id=run.id,
                             question=run.question, filters=confirmed_plan.model_dump(mode="json")["filters"])
    plan = QueryPlan(
        domain=run.domain,
        intent=program.summary,
        sql_program=program,
        execution_mode="sequential_queries" if len(program.steps) > 1 else "single_query",
        assumptions=program.assumptions,
        evidence=run.evidence,
        logical_plan=draft.logical_plan,
    )
    return AnalysisOutcome(plan=plan, requirement=draft, model_mode="sql-native")


def _temporary_scalar_choices(steps, trees):
    """Show the existing reviewer where a grouped join might discard distinct values."""
    from sqlglot import exp

    choices = []
    for step, tree in zip(steps, trees):
        for node in tree.find_all(exp.Min, exp.Max, exp.AnyValue):
            select = node.find_ancestor(exp.Select)
            if select is None or not select.args.get("group") or node.find_ancestor(exp.Window):
                continue
            choices.append({"step": step.name, "expression": node.sql()[:200]})
            if len(choices) == 12:
                return choices
    return choices


async def check_coverage(workflow, run, payload, program, *, direct=False):
    """One independent comparison, no tools, no review/author negotiation loop."""
    from sqlglot import exp

    from .query_alignment import inspect_alignment
    logical = payload.get("request", {}).get("logical_plan")
    from semora_contracts import LogicalQueryPlan
    logical = LogicalQueryPlan.model_validate(logical) if logical else None
    alignment = inspect_alignment(logical, program, payload.get("materials", {}))
    run.agent_memory["sql_alignment"] = [{"findings": alignment}]
    # A plain projection with no deterministic finding has no scope/aggregation interaction to reconcile.
    from .sql_dialect import parse_query
    trees = [parse_query(s.sql, s.dialect or "postgres") for s in program.steps]
    verified = payload.get("materials", {}).get("verified_filter_values")
    if not direct and not verified and not alignment and len(trees) == 1 and not any(
        trees[0].find(t) for t in (exp.AggFunc, exp.Join, exp.Subquery)
    ):
        return program
    try:
        packet = payload.get("materials", {})
        from .sql_review_context import review_materials

        comparison = {
            "sql_contract": payload["sql_contract"],
            "request": payload.get("original_request", payload["request"]),
            "logical_plan": logical.model_dump(mode="json") if logical else None,
            "confirmed_answers": payload.get("confirmed_answers", []),
            "data_sources": payload.get("data_sources", []),
            "materials": review_materials(packet, trees, confirmed=bool(payload.get("confirmed_answers"))),
            "program_steps": [
                s.model_dump(mode="json", exclude={"purpose"}) for s in program.steps
            ],
            "deterministic_alignment_findings": alignment,
        }
        if payload["sql_contract"].get("temporary_relations"):
            choices = _temporary_scalar_choices(program.steps, trees)
            if choices:
                comparison["temporary_attribute_review"] = {
                    "single_value_expressions": choices,
                    "check": (
                        "这些表达式每组只保留一个值。逐项区分业务指标与补充属性，保留用户要求的极值或已确认的单值规则。"
                        "若仅补充属性且未证明每键单值，擅取一个值会遗漏原需求中的其他值，属于明确冲突。"
                        "请在 edits 提交按完整键保留不同属性值的修正 SQL，维持主体行数和排序。"
                    ),
                }
        if payload.get("confirmed_numeric_plan"):
            comparison["confirmed_numeric_plan"] = payload["confirmed_numeric_plan"]
        if verified:
            comparison["materials"]["verified_filter_values"] = verified
            comparison["mapping_review"] = (
                "逐项对照已核实的字段映射与各步骤 SQL、绑定参数，检查取值、前导零、"
                "适用字段及漏项。仅在明确不一致时修正，保留业务等价写法。"
            )
        if direct:
            comparison["raw_dictionary"] = await _load_dictionary(run)
        reviewed = await asyncio.wait_for(
            structured(
                workflow,
                run,
                DIRECT_COVERAGE if direct else COVERAGE,
                comparison,
                DirectReview if direct else CoverageReview,
            ),
            timeout=model_stage_budget(60),
        )
        if isinstance(reviewed, DirectReview):
            if reviewed.decision == "clarify":
                raise NeedsClarification(reviewed.question or "请补充尚未明确的业务口径。")
            if reviewed.decision == "pass":
                return program
        if reviewed.edits:
            candidate = apply_coverage_edits(program, reviewed)
            findings = inspect_alignment(logical, candidate, payload.get("materials", {}))
    except (TaskSupersededError, PermissionError, NeedsClarification):
        raise
    except Exception as exc:
        import logging
        logging.getLogger(__name__).exception("Optional SQL review failed for run %s", run.id)
        workflow.emit(
            run,
            "sql.coverage.unavailable",
            run.status,
            {
                "summary": "一致性核对未完成，保留原SQL进入数据库校验",
                "error_type": type(exc).__name__,
                "reason": "本次一致性复查暂不可用",
            },
            "sql_author",
        )
        run.delivery_warnings.append("SQL已生成，一致性复查未完成；后续继续数据库校验与只读执行。")
        return program
    if reviewed.edits:
        workflow.emit(
            run,
            "sql.semantic.corrected",
            run.status,
            {"summary": "；".join(e.change_summary for e in reviewed.edits)[:1200],
             "purposes_preserved": True},
            "sql_author",
        )
        run.agent_memory["sql_alignment"] = [{
            "findings": findings,
            "after_coverage": True,
        }]
        return candidate
    return program


async def repair_step(workflow, run, name, issue):
    attempt = reserve_sql_repair(run, issue)
    step = next(s for s in run.plan.sql_program.steps if s.name == name)
    saved_request = (run.agent_memory.get("sql_request_context") or [{}])[-1]
    question = saved_request.get("request", run.question)
    requirement = saved_request.get("requirement_contract") or run.requirement or run.requirement_draft
    payload = sql_context(workflow, run, question, requirement)
    artifact = run.source_artifacts.get(name)
    # A compile failure may leave the previous artifact in memory. Never
    # present that stale target statement as the output of the current source.
    current_artifact = artifact if artifact and artifact.semantic_sql == step.sql else None
    from .sql_dialect import step_dialect
    target_dialect = step_dialect(step)

    payload.update(
        confirmed_requirement=run.requirement.model_dump(mode="json") if run.requirement else None,
        program=run.plan.sql_program.model_dump(mode="json"),
        current_step=name,
        editable_baseline={"dialect": target_dialect, "sql": step.sql, "parameters": step.parameters},
        execution_diagnostic={
            "target_dialect": target_dialect,
            "target_sql": current_artifact.physical_sql if current_artifact else None,
            "error": issue,
        },
        available_results={
            key: {"columns": r.columns, "column_types": r.column_types}
            for key, r in run.source_results.items()
        },
        prior_repairs=run.agent_memory.get("sql_repairs", []),
    )
    if saved_request.get("direct"):
        payload["raw_dictionary"] = await _load_dictionary(run)
    fixed = await structured(workflow, run, REPAIR, payload, StepRepair)
    if fixed.sql.strip() == step.sql.strip() and fixed.parameters == step.parameters:
        raise ValueError("修复未改变产生错误的SQL，已停止重复处理")
    from .run_state import digest

    before_hash = digest([step.sql, step.parameters])
    step.sql, step.parameters, step.dialect = fixed.sql, fixed.parameters, target_dialect
    run.agent_memory.setdefault("sql_repairs", []).append(
        {"step": name, "error": issue, "change_summary": fixed.change_summary, "attempt": attempt}
    )
    workflow.emit(
        run,
        "sql.repaired",
        run.status,
        {"step": name, "summary": fixed.change_summary, "attempt": attempt,
         "error_stage": issue.get("error_stage"), "error_type": issue.get("error_type"),
         "baseline_before_hash": before_hash, "baseline_after_hash": digest([step.sql, step.parameters])},
        "sql_author",
    )
