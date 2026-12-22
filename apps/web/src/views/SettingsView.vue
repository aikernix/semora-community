<script setup lang="ts">
import { AdjustmentIcon, CpuIcon, LinkIcon, TimeIcon } from 'tdesign-icons-vue-next'
import { onMounted, ref, watch } from 'vue'
import { api, type RuntimeTimeouts, type SystemSettings } from '../api'
import DriverManager from '../components/DriverManager.vue'
import { hasRole } from '../auth'

const modelForm = ref({ base_url: '', model: '', api_key: '' })
const modelKeyConfigured = ref(false)
const modelBusy = ref(false)
const modelMessage = ref('')
const modelError = ref('')
let modelVerified = false
watch(modelForm, () => { modelVerified = false }, { deep:true, flush:'sync' })
const executionFields = [
  { key: 'query_timeout_seconds', label: '单条 SQL 执行超时', unit: '秒' },
  { key: 'explain_timeout_seconds', label: 'EXPLAIN 预检超时', unit: '秒' },
  { key: 'max_result_rows', label: '最大返回行数', unit: '行' },
  { key: 'max_result_mb', label: '最大返回数据量', unit: 'MiB' },
] as const
type TimeoutField = {
  key: keyof RuntimeTimeouts
  label: string
  max: number
  min?: number
  retry?: boolean
}
const timeoutGroups: { title: string; fields: TimeoutField[] }[] = [
  { title: '模型连接', fields: [
    { key: 'model_request_seconds', label: '单次模型请求总时限', max: 1800 },
    { key: 'model_retries', label: '模型与知识检索临时失败重试', max: 2, retry: true },
    { key: 'delivery_retries', label: '模型未交付结果时重试', max: 1, retry: true },
  ] },
  { title: '问数与数据源', fields: [
    { key: 'query_delivery_seconds', label: '问数等待答案或工具参数', max: 1800, min: 0 },
    { key: 'query_agent_seconds', label: '需求分析 Agent 总时限', max: 7200 },
    { key: 'scan_seconds', label: '表结构扫描超时', max: 1800 },
    { key: 'sql_retries', label: 'SQL 与 EXPLAIN 临时失败重试', max: 2, retry: true },
  ] },
  { title: '关联分析', fields: [
    { key: 'relationship_delivery_seconds', label: '等待答案或工具参数', max: 1800 },
    { key: 'relationship_profile_seconds', label: '单次取证 SQL 超时', max: 300 },
  ] },
]

const execution = ref<SystemSettings>()
const executionBusy = ref(false)
const executionMessage = ref('')
const executionError = ref('')

async function loadExecution() {
  try {
    execution.value = (await api.get<SystemSettings>('/settings')).data
  } catch {
    executionError.value = '读取查询执行设置失败。'
  }
}

async function saveExecution() {
  const settings = execution.value
  if (!settings || !hasRole('admin')) return
  executionMessage.value = ''
  executionError.value = ''
  for (const { key, label } of executionFields) {
    const value = settings[key]
    if (!Number.isInteger(value) || value < 1) {
      executionError.value = `${label}须为不小于 1 的整数。`
      return
    }
  }
  executionBusy.value = true
  try {
    const { data } = await api.put<SystemSettings>('/settings', {
      ...settings,
      preview_rows: Math.min(settings.preview_rows, settings.max_result_rows),
    })
    execution.value = data
    executionMessage.value = '已保存系统设置。'
  } catch (error: any) {
    const detail = error?.response?.data?.detail
    executionError.value = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map(item => item.msg).join('；') : '保存查询执行设置失败。'
  } finally {
    executionBusy.value = false
  }
}

let savedUrl = ''
async function loadModel() {
  const { data } = await api.get('/settings/model')
  savedUrl = data.base_url
  modelForm.value.base_url = data.base_url
  modelForm.value.model = data.model
  modelKeyConfigured.value = Boolean(data.api_key_configured)
}
async function configureModel(testOnly: boolean) {
  if (!hasRole('admin')) return
  if (!testOnly && savedUrl && savedUrl !== modelForm.value.base_url && !window.confirm('更换模型服务地址会影响后续任务，确认保存？')) return
  modelBusy.value = true
  modelMessage.value = ''; modelError.value = ''
  try {
    if (testOnly || !modelVerified) {
      const candidate = { ...modelForm.value }
      // Allow for all three probes, including their retries and backoff.
      await api.post('/settings/model/test', candidate, { timeout: 280_000 })
      if (Object.entries(candidate).some(([key, value]) => modelForm.value[key as keyof typeof candidate] !== value)) {
        modelError.value = '模型配置已更改，请重新测试。'
        return
      }
      modelVerified = true
    }
    if (testOnly) {
      modelMessage.value = '测试通过。模型支持结构化 JSON 输出、强制工具调用和读取工具结果。请保存配置以启用。'
    } else {
      const { data } = await api.put('/settings/model', modelForm.value)
      modelKeyConfigured.value = Boolean(data.api_key_configured)
      savedUrl = data.base_url
      modelForm.value.api_key = ''
      modelMessage.value = '模型配置已保存并立即生效。API Key 不会返回浏览器。'
    }
  } catch (error: any) { modelError.value = error?.response?.data?.detail || '模型操作失败' }
  finally { modelBusy.value = false }
}

onMounted(() => {
  if (!hasRole('admin')) return
  void loadModel().catch(() => { modelError.value = '无法读取模型配置，请刷新后重试。' })
  void loadExecution()
})
</script>

<template>
  <div class="page management-page settings-page">
    <header class="page-header">
      <div>
        <h1>系统设置</h1>
        <p>配置基础模型、查询执行限制、超时与重试次数。</p>
      </div>
      <DriverManager v-if="hasRole('admin')" />
    </header>

    <section id="model" class="settings-section model-config">
      <div class="section-head">
        <div class="settings-intro">
          <h2><CpuIcon aria-hidden="true" />基础模型配置</h2>
          <p class="hint">用于需求理解、逐轮澄清、知识研究和 SQL 说明。请配置支持结构化 JSON 输出的模型。</p>
        </div>
        <div class="model-actions">
          <t-button variant="outline" :loading="modelBusy" @click="configureModel(true)">
            <template #icon><LinkIcon /></template>测试连接
          </t-button>
          <t-button theme="primary" :loading="modelBusy" @click="configureModel(false)">保存模型配置</t-button>
        </div>
      </div>
      <div class="form">
        <div class="model-fields">
          <label>API 地址（OpenAI 兼容）<t-input v-model="modelForm.base_url" placeholder="https://your-provider.example/v1" /></label>
          <label>模型名称<t-input v-model="modelForm.model" placeholder="填写服务商提供的模型 ID" /></label>
          <label>API Key<t-input v-model="modelForm.api_key" type="password" autocomplete="new-password" :placeholder="modelKeyConfigured ? '已保存，留空保留原 Key' : '输入 API Key'" /></label>
        </div>
        <t-alert v-if="modelError" theme="error" :message="modelError" />
        <t-alert v-if="modelMessage" theme="success" :message="modelMessage" />
      </div>
    </section>

    <section id="query-execution" class="settings-section">
      <form class="form" @submit.prevent="saveExecution">
        <div class="section-head">
          <div class="settings-intro">
            <h2><AdjustmentIcon aria-hidden="true" />执行设置</h2>
            <p class="hint">超时按单条 SQL 或单次预检计算。超过行数上限时结果会截断，超过数据量上限时查询会报错。</p>
          </div>
          <div v-if="hasRole('admin')" class="model-actions">
            <t-button type="submit" theme="primary" :loading="executionBusy" :disabled="!execution">保存执行设置</t-button>
          </div>
        </div>
        <t-alert v-if="executionError" theme="error" :message="executionError" />
        <t-alert v-if="executionMessage" theme="success" :message="executionMessage" />
        <div v-if="execution" class="execution-fields">
          <label v-for="{ key, label, unit } in executionFields" :key="key">
            {{ label }}
            <span class="number-field">
              <input v-model.number="execution[key]" :aria-label="label" :aria-description="unit" type="number"
                     min="1" step="1" required :disabled="!hasRole('admin') || executionBusy" />
              <span aria-hidden="true">{{ unit }}</span>
            </span>
          </label>
          <label>
            关联分析模型并发
            <span class="number-field">
              <input v-model.number="execution.relationship_model_concurrency" aria-label="关联分析模型并发"
                     type="number" min="1" max="64" step="1" required
                     :disabled="!hasRole('admin') || executionBusy" />
              <span aria-hidden="true">个请求</span>
            </span>
            <small class="hint">在线和离线关联分析共用此额度。</small>
          </label>
        </div>
        <div v-if="execution?.timeouts" class="timeout-controls">
          <h3><TimeIcon aria-hidden="true" />超时与重试</h3>
          <p class="hint">保存后对新任务生效。重试次数为 0 时只执行首次请求。问数等待设为 0 时，仅按单次模型请求总时限判断。</p>
          <div class="timeout-grid">
            <fieldset v-for="group in timeoutGroups" :key="group.title">
              <legend>{{ group.title }}</legend>
              <div class="execution-fields">
                <label v-for="field in group.fields" :key="field.key">
                  {{ field.label }}
                  <span class="number-field">
                    <input v-model.number="execution.timeouts[field.key]" :aria-label="field.label"
                           type="number" :min="field.min ?? (field.retry ? 0 : 1)" :max="field.max" step="1" required
                           :disabled="!hasRole('admin') || executionBusy" />
                    <span aria-hidden="true">{{ field.retry ? '次' : '秒' }}</span>
                  </span>
                </label>
              </div>
            </fieldset>
          </div>
        </div>
      </form>
    </section>
  </div>
</template>

<style scoped>
.settings-page { container-type: inline-size; }
.settings-section {
  padding: 21px 24px;
  margin-bottom: 16px;
  border: 1px solid var(--semora-line);
  border-radius: 14px;
  background: white;
  box-shadow: 0 3px 12px #193e7805;
}
.settings-section:last-child { margin-bottom: 0; }
.section-head, .model-actions, h2, h3 { display: flex; align-items: center; }
.section-head { gap: 12px 20px; justify-content: space-between; margin-bottom: 18px; }
.model-actions { flex: none; gap: 10px; }
h2, h3 { margin: 0; font-size: 16px; font-weight: 640; line-height: 1.5; gap: 9px; }
h2 svg, h3 svg { color: var(--semora-green); font-size: 20px; }
.hint { font-size: 13px; font-weight: 400; color: var(--semora-muted); line-height: 1.65; margin: 5px 0 0; }
small.hint { font-size: 12px; margin: 0; }
.model-fields, .execution-fields { display: grid; gap: 14px 18px; align-items: start; }
.model-fields { grid-template-columns: minmax(0, 1.65fr) repeat(2, minmax(0, 1fr)); }
.execution-fields { grid-template-columns: repeat(5, minmax(0, 1fr)); }
.form label { display: grid; min-width: 0; gap: 7px; font-size: 13px; line-height: 1.5; color: #344762; font-weight: 500; }
.model-fields :deep(.t-input) { font-weight: 400; }
.model-fields :deep(.t-input__inner) { text-overflow: ellipsis; }
.model-config .t-alert { margin-top: 14px; }
#query-execution .t-alert { margin-bottom: 14px; }
.number-field { position: relative; min-width: 0; }
.number-field input {
  display: block;
  width: 100%;
  height: 36px;
  padding: 0 54px 0 11px;
  font-size: 14px;
  font-weight: 400;
  font-variant-numeric: tabular-nums;
  border: 1px solid #d7e0ee;
  border-radius: var(--td-radius-default);
  background: white;
  color: var(--semora-ink);
  transition: box-shadow .18s, border-color .18s;
}
.number-field input:hover:not(:disabled) { border-color: #88aaee; }
.number-field input:focus { outline: 0; border-color: var(--semora-green); box-shadow: 0 0 0 2px #1f55d915; }
.number-field input:disabled { background: #f2f5fa; color: var(--semora-muted); }
.number-field > span {
  position: absolute;
  inset-inline-end: 11px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--semora-muted);
  pointer-events: none;
  font: 12px/1.4 system-ui, "PingFang SC", "Microsoft YaHei", sans-serif;
}
.timeout-controls { margin-top: 16px; padding-top: 18px; border-top: 1px solid var(--semora-line); }
.timeout-grid { margin-top: 16px; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
fieldset {
  position: relative;
  margin: 0;
  min-width: 0;
  padding: 48px 16px 16px;
  border: 1px solid #e8eef6;
  background: #f8fafe;
  border-radius: 10px;
}
legend { position: absolute; top: 14px; left: 16px; padding: 0; font-size: 14px; font-weight: 620; }
.timeout-grid .execution-fields { grid-template-columns: auto; row-gap: 10px; }
.timeout-grid label { grid-template-columns: minmax(0, 1fr) 98px; align-items: center; font-weight: 400; }
.timeout-grid input { height: 32px; padding-inline: 9px 28px; }
@container (max-width: 1030px) {
  .settings-section { padding: 18px; }
  .timeout-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  fieldset:last-child { grid-column: 1 / -1; }
  fieldset:last-child .execution-fields { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 44px; }
  .execution-fields { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .model-fields { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .model-fields label:first-child { grid-column: 1 / -1; }
}
@container (max-width: 740px) {
  .section-head { flex-wrap: wrap; }
  .model-actions { flex-wrap: wrap; flex-shrink: 1; }
  .execution-fields { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .timeout-grid, fieldset:last-child .execution-fields { grid-template-columns: minmax(0, 1fr); }
}
@container (max-width: 510px) {
  .settings-section { padding: 16px; }
  .model-fields, .execution-fields { grid-template-columns: minmax(0, 1fr); }
  .execution-fields label { grid-template-columns: minmax(0, 1fr) 118px; align-items: center; }
  small.hint { grid-column: 1 / -1; }
  .timeout-grid label { grid-template-columns: minmax(0, 1fr) 94px; }
  fieldset { padding: 44px 12px 12px; }
  legend { left: 12px; }
}
</style>
