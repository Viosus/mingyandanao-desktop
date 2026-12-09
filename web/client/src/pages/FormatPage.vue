<!-- 整理页（2026-10-27 网页版第 5 期），照电脑版 activity/format_activity.py：三栏（4 : 3 : 4）。
     - 左「要转的文件」：拖进来 / Ctrl+V / 点框的菜单（从这一单的文件里选（含云端）/ 从电脑上选 / 清空这个框）、资源页拖来或复制来的库里的文件；
       每一份一行：名字（悬停是判出来的档）、工作簿多于一张表时勾哪几张、PDF 多于一页时选哪几页（平铺窗）、悬停出来的叉；按住一行拖到
       上下两条「丢掉」带子上就拿掉。框底下「临时信息」小框（当一份来源，不存库、不上云；AI 收件箱读到的资料带进来的那一段人动过就不再碰）。
     - 中「确认转换」（按图上的比例回显过一次就写「按 1:5 转换」）、在转的那一条的「停止」、「转成什么格式」六选一、下面那个框（没得选就整个藏起来，
       名字跟着目标变）、「其他」时多一个「当版式的空白表」框、放进来的是 Excel 料单时「存为本单料单」、常驻的「转换规则」。
     - 右：转换队列（每一条一行：名字、状态、在转的那一条走到哪一步；待补 N 格的点一下补；右键 对照 / 停止 / 拿掉）、「转出来的文件」
       （时间 / 格式 / 文件名，双击：Excel 进 Excel 编辑页改、别的预览或下载；右键 下载 / 修改 / 改名 / 从列表里拿掉 / 对照 / 录入 ERP…）、
       下面「修改」「改名」两颗（打在选中的那一份上，只有一份不用选）与一颗「存进文件夹」（2026-11-23，同电脑版：原先中间
       「放进云文件夹」与这里的「存进云文件夹」并成这一颗）：存的是页面上此刻的全部——框里的文件加转出来的每一份，点了弹三项——
       存进本单（没有当前单灰着）/ 存进已有文件夹（挑一单）/ 新建文件夹（填几格）；存成了那一单钉成这一页的当前单。
     - 底下一行：这一下的结果。
     2026-11-05 网页版对齐电脑版：拖到页面任何地方 = 放进「要转的文件」（文件夹摊平成里面的单据，`format/folder` 照电脑版那一套口径挑）；
     框里的几行能多选（2026-11-28，照资源管理器，composables/fileSelection）：单击只选中这一行、Ctrl / Shift 点加选、点标题或空白处清掉选中并弹框的菜单，
     框有焦点时 Ctrl+A 全选、Delete 拿掉选中的、Esc 清掉；右键「下载」「拿掉」打在选中的那几行上；按住选中的一行拖 = 拖选中的全部；
     按住一行拖到桌面 = 下载（只拖一行时）；「临时信息」里 Ctrl+V 文件也放进框；「当版式的空白表」能勾工作表、
     收「要转的文件」里拖过来的那一行、指针停在上面时 Ctrl+V 本机文件放进它；队里转完了 / 没转成的也能拿掉、双击转好了的打开第一份、
     「停止」点了写「正在停…」灰着；「转出来的文件」右键多 复制「X」/ 复制整行 / 全选 / 问 AI。
     判据全是服务端照电脑版 bll/formats/planner 给的（能选哪几条、为什么转不了、走哪条出口），字全是服务端照 bll/widgets/format_text 给的；
     这里只摆、只把人点的交过去。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, errorText } from '../api'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import FilePreview from '../components/FilePreview.vue'
import IconButton from '../components/IconButton.vue'
import PdfPagesDialog from '../components/PdfPagesDialog.vue'
import StateLine from '../components/StateLine.vue'
import CompareDialog from '../components/format/CompareDialog.vue'
import FolderPickerDialog, { type FolderWords } from '../components/format/FolderPickerDialog.vue'
import MissingInfoDialog, { type MissingPage } from '../components/format/MissingInfoDialog.vue'
import OutsourceConfirmDialog, { type OutsourceAnswer, type OutsourceChoice } from '../components/OutsourceConfirmDialog.vue'
import PdfRotateDialog, { type RotateAsk, type RotateWords } from '../components/format/PdfRotateDialog.vue'
import ReviewDialog from '../components/format/ReviewDialog.vue'
import RulesDialog, { type RulesPayload } from '../components/format/RulesDialog.vue'
import { askAi, giveSourcesToChat } from '../chat/chatState'
import { handSourcesToCheck } from './checkState'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { useFileSelection } from '../composables/fileSelection'
import { askChoice, askConfirm, askForm, askText } from '../dialogs'
import { downloadSource, setDownloadUrl, sourceUrl } from '../files'
import { followJob } from '../jobs'
import { LIBRARY_MIME, libraryFilesIn } from '../libraryClipboard'
import { zh } from '../locale/zh-CN'
import { can, session } from '../session'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'
import type { MenuEntry, PreviewTarget } from '../types'
import { dropStaged, filesIn, filesInDeep, pickFiles, skippedByName, uploadEach, uploadFiles, type DroppedFolder } from '../uploads'
import { formatHandoff, formatState as fs, type FmtSource } from './formatState'
import { isBuilt } from './registry'
import { resourcesState } from './resourcesState'

const BOXFILE_MIME = 'application/x-brain-formatfile'
/** 「要转的文件」那个框在多选里的键（`useFileSelection`，2026-11-28） */
const SRC_BOX = 'src'

interface Meta {
  page_title: string
  targets: { value: string; label: string }[]
  names: Record<string, string>
  product_columns: string[]
  sheets_all: string
  sheets_some: string
  source_menu: { key: string; label: string }[]
  queue_menu: { key: string; label: string }[]
  product_menu: { key: string; label: string }[]
  /** 「存进文件夹」点了弹的那几项（存进本单 / 存进已有文件夹 / 新建文件夹；2026-11-23 起整理页只有这一颗；岗位不许的不摆） */
  products_folder_menu: { key: string; label: string }[]
  drawings_pdf_choices: { value: string; label: string }[]
  rules_window: { columns: string[]; tabs: { key: string; label: string }[] }
  rotate: RotateWords
  said: Record<string, string>
  /** 一份最多多大（超过的先不传）与文件夹里先不传的那几个名字模式（2026-11-09，同核对页） */
  upload_max_bytes?: number
  folder_skip?: string[]
}

interface SyncState {
  options: { value: string; label: string; ok: boolean }[]
  option: string
  option_label: string
  show_option: boolean
  blocked: string
  confirm: string
  table: { count: number; reviewed: boolean; note: string } | null
  save_material: boolean
  template: boolean
  table_said: string
  known: string[]
  busy: boolean
}

interface QueueJob {
  seq: number
  name: string
  state: string
  state_text: string
  marks: { name: string; mark: string }[]
  said: string
  progress: string
  open: boolean
  tone: string
  products: string[]
  can_compare: boolean
  can_stop: boolean
  can_drop: boolean
  /** 人按过「停止」、这一条还在转（键上写「正在停…」、灰着） */
  stopping: boolean
}

interface Product {
  id: string; src: string; name: string; label: string; time: string; job: number | null; erp: boolean
  /** 是不是 .xlsx（能在 Excel 编辑页改，2026-11-23） */
  xlsx?: boolean
  /** 2026-11-14：完整时间（悬停）、折掉几份共同开头的名字（那一格摆它）、是不是最新那一批（加粗）；`name` 照旧是真文件名 */
  when?: string; shown?: string; newest?: boolean
}

interface Ctx { order_id: number | null; line: string; who: string; said?: string }

interface Entry { src: string; name: string; kind: string; zh: string; pages: number; sheets: string[] }

const route = useRoute()
const router = useRouter()
const meta = ref<Meta | null>(null)
const ctx = ref<Ctx>({ order_id: null, line: '', who: '' })
const st = ref<SyncState | null>(null)
const jobs = ref<QueueJob[]>([])
const products = ref<Product[]>([])
const picked = ref<string[]>([])
const dragOn = ref(false)
/** 拖着文件经过这一页（不在框上也算：放下去同放进「要转的文件」，同电脑版 on_files_dropped） */
const pageDragOn = ref(false)
const tplOn = ref(false)
/** 指针停在「当版式的空白表」那个框上（Ctrl+V 本机文件放进那个框，同电脑版 paste_files 的 underMouse） */
const tplHover = ref(false)
/** 点了「停止」的那一条（服务端下一次报 stopping 之前键上先写「正在停…」） */
const stopAsked = ref<number | null>(null)
const rootEl = ref<HTMLElement | null>(null)
const srcBoxEl = ref<HTMLElement | null>(null)
/** 正被拖着的那几行（按住选中的一行拖 = 选中的全部，按住没选中的一行只拖它；2026-11-28 多选） */
const moving = ref<string[] | null>(null)
const discardOn = ref<'top' | 'bottom' | null>(null)
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
/** 框里那几行的多选（2026-11-28 用户「所有文件列表都需要可以多选」，照资源管理器） */
const fileSel = useFileSelection(() => ({ [SRC_BOX]: fs.sources.map((s) => s.src) }))
const picker = ref({ open: false, rows: [] as { id: number; name: string; label: string }[], chosen: [] as number[], head: '' })
const pagesFor = ref<FmtSource | null>(null)
const rotate = ref<{ open: boolean; asks: RotateAsk[]; i: number; answers: Record<string, Record<string, number>> }>(
  { open: false, asks: [], i: 0, answers: {} })
const reviewOpen = ref(false)
/** 等人补的那一条里的一份：缺的格，外协单那一条另带确认窗要摆的那一份（2026-11-23） */
type AskPage = MissingPage & { outsource?: OutsourceChoice | null }
const missing = ref<{ open: boolean; seq: number; pages: AskPage[]; i: number; answers: Record<string, unknown> }>(
  { open: false, seq: 0, pages: [], i: 0, answers: {} })
/** 外协单的确认窗（勾哪几片外协、补外协厂家与单价）：排在这一份的缺漏确认窗后面；没有要补的格就直接开它 */
const outsourceBox = ref<{ open: boolean; choice: OutsourceChoice | null }>({ open: false, choice: null })
const compare = ref<{ open: boolean; title: string; originals: { src: string; name: string }[]; products: { src: string; name: string }[]; notes: string }>(
  { open: false, title: '', originals: [], products: [], notes: '' })
const rules = ref<{ open: boolean; payload: RulesPayload | null }>({ open: false, payload: null })
const preview = ref<{ file: PreviewTarget; src: string } | null>(null)
const scaleNote = ref('')
/** 「存进文件夹」（2026-11-23 起只有这一颗）：挑文件夹那一扇开着没有、上一趟还在跑没有 */
const folderPick = ref(false)
const packing = ref(false)
/** 「发送到 ▸ 云文件夹…」（2026-12-07）：这一趟只存这几份（框里的来源 / 转出来的编号）；null = 「存进文件夹」存全部 */
const sendOnly = ref<{ sources: string[]; products: string[] } | null>(null)

let pollTimer = 0
let syncSeq = 0
let blockedShown = ''
let transfer = ''
let pendingConvert: Record<string, unknown> | null = null

const names = computed(() => meta.value?.names ?? {})
const pageTitle = computed(() => session.shell?.pages?.format || meta.value?.page_title || '')
const running = computed(() => jobs.value.find((j) => j.state === 'running') || null)
/** 在转的那一条正在停（同电脑版 `_stop_job`：键写「正在停…」、灰着，转完收起） */
const stopping = computed(() => !!running.value && (running.value.stopping || stopAsked.value === running.value.seq))
/** 「转出来的文件」（2026-11-14，摆法只在服务端 `format_text`）：最新的一批在最上面、加粗；时间只写时分秒、文件名折掉几份共同的开头，
 *  完整时间与真文件名在悬停 */
const productRows = computed(() => products.value.map((p) => ({
  id: p.id, values: [p.time, p.label, p.shown || p.name], tips: [p.when || p.time, p.label, p.name], strong: !!p.newest })))
/** 第二个框里选中那一条在下拉里的值：空串那几条（不指定 / 图纸清单 / 原样纯文字、灰着的版式）各占一个占位值 */
const optionValue = computed(() => {
  const opts = st.value?.options ?? []
  const cur = st.value?.option ?? ''
  if (cur) return cur
  const i = opts.findIndex((o) => !o.value && o.ok)
  return i >= 0 ? `__blank${i}` : undefined
})

function fill(t: string, vals: Record<string, string | number>): string {
  let out = t || ''
  for (const [k, v] of Object.entries(vals)) out = out.split(`{${k}}`).join(String(v))
  return out
}

function say(text: string, bad = false) {
  fs.hint = text
  fs.bad = bad
}

function openMenu(ev: MouseEvent, items: MenuEntry[], on: (k: string) => void) {
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on }
}

// ================================================================ 当前单与 AI 收件箱带进来的资料

async function loadContext() {
  const q = new URLSearchParams()
  const pin = fs.pinned
  if (pin && pin.base === (resourcesState.openFolder ?? null)) q.set('order_id', String(pin.orderId))
  else if (pin) fs.pinned = null
  if (resourcesState.openFolder) q.set('folder', String(resourcesState.openFolder))
  if (resourcesState.filters.order_no) q.set('order_no', resourcesState.filters.order_no)
  try {
    const got = await api<Ctx>(`format/context?${q.toString()}`)
    if (got.said) {
      say(got.said, true)
      fs.pinned = null
    }
    const changed = got.order_id !== ctx.value.order_id
    ctx.value = got
    if (changed) void carry()
  } catch {
    ctx.value = { order_id: null, line: '', who: '' }
  }
}

const ctxLine = computed(() => {
  const base = ctx.value.line
  return fs.review && fs.reviewOid === ctx.value.order_id ? `${base}　${fs.review}` : base
})

/** 当前单换了：这一单收件箱读到的资料换进临时信息（同电脑版 _apply_carry：人动过放进去的那一段，这一单不再往里放） */
async function carry() {
  const oid = ctx.value.order_id
  if (oid === null) {
    applyCarry(null, '')
    fs.review = ''
    fs.reviewOid = null
    return
  }
  try {
    const started = await api<{ job_id: string }>('format/carry', { method: 'POST', body: { order_id: oid } })
    followJob<{ order_id: number; block: string; review: string }>(started.job_id, {
      done: (r) => {
        if (!r || ctx.value.order_id !== r.order_id) return
        applyCarry(r.order_id, r.block || '')
        fs.review = r.review || ''
        fs.reviewOid = r.order_id
      },
    })
  } catch {
    // 没算成（连不上库）：框里摆着的什么都不换
  }
}

function applyCarry(oid: number | null, block: string) {
  const cur = fs.notes
  let prev = fs.carried
  if (prev && !cur.includes(prev)) {
    if (fs.carriedOid !== null && !fs.carryDropped.includes(fs.carriedOid)) fs.carryDropped.push(fs.carriedOid)
    prev = ''
    fs.carried = ''
    fs.carriedOid = null
  }
  if (oid !== null && fs.carryDropped.includes(oid)) block = ''
  let next = cur
  if (prev) {
    const i = cur.indexOf(prev)
    const before = cur.slice(0, i)
    let after = cur.slice(i + prev.length)
    if (!block && after.startsWith('\n')) after = after.slice(1)
    next = before + block + after
  } else if (block) {
    next = block + (cur.trim() ? '\n' + cur : '')
  }
  fs.carried = block && next.includes(block) ? block : ''
  fs.carriedOid = fs.carried ? oid : null
  if (next !== cur) fs.notes = next
}

// ================================================================ 框里的东西

function body(extra: Record<string, unknown> = {}) {
  return {
    sources: fs.sources.map((s) => ({ src: s.src, name: s.name, sheets: s.pickSheets, pages: s.pickPages })),
    notes: fs.notes,
    carried: fs.carried,
    target: fs.target,
    option: fs.option,
    keep: fs.keep,
    order_id: ctx.value.order_id,
    template: fs.template?.src || '',
    template_sheets: fs.template?.pickSheets ?? null,
    template_kind: fs.templateKind,
    ...extra,
  }
}

function ownNotes(): string {
  let text = fs.notes.trim()
  const carried = fs.carried.trim()
  if (carried && text.includes(carried)) text = text.replace(carried, '').trim()
  return text
}

/** 两个框、闸门、确认键。改了框、换了目标、勾了表都走这一条（服务端毫秒级）。`acted`：人刚动过——转不了就把原因写上 */
async function sync(acted = true) {
  const mine = ++syncSeq
  try {
    const got = await api<SyncState>('format/sync', { method: 'POST', body: body() })
    if (mine !== syncSeq) return
    st.value = got
    fs.option = got.option
    // 服务进程重启过：记着的那几份不在了，照原来的样子再放一次（库里的照编号重新取回来）
    const lost = fs.sources.filter((s) => !got.known.includes(s.src))
    if (lost.length) {
      fs.sources = fs.sources.filter((s) => got.known.includes(s.src))
      const lib = lost.filter((s) => s.src.startsWith('lib-'))
      if (lib.length) void addSources(lib.map((s) => ({ src: s.src, name: s.name })))
    }
    if (got.table_said) say(got.table_said)
    if (got.blocked && (fs.sources.length || ownNotes()) && acted) {
      blockedShown = got.blocked
      say(got.blocked)
    } else if (!got.blocked && blockedShown && fs.hint === blockedShown) {
      blockedShown = ''
      say('')
    }
    if (!got.confirm.startsWith(names.value.confirm || '')) scaleNote.value = ''
  } catch (err) {
    if (mine === syncSeq) say(errorText(err), true)
  }
}

/** `tail`：接在结果后面的那几句（几份没传上去的点名与原因，2026-11-09）；有它时提示条按出错的样子摆 */
async function addSources(items: { src: string; name: string }[], note = '', tail = ''): Promise<void> {
  const known = new Set(fs.sources.map((s) => s.src))
  const fresh = items.filter((s) => !known.has(s.src))
  if (!fresh.length) {
    if (tail) say([note, tail].filter(Boolean).join('　'), true)
    return
  }
  try {
    const got = await api<{ entries?: Entry[]; said?: string; job_id?: string }>('format/add',
      { method: 'POST', body: { sources: fresh } })
    if (got.job_id) {
      followJob<{ entries: Entry[]; said: string }>(got.job_id, {
        progress: (d) => {
          if (!d.verb) return
          if (!transfer) transfer = startTransfer()
          reportTransfer(transfer, Number(d.done) || 0, Number(d.total) || 0, String(d.label || ''), String(d.verb || ''))
        },
        done: (r) => {
          if (transfer) endTransfer(transfer)
          transfer = ''
          if (r) take(r.entries || [], r.said || '', note, tail)
        },
        error: (message) => {
          if (transfer) endTransfer(transfer)
          transfer = ''
          say([message, tail].filter(Boolean).join(' '), true)
        },
      })
    } else take(got.entries || [], got.said || '', note, tail)
  } catch (err) {
    say([errorText(err), tail].filter(Boolean).join(' '), true)
  }
}

function take(entries: Entry[], said: string, note = '', tail = '') {
  const known = new Set(fs.sources.map((s) => s.src))
  for (const e of entries) {
    if (known.has(e.src)) continue
    fs.sources.push({ src: e.src, name: e.name, kind: e.kind, zh: e.zh, pages: e.pages || 0, sheets: e.sheets || [],
      pickSheets: null, pickPages: null })
  }
  say([note, said, tail].filter(Boolean).join('　'), Boolean(tail))
  void sync(false).then(() => {
    if (st.value?.blocked && fs.sources.length) {
      say([note, said, tail, st.value.blocked].filter(Boolean).join('　'), Boolean(tail))
    }
  })
}

/** 交文件时先不传超过上限的那几份（服务端 meta 给的上限与那一句原因，同核对页 `uploadLimit`） */
function uploadLimit(): { maxBytes?: number; tooLarge?: string } {
  return { maxBytes: meta.value?.upload_max_bytes, tooLarge: meta.value?.said.too_large }
}

/** 「X」没传上去：原因（同核对框那一句，服务端 meta 给的样子） */
function uploadFailed(name: string, why: string): string {
  return fill(meta.value?.said.upload_failed || '', { name, why })
}

/** 一份一份交（2026-11-09，同核对页）：原先几份一起交，一份没交成（超过上传上限、断网）整批都不进框、也不说是哪一份。
 *  现在交成的照放进框，没交成的点名说原因 */
async function uploadInto(files: File[], pasted = false) {
  if (!files.length) return
  try {
    const { staged, failed } = await uploadEach(files, { pasted, ...uploadLimit() })
    const bad = failed.map((x) => uploadFailed(x.file.name, x.why)).join(' ')
    if (staged.length) await addSources(staged.map(({ staged: s }) => ({ src: `staged-${s.token}`, name: s.name })), '', bad)
    else if (bad) say(bad, true)
  } catch (err) {
    say(errorText(err), true)
  }
}

/** 拖进来的文件与文件夹（文件夹照电脑版摊平成里面的单据：文件一份份交进暂存，哪几份算单据由服务端 `format/folder` 照
 *  `scanner.scan_uploaded` 挑，同电脑版 `from_files.expand_paths`）一起放进框；文件夹那一句（`folder_note`）接在结果前面 */
async function takeDropped(got: Promise<{ files: File[]; folders: DroppedFolder[] }>) {
  try {
    const { files, folders } = await got
    const items: { src: string; name: string }[] = []
    const notes: string[] = []
    const bad: string[] = []
    if (files.length) {
      const { staged, failed } = await uploadEach(files, uploadLimit())
      items.push(...staged.map(({ staged: s }) => ({ src: `staged-${s.token}`, name: s.name })))
      bad.push(...failed.map((x) => uploadFailed(x.file.name, x.why)))
    }
    for (const f of folders) {
      // 文件夹一份一份传（2026-11-09，同核对页 `uploadFolderItems`）：名字对得上服务端跳过的模式（CAD 的 .bak 自动备份、
      // 锁文件）先不传、超过上传上限的先不传，传不上的点名说原因、不拦别的；传成的交给 format/folder 挑，它没成就删掉那几份
      const skip = meta.value?.folder_skip ?? []
      const wanted = f.files.filter((x) => !skippedByName(x.rel.split('/').pop() || x.file.name, skip))
      const { staged, failed } = await uploadEach(wanted.map((x) => x.file), uploadLimit())
      bad.push(...failed.map((x) => uploadFailed(wanted[x.index].rel || x.file.name, x.why)))
      const entries = staged.map(({ index, staged: s }) => ({ token: s.token, rel: wanted[index].rel || s.name }))
      try {
        const kept = await api<{ keep: { token: string; name: string }[]; note: string }>('format/folder',
          { method: 'POST', body: { folder: f.name, entries } })
        items.push(...kept.keep.map((k) => ({ src: `staged-${k.token}`, name: k.name })))
        if (kept.note) notes.push(kept.note)
      } catch (err) {
        void dropStaged(staged.map((x) => x.staged))
        bad.push(errorText(err))
      }
    }
    const note = notes.join('；')
    if (items.length) await addSources(items, note, bad.join(' '))
    else if (note || bad.length) say([note, ...bad].filter(Boolean).join(' '), bad.length > 0)
  } catch (err) {
    say(errorText(err), true)
  }
}

function carries(ev: DragEvent): boolean {
  if (productDrag.value) return false          // 自己「转出来的文件」里拖出去的那几份不收回自己的框
  const types = Array.from(ev.dataTransfer?.types || [])
  return types.includes('Files') || types.includes(LIBRARY_MIME)
}

/** 拖着经过这一页：哪儿都收（落在框上与落在页面空白处一样，同电脑版 on_files_dropped / on_library_files_dropped）；
 *  指着「要转的文件」那个框时那个框亮，别处是整页亮 */
function onPageDragOver(ev: DragEvent) {
  if (!carries(ev)) return
  ev.preventDefault()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
  const inBox = !!srcBoxEl.value?.contains(ev.target as Node)
  dragOn.value = inBox
  pageDragOn.value = !inBox
}

function onPageDragLeave(ev: DragEvent) {
  const to = ev.relatedTarget as Node | null
  if (to && rootEl.value?.contains(to)) return
  dragOn.value = false
  pageDragOn.value = false
}

function onDrop(ev: DragEvent) {
  dragOn.value = false
  pageDragOn.value = false
  if (!carries(ev)) return
  const lib = libraryFilesIn(ev.dataTransfer)
  if (lib.length) {
    ev.preventDefault()
    void addSources(lib.map((r) => ({ src: `lib-${r.id}`, name: r.name })))
    return
  }
  ev.preventDefault()
  // 拖进来的条目要在这一下里取下（过了这个事件 DataTransfer 就空了），文件夹里有什么接着慢慢读
  void takeDropped(filesInDeep(ev.dataTransfer))
}

/** Ctrl+V：同拖进「要转的文件」框（库里的按编号取回，本机文件交进暂存）。在「临时信息」里打字时剪贴板上是文件 / 库里的文件也放进框
 *  （同电脑版那个小框 `ChatInput`：粘的是文件就交文件、不插一段字），是字照常粘进去；别的输入框里不管。
 *  指针停在「当版式的空白表」那个框上时，本机文件放进那个框（同电脑版 `paste_files` 的 underMouse；库里的照旧进「要转的文件」） */
function onPaste(ev: ClipboardEvent) {
  const t = ev.target as HTMLElement | null
  const inNotes = !!t?.closest?.('#format-notes') || t?.id === 'format-notes'
  if (t && !inNotes && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  const lib = libraryFilesIn(ev.clipboardData)
  if (lib.length) {
    ev.preventDefault()
    void addSources(lib.map((r) => ({ src: `lib-${r.id}`, name: r.name })))
    return
  }
  const { files, pastedImage } = filesIn(ev.clipboardData, { paste: true })
  if (!files.length) return
  ev.preventDefault()
  if (!inNotes && !pastedImage && tplHover.value && st.value?.template) {
    void uploadTemplate(files)
    return
  }
  void uploadInto(files, pastedImage)
}

async function dropStagedOf(gone: FmtSource[]) {
  const staged = gone.filter((s) => s.src.startsWith('staged-'))
    .map((s) => ({ token: s.src.slice('staged-'.length), name: s.name, size: 0 }))
  if (staged.length) await dropStaged(staged)
}

/** 拿掉框里的几份（叉、右键「拿掉」、Delete、拖到「丢掉」）：几份一起拿也只同步一次 */
function removeSources(srcs: string[]) {
  const drop = new Set(srcs)
  const gone = fs.sources.filter((s) => drop.has(s.src))
  if (!gone.length) return
  fs.sources = fs.sources.filter((s) => !drop.has(s.src))
  void dropStagedOf(gone)
  void sync()
}

function clearBox() {
  if (!fs.sources.length) return
  const gone = fs.sources
  fs.sources = []
  void dropStagedOf(gone)
  void sync()
}

/** 按住框里一行拖起来（同电脑版 `check_drop_box.drag_mime`：系统级的文件 + 本应用自己那一条）：拖到屏顶屏底「丢掉」= 拿掉、
 *  拖到「当版式的空白表」= 挪过去、拖到桌面 / 资源管理器的文件夹 = 下载那一份（Chrome / Edge 认 DownloadURL） */
function onFileDragStart(ev: DragEvent, s: FmtSource) {
  if (!ev.dataTransfer) return
  const keys = fileSel.dragKeys(SRC_BOX, s.src)
  ev.dataTransfer.setData(BOXFILE_MIME, s.src)
  // 拖到桌面 = 下载只认一份（浏览器的 DownloadURL 只收一个）：拖着几行时不带它
  if (keys.length === 1) setDownloadUrl(ev.dataTransfer, sourceUrl(s.src), s.name)
  ev.dataTransfer.effectAllowed = 'copyMove'
  moving.value = keys
}

/** 几份一份一份下载（浏览器自己会问存到哪儿）；一份没下成就说原因、接着下别的 */
async function downloadSources(rows: FmtSource[]) {
  for (const s of rows) {
    try {
      await downloadSource(s.src, s.name)
    } catch (err) {
      say(errorText(err), true)
    }
  }
}

/** 框里一行的右键（同电脑版 `CheckDropBox.show_file_menu`「另存为…」：网页上是下载，浏览器自己会问存到哪儿）：
 *  点在没选中的那一行上先只选它，菜单打在选中的那几行上（2026-11-28 多选），外加「拿掉」 */
function fileMenu(ev: MouseEvent, s: FmtSource) {
  fileSel.ensure(SRC_BOX, s.src)
  const keys = fileSel.picks(SRC_BOX)
  const rows = fs.sources.filter((x) => keys.includes(x.src))
  const n = rows.length
  // 2026-12-07 第 9 条（同电脑版 CheckDropBox 的 preview_handler / send_handler）：「预览」只一份时点得动；「发送到」那几项
  const items: MenuEntry[] = [
    { key: 'preview', label: zh.name.preview, disabled: n !== 1 },
  ]
  const send = sendEntries(rows.map((x) => ({ src: x.src, name: x.name })))
  if (send.length) items.push({ key: 'send', label: zh.name.sendTo, disabled: !n, children: send })
  items.push(
    { key: 'download', label: n > 1 ? zh.name.downloadN(n) : zh.name.download },
    { key: 'sep', label: '', divider: true },
    { key: 'remove', label: n > 1 ? zh.name.takeOutN(n) : zh.name.takeOut },
  )
  openMenu(ev, items, (key) => {
    if (key === 'preview' && n === 1) previewSource(rows[0])
    else if (key === 'download') void downloadSources(rows)
    else if (key === 'remove') removeSources(rows.map((x) => x.src))
    else runSend(key, rows.map((x) => ({ src: x.src, name: x.name })), false)
  })
}

// ---- 预览、发送到（2026-12-07 第 9 条：「整理需要有文件预览」「文件在应用里来回转」，同电脑版 format_activity） ----

/** 框里一份在页面上预览（同「转出来的文件」那一份：PDF / 图片 / 表格 / 文字在应用里看，别的下载） */
function previewSource(s: { src: string; name: string }) {
  const kind = previewOf(s.name)
  if (kind === 'download') {
    void downloadSources([s as FmtSource])
    return
  }
  preview.value = { file: { id: 0, file_name: s.name, preview: kind }, src: s.src }
}

/** 「发送到」那几项：核对框 1 / 2、明言AI、云文件夹…（岗位用不了的那一项不摆） */
function sendEntries(rows: { src: string; name: string }[]): MenuEntry[] {
  const out: MenuEntry[] = []
  if (isBuilt('check') && can('check')) {
    for (const n of [1, 2]) out.push({ key: `send-check${n}`, label: zh.name.sendTargetCheck(n), disabled: !rows.length })
  }
  if (isBuilt('chat') && can('chat')) out.push({ key: 'send-chat', label: zh.name.sendTargetChat, disabled: !rows.length })
  out.push({ key: 'send-folder', label: zh.name.sendTargetFolder, disabled: !rows.length || packing.value })
  return out
}

/** 点了「发送到」里的一项。`products`：打在「转出来的文件」上（存进云文件夹时只带这几份转出来的、不带框里的） */
function runSend(key: string, rows: { src: string; name: string }[], products: boolean, ids: string[] = []) {
  if (!rows.length) return
  if (key === 'send-check1' || key === 'send-check2') {
    handSourcesToCheck(key === 'send-check1' ? 1 : 2, rows)
    void router.push({ name: 'check' })
  } else if (key === 'send-chat') {
    void giveSourcesToChat(rows)
  } else if (key === 'send-folder') {
    sendOnly.value = products ? { sources: [], products: ids } : { sources: rows.map((r) => r.src), products: [] }
    folderPick.value = true
  }
}

function onFileDragEnd() {
  moving.value = null
  discardOn.value = null
}

function onDiscardOver(ev: DragEvent, where: 'top' | 'bottom') {
  if (!moving.value?.length || !ev.dataTransfer?.types.includes(BOXFILE_MIME)) return
  ev.preventDefault()
  ev.dataTransfer.dropEffect = 'move'
  discardOn.value = where
}

function onDiscardDrop(ev: DragEvent) {
  const srcs = moving.value ?? []
  discardOn.value = null
  moving.value = null
  if (!srcs.length) return
  ev.preventDefault()
  removeSources(srcs)
}

/** 点框的标题或空白处：清掉选中、弹框的菜单 */
function boxMenu(ev: MouseEvent) {
  fileSel.clear(SRC_BOX)
  const items: MenuEntry[] = []
  for (const m of meta.value?.source_menu ?? []) {
    if (m.key === 'paste') continue          // 浏览器不许从菜单里读剪贴板上的文件：Ctrl+V 收
    if (m.key === 'clear') items.push({ key: 'sep', label: '', divider: true })
    const disabled = (m.key === 'order' && ctx.value.order_id === null) || (m.key === 'clear' && !fs.sources.length)
    items.push({ key: m.key, label: m.label, disabled })
  }
  openMenu(ev, items, (key) => {
    if (key === 'order') void openPicker()
    else if (key === 'local') void pickFiles().then((files) => (files.length ? uploadInto(files) : undefined))
    else if (key === 'clear') clearBox()
  })
}

// ---- 从这一单的文件里选（含云端） ----

async function openPicker() {
  if (ctx.value.order_id === null) {
    say(meta.value?.said.no_current || '')
    return
  }
  try {
    const got = await api<{ rows: { id: number; name: string; label: string }[]; result?: string; who: string }>(
      `format/order_files?order_id=${ctx.value.order_id}`)
    if (!got.rows.length) {
      say(got.result || '')
      return
    }
    picker.value = { open: true, rows: got.rows, chosen: [got.rows[0].id], head: got.who }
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
  const { rows, chosen } = picker.value
  picker.value.open = false
  const got = rows.filter((r) => chosen.includes(r.id))
  if (got.length) void addSources(got.map((r) => ({ src: `lib-${r.id}`, name: r.name })))
}

// ---- 勾哪几张工作表、选哪几页 ----

function sheetText(s: FmtSource): string {
  if (s.sheets.length <= 1) return ''
  const want = s.sheets.filter((n) => (s.pickSheets || []).includes(n))
  if (!want.length) return fill(meta.value?.sheets_all || '', { n: s.sheets.length })
  return fill(meta.value?.sheets_some || '', { names: want.join('、'), n: s.sheets.length })
}

function sheetMenu(ev: MouseEvent, s: FmtSource) {
  const want = new Set(s.pickSheets && s.pickSheets.length ? s.pickSheets : s.sheets)
  openMenu(ev, s.sheets.map((n) => ({ key: n, label: n, checked: want.has(n) })), (key) => {
    const next = new Set(want)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    if (!next.size) return                 // 最后一张取不掉
    s.pickSheets = next.size === s.sheets.length ? null : s.sheets.filter((n) => next.has(n))
    void sync()
  })
}

function pageRuns(pages: number[]): string {
  const nums = Array.from(new Set(pages.map((i) => i + 1))).sort((a, b) => a - b)
  const runs: string[] = []
  let start = nums[0]
  let prev = nums[0]
  for (const n of nums.slice(1)) {
    if (n === prev + 1) {
      prev = n
      continue
    }
    runs.push(prev > start ? `${start}-${prev}` : String(start))
    start = prev = n
  }
  if (nums.length) runs.push(prev > start ? `${start}-${prev}` : String(start))
  return runs.join('、')
}

function pagesText(s: FmtSource): string {
  if (s.pages <= 1) return ''
  if (!s.pickPages || !s.pickPages.length) return zh.data.pagesAll(s.pages)
  return zh.data.pagesSome(pageRuns(s.pickPages), s.pages)
}

function onPagesPicked(pages: number[]) {
  const s = pagesFor.value
  pagesFor.value = null
  if (!s) return
  s.pickPages = pages.length && pages.length < s.pages ? pages : null
  scaleNote.value = ''
  void sync()
}

// ---- 「其他」那张空白表 ----

/** 空白表放进框里之后问它是什么单据（2026-11-13 用户：放进格式后自动弹出的小窗，确认这点并连上相应的 ai 规则）。
 *  点哪一项记哪个版式 key（「其他」= 空串 = 只带「都适用」的规则）；关掉 = 照原来那份 */
const TEMPLATE_KINDS = [
  { key: 'contract', label: zh.name.kindContract },
  { key: 'order', label: zh.name.kindOrder },
  { key: 'statement', label: zh.name.kindStatement },
  { key: 'detail', label: zh.name.kindDetail },
  { key: '', label: zh.name.kindOther },
]

async function askTemplateKind(name: string) {
  const kind = await askChoice({ title: zh.name.templateKindTitle, prompt: zh.data.templateKindAsk(name),
    options: TEMPLATE_KINDS, value: fs.templateKind || '' })
  if (kind !== null) fs.templateKind = kind
  void sync(false)
}

/** 放进「当版式的空白表」那个框（只装一份 xlsx；工作簿多于一张表时文件名下面那一格勾用哪一张，同电脑版那个框）。
 *  回放成了没有（服务端读得出这张空白表） */
function addTemplate(items: { src: string; name: string }[]): Promise<boolean> {
  if (!items.length) return Promise.resolve(false)
  return new Promise((resolve) => {
    const finish = (r: { entries?: Entry[]; said?: string; template_ok?: boolean }) => {
      const e = (r.entries || [])[0]
      const ok = !!(r.template_ok && e)
      fs.template = ok && e ? { src: e.src, name: e.name, kind: e.kind, zh: e.zh, pages: 0, sheets: e.sheets || [],
        pickSheets: null, pickPages: null } : null
      if (!ok) fs.templateKind = ''
      say(r.said || '', !ok)
      void sync(false)
      if (ok && e) void askTemplateKind(e.name)
      resolve(ok)
    }
    api<{ entries?: Entry[]; said?: string; job_id?: string; template_ok?: boolean }>('format/add',
      { method: 'POST', body: { sources: items.slice(-1), template: true } })
      .then((got) => {
        if (!got.job_id) {
          finish(got)
          return
        }
        followJob<{ entries: Entry[]; said: string; template_ok: boolean }>(got.job_id, {
          done: (r) => (r ? finish(r) : resolve(false)),
          error: (message) => {
            say(message, true)
            resolve(false)
          },
        })
      })
      .catch((err) => {
        say(errorText(err), true)
        resolve(false)
      })
  })
}

async function uploadTemplate(files: File[]) {
  if (!files.length) return
  try {
    const staged = await uploadFiles(files.slice(-1))
    void addTemplate(staged.map((s) => ({ src: `staged-${s.token}`, name: s.name })))
  } catch (err) {
    say(errorText(err), true)
  }
}

/** 「要转的文件」里一行拖到这个框上 = 挪过来（同电脑版两个框之间拖：放成了才从「要转的文件」里拿掉；
 *  暂存的那一份不删——这个框接着用它） */
async function moveToTemplate(src: string) {
  const s = fs.sources.find((x) => x.src === src)
  if (!s) return
  const ok = await addTemplate([{ src: s.src, name: s.name }])
  if (!ok) return
  fs.sources = fs.sources.filter((x) => x.src !== src)
  void sync(false)
}

function onTemplateDragOver(ev: DragEvent) {
  ev.preventDefault()
  ev.stopPropagation()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = ev.dataTransfer.types.includes(BOXFILE_MIME) ? 'move' : 'copy'
  tplOn.value = true
  dragOn.value = false
  pageDragOn.value = false
}

function onTemplateDrop(ev: DragEvent) {
  tplOn.value = false
  ev.preventDefault()
  ev.stopPropagation()
  if (ev.dataTransfer?.types.includes(BOXFILE_MIME)) {
    // 这个框只装一份：拖着几行过来也只挪按住的那一行
    const src = ev.dataTransfer.getData(BOXFILE_MIME) || moving.value?.[0] || ''
    moving.value = null
    discardOn.value = null
    if (src) void moveToTemplate(src)
    return
  }
  const lib = libraryFilesIn(ev.dataTransfer)
  if (lib.length) {
    void addTemplate(lib.map((r) => ({ src: `lib-${r.id}`, name: r.name })))
    return
  }
  const { files } = filesIn(ev.dataTransfer)
  void uploadTemplate(files)
}

async function pickTemplate() {
  const files = await pickFiles({ multiple: false, accept: '.xlsx' })
  void uploadTemplate(files)
}

/** 那个框里那一行的右键：下载（同「要转的文件」那一行；这个框只装一份，不多选） */
function templateMenu(ev: MouseEvent) {
  const tpl = fs.template
  if (!tpl) return
  openMenu(ev, [{ key: 'download', label: zh.name.download }], (key) => {
    if (key === 'download') void downloadSources([tpl])
  })
}

/** 那一行下面「工作表：…」那一格：勾用哪一张（同电脑版那个框，`custom_form` 用勾的里面排最前的那一张） */
function templateSheetMenu(ev: MouseEvent) {
  const tpl = fs.template
  if (tpl) sheetMenu(ev, tpl)
}

async function dropTemplate() {
  const tpl = fs.template
  fs.template = null
  fs.templateKind = ''
  try {
    const got = await api<{ said: string }>('format/template/drop', { method: 'POST', body: { src: tpl?.src || '' } })
    say(got.said)
  } catch {
    // 没拿成就算了
  }
  void sync(false)
}

// ================================================================ 目标与那一条

function onTarget(v: string) {
  fs.target = v
  scaleNote.value = ''
  void sync()
}

/** 「转成什么格式」只认服务端交来的名册（岗位用不了的目标不在上面）：记着的、别处交过来的不在名册上就换成第一个 */
function keepTargetListed() {
  const listed = (meta.value?.targets ?? []).map((t) => t.value)
  if (listed.length && !listed.includes(fs.target)) {
    fs.target = listed[0]
    fs.option = ''
    fs.keep = ''
  }
}

function onOption(v: string) {
  fs.option = v
  fs.keep = v
  scaleNote.value = ''
  void sync()
}

// ================================================================ 确认转换

async function convert(extra: Record<string, unknown> = {}) {
  const sent = { ...(pendingConvert || {}), ...extra }
  try {
    const got = await api<{
      said?: string; ask?: string; queued?: number; state?: SyncState; pdfs?: RotateAsk[]; count?: number; question?: string;
      scale_job?: string
    }>('format/convert', { method: 'POST', body: body(sent) })
    if (got.state) {
      st.value = got.state
      fs.option = got.state.option
    }
    if (got.ask === 'rotation' && got.pdfs?.length) {
      pendingConvert = sent
      rotate.value = { open: true, asks: got.pdfs, i: 0, answers: {} }
      return
    }
    if (got.ask === 'review') {
      pendingConvert = sent
      reviewOpen.value = true
      return
    }
    if (got.ask === 'merge') {
      const pick = await askChoice({ title: names.value.drawings_pdf_title || '', prompt: got.question || '',
        options: (meta.value?.drawings_pdf_choices ?? []).map((c) => ({ key: c.value, label: c.label })),
        value: 'split', ok: names.value.confirm })
      if (!pick) {
        pendingConvert = null
        say(meta.value?.said.cancelled || '')
        return
      }
      await convert({ ...sent, merge: pick })
      return
    }
    pendingConvert = null
    if (got.scale_job) {
      say(got.said || '')
      followJob<{ said: string; confirm: string; scale?: string }>(got.scale_job, {
        done: (r) => {
          if (!r) return
          say(r.said)
          scaleNote.value = r.scale || ''
          if (st.value) st.value = { ...st.value, confirm: r.confirm }
        },
        error: (message) => say(message, true),
      })
      return
    }
    if (got.queued) {
      say(got.said || '')
      scaleNote.value = ''
      startPolling()
      return
    }
    if (got.said !== undefined && got.said !== '') say(got.said)
  } catch (err) {
    pendingConvert = null
    say(errorText(err), true)
  }
}

function confirm() {
  pendingConvert = null
  void convert(scaleNote.value ? { scale: scaleNote.value } : {})
}

function onRotated(turns: Record<string, number> | null) {
  const r = rotate.value
  if (turns === null) {
    rotate.value = { open: false, asks: [], i: 0, answers: {} }
    pendingConvert = null
    say(meta.value?.said.rotation_cancelled || '')
    return
  }
  const ask = r.asks[r.i]
  r.answers[ask.src] = turns
  if (r.i + 1 < r.asks.length) {
    rotate.value = { ...r, i: r.i + 1 }
    return
  }
  const answers = { ...r.answers }
  rotate.value = { open: false, asks: [], i: 0, answers: {} }
  void convert({ rotations: answers })
}

async function onReviewed(yes: boolean) {
  reviewOpen.value = false
  if (!yes) {
    const what = pendingConvert && 'save' in pendingConvert ? 'save' : ''
    pendingConvert = null
    say((what ? meta.value?.said.review_cancelled_save : meta.value?.said.review_cancelled) || '')
    return
  }
  try {
    await api('format/table/reviewed', { method: 'POST' })
  } catch (err) {
    say(errorText(err), true)
    return
  }
  const again = pendingConvert
  pendingConvert = null
  if (again && 'save' in again) void saveMaterial()
  else void convert(again || {})
}

// ================================================================ 队

function startPolling() {
  window.clearInterval(pollTimer)
  void poll()
  pollTimer = window.setInterval(() => void poll(), 700)
}

async function poll() {
  try {
    const got = await api<{ jobs: QueueJob[]; products: Product[]; busy: boolean }>('format/queue')
    const before = new Map(jobs.value.map((j) => [j.seq, j.state]))
    jobs.value = got.jobs
    products.value = got.products
    for (const j of got.jobs) {
      const was = before.get(j.seq)
      if (j.state === 'running' && j.progress) say(j.progress)
      if (was && was !== j.state && !j.open) say(j.said, j.state === 'failed')
      if (was && was !== j.state && j.state === 'awaiting'
          && !got.jobs.some((o) => o.seq !== j.seq && o.open && o.state !== 'awaiting')) void openMissing(j.seq)
    }
    if (!got.jobs.some((j) => j.open && j.state !== 'awaiting')) window.clearInterval(pollTimer)
    void sync(false)
  } catch {
    // 下一次再取
  }
}

function queueClick(j: QueueJob) {
  if (j.state === 'awaiting') void openMissing(j.seq)
  else if (j.state === 'done') picked.value = j.products.slice()
}

/** 双击转好了的一条：打开它转出来的第一份（同「转出来的文件」里双击，电脑版 `_on_queue_activated`） */
function queueOpen(j: QueueJob) {
  if (j.state === 'done' && j.products.length) openProduct(j.products[0])
}

function queueMenu(ev: MouseEvent, j: QueueJob) {
  const items: MenuEntry[] = (meta.value?.queue_menu ?? []).map((m) => ({
    key: m.key, label: m.label,
    disabled: (m.key === 'compare' && !j.can_compare) || (m.key === 'stop' && !j.can_stop) || (m.key === 'drop' && !j.can_drop),
  }))
  openMenu(ev, items, (key) => {
    if (key === 'compare') void openCompare({ job: j.seq })
    else if (key === 'stop') void stopJob(j.seq)
    else if (key === 'drop') void dropJob(j.seq)
  })
}

async function stopJob(seq: number) {
  if (stopAsked.value === seq) return
  stopAsked.value = seq
  try {
    const got = await api<{ said: string }>(`format/queue/${seq}/stop`, { method: 'POST' })
    if (got.said) say(got.said)
  } catch (err) {
    stopAsked.value = null
    say(errorText(err), true)
  }
}

async function dropJob(seq: number) {
  try {
    await api(`format/queue/${seq}/drop`, { method: 'POST' })
    await poll()
  } catch (err) {
    say(errorText(err), true)
  }
}

async function openMissing(seq: number) {
  if (missing.value.open || outsourceBox.value.open) return
  try {
    const got = await api<{ plans: AskPage[] }>(`format/queue/${seq}/asks`)
    if (!got.plans.length) return
    missing.value = { open: false, seq, pages: got.plans, i: 0, answers: {} }
    showAskPage()
  } catch (err) {
    say(errorText(err), true)
  }
}

/** 眼前这一份：有要补的格先开缺漏确认窗；没有、而它是外协单，直接开外协单的确认窗 */
function showAskPage() {
  const m = missing.value
  const page = m.pages[m.i]
  if (!page) return
  if (page.rows.length) missing.value = { ...m, open: true }
  else if (page.outsource) {
    missing.value = { ...m, open: false }
    outsourceBox.value = { open: true, choice: page.outsource }
  } else void nextAskPage()
}

async function onMissing(answer: Record<string, unknown>) {
  const m = missing.value
  const page = m.pages[m.i]
  m.answers[String(page.index)] = answer
  if (!answer.cancel && page.outsource) {
    // 这一份是外协单：缺的格补完，接着在确认窗里定哪几片外协
    missing.value = { ...m, open: false }
    outsourceBox.value = { open: true, choice: page.outsource }
    return
  }
  await nextAskPage()
}

/** 外协单的确认窗关了：`answer` 是人定的那一份；点了取消是 null（这一份不出） */
async function onOutsource(answer: OutsourceAnswer | null) {
  const m = missing.value
  const page = m.pages[m.i]
  outsourceBox.value = { open: false, choice: null }
  if (!page) return
  const filled = (m.answers[String(page.index)] as Record<string, unknown> | undefined) ?? {}
  m.answers[String(page.index)] = answer ? { ...filled, outsource: answer } : { cancel: true }
  await nextAskPage()
}

async function nextAskPage() {
  const m = missing.value
  if (m.i + 1 < m.pages.length) {
    missing.value = { ...m, open: false, i: m.i + 1 }
    showAskPage()
    return
  }
  missing.value = { open: false, seq: 0, pages: [], i: 0, answers: {} }
  try {
    const got = await api<{ said: string; jobs: QueueJob[]; products: Product[] }>(`format/queue/${m.seq}/answers`,
      { method: 'POST', body: { answers: m.answers } })
    jobs.value = got.jobs
    products.value = got.products
    say(got.said)
    if (got.jobs.some((j) => j.open && j.state !== 'awaiting')) startPolling()
  } catch (err) {
    say(errorText(err), true)
  }
}

// ================================================================ 转出来的文件

function previewOf(name: string): string {
  const ext = (name.split('.').pop() || '').toLowerCase()
  if (ext === 'pdf') return 'pdf'
  if (['png', 'jpg', 'jpeg', 'gif', 'bmp', 'webp'].includes(ext)) return 'image'
  if (['txt', 'csv', 'md', 'log'].includes(ext)) return 'text'
  return 'download'
}

function pickProduct(id: string, ev: MouseEvent) {
  const now = picked.value
  if (ev.ctrlKey || ev.metaKey) picked.value = now.includes(id) ? now.filter((x) => x !== id) : [...now, id]
  else if (ev.shiftKey && now.length) {
    const ids = products.value.map((p) => p.id)
    const a = ids.indexOf(now[now.length - 1])
    const b = ids.indexOf(id)
    picked.value = ids.slice(Math.min(a, b), Math.max(a, b) + 1)
  } else picked.value = [id]
}

/** 双击一行（同电脑版：双击 = 「修改」）：能改的进 Excel 编辑页，别的照旧预览 / 下载 */
function openOrEditProduct(id: string) {
  const p = products.value.find((x) => x.id === id)
  if (p && canEditProduct(p)) void editProduct(p)
  else openProduct(id)
}

function openProduct(id: string) {
  const p = products.value.find((x) => x.id === id)
  if (!p) return
  const kind = previewOf(p.name)
  if (kind === 'download') void downloadProduct(p)
  else preview.value = { file: { id: 0, file_name: p.name, preview: kind }, src: p.src }
}

async function downloadProduct(p: Product) {
  try {
    await downloadSource(p.src, p.name)
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- 「转出来的文件」拖出去（2026-11-01，同电脑版「按住一行能直接拖到文件夹或微信里」）：
//      拖到桌面 / 资源管理器 = 下载按住的那一份（Chrome / Edge 认 DownloadURL，别的浏览器什么都不发生）；
//      拖到右半边明言AI 上 = 放进对话（自家 mime，带来源号；选中了几份就是那几份，服务端另挂一份暂存交给对话） ----

const productDrag = ref(false)

function productDragOut(ev: DragEvent, id: string) {
  const p = products.value.find((x) => x.id === id)
  if (!p || !ev.dataTransfer) return
  setDownloadUrl(ev.dataTransfer, sourceUrl(p.src), p.name)
  const many = picked.value.includes(p.id) ? products.value.filter((x) => picked.value.includes(x.id)) : [p]
  ev.dataTransfer.setData(LIBRARY_MIME, JSON.stringify(many.map((x) => ({ src: x.src, name: x.name }))))
  ev.dataTransfer.effectAllowed = 'copy'
  productDrag.value = true
  window.addEventListener('dragend', () => { productDrag.value = false }, { once: true })
}

function askable(): boolean {
  return isBuilt('chat') && can('chat')
}

/** 选中那几行的字（复制整行：一行一行、格与格之间一个制表符，同电脑版 table_menu） */
function productRowsText(ids: string[]): string {
  // 复制的是真文件名与完整时间，不是那一格折过的样子（2026-11-14）
  const by = new Map(products.value.map((p) => [p.id, [p.when || p.time, p.label, p.name].join('\t')]))
  return ids.map((x) => by.get(x) ?? '').filter(Boolean).join('\n')
}

/** 「转出来的文件」右键，照电脑版 `install_row_menu(kind="file", label="转出来的文件")` 那一套：
 *  复制「X」/ 复制整行 · 预览 / 下载（电脑版是「打开所属文件 / 另存为…」）· 全选 · 问 AI · 修改 / 改名 / 从列表里拿掉（2026-11-23）·
 *  对照 / 录入 ERP… */
function productMenu(ev: MouseEvent, id: string | null) {
  const p = id ? products.value.find((x) => x.id === id) || null : null
  if (p && !picked.value.includes(p.id)) picked.value = [p.id]
  const ids = picked.value.filter((x) => products.value.some((q) => q.id === x))
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(ids.length, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'preview', label: zh.name.preview, disabled: !p },
  ]
  // 「发送到」打在选中的那几份上（2026-12-07 第 9 条，同电脑版 `_product_menu_extra`）
  const chosen = products.value.filter((x) => ids.includes(x.id))
  const send = sendEntries(chosen.map((x) => ({ src: x.src, name: x.name })))
  if (send.length) items.push({ key: 'send', label: zh.name.sendTo, disabled: !chosen.length, children: send })
  items.push(
    { key: 'download', label: zh.name.download, disabled: !p },
    { key: 'sep2', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !products.value.length },
  )
  if (askable()) items.push({ key: 'sep3', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  items.push({ key: 'sep4', label: '', divider: true })
  if (canEditProduct(p)) items.push({ key: 'edit', label: names.value.product_edit || '' })
  items.push({ key: 'rename', label: names.value.product_rename || '', disabled: !p },
    { key: 'drop', label: names.value.product_drop || '', disabled: !ids.length })
  for (const m of meta.value?.product_menu ?? []) {
    items.push({ key: m.key, label: m.label, disabled: !p || (m.key === 'erp' && !p.erp) })
  }
  openMenu(ev, items, (key) => {
    if (key === 'copycell') {
      void copyCell(cell).then((t) => say(t))
      return
    }
    if (key === 'copy') {
      void copyText(productRowsText(ids), copyWhat).then((t) => say(t))
      return
    }
    if (key === 'all') {
      picked.value = products.value.map((x) => x.id)
      return
    }
    if (key === 'ask') {
      void askAi({ kind: 'table', table: 'products',
        rows: products.value.filter((x) => ids.includes(x.id)).map((x) => ({ name: x.name })) })
      return
    }
    if (key === 'drop') {
      void dropProducts(ids)
      return
    }
    if (key.startsWith('send-')) {
      runSend(key, chosen.map((x) => ({ src: x.src, name: x.name })), true, chosen.map((x) => x.id))
      return
    }
    if (!p) return
    if (key === 'edit') void editProduct(p)
    else if (key === 'rename') void renameProduct(p)
    else if (key === 'preview') openProduct(p.id)
    else if (key === 'download') void downloadProduct(p)
    else if (key === 'compare') void openCompare({ product: p.id })
    else if (key === 'erp') void erpEntry(p)
  })
}

// ---- 「修改」「改名」「从列表里拿掉」（2026-11-23，同电脑版 edit_product / rename_product / drop_products）：
//      「修改」「改名」打在选中的那一份上，只有一份时不用选 ----

function canEditProduct(p: Product | null | undefined): boolean {
  return !!p && !!p.xlsx && isBuilt('excel') && can('orders.excel')
}

/** 两颗键打在哪一份上：选中的那一份；没选中而表里只有一份就是它；别的说一句 */
function pickedProduct(): Product | null {
  const ids = picked.value.filter((x) => products.value.some((q) => q.id === x))
  if (ids.length === 1) return products.value.find((x) => x.id === ids[0]) || null
  if (!ids.length && products.value.length === 1) return products.value[0]
  say(meta.value?.said.pick_one_product || '', true)
  return null
}

/** 「修改」：按库里的编号进 Excel 编辑页（没登记过的服务端先登记一行）；保存就回传到那一行 */
async function editProduct(p: Product) {
  try {
    const got = await api<{ file_id?: number; said?: string; products?: Product[] }>(
      `format/products/${p.id}/edit`, { method: 'POST', body: {} })
    if (got.products) products.value = got.products
    if (got.file_id) void router.push({ name: 'excel', query: { file_id: String(got.file_id) } })
    else say(got.said || '', true)
  } catch (err) {
    say(errorText(err), true)
  }
}

function editPicked() {
  const p = pickedProduct()
  if (!p) return
  if (canEditProduct(p)) void editProduct(p)
  else openProduct(p.id)
}

/** 「改名」：一格「文件名」，先放着现在的名字；取消 = 什么都不做。后缀由服务端留着 */
async function renameProduct(p: Product) {
  const name = await askText({ title: names.value.rename_title || '', label: names.value.rename_field || '', value: p.name })
  if (name === null) return
  try {
    const got = await api<{ said: string; ok?: boolean; products?: Product[] }>(
      `format/products/${p.id}/rename`, { method: 'POST', body: { name } })
    if (got.products) products.value = got.products
    say(got.said, got.ok === false)
  } catch (err) {
    say(errorText(err), true)
  }
}

function renamePicked() {
  const p = pickedProduct()
  if (p) void renameProduct(p)
}

async function dropProducts(ids: string[]) {
  if (!ids.length) return
  try {
    const got = await api<{ said: string; products?: Product[] }>('format/products/drop', { method: 'POST', body: { ids } })
    if (got.products) products.value = got.products
    picked.value = picked.value.filter((x) => products.value.some((q) => q.id === x))
    say(got.said)
  } catch (err) {
    say(errorText(err), true)
  }
}

async function erpEntry(p: Product) {
  try {
    const got = await api<{ said?: string; ask?: string; title?: string; body?: string; confirm?: string }>(
      `format/products/${p.id}/erp`, { method: 'POST', body: { order_id: ctx.value.order_id } })
    if (got.ask !== 'confirm') {
      say(got.said || '')
      return
    }
    const yes = await askConfirm({ title: got.title || '', body: got.body || '', ok: got.confirm || '' })
    if (!yes) {
      say(meta.value?.said.erp_skipped || '')
      return
    }
    const done = await api<{ said: string }>(`format/products/${p.id}/erp`,
      { method: 'POST', body: { order_id: ctx.value.order_id, confirm: true } })
    say(done.said)
  } catch (err) {
    say(errorText(err), true)
  }
}

async function openCompare(q: { job?: number; product?: string }) {
  try {
    const params = new URLSearchParams()
    if (q.job !== undefined) params.set('job', String(q.job))
    if (q.product) params.set('product', q.product)
    const got = await api<{ title: string; originals: { src: string; name: string }[]; products: { src: string; name: string }[]; notes: string }>(
      `format/compare?${params.toString()}`)
    compare.value = { open: true, ...got }
  } catch (err) {
    say(errorText(err), true)
  }
}

// ================================================================ 存进文件夹（2026-11-23，同电脑版 format_activity.show_folder_menu）
//
// 整理页存文件夹的键只有这一颗（原先中间「放进云文件夹」+ 右栏「存进云文件夹」）：存的是页面上此刻的全部——框里的文件
// 加「转出来的文件」里的每一份，不用先选中；没转出东西就只存框里的。服务端 `POST format/save_all`。

/** 在键下面弹 存进本单 / 存进已有文件夹 / 新建文件夹；没有当前单时「存进本单」灰着 */
function openFolderMenu(ev: MouseEvent) {
  if (packing.value) return
  if (!fs.sources.length && !products.value.length) {
    say(meta.value?.said.save_nothing || '', true)
    return
  }
  const box = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  const items: MenuEntry[] = (meta.value?.products_folder_menu ?? []).map((m) => ({
    key: m.key, label: m.label, disabled: m.key === 'order' && ctx.value.order_id == null }))
  menu.value = { open: true, x: box.left, y: box.bottom + 4, items, on: (k) => void onFolderMenu(k) }
}

async function onFolderMenu(key: string) {
  if (packing.value) return
  if (key === 'order') {
    if (ctx.value.order_id == null) return
    await submitFolder({ order_id: ctx.value.order_id })
    return
  }
  if (key === 'existing') {
    folderPick.value = true
    return
  }
  if (key !== 'new') return
  // 新建不先挑一单：只取新建那一扇的几格与客户名册（GET format/folders?mode=new）
  let data: FolderWords
  try {
    data = await api<FolderWords>('format/folders?mode=new')
  } catch (err) {
    say(errorText(err), true)
    return
  }
  if (data.why) {
    say(data.why, true)
    return
  }
  const values = await askNewFolder(data)
  if (values) await submitFolder({ new_order: values })
}

/** 新建那一扇预填的客户与交货日期（同电脑版 `_prefill_for_page`）：这一趟要存的那几份转出来的单据上填过的那两格
 *  （几份说法不一样的空着）。取不到就空着——只是预填，不挡新建 */
async function newFolderPrefill(): Promise<Record<string, string>> {
  try {
    const got = await api<{ values?: Record<string, string> }>('format/folder_prefill', { method: 'POST', body: {} })
    return got.values || {}
  } catch {
    return {}
  }
}

/** 新建那一扇（客户、订单号、项目、两个日期）；取消 / 不能新建都说「没有存进文件夹。」交回 null */
async function askNewFolder(data?: FolderWords | null): Promise<Record<string, string> | null> {
  const cancelled = meta.value?.said.save_cancelled || ''
  const nf = data?.new
  if (!nf) {
    say(cancelled)
    return null
  }
  const pre = await newFolderPrefill()
  const values = await askForm({
    title: nf.title, ok: nf.ok,
    fields: nf.fields.map((f) => ({ key: f.key, label: f.label, date: f.date, check: f.check,
      options: f.key === 'customer' ? nf.customers : undefined })),
    values: Object.fromEntries(nf.fields.map((f) => [f.key, f.key === 'order_date' ? nf.today : (pre[f.key] || '')])),
  })
  if (!values) {
    say(cancelled)
    return null
  }
  return values as Record<string, string>
}

async function onFolderPicked(got: { kind: 'picked'; id: number } | { kind: 'skip' } | null, said: string,
  data?: FolderWords | null) {
  folderPick.value = false
  const cancelled = meta.value?.said.save_cancelled || ''
  if (!got) {
    sendOnly.value = null
    say(said || cancelled)
    return
  }
  if (got.kind === 'picked') {
    await submitFolder({ order_id: got.id })
    return
  }
  const values = await askNewFolder(data)
  if (values) await submitFolder({ new_order: values })
}

/** 挑定了那一单（或新建那几格）：页面上的全部文件在后台存进去 */
async function submitFolder(target: Record<string, unknown>) {
  packing.value = true
  // 「发送到 ▸ 云文件夹…」那一趟只带那几份（框里的按来源筛、转出来的按编号交给服务端筛）；用过就清
  const only = sendOnly.value
  sendOnly.value = null
  const sources = only ? body().sources.filter((s) => only.sources.includes(s.src)) : body().sources
  try {
    const started = await api<{ said: string; ok?: boolean; job_id?: string }>('format/save_all',
      { method: 'POST', body: { sources, ...(only ? { products: only.products } : {}), ...target } })
    say(started.said, started.ok === false)
    if (!started.job_id) {
      packing.value = false
      return
    }
    followJob<{ said: string; ok: boolean; order: { order_id: number } | null; products?: Product[] }>(started.job_id, {
      progress: (d) => {
        if (!d.verb) return
        if (!transfer) transfer = startTransfer()
        reportTransfer(transfer, Number(d.done) || 0, Number(d.total) || 0, String(d.label || ''), String(d.verb || ''))
      },
      done: (r) => {
        if (transfer) endTransfer(transfer)
        transfer = ''
        packing.value = false
        if (!r) return
        if (r.products) products.value = r.products
        say(r.said, !r.ok)
        if (r.ok && r.order) {
          // 存进去的那一单钉成这一页的当前单（之后「存进本单」也存进它），资源页的当前单一变就作废（同电脑版 order_context）
          fs.pinned = { orderId: r.order.order_id, base: resourcesState.openFolder ?? null }
          void loadContext()
        }
      },
      error: (message) => {
        if (transfer) endTransfer(transfer)
        transfer = ''
        packing.value = false
        say(message, true)
      },
    })
  } catch (err) {
    packing.value = false
    say(errorText(err), true)
  }
}

// ================================================================ 存为本单料单、转换规则

async function saveMaterial() {
  try {
    const got = await api<{ said?: string; ask?: string; products?: Product[] }>('format/save_material',
      { method: 'POST', body: { order_id: ctx.value.order_id, sources: body().sources } })
    if (got.ask === 'review') {
      pendingConvert = { save: true }
      reviewOpen.value = true
      return
    }
    if (got.products) products.value = got.products
    say(got.said || '')
  } catch (err) {
    say(errorText(err), true)
  }
}

async function openRules() {
  try {
    // 窗刚打开：服务端先把本机快照刷成库里现在的样子（同电脑版小窗一打开那一下）
    const got = await api<RulesPayload>('format/rules', { method: 'POST', body: body({ fresh: true }) })
    rules.value = { open: true, payload: got }
  } catch (err) {
    say(errorText(err), true)
  }
}

// ================================================================ 别处交过来的

async function applyRoute() {
  const q = route.query
  const oid = Number(q.order_id)
  if (q.order_id !== undefined && Number.isInteger(oid)) fs.pinned = { orderId: oid, base: resourcesState.openFolder ?? null }
  else if (q.focus === 'pick_order_file') fs.pinned = null
  if (typeof q.target === 'string' && q.target) {
    fs.target = q.target
    if (typeof q.option === 'string') {
      fs.option = q.option
      fs.keep = q.option
    }
    keepTargetListed()
  }
  await loadContext()
  takeHandoff()
  if (q.focus === 'pick_order_file') void openPicker()
}

function takeHandoff() {
  if (!formatHandoff.files.length) return
  const files = formatHandoff.files.slice()
  formatHandoff.files = []
  void addSources(files.map((f) => ({ src: `lib-${f.id}`, name: f.name })))
}

watch(() => formatHandoff.files.length, (n) => { if (n && meta.value) takeHandoff() })
// 那个框收起来时指针没机会「离开」它：别让一个过时的「停在上面」把之后的 Ctrl+V 带进那个框
watch(() => !!st.value?.template, (on) => { if (!on) tplHover.value = false })
watch(() => route.query, () => { if (meta.value) void applyRoute() })

let notesTimer = 0
watch(() => fs.notes, () => {
  window.clearTimeout(notesTimer)
  notesTimer = window.setTimeout(() => void sync(), 300)
})

onMounted(async () => {
  window.addEventListener('paste', onPaste)
  try {
    meta.value = await api<Meta>('format/meta')
  } catch (err) {
    say(errorText(err), true)
    return
  }
  // 岗位用不了的目标服务端不摆（2026-11-02，format.<目标>）：记着的那一个不在名册上就换成名册上第一个
  keepTargetListed()
  await applyRoute()
  await sync(false)
  void poll()
})

onBeforeUnmount(() => {
  window.removeEventListener('paste', onPaste)
  window.clearInterval(pollTimer)
  window.clearTimeout(notesTimer)
  if (transfer) endTransfer(transfer)
})
</script>

<template>
  <div ref="rootEl" class="page-root format" :class="{ drag: pageDragOn }" @dragover="onPageDragOver"
       @dragleave="onPageDragLeave" @drop="onDrop">
    <header class="head">
      <h1 class="page-title">{{ pageTitle }}</h1>
      <span class="ctx" data-kind="data">{{ ctxLine }}</span>
    </header>

    <template v-if="moving">
      <div class="discard top" :class="{ on: discardOn === 'top' }" @dragover="(ev: DragEvent) => onDiscardOver(ev, 'top')"
           @dragleave="discardOn = null" @drop="onDiscardDrop">{{ zh.name.discard }}</div>
      <div class="discard bottom" :class="{ on: discardOn === 'bottom' }"
           @dragover="(ev: DragEvent) => onDiscardOver(ev, 'bottom')" @dragleave="discardOn = null"
           @drop="onDiscardDrop">{{ zh.name.discard }}</div>
    </template>

    <div class="cols">
      <section ref="srcBoxEl" class="box src" :class="{ drag: dragOn }" data-tour="source">
        <div class="box-title" @click="boxMenu">{{ names.source }}</div>
        <ul v-if="fs.sources.length" class="files" tabindex="0" role="listbox" aria-multiselectable="true"
            :aria-label="names.source" @click.self="boxMenu"
            @keydown="(ev: KeyboardEvent) => fileSel.onKey(ev, SRC_BOX, removeSources)">
          <li v-for="s in fs.sources" :key="s.src" class="file" draggable="true" role="option"
              :aria-selected="fileSel.isPicked(SRC_BOX, s.src)"
              :class="{ moving: !!moving?.includes(s.src), on: fileSel.isPicked(SRC_BOX, s.src) }"
              @dragstart="(ev: DragEvent) => onFileDragStart(ev, s)" @dragend="onFileDragEnd"
              @click="(ev: MouseEvent) => fileSel.click(SRC_BOX, s.src, ev)" @dblclick="previewSource(s)"
              @contextmenu.prevent.stop="(ev: MouseEvent) => fileMenu(ev, s)">
            <div class="file-main">
              <span class="file-name" :title="s.zh ? `${s.name}　${s.zh}` : s.name" data-kind="data">{{ s.name }}</span>
              <IconButton icon="close" :size="12" :name="zh.name.removeFromBox(s.name)" class="remove"
                          @click="(ev: MouseEvent) => { ev.stopPropagation(); removeSources([s.src]) }" />
            </div>
            <button v-if="sheetText(s)" type="button" class="pick" :title="sheetText(s)"
                    @click.stop="(ev: MouseEvent) => sheetMenu(ev, s)">{{ sheetText(s) }}</button>
            <button v-if="pagesText(s)" type="button" class="pick" :title="pagesText(s)"
                    @click.stop="pagesFor = s">{{ pagesText(s) }}</button>
          </li>
        </ul>
        <div v-else class="empty" @click="boxMenu" />
        <label class="notes-name" for="format-notes">{{ names.notes }}</label>
        <a-textarea id="format-notes" v-model:value="fs.notes" class="notes" :auto-size="{ minRows: 3, maxRows: 8 }"
                    :aria-label="names.notes" />
      </section>

      <section class="mid">
        <a-button type="primary" class="confirm" data-tour="confirm" :disabled="!st || !!st.blocked" @click="confirm">
          {{ st?.confirm || names.confirm }}
        </a-button>
        <a-button v-if="running && running.can_stop" :disabled="stopping" @click="stopJob(running.seq)">
          {{ stopping ? names.stopping : names.stop }}
        </a-button>
        <label class="caption">{{ names.caption }}</label>
        <a-select class="sel" data-tour="target" :value="fs.target"
                  :options="(meta?.targets ?? []).map((t) => ({ value: t.value, label: t.label }))"
                  :aria-label="names.caption" @change="(v: string) => onTarget(String(v))" />
        <template v-if="st?.show_option">
          <label class="caption">{{ st.option_label }}</label>
          <a-select class="sel" :value="optionValue" :aria-label="st.option_label"
                    :options="st.options.map((o, i) => ({ value: o.value || `__blank${i}`, label: o.label, disabled: !o.ok }))"
                    @change="(v: string) => onOption(String(v).startsWith('__blank') ? '' : String(v))" />
        </template>
        <section v-if="st?.template" class="box tpl" :class="{ drag: tplOn }" @dragover="onTemplateDragOver"
                 @dragleave="tplOn = false" @drop="onTemplateDrop" @mouseenter="tplHover = true"
                 @mouseleave="tplHover = false">
          <div class="box-title" @click="pickTemplate">{{ names.template }}</div>
          <div v-if="fs.template" class="file" @click="pickTemplate" @contextmenu.prevent.stop="templateMenu">
            <div class="file-main">
              <span class="file-name" data-kind="data">{{ fs.template.name }}</span>
              <IconButton icon="close" :size="12" :name="zh.name.removeFromBox(fs.template.name)"
                          @click="(ev: MouseEvent) => { ev.stopPropagation(); dropTemplate() }" />
            </div>
            <button v-if="sheetText(fs.template)" type="button" class="pick" :title="sheetText(fs.template)"
                    @click.stop="templateSheetMenu">
              {{ sheetText(fs.template) }}</button>
          </div>
          <div v-else class="empty small" @click="pickTemplate" />
        </section>
        <a-button v-if="st?.save_material && can('format.save_material')" @click="saveMaterial">{{ names.save_material }}</a-button>
        <a-button v-if="can('format.rules')" @click="openRules">{{ names.rules }}</a-button>
      </section>

      <section class="right">
        <ul v-if="jobs.length" class="queue">
          <li v-for="j in jobs" :key="j.seq" class="job" :class="[j.state, j.tone]" :title="j.said"
              @click="queueClick(j)" @dblclick="queueOpen(j)" @contextmenu.prevent="(ev: MouseEvent) => queueMenu(ev, j)">
            <div class="job-main">
              <span class="job-name" :title="j.name" data-kind="data">{{ j.name }}</span>
              <span class="job-state" data-kind="data">{{ j.state_text }}</span>
            </div>
            <div v-if="j.marks.length" class="steps">
              <span v-for="m in j.marks" :key="m.name" class="step" :class="m.mark">
                <span class="dot" aria-hidden="true" /><span data-kind="data">{{ m.name }}</span>
              </span>
            </div>
          </li>
        </ul>
        <div class="products-title">{{ names.products }}</div>
        <div class="products" data-tour="products">
          <DetailsTable :columns="meta?.product_columns ?? []" :rows="productRows" :selected="picked" drag-out
                        @dragout="(ev: DragEvent, id: string) => productDragOut(ev, id)"
                        @pick="(id: string, ev: MouseEvent) => pickProduct(id, ev)" @open="openOrEditProduct"
                        @menu="(ev: MouseEvent, id: string | null) => productMenu(ev, id)" @clear="picked = []" />
        </div>
        <div class="product-keys">
          <a-button @click="editPicked">{{ names.product_edit }}</a-button>
          <a-button @click="renamePicked">{{ names.product_rename }}</a-button>
        </div>
        <a-button :disabled="packing" @click="openFolderMenu">{{ names.save_to_folder }}</a-button>
      </section>
    </div>

    <StateLine :text="fs.hint" :tone="fs.bad ? 'error' : 'info'" :busy="!!running" />

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items"
                 @pick="(k: string) => { menu.open = false; menu.on(k) }" @close="menu.open = false" />

    <a-modal :open="picker.open" :title="names.order_files_title" :footer="null" centered destroy-on-close
             @cancel="picker.open = false">
      <div class="picker-head" data-kind="data">{{ picker.head }}</div>
      <ul class="picker">
        <li v-for="r in picker.rows" :key="r.id" :class="{ on: picker.chosen.includes(r.id) }" data-kind="data"
            @click="(ev: MouseEvent) => pickerToggle(r.id, ev)" @dblclick="pickerOk">{{ r.label }}</li>
      </ul>
      <div class="keys">
        <a-button type="primary" @click="pickerOk">{{ names.order_files_ok }}</a-button>
        <a-button @click="picker.open = false">{{ names.cancel }}</a-button>
      </div>
    </a-modal>

    <PdfPagesDialog :open="!!pagesFor" :src="pagesFor?.src || ''" :name="pagesFor?.name || ''" :total="pagesFor?.pages || 0"
                    :selected="pagesFor?.pickPages || []" @close="pagesFor = null" @pick="onPagesPicked" />
    <PdfRotateDialog :open="rotate.open" :ask="rotate.asks[rotate.i] || null" :index="rotate.i + 1" :count="rotate.asks.length"
                     :words="meta?.rotate || null" @done="onRotated" />
    <ReviewDialog :open="reviewOpen" :title="names.review_title || ''" :ok="names.review_ok || ''" :cancel="names.cancel || ''"
                  @done="onReviewed" @said="(t: string) => say(t)" />
    <MissingInfoDialog :open="missing.open" :page="missing.pages[missing.i] || null" @done="onMissing" />
    <OutsourceConfirmDialog :open="outsourceBox.open" :choice="outsourceBox.choice" :cancel-label="names.cancel || ''"
                            @done="(a: OutsourceAnswer) => onOutsource(a)" @close="onOutsource(null)" />
    <CompareDialog :open="compare.open" :title="compare.title" :originals="compare.originals" :products="compare.products"
                   :notes="compare.notes"
                   :names="{ original: names.compare_original || '', product: names.compare_product || '', notes: names.notes || '' }"
                   @close="compare.open = false" />
    <RulesDialog :open="rules.open" :payload="rules.payload" :columns="meta?.rules_window.columns ?? []"
                 :tabs="meta?.rules_window.tabs ?? []" :request="() => body()" @close="rules.open = false" />
    <FilePreview :file="preview?.file ?? null" :src="preview?.src" @close="preview = null" />
    <FolderPickerDialog :open="folderPick" what="" mode="existing" :current="ctx.order_id" @done="onFolderPicked" />
  </div>
</template>

<style scoped>
.format {
  display: flex;
  flex-direction: column;
  gap: 12px;
  height: 100%;
  min-height: 0;
}

/* 拖着文件经过页面（不在框上）：整页亮一圈（同电脑版 PageDragFeedback 的页根描边） */
.format.drag {
  outline: 2px solid var(--accent-primary);
  outline-offset: -2px;
}

.head {
  display: flex;
  align-items: baseline;
  gap: 16px;
}

.ctx {
  margin-left: auto;
  color: var(--text-secondary);
}

.cols {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 4fr 3fr 4fr;
  gap: 12px;
}

.box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border: 1px dashed var(--border-ctrl);
  border-radius: var(--radius-panel);
  background: var(--bg-card);
  min-height: 0;
}

.box.drag {
  border: 2px solid var(--accent-primary);
  background: var(--bg-active);
}

.box-title {
  font-weight: 600;
  cursor: pointer;
}

.box.drag .box-title {
  color: var(--accent-primary);
}

.files {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  flex: 1;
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
  cursor: pointer;
}

/* 选中的那几行（2026-11-28 多选）：同「从这一单的文件里选」那张清单选中的颜色 */
.file.on {
  background: var(--table-sel);
}

.file.moving {
  opacity: 0.5;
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

.pick {
  display: block;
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
  cursor: pointer;
}

.empty.small {
  min-height: 48px;
}

.notes-name {
  color: var(--text-secondary);
}

.mid {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.confirm {
  height: 44px;
}

.caption {
  color: var(--text-secondary);
}

.sel {
  width: 100%;
}

.tpl {
  flex: none;
}

.right {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
}

.queue {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 40%;
  overflow-y: auto;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  background: var(--bg-card);
}

.job {
  padding: 6px 10px;
  border-bottom: 1px solid var(--border-subtle);
  cursor: default;
}

.job.awaiting,
.job.done {
  cursor: pointer;
}

.job.warn .job-state {
  color: var(--state-warn);
}

.job-main {
  display: flex;
  gap: 8px;
}

.job-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.job-state {
  color: var(--text-secondary);
}

.steps {
  display: flex;
  gap: 12px;
  margin-top: 2px;
  font-size: 0.875rem;
  color: var(--text-secondary);
}

.step {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  border: 1px solid var(--border-ctrl);
}

.step.done .dot {
  background: var(--accent-primary);
  border-color: var(--accent-primary);
}

.step.now .dot {
  border: 2px solid var(--accent-primary);
  border-right-color: transparent;
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.products-title {
  font-weight: 600;
}

.products {
  flex: 1;
  min-height: 0;
  overflow: auto;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  background: var(--bg-card);
}

.product-keys {
  display: flex;
  gap: 6px;
}

.product-keys > * {
  flex: 1;
}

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

.picker-head {
  color: var(--text-secondary);
  margin-bottom: 6px;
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
