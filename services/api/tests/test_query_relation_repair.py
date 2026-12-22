"""Query repairs stay in the task, preserve selected tables and retain unresolved gaps."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from semora_contracts import (
    AuthorizationContext, OntologySnapshotRef, QueryConfigurationGap, QueryRun, QueryUnderstanding,
)
from semora_agent.model import TaskSupersededError
from app import prepared_context
from app.query_relation_repair import supplement, gap_pairs
from app.relationship_keywords import KeywordDiscovery


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setenv('RELATIONSHIP_CHECKPOINT_DIR', str(tmp_path))
    tables = [dict(id=name, name=name, kind='TABLE', columns=[dict(name=field, type='INT')],
                   primary_keys=[dict(columns=[field])], unique_constraints=[])
              for name, field in [('roots', 'key'), ('details', 'root_key'), ('unselected', 'key')]]
    objects = [dict(name=t['name'], table=t['id'], dataSourceId='a', metadata={'sourceTableId': t['id']},
                    properties=[dict(name=c['name'], column=c['name'], type='integer') for c in t['columns']]) for t in tables]
    ontology = dict(domain='test', dataSourceId='a', objects=objects, relations=[], metrics=[], knowledgeBaseIds=[])
    stored_package = dict(schema_hash='schema', payload=deepcopy(ontology))
    source = SimpleNamespace(id='a', type='postgresql', scan_result={'tables': tables}, status='healthy', last_scan_at=None)
    source_repository = SimpleNamespace(get=lambda _: source)
    monkeypatch.setattr(prepared_context.datasource_service, 'repository', source_repository)
    repository = SimpleNamespace(memory_packages={}, get_package=lambda _: deepcopy(stored_package), list_candidates=lambda _: [])
    service = SimpleNamespace(datasources=SimpleNamespace(repository=source_repository), repository=repository,
                              source_locks={}, _profile=AsyncMock(return_value={'matched_rows': 4, 'sampled_rows': 4}))
    async def review(candidates, maps, job, **kwargs):
        assert kwargs == {'discover': False}
        assert job['ephemeral'] is True
        assert set(maps['a']) == {'roots', 'details'}
        for candidate in candidates:
            assert any(e['kind'] == 'value_profile' for e in candidate['evidence'])
            candidate.update(status='accepted', cardinality='N:1')
    service._semantic_review = AsyncMock(side_effect=review)
    service.ontology = SimpleNamespace(update_source_package=AsyncMock(), append_cross_relations=AsyncMock())
    run = QueryRun(session_id='s', domain='test', question='Show details with entity information')
    run.ontology = OntologySnapshotRef(domain='test', version='old', content_hash='old', artifact_version='1')
    workflow = SimpleNamespace(emit=Mock(), _ontology_snapshot=AsyncMock())
    saved = {'packet': {'selected_objects': ['roots', 'details'], 'knowledge': ['retained']}, 'binding': 'old'}
    report = QueryUnderstanding(summary='Show details', target_state='known', required_object_uses=[
        dict(object=name, requirement='Show records with entity information', reason='Required output source')
        for name in ['roots', 'details']], technical_gaps=[QueryConfigurationGap(
        kind='relation', summary='Missing mapping', required_for='join', objects=['roots', 'details'],
        field_refs=['roots.key', 'details.root_key'], evidence_refs=['request'], resolution='Verify the mapping')])
    async def request(engine, kind, system, payload, contract):
        assert len(payload['tables']) == 2
        assert {t['name'] for t in payload['tables']} == {'roots', 'details'}
        ids = {t['name']: t['table_id'] for t in payload['tables']}
        return {'relations': [dict(source_table_id=ids['details'], target_table_id=ids['roots'],
                                   key_pairs=[dict(source='root_key', target='key')], reason='References entity key')]}
    monkeypatch.setattr(KeywordDiscovery, 'request', request)
    return SimpleNamespace(service=service, run=run, report=report, ontology=ontology, saved=saved,
                           workflow=workflow, source=source, package=stored_package)


def execute(s):
    return asyncio.run(supplement(s.workflow, s.run, s.run.question, s.ontology, {}, s.saved, s.report, service=s.service))


def assert_task_only(s, original):
    s.service.ontology.update_source_package.assert_not_called()
    s.service.ontology.append_cross_relations.assert_not_called()
    s.workflow._ontology_snapshot.assert_not_called()
    assert s.run.ontology.version == 'old'
    assert s.ontology == s.package['payload'] == original
    attempt, = s.run.agent_memory['query_relation_repairs']
    assert attempt['status'] == 'applied'
    assert len(attempt['accepted']) == 1
    events = [call.args[1] for call in s.workflow.emit.call_args_list]
    assert 'query.relations.applied' in events
    assert 'query.relations.published' not in events
    relation, = s.saved['packet']['relations']
    assert relation['evidenceStatus'] == 'temporary'
    assert relation['condition'] == 'details.root_key = roots.key'
    assert s.run.agent_memory['prepared_context'][-1]['packet']['relations'] == [relation]


@pytest.mark.parametrize('role', ['admin', 'reader'])
def test_validated_relation_repairs_only_the_selected_query_context(setup, monkeypatch, role):

    s = setup
    s.run.authorization = AuthorizationContext(subject=role, username=role, roles=[role],
                                               allowed_data_source_ids=None if role == 'admin' else ['a'])
    original = deepcopy(s.ontology)
    s.report.summary = 'The relation is not configured and the query cannot run'
    s.report.skeleton = ['Wait for the missing configuration']
    s.report.requirements.sequence = ['Read the requested records', 'Include the corresponding information']
    assert execute(s)
    assert s.report.technical_gaps == []
    assert_task_only(s, original)
    assert s.report.summary == s.run.question
    assert s.report.skeleton == s.report.requirements.sequence
    assert s.saved['packet']['selected_objects'] == ['details', 'roots']
    assert s.saved['packet']['knowledge'] == ['retained']
    assert len(s.ontology['objects']) == 3  # full ontology retained; packet stays bounded
    s.service._semantic_review.assert_awaited_once()
    assert s.service._profile.await_count == 1


@pytest.mark.parametrize('status', ['unresolved', 'rejected', 'accepted'])
def test_unproven_or_unknown_cardinality_never_writes(setup, status):
    async def review(candidates, *args, **kwargs):
        candidates[0].update(status=status, cardinality='unknown' if status == 'accepted' else 'N:1')
    setup.service._semantic_review.side_effect = review
    assert not execute(setup)
    assert setup.report.technical_gaps
    assert '技术人员' in setup.report.technical_gaps[0].resolution
    setup.service.ontology.update_source_package.assert_not_awaited()
    assert setup.run.ontology.version == 'old'


def test_tool_failure_remains_gap_and_same_attempt_is_not_repeated(setup):
    setup.service._profile.side_effect = TimeoutError('No delivery')
    assert not execute(setup)
    assert not execute(setup)
    assert setup.service._profile.await_count == 1
    setup.service._semantic_review.assert_not_awaited()
    setup.service.ontology.update_source_package.assert_not_awaited()


def test_cancel_or_requirement_change_prevents_applying_relation(setup):
    async def profile(*args):
        setup.run.agent_memory['user_cancelled'] = [{'requested': True}]
        return {}
    setup.service._profile.side_effect = profile
    with pytest.raises(TaskSupersededError): execute(setup)
    setup.service.ontology.update_source_package.assert_not_awaited()


def test_schema_change_during_evidence_preserves_previous_package(setup):
    async def review(candidates, *args, **kwargs):
        setup.source.scan_result['tables'][0]['columns'].append(dict(name='new_key', type='INT'))
        candidates[0]['status'] = 'accepted'
    setup.service._semantic_review.side_effect = review
    assert not execute(setup)
    setup.service.ontology.update_source_package.assert_not_awaited()
    assert setup.report.technical_gaps


def test_disabled_mapping_is_not_automatically_reenabled(setup):
    disabled = dict(source_datasource_id='a', target_datasource_id='a', source_table_id='details', target_table_id='roots',
                    key_pairs=[dict(source='root_key', target='key')], status='disabled', domain=None)
    setup.service.repository.list_candidates = lambda _: [disabled]
    assert not execute(setup)
    setup.service._profile.assert_not_awaited()


def test_conditional_or_outside_scope_gaps_do_not_expand_selection(setup):
    gap = setup.report.technical_gaps[0]
    gap.objects = ['roots', 'unselected']
    assert not execute(setup)
    setup.service._profile.assert_not_awaited()
    gap.objects = ['roots', 'details']
    gap = QueryConfigurationGap.model_validate({**gap.model_dump(), 'depends_on': [{'question_id': 'business', 'values': ['yes']}]})
    setup.report.technical_gaps = [gap]
    assert gap_pairs(setup.report, {'roots', 'details'}) == []


def test_invalid_proposal_does_not_discard_valid_sibling(setup, monkeypatch):
    original = KeywordDiscovery.request
    async def request(*args, **kwargs):
        value = await original(*args, **kwargs)
        value['relations'].insert(0, {**value['relations'][0], 'guards': [dict(side='source', field='missing', operator='eq', value=1)]})
        return value
    monkeypatch.setattr(KeywordDiscovery, 'request', request)
    assert execute(setup)
    assert setup.service._profile.await_count == 1
    assert setup.run.agent_memory['query_relation_repairs'][0]['issues'][0]['reason'] == 'invalid_proposal'


def test_cross_source_relation_is_applied_only_to_the_task(setup):
    s = setup
    for catalog in (s.ontology, s.package['payload']):
        next(o for o in catalog['objects'] if o['name'] == 'details')['dataSourceId'] = 'b'
    second = SimpleNamespace(**{**s.source.__dict__, 'id': 'b'})
    s.service.datasources.repository.get = lambda sid: s.source if sid == 'a' else second
    async def review(candidates, maps, job, **kwargs):
        assert set(maps) == {'a', 'b'}
        assert set(maps['a']) == {'roots'} and set(maps['b']) == {'details'}
        candidates[0].update(status='accepted', cardinality='N:1')
    s.service._semantic_review.side_effect = review
    original = deepcopy(s.ontology)
    assert execute(s)
    assert_task_only(s, original)
    assert not s.report.technical_gaps


def test_authoring_continues_with_task_local_relation_without_selecting_again(setup, monkeypatch):
    from app import sql_authoring, business_copy, database_routes
    from semora_contracts import SQLProgram
    s = setup
    monkeypatch.setattr(database_routes, 'modeling_service', s.service)
    s.saved['packet'].update(prepared_context.context_packet(s.workflow, s.run, s.ontology, ['roots', 'details']))
    s.saved['packet']['objects'][0]['object']['properties'][0]['has_dictionary'] = True
    async def prepare(*args, **kwargs):
        s.run.agent_memory['prepared_context'] = [s.saved]
        return s.saved
    select = AsyncMock(side_effect=prepare)
    monkeypatch.setattr(prepared_context, 'prepare_context', select)
    monkeypatch.setattr(prepared_context, 'confirmed_fact_context', lambda *args: [])
    monkeypatch.setattr(sql_authoring, 'context', lambda *args: {})
    monkeypatch.setattr(sql_authoring, 'run_agent', AsyncMock(return_value=(s.report.model_dump(mode='json'), [])))
    monkeypatch.setattr(business_copy, 'polish_public_text', AsyncMock())
    s.workflow.model = SimpleNamespace()
    def payload(workflow, run, question, draft):
        assert len(s.saved['packet']['relations']) == 1
        assert s.saved['packet']['objects'][0]['object']['properties'][0]['has_dictionary']
        assert not draft.technical_gaps
        assert run.ontology.version == 'old'
        assert not s.ontology['relations']
        return {'request': {}, 'materials': s.saved['packet'], 'confirmed_answers': []}
    monkeypatch.setattr(sql_authoring, 'sql_context', payload)
    program = SQLProgram(summary='Show related records', steps=[dict(name='q', purpose='Show records',
        data_source_id='a', sql='SELECT d.root_key FROM details d JOIN roots r ON d.root_key = r.key', output_columns=['root_key'])])
    monkeypatch.setattr(sql_authoring, 'structured', AsyncMock(return_value=program))
    monkeypatch.setattr(sql_authoring, 'check_coverage', AsyncMock(return_value=program))
    outcome = asyncio.run(sql_authoring.analyse(s.workflow, s.run, s.run.question, s.ontology, {}, direct=False))
    assert outcome.plan.sql_program.steps[0].sql == program.steps[0].sql
    assert select.await_count == 1


@pytest.mark.parametrize('proved', [True, False])
def test_technical_mapping_question_is_routed_to_proof_not_user_approval(setup, monkeypatch, proved):
    from semora_contracts import ClarificationQuestion, QuestionCondition
    from app import relationship_context
    setup.workflow.model = SimpleNamespace()
    setup.report.questions = [ClarificationQuestion(id='mapping', field='root_key', question='Which key joins these records?', reason='Name mapping'),
                              ClarificationQuestion(id='range', field='scope', question='Which records are in scope?', reason='Business scope')]
    setup.report.technical_gaps[0].depends_on = [QuestionCondition(question_id='mapping', values=['root_key'])]
    router = AsyncMock(return_value={'technical_question_ids': ['mapping', 'nonexistent']})
    monkeypatch.setattr(relationship_context, 'complete', router)
    if not proved:
        setup.service._profile.side_effect = TimeoutError()
    assert execute(setup) is proved
    assert [q.id for q in setup.report.questions] == ['range']
    if not proved:
        assert setup.report.technical_gaps and not setup.report.technical_gaps[0].depends_on
        setup.service.ontology.update_source_package.assert_not_awaited()
    assert router.await_count == 1


def test_read_only_task_reuses_its_repaired_context_without_new_analysis(setup):
    setup.service.ontology.update_source_package.side_effect = PermissionError('read only')
    setup.service.ontology.append_cross_relations.side_effect = PermissionError('read only')
    original = deepcopy(setup.ontology)
    assert execute(setup)
    assert_task_only(setup, original)
    saved = asyncio.run(prepared_context.prepare_context(
        setup.workflow, setup.run, setup.run.question, setup.ontology, {},
    ))
    assert saved['packet']['relations'] == setup.saved['packet']['relations']
    setup.service._semantic_review.assert_awaited_once()


@pytest.mark.parametrize('kind,expected', [('query_relation_repair', 0), ('onboarding', 1)])
def test_partial_query_research_never_prunes_global_structure_inputs(monkeypatch, kind, expected):
    from app import relationship_inputs
    from app.datasource_modeling import ModelingService
    persist = Mock()
    monkeypatch.setattr(relationship_inputs, 'save_inputs', persist)
    class StopAfterInputPreparation(Exception):
        pass
    def checkpoint():
        raise StopAfterInputPreparation()
    monkeypatch.setattr(relationship_inputs, 'Checkpoints', checkpoint)
    service = ModelingService(SimpleNamespace(), AsyncMock(), repository=SimpleNamespace())
    with pytest.raises(StopAfterInputPreparation):
        asyncio.run(service._semantic_review([], {'a': {}}, {'kind': kind}, discover=False))
    assert persist.call_count == expected


def test_restricted_query_cannot_repair_an_unauthorized_source(setup, monkeypatch):

    setup.run.authorization = AuthorizationContext(subject='reader', username='reader',
                                                   allowed_data_source_ids=['a'])
    next(o for o in setup.ontology['objects'] if o['name'] == 'details')['dataSourceId'] = 'b'
    with pytest.raises(PermissionError):
        execute(setup)
    setup.service._profile.assert_not_called()
    setup.service._semantic_review.assert_not_called()
    assert not setup.saved['packet'].get('relations')


@pytest.mark.parametrize('case,usable', [
    ('low_coverage', True), ('unknown_cardinality', True), ('reference_subtype', True),
    ('timeout_with_key', True), ('timeout_without_key', False), ('no_overlap', False),
    ('incomplete_key', False), ('guard_missing', False), ('review_missing', False),
    ('conflicting_review', False), ('competing', False), ('disabled_during_review', False),
    ('different_types', False), ('review_pending', False),
])
def test_only_corroborated_weak_mappings_can_be_used_locally(setup, case, usable):
    s = setup
    original = deepcopy(s.ontology)
    s.service._profile.return_value = (
        {'status': 'unavailable', 'error_type': 'ReadTimeout'} if case.startswith('timeout')
        else {'source_nonnull_distinct_keys': 100, 'matched_keys': 0 if case == 'no_overlap' else 3,
              'directional_coverage': 0 if case == 'no_overlap' else .03})
    review = dict(supported=True, query_outcome='usable', target_role='reference', key_domain='same',
                  relationship_kind='entity_reference', alternative_unresolved=False)

    async def decide(candidates, maps, job, **kwargs):
        candidate, = candidates
        timeout = case.startswith('timeout')
        candidate.update(status='pending' if timeout else 'unresolved',
                         cardinality='unknown' if case == 'unknown_cardinality' else 'N:N',
                         research_pending=case == 'review_pending')
        guards = [{'side': 'source', 'field': 'root_key', 'value': 1}] if case == 'guard_missing' else []
        candidate['condition_template']['guards'] = guards
        candidate['evidence'].extend([
            dict(kind='confirmation', reasons=['profile_timeout' if timeout else 'reference_evidence_insufficient']),
            dict(kind='mapping_check', complete_target_key=case == 'timeout_with_key', explicit=True,
                 competing=case == 'competing', compatible_types=case != 'different_types',
                 conflicts=['incomplete_target_key'] if case == 'incomplete_key' else []),
            dict(kind='join_contract', valid=True, guards=guards),
            dict(kind='model_semantic_review', **review),
            dict(kind='review_policy', required=case in {'review_missing', 'conflicting_review', 'reference_subtype'}),
        ])
        if case in {'conflicting_review', 'reference_subtype'}:
            candidate['evidence'].append(dict(review, kind='independent_review',
                relationship_kind='identity' if case == 'conflicting_review' else 'direct_record_reference'))
        if case == 'disabled_during_review':
            s.service.repository.list_candidates = lambda _: [dict(candidate, status='disabled')]

    s.service._semantic_review.side_effect = decide
    assert execute(s) is usable
    assert bool(s.report.technical_gaps) != usable
    s.service._semantic_review.assert_awaited_once()
    s.service._profile.assert_awaited_once()
    assert s.service._semantic_review.await_args.args[0][0]['status'] != 'accepted'
    if usable:
        assert_task_only(s, original)
    else:
        assert not s.saved['packet'].get('relations')


def test_query_review_preserves_schema_and_never_splits_a_full_batch(monkeypatch):
    import json
    from app import relationship_context
    from app.query_relation_policy import review_context
    from app.relationship_output_schema import MARKER
    from app.relationship_research import SYSTEM

    user = '{"candidates":[{"candidate_id":"a"}]}'
    question = "Include all recorded attributes"
    prompt, payload = review_context(SYSTEM, user, question)
    assert prompt.partition(MARKER)[2] == SYSTEM.partition(MARKER)[2]
    assert json.loads(payload) == {**json.loads(user), 'query_request': question}
    assert question not in prompt
    monkeypatch.setattr(relationship_context, 'REQUEST_LIMIT',
                        relationship_context.request_size(SYSTEM, json.loads(user)))
    assert review_context(SYSTEM, user, question * 1000) == (SYSTEM, user)


@pytest.mark.parametrize('temporary', [False, True])
def test_scalar_join_choice_is_shown_only_to_existing_temporary_review(setup, monkeypatch, temporary):
    from app import sql_authoring
    from semora_contracts import SQLProgram

    review = AsyncMock(return_value=sql_authoring.CoverageReview())
    monkeypatch.setattr(sql_authoring, 'structured', review)
    payload = {'sql_contract': {'temporary_relations': True} if temporary else {}, 'request': {}}
    program = SQLProgram(summary='Retrieve descriptions', steps=[dict(
        name='q', purpose='Show records', data_source_id='a', output_columns=['label'],
        sql='SELECT r.label FROM details d LEFT JOIN (SELECT k, MAX(label) AS label '
            'FROM roots GROUP BY k) r ON d.root_key = r.k',
    )])
    result = asyncio.run(sql_authoring.check_coverage(setup.workflow, setup.run, payload, program))
    assert result is program
    review.assert_awaited_once()
    comparison = review.await_args.args[3]
    if temporary:
        assert comparison['temporary_attribute_review']['single_value_expressions'] == [
            {'step': 'q', 'expression': 'MAX(label)'},
        ]
    else:
        assert 'temporary_attribute_review' not in comparison
