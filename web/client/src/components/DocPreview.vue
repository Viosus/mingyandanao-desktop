<!-- 资源页文件夹「文件」页签下面那张合同预览（2026-11-05 网页版，照电脑版 ui/widgets/doc_preview_view.py + orders_activity._preview_*）。
     拼法、标红、版式名字、「存进本单」那颗键的名字全是服务端照电脑版 bll/inbox/doc_preview 交的（web/server/routers/doc_preview.py）：
     - 上面一排：版式下拉（缺省加工承揽合同，另有不附明细的、订单、对账单两种）、表多于一张时的表名、转圈、一格数据（「空着 N 格」）、
       「存进本单」（没有看价权限的人不摆）、最右边「收起预览 / 展开预览」（2026-11-19，同电脑版：收着只剩这一行，
       父页把文件那一块撑满、记在这台浏览器上）；
     - 下面一张表照模板的样子摆（合并格、列宽行高、粗体对齐字号同 Excel 页那一份读法）。空着、人能在这儿填的格子铺淡红底
       （state.errorSoft，画的是格子的底，不是字）；双击（或 F2 / 回车）就能填：编辑框里先放这一格现在的值，「加工要求」整栏是多行框
       （Ctrl+回车填好），提货方式是三选一；程序算的格子（面积、金额、合计）不能填；
     - 填完交服务端：先存那一格、再拼一张（一格一格按先后来，不让两趟并着写）；拼回来的那一张换上，滚动位置留着；
     - 右键一格：复制这一格、复制整行、全选、问 AI（同电脑版那张表的右键：install_row_menu(kind="doc_preview")）；全选（右键或
       Ctrl+A）之后「复制整行」「问 AI」讲全部的行，点一格就回到只讲那一行。
     进文件夹、换版式、文件或收件结论变了（父页交来的 `stamp` 变了）都重拼一次；攒 250 毫秒只拼一次（同电脑版 _preview_timer）。
     外协单（2026-11-23，同电脑版）：人换到「外协单」而还没确认过、点「调整外协单」、点「存进本单」（服务端回 ask）时弹确认窗
     （OutsourceConfirmDialog：勾哪几片外协、补外协厂家 / 工序 / 日期 / 备注 / 单价）；点了取消回到原来那一种（刚换过来时）；
     后台重拼不弹，那一格数据里写着还没确认；换一单从缺省那一种看起。
     已存的单据（2026-11-23，同电脑版）：版式下拉最前面是这一单存进来的 Excel 单据（「已存：文件名」，服务端交）。这一单里人还没
     自己挑过版式时带 `auto` 去要，有已存的服务端就先摆最新那一份；摆的是存着的文件本身，只读、没有「存进本单」，
     那颗键叫「修改」（名字服务端交），点了按编号进 Excel 编辑页；换一单重新算。
     这里一件业务都不做；字只有名字（下拉项、键、表名）与数据（格子里的字、「空着 N 格」、没拼成的原因）。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import { copyText } from '../composables/copy'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { isBuilt } from '../pages/registry'
import { resourcesState } from '../pages/resourcesState'
import { can } from '../session'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'
import type { MenuEntry } from '../types'
import ContextMenu from './ContextMenu.vue'
import OutsourceConfirmDialog, { type OutsourceAnswer, type OutsourceChoice } from './OutsourceConfirmDialog.vue'

interface PreviewCell {
  r: number
  c: number
  t: string
  kind?: string
  key?: string
  ref?: string
  role?: string
  edit?: string
  blank?: boolean
  multiline?: boolean
  choices?: string[]
}

interface PreviewSheet {
  title: string
  n_rows: number
  n_cols: number
  cells: PreviewCell[]
  styles: [number, number, Record<string, unknown>][]
  merges: [number, number, number, number][]
  col_widths: [number, number][]
  row_heights: [number, number][]
}

interface PreviewPayload {
  ok: boolean
  said: string
  order_id: number | null
  layout: string
  layouts: [string, string][]
  priced: boolean
  save_label: string
  blanks: number
  note: string
  sheets: PreviewSheet[]
  result: string
  /** 外协单那一种才有：确认窗要摆的那一份、确认过没有、那颗能再打开确认窗的键的名字 */
  outsource?: OutsourceChoice | null
  unconfirmed?: boolean
  adjust_label?: string
  /** 已存的单据那一种才有：只读、库里的文件编号、那颗「修改」键的名字 */
  stored?: boolean
  file_id?: number
  edit_label?: string
  /** 「自动报价」那一格（2026-11-24，同电脑版）：摆不摆、勾没勾、名字 */
  auto_quote_usable?: boolean
  auto_quote?: boolean
  auto_quote_label?: string
}

const OUTSOURCE = 'outsource'
/** 版式下拉里「已存的单据」那几项的键前缀（服务端 `stored_docs.KEY_PREFIX`） */
const STORED_PREFIX = 'file:'
const router = useRouter()

const props = defineProps<{ orderId: number; stamp: string; folded?: boolean }>()
const emit = defineEmits<{
  (e: 'said', text: string, bad: boolean): void
  /** 「存进本单」存成了：文件夹里多了一份文件 */
  (e: 'saved'): void
  /** 人点了最右边那颗「收起预览 / 展开预览」（2026-11-19）：现在要收着没有；记不记住、怎么让高度由父页定 */
  (e: 'fold', folded: boolean): void
}>()

const pv = ref<PreviewPayload | null>(null)
const busy = ref(false)
const saving = ref(false)
const sheetIndex = ref(0)
const cur = ref({ r: -1, c: -1 })
/** 全选着（右键「全选」/ Ctrl+A）：「复制整行」「问 AI」讲这一张的全部行 */
const allRows = ref(false)
const editing = ref<{ r: number; c: number; text: string; cell: PreviewCell } | null>(null)
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
const wrap = ref<HTMLElement | null>(null)
let gen = 0
let job: JobHandle | null = null
let timer: number | null = null
let chain: Promise<void> = Promise.resolve()
/** 外协单的确认窗（2026-11-23）：换到外协单之前是哪一种版式；这一张拼回来之后要不要弹（'' / 'switch' 人刚换到外协单） */
let backLayout = ''
let askOnBuilt = ''
/** 这一单里人还没自己挑过版式（2026-11-23）：有已存的单据就先摆最新那一份；人挑了、存了就照人的 */
let auto = true
const confirmBox = ref<{ open: boolean; choice: OutsourceChoice | null; back: boolean; thenSave: boolean }>(
  { open: false, choice: null, back: false, thenSave: false })

// ================================================================ 版式（这一页记着，换一单还是这一种，同电脑版 _preview_layout）

const layoutPick = computed({
  get: () => resourcesState.previewLayout,
  set: (v: string) => { resourcesState.previewLayout = v },
})
const layoutOptions = computed(() => (pv.value?.layouts ?? []).map(([value, label]) => ({ value, label })))

function onLayout(v: unknown) {
  const next = String(v || '')
  if (next === OUTSOURCE && layoutPick.value !== OUTSOURCE) {
    // 人换到外协单：这一张拼回来、还没确认过就弹确认窗（点了取消回到原来那一种）
    backLayout = layoutPick.value
    askOnBuilt = 'switch'
  } else if (next !== OUTSOURCE) {
    askOnBuilt = ''
  }
  auto = false
  layoutPick.value = next
  sheetIndex.value = 0
  cur.value = { r: -1, c: -1 }
  allRows.value = false
  editing.value = null
  void build()
}

// ================================================================ 拼

function schedule() {
  if (timer !== null) window.clearTimeout(timer)
  timer = window.setTimeout(() => {
    timer = null
    void build()
  }, 250)
}

watch(() => [props.orderId, props.stamp], ([id], old) => {
  if (old && old[0] !== id) {
    pv.value = null
    sheetIndex.value = 0
    cur.value = { r: -1, c: -1 }
    allRows.value = false
    // 外协单是那一单自己的事：换一单从缺省那一种看起；等着弹的确认窗作废
    askOnBuilt = ''
    confirmBox.value.open = false
    if (layoutPick.value === OUTSOURCE) layoutPick.value = ''
    // 已存的单据是那一单自己的文件：换一单重新算（有已存的先摆它、没有从缺省那一种看起）
    if (layoutPick.value.startsWith(STORED_PREFIX)) layoutPick.value = ''
    auto = true
  }
  schedule()
}, { immediate: true })

onBeforeUnmount(() => {
  gen += 1
  job?.close()
  if (timer !== null) window.clearTimeout(timer)
})

function run(path: string, body: Record<string, unknown>): Promise<PreviewPayload | null> {
  const mine = ++gen
  job?.close()
  busy.value = true
  return api<{ job_id: string }>(`resources/folder/${props.orderId}/${path}`, { method: 'POST', body })
    .then(({ job_id: id }) => new Promise<PreviewPayload | null>((resolve, reject) => {
      job = followJob<PreviewPayload>(id, {
        done: (got) => {
          job = null
          resolve(mine === gen ? got : null)
        },
        error: (message) => {
          job = null
          reject(new Error(message || zh.result.unreachable))
        },
      })
    }))
    .then((got) => {
      if (got && mine === gen) show(got)
      return got
    })
    .catch((err) => {
      if (mine === gen) {
        pv.value = { ...(pv.value ?? emptyPayload()), ok: false, said: errorText(err), sheets: [] }
      }
      return null
    })
    .finally(() => {
      if (mine === gen) busy.value = false
    })
}

function emptyPayload(): PreviewPayload {
  return { ok: false, said: '', order_id: props.orderId, layout: layoutPick.value, layouts: [], priced: false,
    save_label: '', blanks: 0, note: '', sheets: [], result: '' }
}

function show(got: PreviewPayload) {
  pv.value = got
  if (got.layout) layoutPick.value = got.layout
  sheetIndex.value = Math.min(sheetIndex.value, Math.max(0, got.sheets.length - 1))
  if (got.result) emit('said', got.result, true)
}

async function build() {
  const got = await run('preview', { layout: layoutPick.value, auto })
  if (got) afterBuilt(got)
}

// ================================================================ 外协单的确认窗（2026-11-23）

function afterBuilt(got: PreviewPayload) {
  const ask = askOnBuilt
  askOnBuilt = ''
  if (!ask || got.layout !== OUTSOURCE || !got.outsource?.rows.length) return
  if (ask === 'switch' && !got.unconfirmed) return
  confirmBox.value = { open: true, choice: got.outsource, back: ask === 'switch', thenSave: false }
}

/** 已存的单据那颗「修改」：按库里的编号进 Excel 编辑页（保存就回传到那一行，回来预览跟着换） */
function editStored() {
  const fid = pv.value?.stored ? pv.value.file_id : 0
  if (fid) void router.push({ name: 'excel', query: { file_id: String(fid) } })
}

function adjust() {
  const choice = pv.value?.layout === OUTSOURCE ? pv.value.outsource : null
  if (!choice?.rows.length) return
  confirmBox.value = { open: true, choice, back: false, thenSave: false }
}

function onConfirmed(answer: OutsourceAnswer) {
  const thenSave = confirmBox.value.thenSave
  confirmBox.value = { open: false, choice: null, back: false, thenSave: false }
  chain = chain.then(async () => {
    const got = await run('preview/outsource', { ...answer })
    if (thenSave && got?.ok && !got.unconfirmed) await save()
  })
}

function onConfirmClosed() {
  const back = confirmBox.value.back
  confirmBox.value = { open: false, choice: null, back: false, thenSave: false }
  if (back && layoutPick.value === OUTSOURCE) {
    layoutPick.value = backLayout === OUTSOURCE ? '' : backLayout
    void build()
  }
}

// ================================================================ 摆

const sheet = computed<PreviewSheet | null>(() => {
  const list = pv.value?.ok ? pv.value.sheets : []
  return list[Math.min(sheetIndex.value, list.length - 1)] ?? null
})

const cellKey = (r: number, c: number) => `${r},${c}`

const grid = computed(() => {
  const s = sheet.value
  const cells = new Map<string, PreviewCell>()
  const covered = new Set<string>()
  const spans = new Map<string, [number, number]>()
  const styles = new Map<string, Record<string, unknown>>()
  const widths = new Map<number, number>()
  const heights = new Map<number, number>()
  if (s) {
    for (const cell of s.cells) cells.set(cellKey(cell.r, cell.c), cell)
    for (const [r0, c0, rs, cs] of s.merges) {
      if (rs <= 1 && cs <= 1) continue
      spans.set(cellKey(r0, c0), [rs, cs])
      for (let r = r0; r < r0 + rs; r++) {
        for (let c = c0; c < c0 + cs; c++) if (r !== r0 || c !== c0) covered.add(cellKey(r, c))
      }
    }
    for (const [r, c, st] of s.styles) styles.set(cellKey(r, c), st)
    for (const [c, w] of s.col_widths) widths.set(c, w)
    for (const [r, h] of s.row_heights) heights.set(r, h)
  }
  return { cells, covered, spans, styles, widths, heights }
})

const rowIndexes = computed(() => Array.from({ length: Math.max(1, sheet.value?.n_rows ?? 0) }, (_v, i) => i))
const colIndexes = computed(() => Array.from({ length: Math.max(1, sheet.value?.n_cols ?? 0) }, (_v, i) => i))

function cellOf(r: number, c: number): PreviewCell | undefined {
  return grid.value.cells.get(cellKey(r, c))
}

function editable(cell: PreviewCell | undefined): boolean {
  return !!cell?.kind
}

function cellStyle(r: number, c: number): Record<string, string> {
  const st = grid.value.styles.get(cellKey(r, c)) as Record<string, unknown> | undefined
  const out: Record<string, string> = {}
  if (st) {
    if (st.bg) out.background = String(st.bg)
    if (st.fg) out.color = String(st.fg)
    if (st.bold) out.fontWeight = '700'
    if (st.italic) out.fontStyle = 'italic'
    if (st.size) out.fontSize = `${st.size}pt`
    if (st.align) out.textAlign = String(st.align)
  }
  const cell = cellOf(r, c)
  if (cell?.blank) out.background = 'var(--state-errorSoft)'
  return out
}

/** 格子里那一层的宽：这一列（合并格是盖住的那几列）都设了列宽就照它，否则跟着字走（同 Excel 页） */
function boxStyle(r: number, c: number): Record<string, string> {
  const span = grid.value.spans.get(cellKey(r, c))
  const cols = span ? span[1] : 1
  let total = 0
  for (let i = c; i < c + cols; i++) {
    const w = grid.value.widths.get(i)
    if (!w) return {}
    total += w
  }
  return { width: `${total}px` }
}

function rowStyle(r: number): Record<string, string> {
  const h = grid.value.heights.get(r)
  return h ? { height: `${h}px` } : {}
}

function anchorOf(r: number, c: number): { r: number; c: number } {
  if (!grid.value.covered.has(cellKey(r, c))) return { r, c }
  for (const [k, [rs, cs]] of grid.value.spans) {
    const [r0, c0] = k.split(',').map(Number)
    if (r >= r0 && r < r0 + rs && c >= c0 && c < c0 + cs) return { r: r0, c: c0 }
  }
  return { r, c }
}

function pickSheet(i: number) {
  sheetIndex.value = i
  cur.value = { r: -1, c: -1 }
  allRows.value = false
  editing.value = null
}

// ================================================================ 填

const editInput = ref<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement | null>(null)

function setEditInput(el: unknown) {
  editInput.value = (el as HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement | null) ?? null
}

function startEdit(r: number, c: number) {
  const cell = cellOf(r, c)
  if (!editable(cell) || !cell) return
  cur.value = { r, c }
  editing.value = { r, c, text: String(cell.edit ?? ''), cell }
  void nextTick(() => {
    const el = editInput.value
    el?.focus()
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) el.select()
  })
}

function cancelEdit() {
  editing.value = null
  void nextTick(() => wrap.value?.focus())
}

function commitEdit() {
  const e = editing.value
  if (!e) return
  editing.value = null
  void nextTick(() => wrap.value?.focus())
  if (e.text === String(e.cell.edit ?? '')) return
  const target = { kind: e.cell.kind, key: e.cell.key, ref: e.cell.ref, role: e.cell.role }
  const text = e.text
  // 一格一格按先后来（同电脑版 _preview_edits：不让两趟并着写）
  chain = chain.then(async () => {
    await run('preview/edit', { layout: layoutPick.value, target, text })
  })
}

/** 人勾 / 不勾「自动报价」：同填一格那样交给服务端存进这一单那一行、再拼一张（不重跑整理功能、不花模型的钱） */
function onAutoQuote(on: boolean) {
  const text = on ? '1' : ''
  chain = chain.then(async () => {
    await run('preview/edit', { layout: layoutPick.value, target: { kind: 'option', key: 'auto_quote', ref: '', role: '' }, text })
  })
}

function onEditKey(ev: KeyboardEvent) {
  const multi = !!editing.value?.cell.multiline
  if (ev.key === 'Escape') {
    ev.preventDefault()
    cancelEdit()
  } else if (ev.key === 'Enter' && !ev.isComposing && (!multi || ev.ctrlKey)) {
    ev.preventDefault()
    commitEdit()
  }
}

// ================================================================ 键盘、右键

function onCellDown(r: number, c: number) {
  if (editing.value && (editing.value.r !== r || editing.value.c !== c)) commitEdit()
  cur.value = { r, c }
  allRows.value = false
}

function move(dr: number, dc: number) {
  const s = sheet.value
  if (!s) return
  let { r, c } = cur.value.r < 0 ? { r: 0, c: 0 } : cur.value
  r = Math.max(0, Math.min(s.n_rows - 1, r + dr))
  c = Math.max(0, Math.min(s.n_cols - 1, c + dc))
  cur.value = anchorOf(r, c)
}

async function copyCell() {
  const { r, c } = cur.value
  const text = cellOf(r, c)?.t ?? ''
  if (!text) {
    emit('said', zh.result.cellEmpty, false)
    return
  }
  emit('said', await copyText(text, ''), false)
}

function onGridKey(ev: KeyboardEvent) {
  if (editing.value) return
  if (ev.key === 'ArrowUp') move(-1, 0)
  else if (ev.key === 'ArrowDown') move(1, 0)
  else if (ev.key === 'ArrowLeft') move(0, -1)
  else if (ev.key === 'ArrowRight') move(0, 1)
  else if ((ev.key === 'Enter' || ev.key === 'F2') && cur.value.r >= 0) startEdit(cur.value.r, cur.value.c)
  else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') allRows.value = true
  else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'c') void (allRows.value ? copyAllRows() : copyCell())
  else return
  ev.preventDefault()
}

function rowText(r: number): string {
  const s = sheet.value
  if (!s) return ''
  return colIndexes.value.map((c) => (grid.value.covered.has(cellKey(r, c)) ? '' : cellOf(r, c)?.t ?? ''))
    .filter((t) => t).join('\t')
}

/** 全部的行（有字的那几行，每行一行、格间制表符） */
function allRowsText(): string {
  return rowIndexes.value.map((i) => rowText(i)).filter((x) => x).join('\n')
}

async function copyAllRows() {
  const n = rowIndexes.value.length
  emit('said', await copyText(allRowsText(), n > 1 ? zh.data.copyRowsWhat(n) : zh.data.copyRowWhat), false)
}

function onCellMenu(ev: MouseEvent, r: number, c: number) {
  ev.preventDefault()
  // 右键点在全选着的表里：照旧全选着（同电脑版：右键点在选中的行上不动选中）
  if (!allRows.value) cur.value = { r, c }
  const text = cellOf(r, c)?.t ?? ''
  const shown = text.length <= 24 ? text : `${text.slice(0, 24)}…`
  const row = rowText(r)
  const all = allRows.value
  const n = rowIndexes.value.length
  const items: MenuEntry[] = [
    { key: 'cell', label: text ? zh.data.copyCell(shown) : zh.name.copyThisCell, disabled: !text },
    { key: 'row', label: all && n > 1 ? zh.data.copyRowN(n) : zh.name.copyRow, disabled: all ? !allRowsText() : !row },
    { key: 'sep-all', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !n },
  ]
  if (isBuilt('chat') && can('chat')) items.push({ key: 'sep', label: '', divider: true }, { key: 'ask', label: zh.name.askAi })
  menu.value = {
    open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
      menu.value.open = false
      if (key === 'cell') void copyText(text, '').then((said) => emit('said', said, false))
      else if (key === 'row' && all) void copyAllRows()
      else if (key === 'row') void copyText(row, zh.data.copyRowWhat).then((said) => emit('said', said, false))
      else if (key === 'all') allRows.value = true
      else if (key === 'ask') {
        void askAi({ kind: 'doc_preview', rows: all ? rowIndexes.value.map((i) => ({ index: i })) : [{ index: r }] })
      }
    },
  }
}

// ================================================================ 存进本单

async function save() {
  if (saving.value || !pv.value?.ok) return
  saving.value = true
  let transfer = ''
  try {
    const started = await api<{ said: string; ok?: boolean; job_id?: string; ask?: string }>(
      `resources/folder/${props.orderId}/preview/save`, { method: 'POST', body: { layout: layoutPick.value } })
    if (started.ask === OUTSOURCE) {
      // 外协单还没确认过：先弹确认窗，确认了接着存
      saving.value = false
      const choice = pv.value?.outsource
      if (choice?.rows.length) confirmBox.value = { open: true, choice, back: false, thenSave: true }
      return
    }
    emit('said', started.said, started.ok === false)
    if (!started.job_id) {
      saving.value = false
      return
    }
    followJob<{ said: string; ok: boolean }>(started.job_id, {
      progress: (d) => {
        if (!d.verb) return
        if (!transfer) transfer = startTransfer()
        reportTransfer(transfer, Number(d.done) || 0, Number(d.total) || 0, String(d.label || ''), String(d.verb || ''))
      },
      done: (r) => {
        if (transfer) endTransfer(transfer)
        saving.value = false
        if (!r) return
        emit('said', r.said, !r.ok)
        if (r.ok) {
          auto = false          // 人刚存了眼前这一种：留在这一种上，不跳去刚存的那一份（下次进文件夹才先摆它）
          emit('saved')
        }
      },
      error: (message) => {
        if (transfer) endTransfer(transfer)
        saving.value = false
        emit('said', message, true)
      },
    })
  } catch (err) {
    if (transfer) endTransfer(transfer)
    saving.value = false
    emit('said', errorText(err), true)
  }
}
</script>

<template>
  <section class="doc-preview">
    <div class="bar">
      <a-select v-if="layoutOptions.length && !folded" :value="layoutPick || pv?.layout" class="layout"
                :options="layoutOptions" :aria-label="zh.name.previewLayout" :disabled="busy" @change="onLayout" />
      <a-checkbox v-if="pv?.ok && pv.auto_quote_usable && !folded" :checked="!!pv.auto_quote" :disabled="busy"
                  class="auto-quote" @change="(e: any) => onAutoQuote(!!e.target.checked)">{{ pv.auto_quote_label }}</a-checkbox>
      <div v-if="pv?.ok && pv.sheets.length > 1 && !folded" class="sheets" role="tablist">
        <button v-for="(s, i) in pv.sheets" :key="i" type="button" class="sheet-tab" :class="{ on: i === sheetIndex }"
                role="tab" :aria-selected="i === sheetIndex" @click="pickSheet(i)">{{ s.title }}</button>
      </div>
      <a-spin v-if="busy" size="small" class="spin" />
      <span class="note" data-kind="data">{{ pv ? (pv.ok ? pv.note : pv.said) : '' }}</span>
      <a-button v-if="pv?.layout === 'outsource' && pv.outsource?.rows.length && !folded" :disabled="busy"
                @click="adjust">{{ pv.adjust_label }}</a-button>
      <a-button v-if="pv?.ok && pv.stored && pv.file_id && !folded && isBuilt('excel') && can('orders.excel')"
                @click="editStored">{{ pv.edit_label }}</a-button>
      <a-button v-if="pv?.ok && pv.priced && !pv.stored && !folded" :disabled="saving" @click="save">{{ pv.save_label }}</a-button>
      <a-button class="fold-btn" @click="emit('fold', !folded)">
        {{ folded ? zh.name.previewFoldShow : zh.name.previewFoldHide }}
      </a-button>
    </div>
    <div v-if="sheet && !folded" ref="wrap" class="grid-wrap" tabindex="0" @keydown="onGridKey">
      <table class="grid" :class="{ all: allRows }">
        <tbody>
          <tr v-for="r in rowIndexes" :key="r" :style="rowStyle(r)">
            <template v-for="c in colIndexes" :key="c">
              <td v-if="!grid.covered.has(cellKey(r, c))" :data-cell="cellKey(r, c)"
                  :rowspan="grid.spans.get(cellKey(r, c))?.[0] || 1" :colspan="grid.spans.get(cellKey(r, c))?.[1] || 1"
                  :class="{ cur: cur.r === r && cur.c === c, editable: editable(cellOf(r, c)), blank: !!cellOf(r, c)?.blank }"
                  :style="cellStyle(r, c)" data-kind="data"
                  @mousedown="onCellDown(r, c)" @dblclick="startEdit(r, c)" @contextmenu="onCellMenu($event, r, c)">
                <div class="cell-box" :style="boxStyle(r, c)">{{ cellOf(r, c)?.t ?? '' }}</div>
                <template v-if="editing && editing.r === r && editing.c === c">
                  <select v-if="editing.cell.choices?.length" :ref="setEditInput" v-model="editing.text" class="cell-input"
                          @change="commitEdit" @keydown="onEditKey" @blur="commitEdit">
                    <option v-for="opt in editing.cell.choices" :key="opt" :value="opt">{{ opt }}</option>
                  </select>
                  <textarea v-else-if="editing.cell.multiline" :ref="setEditInput" v-model="editing.text"
                            class="cell-input multi" @keydown="onEditKey" @blur="commitEdit" />
                  <input v-else :ref="setEditInput" v-model="editing.text" class="cell-input" @keydown="onEditKey"
                         @blur="commitEdit">
                </template>
              </td>
            </template>
          </tr>
        </tbody>
      </table>
    </div>
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
    <OutsourceConfirmDialog :open="confirmBox.open" :choice="confirmBox.choice" :cancel-label="zh.name.cancel"
                            @done="onConfirmed" @close="onConfirmClosed" />
  </section>
</template>

<style scoped>
.doc-preview {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-height: 0;
  height: 100%;
}

.bar {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.layout {
  min-width: 200px;
}

/* 最右边的收 / 展键（2026-11-19）：描边主色，收着时也在 */
.fold-btn {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
}

.sheets {
  display: flex;
  gap: 2px;
}

.sheet-tab {
  border: 1px solid var(--border-ctrl);
  background: var(--bg-card);
  color: var(--text-secondary);
  border-radius: var(--radius-button);
  padding: 2px 10px;
  font: inherit;
  cursor: pointer;
}

.sheet-tab.on {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
}

.note {
  flex: 1;
  min-width: 0;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.grid-wrap {
  flex: 1;
  min-height: 0;
  overflow: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-card);
  outline: none;
}

.grid {
  border-collapse: collapse;
  color: var(--text-primary);
}

.grid td {
  position: relative;
  border: 1px solid var(--border-subtle);
  padding: 2px 4px;
  vertical-align: middle;
  white-space: pre-wrap;
  word-break: break-all;
}

.grid td.editable {
  cursor: cell;
}

.grid td.cur {
  outline: 2px solid var(--accent-primary);
  outline-offset: -2px;
}

/* 全选着：每一格上铺一层选中色（格子自己的底色是模板的，铺在上面、不换掉它） */
.grid.all td::after {
  content: '';
  position: absolute;
  inset: 0;
  background: var(--table-sel);
  opacity: 0.55;
  pointer-events: none;
}

.cell-box {
  max-width: 480px;
  overflow: hidden;
}

.cell-input {
  position: absolute;
  inset: 0;
  z-index: 2;
  width: 100%;
  min-width: 120px;
  box-sizing: border-box;
  border: 2px solid var(--accent-primary);
  background: var(--bg-input);
  color: var(--text-primary);
  font: inherit;
  padding: 2px 4px;
}

.cell-input.multi {
  bottom: auto;
  min-height: 140px;
  resize: vertical;
}
</style>
