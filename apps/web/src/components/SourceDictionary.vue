<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { MessagePlugin } from 'tdesign-vue-next'
import { AddIcon, BrowseIcon, DeleteIcon, EditIcon, UploadIcon } from 'tdesign-icons-vue-next'
import { api } from '../api'

const props = defineProps<{ sourceId:string }>()
const base = '/datasources/' + encodeURIComponent(props.sourceId) + '/dictionary'
interface Entry {
  id?:string; title:string; content:string; preview?:string; table_name:string|null; column_name:string|null
  source_file?:string; source_location?:string
}
interface Progress {
  issues?: { sheet:string; row:number; end_row?:number; field:string; reason:string }[]
  state:string; file?:string; message?:string; done?:number; total?:number; added?:number
  duplicates?:number; failed?:number; sheets?:{name:string;rows:number;error:string;status?:string}[]
}
const progress=ref<Progress>({state:'idle'})
const q=ref(''), page=ref(1), total=ref(0), rows=ref<Entry[]>([]), selected=ref<Entry>(), file=ref<HTMLInputElement>()
const viewing=ref(false)
const saving=ref(false), uploading=ref(false), error=ref('')
let timer:number|undefined, disposed=false, version=0
function message(e:any){return e.response?.data?.detail || '操作失败，请稍后重试'}
async function load(n=1){
  const seq=++version
  try{
    const {data}=await api.get(base,{params:{page:n,q:q.value}})
    if(seq!==version)return
    if(!data.items.length && n>1){void load(n-1);return}
    page.value=n; rows.value=data.items;total.value=data.total;error.value=''
  }catch(e){error.value=message(e)}
}
async function poll(){
  clearTimeout(timer)
  try{
    progress.value=(await api.get(base+'/progress')).data
    if(disposed)return
    if(progress.value.state==='running') timer=window.setTimeout(poll,1800)
    else await load()
  }catch(e){error.value=message(e)}
}
onMounted(()=>{void load();void poll()})
onUnmounted(()=>{disposed=true;clearTimeout(timer)})
async function upload(){
  const f=file.value?.files?.[0]
  if(!f || !file.value)return
  file.value.value=''
  if(!/\.xlsx?$/i.test(f.name)||f.size>12*1024*1024){error.value='请选择不超过 12 MB 的 Excel 文件';return}
  uploading.value=true
  try{
    const form=new FormData()
    form.append('file',f)
    progress.value=(await api.post(base+'/import',form)).data
    q.value='';error.value=''
    await poll()
  }catch(e){error.value=message(e)}finally{uploading.value=false}
}
let entryRequest = 0
async function openEntry(row?: Entry, mode: 'view' | 'edit' = 'edit') {
  const request = ++entryRequest
  try {
    const entry = row ? (await api.get<Entry>(base + '/' + row.id)).data :
      { title: '', content: '', column_name: '', table_name: '' }
    if (request !== entryRequest || disposed) return
    viewing.value = mode === 'view'
    selected.value = entry
  } catch (e) {
    if (request === entryRequest && !disposed) error.value = message(e)
  }
}
async function save(){
  const row=selected.value
  if(!row||viewing.value||saving.value)return
  saving.value=true
  try{
    const {title,content,column_name,table_name}=row
    await api.request({url:base+(row.id?'/'+row.id:''),method:row.id?'put':'post',data:{title,content,column_name,table_name}})
    selected.value=undefined; q.value='';await load()
    void MessagePlugin.success('已保存')
  }catch(e){void MessagePlugin.error(message(e))}finally{saving.value=false}
}
async function remove(id?:string){
  try{await api.delete(base+'/'+id);await load(page.value)}catch(e){error.value=message(e)}
}
</script>

<template>
    <div class="dictionary">
      <div class="bar">
        <t-input v-model="q" clearable placeholder="搜索名称、表、字段或原文" @enter="load()" @clear="load()" />
        <t-button variant="outline" @click="load()">搜索</t-button>
        <span class="space"></span>
        <input ref="file" type="file" hidden accept=".xls,.xlsx" @change="upload">
        <t-button theme="primary" variant="outline" @click="openEntry()">
          <template #icon><AddIcon/></template>新增字典项
        </t-button>
        <t-button theme="primary" :loading="uploading || progress.state==='running'" @click="file?.click()">
          <template #icon><UploadIcon/></template>导入 Excel
        </t-button>
      </div>
      <small>支持 .xlsx、.xls，最大 12 MB。只导入有明确码值映射的字段。非空工作表会分批发送预览给系统配置的模型。保存后即可用于问数。</small>
      <div v-if="error" role="alert">{{error}} <button @click="poll">刷新</button></div>
      <details v-if="progress.state!=='idle'" :open="progress.state==='partial' || (progress.state!=='running' && !!progress.issues?.length)" class="report">
        <summary>{{ progress.file }} ·
          <template v-if="progress.state==='running'">正在分析 {{progress.done||0}} / {{progress.total||'…'}} 批</template>
          <template v-else-if="progress.message">{{progress.message}}</template>
          <template v-else>{{progress.state==='partial'?'部分未完成':'导入完成'}} · 新增 {{progress.added}} 条，跳过 {{progress.duplicates}} 条重复记录</template>
          <span v-if="progress.state!=='running' && progress.issues?.length" class="issue-count">{{progress.issues.length}} 项异常</span>
        </summary>
        <ul v-if="progress.state!=='running' && progress.issues?.length" class="issues" aria-label="导入报告">
          <li v-for="(item,index) in progress.issues" :key="index">
            <strong v-if="item.field">{{item.field}}</strong>
            <small>{{item.sheet}} · 第 {{item.row}}{{item.end_row && item.end_row !== item.row ? "–"+item.end_row : ""}} 行</small>
            <p>{{item.reason}}</p>
          </li>
        </ul>
        <div v-for="s in progress.sheets?.filter(s => s.error)" :key="s.name">{{s.name}} · {{s.error || s.rows+' 个非空行'+(s.status?' · '+s.status:'')}}</div>
        <div v-if="progress.failed">{{progress.failed}} 批存在解析异常，已保留通过校验的字典项。</div>
      </details>
      <div class="scroll">
        <table>
          <thead><tr><th>名称</th><th>表 / 字段</th><th>字典内容</th><th>操作</th></tr></thead>
          <tbody><tr v-for="r in rows" :key="r.id">
            <td><strong>{{r.title}}</strong><small>{{r.source_location||'手动创建'}}</small></td>
            <td><div :title="r.table_name||''">{{r.table_name||'—'}}</div><small>{{r.column_name||'—'}}</small></td>
            <td><div>{{r.preview}}</div></td>
            <td>
              <span class="entry-actions" role="group" :aria-label="r.title + '的操作'">
                <button type="button" aria-label="查看字典项" title="查看" aria-haspopup="dialog" @click="openEntry(r, 'view')">
                  <BrowseIcon aria-hidden="true" />
                </button>
                <button type="button" aria-label="编辑字典项" title="编辑" aria-haspopup="dialog" @click="openEntry(r)">
                  <EditIcon aria-hidden="true" />
                </button>
                <t-popconfirm content="确定删除该字典项？" @confirm="remove(r.id)">
                  <button type="button" class="remove" aria-label="删除字典项" title="删除">
                    <DeleteIcon aria-hidden="true" />
                  </button>
                </t-popconfirm>
              </span>
            </td>
          </tr></tbody>
        </table>
        <p v-if="!rows.length" class="empty">{{q?'未找到匹配的字典项':'暂无字典项，可导入 Excel 或手动新增。'}}</p>
      </div>
      <t-pagination v-if="total" :total="total" :page-size="20" :current="page" :show-page-size="false" @current-change="load"/>
    </div>
    <t-dialog :visible="!!selected" :header="viewing ? '查看字典项' : selected?.id ? '编辑字典项' : '新增字典项'" width="min(620px,94vw)" :footer="false" :close-on-overlay-click="false" @close="selected=undefined">
      <form v-if="selected" @submit.prevent="save">
        <label>名称<t-input v-model="selected.title" :readonly="viewing" maxlength="200"/></label>
        <div class="bar">
          <label>表名<t-input :value="selected.table_name||''" :readonly="viewing" :placeholder="viewing ? '—' : '可选，建议包含 Schema'" @change="(v:string|number)=>selected!.table_name=String(v)"/></label>
          <label>字段名<t-input :value="selected.column_name||''" :readonly="viewing" :placeholder="viewing ? '—' : '可选'" @change="(v:string|number)=>selected!.column_name=String(v)"/></label>
        </div>
        <label>字典内容<t-textarea v-model="selected.content" :readonly="viewing" :autosize="{minRows:5,maxRows:11}"/></label>
        <small v-if="selected.source_file">{{selected.source_file}} · {{selected.source_location}}</small>
        <div class="bar">
          <span class="space"></span>
          <t-button type="button" variant="outline" @click="selected=undefined">{{ viewing ? '关闭' : '取消' }}</t-button>
          <t-button v-if="!viewing" type="submit" :loading="saving" :disabled="!selected.title.trim()||!selected.content.trim()">保存</t-button>
        </div>
      </form>
    </t-dialog>
</template>

<style scoped>
.dictionary,form {display:grid;gap:14px;grid-template-columns:minmax(0,1fr);color:var(--semora-ink)}
.dictionary {flex:1; min-height:0; overflow:auto; padding:18px 22px; align-content:start; grid-template-rows: auto auto; font-size:14px}
.bar {display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.bar :deep(.t-input__wrap){flex:1 1 210px;min-width:0;max-width:310px}
.space,label {flex:1}
label {display:grid;gap:5px}
small {display:block;font-size:12px;color:#64758d;overflow-wrap:anywhere}
.report {background:#f0f5ff;padding:10px 14px;border-radius:8px;max-height:200px;overflow:auto}
.issue-count {margin-left:8px;color:#924609;font-weight:600}
.issues {padding:0;margin:8px 0 0;list-style:none}
.issues li {background:white;border-left:3px solid #e6a23c;padding:8px 12px;overflow-wrap:anywhere}
.issues li+li {margin-top:6px}
.issues small {display:inline;margin-left:10px}
.issues p {margin:4px 0 0;font-size:13px}
summary {cursor:pointer}
.scroll {min-height:160px;overflow:auto}
table {width:100%;min-width:720px;text-align:left;table-layout:fixed;border-spacing:0}
th,td {padding:11px;border-bottom:1px solid var(--semora-line);overflow-wrap:anywhere}
th {background:#f5f8fc;position:sticky;top:0}
th:first-child {width:22%} th:nth-child(2){width:25%} th:last-child{width:152px;text-align:center}
td div {overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
[role="alert"] button, .entry-actions button {background:none;border:none;color:var(--semora-green);font:inherit;cursor:pointer}
.entry-actions {display:flex;justify-content:center;align-items:center;gap:6px}
.entry-actions button {
  display:grid;
  place-items:center;
  width:34px;
  height:34px;
  padding:0;
  border-radius:7px;
  font-size:18px;
}
.entry-actions button:is(:hover,:focus-visible) {background:var(--semora-green-soft)}
.entry-actions button.remove {color:#b5394a}
.entry-actions button.remove:is(:hover,:focus-visible) {background:#ffeaee}
@media (pointer:coarse) {
  th:last-child {width:166px}
  .entry-actions button {width:44px;height:44px}
}
[role=alert]{color:var(--td-error-color)}
.empty {text-align:center;padding:48px 0;color:#64758d}
</style>
