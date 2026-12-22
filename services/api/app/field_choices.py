"""Ground business choices in field evidence and resume from server-side choices."""
import hashlib
import json
import re

from pydantic import BaseModel, Field
from semora_contracts import ClarificationOption, ClarificationQuestion

from .clarifications import clarification_policy


class Candidate(BaseModel):
    label: str = Field(min_length=1, max_length=160)
    code: str | int | float | bool
    quote: str = Field(min_length=1, max_length=600)


def narrow_literal(candidates, question, meaning, entries=()):
    """Use an explicit name fragment only if multiple labels actually support it."""
    from collections import Counter

    suffix = re.search(r"后半段|结尾|末尾|后缀|后几个字", question)
    prefix = re.search(r"前半段|开头|前缀|前几个字", question)
    if bool(suffix) == bool(prefix):
        return candidates
    occurrences = Counter()
    for candidate in candidates:
        label = candidate.label
        for length in range(2, len(label) + 1):
            part = label[-length:] if suffix else label[:length]
            if part in question and part in meaning:
                occurrences[part] += 1
    parts = [part for part, count in occurrences.items() if count >= 2]
    if not parts:
        return candidates
    longest = max(map(len, parts))
    anchors = tuple(part for part in parts if len(part) == longest)
    def matches(label):
        return label.endswith(anchors) if suffix else label.startswith(anchors)

    selected = [c for c in candidates if matches(c.label)]
    # Only offer extra choices for a literal, unqualified fragment. Never apply
    # these codes automatically or combine vocabularies from different tables.
    if (len(anchors) != 1 or not entries or re.search(r"排除|不含|不包括|不包含|除了|仅限|不要|层级", question)
            or len({(r.get("title"), r.get("source_table")) for r in entries}) != 1):
        return selected
    pairs = {}
    for entry in entries:
        for line in re.split(r"[；;\n]", entry["text"]):
            match = re.fullmatch(r"([\w.-]{1,64})\s*[=：:]\s*([^|=：:]{1,160})", line.strip())
            if match and matches(match[2]):
                pairs[match[1], match[2]] = line.strip()
    known = {(str(c.code), c.label) for c in selected}
    if not known < pairs.keys() or len(pairs) > 128:
        return selected
    expanded = selected + [Candidate(code=k, label=v, quote=q)
                           for (k, v), q in pairs.items() if (k, v) not in known]
    return expanded if grounded(expanded, [r["text"] for r in entries]) else selected


def grounded(candidates, sources, *, minimum=2):
    """Reject a fabricated option, a duplicate meaning or a shared code as a set."""
    if len(candidates) < minimum:
        return False
    labels, codes = set(), set()
    for candidate in candidates:
        label = candidate.label.strip().casefold()
        code = str(candidate.code).strip()
        if not label or not code or label in labels or code in codes or label == code.casefold():
            return False
        if candidate.label not in candidate.quote or not any(candidate.quote in s for s in sources):
            return False
        if not re.search(r"(?<![\w.])" + re.escape(code) + r"(?![\w.])",
                         candidate.quote.replace(candidate.label, "", 1), re.ASCII):
            return False
        labels.add(label)
        codes.add(code)
    return True


def choice_id(item):
    identity = [item[k] for k in ("ref", "id", "meaning")]
    return "field_choice_" + hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:20]


def can_ask(run, item):
    policy = clarification_policy(run)
    return (policy["answered_rounds"] < policy["max_rounds"]
            and not any(f.question_id == choice_id(item) for f in run.user_answers))


def fingerprint(records):
    return hashlib.sha256(json.dumps(records, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def ask(run, item, candidates, records):
    key = choice_id(item)
    names = [c.label for c in candidates]
    options = [ClarificationOption(id=f"{key}_{i}", label=name, value=name)
               for i, name in enumerate(names)]
    # The all option refers only to the displayed list, never to an unrestricted filter.
    if item["operator"] in {"eq", "neq", "in", "not_in", "like"}:
        options.append(ClarificationOption(id=key + "_all", label="以上全部",
                       value="、".join(names), description="选择上面列出的全部项目"))
    memory = run.agent_memory.setdefault("field_choices", [])
    memory[:] = [row for row in memory if row["key"] != key]
    memory.append(dict(key=key, digest=fingerprint(records),
                       choices=[c.model_dump() for c in candidates]))
    field = item["property"].get("label") or "筛选范围"
    return ClarificationQuestion(
        id=key, field=field,
        question=f"「{field}」有多个匹配项，您指的是哪一项？",
        reason="不同选项对应不同的查询范围。", options=options,
    )


def selected(run, item, records):
    """Return None for fresh/free-text input and [] for stale evidence."""
    key = choice_id(item)
    fact = next((f for f in run.user_answers if f.question_id == key), None)
    if not fact:
        return None
    saved = next((r for r in run.agent_memory.get("field_choices", []) if r["key"] == key), None)
    if not saved:
        return None
    choices = [Candidate.model_validate(c) for c in saved["choices"]]
    selected = [c for c in choices if c.label == fact.value]
    if fact.value == "、".join(c.label for c in choices):
        selected = choices
    if not selected:
        return None
    if saved["digest"] != fingerprint(records):
        return []
    return selected
