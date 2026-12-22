<script setup lang="ts">
import RowActionIcon from './RowActionIcon.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { SearchIcon, TableIcon } from 'tdesign-icons-vue-next'
import { api } from '../api'

interface SourceTable {
  id: string
  name: string
  schema?: string
  kind?: string
  description?: string
  column_count: number
  primary_keys?: { columns?: string[]; enforced?: boolean }[]
}

const props = defineProps<{
  sourceId: string
  canBrowse: boolean
  scopeMode?: 'all' | 'custom'
  selection?: Set<string>
  saving?: boolean
}>()
const emit = defineEmits<{
  toggle: [id: string, checked: boolean]
  detail: [table: SourceTable]
  error: [message: string]
}>()

const query = ref('')
const page = ref(1)
const pageSize = ref(20)
const items = ref<SourceTable[]>([])
const total = ref(0)
const loading = ref(false)
const failed = ref(false)
const viewport = ref<HTMLElement>()
const selectedCount = computed(() => items.value.filter(table => props.selection?.has(table.id)).length)
let searchTerm = ''
let request: AbortController | undefined

function primaryKey(table: SourceTable) {
  const keys = table.primary_keys
  if (!keys?.length) return '未声明主键'
  const label = keys.some(key => key.enforced === false) ? '主键声明（未验证）' : '主键'
  return label + '：' + keys.flatMap(key => key.columns || []).join(', ')
}

function togglePage(checked: boolean) {
  for (const table of items.value) emit('toggle', table.id, checked)
}

async function loadPage() {
  request?.abort()
  loading.value = false
  if (failed.value) emit('error', '')
  failed.value = false
  items.value = []
  viewport.value?.scrollTo(0, 0)
  if (!props.canBrowse || !props.sourceId) {
    total.value = 0
    return
  }
  const controller = new AbortController()
  request = controller
  loading.value = true
  try {
    const { data } = await api.get<{ items: SourceTable[]; total: number }>(
      `/datasources/${encodeURIComponent(props.sourceId)}/tables`, {
        params: { page: page.value, page_size: pageSize.value, query: searchTerm },
        signal: controller.signal,
      },
    )
    if (controller.signal.aborted) return
    items.value = data.items || []
    total.value = data.total || 0
  } catch (cause: any) {
    if (controller.signal.aborted) return
    failed.value = true
    emit('error', cause.response?.data?.detail || '无法读取数据表')
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

function refresh() {
  page.value = 1
  searchTerm = query.value.trim()
  return loadPage()
}

function paginate(next: { current: number; pageSize: number }) {
  page.value = next.pageSize === pageSize.value ? next.current : 1
  pageSize.value = next.pageSize
  void loadPage()
}

watch([() => props.sourceId, () => props.canBrowse], () => {
  query.value = ''
  total.value = 0
  void refresh()
}, { immediate: true })
onBeforeUnmount(() => request?.abort())
defineExpose({ refresh })
</script>

<template>
  <section class="source-table-list management-controls" :class="{ 'scope-list': scopeMode }" aria-label="数据表">
    <div class="drawer-toolbar">
      <t-input v-model="query" clearable :disabled="!canBrowse"
               placeholder="搜索表名、Schema 或说明" aria-label="搜索表名、Schema 或说明"
               @enter="refresh" @clear="query=''; refresh()">
        <template #prefix-icon><SearchIcon /></template>
      </t-input>
      <t-button variant="outline" :disabled="!canBrowse" @click="refresh">搜索</t-button>
      <t-checkbox v-if="scopeMode === 'custom'" :checked="!!items.length && selectedCount === items.length"
                  :indeterminate="selectedCount > 0 && selectedCount < items.length"
                  :disabled="loading || saving || !items.length" @change="togglePage($event === true)">选择本页</t-checkbox>
      <div v-if="$slots.default" class="table-tools"><slot /></div>
    </div>
    <div ref="viewport" class="data-table" role="table" aria-label="表目录" :aria-busy="loading">
      <div class="table-row table-head" role="row">
        <span role="columnheader">表名</span><span class="kind" role="columnheader">类型</span>
        <span class="description" role="columnheader">说明</span><span role="columnheader">字段数</span>
        <span role="columnheader" aria-label="操作"></span>
      </div>
      <div v-for="table in items" :key="table.id" class="table-row" role="row">
        <div class="table-identity" role="cell">
          <t-checkbox v-if="scopeMode === 'custom'" :checked="!!selection?.has(table.id)"
                      :disabled="saving" @change="emit('toggle', table.id, $event === true)">
            <strong>{{ table.name }}</strong>
          </t-checkbox>
          <template v-else><TableIcon aria-hidden="true" /><strong>{{ table.name }}</strong></template>
          <small>
            <span v-if="table.schema">{{ table.schema }} · </span>
            <span class="compact-kind">{{ table.kind || 'TABLE' }} · </span>{{ primaryKey(table) }}
          </small>
        </div>
        <span class="kind" role="cell">{{ table.kind || 'TABLE' }}</span>
        <span class="description" role="cell">{{ table.description || '—' }}</span>
        <span role="cell">{{ table.column_count }}</span>
        <span role="cell"><t-button theme="primary" variant="text" size="small" :disabled="saving"
                                   title="查看 Schema" @click="emit('detail', table)"><RowActionIcon kind="view" label="查看 Schema" /></t-button></span>
      </div>
      <div v-if="!items.length" class="table-message" role="status">
        <t-loading v-if="loading" text="正在读取数据表…" />
        <t-button v-else-if="failed" variant="text" theme="primary" @click="loadPage">重新加载数据表</t-button>
        <template v-else>{{ searchTerm ? '没有匹配的数据表' : '暂无数据表' }}</template>
      </div>
    </div>
    <t-pagination v-if="total" :current="page" :page-size="pageSize" :total="total" :disabled="loading"
                  size="small" :page-size-options="[10, 20, 50, 100]" @change="paginate" />
  </section>
</template>

<style scoped>
.source-table-list {
  --gutter: 20px;
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  container: source-tables / inline-size;
  color: var(--semora-ink);
  font-size: 13px;
}
.scope-list { --gutter: 12px; max-height: max(250px, calc(100dvh - 265px)); }
.drawer-toolbar, .table-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.drawer-toolbar { padding: 16px var(--gutter); flex: none; }
.drawer-toolbar :deep(.t-input__wrap) { min-width: 0; flex: 1 1 180px; max-width: 310px; }
.table-tools { margin-left: auto; min-width: 0; }
.data-table { flex: 1 1 auto; min-height: 108px; overflow: auto; }
.scope-list .data-table { border: 1px solid var(--semora-line); border-radius: 8px; }
.table-row {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(72px, .6fr) minmax(0, 1.6fr) .5fr 100px;
  align-items: center;
  gap: 16px;
  min-height: 66px;
  padding: 10px var(--gutter);
  border-bottom: 1px solid var(--semora-line);
  overflow-wrap: anywhere;
  line-height: 1.5;
}
.table-head {
  position: sticky;
  top: 0;
  z-index: 1;
  min-height: 38px;
  padding-block: 8px;
  background: #f5f8fd;
  font-size: 12px;
  font-weight: 600;
  color: var(--semora-muted);
}
.table-row:not(.table-head):hover { background: #f8faff; }
.table-identity { display: grid; grid-template-columns: 17px minmax(0, 1fr); gap: 2px 8px; align-items: center; }
.table-identity strong { font-weight: 650; }
.table-identity > :deep(.t-icon) { color: var(--management-blue); font-size: 16px; }
.table-identity :deep(.t-checkbox) { grid-column: 1 / -1; min-width: 0; }
.table-identity :deep(.t-checkbox__label) { min-width: 0; white-space: normal; }
.table-identity small { grid-column: 2; font-size: 12px; color: var(--semora-muted); }
.table-row > span:last-child { justify-self: end; }
.table-row :deep(.t-button) { padding-inline: 0; }
.compact-kind { display: none; }
.source-table-list :deep(.t-pagination) {
  flex: none;
  flex-wrap: wrap;
  gap: 8px;
  border-top: 1px solid var(--semora-line);
  padding: 10px var(--gutter);
}
@container source-tables (max-width: 920px) {
  .table-row { grid-template-columns: minmax(0, 2fr) minmax(0, 1.4fr) 58px 92px; }
  .kind { display: none; }
  .compact-kind { display: inline; }
}
@container source-tables (max-width: 620px) {
  .table-row { grid-template-columns: minmax(0, 1fr) 42px 84px; gap: 8px; padding-inline: 12px; }
  .description { display: none; }
  .drawer-toolbar { padding: 12px; }
  .table-tools { flex-basis: 100%; }
  .source-table-list :deep(.t-pagination) { padding-inline: 12px; }
}
</style>
