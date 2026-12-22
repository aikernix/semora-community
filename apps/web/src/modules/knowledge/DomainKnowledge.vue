<script setup lang="ts">
import {computed,onMounted,ref} from 'vue'
import DomainBindingNode from '../../components/DomainBindingNode.vue'
import {AddIcon,BookOpenIcon,SearchIcon} from 'tdesign-icons-vue-next'
import {api} from '../../api'
import KnowledgeTest from './KnowledgeTest.vue'
interface Base{id:string;name:string;documents:number;canBind?:boolean}
const props=defineProps<{domain:string;name:string;manage:boolean}>()
const emit=defineEmits<{ saved:[] }>()
const bindingVersion=ref<string>()
const path='/ontology/drafts/'+encodeURIComponent(props.domain)
const bases=ref<Base[]>([]),ids=ref<string[]>([]),picked=ref<string[]>([])
const loading=ref(true),saving=ref(false),editing=ref(false),error=ref(''),notice=ref('')
const tester=ref<InstanceType<typeof KnowledgeTest>>()
const available=computed(()=>bases.value.filter(b=>!ids.value.includes(b.id)))
const find=(id:string)=>bases.value.find(b=>b.id===id)
const removing=ref('')
const canBind=computed(()=>props.manage && !loading.value && !saving.value && (!error.value || editing.value || !!removing.value))
function openPicker(){ if(canBind.value) editing.value=true }
defineExpose({count:computed(()=>ids.value.length), saving})
async function load(){
  loading.value=true;error.value=''
  try{
    const [draft,list]=await Promise.all([api.get(path),api.get('/knowledge-bases')])
    bindingVersion.value=draft.data.bindingVersion
    ids.value=draft.data.knowledgeBaseIds||[]
    bases.value=list.data
  }catch{error.value='无法读取知识库绑定，请检查知识服务后重试。'}
  finally{loading.value=false}
}
async function save(){
  if(saving.value)return
  saving.value=true;error.value='';notice.value=''
  try{
    const current=ids.value
    const next=removing.value?current.filter(id=>id!==removing.value):Array.from(new Set([...current,...picked.value]))
    if(next.length>20){error.value='每个业务域最多绑定 20 个知识库。';return}
    await api.patch(path+'/knowledge-bases',{knowledgeBaseIds:next,bindingVersion:bindingVersion.value})
    await load()
    emit('saved')
    notice.value=removing.value?'已解除绑定，原知识库和文档保留。':'已保存绑定，新查询将使用更新后的知识库。'
    close()
  }catch(e:any){
    const detail=e.response?.data?.detail
    if(e.response?.status===409){close();await load()}
    error.value=typeof detail==='string'?detail:'保存失败，请刷新后重试。'
  }finally{saving.value=false}
}
function close(){editing.value=false;removing.value='';picked.value=[];error.value=''}
onMounted(load)
</script>
<template>
  <section class="knowledge binding-group" aria-label="已绑定知识库">
    <header class="binding-heading">
      <h3>知识库</h3>
      <span v-if="!loading && (!error || ids.length)" class="count">{{ ids.length }}</span>
      <t-button v-if="manage" size="small" theme="primary" variant="text" aria-label="绑定知识库"
                :disabled="!canBind" @click="openPicker">
        <template #icon><AddIcon aria-hidden="true"/></template>绑定
      </t-button>
    </header>
    <t-alert v-if="notice" theme="success" :message="notice" closable @close="notice=''"/>
    <div class="binding-stack">
      <div v-if="loading" class="binding-empty">正在读取知识库…</div>
      <div v-else-if="error&&!editing&&!removing" class="binding-empty">
        {{error}} <t-button variant="text" theme="primary" @click="load">重新加载</t-button>
      </div>
      <p v-else-if="!ids.length" class="binding-empty">还没有绑定知识库</p>
      <article v-for="id in ids" :key="id">
        <DomainBindingNode :title="find(id)?.name || '当前不可访问的知识库'"
                           :meta="find(id) ? find(id)?.documents + ' 份文档' : '不可访问'"
                           :details="{'所属业务域':name, '文档数量':find(id)?.documents ?? '不可访问'}">
          <BookOpenIcon class="book-icon" aria-hidden="true"/>
          <template #actions="{ close }">
            <t-button v-if="manage" variant="text" theme="danger" :disabled="saving || loading"
                      @click="close(); removing=id">解除绑定</t-button>
            <t-button v-if="find(id)" theme="primary"
                      @click="close(); tester?.open(find(id)!, name)">
              <template #icon><SearchIcon/></template>检索测试
            </t-button>
          </template>
        </DomainBindingNode>
      </article>
    </div>
    <KnowledgeTest ref="tester"/>
    <t-dialog :visible="editing||!!removing" :header="removing?'解除绑定':'绑定知识库'"
      :confirm-btn="{theme:removing?'danger':'primary',content:removing?'解除绑定':'保存绑定',loading:saving,disabled:!removing&&!picked.length}"
      :cancel-btn="{disabled:saving}" @close="!saving&&close()" @confirm="save">
      <p v-if="removing">解除「{{name}}」与「{{find(removing)?.name||removing}}」的绑定？其他业务域和原文档不受影响。</p>
      <template v-else>
        <p>为「{{name}}」选择知识库，支持多选。</p>
        <t-select v-if="available.length" v-model="picked" multiple filterable :disabled="saving"
          placeholder="搜索或选择知识库" :options="available.map(b=>({label:b.name,value:b.id}))"/>
        <p v-else>{{bases.length?'可用知识库均已绑定。':'请先在知识中心创建知识库。'}}</p>
      </template>
      <t-alert v-if="error" theme="error" :message="error"/>
    </t-dialog>
  </section>
</template>
<style scoped>
.knowledge { --node-icon-bg: #e4f7f3; }
.book-icon { color: #13827e; font-size: 21px; flex: none; }
.knowledge > .t-alert { margin-block: 8px; }
</style>
