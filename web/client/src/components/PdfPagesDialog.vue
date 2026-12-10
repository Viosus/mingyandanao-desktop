<!-- 一份 PDF 的选页窗（2026-10-27 网页版第 4 期），照电脑版 ui/widgets/pdf_pages_dialog.py：
     平铺全部页的缩略图、资源管理器那一套选法（单击 / Ctrl / Shift / 框选 / Ctrl+A），底下「选了 N 页 / 共 M 页」、全选、全不选；
     一页都没选时「确定」灰着；整份都选了交回空（= 全部）。缩略图按来源取（`api/preview/src/<来源>/page/<n>`），露出来才取。
     明言AI 的文件卡片用它；整理页（第 5 期）照用。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { zh } from '../locale/zh-CN'

const props = defineProps<{ open: boolean; src: string; name: string; total: number; selected: number[] }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'pick', pages: number[]): void }>()

const THUMB_PX = 160
const picked = ref<Set<number>>(new Set())
const anchor = ref<number | null>(null)
const grid = ref<HTMLElement | null>(null)
const band = ref<{ x: number; y: number; w: number; h: number } | null>(null)
let bandStart: { x: number; y: number; base: Set<number> } | null = null

const pages = computed(() => Array.from({ length: Math.max(0, props.total) }, (_v, i) => i))
const count = computed(() => picked.value.size)

watch(() => [props.open, props.src], () => {
  if (!props.open) return
  const want = props.selected && props.selected.length ? props.selected : pages.value
  picked.value = new Set(want.filter((i) => i >= 0 && i < props.total))
  anchor.value = null
  void nextTick(() => grid.value?.focus())
}, { immediate: true })

function thumb(i: number): string {
  return `api/preview/src/${encodeURIComponent(props.src)}/page/${i}?px=${THUMB_PX}`
}

function onTile(ev: MouseEvent, i: number) {
  const next = new Set(ev.ctrlKey || ev.metaKey ? picked.value : [])
  if (ev.shiftKey && anchor.value !== null) {
    const [a, b] = anchor.value < i ? [anchor.value, i] : [i, anchor.value]
    if (!(ev.ctrlKey || ev.metaKey)) next.clear()
    for (let k = a; k <= b; k += 1) next.add(k)
  } else if (ev.ctrlKey || ev.metaKey) {
    if (next.has(i)) next.delete(i)
    else next.add(i)
    anchor.value = i
  } else {
    next.add(i)
    anchor.value = i
  }
  picked.value = next
}

function selectAll() {
  picked.value = new Set(pages.value)
}

function selectNone() {
  picked.value = new Set()
}

function onKey(ev: KeyboardEvent) {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
    ev.preventDefault()
    selectAll()
  }
}

// ---- 框选：在缩略图之间的空白处按下拖一个框 ----

function onDown(ev: MouseEvent) {
  if (ev.button !== 0 || !grid.value) return
  if ((ev.target as HTMLElement).closest('[data-page]')) return
  const box = grid.value.getBoundingClientRect()
  const x = ev.clientX - box.left + grid.value.scrollLeft
  const y = ev.clientY - box.top + grid.value.scrollTop
  bandStart = { x, y, base: new Set(ev.ctrlKey || ev.metaKey ? picked.value : []) }
  band.value = { x, y, w: 0, h: 0 }
  window.addEventListener('mousemove', onMove)
  window.addEventListener('mouseup', onUp)
}

function onMove(ev: MouseEvent) {
  if (!bandStart || !grid.value) return
  const box = grid.value.getBoundingClientRect()
  const x = ev.clientX - box.left + grid.value.scrollLeft
  const y = ev.clientY - box.top + grid.value.scrollTop
  const r = { x: Math.min(x, bandStart.x), y: Math.min(y, bandStart.y), w: Math.abs(x - bandStart.x), h: Math.abs(y - bandStart.y) }
  band.value = r
  const next = new Set(bandStart.base)
  for (const el of Array.from(grid.value.querySelectorAll<HTMLElement>('[data-page]'))) {
    const left = el.offsetLeft
    const top = el.offsetTop
    if (left < r.x + r.w && left + el.offsetWidth > r.x && top < r.y + r.h && top + el.offsetHeight > r.y) {
      next.add(Number(el.dataset.page))
    }
  }
  picked.value = next
}

function onUp() {
  bandStart = null
  band.value = null
  window.removeEventListener('mousemove', onMove)
  window.removeEventListener('mouseup', onUp)
}

onBeforeUnmount(onUp)

function ok() {
  if (!count.value) return
  const chosen = Array.from(picked.value).sort((a, b) => a - b)
  emit('pick', chosen.length === props.total ? [] : chosen)
}
</script>

<template>
  <a-modal :open="open" :title="zh.name.pickPages" :width="780" :ok-text="zh.name.ok" :cancel-text="zh.name.cancel"
           :ok-button-props="{ disabled: !count }" destroy-on-close @ok="ok" @cancel="emit('close')">
    <p class="file" data-kind="data">{{ name }}</p>
    <div ref="grid" class="grid" tabindex="0" @mousedown="onDown" @keydown="onKey">
      <button v-for="i in pages" :key="i" type="button" class="tile" :class="{ on: picked.has(i) }" :data-page="i"
              :aria-pressed="picked.has(i)" @click="(ev: MouseEvent) => onTile(ev, i)">
        <img :src="thumb(i)" loading="lazy" alt="" draggable="false" />
        <span class="no">{{ zh.data.pageNo(i + 1) }}</span>
      </button>
      <div v-if="band" class="band"
           :style="{ left: band.x + 'px', top: band.y + 'px', width: band.w + 'px', height: band.h + 'px' }" />
    </div>
    <div class="foot">
      <span class="count" data-kind="data">{{ zh.data.pagesPicked(count, total) }}</span>
      <a-button type="text" @click="selectAll">{{ zh.name.selectAll }}</a-button>
      <a-button type="text" @click="selectNone">{{ zh.name.selectNone }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.file {
  margin: 0 0 8px;
  color: var(--text-secondary);
  word-break: break-all;
}

.grid {
  position: relative;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  max-height: 60vh;
  overflow: auto;
  padding: 4px;
  user-select: none;
  outline: none;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-panel);
}

.tile {
  width: 184px;
  padding: 6px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  border: 2px solid transparent;
  border-radius: var(--radius-button);
  background: var(--bg-card);
  cursor: pointer;
}

.tile img {
  width: 160px;
  height: 160px;
  object-fit: contain;
  background: var(--bg-panel);
}

.tile.on {
  border-color: var(--accent-primary);
  background: var(--accent-soft);
}

.no {
  color: var(--text-secondary);
}

.band {
  position: absolute;
  border: 1px solid var(--accent-primary);
  background: var(--accent-soft);
  opacity: 0.5;
  pointer-events: none;
}

.foot {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 8px;
}

.count {
  flex: 1;
  color: var(--text-secondary);
}
</style>
