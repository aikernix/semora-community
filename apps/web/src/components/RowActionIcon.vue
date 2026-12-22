<script setup lang="ts">
import { BrowseIcon, DeleteIcon, EditIcon } from 'tdesign-icons-vue-next'

const icons = { view: BrowseIcon, edit: EditIcon, delete: DeleteIcon }
defineProps<{ kind: keyof typeof icons; label: string }>()
</script>

<template>
  <span class="row-action-icon" :class="{ destructive: kind === 'delete' }">
    <span class="caption">{{ label }}</span>
    <component :is="icons[kind]" size="18px" aria-hidden="true" />
  </span>
</template>

<style scoped>
.row-action-icon {
  display: inline-block;
  position: relative;
  color: var(--semora-green);
}
.destructive { color: #b5394a }
button:disabled .row-action-icon { color: inherit }
/* 保留原按钮的可访问名称和文字占位，切换图标时不挤动相邻操作。 */
.caption { display: block; clip-path: inset(50%) }
.row-action-icon :deep(svg) {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  pointer-events: none;
}
</style>
