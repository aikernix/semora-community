<script setup lang="ts">
import SourceDictionary from "../components/SourceDictionary.vue"
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { AddIcon, ArrowLeftIcon, ChevronRightIcon, DataBaseIcon, DeleteIcon, EditIcon, EllipsisIcon, LinkIcon, RefreshIcon, RelationIcon, SearchIcon } from 'tdesign-icons-vue-next'
import ResourceSwitcher from '../components/ResourceSwitcher.vue'
import SourceTableList from '../components/SourceTableList.vue'
import { directoryTime } from '../directoryTime'
import { api } from '../api'
import RelationshipProgressDrawer from '../components/RelationshipProgressDrawer.vue'
import { phaseLabel, stageProgress } from '../relationshipProgress'
import DeleteResourceDialog from '../components/DeleteResourceDialog.vue'
import DriverManager from '../components/DriverManager.vue'
import { hasRole } from '../auth'
import DatabaseIcon from '../components/DatabaseIcon.vue'
import RelationshipCard from '../components/RelationshipCard.vue'
import DataSourceCreateDialog from '../components/DataSourceCreateDialog.vue'

interface DataSource { id:string; name:string; type:string; status:string; access:string; objects:number; connection?:Record<string,any>; onboarding?:Record<string,any>; relationshipJob?:Record<string,any>; last_scan_at?:string }
const emptyForm=()=>({type:'postgresql',host:'',port:5432,database:'',username:'',password:'',schema_name:'',catalog:'',compatibility_mode:'',service_kind:'service',jdbc_url:'',driver_id:'',product_override:''})
const sources=ref<DataSource[]>([]),products=ref<any[]>([]),drivers=ref<any[]>([])
const selectedId=ref(''),createVisible=ref(false)
const activeTab = ref<'tables' | 'relations' | 'dictionary'>('tables')
const tableList = ref<InstanceType<typeof SourceTableList>>()
const directorySearch = ref('')
const directoryGrid = ref<HTMLElement>()
let directoryScroll = 0
const initializing = ref(true)
const form=ref(emptyForm()),connectionLoading=ref(false)
const connectionExpanded = ref(false)
const connectionState=ref<'idle'|'testing'|'success'|'error'>('idle'),connectionMessage=ref(''),detectedVersion=ref(''),detectedProduct=ref(''),pageError=ref('')
const canCreate = hasRole('data_steward','admin')
const canDelete = hasRole('admin')
const canManage = computed(() => hasRole('data_steward','admin'))
let poller:ReturnType<typeof setTimeout>|undefined;let polling=false,disposed=false
const progressTarget = ref<{ title:string; mode:'online'; load:()=>Promise<any> }>()
function openProgress(item = selected.value) {
  const job = item && relationshipJob(item)
  if (item && job) progressTarget.value = {title:item.name,mode:'online',
    load:async () => (await api.get(`/datasources/${item.id}/onboarding/${job.id}/progress`)).data}
}
function isIncomplete(job?:Record<string,any>|null) {
  return !!(job?.details?.technical_incomplete || job?.details?.research_pending)
}
const analysisIncomplete = computed(() => isIncomplete(activeOnboarding.value))
const relationOperationsBusy = computed(() => !!modelingAction.value || modelingBusy.value)
const actionSourceId = ref('')
// 菜单由弹层挂在页面末尾，展开后让 Tab 从卡片直接进入菜单。
function focusActions(event: KeyboardEvent, id: string) {
  if (actionSourceId.value !== id) return
  const first = document.getElementById('source-actions-' + id)?.querySelector('button')
  if (first) {
    event.preventDefault()
    first.focus({preventScroll: true})
  }
}
function closeActions() {
  directoryGrid.value?.querySelector<HTMLButtonElement>('.card-more[aria-expanded=true]')?.focus()
  actionSourceId.value = ''
}
function toggleActions(id: string, visible: boolean) {
  if (visible) actionSourceId.value = id
  else if (actionSourceId.value === id) actionSourceId.value = ''
}

type SourceIdentity = Pick<DataSource, 'id' | 'name'>
const renamingSource = ref<SourceIdentity | null>(null)
const renameInput = ref<{focus: () => void}>()
const renameValue = ref('')
const renameError = ref('')
const renameBusy = ref(false)
const canSaveName = computed(() => canManage.value && !renameBusy.value && !!renameValue.value.trim()
  && renameValue.value.trim() !== renamingSource.value?.name)

function openRenameSource({id, name}: SourceIdentity) {
  actionSourceId.value = ''
  renamingSource.value = {id, name}
  renameValue.value = name
  renameError.value = ''
}
async function renameSource() {
  const target = renamingSource.value
  if (!target || !canSaveName.value) return
  renameBusy.value = true
  renameError.value = ''
  try {
    const { data } = await api.patch<DataSource>(`/datasources/${encodeURIComponent(target.id)}`, {
      name: renameValue.value.trim(),
    })
    const current = sources.value.find(source => source.id === target.id)
    if (current) {
      current.name = data.name
      if (!filteredSources.value.some(row => row.key === target.id)) directorySearch.value = ''
    }
    renamingSource.value = null
  } catch (cause: any) {
    const detail = cause.response?.data?.detail
    renameError.value = typeof detail === 'string' ? detail : '修改数据源名称失败，请重试'
  } finally {
    renameBusy.value = false
  }
}

const deletingSource = ref<SourceIdentity | null>(null)
const deletionBusy = ref(false)
const deletionError = ref('')
function openDeleteSource(item: SourceIdentity) {
  actionSourceId.value = ''
  deletionError.value = ''
  deletingSource.value = {id:item.id, name:item.name}
}
async function deleteSource() {
  const item = deletingSource.value
  if (!item || deletionBusy.value || !canDelete) return
  deletionBusy.value = true
  deletionError.value = ''
  try {
    await api.delete(`/datasources/${encodeURIComponent(item.id)}`)
  } catch (cause: any) {
    deletionError.value = cause.response?.data?.detail || '删除数据源失败'
    return
  } finally { deletionBusy.value = false }
  deletingSource.value = null
  sources.value = sources.value.filter(source => source.id !== item.id)
  if (selectedId.value === item.id) {
    backToDirectory()
  }
}
const selected=computed(()=>sources.value.find(item=>item.id===selectedId.value)||null)
function isTableScan(job?: Record<string, any> | null) {
  return job?.details?.metadata_only === true || job?.phase === 'metadata_complete'
}
const latestJob = computed(() => selected.value?.onboarding || null)
function relationshipJob(item:DataSource) {
  return isTableScan(item.onboarding) ? item.relationshipJob : item.onboarding
}
const activeOnboarding = computed(() => selected.value ? relationshipJob(selected.value) : null)
const scanJob = computed(() => isTableScan(latestJob.value) ? latestJob.value : null)
const submittingScanId = ref('')
const scanPending = computed(() =>
  (!!submittingScanId.value && submittingScanId.value === selectedId.value) || isModelingActive(scanJob.value))
const analysisRunning = computed(() => isModelingActive(activeOnboarding.value))
const scanOutcome = computed(() => {
  const job = scanJob.value
  if (!job || isModelingActive(job)) return null
  if (job.status === 'completed') return { success: true, message: '扫描表信息成功' }
  if (job.status === 'cancelled') return { success: false, message: '扫描已取消' }
  return { success: false, message: job.error ? `扫描表信息失败：${job.error}` : '扫描表信息失败' }
})
const terminalStatuses=new Set(['completed','completed_with_pending','failed','cancelled'])
function isModelingActive(job?:Record<string,any>|null){return !!job&&!terminalStatuses.has(job.status)}
const modelingBusy=computed(()=>isModelingActive(latestJob.value))
const modelingAction=ref('')
const canCancelModeling=computed(()=>analysisRunning.value&&activeOnboarding.value?.phase!=='publishing'&&activeOnboarding.value?.status!=='cancelling')
const analysisDetail = computed(() => {
  const job = activeOnboarding.value
  if (job?.status === 'cancelling') return '正在停止任务，请稍候。'
  if (job?.phase === 'publishing') return '正在发布本轮结果，请稍候。'
  return stageProgress(job?.phase, job?.details?.stage_done, job?.details?.stage_total)
    || '后台处理中，已扫描的数据表仍可正常查看。'
})
function statusLabel(status:string){return({healthy:'连接正常',unsafe:'账号权限过高',unverified:'等待验证',scan_only:'仅支持扫描'} as Record<string,string>)[status]||status}
function statusTheme(status:string){return status==='healthy'?'success':status==='unsafe'?'danger':'warning'}
function analysisSummary(item:DataSource) {
  const job = relationshipJob(item)
  if (isModelingActive(job)) return { text:phaseLabel(job?.phase), tone:'working' }
  if (!job) return { text:'尚未分析', tone:'muted' }
  if (job.status === 'cancelled') return { text:'分析已取消', tone:'muted' }
  if (job.status === 'failed') return { text:'分析失败', tone:'danger' }
  if (isIncomplete(job)) return { text:'部分未完成', tone:'warning' }
  if (job.status === 'completed_with_pending' || job.phase === 'complete_with_pending') return { text:'有待审核', tone:'warning' }
  return { text:'分析已完成', tone:'success' }
}
function sourceRow(item:DataSource) {
  const type = products.value.find(product => product.id === item.type)?.label || item.type
  return {
    key:item.id, name:item.name, type, meta:type, product:item.type, keywords:type+' '+item.type,
    status:statusLabel(item.status), tone:statusTheme(item.status), count:item.objects, scanned:item.last_scan_at,
    analysis:analysisSummary(item), source:item,
  }
}
const directoryItems = computed(() => sources.value.map(sourceRow))
const filteredSources = computed(() => {
  const term = directorySearch.value.trim().toLowerCase()
  return term ? directoryItems.value.filter(row =>
    row.name.toLowerCase().includes(term) || row.keywords.toLowerCase().includes(term)
  ) : directoryItems.value
})
watch(directorySearch, () => {
  directoryScroll = 0
  directoryGrid.value?.scrollTo(0, 0)
})
async function backToDirectory() {
  const previousId = selectedId.value
  selectedId.value = ''
  activeTab.value = 'tables'
  pageError.value = ''
  await nextTick()
  const grid = directoryGrid.value
  if (!grid) return
  grid.scrollTop = directoryScroll
  const trigger = Array.from(grid.querySelectorAll<HTMLButtonElement>('.source-item')).find(el => el.dataset.key === previousId)
  trigger?.focus({preventScroll: true})
}
async function loadSources(checkJobs=true){
  const items=(await api.get('/datasources')).data as DataSource[]
  await Promise.all(items.map(async item=>{
    const previous = sources.value.find(source => source.id === item.id)
    if (!checkJobs) {
      item.onboarding = previous?.onboarding
      item.relationshipJob = previous?.relationshipJob
      return
    }
    try {
      item.onboarding = (await api.get(`/datasources/${item.id}/onboarding`)).data
    } catch (cause: any) {
      if (cause.response?.status !== 404) throw cause
    }
    if (isTableScan(item.onboarding)) {
      try {
        const job = (await api.get(`/datasources/${item.id}/onboarding`, { params: { relationships_only: true } })).data
        if (!isTableScan(job)) item.relationshipJob = job
      } catch (cause: any) {
        if (cause.response?.status !== 404) throw cause
      }
    }
  }))
  if(disposed)return
  sources.value=items
}
function schedulePoll(){
  if(poller)clearTimeout(poller)
  poller=undefined
  if(disposed||polling||!sources.value.some(s=>isModelingActive(s.onboarding)))return
  poller=setTimeout(()=>void pollActiveJobs(),3000)
}
async function pollActiveJobs(){
  if(disposed||polling)return
  polling=true
  const active=sources.value.filter(s=>isModelingActive(s.onboarding)).map(s=>({id:s.id,job:s.onboarding?.id}))
  let finished=false
  try{
    await Promise.all(active.map(async watched=>{
      try{
        const job=(await api.get(`/datasources/${watched.id}/onboarding`)).data
        const item=sources.value.find(s=>s.id===watched.id)
        if(disposed||!item||item.onboarding?.id!==watched.job)return
        item.onboarding=job;finished ||= !isModelingActive(job)
      }catch(cause:any){
        if(disposed)return
        const item=sources.value.find(s=>s.id===watched.id)
        if(cause.response?.status===404){if(item&&item.onboarding?.id===watched.job)item.onboarding=undefined}
        else pageError.value=cause.response?.data?.detail||'无法更新后台任务状态，将自动重试'
      }
    }))
    if(finished&&!disposed)await loadSources(false)
  }catch(cause:any){if(!disposed)pageError.value=cause.response?.data?.detail||'无法刷新数据源'}
  finally{polling=false;schedulePoll()}
}
watch(()=>sources.value.filter(s=>isModelingActive(s.onboarding)).map(s=>`${s.id}:${s.onboarding?.id}`).join('|'),schedulePoll)

let connectionRequest = 0
async function selectSource(item:DataSource) {
  if (directoryGrid.value) directoryScroll = directoryGrid.value.scrollTop
  const request = ++connectionRequest
  pageError.value = ''
  selectedId.value = item.id
  connectionLoading.value = true
  form.value = {...emptyForm(), type:item.type}
  detectedVersion.value = item.connection?.version || ''
  detectedProduct.value = item.connection?.product || ''
  connectionState.value = 'idle'
  connectionMessage.value = ''
  try {
    const connection = (await api.get(`/datasources/${item.id}/connection`)).data
    if (request !== connectionRequest || selectedId.value !== item.id) return
    form.value = {...emptyForm(), ...connection, type:item.type, password:''}
  } catch(cause:any) {
    if (request === connectionRequest && selectedId.value === item.id) pageError.value = cause.response?.data?.detail || '无法读取数据源连接配置'
  } finally {
    if (request === connectionRequest) connectionLoading.value = false
  }
}
async function sourceCreated(created:any) {
  try {
    await loadSources()
    const item = sources.value.find(source => source.id === created.id)
    if (item) {
      directorySearch.value = ''
      activeTab.value = 'tables'
      await selectSource(item)
    }
  } catch(cause:any) { pageError.value = cause.response?.data?.detail || '无法刷新数据源' }
}
async function testConnection(){if(!selected.value||connectionLoading.value||connectionState.value==='testing')return;const sourceId=selected.value.id;connectionState.value='testing';connectionMessage.value='';pageError.value='';try{const result=(await api.post(`/datasources/${sourceId}/test`)).data;if(selectedId.value!==sourceId)return;detectedVersion.value=result.version||detectedVersion.value;detectedProduct.value=result.product||detectedProduct.value;connectionMessage.value=`连接成功${result.version?` · ${result.version}`:''}`;await loadSources();if(selectedId.value===sourceId)connectionState.value='success'}catch(cause:any){if(selectedId.value!==sourceId)return;connectionState.value='error';connectionMessage.value=cause.response?.data?.detail||cause.message||'连接失败'}}
async function modelingOperation(action:'scan'|'analyze'|'cancel'|'resume'){
  const item=selected.value;if(!item||modelingAction.value)return
  const job=action==='resume'||action==='cancel'?activeOnboarding.value:item.onboarding
  modelingAction.value=action;pageError.value=''
  if (action === 'scan') submittingScanId.value = item.id
  try{
    const path=action==='resume'?`/datasources/${item.id}/onboarding/${job?.id}/resume`:action==='cancel'?`/datasources/${item.id}/onboarding/${job?.id}/cancel`:action==='analyze'?`/datasources/${item.id}/relationships/analyze`:`/datasources/${item.id}/rescan`
    const response = (await api.post(path)).data
    if (action === 'scan' && !isTableScan(item.onboarding)) item.relationshipJob = item.onboarding
    item.onboarding = response
    await loadSources()
  }catch(cause:any){pageError.value=cause.response?.data?.detail||(action==='scan'?'扫描表信息失败':'任务操作失败，请重试')}
  finally {
    submittingScanId.value = ''
    modelingAction.value = ''
  }
}
async function resumeAnalysis(){await modelingOperation('resume')}
async function rescan(){await modelingOperation('scan')}
const analysisConfirmation = ref<{id:string}|null>(null)
function analyzeRelations(){
  if (selected.value && !relationOperationsBusy.value) {
    pageError.value=''
    analysisConfirmation.value = {id:selected.value.id}
  }
}
async function confirmAnalysis(){
  if (!analysisConfirmation.value || analysisConfirmation.value.id !== selected.value?.id) return
  await modelingOperation('analyze')
  if (!pageError.value) analysisConfirmation.value=null
}
async function cancelModeling(){
  await modelingOperation('cancel')
}
function sourceCatalogClient(){
  if(selected.value)return {client:api,path:`/datasources/${encodeURIComponent(selected.value.id)}`}
  return null
}

const tableDetail = ref<any>(null)
const detailLoading = ref(false)
let tableRequest = 0
interface AnalysisScope {table_ids:string[]|null;total:number;selected:number;incremental:number;resumable?:boolean}
const analysisScope=ref<AnalysisScope|null>(null)
const scopeEditing=ref(false),scopeSaving=ref(false),scopeLoading=ref(false),scopeError=ref('')
const scopeMode=ref<'all'|'custom'>('all'),scopeSelection=ref(new Set<string>())
const scopeSummary=computed(()=>{
  if(scopeLoading.value)return '正在读取…'
  const scope=analysisScope.value
  if(!scope)return '—'
  return scope.table_ids===null ? '全部表' : `已选 ${scope.selected} / ${scope.total} 张表`
})
const canBrowse = computed(() => !!selected.value?.objects)
const analysisScopePath='/relationships/analysis-scope'
let scopeRequest=0
async function loadAnalysisScope(){
  const source=sourceCatalogClient()
  const request=++scopeRequest
  if(!source)return
  scopeLoading.value=true
  scopeError.value=''
  try{
    const {data}=await source.client.get<AnalysisScope>(source.path+analysisScopePath)
    if(request===scopeRequest&&source.path===sourceCatalogClient()?.path)analysisScope.value=data
  }catch(reason:any){
    if(request===scopeRequest)scopeError.value=reason.response?.data?.detail||'无法读取关联分析范围'
  }finally{
    if(request===scopeRequest)scopeLoading.value=false
  }
}
function closeTableDrawer() {
  ++tableRequest
  detailLoading.value = false
  tableDetail.value = null
  scopeEditing.value = false
}
watch(() => sourceCatalogClient()?.path, () => {
  connectionExpanded.value = false
  analysisScope.value = null
  scopeLoading.value = false
  closeTableDrawer()
  void loadAnalysisScope()
}, { immediate: true })
watch([relationOperationsBusy, selectedId], ([busy, id], [wasBusy, previousId]) => {
  if (id === previousId && wasBusy && !busy) void loadAnalysisScope()
})
watch([scanPending, selectedId], ([pending, id], [wasPending, previousId]) => {
  if (id === previousId && !pending && wasPending && scanJob.value?.status === 'completed') void tableList.value?.refresh()
})
function setScopeTable(id:string,checked:boolean){
  if(checked)scopeSelection.value.add(id)
  else scopeSelection.value.delete(id)
}
async function editAnalysisScope(){
  const openedFor=sourceCatalogClient()?.path
  if(!analysisScope.value)await loadAnalysisScope()
  if(openedFor!==sourceCatalogClient()?.path)return
  const saved=analysisScope.value?.table_ids
  scopeMode.value=saved ? 'custom' : 'all'
  scopeSelection.value=new Set(saved||[])
  scopeEditing.value=true
}
async function saveAnalysisScope(){
  const source=sourceCatalogClient()
  if(!source||!analysisScope.value||scopeSaving.value||relationOperationsBusy.value)return
  scopeSaving.value=true
  scopeError.value=''
  try{
    const table_ids=scopeMode.value==='all' ? null : [...scopeSelection.value]
    const {data}=await source.client.put<AnalysisScope>(source.path+analysisScopePath,{table_ids})
    if(source.path===sourceCatalogClient()?.path){
      analysisScope.value=data
      scopeEditing.value=false
    }
  }catch(reason:any){
    if(source.path===sourceCatalogClient()?.path)scopeError.value=reason.response?.data?.detail||'保存关联分析范围失败'
  }finally{scopeSaving.value=false}
}
async function openTableDetail(table: {id: string}) {
  const source = sourceCatalogClient()
  if (!source) return
  const request = ++tableRequest
  detailLoading.value = true
  try {
    const { data } = await source.client.get(source.path+'/tables/detail', { params: { table_id:table.id } })
    if (request === tableRequest && source.path === sourceCatalogClient()?.path) tableDetail.value = data
  } catch (reason:any) {
    if (request !== tableRequest) return
    const error = reason.response?.data?.detail || '无法读取表结构'
    if (scopeEditing.value) scopeError.value = error
    else pageError.value = error
  } finally {
    if (request === tableRequest) detailLoading.value = false
  }
}

const relationsLoading = ref(false)
const relationItems=ref<any[]>([]),relationPage=ref(1),relationTotal=ref(0),relationEditing=ref(false),relationBusy=ref(false),relationError=ref('')
const relationStatus=ref<'all'|'accepted'|'pending'|'disabled'>('all')
const relationCounts=ref<Record<string,number>>({all:0,accepted:0,pending:0,disabled:0})
const relationForm=ref<any>({key_pairs:[]}),relationTables=ref<any[]>([]),relationColumns=ref<Record<string,any[]>>({source:[],target:[]})
const knownCardinalities=['1:1','1:N','N:1','N:N']
let relationshipRequest=0
async function loadRelations() {
  const source = sourceCatalogClient()
  if (!source || activeTab.value !== 'relations' || !canBrowse.value) return
  const request = ++relationshipRequest
  relationsLoading.value = true
  try {
    const {data} = await source.client.get(source.path+'/relationships', {
      params: { status:relationStatus.value, page:relationPage.value, page_size:20 },
    })
    if (request !== relationshipRequest || source.path !== sourceCatalogClient()?.path) return
    relationError.value = ''
    relationItems.value = data.items || []
    relationTotal.value = data.total || 0
    relationCounts.value = data.counts || {all:0,accepted:0,pending:0,disabled:0}
  } catch (reason:any) {
    if (request === relationshipRequest) {
      relationItems.value = []
      relationError.value = reason.response?.data?.detail || '无法读取关联关系'
    }
  } finally {
    if (request === relationshipRequest) relationsLoading.value = false
  }
}
watch([selectedId, activeTab, canBrowse], () => {
  ++relationshipRequest
  relationsLoading.value = false
  relationEditing.value = false
  relationStatus.value = 'all'
  relationPage.value = 1
  relationError.value = ''
  relationItems.value = []
  relationTotal.value = 0
  relationCounts.value = {all:0,accepted:0,pending:0,disabled:0}
  void loadRelations()
})
watch([analysisRunning, selectedId], ([running, id], [wasRunning, previousId]) => {
  if (id === previousId && wasRunning && !running) void loadRelations()
})
async function changeRelationStatus(value:string|number){relationStatus.value=value as typeof relationStatus.value;relationPage.value=1;await loadRelations()}
async function searchRelationTables(query=''){
  const source=sourceCatalogClient()
  if(!source)return
  const {data}=await source.client.get(source.path+'/tables',{params:{query,page:1,page_size:100,effective:true}})
  relationTables.value=data.items.map((t:any)=>({label:t.id,value:t.id}))
}
async function relationSide(side:'source'|'target'){
  const source=sourceCatalogClient()
  const id=relationForm.value[side+'_table_id']
  relationColumns.value[side]=id&&source?(await source.client.get(source.path+'/tables/detail',{params:{table_id:id}})).data.columns:[]
}
async function editSourceRelation(r?:any){relationError.value='';relationForm.value=r?JSON.parse(JSON.stringify(r)):{source_table_id:'',target_table_id:'',cardinality:'N:1',key_pairs:[{source:'',target:''}],condition:''};relationEditing.value=true;try{await searchRelationTables();for(const id of [r?.source_table_id,r?.target_table_id].filter(Boolean)){if(!relationTables.value.some(t=>t.value===id))relationTables.value.push({label:id,value:id})}await Promise.all([relationSide('source'),relationSide('target')])}catch(e:any){relationError.value=e.response?.data?.detail||'无法读取表字段'}}
async function saveSourceRelation(){
  const source=sourceCatalogClient()
  if(!source)return
  relationBusy.value=true;relationError.value=''
  try{
    const f=relationForm.value
    const body={source_table_id:f.source_table_id,target_table_id:f.target_table_id,key_pairs:f.key_pairs,cardinality:f.cardinality}
    const path=source.path+'/relationships'
    if(f.id)await source.client.put(`${path}/${encodeURIComponent(f.id)}`,body)
    else await source.client.post(path,body)
    relationEditing.value=false
    await loadRelations()
  }catch(e:any){relationError.value=e.response?.data?.detail||'保存关系失败'}
  finally{relationBusy.value=false}
}
const disablingSourceRelation=ref<any>(null)
async function decideSourceRelation(action:'approve'|'reject'|'disable'|'enable',r?:any){
  const source=sourceCatalogClient()
  const target=r||disablingSourceRelation.value
  if(!source||!target)return
  relationBusy.value=true;relationError.value=''
  try {
    await source.client.post(`${source.path}/relationships/${target.id}/decision`,{action})
    disablingSourceRelation.value=null;relationPage.value=1
    await loadRelations()
  }catch(e:any){relationError.value=e.response?.data?.detail||'关系状态更新失败'}
  finally{relationBusy.value=false}
}
onMounted(async()=>{
  try {
    products.value = (await api.get('/datasource-products')).data
    drivers.value = (await api.get('/settings/database-drivers').catch(() => ({ data: [] }))).data
    await loadSources()
    schedulePoll()
  } catch (cause:any) { pageError.value = cause.response?.data?.detail || '无法加载数据源' }
  finally { initializing.value = false }
})
onUnmounted(()=>{disposed=true;if(poller)clearTimeout(poller)})
</script>

<template>
  <div class="page management-page resource-page datasource-page">
    <header class="studio-header">
      <div class="studio-title">
        <template v-if="selected">
          <t-button shape="square" variant="text" aria-label="返回数据源目录" title="返回数据源目录" @click="backToDirectory">
            <ArrowLeftIcon size="20px" />
          </t-button>
          <h1>
            <ResourceSwitcher label="数据源" :items="directoryItems" :active-key="selectedId"
                              @select="row => selectSource(row.source)" />
          </h1>
          <span class="entry-status" :class="statusTheme(selected.status)">{{ statusLabel(selected.status) }}</span>
        </template>
        <h1 v-else>数据源</h1>
      </div>
      <div class="studio-actions">
        <t-button v-if="selected" variant="outline" @click="connectionExpanded=true">
          <template #icon><LinkIcon /></template>连接详情
        </t-button>
        <DriverManager v-else-if="hasRole('admin')" @loaded="drivers=$event" />
        <t-button v-if="!selected && canCreate" theme="primary" @click="createVisible=true"><template #icon><AddIcon aria-hidden="true" /></template>添加数据源</t-button>
      </div>
    </header>
    <t-alert v-if="pageError" theme="error" :message="pageError" closable @close="pageError=''" />
    <section v-if="!selected" class="source-directory" aria-label="数据源目录">
      <div class="catalog-heading">
        <h2 class="directory-label">全部数据源 <span>{{ filteredSources.length }}</span></h2>
        <t-input v-model="directorySearch" clearable placeholder="搜索数据源" aria-label="搜索数据源">
          <template #prefix-icon><SearchIcon /></template>
        </t-input>
      </div>
      <div ref="directoryGrid" class="source-grid">
        <article v-for="item in filteredSources" :key="item.key" class="source-card">
          <button type="button" class="source-item" :data-key="item.key" @click="selectSource(item.source)">
            <span class="card-heading" :class="{ 'has-actions': canManage || canDelete }">
              <span class="engine"><DatabaseIcon :type="item.product" /></span>
              <span class="entry-status" :class="item.tone">{{ item.status }}</span>
            </span>
            <strong class="entry-name" :title="item.name">{{ item.name }}</strong>
            <span class="card-meta">
              <span>{{ item.type }}</span>
              <span v-if="isTableScan(item.source.onboarding) && isModelingActive(item.source.onboarding)">扫描中…</span>
              <span v-else-if="item.scanned" :title="'最近扫描 '+new Date(item.scanned).toLocaleString()">
                扫描于 {{ directoryTime(item.scanned) }}
              </span>
            </span>
            <span class="card-footer">
              <span>{{ item.count == null ? '—' : item.count + ' 张表' }}</span>
              <span class="entry-analysis" :class="item.analysis.tone" :title="item.analysis.text">
                {{ item.analysis.tone === 'working' ? '分析中' : item.analysis.text }}
              </span>
            </span>
          </button>
          <t-popup v-if="canManage || canDelete" trigger="click" placement="bottom-right" destroy-on-close
                   :visible="actionSourceId === item.key" @visible-change="toggleActions(item.key, $event)"
                   :overlay-inner-style="{padding: '4px'}">
            <button type="button" class="card-more" :aria-label="item.name + '的更多操作'"
                    :aria-expanded="actionSourceId === item.key" title="更多操作"
                    :aria-controls="actionSourceId === item.key ? 'source-actions-' + item.key : undefined"
                    @keydown.tab.exact="focusActions($event, item.key)" @keydown.esc="closeActions">
              <EllipsisIcon aria-hidden="true" />
            </button>
            <template #content>
              <div :id="'source-actions-' + item.key" class="card-actions" role="group"
                   :aria-label="item.name + '的操作'" @keydown.esc="closeActions">
                <button v-if="canManage" type="button" @click="openRenameSource(item.source)">
                  <EditIcon aria-hidden="true" />编辑名称
                </button>
                <button v-if="canDelete" type="button" class="remove" @click="openDeleteSource(item.source)">
                  <DeleteIcon aria-hidden="true" />删除
                </button>
              </div>
            </template>
          </t-popup>
          <button v-if="item.analysis.tone === 'working'" type="button" class="quick-progress"
                  @click="openProgress(item.source)">查看进度</button>
        </article>
        <div v-if="!filteredSources.length" class="directory-empty" role="status">
          <t-loading v-if="initializing" text="正在加载…" />
          <template v-else-if="directorySearch">
            没有匹配的数据源
            <t-button variant="text" theme="primary" @click="directorySearch=''">清除筛选</t-button>
          </template>
          <template v-else>
            <DataBaseIcon size="34px" aria-hidden="true" />
            <strong>暂无可用数据源</strong>
            <span v-if="canCreate">点击「添加数据源」配置数据库连接。</span>
          </template>
        </div>
      </div>
    </section>
    <section v-else class="source-form-panel studio-panel">
      <div class="studio-tabs" role="group" aria-label="数据源管理">
        <button type="button" :aria-pressed="activeTab==='tables'" @click="activeTab='tables'">数据表 <span>{{ selected.objects ?? 0 }}</span></button>
        <button type="button" :aria-pressed="activeTab==='relations'" @click="activeTab='relations'">关联关系</button>
        <button v-if="canManage" type="button" :aria-pressed="activeTab==='dictionary'" @click="activeTab='dictionary'">数据字典</button>
      </div>
      <div class="task-panel">
        <template v-if="activeTab==='tables'">
          <div v-if="scanPending" class="scan-activity" role="progressbar" aria-label="正在扫描表信息"></div>
          <SourceTableList ref="tableList" :source-id="selected.id" :can-browse="canBrowse"
                           @detail="openTableDetail" @error="pageError=$event">
            <div class="scan-info">
              <span v-if="scanPending" role="status">正在获取最新表结构…</span>
              <span v-else-if="scanOutcome" class="scan-outcome" :role="scanOutcome.success ? 'status' : 'alert'"
                    :class="{success:scanOutcome.success, 'error-text':!scanOutcome.success && scanJob?.status!=='cancelled'}">{{ scanOutcome.message }}</span>
              <span v-else>{{ selected?.last_scan_at ? '最近扫描 ' + directoryTime(selected.last_scan_at) : '尚无扫描记录' }}</span>
              <small v-if="selected?.last_scan_at && (scanOutcome || scanPending)" class="compact-time">最近扫描 {{ directoryTime(selected.last_scan_at) }}</small>
            </div>
            <t-button v-if="canManage" variant="outline" aria-label="重新扫描表信息"
                      :aria-busy="scanPending" :loading="scanPending" :disabled="relationOperationsBusy" @click="rescan">
              <template v-if="!scanPending" #icon><RefreshIcon/></template>
              {{ scanPending ? '正在扫描表信息' : '重新扫描' }}
            </t-button>
          </SourceTableList>
        </template>
        <section v-else-if="activeTab==='relations'" class="relations-workspace">
          <t-alert v-if="relationError" theme="error" :message="relationError" />
          <div class="relation-tools">
            <div v-if="canManage" class="scope-line">
              <span>分析与问数范围</span>
              <strong class="analysis-scope-summary">{{ scopeSummary }}</strong>
              <t-button variant="text" theme="primary" size="small" aria-label="修改关联分析范围"
                        :disabled="relationOperationsBusy || scopeLoading || !canBrowse" @click="editAnalysisScope">修改</t-button>
              <span v-if="scopeError" class="error-text">{{ scopeError }}</span>
            </div>
            <div class="tool-actions">
              <t-button v-if="canManage" theme="primary" :disabled="relationOperationsBusy || !canBrowse" @click="editSourceRelation()">添加关联关系</t-button>
              <t-button v-if="canManage" variant="outline" :disabled="relationOperationsBusy" :loading="modelingAction==='analyze'" @click="analyzeRelations">AI构建关联关系</t-button>
            </div>
          </div>
          <section v-if="activeOnboarding" class="task-state" aria-label="任务执行情况">
            <div class="task-info">
              <div class="task-phase">
                <RelationIcon aria-hidden="true" /><strong>关联分析</strong>
                <t-tag variant="light" :theme="analysisRunning ? 'primary' : activeOnboarding.status === 'failed' ? 'danger' : analysisIncomplete ? 'warning' : activeOnboarding.status==='cancelled' ? 'default' : 'success'">
                  {{ analysisRunning ? '进行中' : activeOnboarding.status === 'cancelled' ? '已取消' : activeOnboarding.status === 'failed' ? '失败' : analysisIncomplete ? '部分未完成' : '已结束' }}
                </t-tag>
                <span v-if="activeOnboarding.status === 'cancelled'" class="resource-note">已有生效关联保持可用。</span>
                <span v-else>{{ phaseLabel(activeOnboarding.phase) }}</span>
                <template v-if="canManage">
                  <t-button v-if="(activeOnboarding.status==='failed'||analysisIncomplete)&&activeOnboarding.details?.checkpoint_ref" variant="text" theme="primary" size="small" :loading="modelingAction==='resume'" :disabled="relationOperationsBusy" @click="resumeAnalysis">继续上次分析</t-button>
                  <t-button v-if="analysisRunning" theme="danger" variant="text" size="small" :loading="modelingAction==='cancel'||activeOnboarding.status==='cancelling'" :disabled="!canCancelModeling||!!modelingAction" @click="cancelModeling">取消任务</t-button>
                </template>
              </div>
              <p v-if="analysisRunning">{{ analysisDetail }}</p>
              <p v-if="!analysisRunning && analysisIncomplete && activeOnboarding.details?.relationships_updated">已发布本轮确认的关联。可继续处理未完成批次。</p>
              <p v-if="activeOnboarding.error" class="error-text">{{ activeOnboarding.error }}</p>
            </div>
            <t-button variant="text" theme="primary" size="small" @click="openProgress()">
              查看进度<ChevronRightIcon aria-hidden="true" />
            </t-button>
          </section>
          <t-tabs :value="relationStatus" @change="changeRelationStatus"><t-tab-panel value="all" :label="`全部 ${relationCounts.all||0}`" /><t-tab-panel value="accepted" :label="`已生效 ${relationCounts.accepted||0}`" /><t-tab-panel value="pending" :label="`待审核 ${relationCounts.pending||0}`" /><t-tab-panel value="disabled" :label="`已停用 ${relationCounts.disabled||0}`" /></t-tabs>
          <div class="relation-list"><RelationshipCard v-for="r in relationItems" :key="r.id" :source-table="r.source_table_id" :target-table="r.target_table_id" :source-fields="r.source_columns" :target-fields="r.target_columns" :cardinality="r.cardinality" :status="r.status" :reason="r.decision_reason" :busy="relationOperationsBusy||relationBusy" :can-manage="canManage" @edit="editSourceRelation(r)" @decision="action=>action==='disable'?disablingSourceRelation=r:decideSourceRelation(action,r)" /><t-loading v-if="relationsLoading" text="正在读取关联关系…" /><div v-else-if="!relationItems.length" class="empty-list">暂无关联关系</div></div>
          <t-pagination v-if="relationTotal" v-model="relationPage" :total="relationTotal" :page-size="20"
                        :show-page-size="false" @current-change="loadRelations" />
        </section>
        <SourceDictionary v-else-if="canManage" :key="selected.id" :source-id="selected.id" />
      </div>
    </section>

    <t-dialog v-model:visible="connectionExpanded" destroy-on-close header="连接详情" width="min(650px, 94vw)" :footer="false">
      <t-loading v-if="connectionLoading" text="正在读取连接…" />
      <template v-else>
        <dl class="connection-facts">
          <div><dt>数据库地址</dt><dd>{{ form.host || '—' }}</dd></div>
          <div><dt>{{ form.type==='oracle' ? '服务名（Service Name）' : '数据库名' }}</dt><dd>{{ form.database || '—' }}</dd></div>
          <div><dt>用户名</dt><dd>{{ form.username || '—' }}</dd></div>
          <div><dt>数据库版本</dt><dd>{{ [detectedProduct,detectedVersion].filter(Boolean).join(' ') || '连接测试后自动识别' }}</dd></div>
          <div><dt>端口</dt><dd>{{ form.port || '—' }}</dd></div>
          <div><dt>Schema</dt><dd>{{ form.schema_name || '默认' }}</dd></div>
          <div><dt>Catalog</dt><dd>{{ form.catalog || '默认' }}</dd></div>
          <div v-if="form.compatibility_mode"><dt>兼容模式</dt><dd>{{ form.compatibility_mode }}</dd></div>
          <div v-if="form.type==='jdbc'"><dt>JDBC 驱动</dt><dd>{{ drivers.find(d=>d.id===form.driver_id)?.name || '默认驱动' }}</dd></div>
        </dl>
        <div v-if="connectionState!=='idle'" class="connection-result" role="status" :class="connectionState">
          <span class="result-dot"></span><strong>{{connectionState==='testing'?'正在测试连接':connectionMessage}}</strong>
        </div>
        <div class="form-actions">
          <t-button variant="outline" @click="connectionExpanded=false">关闭</t-button>
          <t-button theme="primary" :loading="connectionState==='testing'" @click="testConnection">测试连接</t-button>
        </div>
      </template>
    </t-dialog>
    <t-dialog :visible="!!renamingSource" header="编辑数据源名称" width="min(440px, 94vw)" :footer="false"
              :close-on-overlay-click="!renameBusy" :close-btn="!renameBusy" :close-on-esc-keydown="!renameBusy"
              destroy-on-close @opened="renameInput?.focus()" @close="renamingSource = null">
      <div class="rename-source">
        <label>数据源名称
          <t-input ref="renameInput" v-model="renameValue" placeholder="填写数据源名称"
                   :maxlength="200" :disabled="renameBusy" @change="renameError = ''" @enter="renameSource"
                   :status="!renameValue.trim() || renameError ? 'error' : 'default'"
                   :tips="!renameValue.trim() ? '请输入数据源名称' : renameError" />
        </label>
        <div class="form-actions">
          <t-button variant="outline" :disabled="renameBusy" @click="renamingSource = null">取消</t-button>
          <t-button theme="primary" :loading="renameBusy" :disabled="!canSaveName" @click="renameSource">保存</t-button>
        </div>
      </div>
    </t-dialog>
    <DeleteResourceDialog kind="数据源" :name="deletingSource?.name || ''" :busy="deletionBusy"
                          :error="deletionError" @confirm="deleteSource" @cancel="deletingSource = null" />
    <DataSourceCreateDialog v-model:visible="createVisible" :products="products" :drivers="drivers" @created="sourceCreated" />

    <t-drawer lazy destroy-on-close :close-btn="!scopeSaving" :close-on-esc-keydown="!scopeSaving" :close-on-overlay-click="!scopeSaving"
              :visible="scopeEditing || !!tableDetail || detailLoading" :footer="false" size="min(1040px, 96vw)"
              :header="tableDetail || detailLoading ? '表结构详情' : `${selected?.name||''} · 关联分析范围`" @close="closeTableDrawer">
      <div v-if="scopeEditing && selected" v-show="!tableDetail && !detailLoading" class="drawer-body management-controls">
        <div class="scope-toolbar">
          <t-radio-group v-model="scopeMode" :disabled="scopeSaving">
            <t-radio value="all">全部表</t-radio>
            <t-radio value="custom">指定表</t-radio>
          </t-radio-group>
          <span v-if="scopeMode==='custom'" role="status">已选 {{ scopeSelection.size }} 张表</span>
          <span>保存后，新的查询仅使用范围内的数据表。</span>
        </div>
        <t-alert v-if="scopeError" theme="error" :message="scopeError" />
        <SourceTableList :source-id="selected.id" :can-browse="canBrowse" :scope-mode="scopeMode" :selection="scopeSelection"
                         :saving="scopeSaving" @toggle="setScopeTable" @detail="openTableDetail" @error="scopeError=$event" />
        <div class="scope-toolbar">
          <t-button variant="outline" :disabled="scopeSaving" @click="closeTableDrawer">取消</t-button>
          <t-button theme="primary" :loading="scopeSaving"
                    :disabled="!analysisScope || relationOperationsBusy || (scopeMode==='custom' && !scopeSelection.size)"
                    @click="saveAnalysisScope">保存分析范围</t-button>
        </div>
      </div>
      <t-loading v-if="detailLoading" text="正在读取表结构…" />
      <div v-else-if="tableDetail" class="schema-detail management-controls"><t-button variant="text" @click="tableDetail=null">← 返回表目录</t-button><div class="schema-title"><h3>{{ [tableDetail.schema,tableDetail.name].filter(Boolean).join('.') }}</h3><p>{{ tableDetail.description||'暂无表说明' }}</p></div><div class="column-table"><div class="column-head"><span>字段</span><span>类型</span><span>可空</span><span>说明</span></div><div v-for="column in tableDetail.columns||[]" :key="column.name" class="column-line"><code>{{ column.name }}</code><span>{{ column.raw_type||column.type }}</span><span>{{ column.nullable?'是':'否' }}</span><span>{{ column.description||column.comment||'—' }}</span></div></div><div class="constraint-grid"><article><h4>主键</h4><pre>{{ JSON.stringify(tableDetail.primary_keys||[],null,2) }}</pre></article><article><h4>唯一约束</h4><pre>{{ JSON.stringify(tableDetail.unique_constraints||[],null,2) }}</pre></article><article><h4>外键</h4><pre>{{ JSON.stringify(tableDetail.foreign_keys||[],null,2) }}</pre></article><article><h4>索引</h4><pre>{{ JSON.stringify(tableDetail.indexes||[],null,2) }}</pre></article></div></div>
    </t-drawer>
    <t-dialog v-model:visible="relationEditing" :header="relationForm.id?'编辑关联关系':'添加关联关系'" width="min(800px, 94vw)" :footer="false" :close-on-overlay-click="!relationBusy" :close-btn="!relationBusy" :close-on-esc-keydown="!relationBusy">
      <div class="relation-editor management-controls">
        <t-alert v-if="relationError" theme="error" :message="relationError" />
        <div class="form-grid"><label>来源表<t-select v-model="relationForm.source_table_id" filterable :options="relationTables" @search="searchRelationTables" @change="relationSide('source')" /></label><label>目标表<t-select v-model="relationForm.target_table_id" filterable :options="relationTables" @search="searchRelationTables" @change="relationSide('target')" /></label><label>关联基数<t-select v-model="relationForm.cardinality" :options="knownCardinalities.map(v=>({label:v,value:v}))" placeholder="请选择明确基数" /></label></div>
        <h3>关联条件</h3><div v-for="(pair,i) in relationForm.key_pairs" :key="i" class="pair-row"><t-select v-model="pair.source" filterable :options="relationColumns.source.map(c=>({label:c.name,value:c.name}))" /><span>=</span><t-select v-model="pair.target" filterable :options="relationColumns.target.map(c=>({label:c.name,value:c.name}))" /><t-button variant="text" :disabled="relationForm.key_pairs.length===1" @click="relationForm.key_pairs.splice(i,1)">移除</t-button></div>
        <t-button :disabled="relationForm.key_pairs.length>=8" @click="relationForm.key_pairs.push({source:'',target:''})">添加字段对</t-button>
        <div class="form-actions"><t-button :disabled="relationBusy" @click="relationEditing=false">取消</t-button><t-button :loading="relationBusy" :disabled="relationOperationsBusy||!knownCardinalities.includes(relationForm.cardinality)||!relationForm.source_table_id||!relationForm.target_table_id||relationForm.key_pairs.some((p:any)=>!p.source||!p.target)" theme="primary" @click="saveSourceRelation">保存并生效</t-button></div>
      </div>
    </t-dialog>
    <t-dialog :visible="!!analysisConfirmation" header="确认使用 AI 构建关联关系" :confirm-btn="{content:'确认分析',loading:modelingAction==='analyze'}" :cancel-btn="{disabled:!!modelingAction}" :close-btn="!modelingAction" :close-on-overlay-click="!modelingAction" :close-on-esc-keydown="!modelingAction" @confirm="confirmAnalysis" @cancel="analysisConfirmation=null" @close="analysisConfirmation=null"><p v-if="analysisScope?.incremental">将为 {{ analysisScope.incremental }} 张新增或结构已变化的表提取关键词，在 {{ analysisScope.selected }} 张已选表内召回。原有关系保留。</p><p v-else-if="analysisScope">将使用最近保存的表结构，分析 {{ analysisScope.selected }} / {{ analysisScope.total }} 张表。</p><p v-else>将使用最近一次保存的表结构分析关联关系。</p><p>分析期间可取消。已确认的关系会发布，未完成范围的原生效关系会保留。</p><t-alert v-if="pageError" theme="error" :message="pageError" /></t-dialog>
    <t-dialog :visible="!!disablingSourceRelation" header="停用关联关系" :confirm-btn="{content:'确认停用',theme:'danger',loading:relationBusy}" @confirm="decideSourceRelation('disable')" @close="disablingSourceRelation=null">停用后不再进入正式本体，后续重新分析也不会恢复为已生效或待审核；可以在“已停用”中重新启用。</t-dialog>
  </div>
  <RelationshipProgressDrawer v-if="progressTarget" :visible="true" v-bind="progressTarget" @update:visible="visible=>{if(!visible)progressTarget=undefined}" />

</template>

<style scoped>
.source-directory, .task-panel {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
}
.source-directory { min-height: 282px; }
.catalog-heading, .card-heading, .card-meta, .card-footer, .relation-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.catalog-heading { flex-wrap: wrap; margin: 0 0 14px; }
.catalog-heading :deep(.t-input__wrap) { max-width: 290px; flex: 1 1 170px; }
.directory-label { margin: 0; font-size: 15px; font-weight: 600; }
.directory-label span { margin-left: 8px; font-size: 14px; color: var(--semora-muted); font-weight: 500; }
.source-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  align-content: start;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 18px;
  padding-block: 3px 12px;
  overflow: auto;
  scrollbar-width: thin;
  scrollbar-color: #bdcce1 transparent;
}
.source-grid .directory-empty { grid-column: 1 / -1; }
.source-card {
  position: relative;
  border-radius: 14px;
  background: white;
  border: 1px solid var(--semora-line);
  box-shadow: 0 2px 4px #142b4b08;
  transition: box-shadow .18s, border-color .18s;
}
.source-card:hover, .source-card:focus-within {
  border-color: #a6befb;
  box-shadow: 0 4px 14px #19427c10;
}
.source-item {
  display: block;
  width: 100%;
  padding: 19px 20px 0;
  border: 0;
  border-radius: inherit;
  outline-offset: -3px;
  background: none;
  color: inherit;
  text-align: left;
  font: inherit;
  cursor: pointer;
}
.card-heading.has-actions { padding-right: 36px; }
.card-more {
  position: absolute;
  top: 25px;
  right: 12px;
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  padding: 0;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #526580;
  font-size: 21px;
  cursor: pointer;
}
.card-more:hover, .card-more[aria-expanded=true] {
  background: #eef4ff;
  color: var(--semora-green);
}
.card-actions button {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 9px 14px;
  border: 0;
  border-radius: 5px;
  color: var(--semora-ink);
  background: transparent;
  font: inherit;
  white-space: nowrap;
  cursor: pointer;
}
.card-actions button:hover { background: #f1f6ff; }
.card-actions button.remove { color: #c9353f; }
.card-actions button.remove:hover { background: #fff1f0; }
.card-actions .t-icon { font-size: 16px; }
.rename-source label { display: grid; gap: 8px; color: var(--semora-ink); }
.rename-source .form-actions { margin-top: 26px; }
.source-item:hover .entry-name { color: var(--semora-green); }
.engine {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: 11px;
  background: #ebf2ff;
  --database-icon-size: 25px;
}
.entry-name {
  display: block;
  margin: 14px 0 4px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 16px;
  line-height: 24px;
  font-weight: 620;
}
.card-meta { line-height: 21px; font-size: 13px; color: var(--semora-muted); }
.card-meta > span:first-child { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.card-meta > span + span { flex: none; font-size: 12px; font-variant-numeric: tabular-nums; }
.card-footer {
  min-height: 46px;
  border-top: 1px solid #e9eef6;
  margin-top: 18px;
  font-size: 13px;
  color: #566d8b;
}
.entry-analysis.working { margin-left: auto; padding-right: 68px; }
.entry-analysis.working::before {
  display: inline-block;
  content: '';
  width: 7px;
  height: 7px;
  margin-right: 6px;
  border-radius: 50%;
  background: currentColor;
}
.quick-progress {
  position: absolute;
  bottom: 6px;
  right: 12px;
  height: 34px;
  padding: 0 8px;
  border: 0;
  border-radius: 6px;
  background: white;
  color: var(--semora-green);
  font-size: 13px;
  cursor: pointer;
}
.quick-progress:hover { background: #f1f6ff; }
.task-panel { position: relative; overflow: auto; }
.task-state {
  display: flex;
  align-items: center;
  gap: 8px 12px;
  margin-bottom: 12px;
  padding: 6px 12px;
  border-radius: 8px;
  background: #f5f8fd;
  font-size: 13px;
  line-height: 22px;
  color: #496282;
  overflow-wrap: anywhere;
}
.task-phase > svg { color: var(--semora-green); font-size: 17px; }
.task-phase strong { font-weight: 600; }
.task-phase .t-tag { min-height: 20px; }
.task-state > .t-button { min-height: 32px; font-size: 13px; }
.scan-info, .scope-line { color: var(--semora-muted); font-size: 13px; overflow-wrap: anywhere; }
.compact-time { display: block; margin-top: 2px; font-size: 12px; }
.relations-workspace { flex: 1; min-height: 160px; overflow: auto; padding: 18px 22px; }
.relation-tools, .scope-line, .tool-actions, .form-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.form-actions { justify-content: flex-end; }
.relation-tools { margin-bottom: 12px; }
.relations-workspace :deep(.t-pagination) { flex-wrap: wrap; gap: 8px; }
.scope-line strong { color: var(--semora-ink); }
.connection-facts { overflow-wrap: anywhere; margin-bottom: 16px; border-radius: 9px; }
.connection-facts {
  background: #f7f9fd;
  border-bottom: 1px solid var(--semora-line);
  padding: 18px 20px;
}
.connection-facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0,1fr));
  gap: 16px 24px;
  margin: 0;
  font-size: 14px;
  line-height: 22px;
}
.connection-facts dt { color: var(--semora-muted); font-size: 13px; }
.connection-facts dd { margin: 4px 0 0; }
.connection-result {
  display: flex; align-items: center; gap: 9px; padding: 11px 12px;
  margin: 0 0 12px; border-radius: 8px; font-size: 13px; line-height: 1.65;
}
.connection-result strong { font-weight: 550; }
.connection-result.success { color: #087b49; background: #ecfaf3; }
.connection-result.error { color: #b4232d; background: #fff0f1; }
.connection-result.testing { color: #315b8d; background: #f0f5fb; }
.result-dot { background: currentColor; width: 7px; height: 7px; border-radius: 50%; }
.task-info { flex: 1; min-width: 0; }
.task-phase { display: flex; align-items: center; flex-wrap: wrap; gap: 5px 12px; min-height: 32px; }
.task-phase .t-tag { border-radius: 5px; }
.task-phase .t-button { margin-left: auto; font-size: 13px; }
.task-state p { margin: 4px 0 0; color: var(--semora-muted); }
.scan-outcome.success { color: #087859; }
.scan-activity {
  width: 100%;
  height: 3px;
  position: absolute;
  inset: 0 0 auto;
  border-radius: 3px;
  overflow: hidden;
  background: #e5edff;
}
.scan-activity::after {
  content: '';
  display: block;
  height: 100%;
  width: 38%;
  border-radius: inherit;
  background: var(--semora-green);
  animation: scan-sweep 1.3s ease-in-out infinite;
}
@keyframes scan-sweep {
  from { transform: translateX(-100%); }
  to { transform: translateX(264%); }
}
@media (prefers-reduced-motion: reduce) {
  .scan-activity::after { animation: none; width: 100%; opacity: .45; }
}
.task-state .error-text, .error-text { color: #c9353f; }
.form-grid, .constraint-grid { display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 18px 20px; }
.form-grid label { display: flex; flex-direction: column; gap: 8px; font-weight: 600; color: #243c5a; }
.drawer-body, .schema-detail, .relation-editor { padding: 4px 8px 20px; overflow-wrap: anywhere; }
.scope-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.scope-toolbar { margin: 12px 0; }
.scope-toolbar > span { color: var(--semora-muted); }
.column-table { border: 1px solid var(--semora-line); border-radius: 10px; overflow: hidden; margin-bottom: 18px; }
.column-head, .column-line { display: grid; gap: 12px; align-items: center; border-top: 1px solid var(--semora-line); }
.column-head, .column-line { grid-template-columns: 1.2fr 1fr .5fr 1.8fr; padding: 11px 14px; }
.column-head { border-top: 0; min-height: 42px; background: #f5f7fb; font-weight: 600; color: #526b88; }
.schema-title { padding: 16px 0; }
.schema-title h3 { margin: 0; }
.schema-title p { color: var(--semora-muted); }
.constraint-grid { gap: 12px; margin-top: 18px; }
.constraint-grid article { border: 1px solid var(--semora-line); border-radius: 10px; padding: 14px; }
.constraint-grid h4 { margin: 0 0 8px; }
.constraint-grid pre { max-height: 180px; overflow: auto; white-space: pre-wrap; color: #526b88; }
.relation-list { display: flex; flex-direction: column; margin: 14px 0 18px; }
.empty-list { text-align: center; color: var(--semora-muted); padding: 55px 20px; }
.pair-row { display: grid; grid-template-columns: minmax(0,1fr) 22px minmax(0,1fr) 66px; gap: 10px; align-items: center; margin-bottom: 10px; }
.relation-editor .form-actions { margin-top: 24px; }
@media (max-width: 760px) {
  .form-grid, .constraint-grid { grid-template-columns: minmax(0,1fr); }
  .drawer-body, .schema-detail, .relation-editor { padding-inline: 0; }
  .column-line, .column-head { gap: 6px; padding-inline: 7px; font-size: 12px; }
}
@container directory (min-width: 1350px) {
  .source-grid { grid-template-columns: repeat(4,minmax(0,1fr)); }
}
@container directory (max-width: 925px) {
  .source-grid { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 14px; }
}
@container directory (max-width: 650px) {
  .source-item { padding: 15px 14px 0; }
  .card-more { top: 21px; right: 6px; }
  .task-state { padding: 8px 12px; }
  .task-phase { gap: 5px 8px; }
  .relations-workspace { padding: 12px; }
}
@container directory (max-width: 560px) {
  .source-grid { grid-template-columns: minmax(0,1fr); }
  .catalog-heading :deep(.t-input__wrap) { max-width: none; }
}
</style>
