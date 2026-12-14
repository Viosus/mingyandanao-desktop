<!-- 核对页（2026-10-26 网页版第 3 期），照电脑版 activity/check_activity.py：
     - 一排核对框（核对框 1 · 范本 / 核对框 2 · 被查 / 第三个起「也参与」），放进文件就按框核对（去抖：模型用得上 1500 毫秒、用不上 250，
       服务端照 availability.llm_available 给）；跑着的那一趟看的已经不是框里现在这几份时作废、按现在框里的再对一遍；
     - 框：点它是框的菜单（从这一单的文件里选（含云端）/ 从电脑上选文件… / 整个文件夹都放进来… / 清空这个框 / 去掉这个框）；
       拖进来、Ctrl+V 收文件（指针停在哪个框上就是哪个，否则第一个空着的框，都有文件了放进最后一个）；
       一份一份传（2026-11-09）：传不上的点名说原因、不拦别的；文件夹（拖进来的、「整个文件夹都放进来…」）里名字对得上
       服务端扫文件夹跳过的那几个模式（CAD 的 .bak 自动备份、锁文件）与超过上传上限的先不传，传成的交给 check/folder 挑；
       每一份一行：名字、读出了什么 / 为什么没读（数据）、工作簿多于一张表时勾哪几张、拿掉它的叉；
       那一行右键 下载（= 电脑版「另存为…」）/ 拿掉；按住拖到另一个框是移、拖到屏顶屏底「丢掉」是拿掉、拖出浏览器是下载（2026-11-05）；
       框里的几行能多选（2026-11-28，照资源管理器，composables/fileSelection）：单击只选中、Ctrl / Shift 点加选、点框的标题或空白处清掉选中
       并弹框的菜单，框有焦点时 Ctrl+A 全选、Delete 拿掉选中的、Esc 清掉；右键与拖动打在选中的那几行上（几行一起拿、一起挪只重核一次）；
     - 右上角：此刻按哪一级筛着 + 看全部、这一次是谁跑的（悬停：用的是哪几份）、「更多」（导入文件到这一单… / 刷新库里的核对结果 /
       看已忽略的发现）、增加核对框；
     - 「核对要求」那一格（2026-11-04）：打一句、回车或离开这一格就按它重核；每份读得出东西的文件名下面一格「核对项」，点开勾要核的那几行、
       那几样（服务端 check/run 交回的 catalogs）；判据都在 bll/check/focus（电脑版同一份）；
     - 复制核对报告、按哪一列对（只有通用表格比对才摆）。分区三颗 2026-11-04 撤了（同电脑版：报告先摆问题、其余收成三行）；
     - 报告一列：每一行是 report_text 排好的那一行，带编号的那几行双击跳原件（PDF 停到页、点亮那串字，Excel 去 Excel 编辑页停到那一行），
       选中照表格那一套（单击 / Ctrl 点 / Shift 点一段、Ctrl+A、Ctrl+C）；右键 复制「X」/ 复制整行 / 打开所属文件 / 全选 /
       忽略 / 恢复（只有库里那一单的发现能忽略）/ 问 AI（同电脑版 install_row_menu，2026-11-05）；
     - 「更多」里「刷新库里的核对结果」：框里有东西时顺手再比一遍（同电脑版 _refresh_clicked）；
     - 「核对项」那一扇的搜索照 bll/check/focus.fold 比（全角半角、大小写、空格不算不一样）；
     - 底下一行：这一下的结果（跑着时转圈）。
     报告、那几句话、框的名字与角色全是服务端照电脑版 bll/check/orchestrate 同一份给的；这里不算一个数。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorText } from '../api'
import ContextMenu from '../components/ContextMenu.vue'
import FilePreview from '../components/FilePreview.vue'
import IconButton from '../components/IconButton.vue'
import StateLine from '../components/StateLine.vue'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { useFileSelection } from '../composables/fileSelection'
import { useSelection } from '../composables/selection'
import { downloadSource, setDownloadUrl, sourceUrl } from '../files'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { router } from '../router'
import { can, session } from '../session'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'
import type { MenuEntry, PreviewTarget } from '../types'
import { dropStaged, filesIn, filesInDeep, pickFiles, skippedByName, uploadEach, uploadFiles,
  type DroppedFolder } from '../uploads'
import { checkHandoff, checkState as state, foldText, newBox, type BoxSource, type Catalog, type ItemPick,
  type KeyChoices, type ReportView } from './checkState'
import { isBuilt } from './registry'
import { askAi } from '../chat/chatState'
import { resourcesState } from './resourcesState'
import { libraryFilesIn } from '../libraryClipboard'

interface Meta {
  column: string
  min_boxes: number
  max_boxes: number
  debounce_ms: number
  page_menu: { key: string; label: string }[]
  box_menu: { key: string; label: string }[]
  buckets: { key: string; label: string }[]
  pick_ok: string
  box_title: string
  roles: string[]
  /** 一份最多交多大（字节，服务端 uploads.max_mb）：超过的先不传，原因是 said.too_large（2026-11-09） */
  upload_max_bytes?: number
  /** 扫文件夹时跳过的文件名模式（scanner.skip_patterns）：文件夹里对得上的先不传，服务端照旧再挑一遍（2026-11-09） */
  folder_skip?: string[]
  said: Record<string, string>
  dismiss: { one: string; many: string; restore_one: string; restore_many: string; kinds: Record<string, string>; other: string }
  /** 分区键上的字：「{label}（{n}）」，当前那一个后面接 bucket_current（电脑版 orchestrate.bucket_label） */
  bucket_tpl: string
  bucket_current: string
  /** 此刻按哪一级筛着（「只看错误」，电脑版 orchestrate.filter_label） */
  filters: Record<string, string>
  /** 核对要求（2026-11-04，电脑版 bll/check/focus 那几个名字与「核对项」那一格的几句） */
  focus: {
    name: string; items_title: string; search: string; all_on: string; all_off: string; ok: string; cancel: string
    aspects: Record<string, string>
    picks_all: string; picks_prefix: string; picks_items: string; picks_of: string; picks_sep: string
  }
}

interface BoxRunResult {
  ok?: boolean
  stopped?: boolean
  result?: string
  run?: string
  view?: ReportView
  boxes?: { label: string; summary: string; files: { src: string; name: string; note: string }[] }[]
  summary?: string
  scope_tip?: string
  key?: KeyChoices
  catalogs?: Record<string, Catalog>
}

interface Plan {
  ok: boolean
  said: string
  kind?: string
  src?: string
  name?: string
  file_id?: number | null
  page?: number | null
  sheet?: string
  row?: number | null
  highlight?: string
  /** 两框图纸逐处比对那一条（2026-12-14）：在那一页上直接点亮的几块 [x, y, 宽, 高]（图片按像素、PDF 按点） */
  rects?: number[][]
}

interface Ctx { order_id: number | null; who: string; customer: string }

const route = useRoute()
const meta = ref<Meta | null>(null)
const busy = ref(false)
const ctx = ref<Ctx>({ order_id: null, who: '', customer: '' })
const hover = ref<number | null>(null)
const dragOn = ref<number | null>(null)
/** 框里那几行正被拖着（第 8 期，同电脑版 check_drop_box 的 _FileRow 拖出去）：从哪个框、哪几份
 *  （2026-11-28 多选：按住选中的一行拖 = 选中的全部，按住没选中的一行只拖它） */
const moving = ref<{ from: number; srcs: string[] } | null>(null)
/** 屏顶屏底那两条「丢掉」，哪一条正被拖着压住 */
const discardOn = ref<'top' | 'bottom' | null>(null)
const BOXFILE_MIME = 'application/x-brain-boxfile'
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
/** 每个框里那几行的多选（2026-11-28 用户「所有文件列表都需要可以多选」，照资源管理器）：框的键是它的 uid，各管各的 */
const fileSel = useFileSelection(() => Object.fromEntries(state.boxes.map((b) => [String(b.uid), b.sources.map((s) => s.src)])))
const picker = ref({ open: false, box: 0, head: '', title: '', rows: [] as { id: number; name: string; label: string }[],
  chosen: [] as number[] })
const sheets = ref<Record<string, string[]>>({})
const preview = ref<{ file: PreviewTarget; src: string; page?: number; highlight?: string; rects?: number[][]; said: string } | null>(null)
let debounce = 0
let debouncing = false
let boxJob: JobHandle | null = null
let stale = false
let rerunPending = false
let otherJob: JobHandle | null = null
let transfer = ''

const pageTitle = computed(() => session.shell?.pages?.check || '')
const view = computed(() => state.view)
const findings = computed(() => view.value?.findings ?? [])
const said = computed(() => meta.value?.said ?? {})

function fill(t: string, vals: Record<string, string | number>): string {
  let out = t || ''
  for (const [k, v] of Object.entries(vals)) out = out.split(`{${k}}`).join(String(v))
  return out
}

function say(text: string, bad = false) {
  state.result = text
  state.bad = bad
}

// ================================================================ 框

function boxTitle(i: number): string {
  return fill(meta.value?.box_title || '', { n: i + 1 })
}

/** 第 i 个框在多选里的键 */
function boxKey(i: number): string {
  return String(state.boxes[i]?.uid ?? '')
}

function boxRole(i: number): string {
  const roles = meta.value?.roles ?? []
  return roles[Math.min(i, roles.length - 1)] || ''
}

function ensureBoxes() {
  const n = meta.value?.min_boxes ?? 2
  while (state.boxes.length < n) state.boxes.push(newBox())
}

function addBox() {
  if (!meta.value || state.boxes.length >= meta.value.max_boxes) return
  state.boxes.push(newBox())
}

function removeBox(i: number) {
  if (state.boxes.length <= (meta.value?.min_boxes ?? 2)) return
  const [box] = state.boxes.splice(i, 1)
  void dropStagedOf(box.sources)
  schedule()
}

function clearBox(i: number) {
  const box = state.boxes[i]
  if (!box?.sources.length) return
  void dropStagedOf(box.sources)
  box.sources = []
  box.summary = ''
  box.notes = {}
  schedule()
}

async function dropStagedOf(sources: BoxSource[]) {
  const staged = sources.filter((s) => s.src.startsWith('staged-'))
    .map((s) => ({ token: s.src.slice('staged-'.length), name: s.name, size: 0 }))
  if (staged.length) await dropStaged(staged)
}

/** 把几份从第 from 个框挪到第 to 个框（勾了哪几张表、读出了什么那一句跟着走；交上来的暂存不删——它还在用）；
 *  几份一起挪也只重核一次 */
function moveSources(from: number, to: number, srcs: string[]) {
  const a = state.boxes[from]
  const b = state.boxes[to]
  if (!a || !b || from === to) return
  const want = new Set(srcs)
  const moved = a.sources.filter((s) => want.has(s.src))
  if (!moved.length) return
  a.sources = a.sources.filter((s) => !want.has(s.src))
  const have = new Set(b.sources.map((s) => s.src))
  const fresh: BoxSource[] = []
  for (const one of moved) {
    const note = a.notes[one.src]
    delete a.notes[one.src]
    if (have.has(one.src)) continue
    fresh.push(one)
    if (note) b.notes[one.src] = note
  }
  if (!a.sources.length) a.summary = ''
  if (fresh.length) {
    b.sources = [...b.sources, ...fresh]
    b.summary = fill(said.value.box_reading, { n: b.sources.length })
  }
  schedule()
}

function onFileDragStart(ev: DragEvent, i: number, s: BoxSource) {
  if (!ev.dataTransfer) return
  const srcs = fileSel.dragKeys(boxKey(i), s.src)
  ev.dataTransfer.setData(BOXFILE_MIME, JSON.stringify({ from: i, srcs }))
  // 拖出浏览器 = 下载那一份（同电脑版 drag_mime 带的系统级文件 URL：拖到资源管理器是复制，框里照留）；
  // 浏览器的 DownloadURL 只收一个：拖着几行时不带它。拖进另一个框 / 屏顶屏底「丢掉」照旧是移
  if (srcs.length === 1) setDownloadUrl(ev.dataTransfer, sourceUrl(s.src), s.name)
  ev.dataTransfer.effectAllowed = 'copyMove'
  moving.value = { from: i, srcs }
}

/** 几份一份一份下载（浏览器自己会问存到哪儿）；一份没下成就说原因、接着下别的 */
async function downloadSources(rows: BoxSource[]) {
  for (const s of rows) {
    try {
      await downloadSource(s.src, s.name)
    } catch (err) {
      say(errorText(err), true)
    }
  }
}

/** 框里一份文件的右键（同电脑版 show_file_menu 的「另存为…」：网页上是下载），外加拿掉；
 *  点在没选中的那一行上先只选它，菜单打在选中的那几行上（2026-11-28 多选） */
function fileMenu(ev: MouseEvent, i: number, s: BoxSource) {
  const key = boxKey(i)
  fileSel.ensure(key, s.src)
  const picks = fileSel.picks(key)
  const rows = (state.boxes[i]?.sources ?? []).filter((x) => picks.includes(x.src))
  const n = rows.length
  openMenu(ev, [
    { key: 'download', label: n > 1 ? zh.name.downloadN(n) : zh.name.download },
    { key: 'sep', label: '', divider: true },
    { key: 'remove', label: n > 1 ? zh.name.takeOutN(n) : zh.name.takeOut },
  ], (k) => {
    if (k === 'download') void downloadSources(rows)
    else if (k === 'remove') removeSources(i, rows.map((x) => x.src))
  })
}

function onFileDragEnd() {
  moving.value = null
  discardOn.value = null
  dragOn.value = null
}

function isBoxFileDrag(ev: DragEvent): boolean {
  return !!moving.value && !!ev.dataTransfer?.types.includes(BOXFILE_MIME)
}

function onDiscardOver(ev: DragEvent, where: 'top' | 'bottom') {
  if (!isBoxFileDrag(ev)) return
  ev.preventDefault()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move'
  discardOn.value = where
}

function onDiscardDrop(ev: DragEvent) {
  const m = moving.value
  discardOn.value = null
  if (!m || !isBoxFileDrag(ev)) return
  ev.preventDefault()
  removeSources(m.from, m.srcs)
  moving.value = null
}

/** 拿掉第 i 个框里的几份（叉、右键「拿掉」、Delete、拖到「丢掉」）：几份一起拿也只重核一次 */
function removeSources(i: number, srcs: string[]) {
  const box = state.boxes[i]
  if (!box) return
  const drop = new Set(srcs)
  const gone = box.sources.filter((s) => drop.has(s.src))
  if (!gone.length) return
  box.sources = box.sources.filter((s) => !drop.has(s.src))
  for (const s of gone) delete box.notes[s.src]
  if (!box.sources.length) box.summary = ''
  void dropStagedOf(gone)
  schedule()
}

/** 放进第 i 个框；同一份（库里的同一个编号、交上来的同名同大小）只算一次。回那一句 */
function addSources(i: number, sources: BoxSource[], note = ''): string {
  while (state.boxes.length <= i) state.boxes.push(newBox())
  const box = state.boxes[i]
  const known = new Set(box.sources.map((s) => s.src))
  const added = sources.filter((s) => !known.has(s.src))
  if (!added.length) {
    const text = sources.length ? said.value.already : (note || said.value.nothing)
    say(text)
    return text
  }
  box.sources = [...box.sources, ...added]
  box.summary = fill(said.value.box_reading, { n: box.sources.length })
  for (const s of added) void probeSheets(s)
  const text = fill(said.value.box_added, { title: boxTitle(i), n: added.length }) + note
  say(text)
  schedule()
  return text
}

async function uploadInto(i: number, files: File[], pasted = false) {
  if (!files.length) return
  const box = state.boxes[i]
  const have = new Set((box?.sources ?? []).map((s) => s.name))
  const fresh = files.filter((f) => !have.has(f.name))
  if (!fresh.length) {
    say(said.value.already)
    return
  }
  // 一份一份传（2026-11-09）：原先几份一起交，有一份传不上（文件夹里那两份 309 MB 的 .3dm 超过上传上限）整批都不进框，
  // 看着就是「框里放不进几份」。传成的照放进框，传不上的那几份点名说原因（超过上限的先不传）
  const { staged, failed } = await uploadEach(fresh, { pasted, ...uploadLimit() })
  let text = ''
  if (staged.length) {
    // 压缩包交给服务端拆成里面的一份份、各挂一个号（2026-11-24 check/take，同电脑版框里 from_files.expand_paths）：
    // 框里摆的就是它们，报告里每一份都换得回原名。拆不成就照传上去的那几份摆
    try {
      const got = await api<{ keep: { token: string; name: string }[]; note: string }>('check/take',
        { method: 'POST', body: { entries: staged.map(({ staged: s }) => ({ token: s.token, name: s.name })) } })
      text = addSources(i, got.keep.map((k) => ({ src: `staged-${k.token}`, name: k.name })), got.note)
    } catch {
      text = addSources(i, staged.map(({ staged: s }) => ({ src: `staged-${s.token}`, name: s.name })))
    }
  }
  if (failed.length) say([text, ...failed.map((x) => uploadFailed(x.file.name, x.why))].filter(Boolean).join(' '), true)
}

/** 交文件时先不传超过上限的那几份（服务端 meta 给的上限与那一句原因） */
function uploadLimit(): { maxBytes?: number; tooLarge?: string } {
  return { maxBytes: meta.value?.upload_max_bytes, tooLarge: said.value.too_large }
}

/** 「X」没传上去：原因（电脑版 orchestrate.box_upload_failed 那一句，服务端 meta 给的样子） */
function uploadFailed(name: string, why: string): string {
  return fill(said.value.upload_failed, { name, why })
}

async function uploadFolder(i: number, files: File[]) {
  if (!files.length) return
  const rel = (f: File) => ((f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name)
  const folder = rel(files[0]).split('/')[0] || ''
  await uploadFolderItems(i, folder, files.map((f) => ({ file: f, rel: rel(f).split('/').slice(1).join('/') || f.name })))
}

/** 一个文件夹里的每一份交上去，再交给 check/folder 挑哪几份算单据（菜单「整个文件夹都放进来…」与拖进来的文件夹同一条，
 *  2026-11-09 武清 checkui-3）：原先整批一起交，有一份传不上（两份 309 MB 的 .3dm 超过上传上限）整个文件夹都放不进去、
 *  提示也不点名，check/folder 根本没被调到，之前传成的几份留在暂存里没人删。现在一份一份传：
 *  - 名字对得上服务端跳过的那几个模式（CAD 的 .bak 自动备份、锁文件）先不传——服务端照旧再挑一遍，传了也是删；
 *  - 超过上传上限的先不传、点名说原因；传不上的点名说原因，不拦别的；
 *  - 传成的那几份交给 check/folder（一份都没传成也交，那一句「收进 0 份单据」由服务端说）；它没成就把传成的那几份删掉。 */
async function uploadFolderItems(i: number, folder: string, items: { file: File; rel: string }[]) {
  const skip = meta.value?.folder_skip ?? []
  const wanted = items.filter((x) => !skippedByName(x.rel.split('/').pop() || x.file.name, skip))
  const { staged, failed } = await uploadEach(wanted.map((x) => x.file), uploadLimit())
  const bad = failed.map((x) => uploadFailed(wanted[x.index].rel || x.file.name, x.why))
  try {
    const entries = staged.map(({ index, staged: s }) => ({ token: s.token, rel: wanted[index].rel }))
    const got = await api<{ keep: { token: string; name: string }[]; note: string }>('check/folder',
      { method: 'POST', body: { folder, entries } })
    const text = addSources(i, got.keep.map((k) => ({ src: `staged-${k.token}`, name: k.name })), got.note)
    if (bad.length) say([text, ...bad].join(' '), true)
  } catch (err) {
    void dropStaged(staged.map((x) => x.staged))
    say([errorText(err), ...bad].join(' '), true)
  }
}

function pickFolderFiles(): Promise<File[]> {
  return new Promise((resolve) => {
    const input = document.createElement('input')
    input.type = 'file'
    ;(input as HTMLInputElement & { webkitdirectory: boolean }).webkitdirectory = true
    input.style.display = 'none'
    let settled = false
    const finish = (files: File[]) => {
      if (settled) return
      settled = true
      input.remove()
      resolve(files)
    }
    input.addEventListener('change', () => finish(Array.from(input.files || [])))
    input.addEventListener('cancel', () => finish([]))
    document.body.appendChild(input)
    input.click()
  })
}

// ---- 勾哪几张工作表（工作簿多于一张表才有那一格） ----

async function probeSheets(s: BoxSource) {
  if (!/\.(xls|xlsx|xlsm)$/i.test(s.name)) return
  try {
    const got = await api<{ names: string[]; all?: string; some?: string }>(`check/sheets?src=${encodeURIComponent(s.src)}`)
    if (got.names.length > 1) {
      sheets.value = { ...sheets.value, [s.src]: got.names }
      if (got.all) sheetTpl.value = { all: got.all, some: got.some || '' }
    }
  } catch {
    // 看不出有几张表就当没得选（同电脑版 _probe_picks）
  }
}

const sheetTpl = ref({ all: '', some: '' })

function sheetText(s: BoxSource): string {
  const names = sheets.value[s.src] || []
  if (names.length <= 1) return ''
  const want = names.filter((n) => (s.sheets || []).includes(n))
  if (!want.length) return fill(sheetTpl.value.all, { n: names.length })
  return fill(sheetTpl.value.some, { names: want.join('、'), n: names.length })
}

function sheetMenu(ev: MouseEvent, i: number, s: BoxSource) {
  const names = sheets.value[s.src] || []
  const want = new Set(s.sheets && s.sheets.length ? s.sheets : names)
  openMenu(ev, names.map((n) => ({ key: n, label: n, checked: want.has(n) })), (key) => {
    const next = new Set(want)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    if (!next.size) return                 // 最后一张取不掉（一张都不读等于没放这份文件）
    const box = state.boxes[i]
    const one = box?.sources.find((x) => x.src === s.src)
    if (!one) return
    one.sheets = next.size === names.length ? null : names.filter((n) => next.has(n))
    schedule()
  })
}

// ---- 框的菜单 ----

/** 点框（标题、空白处）：清掉这个框里的选中、弹框的菜单 */
function boxMenu(ev: MouseEvent, i: number) {
  fileSel.clear(boxKey(i))
  const box = state.boxes[i]
  const items: MenuEntry[] = []
  for (const m of meta.value?.box_menu ?? []) {
    if (m.key === 'paste') continue           // 浏览器不许从菜单里读剪贴板上的文件：Ctrl+V 收（同电脑版「粘贴」那一项）
    if (m.key === 'clear') items.push({ key: 'sep', label: '', divider: true })
    const disabled = (m.key === 'order_files' && ctx.value.order_id === null)
      || (m.key === 'clear' && !box?.sources.length)
      || (m.key === 'remove' && state.boxes.length <= (meta.value?.min_boxes ?? 2))
    items.push({ key: m.key, label: m.label, disabled })
  }
  openMenu(ev, items, (key) => {
    if (key === 'order_files') void openPicker(i)
    else if (key === 'disk') void pickFiles().then((files) => (files.length ? uploadInto(i, files) : say(said.value.no_file_picked)))
    else if (key === 'folder') void pickFolderFiles().then((files) => (files.length ? uploadFolder(i, files) : undefined))
    else if (key === 'clear') clearBox(i)
    else if (key === 'remove') removeBox(i)
  })
}

async function openPicker(i: number) {
  if (ctx.value.order_id === null) {
    say(said.value.no_order)
    return
  }
  try {
    const got = await api<{ rows: { id: number; name: string; label: string }[]; head?: string; result?: string }>(
      `check/order_files?order_id=${ctx.value.order_id}`)
    if (!got.rows.length) {
      say(got.result || '')
      return
    }
    picker.value = { open: true, box: i, head: got.head || '', title: fill(said.value.order_files_title, { title: boxTitle(i) }),
      rows: got.rows, chosen: [got.rows[0].id] }
  } catch (err) {
    say(errorText(err), true)
  }
}

function pickerToggle(id: number, ev: MouseEvent) {
  const now = picker.value.chosen
  if (ev.ctrlKey || ev.metaKey) picker.value.chosen = now.includes(id) ? now.filter((x) => x !== id) : [...now, id]
  else if (ev.shiftKey && now.length) {
    const ids = picker.value.rows.map((r) => r.id)
    const a = ids.indexOf(now[now.length - 1])
    const b = ids.indexOf(id)
    picker.value.chosen = ids.slice(Math.min(a, b), Math.max(a, b) + 1)
  } else picker.value.chosen = [id]
}

function pickerOk() {
  const { box, rows, chosen } = picker.value
  picker.value.open = false
  const picked = rows.filter((r) => chosen.includes(r.id))
  if (!picked.length) {
    say(said.value.no_file_picked)
    return
  }
  addSources(box, picked.map((r) => ({ src: `lib-${r.id}`, name: r.name })))
}

function pickerCancel() {
  picker.value.open = false
  say(said.value.no_file_picked)
}

// ---- 拖进来、粘贴 ----

function onDragOver(ev: DragEvent, i: number) {
  if (isBoxFileDrag(ev)) {
    // 框里那一行拖进另一个框是移（同电脑版）；拖回它自己那个框什么都不做
    if (moving.value?.from === i) return
    ev.preventDefault()
    if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move'
    dragOn.value = i
    return
  }
  if (!ev.dataTransfer?.types.includes('Files')) return
  ev.preventDefault()
  dragOn.value = i
}

function onDrop(ev: DragEvent, i: number) {
  dragOn.value = null
  if (isBoxFileDrag(ev)) {
    const m = moving.value
    ev.preventDefault()
    if (m && m.from !== i) moveSources(m.from, i, m.srcs)
    moving.value = null
    return
  }
  if (!Array.from(ev.dataTransfer?.types || []).includes('Files')) return
  ev.preventDefault()
  // 拖进来的文件夹摊平成里面的单据（2026-11-05，同电脑版 check_drop_box.add_paths）：条目在这一下同步取下
  const pending = filesInDeep(ev.dataTransfer)
  void (async () => {
    const { files, folders } = await pending
    if (files.length) await uploadInto(i, files)
    for (const f of folders) await uploadDroppedFolder(i, f)
  })()
}

/** 一个拖进来的文件夹：同「整个文件夹都放进来…」那一条（一份一份传，check/folder 挑哪几份算单据） */
async function uploadDroppedFolder(i: number, folder: DroppedFolder) {
  if (!folder.files.length) return
  await uploadFolderItems(i, folder.name, folder.files)
}

function pasteTarget(): number {
  if (hover.value !== null && hover.value < state.boxes.length) return hover.value
  const empty = state.boxes.findIndex((b) => !b.sources.length)
  return empty >= 0 ? empty : state.boxes.length - 1
}

function onPaste(ev: ClipboardEvent) {
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  // 资源页「复制文件」/ Ctrl+C 复制来的库里的文件（2026-11-05，同电脑版 paste_files）：按编号放进框，不再交一遍
  const lib = libraryFilesIn(ev.clipboardData)
  if (lib.length) {
    ev.preventDefault()
    addSources(pasteTarget(), lib.map((r) => ({ src: `lib-${r.id}`, name: r.name })))
    return
  }
  const { files, pastedImage } = filesIn(ev.clipboardData, { paste: true })
  if (!files.length) return
  ev.preventDefault()
  void uploadInto(pasteTarget(), files, pastedImage)
}

// ================================================================ 按框核对

function schedule() {
  window.clearTimeout(debounce)
  if (boxJob) {
    // 跑着的那一趟看的已经不是框里现在这几份：请它停、作废，跑完按现在框里的再对一遍（同电脑版 _schedule_check）
    stale = true
    rerunPending = true
    void boxJob.stop().catch(() => {})
    return
  }
  debouncing = true
  debounce = window.setTimeout(() => {
    debouncing = false
    void runBoxes()
  }, meta.value?.debounce_ms ?? 250)
}

function clearReport() {
  state.mode = ''
  state.view = null
  state.run = ''
  state.summary = ''
  state.tip = ''
  state.key = { visible: false, items: [], selected: '', why: '' }
}

async function runBoxes() {
  const filled = state.boxes.map((b) => b.sources.length).some(Boolean)
  if (!filled) {
    clearReport()
    say(said.value.empty)
    await loadLatest()
    return
  }
  const body = {
    boxes: state.boxes.map((b) => ({ sources: b.sources.map((s) => ({ src: s.src, sheets: s.sheets ?? null,
      pick: s.pick ?? null })) })),
    key_column: state.keyColumn,
    focus: state.focus,
  }
  for (const b of state.boxes) if (b.sources.length) b.summary = fill(said.value.box_reading, { n: b.sources.length })
  busy.value = true
  stale = false
  say(said.value.progress)
  transfer = ''
  try {
    const started = await api<{ job_id: string | null; result?: string }>('check/run', { method: 'POST', body })
    if (!started.job_id) {
      busy.value = false
      say(started.result || '')
      return
    }
    boxJob = followJob<BoxRunResult>(started.job_id, {
      progress: (d) => {
        if (d.verb) {
          if (!transfer) transfer = startTransfer()
          reportTransfer(transfer, Number(d.done) || 0, Number(d.total) || 0, String(d.label || ''), String(d.verb || ''))
        }
        // 跑到哪了、已用多久、预计还要多久（服务端每秒一句，字在 bll/check/progress，同电脑版）
        if (d.phase === 'checking' && d.text && !stale) say(String(d.text))
        // 核对员还在查：规则与初看的结果先摆上，跑完 done 那一份整份换（2026-12-14 用户「可以先摆常规检查结果」）
        if (d.phase === 'partial' && !stale) {
          const r = d.result as BoxRunResult | undefined
          if (r?.ok && r.view) showBoxes(r)
        }
      },
      done: (r) => finishBoxes(r || {}),
      error: (message, kind) => finishBoxes(kind === 'stopped' ? { stopped: true } : { ok: false, result: message }),
    })
  } catch (err) {
    busy.value = false
    stopReading(said.value.not_done)
    say(errorText(err), true)
  }
}

function stopReading(why: string) {
  for (const b of state.boxes) if (b.sources.length) b.summary = fill(said.value.box_files, { n: b.sources.length, why })
}

function finishBoxes(r: BoxRunResult) {
  boxJob = null
  busy.value = false
  if (transfer) endTransfer(transfer)
  transfer = ''
  if (stale || r.stopped) {
    stale = false
    stopReading(said.value.stale)
    say(said.value.stale_auto)
    if (rerunPending) {
      rerunPending = false
      schedule()
    }
    return
  }
  if (!r.ok || !r.view) {
    stopReading(said.value.not_done)
    say(r.result || said.value.no_result)
    return
  }
  showBoxes(r)
  say(r.result || '')
}

/** 一趟的结果摆上（跑完那一份；核对员还在查时先交的那一份也走这里，进度那一句照旧换） */
function showBoxes(r: BoxRunResult) {
  if (!r.view) return
  // 只摆框里此刻还在的那几份（跑的这几秒里人可能已经拿掉一份）
  r.boxes?.forEach((out) => {
    const i = state.boxes.findIndex((_b, k) => boxTitle(k) === out.label)
    const box = state.boxes[i]
    if (!box) return
    box.summary = out.summary
    const now = new Set(box.sources.map((s) => s.src))
    box.notes = Object.fromEntries(out.files.filter((f) => now.has(f.src)).map((f) => [f.src, f.note]))
  })
  state.mode = 'boxes'
  state.run = r.run || ''
  state.summary = r.summary || ''
  state.tip = r.scope_tip || ''
  state.key = r.key || { visible: false, items: [], selected: '', why: '' }
  if (!state.key.selected) state.keyColumn = ''
  state.catalogs = r.catalogs || {}
  showView(r.view)
}

function showView(v: ReportView) {
  state.view = v
  lineSel.clear()
  // 2026-11-04 分区键撤了：报告整份摆（缺省「全部」），不再替人挑到「要处理的」
}

// ================================================================ 库里那一次

async function loadLatest() {
  try {
    const got = await api<{ found: boolean; summary?: string; tip?: string; result?: string; view?: ReportView }>(
      `check/latest${state.showDismissed ? '?dismissed=1' : ''}`)
    if (!got.found || !got.view) {
      clearReport()
      return
    }
    state.mode = 'db'
    state.run = ''
    state.summary = got.summary || ''
    state.tip = got.tip || ''
    state.key = { visible: false, items: [], selected: '', why: '' }
    showView(got.view)
    say(got.result || '')
  } catch (err) {
    say(errorText(err), true)
  }
}

// ================================================================ 分区、筛选、选中

const filterText = computed(() => (state.filter ? meta.value?.filters?.[state.filter] || '' : ''))

function lineVisible(finding: number): boolean {
  if (finding < 0) return true
  const f = findings.value[finding]
  if (!f) return true
  if (state.filter && f.severity !== state.filter) return false
  return state.bucket === 'all' || f.bucket === state.bucket
}

const lines = computed(() => (view.value?.lines ?? []).map((ln, i) => ({ ...ln, i })).filter((ln) => lineVisible(ln.finding)))

/** 报告里选中的那几行（同电脑版报告那张表：单击选一行、Ctrl 点加减、Shift 点选一段、右键「全选」、Ctrl+A） */
const lineSel = useSelection<number>(() => lines.value.map((ln) => ln.i))
const selected = lineSel.selected

function clearFilter() {
  state.filter = ''
  state.bucket = 'all'
  state.bucketTouched = true
}

function clickLine(i: number, ev: MouseEvent) {
  lineSel.click(i, ev)
}

/** 选中那几行的字（按报告里的先后，每行一行） */
function selectedText(): string {
  const want = new Set(selected.value)
  return lines.value.filter((ln) => want.has(ln.i)).map((ln) => ln.text).join('\n')
}

/** Ctrl+C（同电脑版 table_menu.copy_selection）：一行选中复制那一行，几行选中按行拼起来。光标在输入框里、或页面上
 *  选着一段字时不管（浏览器照常复制那段字） */
function onCopy(ev: ClipboardEvent) {
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  if (String(window.getSelection?.() ?? '').trim()) return
  const n = selected.value.length
  const text = selectedText()
  if (!n || !text || !ev.clipboardData) return
  ev.clipboardData.setData('text/plain', text)
  ev.preventDefault()
  const shown = text.length <= 40 ? text : `${text.slice(0, 40)}…`
  say(zh.result.copied(n > 1 ? zh.data.copyRowsWhat(n) : '', shown))
}

function onReportKey(ev: KeyboardEvent) {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
    ev.preventDefault()
    lineSel.selectAll()
  }
}

function findingsOf(lineIdx: number[]): number[] {
  const out: number[] = []
  for (const i of lineIdx) {
    const f = view.value?.lines[i]?.finding ?? -1
    if (f >= 0 && !out.includes(f)) out.push(f)
  }
  return out
}

function dismissLabel(idx: number[]): string {
  const rows = idx.map((k) => findings.value[k]).filter(Boolean)
  const d = meta.value?.dismiss
  if (!d || !rows.length || !rows.some((r) => r.id !== null)) return ''
  if (state.showDismissed) return rows.length > 1 ? fill(d.restore_many, { n: rows.length }) : d.restore_one
  const kinds = Array.from(new Set(rows.map((r) => d.kinds[r.severity] || d.other))).sort().join('、')
  return rows.length > 1 ? fill(d.many, { n: rows.length, kinds }) : fill(d.one, { kinds })
}

function lineMenu(ev: MouseEvent, i: number) {
  lineSel.ensure(i)
  const idx = findingsOf(selected.value)
  const text = selectedText()
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(selected.value.length, false)
  // 同电脑版 install_row_menu 那一套：复制「X」、复制整行、打开所属文件、全选、忽略 / 恢复、问 AI
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !text },
    { key: 'sep', label: '', divider: true },
    { key: 'open', label: zh.name.openOwnFile, disabled: idx.length !== 1 },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !lines.value.length },
  ]
  const label = dismissLabel(idx)
  if (label) items.push({ key: 'sep2', label: '', divider: true }, { key: 'dismiss', label })
  // 问 AI（第 4 期，同电脑版报告右键）：问句由服务端照 orchestrate.ask_about 拼（中文规则名 + 出处），只填进输入框
  if (isBuilt('chat')) items.push({ key: 'sep3', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !idx.length })
  openMenu(ev, items, (key) => {
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(text, copyWhat).then((s) => say(s))
    else if (key === 'all') lineSel.selectAll()
    else if (key === 'open') void locate(idx[0])
    else if (key === 'dismiss') void dismiss(idx)
    else if (key === 'ask') {
      void askAi({ kind: 'check', rows: idx.map((k) => findings.value[k]).filter((f) => !!f)
        .map((f) => ({ rule_id: f.rule_id, where: f.where || '' })) })
    }
  })
}

async function dismiss(idx: number[]) {
  const ids = idx.map((k) => findings.value[k]?.id).filter((x): x is number => x !== null && x !== undefined)
  if (!ids.length) {
    say(said.value.no_ids)
    return
  }
  try {
    const got = await api<{ result: string }>('check/dismiss', { method: 'POST', body: { ids, restore: state.showDismissed } })
    await loadLatest()
    say(got.result)
  } catch (err) {
    say(errorText(err), true)
  }
}

// ================================================================ 双击跳原件

function openLine(i: number) {
  const f = view.value?.lines[i]?.finding ?? -1
  if (f < 0) {
    say(said.value.header_line)
    return
  }
  void locate(f)
}

async function locate(f: number) {
  const row = findings.value[f]
  try {
    if (state.mode === 'db' && row?.id != null) {
      const started = await api<{ job_id: string }>('check/locate', { method: 'POST', body: { finding_id: row.id } })
      otherJob?.close()
      otherJob = followJob<Plan>(started.job_id, {
        done: (plan) => openPlan(plan),
        error: (message) => say(message, true),
      })
    } else {
      openPlan(await api<Plan>('check/locate', { method: 'POST', body: { run: state.run, index: f } }))
    }
  } catch (err) {
    say(errorText(err), true)
  }
}

function openPlan(plan: Plan) {
  if (!plan?.ok || !plan.src) {
    say(plan?.said || '')
    return
  }
  const name = plan.name || ''
  if (plan.kind === 'pdf' || plan.kind === 'image') {
    preview.value = { file: { id: plan.file_id ?? 0, file_name: name, preview: plan.kind }, src: plan.src,
      page: plan.page ?? undefined, highlight: plan.kind === 'pdf' ? plan.highlight || '' : '', rects: plan.rects || [],
      said: plan.said }
    say(plan.said)
    return
  }
  if (plan.kind === 'excel' && isBuilt('excel')) {
    const q: Record<string, string> = plan.src.startsWith('lib-')
      ? { file_id: plan.src.slice(4) } : { staged: plan.src.slice('staged-'.length) }
    if (plan.sheet) q.sheet = plan.sheet
    if (plan.row) q.row = String(plan.row)
    void router.push({ name: 'excel', query: q })
    return
  }
  // 图纸与别的：电脑版交给 CAD / 系统程序，网页上是下载
  say(plan.said)
  void downloadSource(plan.src, name).catch((err) => say(errorText(err), true))
}

function onHighlighted(text: string) {
  if (preview.value) say(preview.value.said + text)
}

// ================================================================ 「更多」、复制报告、按哪一列对

function pageMenu(ev: MouseEvent) {
  const items: MenuEntry[] = (meta.value?.page_menu ?? []).map((m) => ({
    key: m.key, label: m.label,
    disabled: m.key === 'import' && ctx.value.order_id === null,
    checked: m.key === 'dismissed' ? state.showDismissed : undefined,
  }))
  openMenu(ev, items, (key) => {
    if (key === 'import') void importToOrder()
    else if (key === 'refresh') void refreshLatest()
    else if (key === 'dismissed') {
      state.showDismissed = !state.showDismissed
      void loadLatest()
    }
  })
}

/** 「刷新库里的核对结果」= 回到库里那一次的结果；框里有东西时顺手再比一遍（同电脑版 _refresh_clicked） */
async function refreshLatest() {
  await loadLatest()
  if (state.boxes.some((b) => b.sources.length)) schedule()
}

async function importToOrder() {
  const oid = ctx.value.order_id
  if (oid === null) {
    say(said.value.no_order_import)
    return
  }
  const files = await pickFiles()
  if (!files.length) {
    say(said.value.no_file_picked)
    return
  }
  try {
    const staged = await uploadFiles(files)
    say(zh.result.importStarted(staged.length))
    const started = await api<{ job_id: string }>('check/import',
      { method: 'POST', body: { tokens: staged.map((s) => s.token), order_id: oid } })
    const t = startTransfer()
    otherJob?.close()
    otherJob = followJob<{ result: string; rerun: number | null }>(started.job_id, {
      progress: (d) => reportTransfer(t, Number(d.done) || 0, Number(d.total) || 0, String(d.label || ''), String(d.verb || '')),
      done: (r) => {
        endTransfer(t)
        say(r.result)
        if (r.rerun !== null && r.rerun !== undefined) void rerun(r.rerun, r.result)
      },
      error: (message) => {
        endTransfer(t)
        say(message, true)
      },
    })
  } catch (err) {
    say(errorText(err), true)
  }
}

async function rerun(orderId: number, head: string) {
  busy.value = true
  say(`${head} ${said.value.rerun_started}`)
  try {
    const started = await api<{ job_id: string }>('check/rerun', { method: 'POST', body: { order_id: orderId } })
    otherJob = followJob<{ result: string }>(started.job_id, {
      done: (r) => {
        busy.value = false
        void loadLatest().then(() => say(r.result))
      },
      error: (message) => {
        busy.value = false
        say(message, true)
      },
    })
  } catch (err) {
    busy.value = false
    say(errorText(err), true)
  }
}

async function copyReport() {
  const text = view.value?.copy || ''
  if (!text) {
    say(said.value.no_report)
    return
  }
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    await copyText(text, '')
  }
  say(fill(said.value.copied, { n: text.split('\n').length }))
}

// ================================================================ 核对要求（2026-11-04）

const focusDraft = ref(state.focus)

/** 「核对要求」那一格写好了（回车 / 离开 / 清空）：字变了才重核；框是空的只记下，放了文件时照它核（同电脑版 _on_focus_edited） */
function applyFocus() {
  const text = focusDraft.value.trim()
  if (text === state.focus) return
  state.focus = text
  if (state.boxes.some((b) => b.sources.length)) schedule()
}

function onFocusInput(ev: Event) {
  focusDraft.value = String((ev.target as HTMLInputElement | null)?.value ?? '')
  if (!focusDraft.value.trim()) applyFocus()          // 点那枚清空的叉：字一空就照全部核
}

/** 文件名下面「核对项」那一格上的字（电脑版 focus.picks_said 那几句填空） */
function pickText(s: BoxSource): string {
  const f = meta.value?.focus
  const cat = state.catalogs[s.src]
  if (!f || !cat) return ''
  const p = s.pick
  if (!p || (!p.items.length && !p.aspects.length && !p.columns.length)) return f.picks_all
  const bits: string[] = []
  if (p.items.length) bits.push(fill(f.picks_items, { n: p.items.length }) + (cat.total ? fill(f.picks_of, { total: cat.total }) : ''))
  const names = [...p.aspects.map((a) => f.aspects[a] || a), ...p.columns.map((c) => `《${c}》`)]
  if (names.length) bits.push(names.join('、'))
  return f.picks_prefix + bits.join(f.picks_sep)
}

const items = ref({ open: false, box: 0, src: '', name: '', search: '', cat: null as Catalog | null,
  options: [] as { key: string; label: string; on: boolean }[],
  rows: [] as { key: string; cells: string[]; hay: string; on: boolean }[] })

function openItems(i: number, s: BoxSource) {
  const cat = state.catalogs[s.src]
  const f = meta.value?.focus
  if (!cat || !f) return
  const byColumn = cat.kind === 'table'
  const want = new Set(byColumn ? s.pick?.columns ?? [] : s.pick?.aspects ?? [])
  const options = (byColumn ? cat.columns.filter((c) => c !== cat.key_header).map((c) => ({ key: c, label: c }))
    : cat.aspects.filter((a) => f.aspects[a]).map((a) => ({ key: a, label: f.aspects[a] })))
    .map((o) => ({ ...o, on: !want.size || want.has(o.key) }))
  const picked = new Set((s.pick?.items ?? []).map((k) => foldText(k)))
  items.value = { open: true, box: i, src: s.src, name: s.name, search: '', cat, options,
    rows: cat.rows.map((r) => ({ ...r, hay: r.hay ?? r.cells.map(foldText).join(''),
      on: !picked.size || picked.has(foldText(r.key)) })) }
}

/** 搜那一格（同电脑版 check_items_dialog._filter_rows）：全角半角、大小写、空格一律不算不一样——「BL 501」找得到「BL501」；
 *  每一行比的那一串（几格各自折过再接起来）由服务端照 bll/check/focus.fold 算好交过来 */
const shownRows = computed(() => {
  const want = foldText(items.value.search)
  return items.value.rows.filter((r) => !want || r.hay.includes(want))
})

function itemsAll(on: boolean) {
  for (const r of shownRows.value) r.on = on
}

function itemsOk() {
  const v = items.value
  v.open = false
  const box = state.boxes[v.box]
  const one = box?.sources.find((x) => x.src === v.src)
  if (!one || !v.cat) return
  const keys = Array.from(new Set(v.rows.map((r) => r.key)))
  const on = Array.from(new Set(v.rows.filter((r) => r.on).map((r) => r.key)))
  const checked = v.options.filter((o) => o.on).map((o) => o.key)
  const limited = checked.length && checked.length < v.options.length ? checked : []
  const pick: ItemPick = { items: on.length && on.length < keys.length ? on : [], aspects: [], columns: [] }
  if (v.cat.kind === 'table') pick.columns = limited
  else pick.aspects = limited
  const before = JSON.stringify(one.pick ?? null)
  one.pick = pick.items.length || pick.aspects.length || pick.columns.length ? pick : null
  if (JSON.stringify(one.pick ?? null) !== before) schedule()
}

function onKeyChanged(value: string) {
  if (value === state.keyColumn) return
  state.keyColumn = value
  say(value ? fill(said.value.key_changed, { key: value }) : said.value.key_auto)
  schedule()
}

function openMenu(ev: MouseEvent, items: MenuEntry[], on: (k: string) => void) {
  ev.preventDefault()
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on }
}

// ================================================================ 进门

async function loadContext() {
  try {
    const q = new URLSearchParams()
    if (resourcesState.openFolder) q.set('folder', String(resourcesState.openFolder))
    if (resourcesState.filters.order_no) q.set('order_no', resourcesState.filters.order_no)
    ctx.value = await api<Ctx>(`check/context?${q.toString()}`)
  } catch {
    ctx.value = { order_id: null, who: '', customer: '' }
  }
}

function takeHandoff() {
  if (!checkHandoff.files.length && !checkHandoff.sources.length) return
  const box = Math.max(1, Math.min(checkHandoff.box || 1, meta.value?.max_boxes ?? 8)) - 1
  const files = checkHandoff.files.slice()
  const sources = checkHandoff.sources.slice()
  checkHandoff.files = []
  checkHandoff.sources = []
  addSources(box, [...sources, ...files.map((f) => ({ src: `lib-${f.id}`, name: f.name }))])
}

async function applyRoute() {
  const sev = String(route.query.severity || (route.query.focus === 'errors' ? 'error' : ''))
  if (sev) {
    await loadLatest()
    state.filter = ['error', 'warning', 'info'].includes(sev) ? sev : ''
  }
}

watch(() => route.fullPath, () => { if (route.name === 'check') void applyRoute() })
watch(() => checkHandoff.files.length + checkHandoff.sources.length, (n) => { if (n && meta.value) takeHandoff() })

onMounted(async () => {
  window.addEventListener('paste', onPaste)
  window.addEventListener('copy', onCopy)
  try {
    meta.value = await api<Meta>('check/meta')
  } catch (err) {
    say(errorText(err), true)
    return
  }
  ensureBoxes()
  void loadContext()
  takeHandoff()
  if (state.resume) {
    state.resume = false
    schedule()
  }
  await applyRoute()
})

onBeforeUnmount(() => {
  window.removeEventListener('paste', onPaste)
  window.removeEventListener('copy', onCopy)
  window.clearTimeout(debounce)
  otherJob?.close()
  // 按框核对那一趟在后台照跑完（服务端），页面卸掉就不收它的结果了；回来时按框里现在的文件再对一遍
  if (boxJob || debouncing) state.resume = true
  boxJob?.close()
  boxJob = null
  debouncing = false
  if (transfer) endTransfer(transfer)
})

</script>

<template>
  <div class="page-root check">
    <header class="head">
      <h1 class="page-title">{{ pageTitle }}</h1>
      <span v-if="state.filter" class="filter" data-kind="data">{{ filterText }}</span>
      <a-button v-if="state.filter" size="small" @click="clearFilter">{{ zh.name.seeAll }}</a-button>
      <span class="summary" :title="state.tip" data-kind="data">{{ state.summary }}</span>
      <IconButton icon="more" :name="zh.name.more" @click="pageMenu" />
      <a-button type="primary" data-tour="add" :disabled="!meta || state.boxes.length >= (meta?.max_boxes ?? 0)" @click="addBox">
        {{ zh.name.addBox }}
      </a-button>
    </header>

    <template v-if="moving">
      <div class="discard top" :class="{ on: discardOn === 'top' }" @dragover="(ev: DragEvent) => onDiscardOver(ev, 'top')"
           @dragleave="discardOn = null" @drop="onDiscardDrop">{{ zh.name.discard }}</div>
      <div class="discard bottom" :class="{ on: discardOn === 'bottom' }"
           @dragover="(ev: DragEvent) => onDiscardOver(ev, 'bottom')" @dragleave="discardOn = null"
           @drop="onDiscardDrop">{{ zh.name.discard }}</div>
    </template>
    <div class="boxes">
      <section v-for="(box, i) in state.boxes" :key="box.uid" class="box" :class="{ drag: dragOn === i }"
               :data-tour="i < 2 ? `box${i + 1}` : undefined"
               @mouseenter="hover = i" @mouseleave="hover = hover === i ? null : hover"
               @dragover="(ev: DragEvent) => onDragOver(ev, i)" @dragleave="dragOn = null"
               @drop="(ev: DragEvent) => onDrop(ev, i)" @click.self="(ev: MouseEvent) => boxMenu(ev, i)">
        <div class="box-title" @click="(ev: MouseEvent) => boxMenu(ev, i)">
          <span class="name">{{ boxTitle(i) }}</span>
          <span class="role" data-kind="data">{{ boxRole(i) }}</span>
        </div>
        <ul v-if="box.sources.length" class="files" tabindex="0" role="listbox" aria-multiselectable="true"
            :aria-label="boxTitle(i)" @click.self="(ev: MouseEvent) => boxMenu(ev, i)"
            @keydown="(ev: KeyboardEvent) => fileSel.onKey(ev, boxKey(i), (srcs) => removeSources(i, srcs))">
          <li v-for="s in box.sources" :key="s.src" class="file" draggable="true" role="option"
              :aria-selected="fileSel.isPicked(boxKey(i), s.src)"
              :class="{ moving: !!moving && moving.from === i && moving.srcs.includes(s.src), on: fileSel.isPicked(boxKey(i), s.src) }"
              @dragstart="(ev: DragEvent) => onFileDragStart(ev, i, s)" @dragend="onFileDragEnd"
              @click="(ev: MouseEvent) => fileSel.click(boxKey(i), s.src, ev)"
              @contextmenu.stop="(ev: MouseEvent) => fileMenu(ev, i, s)">
            <div class="file-main">
              <span class="file-name" :title="s.name" data-kind="data">{{ s.name }}</span>
              <IconButton icon="close" :size="12" :name="zh.name.removeFromBox(s.name)" class="remove"
                          @click="(ev: MouseEvent) => { ev.stopPropagation(); removeSources(i, [s.src]) }" />
            </div>
            <button v-if="sheetText(s)" type="button" class="sheets" :title="sheetText(s)"
                    @click.stop="(ev: MouseEvent) => sheetMenu(ev, i, s)">{{ sheetText(s) }}</button>
            <button v-if="pickText(s)" type="button" class="sheets" :title="pickText(s)"
                    @click.stop="openItems(i, s)">{{ pickText(s) }}</button>
            <div v-if="box.notes[s.src]" class="note" :title="box.notes[s.src]" data-kind="data">{{ box.notes[s.src] }}</div>
          </li>
        </ul>
        <div v-else class="empty" @click="(ev: MouseEvent) => boxMenu(ev, i)" />
        <div v-if="box.sources.length && box.summary" class="box-state" data-kind="data">{{ box.summary }}</div>
      </section>
    </div>

    <a-input v-if="meta" class="focus" :value="focusDraft" :placeholder="meta.focus.name" :aria-label="meta.focus.name"
             data-tour="focus" allow-clear @input="onFocusInput" @press-enter="applyFocus" @blur="applyFocus" />

    <div class="bar">
      <IconButton v-if="can('check.copy')" icon="copy" :name="zh.name.copyReport" @click="copyReport" />
      <template v-if="state.key.visible">
        <span class="key-label">{{ zh.name.keyColumn }}</span>
        <a-select class="key-box" size="small" :value="state.keyColumn" :title="state.key.why"
                  :options="state.key.items.map((k) => ({ label: k.label, value: k.value }))"
                  @change="(v: string) => onKeyChanged(String(v || ''))" />
      </template>
    </div>

    <div class="report" role="table" tabindex="0" data-tour="summary" @keydown="onReportKey">
      <div class="report-head" role="row">{{ meta?.column }}</div>
      <div v-for="ln in lines" :key="ln.i" class="line" role="row"
           :class="{ on: selected.includes(ln.i), finding: ln.finding >= 0, sev: ln.finding >= 0 ? findings[ln.finding]?.severity : '' }"
           :title="ln.finding >= 0 ? findings[ln.finding]?.tip : (ln.tip || '')" data-kind="data"
           @mousedown="(ev: MouseEvent) => { if (ev.shiftKey) ev.preventDefault() }"
           @click="(ev: MouseEvent) => clickLine(ln.i, ev)" @dblclick="openLine(ln.i)"
           @contextmenu.prevent="(ev: MouseEvent) => lineMenu(ev, ln.i)">{{ ln.text }}</div>
    </div>

    <StateLine :text="state.result" :tone="state.bad ? 'error' : 'info'" :busy="busy" />

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items"
                 @pick="(k: string) => { menu.open = false; menu.on(k) }" @close="menu.open = false" />

    <a-modal :open="items.open" :title="`${meta?.focus.items_title || ''} · ${items.name}`" :footer="null" centered
             destroy-on-close width="760px" @cancel="items.open = false">
      <div v-if="items.options.length" class="item-aspects">
        <a-checkbox v-for="o in items.options" :key="o.key" v-model:checked="o.on">{{ o.label }}</a-checkbox>
      </div>
      <template v-if="items.rows.length">
        <a-input v-model:value="items.search" class="item-search" :placeholder="meta?.focus.search" allow-clear />
        <div class="item-table" role="table">
          <div class="item-row head" role="row">
            <span class="item-check" />
            <span v-for="h in items.cat?.show ?? []" :key="h">{{ h }}</span>
          </div>
          <label v-for="(r, k) in shownRows" :key="`${r.key}-${k}`" class="item-row" role="row" data-kind="data">
            <span class="item-check"><a-checkbox v-model:checked="r.on" /></span>
            <span v-for="(c, j) in r.cells" :key="j">{{ c }}</span>
          </label>
        </div>
      </template>
      <div class="keys">
        <template v-if="items.rows.length">
          <a-button @click="itemsAll(true)">{{ meta?.focus.all_on }}</a-button>
          <a-button @click="itemsAll(false)">{{ meta?.focus.all_off }}</a-button>
          <span class="item-count" data-kind="data">{{ items.rows.filter((r) => r.on).length }} / {{ items.rows.length }}</span>
        </template>
        <span class="grow" />
        <a-button @click="items.open = false">{{ meta?.focus.cancel }}</a-button>
        <a-button type="primary" @click="itemsOk">{{ meta?.focus.ok }}</a-button>
      </div>
    </a-modal>

    <a-modal :open="picker.open" :title="picker.title" :footer="null" centered destroy-on-close @cancel="pickerCancel">
      <div class="picker-head" data-kind="data">{{ picker.head }}</div>
      <ul class="picker">
        <li v-for="r in picker.rows" :key="r.id" :class="{ on: picker.chosen.includes(r.id) }" data-kind="data"
            @click="(ev: MouseEvent) => pickerToggle(r.id, ev)" @dblclick="pickerOk">{{ r.label }}</li>
      </ul>
      <div class="keys">
        <a-button type="primary" @click="pickerOk">{{ meta?.pick_ok }}</a-button>
        <a-button @click="pickerCancel">{{ zh.name.cancel }}</a-button>
      </div>
    </a-modal>

    <FilePreview :file="preview?.file ?? null" :src="preview?.src" :page="preview?.page" :highlight="preview?.highlight"
                 :rects="preview?.rects" @close="preview = null" @highlighted="onHighlighted" />
  </div>
</template>

<style scoped>
.check {
  height: 100%;
  box-sizing: border-box;
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.page-title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
  flex: 1;
}

.summary,
.filter {
  color: var(--text-secondary);
}

.boxes {
  display: flex;
  gap: 10px;
  overflow-x: auto;
  flex: none;
  height: calc(196px * var(--font-scale, 1));
}

.box {
  flex: 0 0 calc(280px * var(--font-scale, 1));
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 10px;
  border: 1px dashed var(--border-ctrl);
  border-radius: var(--radius-card);
  background: var(--bg-card);
  overflow: hidden;
  cursor: pointer;
}

/* 屏顶屏底两条「丢掉」（同电脑版 ui/widgets/discard_zones.py）：只在拖着框里那一行时露出来 */
.discard {
  position: fixed;
  left: 0;
  right: 0;
  height: 56px;
  z-index: 1500;
  display: grid;
  place-items: center;
  background: var(--state-errorSoft);
  color: var(--text-primary);
  border: 2px dashed var(--state-error);
  box-sizing: border-box;
  font-weight: 600;
}

.discard.top {
  top: 0;
}

.discard.bottom {
  bottom: 0;
}

.discard.on {
  background: var(--state-errorBg);
  color: var(--text-onDanger);
}

.file.moving {
  opacity: 0.5;
}

.box.drag {
  border: 2px solid var(--accent-primary);
  background: var(--bg-active);
}

.box-title {
  display: flex;
  gap: 6px;
  font-weight: 600;
}

.box.drag .box-title {
  color: var(--accent-primary);
}

.role {
  color: var(--text-secondary);
  font-weight: normal;
}

.files {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  flex: 1;
  cursor: default;
  user-select: none;
  outline: none;
}

.files:focus-visible {
  outline: 1px solid var(--accent-primary);
  outline-offset: -1px;
}

.file {
  padding: 2px 4px;
  border-radius: var(--radius-chip);
}

/* 选中的那几行（2026-11-28 多选）：同报告与「从这一单的文件里选」那张清单选中的颜色 */
.file.on {
  background: var(--table-sel);
}

.file-main {
  display: flex;
  align-items: center;
  gap: 4px;
}

.file-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file .remove {
  visibility: hidden;
  width: 24px;
  height: 24px;
}

.file:hover .remove {
  visibility: visible;
}

.note,
.box-state {
  color: var(--text-secondary);
  font-size: 0.875rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sheets {
  border: 0;
  background: transparent;
  color: var(--accent-primary);
  padding: 0;
  cursor: pointer;
  font-size: 0.875rem;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.empty {
  flex: 1;
}

.bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.key-label {
  color: var(--text-secondary);
}

.key-box {
  min-width: 160px;
}

.report {
  flex: 1;
  min-height: 0;
  overflow: auto;
  background: var(--bg-panel);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
}

.report:focus {
  outline: none;
}

.report-head {
  position: sticky;
  top: 0;
  padding: 6px 12px;
  background: var(--table-header);
  border-bottom: 1px solid var(--border-subtle);
  font-weight: 600;
}

.line {
  padding: 4px 12px;
  white-space: pre-wrap;
  word-break: break-all;
  user-select: text;
}

.line:nth-child(even) {
  background: var(--table-rowAlt);
}

.line.finding {
  cursor: pointer;
}

.line.on {
  background: var(--table-sel);
}

.picker-head {
  color: var(--text-secondary);
  margin-bottom: 6px;
}

/* 「核对要求」那一格与「核对项」那一扇（2026-11-04） */
.focus {
  flex: none;
}

.item-aspects {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin-bottom: 8px;
}

.item-search {
  margin-bottom: 6px;
}

.item-table {
  max-height: 50vh;
  overflow: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
}

.item-row {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(64px, 1fr);
  grid-template-columns: 32px;
  gap: 6px;
  padding: 3px 8px;
  align-items: center;
  cursor: pointer;
}

.item-row.head {
  position: sticky;
  top: 0;
  background: var(--table-header);
  color: var(--text-secondary);
  cursor: default;
}

.item-row span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-count {
  color: var(--text-secondary);
  align-self: center;
}

.keys .grow {
  flex: 1;
}

.picker {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 50vh;
  overflow: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
}

.picker li {
  padding: 4px 10px;
  cursor: pointer;
  user-select: none;
}

.picker li.on {
  background: var(--table-sel);
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}
</style>
