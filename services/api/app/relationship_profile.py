"""Interpret sampled evidence without equating completeness with relationship existence."""
from .relationship_rules import STRONG_SAMPLE_COVERAGE


def directions(profile):
    if profile.get('method') == 'bidirectional_random_membership_v4':
        return [profile.get('forward', {}), profile.get('reverse', {})]
    return [profile] if profile else []


def support(profile, cross_source=False):
    values = [p for p in directions(profile) if p.get('status') != 'unavailable'
              and p.get('source_nonnull_distinct_keys', 0) > 0]
    return {
        'high_coverage': any(p.get('directional_coverage', 0) >= STRONG_SAMPLE_COVERAGE for p in values),
        'positive_matches': any(p.get('matched_keys', 0) > 0 for p in values),
        'best_coverage': max((p.get('directional_coverage', 0) for p in values), default=0),
    }


def proof_path(profile, mapping, decision):
    """A strong sample can corroborate a model, but cannot override a catalog conflict."""
    if mapping.get("conflicts"):
        return None
    facts = support(profile)
    if facts["high_coverage"]:
        return "verified_values"
    if (not mapping.get("complete_target_key") or mapping.get("competing")
            or not mapping.get("compatible_types")
            or decision.get("relationship_kind") not in {"entity_reference", "direct_record_reference"}
            or decision.get("query_outcome") != "usable"):
        return None
    observed = directions(profile)
    if not observed or any(p.get("status") == "unavailable" or
                           "source_nonnull_distinct_keys" not in p for p in observed):
        return None
    if not facts["positive_matches"] and all(p["source_nonnull_distinct_keys"] for p in observed):
        # Both populated yet disjoint is different from an empty endpoint.
        return None
    if mapping.get("explicit"):
        return "documented_reference"
    if mapping.get("qualified_name"):
        return "qualified_key_reference"
    if facts["positive_matches"]:
        return "partial_matches_with_key"
    return None


def is_timeout(value):
    return (value.get('status') == 'unavailable'
            and (value.get('error_type') in {'TimeoutError', 'TimeoutException', 'ReadTimeout'}
                 or value.get('db_error_type') == 'timeout'
                 or str(value.get('db_error_code')) in {'3024', '1969', '57014', 'HYT00', 'HYT01'}
                 or value.get('timeout_origin') in {'database', 'system'}))


def timeout_awaiting_review(profile, cross_source=False):
    return any(is_timeout(p) for p in directions(profile)) and not support(profile, cross_source)['high_coverage']
