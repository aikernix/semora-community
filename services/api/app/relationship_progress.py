"""Relationship analysis stage reporting and read-only progress projection."""

import asyncio
from collections import Counter
from datetime import timezone
from time import monotonic

from .relationship_work import job_input_hash

# Reserve most of the percentage for discovery and candidate verification.
# Every window advances with completed work, never with elapsed time.
STAGE_WINDOWS = {
    'extracting_keywords': (9, 21),
    'extracting_cross_keywords': (9, 17),
    'retrieving_keywords': (21, 25),
    'cross_retrieval': (17, 25),
    'organizing_recall_groups': (25, 31),
    'comparing': (31, 54),
    'analyzing_large_groups': (54, 62),
    'comparing_cross_source': (25, 62),
    'processing_proposals': (62, 66),
    'researching': (66, 92),
    'auditing_evidence': (92, 94),
    'auditing_domains': (94, 98),
}


class StageProgress:
    """Count each work unit once across discovery waves within one execution."""

    def __init__(self):
        self.completed = {}

    def measure(self, phase, done, total, failed=None):
        prior, errors = self.completed.get(phase, (0, 0))
        counts = {'done': prior + done, 'total': prior + total}
        if failed is not None:
            counts['failed'] = errors + failed
        if done == total:
            self.completed[phase] = counts['done'], counts.get('failed', 0)
        start, end = STAGE_WINDOWS.get(phase, (0, 0))
        return start + (end - start) * done // max(1, total), counts


async def progress_items(values, phase, report):
    """Track sequential work without creating a job write per keyword or candidate."""
    total = len(values)
    if total and report:
        await report(phase, 0, total)
    last = monotonic()
    for done, value in enumerate(values, 1):
        yield value
        if report and (done == total or monotonic() - last >= 0.5):
            await report(phase, done, total)
            last = monotonic()
            await asyncio.sleep(0)


WORK_PHASES = {
    'cross_keywords': 'extracting_cross_keywords',
    'keywords': 'extracting_keywords',
    'retrieval': 'retrieving_keywords',
    'organization': 'organizing_recall_groups',
    'compare': 'comparing',
    'compare_repair': 'comparing',
    'cross_compare': 'comparing_cross_source',
    'cross_compare_repair': 'comparing_cross_source',
    'agent': 'analyzing_large_groups',
    'agent_conclusion': 'analyzing_large_groups',
}
END_PHASES = {'complete', 'complete_with_pending', 'failed', 'incomplete', 'interrupted',
              'cancelling', 'cancelled', 'metadata_complete', 'discovery_complete',
              'keywords_complete', 'retrieval_complete', 'organization_complete', 'resuming'}
FAILURE_REASONS = {
    'relation_processing_failed': '单条关联处理异常，可继续分析',
    'invalid_output_contract': '模型输出不符合格式要求',
    'incomplete_relation_structure': '关系结构资料不完整',
    'agent_evidence_incomplete': '补充资料未能获取完整',
    'agent_evidence_tool_unavailable': '取证工具不可用',
    'agent_field_or_metadata_oversized': '表结构资料超过请求上限',
    'missing_valid_structured_decision': '审核响应缺少有效结论',
    'invalid_proposal_output': '模型未返回可用的关系提议',
    'invalid_organization_groups': '模型未返回有效的分组',
    'agent_conclusion_failed': '模型未能给出有效结论',
    'model_call_budget_exhausted': '已达到模型调用上限',
    'TimeoutError': '等待超时',
    'ReadTimeout': '等待模型服务响应超时',
    'ModelRateLimitError': '模型服务限流',
    'CancelledError': '任务已取消',
    'HTTPStatusError': '模型服务返回错误',
    'single_relation_context_oversized': '单条关系资料超过请求上限',
    'WorkBusy': '该批次仍在其他任务中处理中',
    'OperationalError': '数据库连接或执行异常',
}


def iso(value):
    return value.astimezone(timezone.utc).isoformat() if hasattr(value, 'astimezone') else value


def public_analysis_job(job):
    details = dict(job.get('details', {}))
    for key in ('query_table_roles', 'pending', 'discovery_failures', 'research_pending_ids'):
        details.pop(key, None)
    error = job.get('error') if details.get('metadata_only') else public_error(job)
    return {**job, 'details': details, 'error': error}


def public_error(job):
    if job.get('error'):
        return '任务异常结束，请查看失败阶段或联系管理员。'
    return None


def relationship_progress(repository, job):
    details = job.get('details', {})
    history = details.get('progress_stages', {})
    terminal = job['status'] in {'completed', 'completed_with_pending', 'failed', 'cancelled'}
    updated = iso(job.get('updated_at'))
    phases = {}
    failed_counts = Counter(WORK_PHASES.get(failure['stage'], failure['stage']) for failure in details.get('discovery_failures', [])
                            if failure.get('stage') not in {None, 'recall_coverage'})
    failed_counts.update(details.get('research_failure_counts') or (
        {'researching': details['research_pending']} if details.get('research_pending') else {}))
    for phase, data in history.items():
        phases[phase] = {'id': phase, **data, 'tasks': []}
    current = job['phase'] if job['phase'] not in END_PHASES else (
        max(history, key=lambda phase: history[phase]['updated_at']) if history else None)
    if current and current not in phases:
        phases[current] = {'id': current, 'updated_at': updated, 'tasks': []}
    if repository.dsn and (input_hash := details.get('progress_input_hash') or job_input_hash(repository, job)):
        with repository._connect() as connection:
            rows = connection.execute('''SELECT kind, work_key, status, updated_at, payload->>'error',
                    payload->'diagnostic'->>'error_code', payload->>'activity',
                    payload->>'phase', payload->>'started_at'
                FROM semora_meta.relationship_analysis_work
                WHERE job_id=%s AND input_hash=%s AND kind=ANY(%s)
                ORDER BY COALESCE((payload->>'started_at')::timestamptz, updated_at), kind, work_key''', (job['id'], input_hash, [*WORK_PHASES, 'progress_batch'])).fetchall()
        for kind, key, status, timestamp, error, code, activity, batch_phase, started_at in rows:
            phase = batch_phase if kind == 'progress_batch' else WORK_PHASES[kind]
            if not phase:
                continue
            stage = phases.setdefault(phase, {'id': phase, 'tasks': [], 'updated_at': None})
            timestamp = iso(timestamp)
            if not terminal and status == 'running' and (not current or timestamp > (phases[current]['updated_at'] or '')):
                current = phase
            stage['updated_at'] = max(filter(None, [stage['updated_at'], timestamp]))
            if terminal and status == 'running':
                status = 'interrupted'
            reason = FAILURE_REASONS.get(code) or FAILURE_REASONS.get(error)
            if status == 'failed' and not reason:
                reason = ('关键词检索异常' if kind == 'retrieval' else
                          '取证或审核未完成' if phase in {'researching', 'auditing_evidence', 'auditing_domains'} else
                          '模型请求或批次处理异常')
            stage['tasks'].append({'id': key, 'kind': kind, 'status': status, 'updated_at': timestamp,
                                   'reason': reason, 'started_at': started_at, 'activity': activity if status == 'running' else None})
    if not current and phases:
        current = max(phases, key=lambda phase: phases[phase].get('updated_at') or '')
    if terminal:
        for phase, count in failed_counts.items():
            stage = phases.setdefault(phase, {'id': phase, 'tasks': [], 'updated_at': updated})
            stage['failed'] = count
        if job['status'] in {'completed', 'completed_with_pending'} and 'discovery_failures' in details:
            for phase, stage in phases.items():
                if not failed_counts[phase]:
                    stage['failed'] = 0
                    stage['tasks'] = [task for task in stage['tasks'] if task['status'] != 'failed']
    for phase, stage in phases.items():
        if phase == current and not terminal:
            stage['status'] = 'running'
        elif any(task['status'] == 'failed' for task in stage['tasks']) or stage.get('failed'):
            stage['status'] = 'partial'
        elif phase == current and job['status'] in {'failed', 'cancelled'}:
            stage['status'] = job['status']
        elif phase == current and job['phase'] == 'incomplete' and not details.get('relationships_updated'):
            stage['status'] = 'interrupted'
        else:
            stage['status'] = 'completed'
    return {'status': job['status'], 'progress': job['progress'], 'phase': current, 'error': public_error(job),
            'failure_counts': dict(failed_counts) if terminal else {},
            'updated_at': (iso(job.get('completed_at')) if terminal else None) or max(
                (stage['updated_at'] for stage in phases.values() if stage.get('updated_at')), default=updated),
            'stages': list(phases.values())}
