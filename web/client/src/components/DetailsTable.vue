<!-- 「详细信息」表格（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/details_table.py：无格线、隔行色、表头只有一条底边；
     列名与每一格都是服务端交的（同卡片同一份行、同一个顺序）；选中、双击、右键同卡片网格（composables/selection.ts）。
     数字那几列（大小）右对齐；格子放不下就省略，悬停是那一格的全文（数据）。
     2026-11-05 网页版对齐（照电脑版 QTableWidget + table_menu.RowMenu）：
     - 表能拿焦点；回车 = 打开键盘停着的那一行；菜单键 / Shift+F10 = 在那一行上弹右键菜单（没有停着的就是空白处那一份）；
     - 上 / 下 / Home / End 换行（`arrows` 开着才认：有的页单击一行就打开编辑窗，上下键不该替人开）、按着 Shift 连着选；
     - Ctrl+A 全选（页面交 `@selectall` 才认，选中由页面管）；
     - Ctrl+C（`copyKeys`，缺省开）：选中一行复制键盘停着的那一格、几行复制整行（格间制表符、每行一行），那一句结果交给页面
       （`copied`）；资源页文件那一张交给页面自己复制（连文件一起），关掉它；
     - 一行可以带悬停：`tips[i]` = 第 i 格的悬停、`tip` = 整行的悬停（收件那一句），都没有就是那一格的全文（都是数据）；
     - `strong` = 这一行加粗（2026-11-14，整理页「转出来的文件」最新那一批）。 -->
<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { copyCell, copyText } from '../composables/copy'
import { zh } from '../locale/zh-CN'

interface DetailsRow {
  id: number | string
  values: string[]
  /** 整行的悬停（数据） */
  tip?: string
  /** 第 i 格的悬停（数据），压过整行那一句 */
  tips?: string[]
  /** 这一行加粗（界面元素，不写字：整理页「转出来的文件」最新那一批，2026-11-14） */
  strong?: boolean
}

const props = withDefaults(defineProps<{
  columns: string[]
  rows: DetailsRow[]
  selected: (number | string)[]
  numberColumns?: number[]
  emptyText?: string
  /** 行能不能按住拖出去（文件那一张：拖到桌面 = 下载） */
  dragOut?: boolean
  /** 上 / 下 / Home / End 换行（同电脑版表格的方向键；换行就是点了那一行） */
  arrows?: boolean
  /** Ctrl+C 由这张表复制（同电脑版 table_menu.copy_selection）；false = 交给页面 */
  copyKeys?: boolean
  /** Ctrl+A 全选：页面交来才认（选中由页面管） */
  onSelectall?: () => void
}>(), { numberColumns: () => [], emptyText: '', dragOut: false, arrows: false, copyKeys: true })

const emit = defineEmits<{
  (e: 'pick', key: any, ev: MouseEvent): void
  (e: 'open', id: any): void
  (e: 'menu', ev: MouseEvent, id: any): void
  (e: 'clear'): void
  (e: 'dragout', ev: DragEvent, id: any): void
  /** Ctrl+C 复制完那一句结果（「已复制整行：…」） */
  (e: 'copied', said: string): void
}>()

const root = ref<HTMLElement | null>(null)
/** 键盘停着的那一行（点过 / 右键过 / 方向键走到的），与那一格是第几列 */
const cursor = ref<number | string | null>(null)
const cursorCol = ref(0)
/** 菜单键弹过我们自己的菜单之后，浏览器接着发的那一下原生右键不再弹第二份 */
let swallowNativeUntil = 0

function cellTip(row: DetailsRow, i: number, v: string): string {
  return row.tips?.[i] || row.tip || v
}

function colOf(ev: Event): number {
  const td = (ev.target as HTMLElement | null)?.closest?.('td') as HTMLTableCellElement | null
  return td ? td.cellIndex : 0
}

function onRowClick(row: DetailsRow, ev: MouseEvent) {
  cursor.value = row.id
  cursorCol.value = colOf(ev)
  emit('pick', row.id, ev)
}

function onRowMenu(row: DetailsRow, ev: MouseEvent) {
  ev.preventDefault()
  cursor.value = row.id
  cursorCol.value = colOf(ev)
  emit('menu', ev, row.id)
}

function onRootMenu(ev: MouseEvent) {
  ev.preventDefault()
  if (ev.isTrusted && Date.now() < swallowNativeUntil) {
    swallowNativeUntil = 0
    return
  }
  if (ev.target === ev.currentTarget) emit('menu', ev, null)
}

function rowEl(key: number | string): HTMLTableRowElement | null {
  const rows = root.value?.querySelectorAll('tbody tr') ?? []
  const i = props.rows.findIndex((r) => r.id === key)
  return (i >= 0 ? rows[i] : null) as HTMLTableRowElement | null
}

/** 键盘停着的那一行在 `rows` 里第几个：停着的那一行没了就退回选中的第一行 */
function cursorIndex(): number {
  const at = cursor.value === null ? -1 : props.rows.findIndex((r) => r.id === cursor.value)
  if (at >= 0) return at
  return props.rows.findIndex((r) => props.selected.includes(r.id))
}

function moveTo(i: number, shift: boolean) {
  const row = props.rows[i]
  if (!row) return
  cursor.value = row.id
  // 换行就是点了那一行（按着 Shift = 从上一次点的那一行连着选到这一行）；Ctrl 不算（同电脑版：方向键不按 Ctrl 选）
  emit('pick', row.id, new MouseEvent('click', { shiftKey: shift }))
  void nextTick(() => rowEl(row.id)?.scrollIntoView({ block: 'nearest' }))
}

/** 菜单键：在键盘停着的那一行上弹（它得是选中的；不是就弹在选中的第一行上；什么都没选是空白处那一份） */
function menuFromKeyboard() {
  const picked = props.rows.filter((r) => props.selected.includes(r.id))
  const at = cursor.value !== null && props.selected.includes(cursor.value) ? cursor.value : picked[0]?.id ?? null
  const tr = at === null ? null : rowEl(at)
  const target = (tr?.cells[Math.min(cursorCol.value, tr.cells.length - 1)] ?? tr) as HTMLElement | null
  const host = target ?? root.value
  if (!host) return
  const rect = host.getBoundingClientRect()
  swallowNativeUntil = Date.now() + 500
  host.dispatchEvent(new MouseEvent('contextmenu', {
    bubbles: true, cancelable: true,
    clientX: Math.round(target ? rect.left + 8 : rect.left + rect.width / 2),
    clientY: Math.round(target ? rect.bottom : rect.top + rect.height / 2),
  }))
}

function copySelection() {
  const picked = props.rows.filter((r) => props.selected.includes(r.id))
  if (!picked.length) return false
  if (picked.length === 1) {
    const row = picked[0]
    const col = cursor.value === row.id ? cursorCol.value : 0
    void copyCell(String(row.values[col] ?? '').trim()).then((said) => emit('copied', said))
  } else {
    const text = picked.map((r) => r.values.map((v) => String(v ?? '').trim()).join('\t')).join('\n')
    void copyText(text, zh.data.copyRowsWhat(picked.length)).then((said) => emit('copied', said))
  }
  return true
}

function typing(ev: KeyboardEvent): boolean {
  const t = ev.target as HTMLElement | null
  if (!t || t === ev.currentTarget) return false
  return !!t.closest?.('input, textarea, select, button, [contenteditable="true"]')
}

function onKey(ev: KeyboardEvent) {
  if (typing(ev) || ev.isComposing) return
  const mod = ev.ctrlKey || ev.metaKey
  const key = ev.key
  if (mod && key.toLowerCase() === 'a') {
    if (props.onSelectall) {
      ev.preventDefault()
      props.onSelectall()
    }
    return
  }
  if (mod && key.toLowerCase() === 'c') {
    if (!props.copyKeys || String(window.getSelection?.() ?? '').trim()) return
    if (copySelection()) ev.preventDefault()
    return
  }
  if (key === 'ContextMenu' || (key === 'F10' && ev.shiftKey)) {
    ev.preventDefault()
    menuFromKeyboard()
    return
  }
  if (key === 'Enter') {
    const i = cursorIndex()
    if (i >= 0) {
      ev.preventDefault()
      emit('open', props.rows[i].id)
    }
    return
  }
  if (!props.arrows || mod || ev.altKey || !props.rows.length) return
  const cur = cursorIndex()
  const last = props.rows.length - 1
  let next = -1
  if (key === 'ArrowDown') next = cur < 0 ? 0 : Math.min(last, cur + 1)
  else if (key === 'ArrowUp') next = cur < 0 ? 0 : Math.max(0, cur - 1)
  else if (key === 'Home') next = 0
  else if (key === 'End') next = last
  else return
  ev.preventDefault()
  moveTo(next, ev.shiftKey)
}
</script>

<template>
  <div ref="root" class="details" tabindex="0" @click.self="emit('clear')" @contextmenu="onRootMenu" @keydown="onKey">
    <table>
      <thead>
        <tr>
          <th v-for="(c, i) in columns" :key="c" :class="{ num: numberColumns.includes(i) }">{{ c }}</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="row.id"
          :class="{ on: selected.includes(row.id), cur: cursor === row.id, strong: !!row.strong }"
          :data-card-key="row.id"
          :draggable="dragOut"
          @dragstart="(ev: DragEvent) => emit('dragout', ev, row.id)"
          @click="(ev: MouseEvent) => onRowClick(row, ev)"
          @dblclick="emit('open', row.id)"
          @contextmenu="(ev: MouseEvent) => onRowMenu(row, ev)"
        >
          <td v-for="(v, i) in row.values" :key="i" :class="{ num: numberColumns.includes(i) }" :title="cellTip(row, i, v)"
              data-kind="data">{{ v }}</td>
        </tr>
      </tbody>
    </table>
    <div v-if="!rows.length && emptyText" class="empty" data-kind="data">{{ emptyText }}</div>
  </div>
</template>

<style scoped>
.details {
  min-height: 100%;
  background: var(--bg-panel);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  overflow: auto;
  outline: none;
}

table {
  width: 100%;
  border-collapse: collapse;
  table-layout: auto;
}

th {
  position: sticky;
  top: 0;
  background: var(--table-header);
  color: var(--text-secondary);
  font-weight: 600;
  text-align: left;
  padding: 6px 12px;
  border-bottom: 1px solid var(--border-subtle);
  white-space: nowrap;
  z-index: 1;
}

td {
  height: 30px;
  padding: 0 12px;
  max-width: 480px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  user-select: none;
}

tbody tr:nth-child(even) {
  background: var(--table-rowAlt);
}

tbody tr:hover {
  background: var(--bg-hover);
}

tbody tr.on {
  background: var(--table-sel);
}

tbody tr.strong td {
  font-weight: 600;
}

/* 键盘停着的那一行（表有焦点时才画，同电脑版表格的当前行虚框） */
.details:focus tbody tr.cur {
  outline: 1px solid var(--accent-primary);
  outline-offset: -1px;
}

.num {
  text-align: right;
}

.empty {
  padding: 40px 0;
  text-align: center;
  color: var(--text-hint);
}
</style>
