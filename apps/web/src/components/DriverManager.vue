<script setup lang="ts">
import RowActionIcon from './RowActionIcon.vue'
import { ref } from 'vue'
import { api } from '../api'

const emit = defineEmits<{ loaded: [drivers: any[]] }>()
const drivers = ref<any[]>([])
const error = ref('')
const busy = ref(false)
const showDrivers = ref(false)
const editingDriverId = ref('')
const fileVersion = ref(0)
const driverFiles = ref<File[]>([])
const defaultConfig = JSON.stringify({
  name: '', driver_class: '', version: '', enabled: false, dialect: '', readonly_strategy: '',
  pagination: 'baseline', type_mapping: {}, metadata_queries: {},
}, null, 2)
const driverConfig = ref(defaultConfig)
const driverKeys=['name','driver_class','version','enabled','dialect','readonly_strategy','pagination','type_mapping','metadata_queries']

function config(driver: any) {
  return Object.fromEntries(driverKeys.filter(key => key in driver).map(key => [key, driver[key]]))
}
function editDriver(driver: any) {
  editingDriverId.value = driver.id
  driverConfig.value = JSON.stringify(config(driver), null, 2)
}
async function refresh(change?: () => Promise<unknown>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (change) await change()
    drivers.value = (await api.get('/settings/database-drivers')).data
    emit('loaded', drivers.value)
    resetForm()
  } catch (e: any) {
    const detail = e.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : e instanceof SyntaxError ? '请检查驱动配置 JSON' : '驱动操作失败，请刷新后重试'
  } finally { busy.value = false }
}
function resetForm() {
  fileVersion.value++
  driverFiles.value = []
  editingDriverId.value = ''
  driverConfig.value = defaultConfig
}
function open() {
  resetForm()
  showDrivers.value = true
  drivers.value = []
  void refresh()
}
function installDriver() {
  void refresh(async () => {
    const value = JSON.parse(driverConfig.value)
    if (editingDriverId.value) return api.put('/settings/database-drivers/' + editingDriverId.value, value)
    const data = new FormData()
    data.append('config', driverConfig.value)
    driverFiles.value.forEach(file => data.append('files', file))
    return api.post('/settings/database-drivers', data, { timeout: 200000 })
  })
}
function toggleDriver(driver: any) {
  void refresh(() => api.put('/settings/database-drivers/' + driver.id, { ...config(driver), enabled: !driver.enabled }))
}
</script>

<template>
  <t-button variant="outline" @click="open">驱动管理</t-button>
  <t-dialog v-model:visible="showDrivers" header="管理员 JDBC 驱动" :footer="false" width="min(720px, 94vw)">
    <div class="driver-dialog management-controls">
      <t-alert v-if="error" theme="error" :message="error" />
      <div v-for="driver in drivers" :key="driver.id" class="driver-row">
        <strong>{{ driver.name }} {{ driver.version }}</strong>
        <span>{{ driver.enabled ? '已启用' : '未启用' }}</span>
        <template v-if="!driver.builtin">
          <t-button :disabled="busy" size="small" variant="text" title="编辑驱动" @click="editDriver(driver)"><RowActionIcon kind="edit" label="编辑" /></t-button>
          <t-button :disabled="busy" size="small" variant="text" @click="toggleDriver(driver)">{{ driver.enabled ? '停用' : '启用' }}</t-button>
        </template>
      </div>
      <label v-if="!editingDriverId">驱动 JAR
        <input :key="fileVersion" :disabled="busy" type="file" accept=".jar" multiple @change="driverFiles=Array.from(($event.target as HTMLInputElement).files||[])" />
      </label>
      <label>驱动配置 JSON
        <t-textarea v-model="driverConfig" :disabled="busy" :autosize="{minRows:8,maxRows:16}" />
      </label>
      <div class="header-actions">
        <t-button v-if="editingDriverId" variant="text" @click="resetForm">取消编辑</t-button>
        <t-button :loading="busy" @click="installDriver">{{ editingDriverId ? '保存适配' : '上传驱动包' }}</t-button>
      </div>
    </div>
  </t-dialog>
</template>

<style scoped>
.driver-dialog label { display: flex; flex-direction: column; gap: 8px; font-weight: 600; color: #243c5a; }
.header-actions { display: flex; gap: 8px; }
.driver-dialog { display: flex; flex-direction: column; gap: 16px; }
.driver-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; padding: 10px; gap: 8px; border-bottom: 1px solid var(--semora-line); overflow-wrap: anywhere; }
.driver-dialog .header-actions { justify-content: flex-end; }
</style>
