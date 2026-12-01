"""Public relation artifacts omit retired scoring fields without rewriting history."""
def published_relationship(candidate):
    """Publish the relation with business evidence and safe failure reasons."""
    from copy import deepcopy
    record = {k: deepcopy(v) for k, v in candidate.items()
              if k not in {'other_proposals', 'target_domain_observations', 'research_key'}}
    for evidence in record.get('evidence', []):
        for key in ('error_message', 'diagnostic', 'traceback'):
            evidence.pop(key, None)
    return clean_relations(record)


def clean_relations(value):
    if isinstance(value, list):
        return [clean_relations(v) for v in value]
    if isinstance(value, dict):
        return {k: clean_relations(v) for k,v in value.items() if k != 'confidence'}
    return value
