<script setup lang="ts">
import { ref } from 'vue'
import { ChevronRightIcon } from 'tdesign-icons-vue-next'

defineProps<{
  title: string
  meta: string
  details: Record<string, string | number>
}>()
const visible = ref(false)
function close() { visible.value = false }
</script>

<template>
  <button type="button" class="binding-node" aria-haspopup="dialog" @click="visible = true">
    <span class="node-icon"><slot /></span>
    <span class="node-text">
      <strong :title="title">{{ title }}</strong>
      <small>{{ meta }}</small>
    </span>
    <ChevronRightIcon aria-hidden="true" />
  </button>
  <t-dialog v-if="visible" :visible="true" :header="title" width="min(440px,94vw)" :footer="false" @close="close">
    <dl class="node-details">
      <div v-for="(value, label) in details" :key="label">
        <dt>{{ label }}</dt><dd>{{ value }}</dd>
      </div>
    </dl>
    <div class="node-actions"><slot name="actions" :close="close" /></div>
  </t-dialog>
</template>

<style scoped>
.binding-node {
  display: flex;
  align-items: center;
  gap: 10px;
  text-align: left;
  width: 100%;
  padding: 13px 10px 13px 13px;
  min-height: 74px;
  color: var(--semora-ink);
  font: inherit;
  background: white;
  border: 1px solid #dce5f2;
  border-radius: 11px;
  box-shadow: 0 3px 9px #1c3f800d;
  cursor: pointer;
  transition: border-color .16s, box-shadow .16s, background .16s;
}
.binding-node:hover { border-color: #94b6f7; box-shadow: 0 4px 12px #1c3f801c; background: #f8fbff; }
.binding-node:focus-visible { outline: 2px solid var(--semora-green); outline-offset: 2px; }
.node-icon {
  --database-icon-size: 21px;
  flex: none;
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  background: var(--node-icon-bg, #ebf2ff);
}
.node-text { display: grid; flex: 1; min-width: 0; gap: 3px; line-height: 1.45; }
.node-text strong {
  font-size: 14px;
  font-weight: 620;
  overflow-wrap: anywhere;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
.node-text small { color: var(--semora-muted); font-size: 12px; overflow-wrap: anywhere; }
.binding-node > svg { flex: none; color: #8195b1; font-size: 14px; }
.node-details { margin: 0; }
.node-details > div { display: flex; justify-content: space-between; gap: 12px; padding: 12px 0; }
.node-details > div + div { border-top: 1px solid var(--semora-line); }
.node-details dt { color: var(--semora-muted); white-space: nowrap; }
.node-details dd { margin: 0; overflow-wrap: anywhere; text-align: right; color: var(--semora-ink); }
.node-actions { display: flex; justify-content: space-between; align-items: center; margin-top: 18px; }
.node-actions:empty { display: none; }
</style>
