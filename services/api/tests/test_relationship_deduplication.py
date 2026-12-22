"""One visible and published relation per complete mapping, including old records."""
import asyncio
import json
from copy import deepcopy

from fastapi import FastAPI
from fastapi.testclient import TestClient
from semora_agent.model import structured_model

from app import database_routes
from app.datasource_modeling import ModelingRepository, ModelingService, declared_candidates
from app.datasource_table_storage import tables_digest
from app.datasources import DataSourceRecord, DataSourceRepository, DataSourceService
from app.query_relationships import deduplicate_query_edges
from app.relationship_normalization import canonical_candidates, join_signature


def cross_mapping():
    return dict(id='a', domain='d', scope='cross_source', status='accepted',
                source_datasource_id='left', target_datasource_id='right',
                source_table_id='entries', target_table_id='registry',
                key_pairs=[dict(source='owner', target='id'), dict(source='team', target='unit')],
                condition_template={'guards': [dict(side='source', field='kind', value='x')]},
                evidence=[], evidence_grade='medium', cardinality='N:1')


def reverse(record):
    return {**record, 'id': 'z',
            **{f'{a}_{field}': record[f'{b}_{field}'] for a, b in
               [('source', 'target'), ('target', 'source')] for field in ('datasource_id', 'table_id')},
            'key_pairs': [dict(source=p['target'], target=p['source']) for p in reversed(record['key_pairs'])],
            'condition_template': {'guards': [{**g, 'side': 'target'} for g in record['condition_template']['guards']]}}


def test_cross_source_mapping_respects_both_keys_filters_and_directions():
    inferred = cross_mapping()
    reviewed = {**reverse(inferred), 'reviewed_by': 'operator', 'cardinality': '1:N'}
    other_key = {**inferred, 'id': 'b', 'key_pairs': inferred['key_pairs'][:1]}
    other_filter = {**inferred, 'id': 'c', 'condition_template': {}}
    repo = ModelingRepository(dsn='')
    repo.replace_candidates([inferred, reviewed, other_key, other_filter], 'h', 'h')
    assert {r['id'] for r in repo.list_cross_candidates('right', 'left', 'd')} == {'b', 'c', 'z'}
    deduplicate_query_edges([inferred, reviewed, other_key, other_filter])
    assert inferred['status'] == 'rejected' and reviewed['status'] == 'accepted'
    assert other_key['status'] == other_filter['status'] == 'accepted'


def test_self_join_filters_stay_attached_to_their_alias():
    record = {**cross_mapping(), 'target_datasource_id': 'left', 'target_table_id': 'entries'}
    flipped_filter = {**record, 'id': 'b', 'condition_template': reverse(record)['condition_template']}
    assert join_signature(record) == join_signature(reverse(record))
    assert len(canonical_candidates([record, reverse(record), flipped_filter])) == 2


def test_existing_review_overrides_fk_in_list_publish_and_repeat_analysis(monkeypatch, tmp_path):
    monkeypatch.setenv('RELATIONSHIP_CHECKPOINT_DIR', str(tmp_path))

    async def complete(system, user):
        return {'keywords': ['owner_id']} if json.loads(user)['phase'] == 'keywords' else {'relations': []}

    monkeypatch.setattr(structured_model, 'complete_json', complete)
    tables = [
        {'id': 's.entries', 'name': 'entries', 'schema': 's',
         'columns': [{'name': 'owner_id', 'type': 'bigint'}],
         'foreign_keys': [{'columns': ['owner_id'], 'target_table': 's.registry', 'target_columns': ['id']}]},
        {'id': 's.registry', 'name': 'registry', 'schema': 's',
         'columns': [{'name': 'id', 'type': 'bigint'}], 'primary_keys': [{'columns': ['id']}]},
    ]
    sources = DataSourceRepository(dsn='')
    source = DataSourceRecord('src', 'Source', 'postgresql', 'NO_CREDENTIAL', status='healthy')
    source.scan_result['tables'] = tables
    sources.save(source)
    repo = ModelingRepository(dsn='')
    service = ModelingService(DataSourceService(repository=sources), None, repo)
    monkeypatch.setattr(database_routes, 'datasource_service', service.datasources)
    monkeypatch.setattr(database_routes, 'modeling_service', service)
    app = FastAPI()
    app.include_router(database_routes.router)
    client = TestClient(app)
    url = '/api/v1/datasources/src/relationships'
    schema = tables_digest(tables)
    fk, = declared_candidates('src', tables)
    manual = dict(deepcopy(fk), id='z-manual', reviewed_by='operator', cardinality='1:1',
                  evidence_grade='manual', evidence=[{'kind': 'manual'}])
    repo.replace_candidates([manual, fk], schema, schema)
    repo.save_package('src', schema, {'objects': [], 'relations': [], 'relationshipRecords': [fk]}, 'ready', 0)
    assert [row['id'] for row in client.get(url).json()['items']] == ['z-manual']

    def rerun():
        job = repo.create_job('src', details={'relations_only': True, 'fresh': True})
        asyncio.run(service._run_onboarding(job))
        assert job['status'] == 'completed', job.get('error')
        return repo.get_package('src')['payload']

    payload = rerun()
    assert [r['id'] for r in payload['relationshipRecords']] == ['z-manual']
    assert [r['cardinality'] for r in payload['relations']] == ['1:1']
    body = {k: fk[k] for k in ('source_table_id', 'target_table_id', 'key_pairs', 'cardinality')}
    assert client.post(url, json=body).status_code == 409
    assert client.delete(url + '/z-manual').status_code == 200
    assert rerun()['relations'] == []
    assert client.get(url).json()['counts'] == dict(all=1, accepted=0, pending=0, disabled=1)
    assert client.post(url + '/z-manual/restore').status_code == 200
    assert [r['metadata']['candidateId'] for r in rerun()['relations']] == ['z-manual']
