<script setup lang="ts">
import { computed, ref } from 'vue'

const props = defineProps<{
  points: Array<{ time: number; date: string; value: number; text: string }>
  label: string
}>()
const selected = ref<number>()
const scale = computed(() => {
  const values = props.points.map(p => p.value)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const pad = (max - min || Math.abs(max) || 1) * .1
  return { low: min - pad, range: max - min + 2 * pad }
})
const series = computed(() => {
  const start = props.points[0].time
  const span = props.points[props.points.length - 1].time - start
  const { low, range } = scale.value
  return props.points.map(p => ({
    ...p, x: (p.time - start) / span * 100, y: 100 - (p.value - low) / range * 100,
  }))
})
const ticks = computed(() => {
  const { low, range } = scale.value
  return Array.from({ length: 5 }, (_, i) => (low + range * i / 4).toLocaleString('zh-CN', { maximumSignificantDigits: 6 }))
})
const last = computed(() => series.value.length - 1)
const index = computed(() => Math.min(selected.value ?? last.value, last.value))
const current = computed(() => series.value[index.value])
function follow(event: PointerEvent) {
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const x = (event.clientX - rect.left) / rect.width * 100
  selected.value = series.value.reduce((best, point, i, all) =>
    Math.abs(point.x - x) < Math.abs(all[best].x - x) ? i : best, 0)
}
</script>

<template>
  <figure>
    <figcaption>{{ label }}<span>{{ current.date }}</span><strong>{{ current.text }}</strong></figcaption>
    <div class="chart">
      <div class="axis" aria-hidden="true"><span v-for="(tick, i) in ticks" :key="i">{{ tick }}</span></div>
      <div class="plot" role="slider" tabindex="0" :aria-label="`${label}时间趋势`" :aria-valuemin="1"
        :aria-valuemax="series.length" :aria-valuenow="index + 1" :aria-valuetext="`${current.date}，${current.text}`"
        @pointermove="follow" @pointerdown="follow"
        @keydown.left.down.prevent="selected = Math.max(index - 1, 0)"
        @keydown.right.up.prevent="selected = Math.min(index + 1, last)"
        @keydown.home.prevent="selected = 0" @keydown.end.prevent="selected = last">
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <line v-for="i in 5" :key="i" x1="0" x2="100" :y1="25 * (i - 1)" :y2="25 * (i - 1)" stroke="#e4e9f2"/>
          <polyline :points="series.map(p => p.x + ',' + p.y).join(' ')" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/>
          <line :x1="current.x" :x2="current.x" y1="0" y2="100" stroke-dasharray="4 4" stroke="currentColor" opacity=".45"/>
        </svg>
        <span class="marker" :style="{ left: current.x + '%', top: current.y + '%' }"/>
      </div>
      <div class="dates" aria-hidden="true"><span>{{ series[0].date }}</span><span>{{ series[last].date }}</span></div>
    </div>
  </figure>
</template>

<style scoped>
figure { margin: 16px 0 0; color: var(--semora-muted); }
figcaption { display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px; font-size: 13px; }
figcaption span { margin-left: auto; }
figcaption strong { font-size: 18px; color: var(--semora-green); }
.chart { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 12px; margin: 24px 6px 0 0; font-size: 12px; }
.axis { display: flex; flex-direction: column-reverse; justify-content: space-between; align-items: flex-end; line-height: 0; }
.plot { position: relative; cursor: crosshair; height: clamp(160px, 24cqw, 250px); color: var(--semora-green); touch-action: pan-y; }
.plot:focus-visible { outline: 2px solid currentColor; outline-offset: 5px; }
svg { width: 100%; height: 100%; display: block; overflow: visible; }
svg * { vector-effect: non-scaling-stroke; }
.marker { position: absolute; width: 10px; height: 10px; background: white; border: 3px solid currentColor; border-radius: 50%; transform: translate(-50%, -50%); }
.dates { grid-column: 2; display: flex; justify-content: space-between; }
</style>
