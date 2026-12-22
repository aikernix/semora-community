"""Relationship stage reporting without calling a provider or external database."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from semora_agent.model import structured_model

from app.cross_source_discovery import CrossSourceDiscovery
from app.datasource_modeling import ModelingRepository, ModelingService
from app.datasources import DataSourceRecord, DataSourceRepository
from app.relationship_inputs import build_inputs
from app.relationship_progress import StageProgress, progress_items, relationship_progress
from app.relationship_research_loop import run


def table(name):
    return {'id': name, 'name': name, 'columns': [{'name': 'entity_ref', 'type': 'bigint'}]}


def test_early_counts_visible_before_first_model_response_and_cleared_on_publish(monkeypatch, tmp_path):
    monkeypatch.setenv('RELATIONSHIP_CHECKPOINT_DIR', str(tmp_path))
    sources = DataSourceRepository(dsn='')
    source = DataSourceRecord('one', 'One', 'postgresql', 'NO_CREDENTIAL', status='healthy')
    source.scan_result['tables'] = [table('entries'), table('events')]
    sources.save(source)
    repo = ModelingRepository(dsn='')
    service = ModelingService(SimpleNamespace(repository=sources), None, repo)
    job = repo.create_job('one', details={'relations_only': True, 'fresh': True})
    snapshots = []

    async def complete(system, user):
        payload = json.loads(user)
        current = relationship_progress(repo, job)
        stage = next(s for s in current['stages'] if s['id'] == current['phase'])
        snapshots.append((current['phase'], stage['done'], stage['total'], current['progress']))
        if payload['phase'] == 'keywords':
            return {'keywords': ['entity_ref']}
        return {'relations': []}

    monkeypatch.setattr(structured_model, 'complete_json', complete)
    asyncio.run(service._run_onboarding(job))
    assert job['status'] == 'completed', job.get('error')
    assert snapshots[0][:3] == ('extracting_keywords', 0, 1)
    assert snapshots[1][:3] == ('comparing', 0, 1)
    assert snapshots[0][3] < snapshots[1][3] < job['progress'] == 100
    assert not {'stage_done', 'stage_total', 'stage_failed'} & job['details'].keys()
    stages = {s['id']: s for s in relationship_progress(repo, job)['stages']}
    for name in ('extracting_keywords', 'retrieving_keywords', 'comparing'):
        assert stages[name]['done'] == stages[name]['total'] == 1
    assert 'organizing_recall_groups' not in stages  # No oversized group.


def test_cross_source_counts_one_keyword_for_both_sides_and_reports_batch_start():
    cards = build_inputs({'a': {'events': table('events')}, 'b': {'entries': table('entries')}})
    records = {source: {'entity_ref': {'keyword': 'entity_ref', 'items': None}} for source in ('a', 'b')}
    reports = []

    async def progress(stage, done, total):
        reports.append((stage, done, total))

    async def complete(*args, **kwargs):
        return {'relations': []}

    engine = CrossSourceDiscovery(cards, SimpleNamespace(complete_json=complete), {}, lambda: None,
                                  progress, repository=SimpleNamespace(dsn=''), left_source_id='a',
                                  right_source_id='b', keyword_records=records)
    asyncio.run(engine.run())
    assert reports == [
        ('cross_retrieval', 0, 1), ('cross_retrieval', 1, 1),
        ('comparing_cross_source', 0, 1), ('comparing_cross_source', 1, 1),
    ]


def test_each_expansion_wave_adds_work_without_resetting_completed_batches_or_failures():
    stages = StageProgress()
    stages.measure('comparing', 2, 2, failed=1)
    assert stages.measure('comparing', 0, 3, failed=0)[1] == {'done': 2, 'total': 5, 'failed': 1}
    assert stages.measure('comparing', 3, 3, failed=1)[1] == {'done': 5, 'total': 5, 'failed': 2}
    assert stages.measure('analyzing_large_groups', 0, 1)[1] == {'done': 0, 'total': 1}


def test_sequential_work_reports_intermediate_and_final_counts_without_a_write_per_item(monkeypatch):
    reports = []
    clock = iter([0, 0.1, 0.6, 0.6, 0.7, 0.8])
    monkeypatch.setattr('app.relationship_progress.monotonic', lambda: next(clock))

    async def report(phase, done, total):
        reports.append((phase, done, total))

    async def process():
        return [item async for item in progress_items(range(4), 'processing_proposals', report)]

    assert asyncio.run(process()) == [0, 1, 2, 3]
    assert reports == [('processing_proposals', n, 4) for n in (0, 2, 4)]


@pytest.mark.parametrize('phase', ['researching', 'auditing_evidence', 'auditing_domains'])
def test_candidate_stage_reports_total_even_if_all_packets_fail(phase):
    rows = [{'id': str(i), 'evidence_grade': 'medium', 'status': 'pending', 'evidence': []}
            for i in range(3)]
    reports = []

    async def report(done, total):
        reports.append((done, total))

    def bad_packet(candidate):
        raise ValueError('invalid packet')

    asyncio.run(run(rows, bad_packet, None, None, None, report, stage=phase))
    assert reports == [(0, 3), (3, 3)]
    assert all(row['research_pending'] for row in rows)
