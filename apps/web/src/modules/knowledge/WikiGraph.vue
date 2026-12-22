<script setup lang="ts">
import {computed,ref} from 'vue'
import {buildGraphLayout,graphPointBounds,type GraphLink,type LayoutInput} from './wikiGraphLayout'
const props=defineProps<{nodes:LayoutInput[];edges:GraphLink[]}>()
defineEmits<{read:[slug:string]}>()
import {AddIcon,MinusIcon,CenterFocusStrongIcon} from 'tdesign-icons-vue-next'
const scene=computed(()=>{
  const {placements}=buildGraphLayout(props.nodes,props.edges,960,480)
  const nodes=props.nodes.map(n=>({...n,...placements.get(n.slug)!}))
  const box=graphPointBounds(nodes)
  const width=Math.max(600,box.right-box.left+230),height=Math.max(320,box.bottom-box.top+140)
  const links=props.edges.flatMap(e=>{
    const a=placements.get(e.source),b=placements.get(e.target)
    return a&&b?[{a,b,...e}]:[]
  })
  return {nodes,links,width,height,cx:(box.left+box.right)/2,cy:(box.top+box.bottom)/2}
})
const canvas=ref<SVGSVGElement>()
const scale=ref(1),x=ref(0),y=ref(0),active=ref('')
const view=computed(()=>{
  const {width,height,cx,cy}=scene.value
  return [cx+x.value-width/scale.value/2,cy+y.value-height/scale.value/2,width/scale.value,height/scale.value].join(' ')
})
const neighbors=computed(()=>{
  const set=new Set([active.value])
  props.edges.forEach(e=>{
    if(e.source===active.value)set.add(e.target)
    if(e.target===active.value)set.add(e.source)
  })
  return set
})
function reset(){scale.value=1;x.value=0;y.value=0}
function zoom(factor:number){scale.value=Math.min(4,Math.max(.5,scale.value*factor))}
let drag:{id:number;x:number;y:number;sx:number;sy:number}|null=null
function down(e:PointerEvent){
  if(e.button!==0||(e.target as Element).closest('g'))return
  canvas.value?.setPointerCapture(e.pointerId)
  drag={id:e.pointerId,x:e.clientX,y:e.clientY,sx:x.value,sy:y.value}
}
function move(e:PointerEvent){
  const matrix=canvas.value?.getScreenCTM()
  if(!matrix||!drag||e.pointerId!==drag.id)return
  x.value=drag.sx-(e.clientX-drag.x)/matrix.a
  y.value=drag.sy-(e.clientY-drag.y)/matrix.d
}
const palette:Record<string,string>={summary:'#316fe6',entity:'#0d9d91',concept:'#8059d8'}
const labels:Record<string,string>={summary:'摘要',entity:'实体',concept:'概念',other:'其他'}
const types=computed(()=>Array.from(new Set(props.nodes.map(n=>palette[n.page_type||'']?n.page_type!:'other'))))
</script>
<template>
  <div class="canvas">
    <div class="legend">
      <span v-for="type in types" :key="type"><i :style="{background:palette[type]||'#5f7899'}"/>{{labels[type]}}</span>
    </div>
    <svg ref="canvas" class="scene" :viewBox="view" aria-label="知识关系图" @pointerdown="down" @pointermove="move" @lostpointercapture="drag=null">
      <line v-for="({a,b,source,target},i) in scene.links" :key="i" :x1="a.x" :y1="a.y" :x2="b.x" :y2="b.y"
        :class="{lit:active===source||active===target,dim:active&&active!==source&&active!==target}"/>
      <g v-for="n in scene.nodes" :key="n.slug" role="button" tabindex="0" :aria-label="n.title||n.slug"
        :class="{dim:active&&!neighbors.has(n.slug)}" :style="{color:palette[n.page_type||'']||'#5f7899'}"
        :transform="'translate('+n.x+' '+n.y+')'" @pointerenter="active=n.slug" @pointerleave="active=''"
        @focus="active=n.slug" @blur="active=''" @click="$emit('read',n.slug)"
        @keydown.enter="$emit('read',n.slug)" @keydown.space.prevent="$emit('read',n.slug)">
        <title>{{n.title}}</title>
        <circle r="25" fill="transparent"/>
        <circle class="halo" :r="16+Math.min(10,n.link_count||0)" fill="currentColor"/>
        <circle :r="10+Math.min(10,n.link_count||0)" fill="currentColor" stroke="white" stroke-width="2.5"/>
        <text y="41" text-anchor="middle" fill="#263f63" font-size="14">{{(n.title||n.slug).length>12?(n.title||n.slug).slice(0,11)+'…':n.title||n.slug}}</text>
      </g>
    </svg>
    <div class="controls">
      <button aria-label="缩小" title="缩小" :disabled="scale<=.5" @click="zoom(.8)"><MinusIcon/></button>
      <output>{{Math.round(scale*100)}}%</output>
      <button aria-label="放大" title="放大" :disabled="scale>=4" @click="zoom(1.25)"><AddIcon/></button>
      <button aria-label="适应画布" title="适应画布" @click="reset"><CenterFocusStrongIcon/></button>
    </div>
  </div>
</template>
<style scoped>
.canvas {
  position: relative;
  overflow: hidden;
  border-radius: 12px;
  border: 1px solid #dee7f4;
  background: radial-gradient(#dae5f6 1px,transparent 1px) 0 0/20px 20px, #f8fbff;
}
.scene { display: block; width: 100%; height: clamp(360px, 57vh, 720px); touch-action: none; user-select: none; cursor: grab }
.scene:active { cursor: grabbing }
line { stroke: #b9cde6; stroke-width: 1.5; pointer-events: none }
line.lit { stroke: var(--semora-green); stroke-width: 2.2 }
g { cursor: pointer; outline: none }
g:focus-visible .halo { stroke: #1d478b; stroke-width: 2; stroke-dasharray: 3; fill-opacity: .2 }
.halo { fill-opacity: .12 }
g:hover .halo { fill-opacity: .28 }
g:hover text, g:focus-visible text { font-weight: 650 }
text { paint-order: stroke; stroke: #f8fbff; stroke-width: 4px; font-weight: 500 }
.dim { opacity: .28 }
.legend, .controls, .legend span, button { display: flex; align-items: center }
.legend, .controls {
  position: absolute;
  color: #465e7a;
  font-size: 13px;
  background: #ffffffed;
  border: 1px solid #e1e8f2;
  border-radius: 10px;
}
.legend { top: 14px; left: 14px; gap: 14px; padding: 7px 12px; pointer-events: none; flex-wrap: wrap }
.legend i { width: 9px; height: 9px; border-radius: 50%; margin-right: 5px }
.controls { bottom: 14px; right: 14px; padding: 4px; box-shadow: 0 4px 14px #273c6317 }
button { width: 34px; height: 32px; background: none; border: 0; color: #345273; font-size: 18px; justify-content: center; cursor: pointer; border-radius: 7px }
button:hover:not(:disabled) { color: var(--semora-green); background: #eef4ff }
button:disabled { opacity: .35; cursor: default }
output { text-align: center; width: 52px; font-variant-numeric: tabular-nums; color: #162844 }
button:last-child { margin-left: 5px; border-left: 1px solid #e2e7ef; border-radius: 0 7px 7px 0 }
@media (max-width: 540px) {
  .legend { top: 8px; left: 8px; right: 8px; width: fit-content; gap: 8px; font-size: 12px; padding: 6px 8px }
  .controls { bottom: 8px; right: 8px }
}
@media (prefers-reduced-motion: no-preference) {
  line, g, .halo { transition: opacity .15s, stroke .15s, fill-opacity .15s }
}
</style>
