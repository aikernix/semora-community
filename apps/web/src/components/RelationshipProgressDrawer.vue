<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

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
  progress?: number | null
  updated_at?: string
  error?: string
  failure_counts?: Record<string, number>
  stages: Stage[]
}

const props = defineProps<{ visible: boolean; title: string; mode: 'online' | 'offline' | 'cross'; load: () => Promise<Progress> }>()
const emit = defineEmits<{ 'update:visible': [visible: boolean] }>()
const data = ref<Progress>()
const error = ref('')
const loading = ref(false)
const time = ref(Date.now())
let generation = 0
let poll: ReturnType<typeof setTimeout> | undefined
let clock: ReturnType<typeof setInterval> | undefined

const active = new Set(['queued','running','cancelling','testing','probing','scanning','discovering','profiling','building'])
const phaseLabels: Record<string,string> = {
  queued:'等待调度', discovering:'准备表结构', preparing:'准备表结构', profiling:'准备分析资料',
  testing:'验证连接', probing:'探测数据库能力', scanning:'扫描表结构', using_persisted_metadata:'读取已保存表结构',
  understanding_tables:'理解表与字段职责', document_analysis:'解析资料文件',
  extracting_keywords:'提取关键词', retrieving_keywords:'召回相关表', organizing_recall_groups:'整理召回组',
  expanding:'扩展关键词', comparing:'分组关联分析', comparing_cross_source:'跨源分组关联分析',
  analyzing_large_groups:'分析大分组', researching:'验证关系依据', auditing_evidence:'复核新增证据',
  processing_proposals:'处理单条关系提议', comparison_inputs:'准备分组资料', cross_retrieval:'跨源关键词检索',
  extracting_cross_keywords:'提取跨源新增表关键词',
  retrieval:'关键词检索', keyword_inputs:'准备关键词资料', keyword_expansion:'补查关键词',
  auditing_domains:'核查编号体系', building:'生成本体', publishing:'发布关系',
}
const labels: Record<string,string> = {
  queued:'排队中', waiting:'待开始', running:'进行中', completed:'已完成', failed:'失败', cancelled:'已取消',
  cancelling:'正在取消', completed_with_pending:'部分完成', partial:'有失败项', interrupted:'未完成',
  skipped:'未执行', not_started:'尚未分析',
}
const tasksInProgress = computed(() => active.has(data.value?.status || ''))
const stages = computed(() => {
  const progress = data.value
  if (!progress) return []
  const recorded = new Map(progress.stages.map(stage => [stage.id, stage]))
  const common = ['extracting_keywords', 'retrieving_keywords', 'organizing_recall_groups']
  const plan = props.mode === 'offline'
    ? ['preparing', 'document_analysis', ...common, 'comparing', 'researching', 'publishing']
    : [props.mode === 'cross' ? 'discovering' : 'using_persisted_metadata', ...common,
       props.mode === 'cross' ? 'comparing_cross_source' : 'comparing', 'researching', 'publishing']
  // Keep optional phases that actually ran in their operational order.
  return Object.keys(phaseLabels).filter(id => recorded.has(id) || plan.includes(id) || progress.failure_counts?.[id])
    .map(id => {
      const failed = progress.failure_counts?.[id]
      const stage = recorded.get(id) || { id, status:failed ? 'partial' : tasksInProgress.value ? 'waiting' : 'skipped', tasks:[] }
      return { ...stage, counts:counts(stage, failed) }
    })
})
const idleMs = computed(() => tasksInProgress.value && data.value?.updated_at
  ? Math.max(0, time.value - Date.parse(data.value.updated_at)) : null)

function phaseLabel(id: string) {
  return id === 'discovering' && props.mode === 'cross' ? '准备跨源表结构' : phaseLabels[id] || id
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
  const failed = stage.failed ?? reportedFailures ?? tasks.filter(task=>task.status==='failed').length
  const completed = batches.length || stage.done == null
    ? tasks.filter(task=>task.status==='completed').length : Math.max(0, stage.done-failed)
  const running = tasks.filter(task=>task.status==='running' && task.activity!=='model_slot').length
  const waiting = tasks.filter(task=>['queued','waiting'].includes(task.status)
    || (task.status==='running' && task.activity==='model_slot')).length
  const planned = batches.length && ['researching','auditing_evidence','auditing_domains'].includes(stage.id)
    ? 0 : (stage.total ?? 0)
  const total = Math.max(planned, tasks.length, completed + failed + running + waiting)
  const queued = tasksInProgress.value
    ? Math.max(waiting, stage.status === 'running' ? planned - completed - running - failed : 0) : 0
  return { completed, failed, running, total, queued }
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
      <p class="muted">{{ title }} · 最近一次分析</p>
      <t-alert v-if="error" theme="warning" :message="error" />
      <t-loading v-if="loading && !data" text="读取进度…" />
      <template v-if="data">
        <div class="overview">
          <t-progress v-if="data.progress != null" :percentage="data.progress" />
          <t-tag variant="light" :theme="theme(data.status)">{{ labels[data.status] || '进行中' }}</t-tag>
        </div>
        <div class="summary">
          <span v-if="data.phase">{{ tasksInProgress ? '当前阶段' : '最后阶段' }} <strong>{{ phaseLabel(data.phase) }}</strong></span>
          <span>最近进展 {{ timestamp(data.updated_at) }}</span>
          <span v-if="idleMs != null" :class="{stale:idleMs >= 60_000}">已 {{ duration(idleMs) }}无新进展</span>
        </div>
        <t-alert v-if="data.error" theme="warning" :message="data.error" />
        <p v-if="!data.stages.length" class="muted">这次任务没有可查看的阶段记录。</p>
        <section v-for="stage in stages" :key="stage.id" class="stage"
          :class="{current:tasksInProgress && stage.id === data.phase}" :aria-label="phaseLabel(stage.id)">
          <strong>{{ phaseLabel(stage.id) }}</strong>
          <div v-if="stage.counts.total" class="stage-counts">
            <span>完成 {{ stage.counts.completed }} / {{ stage.counts.total }}</span>
            <span>运行中 {{ stage.counts.running }}</span>
            <span>排队中 {{ stage.counts.queued }}</span>
            <span :class="{stale:stage.counts.failed > 0}">失败 {{ stage.counts.failed }}</span>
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
.progress-drawer { display:grid; gap:14px; }
.muted { color:var(--td-text-color-secondary); margin:0; }
.overview { display:flex; align-items:center; gap:16px; }
.overview :deep(.t-progress) { flex:1; }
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
