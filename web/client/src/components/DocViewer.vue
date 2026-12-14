<!-- 预览窗（2026-10-26 网页版第 2 期），照电脑版 ui/widgets/doc_viewer.py：PDF 与图片同一扇窗。
     - PDF 一页一张图，由服务端用电脑版同一个 pdfium 渲染器渲（web/server/routers/preview.py），滚到眼前的那几页才去要；
       图片直接摆；
     - 工具条：上一页 / 下一页、向左 / 向右转 90 度、放大 / 缩小 / 适应窗口 / 原始大小、画笔（六种墨色 + 粗细 + 清除）、下载、关闭；
       旁边一格「第 N / M 页」（数据）；
     - 转、缩放、画笔**只在视图上**，文件一个字节都不动；关掉窗画的就没了（同电脑版）。
       画笔的线宽 = 屏幕上几像素 ÷ 当下的缩放，任何缩放下都写得了字；
     - 「适应窗口」是粘着的：窗大小变了照样适应，直到人自己缩放。
     名字在 locale；墨色、限值、「第 N / M 页」那一句由服务端照电脑版 bll/widgets/viewer_text 与 formats.yaml 的 preview 段给。
     第 3 期（核对页双击跳原件）：`src` 按来源打开（暂存的那一份也看得了）、`startPage` 停到那一页（1 起）、`highlight` 在那一页
     （没给页就每一页）找那串字、点亮成半透明黄块——**只画在视图上**，文件一个字节都不动；找完把那半句（「已在页上点亮…」，
     电脑版 viewer_text.highlight_said）交给调用方接在结果后面。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { api, errorText } from '../api'
import { fetchFile, fetchSource } from '../files'
import { zh } from '../locale/zh-CN'
import type { PreviewTarget } from '../types'
import IconButton from './IconButton.vue'

const props = defineProps<{ file: PreviewTarget; src?: string; startPage?: number; highlight?: string; rects?: number[][] }>()
const emit = defineEmits<{ (e: 'download'): void; (e: 'close'): void; (e: 'highlighted', said: string): void }>()

interface Settings {
  max_px: number
  boost: number
  pen_px: number
  pen_max_px: number
  pen_colors: { name: string; color: string }[]
  page_label: string
}

interface Stroke {
  color: string
  width: number
  points: number[]
}

const settings = ref<Settings | null>(null)
const pages = ref<[number, number][]>([])
const imageUrl = ref('')
const why = ref('')
const zoom = ref(1)
const fitting = ref(true)
const rotation = ref(0)
const penOn = ref(false)
const color = ref('')
const penPx = ref(3)
const current = ref(1)
const visible = reactive(new Set<number>())
const strokes = reactive(new Map<number, Stroke[]>())
/** 点亮的那几块：页序号（0 起）→ [[x, y, 宽, 高]…]（点，原点左上，与页的尺寸同一个坐标） */
const marks = ref<Record<string, number[][]>>({})
const scroller = ref<HTMLElement | null>(null)
let drawing: { page: number; stroke: Stroke; svg: SVGSVGElement } | null = null
let observer: IntersectionObserver | null = null
let resizeObs: ResizeObserver | null = null

const isPdf = computed(() => props.file.preview === 'pdf')
/** 页与渲图从哪儿要：按来源（第 3 期）或按文件编号（第 2 期那条路，渲好的缓存照用） */
const base = computed(() => (props.src ? `preview/src/${encodeURIComponent(props.src)}` : `files/${props.file.id}`))
/** 原始大小：PDF 一点 = 96/72 像素（同浏览器 100%）；图片一像素一像素 */
const ACTUAL = computed(() => (isPdf.value ? 96 / 72 : 1))
const label = computed(() => (settings.value && pages.value.length
  ? settings.value.page_label.replace('{n}', String(current.value)).replace('{total}', String(pages.value.length))
  : ''))

function dims(i: number): { w: number; h: number; rw: number; rh: number } {
  const [w, h] = pages.value[i] || [1, 1]
  const turned = rotation.value % 180 !== 0
  return { w, h, rw: turned ? h : w, rh: turned ? w : h }
}

function srcFor(i: number): string {
  if (!isPdf.value) return imageUrl.value
  if (!visible.has(i) || !settings.value) return ''
  const { w, h } = dims(i)
  const dpr = window.devicePixelRatio || 1
  const want = Math.ceil(Math.max(w, h) * zoom.value * dpr * settings.value.boost)
  const px = Math.min(settings.value.max_px, Math.max(200, Math.ceil(want / 200) * 200))
  return `api/${base.value}/page/${i}?px=${px}`
}

function fit() {
  const el = scroller.value
  if (!el || !pages.value.length) return
  const { rw, rh } = dims(Math.max(0, current.value - 1))
  const z = Math.min((el.clientWidth - 32) / rw, (el.clientHeight - 32) / rh)
  if (z > 0 && Number.isFinite(z)) zoom.value = z
  fitting.value = true
}

function zoomBy(k: number) {
  fitting.value = false
  zoom.value = Math.max(0.05, Math.min(8 * ACTUAL.value, zoom.value * k))
}

function actual() {
  fitting.value = false
  zoom.value = ACTUAL.value
}

function rotate(step: number) {
  rotation.value = (rotation.value + step + 360) % 360
  if (fitting.value) void nextTick(fit)
}

function sheets(): HTMLElement[] {
  return Array.from(scroller.value?.querySelectorAll<HTMLElement>('.sheet') ?? [])
}

function goPage(n: number) {
  const target = sheets()[Math.max(0, Math.min(pages.value.length - 1, n - 1))]
  target?.scrollIntoView({ block: 'start' })
}

function onScroll() {
  const el = scroller.value
  if (!el) return
  const line = el.getBoundingClientRect().top + el.clientHeight / 3
  const list = sheets()
  let n = 1
  for (let i = 0; i < list.length; i++) {
    if (list[i].getBoundingClientRect().top <= line) n = i + 1
  }
  current.value = n
}

function watchSheets() {
  observer?.disconnect()
  observer = new IntersectionObserver((entries) => {
    for (const e of entries) {
      const i = Number((e.target as HTMLElement).dataset.page)
      if (e.isIntersecting) visible.add(i)
    }
  }, { root: scroller.value, rootMargin: '400px 0px' })
  for (const s of sheets()) observer.observe(s)
}

// ---- 画笔：坐标一律换算成这一页自己的单位（点 / 像素），转了、缩放了都对得上 ----

function toPage(ev: PointerEvent, svg: SVGSVGElement): [number, number] | null {
  const m = svg.getScreenCTM()
  if (!m) return null
  const p = new DOMPoint(ev.clientX, ev.clientY).matrixTransform(m.inverse())
  return [Math.round(p.x * 10) / 10, Math.round(p.y * 10) / 10]
}

function penDown(ev: PointerEvent, page: number) {
  if (!penOn.value || ev.button !== 0) return
  const svg = ev.currentTarget as SVGSVGElement
  const at = toPage(ev, svg)
  if (!at) return
  ev.preventDefault()
  svg.setPointerCapture(ev.pointerId)
  const stroke: Stroke = { color: color.value, width: Math.max(0.05, penPx.value / zoom.value), points: [...at, ...at] }
  if (!strokes.has(page)) strokes.set(page, [])
  const list = strokes.get(page)!
  list.push(stroke)
  // 往响应式的那一份里接点（直接改 `stroke` 这个原对象，界面不会跟着画）
  drawing = { page, stroke: list[list.length - 1], svg }
}

function penMove(ev: PointerEvent) {
  if (!drawing) return
  const at = toPage(ev, drawing.svg)
  if (at) drawing.stroke.points.push(...at)
}

function penUp() {
  drawing = null
}

function clearMarks() {
  strokes.clear()
}

function pointsOf(s: Stroke): string {
  const out: string[] = []
  for (let i = 0; i + 1 < s.points.length; i += 2) out.push(`${s.points[i]},${s.points[i + 1]}`)
  return out.join(' ')
}

// ---- 打开 ----

async function load() {
  why.value = ''
  pages.value = []
  visible.clear()
  strokes.clear()
  marks.value = {}
  rotation.value = 0
  fitting.value = true
  try {
    if (isPdf.value) {
      const got = await api<{ pages: [number, number][] } & Settings>(`${base.value}/pages`)
      settings.value = got
      pages.value = got.pages
    } else {
      settings.value = await api<Settings>('preview/settings')
      const blob = props.src ? await fetchSource(props.src, true) : await fetchFile(props.file.id, true)
      imageUrl.value = URL.createObjectURL(blob)
      const img = new Image()
      img.src = imageUrl.value
      await img.decode()
      pages.value = [[img.naturalWidth || 1, img.naturalHeight || 1]]
    }
    color.value = settings.value?.pen_colors[0]?.color || ''
    penPx.value = settings.value?.pen_px || 3
  } catch (err) {
    why.value = errorText(err)
    return
  }
  await nextTick()
  fit()
  await nextTick()
  watchSheets()
  if (props.startPage && props.startPage > 1) goPage(props.startPage)
  onScroll()
  void findMarks()
}

/** 在那一页（没给页就每一页）找那串字、点亮；找完把那半句交出去（找不到也说：只停到了页）。
 *  给了 `rects`（核对页图纸逐处比对那一条，2026-12-14）就直接点亮那几块，不用找字 */
async function findMarks() {
  if (props.rects?.length) {
    marks.value = { [String(Math.max(0, (props.startPage || 1) - 1))]: props.rects.map((r) => [...r]) }
    return
  }
  const needle = (props.highlight || '').trim()
  if (!needle || !isPdf.value) return
  const src = props.src || `lib-${props.file.id}`
  const q = `q=${encodeURIComponent(needle)}&page=${props.startPage || 0}`
  try {
    const got = await api<{ hits: number; pages: Record<string, number[][]>; said: string }>(
      `preview/src/${encodeURIComponent(src)}/find?${q}`)
    marks.value = got.pages || {}
    emit('highlighted', got.said || '')
  } catch (err) {
    emit('highlighted', '')
    why.value = errorText(err)
  }
}

watch(() => [props.file.id, props.src] as const, () => void load())

onMounted(() => {
  void load()
  if (scroller.value) {
    resizeObs = new ResizeObserver(() => { if (fitting.value) fit() })
    resizeObs.observe(scroller.value)
  }
})

onBeforeUnmount(() => {
  observer?.disconnect()
  resizeObs?.disconnect()
  if (imageUrl.value) URL.revokeObjectURL(imageUrl.value)
})
</script>

<template>
  <div class="doc-viewer">
    <div class="bar">
      <span class="page-label" data-kind="data">{{ label }}</span>
      <span class="gap" />
      <template v-if="isPdf">
        <IconButton icon="chevron-left" :name="zh.name.prevPage" :disabled="current <= 1" @click="goPage(current - 1)" />
        <IconButton icon="chevron-right" :name="zh.name.nextPage" :disabled="current >= pages.length"
                    @click="goPage(current + 1)" />
      </template>
      <IconButton icon="rotate-left" :name="zh.name.rotateLeft" @click="rotate(-90)" />
      <IconButton icon="rotate-right" :name="zh.name.rotateRight" @click="rotate(90)" />
      <IconButton icon="zoom-in" :name="zh.name.zoomIn" @click="zoomBy(1.25)" />
      <IconButton icon="zoom-out" :name="zh.name.zoomOut" @click="zoomBy(1 / 1.25)" />
      <IconButton icon="collapse" :name="zh.name.fitWindow" @click="fit" />
      <IconButton icon="actual-size" :name="zh.name.actualSize" @click="actual" />
      <IconButton icon="edit" :name="zh.name.pen" :class="{ on: penOn }" :aria-pressed="penOn" @click="penOn = !penOn" />
      <template v-if="penOn && settings">
        <button v-for="c in settings.pen_colors" :key="c.color" type="button" class="chip" :class="{ on: color === c.color }"
                :aria-label="c.name" :title="c.name" :style="{ background: c.color }" @click="color = c.color" />
        <a-input-number v-model:value="penPx" class="width" :min="1" :max="settings.pen_max_px" :aria-label="zh.name.penWidth"
                        :title="zh.name.penWidth" size="small" />
        <IconButton icon="trash" :name="zh.name.clearMarks" @click="clearMarks" />
      </template>
      <IconButton icon="download" :name="zh.name.download" @click="emit('download')" />
      <IconButton icon="close" :name="zh.name.close" @click="emit('close')" />
    </div>
    <div ref="scroller" class="scroller" :class="{ pen: penOn }" @scroll.passive="onScroll">
      <div v-if="why" class="result-line bad" role="status">{{ why }}</div>
      <div v-for="(p, i) in pages" :key="i" class="sheet" :data-page="i"
           :style="{ width: `${dims(i).rw * zoom}px`, height: `${dims(i).rh * zoom}px` }">
        <div class="inner" :style="{ width: `${p[0] * zoom}px`, height: `${p[1] * zoom}px`,
                                    transform: `translate(-50%, -50%) rotate(${rotation}deg)` }">
          <img v-if="srcFor(i)" :src="srcFor(i)" alt="" draggable="false" />
          <svg :viewBox="`0 0 ${p[0]} ${p[1]}`" preserveAspectRatio="none" @pointerdown="(ev) => penDown(ev, i)"
               @pointermove="penMove" @pointerup="penUp" @pointercancel="penUp">
            <rect v-for="(m, k) in marks[String(i)] || []" :key="`m${k}`" class="mark" :x="m[0]" :y="m[1]"
                  :width="m[2]" :height="m[3]" />
            <polyline v-for="(s, k) in strokes.get(i) || []" :key="k" :points="pointsOf(s)" :stroke="s.color"
                      :stroke-width="s.width" fill="none" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.doc-viewer {
  height: 100%;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.bar {
  display: flex;
  align-items: center;
  gap: 2px;
}

.page-label {
  color: var(--text-secondary);
}

.gap {
  flex: 1;
}

.icon-button.on {
  background: var(--bg-active);
  color: var(--accent-primary);
}

.chip {
  width: 18px;
  height: 18px;
  margin: 0 2px;
  padding: 0;
  border: 2px solid var(--bg-card);
  border-radius: 50%;
  box-shadow: 0 0 0 1px var(--border-ctrl);
  cursor: pointer;
}

.chip.on {
  box-shadow: 0 0 0 2px var(--accent-primary);
}

.width {
  width: 64px;
  margin: 0 4px;
}

.scroller {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  background: var(--bg-work);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
}

.sheet {
  position: relative;
  flex: none;
}

.inner {
  position: absolute;
  left: 50%;
  top: 50%;
  background: var(--bg-card);
  box-shadow: 0 2px 8px -4px var(--shadow-base);
}

.inner img,
.inner svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}

.inner svg {
  touch-action: none;
}

/* 点亮的那一块：半透明黄（同电脑版 doc_viewer 的 state.warn） */
.inner svg .mark {
  fill: var(--state-warn);
  fill-opacity: 0.35;
}

.scroller.pen .inner svg {
  cursor: crosshair;
}

.scroller:not(.pen) .inner svg {
  pointer-events: none;
}
</style>
