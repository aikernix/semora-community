"""Generic joins with missing samples, partial matches and misleading names."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from semora_agent.model import structured_model

from app.datasource_modeling import ModelingRepository, ModelingService, _candidate
from app.relationship_evidence import finalize_relationships
from app.relationship_profile import proof_path
from app.relationship_structure import inspect_mapping


def table(name, columns, key=()):
    return {
        "id": "ops." + name, "name": name, "kind": "TABLE",
        "columns": [{"name": field, "type": "varchar(40)", "description": comment}
                    for field, comment in columns.items()],
        "primary_keys": [{"columns": list(key)}] if key else [],
    }


def join(source, target, fields, cross=False):
    return _candidate("left", "right" if cross else "left", source,
                      list(fields), target, list(fields.values()),
                      "cross_source" if cross else "single_source", [], 0.8)


def profile(count, other, hits):
    def direction(n):
        return {"status": "available", "source_nonnull_distinct_keys": n,
                "matched_keys": hits, "directional_coverage": hits / n if n else 0}
    return {"method": "bidirectional_random_membership_v4", **direction(count),
            "forward": direction(count), "reverse": direction(other)}


def path(stats, check):
    return proof_path(stats, check, {"relationship_kind": "entity_reference",
                                     "query_outcome": "usable"})


@pytest.mark.parametrize("cross", [False, True])
@pytest.mark.parametrize("counts,expected", [
    ((0, 0, 0), "accepted"), ((0, 40, 0), "accepted"), ((100, 100, 1), "accepted"),
    ((100, 50, 0), "unresolved"),
])
def test_catalog_review_pipeline(monkeypatch, tmp_path, cross, counts, expected):
    src = table("tickets", {"ref": "ops.devices.id"})
    dst = table("devices", {"id": "Device identifier"}, ["id"])
    candidate = join(src, dst, {"ref": "id"}, cross)
    maps = {"left": {src["id"]: src}}
    maps.setdefault(candidate["target_datasource_id"], {})[dst["id"]] = dst
    sources = SimpleNamespace(repository=SimpleNamespace(get=lambda key: SimpleNamespace(id=key)))
    service = ModelingService(sources, None, ModelingRepository(dsn=""))
    calls = []

    async def model(system, user):
        calls.append(json.loads(user))
        return {"decisions": [{"candidate_id": c["candidate_id"], "outcome": "usable",
                               "kind": "entity_reference", "reason": "明确引用唯一标识"}
                              for c in calls[-1]["candidates"]]}

    async def sample(*args):
        return profile(*counts)

    monkeypatch.setenv("RELATIONSHIP_CHECKPOINT_DIR", str(tmp_path))
    monkeypatch.setattr(structured_model, "complete_json", model)
    monkeypatch.setattr(service, "_profile", sample)
    candidates = [candidate]
    asyncio.run(service._semantic_review(candidates, maps, discover=False))
    finalize_relationships(candidates, cross_source=cross)
    assert len(calls) == 1
    assert candidate["status"] == expected
    if expected == "accepted":
        assert candidate["cardinality"] == "N:1"
        assert candidate["evidence"][-1]["proof_path"] == "documented_reference"
        basis = next(e for e in candidate["evidence"] if e["kind"] == "cardinality_basis")
        assert basis["source_key_unique"] is None


@pytest.mark.parametrize("comment,reason", [
    ("ops.other.id", "documented_target_mismatch"),
    ("legacy.devices.id", "documented_target_mismatch"),
    ("devices.serial", "documented_target_mismatch"),
    ("设备名称", "representation_mismatch"),
    ("device name", "representation_mismatch"),
    ("通常为 devices.id", "discriminator_unverified"),
])
def test_concrete_conflicts_block_even_full_overlap(comment, reason):
    src = table("repairs", {"device_id": comment})
    dst = table("devices", {"id": "设备编号"}, ["id"])
    check = inspect_mapping(join(src, dst, {"device_id": "id"}), src, dst, [])
    assert reason in check["conflicts"]
    assert not path(profile(10, 10, 10), check)


def test_condition_must_cover_missing_key_component():
    src = table("visits", {"ref": "areas.code"})
    dst = table("areas", {"code": "Area", "region": "Region"}, ["code", "region"])
    candidate = join(src, dst, {"ref": "code"})
    guard = {"side": "target", "operator": "eq", "field": "region", "value": "west"}
    assert not path(profile(5, 5, 5), inspect_mapping(candidate, src, dst, []))
    assert path(profile(0, 5, 0), inspect_mapping(candidate, src, dst, [guard]))


def test_discriminator_must_be_the_related_column():
    src = table("events", {"object_id": "devices.id", "object_type": "devices", "status": "open"})
    target = table("devices", {"id": "identifier"}, ["id"])
    c = join(src, target, {"object_id": "id"})
    wrong = {"side": "source", "operator": "eq", "field": "status", "value": "open"}
    guard = {**wrong, "field": "object_type", "value": "devices"}
    assert not path(profile(0, 0, 0), inspect_mapping(c, src, target, [wrong]))
    assert path(profile(0, 0, 0), inspect_mapping(c, src, target, [guard]))


def test_name_only_inference_needs_specific_target_and_no_competition():
    src = table("samples", {"instrument_id": "", "id": ""})
    target = table("instruments", {"id": "identifier"}, ["id"])
    c = join(src, target, {"instrument_id": "id"})
    empty = profile(0, 0, 0)
    assert path(empty, inspect_mapping(c, src, target, [])) == "qualified_key_reference"
    generic = join(src, target, {"id": "id"})
    assert not path(empty, inspect_mapping(generic, src, target, []))
    c["other_proposals"] = [{**c, "target_table_id": "other.instruments"}]
    assert not path(empty, inspect_mapping(c, src, target, []))
    src["columns"][0]["description"] = "ops.instruments.id"
    assert path(empty, inspect_mapping(c, src, target, [])) == "documented_reference"
    empty["reverse"]["status"] = "unavailable"
    assert not path(empty, inspect_mapping(c, src, target, []))


def test_secondary_key_and_view_mappings_are_not_inferred_from_a_name():
    src = table("shipments", {"carrier_id": "external identifier"})
    dst = table("carriers", {"id": "internal id; see remote_key",
                             "remote_key": "external identifier"}, ["id"])
    c = join(src, dst, {"carrier_id": "id"})
    assert not path(profile(0, 5, 0), inspect_mapping(c, src, dst, []))
    view = {**table("v_carriers", {"id": "identifier"}), "kind": "VIEW"}
    edge = join(view, dst, {"id": "id"})
    assert not path(profile(9, 9, 9), inspect_mapping(edge, view, dst, []))
