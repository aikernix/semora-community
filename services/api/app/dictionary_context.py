"""Load dictionary text within the authorized physical field scope."""

import logging
import os
import re
from collections import defaultdict

from psycopg import Error
from semora_agent.context_budget import encoded_size

import psycopg

log = logging.getLogger(__name__)
PARTIAL = "部分原文，仅供精确匹配，不代表完整集合：\n"


def column_key(value):
    return (value or "").rsplit(".", 1)[-1].strip().lower()


def entries(source, columns, labels, *, content=False):
    dsn = os.getenv("METADATA_DATABASE_URL")
    if not dsn or not source or not columns:
        return []
    # Source is the isolation boundary.
    projection = "title,content" if content else "title,NULL::text"
    args = [source, list(columns), list(labels)]
    try:
        with psycopg.connect(dsn, connect_timeout=4) as db:
            return db.execute(
                f"""SELECT DISTINCT table_name,column_name,{projection}
                FROM semora_meta.datasource_dictionary
                WHERE datasource_id=%s AND
                  (lower(regexp_replace(regexp_replace(column_name,'^.*[.]',''),
                       '^[[:space:]]+|[[:space:]]+$','','g'))=ANY(%s)
                   OR (coalesce(column_name,'') ~ '^[[:space:]]*$' AND title=ANY(%s)))
                ORDER BY 1,2,3,4""",
                args,
            ).fetchall()
    except Error as exc:
        log.warning("Dictionary lookup unavailable: %s", type(exc).__name__)
        return []


def labels(prop):
    return {v for v in (prop.get("label"), prop.get("column"), prop.get("description")) if v}


def matches(prop, col, title):
    if (col or "").strip():
        key = column_key(col)
        return bool(key) and key == column_key(prop.get("column") or prop["name"])
    return title in labels(prop)


def scope(objects, fallback):
    by_source = defaultdict(list)
    for obj in objects:
        source = obj.get("dataSourceId") or fallback
        if source:
            by_source[source].extend((obj, p) for p in obj.get("properties", []))
    return by_source


def index(objects, fallback):
    for source, fields in scope(objects, fallback).items():
        columns = {column_key(p.get("column") or p["name"]) for _, p in fields}
        names = {v for _, p in fields for v in labels(p)}
        for table, col, title, _ in entries(source, columns, names):
            found = [(o, p) for o, p in fields if matches(p, col, title)]
            if (col or "").strip() or len(found) == 1:
                for o, p in found:
                    yield o, p, title


def mark(packet, fallback):
    for _, p, _ in index([r["object"] for r in packet["objects"]], fallback):
        p["has_dictionary"] = True


def hints(objects, fallback, query):
    found = {}
    for obj, p, title in index(objects, fallback):
        if title and title.casefold() in query.casefold():
            found[obj["name"], p["name"]] = dict(object=obj["name"], field=p["name"], label=title)
    return list(found.values())[:24]


def lookup(fields, refs, fallback):
    """One lookup per requested source; title uniqueness uses the entire selected scope."""
    all_fields = scope([*{id(o): o for o, _ in fields.values()}.values()], fallback)
    targets = defaultdict(list)
    result = defaultdict(list)
    for ref in dict.fromkeys(refs):
        obj, prop = fields[ref]
        source = obj.get("dataSourceId") or fallback
        if source:
            targets[source].append((ref, obj, prop))
    for source, selected in targets.items():
        columns = {column_key(p.get("column") or p["name"]) for _, _, p in selected}
        names = {v for _, _, p in selected for v in labels(p)}
        for table, col, title, text in entries(
            source, columns, names, content=True
        ):
            if (
                not (col or "").strip()
                and sum(matches(p, col, title) for o, p in all_fields[source]) != 1
            ):
                continue
            for ref, obj, prop in selected:
                if matches(prop, col, title):
                    origin = (table or "").strip() or (col or "").rpartition(".")[0].strip()
                    result[ref].append(dict(title=title, source_table=origin or None, text=text))
    return result


def raw_dictionary(packet):
    """Load original entries for all published fields in the prepared packet."""
    fields = {
        (obj["name"], prop["name"]): (obj, prop)
        for row in packet["objects"]
        for obj in [row["object"]]
        for prop in obj.get("properties", [])
    }
    records = lookup(fields, list(fields), None)
    multiple = len({obj.get("dataSourceId") for obj, _ in fields.values()}) > 1
    result = []
    for key, entries in records.items():
        if entries:
            obj, prop = fields[key]
            item = {"table": obj["table"], "column": prop.get("column") or prop["name"], "entries": entries}
            if multiple:
                item["data_source_id"] = obj.get("dataSourceId")
            result.append(item)
    return result


def terms(text):
    return set(re.findall(r"(?=([一-鿿]{2}))", text)) | set(
        re.findall(r"[a-z0-9_-]+", text.casefold())
    )


def pages(records, meaning, query, byte_limit):
    """Only rank oversized dictionaries. Never cut a mapping in the middle."""
    if encoded_size(records) <= byte_limit:
        yield records
        return
    focus, words = terms(meaning), terms(query)
    chars = set(re.findall(r"[一-鿿]", meaning + " " + query))
    ranked = {}
    for entry in records:
        for line in re.split(r"[；;\n]", entry["text"]):
            if not line.strip() or line == PARTIAL.strip():
                continue
            tokens = terms(line)
            score = (len(tokens & focus), len(tokens & words), len(chars.intersection(line)))
            ranked[(entry["title"], entry.get("source_table")), line] = score
    window = {}
    used = 2
    for (key, line), _ in sorted(ranked.items(), key=lambda x: x[1], reverse=True):
        size = encoded_size(line) + 1
        entry = dict(title=key[0], source_table=key[1], text=PARTIAL)
        overhead = encoded_size(entry) + 2
        if window and used + size + (0 if key in window else overhead) > byte_limit:
            yield list(window.values())
            window, used = {}, 2
        if key not in window:
            window[key] = entry
            used += overhead
        window[key]["text"] += line + "\n"
        used += size
    if window:
        yield list(window.values())


def literal_examples(records, meaning, question):
    """Copy short verbatim matches beside a long dictionary; never filter its rows."""
    if encoded_size(records) < 8192:
        return []
    # Search only for fragments shared by user wording AND this condition.
    # Stop at the strongest literal overlap, not the first matching row.
    fragments = re.findall(r"[一-鿿A-Za-z0-9_-]+", str(meaning or ""))
    query = question.casefold()
    lines = [part.strip() for row in records for part in re.split(r"[；;\n]", row["text"])
             if part.strip() and len(part) <= 300]
    for width in range(12, 1, -1):
        anchors = {word[i:i+width].casefold() for word in fragments
                   for i in range(len(word) - width + 1) if word[i:i+width].casefold() in query}
        if not anchors:
            continue
        pattern = re.compile("|".join(map(re.escape, sorted(anchors))), re.I)
        hits = list(dict.fromkeys(line for line in lines if pattern.search(line)))
        if hits:
            return hits if encoded_size(hits) <= 2048 else []
    return []
