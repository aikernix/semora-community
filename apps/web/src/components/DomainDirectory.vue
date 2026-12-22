<script setup lang="ts">
import { computed, onActivated, ref, watch } from 'vue'
import { ChevronRightIcon, DeleteIcon, EditIcon, LayersIcon, SearchIcon } from 'tdesign-icons-vue-next'

interface DomainItem {
  key: string
  name: string
  group: string
  configured: boolean
  meta?: string
}

const props = defineProps<{
  items: DomainItem[]
  disabled: boolean
  canRename: boolean
  canDelete: boolean
}>()
const emit = defineEmits<{
  select: [domain: string]
  rename: [domain: string]
  delete: [domain: string]
}>()
const search = ref('')
const filter = ref('')
const list = ref<HTMLElement>()
const matches = computed(() => {
  const query = search.value.toLowerCase().trim()
  return query
    ? props.items.filter(item => [item.name, item.key].some(text => text.toLowerCase().includes(query)))
    : props.items
})
const filters = computed(() => {
  const total = matches.value.length
  const configured = matches.value.filter(item => item.configured).length
  return [
    { key: '', label: '全部业务域', count: total },
    { key: '已配置', label: '已配置', count: configured },
    { key: '待配置', label: '待配置', count: total - configured },
  ]
})
const rows = computed(() => filter.value
  ? matches.value.filter(item => item.group === filter.value)
  : matches.value)

let offset = 0
let lastRow: HTMLButtonElement | null = null
function enter(key: string, event: MouseEvent) {
  offset = list.value?.scrollTop || 0
  lastRow = event.currentTarget as HTMLButtonElement
  emit('select', key)
}
onActivated(() => {
  if (list.value) list.value.scrollTop = offset
  lastRow?.focus({ preventScroll: true })
  lastRow = null
})
watch([search, filter], () => list.value?.scrollTo(0, 0))
</script>

<template>
  <section class="domain-directory studio-panel" :class="{ deletable: canDelete }" aria-label="业务域列表">
    <header class="domain-toolbar">
      <div class="studio-tabs" role="group" aria-label="业务域筛选">
        <button v-for="option in filters" :key="option.key" type="button" :aria-pressed="filter===option.key"
                @click="filter=option.key">
          {{ option.label }} <span>{{ option.count }}</span>
        </button>
      </div>
      <t-input v-model="search" clearable aria-label="搜索业务域" placeholder="搜索业务域名称或标识">
        <template #prefix-icon><SearchIcon aria-hidden="true" /></template>
      </t-input>
    </header>
    <div class="domain-list" ref="list">
      <div class="domain-columns" aria-hidden="true">
        <span>业务域名称</span><span>配置状态</span><span>最近更新</span><span class="action-title">操作</span>
      </div>
      <div v-for="row in rows" :key="row.key" class="domain-row">
        <div class="domain-identity">
          <span class="domain-symbol"><LayersIcon aria-hidden="true" /></span>
          <div class="identity-label">
            <div class="domain-name">
              <button type="button" class="domain-open" :disabled="disabled" :aria-label="'进入工作区，' + row.name"
                      @click="enter(row.key, $event)">
                <strong class="entry-name" :title="row.name">{{ row.name }}</strong>
              </button>
              <button v-if="canRename" type="button" class="domain-rename" :disabled="disabled"
                      aria-label="修改业务域名称" title="修改业务域名称" aria-haspopup="dialog"
                      @click="emit('rename', row.key)">
                <EditIcon aria-hidden="true" />
              </button>
            </div>
            <small :title="row.key">{{ row.key }}</small>
          </div>
        </div>
        <span class="entry-status" :class="row.configured ? 'success' : 'muted'">{{ row.group }}</span>
        <span class="updated">{{ row.meta || '—' }}</span>
        <div class="domain-actions">
          <span class="enter" aria-hidden="true"><span>进入工作区</span><ChevronRightIcon /></span>
          <button v-if="canDelete" type="button" class="domain-delete" :disabled="disabled"
                  aria-label="删除业务域" title="删除业务域" aria-haspopup="dialog"
                  @click="emit('delete', row.key)">
            <DeleteIcon size="18px" aria-hidden="true" />
          </button>
        </div>
      </div>
      <div v-if="!rows.length" class="directory-empty" role="status">
        没有匹配的业务域
        <t-button variant="text" theme="primary" @click="filter=''; search=''">清除筛选</t-button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.domain-directory {
  --gutter: clamp(16px, 2cqw, 26px);
  --columns: minmax(0, 2fr) minmax(110px, .8fr) minmax(165px, 1fr) var(--actions-width);
  --actions-width: 100px;
}
.domain-directory.deletable { --actions-width: 158px; }
.domain-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-right: var(--gutter);
  border-bottom: 1px solid var(--semora-line);
}
.domain-toolbar .studio-tabs { padding: 0 var(--gutter); box-shadow: none; }
.domain-toolbar .studio-tabs button { min-height: 65px; }
.domain-toolbar :deep(.t-input__wrap) { width: min(30%, 310px); min-width: 0; }
.domain-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  overflow-anchor: none;
  scroll-padding-top: 42px;
  scrollbar-width: thin;
  scrollbar-color: #bdcce1 transparent;
}
.domain-columns, .domain-row {
  display: grid;
  grid-template-columns: var(--columns);
  align-items: center;
  gap: 16px;
  width: 100%;
  padding-inline: var(--gutter);
}
.domain-columns {
  position: sticky;
  top: 0;
  z-index: 1;
  min-height: 42px;
  background: #f5f8fc;
  color: #546986;
  font-size: 13px;
  font-weight: 550;
}
.action-title { justify-self: end; }
.domain-row {
  position: relative;
  min-height: 72px;
  padding-block: 12px;
  border-bottom: 1px solid #eaf0f7;
  color: var(--semora-ink);
}
.domain-row button {
  padding: 0;
  border: 0;
  background: transparent;
  font: inherit;
  color: inherit;
  cursor: pointer;
}
.domain-row button:disabled { cursor: wait; }
.domain-row:is(:hover, :has(:focus-visible)) { background: #f6f9ff; }
.domain-row:is(:hover, :has(:focus-visible)) :is(.entry-name, .enter) { color: var(--semora-green); }
.domain-identity, .domain-symbol, .domain-name, .domain-actions, .enter { display: flex; align-items: center; }
.domain-identity { gap: 13px; min-width: 0; }
.domain-symbol {
  flex: none;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 10px;
  background: #ebf2ff;
  color: var(--semora-green);
  font-size: 20px;
}
.identity-label { min-width: 0; line-height: 1.5; }
.identity-label small, .entry-name { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.identity-label small { margin-top: 2px; font-size: 12px; color: var(--semora-muted); }
.entry-name { font-weight: 610; font-size: 15px; }
.domain-open { min-width: 0; text-align: left; }
/* 扩大名称按钮的点击区，铅笔和删除按钮独立响应。 */
.domain-open::after { content: ''; position: absolute; inset: 0; }
.domain-row .domain-rename, .domain-row .domain-delete {
  position: relative;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 6px;
}
.domain-row .domain-rename {
  width: 28px;
  height: 28px;
  margin: -3px 0 -3px 4px;
  font-size: 16px;
  color: #526988;
  opacity: 0;
  pointer-events: none;
  transition: opacity .12s ease;
}
.domain-row:is(:hover, :has(:focus-visible)) .domain-rename { opacity: 1; pointer-events: auto; }
.domain-row .domain-rename:is(:hover, :focus-visible) { color: var(--semora-green); background: #e5edff; }
.domain-actions { justify-self: end; gap: 12px; }
.domain-row .domain-delete {
  min-width: 46px;
  min-height: 32px;
  margin-right: -10px;
  color: #b5394a;
  font-size: 13px;
}
.domain-row .domain-delete:is(:hover, :focus-visible) { color: #ad2034; background: #ffeaee; }
@media (hover: none) {
  .domain-row .domain-rename { opacity: 1; pointer-events: auto; width: 34px; height: 34px; }
  .domain-row .domain-delete { min-height: 38px; }
}
.updated { font-size: 13px; color: var(--semora-muted); font-variant-numeric: tabular-nums; }
.enter { color: #617594; gap: 6px; font-size: 13px; white-space: nowrap; }
.enter svg { font-size: 16px; }
@container directory (max-width: 780px) {
  .domain-directory { --columns: minmax(0,1fr) 84px 146px 40px; }
  .enter span, .deletable .enter { display: none; }
  .domain-toolbar .studio-tabs { gap: 14px; padding-right: 0; }
}
@container directory (max-width: 620px) {
  .domain-toolbar { flex-direction: column-reverse; align-items: stretch; padding: 14px var(--gutter) 0; gap: 3px; }
  .domain-toolbar :deep(.t-input__wrap) { width: 100%; }
  .domain-toolbar .studio-tabs { gap: 14px; padding: 0; }
  .domain-toolbar .studio-tabs button { gap: 4px; min-height: 46px; font-size: 13px; }
  .domain-columns { display: none; }
  .domain-list { scroll-padding-top: 0; }
  .domain-row { grid-template-columns: minmax(0,1fr) auto 40px; gap: 4px 8px; }
  .entry-status { justify-self: end; }
  .updated { grid-column: 1 / 3; grid-row: 2; padding-left: 47px; font-size: 12px; }
  .updated::before { content: '最近更新 '; }
  .domain-actions { grid-column: 3; grid-row: 1 / 3; }
  .domain-identity { gap: 9px; }
  .identity-label small { display: none; }
  .entry-name { white-space: normal; overflow-wrap: anywhere; }
}
</style>
