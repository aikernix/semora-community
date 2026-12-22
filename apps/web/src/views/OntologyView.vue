<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api } from '../api'
import RelationshipProgressDrawer from '../components/RelationshipProgressDrawer.vue'
import { phaseLabel, stageProgress } from '../relationshipProgress'
import { hasRole } from '../auth'
import DeleteResourceDialog from '../components/DeleteResourceDialog.vue'
import { ontologyNames } from '../ontologyNames'
import { fieldPairs, mappingCondition, type FieldPair } from '../relationshipCondition'
import ResourceSwitcher from '../components/ResourceSwitcher.vue'
import DomainDirectory from '../components/DomainDirectory.vue'
import DomainBindings from '../components/DomainBindings.vue'
import DomainBindingNode from '../components/DomainBindingNode.vue'
import { directoryTime } from '../directoryTime'
import DomainKnowledge from '../modules/knowledge/DomainKnowledge.vue'
import { AddIcon, ChevronLeftIcon, ChevronRightIcon, LayersIcon, LinkIcon, RelationIcon } from 'tdesign-icons-vue-next'
import DatabaseIcon from '../components/DatabaseIcon.vue'
import RelationshipCard from '../components/RelationshipCard.vue'

const mayCreate = hasRole('data_steward','admin')
const mayRename = computed(() => hasRole('data_steward', 'admin'))
const mayDelete = computed(() => hasRole('admin'))
const initializing=ref(true)
type DomainSummary = { name:string; domain:string; status:string; updatedAt?:string }
const domains = ref<DomainSummary[]>([])
const selectedDomain = ref('')
const tab = ref<'bindings' | 'pairs'>('bindings')
const loadingRelations = ref(false)
const knowledge = ref<InstanceType<typeof DomainKnowledge>>()
const showModelDetails = ref(false)
const directoryItems = computed(() => domains.value.map(item => {
  const configured = item.status === 'configured'
  return {
    key:item.domain, name:item.name, group:configured ? '已配置' : '待配置',
    configured, keywords:item.domain, meta:item.updatedAt ? directoryTime(item.updatedAt) : undefined,
  }
}))
const activeItem = computed(() => directoryItems.value.find(item => item.key === selectedDomain.value))
// Refresh the list after a binding changes without reloading the editor or its analysis jobs.
let summaryRequest = 0
async function refreshSummary() {
  const request = ++summaryRequest
  try {
    const {data} = await api.get<DomainSummary[]>('/ontology/configurations')
    if (request === summaryRequest) {
      domains.value = data
      if (selectedDomain.value && !activeItem.value) backToList()
    }
  } catch {
    if (request === summaryRequest) error.value = '已保存变更，业务域列表刷新失败，请刷新页面。'
  }
}
watch(selectedDomain, () => { showModelDetails.value = false })
const ontology = ref<any>(null)
const dataSources = ref<any[]>([])
const names = computed(()=>ontologyNames(ontology.value,dataSources.value))
const sourcePackages = ref<Record<string, any>>({})
const sourcePickerVisible = ref(false)
const sourceToAdd = ref('')
const unbindingSource = ref<any>(null)
const domainRelationRows = ref<any[]>([])
const relationFilter = ref('all')
const editingDomainRelationId = ref('')
const reviewCounts = computed(() => Object.fromEntries(['accepted','pending','disabled'].map(status=>[status,domainRelationRows.value.filter(row=>row.status===status).length])))
const pairKey=(a:string,b:string)=>JSON.stringify([a,b].sort())
const selectedPairKey=ref('')
const pairPickerVisible=ref(false)
const crossJobs=ref<Record<string,any>>({})
const startingPair=ref('')
const analysisConfirmation=ref<any>(null)
const cancellingPair=ref('')
const terminalJob=(job:any)=>!job||['completed','completed_with_pending','failed','cancelled'].includes(job.status)
const sourcePairs=computed(()=>boundSources.value.flatMap((left,index)=>boundSources.value.slice(index+1).map(right=>{
  const key=pairKey(left.id,right.id)
  const rows=domainRelationRows.value.filter(row=>pairKey(sourceOf(row.relation.from),sourceOf(row.relation.to))===key)
  return {key,left,right,rows,job:crossJobs.value[key],counts:Object.fromEntries(['accepted','pending','disabled'].map(status=>[status,rows.filter(row=>row.status===status).length]))}
})).filter(pair=>pair.job || pair.rows.length))
const registeredPairs = computed(() => new Set(sourcePairs.value.map(pair => pair.key)))
const availablePairPartners = (sourceId: string) => crossSources.value.filter(
  source => source.id !== sourceId && !registeredPairs.value.has(pairKey(sourceId, source.id)),
)
const pairLeftOptions = computed(() => crossSources.value.filter(source => availablePairPartners(source.id).length > 0))
const pairRightOptions = computed(() => availablePairPartners(crossLeft.value))
const canAddPair = computed(() => !!crossLeft.value && pairRightOptions.value.some(source => source.id === crossRight.value))
const selectedPair=computed(()=>sourcePairs.value.find(pair=>pair.key===selectedPairKey.value))
const pairRows=computed(()=>selectedPair.value?.rows||[])
const pairCounts=computed(()=>selectedPair.value?.counts||{})
const visibleRelations = computed(() => pairRows.value.filter(row=>relationFilter.value==='all'||row.status===relationFilter.value))
const relationPage=ref(1)
const pagedRelations=computed(()=>visibleRelations.value.slice((relationPage.value-1)*20,relationPage.value*20))
const pairObjects=computed(()=>(ontology.value?.objects||[]).filter((obj:any)=>selectedPair.value&&[selectedPair.value.left.id,selectedPair.value.right.id].includes(obj.dataSourceId)))
const knownCardinalities=['1:1','1:N','N:1','N:N']
const crossLeft = ref('')
const crossRight = ref('')
let crossTimer: ReturnType<typeof setTimeout> | undefined
const saving = ref(false)
const error = ref('')
const message = ref('')
const relationVisible = ref(false)
const relationIndex = ref(-1)
const relationDraft = ref<any>({})
const relationError = ref('')
const relationPairs=ref<FieldPair[]>([])
const pairMappingMode=ref(true)
const extraCondition=ref('')
const advancedConditions=ref(false)
const conditionPreview=computed(()=>names.value.display(mappingCondition(relationDraft.value.from,relationDraft.value.to,relationPairs.value)))
function setRelationFields(relation:any){
  const pairs=fieldPairs(relation.condition,relation.from,relation.to)
  pairMappingMode.value=!relation.condition||!!pairs
  relationPairs.value=pairs||[{source:'',target:''}]
  extraCondition.value='';advancedConditions.value=!pairMappingMode.value
}
function resetRelationFields(){setRelationFields({...relationDraft.value,condition:''})}
const deletingRelation = ref<any>(null)
const createVisible = ref(false)
const creating = ref(false)
const createError = ref('')
const newDomain = ref({ name: '', domain: '' })
type DomainTarget = Pick<DomainSummary, 'domain' | 'name'>
const renamingDomain = ref<DomainTarget | null>(null)
const renameInput = ref<{ focus: () => void }>()
const renameValue = ref('')
const renameError = ref('')
const deletingDomain = ref<DomainTarget | null>(null)
const deletionBusy = ref(false)
const deletionError = ref('')
const busy = computed(() => initializing.value || saving.value || knowledge.value?.saving ||
  creating.value || deletionBusy.value || !!startingPair.value || !!cancellingPair.value)
const canSaveName = computed(() => mayRename.value && !busy.value && !!renameValue.value.trim() &&
  renameValue.value.trim() !== renamingDomain.value?.name)
function openRename(domain: string) {
  const item = domains.value.find(row => row.domain === domain)
  if (!item || !mayRename.value || busy.value) return
  renamingDomain.value = { domain, name: item.name }
  renameValue.value = item.name
  renameError.value = ''
}
async function renameDomain() {
  const domain = renamingDomain.value?.domain
  if (!domain || !canSaveName.value) return
  const version = loadVersion
  saving.value = true
  renameError.value = ''
  try {
    const { data } = await api.patch<{ domain: string; name: string }>(
      `/ontology/domains/${encodeURIComponent(domain)}`, { name: renameValue.value.trim() },
    )
    if (version !== loadVersion) return
    const item = domains.value.find(row => row.domain === domain)
    if (data.domain !== domain || !item) {
      renameError.value = '业务域信息已变化，请刷新后重试'
      return
    }
    item.name = data.name
    renamingDomain.value = null
    void refreshSummary()
  } catch (cause: any) {
    if (version !== loadVersion) return
    const detail = cause.response?.data?.detail
    renameError.value = typeof detail === 'string' ? detail : '修改业务域名称失败，请检查名称后重试'
  } finally { saving.value = false }
}

function openDeleteDomain(domain: string) {
  const item = domains.value.find(row => row.domain === domain)
  if (!item || !mayDelete.value || busy.value) return
  deletionError.value = ''
  deletingDomain.value = { domain, name: item.name }
}
async function deleteDomain() {
  const item = deletingDomain.value
  if (!item || deletionBusy.value || !mayDelete.value) return
  deletionBusy.value = true
  deletionError.value = ''
  try {
    await api.delete(`/ontology/domains/${encodeURIComponent(item.domain)}`)
  } catch (cause: any) {
    deletionError.value = cause.response?.data?.detail || '删除业务域失败'
    return
  } finally { deletionBusy.value = false }
  deletingDomain.value = null
  domains.value = domains.value.filter(row => row.domain !== item.domain)
  void refreshSummary()
  message.value = `已删除业务域「${item.name}」。`
}
let loadVersion = 0

function mapped(value: any) {
  return { ...value, relations: value.relations || [], objects: (value.objects || []).map((object: any) => ({
    ...object, dataSourceId: object.dataSourceId || value.dataSourceId || '',
  })) }
}
function editable(value: any) {
  const { knowledgeBaseIds, version, dataSourceId, ...configuration } = value
  return configuration
}
let catalogRequest: ReturnType<typeof fetchSourceCatalog> | undefined
async function loadDomains() {
  const request = ++summaryRequest
  const items = await api.get<DomainSummary[]>('/ontology/configurations')
  if (request !== summaryRequest) return
  domains.value = items.data
  if (selectedDomain.value && !activeItem.value) backToList()
  catalogRequest = undefined
  if (!selectedDomain.value) {
    sourcePackages.value = {}
  } else {
    await loadCatalog()
  }
}

// The full catalog is used only by the unrestricted editor. Share it across quick switches.
async function fetchSourceCatalog() {
  const {data: sources} = await api.get('/datasources')
  const packages: Record<string, any> = {}
  await Promise.all(sources.map(async (source:any) => {
    try { packages[source.id] = (await api.get(`/datasources/${source.id}/source-ontology`)).data }
    catch (reason: any) { if (reason.response?.status !== 404) throw reason }
  }))
  return { sources, packages }
}
async function loadCatalog() {
  const request = catalogRequest ??= fetchSourceCatalog()
  try {
    const catalog = await request
    if (request !== catalogRequest) return
    dataSources.value = catalog.sources
    sourcePackages.value = catalog.packages
  } catch (reason) {
    if (request === catalogRequest) catalogRequest = undefined
    throw reason
  }
}
const boundSourceIds = computed(() => new Set([
  ...(ontology.value?.sourcePackageRefs || []).map((item: any) => item.dataSourceId),
  ...(ontology.value?.objects || []).map((item: any) => item.dataSourceId || ontology.value?.dataSourceId),
].filter(Boolean)))
function modelingStatus(id: string) {
  return isModeledSource(id) ? '建模已完成' : sourcePackages.value[id]?.status === 'stale' ? '需更新' : '尚未完成建模'
}
function isModeledSource(sourceId: string) {
  return ['ready', 'ready_with_pending'].includes(sourcePackages.value[sourceId]?.status)
}
const crossSources = computed(() => dataSources.value.filter(source => boundSourceIds.value.has(source.id) && isModeledSource(source.id)))
const boundSources = computed(() => dataSources.value.filter(source => boundSourceIds.value.has(source.id)))
const mappedObjectCount = computed(() => ontology.value?.objects?.length || 0)
const availableSources = computed(() => dataSources.value.filter(source =>
  !boundSourceIds.value.has(source.id) && isModeledSource(source.id)))
const canBindSource = computed(() => availableSources.value.some(source => source.id === sourceToAdd.value))
watch([relationFilter,selectedPairKey],()=>relationPage.value=1)
watch(()=>visibleRelations.value.length,total=>relationPage.value=Math.min(relationPage.value,Math.max(1,Math.ceil(total/20))))
function openSourcePicker() { sourceToAdd.value = ''; sourcePickerVisible.value = true }
async function bindSource(sourceId: string) {
  const source = availableSources.value.find(source => source.id === sourceId)
  if (saving.value || !source) return
  saving.value = true; error.value = ''
  try { ontology.value = mapped((await api.post(`/ontology/configurations/${selectedDomain.value}/sources/${sourceId}`)).data); await loadDomainRelations(); sourcePickerVisible.value = false; sourceToAdd.value = ''; message.value = '数据源已添加到当前业务域。'; void refreshSummary() }
  catch (reason: any) { error.value = reason.response?.data?.detail || '绑定数据源失败' }
  finally { saving.value = false }
}
async function loadDomainRelations() {
  const domain=selectedDomain.value,version=loadVersion
  const result=(await api.get(`/ontology/configurations/${domain}/relationships`)).data
  if(domain===selectedDomain.value&&version===loadVersion)domainRelationRows.value=result.items||[]
}
async function unbindSource() {
  const source=unbindingSource.value
  if(!source)return
  saving.value=true;error.value=''
  try {
    ontology.value=mapped((await api.delete(`/ontology/configurations/${selectedDomain.value}/sources/${source.id}`)).data)
    if(crossLeft.value===source.id)crossLeft.value=''
    if(crossRight.value===source.id)crossRight.value=''
    unbindingSource.value=null
    await loadDomainRelations()
    crossJobs.value = Object.fromEntries(Object.entries(crossJobs.value).filter(([, job]) =>
      job.datasource_id !== source.id && job.peer_datasource_id !== source.id))
    if(!selectedPair.value)selectedPairKey.value=''
    message.value='已解除当前业务域的绑定，相关跨库关系已移除。数据源本身保留。'
    void refreshSummary()
  } catch(reason:any){error.value=reason.response?.data?.detail||'解除绑定失败'}
  finally{saving.value=false}
}
async function reviewRelation(row:any,action:string) {
  saving.value=true;error.value=''
  try{
    ontology.value=mapped((await api.post(`/ontology/configurations/${selectedDomain.value}/relationships/${row.id}/decision`,{action})).data)
    await loadDomainRelations();message.value='关联关系已更新。';void refreshSummary()
  }catch(reason:any){error.value=reason.response?.data?.detail||'关系更新失败'}
  finally{saving.value=false}
}
function editReviewRelation(row:any) {
  openRelation(ontology.value.relations.findIndex((r:any)=>r.name===row.relation.name))
  relationDraft.value=JSON.parse(JSON.stringify(row.relation))
  relationDraft.value.condition=names.value.display(row.relation.condition)
  setRelationFields(row.relation)
  editingDomainRelationId.value=row.id
}
function openPair(pair:any){selectedPairKey.value=pair.key;relationFilter.value='all'}
function openPairPicker(){error.value='';crossLeft.value='';crossRight.value='';pairPickerVisible.value=true}
const progressTarget = ref<{ title:string; mode:'cross'; load:()=>Promise<any> }>()
function openProgress(pair:any) {
  if (!pair.job?.id) return
  const domain = encodeURIComponent(selectedDomain.value), job = encodeURIComponent(pair.job.id)
  progressTarget.value = {title:`${pair.left.name} ↔ ${pair.right.name}`,mode:'cross',
    load:async () => (await api.get(`/ontology/configurations/${domain}/cross-source-analysis/${job}/progress`)).data}
}
function canAnalyze(pair:any){return !saving.value&&!startingPair.value&&terminalJob(pair.job)&&[pair.left.id,pair.right.id].every(id=>crossSources.value.some(s=>s.id===id))}
function requestAnalysis(pair:any){if(canAnalyze(pair)){error.value='';analysisConfirmation.value=pair}}
async function resumeCrossAnalysis(pair:any){
  if(!pair.job||!canAnalyze(pair))return
  const domain=selectedDomain.value,version=loadVersion,id=pair.job.id
  startingPair.value=pair.key;error.value=''
  try{
    const job=(await api.post(`/datasources/${pair.job.datasource_id}/onboarding/${id}/resume`)).data
    if(domain!==selectedDomain.value||version!==loadVersion)return
    crossJobs.value[pair.key]=job;message.value='已继续上次跨源分析。';void pollCross()
  }catch(reason:any){if(domain===selectedDomain.value)error.value=reason.response?.data?.detail||'继续分析失败'}
  finally{if(domain===selectedDomain.value&&version===loadVersion)startingPair.value=''}
}
function pairState(pair:any){return pair.job?.status==='cancelling'?'正在取消':!terminalJob(pair.job)?'正在分析':pair.job?.status==='cancelled'?'已取消':pair.job?.status==='failed'?'分析失败':(pair.job?.details?.technical_incomplete||pair.job?.details?.research_pending)?'部分分析未完成':pair.counts.pending?`待审核 ${pair.counts.pending}`:pair.rows.length?'已有关联':pair.job?'已分析':'未分析'}
function canCancel(pair:any){return !terminalJob(pair.job)&&pair.job.phase!=='publishing'&&pair.job.status!=='cancelling'&&!cancellingPair.value}
async function cancelCrossAnalysis(pair:any){
  if(!canCancel(pair))return
  const domain=selectedDomain.value,version=loadVersion,id=pair.job.id
  cancellingPair.value=pair.key;error.value=''
  try{
    const job=(await api.post(`/ontology/configurations/${domain}/cross-source-analysis/${id}/cancel`)).data
    if(domain!==selectedDomain.value||version!==loadVersion)return
    if(crossJobs.value[pair.key]?.id===id)crossJobs.value[pair.key]=job
    message.value=job.status==='cancelled'?'分析已取消，原有已生效关系保留。':terminalJob(job)?'分析任务已结束。':'正在取消分析，请稍候。'
    void pollCross()
  }catch(reason:any){if(domain===selectedDomain.value&&version===loadVersion)error.value=reason.response?.data?.detail||'取消分析失败'}
  finally{if(domain===selectedDomain.value&&version===loadVersion)cancellingPair.value=''}
}
async function pollCross() {
  if(crossTimer)clearTimeout(crossTimer)
  const domain=selectedDomain.value,version=loadVersion
  const jobs=Object.entries(crossJobs.value).filter(([,job])=>!terminalJob(job))
  let finished=false
  await Promise.all(jobs.map(async([key,job])=>{
    try{
      const result=(await api.get(`/ontology/configurations/${domain}/cross-source-analysis/${job.id}`)).data
      if(domain!==selectedDomain.value||version!==loadVersion)return
      if(crossJobs.value[key]?.id!==job.id || terminalJob(crossJobs.value[key])&&!terminalJob(result))return
      crossJobs.value[key]=result
      if(terminalJob(result)){finished=true;if(result.error)error.value=result.error}
    }catch(reason:any){if(domain===selectedDomain.value&&version===loadVersion)error.value=reason.response?.data?.detail||'无法读取跨源分析状态'}
  }))
  if(domain!==selectedDomain.value||version!==loadVersion)return
  if(finished){
    try{const result=await api.get(`/ontology/configurations/${domain}`);if(domain!==selectedDomain.value||version!==loadVersion)return;ontology.value=mapped(result.data);await loadDomainRelations()}
    catch(reason:any){if(version===loadVersion)error.value=reason.response?.data?.detail||'无法更新关联结果'}
    if(version!==loadVersion)return
  }
  if(Object.values(crossJobs.value).some(job=>!terminalJob(job)))crossTimer=setTimeout(()=>void pollCross(),1500)
}
async function analyzeCrossSource(left=crossLeft.value,right=crossRight.value) {
  if(!left||!right||left===right||startingPair.value)return
  const reanalyze = !!analysisConfirmation.value
  if(!reanalyze && !canAddPair.value)return
  const domain=selectedDomain.value,version=loadVersion,key=pairKey(left,right)
  startingPair.value=key;error.value=''
  try{
    const job=(await api.post(`/ontology/configurations/${domain}/cross-source-analysis`,{left_source_id:left,right_source_id:right,...(reanalyze ? { mode: 'reanalyze' } : {})})).data
    if(domain!==selectedDomain.value||version!==loadVersion)return
    crossJobs.value[key]=job;pairPickerVisible.value=false;analysisConfirmation.value=null;message.value='已开始分析所选两个数据源的关联。';void pollCross()
  }catch(reason:any){if(domain===selectedDomain.value)error.value=reason.response?.data?.detail||'无法启动跨源分析'}
  finally{if(domain===selectedDomain.value&&version===loadVersion)startingPair.value=''}
}
function crossMessage(job: any) {
  const details = job.details || {}
  const parts = [phaseLabel(job.phase, true)]
  const count = stageProgress(job.phase, details.stage_done, details.stage_total)
  if (count) parts.push(count)
  if (details.shared_keyword_count !== undefined) parts.push(`双边关键词 ${details.shared_keyword_count} 个`)
  if (details.cross_candidate_pairs !== undefined) parts.push(`候选表对 ${details.cross_candidate_pairs} 组`)
  if (details.accepted !== undefined) parts.push(`已生效 ${details.accepted} 条`)
  if (details.research_pending) parts.push(`待复核 ${details.research_pending} 项`)
  return parts.join(' · ')
}
function selectDomain(domain: string) {
  if (domain === selectedDomain.value || busy.value || !domains.value.some(item => item.domain === domain)) return
  selectedDomain.value = domain
  void loadDomain()
}

function resetWorkspace() {
  ++loadVersion
  if(crossTimer)clearTimeout(crossTimer)
  crossJobs.value={};selectedPairKey.value='';pairPickerVisible.value=false;startingPair.value='';analysisConfirmation.value=null;cancellingPair.value=''
  ontology.value = null
  progressTarget.value = undefined
  loadingRelations.value = false
  domainRelationRows.value=[]
  relationFilter.value='all'
  unbindingSource.value=null
  sourcePickerVisible.value = false
  relationVisible.value = false
  deletingRelation.value = null
  message.value = ''
  error.value = ''
}

function backToList() {
  selectedDomain.value = ''
  tab.value = 'bindings'
  resetWorkspace()
}

async function loadDomain() {
  const domain = selectedDomain.value
  if (!domain) return
  resetWorkspace()
  const version = loadVersion
  loadingRelations.value = true
  try {
    const [configuration] = await Promise.all([
      api.get(`/ontology/configurations/${domain}`),
      loadCatalog(),
    ])
    const result = configuration.data
    if (version === loadVersion && domain === selectedDomain.value) {
      ontology.value = mapped(result)
      await loadDomainRelations()
      if (version !== loadVersion || domain !== selectedDomain.value) return
      const jobs=(await api.get(`/ontology/configurations/${domain}/cross-source-analysis`)).data.items||[]
      if(version!==loadVersion||domain!==selectedDomain.value)return
      crossJobs.value=Object.fromEntries(jobs.map((job:any)=>[pairKey(job.datasource_id,job.peer_datasource_id),job]));void pollCross()
    }
  } catch (reason: any) {
    if (version === loadVersion) error.value = reason.response?.data?.detail || '无法读取本体配置'
  } finally {
    if (version === loadVersion) loadingRelations.value = false
  }
}
async function load() {
  initializing.value = true
  backToList()
  domains.value = []
  try { await loadDomains() }
  catch (reason: any) { error.value = reason.response?.data?.detail || '无法读取业务域' }
  finally { initializing.value=false }
}
function openCreate() {
  newDomain.value = { name: '', domain: '' }
  createError.value = ''
  createVisible.value = true
}
async function createDomain() {
  const domain = newDomain.value.domain.trim()
  const name = newDomain.value.name.trim()
  if (!name || !/^[a-z][a-z0-9_]{1,99}$/.test(domain)) {
    createError.value = '请填写业务域名称；标识为2～100位小写字母、数字或下划线，并以字母开头。'
    return
  }
  creating.value = true
  createError.value = ''
  try {
    await api.post('/ontology/domains', { name, domain })
    createVisible.value = false
    await load()
    message.value = `业务域「${name}」已创建，点击业务域即可进入工作区。`
  } catch (reason: any) { createError.value = reason.response?.data?.detail || '创建业务域失败' }
  finally { creating.value = false }
}
function objectOf(name: string) { return ontology.value?.objects.find((object: any) => object.name === name) }
function tableLabel(name: string) {
  const object = objectOf(name)
  return object ? `${object.label || object.table} · ${object.table}` : name
}
function sourceOf(name: string) { return objectOf(name)?.dataSourceId || '' }
function relationColumns(relation:any,side:'source'|'target'){
  const pairs=fieldPairs(relation.condition,relation.from,relation.to)
  const object=objectOf(side==='source'?relation.from:relation.to)
  if(pairs)return pairs.map(pair=>object?.properties.find((p:any)=>p.name===pair[side])?.column||pair[side])
  return relation.metadata?.relationshipRecord?.[side+'_columns']||[]
}
function sourceLabel(name: string) {
  return dataSources.value.find(source => source.id === sourceOf(name))?.name || sourceOf(name) || '未配置数据源'
}
function openRelation(index = -1) {
  editingDomainRelationId.value=''
  relationIndex.value = index
  relationDraft.value = index < 0
    ? { name: `r_${Array.from(crypto.getRandomValues(new Uint8Array(16)),value=>value.toString(16).padStart(2,'0')).join('')}`, label: '手动添加的关联', from: pairObjects.value.find((o:any)=>o.dataSourceId===selectedPair.value?.left.id)?.name||'', to:pairObjects.value.find((o:any)=>o.dataSourceId===selectedPair.value?.right.id)?.name||'', cardinality: 'N:1', joinType: 'many_to_one', condition: '', optional: false }
    : JSON.parse(JSON.stringify(ontology.value.relations[index]))
  relationError.value = ''
  setRelationFields(relationDraft.value)
  relationDraft.value.condition=names.value.display(relationDraft.value.condition)
  relationVisible.value = true
}
async function saveConfiguration(value: any) {
  const domain = selectedDomain.value
  if (!value || value.domain !== domain) throw new Error('业务域标识不能在编辑过程中更改')
  const result = (await api.put(`/ontology/configurations/${domain}`, value)).data
  if (domain === selectedDomain.value) {
    ontology.value = mapped(result)
  }
  await loadDomains()
  if (domain !== selectedDomain.value) return
  await loadDomainRelations()
  message.value = '本体配置已保存，新查询立即使用；已开始的查询保留原配置。'
}
async function saveRelation() {
  if(pairMappingMode.value&&relationPairs.value.some(pair=>!pair.source||!pair.target)){
    relationError.value='请为每一行选择完整的来源字段和目标字段。';return
  }
  if(pairMappingMode.value&&(new Set(relationPairs.value.map(pair=>pair.source)).size!==relationPairs.value.length||new Set(relationPairs.value.map(pair=>pair.target)).size!==relationPairs.value.length)){
    relationError.value='字段映射不能重复，请检查每一行。';return
  }
  const condition=pairMappingMode.value
    ? [mappingCondition(relationDraft.value.from,relationDraft.value.to,relationPairs.value),extraCondition.value.trim()?`(${names.value.internal(extraCondition.value.trim())})`:''].filter(Boolean).join(' AND ')
    : names.value.internal(relationDraft.value.condition.trim())
  const relation = { ...relationDraft.value, name: relationDraft.value.name.trim(), label:relationDraft.value.label?.trim()||'手动添加的关联', condition }
  if (!/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(relation.name) || !relation.from || !relation.to || !relation.condition) {
    relationError.value = '请选择两端表并补齐字段映射。'
    return
  }
  if(!sourceOf(relation.from)||!sourceOf(relation.to)||sourceOf(relation.from)===sourceOf(relation.to)){
    relationError.value='请选择两个不同数据源的表；同源关系请在数据源页面维护。';return
  }
  if(!knownCardinalities.includes(relation.cardinality)){relationError.value='请先选择明确的关联基数。';return}
  if (ontology.value.relations.some((item: any, index: number) => index !== relationIndex.value && item.name === relation.name)) {
    relationError.value = '保存失败，请重新打开弹窗后重试。'
    return
  }
  const cardinalities: Record<string, string> = { '1:1': 'one_to_one', '1:N': 'one_to_many', 'N:1': 'many_to_one', 'N:N': 'many_to_many' }
  if (relationIndex.value < 0 || relation.cardinality !== ontology.value.relations[relationIndex.value].cardinality) {
    relation.joinType = cardinalities[relation.cardinality]
  }
  const relations = [...ontology.value.relations]
  if (relationIndex.value < 0) relations.push(relation)
  else relations[relationIndex.value] = relation
  saving.value = true
  relationError.value = ''
  try {
    if(editingDomainRelationId.value){
      ontology.value=mapped((await api.put(`/ontology/configurations/${selectedDomain.value}/relationships/${editingDomainRelationId.value}`,relation)).data)
      await loadDomainRelations();message.value='跨库关系已保存并生效。'
    }else await saveConfiguration({ ...editable(ontology.value), relations })
    relationVisible.value = false
  } catch (reason: any) { relationError.value = reason.response?.data?.detail || reason.message || '关系保存失败' }
  finally { saving.value = false }
}
async function deleteRelation() {
  if (!deletingRelation.value) return
  const row=domainRelationRows.value.find(row=>row.relation.name===deletingRelation.value.name)
  if(row)await reviewRelation(row,'disable')
  if(!error.value)deletingRelation.value=null
}
onMounted(load)
onUnmounted(() => {
  ++loadVersion
  ++summaryRequest
  if (crossTimer) clearTimeout(crossTimer)
})
</script>

<template>
  <div class="page management-page resource-page ontology-page">
    <header class="studio-header">
      <div class="studio-title">
        <template v-if="selectedDomain">
          <button type="button" class="domain-back" aria-label="返回业务域列表" :disabled="busy" @click="backToList">
            <ChevronLeftIcon aria-hidden="true" /><span>业务域</span>
          </button>
          <span class="domain-divider" aria-hidden="true">/</span>
        </template>
        <h1>
          <ResourceSwitcher v-if="activeItem" label="业务域" :items="directoryItems" :active-key="selectedDomain"
                            :groups="['已配置','待配置']" :disabled="busy" @select="selectDomain($event.key)" />
          <template v-else>业务域</template>
        </h1>
        <span v-if="activeItem" class="entry-status" :class="activeItem.configured ? 'success' : 'muted'">{{ activeItem.group }}</span>
      </div>
      <div class="studio-actions">
        <t-button v-if="ontology && (boundSources.length || mappedObjectCount)" variant="outline"
                  aria-haspopup="dialog" :aria-expanded="showModelDetails" @click="showModelDetails=true">
          <template #icon><LayersIcon /></template>建模详情
        </t-button>
        <t-button v-if="!selectedDomain && mayCreate" theme="primary" :disabled="busy" @click="openCreate">
          <template #icon><AddIcon /></template>新建业务域
        </t-button>
      </div>
    </header>
    <t-alert v-if="error" theme="error" :message="names.text(error)" />
    <t-alert v-if="message" theme="success" :message="message" closable @close="message = ''" />
    <KeepAlive v-if="!initializing && domains.length">
      <DomainDirectory v-if="!selectedDomain" :items="directoryItems" :disabled="busy"
                       :can-rename="mayRename" :can-delete="mayDelete"
                       @select="selectDomain" @rename="openRename" @delete="openDeleteDomain" />
    </KeepAlive>
    <div v-if="initializing || (!ontology && (selectedDomain || (!domains.length && error)))" class="studio-panel domain-loading">
      <t-loading v-if="!error" text="正在读取业务域…" />
      <t-button v-else variant="text" theme="primary" @click="activeItem ? loadDomain() : load()">重新加载业务域</t-button>
    </div>
    <div v-else-if="!domains.length" class="studio-panel domain-start">
      <template v-if="mayCreate">
        <RelationIcon/>
        <h2>创建第一个业务域</h2>
        <p>添加数据源并绑定知识库，让问数使用这个业务域的表、关联关系和业务口径。</p>
        <t-button theme="primary" @click="openCreate">创建业务域</t-button>
      </template>
      <p v-else>暂无可管理的业务域。</p>
    </div>
    <section v-else-if="ontology && selectedDomain" class="studio-panel" :class="{ 'binding-panel':tab==='bindings' }" :aria-label="ontology.name">
      <div class="studio-tabs" role="group" aria-label="业务域配置">
        <button type="button" :aria-pressed="tab==='bindings'" @click="tab='bindings'">绑定资源</button>
        <button type="button" :aria-pressed="tab==='pairs'" @click="tab='pairs'">跨源关联</button>
      </div>
      <div v-show="tab==='bindings'" class="source-package-panel">
        <DomainBindings :source-count="boundSources.length" :knowledge-count="knowledge?.count ?? 0">
          <template #sources>
            <section class="sources binding-group" aria-label="已绑定数据源">
              <header class="binding-heading">
                <h3>数据源</h3><span class="count">{{ boundSources.length }}</span>
                <t-button v-if="hasRole('data_steward','admin')" size="small"
                          variant="text" theme="primary" aria-label="＋ 添加数据源" :disabled="saving" @click="openSourcePicker">
                  <template #icon><AddIcon aria-hidden="true" /></template>添加
                </t-button>
              </header>
              <ul v-if="boundSources.length" class="binding-stack">
                <li v-for="source in boundSources" :key="source.id" class="package-row">
                  <DomainBindingNode :title="source.name"
                    :meta="[source.type, modelingStatus(source.id)].filter(Boolean).join(' · ')"
                    :details="{'数据库类型':source.type || '—', '对象数':sourcePackages[source.id]?.object_count ?? '—',
                              '关系数':sourcePackages[source.id]?.relation_count ?? '—', '状态':modelingStatus(source.id)}">
                    <DatabaseIcon :type="source.type" />
                    <template #actions="{ close }">
                      <t-button variant="text" theme="danger" :disabled="saving" @click="close(); unbindingSource=source">解除绑定</t-button>
                    </template>
                  </DomainBindingNode>
                </li>
              </ul>
              <div v-else class="binding-stack"><p class="binding-empty">还没有添加数据源</p></div>
            </section>
          </template>
          <template #knowledge>
            <DomainKnowledge ref="knowledge" :key="selectedDomain" :domain="selectedDomain" :name="ontology.name"
                             :manage="hasRole('data_steward','admin')" @saved="refreshSummary" />
          </template>
        </DomainBindings>
      </div>
      <section v-if="tab==='pairs'" class="model-panel" :key="selectedPair?.key">
        <div v-if="loadingRelations" class="domain-loading"><t-loading text="正在读取跨源关联…" /></div>
        <template v-else-if="!selectedPair">
          <header class="section-heading">
            <h3>数据源之间的关联</h3>
            <t-button v-if="sourcePairs.length || boundSources.length > 1"
                      theme="primary" :disabled="!pairLeftOptions.length || saving || !!startingPair" @click="openPairPicker">
              <template #icon><AddIcon /></template>新增关联
            </t-button>
          </header>
          <ul v-if="sourcePairs.length" class="bound-list" aria-label="数据源之间的关联">
            <li v-for="pair in sourcePairs" :key="pair.key" class="source-pair-card">
              <div class="pair-info">
                <LinkIcon aria-hidden="true" />
                <div>
                  <strong>{{ pair.left.name }} <span aria-hidden="true">⇄</span> {{ pair.right.name }}</strong>
                  <span class="table-status" :class="{ running: !terminalJob(pair.job), failed: pair.job?.status === 'failed',
                    pending: terminalJob(pair.job) && pair.counts.pending && pair.job?.status !== 'failed',
                    ready: terminalJob(pair.job) && !pair.counts.pending && pair.rows.length && pair.job?.status !== 'failed' }">{{ pairState(pair) }}</span>
                </div>
              </div>
              <div class="binding-actions">
                <t-button v-if="pair.job" theme="primary" variant="text" @click="openProgress(pair)">查看进度</t-button>
                <t-button variant="outline" @click="openPair(pair)">
                  <template #icon><ChevronRightIcon aria-hidden="true"/></template>查看关联关系
                </t-button>
              </div>
            </li>
          </ul>
          <p v-else class="empty-list">{{ crossSources.length < 2 ? '至少两个数据源完成建模后，才能配置跨源关联。' : '尚未配置跨源关联，仍可单独查询各数据源。' }}</p>
        </template>
        <div v-else class="pair-detail management-controls">
          <div class="pair-heading">
            <t-button variant="text" aria-label="返回跨源关联" title="返回跨源关联" @click="selectedPairKey=''">
              <template #icon><ChevronLeftIcon/></template>返回
            </t-button>
            <h3>{{ selectedPair.left.name }} ⇄ {{ selectedPair.right.name }}</h3>
            <span class="table-status" :class="{running:!terminalJob(selectedPair.job)}">{{ pairState(selectedPair) }}</span>
          </div>
          <div class="pair-toolbar">
            <t-button theme="primary" :disabled="saving || !terminalJob(selectedPair.job)" @click="openRelation()">添加关联关系</t-button>
            <t-button variant="outline" :loading="startingPair===selectedPair.key" :disabled="!canAnalyze(selectedPair)"
                      @click="requestAnalysis(selectedPair)">AI构建关联关系</t-button>
            <t-button v-if="selectedPair.job?.details?.checkpoint_ref && (selectedPair.job?.status === 'failed' ||
                       (selectedPair.job?.status === 'completed_with_pending' && (selectedPair.job?.details?.technical_incomplete ||
                       selectedPair.job?.details?.research_pending)))"
                      variant="outline" :loading="startingPair===selectedPair.key" :disabled="!canAnalyze(selectedPair)"
                      @click="resumeCrossAnalysis(selectedPair)">继续上次分析</t-button>
            <t-button v-if="!terminalJob(selectedPair.job)" theme="danger" :loading="cancellingPair===selectedPair.key || selectedPair.job.status==='cancelling'"
                      :disabled="!canCancel(selectedPair)" @click="cancelCrossAnalysis(selectedPair)">
              {{ selectedPair.job.phase==='publishing' ? '正在发布结果' : selectedPair.job.status==='cancelling' ? '正在取消' : '取消任务' }}
            </t-button>
          </div>
            <div v-if="!terminalJob(selectedPair.job)" class="pair-job-info">
              <p>{{ crossMessage(selectedPair.job) }} <t-button variant="text" theme="primary" size="small" @click="openProgress(selectedPair)">查看进度</t-button></p>
            </div>
            <t-alert v-else-if="selectedPair.job?.details?.technical_incomplete || selectedPair.job?.details?.research_pending" theme="warning" :message="selectedPair.job?.details?.relationships_updated ? '已发布本轮确认的关联，未完成范围可续跑。' : '部分范围未完成，原生效关系保留。'" />
            <t-alert v-else-if="selectedPair.job?.error" theme="error" :message="names.text(selectedPair.job.error)" />
            <p v-else-if="selectedPair.job?.completed_at" class="pair-job-info">最近分析 <time :datetime="selectedPair.job.completed_at">{{ new Date(selectedPair.job.completed_at).toLocaleString() }}</time></p>
            <t-tabs v-model="relationFilter"><t-tab-panel value="all" :label="`全部 ${pairRows.length}`" /><t-tab-panel value="accepted" :label="`已生效 ${pairCounts.accepted||0}`" /><t-tab-panel value="pending" :label="`待审核 ${pairCounts.pending||0}`" /><t-tab-panel value="disabled" :label="`已停用 ${pairCounts.disabled||0}`" /></t-tabs>
            <t-button v-if="selectedPair.job && terminalJob(selectedPair.job)" variant="text" theme="primary" size="small" @click="openProgress(selectedPair)">查看进度</t-button>
            <div class="relation-list"><RelationshipCard v-for="{relation,id,status,decision_reason} in pagedRelations" :key="id" :source-table="objectOf(relation.from)?.table||names.display(relation.from)" :target-table="objectOf(relation.to)?.table||names.display(relation.to)" :source-fields="relationColumns(relation,'source')" :target-fields="relationColumns(relation,'target')" :source-label="sourceLabel(relation.from)" :target-label="sourceLabel(relation.to)" :cardinality="relation.cardinality" :status="status" :reason="names.text(decision_reason)" :condition="names.display(relation.condition)" :optional="relation.optional" :busy="saving||!terminalJob(selectedPair.job)" @edit="editReviewRelation({id,status,relation})" @decision="action=>action==='disable'?deletingRelation=relation:reviewRelation({id,status,relation},action)" /><div v-if="!visibleRelations.length" class="empty-list">{{ pairRows.length ? '当前状态下没有关联关系。' : '暂无表间关联，可点击「添加关联关系」手动添加。' }}</div></div>
            <t-pagination v-if="visibleRelations.length > 20" v-model="relationPage" :total="visibleRelations.length" :page-size="20" />
        </div>
      </section>
    </section>
    <t-dialog v-model:visible="showModelDetails" header="建模详情" :footer="false" width="min(540px,94vw)">
      <section id="model-details" class="model-details" aria-label="建模详情">
        <p>{{ mappedObjectCount }} 个表映射<template v-if="sourcePairs.length || reviewCounts.accepted"> · {{ reviewCounts.accepted || 0 }} 条已生效跨源关系</template></p>
        <dl v-if="boundSources.length">
          <div v-for="source in boundSources" :key="source.id">
            <dt>{{ source.name }}</dt>
            <dd>{{ sourcePackages[source.id]?.object_count ?? '—' }} 个对象</dd>
            <dd>{{ sourcePackages[source.id]?.relation_count ?? '—' }} 条关系</dd>
          </div>
        </dl>
      </section>
    </t-dialog>
    <t-dialog :visible="!!analysisConfirmation" header="确认使用 AI 构建关联关系" :confirm-btn="{content:'确认分析',loading:!!startingPair}" :cancel-btn="{disabled:!!startingPair}" :close-btn="!startingPair" :close-on-overlay-click="!startingPair" :close-on-esc-keydown="!startingPair" @confirm="analyzeCrossSource(analysisConfirmation.left.id,analysisConfirmation.right.id)" @close="analysisConfirmation=null" @cancel="analysisConfirmation=null">
      <p>将按两个数据源各自的选表范围分析“{{analysisConfirmation?.left.name}}”与“{{analysisConfirmation?.right.name}}”之间的关联。分析可能需要几分钟并消耗模型额度。</p><p>分析期间可取消，原有已生效关系保持可用。已确认的结果会发布，未完成范围可续跑。</p><t-alert v-if="error" theme="error" :message="error" />
    </t-dialog>
    <t-dialog v-model:visible="pairPickerVisible" header="新增库间关联" :footer="false" width="520px" :close-on-overlay-click="!startingPair" :close-btn="!startingPair">
      <div class="domain-form management-controls"><p>选择当前业务域已绑定的两个数据源进行关联分析，结果在跨源关联中查看。</p><t-alert v-if="error" theme="error" :message="error" />
        <label>数据源 A<t-select v-model="crossLeft" filterable :disabled="!!startingPair" :options="pairLeftOptions.map(source=>({value:source.id,label:source.name}))" @change="crossRight = ''" /></label>
        <label>数据源 B<t-select v-model="crossRight" filterable :disabled="!!startingPair || !crossLeft" :options="pairRightOptions.map(source=>({value:source.id,label:source.name}))" /></label>
        <div class="dialog-actions"><t-button :disabled="!!startingPair" @click="pairPickerVisible=false">取消</t-button><t-button theme="primary" :loading="!!startingPair" :disabled="!canAddPair" @click="analyzeCrossSource()">AI构建关联关系</t-button></div>
      </div>
    </t-dialog>
    <t-dialog :visible="!!unbindingSource" header="解除数据源绑定" :confirm-btn="{content:'解除绑定',theme:'danger',loading:saving}" :cancel-btn="{disabled:saving}" :close-btn="!saving" :close-on-overlay-click="!saving" @confirm="unbindSource" @close="unbindingSource=null" @cancel="unbindingSource=null">
      <p>解除“{{unbindingSource?.name}}”与当前业务域的绑定，并移除本域引用它的表和跨库关系。数据源本身及其他业务域的绑定保留。</p><t-alert v-if="error" theme="error" :message="error" />
    </t-dialog>
    <t-dialog v-model:visible="sourcePickerVisible" header="添加数据源" :footer="false" width="520px" :close-on-overlay-click="!saving" :close-btn="!saving" :close-on-esc-keydown="!saving">
      <div class="domain-form management-controls">
        <t-alert v-if="error" theme="error" :message="error" />
        <label v-if="availableSources.length">选择数据源<t-select v-model="sourceToAdd" filterable :disabled="saving" placeholder="选择要添加的数据源" :options="availableSources.map(source=>({value:source.id,label:`${source.name} · ${source.type}`}))" /></label>
        <small>{{ availableSources.length ? '添加后将引用该数据源的表结构和关联关系。' : '暂无可添加的数据源。请先在数据源页面完成关联分析，再返回添加。' }}</small>
        <div class="dialog-actions"><t-button :disabled="saving" @click="sourcePickerVisible=false">取消</t-button><t-button theme="primary" :loading="saving" :disabled="!canBindSource||saving" @click="bindSource(sourceToAdd)">添加到当前业务域</t-button></div>
      </div>
    </t-dialog>
    <DeleteResourceDialog kind="业务域" :name="deletingDomain?.name || ''" :busy="deletionBusy"
                          :error="deletionError" @confirm="deleteDomain" @cancel="deletingDomain = null" />
    <t-dialog :visible="!!renamingDomain" header="修改业务域名称" width="min(440px, 94vw)" :footer="false"
              :close-on-overlay-click="!saving" :close-btn="!saving" :close-on-esc-keydown="!saving"
              destroy-on-close @opened="renameInput?.focus()" @close="renamingDomain = null">
      <div class="domain-form management-controls">
        <label>业务域名称
          <t-input ref="renameInput" v-model="renameValue" placeholder="填写业务域名称"
                   :maxlength="200" :disabled="saving" @change="renameError = ''" @enter="renameDomain"
                   :status="!renameValue.trim() || renameError ? 'error' : 'default'"
                   :tips="!renameValue.trim() ? '请输入业务域名称' : renameError" />
          <small class="domain-key">业务域标识 {{ renamingDomain?.domain }}</small>
        </label>
        <div class="dialog-actions">
          <t-button variant="outline" :disabled="saving" @click="renamingDomain = null">取消</t-button>
          <t-button theme="primary" :loading="saving" :disabled="!canSaveName" @click="renameDomain">保存</t-button>
        </div>
      </div>
    </t-dialog>
    <t-dialog v-model:visible="createVisible" header="新建业务域" :footer="false" width="520px">
      <div class="domain-form management-controls">
        <label>业务域名称<t-input v-model="newDomain.name" placeholder="填写业务域名称" :maxlength="200" /></label>
        <label>业务域标识<t-input v-model="newDomain.domain" placeholder="例如：operations_analysis" :maxlength="100" /><small>2～100位小写字母、数字或下划线，以字母开头；创建后不可更改。</small></label>
        <t-alert v-if="createError" theme="error" :message="createError" />
        <div class="dialog-actions"><t-button variant="outline" @click="createVisible = false">取消</t-button><t-button theme="primary" :loading="creating" :disabled="!newDomain.name.trim() || !newDomain.domain.trim()" @click="createDomain">创建业务域</t-button></div>
      </div>
    </t-dialog>
    <t-dialog v-model:visible="relationVisible" :header="!editingDomainRelationId && relationIndex < 0 ? '添加关联关系' : '编辑关联关系'" width="min(800px, 94vw)" :footer="false" :close-on-overlay-click="!saving" :close-btn="!saving" :close-on-esc-keydown="!saving">
      <div class="relation-form management-controls">
        <t-alert v-if="relationError" theme="error" :message="relationError" />
        <div class="form-grid">
          <label>来源表<t-select v-model="relationDraft.from" :disabled="saving" filterable placeholder="选择来源表" @change="resetRelationFields"><t-option v-for="object in pairObjects" :key="object.name" :value="object.name" :label="`${tableLabel(object.name)} · ${sourceLabel(object.name)}`" /></t-select></label>
          <label>目标表<t-select v-model="relationDraft.to" :disabled="saving" filterable placeholder="选择目标表" @change="resetRelationFields"><t-option v-for="object in pairObjects.filter((o:any)=>o.dataSourceId!==sourceOf(relationDraft.from))" :key="object.name" :value="object.name" :label="`${tableLabel(object.name)} · ${sourceLabel(object.name)}`" /></t-select></label>
          <label>关联基数<t-select v-model="relationDraft.cardinality" :disabled="saving"><t-option value="1:1" label="一对一 (1:1)" /><t-option value="1:N" label="一对多 (1:N)" /><t-option value="N:1" label="多对一 (N:1)" /><t-option value="N:N" label="多对多 (N:N)" /></t-select></label>
          <label>可选关联<t-switch v-model="relationDraft.optional" :disabled="saving" /><small>允许来源表记录没有匹配的目标记录。</small></label>
        </div>
        <template v-if="pairMappingMode">
          <div><strong>字段映射</strong><p class="pair-description">每行选择一对字段，保存时自动生成关联条件；多行表示同时满足。</p></div>
          <div v-for="(pair,index) in relationPairs" :key="index" class="field-mapping-row"><label>来源字段<t-select v-model="pair.source" filterable :disabled="saving" :options="(objectOf(relationDraft.from)?.properties||[]).map((p:any)=>({label:p.column||p.label||p.name,value:p.name}))" /></label><span>=</span><label>目标字段<t-select v-model="pair.target" filterable :disabled="saving" :options="(objectOf(relationDraft.to)?.properties||[]).map((p:any)=>({label:p.column||p.label||p.name,value:p.name}))" /></label><t-button variant="text" theme="danger" :disabled="saving||relationPairs.length===1" @click="relationPairs.splice(index,1)">移除</t-button></div>
          <t-button variant="outline" :disabled="saving" @click="relationPairs.push({source:'',target:''})">添加一对字段</t-button>
          <div v-if="conditionPreview" class="generated-condition"><small>自动生成的关联条件</small><code>{{conditionPreview}}</code></div>
          <t-button variant="text" @click="advancedConditions=!advancedConditions">{{advancedConditions?'收起附加条件':'附加条件（可选）'}}</t-button>
          <label v-if="advancedConditions">附加条件<t-textarea v-model="extraCondition" :disabled="saving" :autosize="{minRows:2,maxRows:6}" /><small>仅在字段映射之外需要额外限定时填写，保存时会与字段映射一起生效。</small></label>
        </template>
        <label v-else>高级关联条件<t-textarea v-model="relationDraft.condition" :disabled="saving" :autosize="{ minRows: 3, maxRows: 8 }" /><small>此关系包含额外条件，编辑时保留完整表达式。</small></label>
        <div class="dialog-actions"><t-button variant="outline" :disabled="saving" @click="relationVisible = false">取消</t-button><t-button theme="primary" :loading="saving" @click="saveRelation">保存并生效</t-button></div>
      </div>
    </t-dialog>
    <t-dialog :visible="!!deletingRelation" header="停用关联关系" :confirm-btn="{ content: '确认停用', theme: 'danger', loading: saving }" :cancel-btn="{ disabled: saving }" :close-btn="!saving" :close-on-overlay-click="false" :close-on-esc-keydown="!saving" @confirm="deleteRelation" @cancel="deletingRelation = null" @close="deletingRelation = null">
      <p>确认停用“{{ deletingRelation?.label || deletingRelation?.name }}”？新查询不再使用该关联，可在“已停用”中重新启用。</p>
    </t-dialog>
  </div>
  <RelationshipProgressDrawer v-if="progressTarget" :visible="true" v-bind="progressTarget" @update:visible="visible=>{if(!visible)progressTarget=undefined}" />

</template>

<style scoped>
.domain-back {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 3px;
  padding: 5px 0;
  border: 0;
  background: transparent;
  color: var(--semora-muted);
  font: inherit;
  font-weight: 500;
  cursor: pointer;
}
.domain-back :deep(svg) { font-size: 19px; }
.domain-back:is(:hover, :focus-visible) { color: var(--semora-green); }
.domain-back:disabled { opacity: .55; cursor: wait; }
.domain-key { overflow-wrap: anywhere; }
.domain-divider { color: #acbbd1; font-size: 18px; }
@container directory (max-width: 640px) {
  .domain-back span, .domain-divider { display: none; }
  .domain-back { padding: 7px; border-radius: 8px; background: #ebf2ff; color: var(--semora-green); }
}
.source-package-panel, .model-panel {
  flex: 1;
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
}
.binding-panel { max-height: clamp(495px, 48cqw, 660px); }
.source-package-panel { container: bindings / inline-size; display: flex; flex-direction: column; }
.source-package-panel > .binding-map { flex: 1 0 auto; }
@container directory (max-width: 662px) {
  .binding-panel { max-height: none; flex: 0 1 auto; min-height: 285px; }
  .source-package-panel { flex-basis: auto; }
}
.model-panel { padding: 18px 24px; }
.model-panel h3 { font-size: 15px; margin: 0; overflow-wrap: anywhere; }
.section-heading, .source-pair-card, .pair-heading, .pair-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding-bottom: 16px;
}
.section-heading, .source-pair-card { justify-content: space-between; }
.source-pair-card { padding-top: 16px; border-top: 1px solid var(--semora-line); }
.pair-info { display: flex; align-items: center; min-width: 0; gap: 12px; }
.pair-info > svg {
  flex: none;
  width: 34px;
  height: 34px;
  padding: 8px;
  border-radius: 9px;
  color: var(--semora-green);
  background: #ebf2ff;
}
.pair-info > div { display: grid; gap: 4px; overflow-wrap: anywhere; }
.pair-info strong { font-size: 14px; font-weight: 600; }
.pair-info strong span { margin-inline: 4px; }
.pair-detail .relation-list { display: flex; flex-direction: column; margin: 0 0 18px; padding: 0; }
.empty-list { text-align: center; color: var(--semora-muted); padding: 55px 20px; }
.domain-loading, .domain-start { display: flex; align-items: center; justify-content: center; }
.domain-loading { padding: 40px 0; }

.field-mapping-row{display:grid;grid-template-columns:minmax(0,1fr) 20px minmax(0,1fr) auto;align-items:end;gap:12px}.field-mapping-row>span{align-self:center;text-align:center}.generated-condition{padding:12px;border:1px solid var(--semora-line);border-radius:8px;background:var(--semora-page)}.generated-condition small{display:block;margin-bottom:8px}.generated-condition code{font-size:12px;overflow-wrap:anywhere}
.domain-form,.relation-form{display:flex;flex-direction:column;gap:20px;padding-top:6px}.domain-form label,.relation-form label{display:flex;flex-direction:column;gap:8px;min-width:0}.domain-form small,.relation-form small{color:var(--semora-muted);line-height:1.6}.form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.dialog-actions{display:flex;justify-content:flex-end;gap:10px}
.pair-job-info { margin: 0 0 12px; color: var(--semora-muted); font-size: 13px; }
.pair-job-info p { margin: 6px 0 0; }
@media (max-width: 800px) { .form-grid { grid-template-columns: 1fr; } }

.model-details {
  max-height: 60vh;
  overflow: auto;
  font-size: 13px;
  color: var(--semora-muted);
  font-variant-numeric: tabular-nums;
}
.model-details p { margin: 0; font-weight: 580; color: var(--semora-ink); }
.model-details dl { margin: 10px 0 0; }
.model-details dl div {
  display: grid;
  grid-template-columns: minmax(0,1fr) auto auto;
  gap: 8px 18px;
  padding: 12px 0;
  border-top: 1px solid var(--semora-line);
  overflow-wrap: anywhere;
}
.model-details dd { margin: 0; min-width: 6em; text-align: right; }
.bound-list { margin: 0; padding: 0; list-style: none; }
.table-status { display: inline-flex; align-items: center; gap: 6px; color: #60718a; font-size: 13px; }
.table-status::before { content: ""; width: 6px; height: 6px; border-radius: 50%; flex: none; background: currentColor; }
.table-status.ready { color: #4c627d; }
.table-status.ready::before { background: #12a378; }
.table-status.pending { color: #ad630a; }
.table-status.running { color: var(--semora-green); }
.table-status.failed { color: #bc3245; }
.domain-start { overflow: auto; text-align: center; padding: 56px 24px; }
.domain-start > svg { font-size: 46px; color: var(--semora-green); }
.domain-start p { color: #60718a; line-height: 1.8; margin: 12px auto 24px; max-width: 29em; }

@container directory (max-width: 580px) {
  .model-panel { padding: 14px; }
  .source-pair-card .binding-actions { margin-left: auto; }
}
@media (max-width: 480px) {
  .model-details dl div { grid-template-columns: auto auto; gap: 4px 8px; }
  .model-details dt { grid-column: 1 / -1; }
  .model-details dd { text-align: left; }
  .field-mapping-row { grid-template-columns: minmax(0,1fr) minmax(0,1fr); }
  .field-mapping-row > span { display: none; }
}
</style>
