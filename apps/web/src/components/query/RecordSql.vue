<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import { CheckIcon, CopyIcon } from 'tdesign-icons-vue-next'
import { sqlDisplay } from './sqlDisplay'

const props = defineProps<{ sql: string; dialect?: string }>()
const parts = computed(() => sqlDisplay(props.sql))
const copied = ref<'idle' | 'success' | 'failed'>('idle')
let reset: ReturnType<typeof setTimeout>
onUnmounted(() => clearTimeout(reset))

// Legacy clipboard path for intranet deployments over HTTP.
function copyPlainText(text: string) {
  const input = document.createElement('textarea')
  const active = document.activeElement
  input.value = text
  input.readOnly = true
  input.style.cssText = 'position:fixed;left:-9999px;top:0'
  document.body.append(input)
  try {
    input.select()
    return document.execCommand('copy')
  } finally {
    input.remove()
    if (active instanceof HTMLElement) active.focus({ preventScroll: true })
  }
}

async function copySql() {
  try {
    if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(props.sql)
    else if (!copyPlainText(props.sql)) throw new Error()
    copied.value = 'success'
  } catch {
    copied.value = 'failed'
  }
  clearTimeout(reset)
  reset = setTimeout(() => { copied.value = 'idle' }, 2500)
}
</script>

<template>
  <div class="sql-preview">
    <div class="sql-toolbar">
      <span class="dialect">{{ dialect || '生成草案' }}</span>
      <button type="button" aria-live="polite" title="复制原始 SQL，保留参数占位符" @click="copySql">
        <CheckIcon v-if="copied === 'success'" /><CopyIcon v-else />
        {{ copied === 'success' ? '已复制' : copied === 'failed' ? '请手动复制' : '复制 SQL' }}
      </button>
    </div>
    <pre class="code-block" tabindex="0"><code><span v-for="(part, i) in parts" :key="i" :class="[part.kind, { wrap: part.wrap }]">{{ part.text }}</span></code></pre>
  </div>
</template>

<style scoped>
.sql-preview { margin: 12px 0; border-radius: 12px; background: #13213a; color: #e1ebff; overflow: hidden }
.sql-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 12px 8px 17px; border-bottom: 1px solid #31405a; background: #1c2c48; font-size: 12px }
.dialect { overflow-wrap: break-word; min-width: 0; color: #c7d7f5; font-weight: 600 }
.sql-toolbar button { display: inline-flex; align-items: center; gap: 6px; flex: none; padding: 3px 7px; border: 0; border-radius: 5px; color: #e4ecfc; cursor: pointer; background: transparent }
.sql-toolbar button:hover { background: #354967 }
.sql-toolbar svg { font-size: 15px }
.sql-preview .code-block { margin: 0; background: transparent; border-radius: 0; color: inherit; padding: 14px 18px; max-height: min(480px, 52vh); overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font: 13px/1.8 "SFMono-Regular", Consolas, "Liberation Mono", monospace; tab-size: 2 }
.code-block code { font: inherit }
.code-block:focus-visible { outline: 2px solid #86beff; outline-offset: -2px }
.wrap::before { content: '\A'; white-space: pre }
.keyword { color: #90c6ff; font-weight: 600 }
.comment { color: #9eafc9 }
.string { color: #86e3bf }
.number { color: #d5b4ff }
.parameter { color: #ffcc85 }
</style>
