"""Cross-source keyword coverage, structural candidates and incomplete work."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from app.cross_source_discovery import CrossSourceDiscovery, VERSION
from app.relationship_inputs import build_inputs, digest
from app.relationship_keywords import KEYWORD_SYSTEM, VERSION as SINGLE_VERSION


def table(name, fields, pk=()):
    return {'id': name, 'name': name.rsplit('.', 1)[-1],
            'columns': [{'name': col, 'type': 'bigint', 'description': note}
                        for col, note in fields.items()],
            'primary_keys': [{'columns': list(pk)}] if pk else []}


def inputs(*, reverse=False):
    readings = table('lab.reading', {'Instrument_ID': '仪器编号', 'id': ''})
    master = table('inventory.instruments', {'id': ''}, ['id'])
    master['description'] = '仪器目录'
    tasks = table('inventory.checks', {'instrument_id': '仪器编号', 'id': ''})
    sources = [{readings['id']: readings}, {t['id']: t for t in (master, tasks)}]
    if reverse:
        sources.reverse()
    return build_inputs(dict(zip(('a', 'b'), sources, strict=True)))


def engine(cards, calls, *, records=None, state=None, progress=None, broken=None, focus=None):
    async def model(system, user):
        request = json.loads(user)
        calls.append(request)
        if request['phase'] == 'keywords':
            if broken == request['tables'][0]['datasource_id']:
                raise TimeoutError('temporarily unavailable')
            return {'keywords': []}
        return {'relations': []}

    return CrossSourceDiscovery(cards, SimpleNamespace(complete_json=model), state if state is not None else {},
        lambda: None, progress, repository=SimpleNamespace(dsn=''), keyword_records=records,
        focus_ids=focus, left_source_id='a', right_source_id='b')


def sources_requested(calls):
    return sorted({card['datasource_id'] for card in request['tables']} for request in calls
                  if request['phase'] == 'keywords')


@pytest.mark.parametrize('reverse', [False, True])
def test_role_qualified_key_reaches_model_without_matching_pk_comment(reverse):
    cards, calls = inputs(reverse=reverse), []
    records = {source: {'仪器编号': {'keyword': '仪器编号', 'items': None}} for source in ('a', 'b')}
    discovery = engine(cards, calls, records=records)
    assert asyncio.run(discovery.run()) == []  # Structural leads do not publish relationships.
    assert len(calls) == 1 and calls[0]['phase'] == 'cross_source_compare'
    pairs = {frozenset(cards[i]['name'] for i in p) for p in calls[0]['comparison_pairs']}
    assert pairs == {frozenset(['reading', 'instruments']), frozenset(['reading', 'checks'])}
    evidence = calls[0]['shared_keyword_evidence']
    hint = next(row for row in evidence if not row['keywords'])['key_hints'][0]
    assert cards[hint['reference_table_id']]['name'] == 'reading'
    assert cards[hint['key_table_id']]['name'] == 'instruments'
    assert discovery.summary['shared_keyword_count'] == 1
    assert discovery.summary['cross_structural_pairs'] == 1


def test_scoped_foreign_key_can_identify_a_differently_named_target():
    cards = inputs()
    for card in cards.values():
        if card['name'] == 'instruments':
            card['name'] = 'directory'
        elif card['name'] == 'checks':
            card['foreign_keys'] = [{'columns': ['instrument_id'], 'target_table': 'inventory.instruments',
                                     'target_columns': ['id']}]
    discovery = engine(cards, [])
    pairs = asyncio.run(discovery.recall())
    assert [(cards[a]['name'], cards[b]['name']) for a, b in pairs] == [('reading', 'directory')]
    scoped = {i: card for i, card in cards.items() if card['name'] != 'directory'}
    assert not asyncio.run(engine(scoped, []).recall())


def test_no_common_generic_key_or_incomplete_compound_key_pairing():
    cards = inputs()
    master = next(c for c in cards.values() if c['name'] == 'instruments')
    master['primary_keys'] = [{'columns': ['id', 'site']}]
    master['columns'].append({'name': 'site', 'type': 'int'})
    calls = []
    discovery = engine(cards, calls)
    assert asyncio.run(discovery.run()) == []
    assert discovery.summary['cross_candidate_pairs'] == 0
    assert discovery.stage_result('cross_discovery') is not None
    assert all(c['phase'] == 'keywords' for c in calls)


def test_missing_both_sides_extracts_separately_and_can_compare_with_empty_terms():
    calls, reports = [], []

    async def report(stage, done, total):
        reports.append((stage, done, total))

    discovery = engine(inputs(), calls, progress=report)
    assert not asyncio.run(discovery.run())
    assert sources_requested(calls) == [{'a'}, {'b'}]
    assert reports[0] == ('extracting_cross_keywords', 0, 2)
    assert ('extracting_cross_keywords', 2, 2) in reports
    assert reports[-1] == ('comparing_cross_source', 1, 1)
    assert not discovery.incomplete_units()


def test_missing_opposite_catalog_is_backfilled_even_when_only_one_reference_is_new():
    cards, calls = inputs(), []
    focus = {i for i, c in cards.items() if c['name'] == 'reading'}
    records = {'a': {'仪器编号': {'keyword': '仪器编号', 'items': None}}}
    discovery = engine(cards, calls, records=records, focus=focus)
    asyncio.run(discovery.run())
    assert sources_requested(calls) == [{'b'}]
    assert all(focus.intersection(pair) for pair in calls[-1]['comparison_pairs'])


def test_failed_extraction_does_not_block_other_work_and_resume_reuses_successes():
    cards, state, calls = inputs(), {}, []
    first = engine(cards, calls, state=state, broken='b')
    asyncio.run(first.run())
    assert [e['stage'] for e in first.incomplete_units()] == ['extracting_cross_keywords']
    assert calls[-1]['phase'] == 'cross_source_compare'
    assert first.stage_result('cross_discovery') is None
    calls.clear()
    resumed = engine(cards, calls, state=state)
    asyncio.run(resumed.run())
    assert sources_requested(calls) == [{'b'}]
    assert len(calls) == 1
    assert not resumed.incomplete_units()


def test_partial_batch_coverage_reuses_exact_single_and_cross_source_requests(monkeypatch):
    cards, calls = inputs(), []
    monkeypatch.setattr('app.relationship_keywords.KEYWORD_BATCH_TABLES', 1)
    discovery = engine(cards, calls)
    requests = {}
    for side in discovery.cards_by_source.values():
        for batch in discovery.keyword_batches(cards=side.values()):
            card = batch[0]
            version = SINGLE_VERSION if card['name'] == 'reading' else VERSION
            requests[card['name']] = digest([version, KEYWORD_SYSTEM, {'phase': 'keywords', 'tables': batch}])

    class Database:
        dsn = 'fixture'
        def _connect(self):
            return self
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def execute(self, sql, params):
            keys = set(params[-1])
            rows = [('keywords', {'keywords': ['仪器编号']}, requests['reading']),
                    ('cross_keywords', {'keywords': []}, requests['instruments'])]
            return SimpleNamespace(fetchall=lambda: [row for row in rows if row[-1] in keys])

    discovery.work.repository = Database()
    batches = list(discovery.missing_keyword_batches())
    assert [[card['name'] for card in batch] for batch in batches] == [['checks']]


def test_structural_pair_participates_in_budget_and_has_precedence_over_shared_generic_terms(monkeypatch):
    cards, calls = inputs(), []
    records = {source: {'仪器编号': {'keyword': '仪器编号', 'items': None}} for source in ('a', 'b')}
    monkeypatch.setenv('CROSS_SOURCE_MAX_CANDIDATE_PAIRS', '1')
    discovery = engine(cards, calls, records=records)
    asyncio.run(discovery.run())
    assert discovery.summary['cross_pair_budget_exceeded']
    assert discovery.stage_result('cross_discovery') is None
    assert [cards[b]['name'] for _, b in calls[0]['comparison_pairs']] == ['instruments']
