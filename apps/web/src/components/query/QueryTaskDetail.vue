<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { HistoryIcon, ChevronRightIcon, AssignmentCodeIcon, TaskCheckedIcon } from 'tdesign-icons-vue-next'
import { api, type QueryRun } from '../../api'
import { visibleQuestions, freeAnswerText } from '../../queryQuestions'
import { businessFailure, resultDescription, terminalStatus, sqlFailure } from '../../queryPresentation'
import QueryResults from './QueryResults.vue'
import TaskStatus from './TaskStatus.vue'
import ExecutionRecord from './ExecutionRecord.vue'
import { useOntologyNames } from '../../composables/useOntologyNames'

const props = defineProps<{
  run: QueryRun; title: string; domainName: string; loading: boolean; originalRequest?: string; historyOnly?: boolean
  connection: string; lastSignal: number; answers: Record<string, string>
}>()
const emit = defineEmits<{
  'update:answers': [value: Record<string, string>]; confirm: []; retry: []; cancel: []
}>()
const recordOpen = ref(false)
const readable = useOntologyNames(computed(() => props.run.domain))
const recordTab = ref<'process' | 'sql'>('process')
const content = ref<HTMLElement>()
const requirementPanel = ref<HTMLDetailsElement>()
watch(() => props.run.id, () => {
  recordOpen.value = false
  if (content.value) content.value.scrollTop = 0
})
const request = computed(() => props.originalRequest || props.run.continuation?.question_history?.[0] || props.run.question)
const questions = computed(() => visibleQuestions(props.run.requirement_draft?.clarifications || [], props.answers))
const gaps = computed(() => {
  const ids = new Set(questions.value.map(q => q.id))
  const draftGaps = props.run.requirement_draft?.technical_gaps
  return (draftGaps?.length ? draftGaps : props.run.query_rehearsal?.technical_gaps || [])
    .filter(g => (g.depends_on || []).every(c => ids.has(c.question_id) && c.values.includes(props.answers[c.question_id])))
    .map(g=>({...g,summary:readable(g.summary),resolution:readable(g.resolution),objects:g.objects.map(readable),field_refs:g.field_refs.map(readable)}))
})
const ready = computed(() => questions.value.filter(q => q.blocking).every(q => !!props.answers[q.id]?.trim()))
const configurationOnly = computed(() => !questions.value.length && !!gaps.value.length)
const relationCheck = ref<'idle' | 'checking' | 'missing' | 'ready' | 'error'>('idle')
const relationKey = computed(() => {
  if (props.run.status !== 'clarifying' || props.historyOnly || !props.run.requirement_draft) return ''
  const pending = gaps.value.filter(g => g.kind === 'relation')
  return pending.length ? JSON.stringify([props.run.id, props.run.requirement_draft.version, pending]) : ''
})
const relationMessage = computed(() => ({
  idle: '请先完成口径确认。',
  checking: '正在检查当前关联配置…',
  missing: '所需关联尚未生效，请在配置补齐后重新检查。',
  ready: '所需关联已生效，可以继续查询。',
  error: '暂时无法检查关联配置，请重试。',
})[relationCheck.value])
let checkVersion = 0
async function checkRelations() {
  const version = ++checkVersion
  if (!relationKey.value || !ready.value || props.loading) {
    relationCheck.value = 'idle'
    return
  }
  relationCheck.value = 'checking'
  try {
    const { data } = await api.post<{ ready: boolean }>(`/runs/${props.run.id}/configuration-check`, {
      answers: { ...props.answers }, draft_version: props.run.requirement_draft?.version,
    })
    if (version === checkVersion) relationCheck.value = data.ready === true ? 'ready' : 'missing'
  } catch {
    if (version === checkVersion) relationCheck.value = 'error'
  }
}
// Recheck on entry, applicable branch changes and failed submission. No polling.
watch([relationKey, ready, () => props.loading], checkRelations, { immediate: true })
const basis = computed(() => readable(props.run.requirement?.summary || props.run.requirement_draft?.summary || props.run.query_rehearsal?.summary || ''))
const statisticsRules = computed(() => {
  const draft = props.run.requirement_draft
  const confirmed = props.run.requirement
  const currentDraft = !confirmed || (draft && (confirmed.source_draft_version == null || confirmed.source_draft_version === draft.version))
  const candidates = currentDraft
    ? [draft?.analysis_steps, props.run.query_rehearsal?.skeleton, confirmed?.analysis_steps]
    : [confirmed?.analysis_steps]
  const rules: unknown[] = candidates.find(items => Array.isArray(items) && items.some(item => typeof item === 'string' && item.trim())) || []
  return [...new Set(rules.filter((item): item is string => typeof item === 'string').map(item => readable(item.trim())).filter(Boolean))]
})
const labels = computed(() => props.run.plan?.sql_program?.steps?.at(-1)?.output_labels || {})
const explanation = computed(() => {
  if (props.run.status === 'failed' || !props.run.answer) return ''
  const text = resultDescription(props.run)
  // Result counts, empty states and truncation already have dedicated UI.
  return text === resultDescription({ ...props.run, answer: '' }) ? '' : text
})
const active = computed(() => !terminalStatus(props.run.status))
const failedSQL = computed(() => sqlFailure(props.run))
// Highlight the server's actual stage. No timers or estimated progress.
const stages = computed(() => {
  const stages = [
    { label: '理解需求', states: ['received', 'retrieving', 'understanding'] },
    { label: '核对口径', states: ['aligning', 'aligned', 'clarifying'] },
    { label: '生成语句', states: ['planning', 'compiling', 'gating', 'reviewing'] },
    { label: '执行查询', states: ['executing'] },
    { label: '整理结果', states: ['explaining'] },
  ]
  return stages
})
const currentStep = computed(() => {
  if (props.run.status === 'executing') {
    const started = [...props.run.events].reverse().find(e => ['source.step.started', 'source.step.retry'].includes(e.event))
    const step = props.run.plan?.sql_program?.steps?.find((s: any) => s.name === started?.data.step)
    const completed = [...props.run.events].reverse().find(e => ['source.step.completed', 'source.step.skipped'].includes(e.event) && e.data.step === started?.data.step)
    if (step?.purpose && !completed) return started?.event === 'source.step.retry' ? `本条查询超时，正在重试（第${started.data.attempt ?? 2}次，共${started.data.max_attempts ?? 2}次）：${step.purpose}` : step.purpose
  }
  return ({ received: '正在准备本次查询', retrieving: '正在查阅与需求相关的业务资料', understanding: '正在理解需求，核对所需业务信息', aligning: '正在整理需要确认的口径', aligned: '正在将已确认口径落实到查询', planning: '正在准备查询', compiling: '正在检查查询是否可以执行', explaining: '正在整理数据与结果说明' } as Record<string, string>)[props.run.status] || '正在获取本次查询所需信息'
})
function answer(id: string, value: string) {
  const next = { ...props.answers, [id]: value }
  const visible = new Set(visibleQuestions(props.run.requirement_draft?.clarifications || [], next).map(q => q.id))
  for (const key of Object.keys(next)) if (!visible.has(key)) delete next[key]
  emit('update:answers', next)
}
function openRecord(tab: 'process' | 'sql' = 'process') {
  recordTab.value = tab
  recordOpen.value = true
}
function reviewRequirements() {
  const panel = requirementPanel.value
  if (!panel) return
  panel.open = true
  panel.querySelector('summary')?.focus({ preventScroll: true })
  panel.scrollIntoView({ block: 'nearest' })
}
</script>

<template>
  <div class="task-detail">
    <div ref="content" class="task-content">
      <header class="task-header">
        <div class="task-heading">
          <div class="task-eyebrow">{{ domainName }}<ChevronRightIcon aria-hidden="true"/>查询任务</div>
          <h1 :title="title">{{ title || '本次查询' }}</h1>
          <TaskStatus :run="run" :connection="connection" :last-signal="lastSignal"/>
        </div>
        <div class="task-header-actions">
          <button class="record-button" aria-label="查看本次查询的执行记录" :aria-expanded="recordOpen" @click="openRecord()">
            <HistoryIcon aria-hidden="true"/><span>执行记录</span>
          </button>
          <t-button v-if="active" size="small" variant="text" @click="emit('cancel')">取消查询</t-button>
        </div>
      </header>

      <section v-if="active" class="detail-section running-section" aria-live="polite">
        <div class="running-mark" aria-hidden="true"/>
        <div class="stage-summary">
          <h2>{{ currentStep }}</h2>
          <ol aria-label="当前查询阶段">
            <li v-for="stage in stages" :key="stage.label"
                :aria-current="stage.states.includes(run.status) ? 'step' : undefined">{{ stage.label }}</li>
          </ol>
          <p>可在执行记录中查看详情，或稍后从查询记录中打开。</p>
        </div>
      </section>
      <section v-else-if="run.status === 'failed'" class="detail-section failure-section" :class="{ cancelled: run.delivery?.kind === 'cancelled' }">
        <div class="failure-symbol" aria-hidden="true">!</div>
        <div class="failure-content">
          <h2>{{ run.delivery?.kind === 'cancelled' ? '本次查询已取消' : '查询失败' }}</h2>
          <p>{{ businessFailure(run) }}</p>
          <div v-if="failedSQL" class="failed-sql">
            <strong>失败 SQL：第 {{ failedSQL.step_index }} 条<span v-if="failedSQL.data_source_label"> · {{ failedSQL.data_source_label }}</span></strong>
            <p>{{ failedSQL.purpose }}</p>
            <pre>{{ failedSQL.sql }}</pre>
          </div>
          <div class="failure-actions">
            <t-button v-if="run.delivery?.kind !== 'cancelled'" theme="primary" :disabled="historyOnly" :loading="loading" @click="emit('retry')">重试本次查询</t-button>
            <button class="inline-record" @click="openRecord()">查看执行记录 <ChevronRightIcon aria-hidden="true"/></button>
          </div>
        </div>
      </section>

      <section v-if="run.status === 'completed' && !run.result" class="query-results detail-section sql-only">
        <AssignmentCodeIcon class="sql-icon" aria-hidden="true"/>
        <div>
          <h2>查询结果</h2>
          <p>{{ '本次查询语句已生成，未保存执行结果。可在执行记录中查看查询语句及校验状态。' }}</p>
          <button class="inline-record" @click="openRecord('sql')">查看查询语句 <ChevronRightIcon aria-hidden="true"/></button>
        </div>
      </section>
      <QueryResults v-else-if="run.result" :key="run.id" class="detail-section" :result="run.result"
        :labels="labels" :explanation="explanation" @review="reviewRequirements"/>

      <details :key="`requirements-${run.id}`" ref="requirementPanel" class="detail-section requirements"
        :open="run.status !== 'completed'">
        <summary>
          <TaskCheckedIcon aria-hidden="true"/>
          <span>需求与口径</span>
          <span v-if="run.requirement" class="basis-state">已确认口径</span>
          <ChevronRightIcon class="chevron" aria-hidden="true"/>
        </summary>
        <section class="request-section">
          <h2>原始需求</h2>
          <p class="request-copy">{{ request }}</p>
        </section>
        <section class="understanding-section">
          <h2>理解后的需求</h2>
          <p v-if="basis" class="basis-copy">{{ basis }}</p>
          <p v-else class="block-placeholder">{{ run.status === 'failed' || run.status === 'completed' ? '本次尚未形成完整的需求理解。' : '正在整理需求与业务口径。' }}</p>
          <details v-if="statisticsRules.length" class="statistics-rules">
            <summary><ChevronRightIcon class="chevron" aria-hidden="true"/>查看统计规则</summary>
            <ul><li v-for="(rule, index) in statisticsRules" :key="index">{{ rule }}</li></ul>
          </details>
        </section>
      </details>

      <section v-if="run.status === 'clarifying'" class="detail-section clarification-section">
        <div class="section-heading">
          <h2>{{ configurationOnly ? '本次查询需要补齐配置' : '请确认以下业务口径' }}</h2>
          <span v-if="questions.length">{{ questions.length }} 项待确认</span>
        </div>
        <p class="section-description">{{ configurationOnly ? '所需关联或映射暂不完整，已有需求与回答会保留。' : '这些选择会影响查询结果，请一并确认。' }}</p>
        <div v-for="(q, index) in questions" :key="q.id" class="business-question" :data-question-id="q.id">
          <h3><span>{{ index + 1 }}</span>{{ q.question }}</h3>
          <p v-if="q.reason">{{ q.reason }}</p>
          <div v-if="q.options.length" class="business-options">
            <button v-for="o in q.options" :key="o.id" :disabled="loading || historyOnly" :aria-pressed="answers[q.id] === o.value" @click="answer(q.id, o.value)">
              <span class="choice-marker" aria-hidden="true"/>
              <span><strong>{{ o.label }}</strong><small v-if="o.description">{{ o.description }}</small></span>
            </button>
          </div>
          <textarea v-if="q.allow_free_text" :value="freeAnswerText(q, answers[q.id])"
            @input="answer(q.id, ($event.target as HTMLTextAreaElement).value)" :aria-label="`补充：${q.question}`"
            :disabled="loading || historyOnly" rows="2" :placeholder="q.options.length ? '选项不合适？直接描述您的想法也可以。' : '请补充您的想法。'"/>
        </div>
        <div v-if="gaps.length" class="configuration-notice">
          <strong>需要补齐的配置</strong>
          <p v-for="(gap, index) in gaps" :key="index">{{ gap.summary }}</p>
          <button class="inline-record" @click="openRecord()">查看配置要求 <ChevronRightIcon aria-hidden="true"/></button>
        </div>
        <div class="clarification-footer">
          <p v-if="relationKey" role="status">{{ relationMessage }}</p>
          <p v-else>{{ gaps.length ? '配置更新后可按已确认的口径继续查询。' : '确认后，按您的选择继续查询。' }}</p>
          <t-button v-if="relationKey" variant="outline" :loading="relationCheck === 'checking'"
            :disabled="loading || !ready" @click="checkRelations">重新检查配置</t-button>
          <t-button theme="primary" :disabled="historyOnly || !ready || (!!relationKey && relationCheck !== 'ready')" :loading="loading"
            @click="run.requirement_draft ? emit('confirm') : emit('retry')">
            {{ relationKey ? '继续查询' : gaps.length ? '配置已更新，重新检查' : '确认并继续查询' }}
          </t-button>
        </div>
      </section>
    </div>
    <ExecutionRecord v-model:visible="recordOpen" :run="run" :gaps="gaps" :format-text="readable" :initial-tab="recordTab"/>
  </div>
</template>

<style scoped>
.task-detail {
  --semora-ink: #162844;
  --semora-muted: #61718a;
  --semora-line: #e4e9f2;
  --semora-page: #f5f7fb;
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  min-height: 0;
  background: var(--semora-page);
  color: var(--semora-ink);
  container-type: inline-size;
}
.task-content {
  flex: 1;
  overflow: auto;
  padding: 26px clamp(18px, 3.4cqw, 40px) 38px;
  scrollbar-width: thin;
  scrollbar-gutter: stable both-edges;
}
.task-header,.detail-section { max-width: 1120px; margin: 0 auto; }
.task-header { display: flex; justify-content: space-between; align-items: flex-start; gap: 18px; padding-bottom: 5px; }
.task-heading { min-width: 0; flex: 1; }
.task-eyebrow {
  display: flex; align-items: center; gap: 6px; color: var(--semora-muted); font-size: 12px; overflow-wrap: anywhere;
}
.task-eyebrow svg { font-size: 14px; color: #8e9fb7; flex: none; }
.task-heading h1 {
  font-size: clamp(19px, 2.6cqw, 24px);
  line-height: 1.45;
  font-weight: 650;
  margin: 9px 0 0;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  overflow-wrap: anywhere;
}
.task-heading :deep(.task-status) { margin-top: 10px; gap: 6px 12px; color: #147858; }
.task-heading :deep(.task-status.active) { color: var(--semora-green); }
.task-heading :deep(.task-status.failed) { color: #b73f45; }
.task-heading :deep(.task-status.waiting),.task-heading :deep(.task-status.reconnecting) { color: #995f0c; }
.task-heading :deep(.status-heading) {
  gap: 3px;
  background: color-mix(in srgb, currentColor 7%, #fff);
  padding: 2px 9px 2px 6px;
  line-height: 20px;
  border-radius: 7px;
}
.task-heading :deep(.status-meta) { font-size: 12px; line-height: 1.6; }
.task-heading :deep(.status-meta > span:first-child) { border: 0; padding-left: 0; }
.task-header-actions { display: flex; align-items: center; gap: 6px; }
.record-button,.inline-record {
  display: inline-flex; align-items: center; gap: 6px; border: 0; cursor: pointer; font-size: 13px;
  background: transparent; color: var(--semora-green); padding: 0;
}
.record-button {
  padding: 9px 13px; border: 1px solid #d8e1ef; border-radius: 9px; background: white;
  color: #344968; font-weight: 550; transition: border-color .15s, color .15s;
}
.record-button svg { font-size: 17px; color: var(--semora-green); }
.record-button:hover { color: var(--semora-green); border-color: #91afeb; }
.inline-record:hover { text-decoration: underline; }
:where(button,summary):focus-visible { outline: 2px solid var(--semora-green); outline-offset: 3px; }
.detail-section {
  margin-top: 16px;
  padding: 20px 23px;
  background: white;
  border: 1px solid var(--semora-line);
  border-radius: 14px;
  box-shadow: 0 3px 10px rgba(18, 44, 89, .023);
  overflow-wrap: anywhere;
}
h2 { margin: 0; font-size: 16px; font-weight: 620; line-height: 1.6; }
p { margin: 6px 0 0; color: var(--semora-muted); font-size: 13px; line-height: 1.8; }
.running-section,.failure-section,.sql-only { display: flex; gap: 13px; align-items: flex-start; }
.stage-summary { flex: 1; min-width: 0; }
.stage-summary ol { display: flex; margin: 16px 0 12px; padding: 0; list-style: none; gap: 6px; }
.stage-summary li { flex: 1; color: var(--semora-muted); font-size: 12px; }
.stage-summary li::before { content: ''; display: block; height: 4px; border-radius: 4px; margin-bottom: 7px; background: var(--semora-line); }
.stage-summary li[aria-current] { color: var(--semora-green); font-weight: 600; }
.stage-summary li[aria-current]::before { background: currentColor; }
@container (max-width: 430px) {
  .stage-summary li { max-width: 4em; line-height: 1.6; }
}
.running-mark {
  flex: none; width: 18px; height: 18px; margin-top: 4px;
  border-radius: 50%; border: 2px solid #d8e4ff; border-top-color: var(--semora-green);
  animation: progress 1s linear infinite;
}
@keyframes progress { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .running-mark { animation: none; } }
.sql-icon { color: var(--semora-green); font-size: 24px; }
.sql-only button { margin-top: 14px; }
.failure-section:not(.cancelled) { border-color: #f4d6d9; }
.failure-symbol {
  display: grid; place-items: center; flex: none; width: 26px; height: 26px;
  color: #bd414b; background: #fff0f0; border-radius: 50%; font-weight: 650;
}
.cancelled .failure-symbol { color: var(--semora-muted); background: var(--semora-page); }
.failure-content { min-width: 0; flex: 1; }
.failed-sql { margin-top: 14px; padding: 12px; background: var(--semora-page); border-radius: 8px; font-size: 13px; }
.failed-sql pre { white-space: pre-wrap; font-size: 12px; line-height: 1.7; margin: 10px 0 0; max-height: 170px; overflow: auto; }
.failure-actions { display: flex; flex-wrap: wrap; gap: 20px; align-items: center; margin-top: 16px; }

.requirements { padding-block: 0; }
summary { display: flex; align-items: center; gap: 8px; list-style: none; cursor: pointer; }
summary::-webkit-details-marker { display: none; }
.requirements > summary { padding: 18px 0; font-size: 15px; font-weight: 600; }
.requirements > summary > svg { color: var(--semora-green); font-size: 19px; }
.requirements > summary > .chevron { color: var(--semora-muted); margin-left: auto; }
details[open] > summary > .chevron { transform: rotate(90deg); }
.basis-state { font-size: 12px; color: #147858; font-weight: 500; background: #edf8f3; padding: 2px 8px; border-radius: 5px; }
.request-section,.understanding-section { display: grid; grid-template-columns: 110px minmax(0, 1fr); padding-bottom: 16px; }
.request-section { padding-top: 16px; border-top: 1px solid var(--semora-line); }
.requirements h2 { font-size: 13px; color: var(--semora-muted); font-weight: 500; line-height: 25px; }
.requirements p { white-space: pre-wrap; margin: 0; }
.request-copy,.basis-copy { font-size: 14px; color: #314561; }
.statistics-rules { grid-column: 2; margin-top: 10px; color: var(--semora-muted); font-size: 13px; }
.statistics-rules summary { width: fit-content; gap: 4px; color: var(--semora-green); }
.statistics-rules ul { margin: 10px 0 0; padding-left: 20px; line-height: 1.9; }
.statistics-rules li { padding: 2px 0; white-space: pre-wrap; }
.section-heading,.clarification-footer { display: flex; align-items: center; justify-content: space-between; gap: 14px; }
.section-heading span { color: var(--semora-green); font-size: 13px; white-space: nowrap; }
.business-question { padding: 18px 0; border-bottom: 1px solid var(--semora-line); }
.business-question h3 { display: flex; gap: 10px; margin: 0; font-size: 15px; font-weight: 600; line-height: 1.6; }
.business-question h3 span {
  flex: none; display: grid; place-items: center; width: 23px; height: 23px;
  font-size: 13px; color: var(--semora-green); background: var(--semora-green-soft); border-radius: 7px;
}
.business-options { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 10px; margin-top: 12px; }
.business-options button {
  display: flex; align-items: flex-start; gap: 10px; text-align: left;
  border: 1px solid var(--semora-line); background: white; border-radius: 9px;
  padding: 12px 14px; color: var(--semora-ink); cursor: pointer; transition: background .15s, border-color .15s;
}
.business-options button:not(:disabled):hover { border-color: #91afeb; }
.business-options button[aria-pressed=true] { border-color: var(--semora-green); background: #f2f6ff; }
.choice-marker { width: 15px; height: 15px; margin-top: 4px; border: 1px solid #b9c7da; border-radius: 50%; flex: none; }
.business-options button[aria-pressed=true] .choice-marker { border: 4px solid var(--semora-green); background: white; }
.business-options strong,.business-options small { display: block; line-height: 1.7; }
.business-options strong { font-size: 14px; font-weight: 500; }
.business-options small { font-size: 12px; color: var(--semora-muted); margin-top: 3px; }
.business-options button:disabled { opacity: .65; cursor: default; }
.business-question textarea {
  display: block; width: 100%; resize: vertical; min-height: 64px; border: 1px solid var(--semora-line);
  background: white; border-radius: 8px; padding: 10px 12px; margin-top: 10px; font-size: 14px; line-height: 1.7;
}
.business-question textarea:focus { outline: 2px solid var(--semora-green-soft); border-color: var(--semora-green); }
.clarification-footer { padding-top: 16px; flex-wrap: wrap; }
.clarification-footer p { margin: 0; flex: 1 1 auto; }
.configuration-notice { margin-top: 14px; padding: 16px 18px; background: #fff9ef; border-radius: 10px; font-size: 14px; }
.configuration-notice p { color: #72511b; }
.configuration-notice button { margin-top: 12px; }

@container (max-width: 670px) {
  .task-content { padding: 16px 12px 24px; }
  .task-header-actions { flex-direction: column; gap: 8px; }
  .detail-section { padding-inline: 16px; margin-top: 12px; }
  .business-options { grid-template-columns: 1fr; }
  .request-section,.understanding-section { grid-template-columns: 1fr; gap: 4px; }
  .statistics-rules { grid-column: 1; }
}
@container (max-width: 460px) {
  .record-button span { display: none; }
  .task-header { gap: 6px; }
  .task-content { scrollbar-gutter: auto; }
}
</style>
