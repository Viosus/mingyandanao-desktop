<!-- 报价页（2026-10-27 网页版第 6 期），照电脑版 activity/pricing_activity.py：三段——**报价**（放图纸和规格进去，直接出价格和价格明细）、
     **报价文件**（存下来的那些）与**价目表**（2026-12-04 报价改版从设置页挪回来，同电脑版 activity/price_maintenance.py）。
     - 价目表（岗位用不了 `pricing.prices` 就不摆那一段）：四个页签——流动价格（components/BrandTableSection.vue）、加工费 / 本厂参数
       （components/PriceBooksSection.vue 的 part）、约定价（components/AgreedPricesSection.vue；2026-12-06 原「基价与加价规则」
       整页重排，页签 key 仍是 books）；流动价格、加工费、本厂参数只给有「维护价格」的人（prices/meta 的 can_edit），
       没有的人只摆「约定价」。地址上 `focus=prices|items|rules` + `tab=`（老的 items / rules / cost / prices 照
       `price_tab_aliases` 认）落到那一段那一页；设置页 `focus=prices` 转过来。价目表里改过价或参数，切回「报价」时眼前这一份按新的重算
       （quote/state 有报价就重算，同电脑版 `_recompute_after_prices`）。
       页签那一排右边一个搜索框（2026-12-06，同电脑版 price_maintenance 的 priceSearch）：一个框筛眼前这一页（流动价格 / 加工费 /
       约定价；「本厂参数」那一页不摆），停笔 250 毫秒把词交给那一页、由服务端筛（判据只在 bll）；换页签就清空；
       带着搜索词加的那一条被搜索词挡住时那一页发 `query-dropped`，这里把框清掉。
     - 条目那一栏（2026-12-04）：客户下面「利润系数」一格（本厂缺省先填着，改了回车 / 点别处就重算；核不过说那一句、摆回原来的）、
       「品牌」一行（这一单用到的流动价格表那几类现在用哪家，数据）+「品牌…」（一类一个下拉，第一项「用缺省（X）」）；用不到流动价格表时
       整行不摆。条目右键「这一条的品牌与系数…」：这一条每一类单换哪家（第一项「跟这一单（X）」）、这一条的利润系数（空 = 跟这一单）。
       下拉里只有名字没有价。
     - 报价：三个框并排（4:3:4，同电脑版 quote_workbench）
       · 要报价的文件：拖进来 / Ctrl+V / 点框「从电脑上选…」，也收资源页拖来的库里的文件；工作簿多于一张表时勾哪几张；框底下「规格」小框
         （在规格里 Ctrl+V 一份文件也是交文件，粘的是字照常进这一格）；「清空」连规格一起清；框里那一行按住拖到屏顶屏底「丢掉」
         是拿掉、拖出浏览器是下载（同电脑版 check_drop_box，2026-11-05）；框里的几行能多选（2026-11-28，同整理页那个框）：单击只选中、
         Ctrl / Shift 点加选、Ctrl+A 全选、Delete 拿掉选中的、Esc 清掉、右键「下载」「拿掉」与拖动打在选中的那几行上（几份一起拿只重算一次）。
         没有「确认」键：框里的东西一变就交给服务端读一遍、算一遍（文件当场，规格停笔 0.8 秒），服务端按代次丢掉过时的那一趟；
       · 条目：客户一格（改了重算）、每一条一个勾、头上「N/M 已确认」、底下「全部确认」、「相关知识（N）」；
       · 价格：名称一格 + 总报价、计算明细树（双击改数、右键恢复原值 / 复制）、选中一条时那一行「上次报价」（只摆不套用）、警示、
         「让价」「整单项」「存成报价文件」。
     - 报价文件：一张表 + 「搜索」，双击 / 回车打开；右键 打开 / 复制「X」/ 复制整行 / 全选 / 从列表中删除 / 问 AI / 转成订单
       （同电脑版 install_row_menu，2026-11-05）；Ctrl+C、Ctrl+A、Shift 点一段。
     - 从资源页出单发现没价转过来时（return_to=orders_export），顶上一条摆「报价完成，回去出X」那颗键（回程靠它）。
     眼前这一份报价的状态在服务端（每人一份，bll/quote/session），这里只摆、只把人点的交过去；字与判据全是服务端照电脑版给的。
     整页受看价权限门控：没权限只摆那一句原因，一个数都不摆。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, ApiError, errorText } from '../api'
import BrandTableSection from '../components/BrandTableSection.vue'
import AgreedPricesSection from '../components/AgreedPricesSection.vue'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import FormulaTree from '../components/FormulaTree.vue'
import IconButton from '../components/IconButton.vue'
import PriceBooksSection from '../components/PriceBooksSection.vue'
import StateLine from '../components/StateLine.vue'
import { askAi, chat, startPriceMaintain } from '../chat/chatState'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { useFileSelection } from '../composables/fileSelection'
import { askConfirm, askForm } from '../dialogs'
import { downloadSource, setDownloadUrl, sourceUrl } from '../files'
import { followJob, type JobHandle } from '../jobs'
import { libraryFilesIn } from '../libraryClipboard'
import { zh } from '../locale/zh-CN'
import type { PriceMeta, QuoteBrandRow, QuoteFileRow, QuoteMeta, QuoteReply, QuoteSource, QuoteState } from '../quoteTypes'
import { go, router } from '../router'
import { can, session } from '../session'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'
import type { MenuEntry } from '../types'
import { dropStaged, filesIn, filesInDeep, pickFiles, uploadFiles, type DroppedFolder } from '../uploads'
import { isBuilt } from './registry'

const LIBRARY_MIME = 'application/x-brain-files'
/** 框里那一行正被拖着（同电脑版 check_drop_box 拖出去：屏顶屏底「丢掉」= 拿掉，拖到桌面 = 下载） */
const QUOTEFILE_MIME = 'application/x-brain-quotefile'
/** 「要报价的文件」那个框在多选里的键（`useFileSelection`，2026-11-28） */
const SRC_BOX = 'src'
const SPEC_ID = 'quote-spec'

const route = useRoute()
const meta = ref<QuoteMeta | null>(null)
const denied = ref('')
const section = ref('quote')
const st = ref<QuoteState | null>(null)
const result = ref('')
const bad = ref(false)
const busy = ref(false)
const dragOn = ref(false)
/** 框里正被拖着的那几份（来源；按住选中的一行拖 = 选中的全部，按住没选中的一行只拖它，2026-11-28 多选）；
 *  屏顶屏底那两条「丢掉」哪一条正被压住 */
const moving = ref<string[] | null>(null)
const discardOn = ref<'top' | 'bottom' | null>(null)

/** 框里那几份（本地这一份是人眼前的；交给服务端之后照它回的 note 补上读出了什么） */
const sources = ref<QuoteSource[]>([])
/** 框里那几行的多选（2026-11-28 用户「所有文件列表都需要可以多选」，照资源管理器） */
const srcSel = useFileSelection(() => ({ [SRC_BOX]: sources.value.map((s) => s.src) }))
const spec = ref('')
const title = ref('')
const customer = ref('')
const titleFocused = ref(false)
const customerFocused = ref(false)
/** 利润系数那一格（2026-12-04）：正在打字时不让服务端交回来的冲掉 */
const profit = ref('')
const profitFocused = ref(false)
/** 品牌窗（「品牌…」= 这一单；条目右键 = 某一条，带利润系数那一格） */
const brandDlg = ref<{ open: boolean; itemKey: string; rows: QuoteBrandRow[]; picks: Record<string, string>;
  profit: string | null }>({ open: false, itemKey: '', rows: [], picks: {}, profit: null })
// 价目表那一段（2026-12-04）：prices/meta 第一次进那一段才取；改过价或参数，切回「报价」时重算眼前这一份
const pricesMeta = ref<PriceMeta | null>(null)
const pricesDenied = ref('')
const priceTab = ref('')
/** 价目表那一排的搜索框：框里眼下的字、去抖之后交给眼前那一页的词 */
const priceSearch = ref('')
const priceQuery = ref('')
let priceSearchTimer = 0
let pricesDirty = false
const sheets = ref<Record<string, string[]>>({})
const sheetTpl = ref({ all: '', some: '' })
/** 选中的条目（条目列表或计算明细里选中的那一行）——「上次报价」那一行按它摆 */
const pickedConfig = ref('')
const pickedItem = ref('')
const editKey = ref('')
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
const kb = ref<{ open: boolean; title: string; pages: { title: string; body: string }[]; why: string; at: number }>(
  { open: false, title: '', pages: [], why: '', at: 0 })

// 报价文件
const fileRows = ref<QuoteFileRow[]>([])
const fileColumns = ref<string[]>([])
const fileNote = ref('')
const search = ref('')
const fileSel = ref<number[]>([])
let fileAnchor: number | null = null
/** 最后点中的那一格（Ctrl+C 一份选中时复制它） */
let fileCell: { id: number | null; text: string } = { id: null, text: '' }

let readJob: JobHandle | null = null
let specTimer = 0
let searchTimer = 0
let transfer = ''

const names = computed(() => meta.value?.names ?? {})
const pageTitle = computed(() => session.shell?.pages?.pricing || meta.value?.page_title || '')
const items = computed(() => st.value?.items ?? [])
const lastLine = computed(() => (pickedConfig.value ? st.value?.last?.[pickedConfig.value] || '' : ''))

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

function fill(t: string, vals: Record<string, string | number>): string {
  let out = t || ''
  for (const [k, v] of Object.entries(vals)) out = out.split(`{${k}}`).join(String(v))
  return out
}

/** 服务端交回来的状态：照它摆；输入框正在打字的那一格不冲掉（`force` = 开了一份 / 开了一单 / 进门） */
function take(next: QuoteState, force = false) {
  st.value = next
  sources.value = next.sources.map((s) => ({ ...s }))
  if (force) spec.value = next.text
  if (force || !titleFocused.value) title.value = next.title
  if (force || !customerFocused.value) customer.value = next.customer
  if (force || !profitFocused.value) profit.value = next.profit ?? ''
  if (pickedItem.value && !next.items.some((i) => i.key === pickedItem.value)) {
    pickedItem.value = ''
    pickedConfig.value = ''
  }
  for (const s of sources.value) void probeSheets(s)
}

function reply(r: QuoteReply, force = false) {
  if (r.state) take(r.state, force)
  if (r.result !== undefined) say(r.result || '', Boolean(r.bad))
}

async function post(path: string, body: Record<string, unknown> = {}, force = false): Promise<QuoteReply | null> {
  try {
    const r = await api<QuoteReply>(path, { method: 'POST', body })
    reply(r, force)
    return r
  } catch (err) {
    say(errorText(err), true)
    return null
  }
}

// ================================================================ 框里的东西 → 读一遍、算一遍

function schedule(delay: number) {
  window.clearTimeout(specTimer)
  specTimer = 0
  if (delay <= 0) {
    void pushSources()
    return
  }
  specTimer = window.setTimeout(() => void pushSources(), delay)
}

async function pushSources() {
  // specTimer 只在「规格停笔还没交」那一段不为 0：离开页面时靠它判要不要补交（交过了再交一遍会拿眼前的空框冲掉开着的那一份）
  window.clearTimeout(specTimer)
  specTimer = 0
  const body = {
    sources: sources.value.map((s) => ({ src: s.src, name: s.name, sheets: s.sheets ?? null })),
    text: spec.value,
    title: title.value,
    customer: customer.value,
  }
  readJob?.close()
  readJob = null
  busy.value = true
  try {
    const started = await api<{ job_id: string }>('quote/sources', { method: 'POST', body })
    const handle = followJob<QuoteReply & { stale?: boolean; stopped?: boolean }>(started.job_id, {
      progress: (d) => {
        if (d.verb) {
          if (!transfer) transfer = startTransfer()
          reportTransfer(transfer, Number(d.done) || 0, Number(d.total) || 0, String(d.label || ''), String(d.verb || ''))
        }
      },
      done: (r) => {
        if (readJob !== handle) return
        finishRead()
        if (!r || r.stale || r.stopped) return
        // 读的这几秒里人又动了框 / 规格：照旧摆服务端算出来的价，但框里与规格那一格以眼前的为准
        const keepText = spec.value
        reply(r)
        spec.value = keepText
      },
      error: (message) => {
        if (readJob !== handle) return
        finishRead()
        say(message, true)
      },
    })
    readJob = handle
  } catch (err) {
    busy.value = false
    say(errorText(err), true)
  }
}

function finishRead() {
  readJob = null
  busy.value = false
  if (transfer) endTransfer(transfer)
  transfer = ''
}

function addSources(added: QuoteSource[]) {
  const known = new Set(sources.value.map((s) => s.src))
  const fresh = added.filter((s) => !known.has(s.src))
  if (!fresh.length) return
  sources.value = [...sources.value, ...fresh]
  schedule(0)
}

async function uploadInto(files: File[], pasted = false) {
  if (!files.length) return
  const have = new Set(sources.value.map((s) => s.name))
  const fresh = files.filter((f) => !have.has(f.name))
  if (!fresh.length) return
  try {
    const staged = await uploadFiles(fresh, { pasted })
    addSources(staged.map((s) => ({ src: `staged-${s.token}`, name: s.name, note: '', sheets: null })))
  } catch (err) {
    say(errorText(err), true)
  }
}

function libraryRows(data: DataTransfer | null): { id: number; name: string }[] {
  return libraryFilesIn(data)
}

function carries(ev: DragEvent): boolean {
  const types = Array.from(ev.dataTransfer?.types || [])
  return types.includes('Files') || types.includes(LIBRARY_MIME)
}

function onDragOver(ev: DragEvent) {
  if (!carries(ev)) return
  ev.preventDefault()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
  dragOn.value = true
}

function onDrop(ev: DragEvent) {
  dragOn.value = false
  const lib = libraryRows(ev.dataTransfer)
  if (lib.length) {
    ev.preventDefault()
    addSources(lib.map((r) => ({ src: `lib-${r.id}`, name: r.name, note: '', sheets: null })))
    return
  }
  if (!Array.from(ev.dataTransfer?.types || []).includes('Files')) return
  ev.preventDefault()
  // 拖进来的文件夹摊平成里面的单据（2026-11-05，同电脑版 check_drop_box.add_paths）：条目在这一下同步取下
  const pending = filesInDeep(ev.dataTransfer)
  void (async () => {
    const { files, folders } = await pending
    if (files.length) await uploadInto(files)
    for (const f of folders) await uploadDroppedFolder(f)
  })()
}

/** 一个拖进来的文件夹：里面的文件交进暂存，再由服务端照电脑版那一套口径挑哪几份算单据（uploads/folder） */
async function uploadDroppedFolder(folder: DroppedFolder) {
  if (!folder.files.length) return
  try {
    const staged = await uploadFiles(folder.files.map((x) => x.file))
    const entries = staged.map((s, k) => ({ token: s.token, rel: folder.files[k].rel }))
    const got = await api<{ keep: { token: string; name: string }[]; note: string }>('uploads/folder',
      { method: 'POST', body: { folder: folder.name, entries } })
    addSources(got.keep.map((k) => ({ src: `staged-${k.token}`, name: k.name, note: '', sheets: null })))
    if (got.note) say(got.note)
  } catch (err) {
    say(errorText(err), true)
  }
}

function onPaste(ev: ClipboardEvent) {
  if (section.value !== 'quote' || denied.value) return
  const t = ev.target as HTMLElement | null
  // 「规格」那一格里粘的是文件（剪贴板上有文件、或资源页复制来的库里的文件）就收成文件，粘的是字照常进那一格
  // （同电脑版规格小框：往上面粘一份复制的文件是交文件，不是插一段路径）；别的输入框一律不管
  const inSpec = !!t && t.id === SPEC_ID
  if (t && !inSpec && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  const lib = libraryRows(ev.clipboardData)
  if (lib.length) {
    ev.preventDefault()
    addSources(lib.map((r) => ({ src: `lib-${r.id}`, name: r.name, note: '', sheets: null })))
    return
  }
  const { files, pastedImage } = filesIn(ev.clipboardData, { paste: true })
  if (!files.length) return
  ev.preventDefault()
  void uploadInto(files, pastedImage)
}

async function dropStagedOf(gone: QuoteSource[]) {
  const staged = gone.filter((s) => s.src.startsWith('staged-'))
    .map((s) => ({ token: s.src.slice('staged-'.length), name: s.name, size: 0 }))
  if (staged.length) await dropStaged(staged)
}

/** 拿掉框里的几份（叉、右键「拿掉」、Delete、拖到「丢掉」）：几份一起拿也只重读重算一次 */
function removeSources(srcs: string[]) {
  const drop = new Set(srcs)
  const gone = sources.value.filter((s) => drop.has(s.src))
  if (!gone.length) return
  sources.value = sources.value.filter((s) => !drop.has(s.src))
  void dropStagedOf(gone)
  schedule(0)
}

/** 「清空」：框里的文件与「规格」那一格一起清（同电脑版 _clear_box）；只有规格里有字时也点得了 */
function clearBox() {
  if (!sources.value.length && !spec.value.trim()) return
  const gone = sources.value
  sources.value = []
  spec.value = ''
  void dropStagedOf(gone)
  schedule(0)
}

// ---- 框里那一行拖出去（同电脑版 check_drop_box：屏顶屏底「丢掉」= 拿掉，拖到桌面 / 资源管理器 = 下载、框里照留） ----

function onFileDragStart(ev: DragEvent, s: QuoteSource) {
  if (!ev.dataTransfer) return
  const keys = srcSel.dragKeys(SRC_BOX, s.src)
  ev.dataTransfer.setData(QUOTEFILE_MIME, s.src)
  // 拖到桌面 = 下载只认一份（浏览器的 DownloadURL 只收一个）：拖着几行时不带它
  if (keys.length === 1) setDownloadUrl(ev.dataTransfer, sourceUrl(s.src), s.name)
  ev.dataTransfer.effectAllowed = 'copyMove'
  moving.value = keys
}

function onFileDragEnd() {
  moving.value = null
  discardOn.value = null
}

function isQuoteFileDrag(ev: DragEvent): boolean {
  return !!moving.value?.length && !!ev.dataTransfer?.types.includes(QUOTEFILE_MIME)
}

function onDiscardOver(ev: DragEvent, where: 'top' | 'bottom') {
  if (!isQuoteFileDrag(ev)) return
  ev.preventDefault()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move'
  discardOn.value = where
}

function onDiscardDrop(ev: DragEvent) {
  const srcs = moving.value ?? []
  discardOn.value = null
  if (!srcs.length || !isQuoteFileDrag(ev)) return
  ev.preventDefault()
  moving.value = null
  removeSources(srcs)
}

/** 几份一份一份下载（浏览器自己会问存到哪儿）；一份没下成就说原因、接着下别的 */
async function downloadSources(rows: QuoteSource[]) {
  for (const s of rows) {
    try {
      await downloadSource(s.src, s.name)
    } catch (err) {
      say(errorText(err), true)
    }
  }
}

/** 框里一行的右键（同整理页、核对页那一行，2026-11-28 多选）：点在没选中的那一行上先只选它，菜单打在选中的那几行上 */
function fileMenu(ev: MouseEvent, s: QuoteSource) {
  srcSel.ensure(SRC_BOX, s.src)
  const keys = srcSel.picks(SRC_BOX)
  const rows = sources.value.filter((x) => keys.includes(x.src))
  const n = rows.length
  openMenu(ev, [
    { key: 'download', label: n > 1 ? zh.name.downloadN(n) : zh.name.download },
    { key: 'sep', label: '', divider: true },
    { key: 'remove', label: n > 1 ? zh.name.takeOutN(n) : zh.name.takeOut },
  ], (key) => {
    if (key === 'download') void downloadSources(rows)
    else if (key === 'remove') removeSources(rows.map((x) => x.src))
  })
}

/** 点框的标题或空白处：清掉选中、弹框的菜单 */
function boxMenu(ev: MouseEvent) {
  srcSel.clear(SRC_BOX)
  openMenu(ev, [
    { key: 'disk', label: names.value.pick || '' },
    { key: 'sep', label: '', divider: true },
    { key: 'clear', label: names.value.clear || '', disabled: !sources.value.length && !spec.value.trim() },
  ], (key) => {
    if (key === 'disk') void pickFiles().then((files) => (files.length ? uploadInto(files) : undefined))
    else if (key === 'clear') clearBox()
  })
}

function onSpecInput() {
  schedule(meta.value?.debounce_ms ?? 800)
}

// ---- 勾哪几张工作表（同核对页：工作簿多于一张表才有那一格） ----

async function probeSheets(s: QuoteSource) {
  if (!/\.(xls|xlsx|xlsm)$/i.test(s.name) || sheets.value[s.src]) return
  try {
    const got = await api<{ names: string[]; all?: string; some?: string }>(`check/sheets?src=${encodeURIComponent(s.src)}`)
    if (got.names.length > 1) {
      sheets.value = { ...sheets.value, [s.src]: got.names }
      if (got.all) sheetTpl.value = { all: got.all, some: got.some || '' }
    }
  } catch {
    // 看不出有几张表就当没得选
  }
}

function sheetText(s: QuoteSource): string {
  const all = sheets.value[s.src] || []
  if (all.length <= 1) return ''
  const want = all.filter((n) => (s.sheets || []).includes(n))
  if (!want.length) return fill(sheetTpl.value.all, { n: all.length })
  return fill(sheetTpl.value.some, { names: want.join('、'), n: all.length })
}

function sheetMenu(ev: MouseEvent, s: QuoteSource) {
  const all = sheets.value[s.src] || []
  const want = new Set(s.sheets && s.sheets.length ? s.sheets : all)
  openMenu(ev, all.map((n) => ({ key: n, label: n, checked: want.has(n) })), (key) => {
    const next = new Set(want)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    if (!next.size) return                       // 最后一张取不掉
    const one = sources.value.find((x) => x.src === s.src)
    if (!one) return
    one.sheets = next.size === all.length ? null : all.filter((n) => next.has(n))
    schedule(0)
  })
}

// ================================================================ 条目

function pickItem(key: string) {
  pickedItem.value = key
  pickedConfig.value = items.value.find((i) => i.key === key)?.config || ''
}

async function onCheck(key: string, yes: boolean) {
  await post('quote/confirm', { key, yes })
}

async function confirmAll() {
  await post('quote/confirm', { all: true })
}

// ---- 利润系数与品牌（2026-12-04，同电脑版 quote_workbench 条目框那两格与 quote_brand_dialog） ----

/** 利润系数改完（回车 / 点别处，同电脑版 editingFinished）：没报价、没改不交；核不过那一句照说、那一格摆回服务端那一份 */
async function commitProfit() {
  profitFocused.value = false
  if (!st.value?.has_quote) {
    profit.value = st.value?.profit ?? ''
    return
  }
  if (profit.value.trim() === (st.value.profit || '').trim()) return
  const r = await post('quote/profit', { text: profit.value })
  if (!r) profit.value = st.value?.profit ?? ''
}

/** 下拉第一项（不单选时用的那一家）：这一单写「用缺省（X）」，某一条写「跟这一单（X）」（同电脑版 first_option） */
function firstOption(row: QuoteBrandRow, item: boolean): string {
  const n = names.value
  const label = (item ? n.follow_quote : n.follow_default) || ''
  const got = item ? (row.quote_chosen || row.default || '') : (row.default || '')
  return got ? zh.data.withNote(label, got) : label
}

/** 一类的几项：「其他」的成员写「奥华（其他）」（同电脑版 options）；第一项交空串 = 不单选 */
function brandOptions(row: QuoteBrandRow, item: boolean): { value: string; label: string }[] {
  const others = row.others || {}
  return [{ value: '', label: firstOption(row, item) },
    ...(row.brands || []).map((b) => ({ value: b, label: others[b] ? zh.data.withNote(b, others[b]) : b }))]
}

/** 窗题：这一单叫「品牌」，某一条用右键那一项的名字去掉末尾的「…」（同电脑版） */
const brandTitle = computed(() => (brandDlg.value.itemKey ? (names.value.item_brands || '').replace(/…$/, '') : names.value.brands || ''))

function openBrands() {
  const rows = st.value?.brands ?? []
  if (!st.value?.has_quote || !rows.length) return
  brandDlg.value = { open: true, itemKey: '', rows, picks: Object.fromEntries(rows.map((r) => [r.cat, r.chosen || ''])),
    profit: null }
}

/** 条目右键「这一条的品牌与系数…」：这一条用到的几类（第一项「跟这一单（X）」）+ 这一条的利润系数 */
async function openItemBrands(key: string) {
  if (!st.value?.has_quote) return
  try {
    const got = await api<{ rows: QuoteBrandRow[]; profit: string }>(`quote/item-brands?key=${encodeURIComponent(key)}`)
    brandDlg.value = { open: true, itemKey: key, rows: got.rows,
      picks: Object.fromEntries(got.rows.map((r) => [r.cat, r.chosen || ''])), profit: got.profit ?? '' }
  } catch (err) {
    say(errorText(err), true)
  }
}

/** 「确定」：只重算一遍（`item_key` 给了是那一条单换，带上那一条的利润系数） */
async function applyBrands() {
  const d = brandDlg.value
  const body: Record<string, unknown> = { picks: { ...d.picks } }
  if (d.itemKey) {
    body.item_key = d.itemKey
    body.profit = (d.profit ?? '').trim()
  }
  brandDlg.value.open = false
  await post('quote/brands', body)
}

function itemMenu(ev: MouseEvent, key: string) {
  pickItem(key)
  if (!st.value?.has_quote) return
  openMenu(ev, [{ key: 'brands', label: names.value.item_brands || '' }], (k) => {
    if (k === 'brands') void openItemBrands(key)
  })
}

async function commitCustomer() {
  customerFocused.value = false
  if (!st.value?.has_quote || customer.value.trim() === (st.value?.customer || '').trim()) return
  await post('quote/customer', { text: customer.value })
}

async function showKnowledge() {
  try {
    const got = await api<{ pages: { title: string; body: string }[]; why: string; title: string }>('quote/knowledge')
    kb.value = { open: true, title: got.title, pages: got.pages, why: got.why, at: 0 }
  } catch (err) {
    say(errorText(err), true)
  }
}

// ================================================================ 价格

async function commitTitle() {
  titleFocused.value = false
  if (!st.value?.has_quote || title.value === (st.value?.title || '')) return
  await post('quote/title', { text: title.value })
}

function onNodeSelected(key: string) {
  // 计算明细里选中的是某一行（或它下面的格子 item:<键>:…）：摆那一行的「上次报价」
  if (!key.startsWith('item:')) return
  const k = key.split(':')[1] || ''
  const hit = items.value.find((i) => i.key === k)
  if (hit) {
    pickedItem.value = hit.key
    pickedConfig.value = hit.config
  }
}

async function onEdit(key: string, text: string) {
  await post('quote/value', { key, text })
}

async function onReset(key: string) {
  await post('quote/reset', { key })
}

async function discount() {
  const r = await post('quote/discount')
  if (r?.edit_key) {
    editKey.value = ''
    await nextTick()
    editKey.value = r.edit_key
  }
}

async function wholeItem() {
  if (!st.value?.has_quote) {
    await post('quote/whole', { name: '', amount: '' })
    return
  }
  const got = await askForm({
    title: names.value.whole || '',
    fields: [{ key: 'name', label: names.value.whole_name || '' }, { key: 'amount', label: names.value.whole_amount || '' }],
    values: { name: '', amount: '' },
    ok: names.value.ok || zh.name.ok,
  })
  if (!got || !String(got.name || '').trim()) return
  await post('quote/whole', { name: String(got.name || '').trim(), amount: String(got.amount || '').trim() })
}

/** 「新报价」（2026-12-03，同电脑版 quote_workbench.new_quote）：清掉框、规格、名称、客户与眼前这一份；
 *  眼前这一份改过没存，服务端先交回要问的那一句（问题 + 对象名），点了「新报价」才清 */
async function newQuote() {
  try {
    let r = await api<QuoteReply & { ask?: string; title?: string }>('quote/new', { method: 'POST', body: {} })
    if (r.ask) {
      const yes = await askConfirm({ title: r.title || names.value.new_quote || '', body: r.ask,
        ok: names.value.new_quote || '', danger: true })
      if (!yes) return
      r = await api<QuoteReply & { ask?: string; title?: string }>('quote/new', { method: 'POST', body: { confirm: true } })
    }
    if (r.ask) return
    // 停笔还没交的规格、在读的那一趟都作废（服务端也把那一趟作废了）
    window.clearTimeout(specTimer)
    specTimer = 0
    readJob?.close()
    finishRead()
    const gone = sources.value
    editKey.value = ''
    reply(r, true)
    void dropStagedOf(gone)
  } catch (err) {
    say(errorText(err), true)
  }
}

async function save() {
  const r = await post('quote/save', { title: title.value, customer: customer.value })
  if (r && !r.bad && section.value === 'files') await loadFiles()
}

async function finishReturn() {
  const r = await post('quote/finish-return')
  if (r?.go) go(r.go.page, r.go.params)
}

// ================================================================ 报价文件

async function loadFiles() {
  try {
    const got = await api<{ columns: string[]; note: string; rows: QuoteFileRow[] }>(
      `quote/files${search.value.trim() ? `?q=${encodeURIComponent(search.value.trim())}` : ''}`)
    fileColumns.value = got.columns
    fileNote.value = got.note
    fileRows.value = got.rows
    fileSel.value = fileSel.value.filter((id) => got.rows.some((r) => r.id === id))
  } catch (err) {
    say(errorText(err), true)
  }
}

const tableRows = computed(() => fileRows.value.map((r) => ({ id: r.id, values: r.cells })))

function onFilePick(id: number, ev: MouseEvent) {
  fileCell = { id, text: cellTextAt(ev) }
  const ids = fileRows.value.map((r) => r.id)
  if (ev.shiftKey && fileAnchor !== null && ids.includes(fileAnchor)) {
    const a = ids.indexOf(fileAnchor)
    const b = ids.indexOf(id)
    fileSel.value = ids.slice(Math.min(a, b), Math.max(a, b) + 1)
    return
  }
  if (ev.ctrlKey || ev.metaKey) {
    fileSel.value = fileSel.value.includes(id) ? fileSel.value.filter((x) => x !== id) : [...fileSel.value, id]
  } else fileSel.value = [id]
  fileAnchor = id
}

async function openFile(id: number) {
  const r = await post('quote/open', { doc_id: id }, true)
  if (r && !r.bad) pick('quote')
}

/** 选中那几份的字（每份一行、格间制表符，同电脑版「复制整行」） */
function fileRowsText(ids: number[]): string {
  const by = new Map(fileRows.value.map((r) => [r.id, r.cells.join('\t')]))
  return ids.map((id) => by.get(id) ?? '').filter(Boolean).join('\n')
}

function onFileMenu(ev: MouseEvent, id: number | null) {
  if (id === null) fileSel.value = []
  else if (!fileSel.value.includes(id)) {
    fileSel.value = [id]
    fileAnchor = id
  }
  const ids = fileSel.value.slice()
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(ids.length, false)
  // 同电脑版 install_row_menu（kind=quote_doc）：打开、复制「X」、复制整行、全选、从列表中删除、问 AI、转成订单。
  // 岗位用不了的项不摆（2026-11-02，session.can）：转成订单（pricing.to_order）、删除报价文件（pricing.delete）、问 AI（chat）
  const entries: MenuEntry[] = [
    { key: 'open', label: names.value.open || '', disabled: ids.length !== 1 },
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !fileRows.value.length },
  ]
  if (can('pricing.delete')) entries.push({ key: 'delete', label: names.value.delete || '', danger: true, disabled: !ids.length })
  if (isBuilt('chat') && can('chat')) {
    entries.push({ key: 'sep2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  }
  if (can('pricing.to_order')) {
    entries.push({ key: 'sep3', label: '', divider: true },
      { key: 'to_order', label: names.value.to_order || '', disabled: ids.length !== 1 })
  }
  openMenu(ev, entries, (key) => {
    if (key === 'open') void openFile(ids[0])
    else if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(fileRowsText(ids), copyWhat).then((s) => say(s))
    else if (key === 'all') fileSel.value = fileRows.value.map((r) => r.id)
    else if (key === 'ask') {
      const by = new Map(fileRows.value.map((r) => [r.id, r.title]))
      void askAi({ kind: 'table', table: 'quote_doc', rows: ids.map((i) => ({ title: by.get(i) || '' })) })
    }
    else if (key === 'to_order') void toOrder(ids[0])
    else if (key === 'delete') void removeFiles(ids)
  })
}

/** 报价文件那张表上的键：回车打开选中的那一份（同电脑版 itemActivated）、Ctrl+A 全选 */
function onFilesKey(ev: KeyboardEvent) {
  if (ev.key === 'Enter' && fileSel.value.length === 1) {
    ev.preventDefault()
    void openFile(fileSel.value[0])
  } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
    ev.preventDefault()
    fileSel.value = fileRows.value.map((r) => r.id)
  }
}

/** Ctrl+C（同电脑版 table_menu.copy_selection）：报价文件一份选中复制它的名称那一格、几份选中按行拼起来。
 *  光标在输入框里、或页面上选着一段字时不管 */
function onCopy(ev: ClipboardEvent) {
  if (section.value !== 'files' || denied.value) return
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  if (String(window.getSelection?.() ?? '').trim()) return
  const ids = fileSel.value.slice()
  if (!ids.length || !ev.clipboardData) return
  // 一份选中：复制点中的那一格（没点过哪一格就是第一格，同电脑版 copy_current）；几份选中：整行
  const one = ids.length === 1 ? fileRows.value.find((r) => r.id === ids[0]) : null
  const text = one ? (fileCell.id === one.id && fileCell.text ? fileCell.text : (one.cells[0] ?? '')) : fileRowsText(ids)
  if (!text) return
  ev.clipboardData.setData('text/plain', text)
  ev.preventDefault()
  const shown = text.length <= 40 ? text : `${text.slice(0, 40)}…`
  say(zh.result.copied(ids.length > 1 ? zh.data.copyRowsWhat(ids.length) : '', shown))
}

async function toOrder(id: number) {
  try {
    const got = await api<{ result: string; bad: boolean; order_id: number | null }>(
      `quote/files/${id}/to-order`, { method: 'POST' })
    say(got.result, got.bad)
    if (!got.bad) await loadFiles()
  } catch (err) {
    say(errorText(err), true)
  }
}

async function removeFiles(ids: number[]) {
  try {
    const q = await api<{ ask?: string; result?: string }>('quote/files/delete', { method: 'POST', body: { ids } })
    if (!q.ask) {
      if (q.result) say(q.result)
      return
    }
    const yes = await askConfirm({ title: names.value.delete || '', body: q.ask, ok: zh.name.delete, danger: true })
    if (!yes) return
    const done = await api<{ result: string }>('quote/files/delete', { method: 'POST', body: { ids, confirm: true } })
    say(done.result)
    fileSel.value = []
    await loadFiles()
  } catch (err) {
    say(errorText(err), true)
  }
}

watch(search, () => {
  window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => void loadFiles(), 250)
})

// ================================================================ 段、菜单、进门

/** 顶上那几段：「价目表」岗位用不了（`pricing.prices`）就根本不摆（同电脑版 `_apply_price_feature`） */
const sections = computed(() => (meta.value?.sections ?? []).filter((s) => s.key !== 'prices' || can('pricing.prices')))

/** 价目表那一段摆哪几个页签：流动价格、加工费、本厂参数只给有「维护价格」的人（同电脑版 EDITOR_TABS） */
const EDITOR_TABS = ['brands', 'fees', 'params']
const priceTabs = computed(() => (meta.value?.price_tabs ?? [])
  .filter((t) => !EDITOR_TABS.includes(t.key) || Boolean(pricesMeta.value?.can_edit)))

/** 加工费 / 本厂参数那两页是同一个组件的两样（约定价是 AgreedPricesSection） */
const BOOK_PARTS = ['fees', 'params'] as const
const booksPart = computed(() => BOOK_PARTS.find((k) => k === priceTab.value) ?? null)

/** 搜索框清空（换页签、或带着搜索词加的那一条被挡住时）：当场生效，不等去抖 */
function clearPriceSearch() {
  window.clearTimeout(priceSearchTimer)
  priceSearch.value = ''
  priceQuery.value = ''
}

watch(priceSearch, (v) => {
  window.clearTimeout(priceSearchTimer)
  if (!v.trim()) {
    priceQuery.value = ''
    return
  }
  priceSearchTimer = window.setTimeout(() => { priceQuery.value = priceSearch.value.trim() }, 250)
})
// 一个框筛眼前这一页：换页签就清空
watch(priceTab, () => clearPriceSearch())

/** 落到哪个页签（老的 items / rules / cost / prices 照 `price_tab_aliases` 认；没有这一页、或没权限的落到能摆的第一页） */
function settlePriceTab(want: string) {
  const key = meta.value?.price_tab_aliases?.[want] ?? want
  const keys = priceTabs.value.map((t) => t.key)
  if (keys.includes(key)) priceTab.value = key
  else if (!keys.includes(priceTab.value)) priceTab.value = keys[0] ?? ''
}

async function ensurePricesMeta() {
  if (pricesMeta.value || pricesDenied.value) return
  try {
    pricesMeta.value = await api<PriceMeta>('prices/meta')
    if (!pricesMeta.value.can_see) pricesDenied.value = pricesMeta.value.denied
  } catch (err) {
    say(errorText(err), true)
  }
}

async function enterPrices(want: string) {
  await ensurePricesMeta()
  settlePriceTab(want || priceTab.value || (pricesMeta.value?.can_edit ? 'brands' : 'books'))
}

/** 价目表里改过价或参数（同电脑版 `_on_prices_changed`） */
function onPricesChanged() {
  pricesDirty = true
}

/** 页头「AI 维护」（2026-12-06，同电脑版 `PricingActivity.start_maintain`）：只在「价目表」那一段、这个人用得了
 *  价目表维护时摆（名字走 shell）；点了开一个「价目表维护」对话、不替人发话；没开成的原因写在这一页的结果行上 */
const maintainName = computed(() => session.shell?.price_maintain ?? '')

async function startMaintain() {
  const why = await startPriceMaintain()
  if (why) say(why, true)
}

/** 明言AI 改过价目表（同电脑版 `on_prices_changed_outside`）：价目表那几张表重读（换 key 重挂），
 *  停在「报价」那一段时眼前这一份按新价重算，停在别的段时记着、回到「报价」再算 */
const priceEpoch = ref(0)
watch(() => chat.pricesTick, () => {
  priceEpoch.value += 1
  if (section.value === 'quote') {
    if (st.value?.has_quote) void recompute()
  } else {
    pricesDirty = true
  }
})

function pick(key: string) {
  const keys = sections.value.map((s) => s.key)
  section.value = keys.includes(key) ? key : 'quote'
  if (section.value === 'files') void loadFiles()
  else if (section.value === 'prices') void enterPrices('')
  else if (section.value === 'quote' && pricesDirty) {
    // 价目表里改过价或参数：眼前这一份按新的重算（quote/state 有报价就重算，不重读框里的文件）
    pricesDirty = false
    if (st.value?.has_quote) void recompute()
  }
}

async function recompute() {
  try {
    take((await api<{ state: QuoteState }>('quote/state')).state)
  } catch (err) {
    say(errorText(err), true)
  }
}

function openMenu(ev: MouseEvent, entries: MenuEntry[], on: (k: string) => void) {
  ev.preventDefault()
  ev.stopPropagation()
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items: entries, on }
}

async function loadState() {
  try {
    take((await api<{ state: QuoteState }>('quote/state')).state, true)
  } catch (err) {
    if (err instanceof ApiError && err.status === 403) denied.value = errorText(err)
    else say(errorText(err), true)
  }
}

/** 老调用里点名价目表那几段的 focus（2026-10-22 那一版的两段；设置页转过来的 `prices`），同电脑版 `_PRICE_FOCUS` */
const PRICE_FOCUS = ['items', 'rules', 'prices']

/** 地址上带来的那几样（同电脑版 apply_params）：`focus=prices|items|rules`（+ `tab=`）落到「价目表」那一段那一页；
 *  带着一单进门开这一单的报价 */
async function applyRoute() {
  const q = route.query
  let focus = String(q.focus || '').trim()
  if (PRICE_FOCUS.includes(focus)) {
    const tab = String(q.tab || '').trim() || (focus !== 'prices' ? focus : '')
    focus = 'prices'
    if (can('pricing.prices')) {
      await ensurePricesMeta()
      settlePriceTab(tab || priceTab.value || (pricesMeta.value?.can_edit ? 'brands' : 'books'))
    }
  }
  const oid = Number(q.order_id)
  if (q.order_id !== undefined && Number.isInteger(oid)) {
    await post('quote/open-order', { order_id: oid, return_to: String(q.return_to || ''), doc: String(q.doc || '') }, true)
    // 用过的那几样从地址上拿掉（返回 / 刷新不再开一遍；router.replace 不另记一格历史）
    const rest = { ...q }
    delete rest.order_id
    delete rest.return_to
    delete rest.doc
    void router.replace({ name: 'pricing', query: rest })
  } else {
    await loadState()
  }
  if (focus) pick(focus)
}

watch(() => route.fullPath, () => {
  if (route.name === 'pricing' && meta.value?.can_see && (route.query.order_id !== undefined || route.query.focus)) {
    void applyRoute()
  }
})

onMounted(async () => {
  window.addEventListener('paste', onPaste)
  window.addEventListener('copy', onCopy)
  try {
    meta.value = await api<QuoteMeta>('quote/meta')
  } catch (err) {
    say(errorText(err), true)
    return
  }
  if (!meta.value.can_see) {
    denied.value = meta.value.denied
    return
  }
  await applyRoute()
})

onBeforeUnmount(() => {
  window.removeEventListener('paste', onPaste)
  window.removeEventListener('copy', onCopy)
  window.clearTimeout(searchTimer)
  window.clearTimeout(priceSearchTimer)
  // 规格停笔还没交的那一下：离开前交出去（服务端照它读、算，回来时摆的就是它）
  if (specTimer) {
    window.clearTimeout(specTimer)
    void pushSources()
  }
  readJob?.close()
  readJob = null
  if (transfer) endTransfer(transfer)
})
</script>

<template>
  <div class="page-root quote">
    <header class="head">
      <h1 class="page-title">{{ pageTitle }}</h1>
      <!-- 新手引导「files」那一步指着这两段（电脑版指着「报价文件」那一颗） -->
      <div v-if="meta && !denied" class="segments" role="tablist" data-tour="files">
        <button v-for="s in sections" :key="s.key" type="button" role="tab" class="segment"
                :class="{ on: s.key === section }" :aria-selected="s.key === section" @click="pick(s.key)">{{ s.label }}</button>
      </div>
      <div v-if="meta && !denied && maintainName && section === 'prices'" class="head-actions">
        <a-button class="maintain" @click="startMaintain">{{ maintainName }}</a-button>
      </div>
    </header>

    <!-- 屏顶屏底「丢掉」放在 v-if 那一串（denied / 报价 / 报价文件）之前，别插在中间断了那一串 -->
    <template v-if="moving">
      <div class="discard top" :class="{ on: discardOn === 'top' }" @dragover="(ev: DragEvent) => onDiscardOver(ev, 'top')"
           @dragleave="discardOn = null" @drop="onDiscardDrop">{{ zh.name.discard }}</div>
      <div class="discard bottom" :class="{ on: discardOn === 'bottom' }"
           @dragover="(ev: DragEvent) => onDiscardOver(ev, 'bottom')" @dragleave="discardOn = null"
           @drop="onDiscardDrop">{{ zh.name.discard }}</div>
    </template>

    <div v-if="denied" class="denied" data-kind="data">{{ denied }}</div>

    <template v-else-if="meta && section === 'quote'">
      <div v-if="st?.returning" class="return-bar">
        <span class="return-extra" data-kind="data">{{ st.returning.extra }}</span>
        <a-button type="primary" @click="finishReturn">{{ st.returning.action }}</a-button>
      </div>

      <div class="cols">
        <!-- 要报价的文件 -->
        <section class="col source" :class="{ drag: dragOn }" data-tour="source"
                 @dragover="onDragOver" @dragleave="dragOn = false" @drop="onDrop">
          <div class="col-title" @click="boxMenu">{{ names.source_box }}</div>
          <ul v-if="sources.length" class="files" tabindex="0" role="listbox" aria-multiselectable="true"
              :aria-label="names.source_box" @click.self="boxMenu"
              @keydown="(ev: KeyboardEvent) => srcSel.onKey(ev, SRC_BOX, removeSources)">
            <li v-for="s in sources" :key="s.src" class="file" draggable="true" role="option"
                :aria-selected="srcSel.isPicked(SRC_BOX, s.src)"
                :class="{ moving: !!moving?.includes(s.src), on: srcSel.isPicked(SRC_BOX, s.src) }"
                @dragstart="(ev: DragEvent) => onFileDragStart(ev, s)" @dragend="onFileDragEnd"
                @click="(ev: MouseEvent) => srcSel.click(SRC_BOX, s.src, ev)"
                @contextmenu="(ev: MouseEvent) => fileMenu(ev, s)">
              <div class="file-main">
                <span class="file-name" :title="s.name" data-kind="data">{{ s.name }}</span>
                <IconButton icon="close" :size="12" :name="zh.name.removeFromBox(s.name)" class="remove"
                            @click="(ev: MouseEvent) => { ev.stopPropagation(); removeSources([s.src]) }" />
              </div>
              <button v-if="sheetText(s)" type="button" class="sheets" :title="sheetText(s)"
                      @click.stop="(ev: MouseEvent) => sheetMenu(ev, s)">{{ sheetText(s) }}</button>
              <div v-if="s.note" class="note" :title="s.note" data-kind="data">{{ s.note }}</div>
            </li>
          </ul>
          <div v-else class="empty" @click="boxMenu" />
          <label class="spec-name" :for="SPEC_ID">{{ names.spec }}</label>
          <textarea :id="SPEC_ID" v-model="spec" class="spec" rows="4" :aria-label="names.spec"
                    @input="onSpecInput" />
        </section>

        <!-- 条目 -->
        <section class="col items" data-tour="items">
          <a-input v-model:value="customer" :placeholder="names.customer" :aria-label="names.customer"
                   @focus="customerFocused = true" @blur="commitCustomer" @press-enter="commitCustomer" />
          <label class="profit-row">
            <span class="profit-name">{{ names.profit }}</span>
            <a-input v-model:value="profit" class="profit" :aria-label="names.profit"
                     @focus="profitFocused = true" @blur="commitProfit" @press-enter="commitProfit" />
          </label>
          <div v-if="st?.has_quote && st.brands?.length" class="brands-row">
            <span class="brands-line" :title="st.brands_line" data-kind="data">{{ st.brands_line }}</span>
            <a-button size="small" @click="openBrands">{{ names.brand_pick }}</a-button>
          </div>
          <div class="items-head">
            <span class="col-title">{{ names.items }}</span>
            <span class="count" data-kind="data">{{ st?.count_text }}</span>
          </div>
          <ul class="item-list" role="listbox">
            <li v-for="it in items" :key="it.key" class="item" :class="{ on: pickedItem === it.key, look: it.look }"
                role="option" :aria-selected="pickedItem === it.key" @click="pickItem(it.key)"
                @contextmenu="(ev: MouseEvent) => itemMenu(ev, it.key)">
              <a-checkbox :checked="it.checked" :aria-label="it.head"
                          @change="(e: { target: { checked: boolean } }) => onCheck(it.key, e.target.checked)" @click.stop />
              <div class="item-text">
                <div class="item-head" data-kind="data">{{ it.head }}</div>
                <div class="item-line" data-kind="data">{{ it.line }}</div>
              </div>
            </li>
          </ul>
          <a-button :disabled="!items.length" @click="confirmAll">{{ names.confirm_all }}</a-button>
          <a-button v-if="st?.kb?.show" @click="showKnowledge">{{ st.kb.label }}</a-button>
        </section>

        <!-- 价格 -->
        <section class="col price">
          <div class="price-head">
            <a-input v-model:value="title" class="title" :placeholder="names.title" :aria-label="names.title"
                     @focus="titleFocused = true" @blur="commitTitle" @press-enter="commitTitle" />
            <span class="total" :class="{ warn: st?.total_missing }" data-kind="data">{{ st?.total_text }}</span>
          </div>
          <FormulaTree class="tree" data-tour="tree" :tree="st?.view?.tree" :names="names" :edit-key="editKey"
                       @edit="onEdit" @reset="onReset" @select="onNodeSelected" @copied="(s: string) => say(s)" />
          <div v-if="lastLine" class="last" data-kind="data">{{ lastLine }}</div>
          <div v-if="st?.warnings" class="warnings" data-kind="data">{{ st.warnings }}</div>
          <div class="acts">
            <a-button @click="discount">{{ names.discount }}</a-button>
            <a-button @click="wholeItem">{{ names.whole }}</a-button>
            <a-button class="new-quote" @click="newQuote">{{ names.new_quote }}</a-button>
          </div>
          <a-button v-if="can('pricing.save')" type="primary" @click="save">{{ names.save }}</a-button>
        </section>
      </div>
    </template>

    <template v-else-if="meta && section === 'files'">
      <div class="bar">
        <a-input v-model:value="search" class="search" :placeholder="names.search" :aria-label="names.search" allow-clear />
      </div>
      <div v-if="fileNote" class="note-line" data-kind="data">{{ fileNote }}</div>
      <div class="table-wrap" tabindex="0" @keydown="onFilesKey">
        <DetailsTable :columns="fileColumns" :rows="tableRows" :selected="fileSel"
                      @pick="(id: number, ev: MouseEvent) => onFilePick(id, ev)" @open="(id: number) => openFile(id)"
                      @menu="(ev: MouseEvent, id: number | null) => onFileMenu(ev, id)" @clear="fileSel = []" />
      </div>
    </template>

    <template v-else-if="meta && section === 'prices'">
      <div v-if="pricesDenied" class="denied" data-kind="data">{{ pricesDenied }}</div>
      <div v-else-if="pricesMeta" class="prices-body">
        <div class="price-bar">
          <div class="segments price-tabs" role="tablist">
            <button v-for="t in priceTabs" :key="t.key" type="button" role="tab" class="segment"
                    :class="{ on: t.key === priceTab }" :aria-selected="t.key === priceTab" @click="priceTab = t.key">{{ t.label }}</button>
          </div>
          <a-input v-if="priceTab !== 'params'" v-model:value="priceSearch" class="search price-search"
                   :placeholder="zh.ph.search" :aria-label="zh.ph.search" allow-clear />
        </div>
        <div :key="priceEpoch" class="price-page">
          <BrandTableSection v-if="priceTab === 'brands'" :meta="pricesMeta" :q="priceQuery"
                             @say="(t: string, b: boolean) => say(t, b)" @changed="onPricesChanged"
                             @query-dropped="clearPriceSearch" />
          <AgreedPricesSection v-else-if="priceTab === 'books'" :meta="pricesMeta" :q="priceQuery"
                               :tab="String(route.query.tab || route.query.focus || '')"
                               @say="(t: string, b: boolean) => say(t, b)" @changed="onPricesChanged"
                               @query-dropped="clearPriceSearch" />
          <PriceBooksSection v-else-if="booksPart" :key="booksPart" :part="booksPart" :meta="pricesMeta" :q="priceQuery"
                             @say="(t: string, b: boolean) => say(t, b)" @changed="onPricesChanged"
                             @query-dropped="clearPriceSearch" />
        </div>
      </div>
    </template>

    <StateLine :text="result" :tone="bad ? 'error' : 'info'" :busy="busy" />

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items"
                 @pick="(k: string) => { menu.open = false; menu.on(k) }" @close="menu.open = false" />

    <a-modal :open="kb.open" :title="kb.title" :footer="null" width="760px" centered destroy-on-close
             @cancel="kb.open = false">
      <div v-if="!kb.pages.length" class="kb-why" data-kind="data">{{ kb.why }}</div>
      <div v-else class="kb">
        <ul class="kb-list">
          <li v-for="(p, i) in kb.pages" :key="i" :class="{ on: kb.at === i }" data-kind="data" @click="kb.at = i">
            {{ p.title }}
          </li>
        </ul>
        <div class="kb-body" data-kind="data">{{ kb.pages[kb.at]?.body }}</div>
      </div>
      <div class="keys">
        <a-button @click="kb.open = false">{{ names.close }}</a-button>
      </div>
    </a-modal>

    <!-- 品牌窗（同电脑版 quote_brand_dialog：一类一个下拉，只有名字没有价；某一条的多一格利润系数） -->
    <a-modal :open="brandDlg.open" :title="brandTitle" :footer="null" width="420px" centered destroy-on-close
             @cancel="brandDlg.open = false">
      <div class="brand-form">
        <template v-for="row in brandDlg.rows" :key="row.cat">
          <span class="brand-name" data-kind="data">{{ row.name || row.kind_zh }}</span>
          <a-select v-model:value="brandDlg.picks[row.cat]" :options="brandOptions(row, !!brandDlg.itemKey)"
                    :aria-label="row.name || row.kind_zh" />
        </template>
        <template v-if="brandDlg.profit !== null">
          <span class="brand-name">{{ names.profit }}</span>
          <a-input v-model:value="brandDlg.profit" :aria-label="names.profit" @press-enter="applyBrands" />
        </template>
      </div>
      <div class="keys">
        <a-button @click="brandDlg.open = false">{{ names.cancel }}</a-button>
        <a-button type="primary" @click="applyBrands">{{ names.ok }}</a-button>
      </div>
    </a-modal>
  </div>
</template>

<style scoped>
.quote {
  height: 100%;
  box-sizing: border-box;
  padding: 20px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
}

.head {
  display: flex;
  align-items: center;
  gap: 20px;
}

.page-title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
}

.head-actions {
  margin-left: auto;
  display: flex;
  gap: 8px;
}

.segments {
  display: flex;
  gap: 4px;
  padding: 3px;
  border-radius: var(--radius-button);
  background: var(--bg-strip);
}

.segment {
  border: 0;
  background: transparent;
  font: inherit;
  color: var(--text-secondary);
  padding: 4px 14px;
  border-radius: var(--radius-button);
  cursor: pointer;
}

.segment.on {
  background: var(--bg-card);
  color: var(--accent-primary);
  font-weight: 600;
}

.denied {
  color: var(--text-secondary);
  padding: 12px 0;
}

.return-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 10px;
  border-radius: var(--radius-button);
  background: var(--accent-soft);
}

.return-extra {
  flex: 1;
  color: var(--state-warn);
}

.cols {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 10px;
}

.col {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-card);
  background: var(--bg-card);
  border: 1px solid var(--border-card);
  box-sizing: border-box;
}

.col.source {
  flex: 4;
  border-style: dashed;
  border-color: var(--border-ctrl);
}

.col.source.drag {
  border: 2px solid var(--accent-primary);
  background: var(--bg-active);
}

.col.items {
  flex: 3;
}

.col.price {
  flex: 4;
}

.col-title {
  font-weight: 600;
}

.col.source .col-title {
  cursor: pointer;
}

.col.source.drag .col-title {
  color: var(--accent-primary);
}

.files {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  flex: 1;
  min-height: 0;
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

/* 选中的那几行（2026-11-28 多选）：同整理页、核对页框里选中的颜色 */
.file.on {
  background: var(--table-sel);
}

.file.moving {
  opacity: 0.5;
}

/* 屏顶屏底两条「丢掉」（同核对页、电脑版 ui/widgets/discard_zones.py）：只在拖着框里那一行时露出来 */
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

.table-wrap:focus {
  outline: none;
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

.note {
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
  text-align: left;
}

.empty {
  flex: 1;
  cursor: pointer;
}

.spec-name {
  color: var(--text-secondary);
  font-size: 0.875rem;
}

.spec {
  font: inherit;
  resize: vertical;
  min-height: 72px;
  padding: 6px 8px;
  border: 1px solid var(--border-ctrl);
  border-radius: var(--radius-button);
  background: var(--bg-input);
  color: var(--text-primary);
}

.items-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.profit-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.profit-name {
  color: var(--text-secondary);
  font-size: 0.875rem;
  white-space: nowrap;
}

.profit {
  flex: 1;
  min-width: 0;
}

.brands-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.brands-line {
  flex: 1;
  min-width: 0;
  color: var(--text-secondary);
  font-size: 0.875rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.brand-form {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  align-items: center;
  gap: 8px 10px;
}

.brand-name {
  color: var(--text-secondary);
}

.prices-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.price-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.price-tabs {
  align-self: flex-start;
}
.price-search {
  margin-left: auto;
}

.price-page {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.count {
  color: var(--text-secondary);
  margin-left: auto;
}

.item-list {
  list-style: none;
  margin: 0;
  padding: 0;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 4px;
  border-radius: var(--radius-button);
  cursor: default;
}

.item.on {
  background: var(--table-sel);
}

.item-text {
  min-width: 0;
}

.item-head {
  overflow-wrap: anywhere;
}

.item-line {
  color: var(--text-secondary);
  font-size: 0.875rem;
}

.item.look .item-line {
  color: var(--state-warn);
}

.price-head {
  display: flex;
  align-items: center;
  gap: 10px;
}

.title {
  flex: 1;
}

.total {
  font-size: 1.25rem;
  font-weight: 600;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.total.warn {
  color: var(--state-warn);
}

.tree {
  flex: 1;
}

.last,
.warnings {
  font-size: 0.875rem;
  color: var(--text-secondary);
}

.warnings {
  color: var(--state-warn);
}

.acts {
  display: flex;
  gap: 8px;
}

.acts .new-quote {
  margin-left: auto;
}

.bar {
  display: flex;
  align-items: center;
  gap: 8px;
}

.search {
  width: 280px;
}

.note-line {
  color: var(--text-secondary);
}

.table-wrap {
  flex: 1;
  min-height: 0;
}

.kb {
  display: flex;
  gap: 12px;
  height: 420px;
}

.kb-list {
  list-style: none;
  margin: 0;
  padding: 0;
  width: 220px;
  overflow-y: auto;
  border-right: 1px solid var(--border-subtle);
}

.kb-list li {
  padding: 6px 8px;
  cursor: pointer;
  border-radius: var(--radius-button);
}

.kb-list li.on {
  background: var(--table-sel);
}

.kb-body {
  flex: 1;
  overflow-y: auto;
  white-space: pre-wrap;
}

.kb-why {
  color: var(--text-secondary);
  padding: 8px 0;
}

.keys {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
</style>
