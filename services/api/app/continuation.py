"""Explicit business handoff between attempts; never transfer execution authority."""

from __future__ import annotations

import json

from pydantic import ValidationError
from semora_contracts import ConfirmedFact


class RetryUnavailable(ValueError):
    """No original demand could be recovered inside this user's request."""


def is_retry(question: str) -> bool:
    return question.strip().rstrip("。！!") in {
        "重试", "继续", "再试一次", "重新执行", "按原口径继续",
    }


def _retry_request(source, session, store):
    # Some older attempts persisted just the button's "继续". Look back only
    # within the same owned demand if there is no original form to recover.
    for key in reversed(session.run_ids):
        prior = store.runs.get(key)
        if (not prior or prior.session_id != session.id or prior.domain != session.domain
                or store.run_actors.get(key) != session.owner_user_id):
            break
        previous = prior.continuation or {}
        history = [q for q in previous.get("question_history") or []
                   if isinstance(q, str) and q.strip() and not is_retry(q)]
        if not previous.get("fresh_retry") and prior.question.strip() and not is_retry(prior.question):
            history.append(prior.question)
        if history:
            return history, prior
        objective = session.requirement_form.get("objective")
        if isinstance(objective, str) and objective.strip() and not is_retry(objective):
            return [objective], source
        if prior.message_mode == "new":
            break
    raise RetryUnavailable("未找到原始查询需求，请新建查询并填写需求")


def _submitted_answers(source):
    answers = source.user_answers or (source.requirement.confirmed_facts if source.requirement else [])
    if answers:
        return [fact.model_copy(deep=True) for fact in answers]
    # Some old rounds contain only display fragments, not complete submissions.
    submitted = {}
    for step in source.alignment_rounds:
        if not isinstance(step.get("answers"), list):
            continue
        for answer in step["answers"]:
            try:
                fact = ConfirmedFact.model_validate(answer)
            except ValidationError:
                continue
            if fact.question_id and fact.value:
                submitted[fact.question_id] = fact
    return list(submitted.values())


def prepare_retry(run, source, session, store):
    """Start a fresh attempt from the owner's words and explicit answers only."""
    history, original = _retry_request(source, session, store)
    previous = original.continuation or {}
    run.question = "\n".join(history)
    run.user_answers = _submitted_answers(source)
    if original is not source and not run.user_answers:
        run.user_answers = _submitted_answers(original)
    run.continuation = {
        "fresh_retry": True,
        "source_run_id": source.id,
        "root_run_id": previous.get("root_run_id", original.id),
        "question_history": history,
        "confirmed_facts": [a.model_dump(mode="json") for a in run.user_answers],
        "legacy_confirmations": "" if run.user_answers else (
            legacy_confirmations(original) or previous.get("legacy_confirmations", "")
        ),
        "clarification_history": [
            *previous.get("clarification_history", []), *original.clarification_history,
        ],
    }


def legacy_confirmations(run):
    # Older runs did not persist answers separately. Only inspect framework-built
    # Human messages; never promote model messages or tool output to user facts.
    for item in reversed(run.agent_memory.get("analyst", [])):
        if item.get("type") != "human":
            continue
        try:
            request = json.loads(item.get("data", {}).get("content", "")).get("request", "")
        except (ValueError, TypeError, AttributeError):
            continue
        if isinstance(request, str) and "。用户补充确认：" in request:
            return request.rsplit("。用户补充确认：", 1)[1]
    return ""


def handoff(source, session):
    previous = source.continuation or {}
    facts = {f["question_id"]: f for f in previous.get("confirmed_facts", [])}
    if source.requirement:
        facts.update(
            {f.question_id: f.model_dump(mode="json") for f in source.requirement.confirmed_facts}
        )
    for round in source.alignment_rounds:
        for fact in round.get("answers", []):
            if fact.get("question_id"):
                facts[fact["question_id"]] = fact
    facts.update({f.question_id: f.model_dump(mode="json") for f in source.user_answers})
    counts = dict(previous.get("role_rounds", {}))
    for event in source.events:
        if event.event == "agent.model.started":
            role = event.data.get("agent", "analyst")
            counts[role] = counts.get(role, 0) + 1
    draft = (
        source.requirement_draft.model_dump(mode="json")
        if source.requirement_draft
        else previous.get("draft")
    )
    plan = source.plan or source.proposed_plan or previous.get("candidate_plan")
    if hasattr(plan, "model_dump"):
        plan = plan.model_dump(mode="json")
    history = previous.get("question_history", []) + [source.question]
    return {
        "clarification_history": list(
            {
                item["key"]: item
                for item in [
                    *previous.get("clarification_history", []),
                    *source.clarification_history,
                ]
            }.values()
        ),
        "source_run_id": source.id,
        "root_run_id": previous.get("root_run_id", source.id),
        "question_history": [history[0], *history[-11:]] if len(history) > 12 else history,
        "requirement_form": previous.get(
            "requirement_form", {} if source.message_mode == "new" else session.requirement_form
        ),
        "confirmed_facts": list(facts.values()),
        "confirmed_fact_context": source.agent_memory.get("confirmed_fact_context")
        or previous.get("confirmed_fact_context", []),
        "legacy_confirmations": legacy_confirmations(source)
        or previous.get("legacy_confirmations", ""),
        "draft": draft,
        "candidate_plan": plan,
        "query_rehearsal": source.query_rehearsal.model_dump(mode="json")
        if source.query_rehearsal
        else previous.get("query_rehearsal"),
        "confirmed_requirement": source.requirement.model_dump(mode="json")
        if source.requirement
        else previous.get("confirmed_requirement"),
        "previous_error": source.error,
        "failed_stage": next(
            (e.status.value for e in reversed(source.events) if e.status.value != "failed"),
            "received",
        ),
        "model_round_offset": sum(counts.values()),
        "role_rounds": counts,
        "ontology": source.ontology.model_dump(mode="json") if source.ontology else None,
        "evidence_origin_at": previous.get("evidence_origin_at", source.created_at.isoformat()),
    }
