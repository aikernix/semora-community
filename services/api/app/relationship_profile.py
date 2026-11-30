"""Interpret sampled evidence without equating completeness with relationship existence."""
from .relationship_rules import MIN_REFERENCE_COVERAGE


def directions(profile):
    if profile.get('method') == 'bidirectional_random_membership_v4':
        return [profile.get('forward', {}), profile.get('reverse', {})]
    return [profile] if profile else []


def support(profile, cross_source=False):
    values = [p for p in directions(profile) if p.get('status') != 'unavailable'
              and p.get('source_nonnull_distinct_keys', 0) > 0]
    return {
        'high_coverage': any(p.get('directional_coverage', 0) >= MIN_REFERENCE_COVERAGE for p in values),
        'positive_matches': any(p.get('matched_keys', 0) > 0 for p in values),
        'best_coverage': max((p.get('directional_coverage', 0) for p in values), default=0),
    }


def is_timeout(value):
    return (value.get('status') == 'unavailable'
            and (value.get('error_type') in {'TimeoutError', 'TimeoutException', 'ReadTimeout'}
                 or value.get('db_error_type') == 'timeout'
                 or str(value.get('db_error_code')) in {'3024', '1969', '57014', 'HYT00', 'HYT01'}
                 or value.get('timeout_origin') in {'database', 'system'}))


def timeout_awaiting_review(profile, cross_source=False):
    return any(is_timeout(p) for p in directions(profile)) and not support(profile, cross_source)['high_coverage']
