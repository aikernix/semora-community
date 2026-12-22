<script setup lang="ts">
import {ref,onUnmounted} from 'vue'
import {BookIcon, SearchIcon} from 'tdesign-icons-vue-next'
import {api,type KnowledgeResearchResult} from '../../api'
const testOpen=ref(false),testBinding=ref<{domain:string;kbId:string;domainName:string;kbName:string}|null>(null)
const query=ref(''),research=ref<KnowledgeResearchResult|null>(null),testing=ref(false),testError=ref('')
let testVersion=0,requestController:AbortController|undefined
function closeTest(){testVersion++;requestController?.abort();testing.value=false;testOpen.value=false}
async function testRetrieval(){
  if(testing.value||!query.value.trim()||!testBinding.value)return
  const revision=++testVersion;const controller=new AbortController();requestController=controller
  testing.value=true;research.value=null;testError.value=''
  try{
    // The server enforces the saved task deadline. Closing the panel still aborts the request.
    const result=(await api.post<KnowledgeResearchResult>('/knowledge/research',{query:query.value.trim(),knowledge_base_ids:[testBinding.value.kbId]},{timeout:0,signal:controller.signal})).data
    if(revision===testVersion)research.value=result
  }catch(reason:any){if(revision===testVersion&&!controller.signal.aborted)testError.value=reason.response?.data?.detail||'知识检索测试失败'}
  finally{if(revision===testVersion)testing.value=false}
}


function open(base:{id:string;name:string},domainName=base.name){
  closeTest()
  testBinding.value={kbId:base.id,kbName:base.name,domain:'',domainName}
  query.value='';research.value=null;testError.value='';testOpen.value=true
}
defineExpose({open})
onUnmounted(closeTest)
</script>
<template>
    <t-drawer :close-btn="true" v-if="testOpen" :visible="testOpen" :close-on-esc-keydown="true" :header="`${testBinding?.domainName||''} · 知识检索测试`" :footer="false" size="min(840px,96vw)" @close="closeTest">
      <div class="retrieval-test management-controls">
        <div class="test-context"><BookIcon/><span>{{testBinding?.kbName}}</span></div>
        <label>查询需求<t-textarea v-model="query" :disabled="testing" :autosize="{minRows:4,maxRows:10}" placeholder="输入要检索的业务问题或知识需求，可分行补充背景。" /></label>
        <div class="test-actions"><t-button theme="primary" :loading="testing" :disabled="!query.trim()" @click="testRetrieval"><template #icon><SearchIcon/></template>开始检索</t-button></div>
        <t-alert v-if="testError" theme="error" :message="testError" />
        <div v-if="research" class="research-result">
          <section class="answer"><small>检索概况</small><p>{{research.answer}}</p></section>
          <section class="knowledge-points">
            <h3>检索到的知识点（{{research.evidence.length}}）</h3>
            <article v-for="(item,index) in research.evidence" :key="`${item.knowledge_base_id}-${item.chunk_id}-${index}`">
              <strong>{{item.title||`知识点 ${index+1}`}}</strong>
              <small>{{[item.locator,item.revision].filter(Boolean).join(' · ')}}</small>
              <p>{{item.summary}}</p>
            </article>
            <p v-if="!research.evidence.length" class="hint">未检索到相关知识点，可补充背景或调整查询描述后重试。</p>
          </section>
          <details v-if="research.steps.length" class="trace"><summary>查看检索过程</summary><article v-for="(step,index) in research.steps" :key="index"><strong>步骤 {{index+1}}</strong><p>{{step.summary}}</p></article></details>
        </div>
        <div v-else-if="!testing" class="test-empty">输入查询需求，检索相关知识点及其来源。</div>
      </div>
    </t-drawer>
</template>
<style scoped>
.retrieval-test {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-bottom: 24px;
  color: #162844;
  font-size: 14px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.retrieval-test label { display: grid; gap: 8px; font-weight: 600 }
.retrieval-test :deep(.t-textarea__inner) { font-weight: 400; line-height: 1.75; padding: 12px 14px; border-radius: 10px }
.test-context { display: flex; align-items: center; gap: 10px; background: #f5f7fb; padding: 12px 16px; border-radius: 10px }
.test-context svg { flex: none; color: var(--semora-green); font-size: 20px }
.test-actions { display: flex; justify-content: flex-end }
.research-result { display: grid; gap: 20px; border-top: 1px solid #e1e8f2; padding-top: 20px }
.answer { padding: 14px 18px; background: #f2f6ff; border: 1px solid #dee9ff; border-radius: 12px }
.answer small { color: var(--semora-green); font-weight: 600; font-size: 14px }
.research-result p { margin: 6px 0 0; line-height: 1.8; white-space: pre-wrap; color: #455a75 }
.knowledge-points h3 { font-size: 15px; margin: 0 }
.knowledge-points article { border: 1px solid #e1e8f2; border-radius: 12px; padding: 16px 18px; margin-top: 12px }
.knowledge-points small { display: block; color: #60718a; margin-top: 4px; font-size: 12px }
.knowledge-points small:empty { display: none }
.trace { border-top: 1px solid #e1e8f2; padding-top: 16px; font-size: 13px }
.trace summary { cursor: pointer; color: var(--semora-green); width: fit-content }
.trace article { margin: 14px 0 0 4px; padding-left: 14px; border-left: 2px solid #dbe7ff }
.trace p { margin: 2px 0 0 }
.test-empty { padding: 42px 12px; text-align: center; background: #f7f9fc; color: #60718a; border-radius: 12px }
</style>
