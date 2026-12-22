<script lang="ts">
// Per-tab navigation state. No query text is written to browser storage.
const workspace = {
  domain: '',
  selected: new Map<string, string>(),
  drafts: new Map<string, { title: string; objective: string }>(),
}
</script>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { api, type QueryRun, type QuerySession } from '../api'
import { AddIcon, CloseIcon, DeleteIcon, HistoryIcon, LayersIcon, SearchIcon } from 'tdesign-icons-vue-next'
import QueryComposer from '../components/query/QueryComposer.vue'
import QueryTaskDetail from '../components/query/QueryTaskDetail.vue'
import { useRunConnection } from '../composables/useRunConnection'

const sessions = ref<QuerySession[]>([])
interface DomainSummary {
  domain: string
  name: string
  status: string
}
const domains = ref<DomainSummary[]>([])
const selectableDomains = computed(() => {
  const withHistory = new Set(sessions.value.map(session => session.domain))
  // Only the authorized domain list can supply options. Historical runs cannot add a domain.
  const online = domains.value
  return [
    ...online.filter(domain => domain.status !== 'unconfigured'),
    ...online.filter(domain => domain.status === 'unconfigured' && withHistory.has(domain.domain)),
  ]
})
const activeSession = ref('')
const selectedDomain = ref(workspace.domain)
const activeDomainConfig = computed(() => selectableDomains.value.find(domain => domain.domain === selectedDomain.value))
const historyOnly = computed(() => activeDomainConfig.value?.status === 'unconfigured')
const canSubmit = computed(() => modelConfigured.value && !historyOnly.value)
const requirementForm = reactive({ title: '', objective: '', time_range: '', scope: '', output: '' })
const recentQuestions = computed(() => {
  const questions = new Set<string>()
  for (const session of sessions.value) {
    if (session.domain !== selectedDomain.value || session.latest_status !== 'completed') continue
    const text = session.requirement_form?.objective?.trim()
    if (text && text.length <= 1500) questions.add(text)
    if (questions.size === 3) break
  }
  return [...questions]
})
const historyOpen = ref(false)
const readingSession = ref(false)
const modelConfigured = ref(false)
const initializing = ref(true)
const pageError = ref('')
const sessionStatus = ref('all')
const sessionSearch = ref('')
const sessionPage = ref(1)
const sessionPageSize = 10
const deletingSession = ref<QuerySession | null>(null)
const deleting = ref(false)
const deletionError = ref('')
let sessionListVersion = 0
const run = ref<QueryRun | null>(null)
const loading = ref(false)
let selectionVersion = 0
const alignmentAnswers = ref<Record<string, string>>({})
const { state: connectionState, lastSignal, start: connectRun, stop: stopStream } = useRunConnection(run)
const activeSessionInfo = computed(() => sessions.value.find(item => item.id === activeSession.value))
function statusGroup(status: string | null | undefined) {
  if (!status) return 'not_started'
  if (['clarifying', 'awaiting_approval'].includes(status)) return 'clarifying'
  return ['completed', 'failed'].includes(status) ? status : 'processing'
}
function statusLabel(session: QuerySession) {
  return ({ not_started: '未开始', clarifying: '待确认', completed: '已完成', failed: '未完成', processing: '进行中' } as Record<string, string>)[statusGroup(session.latest_status)]
}
const filteredSessions = computed(() => sessions.value
  .filter(item => item.domain === selectedDomain.value
    && (sessionStatus.value === 'all' || statusGroup(item.latest_status) === sessionStatus.value)
    && item.title.toLocaleLowerCase().includes(sessionSearch.value.trim().toLocaleLowerCase()))
  .slice().sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)))
const sessionPages = computed(() => Math.max(1, Math.ceil(filteredSessions.value.length / sessionPageSize)))
const visibleSessions = computed(() => filteredSessions.value.slice(
  (sessionPage.value - 1) * sessionPageSize, sessionPage.value * sessionPageSize,
))
watch([sessionSearch, sessionStatus, selectedDomain], () => { sessionPage.value = 1 })
watch(sessionPages, pages => { sessionPage.value = Math.min(sessionPage.value, pages) })
watch(() => run.value?.status, status => {
  const session = sessions.value.find(item => item.id === run.value?.session_id)
  if (session && status) session.latest_status = status
})
const activeDomain = computed(() => run.value?.domain || activeSessionInfo.value?.domain || selectedDomain.value)
const activeDomainName = computed(() => domains.value.find(item => item.domain === activeDomain.value)?.name || activeDomain.value)
function resetAlignmentAnswers() {
  alignmentAnswers.value = {}
}
async function loadSessions() {
  const version = ++sessionListVersion
  const { data } = await api.get<QuerySession[]>('/sessions')
  if (version !== sessionListVersion) return
  if (activeSession.value && !data.some(item => item.id === activeSession.value)) {
    clearAccess()
    return
  }
  sessions.value = data
}
function openDeleteSession(session: QuerySession) {
  deletionError.value = ''
  deletingSession.value = session
}
async function deleteSession() {
  const session = deletingSession.value
  if (!session || deleting.value) return
  deleting.value = true
  deletionError.value = ''
  try {
    await api.delete(`/sessions/${encodeURIComponent(session.id)}`)
    sessionListVersion += 1
    sessions.value = sessions.value.filter(item => item.id !== session.id)
    deletingSession.value = null
    if (!activeDomainConfig.value) {
      selectedDomain.value = selectableDomains.value[0]?.domain || ''
      await restoreSelection()
    } else if (activeSession.value === session.id) {
      resetSelection()
      restoreDraft()
    }
    workspace.drafts.delete(draftKey(session.domain, session.id))
  } catch (error: any) {
    deletionError.value = error.response?.data?.detail || '删除查询失败，请稍后重试。'
  } finally {
    deleting.value = false
  }
}
function draftKey(domain: string, session = '') { return JSON.stringify([domain, session]) }
function rememberSelection() {
  const domain = selectedDomain.value
  if (!domain || initializing.value) return
  workspace.domain = domain
  workspace.selected.set(domain, activeSession.value)
  if (run.value || readingSession.value || activeSessionInfo.value?.run_count) return
  const { title, objective } = requirementForm
  const key = draftKey(domain, activeSession.value)
  if (title || objective) workspace.drafts.set(key, { title, objective })
  else workspace.drafts.delete(key)
}
function clearAccess() {
  resetSelection()
  sessionListVersion++
  deletingSession.value = null
  sessions.value = []
  domains.value = []
  selectedDomain.value = ''
  workspace.domain = ''
  workspace.drafts.clear()
  workspace.selected.clear()
  pageError.value = '当前查询已不可访问，请刷新页面获取最新权限。'
}

// Reuse business requests. No interval or permission-only polling.
const interceptor = api.interceptors.response.use(undefined, error => {
  if ([403, 404].includes(error.response?.status) &&
      /^\/(domains|sessions|runs|executions)(\/|$)/.test(error.config?.url || '')) clearAccess()
  return Promise.reject(error)
})
onBeforeUnmount(() => {
  api.interceptors.response.eject(interceptor)
  rememberSelection()
})
function restoreDraft() {
  const draft = workspace.drafts.get(draftKey(selectedDomain.value, activeSession.value))
  if (draft) Object.assign(requirementForm, draft)
}
async function restoreSelection() {
  const domain = selectedDomain.value
  const saved = workspace.selected.get(domain)
  const available = sessions.value.filter(item => item.domain === domain)
  const session = saved === '' && !historyOnly.value ? undefined : (available.find(item => item.id === saved) ?? available[0])
  if (session) {
    await selectSession(session, false)
    if (selectedDomain.value !== domain || activeSession.value !== session.id) return
    const index = filteredSessions.value.findIndex(item => item.id === activeSession.value)
    if (index >= 0) sessionPage.value = Math.floor(index / sessionPageSize) + 1
  } else {
    resetSelection()
    restoreDraft()
  }
}
async function switchDomain(value: unknown) {
  if (typeof value !== 'string' || value === selectedDomain.value || !selectableDomains.value.some(domain => domain.domain === value)) return
  rememberSelection()
  selectedDomain.value = value
  sessionStatus.value = 'all'
  sessionSearch.value = ''
  historyOpen.value = false
  await restoreSelection()
}
function sessionDate(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString('zh-CN', {
    year: date.getFullYear() === new Date().getFullYear() ? undefined : 'numeric',
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
  })
}
function createSession() {
  rememberSelection()
  resetSelection()
  restoreDraft()
  historyOpen.value = false
}
function resetSelection() {
  readingSession.value = false
  selectionVersion += 1
  stopStream()
  resetAlignmentAnswers()
  loading.value = false
  activeSession.value = ''
  run.value = null
  pageError.value = ''
  Object.assign(requirementForm, { title: '', objective: '', time_range: '', scope: '', output: '' })
}
async function submitRequirement() {
  if (!requirementForm.title.trim() || !requirementForm.objective.trim() || !canSubmit.value || loading.value) return
  if (!selectedDomain.value) { pageError.value = '请先选择业务域'; return }
  const version = selectionVersion
  const form = { ...requirementForm, title: requirementForm.title.trim() }
  const domain = selectedDomain.value
  pageError.value = ''
  loading.value = true
  try {
    const body = { title: form.title, domain, requirement_form: form }
    const current = sessions.value.find(item => item.id === activeSession.value)
    let sessionId = current?.id || ''
    if (current && !current.run_count && current.domain === domain) {
      await api.put(`/sessions/${current.id}/requirement`, body)
    } else {
      sessionId = (await api.post('/sessions', body)).data.id
    }
    if (version !== selectionVersion) return
    workspace.drafts.delete(draftKey(domain, activeSession.value))
    activeSession.value = sessionId
    await loadSessions()
    if (version !== selectionVersion) return
    loading.value = false
    await submitRequest(form.objective)
  } catch (error: any) {
    if (version === selectionVersion) pageError.value = error?.response?.data?.detail || '需求提交失败'
  } finally { if (version === selectionVersion) loading.value = false }
}
async function selectSession(session: QuerySession, remember = true) {
  if (session.domain !== selectedDomain.value) return
  if (remember) rememberSelection()
  historyOpen.value = false
  resetSelection()
  readingSession.value = true
  const version = selectionVersion
  activeSession.value = session.id
  Object.assign(requirementForm, Object.fromEntries(Object.keys(requirementForm)
    .map(key=>[key,session.requirement_form?.[key] || ''])))
  try {
    const { data } = await api.get<QueryRun[]>(`/sessions/${session.id}/runs`, { params: { limit: 1 } })
    if (version !== selectionVersion) return
    run.value = data[0] || null
    readingSession.value = false
    if (!run.value) restoreDraft()
    if (run.value && !['clarifying', 'completed', 'failed', 'awaiting_approval'].includes(run.value.status)) {
      loading.value = true
      await connectRun(run.value.id)
    }
  } catch { if (version === selectionVersion) pageError.value = '暂时无法加载查询，请重新打开这条记录。' }
  finally {
    if (version === selectionVersion) {
      loading.value = false
      readingSession.value = false
    }
  }
}
async function submitRequest(text: string, mode: 'new' | 'continue' = 'new') {
  const value = text.trim()
  if (!value || loading.value || historyOnly.value) return
  const version = selectionVersion
  const sessionId = activeSession.value
  pageError.value = ''
  loading.value = true
  try {
    const { data } = await api.post<QueryRun>(`/sessions/${sessionId}/messages`, { question: value, mode })
    if (version !== selectionVersion) return
    run.value = data
    void loadSessions().catch(() => {})
    resetAlignmentAnswers()
    if (!['clarifying', 'completed', 'failed'].includes(data.status)) await connectRun(data.id)
    if (version === selectionVersion) await loadSessions()
  } catch (error: any) {
    if (version === selectionVersion) pageError.value = error?.response?.data?.detail || '分析请求失败'
  } finally { if (version === selectionVersion) loading.value = false }
}
async function retryCurrent() {
  if (run.value) await submitRequest('继续', 'continue')
}
async function confirmAlignment() {
  if (!run.value || loading.value || historyOnly.value) return
  const version = selectionVersion
  const current = run.value
  pageError.value = ''
  loading.value = true
  try {
    const { data } = await api.post<QueryRun>(`/runs/${current.id}/alignment`, { answers: { ...alignmentAnswers.value }, draft_version: current.requirement_draft?.version })
    if (version !== selectionVersion) return
    run.value = data
    resetAlignmentAnswers()
    if (!['clarifying', 'completed', 'failed', 'awaiting_approval'].includes(data.status)) await connectRun(data.id)
    if (version === selectionVersion) await loadSessions()
  } catch (error: any) {
    if (version !== selectionVersion) return
    pageError.value = error?.response?.data?.detail || '补充分析连接中断，请查看任务最新状态'
    try {
      const { data } = await api.get<QueryRun[]>(`/sessions/${current.session_id}/runs`, { params: { limit: 1 } })
      if (version !== selectionVersion || !data.length) return
      const latest = data[0]
      if (latest.id !== current.id || latest.requirement_draft?.version !== current.requirement_draft?.version) {
        resetAlignmentAnswers()
      }
      run.value = latest
      if (!['clarifying', 'completed', 'failed', 'awaiting_approval'].includes(latest.status)) {
        await connectRun(latest.id)
      }
    } catch { /* Keep the last known run. */ }
  } finally { if (version === selectionVersion) loading.value = false }
}
async function cancelRun() {
  if (!run.value) return
  const version = selectionVersion
  const id = run.value.id
  await api.post(`/executions/${id}/cancel`)
  const { data } = await api.get<QueryRun>(`/runs/${id}`)
  if (version !== selectionVersion) return
  run.value = data
  loading.value = false
}
onMounted(async () => {
  const version = selectionVersion
  try {
    await Promise.all([
      loadSessions(),
      api.get('/domains').then(({ data }) => { domains.value = data }),
      api.get('/model/status').then(({ data }) => { modelConfigured.value = data.configured }),
    ])
    if (version !== selectionVersion) return
    if (!activeDomainConfig.value) {
      selectedDomain.value = selectableDomains.value[0]?.domain || ''
    }
    initializing.value = false
    await restoreSelection()
  } catch {
    if (version === selectionVersion) pageError.value = '工作台暂未能加载，请刷新页面重试。'
  } finally { initializing.value = false }
})
</script>

<template>
  <div class="workbench" @keydown.esc="historyOpen = false">
    <div v-if="historyOpen" class="history-overlay" @click="historyOpen = false"></div>
    <aside id="query-history" class="session-list" :class="{ open: historyOpen }">
      <div class="session-head">
        <strong>查询工作台</strong>
        <button class="mobile-control" aria-label="关闭查询记录" @click="historyOpen = false"><CloseIcon /></button>
      </div>
      <div class="domain-context">
        <span class="domain-caption">当前业务域</span>
        <t-select :value="selectedDomain" filterable class="domain-picker" :title="activeDomainConfig?.name"
                  :disabled="initializing || !selectableDomains.length"
                  :placeholder="!initializing && !selectableDomains.length ? '暂无可用业务域' : '选择业务域'" @change="switchDomain">
          <template #prefixIcon><LayersIcon /></template>
          <t-option v-for="domain in selectableDomains" :key="domain.domain" :value="domain.domain" :label="domain.name" />
        </t-select>
      </div>
      <button class="new-query" :disabled="initializing || !selectedDomain || historyOnly" @click="createSession"><AddIcon /><span>新建查询</span></button>
      <div class="session-group">
        <span>查询记录 <em>{{ filteredSessions.length }}</em></span>
        <select v-model="sessionStatus" aria-label="筛选任务状态">
          <option value="all">全部状态</option>
          <option value="processing">进行中</option>
          <option value="clarifying">待确认</option>
          <option value="completed">已完成</option>
          <option value="failed">未完成</option>
        </select>
      </div>
      <div class="session-search">
        <t-input v-model="sessionSearch" clearable aria-label="按查询名称搜索" placeholder="搜索查询名称">
          <template #prefix-icon><SearchIcon /></template>
        </t-input>
      </div>
      <div class="session-records" :key="sessionPage + selectedDomain">
        <div v-for="session in visibleSessions" :key="session.id" class="session-row">
          <button class="session-item" :aria-current="activeSession === session.id ? 'true' : undefined" :class="{ active: activeSession === session.id }" :title="session.title" @click="selectSession(session)">
            <span>{{ session.title }}</span><small><time :datetime="session.created_at">{{ sessionDate(session.created_at) }}</time><span class="session-status" :class="statusGroup(session.latest_status)">{{ statusLabel(session) }}</span></small>
          </button>
          <button type="button" class="session-delete" :aria-label="`删除查询 ${session.title}`"
                  :title="statusGroup(session.latest_status) === 'processing' ? '请先等待查询完成或取消查询' : '删除查询'"
                  :disabled="statusGroup(session.latest_status) === 'processing'" @click="openDeleteSession(session)"><DeleteIcon /></button>
        </div>
        <div v-if="!filteredSessions.length && !initializing" class="session-empty">
          <strong>{{ sessionSearch.trim() ? '没有匹配的查询' : sessionStatus !== 'all' ? '暂无该状态的查询' : '当前业务域暂无可见记录' }}</strong>
          <p v-if="sessionSearch.trim()">试试其他名称关键词。</p>
          <p v-else-if="sessionStatus !== 'all'">可切换状态查看其他查询。</p>
          <p v-else-if="selectableDomains.length > 1">可切换业务域查看历史，或新建查询。</p>
          <p v-else>仅显示当前有权查看的本人查询。</p>
        </div>
      </div>
      <div v-if="sessionPages > 1" class="session-pagination" aria-label="查询记录分页">
        <t-button size="small" variant="text" :disabled="sessionPage === 1" @click="sessionPage--">上一页</t-button>
        <span aria-live="polite">{{ sessionPage }} / {{ sessionPages }}</span>
        <t-button size="small" variant="text" :disabled="sessionPage === sessionPages" @click="sessionPage++">下一页</t-button>
      </div>
    </aside>

    <t-dialog :visible="!!deletingSession" header="删除查询"
              :confirm-btn="{ content: '确认删除', theme: 'danger', loading: deleting, disabled: deleting }"
              :cancel-btn="{ disabled: deleting }" :close-btn="!deleting" :close-on-overlay-click="false"
              :close-on-esc-keydown="!deleting" @confirm="deleteSession"
              @cancel="deletingSession = null" @close="deletingSession = null">
      <p>确定删除「{{ deletingSession?.title }}」？该查询及其分析记录将从工作台移除。</p>
      <t-alert v-if="deletionError" theme="error" :message="deletionError" />
    </t-dialog>

    <section class="query-space">
      <div class="mobile-bar">
        <button class="mobile-control" aria-controls="query-history" :aria-expanded="historyOpen" aria-label="切换业务域和查询记录" @click="historyOpen = true">
          <HistoryIcon size="18px" /><span>{{ activeDomainName || '业务域和查询记录' }}</span>
        </button>
        <button class="mobile-control" :disabled="initializing || !selectedDomain || historyOnly" @click="createSession"><AddIcon />新建查询</button>
      </div>
      <t-alert v-if="historyOnly" theme="info" message="当前业务域尚未配置，可查看历史查询和结果，暂时无法发起或继续查询。" />
      <QueryTaskDetail v-if="run" :run="run" :title="activeSessionInfo?.title || '本次查询'" :domain-name="activeDomainName" :original-request="activeSessionInfo?.requirement_form?.objective" :history-only="historyOnly" :loading="loading" :connection="connectionState" :last-signal="lastSignal" v-model:answers="alignmentAnswers" @confirm="confirmAlignment" @retry="retryCurrent" @cancel="cancelRun"/>
      <div v-else-if="initializing || readingSession" class="workbench-loading" role="status">
        <t-loading size="small" />{{ initializing ? '正在加载工作台…' : '正在读取查询记录…' }}
      </div>
      <QueryComposer v-else-if="!historyOnly" v-model:objective="requirementForm.objective" v-model:title="requirementForm.title"
                     :domain="activeDomainConfig" :recent="recentQuestions"
                     :configured="modelConfigured" :loading="loading" @submit="submitRequirement" />
      <div v-if="pageError" class="page-error" role="alert">{{ pageError }}</div>
    </section>
  </div>
</template>

<style scoped>
.workbench {
  display: flex;
  height: 100%;
  background: var(--semora-page);
  position: relative;
}
.session-list {
  flex: none;
  display: flex;
  flex-direction: column;
  width: clamp(248px, 19vw, 286px);
  padding: 23px 16px 12px;
  border-right: 1px solid var(--semora-line);
  background: white;
}
.session-head, .session-group, .session-item small, .session-pagination, .mobile-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.session-head { margin: 0 2px 24px; font-size: 20px; }
.domain-caption { display: block; margin-bottom: 7px; color: #5b6c82; font-size: 12px; }
.domain-picker :deep(.t-input) { height: 39px; border-color: #dce3ee; }
.domain-picker :deep(.t-input__prefix) { color: var(--semora-green); }
.new-query {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  margin: 12px 0 24px;
  min-height: 39px;
  border: 0;
  border-radius: 9px;
  color: white;
  background: var(--semora-green);
  font-size: 14px;
  font-weight: 550;
  cursor: pointer;
  box-shadow: 0 3px 8px #164dc51a;
  transition: background .18s, box-shadow .18s;
}
.new-query:hover { background: var(--td-brand-color-hover); box-shadow: 0 4px 12px #164dc535; }
.new-query:disabled { opacity: .55; cursor: default; }
.new-query svg { font-size: 18px; }
.session-group { font-size: 14px; font-weight: 600; }
.session-group em { font-size: 12px; font-weight: 450; font-style: normal; color: var(--semora-muted); margin-left: 3px; }
.session-group select { border: none; cursor: pointer; color: #51657e; background: transparent; padding: 4px 0; font-size: 12px; }
.session-search { margin: 10px 0; }
.session-search :deep(.t-input:not(.t-is-focused)) { background: #f4f6fa; border-color: transparent; }
.session-search :deep(.t-input) { height: 34px; font-size: 13px; }
.session-records { min-height: 0; flex: 1; overflow-y: auto; margin: 0 -8px; padding: 2px 4px; }
.session-row { position: relative; margin: 0 0 3px; }
.session-item {
  display: block;
  width: 100%;
  padding: 12px 11px;
  text-align: left;
  background: transparent;
  color: #30435f;
  border: none;
  border-radius: 9px;
  cursor: pointer;
  transition: background .15s;
}
.session-row:hover .session-item { background: #f5f7fb; }
.session-row .session-item.active { background: #edf3ff; color: #184ec7; }
.session-item > span { display: block; font-size: 14px; line-height: 21px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.session-item.active > span { font-weight: 600; }
.session-item small { gap: 4px; margin-top: 6px; font-size: 12px; color: #6c7c92; line-height: 17px; font-variant-numeric: tabular-nums; }
.session-status { display: flex; align-items: center; gap: 5px; }
.session-status::before { content: ''; display: block; width: 6px; height: 6px; border-radius: 50%; background: #aab8cd; }
.session-status.processing::before { background: var(--semora-green); box-shadow: 0 0 0 3px #1f55d918; }
.session-status.completed::before { background: #15a681; }
.session-status.failed::before { background: #e16758; }
.session-status.clarifying::before { background: #e89725; }
.session-delete {
  opacity: 0;
  position: absolute;
  top: 8px;
  right: 6px;
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  background: transparent;
  border: none;
  color: #b5394a;
  cursor: pointer;
  border-radius: 6px;
}
.session-delete:hover:not(:disabled) { background: #ffece9; color: #ad2034; }
.session-delete:disabled { color: #9daec3; cursor: default; }
.session-row:is(:hover,:focus-within) .session-delete { opacity: 1; }
.session-row:is(:hover,:focus-within) .session-item > span { padding-right: 27px; }
.session-empty { padding: 36px 14px; text-align: center; font-size: 13px; color: var(--semora-muted); line-height: 1.7; }
.session-empty p { margin: 5px 0 0; }
.session-pagination { border-top: 1px solid var(--semora-line); padding: 10px 0 0; color: var(--semora-muted); font-size: 12px; }
.query-space { position: relative; display: flex; flex-direction: column; flex: 1; min-width: 0; }
.query-space > .task-detail { flex: 1; min-height: 0; }
.workbench-loading { flex: 1; display: flex; align-items: center; justify-content: center; gap: 10px; color: var(--semora-muted); font-size: 14px; }
.page-error { flex: none; max-height: 20%; overflow-y: auto; padding: 12px 22px; background: #fff1ef; color: #b33030; font-size: 14px; overflow-wrap: anywhere; }
.mobile-control, .mobile-bar, .history-overlay { display: none; }
@media (hover: none) {
  .session-delete { opacity: 1; }
  .session-item > span { padding-right: 27px; }
}
@media (max-width: 900px) {
  .history-overlay { display: block; position: absolute; inset: 0; z-index: 8; background: #14243b55; }
  .session-list { display: none; }
  .session-list.open { display: flex; position: absolute; inset: 0 auto 0 0; width: min(310px, 92%); z-index: 9; }
  .mobile-control, .mobile-bar { display: flex; }
  .mobile-bar { background: white; border-bottom: 1px solid var(--semora-line); padding: 8px; gap: 8px; }
  .mobile-control { align-items: center; gap: 5px; min-width: 0; color: var(--semora-green); font-size: 13px; background: transparent; border: none; padding: 7px; white-space: nowrap; cursor: pointer; }
  .mobile-control:last-child { flex-shrink: 0; }
  .mobile-control span { overflow: hidden; text-overflow: ellipsis; }
  .mobile-control svg { flex: none; }
}
</style>
