<!-- 首页「你还可以」那一排卡（2026-11-01 网页版跟上电脑版 2026-10-26 那一笔），照电脑版 ui/widgets/quick_action_card.QuickActionRow：
     - 卡等宽撑满一行（够放的时候样子不变），挤到最窄（124px）还放不下时这一排横着滑；
     - 滚轮（竖着滚、横着滚都算）左右滑；滑到头再滚就不吃这一下（交给页面）；
     - 被遮住的那一侧边上浮一枚圆钮（画出来的折线箭头，不是字符），点一下往那边滑一张；名字是服务端交的「向左滑」「向右滑」；
     - Tab 到一张被遮住的卡，自动滑到它整张露出来（被圆钮压着也不算露出来）；
     - 右键一张卡交给首页（菜单「不显示「X」」/「管理…」由首页摆）；
     - `disabled` 里的那几张灰着、点不中（2026-11-05：只看标过「信息收集完全」的文件夹的账号，「新建订单文件夹」灰着，
       同电脑版 home_activity._sync_quick_limits；哪几张由服务端 home/quick 交）。 -->
<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import LineIcon from './LineIcon.vue'

export interface QuickCard { key: string; title: string; icon: string; page: string }

const props = defineProps<{ cards: QuickCard[]; edges: { left?: string; right?: string }; disabled?: string[] }>()
const emit = defineEmits<{
  (e: 'run', key: string): void
  (e: 'menu', ev: MouseEvent, card: QuickCard): void
}>()

/** 卡之间的缝、边上那枚圆钮的直径与离边多远（同电脑版 ROW_SPACING_PX / EDGE_PX / EDGE_INSET_PX） */
const GAP = 12
const EDGE = 32
const INSET = 4

const track = ref<HTMLElement | null>(null)
const canLeft = ref(false)
const canRight = ref(false)
let observer: ResizeObserver | null = null

function maxOffset(): number {
  const el = track.value
  return el ? Math.max(0, el.scrollWidth - el.clientWidth) : 0
}

function sync() {
  const el = track.value
  if (!el) return
  const top = maxOffset()
  canLeft.value = el.scrollLeft > 0.5
  canRight.value = el.scrollLeft < top - 0.5
}

function stride(): number {
  const first = track.value?.querySelector<HTMLElement>('.action')
  return Math.max(1, (first?.offsetWidth ?? 124) + GAP)
}

/** 边上那枚圆钮：往那边滑一张 */
function slide(dir: number) {
  const el = track.value
  if (!el) return
  el.scrollTo({ left: Math.max(0, Math.min(el.scrollLeft + dir * stride(), maxOffset())), behavior: 'smooth' })
}

/** 滚轮左右滑：横着滚按横着算，竖着滚（大多数鼠标只有这一种）往下滚 = 往右滑。滑不动 / 滑到头就不吃这一下 */
function onWheel(ev: WheelEvent) {
  const el = track.value
  const top = maxOffset()
  if (!el || top === 0) return
  let units = Math.abs(ev.deltaX) > Math.abs(ev.deltaY) ? ev.deltaX : ev.deltaY
  if (!units) return
  if (ev.deltaMode === 1) units *= 40
  else if (ev.deltaMode === 2) units *= el.clientWidth
  const want = el.scrollLeft + units
  if ((want <= 0 && el.scrollLeft <= 0) || (want >= top && el.scrollLeft >= top)) return
  ev.preventDefault()
  el.scrollLeft = Math.max(0, Math.min(want, top))
  sync()
}

/** Tab 到一张被遮住的卡：滑到它整张露出来（被边上的圆钮压着也不算露出来） */
function onFocus(ev: FocusEvent) {
  const el = track.value
  const card = (ev.target as HTMLElement | null)?.closest<HTMLElement>('.action')
  if (!el || !card || maxOffset() === 0) return
  requestAnimationFrame(() => {
    const pad = EDGE + INSET
    const left = card.offsetLeft
    const right = left + card.offsetWidth
    if (left < el.scrollLeft + (el.scrollLeft > 0 ? pad : 0)) el.scrollLeft = Math.max(0, left - (left > 0 ? pad : 0))
    else if (right > el.scrollLeft + el.clientWidth - pad) el.scrollLeft = Math.min(maxOffset(), right - el.clientWidth + pad)
    sync()
  })
}

watch(() => props.cards.map((c) => c.key).join('|'), async () => {
  await nextTick()
  if (track.value) track.value.scrollLeft = 0
  sync()
})

onMounted(() => {
  sync()
  if (typeof ResizeObserver !== 'undefined' && track.value) {
    observer = new ResizeObserver(() => sync())
    observer.observe(track.value)
  }
})
onBeforeUnmount(() => observer?.disconnect())
</script>

<template>
  <div class="qa-row">
    <div ref="track" class="track" @wheel="onWheel" @scroll="sync" @focusin="onFocus">
      <button v-for="a in cards" :key="a.key" type="button" class="action" :aria-label="a.title"
              :disabled="!!props.disabled?.includes(a.key)"
              @click="emit('run', a.key)" @contextmenu.prevent="(ev: MouseEvent) => emit('menu', ev, a)">
        <span class="disc"><LineIcon :name="a.icon" :size="30" /></span>
        <span class="action-title" data-kind="data">{{ a.title }}</span>
      </button>
    </div>
    <button v-if="canLeft" type="button" class="edge left" tabindex="-1" :aria-label="edges.left" :title="edges.left"
            @click="slide(-1)"><LineIcon name="chevron-left" :size="16" /></button>
    <button v-if="canRight" type="button" class="edge right" tabindex="-1" :aria-label="edges.right" :title="edges.right"
            @click="slide(1)"><LineIcon name="chevron-right" :size="16" /></button>
  </div>
</template>

<style scoped>
.qa-row {
  position: relative;
}

.track {
  display: flex;
  gap: 12px;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
}

.track::-webkit-scrollbar {
  display: none;
}

.action {
  flex: 1 0 124px;
  min-width: 124px;
  height: 120px;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-card);
  background: var(--bg-card);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  cursor: pointer;
  font: inherit;
  color: var(--text-primary);
  padding: 0 4px;
  overflow: hidden;
}

.action:hover,
.action:focus-visible {
  border-color: var(--accent-primary);
  outline: none;
}

.action:active {
  transform: translateY(1px);
}

.action:disabled {
  cursor: default;
  color: var(--text-faint);
  border-color: var(--border-card);
  transform: none;
}

.action:disabled .disc {
  background: var(--bg-disabled);
  color: var(--text-faint);
}

.disc {
  width: 56px;
  height: 56px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--accent-soft);
  color: var(--accent-icon);
  flex: none;
}

.action-title {
  font-size: 1rem;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.edge {
  position: absolute;
  top: calc(50% - 16px);
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: 1px solid var(--border-ctrl);
  background: var(--bg-card);
  color: var(--text-secondary);
  display: grid;
  place-items: center;
  padding: 0;
  cursor: pointer;
  box-shadow: 0 2px 8px -4px var(--shadow-base);
}

.edge:hover {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
}

.edge:active {
  transform: translateY(1px);
}

.edge.left {
  left: 4px;
}

.edge.right {
  right: 4px;
}
</style>
