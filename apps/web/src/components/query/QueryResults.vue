<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChartLineIcon, TableIcon, SearchErrorIcon } from 'tdesign-icons-vue-next'
import type { QueryRun } from '../../api'
import { displayValue } from '../../analysisTimeline'
import QueryTrend from './QueryTrend.vue'

const props = defineProps<{
  result: NonNullable<QueryRun['result']>
  labels: Record<string, string>
  explanation: string
}>()
defineEmits<{ review: [] }>()
const headings = computed(() => props.result.columns.map((name, i) => props.labels[name] || `结果 ${i + 1}`))
const showTrend = ref(false)
const resultPage = ref(1)
const resultPageSize = ref(10)
const resultTable = ref<HTMLDivElement | null>(null)
const previewRows = computed(() => props.result.rows.slice(0, 1000))
const resultPageCount = computed(() => Math.max(1, Math.ceil(previewRows.value.length / resultPageSize.value)))
const pageRows = computed(() => previewRows.value.slice((resultPage.value - 1) * resultPageSize.value, resultPage.value * resultPageSize.value))
const previewStart = computed(() => previewRows.value.length ? (resultPage.value - 1) * resultPageSize.value + 1 : 0)
const previewEnd = computed(() => Math.min(resultPage.value * resultPageSize.value, previewRows.value.length))
watch(() => previewRows.value.length, () => { resultPage.value = Math.min(resultPage.value, resultPageCount.value) })
watch([resultPage, resultPageSize], () => { if (resultTable.value) resultTable.value.scrollTop = 0 })
function changeResultPage(current: number) { resultPage.value = Math.max(1, Math.min(current, resultPageCount.value)) }
function changeResultPageSize(event: Event) {
  const size = Number((event.target as HTMLSelectElement).value)
  if (![10, 20, 50].includes(size)) return
  resultPageSize.value = size
  resultPage.value = 1
}

function isNumeric(value: unknown) {
  if (typeof value === 'number') return Number.isFinite(value)
  return typeof value === 'string' && /^-?(0|[1-9]\d*)(\.\d+)?$/.test(value) && Number.isFinite(Number(value))
}
const metrics = computed(() => {
  const { rows, columns, row_count, truncated } = props.result
  return !truncated && row_count === 1 && rows.length === 1 && columns.length > 0 &&
    columns.length <= 4 && rows[0].length === columns.length && rows[0].every(isNumeric)
})

// Only offer a chart for an unambiguous, complete time series. Keep table order intact.
function dateStamp(raw: unknown, dateLabel: boolean) {
  if (typeof raw !== 'number' && typeof raw !== 'string') return NaN
  const text = String(raw)
  if (!dateLabel && !/^\d{4}-\d{2}-\d{2}$/.test(text)) return NaN
  const match = /^(\d{4})(?:(-?)(\d{2})(?:\2(\d{2}))?)?$/.exec(text)
  if (!match) return NaN
  const year = Number(match[1]), month = Number(match[3] || 1), day = Number(match[4] || 1)
  const date = new Date(Date.UTC(year, month - 1, day))
  return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day
    ? date.getTime() : NaN
}
const trend = computed(() => {
  const { columns, rows, row_count, truncated } = props.result
  if (columns.length !== 2 || rows.length < 3 || rows.length > 365 || truncated || rows.length !== row_count) return
  const dateColumns = columns.map((name, i) => {
    const dateLabel = /日期|时间|月份|年度|年份|年月|(^|[_\s])(date|dt|period|day|month|year)($|[_\s])/i.test(name + ' ' + headings.value[i])
    return rows.map(row => dateStamp(row[i], dateLabel))
  })
  const valid = dateColumns.map(values => values.every(Number.isFinite))
  if (valid[0] === valid[1]) return
  const x = valid[0] ? 0 : 1
  const y = 1 - x
  if (new Set(dateColumns[x]).size !== rows.length || !rows.every(row => isNumeric(row[y]))) return
  const points = rows.map((row, i) => ({
    time: dateColumns[x][i], date: String(row[x]), value: Number(row[y]), text: String(row[y]),
  })).sort((a, b) => a.time - b.time)
  return { points, label: headings.value[y] }
})
</script>

<template>
  <section class="query-results">
    <div class="result-heading">
      <h2>查询结果</h2>
      <span v-if="result.row_count && !metrics" class="row-count">
        {{ result.row_count.toLocaleString() }} 条<span v-if="result.rows.length > 1000"> · 预览前 1,000 条</span>
      </span>
      <div v-if="trend" role="group" aria-label="结果视图" class="view-switch">
        <button :aria-pressed="!showTrend" @click="showTrend = false"><TableIcon aria-hidden="true"/>表格</button>
        <button :aria-pressed="showTrend" @click="showTrend = true"><ChartLineIcon aria-hidden="true"/>趋势</button>
      </div>
    </div>
    <p v-if="result.truncated" class="result-limit">结果已达到本次返回上限，可能还有符合条件的记录。可在执行记录中查看查询限制。</p>
    <div v-if="!result.row_count" class="empty-result">
      <SearchErrorIcon aria-hidden="true"/>
      <p>{{ explanation || '没有符合条件的记录' }}</p>
      <button @click="$emit('review')">核对需求与口径</button>
    </div>
    <dl v-else-if="metrics" class="metrics" :class="{ single: headings.length === 1 }" :style="{ '--count': headings.length }">
      <div v-for="(heading, index) in headings" :key="index">
        <dt>{{ heading }}</dt>
        <dd>{{ displayValue(result.rows[0][index]) }}</dd>
      </div>
    </dl>
    <QueryTrend v-else-if="trend && showTrend" :points="trend.points" :label="trend.label"/>
    <template v-else>
      <div ref="resultTable" class="result-table" :class="{ compact: pageRows.length <= 10 }" tabindex="0" role="region" aria-label="查询结果明细">
        <table>
          <thead><tr><th v-for="(heading, index) in headings" :key="index" scope="col">{{ heading }}</th></tr></thead>
          <tbody>
            <tr v-for="(row, index) in pageRows" :key="`${resultPage}-${index}`">
              <td v-for="(cell, ci) in row" :key="ci">{{ displayValue(cell) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav v-if="previewRows.length > 10" class="result-pagination" aria-label="查询结果分页">
        <div class="result-pagination-info">
          <span aria-live="polite">第 {{ previewStart }}–{{ previewEnd }} 条 / 共 {{ previewRows.length.toLocaleString() }} 条</span>
          <label>每页
            <select :value="resultPageSize" aria-label="每页显示行数" @change="changeResultPageSize">
              <option v-for="size in [10, 20, 50]" :key="size" :value="size">{{ size }} 行</option>
            </select>
          </label>
        </div>
        <t-pagination v-if="resultPageCount > 1" :current="resultPage" :page-size="resultPageSize"
          :total="previewRows.length" :show-page-size="false" :total-content="false" :max-page-btn="5"
          :show-first-and-last-page-btn="true" show-jumper size="small" @current-change="changeResultPage"/>
      </nav>
    </template>
    <section v-if="result.row_count && explanation" class="explanation-section">
      <h3>结果说明</h3>
      <p class="explanation-copy">{{ explanation }}</p>
    </section>
  </section>
</template>

<style scoped>
.query-results { font-size: 14px; font-variant-numeric: tabular-nums; }
.result-heading,.view-switch,.view-switch button { display: flex; gap: 10px; align-items: center; }
h2,h3,p { margin: 0; }
h2 { font-size: 16px; font-weight: 650; line-height: 1.55; }
.row-count { color: var(--semora-muted); font-size: 13px; }
.view-switch { margin-left: auto; padding: 3px; gap: 2px; border-radius: 8px; background: var(--semora-page); }
button { font-size: 13px; color: var(--semora-green); background: transparent; border: 0; cursor: pointer; }
.view-switch button { border-radius: 6px; padding: 5px 10px; gap: 4px; color: var(--semora-muted); }
.view-switch svg { font-size: 16px; }
.view-switch button:hover { color: var(--semora-green); }
.view-switch button[aria-pressed=true] { background: white; color: var(--semora-green); box-shadow: 0 1px 4px #233d741a; }
:where(button,.result-table):focus-visible { outline: 2px solid var(--semora-green); outline-offset: 3px; }
.metrics {
  display: grid; grid-template-columns: repeat(var(--count), minmax(0, 1fr));
  margin: 16px 0 0; gap: 12px;
}
.metrics > div { padding: 18px; border-radius: 11px; background: #f4f7fe; }
.metrics dt { color: #46628a; line-height: 1.6; }
.metrics dd {
  font-size: clamp(23px, 3.2cqw, 32px); font-weight: 650; margin: 6px 0 0;
  color: var(--semora-green); line-height: 1.25; letter-spacing: -.02em;
}
.metrics.single > div { background: transparent; padding: 0 0 3px; }
.metrics.single dd { font-size: clamp(34px, 5cqw, 48px); }
.result-limit { font-size: 13px; line-height: 1.7; color: #89560d; margin-top: 12px; }
.empty-result { text-align: center; color: var(--semora-muted); padding: 20px 0; }
.empty-result > svg { font-size: 32px; color: #8ca3c6; }
.empty-result p { margin: 12px 0; line-height: 1.8; white-space: pre-wrap; }
.empty-result button:hover { text-decoration: underline; }
.result-table {
  overflow: auto; margin-top: 15px; max-height: min(55vh, 520px);
  border-radius: 9px; border: 1px solid var(--semora-line); scrollbar-width: thin;
}
.result-table table { border-collapse: separate; border-spacing: 0; width: 100%; font-size: 13px; line-height: 1.6; }
.result-table th { position: sticky; top: 0; background: #f5f7fb; color: #4a6180; font-weight: 600; z-index: 1; }
.result-table th,.result-table td { padding: 10px 14px; text-align: left; white-space: nowrap; border-bottom: 1px solid var(--semora-line); }
.result-table.compact { max-height: none; }
@media (max-height: 800px) {
  .result-table.compact :is(th,td) { padding-block: 8px; }
}
.result-table tbody tr:last-child td { border-bottom: 0; }
.result-table tbody tr:hover { background: #f5f8ff; }
.result-pagination,.result-pagination-info { display: flex; align-items: center; flex-wrap: wrap; gap: 12px 16px; }
.result-pagination { justify-content: space-between; margin-top: 14px; }
.result-pagination-info { font-size: 12px; color: var(--semora-muted); }
.result-pagination-info label { display: flex; align-items: center; gap: 6px; }
.result-pagination-info select {
  padding: 4px; border: 1px solid var(--semora-line); border-radius: 6px; background: white;
  color: var(--semora-ink); font: inherit; cursor: pointer;
}
.result-pagination :deep(.t-pagination) { width: auto; flex-wrap: wrap; row-gap: 8px; }
.explanation-section { margin-top: 18px; padding-top: 16px; border-top: 1px solid var(--semora-line); }
h3 { font-size: 14px; font-weight: 600; }
.explanation-copy { white-space: pre-wrap; line-height: 1.85; margin-top: 6px; color: #3e5473; }
@container (max-width: 800px) {
  .metrics:not(.single) { grid-template-columns: repeat(2,minmax(0,1fr)); }
}
@container (max-width: 470px) {
  .result-heading { flex-wrap: wrap; }
  .view-switch button { padding: 4px 6px; }
  .metrics:not(.single) { grid-template-columns: 1fr; }
}
</style>
