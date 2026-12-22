"""Respect the optional data_source_ids claim from the community OIDC provider."""


def restricted(run):
    auth = getattr(run, "authorization", None)
    return auth is not None and getattr(auth, "allowed_data_source_ids", None) is not None


def sources(ontology):
    ids = {obj.get("dataSourceId") or ontology.get("dataSourceId")
           for obj in ontology.get("objects") or []}
    ids.update(ref.get("dataSourceId") for ref in ontology.get("sourcePackageRefs") or [])
    return ids - {"", None}


def require_source(run, source_id):
    if source_id and restricted(run) and source_id not in run.authorization.allowed_data_source_ids:
        raise PermissionError("数据源不在当前授权范围内")
