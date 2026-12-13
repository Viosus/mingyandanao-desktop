<!-- 资源页只读浏览（2026-10-26 网页版第 1 期），照电脑版 activity/orders_activity.py 的读那一半：
     - 面包屑「资源 > 项目名」；页眉那行库里统计 + 当前单（数据）；
     - 全局检索栏：客户、订单号（都能补全）、项目名称、业务员、等级、起始日期、截止日期；缺省折叠到只剩填了的几格；
       回车、选了一项、点「检索」就重列；「清除」放回全空。收件状态那一格是第 7 期（AI 收件箱）的事，这里没有；
     - 订单文件夹：大图标 / 详细信息两种看法、刷新、所有文件（当前范围）、排序（按下单日期 / 按最近改动 / 按订单号）；
       单击只选中，双击或回车进那一单的文件夹，右键：打开、复制、全选、只看这一单、只看这个客户、看这一单的文件；
     - 文件夹里四个页签：文件（两种看法；双击预览 PDF / 图片 / 纯文字，别的下载）、订单概况、更改记录、已制合同；
       「所有文件」视图是前三个，照检索栏；
     - 第 2 期加了写的那一半（composables/resourceActions.ts → web/server/routers/resources_write.py → 电脑版同一份 bll）：
       页眉三颗键「导入资料」（从电脑上选）「新建订单」「更多」，文件夹里面包屑旁「这一单的操作」；文件夹那一行「信息收集完全」；
       文件页签「归到订单」「改单据类型」「删除文件」；订单概况「填（改）订单号」「删除订单」；已制合同页签「放入已制合同」
       「移出已制合同」「删除文件」；右键多了删除、填（改）订单号、改状态、改单据类型、放进已制合同；
       拖文件进来：落在某张卡片上 = 进那个文件夹、导进那一单，落在空白处 = 当前单的文件夹（没有就是「所有文件」），
       停在「已制合同」页签上拖进来的放进那一格（同电脑版 on_files_dropped）；Ctrl+V 粘贴文件同拖进来。
       文件夹那一行「报价」、「更多」里「报价」「价目表与加价规则」（第 6 期，同电脑版 quote_current_order / open_pricing）；
       「导出订单/合同」（跳整理页）、「放进整理」等第 5 期再摆。
     「文件」页签文件下面那张合同预览（2026-11-05，跟上电脑版 2026-11-04：components/DocPreview.vue → routers/doc_preview.py
     → bll/inbox/doc_preview）：只在某一单的文件夹里摆（范围视图里没有「这一单」），文件在上、预览在下，中间那条能拖；
     文件或这一单的收件状态变了就重拼一次；岗位用不了「合同预览」（orders.preview）的人不摆。
     地址：#/orders（列表）、?folder=<订单编号>（文件夹）、?scope=1（所有文件）；别处点名一单带 order_id（同电脑版 apply_params）。
     数与字全是服务端照电脑版同一份判据给的（customer_overview / card_text / folder_text）。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, errorText } from '../api'
import CardGrid from '../components/CardGrid.vue'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import DocPreview from '../components/DocPreview.vue'
import FilePreview from '../components/FilePreview.vue'
import InboxTab from '../components/inbox/InboxTab.vue'
import OutsourceTab from '../components/OutsourceTab.vue'
import RebateTab from '../components/RebateTab.vue'
import IconButton from '../components/IconButton.vue'
import LineIcon from '../components/LineIcon.vue'
import { beijingToday } from '../clock'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { copyTextOf, orderMenu, type OrderMenuExtra, type OrderMenuHost } from '../composables/orderMenu'
import { makeOrderWrites } from '../composables/orderWrites'
import {
  bindFiles, createOrder, deleteNow, deleteQuestion, docKinds, importFiles, orderPicker, putFinalContracts, setDocKind,
  setPrivate,
  type ActionResult, type NewOrderFields,
} from '../composables/resourceActions'
import { useSelection } from '../composables/selection'
import CustomerProfileDialog from '../components/CustomerProfileDialog.vue'
import { importCustomerWorkbook, profileMeta } from '../customerProfiles'
import { downloadExport } from '../exportFiles'
import { exportDocOf, exportLedger } from '../exportsFlow'
import { askChoice, askConfirm, askForm } from '../dialogs'
import { downloadFile, fileUrl, setDownloadUrl } from '../files'
import { zh } from '../locale/zh-CN'
import { can, session } from '../session'
import { refreshBadges } from '../shell/badges'
import { filesIn, pickFiles } from '../uploads'
import { fillCopy, type LibraryFile } from '../libraryClipboard'
import type {
  CardJson, FileRowJson, FolderPayload, KeyLabel, MenuEntry, OrderRowJson, OrdersPayload, ResourceChoices, ScopePayload,
} from '../types'
import { handToCheck } from './checkState'
import { handToFormat } from './formatState'
import { askAi, giveFilesToChat } from '../chat/chatState'
import { isBuilt } from './registry'
import { emptyFilters, rememberViews, resourcesState as state, type FilterFields } from './resourcesState'

const route = useRoute()
const router = useRouter()

/** 2026-11-05 网页版对齐多交的几样（routers/resources.py，字都是电脑版 folder_text 那一份）：换了排法 / 看法、出了文件夹
 *  那一句，网格正中那一句，「新建订单」能不能点；文件夹里多一句「已打开…」 */
interface OrdersList extends OrdersPayload {
  sort_said?: Record<string, string>
  views_said?: Record<string, string>
  back_said?: string
  empty_text?: string
  can_new?: boolean
}
interface FolderMore extends FolderPayload {
  opened?: string
  /** 这个人能不能往「外协」里放、给外协看（2026-12-07：岗位那把钥匙 + 「外发给外协」能力，服务端判） */
  can_share_out?: boolean
  /** 这一单公开不公开、这个人能不能改（2026-12-08，服务端 `order_private.state`） */
  privacy?: { private: boolean; can_toggle: boolean }
}

const list = ref<OrdersList | null>(null)
const folder = ref<FolderMore | null>(null)
/** 列不出订单（连不上库）那一句：网格里一张卡片都没有时摆在正中（列不出不等于没有，不写「0 个」） */
const listDown = ref('')
/** 进了哪一单的文件夹、它的文件摆上了要说「已打开…」（同电脑版 `_folder_opened_sentence`）；导入那条路自己说，不报 */
let announceFor: number | null = null
let quietFor: number | null = null
const scopeData = ref<ScopePayload | null>(null)
const choices = ref<ResourceChoices>({ grades: [], salesmen: [], customers: [], order_numbers: [] })
const result = ref('')
const bad = ref(false)
const tab = ref('files')
const previewing = ref<FileRowJson | null>(null)
/** 「外协」页签那个组件（停在那一签上拖进来 / 粘进来、「移到 ▸ 外协」交给它） */
const outsourceTab = ref<InstanceType<typeof OutsourceTab> | null>(null)
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
let listSeq = 0
let folderSeq = 0

const pageTitle = computed(() => session.shell?.pages?.orders || '')
const folderId = computed(() => {
  const n = Number(route.query.folder)
  return Number.isInteger(n) && n > 0 ? n : null
})
const inScope = computed(() => !folderId.value && route.query.scope === '1')
const inside = computed(() => folderId.value !== null || inScope.value)
const part = computed(() => (folderId.value !== null ? folder.value : inScope.value ? scopeData.value : null))

const orderSel = useSelection<number>(() => (list.value?.rows ?? []).map((r) => r.id))
const fileSel = useSelection<number>(() => (part.value?.files ?? []).map((f) => f.id))
/** 「已制合同」那一张自己的选中（键 = 那几份文件；与「文件」页签那一张是两张表） */
const finalSel = useSelection<number>(() => (folder.value?.final ?? []).map((f) => f.id))
/** 更改记录：一行一个下标（同电脑版那张表：能选、能多选、能右键） */
const logSel = useSelection<number>(() => (part.value?.logs ?? []).map((_v, i) => i))
const logRows = computed(() => (part.value?.logs ?? []).map((v, i) => ({ id: i, values: v })))

const crumbTitle = computed(() => (folderId.value !== null ? folder.value?.title ?? '' : scopeData.value?.title ?? ''))
const crumbMissing = computed(() => folderId.value !== null && !!folder.value?.title_missing)
const meta = computed(() => (folderId.value !== null ? folder.value?.meta : scopeData.value?.meta) || '')
const stats = computed(() => (folderId.value !== null ? folder.value?.stats ?? '' : list.value?.stats ?? ''))
const tabs = computed(() => part.value?.tabs ?? [])

// ---- 检索栏 ----

const FIELD_KEYS: (keyof FilterFields)[] = ['customer', 'order_no', 'project_name', 'salesman', 'quality_grade',
  'date_from', 'date_to']
const filledCount = computed(() => FIELD_KEYS.filter((k) => String(state.filters[k] || '').trim()).length)
const collapseLabel = computed(() => (!state.collapsed ? zh.name.collapseFilters
  : filledCount.value ? zh.name.expandFiltersN(filledCount.value) : zh.name.expandFilters))

function shows(key: keyof FilterFields): boolean {
  return !state.collapsed || !!String(state.filters[key] || '').trim()
}

function containsOptions(all: string[], text: string) {
  const t = (text || '').trim().toLowerCase()
  return all.filter((v) => !t || v.toLowerCase().includes(t)).slice(0, 50).map((v) => ({ value: v }))
}

const customerOptions = computed(() => containsOptions(choices.value.customers, state.filters.customer))
const orderNoOptions = computed(() => containsOptions(choices.value.order_numbers, state.filters.order_no))
const salesmanOptions = computed(() => [{ value: '', label: zh.name.allSalesmen },
  ...choices.value.salesmen.map((s) => ({ value: s, label: s }))])
const gradeOptions = computed(() => [{ value: '', label: zh.name.allGrades },
  ...choices.value.grades.map((g) => ({ value: g, label: g }))])

function query(): string {
  const q = new URLSearchParams()
  for (const k of FIELD_KEYS) {
    const v = String(state.filters[k] || '').trim()
    if (v) q.set(k, v)
  }
  if (state.sort) q.set('sort', state.sort)
  if (state.inbox) q.set('inbox', state.inbox)
  return q.toString()
}

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

async function loadChoices() {
  try {
    choices.value = await api<ResourceChoices>('resources/choices')
  } catch {
    // 补全与下拉的名册取不到不拦列表：照旧用上一回的
  }
}

/** 列订单文件夹；回 true = 这一趟列成了、而且是最新的那一趟 */
async function loadList(): Promise<boolean> {
  const mine = ++listSeq
  try {
    const got = await api<OrdersList>(`resources/orders?${query()}`)
    if (mine !== listSeq) return false
    list.value = got
    listDown.value = ''
    state.sort = got.sort
    state.inbox = got.inbox ?? ''
    orderSel.keep()
    keepInboxPoll()
    return true
  } catch (err) {
    if (mine !== listSeq) return false
    // 连不上库（503，detail 是原因）：「列不出订单：打不开数据库——原因」摆在网格正中（同首页、同电脑版 grid_empty_text）；
    // 已经列出来的照旧留着（列不出不等于没有）
    if (err instanceof ApiError && err.status === 503) listDown.value = zh.result.listGate(err.message)
    say(errorText(err), true)
    return false
  }
}

async function loadFolder(id: number) {
  const mine = ++folderSeq
  try {
    const got = await api<FolderMore>(`resources/folder/${id}`)
    if (mine !== folderSeq) return
    folder.value = got
    fileSel.keep()
    finalSel.keep()
    logSel.clear()
    // 眼前这一签这个人没有（外协人员只有「外协」一签；岗位用不了的不摆）：落到他有的第一签
    if (got.tabs?.length && !got.tabs.some((t) => t.key === tab.value)) tab.value = got.tabs[0].key
    if (announceFor === id) {
      announceFor = null
      if (got.opened) say(got.opened)
    }
  } catch (err) {
    if (mine !== folderSeq) return
    announceFor = null
    say(errorText(err), true)
    void router.replace({ name: 'orders' })
  }
}

async function loadScope() {
  const mine = ++folderSeq
  try {
    const got = await api<ScopePayload>(`resources/scope?${query()}`)
    if (mine === folderSeq) {
      scopeData.value = got
      fileSel.keep()
      logSel.clear()
    }
  } catch (err) {
    if (mine === folderSeq) say(errorText(err), true)
  }
}

async function refresh() {
  say('')
  void loadChoices()
  await loadList()
  if (folderId.value !== null) await loadFolder(folderId.value)
  else if (inScope.value) await loadScope()
}

function search() {
  void refresh()
}

function clearFilters() {
  state.filters = emptyFilters()
  state.inbox = ''
  void refresh()
}

// ---- AI 收件箱：后台在读时隔几秒问一次版本号，变了再列一次（状态片跟着换；同电脑版 InboxBoard 换卡片）----

// 第一项是「全部收件状态」（组键空串），服务端照 folder_text.inbox_group_choices 交
const inboxGroupOptions = computed(() => (list.value?.inbox_groups ?? []).map((g) => ({ value: g.key, label: g.label })))
let inboxPoll: number | null = null

function stopInboxPoll() {
  if (inboxPoll !== null) window.clearInterval(inboxPoll)
  inboxPoll = null
}

function keepInboxPoll() {
  if (!list.value?.inbox_busy) {
    stopInboxPoll()
    return
  }
  if (inboxPoll !== null) return
  inboxPoll = window.setInterval(async () => {
    try {
      const v = await api<{ version: number; busy: boolean }>('inbox-version')
      if (v.version !== list.value?.inbox_version || !v.busy) await loadList()
    } catch {
      // 问不到就下一回再问
    }
  }, 4000)
}

// ---- 进出文件夹 ----

function enterFolder(id: number) {
  if (folderId.value !== id) folder.value = null
  tab.value = 'files'
  fileSel.clear()
  finalSel.clear()
  void router.push({ name: 'orders', query: { folder: String(id) } })
}

function enterScope() {
  scopeData.value = null
  tab.value = 'files'
  fileSel.clear()
  void router.push({ name: 'orders', query: { scope: '1' } })
}

function toList() {
  if (!inside.value) return
  void router.push({ name: 'orders' })
  // 「已回到资源列表。」（电脑版 leave_folder 那一句，folder_text.BACK_TO_LIST）
  if (list.value?.back_said) say(list.value.back_said)
}

watch(() => [folderId.value, inScope.value] as const, ([id, scoped], old) => {
  state.openFolder = id
  const was = old ? old[0] : null
  // 进了另一单的文件夹：它的文件摆上之后说「已打开…」（导入那条路由它自己说结果，不报）
  if (id !== null && id !== was) announceFor = quietFor === id ? null : id
  quietFor = null
  if (id !== null) void loadFolder(id)
  else if (scoped) void loadScope()
  // 刚出来的那张卡片画成选中（同电脑版）
  if (id === null && was !== null) orderSel.selected.value = [was]
}, { immediate: true })

// 别处点名一单（同电脑版 apply_params）：order_id = 进那一单的文件夹；customer / order_no = 填进检索栏重列；focus = 落到哪个页签
watch(() => route.query, (q) => {
  const oid = Number(q.order_id)
  const fields: Partial<FilterFields> = {}
  if (typeof q.customer === 'string') fields.customer = q.customer
  if (typeof q.order_no === 'string') fields.order_no = q.order_no
  const focus = typeof q.focus === 'string' ? q.focus : ''
  if (Number.isInteger(oid) && oid > 0) {
    if (focus === 'export' && folderId.value !== oid) quietFor = oid       // 接着出单据那一句由它自己说
    void router.replace({ name: 'orders', query: { folder: String(oid) } })
    if (['files', 'summary', 'log', 'inbox', 'final', 'outsource', 'rebate'].includes(focus)) tab.value = focus
    // 报价页「报价完成，回去出X」跳回来：接着出当初点的那一种（同电脑版 apply_params 的 focus=export）
    if (focus === 'export') void exportDocOf(oid, q.doc === 'contract' ? 'contract' : 'order', say)
    return
  }
  if (Object.keys(fields).length) {
    state.filters = { ...emptyFilters(), ...fields }
    void router.replace({ name: 'orders' })
    void refresh()
  }
  if (['files', 'summary', 'log', 'inbox', 'final', 'outsource', 'rebate'].includes(focus)) tab.value = focus
  if (focus === 'filter') {
    state.collapsed = false     // 首页「筛选」：检索栏只在资源页这一处（同电脑版）
    void router.replace({ name: 'orders' })
  }
  if (focus === 'new_folder') {
    // 首页「新建订单文件夹」：排到下一轮再弹「新建订单」那一扇（同电脑版 QTimer.singleShot(0)，别在切页那一串调用里当场弹）
    void router.replace({ name: 'orders' })
    window.setTimeout(() => { void newOrder() }, 0)
  }
}, { immediate: true })

// ---- 看法与排法 ----

// 换了才说那一句（「已切换成大图标。」，电脑版 set_folder_view / set_file_view 同一份字）
function setFolderView(v: 'cards' | 'rows') {
  const changed = state.folderView !== v
  state.folderView = v
  rememberViews()
  if (changed && list.value?.views_said?.[v]) say(list.value.views_said[v])
}

function setFileView(v: 'cards' | 'rows') {
  const changed = state.fileView !== v
  state.fileView = v
  rememberViews()
  if (changed && list.value?.views_said?.[v]) say(list.value.views_said[v])
}

/** 换排法：重列之后说「已改成按X。」（电脑版 set_sort 同一句；列不出那一句由 loadList 自己说） */
async function onSort({ key }: { key: string | number }) {
  const said = list.value?.sort_said?.[String(key)] ?? ''
  state.sort = String(key)
  rememberViews()
  if (await loadList() && said) say(said)
}

// ---- 右键菜单（订单那一份与首页共用：composables/orderMenu.ts） ----

function openMenu(ev: MouseEvent, items: MenuEntry[], on: (key: string) => void) {
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on }
}

// 写的那几项（第 2 期，composables/orderWrites.ts）：做完重列（开着的那一单被删了，重列时 loadFolder 读不到就退回列表）
const writes = makeOrderWrites(say, async () => { await refresh() })
// 客户资料（components/CustomerProfileDialog.vue，电脑版 customer_dialog 同一份字与判据）；
// 按库里这一单出订单 / 合同由表单页那一份接上
const profile = ref({ open: false, name: '' })
const menuExtra: OrderMenuExtra = {
  profile: (customer) => { profile.value = { open: true, name: customer } },
  // 按库里这一单出订单 / 合同（exportsFlow.exportDocOf → bll/exports_flow.precheck，同电脑版 _export_doc 的前置）
  exportDoc: (id, kind) => void exportDocOf(id, kind, say),
}

/** 当前客户（同电脑版 current_customer：开着的那一单的客户，否则检索栏里的客户） */
function currentCustomer(): string {
  return (folder.value && folderId.value !== null ? folder.value.order.customer : '') || state.filters.customer || ''
}

function onProfileClosed(text: string, saved: boolean) {
  profile.value = { open: false, name: '' }
  if (saved) void refresh().then(() => say(text))
  else say(text)
}

const orderHost: OrderMenuHost = {
  rows: () => list.value?.rows ?? [],
  cards: () => list.value?.cards ?? [],
  cardView: () => state.folderView === 'cards',
  selected: () => orderSel.selected.value,
  selectAll: () => orderSel.selectAll(),
  open: (id) => enterFolder(id),
  refilter: async () => {
    if (inside.value) void router.push({ name: 'orders' })
    await refresh()
  },
  say,
  writes,
  statuses: () => list.value?.statuses ?? [],
  extra: menuExtra,
}

/** 开着的那一单当成一行（面包屑旁「这一单的操作」只讲它，同电脑版 `_show_crumb_menu`） */
function folderRow(): OrderRowJson | null {
  const f = folder.value
  if (!f || folderId.value === null) return null
  return { id: f.id, values: f.order.values, customer: f.order.customer, order_no: f.order.order_no,
    order_nos: f.order.order_nos, status: f.order.status }
}

const crumbHost: OrderMenuHost = {
  ...orderHost,
  rows: () => {
    const r = folderRow()
    return r ? [r] : []
  },
  cards: () => [],
  cardView: () => false,
  selected: () => (folderId.value !== null ? [folderId.value] : []),
  selectAll: () => {},
}

function crumbMenu(ev: MouseEvent) {
  if (folderId.value === null) return
  const { items, on } = orderMenu(crumbHost, folderId.value)
  const rect = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  menu.value = { open: true, x: rect.left, y: rect.bottom, items: items.filter((i) => i.key !== 'all'), on }
}

// ---- 页眉：导入资料、新建订单、更多（名字由服务端照电脑版 folder_text.IMPORT_MENU / MORE_MENU 给） ----

/** 「更多」里各项做什么；不在这张表、也不是做好了的页的项不摆（报价、价目表等那几期再摆） */
const MORE_PAGES: Record<string, string> = { excel: 'excel', deliver: 'deliver' }
const moreHandlers: Record<string, () => void> = {
  scope: () => enterScope(),
  // 交付导出：带着开着的那一单去（交付页「生成合同文书」按它预填）
  deliver: () => void router.push({ name: 'deliver', query: folderId.value !== null ? { order_id: String(folderId.value) } : {} }),
  // 导出台账：照检索栏当场查任务单（bll/exports_flow.run_ledger，电脑版同一份），导成了就下载那一份
  ledger: () => void exportLedger(state.filters, folderId.value, say, (file) => {
    // 登记没成（id 是 null）的取不回来：那一句结果已经说过了
    if (file.id !== null) void downloadExport(file.id, file.name).catch((err) => say(errorText(err), true))
  }),
  customer_profile: () => { profile.value = { open: true, name: currentCustomer() } },
  // 报价（第 6 期）：有开着的那一单就带过去（同电脑版 open_pricing）；价目表 2026-12-04 挪回报价页「价目表」那一段
  // （原先在设置页，同电脑版 `_more_menu_actions`）
  pricing: () => void router.push({ name: 'pricing', query: folderId.value !== null ? { order_id: String(folderId.value) } : {} }),
  prices: () => void router.push({ name: 'pricing', query: { focus: 'prices' } }),
}
const importHandlers: Record<string, () => void> = {
  disk: () => void importFromDisk(),
  customer_list: () => void importCustomerList(),
}

/** 「导入客户资料表」（customerProfiles.importCustomerWorkbook，走电脑版同一条 importer.import_paths） */
async function importCustomerList() {
  const r = await importCustomerWorkbook({ customer: currentCustomer(), order_id: folderId.value })
  if (r.imported) {
    void refreshBadges()
    await refresh()
  }
  say(r.text)
}

function tidy(items: MenuEntry[]): MenuEntry[] {
  const out: MenuEntry[] = []
  for (const it of items) {
    if (it.divider && (!out.length || out[out.length - 1].divider)) continue
    out.push(it)
  }
  while (out.length && out[out.length - 1].divider) out.pop()
  return out
}

function moreMenu(ev: MouseEvent) {
  const entries = list.value?.more_menu ?? []
  const items = tidy(entries.map((e, i): MenuEntry | null => {
    if (e === null) return { key: `sep${i}`, label: '', divider: true }
    const page = MORE_PAGES[e.key]
    if (moreHandlers[e.key] || (page && isBuilt(page))) return { key: e.key, label: e.label }
    return null
  }).filter((x): x is MenuEntry => x !== null))
  const rect = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  menu.value = {
    open: true, x: rect.left, y: rect.bottom, items,
    on: (key) => {
      if (moreHandlers[key]) moreHandlers[key]()
      else if (MORE_PAGES[key]) void router.push({ name: MORE_PAGES[key] })
    },
  }
}

function importMenu(ev: MouseEvent) {
  const items = (list.value?.import_menu ?? []).filter((e: KeyLabel) => importHandlers[e.key])
    .map((e: KeyLabel) => ({ key: e.key, label: e.label }))
  const rect = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  menu.value = { open: true, x: rect.left, y: rect.bottom, items, on: (key) => importHandlers[key]?.() }
}

/** 先重列再说那一句（重列会把结果行清掉，同电脑版 refresh 之后才 setText） */
async function settle(r: ActionResult, again = true) {
  if (!r.bad) {
    void refreshBadges()
    if (again) await refresh()
  }
  say(r.text, r.bad)
}

/** 导进哪一单（同电脑版 on_files_dropped / import_paths 的 ctx）：落在某张卡片上的那一单；开着的文件夹；
 *  检索栏订单号框锁着的那一单；都没有就停在「所有文件」上、归到检索栏里的客户名下 */
async function runImport(files: File[], dropped: number | null = null) {
  let orderId: number | null = dropped ?? folderId.value
  if (orderId === null && !inScope.value) orderId = list.value?.current?.id ?? null
  if (orderId !== null && folderId.value !== orderId) {
    quietFor = orderId
    enterFolder(orderId)
  } else if (orderId === null && !inScope.value) enterScope()
  tab.value = 'files'
  say(zh.result.importStarted(files.length))
  const r = await importFiles(files, { orderId, customer: orderId === null ? state.filters.customer : '' })
  await settle(r)
}

async function importFromDisk() {
  const files = await pickFiles()
  if (!files.length) {
    say(zh.result.noFilesChosen)
    return
  }
  await runImport(files)
}

async function runFinal(files: File[]) {
  if (folderId.value === null) return
  say(zh.result.finalStarted(files.length))
  const r = await putFinalContracts(files, folderId.value)
  await settle(r)
  if (!r.bad) tab.value = 'final'
}

async function pickFinal() {
  const files = await pickFiles({ accept: '.xls,.xlsx,.pdf,.docx,.png,.jpg,.jpeg' })
  if (!files.length) {
    say(zh.result.noFilesChosen)
    return
  }
  await runFinal(files)
}

async function newOrder() {
  const values = await askForm({
    title: zh.name.newOrder, ok: zh.name.newOrderCreate,
    fields: [
      // 客户没填「新建」灰着（同电脑版 new_order_dialog._sync）
      { key: 'customer', label: zh.name.customerField, options: choices.value.customers, required: true },
      { key: 'order_no', label: zh.name.orderNo },
      { key: 'project_name', label: zh.name.project },
      { key: 'order_date', label: zh.name.orderDate, date: true },
      { key: 'delivery_date', label: zh.name.deliveryDate, date: true },
      // 「不公开」（2026-12-08）：只有自己看得见；登录了公司账号的人才摆（同电脑版 NewOrderDialog）
      ...(choices.value.can_private ? [{ key: 'private', label: zh.name.privateFolder, check: true }] : []),
    ],
    // 客户预填：开着的那一单的客户，否则检索栏里的客户（同电脑版）；下单日期今天（北京时间）
    values: {
      customer: folder.value?.order.customer || state.filters.customer || '', order_no: '', project_name: '',
      order_date: beijingToday(), delivery_date: '', private: '',
    },
  })
  if (!values) {
    say(zh.result.noNewOrder)
    return
  }
  const { private: hidden, ...rest } = values
  const r = await createOrder({ ...(rest as unknown as NewOrderFields), private: hidden === '1' })
  if (r.bad || !r.orderId) {
    say(r.text, true)
    return
  }
  void refreshBadges()
  await loadList()
  quietFor = r.orderId      // 「已新建一单，已打开…」那一句已经说了
  enterFolder(r.orderId)
  say(r.text)
}

// ---- 文件：归到订单、改单据类型、放进 / 移出已制合同、删除 ----

async function changeKind(ids: number[]) {
  if (!ids.length) {
    say(zh.result.noFileSelected, true)
    return
  }
  const kinds = await docKinds()
  if (!kinds) {
    say(zh.result.unreachable, true)
    return
  }
  const current = fileById(ids[0])?.doc_kind || ''
  const v = await askChoice({ title: kinds.title, prompt: kinds.prompt.replace('{n}', String(ids.length)),
    options: kinds.kinds, value: kinds.kinds.some((k) => k.key === current) ? current : undefined })
  if (v === null || !v) return
  await settle(await setDocKind(ids, v))
}

async function markFinal(ids: number[], on: boolean) {
  if (!ids.length) {
    say(zh.result.noFileSelected, true)
    return
  }
  const kinds = await docKinds()
  if (!kinds) {
    say(zh.result.unreachable, true)
    return
  }
  await settle(await setDocKind(ids, on ? kinds.final : 'unknown'))
}

async function bind(ids: number[]) {
  if (!ids.length) {
    say(zh.result.noFileSelected, true)
    return
  }
  const p = await orderPicker(state.filters.customer)
  if ('text' in p) {
    say(p.text, true)
    return
  }
  const options = [{ key: '', label: p.unbind }, ...p.orders.map((o) => ({ key: String(o.id), label: o.label }))]
  const v = await askChoice({ title: p.title, prompt: p.prompt, options,
    value: folderId.value !== null ? String(folderId.value) : '' })
  if (v === null) return
  await settle(await bindFiles(ids, v === '' ? null : Number(v)))
}

async function removeFiles(ids: number[]) {
  if (!ids.length) {
    say(zh.result.noFileSelected, true)
    return
  }
  const q = await deleteQuestion('files', ids)
  if (!q.ask) {
    if (q.said) say(q.said.text, q.said.bad)
    return
  }
  const yes = await askConfirm({ title: zh.name.deleteFile, body: q.ask, ok: zh.name.delete, danger: true,
    cancel: zh.name.thinkAgain })
  if (!yes) return
  await settle(await deleteNow('files', ids))
}

const canComplete = computed(() => !!folder.value && folder.value.order.status !== 'complete')

function markComplete() {
  if (folderId.value !== null) void writes.status([folderId.value], 'complete')
}

/** 「改成不公开 / 改成公开」（2026-12-08）：只给能改的人摆（建的人 / 主人，服务端判）；改完重列 */
async function togglePrivate() {
  const p = folder.value?.privacy
  if (folderId.value === null || !p) return
  const r = await setPrivate(folderId.value, !p.private)
  if (!r.bad) {
    void refreshBadges()
    await refresh()
  }
  say(r.text, r.bad)
}

/** 文件夹那一行的「报价」：到报价页给这一单报价（同电脑版 quote_current_order） */
function quoteThis() {
  if (folderId.value !== null) void router.push({ name: 'pricing', query: { order_id: String(folderId.value), focus: 'quote' } })
}

function renameFolder() {
  const f = folder.value
  if (f) void writes.rename(f.id, f.order.order_nos ?? (f.order.order_no ? [f.order.order_no] : []))
}

function deleteFolder() {
  if (folderId.value !== null) void writes.remove([folderId.value], 'button')
}

// ---- 拖文件出去（拖到桌面 / 资源管理器 = 下载；同电脑版「拖出到资源管理器」那一下，浏览器里就是下载那份文件；
//      拖到右半边明言AI 上 = 放进对话） ----

function dragOut(ev: DragEvent, id: number | null) {
  const f = fileById(id)
  if (!f || !ev.dataTransfer) return
  // Chrome / Edge 认这个格式：拖到桌面上就按这个名字下载；只拖了一份（同资源页里拖出去那一张）
  setDownloadUrl(ev.dataTransfer, fileUrl(f.id), f.file_name || String(f.id))
  // 拖进明言AI（第 4 期）：本来就在库里的文件，按编号记进对话（同电脑版 library_mime，不再登记一遍）
  const sel = selOf().selected.value
  const picked = sel.includes(f.id) ? sel : [f.id]
  const rows = picked.map((id) => fileById(id)).filter((x): x is FileRowJson => !!x)
    .map((x) => ({ id: x.id, name: x.file_name }))
  ev.dataTransfer.setData('application/x-brain-files', JSON.stringify(rows))
  ev.dataTransfer.effectAllowed = 'copy'
}

// ---- 拖文件进来 / 粘贴文件 ----

const dropKey = ref<number | null>(null)
const dragging = ref(false)

function dragHasFiles(ev: DragEvent): boolean {
  // 自己页上拖出去的那张不算拖进来（它带的是 DownloadURL，不带 Files）
  return !!ev.dataTransfer && Array.from(ev.dataTransfer.types || []).includes('Files')
}

/** 落在哪张订单卡片 / 哪一行上（只在列表那一层认；文件夹里落在哪都是这一单） */
function cardUnder(ev: DragEvent): number | null {
  if (inside.value) return null
  const el = (ev.target as HTMLElement | null)?.closest?.('[data-card-key]')
  const k = el ? Number(el.getAttribute('data-card-key')) : NaN
  return Number.isInteger(k) && k > 0 ? k : null
}

function onDragOver(ev: DragEvent) {
  if (!dragHasFiles(ev)) return
  ev.preventDefault()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
  dragging.value = true
  dropKey.value = cardUnder(ev)
}

function onDragLeave(ev: DragEvent) {
  const root = ev.currentTarget as HTMLElement
  if (!ev.relatedTarget || !root.contains(ev.relatedTarget as Node)) {
    dragging.value = false
    dropKey.value = null
  }
}

/** 拖进来 / 粘进来落到哪：已制合同那一签（orders.final）、外协那一签（能外发的人，2026-12-07）或导入（orders.import）；
 *  岗位用不了的一概不收（2026-11-02） */
function dropLands(): 'final' | 'outsource' | 'import' | '' {
  if (folderId.value !== null && tab.value === 'final') return can('orders.final') ? 'final' : ''
  if (folderId.value !== null && tab.value === 'outsource') return folder.value?.can_share_out ? 'outsource' : ''
  return can('orders.import') ? 'import' : ''
}

async function onDrop(ev: DragEvent) {
  if (!dragHasFiles(ev)) return
  ev.preventDefault()
  const key = cardUnder(ev)
  dragging.value = false
  dropKey.value = null
  const lands = dropLands()
  if (!lands) return
  const { files } = filesIn(ev.dataTransfer)
  if (!files.length) return
  if (lands === 'final') await runFinal(files)
  else if (lands === 'outsource') await outsourceTab.value?.putFiles(files)
  else await runImport(files, key)
}

function onPaste(ev: ClipboardEvent) {
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  const lands = dropLands()
  if (!lands) return
  // 资源页只收文件、不收截图（同电脑版：粘贴图片只接在整理 / 核对 / 新建文件夹那几个文件框上）
  const { files, pastedImage } = filesIn(ev.clipboardData, { paste: true })
  if (!files.length || pastedImage) return
  ev.preventDefault()
  if (lands === 'final') void runFinal(files)
  else if (lands === 'outsource') void outsourceTab.value?.putFiles(files)
  else void runImport(files)
}

/** 右键：点在没选中的那一张上先选它；点在空白处**不动选中**（同电脑版：右键空白处不清选中，菜单讲选着的那几张） */
function onOrderMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) orderSel.ensure(id)
  const { items, on } = orderMenu(orderHost, id, ev)
  openMenu(ev, items, on)
}

/** 「文件」页签是大图标时那几张的全部信息，否则（含「已制合同」那一张表）是那几行看得见的几格 */
function fileCopyText(ids: number[]): string {
  if (tab.value !== 'final' && state.fileView === 'cards') {
    const cards = new Map((part.value?.file_cards ?? []).map((c) => [c.key, c.copy]))
    return ids.map((id) => cards.get(id) ?? '').join('\n')
  }
  const source = tab.value === 'final' ? folder.value?.final ?? [] : part.value?.files ?? []
  const rows = new Map(source.map((r) => [r.id, r.values.join('\t')]))
  return ids.map((id) => rows.get(id) ?? '').join('\n')
}

/** 眼前这一张文件表的选中：「已制合同」页签是它自己那一张，别的是「文件」页签那一张 */
function selOf() {
  return tab.value === 'final' ? finalSel : fileSel
}

/** 这几份文件（库里的编号 + 名字），给「复制文件」与 Ctrl+C（同电脑版 library_mime） */
function libraryOf(ids: number[]): LibraryFile[] {
  return ids.map((id) => fileById(id)).filter((f): f is FileRowJson => !!f)
    .map((f) => ({ id: f.id, name: f.file_name || String(f.id) }))
}

/** 「已复制文件：A、B、C……」（同电脑版 table_menu.copy_files：只列前三个） */
function copiedFilesSaid(rows: LibraryFile[]): string {
  const names = rows.map((r) => r.name)
  const shown = names.slice(0, 3).join('、') + (names.length > 3 ? '……' : '')
  return names.length > 1 ? zh.result.copiedFileN(names.length, shown) : zh.result.copiedFile(shown)
}

/** Ctrl+C（同电脑版 table_menu.copy_selection）：文件那一块选中了文件 = 连文件一起复制（粘进输入框是那段字，粘进整理 / 核对 /
 *  明言AI 是那几份文件）；订单文件夹选中了几张 = 复制它们的信息。光标在输入框里、或页面上选着一段字时不管（浏览器照常复制字） */
function onCopy(ev: ClipboardEvent) {
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  if (String(window.getSelection?.() ?? '').trim()) return
  if (inside.value && (tab.value === 'files' || tab.value === 'final') && selOf().selected.value.length) {
    const ids = [...selOf().selected.value]
    const rows = libraryOf(ids)
    if (rows.length && fillCopy(ev, rows, fileCopyText(ids))) say(copiedFilesSaid(rows))
    return
  }
  if (!inside.value && orderSel.selected.value.length) {
    const ids = [...orderSel.selected.value]
    const text = copyTextOf(orderHost, ids)
    if (!text || !ev.clipboardData) return
    ev.clipboardData.setData('text/plain', text)
    ev.preventDefault()
    const [, what] = copyLabels(ids.length, state.folderView === 'cards')
    say(zh.result.copied(what, text.length <= 40 ? text : `${text.slice(0, 40)}…`))
  }
}

function fileById(id: number | null): FileRowJson | null {
  if (id === null) return null
  return (part.value?.files ?? []).find((f) => f.id === id) ?? (folder.value?.final ?? []).find((f) => f.id === id) ?? null
}

/** 文件的右键：点在没选中的那一份上先选它；点在空白处**不动选中**、讲选着的那几份（只选着一份时「预览」「下载」讲它，同电脑版
 *  table_menu._anchor_number） */
function fileMenu(ev: MouseEvent, id: number | null) {
  const inFinal = tab.value === 'final'
  const sel = selOf()
  if (id !== null) sel.ensure(id)
  const ids = [...sel.selected.value]
  const anchor = fileById(id ?? (ids.length === 1 ? ids[0] : null))
  // 2026-12-07 第 9 条（用户「复制和预览这种功能不重要，重要的是能在应用里面来回转、自由存储」）：不摆「预览」与复制那几项
  // （双击就是预览、Ctrl+C 照旧复制），「放进…」收进「发送到」「移到」两个子菜单（同电脑版 orders_activity 那一份）
  const items: MenuEntry[] = [
    { key: 'download', label: zh.name.download, disabled: !anchor },
    { key: 'sep2', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !(inFinal ? folder.value?.final.length : part.value?.files.length) },
  ]
  // 岗位用不了的项不摆（2026-11-02，session.can）：删除（orders.delete）、改单据类型 / 移到（orders.edit）、已制合同（orders.final）、
  // 问 AI（chat）、发送到那几页
  if (can('orders.delete')) {
    items.push({ key: 'delete', label: ids.length > 1 ? zh.name.deleteFromList + zh.data.rowsCount(ids.length) : zh.name.deleteFromList,
      danger: true, disabled: !ids.length })
  }
  items.push({ key: 'sep3', label: '', divider: true })
  if (!inFinal && can('orders.edit')) items.push({ key: 'kind', label: zh.name.changeDocKind, disabled: !ids.length })
  const send: MenuEntry[] = []
  if (isBuilt('format') && can('format')) send.push({ key: 'format', label: zh.name.sendTargetFormat, disabled: !ids.length })
  if (isBuilt('check') && can('check')) {
    for (const n of [1, 2]) send.push({ key: `check${n}`, label: zh.name.sendTargetCheck(n), disabled: !ids.length })
  }
  if (isBuilt('chat') && can('chat')) send.push({ key: 'tochat', label: zh.name.sendTargetChat, disabled: !ids.length })
  if (send.length) items.push({ key: 'send', label: zh.name.sendTo, disabled: !ids.length, children: send })
  const move: MenuEntry[] = []
  if (can('orders.edit')) move.push({ key: 'move', label: zh.name.moveOtherFolder, disabled: !ids.length })
  if (can('orders.final')) {
    if (inFinal) move.push({ key: 'unfinal', label: zh.name.moveFiles, disabled: !ids.length })
    else if (folderId.value !== null) move.push({ key: 'final', label: zh.name.moveFinal, disabled: !ids.length })
  }
  // 「移到 ▸ 外协」（2026-12-07，同电脑版 move_into_outsource）：挪进外协、挑给哪几位看；能外发的人才摆
  if (!inFinal && folderId.value !== null && folder.value?.can_share_out) {
    move.push({ key: 'outsource', label: zh.name.moveOutsource, disabled: !ids.length })
  }
  if (move.length) items.push({ key: 'moveto', label: zh.name.moveTo, disabled: !ids.length, children: move })
  // 问 AI（第 4 期，同电脑版两张表的右键）：问句由服务端照电脑版拼
  if (isBuilt('chat') && can('chat')) items.push({ key: 'sep-ask', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  openMenu(ev, items, (key) => {
    if (key === 'download' && anchor) void download(anchor)
    else if (key === 'all') sel.selectAll()
    else if (key === 'delete') void removeFiles(ids)
    else if (key === 'kind') void changeKind(ids)
    else if (key === 'final') void markFinal(ids, true)
    else if (key === 'unfinal') void markFinal(ids, false)
    else if (key === 'outsource') void moveIntoOutsource(ids)
    else if (key === 'move') void moveToFolder(ids)
    else if (key === 'check1' || key === 'check2') sendToCheck(ids, key === 'check1' ? 1 : 2)
    else if (key === 'format') sendToFormat(ids)
    else if (key === 'tochat') void giveFilesToChat(libraryOf(ids))
    else if (key === 'ask') void askAi({ kind: inFinal ? 'final' : 'files', ids })
  })
}

/** 「移到 ▸ 外协」：换到「外协」页签，交给那个组件挑人、挪进去（它刚露出来时先等它把名单读好） */
async function moveIntoOutsource(ids: number[]) {
  if (!ids.length) {
    say(zh.result.noFileSelected, true)
    return
  }
  tab.value = 'outsource'
  await nextTick()
  await outsourceTab.value?.moveIn(ids)
}

/** 「移到 ▸ 另一个文件夹…」（同电脑版 move_files_to_folder，2026-12-07）：全部看得见的单里挑一单（不照检索栏筛），挂过去；
 *  挑的就是开着的这一单时不动、说一句 */
async function moveToFolder(ids: number[]) {
  if (!ids.length) {
    say(zh.result.noFileSelected, true)
    return
  }
  const p = await orderPicker('')
  if ('text' in p) {
    say(p.text, true)
    return
  }
  const options = p.orders.map((o) => ({ key: String(o.id), label: o.label }))
  const v = await askChoice({ title: zh.name.moveFolderTitle, prompt: '', options,
    value: folderId.value !== null ? String(folderId.value) : undefined })
  if (v === null || v === '') return
  if (folderId.value !== null && Number(v) === folderId.value) {
    say(zh.result.movedNowhere)
    return
  }
  await settle(await bindFiles(ids, Number(v)))
}

/** 更改记录的右键（同电脑版 install_row_menu(kind="change_log")：没有「打开」、没有所属文件）：复制「X」/ 复制整行、全选、问 AI。
 *  问 AI 交那几行的「内容」那一格（电脑版那一行认得出的标识就是它，`chat_text.default_question`） */
function logMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) logSel.ensure(id)
  const logs = part.value?.logs ?? []
  const ids = [...logSel.selected.value].filter((i) => i >= 0 && i < logs.length).sort((a, b) => a - b)
  const [copyLabel, copyWhat] = copyLabels(ids.length, false)
  const cell = cellTextAt(ev)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !logs.length },
  ]
  if (isBuilt('chat') && can('chat')) items.push({ key: 'sep-ask', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  openMenu(ev, items, (key) => {
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(ids.map((i) => logs[i].join('\t')).join('\n'), copyWhat).then((s) => say(s))
    else if (key === 'all') logSel.selectAll()
    else if (key === 'ask') void askAi({ kind: 'table', table: 'change_log', rows: ids.map((i) => ({ text: logs[i][4] ?? '' })) })
  })
}

/** 把这几份交给整理页「要转的文件」那个框（同电脑版 send_files_to("format")）：跳过去，由那一页取回、放进框 */
function sendToFormat(ids: number[]) {
  const files = ids.map((id) => fileById(id)).filter((f): f is FileRowJson => !!f)
    .map((f) => ({ id: f.id, name: f.file_name }))
  if (!files.length) return
  handToFormat(files)
  void router.push({ name: 'format' })
}

/** 「导出订单/合同」：跳整理页、把「从这一单的文件里选（含云端）」端出来，缺省「转 Excel · 加工承揽合同」
 *  （同电脑版 export_doc_via_format；当前单就是开着的这个文件夹，整理页从资源页认它） */
function exportViaFormat() {
  if (folderId.value === null) return
  void router.push({ name: 'format', query: { focus: 'pick_order_file', target: 'xlsx', option: 'contract' } })
}

/** 把这几份交给核对页的第 n 个框（同电脑版 send_files_to）：跳过去，由那一页放进框、跑核对 */
function sendToCheck(ids: number[], n: number) {
  const files = ids.map((id) => fileById(id)).filter((f): f is FileRowJson => !!f)
    .map((f) => ({ id: f.id, name: f.file_name }))
  if (!files.length) return
  handToCheck(n, files)
  void router.push({ name: 'check' })
}

function openFile(f: FileRowJson | null) {
  if (!f) return
  // Excel 去 Excel 编辑页（同电脑版资源页「预览」一份 Excel）；那一页网页版没做好时照旧下载
  if (f.preview === 'excel') {
    if (isBuilt('excel')) void router.push({ name: 'excel', query: { file_id: String(f.id) } })
    else void download(f)
  } else if (f.preview === 'download') void download(f)
  else previewing.value = f
}

async function download(f: FileRowJson) {
  try {
    await downloadFile(f.id, f.file_name)
  } catch (err) {
    say(errorText(err), true)
  }
}

const selectedFile = computed(() => {
  const picked = selOf().selected.value
  return picked.length === 1 ? fileById(picked[0]) : null
})

// ---- 「文件」页签下面那张合同预览（2026-11-05，见文件头） ----

const showPreview = computed(() => folderId.value !== null && !!folder.value && can('orders.preview'))
/** 什么时候重拼：这一单文件夹里的文件、这一单的收件状态片（同电脑版 _preview_key：哪一单、收件结论指纹、文件） */
const previewStamp = computed(() => {
  const id = folderId.value
  const card = (list.value?.cards ?? []).find((c) => Number(c.key) === id)
  const files = (folder.value?.files ?? []).map((f) => f.id).join(',')
  return `${files}|${card?.status ?? ''}|${card?.status_level ?? ''}`
})
const filesPane = ref<HTMLElement | null>(null)
const filesPaneStyle = computed(() => {
  if (state.previewFolded) return { flex: '1 1 auto' }      // 预览收着：文件那一块拿到全部高度
  return state.filesHeight > 0 ? { flex: `0 0 ${state.filesHeight}px` } : {}
})

/** 合同预览收 / 展（2026-11-19，同电脑版 `_on_preview_fold`）：记在这台浏览器上，下次进文件夹照上一次 */
function onPreviewFold(folded: boolean) {
  state.previewFolded = folded
  rememberViews()
}
let splitDrag: { y: number; h: number; max: number } | null = null

function onSplitDown(ev: PointerEvent) {
  const pane = filesPane.value
  const box = pane?.parentElement
  if (!pane || !box) return
  splitDrag = { y: ev.clientY, h: pane.offsetHeight, max: Math.max(120, box.clientHeight - 160) }
  ;(ev.currentTarget as HTMLElement).setPointerCapture(ev.pointerId)
}

function onSplitMove(ev: PointerEvent) {
  if (!splitDrag) return
  state.filesHeight = Math.round(Math.max(80, Math.min(splitDrag.max, splitDrag.h + ev.clientY - splitDrag.y)))
}

function onSplitUp() {
  splitDrag = null
}

function onPreviewSaved() {
  if (folderId.value !== null) void loadFolder(folderId.value)
}

// ---- 键盘：Backspace / Alt+上 出文件夹（不在输入框里时） ----

function onKey(ev: KeyboardEvent) {
  const t = ev.target as HTMLElement | null
  const typing = !!t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)
  if (inside.value && !typing && (ev.key === 'Backspace' || (ev.altKey && ev.key === 'ArrowUp'))) {
    ev.preventDefault()
    toList()
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKey)
  window.addEventListener('paste', onPaste)
  window.addEventListener('copy', onCopy)
  // 先把「客户资料」窗上的名字取来：「导入客户资料表」弹选文件那一下要在人点的那一刻里，中间别再等网络
  void profileMeta().catch(() => {})
  void loadChoices()
  void loadList()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('paste', onPaste)
  window.removeEventListener('copy', onCopy)
  stopInboxPoll()
})

const FILE_NUMBER_COLUMNS = [3]
const FINAL_NUMBER_COLUMNS = [1]
const tabLabel = (key: string) => tabs.value.find((t) => t.key === key)?.label ?? ''

function setDate(key: 'date_from' | 'date_to', value: unknown) {
  state.filters[key] = typeof value === 'string' ? value : ''
  search()
}
</script>

<template>
  <div class="page-root resources" :class="{ 'drag-over': dragging && dropKey === null }"
       @dragover="onDragOver" @dragleave="onDragLeave" @drop="onDrop">
    <header class="head">
      <button type="button" class="crumb-root" :class="{ link: inside }" @click="toList">{{ pageTitle }}</button>
      <template v-if="inside">
        <LineIcon name="chevron-right" :size="12" class="crumb-sep" />
        <span class="crumb-title" :class="{ missing: crumbMissing }" :title="crumbTitle" data-kind="data">{{ crumbTitle }}</span>
        <IconButton v-if="folderId !== null" icon="more" :name="zh.name.orderActions" @click="crumbMenu" />
      </template>
      <span class="gap" />
      <IconButton v-if="can('orders.import')" icon="upload" :name="zh.name.importFiles" data-tour="import" @click="importMenu" />
      <IconButton v-if="can('orders.new')" icon="plus" :name="zh.name.newOrder" :disabled="list?.can_new === false"
                  @click="newOrder" />
      <IconButton icon="more" :name="zh.name.more" @click="moreMenu" />
    </header>
    <div class="stats" data-kind="data">{{ stats }}</div>

    <div class="filters" data-tour="search">
      <a-auto-complete v-show="shows('customer')" v-model:value="state.filters.customer" class="f" :options="customerOptions"
                       :placeholder="zh.ph.customerField" :aria-label="zh.name.customerField" @select="search"
                       @keydown.enter="search" />
      <a-auto-complete v-show="shows('order_no')" v-model:value="state.filters.order_no" class="f" :options="orderNoOptions"
                       :placeholder="zh.ph.orderNo" :aria-label="zh.name.orderNo" @select="search" @keydown.enter="search" />
      <a-input v-show="shows('project_name')" v-model:value="state.filters.project_name" class="f"
               :placeholder="zh.ph.projectName" :aria-label="zh.name.projectName" @press-enter="search" />
      <a-select v-show="shows('salesman')" v-model:value="state.filters.salesman" class="f" :options="salesmanOptions"
                :aria-label="zh.name.salesman" @change="search" />
      <a-select v-show="shows('quality_grade')" v-model:value="state.filters.quality_grade" class="f" :options="gradeOptions"
                :aria-label="zh.name.grade" @change="search" />
      <a-date-picker v-show="shows('date_from')" :value="state.filters.date_from || undefined" class="f"
                     value-format="YYYY-MM-DD" :placeholder="zh.ph.dateFrom" :aria-label="zh.name.dateFrom"
                     @change="(v: unknown) => setDate('date_from', v)" />
      <a-date-picker v-show="shows('date_to')" :value="state.filters.date_to || undefined" class="f"
                     value-format="YYYY-MM-DD" :placeholder="zh.ph.dateTo" :aria-label="zh.name.dateTo"
                     @change="(v: unknown) => setDate('date_to', v)" />
      <a-select v-show="can('orders.inbox') && (!state.collapsed || !!state.inbox)" v-model:value="state.inbox" class="f"
                :options="inboxGroupOptions"
                :aria-label="zh.name.inboxStatus" @change="search" />
      <div class="filter-keys">
        <a-button @click="state.collapsed = !state.collapsed">{{ collapseLabel }}</a-button>
        <IconButton icon="search" :name="zh.name.filterSearch" @click="search" />
        <IconButton icon="close" :name="zh.name.filterClear" @click="clearFilters" />
      </div>
    </div>

    <template v-if="!inside">
      <div class="section-head">
        <span class="section-name">{{ zh.name.orderFolders }}</span>
        <span v-if="list" class="count-badge" data-kind="data">{{ list.rows.length }}</span>
        <span class="selection-note" data-kind="data">{{ [list?.filter_note, list?.selection].filter((s) => s).join(' ') }}</span>
        <span class="gap" />
        <IconButton icon="grid" :name="zh.name.viewCards" :class="{ on: state.folderView === 'cards' }"
                    @click="setFolderView('cards')" />
        <IconButton icon="list" :name="zh.name.viewRows" :class="{ on: state.folderView === 'rows' }"
                    @click="setFolderView('rows')" />
        <IconButton icon="refresh" :name="zh.name.refresh" @click="refresh" />
        <IconButton icon="files" :name="zh.name.allFiles" @click="enterScope" />
        <a-dropdown :trigger="['click']">
          <IconButton icon="sort" :name="zh.name.sort" />
          <template #overlay>
            <a-menu :selected-keys="[list?.sort || state.sort]" @click="onSort">
              <a-menu-item v-for="s in list?.sorts ?? []" :key="s.key">{{ s.label }}</a-menu-item>
            </a-menu>
          </template>
        </a-dropdown>
      </div>
      <div class="body" data-tour="grid">
        <CardGrid v-if="state.folderView === 'cards'" :items="list?.cards ?? []" :selected="orderSel.selected.value"
                  kind="folder" :drop-key="dropKey" :chip-colors="list?.chip_colors" more-button
                  :empty-text="listDown || list?.empty_text || ''"
                  @pick="(k, ev) => orderSel.click(k as number, ev)" @clear="orderSel.clear()" @selectall="orderSel.selectAll()"
                  @open="(c: CardJson) => enterFolder(Number(c.key))" @menu="(ev, c) => onOrderMenu(ev, c ? Number(c.key) : null)" />
        <DetailsTable v-else :columns="list?.columns ?? []" :rows="list?.rows ?? []" :selected="orderSel.selected.value"
                      :empty-text="listDown || list?.empty_text || ''" arrows
                      @pick="(k, ev) => orderSel.click(k, ev)" @clear="orderSel.clear()" @selectall="orderSel.selectAll()"
                      @open="enterFolder" @menu="(ev, id) => onOrderMenu(ev, id)" @copied="(s: string) => say(s)" />
      </div>
    </template>

    <template v-else>
      <div class="folder-row">
        <div class="folder-meta" data-kind="data">{{ meta }}</div>
        <a-button v-if="folderId !== null && can('orders.edit')" class="complete pill" shape="round" :disabled="!canComplete"
                  @click="markComplete">
          {{ zh.name.markComplete }}
        </a-button>
        <a-button v-if="folderId !== null && folder?.privacy?.can_toggle" class="private-toggle" @click="togglePrivate">
          {{ folder?.privacy?.private ? zh.name.setPublic : zh.name.setPrivate }}
        </a-button>
        <a-button v-if="folderId !== null && isBuilt('format') && can('orders.export') && can('format')" type="primary"
                  class="complete" @click="exportViaFormat">
          {{ zh.name.exportOrderContract }}
        </a-button>
        <a-button v-if="folderId !== null && isBuilt('pricing') && can('pricing')" @click="quoteThis">{{ zh.name.quote }}</a-button>
        <IconButton icon="refresh" :name="zh.name.refresh" @click="refresh" />
        <IconButton icon="grid" :name="zh.name.viewCards" :class="{ on: state.fileView === 'cards' }"
                    @click="setFileView('cards')" />
        <IconButton icon="list" :name="zh.name.viewRows" :class="{ on: state.fileView === 'rows' }"
                    @click="setFileView('rows')" />
      </div>
      <a-tabs v-model:active-key="tab" class="folder-tabs">
        <a-tab-pane v-for="t in tabs" :key="t.key" :tab="tabLabel(t.key)" />
      </a-tabs>
      <div v-if="part" class="body">
        <template v-if="tab === 'files'">
          <div class="file-keys">
            <span class="gap" />
            <IconButton icon="eye" :name="zh.name.preview" :disabled="!selectedFile || selectedFile.preview === 'download'"
                        @click="openFile(selectedFile)" />
            <IconButton icon="download" :name="zh.name.download" :disabled="!selectedFile"
                        @click="selectedFile && download(selectedFile)" />
            <IconButton v-if="can('orders.edit')" icon="link" :name="zh.name.bindToOrder" @click="bind([...fileSel.selected.value])" />
            <IconButton v-if="can('orders.edit')" icon="edit" :name="zh.name.changeDocKind" @click="changeKind([...fileSel.selected.value])" />
            <IconButton v-if="can('orders.delete')" icon="trash" :name="zh.name.deleteFile" @click="removeFiles([...fileSel.selected.value])" />
          </div>
          <div class="files-split" :class="{ split: showPreview }">
            <div ref="filesPane" class="files-pane" :style="showPreview ? filesPaneStyle : {}">
              <div class="file-body">
                <CardGrid v-if="state.fileView === 'cards'" :items="part.file_cards" :selected="fileSel.selected.value" kind="file"
                          drag-out more-button @dragout="(ev: DragEvent, c: CardJson) => dragOut(ev, Number(c.key))"
                          :empty-text="part.files.length ? '' : part.files_note"
                          @pick="(k, ev) => fileSel.click(k as number, ev)" @clear="fileSel.clear()"
                          @selectall="fileSel.selectAll()"
                          @open="(c: CardJson) => openFile(fileById(Number(c.key)))"
                          @menu="(ev, c) => fileMenu(ev, c ? Number(c.key) : null)" />
                <DetailsTable v-else :columns="part.file_columns" :rows="part.files" :selected="fileSel.selected.value"
                              drag-out @dragout="(ev: DragEvent, id: number) => dragOut(ev, id)"
                              :number-columns="FILE_NUMBER_COLUMNS" :empty-text="part.files.length ? '' : part.files_note"
                              arrows :copy-keys="false" @selectall="fileSel.selectAll()"
                              @pick="(k, ev) => fileSel.click(k, ev)" @clear="fileSel.clear()"
                              @open="(id: number) => openFile(fileById(id))" @menu="(ev, id) => fileMenu(ev, id)" />
              </div>
              <div class="note" data-kind="data">{{ part.files.length ? part.files_note : '' }}</div>
            </div>
            <template v-if="showPreview && folderId !== null">
              <div v-if="!state.previewFolded" class="split-bar" role="separator" aria-orientation="horizontal"
                   @pointerdown="onSplitDown" @pointermove="onSplitMove" @pointerup="onSplitUp" @pointercancel="onSplitUp" />
              <div class="preview-pane" :class="{ folded: state.previewFolded }">
                <DocPreview :order-id="folderId" :stamp="previewStamp" :folded="state.previewFolded"
                            @said="(t: string, b: boolean) => say(t, b)" @saved="onPreviewSaved" @fold="onPreviewFold" />
              </div>
            </template>
          </div>
        </template>
        <template v-else-if="tab === 'summary'">
          <div class="summary panel">
            <h3 class="box-title" data-kind="data">{{ part.summary_title }}</h3>
            <div v-for="(line, i) in part.summary" :key="i" class="summary-line" data-kind="data">{{ line }}</div>
            <div v-if="folder && folderId !== null" class="summary-keys">
              <IconButton v-if="menuExtra.profile" icon="user" :name="zh.name.customerProfile"
                          @click="folder.order.customer ? menuExtra.profile(folder.order.customer) : say(zh.result.noCustomerName, true)" />
              <a-button v-if="can('orders.edit')" @click="renameFolder">{{ folder.order.order_no ? zh.name.changeOrderNo : zh.name.fillOrderNo }}</a-button>
              <a-button v-if="can('orders.delete')" @click="deleteFolder">{{ zh.name.deleteOrder }}</a-button>
            </div>
          </div>
        </template>
        <template v-else-if="tab === 'log'">
          <div class="file-body">
            <DetailsTable :columns="part.log_columns" :rows="logRows" :selected="logSel.selected.value" arrows
                          @pick="(k, ev) => logSel.click(k, ev)" @clear="logSel.clear()" @selectall="logSel.selectAll()"
                          @menu="(ev, id) => logMenu(ev, id)" @copied="(s: string) => say(s)" />
          </div>
          <div class="note" data-kind="data">{{ part.log_note }}</div>
        </template>
        <template v-else-if="tab === 'inbox' && folderId !== null">
          <InboxTab :order-id="folderId" @changed="loadList" />
        </template>
        <template v-else-if="tab === 'final' && folder">
          <div class="file-keys">
            <a-button type="primary" @click="pickFinal">{{ zh.name.putFinal }}</a-button>
            <IconButton icon="eye" :name="zh.name.preview" :disabled="!selectedFile || selectedFile.preview === 'download'"
                        @click="openFile(selectedFile)" />
            <IconButton icon="close" :name="zh.name.unmarkFinal" @click="markFinal([...finalSel.selected.value], false)" />
            <IconButton v-if="can('orders.delete')" icon="trash" :name="zh.name.deleteFile" @click="removeFiles([...finalSel.selected.value])" />
            <span class="gap" />
            <span class="note" data-kind="data">{{ folder.final_note }}</span>
          </div>
          <div class="file-body">
            <DetailsTable :columns="folder.final_columns" :rows="folder.final" :selected="finalSel.selected.value"
                          :number-columns="FINAL_NUMBER_COLUMNS" drag-out arrows :copy-keys="false"
                          @dragout="(ev: DragEvent, id: number) => dragOut(ev, id)"
                          @pick="(k, ev) => finalSel.click(k, ev)" @selectall="finalSel.selectAll()"
                          @clear="finalSel.clear()" @open="(id: number) => openFile(fileById(id))"
                          @menu="(ev, id) => fileMenu(ev, id)" />
          </div>
        </template>
        <template v-else-if="tab === 'outsource' && folderId !== null">
          <OutsourceTab ref="outsourceTab" :order-id="folderId" @said="(t: string, b: boolean) => say(t, b)"
                        @changed="refresh" @open="(f: FileRowJson) => openFile(f)" @download="(f: FileRowJson) => download(f)" />
        </template>
        <template v-else-if="tab === 'rebate' && folderId !== null">
          <RebateTab :order-id="folderId" @said="(t: string, b: boolean) => say(t, b)" />
        </template>
      </div>
    </template>

    <div class="result-line" :class="{ bad }" role="status">{{ result }}</div>

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
    <FilePreview :file="previewing" @close="previewing = null" />
    <CustomerProfileDialog :open="profile.open" :name="profile.name" :customer-id="null" @close="onProfileClosed" />
  </div>
</template>

<style scoped>
.resources {
  height: 100%;
  box-sizing: border-box;
  padding: 16px 24px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.head {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.crumb-root {
  border: 0;
  background: transparent;
  padding: 0;
  font: inherit;
  font-size: 1.375rem;
  font-weight: 600;
  color: var(--text-primary);
  cursor: default;
}

.crumb-root.link {
  color: var(--accent-primary);
  cursor: pointer;
}

.crumb-sep {
  color: var(--text-hint);
}

.crumb-title {
  font-size: 1.375rem;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.crumb-title.missing {
  font-weight: 400;
  color: var(--text-hint);
}

.resources.drag-over {
  outline: 2px solid var(--accent-primary);
  outline-offset: -2px;
}

.folder-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.folder-row .folder-meta {
  flex: 1;
  min-width: 0;
}

.complete {
  height: 36px;
  font-size: 1rem;
}

/* 「信息收集完全」：蓝框白底蓝字的胶囊键（同电脑版 2026-10-26 PillButton）；主色那一身给了「导出订单/合同」 */
.complete.pill {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
  background: var(--bg-card);
}

.complete.pill:hover:not(:disabled) {
  background: var(--accent-soft);
}

.summary-keys {
  display: flex;
  gap: 6px;
  margin-top: 12px;
}

.stats,
.folder-meta,
.selection-note,
.note {
  color: var(--text-secondary);
  user-select: text;
}

.filters {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 6px;
}

.f {
  width: 100%;
}

.filter-keys {
  grid-column: 1 / -1;
  display: flex;
  align-items: center;
  gap: 6px;
}

.section-head,
.file-keys {
  display: flex;
  align-items: center;
  gap: 4px;
}

.section-name {
  font-weight: 600;
  margin-right: 8px;
}

/* 「订单文件夹」旁边那个数（同电脑版 countBadge：只在真列过的时候写） */
.count-badge {
  margin: 0 8px 0 -4px;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  background: var(--bg-badge);
  color: var(--text-secondary);
  font-size: 0.8125rem;
  line-height: 1.6;
}

.gap {
  flex: 1;
}

.icon-button.on {
  background: var(--bg-active);
  color: var(--accent-primary);
}

.body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow: auto;
}

.file-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.files-split {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.files-pane {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* 文件在上、预览在下：缺省两成对三成（同电脑版 QSplitter 的 2 : 3），拖过中间那条就照拖到的高 */
.files-split.split .files-pane {
  flex: 2 1 0;
}

.split-bar {
  flex: 0 0 8px;
  cursor: row-resize;
  border-radius: 4px;
}

.split-bar:hover {
  background: var(--bg-hover);
}

.preview-pane {
  flex: 3 1 0;
  min-height: 160px;
  display: flex;
  flex-direction: column;
}

/* 收着：只剩那一行（版式下拉、表、存进本单都藏了），文件那一块拿到全部高度 */
.preview-pane.folded {
  flex: 0 0 auto;
  min-height: 0;
  border-top: 1px solid var(--border-subtle);
  padding-top: 6px;
}

.folder-tabs :deep(.ant-tabs-nav) {
  margin-bottom: 0;
}

.summary {
  padding: 16px 20px;
}

.box-title {
  margin: 0 0 10px;
  font-size: 1rem;
  font-weight: 600;
}

.summary-line {
  min-height: 1.5em;
  white-space: pre-wrap;
}
</style>
