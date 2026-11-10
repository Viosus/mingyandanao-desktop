<!-- 卡片网格（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/card_grid.py：
     - 一行最多 6 张、每张不窄于 168px、空隙 12px、文件夹卡片高 136、文件卡片高 116（同电脑版 ui.yaml cards 段的缺省）；
     - 月份组头占满一行，选不中；
     - 文件夹卡片：最大那行是项目名称（缺了用浅灰、不加粗，免得像真名字），下面客户 / 订单号，左下角时间；
       文件卡片：左上一枚类型角标（几个 ASCII 字母），加粗的文件名、单据类型，左下角时间；
     - 单击只选中；Ctrl / Shift 多选；点空白处清掉选中（右键空白处不清，同电脑版）；双击或回车打开；右键先选中再弹菜单
       （composables/selection.ts）。
     卡片上的字全是服务端照电脑版 card_text 算好的数据；悬停是这张卡片的全文（数据）。
     第 2 期：每张卡片带 `data-card-key`（拖文件进来时页面按它认落在哪一张上），`dropKey` 那一张画成拖放高亮（界面元素）。
     2026-11-05 网页版对齐（照电脑版 CardGridView）：
     - `moreButton`：每张卡片右下角一颗「···」（只有图标的键，名字就是它的读屏名），按下 = 这张卡片的右键菜单；
     - 键盘：左 / 右按先后走一张，上 / 下走到正上 / 正下那一张（按屏幕上真摆出来的位置认，组头隔开的也认），Home / End，
       按着 Shift 连着选；回车打开键盘停着的那一张；菜单键 / Shift+F10 在它上面弹菜单；Ctrl+A 全选（页面交 `@selectall` 才认）。 -->
<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { zh } from '../locale/zh-CN'
import type { CardJson } from '../types'
import LineIcon from './LineIcon.vue'

const props = withDefaults(defineProps<{
  items: CardJson[]
  selected: (number | string)[]
  kind?: 'folder' | 'file'
  emptyText?: string
  /** 一行最多几张（资源页 6；首页 4，首页的卡大一号，同电脑版 home.folder_max_columns） */
  maxColumns?: number
  minWidth?: number
  /** 拖着文件停在哪一张上（画成拖放高亮） */
  dropKey?: number | string | null
  /** 卡片能不能按住拖出去（文件卡片：拖到桌面 = 下载） */
  dragOut?: boolean
  /** AI 收件箱状态片的颜色（第 7 期）：级别 → [字色变量, 底色变量, 底色透明度 0～255]，服务端照电脑版
   *  card_text.INBOX_COLORS 交过来；颜色一律 var(--…) */
  chipColors?: Record<string, [string, string, number]>
  /** 每张卡片右下角那颗「···」（同电脑版 card_grid 的 more_rect） */
  moreButton?: boolean
  /** Ctrl+A 全选：页面交来才认（选中由页面管） */
  onSelectall?: () => void
}>(), { kind: 'folder', emptyText: '', maxColumns: 6, minWidth: 168, dropKey: null, dragOut: false,
  chipColors: () => ({}), moreButton: false })

/** 状态片的样子：字色、底色；透明度小于 255 的底由 ::before 那一层按这个透明度铺（同电脑版 _paint_status）。
 *  认不得的级别按 ok 画 */
function chipStyle(level: string): Record<string, string> {
  const got = props.chipColors[level] || props.chipColors.ok
  if (!got) return {}
  const [fg, bg, alpha] = got
  return { '--chip-fg': `var(${fg})`, '--chip-bg': `var(${bg})`, '--chip-alpha': String(Math.max(0, Math.min(255, alpha)) / 255) }
}

const emit = defineEmits<{
  (e: 'pick', key: number | string, ev: MouseEvent | KeyboardEvent): void
  (e: 'open', item: CardJson): void
  (e: 'menu', ev: MouseEvent, item: CardJson | null): void
  (e: 'clear'): void
  (e: 'dragout', ev: DragEvent, item: CardJson): void
}>()

const root = ref<HTMLElement | null>(null)
const cards = computed(() => props.items.filter((c) => c.kind !== 'header'))
/** 键盘停着的那一张（点过 / 右键过 / 方向键走到的） */
const cursor = ref<number | string | null>(null)
/** 菜单键弹过我们自己的菜单之后，浏览器接着发的那一下原生右键不再弹第二份 */
let swallowNativeUntil = 0

function isOn(item: CardJson) {
  return props.selected.includes(item.key)
}

function onCardClick(item: CardJson, ev: MouseEvent) {
  cursor.value = item.key
  emit('pick', item.key, ev)
}

function onCardMenu(item: CardJson, ev: MouseEvent) {
  ev.preventDefault()
  cursor.value = item.key
  emit('menu', ev, item)
}

function onRootMenu(ev: MouseEvent) {
  ev.preventDefault()
  if (ev.isTrusted && Date.now() < swallowNativeUntil) {
    swallowNativeUntil = 0
    return
  }
  if (ev.target === ev.currentTarget) emit('menu', ev, null)
}

/** 按在「···」上焦点留在网格上（之后方向键、回车照常走） */
function onMoreDown(ev: MouseEvent) {
  ev.preventDefault()
  root.value?.focus()
}

/** 「···」：按下 = 这张卡片的菜单，摆在键的左下（同电脑版 more.bottomLeft()）；不算点了卡片、也不算双击 */
function onMore(item: CardJson, ev: MouseEvent) {
  ev.stopPropagation()
  cursor.value = item.key
  const rect = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  emit('menu', new MouseEvent('contextmenu', { clientX: Math.round(rect.left), clientY: Math.round(rect.bottom) }), item)
}

function cardEls(): HTMLElement[] {
  return Array.from(root.value?.querySelectorAll<HTMLElement>('.card') ?? [])
}

function cursorIndex(): number {
  const list = cards.value
  const at = cursor.value === null ? -1 : list.findIndex((c) => c.key === cursor.value)
  if (at >= 0) return at
  return list.findIndex((c) => props.selected.includes(c.key))
}

/** 上 / 下：屏幕上正下方（正上方）那一排里横着最近的那一张；那边没有了就停在原地 */
function verticalStep(i: number, dir: 1 | -1): number {
  const els = cardEls()
  const here = els[i]?.getBoundingClientRect()
  if (!here) return i
  const mid = here.left + here.width / 2
  let best = -1
  let bestRow = dir > 0 ? Infinity : -Infinity
  let bestGap = Infinity
  els.forEach((el, j) => {
    const r = el.getBoundingClientRect()
    const beyond = dir > 0 ? r.top >= here.bottom - 1 : r.bottom <= here.top + 1
    if (!beyond) return
    const nearer = dir > 0 ? r.top < bestRow - 1 : r.top > bestRow + 1
    const same = Math.abs(r.top - bestRow) <= 1
    const gap = Math.abs(r.left + r.width / 2 - mid)
    if (nearer || (same && gap < bestGap)) {
      best = j
      bestRow = r.top
      bestGap = gap
    }
  })
  return best >= 0 ? best : i
}

function moveTo(i: number, shift: boolean) {
  const item = cards.value[i]
  if (!item) return
  cursor.value = item.key
  // 走到那一张就是点了它（按着 Shift = 从上一次点的那一张连着选到这一张）；Ctrl 不算（同电脑版：方向键不按 Ctrl 选）
  emit('pick', item.key, new MouseEvent('click', { shiftKey: shift }))
  void nextTick(() => cardEls()[i]?.scrollIntoView({ block: 'nearest' }))
}

/** 菜单键：在键盘停着的那一张上弹（它得是选中的；不是就弹在选中的第一张上；什么都没选是空白处那一份） */
function menuFromKeyboard() {
  const list = cards.value
  const picked = list.filter((c) => props.selected.includes(c.key))
  const at = cursor.value !== null && props.selected.includes(cursor.value) ? cursor.value : picked[0]?.key ?? null
  const i = at === null ? -1 : list.findIndex((c) => c.key === at)
  const card = i >= 0 ? cardEls()[i] : null
  const host = card ?? root.value
  if (!host) return
  const rect = host.getBoundingClientRect()
  swallowNativeUntil = Date.now() + 500
  host.dispatchEvent(new MouseEvent('contextmenu', {
    bubbles: true, cancelable: true,
    clientX: Math.round(rect.left + rect.width / 2), clientY: Math.round(rect.top + rect.height / 2),
  }))
}

function onKey(ev: KeyboardEvent) {
  const t = ev.target as HTMLElement | null
  if (t && t !== ev.currentTarget && t.closest?.('button, input, textarea, select, [contenteditable="true"]')) return
  if (ev.isComposing) return
  const mod = ev.ctrlKey || ev.metaKey
  if (mod && ev.key.toLowerCase() === 'a') {
    if (props.onSelectall) {
      ev.preventDefault()
      props.onSelectall()
    }
    return
  }
  if (ev.key === 'ContextMenu' || (ev.key === 'F10' && ev.shiftKey)) {
    ev.preventDefault()
    menuFromKeyboard()
    return
  }
  const list = cards.value
  if (!list.length || mod || ev.altKey) return
  const cur = cursorIndex()
  if (ev.key === 'Enter') {
    if (cur >= 0) {
      ev.preventDefault()
      emit('open', list[cur])
    }
    return
  }
  const last = list.length - 1
  let next = -1
  if (ev.key === 'ArrowRight') next = cur < 0 ? 0 : Math.min(last, cur + 1)
  else if (ev.key === 'ArrowLeft') next = cur < 0 ? 0 : Math.max(0, cur - 1)
  else if (ev.key === 'ArrowDown') next = cur < 0 ? 0 : verticalStep(cur, 1)
  else if (ev.key === 'ArrowUp') next = cur < 0 ? 0 : verticalStep(cur, -1)
  else if (ev.key === 'Home') next = 0
  else if (ev.key === 'End') next = last
  else return
  ev.preventDefault()
  moveTo(next, ev.shiftKey)
}
</script>

<template>
  <div ref="root" class="card-grid" :class="kind" :style="{ '--cols': maxColumns, '--min': `${minWidth}px` }" tabindex="0"
       @keydown="onKey" @click.self="emit('clear')" @contextmenu="onRootMenu">
    <template v-for="item in items" :key="`${item.kind}:${item.key}`">
      <div v-if="item.kind === 'header'" class="group-head" data-kind="data" @click="emit('clear')">{{ item.title }}</div>
      <div
        v-else
        class="card"
        :class="{ on: isOn(item), cur: cursor === item.key, drop: dropKey !== null && dropKey === item.key }"
        :data-card-key="item.key"
        :draggable="dragOut"
        :title="item.tooltip"
        data-kind="data"
        @click="(ev: MouseEvent) => onCardClick(item, ev)"
        @dblclick="emit('open', item)"
        @contextmenu="(ev: MouseEvent) => onCardMenu(item, ev)"
        @dragstart="(ev: DragEvent) => emit('dragout', ev, item)"
      >
        <div class="top">
          <span v-if="item.badge" class="badge">{{ item.badge }}</span>
          <span class="title" :class="{ missing: item.title_missing }">{{ item.title }}</span>
          <!-- 状态片缩成角标挂在文件夹右上角（2026-11-08 用户「『缺？项』没有实装到云文件夹的图标上」，同电脑版 _paint_corner）；
               整句在卡片 tooltip 与读屏里 -->
          <span v-if="item.corner" class="corner" :style="chipStyle(item.status_level ?? '')" data-kind="data"
                :aria-label="item.status || item.corner">{{ item.corner }}</span>
        </div>
        <div v-for="(line, i) in item.lines" :key="i" class="line">{{ line }}</div>
        <div class="footer">
          <span class="footer-text">{{ item.footer }}</span>
          <span v-if="item.status && !item.corner" class="chip" :style="chipStyle(item.status_level ?? '')" data-kind="data">{{ item.status }}</span>
          <button v-if="moreButton" type="button" class="more" :title="zh.name.more" :aria-label="zh.name.more"
                  @mousedown="onMoreDown" @click="(ev: MouseEvent) => onMore(item, ev)" @dblclick.stop>
            <LineIcon name="more" :size="16" />
          </button>
        </div>
      </div>
    </template>
    <div v-if="!cards.length && emptyText" class="empty" data-kind="data">{{ emptyText }}</div>
  </div>
</template>

<style scoped>
.card-grid {
  --gap: 12px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(max(var(--min, 168px), calc((100% - (var(--cols, 6) - 1) * var(--gap)) / var(--cols, 6))), 1fr));
  gap: var(--gap);
  align-content: start;
  outline: none;
  min-height: 100%;
}

.group-head {
  grid-column: 1 / -1;
  color: var(--text-secondary);
  font-weight: 600;
  padding: 6px 2px 0;
}

.card {
  box-sizing: border-box;
  height: 136px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  background: var(--bg-card);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-card);
  cursor: default;
  user-select: none;
  overflow: hidden;
}

.file .card {
  height: 116px;
}

.card:hover {
  border-color: var(--border-ctrl);
  background: var(--bg-hover);
}

.card.on {
  border-color: var(--accent-primary);
  background: var(--table-sel);
}

.card.drop {
  border: 2px solid var(--accent-primary);
  background: var(--bg-active);
}

.top {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.badge {
  flex: none;
  font-size: 0.75rem;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--accent-soft);
  color: var(--accent-primary);
}

.title {
  font-size: 1.0625rem;
  font-weight: 700;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file .title {
  font-size: 0.9375rem;
}

.title.missing {
  font-weight: 400;
  color: var(--text-hint);
}

.line {
  color: var(--text-secondary);
  font-size: 0.875rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.footer {
  margin-top: auto;
  color: var(--text-hint);
  font-size: 0.8125rem;
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.footer-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* AI 收件箱状态片（第 7 期，同电脑版 card_grid._paint_status）：一块圆角淡底 + 状态词 */
.chip {
  position: relative;
  flex: none;
  max-width: 60%;
  padding: 1px 8px;
  border-radius: 4px;
  color: var(--chip-fg);
  font-size: 0.75rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  isolation: isolate;
}

.chip::before {
  content: '';
  position: absolute;
  inset: 0;
  z-index: -1;
  border-radius: 4px;
  background: var(--chip-bg);
  opacity: var(--chip-alpha);
}

/* 文件夹右上角那枚角标（2026-11-08，同电脑版 card_grid._paint_corner）：药丸形、垫卡片底色、铺状态片同一套淡底、描一圈字色细边 */
.corner {
  position: relative;
  flex: none;
  margin-left: auto;
  align-self: flex-start;
  max-width: 45%;
  padding: 0 8px;
  border-radius: 999px;
  background: var(--bg-card);
  color: var(--chip-fg);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--chip-fg) 45%, transparent);
  font-size: 0.75rem;
  font-weight: 600;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  isolation: isolate;
}

.corner::before {
  content: '';
  position: absolute;
  inset: 0;
  z-index: -1;
  border-radius: 999px;
  background: var(--chip-bg);
  opacity: var(--chip-alpha);
}

/* 「···」（同电脑版 _paint_more：右下角三个小圆点，平时弱提示色，悬停换底、换深一点的字色） */
.more {
  flex: none;
  display: grid;
  place-items: center;
  width: 28px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-hint);
  cursor: pointer;
}

.more:hover {
  background: var(--bg-navHover);
  color: var(--text-secondary);
}

.more:active {
  transform: translateY(1px);
}

/* 键盘停着的那一张（网格有焦点时才画，同电脑版网格的当前项） */
.card-grid:focus .card.cur {
  outline: 1px solid var(--accent-primary);
  outline-offset: 1px;
}

.empty {
  grid-column: 1 / -1;
  padding: 40px 0;
  text-align: center;
  color: var(--text-hint);
}
</style>
