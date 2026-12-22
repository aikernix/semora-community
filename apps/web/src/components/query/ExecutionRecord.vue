<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { QueryRun, QueryConfigurationGap } from '../../api'
import { HistoryIcon, CodeIcon, BookOpenIcon } from 'tdesign-icons-vue-next'
import RecordSql from './RecordSql.vue'
import { analysisOutcomes } from '../../analysisTimeline'
import { sqlFailure } from '../../queryPresentation'

const tabs = [
  { key: 'process', label: '执行过程', icon: HistoryIcon },
  { key: 'sql', label: '查询语句', icon: CodeIcon },
  { key: 'sources', label: '资料与口径', icon: BookOpenIcon },
] as const
type Tab = typeof tabs[number]['key']
const props = defineProps<{
  visible: boolean; run: QueryRun; gaps: QueryConfigurationGap[]
  initialTab?: Tab; formatText?: (value:string)=>string
}>()
const emit = defineEmits<{ 'update:visible': [value: boolean] }>()
const tab = ref<Tab>(props.initialTab || 'process')
watch([() => props.run.id, () => props.visible], () => {
  if (props.visible) tab.value = props.initialTab || 'process'
})
const phases = computed(() => props.run.events.filter((e, i, events) => i === 0 || e.status !== events[i - 1].status))
const phaseNames: Record<string, string> = {
  received: '已接收', retrieving: '检索资料', understanding: '理解需求', aligning: '整理口径',
  clarifying: '等待确认', aligned: '口径已确定', planning: '制定方案', compiling: '编译语句',
  gating: '执行检查', reviewing: '复核方案', awaiting_approval: '等待审批',
  executing: '执行查询', explaining: '整理结果', completed: '已完成', failed: '未完成',
}
const readable=(value:string)=>props.formatText?.(value)||value
const outcomes = computed(() => analysisOutcomes(props.run.events || []).map(item=>({...item,
  summary:readable(item.summary),details:item.details.map(readable)})))
const sqlSteps = computed<Array<{ name: string; purpose: string; sql: string; artifact: any; inputs: any[]; parameters?: Record<string, unknown> }>>(() => {
  const steps = props.run.plan?.sql_program?.steps
  if (steps?.length) return steps.map((step: any) => ({ ...step, artifact: props.run.source_artifacts?.[step.name] || (steps.length === 1 ? props.run.sql : null) }))
  return props.run.sql ? [{ name: 'query', purpose: '本次查询', sql: props.run.sql.semantic_sql, artifact: props.run.sql, inputs: [] }] : []
})
const evidence = computed(() => [...new Map((props.run.evidence || []).map((e: any) => [JSON.stringify([e.knowledge_base_id, e.document_id, e.chunk_id, e.revision, e.locator]), e])).values()])
const labels = computed(() => props.run.plan?.sql_program?.steps?.at(-1)?.output_labels || {})
const failure = computed(() => sqlFailure(props.run))
function stepStatus(name: string, artifact: any) {
  if (failure.value && props.run.plan?.sql_program?.steps?.[failure.value.step_index - 1]?.name === name) return `执行失败 · ${failure.value.message}`
  const event = [...props.run.events].reverse().find(e => ['source.step.completed', 'source.step.skipped'].includes(e.event) && e.data.step === name)
  if (event) return event.event === 'source.step.skipped' ? '已跳过 · 前置集合为空' : `已执行 · 返回 ${event.data.row_count ?? 0} 条`
  if (props.run.result && sqlSteps.value.at(-1)?.name === name) return `已执行 · 返回 ${props.run.result.row_count} 条`
  return artifact?.compilation?.validation?.state === 'validated' ? '数据库校验通过 · 待执行' : '尚未完成数据库校验'
}
</script>

<template>
  <t-drawer :visible="visible" header="执行记录" :footer="false" size="min(740px, 96vw)"
            :close-on-overlay-click="true" :close-btn="true" :close-on-esc-keydown="true"
            @close="emit('update:visible', false)">
    <div class="record-shell">
      <div class="record-context">
        <span>本次查询</span>
        <span v-if="run.question" :title="run.question">{{ run.question }}</span>
      </div>
      <nav class="record-tabs" aria-label="执行记录内容">
        <button v-for="item in tabs" :key="item.key" type="button" :aria-pressed="tab === item.key"
                :class="{ selected: tab === item.key }" @click="tab = item.key">
          <component :is="item.icon" aria-hidden="true" />{{ item.label }}
        </button>
      </nav>
      <section :key="tab" class="record-pane" tabindex="0">
        <template v-if="tab === 'process'">
          <article v-for="(gap, index) in gaps" :key="index" class="record-error">
            <strong>{{ readable(gap.summary) }}</strong>
            <p>{{ readable(gap.resolution) }}</p>
            <small>表：{{ gap.objects.map(readable).join('、') }} · 字段：{{ gap.field_refs.map(readable).join('、') }}</small>
          </article>
          <div v-if="run.error" class="record-error">
            <strong>本次未完成原因</strong>
            <p>{{ readable(run.error) }}</p>
          </div>
          <ol v-if="outcomes.length" class="record-timeline">
            <li v-for="item in outcomes" :key="item.key">
              <div class="event-title">
                <strong>{{ item.title }}</strong>
                <time :datetime="item.created_at">{{ new Date(item.created_at).toLocaleTimeString() }}</time>
              </div>
              <p>{{ item.summary }}</p>
              <details v-if="item.details.length">
                <summary>查看依据</summary>
                <ul><li v-for="(detail, index) in item.details" :key="index">{{ detail }}</li></ul>
              </details>
            </li>
          </ol>
          <p v-else class="record-empty">尚未形成新的执行产出。</p>
          <details class="record-secondary">
            <summary>阶段与时间</summary>
            <ol>
              <li v-for="(event, index) in phases" :key="index">
                <time :datetime="event.created_at">{{ new Date(event.created_at).toLocaleString() }}</time>
                · <span :title="event.status">{{ phaseNames[event.status] || event.status }}</span>
              </li>
            </ol>
          </details>
          <details v-if="run.delivery?.warnings?.length" class="record-secondary" open>
            <summary>本次需留意的事项</summary>
            <ul><li v-for="(warning, index) in run.delivery.warnings" :key="index">{{ warning }}</li></ul>
          </details>
        </template>
        <template v-else-if="tab === 'sql'">
          <p v-if="!sqlSteps.length" class="record-empty">当前还没有生成查询语句。</p>
          <article v-for="(step, index) in sqlSteps" :key="step.name" class="sql-step">
            <header class="sql-step-head">
              <span class="step-index">{{ index + 1 }}</span>
              <strong>{{ step.purpose }}</strong>
            </header>
            <div class="sql-meta">
              <span>{{ stepStatus(step.name, step.artifact) }}</span>
              <span v-if="step.artifact?.data_source_id">数据源：{{ step.artifact.compilation?.data_source_label || step.artifact.data_source_id }}</span>
            </div>
            <RecordSql :sql="step.artifact?.physical_sql || step.sql || ''" :dialect="step.artifact?.dialect" />
            <details>
              <summary>参数与步骤依赖</summary>
              <p v-if="!step.artifact">以下为生成草案，尚未编译为目标数据库语句。</p>
              <pre class="parameters">{{ JSON.stringify(step.artifact?.parameters || step.parameters || {}, null, 2) }}</pre>
              <p v-for="(binding, bi) in step.inputs || []" :key="bi">
                {{ binding.source_step }} → {{ binding.parameter }} · {{ (binding.source_columns || []).join('、') }}
              </p>
            </details>
          </article>
          <details v-if="run.result" class="record-secondary">
            <summary>结果列映射</summary>
            <ul>
              <li v-for="(column, index) in run.result.columns" :key="column">
                {{ labels[column] || `结果 ${index + 1}` }}：<code>{{ column }}</code>
              </li>
            </ul>
          </details>
        </template>
        <template v-else>
          <article v-if="run.requirement || run.requirement_draft" class="source-item basis">
            <h3>本次统计口径</h3>
            <p>{{ run.requirement?.summary || run.requirement_draft?.summary }}</p>
            <ul v-if="run.plan?.assumptions?.length"><li v-for="assumption in run.plan.assumptions" :key="assumption">{{ assumption }}</li></ul>
          </article>
          <article v-for="round in run.alignment_rounds || []" :key="round.key" class="source-item">
            <h3>您补充的口径</h3>
            <p v-for="(answer, index) in round.answers" :key="index">{{ answer.label }}</p>
          </article>
          <h3 v-if="evidence.length" class="sources-heading">引用的业务资料 <span>{{ evidence.length }}</span></h3>
          <article v-for="(item, index) in evidence" :key="index" class="source-item">
            <h3>{{ item.title || '业务资料' }}</h3>
            <small>{{ [item.locator, item.revision].filter(Boolean).join(' · ') }}</small>
            <p>{{ item.summary }}</p>
          </article>
          <p v-if="!evidence.length" class="record-empty">本次没有引用知识库资料。</p>
          <details v-if="run.plan" class="record-secondary">
            <summary>查看查询计划</summary>
            <p>{{ run.plan.intent }}</p>
            <ol><li v-for="step in run.plan.sql_program?.steps || []" :key="step.name">{{ step.purpose }}</li></ol>
          </details>
        </template>
      </section>
    </div>
  </t-drawer>
</template>

<style scoped>
.record-shell {
  --record-primary: var(--semora-green, #235de8);
  --record-line: #e4eaf3;
  display: flex;
  flex-direction: column;
  height: 100%;
  color: #162844;
  font-size: 14px;
}
.record-context { display: flex; align-items: center; gap: 12px; padding: 11px 14px; border-radius: 10px; background: #f4f7fc; font-size: 13px }
.record-context span:first-child { color: #60718a; flex: none }
.record-context span:last-child { overflow: hidden; white-space: nowrap; text-overflow: ellipsis }
.record-tabs { display: flex; gap: 26px; margin-top: 9px; border-bottom: 1px solid var(--record-line) }
.record-tabs button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: #556883;
  padding: 13px 0;
  cursor: pointer;
}
.record-tabs svg { font-size: 17px }
.record-tabs button:hover, .record-tabs button.selected { color: var(--record-primary) }
.record-tabs button.selected { font-weight: 600; border-bottom-color: currentColor }
.record-pane { flex: 1; min-height: 0; padding: 22px 4px 16px; overflow: auto; line-height: 1.75; overflow-wrap: anywhere }
.record-pane:focus-visible { outline: 2px solid #b5ccfb; outline-offset: -2px }
.record-pane p { margin: 4px 0; color: #465a74; white-space: pre-wrap }
.record-pane h3, .record-pane strong { color: #162844; font-weight: 600; font-size: 14px; margin: 0 }
.record-pane time, .record-pane small { color: #687b94; font-size: 12px; font-variant-numeric: tabular-nums }
.record-pane details { margin-top: 8px; font-size: 13px }
.record-pane summary { color: var(--record-primary); cursor: pointer; width: fit-content }
.record-pane summary:hover { text-decoration: underline }
.record-pane ul, .record-secondary ol { color: #465a74; padding-left: 19px; margin: 6px 0 0 }
.record-pane .record-secondary { border-top: 1px solid var(--record-line); padding: 15px 0; margin: 0 }
.record-error, .record-empty, .source-item { padding: 15px 18px; margin: 0 0 16px; border-radius: 12px; border: 1px solid var(--record-line) }
.record-error { background: #fff6f5; border-color: #fbd9d8 }
.record-error strong { color: #b03137 }
.record-pane .record-empty { background: #f7f9fd; color: #687b94; text-align: center; margin: 0 0 18px }
.record-timeline { padding: 0; margin: 0 0 0 7px; list-style: none }
.record-timeline > li { position: relative; padding: 0 0 22px 22px }
.record-timeline > li:not(:last-child)::before {
  content: '';
  position: absolute;
  left: 0;
  top: 12px;
  bottom: -12px;
  width: 1px;
  background: #dce6fa;
}
.record-timeline > li::after {
  content: '';
  position: absolute;
  width: 8px;
  height: 8px;
  top: 8px;
  left: -4px;
  background: var(--record-primary);
  box-shadow: 0 0 0 4px #edf3ff;
  border-radius: 50%;
}
.event-title { display: flex; align-items: baseline; justify-content: space-between; gap: 10px }
.event-title time { flex-shrink: 0 }
.parameters { padding: 12px 14px; border-radius: 8px; background: #f3f6fb; margin: 8px 0; white-space: pre-wrap }
.sql-step { margin-bottom: 22px }
.sql-step + .sql-step { padding-top: 21px; border-top: 1px solid var(--record-line) }
.sql-step-head { display: flex; align-items: baseline; gap: 10px }
.step-index { flex: none; border-radius: 7px; background: #eaf0ff; color: var(--record-primary); min-width: 24px; text-align: center; font-weight: 600 }
.sql-meta { display: flex; flex-wrap: wrap; gap: 4px 18px; color: #62758d; margin: 7px 0 0 34px; font-size: 13px }
.source-item.basis { background: #f4f7ff; border-color: #e0e9ff }
.source-item small { display: block; margin: 4px 0 8px }
.sources-heading { padding: 7px 0 12px }
.sources-heading span { margin-left: 4px; color: #667a99; font-weight: 500 }
@media (max-width: 500px) {
  .record-tabs { gap: 0; justify-content: space-between }
  .record-tabs svg { display: none }
  .record-tabs button { font-size: 13px }
  .sql-meta { margin-left: 0 }
}
</style>
