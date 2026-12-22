<script setup lang="ts">
import {ref,onMounted} from 'vue'
import KnowledgeCatalog from '../modules/knowledge/KnowledgeCatalog.vue'
import KnowledgeTest from '../modules/knowledge/KnowledgeTest.vue'
import {hasRole} from '../auth'
import {api} from '../api'

const tester=ref<InstanceType<typeof KnowledgeTest>>()
const bases=ref([]),loading=ref(true),error=ref('')
async function load(){
  loading.value=true
  error.value=''
  try{bases.value=(await api.get('/knowledge-bases')).data}
  catch(reason:any){error.value=reason.response?.data?.detail||'无法读取知识库'}
  finally{loading.value=false}
}
const configOpen=ref(false),configBusy=ref(false),configMessage=ref('')
const config=ref({base_url:'',api_key:'',api_key_configured:false})
async function openConfig(){
  error.value=''
  try{config.value={...(await api.get('/settings/knowledge')).data,api_key:''};configMessage.value='';configOpen.value=true}
  catch(reason:any){error.value=reason.response?.data?.detail||'无法读取连接配置'}
}
async function configureKnowledge(test=false){
  configBusy.value=true;configMessage.value=''
  try{
    const body={base_url:config.value.base_url,api_key:config.value.api_key}
    if(test){const result=(await api.post('/settings/knowledge/test',body)).data;configMessage.value=`连接成功，可访问 ${result.knowledge_bases} 个知识库。`}
    else{
      await api.put('/settings/knowledge',body)
      config.value.api_key='';bases.value=[];configOpen.value=false;await load()
    }
  }catch(reason:any){configMessage.value=reason.response?.data?.detail||'连接配置操作失败'}
  finally{configBusy.value=false}
}
onMounted(load)
</script>
<template>
  <div class="page management-page knowledge-page">
    <div class="knowledge-content">
      <t-alert v-if="error" theme="error" :message="error"/>
      <KnowledgeCatalog :failed="!!error" :bases="bases" :loading="loading"
        :can-manage="hasRole('data_steward','admin')" @reload="load" @test="tester?.open($event)">
        <template #connection>
          <t-button v-if="hasRole('admin')" variant="outline" @click="openConfig">连接配置</t-button>
        </template>
      </KnowledgeCatalog>
    <t-dialog v-model:visible="configOpen" header="WeKnora 连接配置" :footer="false" width="560px"><div class="config-form management-controls"><label>服务地址<t-input v-model="config.base_url" placeholder="例如：http://服务器地址:8088" /></label><label>API Key<t-input v-model="config.api_key" type="password" autocomplete="new-password" :placeholder="config.api_key_configured?'已配置，留空保留原值；更换实例时须重新填写':'填写 WeKnora API Key'" /></label><t-alert v-if="configMessage" :message="configMessage" /><p>更换实例不会自动替换业务域已绑定的知识库，请保存后核对并重新选择。</p><div class="header-actions"><t-button variant="outline" :loading="configBusy" :disabled="!config.base_url" @click="configureKnowledge(true)">测试连接</t-button><t-button theme="primary" :loading="configBusy" :disabled="!config.base_url" @click="configureKnowledge(false)">保存配置</t-button></div></div></t-dialog>
      <KnowledgeTest ref="tester"/>
    </div>
  </div>
</template>

<style scoped>
.config-form { display: grid; gap: 16px; }
.config-form label { display: grid; gap: 6px; }
.config-form .header-actions { display: flex; justify-content: flex-end; gap: 8px; }
.knowledge-content > .t-alert { margin-bottom: 16px }
</style>
