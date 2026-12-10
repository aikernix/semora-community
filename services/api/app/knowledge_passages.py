"""Read cited source passages without cutting through a code or its definition."""
import re

from semora_agent.context_budget import encoded_size
from semora_agent.knowledge_budget import READ_BYTES


def passage_windows(text, keywords):
    lines = str(text or "").splitlines()
    terms = [str(term).casefold() for term in keywords if term]
    matches = {i for i, line in enumerate(lines) if any(t in line.casefold() for t in terms)}
    headings = {}
    header = None
    windows = {}
    for i, line in enumerate(lines):
        heading = re.match(r"^\s*(#{1,6})\s", line)
        if heading:
            level = len(heading[1])
            headings = {depth: index for depth, index in headings.items() if depth < level}
            headings[level], header = i, None
        if i and re.fullmatch(r"[\s|:\-]+", line) and "|" in line and "-" in line:
            header = i - 1
            continue
        scope = set(headings.values())
        if header is not None and "|" in line:
            scope.add(header)
        if not line.strip() or i in scope and i not in matches:
            continue
        in_topic = bool(scope & matches)
        if matches and i not in matches and not in_topic:
            continue
        # Column headers and enclosing headings preserve scope. No code row is truncated.
        neighbors = (i,) if in_topic or "|" in line or not matches else range(
            max(0, i - 1), min(len(lines), i + 2)
        )
        prefix = tuple(lines[j] for j in sorted(scope))
        body = "\n".join(lines[j] for j in neighbors if j not in scope and lines[j].strip())
        if body:
            windows.setdefault((prefix, body), None)
    return list(windows)


def passage_pages(text, keywords, limit=READ_BYTES):
    pages, sections, lines = [], [], []
    current_scope = ()
    oversized = False
    for scope, body in passage_windows(text, keywords):
        entry = "\n".join((*scope, body))
        if encoded_size(entry) > limit:
            oversized = True
            continue
        if lines and scope != current_scope:
            sections.append("\n".join(lines))
            lines = []
        candidate = [*lines, body] if lines else [*scope, body]
        if encoded_size("\n\n".join([*sections, "\n".join(candidate)])) > limit:
            pages.append("\n\n".join([*sections, *(["\n".join(lines)] if lines else [])]))
            sections, candidate = [], [*scope, body]
        current_scope, lines = scope, candidate
    if lines:
        pages.append("\n\n".join([*sections, "\n".join(lines)]))
    return pages, oversized


def knowledge_excerpt(text, keywords, limit=READ_BYTES):
    pages, oversized = passage_pages(text, keywords, limit)
    content = pages[0] if pages else ""
    return {
        "content": content,
        "excerpted": content != str(text or "").strip(),
        "original_chars": len(str(text or "")),
        "passage_pages": len(pages),
        "oversized_passage": oversized,
    }
