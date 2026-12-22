<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from 'vue'
import MarkdownIt from 'markdown-it'
import {api} from '../../api'

const props=defineProps<{text:string;kb:string}>()
const emit=defineEmits<{navigate:[slug:string]}>()
const md=new MarkdownIt({html:false,breaks:true})
const escape=md.utils.escapeHtml
const resource=/^resource:\/\/([a-zA-Z0-9_-]{1,128})$/
function resourceLink(id:string,title:string){
  return '<a href="#attachment" data-resource="'+escape(id)+'">'+escape(title||'查看附件')+' ↗</a>'
}
md.inline.ruler.before('link','knowledge',(state,silent)=>{
  const src=state.src.slice(state.pos)
  const wiki=/^\[\[([^\]|\n]+)(?:\|([^\]\n]+))?\]\]/.exec(src)
  const file=/^resource:\/\/([\w-]{1,128})/.exec(src)
  if(!wiki&&!file)return false
  if(!silent){
    const token=state.push('knowledge','',0)
    token.meta=wiki?{slug:wiki[1]!.trim(),title:wiki[2]||wiki[1]}:{id:file![1]}
  }
  state.pos+=(wiki||file)![0].length
  return true
})
md.renderer.rules.knowledge=(tokens,i)=>{
  const {id,title,slug}=tokens[i]!.meta as {id?:string;title:string;slug:string}
  return id?resourceLink(id,'查看附件'):'<a data-page="'+escape(slug)+'" href="#page">'+escape(title)+'</a>'
}
md.renderer.rules.image=(tokens,i)=>{
  const t=tokens[i]!,src=String(t.attrGet('src')||''),id=resource.exec(src)?.[1]
  if(id)return resourceLink(id,t.content)
  if(/^https?:\/\//i.test(src))return '<a target="_blank" rel="noopener noreferrer" href="'+escape(src)+'">'+escape(t.content||'查看图片')+'</a>'
  return escape(t.content)
}
md.renderer.rules.link_open=(tokens,i)=>{
  const url=String(tokens[i]!.attrGet('href')||''),id=resource.exec(url)?.[1]
  if(id)return '<a href="#attachment" data-resource="'+escape(id)+'">'
  return /^https?:\/\//i.test(url)?'<a target="_blank" rel="noopener noreferrer" href="'+escape(url)+'">':'<a>'
}
const markup=computed(()=>md.render(props.text))
const src=ref(''),type=ref(''),label=ref(''),pending=ref(false),error=ref('')
let version=0
function clear(){
  version++
  if(src.value)URL.revokeObjectURL(src.value)
  src.value='';pending.value=false;error.value=''
}
watch(()=>props.text,clear)
onUnmounted(clear)
async function follow(e:MouseEvent){
  const a=(e.target as HTMLElement).closest('a')
  if(!a)return
  if(a.dataset.page){e.preventDefault();emit('navigate',a.dataset.page);return}
  if(!a.dataset.resource)return
  e.preventDefault()
  clear()
  const current=version
  pending.value=true
  label.value=a.textContent?.replace(/ ↗$/,'')||'附件'
  try{
    const res=await api.get<Blob>('/knowledge-bases/'+encodeURIComponent(props.kb)+'/resources/'+encodeURIComponent(a.dataset.resource),{responseType:'blob'})
    if(current!==version)return
    type.value=res.data.type
    src.value=URL.createObjectURL(res.data)
  }catch(e:any){if(current===version)error.value=e.response?.status===413?'附件过大，请下载原文档。':'无法打开附件，请检查原文档是否仍可访问。'}
  finally{if(current===version)pending.value=false}
}
</script>
<template>
  <article class="markdown" @click="follow" v-html="markup"/>
  <t-dialog :visible="pending||!!src||!!error" :header="label" width="min(980px,94vw)" :footer="false" @close="clear">
    <t-loading v-if="pending" text="读取附件中"/>
    <t-alert v-else-if="error" theme="error" :message="error"/>
    <template v-else-if="src">
      <a v-if="type.startsWith('image/')" :href="src" target="_blank" rel="noopener"><img :src="src" :alt="label"/></a>
      <iframe v-else-if="type==='application/pdf'" :title="label" :src="src"/>
      <a :href="src" :download="label">下载附件</a>
    </template>
  </t-dialog>
</template>
<style scoped>
.markdown { font-size: 15px; line-height: 1.85; color: #354b67; overflow-wrap: anywhere; overflow: auto }
.markdown :deep(:is(h1,h2,h3,h4)) { color: #162844; line-height: 1.5; margin: 24px 0 10px; font-size: 16px }
.markdown :deep(h1) { font-size: 22px }
.markdown :deep(h2) { font-size: 18px; padding-bottom: 8px; border-bottom: 1px solid #e1e8f2 }
.markdown :deep(p) { margin: 8px 0 12px }
.markdown :deep(:is(ul,ol)) { margin: 8px 0; padding-left: 1.5em }
.markdown :deep(li + li) { margin-top: 4px }
.markdown :deep(> :first-child) { margin-top: 0 }
.markdown :deep(a[href]), a { color: var(--semora-green); text-decoration: underline; text-underline-offset: 3px }
.markdown :deep(a[data-resource]) { display: inline-block; background: #eef5ff; padding: 3px 9px; border-radius: 7px }
.markdown :deep(blockquote) { background: #f5f8ff; border-left: 3px solid #acc6ff; padding: 4px 16px; margin: 14px 0 }
.markdown :deep(pre) { white-space: pre-wrap; background: #f5f7fb; padding: 12px; border-radius: 8px }
.markdown :deep(table) { display: block; overflow-x: auto; border-collapse: collapse; font-size: 14px; margin: 14px 0 }
.markdown :deep(:is(th,td)) { border: 1px solid #e1e8f2; padding: 8px 12px; min-width: 6em; vertical-align: top }
.markdown :deep(th) { color: #162844; background: #f1f5fc }
.markdown :deep(tr:nth-child(even) td) { background: #fafbfd }
img, iframe { width: 100%; max-height: 68vh; object-fit: contain }
iframe { height: 65vh; border: none }
</style>
