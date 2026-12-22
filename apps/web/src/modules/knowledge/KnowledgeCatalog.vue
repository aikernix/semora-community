<script setup lang="ts">
import { computed, h, ref } from 'vue'
import { DeleteIcon, EditIcon, CloudUploadIcon, RelationIcon, LinkIcon, BookOpenIcon, EllipsisIcon, FileIcon, ChevronLeftIcon, AddIcon, SearchIcon } from 'tdesign-icons-vue-next'
import { api } from '../../api'
import KnowledgeArt from './KnowledgeArt.vue'
import KnowledgeDocuments from './KnowledgeDocuments.vue'

interface Base {id:string; name:string; description:string; status?:string; documents:number; wiki:boolean; type:string}
const props=defineProps<{bases:Base[]; failed:boolean; loading:boolean; canManage:boolean}>()
const emit=defineEmits<{reload:[];test:[base:Base]}>()
const catalogActions = [
  { content: '编辑知识库', value: 'edit', prefixIcon: () => h(EditIcon, { size: '16px', color: 'var(--semora-green)' }) },
  { content: '删除知识库', value: 'delete', theme: 'error' as const, prefixIcon: () => h(DeleteIcon, { size: '16px', color: '#b5394a' }) },
]
const filter=ref(''), selected=ref(''), modal=ref(''), busy=ref(false), error=ref('')
const edit=ref({id:'',name:'',description:''})
const current=computed(()=>props.bases.find(b=>b.id===selected.value))

const visible=computed(()=>props.bases.filter(b=>(b.name+' '+b.description).toLowerCase().includes(filter.value.trim().toLowerCase())))
function describe(b:Base){
  if(b.description)return b.description
  return b.documents ? '查看文档和知识内容' : '上传文档，开始整理知识。'
}
function open(action:string,b?:Base){
  error.value=''
  edit.value={id:b?.id||'',name:b?.name||'',description:b?.description||''}
  modal.value=action
}
async function save(){
  if(busy.value)return
  const {id,name,description}=edit.value
  const body={name:name.trim(),description:description.trim()}
  busy.value=true
  try{
    if(modal.value==='删除知识库')await api.delete('/knowledge-bases/'+id)
    else if(id)await api.patch('/knowledge-bases/'+id,body)
    else selected.value=(await api.post('/knowledge-bases',body)).data.id
    modal.value='';filter.value='';emit('reload')
  }catch(e:any){
    const reason=e.response?.data?.detail
    error.value=typeof reason==='string'?reason:'操作失败，请检查知识服务及系统模型配置。'
  }finally{busy.value=false}
}
</script>
<template>
  <section class="catalog">
    <div v-if="!current" class="enter">
      <header class="page-header">
        <div>
          <h1>知识中心</h1>
          <p v-if="bases.length">{{ bases.length }} 个知识库 · {{ bases.reduce((sum,b)=>sum+b.documents,0) }} 份文档</p>
          <p v-else>管理业务资料，让智能问数引用统一的业务口径。</p>
        </div>
        <div class="actions controls">
          <slot name="connection"/>
          <t-input v-if="bases.length" v-model="filter" clearable placeholder="搜索知识库名称或描述"><template #prefix-icon><SearchIcon/></template></t-input>
          <t-button v-if="bases.length && canManage" @click="open('新建知识库')"><template #icon><AddIcon/></template>新建知识库</t-button>
        </div>
      </header>
      <div v-if="!bases.length&&loading" role="status" class="blank"><t-loading text="正在读取知识库"/></div>
      <template v-else-if="!bases.length&&!failed">
        <div class="welcome">
          <div>
            <h2>{{canManage?'创建第一个知识库':'暂无可用知识库'}}</h2>
            <p>{{canManage?'上传指标定义、业务制度或码表，系统会自动整理知识页面。绑定业务域后，问数时就能检索相关资料。':'管理员添加业务资料后，你可以在这里阅读知识页面、查看图谱并测试检索效果。'}}</p>
            <t-button v-if="canManage" @click="open('新建知识库')"><template #icon><AddIcon/></template>新建知识库</t-button>
          </div>
          <KnowledgeArt/>
        </div>
        <section class="guide" v-if="canManage">
          <h3>从文档到问数</h3>
          <div class="steps">
            <div><i><CloudUploadIcon/></i><h4>上传业务资料</h4><p>按业务主题建库，批量上传 Word、Excel、PDF 等文档。</p></div>
            <div><i><RelationIcon/></i><h4>查看知识图谱</h4><p>阅读自动生成的知识页面，沿图谱查看概念之间的联系。</p></div>
            <div><i><LinkIcon/></i><h4>绑定业务域</h4><p>用实际问题测试检索效果，确认后前往「业务域」绑定知识库。</p></div>
          </div>
        </section>
      </template>
      <div v-else-if="failed&&!bases.length" class="blank"><t-button variant="outline" @click="emit('reload')">重新加载</t-button></div>
      <div v-else-if="!visible.length" class="blank">没有匹配的知识库 <t-button variant="text" theme="primary" @click="filter=''">清除搜索</t-button></div>
      <div v-else class="grid">
        <article v-for="b in visible" :key="b.id">
          <button class="summary" @click="selected=b.id">
            <span class="topline">
              <i><BookOpenIcon/></i>
              <svg class="constellation" viewBox="0 0 236 88" fill="none" aria-hidden="true">
                <path d="M6 84 62 42l44 19 51-40 44 39 50-39M37-8l25 50 34-32 61 11 31-30M106 61l76 32 19-33 42 18M96 10l10 51" stroke="currentColor" />
                <g fill="currentColor">
                  <circle cx="62" cy="42" r="3.5"/><circle cx="106" cy="61" r="5"/>
                  <circle cx="157" cy="21" r="4"/><circle cx="201" cy="60" r="3"/>
                  <circle cx="96" cy="10" r="2.5"/>
                </g>
              </svg>
              <span v-if="b.status==='processing'" class="processing">正在处理</span>
            </span>
            <strong :title="b.name">{{b.name}}</strong>
            <span class="description" :title="b.description">{{describe(b)}}</span>
          </button>
          <t-dropdown v-if="canManage" trigger="click" placement="bottom-right"
            :max-column-width="144" :options="catalogActions"
            @click="(option:any)=>open(option.value==='edit'?'编辑知识库':'删除知识库',b)">
            <button class="more" :aria-label="'管理'+b.name"><EllipsisIcon/></button>
          </t-dropdown>
          <footer>
            <span><FileIcon/>{{b.documents}} 份文档</span>
            <t-button variant="text" theme="primary" size="small" @click="emit('test',b)"><template #icon><SearchIcon/></template>检索测试</t-button>
          </footer>
        </article>
      </div>
    </div>
    <div v-else class="enter">
      <button class="back" aria-label="‹ 全部知识库" @click="selected='';emit('reload')"><ChevronLeftIcon/>全部知识库</button>
      <header class="toolbar">
        <div class="identity">
          <i><BookOpenIcon/></i>
          <div><h1>{{current.name}}</h1><p v-if="current.description">{{current.description}}</p></div>
        </div>
        <div class="actions">
          <t-button variant="outline" @click="emit('test',current)"><template #icon><SearchIcon/></template>检索测试</t-button>
        </div>
      </header>
      <KnowledgeDocuments :key="current.id" :base="current" :can-manage="canManage"/>
    </div>
    <t-dialog :visible="!!modal" :header="modal" :confirm-btn="{content:modal==='删除知识库'?'删除':'保存',loading:busy,disabled:!edit.name.trim(),theme:modal==='删除知识库'?'danger':'primary'}" @confirm="save" @close="!busy&&(modal='')">
      <p v-if="modal==='删除知识库'">确定删除「{{edit.name}}」及其全部文档和知识页面？删除后无法恢复。</p>
      <div v-else class="form">
        <label>名称<t-input v-model="edit.name" :maxlength="200" placeholder="例如：客户分类及编码"/></label>
        <label>描述（选填）<t-textarea v-model="edit.description" :maxlength="2000" placeholder="说明这组资料适用的业务范围"/></label>
        <span v-if="!edit.id">使用系统基础模型，上传文档后自动整理知识页面。</span>
      </div>
      <t-alert v-if="error" theme="error" :message="error"/>
    </t-dialog>
  </section>
</template>
<style scoped>
.catalog { color: #162844 }
.actions, .identity, .toolbar, footer, footer span, .topline, .back {
  display: flex;
  align-items: center;
  gap: 12px;
}
.controls { max-width: 100%; flex-wrap: wrap }
.controls :deep(.t-input__wrap) { width: clamp(210px, 21vw, 300px); max-width: 100% }
.welcome, .guide, .grid, .blank { font-size: 14px; line-height: 1.65 }
.welcome h2, .guide h3, .guide p { margin: 0 }
.welcome {
  position: relative;
  isolation: isolate;
  display: grid;
  grid-template-columns: 1.1fr 1fr;
  align-items: center;
  padding: 24px 5%;
  gap: 4%;
  background: linear-gradient(110deg, #f4f8ff, #e8f1ff 65%, #dceaff);
  border: 1px solid #d6e6ff;
  border-radius: 14px;
  overflow: hidden;
}
.welcome::before {
  content: "";
  position: absolute;
  inset: 0;
  z-index: -1;
  background: radial-gradient(#92b4ee 1px, transparent 1.2px) 0 0/19px 19px;
  mask-image: linear-gradient(95deg, transparent 36%, #0005);
}
.welcome svg.illustration { max-width: 470px; justify-self: center }
.welcome h2 { font-size: clamp(24px, 2vw, 32px); letter-spacing: -.6px }
.welcome p { max-width: 29em; margin: 14px 0 26px; font-size: 15px; color: #475f80; line-height: 1.9 }
.welcome :deep(.t-button) { height: 42px; padding: 0 20px }
.guide { margin-top: 28px }
.guide h3 { font-size: 18px }
.steps, .grid { display: grid; gap: 16px }
.steps { margin-top: 16px; grid-template-columns: repeat(3, 1fr) }
.steps > div, .grid article, .blank {
  border-radius: 14px;
  border: 1px solid #e1e8f2;
  background: #fff;
  box-shadow: 0 3px 12px #193e7805;
}
.steps > div { padding: 22px }
.steps h4 { font-size: 16px; margin: 14px 0 5px }
.steps p, .description, .blank, footer, .toolbar p { color: #60718a }
i {
  display: inline-grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: #eaf1ff;
  color: var(--semora-green);
  font-size: 23px;
  flex: none;
}
.steps > div:nth-child(2) i { background: #eeeaff; color: #7554d5 }
.steps > div:nth-child(3) i { background: #dcf6f3; color: #09897e }
.grid { grid-template-columns: repeat(auto-fill, minmax(min(310px, 100%), 1fr)) }
.grid article {
  --accent: var(--semora-green);
  --tint: #edf4ff;
  position: relative;
  overflow: hidden;
  transition: box-shadow .18s, border-color .18s;
}
.grid article:nth-child(3n+2) { --accent: #7053ce; --tint: #f2efff }
.grid article:nth-child(3n) { --accent: #0b8379; --tint: #e4f8f5 }
.grid article:hover, .grid article:focus-within { border-color: #b7cbee; box-shadow: 0 6px 20px #25477c10 }
.summary, .more, .back { border: none; background: none; font: inherit; cursor: pointer; color: inherit; padding: 0 }
.summary { width: 100%; text-align: left; display: block; padding-bottom: 16px }
.summary:focus-visible { outline-offset: -3px }
.topline { position: relative; padding: 17px 58px 12px 20px; background: linear-gradient(to bottom, var(--tint), #fff) }
.topline i { color: var(--accent); background: #fff; box-shadow: 0 2px 8px #193e7810, inset 0 0 0 1px #193e780a }
.constellation {
  position: absolute;
  top: 0;
  right: 0;
  height: 100%;
  color: var(--accent);
  opacity: .22;
  mask-image: linear-gradient(125deg, transparent 10%, #000 68%), linear-gradient(#000, transparent);
  mask-composite: intersect;
}
.summary strong, .description {
  margin: 0 20px;
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  overflow: hidden;
  -webkit-line-clamp: 2;
}
.summary strong { font-size: 17px; font-weight: 650; line-height: 1.5; margin-bottom: 6px; -webkit-line-clamp: 1 }
.summary:hover strong { color: var(--semora-green) }
.description { height: 3.3em }
.processing { position: relative; font-size: 13px; color: var(--semora-green) }
.more { position: absolute; right: 14px; top: 18px; display: grid; place-items: center; border-radius: 8px; color: #526580; width: 32px; height: 32px; font-size: 21px }
.more:hover { color: var(--semora-green); background: white }
footer { border-top: 1px solid #edf1f7; margin: 0 20px; padding: 12px 0; font-size: 13px; flex-wrap: wrap }
footer span { gap: 6px }
footer span svg { font-size: 16px }
footer :deep(.t-button) { margin-left: auto }
.back { margin-bottom: 14px; color: #546985; font-size: 14px; gap: 4px; border-radius: 6px; padding: 2px 0 }
.back:hover { color: var(--semora-green) }
.toolbar { justify-content: space-between; flex-wrap: wrap; margin-bottom: 20px }
.identity { overflow-wrap: anywhere; min-width: 0; flex: 1 1 260px }
.identity h1 { font-size: 22px; line-height: 1.4; margin: 0 }
.identity p { margin: 4px 0 0; font-size: 14px; line-height: 1.65 }
.blank { text-align: center; padding: 64px 12px }
.form, .form label { display: grid; gap: 8px }
.form { gap: 18px }
.form span { color: #60718a; font-size: 13px }
@media (max-width: 900px) {
  .steps { grid-template-columns: 1fr }
  .welcome { padding: 32px; gap: 14px; grid-template-columns: 1fr }
  .welcome svg.illustration { max-width: 235px; grid-row: 1 }
  .controls { width: 100%; gap: 8px }
  .controls :deep(.t-input__wrap) { flex: 1; min-width: 145px }
}
@media (prefers-reduced-motion: no-preference) {
  .enter { animation: appear .2s ease-out }
  @keyframes appear { from { opacity: 0; transform: translateY(4px) } }
}
@media (max-width: 540px) {
  .welcome, .steps > div { padding: 18px }
  .welcome h2 { font-size: 19px }
  .welcome p { font-size: 14px; margin: 10px 0 16px }
  .steps h4 { margin: 8px 0 }
  .guide { margin-top: 24px }
  .grid { grid-template-columns: minmax(0, 1fr) }
  .toolbar { gap: 12px; margin-bottom: 16px }
  .identity { flex-basis: 165px }
  .identity h1 { font-size: 18px }
  .identity i { display: none }
}
</style>
