<script setup lang="ts" generic="Item extends { key:string; name:string; group?:string; keywords?:string; meta?:string }">
import { computed, ref, watch } from 'vue'
import { CheckIcon, ChevronDownIcon, SearchIcon } from 'tdesign-icons-vue-next'

const props = defineProps<{
  label: string
  items: Item[]
  groups?: string[]
  activeKey: string
  disabled?: boolean
}>()
const emit = defineEmits<{ select:[item:Item] }>()
const open = ref(false)
const search = ref('')
const group = ref('')
const options = ref<HTMLElement>()
const current = computed(() => props.items.find(item => item.key === props.activeKey))
const matches = computed(() => {
  const term = search.value.trim().toLowerCase()
  return term ? props.items.filter(item => [item.name, item.keywords].some(text => text?.toLowerCase().includes(term))) : props.items
})
const filters = computed(() => ['', ...(props.groups || [])].map(value => ({
  value,
  count: value ? matches.value.filter(item => item.group === value).length : matches.value.length,
})))
const visible = computed(() => group.value ? matches.value.filter(item => item.group === group.value) : matches.value)
function clearFilters() {
  search.value = ''
  group.value = ''
}
function select(item: Item) {
  open.value = false
  if (item.key !== props.activeKey) emit('select', item)
}
function focusSearch() {
  options.value?.querySelector<HTMLInputElement>('input')?.focus()
  options.value?.querySelector('[aria-current="true"]')?.scrollIntoView({block:'nearest'})
}
watch([search, group], () => options.value?.querySelector('.switch-list')?.scrollTo(0, 0))
</script>

<template>
  <button type="button" class="switch-trigger" aria-haspopup="dialog" :aria-expanded="open" :disabled="disabled"
          :title="current?.name" :aria-label="`切换${label}，当前为${current?.name || label}`" @click="clearFilters(); open=true">
    <span>{{ current?.name || label }}</span><ChevronDownIcon aria-hidden="true" />
  </button>
  <t-dialog v-model:visible="open" :header="'切换'+label" :footer="false" width="min(460px, 94vw)"
            destroy-on-close @opened="focusSearch">
    <div ref="options" class="switch-content management-controls">
      <t-input v-model="search" :placeholder="'搜索'+label" clearable @enter="visible.length===1 && select(visible[0])">
        <template #prefix-icon><SearchIcon /></template>
      </t-input>
      <div v-if="groups?.length" class="studio-tabs" role="group" :aria-label="label+'筛选'">
        <button v-for="filter in filters" :key="filter.value" type="button"
                :aria-pressed="filter.value===group" @click="group=filter.value">
          {{ filter.value || '全部'+label }} <span>{{ filter.count }}</span>
        </button>
      </div>
      <div class="switch-list">
        <button v-for="item in visible" :key="item.key" type="button" :disabled="disabled"
                :class="groups?.length ? 'domain-item' : 'source-option'" :aria-current="item.key===activeKey" @click="select(item)">
          <span>{{ item.name }}</span>
          <small>{{ [item.group, item.meta].filter(Boolean).join(' · ') }}</small>
          <CheckIcon v-if="item.key===activeKey" aria-hidden="true" />
        </button>
        <div v-if="!visible.length" class="directory-empty" role="status">
          没有匹配的{{ label }}
          <t-button variant="text" theme="primary" size="small" @click="clearFilters">清除筛选</t-button>
        </div>
      </div>
    </div>
  </t-dialog>
</template>

<style src="../styles/resource-workspace.css"></style>
<style scoped>
.switch-trigger {
  display: flex; align-items: center; gap: 10px; max-width: 100%; padding: 0;
  font: inherit; color: inherit; border: none; background: transparent; cursor: pointer;
}
.switch-trigger span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.switch-trigger svg {
  flex: none; padding: 3px; width: 24px; height: 24px; border: 1px solid var(--semora-line);
  color: #526988; background: white; border-radius: 7px;
}
.switch-trigger:hover svg, .switch-trigger[aria-expanded=true] svg { color: var(--semora-green); border-color: #abc1fb; }
.switch-content .studio-tabs { padding-inline: 0; gap: clamp(9px,4vw,21px); }
.switch-content .studio-tabs button { font-size: 13px; gap: 3px; min-height: 44px; }
.switch-list { overflow: auto; max-height: min(390px, 49vh); margin: 10px -6px 0; scrollbar-width: thin; }
.switch-list button {
  display: grid; grid-template-columns: minmax(0,1fr) auto 18px; gap: 10px; align-items: center;
  width: 100%; background: transparent; padding: 12px; border: 0; border-radius: 8px;
  font: inherit; color: var(--semora-ink); text-align: left; overflow-wrap: anywhere; cursor: pointer;
}
.switch-list button:hover { background: #f5f8fd; }
.switch-list button[aria-current=true] { background: #edf3ff; color: var(--semora-green); font-weight: 600; }
.switch-list small { color: var(--semora-muted); font-weight: 400; }
@media (max-width: 490px) {
  .switch-list small { max-width: 100px; text-align: right; }
}
</style>
