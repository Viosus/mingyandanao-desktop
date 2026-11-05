<!-- Excel 编辑页（2026-10-26 网页版第 2 期），照电脑版 activity/excel_activity.py：打开一份库里的表 → 在格子里改 → 保存（服务器上自动备份、
     回传云端）。头一行：页名 · 文件名 · 分表 · 打开表格文件 · 下载 · 转成 xlsx（老 .xls 与网页伪装的假 xls 才有）· 保存（N 处改动）；
     底下一条状态（结果与原因，字全由服务端照电脑版给：bll/excel/page_text）；再下面是表格。
     - 打开：地址 #/excel?file_id=N（资源页、核对页带着来；可带 sheet= 与 cell=D5 或 row= col=，停在那一格）；
       本机的表（打开表格文件、拖进来、粘贴进来）先交进暂存、登记进库再按编号打开（#/excel?staged=<号> 也一样）；
     - 改格子：双击 / F2 / 回车 / 直接打字开始改，回车往下、Tab 往右、Esc 不改；Ctrl+V 从当前格往右往下粘一段表格文字（越界截掉）；
       Ctrl+C 复制当前格；只写人改过的那几格，数字按数字写、编号的前导零与公式照原样（服务端 num_or_text）；
     - 保存：这份表里有存不回去的东西先问「…存不进去，照样保存？」；别处在你打开之后存过就不写，问「仍然保存」，
       状态那一条摆「重新载入」；
     - 图片：格子里摆缩略图，双击那一格看原图；嵌入格的图那一格不能改；
     - 有没保存的改动时换分表、换文件、去别的页、关标签页之前都先问「不保存这 N 处改动就换走？」。
     「问 AI 改这份表」（第 4 期）：带文件编号的那一句只填进明言AI 的输入框，发不发由人（同电脑版）；「用电脑程序打开」在网页上是「下载」。
     2026-11-05 网页版对齐：
     - 表格右键（同电脑版 install_row_menu(kind="excel_row", label="表格行")）：复制「X」（指针下那一格）/ 复制整行 / 全选 / 问 AI
       （问句由服务端照电脑版 chat_text.default_question 拼：「选中的这 N 条表格行…」）；点一格选中它那一行，Shift 点一段、Ctrl 点加减，
       Ctrl+C 一行选中时复制当前格、几行选中时复制整行（同电脑版 copy_current）；
     - 资源页拖来的库里的文件（application/x-brain-files）也收：按编号打开第一份，几份一起来的说一句只开了一份（page_text.only_first）。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, type RouteLocationNormalized } from 'vue-router'
import { api, ApiError, errorText } from '../api'
import ConfirmBox from '../components/ConfirmBox.vue'
import StateLine from '../components/StateLine.vue'
import type { CellStyle, ExcelBook, ExcelGrid, ExcelMeta, ExcelSaved } from '../excelTypes'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { router } from '../router'
import { askAi } from '../chat/chatState'
import { isBuilt } from './registry'
import { can, session } from '../session'
import { filesIn, pickFiles, uploadFiles } from '../uploads'
import { LIBRARY_MIME, libraryFilesIn } from '../libraryClipboard'
import ContextMenu from '../components/ContextMenu.vue'
import { copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import type { MenuEntry } from '../types'

interface StateMsg {
  text: string
  tone: string
  busy?: boolean
  action?: string
  fn?: () => void
}

interface Ask {
  title: string
  body: string
  ok: string
  cancel?: string
  danger: boolean
  then: () => void
  no?: () => void
}

const route = useRoute()
const meta = ref<ExcelMeta | null>(null)
const names = computed(() => meta.value?.names ?? {})
const said = computed(() => meta.value?.said ?? {})
const pageTitle = computed(() => session.shell?.pages?.excel || meta.value?.title || '')

// ---- 这一份表
const fileId = ref<number | null>(null)
const sid = ref('')
const baseSha = ref('')
const name = ref('')
const sheets = ref<string[]>([])
const sheet = ref('')
const sheetPick = ref('')
const editable = ref(false)
const convertible = ref(false)
const lossy = ref<string[]>([])
const lossyBody = ref('')
const grid = ref<ExcelGrid | null>(null)

// ---- 改动与选中
const edits = ref<Map<string, string>>(new Map())
const cur = ref<{ r: number; c: number }>({ r: 0, c: 0 })
const editing = ref<{ r: number; c: number; text: string } | null>(null)
let editInput: HTMLInputElement | null = null
const wrap = ref<HTMLDivElement | null>(null)

const state = ref<StateMsg>({ text: '', tone: 'info' })
const busy = ref(false)
const ask = ref<Ask | null>(null)
const conflictOpen = ref(false)
const dragging = ref(false)
const preview = ref<{ title: string; url: string } | null>(null)
/** 选中的那几行（右键「复制整行」「问 AI」照它；点一格 = 那一行，Shift / Ctrl 点一段 / 加减；同电脑版 QTableWidget 的选中） */
const selRows = ref<Set<number>>(new Set())
let selAnchor = 0
const menu = ref<{ open: boolean; x: number; y: number; items: MenuEntry[]; on: (key: string) => void }>(
  { open: false, x: 0, y: 0, items: [], on: () => {} })
/** 打开之后接在结果后面那半句（几份一起拖来、只开了第一份：page_text.only_first） */
let openTail = ''
let job: JobHandle | null = null
let seq = 0

const dirtyCount = computed(() => edits.value.size)
const dirty = computed(() => dirtyCount.value > 0)
const saveLabel = computed(() => dirtyCount.value
  ? fill(said.value.save_label || '', { n: String(dirtyCount.value) })
  : (names.value.save || ''))
const loaded = computed(() => fileId.value !== null && !!sid.value)

function cellKey(r: number, c: number): string {
  return `${r},${c}`
}

function fill(tmpl: string, values: Record<string, string>): string {
  return Object.entries(values).reduce((s, [k, v]) => s.split(`{${k}}`).join(v), tmpl || '')
}

function say(text: string, tone = 'info', action = '', fn?: () => void) {
  state.value = { text, tone, action, fn }
}

/** 正在做到哪（中性进度，转圈） */
function working(text: string) {
  state.value = { text, tone: 'info', busy: true }
}

// ================================================================ 表格的样子（一张分表换一次）

const layout = computed(() => {
  const g = grid.value
  const covered = new Set<string>()
  const spans = new Map<string, [number, number]>()
  const styles = new Map<string, CellStyle>()
  const formulas = new Map<string, string>()
  const images = new Map<string, string>()
  const imageCells = new Set<string>()
  const widths = new Map<number, number>()
  const heights = new Map<number, number>()
  if (g) {
    for (const [r0, c0, rs, cs] of g.merges) {
      spans.set(cellKey(r0, c0), [rs, cs])
      for (let r = r0; r < r0 + rs; r++) {
        for (let c = c0; c < c0 + cs; c++) if (r !== r0 || c !== c0) covered.add(cellKey(r, c))
      }
    }
    for (const [r, c, st] of g.styles) styles.set(cellKey(r, c), st)
    for (const [r, c, text] of g.formulas) formulas.set(cellKey(r, c), text)
    for (const [r, c] of g.image_cells) imageCells.add(cellKey(r, c))
    for (const [c, w] of g.col_widths) widths.set(c, w)
    for (const [r, h] of g.row_heights) heights.set(r, h)
    const minPx = meta.value?.image_row_min_px ?? 72
    for (const img of g.images) {
      images.set(cellKey(img.row, img.col), img.ref)
      if ((heights.get(img.row) ?? 0) < minPx) heights.set(img.row, minPx)
    }
  }
  return { covered, spans, styles, formulas, images, imageCells, widths, heights }
})

const rowIndexes = computed(() => Array.from({ length: grid.value?.n_rows ?? 0 }, (_v, i) => i))
const colIndexes = computed(() => Array.from({ length: grid.value?.n_cols ?? 0 }, (_v, i) => i))
const plain = computed(() => !grid.value || grid.value.styles.length === 0)

function original(r: number, c: number): string {
  return grid.value?.rows[r]?.[c] ?? ''
}

function shown(r: number, c: number): string {
  const k = cellKey(r, c)
  return edits.value.has(k) ? (edits.value.get(k) as string) : original(r, c)
}

function canEdit(r: number, c: number): boolean {
  return editable.value && !layout.value.imageCells.has(cellKey(r, c))
}

function cellStyle(r: number, c: number): Record<string, string> {
  const st = layout.value.styles.get(cellKey(r, c))
  const out: Record<string, string> = {}
  if (!st) return out
  if (st.bg) out.background = st.bg
  if (st.fg) out.color = st.fg
  if (st.bold) out.fontWeight = '700'
  if (st.italic) out.fontStyle = 'italic'
  if (st.size) out.fontSize = `${st.size}pt`
  if (st.align) out.textAlign = st.align
  if (st.wrap) out.whiteSpace = 'pre-wrap'
  return out
}

/** 格子里那一层的宽：这一列（合并格是盖住的那几列）在 Excel 里都设了列宽就照它（电脑版 column_px），否则跟着字走 */
function boxStyle(r: number, c: number): Record<string, string> {
  const span = layout.value.spans.get(cellKey(r, c))
  const cols = span ? span[1] : 1
  let total = 0
  for (let i = c; i < c + cols; i++) {
    const w = layout.value.widths.get(i)
    if (!w) return {}
    total += w
  }
  return { width: `${total}px`, maxWidth: 'none' }
}

function rowStyle(r: number): Record<string, string> {
  const h = layout.value.heights.get(r)
  return h ? { height: `${h}px` } : {}
}

function thumbUrl(r: number, c: number): string {
  const ref = layout.value.images.get(cellKey(r, c)) || ''
  return `api/excel/${encodeURIComponent(sid.value)}/thumb?sheet=${encodeURIComponent(sheet.value)}`
    + `&ref=${encodeURIComponent(ref)}`
}

/** 合并区盖住的那一格 → 合并区左上那一格 */
function anchorOf(r: number, c: number): { r: number; c: number } {
  if (!layout.value.covered.has(cellKey(r, c))) return { r, c }
  for (const [k, [rs, cs]] of layout.value.spans) {
    const [r0, c0] = k.split(',').map(Number)
    if (r >= r0 && r < r0 + rs && c >= c0 && c < c0 + cs) return { r: r0, c: c0 }
  }
  return { r, c }
}

// ================================================================ 后台任务

function runJob<T>(path: string, body: Record<string, unknown>): Promise<T> {
  job?.close()
  return api<{ job: string }>(path, { method: 'POST', body }).then(({ job: id }) => new Promise<T>((resolve, reject) => {
    job = followJob<T>(id, {
      done: (result) => { job = null; resolve(result) },
      error: (message) => { job = null; reject(new ApiError(0, message || zh.result.unreachable)) },
    })
  }))
}

async function loadMeta() {
  if (meta.value) return
  try {
    meta.value = await api<ExcelMeta>('excel/meta')
  } catch (err) {
    say(errorText(err), 'error')
  }
}

/** 一份表交回来了（打开 / 导入 / 转成 xlsx / 别处改过之后重摆）：整份换上 */
function applyBook(book: ExcelBook) {
  edits.value = new Map()
  editing.value = null
  if (book.file_id !== undefined && book.sid) {
    fileId.value = book.file_id
    sid.value = book.sid
    baseSha.value = book.base_sha || ''
    name.value = book.name || ''
    sheets.value = book.sheets || []
    editable.value = !!book.editable
    convertible.value = !!book.convertible
    lossy.value = book.lossy || []
    lossyBody.value = book.lossy_body || ''
  }
  grid.value = book.grid ?? null
  sheet.value = book.sheet || ''
  sheetPick.value = sheet.value
  const f = book.grid?.focus
  cur.value = f ? { r: f.row, c: f.col } : { r: 0, c: 0 }
  selRows.value = new Set([cur.value.r])
  selAnchor = cur.value.r
  say(book.said || '', book.ok ? 'info' : 'warn')
  if (f) void nextTick(() => scrollToCell(f.row, f.col))
  // 键盘直接落在表格上（光标没停在别的输入框里时）
  void nextTick(() => { if (document.activeElement === document.body) wrap.value?.focus({ preventScroll: true }) })
}

function routeFileId(q: RouteLocationNormalized['query']): number | null {
  const n = Number(q.file_id)
  return Number.isInteger(n) && n > 0 ? n : null
}

function text(v: unknown): string {
  return typeof v === 'string' ? v : ''
}

async function openFile(fid: number, opts: { sheet?: string; cell?: string; row?: number; col?: number } = {}) {
  const mine = ++seq
  busy.value = true
  working(zh.result.excelOpening)
  try {
    const book = await runJob<ExcelBook>('excel/open', {
      file_id: fid, sheet: opts.sheet || '', cell: opts.cell || '', row: opts.row || 0, col: opts.col || 0,
    })
    if (mine !== seq) return
    if (!book.ok && book.file_id === undefined) {
      clearBook(fid)
      say(book.said, 'warn')
      return
    }
    applyBook(book)
  } catch (err) {
    if (mine === seq) say(errorText(err), 'error', zh.name.retry, () => void openFile(fid, opts))
  } finally {
    if (mine === seq) busy.value = false
  }
}

function clearBook(fid: number | null) {
  fileId.value = fid
  sid.value = ''
  baseSha.value = ''
  name.value = ''
  sheets.value = []
  sheet.value = ''
  sheetPick.value = ''
  editable.value = false
  convertible.value = false
  lossy.value = []
  lossyBody.value = ''
  grid.value = null
  edits.value = new Map()
  editing.value = null
}

/** 浏览器交上来的一份（暂存的号）：登记进库再打开；成了把地址换成 file_id（返回不会再导一遍） */
async function importToken(token: string, sheetName = '') {
  const mine = ++seq
  busy.value = true
  working(zh.result.excelImporting)
  try {
    const book = await runJob<ExcelBook>('excel/import', { token, sheet: sheetName })
    if (mine !== seq) return
    if (!book.ok && book.file_id === undefined) {
      say(book.said, 'warn')
      return
    }
    applyBook(book)
    if (book.file_id) void router.replace({ name: 'excel', query: { file_id: String(book.file_id) } })
  } catch (err) {
    if (mine === seq) say(errorText(err), 'error')
  } finally {
    if (mine === seq) busy.value = false
  }
}

async function openLocal(files: File[]) {
  const file = files[0]
  if (!file || busy.value) return
  if (!(await confirmDiscard())) return
  try {
    const [staged] = await uploadFiles([file])
    await importToken(staged.token)
  } catch (err) {
    say(errorText(err), 'error')
  }
}

/** 资源页复制来的一份库里的文件（2026-11-05）：按编号打开（地址换成 file_id，同资源页带着来；没存的改动由换地址那一道问） */
function openLibrary(fid: number) {
  if (busy.value) return
  void router.replace({ name: 'excel', query: { file_id: String(fid) } })
}

function takeTail(): string {
  const tail = openTail
  openTail = ''
  return tail
}

/** 打开之后把那半句（只开了第一份）接在结果后面 */
function sayTail(tail: string) {
  if (tail) state.value = { ...state.value, text: `${state.value.text}${tail}` }
}

/** 资源页拖来 / 复制来的库里的文件（同电脑版 on_library_files_dropped）：几份一起来只开第一份、其余说一句；
 *  没带编号的不收（回不了库，不猜） */
function openLibraryRows(rows: { id: number; name: string }[]) {
  if (!rows.length) {
    say(said.value.no_library_id || '', 'warn')
    return
  }
  const rest = rows.length - 1
  openTail = rest > 0 ? fill(said.value.only_first || '', { n: String(rest) }) : ''
  openLibrary(rows[0].id)
}

async function pick() {
  const files = await pickFiles({ multiple: false, accept: meta.value?.accept || '' })
  await openLocal(files)
}

async function loadSheet(want: string, after = '') {
  if (fileId.value === null) return
  const mine = ++seq
  busy.value = true
  working(zh.result.excelReading(want))
  try {
    const got = await runJob<ExcelBook>('excel/sheet', { file_id: fileId.value, sid: sid.value, sheet: want })
    if (mine !== seq) return
    if (got.reopened) {
      applyBook(got)
    } else if (got.ok) {
      edits.value = new Map()
      editing.value = null
      sid.value = got.sid || sid.value
      baseSha.value = got.base_sha || baseSha.value
      grid.value = got.grid ?? null
      sheet.value = got.sheet || want
      sheetPick.value = sheet.value
      cur.value = { r: 0, c: 0 }
      say(got.said)
    } else {
      sheetPick.value = sheet.value
      say(got.said, 'warn')
    }
    if (after) say(after)
  } catch (err) {
    if (mine === seq) {
      sheetPick.value = sheet.value
      say(errorText(err), 'error')
    }
  } finally {
    if (mine === seq) busy.value = false
  }
}

async function onSheetChange(want: string) {
  if (want === sheet.value) return
  if (!(await confirmDiscard())) {
    sheetPick.value = sheet.value                 // 取消：放回正摆着的那张（不然改动会写进新选中的那张，电脑版 2026-10-12 (b)）
    return
  }
  await loadSheet(want)
}

// ================================================================ 保存

async function save() {
  commitEdit()                                     // 正改着的那一格先算进去
  if (!dirty.value || busy.value || !editable.value) return
  if (lossy.value.length && !(await askOnce(names.value.lossy_title || '', lossyBody.value,
    names.value.lossy_ok || '', true))) return
  await doSave(lossy.value.length > 0, false)
}

async function doSave(confirmLossy: boolean, force: boolean) {
  if (fileId.value === null) return
  const cells = [...edits.value.entries()].map(([k, value]) => {
    const [r, c] = k.split(',').map(Number)
    return { row: r + 1, col: c + 1, text: value }
  })
  const mine = ++seq
  busy.value = true
  working(zh.result.excelSaving)
  try {
    const res = await runJob<ExcelSaved>('excel/save', {
      file_id: fileId.value, sid: sid.value, base_sha: baseSha.value, sheet: sheet.value, cells,
      confirm_lossy: confirmLossy, force,
    })
    if (mine !== seq) return
    if (res.conflict) {
      say(res.said, 'warn', names.value.reload || '', () => void reload())
      conflictOpen.value = true
      return
    }
    if (res.sid) sid.value = res.sid
    if (!res.ok) {
      say(res.said, 'warn')
      return
    }
    baseSha.value = res.base_sha || baseSha.value
    if (res.reload) {
      await loadSheet(sheet.value, res.said)
      return
    }
    const g = grid.value
    if (g) {
      for (const [k, value] of edits.value) {
        const [r, c] = k.split(',').map(Number)
        if (g.rows[r]) g.rows[r][c] = value
      }
    }
    edits.value = new Map()
    say(res.said)
  } catch (err) {
    if (mine === seq) say(errorText(err), 'error')
  } finally {
    if (mine === seq) busy.value = false
  }
}

function resolveConflict(overwrite: boolean) {
  conflictOpen.value = false
  if (overwrite) void doSave(lossy.value.length > 0, true)
}

async function reload() {
  if (fileId.value === null) return
  edits.value = new Map()
  editing.value = null
  await openFile(fileId.value, { sheet: sheet.value })
}

async function convert() {
  if (fileId.value === null || busy.value) return
  if (!(await confirmDiscard())) return
  const mine = ++seq
  busy.value = true
  working(zh.result.excelConverting)
  try {
    const book = await runJob<ExcelBook>('excel/convert', { file_id: fileId.value, sid: sid.value })
    if (mine !== seq) return
    if (!book.ok && book.file_id === undefined) {
      say(book.said, 'warn')
      return
    }
    applyBook(book)
    if (book.file_id) void router.replace({ name: 'excel', query: { file_id: String(book.file_id) } })
  } catch (err) {
    if (mine === seq) say(errorText(err), 'error')
  } finally {
    if (mine === seq) busy.value = false
  }
}

async function download() {
  if (!sid.value) return
  try {
    const resp = await fetch(`api/excel/${encodeURIComponent(sid.value)}/download`, { credentials: 'same-origin' })
    if (!resp.ok) throw new ApiError(resp.status, await detailOf(resp))
    const url = URL.createObjectURL(await resp.blob())
    const a = document.createElement('a')
    a.href = url
    a.download = name.value || 'excel'
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
  } catch (err) {
    say(errorText(err), 'error')
  }
}

async function detailOf(resp: Response): Promise<string> {
  try {
    const data = await resp.json()
    if (data && typeof data.detail === 'string') return data.detail
  } catch {
    // 不是 JSON：用通用那句
  }
  return zh.result.serverError(resp.status)
}

// ================================================================ 问一句

function askOnce(title: string, body: string, ok: string, danger: boolean): Promise<boolean> {
  return new Promise((resolve) => {
    ask.value = { title, body, ok, danger, then: () => resolve(true), no: () => resolve(false) }
  })
}

function runAsk() {
  const a = ask.value
  ask.value = null
  a?.then()
}

function cancelAsk() {
  const a = ask.value
  ask.value = null
  a?.no?.()
}

/** 有没保存的改动时先问一句（不保存，继续 / 取消）；没有改动直接放行 */
function confirmDiscard(): Promise<boolean> {
  commitEdit()
  if (!dirty.value) return Promise.resolve(true)
  return askOnce(names.value.discard_title || '', fill(said.value.discard_body || '', { n: String(dirtyCount.value) }),
    names.value.discard_ok || '', true)
}

// ================================================================ 改格子

function select(r: number, c: number) {
  const a = anchorOf(r, c)
  cur.value = a
}

function setEditInput(el: unknown) {
  editInput = el instanceof HTMLInputElement ? el : null
}

function onCellDown(r: number, c: number, ev: MouseEvent | null = null) {
  if (editing.value && editing.value.r === r && editing.value.c === c) return   // 在正改着的那一格里点：挪光标
  if (editing.value) commitEdit()
  select(r, c)
  pickRow(cur.value.r, ev)
  wrap.value?.focus({ preventScroll: true })
}

function onCellDblclick(r: number, c: number) {
  if (layout.value.images.has(cellKey(r, c))) {
    void openImage(r, c)
    return
  }
  startEdit(r, c, null)
}

function startEdit(r: number, c: number, initial: string | null) {
  if (!canEdit(r, c) || busy.value) return
  editing.value = { r, c, text: initial === null ? shown(r, c) : initial }
  void nextTick(() => {
    editInput?.focus()
    if (initial === null) editInput?.select()
  })
}

function setCell(r: number, c: number, value: string) {
  const next = new Map(edits.value)
  if (value === original(r, c)) next.delete(cellKey(r, c))
  else next.set(cellKey(r, c), value)
  edits.value = next
}

function commitEdit() {
  const e = editing.value
  if (!e) return
  editing.value = null
  setCell(e.r, e.c, e.text)
}

function cancelEdit() {
  editing.value = null
  void nextTick(() => wrap.value?.focus({ preventScroll: true }))
}

function move(dr: number, dc: number) {
  const g = grid.value
  if (!g) return
  let { r, c } = cur.value
  const span = layout.value.spans.get(cellKey(r, c))
  if (dr > 0 && span) r += span[0] - 1
  if (dc > 0 && span) c += span[1] - 1
  r = Math.max(0, Math.min(g.n_rows - 1, r + dr))
  c = Math.max(0, Math.min(g.n_cols - 1, c + dc))
  cur.value = anchorOf(r, c)
  selRows.value = new Set([cur.value.r])
  selAnchor = cur.value.r
  scrollToCell(cur.value.r, cur.value.c)
}

function onEditKey(ev: KeyboardEvent) {
  // 改格子的键只在这一格里算：不往上冒到表格（不然回车改完这一格，表格又把下一格打开来改）
  if (ev.key === 'Enter' || ev.key === 'Tab' || ev.key === 'Escape') ev.stopPropagation()
  if (ev.key === 'Enter') {
    ev.preventDefault()
    commitEdit()
    move(1, 0)
    wrap.value?.focus({ preventScroll: true })
  } else if (ev.key === 'Tab') {
    ev.preventDefault()
    commitEdit()
    move(0, ev.shiftKey ? -1 : 1)
    wrap.value?.focus({ preventScroll: true })
  } else if (ev.key === 'Escape') {
    ev.preventDefault()
    cancelEdit()
  }
}

function onGridKey(ev: KeyboardEvent) {
  if (editing.value || !grid.value || ev.target !== wrap.value) return
  const { r, c } = cur.value
  const arrows: Record<string, [number, number]> = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }
  if (arrows[ev.key]) {
    ev.preventDefault()
    move(...arrows[ev.key])
  } else if (ev.key === 'Tab') {
    ev.preventDefault()
    move(0, ev.shiftKey ? -1 : 1)
  } else if (ev.key === 'Enter' || ev.key === 'F2') {
    ev.preventDefault()
    if (ev.key === 'Enter' && layout.value.images.has(cellKey(r, c)) && !canEdit(r, c)) void openImage(r, c)
    else startEdit(r, c, null)
  } else if (ev.key === 'Delete' || ev.key === 'Backspace') {
    ev.preventDefault()
    startEdit(r, c, '')
  } else if (ev.key === 'Process') {
    startEdit(r, c, '')                         // 输入法：先开一个空的格子给它写
  } else if (ev.key.length === 1 && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
    ev.preventDefault()
    startEdit(r, c, ev.key)
  }
}

/** Ctrl+C：一行选中时复制当前格，几行选中时复制整行（每行一行、格间制表符；同电脑版 table_menu.copy_current） */
function onCopy(ev: ClipboardEvent) {
  if (editing.value || !grid.value || !ev.clipboardData) return
  ev.preventDefault()
  const rows = selectedRows()
  ev.clipboardData.setData('text/plain', rows.length > 1 ? rowsText(rows) : shown(cur.value.r, cur.value.c))
}

// ================================================================ 选中的行与右键（同电脑版 install_row_menu(kind="excel_row")）

function selectedRows(): number[] {
  return [...selRows.value].sort((a, b) => a - b)
}

function rowText(r: number): string {
  return colIndexes.value.map((c) => shown(r, c)).join('\t')
}

function rowsText(rows: number[]): string {
  return rows.map(rowText).join('\n')
}

/** 点一格时那几行怎么变：Shift 一段、Ctrl 加减，否则只这一行；右键点在已选中的行上不动（菜单照这几行） */
function pickRow(r: number, ev: MouseEvent | null) {
  if (ev && ev.button === 2 && selRows.value.has(r)) return
  if (ev?.shiftKey) {
    const lo = Math.min(selAnchor, r)
    const hi = Math.max(selAnchor, r)
    selRows.value = new Set(Array.from({ length: hi - lo + 1 }, (_v, i) => lo + i))
    return
  }
  if (ev && (ev.ctrlKey || ev.metaKey) && ev.button !== 2) {
    const next = new Set(selRows.value)
    if (next.has(r)) next.delete(r)
    else next.add(r)
    selRows.value = next
    selAnchor = r
    return
  }
  selRows.value = new Set([r])
  selAnchor = r
}

function selectAllRows() {
  const n = grid.value?.n_rows ?? 0
  selRows.value = new Set(Array.from({ length: n }, (_v, i) => i))
}

function askable(): boolean {
  return isBuilt('chat') && can('chat')
}

function onCellMenu(ev: MouseEvent, r: number, c: number) {
  if (!grid.value) return
  const a = anchorOf(r, c)
  const cell = shown(a.r, a.c)
  const rows = selectedRows()
  const [copyLabel, copyWhat] = copyLabels(rows.length, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !rows.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !(grid.value.n_rows > 0) },
  ]
  if (askable()) items.push({ key: 'sep2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !rows.length })
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    if (key === 'copycell') void copyCell(cell).then((t) => say(t))
    else if (key === 'copy') void copyText(rowsText(rows), copyWhat).then((t) => say(t))
    else if (key === 'all') selectAllRows()
    else if (key === 'ask') void askAi({ kind: 'table', table: 'excel_row', rows: rows.map(() => ({})) })
  } }
}

function typingInto(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el || typeof el.closest !== 'function') return false
  return !!el.closest('input, textarea, select, [contenteditable="true"]')
}

/** 粘贴（整页都接，同电脑版的 Ctrl+V）：光标在输入框里就交给输入框（粘的是字）；剪贴板上有文件就打开它
 *  （同拖进这一页，电脑版 paste_files；截图不算，这一页收不了截图）；否则是一段表格文字，从当前格往右往下写。 */
function onPaste(ev: ClipboardEvent) {
  if (ev.defaultPrevented || typingInto(ev.target) || ask.value || conflictOpen.value || preview.value) return
  const lib = libraryFilesIn(ev.clipboardData)
  if (lib.length) {
    ev.preventDefault()
    openLibraryRows(lib)
    return
  }
  const { files, pastedImage } = filesIn(ev.clipboardData, { paste: true })
  if (pastedImage) return
  if (files.length) {
    ev.preventDefault()
    void openLocal(files)
    return
  }
  if (!grid.value) return
  ev.preventDefault()
  pasteText(ev.clipboardData?.getData('text/plain') || '')
}

/** 一段制表符 / 换行分隔的文字从当前格开始写进表格（越界的截掉），同电脑版 `_paste_text` */
function pasteText(raw: string) {
  if (!loaded.value || !grid.value) {
    say(said.value.not_open || '')
    return
  }
  if (!editable.value) {
    say(said.value.paste_readonly || '')
    return
  }
  const lines = raw.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n')
  while (lines.length && lines[lines.length - 1] === '') lines.pop()
  if (!lines.length) {
    say(said.value.paste_empty || '')
    return
  }
  const { r: r0, c: c0 } = cur.value
  const g = grid.value
  let rowsDone = 0
  let colsDone = 0
  const next = new Map(edits.value)
  lines.forEach((line, i) => {
    const r = r0 + i
    if (r >= g.n_rows) return
    let wrote = 0
    line.split('\t').forEach((value, j) => {
      const c = c0 + j
      if (c >= g.n_cols || !canEdit(r, c)) return
      if (value === original(r, c)) next.delete(cellKey(r, c))
      else next.set(cellKey(r, c), value)
      wrote++
    })
    rowsDone++
    colsDone = Math.max(colsDone, wrote)
  })
  edits.value = next
  say(fill(said.value.pasted || '', { rows: String(rowsDone), cols: String(colsDone) }))
}

function scrollToCell(r: number, c: number) {
  void nextTick(() => {
    const el = wrap.value?.querySelector<HTMLElement>(`td[data-cell="${r},${c}"]`)
    el?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  })
}

// ================================================================ 图片

async function openImage(r: number, c: number) {
  const ref = layout.value.images.get(cellKey(r, c))
  if (!ref || !sid.value) return
  try {
    const resp = await fetch(`api/excel/${encodeURIComponent(sid.value)}/image?sheet=${encodeURIComponent(sheet.value)}`
      + `&ref=${encodeURIComponent(ref)}`, { credentials: 'same-origin' })
    if (!resp.ok) throw new ApiError(resp.status, await detailOf(resp))
    const url = URL.createObjectURL(await resp.blob())
    closePreview()
    const cell = `${grid.value?.columns[c] ?? ''}${r + 1}`
    preview.value = { title: fill(said.value.preview_title || '', { name: name.value, sheet: sheet.value, cell }), url }
  } catch (err) {
    say(err instanceof ApiError && err.message ? err.message : (said.value.image_unreadable || errorText(err)), 'warn')
  }
}

function closePreview() {
  if (preview.value) URL.revokeObjectURL(preview.value.url)
  preview.value = null
}

// ================================================================ 拖进来

function onDragOver(ev: DragEvent) {
  const types = Array.from(ev.dataTransfer?.types || [])
  if (!types.includes('Files') && !types.includes(LIBRARY_MIME)) return
  ev.preventDefault()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
  dragging.value = true
}

function onDragLeave(ev: DragEvent) {
  const to = ev.relatedTarget as Node | null
  if (!to || !(ev.currentTarget as HTMLElement).contains(to)) dragging.value = false
}

function onDrop(ev: DragEvent) {
  dragging.value = false
  // 资源页拖来的库里的文件：按编号打开（同电脑版 on_library_files_dropped）
  if (Array.from(ev.dataTransfer?.types || []).includes(LIBRARY_MIME)) {
    ev.preventDefault()
    openLibraryRows(libraryFilesIn(ev.dataTransfer))
    return
  }
  const { files } = filesIn(ev.dataTransfer)
  if (!files.length) return
  ev.preventDefault()
  void openLocal(files)
}

// ================================================================ 地址与离开

async function applyRoute() {
  await loadMeta()
  // 拖进来 / 粘进来几份、只开第一份时那半句（openLibraryRows 记下的）：这一趟打开了才接上，没打开就作废
  const tail = takeTail()
  const q = route.query
  const staged = text(q.staged)
  if (staged) {
    await importToken(staged, text(q.sheet))
    return
  }
  const fid = routeFileId(q)
  if (fid === null) return
  const wantSheet = text(q.sheet)
  const cell = text(q.cell)
  const row = Number(q.row) || 0
  const col = Number(q.col) || 0
  if (fid === fileId.value && loaded.value && !wantSheet && !cell && !row) return
  await openFile(fid, { sheet: wantSheet, cell, row, col })
  if (fid === fileId.value && loaded.value) sayTail(tail)
}

onBeforeRouteUpdate((to) => {
  const fid = routeFileId(to.query)
  const same = fid === null || fid === fileId.value     // 没点名哪一份（Ctrl+K 打开这一页）：眼前这一份照旧摆着
  if (same && !text(to.query.staged) && !text(to.query.sheet) && !text(to.query.cell) && !Number(to.query.row)) return true
  return confirmDiscard()
})
onBeforeRouteLeave(() => confirmDiscard())

function beforeUnload(ev: BeforeUnloadEvent) {
  if (dirty.value || editing.value || busy.value) {
    ev.preventDefault()
    ev.returnValue = ''
  }
}

watch(() => route.fullPath, () => { if (route.name === 'excel') void applyRoute() })
onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload)
  document.addEventListener('paste', onPaste)
  void applyRoute()
})
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', beforeUnload)
  document.removeEventListener('paste', onPaste)
  job?.close()
  seq++
  closePreview()
})
</script>

<template>
  <div class="excel" :class="{ dragging }" @dragover="onDragOver" @dragleave="onDragLeave" @drop="onDrop">
    <header class="head">
      <h1 class="title">{{ pageTitle }}</h1>
      <span v-if="name" class="file-name" data-kind="data" :title="name">{{ name }}</span>
      <span class="gap" />
      <a-button type="primary" :disabled="busy || !meta" @click="pick">{{ names.open }}</a-button>
      <a-button :disabled="busy || !sid" @click="download">{{ zh.name.download }}</a-button>
      <a-button v-if="isBuilt('chat') && names.ask_ai" :disabled="!name" @click="askAi({ kind: 'excel', file_id: fileId, name })">
        {{ names.ask_ai }}</a-button>
      <a-select v-if="sheets.length" v-model:value="sheetPick" class="sheet-pick" :aria-label="zh.name.sheet"
                :disabled="busy" :options="sheets.map((s) => ({ value: s, label: s }))"
                @change="(v: unknown) => onSheetChange(String(v))" />
      <a-button v-if="convertible" :disabled="busy" @click="convert">{{ names.convert }}</a-button>
      <a-button :disabled="busy || !editable || (!dirty && !editing)" @click="save">{{ saveLabel }}</a-button>
    </header>
    <StateLine :text="state.text" :tone="state.tone" :busy="state.busy" :action="state.action"
               @action="state.fn?.()" />
    <div v-if="grid" ref="wrap" class="grid-wrap" tabindex="0" @keydown="onGridKey" @copy="onCopy">
      <table class="grid" :class="{ plain }">
        <thead>
          <tr>
            <th class="corner" />
            <th v-for="c in colIndexes" :key="c" class="col-head" :class="{ on: cur.c === c }">{{ grid.columns[c] }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rowIndexes" :key="r" :style="rowStyle(r)">
            <th class="row-head" :class="{ on: cur.r === r || (selRows.size > 1 && selRows.has(r)) }">{{ r + 1 }}</th>
            <template v-for="c in colIndexes" :key="c">
              <td v-if="!layout.covered.has(cellKey(r, c))"
                  :data-cell="cellKey(r, c)"
                  :rowspan="layout.spans.get(cellKey(r, c))?.[0] || 1"
                  :colspan="layout.spans.get(cellKey(r, c))?.[1] || 1"
                  :class="{ cur: cur.r === r && cur.c === c, sel: selRows.size > 1 && selRows.has(r) }"
                  :style="cellStyle(r, c)"
                  :title="layout.formulas.get(cellKey(r, c)) || undefined"
                  data-kind="data"
                  @mousedown="(ev: MouseEvent) => onCellDown(r, c, ev)" @dblclick="onCellDblclick(r, c)"
                  @contextmenu.prevent="(ev: MouseEvent) => onCellMenu(ev, r, c)">
                <div class="cell-box" :style="boxStyle(r, c)">
                  <img v-if="layout.images.has(cellKey(r, c))" class="thumb" :src="thumbUrl(r, c)" alt="" draggable="false">
                  <span class="cell-text">{{ shown(r, c) }}</span>
                </div>
                <input v-if="editing && editing.r === r && editing.c === c" :ref="setEditInput" v-model="editing.text"
                       class="cell-input" @keydown="onEditKey" @blur="commitEdit">
              </td>
            </template>
          </tr>
        </tbody>
      </table>
    </div>
    <ConfirmBox :open="!!ask" :title="ask?.title || ''" :body="ask?.body || ''" :ok="ask?.ok || ''"
                :cancel="ask?.cancel || names.cancel || ''" :danger="ask?.danger" @ok="runAsk" @cancel="cancelAsk" />
    <ConfirmBox :open="conflictOpen" :title="names.conflict_title || ''"
                :body="fill(said.conflict_body || '', { n: String(dirtyCount) })"
                :ok="names.conflict_ok || ''" :cancel="names.cancel || ''"
                @ok="resolveConflict(true)" @cancel="resolveConflict(false)" />
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
    <a-modal :open="!!preview" :title="preview?.title" width="80vw" :footer="null" centered destroy-on-close
             @cancel="closePreview">
      <div class="preview-body">
        <img v-if="preview" class="preview-img" :src="preview.url" alt="">
      </div>
    </a-modal>
  </div>
</template>

<style scoped>
.excel {
  height: 100%;
  box-sizing: border-box;
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  outline: 2px solid transparent;
  outline-offset: -2px;
}

.excel.dragging {
  outline-color: var(--accent-primary);
}

.head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
  flex: none;
}

.file-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-secondary);
}

.gap {
  flex: 1;
}

.sheet-pick {
  min-width: 140px;
}

.grid-wrap {
  flex: 1;
  min-height: 0;
  overflow: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-panel);
  background: var(--table-row);
  outline: none;
}

.grid {
  border-collapse: separate;
  border-spacing: 0;
  table-layout: auto;
}

.grid th,
.grid td {
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  padding: 2px 6px;
  height: 26px;
  box-sizing: border-box;
}

.grid thead th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: var(--table-header);
  color: var(--text-secondary);
  font-weight: 600;
  text-align: center;
  white-space: nowrap;
  min-width: 64px;
}

.grid .corner {
  left: 0;
  z-index: 3;
  min-width: 44px;
}

.grid .row-head {
  position: sticky;
  left: 0;
  z-index: 1;
  background: var(--table-header);
  color: var(--text-secondary);
  font-weight: 600;
  text-align: center;
  min-width: 44px;
}

.grid .on {
  color: var(--accent-primary);
}

.grid td {
  position: relative;
  min-width: 64px;
  white-space: nowrap;
  vertical-align: middle;
  user-select: none;
  cursor: cell;
}

.cell-box {
  max-width: 480px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: inherit;
}

.grid.plain tbody tr:nth-child(even) td {
  background: var(--table-rowAlt);
}

.grid td.cur {
  box-shadow: inset 0 0 0 2px var(--accent-primary);
}

/* 选中了几行（右键「复制整行」「问 AI」照这几行）：铺选中色，样式里自己带了底色的格子照旧 */
.grid td.sel,
.grid.plain tbody tr:nth-child(even) td.sel {
  background-color: var(--table-sel);
}

.cell-input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  box-sizing: border-box;
  border: 2px solid var(--accent-primary);
  padding: 0 4px;
  font: inherit;
  color: var(--text-primary);
  background: var(--bg-input);
  outline: none;
}

.thumb {
  display: block;
  max-width: 100%;
  max-height: 64px;
  margin: 0 auto;
  object-fit: contain;
}

.preview-body {
  display: grid;
  place-items: center;
  max-height: 80vh;
  overflow: auto;
}

.preview-img {
  max-width: 100%;
  max-height: 78vh;
  object-fit: contain;
}
</style>
