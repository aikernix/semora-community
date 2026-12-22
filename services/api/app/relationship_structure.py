"""Check proposed joins against the current catalog independently of model opinions."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .relationship_context import field_reference_paths
from .relationship_normalization import unconditional_unique_keys
from .relationship_types import relationship_family


def _label(column):
    return str(column.get("description") or column.get("comment") or "")


def _identifier(value):
    return re.sub(r"[\W_]", "", value.casefold())


def _title(column):
    return re.split(r"[;；\n（(]", _label(column), 1)[0].strip().casefold()


def _description_role(column):
    # Only explicit representation markers in the field title count. No entity names.
    title = _title(column)
    if re.search(r"(?:名称|姓名|名字|(?:^|[\W_])name)$", title):
        return "name"
    if re.search(r"(?:编号|编码|代码|标识符?|(?:^|[^a-z])(?:id|code|identifier))$", title):
        return "identifier"
    return None


def _references_key(source_name, target_name, target_table):
    """Require an entity qualifier on a key, not just two fields named id."""
    left, right = _identifier(source_name), _identifier(target_name)
    parts = re.findall(r"[^\W_]+", target_table.casefold())
    # A name shared with a numbered shard is not evidence of its routing rule.
    if parts and parts[-1].isdecimal():
        return False
    parts += [p[:-1] for p in parts if p.endswith("s")]
    return any(
        len(part) >= 3 and (
            (right.startswith(part) and len(right) > len(part) and left.endswith(right))
            or left.endswith(part + right)
        )
        for part in parts
    )


def _discriminators(columns, name, table):
    """Match a sibling type column only if its documentation names this target."""
    stem = re.sub(r"(?:id|key|no|number|code|ref)$", "", _identifier(name))
    if not stem:
        return set()
    return {key for key, column in columns.items()
            if _identifier(key) in {stem + "type", stem + "kind"}
            and table in re.findall(r"[a-z_][a-z_0-9]*", _label(column).casefold())}


def _alternate_identifier(source, target, columns):
    """A label pointing to a documented alternative weakens a name-only match."""
    title = _title(source)
    label = _title(target)
    if not title or not label or title.endswith(label):
        return False
    mentioned = set(re.findall(r"[a-z_][a-z_0-9]*", _label(target).casefold()))

    def overlap(text):
        return SequenceMatcher(None, title, text, autojunk=False).find_longest_match().size

    # Never choose an alternative from text overlap. Only withhold the name-only inference.
    return any(column is not target and name.casefold() in mentioned
               and overlap(_label(column).casefold()) > max(1, overlap(label))
               for name, column in columns.items())


def _competitors(candidate, guards):
    def endpoint(c, side):
        return (c.get(side + "_datasource_id"), c.get(side + "_table_id"),
                frozenset(c.get(side + "_columns", ())))
    source = endpoint(candidate, "source")
    target = endpoint(candidate, "target")
    for other in candidate.get("other_proposals", ()):
        if endpoint(other, "source") != source or endpoint(other, "target") == target:
            continue
        # Distinct discriminator values describe disjoint subsets.
        other_guards = other.get("condition_template", {}).get("guards", ())
        if not any(a["side"] == b["side"] == "source" and a["field"] == b["field"]
                   and a["value"] != b["value"] for a in guards for b in other_guards):
            return True
    return False


def inspect_mapping(candidate, source, target, guards, *, target_unique=False):
    """Return reproducible evidence for this exact ordered mapping and filter set."""
    left = {c["name"]: c for c in source["columns"]}
    right = {c["name"]: c for c in target["columns"]}
    pairs = candidate["key_pairs"]
    target_name = (target.get("name") or target["id"]).rsplit(".", 1)[-1].casefold()
    keys = [set(key) for key in unconditional_unique_keys(target)]
    mapped = {p["target"] for p in pairs}
    scoped = mapped | {g["field"] for g in guards if g["side"] == "target"}
    complete = any(key <= scoped for key in keys) or target_unique
    conflicts = set()
    if not complete and any(mapped & key and len(key) > 1 for key in keys):
        conflicts.add("incomplete_target_key")
    explicit = compatible = bool(pairs)
    anchored = []
    source_guards = {g["field"] for g in guards if g["side"] == "source"}
    for pair in pairs:
        a, b = pair["source"], pair["target"]
        lc, rc = left[a], right[b]
        if {_description_role(lc), _description_role(rc)} == {"identifier", "name"}:
            conflicts.add("representation_mismatch")
        if lc.get("type") and rc.get("type"):
            family = relationship_family(lc)
            compatible &= family is not None and family == relationship_family(rc)
        else:
            compatible = False
        text = _label(lc)
        refs = set(field_reference_paths(text))
        expected = (target_name, b.casefold())
        physical = tuple(target["id"].casefold().split(".")) + (b.casefold(),)
        exact = any(path == expected or path == physical[-len(path):] for path in refs)
        if refs and not exact and any(
                path[-2] == target_name or path[-1] == b.casefold() or len(path) == 2
                for path in refs):
            conflicts.add("documented_target_mismatch")
        explicit &= exact
        roles = _discriminators(left, a, target_name)
        if roles and not (roles & source_guards):
            conflicts.add("discriminator_unverified")
        if exact and (len(refs) > 1 or re.search(
                r"一般为|通常为|取决于|根据.{0,12}类型|\b(?:usually|depending on)\b", text, re.I)):
            if not source_guards:
                conflicts.add("discriminator_unverified")
        anchored.append(_references_key(a, b, target_name) and not _alternate_identifier(lc, rc, right))
    named = any(anchored) and all(anchor or _identifier(p["source"]) == _identifier(p["target"])
                                  for anchor, p in zip(anchored, pairs, strict=True))
    competing = _competitors(candidate, guards) and not explicit
    # A projection onto its underlying table is not a second business entity.
    for view, table in ((source, target), (target, source)):
        if (str(view.get("kind")).upper() == "VIEW"
                and candidate.get("source_datasource_id") == candidate.get("target_datasource_id")
                and all(p["source"] == p["target"] for p in pairs)
                and (view.get("name") or view["id"]).casefold().endswith(
                    (table.get("name") or table["id"]).casefold())):
            conflicts.add("possible_view_projection")
    return {"kind": "mapping_check", "complete_target_key": complete,
            "explicit": explicit, "qualified_name": named, "competing": competing,
            "compatible_types": compatible,
            "conflicts": sorted(conflicts)}
