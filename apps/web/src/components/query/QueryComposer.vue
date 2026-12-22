<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  ArrowRightUpIcon, ArrowUpIcon, ChartBarIcon, ChartLineIcon, ChartPieIcon,
  LayersIcon, TimeIcon,
} from 'tdesign-icons-vue-next'
import { hasRole } from '../../auth'

const props = defineProps<{
  domain?: { domain: string; name: string }
  recent: string[]
  configured: boolean
  loading: boolean
}>()
const objective = defineModel<string>('objective', { required: true })
const title = defineModel<string>('title', { required: true })
const emit = defineEmits<{ submit: [] }>()
const input = ref<HTMLTextAreaElement>()
const shortcut = /Mac/.test(navigator.platform) ? '⌘ Enter' : 'Ctrl + Enter'
const ready = computed(() => props.configured && props.domain && title.value.trim() && objective.value.trim() && !props.loading)
const templates = [
  { icon: ChartPieIcon, text: '上个月新增了多少名客户？请按客户编号去重统计。' },
  { icon: ChartLineIcon, text: '最近半年每个月的订单金额是多少？按月份展示变化趋势。' },
  { icon: ChartBarIcon, text: '按地区汇总本季度的销售额，列出排名前 10 的地区。' },
]
const examples = computed(() => props.recent.length
  ? props.recent.map(text => ({ icon: TimeIcon, text }))
  : templates)

function fillQuestion(text: string) {
  if (objective.value.trim() || props.loading) return
  objective.value = text
  input.value?.focus()
}
function shortcutSubmit(event: KeyboardEvent) {
  if (!event.isComposing && (event.ctrlKey || event.metaKey)) {
    event.preventDefault()
    if (ready.value) emit('submit')
  }
}
</script>

<template>
  <div class="welcome-scroll">
    <div class="query-composer">
      <header>
        <div>
          <h1>想了解哪些数据？</h1>
          <div v-if="domain" class="scope">
            <strong :title="domain.name"><LayersIcon />{{ domain.name }}</strong>
          </div>
        </div>
        <svg class="query-illustration" viewBox="0 0 200 98" aria-hidden="true">
          <defs>
            <linearGradient id="query-bar" x1="0" y1="0" x2="0.5" y2="1">
              <stop stop-color="#4a86fa" /><stop offset="1" stop-color="#dbeaff" />
            </linearGradient>
            <pattern id="query-grid" width="10" height="10" patternUnits="userSpaceOnUse">
              <circle cx="2" cy="2" r="1" fill="#c8dafb" />
            </pattern>
          </defs>
          <rect x="15" y="16" width="176" height="75" fill="url(#query-grid)" />
          <path d="M6 87H194" stroke="#d8e4fa"/>
          <g v-for="(h, i) in [19,32,26,43,59]" :key="i" :transform="'translate(' + (37+i*26) + ',' + (87-h) + ')'">
            <rect width="16" :height="h" rx="4" fill="url(#query-bar)" :opacity=".4 + i*.14"/>
          </g>
          <path d="M12 69C36 69 53 34 74 40S99 62 127 31L151 9" fill="none" stroke="#2662e5" stroke-width="3" stroke-linecap="round"/>
          <circle cx="74" cy="40" r="4" fill="white" stroke="#2662e5" stroke-width="2.5"/>
          <path d="M155 0Q156 11 168 13Q156 14 155 26Q153 14 142 13Q153 11 155 0Z" fill="#1f55d9"/>
          <path d="M177 19Q178 26 185 27Q178 28 177 35Q176 28 169 27Q176 26 177 19Z" fill="#89b4ff"/>
        </svg>
      </header>
      <t-alert v-if="!configured" theme="warning" title="请先配置模型">
        <template #message>配置完成后即可开始查询。<router-link v-if="hasRole('admin')" to="/settings#model">前往配置</router-link></template>
      </t-alert>
      <t-alert v-if="!domain" theme="info" message="暂无可用业务域，请先在「业务域」中绑定数据源。" />
      <form class="requirement-form" @submit.prevent="ready && emit('submit')">
        <label class="title-label">
          <span>查询名称 <span class="required" aria-hidden="true">*</span></span>
          <input v-model="title" aria-label="查询名称" placeholder="请输入查询名称"
                 :readonly="loading" maxlength="100" required />
        </label>
        <div class="question-box">
          <textarea ref="input" v-model="objective" :readonly="loading" required maxlength="1500" rows="5"
                    aria-label="查询需求" placeholder="直接输入你的问题，可以写明时间、范围和统计方式…"
                    @keydown.enter="shortcutSubmit" />
          <div class="composer-footer">
            <span class="count">{{ objective.length }} / 1500</span>
            <button v-if="objective && !loading" class="clear-query" type="button" @click="objective = ''; input?.focus()">清空问题</button>
            <span class="shortcut">{{ shortcut }}</span>
            <t-button type="submit" theme="primary" :loading="loading" :disabled="!ready">
              开始分析<ArrowUpIcon v-if="!loading" size="18px" />
            </t-button>
          </div>
        </div>
      </form>
      <section v-if="domain && !objective.trim() && !loading" class="examples">
        <h2>{{ recent.length ? '最近问过' : '示例问法' }}</h2>
        <button v-for="example in examples" :key="example.text" type="button" :title="example.text"
                @click="fillQuestion(example.text)">
          <component :is="example.icon" size="17px" />
          <span>{{ example.text }}</span>
          <ArrowRightUpIcon size="16px" />
        </button>
      </section>
    </div>
  </div>
</template>

<style scoped>
.welcome-scroll {
  overflow-y: auto;
  flex: 1;
  padding: clamp(48px, 14vh, 150px) clamp(28px, 6vw, 96px) 48px;
  background: radial-gradient(ellipse at 50% 0%, #e9f1ff 0, transparent 56%), #f8fafe;
}
.query-composer { max-width: 780px; margin-inline: auto; }
header { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 20px; }
header > div { min-width: 0; }
h1 { font-size: clamp(26px, 2.4vw, 36px); font-weight: 680; letter-spacing: -.04em; margin: 0 0 14px; color: #152950; }
.query-illustration { flex: none; width: clamp(126px, 14vw, 192px); }
.scope, .scope span, .scope strong { display: flex; align-items: center; gap: 6px; }
.scope { flex-wrap: wrap; gap: 8px 18px; font-size: 13px; color: #586b89; }
.scope strong { font-weight: 550; color: var(--semora-green); overflow-wrap: anywhere; }
.scope svg { flex: none; font-size: 16px; }
.t-alert { margin-bottom: 14px; }
.requirement-form { display: grid; gap: 14px; }
.title-label, .question-box {
  background: white;
  border: 1px solid #cedefa;
  transition: border-color .18s, box-shadow .18s;
}
.title-label {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 22px;
  border-radius: 12px;
  font-size: 14px;
  font-weight: 550;
  color: #344968;
  cursor: text;
}
.required { color: #cb414b; }
.title-label input { flex: 1; min-width: 0; padding: 0; height: 46px; font-weight: 400; font-size: 15px; }
.title-label:hover { border-color: #a6c1f3; }
.question-box {
  padding: 21px 22px 16px;
  border-radius: 18px;
  box-shadow: 0 10px 36px #204a9410, 0 2px 5px #113a8106;
}
.title-label:focus-within, .question-box:focus-within { border-color: #76a2fa; box-shadow: 0 0 0 3px #356ff012, 0 12px 34px #204a9414; }
textarea, input { display: block; background: transparent; border: none; color: var(--semora-ink); outline: none; }
textarea { resize: vertical; width: 100%; min-height: 102px; max-height: 48vh; font-size: 16px; line-height: 1.72; padding: 0; }
textarea::placeholder, input::placeholder { color: #8291aa; }
.composer-footer { display: flex; align-items: center; gap: 12px; }
.composer-footer { margin-top: 12px; font-size: 12px; color: var(--semora-muted); }
.count { font-variant-numeric: tabular-nums; }
.clear-query { border: none; padding: 3px 0; font-size: 12px; background: transparent; color: #60718a; cursor: pointer; }
.clear-query:hover { color: var(--semora-green); }
.shortcut { margin-left: auto; }
.composer-footer .t-button { height: 39px; border-radius: 10px; padding-inline: 17px; font-weight: 550; }
.composer-footer .t-button svg { margin-left: 8px; }
.examples { margin-top: clamp(24px, 5vh, 56px); }
h2 { margin: 0 0 10px 4px; font-size: 14px; font-weight: 600; color: #455875; }
.examples button {
  width: 100%; padding: 12px 6px; gap: 12px; text-align: left; display: flex; align-items: center;
  font-size: 14px; color: #465975; background: transparent; border: none; border-bottom: 1px solid #e8edf6;
  cursor: pointer; transition: color .16s, padding .16s, background .16s;
}
.examples button:hover { color: var(--semora-green); background: #eef4ff; padding-inline: 12px; border-radius: 8px; }
.examples button span { flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.examples button svg { color: #778bab; flex: none; }
.examples button:hover svg { color: inherit; }
@media (max-height: 790px) {
  .welcome-scroll { padding-top: 8vh; }
  textarea { height: 122px; }
}
@media (max-width: 760px) {
  .welcome-scroll { padding: 34px 18px; }
  .query-illustration, .shortcut { display: none; }
  .title-label { padding-inline: 16px; gap: 12px; }
  .question-box { padding: 16px; }
  .composer-footer .t-button { margin-left: auto; padding-inline: 11px; }
  .scope { gap: 7px 12px; }
}
</style>
