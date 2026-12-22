"""Project existing evidence for the independent SQL review. No retrieval or type inference."""

import json

from sqlglot import exp

from .relationship_normalization import unconditional_unique_keys


def _sample(observation):
    # Probes already enforce field permissions, sensitivity and value length limits.
    values = observation["values"]
    limit = 8
    if len(values) <= limit:
        return {"values": values, "complete": bool(observation.get("complete"))}
    # Cover different representations as well as both ends of the observed range.
    indices = {0, len(values) - 1}
    shapes = set()
    for i, value in enumerate(values):
        shape = (type(value), len(str(value)))
        if shape not in shapes:
            shapes.add(shape)
            indices.add(i)
            if len(indices) == limit:
                break
    for i in range(1, limit - 1):
        if len(indices) == limit:
            break
        indices.add(i * (len(values) - 1) // (limit - 1))
    return {"values": [values[i] for i in sorted(indices)], "complete": False}


def review_materials(packet, trees, *, confirmed):
    """Join by ontology identity before converting references to physical names."""
    referenced = {col.name.casefold() for tree in trees for col in tree.find_all(exp.Column)}
    tables = {
        s["object"]: s["tables"][0] for s in packet.get("schemas", [])
        if s.get("object") and len(s.get("tables") or []) == 1
    }
    probes = {
        (item["object"], item["field"]): item
        for item in packet.get("field_value_observations", [])
        if item.get("object") and item.get("field") and item.get("available", True) and item.get("values")
    }
    objects = []
    for entry in packet.get("objects", []):
        obj = entry["object"]
        table = tables.get(obj["name"], {})
        columns = {c["name"]: c for c in table.get("columns") or [] if c.get("name")}
        projected = {k: obj.get(k) for k in ("name", "table", "primaryKey", "dataSourceId", "projection")}
        properties = []
        for prop in obj.get("properties", []):
            column = prop.get("column") or prop["name"]
            item = {k: prop[k] for k in ("name", "column", "label", "nullable") if k in prop}
            used = column.casefold() in referenced
            if (confirmed or used) and prop.get("description") and prop["description"] != prop.get("label"):
                item["description"] = prop["description"]
            if used:
                for key in ("type", "unit"):
                    if prop.get(key):
                        item[key] = prop[key]
                physical = columns.get(column, {})
                if physical.get("type"):
                    item["physical_type"] = physical["type"]
                probe = probes.get((obj["name"], prop["name"]))
                if probe and not prop.get("sensitive"):
                    item["observation"] = _sample(probe)
            properties.append(item)
        projected["properties"] = properties
        published = {p.get("column") or p["name"] for p in properties}
        keys = []
        constraints = {k: table.get(k) or [] for k in ("primary_keys", "unique_constraints")}
        for key in unconditional_unique_keys(constraints):
            if set(key) <= published and key not in keys:
                keys.append(key)
        if keys:
            projected["unique_keys"] = keys
        objects.append({"object": projected})

    result = {"objects": objects, "relations": packet.get("relations", [])}
    # Keep short definition sets together, never slice a rule or include only one
    # side of conflicting evidence. Verified filter mappings are passed separately.
    knowledge = packet.get("knowledge")
    if knowledge and len(json.dumps(knowledge, ensure_ascii=False, default=str).encode()) <= 8192:
        result["knowledge"] = knowledge
    return result
