<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { candidatePhases, phaseLabel as labelForPhase, phaseLabels, stageProgress } from '../relationshipProgress'

interface Task {
  kind: string
  status: string
  activity?: string
}
interface Stage {
  id: string
  status: string
  done?: number
  total?: number
  failed?: number
  tasks: Task[]
}
interface Progress {
  status: string
  phase?: string
  updated_at?: string
  error?: string
  failure_counts?: Record<string, number>
  stages: Stage[]
}

const props = defineProps<{ visible: boolean; title: string; mode: 'online' | 'cross'; load: () => Promise<Progress> }>()
const emit = defineEmits<{ 'update:visible': [visible: boolean] }>()
const data = ref<Progress>()
const error = ref('')
const loading = ref(false)
const time = ref(Date.now())
let generation = 0
let poll: ReturnType<typeof setTimeout> | undefined
let clock: ReturnType<typeof setInterval> | undefined

const active = new Set(['queued','running','cancelling','testing','probing','scanning','discovering','profiling','building'])
const activityLabels: Record<string,string> = {
  model_slot:'模型请求排队中', model_response:'等待模型响应', rate_limit_retry:'模型限流，等待重试',
  datasource_evidence:'读取数据样本', table_definition:'读取表结构',
}
const activities = computed(() => {
  if (!tasksInProgress.value || data.value?.status === 'cancelling') return []
  const current = data.value?.stages.find(stage => stage.id === data.value?.phase)
  const running = current?.tasks.filter(task => task.status === 'running') || []
  return [...new Set(running.map(task => activityLabels[task.activity || '']).filter(Boolean))]
})
const labels: Record<string,string> = {
  queued:'排队中', waiting:'待开始', running:'进行中', completed:'已完成', failed:'失败', cancelled:'已取消',
  cancelling:'正在取消', completed_with_pending:'部分完成', partial:'有失败项', interrupted:'未完成',
  unreached:'未执行', not_started:'尚未分析',
}
const tasksInProgress = computed(() => active.has(data.value?.status || ''))
// A missing row only counts as complete once the task has moved past that step.
// Group equivalent phases together, including the variants used by cross-source jobs.
const steps = [
  ['using_persisted_metadata', 'preparing', 'discovering'],
  ['document_analysis'],
  ['keyword_inputs', 'extracting_keywords', 'extracting_cross_keywords'],
  ['retrieving_keywords', 'retrieval', 'cross_retrieval'],
  ['organizing_recall_groups'],
  ['comparison_inputs', 'comparing', 'comparing_cross_source', 'analyzing_large_groups', 'processing_proposals'],
  ['researching'],
  ['auditing_evidence', 'auditing_domains', 'building'],
  ['publishing'],
]
function stepIndex(phase?: string) {
  return phase ? steps.findIndex(ids => ids.includes(phase)) : -1
}
const stages = computed(() => {
  const progress = data.value
  if (!progress) return []
  if (!tasksInProgress.value && !progress.phase && !progress.stages.length
      && !Object.values(progress.failure_counts || {}).some(count => count > 0)) return []
  const recorded = new Map(progress.stages.map(stage => [stage.id, stage]))
  const common = props.mode === 'cross'
    ? ['extracting_cross_keywords', 'cross_retrieval', 'organizing_recall_groups']
    : ['extracting_keywords', 'retrieving_keywords', 'organizing_recall_groups']
  const plan = [props.mode === 'cross' ? 'discovering' : 'using_persisted_metadata', ...common,
       props.mode === 'cross' ? 'comparing_cross_source' : 'comparing', 'researching', 'publishing']
  // Resumed jobs can still contain records from an earlier pass.
  const current = stepIndex(progress.phase)
  const reached = current >= 0 || tasksInProgress.value ? current
    : Math.max(-1, ...progress.stages.map(stage => stepIndex(stage.id)))
  return Object.keys(phaseLabels).filter(id => recorded.has(id) || plan.includes(id) || progress.failure_counts?.[id])
    .map(id => {
      const failed = progress.failure_counts?.[id]
      const stage = recorded.get(id)
      if (stage && stage.status !== 'skipped') return { ...stage, counts: counts(stage, failed) }
      const step = stepIndex(id)
      const passed = stage?.status === 'skipped' || (step >= 0 && step < reached)
      let status = tasksInProgress.value ? 'waiting' : 'unreached'
      if (failed || stage?.failed) status = 'partial'
      else if (passed) status = 'completed'
      else if (id === progress.phase) {
        if (tasksInProgress.value) status = 'running'
        else if (id === 'publishing' && ['completed', 'completed_with_pending'].includes(progress.status)) status = 'completed'
      }
      const row = { id, status, tasks: [] }
      return { ...row, counts: counts(row, failed || stage?.failed) }
    })
})
const idleMs = computed(() => tasksInProgress.value && data.value?.updated_at
  ? Math.max(0, time.value - Date.parse(data.value.updated_at)) : null)

function phaseLabel(id: string) {
  return labelForPhase(id, props.mode === 'cross')
}
function duration(ms: number) {
  const seconds = Math.max(0, Math.floor(ms / 1000))
  return seconds >= 60 ? `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒` : `${seconds} 秒`
}
function timestamp(value?: string) {
  return value ? new Date(value).toLocaleTimeString('zh-CN', { hour12: false }) : '—'
}
function theme(status: string) {
  if (['failed'].includes(status)) return 'danger'
  if (['partial','completed_with_pending','interrupted'].includes(status)) return 'warning'
  if (status === 'completed') return 'success'
  return active.has(status) ? 'primary' : 'default'
}
function counts(stage: Stage, reportedFailures?: number) {
  const batches = stage.tasks.filter(task => task.kind === 'progress_batch')
  const tasks = batches.length ? batches : stage.tasks
  const taskFailures = tasks.filter(task => task.status === 'failed').length
  const taskCompletions = tasks.filter(task => task.status === 'completed').length
  const running = tasks.filter(task => task.status === 'running' && task.activity !== 'model_slot').length
  const waiting = tasks.filter(task => ['queued','waiting'].includes(task.status)
    || (task.status === 'running' && task.activity === 'model_slot')).length
  const failures = stage.failed ?? reportedFailures
  if (candidatePhases.has(stage.id)) {
    // Only dispatched batches have records. They give no denominator for total work.
    const stats = []
    const candidates = stageProgress(stage.id, stage.done, stage.total)
    if (candidates) stats.push({ text: candidates })
    if (failures) stats.push({ text: `失败 ${failures} 条`, warning: true })
    if (taskCompletions) stats.push({ text: `完成 ${taskCompletions} 批` })
    if (running) stats.push({ text: `运行中 ${running} 批` })
    if (waiting) stats.push({ text: `排队中 ${waiting} 批` })
    if (taskFailures) stats.push({ text: `失败 ${taskFailures} 批`, warning: true })
    return stats
  }
  const failed = failures ?? taskFailures
  const completed = batches.length || stage.done == null ? taskCompletions : Math.max(0, stage.done-failed)
  const planned = stage.total ?? 0
  // Later lookups can add task records outside the original stage. Keep its counts together.
  const hasStageCounts = !batches.length && stage.done != null && stage.total != null
  const total = hasStageCounts ? planned : Math.max(planned, tasks.length, completed + failed + running + waiting)
  const queued = tasksInProgress.value
    ? Math.max(waiting, stage.status === 'running' ? planned - completed - running - failed : 0) : 0
  return total ? [
    {text: `完成 ${completed} / ${total}`}, {text: `运行中 ${running}`},
    {text: `排队中 ${queued}`}, {text: `失败 ${failed}`, warning: failed > 0},
  ] : []
}
async function refresh() {
  if (poll) clearTimeout(poll)
  if (!props.visible || loading.value) return
  const version = generation
  loading.value = true
  try {
    const next = await props.load()
    if (version !== generation) return
    data.value = next
    error.value = ''
  } catch {
    if (version === generation) error.value = '进度暂时无法读取，请重试。'
  } finally {
    if (version === generation) {
      loading.value = false
      if (props.visible && (tasksInProgress.value || !data.value)) poll = setTimeout(refresh, 4000)
    }
  }
}
function stop() {
  generation++
  if (poll) clearTimeout(poll)
  if (clock) clearInterval(clock)
  loading.value = false
}
watch(() => props.visible, visible => {
  stop()
  if (!visible) return
  data.value = undefined
  error.value = ''
  time.value = Date.now()
  clock = setInterval(() => { time.value = Date.now() }, 1000)
  void refresh()
}, { immediate:true })
onBeforeUnmount(stop)
</script>

<template>
  <t-drawer :visible="visible" header="关联分析进度" size="min(1000px, 96vw)" :close-btn="true" @update:visible="emit('update:visible', $event)">
    <div class="progress-drawer">
      <div class="overview">
        <p class="muted">{{ title }} · 最近一次分析</p>
        <t-tag v-if="data" role="status" variant="light" :theme="theme(data.status)">{{ labels[data.status] || '进行中' }}</t-tag>
      </div>
      <t-alert v-if="error" theme="warning" :message="error" />
      <t-loading v-if="loading && !data" text="读取进度…" />
      <template v-if="data">
        <div class="summary">
          <span v-if="data.phase">{{ tasksInProgress ? '当前阶段' : '最后阶段' }} <strong>{{ phaseLabel(data.phase) }}</strong></span>
          <span v-if="activities.length">{{ activities.join(' · ') }}</span>
          <span>最近进展 {{ timestamp(data.updated_at) }}</span>
          <span v-if="idleMs != null && idleMs >= 60_000" class="stale">已 {{ duration(idleMs) }}无新进展</span>
        </div>
        <div v-if="tasksInProgress && !error" class="analysis-activity" aria-hidden="true"></div>
        <t-alert v-if="data.error" theme="warning" :message="data.error" />
        <p v-if="!stages.length" class="muted">这次任务没有可查看的阶段记录。</p>
        <section v-for="stage in stages" :key="stage.id" class="stage"
          :class="{current:tasksInProgress && stage.id === data.phase}" :aria-label="phaseLabel(stage.id)">
          <strong>{{ phaseLabel(stage.id) }}</strong>
          <div v-if="stage.counts.length" class="stage-counts">
            <span v-for="stat in stage.counts" :key="stat.text" :class="{stale:stat.warning}">{{ stat.text }}</span>
          </div>
          <t-tag class="stage-status" variant="light" :theme="theme(stage.status)">
            {{ labels[stage.status] || stage.status }}
          </t-tag>
        </section>
      </template>
    </div>
    <template #footer>
      <t-button variant="outline" :loading="loading" @click="refresh">刷新</t-button>
      <t-button theme="primary" @click="emit('update:visible', false)">关闭</t-button>
    </template>
  </t-drawer>
</template>

<style scoped>
.progress-drawer { display:grid; grid-template-columns:minmax(0, 1fr); gap:14px; }
.muted { color:var(--td-text-color-secondary); margin:0; overflow-wrap:anywhere; }
.overview { display:flex; align-items:center; justify-content:space-between; gap:16px; }
.overview :deep(.t-tag) { flex:none; }
.analysis-activity {
  height:4px;
  overflow:hidden;
  border-radius:2px;
  background:var(--semora-green);
}
@media (prefers-reduced-motion: no-preference) {
  .analysis-activity::after {
    content:'';
    display:block;
    height:100%;
    background:linear-gradient(90deg, transparent 25%, #60a5fa 44%, #c7e5ff 50%, #60a5fa 56%, transparent 75%);
    animation:analysis-sweep 2s linear infinite;
  }
}
@keyframes analysis-sweep {
  from { transform:translateX(-75%); }
  to { transform:translateX(75%); }
}
.summary { display:flex; flex-wrap:wrap; gap:8px 24px; color:var(--td-text-color-secondary); }
.stale { color:var(--td-warning-color); }
.stage { display:grid; grid-template-columns:10rem minmax(0, 1fr) auto; align-items:center; gap:6px 16px;
  padding:12px 16px; border:1px solid var(--td-component-border); border-radius:6px;
  background:var(--td-bg-color-container); color:var(--td-text-color-primary); }
.stage.current { background:var(--td-brand-color-light); }
.stage-counts { display:flex; flex-wrap:wrap; gap:4px 20px; color:var(--td-text-color-secondary);
  font-variant-numeric:tabular-nums; }
.stage-counts span { white-space:nowrap; }
.stage-status { grid-column:3; justify-self:end; white-space:nowrap; }
@media (max-width:640px) {
  .stage { grid-template-columns:minmax(0, 1fr) auto; }
  .stage-counts { grid-column:1 / -1; grid-row:2; }
  .stage-status { grid-column:2; grid-row:1; }
}
</style>
