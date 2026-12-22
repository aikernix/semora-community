<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'

const props = defineProps<{ sourceCount: number; knowledgeCount: number }>()
const CARD_LIMIT = 4
const map = ref<HTMLElement>()
const junction = ref<HTMLElement>()
const lines = ref<{ d: string; x: number; y: number; source: boolean }[]>([])

// Both stacks can change independently (including after the knowledge request resolves).
// Measure the real cards so wrapped names, empty groups and browser zoom stay aligned.
function draw() {
  const area = junction.value?.getBoundingClientRect()
  if (!map.value || !area?.width) {
    lines.value = []
    return
  }
  const w = area.width, h = area.height
  // A compact side has one fixed anchor, regardless of the other side or its scroll position.
  const anchors = map.value.querySelectorAll(
    '.binding-side.grouped .binding-stack:has(.binding-node), .binding-side:not(.grouped) .binding-node',
  )
  lines.value = Array.from(anchors, node => {
    const rect = node.getBoundingClientRect()
    const source = !!node.closest('.sources')
    const y = rect.top - area.top + rect.height / 2
    const bend = w * (source ? 0.25 : 0.75)
    return {
      source, y, x: source ? 3 : w - 3,
      d: `M${source ? 0 : w} ${y} C${bend} ${y} ${bend} ${h / 2} ${w / 2} ${h / 2}`,
    }
  })
}

let observer: ResizeObserver | undefined
function observe() {
  observer?.disconnect()
  if (map.value) {
    map.value.querySelectorAll('.junction, .binding-stack, .binding-node').forEach(el => observer?.observe(el))
  }
  draw()
}
onMounted(() => {
  observer = new ResizeObserver(draw)
  observe()
})
watch(() => [props.sourceCount, props.knowledgeCount], observe, { flush: 'post' })
onUnmounted(() => observer?.disconnect())
</script>

<template>
  <div ref="map" class="binding-map">
    <div class="binding-side" :class="{ grouped: sourceCount > CARD_LIMIT }">
      <slot name="sources" />
    </div>
    <div ref="junction" class="junction" aria-hidden="true">
      <svg class="wires" width="100%" height="100%">
        <g v-for="(line, i) in lines" :key="i" :color="line.source ? 'var(--semora-green)' : '#0c8a81'">
          <path :d="line.d" fill="none" stroke="currentColor" stroke-width="1.4" opacity="0.55" />
          <circle :cx="line.x" :cy="line.y" r="2.75" fill="currentColor" />
        </g>
      </svg>
      <div class="hub">
        <svg viewBox="0 0 64 64">
          <path fill="#b4d0ff" d="M32 24 60 39 32 55 4 39Z"/>
          <path fill="#769ff6" d="m4 39 28 16v5L4 44Z"/>
          <path fill="#4275e6" d="M60 39 32 55v5l28-16Z"/>
          <path fill="#729efd" d="M32 15 60 30 32 46 4 30Z"/>
          <path fill="#427bee" d="m4 30 28 16v5L4 35Z"/>
          <path fill="#1852ca" d="M60 30 32 46v5l28-16Z"/>
          <path fill="#407cec" d="M32 4 60 19 32 35 4 19Z"/>
          <path fill="#245edf" d="m4 19 28 16v5L4 24Z"/>
          <path fill="#1746aa" d="M60 19 32 35v5l28-16Z"/>
          <g fill="#fff">
            <ellipse cx="32" cy="13.5" rx="4" ry="2.5"/>
            <ellipse cx="22" cy="22" rx="4" ry="2.5"/>
            <ellipse cx="42" cy="22" rx="4" ry="2.5"/>
          </g>
          <path fill="none" stroke="white" stroke-width="1.6" d="M22 22 32 14l10 8Z"/>
        </svg>
        <span>业务域</span>
      </div>
    </div>
    <div class="binding-side" :class="{ grouped: knowledgeCount > CARD_LIMIT }">
      <slot name="knowledge" />
    </div>
  </div>
</template>

<style scoped>
.binding-map {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 31% minmax(0, 1fr);
  padding: 18px 24px 26px;
  background: radial-gradient(#d8e5fc 1px, transparent 1px) 6px 6px / 16px 16px,
    linear-gradient(180deg, white, #f6f9ff);
}
.binding-side { display: contents; }
.binding-map :deep(.binding-group) { display: flex; flex-direction: column; min-width: 0; }
.binding-map :deep(.binding-heading) { display: flex; align-items: center; gap: 8px; min-height: 36px; }
.binding-map :deep(h3) { font-size: 15px; font-weight: 640; margin: 0; }
.binding-map :deep(.binding-heading span.count) {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  padding: 0 6px;
  line-height: 20px;
  border-radius: 6px;
  color: var(--semora-muted);
  background: #f1f5fb;
}
.binding-map :deep(.binding-heading .t-button) { margin-left: auto; padding-inline: 6px; font-size: 13px; }
.binding-map :deep(.binding-stack) {
  display: flex;
  flex-direction: column;
  flex: 1;
  justify-content: center;
  list-style: none;
  margin: 0;
  padding: 20px 0;
  gap: 16px;
  min-height: 260px;
}
.binding-map :deep(.binding-empty) {
  margin: 0;
  padding: 18px 14px;
  background: #ffffffed;
  border: 1px dashed #cfdbef;
  border-radius: 10px;
  color: var(--semora-muted);
  font-size: 13px;
  line-height: 1.7;
  text-align: center;
}
.junction { position: relative; margin-top: 36px; display: grid; place-items: center; pointer-events: none; }
.wires { position: absolute; inset: 0; }
.hub {
  position: relative;
  display: grid;
  place-items: center;
  width: 88px;
  height: 88px;
  border-radius: 50%;
  background: #eaf2ff;
  box-shadow: 0 0 0 6px white, 0 0 0 7px #dbe6f6, 0 5px 20px #173e7d14;
}
.hub svg { width: 78%; }
.hub span { position: absolute; top: calc(100% + 15px); font-size: 13px; font-weight: 600; }
@container bindings (min-width: 661px) {
  .grouped :deep(.binding-stack:has(.binding-node)) {
    margin-block: auto;
    flex: none;
    min-height: 0;
    max-height: clamp(280px, 42vh, 420px);
    overflow: auto;
    scrollbar-width: thin;
    padding: 0;
    justify-content: flex-start;
    gap: 0;
    border: 1px solid #dce5f2;
    border-radius: 11px;
    background: white;
  }
  .grouped :deep(.binding-node) {
    border-radius: 0;
    box-shadow: none;
    border: 0;
    min-height: 64px;
    padding-block: 10px;
    outline-offset: -2px;
  }
  .grouped :deep(.binding-stack > :not(:first-child)) { border-top: 1px solid var(--semora-line); }
  .grouped :deep(.binding-heading) { margin-bottom: 12px; }
}
@container bindings (max-width: 840px) {
  .binding-map { padding-inline: 16px; grid-template-columns: minmax(0, 1fr) 28% minmax(0, 1fr); }
  .hub { width: 74px; height: 74px; }
}
@container bindings (max-width: 660px) {
  .binding-map { grid-template-columns: minmax(0,1fr); align-content: start; padding: 12px 14px; gap: 14px; background: white; }
  .junction { display: none; }
  .binding-map :deep(.binding-stack) { min-height: 0; flex: none; gap: 0; padding: 6px 0; }
  .binding-map :deep(.binding-node) { min-height: 60px; padding: 10px 6px; box-shadow: none; border: 0; border-radius: 0; border-bottom: 1px solid var(--semora-line); }
}
</style>
