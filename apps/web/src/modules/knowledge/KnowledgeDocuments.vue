<script setup lang="ts">
import RowActionIcon from '../../components/RowActionIcon.vue'
import {onMounted,onUnmounted,ref,computed} from 'vue'
import {api} from '../../api'
import {CloudUploadIcon, RefreshIcon, FileIcon, BookOpenIcon, RelationIcon, SearchIcon, ChevronRightIcon} from 'tdesign-icons-vue-next'
import KnowledgeText from './KnowledgeText.vue'
import WikiGraph from './WikiGraph.vue'
interface DocumentRow {id:string;file_name:string;title:string;parse_status:string;error_message?:string}
interface Page {slug:string;title:string;summary?:string;content?:string}
const props=defineProps<{base:{id:string;wiki:boolean;type:string};canManage:boolean}>()
const root='/knowledge-bases/'+encodeURIComponent(props.base.id)
const tabs=['文档管理','知识页面','知识图谱']
const icons=[FileIcon, BookOpenIcon, RelationIcon]
const dragging=ref(false),completed=ref(0),batch=ref(0)
const pageSize=20,deleteCheckLimit=8
const tab=ref(0),page=ref(1),total=ref(0),rows=ref<DocumentRow[]>([]),pages=ref<Page[]>([])
// DELETE 只确认收到请求。保留服务端快照，避免异步删除期间旧列表把文档重新显示出来。
const deleting=ref(new Set<string>()),deleteWarning=ref('')
const docs=computed(()=>rows.value.filter(row=>!deleting.value.has(row.id)))
const visibleTotal=computed(()=>tab.value===0?Math.max(0,total.value-(rows.value.length-docs.value.length)):total.value)
let deleteChecks=0
const graph=ref({nodes:[],edges:[],meta:{truncated:false,total:0}})
const stats=ref({pending_tasks:0,is_active:false,total_pages:0})
const busy=ref(false),loading=ref(false),error=ref(''),progress=ref(''),search=ref(''),filter=ref('')
const failures=ref<string[]>([]),remove=ref<DocumentRow>(),fileInput=ref<HTMLInputElement>()
const drawer=ref(''),content=ref(''),preview=ref<DocumentRow>(),chunkPage=ref(1),chunkTotal=ref(0)
const labels:Record<string,string>={pending:'排队中',processing:'解析中',running:'解析中',finalizing:'整理知识中',completed:'解析完成',failed:'解析失败',cancelled:'已取消',deleting:'删除中'}
const pending=computed(()=>stats.value.is_active||stats.value.pending_tasks>0||(tab.value===0&&docs.value.some(d=>['pending','processing','running','finalizing'].includes(d.parse_status))))
let timer:ReturnType<typeof setTimeout>,revision=0,reading=0,disposed=false
function explain(e:any){
  const detail=e.response?.data?.detail
  return typeof detail==='string'?detail:'请求未完成，请稍后重试。'
}
function scheduleRefresh(){
  if(tab.value===0&&(deleting.value.size||rows.value.some(row=>row.parse_status==='deleting'))){
    if(deleteChecks<deleteCheckLimit){
      deleteChecks++
      timer=setTimeout(()=>load(true),1000)
      return
    }
    deleting.value.clear()
    deleteWarning.value='暂未确认删除结果，请稍后刷新文档列表。'
  }else{
    deleteChecks=0
    deleteWarning.value=''
  }
  if(pending.value&&!error.value)timer=setTimeout(()=>load(true),4000)
}
async function load(silent=false):Promise<void>{
  if(disposed)return
  clearTimeout(timer)
  if(!silent){deleteChecks=0;deleteWarning.value=''}
  const version=++revision
  loading.value=!silent
  error.value=''
  try{
    const path=tab.value===0?'/knowledge':tab.value===1?'/wiki':'/wiki/graph'
    const params=tab.value===2?{}:{page:page.value,...(tab.value===1&&filter.value?{q:filter.value}:{})}
    const {data}=await api.get(root+path,{params})
    if(version!==revision)return
    total.value=data.total||0
    if(tab.value===0){
      rows.value=data.documents||[]
      for(const id of deleting.value){
        if(!rows.value.some(row=>row.id===id))deleting.value.delete(id)
      }
      const lastPage=Math.max(1,Math.ceil(total.value/pageSize))
      if(page.value>lastPage){
        page.value=lastPage
        return load()
      }
    }
    if(tab.value===1)pages.value=data.pages||[]
    if(tab.value===2)graph.value=data
    if(props.base.wiki&&!deleting.value.size){
      const res=await api.get(root+'/wiki/stats')
      if(version===revision)stats.value=res.data
    }
  }catch(e){if(version===revision)error.value=explain(e)}
  finally{
    if(version===revision){
      loading.value=false
      scheduleRefresh()
    }
  }
}
function change(index:number,n=1){
  if(index!==tab.value||page.value!==n){
    deleting.value.clear();deleteChecks=0;rows.value=[]
  }
  if(index!==tab.value){total.value=0;pages.value=[]}
  tab.value=index;page.value=n
  if(index!==1)search.value=filter.value=''
  load()
}
const formats=ref<string[]>([])
const accept=computed(()=>formats.value.map(ext=>'.'+ext).join(','))
async function loadFormats(){
  if(!props.canManage||props.base.type!=='document')return
  try{
    const {data}=await api.get<string[]>('/knowledge/document-formats')
    formats.value=Array.isArray(data)?data:[]
  }catch(e){error.value=explain(e)}
}
onMounted(()=>{load();loadFormats()})
onUnmounted(()=>{disposed=true;revision++;reading++;clearTimeout(timer)})
async function upload(event:Event){
  const input=event.target as HTMLInputElement,files=Array.from(input.files||[])
  input.value=''
  await uploadFiles(files)
}
function drop(event:DragEvent){
  dragging.value=false
  if(accept.value)uploadFiles(Array.from(event.dataTransfer?.files||[]))
}
async function uploadFiles(files:File[]){
  if(!files.length||busy.value)return
  completed.value=0;batch.value=files.length
  failures.value=[];busy.value=true
  try{
    for(const [i,file] of files.entries()){
      if(disposed)break
      progress.value='上传中 '+(i+1)+' / '+files.length+'　'+file.name
      const body=new FormData();body.append('file',file)
      try{
        if(!formats.value.includes(file.name.split('.').pop()!.toLowerCase())){
          failures.value.push(file.name+' · 不支持此文件格式')
          continue
        }
        await api.post(root+'/knowledge/file',body,{timeout:90000})}
      catch(e){failures.value.push(file.name+' · '+explain(e))}
      finally{completed.value++}
    }
    progress.value='上传成功 '+(files.length-failures.value.length)+' / '+files.length
    change(0)
  }finally{busy.value=false}
}
async function mutate(row:DocumentRow,retry=false){
  if(busy.value||deleting.value.has(row.id))return
  const originPage=page.value
  busy.value=true;remove.value=undefined;batch.value=0;failures.value=[];progress.value=''
  try{
    const url='/knowledge/'+encodeURIComponent(row.id)
    if(retry)await api.post(url+'/retry')
    else await api.delete(url)
    if(disposed||tab.value!==0||originPage!==page.value)return
    if(retry){
      progress.value='已提交重新解析'
      change(0)
    }else{
      deleting.value.add(row.id)
      deleteWarning.value=''
      deleteChecks=0
      load(true)
    }
  }catch(e){if(!disposed&&tab.value===0&&originPage===page.value)error.value=explain(e)}
  finally{busy.value=false}
}
const history=ref<{title:string;text:string}[]>([])
function navigate(slug:string){
  history.value.push({title:drawer.value,text:content.value})
  read(slug,undefined,1,true)
}
function back(){
  const previous=history.value.pop()
  if(previous){reading++;drawer.value=previous.title;content.value=previous.text}
}
async function read(slug:string,row?:DocumentRow,n=1,linked=false){
  if(!linked)history.value=[]
  const token=++reading
  drawer.value=row?.file_name||'知识页面';preview.value=row;content.value='加载中…';chunkTotal.value=0
  try{
    if(row){
      const {data}=await api.get('/knowledge/'+encodeURIComponent(row.id)+'/chunks',{params:{page:n}})
      if(token!==reading)return
      chunkPage.value=n;chunkTotal.value=data.total
      content.value=data.chunks.map((chunk:{content:string})=>chunk.content).join('\n\n────────────\n\n')||'暂无分块'
    }else{
      const {data}=await api.get(root+'/wiki/page',{params:{slug}})
      if(token!==reading)return
      drawer.value=data.title||slug;content.value=data.content||data.summary||'暂无内容'
    }
  }catch(e){if(token===reading)content.value='页面暂不可用，请检查引用是否存在。'}
}
async function download(row:DocumentRow){
  try{
    const {data}=await api.get('/knowledge/'+encodeURIComponent(row.id)+'/content',{responseType:'blob',timeout:90000})
    const a=document.createElement('a');a.href=URL.createObjectURL(data);a.download=row.file_name;a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),10000)
  }catch(e){error.value=explain(e)}
}
</script>
<template>
  <section class="workspace">
    <div class="tabs">
      <button v-for="(name,i) in tabs" :key="name" :aria-pressed="i===tab" :class="{active:i===tab}" @click="change(i)"><component :is="icons[i]"/>{{name}}</button>
      <t-button class="refresh" variant="text" :loading="loading" @click="load();loadFormats()"><template #icon><RefreshIcon/></template>刷新</t-button>
    </div>
    <div class="bar">
      <span v-if="base.wiki" :class="{working:stats.is_active||stats.pending_tasks}">已生成 {{stats.total_pages}} 个知识页面 {{stats.is_active?' · 正在构建':''}} {{stats.pending_tasks?' · 待处理 '+stats.pending_tasks+' 份文档':''}}</span>
      <span v-else>该知识库未开启知识页面生成，原有索引保持不变。</span>
      <template v-if="tab===0&&canManage&&base.type==='document'">
        <input hidden ref="fileInput" type="file" multiple :accept="accept" @change="upload"/>
        <t-tooltip v-if="docs.length||loading||deleting.size" :content="accept ? '支持 '+accept.split(',').join('、') : '暂无可用格式，请刷新重试'">
          <span><t-button :loading="busy" :disabled="!accept" @click="fileInput?.click()"><template #icon><CloudUploadIcon/></template>上传文档</t-button></span>
        </t-tooltip>
      </template>
      <form v-if="tab===1" @submit.prevent="filter=search.trim();change(1)">
        <t-input v-model="search" clearable placeholder="搜索知识页面标题或正文" :maxlength="200">
          <template #prefix-icon><SearchIcon/></template>
        </t-input>
        <t-button type="submit">搜索</t-button>
      </form>
    </div>
    <div v-if="deleting.size" role="status" class="feedback">已提交删除，正在更新文档列表…</div>
    <div v-if="progress" role="status" class="feedback">
      {{progress}}
      <progress v-if="batch&&busy" :value="completed" :max="batch"/>
    </div>
    <t-alert v-for="(failure,i) in failures" :key="i" theme="error" :message="failure"/>
    <t-alert v-if="error" theme="error" :message="error"/>
    <t-alert v-if="deleteWarning" theme="warning" :message="deleteWarning"/>
    <div v-if="loading" class="waiting"><t-loading text="正在加载"/></div>
    <div v-if="tab===0" class="documents">
      <div v-if="!loading&&!deleting.size&&!docs.length&&canManage&&base.type==='document'" class="drop" :class="{dragging}"
        @dragover.prevent="dragging=true" @dragleave.prevent="dragging=false" @drop.prevent="drop">
        <CloudUploadIcon/>
        <strong>拖放文档到这里，或点击上传</strong>
        <t-tooltip :content="accept ? accept.split(',').join('、') : '请刷新重试'">
          <small>{{formats.length?'支持 '+formats.length+' 种格式，可一次上传多份文档':'暂无可用格式，请刷新重试'}}</small>
        </t-tooltip>
        <t-button :loading="busy" :disabled="!accept" @click="fileInput?.click()"><template #icon><CloudUploadIcon/></template>上传文档</t-button>
      </div>
      <div v-if="docs.length" class="doc-head" aria-hidden="true">
        <span>文档名称</span><span>解析状态</span><span>操作</span>
      </div>
      <div v-for="row in docs" :key="row.id" class="doc">
        <div class="filename"><i><FileIcon/></i><div><strong>{{row.file_name||row.title}}</strong><small v-if="row.error_message">{{row.error_message}}</small></div></div>
        <span class="state" :class="row.parse_status">{{labels[row.parse_status]||row.parse_status}}</span>
        <div class="doc-actions">
          <t-button variant="text" theme="primary" title="查看分块" @click="read('',row)"><RowActionIcon kind="view" label="查看分块" /></t-button>
          <t-button variant="text" @click="download(row)">下载</t-button>
          <t-button v-if="canManage&&['failed','cancelled'].includes(row.parse_status)" :disabled="busy" variant="text" @click="mutate(row,true)">重试</t-button>
          <t-button v-if="canManage" variant="text" theme="danger" :disabled="busy||row.parse_status==='deleting'" title="删除文档" @click="remove=row"><RowActionIcon kind="delete" label="删除" /></t-button>
        </div>
      </div>
      <p v-if="!docs.length&&!loading&&(!canManage||base.type!=='document')">暂无文档</p>
    </div>
    <template v-else-if="tab===1">
      <button class="result" v-for="item in pages" :key="item.slug" @click="read(item.slug)">
        <BookOpenIcon/>
        <span><strong>{{item.title}}</strong><span v-if="item.summary" class="excerpt">{{item.summary}}</span></span>
        <ChevronRightIcon/>
      </button>
      <p v-if="!pages.length&&!loading">{{filter?'未找到相关知识页面':'暂无知识页面。文档解析完成后，知识构建仍需一些时间。'}}</p>
    </template>
    <template v-else>
      <p v-if="graph.meta?.truncated">展示 {{graph.nodes.length}} / {{graph.meta.total}} 个节点</p>
      <WikiGraph v-if="graph.nodes?.length" :nodes="graph.nodes" :edges="graph.edges||[]" @read="read($event)"/>
      <p v-else-if="!loading">暂无知识节点</p>
    </template>
    <t-pagination v-if="tab!==2&&visibleTotal>pageSize" :total="visibleTotal" :current="page" :page-size="pageSize" :show-page-size="false" @current-change="change(tab,$event)"/>
    <t-drawer :visible="!!drawer" :header="drawer" size="min(720px,96vw)" :footer="false" @close="drawer='';reading++">
      <t-button v-if="history.length" theme="primary" variant="text" @click="back">‹ 返回上一页</t-button>
      <pre v-if="preview&&!content.includes('resource://')">{{content}}</pre>
      <KnowledgeText v-else :text="content" :kb="base.id" @navigate="navigate"/>
      <t-pagination v-if="preview&&chunkTotal>20" :total="chunkTotal" :current="chunkPage" :page-size="20" :show-page-size="false" @current-change="read('',preview,$event)"/>
    </t-drawer>
    <t-dialog :visible="!!remove" header="删除文档" :confirm-btn="{theme:'danger',content:'删除'}" @confirm="remove&&mutate(remove)" @close="remove=undefined">确定删除「{{remove?.file_name}}」及关联的知识内容？</t-dialog>
  </section>
</template>
<style scoped>
.workspace {
  --line: #e1e8f2;
  background: white;
  border: 1px solid var(--line);
  border-radius: 14px;
  box-shadow: 0 3px 12px #193e7805;
  padding: 0 22px 20px;
  font-size: 14px;
  color: #162844;
}
.tabs, .bar, form, .filename, .doc-actions { display: flex; align-items: center }
.tabs { gap: 10px 26px; border-bottom: 1px solid var(--line); flex-wrap: wrap }
.tabs > button:not(.t-button), .result { font: inherit; cursor: pointer; background: none; border: 0; color: #51637c }
.tabs > button:not(.t-button) {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 0;
  height: 58px;
  font-size: 15px;
  white-space: nowrap;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
}
.tabs > button:not(.t-button):hover, .tabs > button.active:not(.t-button) { color: var(--semora-green) }
.tabs > button.active:not(.t-button) { border-bottom-color: currentColor; font-weight: 600 }
.tabs svg, .filename svg, .result svg { font-size: 18px; flex: none }
.refresh { margin-left: auto }
.bar { gap: 10px 16px; margin: 16px 0; justify-content: space-between; flex-wrap: wrap; color: #60718a; line-height: 1.75 }
.bar > span:first-child { flex: 1 1 155px }
.bar form { gap: 8px; width: min(100%, 400px) }
.bar form :deep(.t-input__wrap) { min-width: 0; flex: 1 }
.workspace p { color: #60718a; line-height: 1.75 }
.workspace :deep(.t-alert), .feedback { margin-bottom: 12px }
.workspace :deep(.t-pagination) { flex-wrap: wrap; gap: 8px; margin-top: 18px; overflow-x: auto }
.drop, .waiting { display: grid; justify-items: center; gap: 12px; padding: 60px 16px; text-align: center }
.drop { background: #f7faff; border: 1px dashed #a7bee4; border-radius: 12px }
.drop.dragging, .drop:hover { background: #edf5ff; border-color: #4680db }
.drop > svg { color: var(--semora-green); font-size: 38px; background: #e4efff; border-radius: 18px; padding: 14px; box-sizing: content-box }
.drop small { font-size: 13px; color: #576e8b; cursor: help; border-bottom: 1px dotted #a7b9cb }
.drop :deep(.t-button) { margin-top: 8px }
.feedback { background: #edf4ff; color: #27558c; border-radius: 10px; padding: 12px 16px; overflow-wrap: anywhere }
progress { display: block; width: 100%; height: 6px; margin-top: 8px; accent-color: var(--semora-green) }
.doc, .doc-head {
  display: grid;
  align-items: center;
  grid-template-columns: minmax(0, 1fr) 110px 248px;
  padding: 13px 16px;
  gap: 14px;
  overflow-wrap: anywhere;
}
.doc-head { padding-block: 11px; background: #f5f7fb; border-radius: 9px; color: #60718a; font-size: 13px; font-weight: 500 }
.doc-head span:last-child { text-align: right }
.doc + .doc, .result + .result { border-top: 1px solid #edf1f7 }
.doc:hover, .result:hover, .result:focus-visible { background: #f8faff }
.doc-actions { flex-wrap: wrap; justify-content: flex-end; margin-right: -10px }
.filename { gap: 12px }
.filename i { display: grid; flex: none; place-items: center; color: var(--semora-green); background: #eff4ff; width: 34px; height: 36px; border-radius: 9px }
.filename strong { font-weight: 550; line-height: 1.6 }
.filename small { display: block; margin-top: 5px; color: #ae3529; font-size: 13px; line-height: 1.6 }
.state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  line-height: 1.65;
  padding: 3px 10px;
  color: #205ac3;
  background: #eef5ff;
  border-radius: 20px;
  justify-self: start;
}
.state.completed { color: #087260; background: #e7f7ef }
.state.failed, .state.cancelled { color: #b14226; background: #fff0ed }
.state::before, .working::before { content: ""; display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: currentColor }
.working::before { margin-right: 8px; background: var(--semora-green) }
.result {
  text-align: left;
  display: grid;
  grid-template-columns: auto minmax(0,1fr) auto;
  gap: 12px;
  padding: 17px 12px;
  width: 100%;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.result svg:first-child { margin-top: 3px; color: var(--semora-green) }
.result svg:last-child { align-self: center; color: #8193ae }
.result strong { font-size: 15px; font-weight: 600; color: #162844 }
.result:hover strong { color: var(--semora-green) }
.excerpt { display: block; margin-top: 5px; color: #60718a }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; line-height: 1.85; color: #364b67; margin: 0 0 16px }
@media (prefers-reduced-motion:no-preference) {
  .working::before, .processing::before, .finalizing::before { animation: pulse 1.4s infinite }
  @keyframes pulse { 50% { opacity: .4; box-shadow: 0 0 0 4px #4389ff40 } }
}
@media (max-width: 960px) {
  .workspace { padding: 0 16px 16px }
  .doc-head { display: none }
  .doc { padding: 14px 0; grid-template-columns: minmax(0,1fr) auto; gap: 8px }
  .doc-actions { grid-column: 1/-1; margin: 0 0 0 -10px; justify-content: flex-start }
}
@media (max-width: 760px) {
  .tabs { gap: 4px 16px }
  .tabs > button:not(.t-button) { font-size: 14px; height: 48px }
  .tabs > button:not(.t-button) svg { display: none }
  .bar form { width: 100% }
  .result { padding-inline: 0; gap: 8px }
}
@media (max-width: 500px) {
  .workspace { padding: 0 12px 12px }
  .drop { padding: 28px 8px }
  .tabs { gap: 6px 10px }
  .tabs > button:not(.t-button) { font-size: 13px }
  .tabs .refresh { padding: 0 4px }
  .tabs .refresh svg { display: none }
  .filename { gap: 6px }
  .filename i { width: 24px; height: 28px }
  .state { padding-inline: 6px }
}
</style>
