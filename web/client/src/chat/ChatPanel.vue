<!-- 明言AI（2026-10-27 网页版第 4 期），照电脑版 activity/chat_activity.py 与 ui/widgets/ai_panel_header.py。
     两种摆法读同一份（chatState.ts）：`panel` = 右半边 AI 栏（面板头多「在工作台打开」「收起明言AI」），`page` = 整页明言AI。
     - 面板头：名字 + 眼前这个对话的工作模式、新建对话、对话历史；
     - 消息流：你 / 助手两种块（助手的回答里网址能点开）、工具条（进行中 / 已完成；写操作名字下面摆「要做的事」那一句，
       展开看逐项「中文名  值」与结果）、确认卡（铁律 2：标题是那一问，下面是程序拼的那一句与逐项几行，参数原值一字不差、
       收在「展开原始参数」后面，点「确认执行」才执行；2026-12-06 用户点名要的自然语言说明，BriefBlock.vue）、做出来的文件、
       放进对话的文件（让 AI 读 / 解析入库 / 取消，PDF 选页）、
       一行一行的提示（出错、自动核对那几步）、「打开合同表单」；最上面「更早的对话」一批一批往上补；
     - 输入区：输入框（Enter 发送、Shift+Enter 换行；拖文件 / 粘文件进来出卡片）、文件、功能栏、模式切换（回答的时候换成转圈与那一句）、
       停止 / 发送；底下一行写动作的结果；
     - 右边那一列：上半对话历史（开始新对话、列表，右键重命名 / 删除这个对话）、下半功能栏（当前上下文、本轮工具）。
     字一律在 locale，或服务端照电脑版给的那一句。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, errorText } from '../api'
import ContextMenu from '../components/ContextMenu.vue'
import IconButton from '../components/IconButton.vue'
import LineIcon from '../components/LineIcon.vue'
import PdfPagesDialog from '../components/PdfPagesDialog.vue'
import FolderPickerDialog from '../components/format/FolderPickerDialog.vue'
import { askConfirm, askForm, askText } from '../dialogs'
import { followJob } from '../jobs'
import { zh } from '../locale/zh-CN'
import { resourcesState } from '../pages/resourcesState'
import { go } from '../router'
import { can, session } from '../session'
import type { MenuEntry } from '../types'
import { filesIn, pickFiles } from '../uploads'
import type { ItemPick } from '../pages/checkState'
import { backFab } from '../shell/backFab'
import type { ChatItem, DropFile, SideContext, WorkMode } from './chatTypes'
import {
  addLibraryFiles, cardMany, cardTitle, chat, decideCard, decideFile, deleteMode, deleteSession, enterChat, focusTick, loadDropCatalog,
  newSession, offerFiles, offerProducts, openSession, renameSession, send, setDropCheck, setDropPages, showEarlier,
  sendChoice, startAgentBuild, startKbGuide, startKbMaintain, startPriceMaintain, startRuleOptimize, stop, switchMode,
} from './chatState'
import BriefBlock from './BriefBlock.vue'
import CheckItemsDialog from './CheckItemsDialog.vue'
import ParseTargetDialog from './ParseTargetDialog.vue'
import RuleOptimizeDialog from './RuleOptimizeDialog.vue'
import WorkModeDialog from './WorkModeDialog.vue'

const props = defineProps<{ host: 'panel' | 'page' }>()

/** 资源页拖过来的库里的文件（OrdersPage 拖出去时带上它） */
const LIBRARY_MIME = 'application/x-brain-files'

const aiName = computed(() => session.shell?.ai_name || session.shell?.pages?.chat || '')
const scroller = ref<HTMLElement | null>(null)
const inputEl = ref<HTMLTextAreaElement | null>(null)
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
const dragging = ref(false)
const focused = ref(false)
const side = ref<SideContext | null>(null)
let stick = true

onMounted(async () => {
  if (chat.sideOpen) void loadSide()          // 另一种摆法里开着功能栏：这一份也要现读（不跟着上一份组件走）
  await enterChat()
  scrollToBottom(true)
  if (props.host === 'page' || chat.panelOpen) inputEl.value?.focus()
})

watch(() => focusTick.value, () => void nextTick(() => {
  const el = inputEl.value
  if (!el) return
  el.focus()
  el.setSelectionRange(el.value.length, el.value.length)
}))

// ---- 粘着底（人往上翻了就不再拽回去；同电脑版 `_stick_bottom`） ----

function onScroll() {
  const el = scroller.value
  if (!el) return
  stick = el.scrollTop + el.clientHeight >= el.scrollHeight - 48
}

function scrollToBottom(force = false) {
  void nextTick(() => {
    const el = scroller.value
    if (el && (force || stick)) el.scrollTop = el.scrollHeight
  })
}

const lastText = computed(() => {
  const last = chat.items[chat.items.length - 1]
  return last && last.kind === 'msg' ? last.text.length : -1
})
watch(() => [chat.items.length, lastText.value], () => scrollToBottom())
watch(() => chat.current, () => { stick = true; scrollToBottom(true) })

function earlier() {
  const el = scroller.value
  const before = el ? el.scrollHeight - el.scrollTop : 0
  stick = false
  showEarlier()
  void nextTick(() => {
    if (el) el.scrollTop = el.scrollHeight - before
  })
}

// ---- 输入 ----

function onKey(ev: KeyboardEvent) {
  if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
    ev.preventDefault()
    void submit()
  }
}

async function submit() {
  stick = true
  await send()
}

function autosize() {
  const el = inputEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 168)}px`
}
watch(() => chat.input, () => void nextTick(autosize))

async function pickFromDisk() {
  const files = await pickFiles({ multiple: true })
  if (files.length) await offerFiles(files)
}

function libraryRows(data: DataTransfer | null): { id: number; name: string }[] {
  if (!data || !Array.from(data.types || []).includes(LIBRARY_MIME)) return []
  try {
    const rows = JSON.parse(data.getData(LIBRARY_MIME) || '[]')
    return Array.isArray(rows) ? rows.filter((r) => Number.isInteger(Number(r?.id))).map((r) => ({
      id: Number(r.id), name: String(r.name || '') })) : []
  } catch {
    return []
  }
}

/** 整理页「转出来的文件」拖过来的那几份（2026-11-01）：同一个 mime，带的是来源号（`staged-<号>`）不是库里的编号 */
function stagedRows(data: DataTransfer | null): { src: string; name: string }[] {
  if (!data || !Array.from(data.types || []).includes(LIBRARY_MIME)) return []
  try {
    const rows = JSON.parse(data.getData(LIBRARY_MIME) || '[]')
    return Array.isArray(rows) ? rows.filter((r) => typeof r?.src === 'string' && r.src.startsWith('staged-'))
      .map((r) => ({ src: String(r.src), name: String(r.name || '') })) : []
  } catch {
    return []
  }
}

function carries(ev: DragEvent): boolean {
  // 岗位用不了「放文件」（chat.files，2026-11-02）：拖进来、粘进来一概不收，那颗加号也不摆
  if (!can('chat.files')) return false
  const types = Array.from(ev.dataTransfer?.types || [])
  return types.includes('Files') || types.includes(LIBRARY_MIME)
}

function onDragOver(ev: DragEvent) {
  if (!carries(ev)) return
  ev.preventDefault()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
  dragging.value = true
}

function onDragLeave(ev: DragEvent) {
  const root = ev.currentTarget as HTMLElement
  if (!ev.relatedTarget || !root.contains(ev.relatedTarget as Node)) dragging.value = false
}

async function onDrop(ev: DragEvent) {
  if (!carries(ev)) return
  ev.preventDefault()
  dragging.value = false
  const lib = libraryRows(ev.dataTransfer)
  if (lib.length) {
    await addLibraryFiles(lib)
    return
  }
  const made = stagedRows(ev.dataTransfer)
  if (made.length) {
    await offerProducts(made)
    return
  }
  const { files } = filesIn(ev.dataTransfer)
  if (files.length) await offerFiles(files)
}

async function onPaste(ev: ClipboardEvent) {
  if (!can('chat.files')) return
  // 资源页「复制文件」/ Ctrl+C 复制来的库里的文件（2026-11-05）：按编号记进对话（同拖过来），那段名字不插进输入框
  const lib = libraryRows(ev.clipboardData)
  if (lib.length) {
    ev.preventDefault()
    await addLibraryFiles(lib)
    return
  }
  const { files } = filesIn(ev.clipboardData, { paste: true })
  if (!files.length) return
  ev.preventDefault()
  await offerFiles(files)
}

// ---- 面板头与右边那一列 ----

async function onNew() {
  await newSession()
}

function toggleSide() {
  chat.sideOpen = !chat.sideOpen
  if (chat.sideOpen) void loadSide()
}

async function loadSide() {
  try {
    side.value = await api<SideContext>('chat/side')
  } catch (err) {
    side.value = { context: null, why: errorText(err) }
  }
}
watch(() => chat.sideTick, () => { if (chat.sideOpen) void loadSide() })

const sideTools = computed(() => chat.turnTools.slice(-8).map((name) => {
  const tool = [...chat.items].reverse().find((i) => i.kind === 'tool' && i.tool.name === name)
  return tool && tool.kind === 'tool' ? (tool.tool.title || tool.tool.zh || name) : name
}))

function sessionMenu(ev: MouseEvent, id: number) {
  const s = chat.sessions.find((x) => x.id === id)
  if (!s) return
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items: [
    { key: 'rename', label: zh.name.renameChat },
    { key: 'delete', label: zh.name.deleteChat, danger: true, disabled: chat.busy && id === chat.current },
  ], on: (key) => {
    if (key === 'rename') void doRename(id, s.title)
    else if (key === 'delete') void doDelete(id)
  } }
}

async function doRename(id: number, title: string) {
  const got = await askText({ title: zh.name.renameChatTitle, label: zh.name.newName, value: title })
  if (got === null || !got.trim()) return
  await renameSession(id, got.trim())
}

async function doDelete(id: number) {
  let body = ''
  try {
    body = (await api<{ ask: string }>(`chat/sessions/${id}/ask-delete`)).ask
  } catch (err) {
    chat.hint = errorText(err)
    return
  }
  const yes = await askConfirm({ title: zh.name.confirmDelete, body, ok: zh.name.delete, danger: true })
  if (yes) await deleteSession(id)
}

// ---- 常用工具栏（2026-11-02，电脑版 chat_tools_bar）：平常收起成输入框那一排的一枚图标，点开在输入框上面露出一条；
//      点了其中一样也收起。看不到 AI 规则的人没有「优化转换规则」（服务端交的名册里就没有） ----

const toolsOpen = ref(false)
const tools = computed(() => chat.meta?.tools ?? [])
const optimizeOpen = ref(false)

function useTool(key: string) {
  toolsOpen.value = false
  if (key === 'rule_optimize') {
    if (chat.busy) {
      chat.hint = zh.result.busyNotSent
      return
    }
    optimizeOpen.value = true
  } else if (key === 'kb_guide') {
    // 知识库引导（2026-11-22）：开一个「知识库引导」对话、替人发出头一句
    void startKbGuide()
  } else if (key === 'agent_build') {
    // 创建助手（2026-12-15）：开一个「创建助手」对话、替人发出头一句，明言AI 带着建
    void startAgentBuild()
  } else if (key === 'kb_maintain') {
    // 知识库维护（2026-11-24）：开一个「知识库维护」对话，不替人发话
    void startKbMaintain()
  } else if (key === 'price_maintain') {
    // 价目表维护（2026-12-06）：开一个「价目表维护」对话，不替人发话
    void startPriceMaintain()
  }
}

async function onOptimize(v: { human: { name: string; file?: File; id?: number }[]; inputs: { name: string; file?: File; id?: number }[];
  notes: string; layouts: string }) {
  optimizeOpen.value = false
  await startRuleOptimize(v)
}

// ---- 模式切换 ----

const modeDialog = ref<{ open: boolean; mode: WorkMode | null }>({ open: false, mode: null })

function openModeMenu(ev: MouseEvent) {
  const modes = chat.modes?.modes || []
  if (chat.modes?.why) chat.hint = chat.modes.why
  const custom = modes.filter((m) => !m.builtin)
  const mine = custom.filter((m) => m.can_change)
  const items: MenuEntry[] = []
  for (const m of modes) {
    if (custom.length && m === custom[0]) items.push({ key: 'sep-c', label: '', divider: true })
    items.push({ key: `mode:${m.key}`, label: m.name, checked: m.key === chat.mode })
  }
  items.push({ key: 'sep', label: '', divider: true })
  // 「创建助手」（2026-12-15）由明言AI 带着建，建不了的人不摆（同电脑版）；那扇表单只留给「改助手」
  if (chat.modes?.can_create) items.push({ key: 'create', label: zh.name.createMode })
  if (mine.length) {
    items.push({ key: 'edit', label: zh.name.editMode, children: mine.map((m) => ({ key: `edit:${m.key}`, label: m.name })) })
    items.push({ key: 'del', label: zh.name.deleteMode, children: mine.map((m) => ({ key: `del:${m.key}`, label: m.name })) })
  }
  const box = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  menu.value = { open: true, x: box.left, y: Math.max(8, box.top - 28 * items.length), items, on: (key) => {
    if (key.startsWith('mode:')) void pickMode(key.slice(5))
    else if (key === 'create') void startAgentBuild()
    else if (key.startsWith('edit:')) modeDialog.value = { open: true, mode: mine.find((m) => m.key === key.slice(5)) || null }
    else if (key.startsWith('del:')) void removeMode(mine.find((m) => m.key === key.slice(4)) || null)
  } }
}

async function pickMode(key: string) {
  if (key === 'maintenance' && chat.meta?.maintenance_ready) {
    const pass = await askText({ title: zh.name.maintenance, label: zh.name.passphrase, password: true })
    if (pass === null) return
    await switchMode(key, pass)
    return
  }
  await switchMode(key)
}

async function removeMode(mode: WorkMode | null) {
  if (!mode) return
  const yes = await askConfirm({ title: zh.name.deleteMode, body: zh.data.deleteModeAsk(mode.name), ok: zh.name.delete,
    danger: true })
  if (yes) await deleteMode(mode.key)
}

// ---- 卡片 ----

function partsOf(item: Extract<ChatItem, { kind: 'msg' }>) {
  if (item.streaming || !item.parts || !item.parts.length) return [{ t: 'text', v: item.text }]
  return item.parts
}

async function downloadProduct(item: Extract<ChatItem, { kind: 'product' }>) {
  try {
    if (item.file_id !== null) {
      await fetchProduct(`api/exports/files/${item.file_id}/content`, item.name)
    } else if (item.token) {
      await fetchProduct(`api/chat/files/${encodeURIComponent(item.token)}`, item.name)
    }
  } catch (err) {
    chat.hint = errorText(err)
  }
}

async function fetchProduct(url: string, name: string) {
  const resp = await fetch(url, { credentials: 'same-origin' })
  if (!resp.ok) {
    let detail = zh.result.serverError(resp.status)
    try {
      const data = await resp.json()
      if (data && typeof data.detail === 'string') detail = data.detail
    } catch {
      // 不是 JSON：用通用那句
    }
    throw new Error(detail)
  }
  const blob = await resp.blob()
  const href = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = href
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(href), 60_000)
}

// ---- 做出来的文件「存进文件夹」（2026-12-03，同电脑版 activity/save_to_folder.py：试转出来的那一份原先只能下载，
// 放不进云文件夹）。点了弹 存进本单 / 存进已有文件夹 / 新建文件夹；挑单那一扇同整理页（FolderPickerDialog），
// 存走 `POST chat/files/to_folder`（后台，判据 bll/formats/to_folder，整理页同一份） ----

type ProductItem = Extract<ChatItem, { kind: 'product' }>
const productPick = ref<{ open: boolean; item: ProductItem | null }>({ open: false, item: null })
let productWords: { cancelled: string; no_current: string } = { cancelled: '', no_current: '' }

async function openProductFolder(ev: MouseEvent, item: ProductItem) {
  if (item.saving) return
  const box = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  let got: { items: { key: string; label: string }[]; said: { cancelled: string; no_current: string } }
  try {
    got = await api('chat/files/folder_menu')
  } catch (err) {
    item.said = errorText(err)
    return
  }
  productWords = got.said
  const items: MenuEntry[] = got.items.map((m) => ({
    key: m.key, label: m.label, disabled: m.key === 'order' && currentFolder.value === null }))
  menu.value = { open: true, x: box.left, y: box.bottom + 4, items, on: (k) => void onProductFolder(k, item) }
}

async function onProductFolder(key: string, item: ProductItem) {
  if (key === 'order') {
    if (currentFolder.value === null) {
      item.said = productWords.no_current
      return
    }
    await saveProduct(item, { order_id: currentFolder.value })
    return
  }
  if (key === 'existing') {
    productPick.value = { open: true, item }
    return
  }
  if (key !== 'new') return
  let data: { why?: string; new?: { title: string; ok: string; customers: string[]; today: string;
    fields: { key: string; label: string; date: boolean; check?: boolean }[] } }
  try {
    data = await api('chat/files/folders?mode=new')
  } catch (err) {
    item.said = errorText(err)
    return
  }
  const nf = data.new
  if (data.why || !nf) {
    item.said = data.why || productWords.cancelled
    return
  }
  const values = await askForm({
    title: nf.title, ok: nf.ok,
    fields: nf.fields.map((f) => ({ key: f.key, label: f.label, date: f.date, check: f.check,
      options: f.key === 'customer' ? nf.customers : undefined })),
    values: Object.fromEntries(nf.fields.map((f) => [f.key, f.key === 'order_date' ? nf.today : ''])),
  })
  if (!values) {
    item.said = productWords.cancelled
    return
  }
  await saveProduct(item, { new_order: values })
}

async function onProductPicked(got: { kind: 'picked'; id: number } | { kind: 'skip' } | null, said: string) {
  const item = productPick.value.item
  productPick.value = { open: false, item: null }
  if (!item) return
  if (!got || got.kind !== 'picked') {
    item.said = said || productWords.cancelled
    return
  }
  await saveProduct(item, { order_id: got.id })
}

async function saveProduct(item: ProductItem, target: Record<string, unknown>) {
  item.saving = true
  try {
    const started = await api<{ said: string; ok?: boolean; job_id?: string }>('chat/files/to_folder',
      { method: 'POST', body: { file_id: item.file_id, token: item.token, name: item.name, ...target } })
    item.said = started.said
    if (!started.job_id) {
      item.saving = false
      return
    }
    followJob<{ said: string; ok: boolean }>(started.job_id, {
      done: (r) => {
        item.saving = false
        if (r) item.said = r.said
      },
      error: (message) => {
        item.saving = false
        item.said = message
      },
    })
  } catch (err) {
    item.saving = false
    item.said = errorText(err)
  }
}

const parseFor = ref<DropFile | null>(null)
const pagesFor = ref<DropFile | null>(null)

function pagesLabel(drop: DropFile): string {
  if (!drop.pages.length) return zh.data.pagesAll(drop.pageTotal)
  return zh.data.pagesSome(pageRuns(drop.pages), drop.pageTotal)
}

/** 页码写成人看的样子（从 1 数）：[0,1,2,6] → 「1-3、7」（同电脑版 bll/formats/sheet_pick.pages_text） */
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

function pagesSrc(drop: DropFile): string {
  return drop.fileId !== null ? `lib-${drop.fileId}` : `staged-${drop.token}`
}

async function onParseChosen(choice: { where: 'current' | 'pick' | 'none'; orderId: number | null }) {
  const drop = parseFor.value
  parseFor.value = null
  if (drop) await decideFile(drop, 'parse', choice)
}

async function onParseCancelled() {
  const drop = parseFor.value
  parseFor.value = null
  if (drop) await decideFile(drop, 'cancel')
}

async function onPages(pages: number[]) {
  const drop = pagesFor.value
  pagesFor.value = null
  if (drop) await setDropPages(drop, pages)
}

const currentFolder = computed(() => resourcesState.openFolder ?? null)

// ---- 「核对项」（2026-11-05 对齐电脑版 file_drop：xls / pdf / docx… 那几种的卡片上一颗，点开先读、读过就直接弹窗） ----

const checkFor = ref<DropFile | null>(null)
const focusMeta = computed(() => chat.meta?.focus ?? null)

function fillIn(t: string, vals: Record<string, string | number>): string {
  let out = t || ''
  for (const [k, v] of Object.entries(vals)) out = out.split(`{${k}}`).join(String(v))
  return out
}

/** 卡片上那一格的字（电脑版 focus.picks_said 那几句填空；没读过时不写「（共 N 个）」） */
function checkLabel(drop: DropFile): string {
  const f = focusMeta.value
  if (!f) return ''
  const p = drop.check
  if (!p || (!p.items.length && !p.aspects.length && !p.columns.length)) return f.picks_all
  const bits: string[] = []
  const total = drop.catalog?.total ?? 0
  if (p.items.length) bits.push(fillIn(f.picks_items, { n: p.items.length }) + (total ? fillIn(f.picks_of, { total }) : ''))
  const names = [...p.aspects.map((a) => f.aspects[a] || a), ...p.columns.map((c) => `《${c}》`)]
  if (names.length) bits.push(names.join('、'))
  return f.picks_prefix + bits.join(f.picks_sep)
}

function showCheck(drop: DropFile): boolean {
  if (!drop.canCheck || !focusMeta.value || drop.state === 'busy') return false
  return drop.state !== 'done' || drop.fileId !== null          // 取消了、没登记成的那一份没了，不摆
}

async function openCheck(drop: DropFile) {
  const cat = await loadDropCatalog(drop)
  if (cat) checkFor.value = drop
}

async function onCheckPicked(pick: ItemPick | null) {
  const drop = checkFor.value
  checkFor.value = null
  if (drop) await setDropCheck(drop, pick)
}

// ---- 整页明言AI 时返回圆钮让开输入框那一块（同电脑版 `back_fab_lift`：发送键在它右下角） ----

const root = ref<HTMLElement | null>(null)
const composerWrap = ref<HTMLElement | null>(null)
let liftWatch: ResizeObserver | null = null

function measureLift() {
  if (props.host !== 'page') return
  const box = root.value?.getBoundingClientRect()
  const comp = composerWrap.value?.getBoundingClientRect()
  backFab.lift = box && comp ? Math.max(0, Math.round(box.bottom - comp.top)) : 0
}

onMounted(() => {
  if (props.host !== 'page') return
  measureLift()
  if (typeof ResizeObserver !== 'undefined') {
    liftWatch = new ResizeObserver(() => measureLift())
    if (root.value) liftWatch.observe(root.value)
    if (composerWrap.value) liftWatch.observe(composerWrap.value)
  }
})

onBeforeUnmount(() => {
  liftWatch?.disconnect()
  liftWatch = null
  if (props.host === 'page') backFab.lift = 0
})
</script>

<template>
  <section ref="root" class="chat" :class="[`host-${host}`, { dragging }]" @dragover="onDragOver" @dragleave="onDragLeave"
           @drop="onDrop">
    <header class="head">
      <span class="title">{{ aiName }}</span>
      <span v-if="chat.modeName" class="mode-tag" data-kind="data">{{ chat.modeName }}</span>
      <span class="grow" />
      <IconButton v-if="host === 'panel'" icon="window" :name="zh.name.openFull" @click="go('chat')" />
      <IconButton icon="new-chat" :name="zh.name.newChat" @click="onNew" />
      <IconButton icon="history" :name="zh.name.chatHistory" data-tour="history" :class="{ on: chat.historyOpen }"
                  @click="chat.historyOpen = !chat.historyOpen" />
      <IconButton v-if="host === 'panel'" icon="collapse" :name="zh.name.collapseAi(aiName)"
                  @click="chat.panelOpen = false" />
    </header>
    <div class="body">
      <div class="main">
        <div ref="scroller" class="stream" @scroll="onScroll">
          <div class="column">
            <button v-if="chat.older.length" type="button" class="earlier" @click="earlier">{{ zh.name.earlierTurns }}</button>
            <div v-if="!chat.items.length && !chat.loading && chat.meta" class="empty">
              <p class="greeting">{{ chat.meta.greeting }}</p>
              <button v-for="q in chat.meta.examples" :key="q" type="button" class="chip" :disabled="chat.busy"
                      @click="send(q)">{{ q }}</button>
            </div>
            <template v-for="item in chat.items" :key="item.uid">
              <div v-if="item.kind === 'msg'" class="msg" :class="item.role">
                <span class="role">{{ item.role === 'user' ? zh.data.roleUser : zh.data.roleAssistant }}</span>
                <p class="text" data-kind="data"><template v-for="(p, i) in partsOf(item)" :key="i"><a
                  v-if="p.t === 'url'" :href="p.v" target="_blank" rel="noopener noreferrer">{{ p.v }}</a><template
                  v-else>{{ p.v }}</template></template><span v-if="item.streaming" class="cursor" /></p>
              </div>
              <div v-else-if="item.kind === 'tool'" class="tool">
                <div class="tool-head">
                  <span class="tool-title" data-kind="data">{{ item.tool.title || item.tool.zh || item.tool.name }}</span>
                  <span class="tool-state" :class="{ done: item.done }">{{ item.done ? zh.data.toolDone : zh.data.toolRunning }}</span>
                  <span class="grow" />
                  <button type="button" class="toggle" @click="item.open = !item.open">
                    {{ item.open ? zh.name.collapse : zh.name.expand }}</button>
                </div>
                <!-- 写操作：「要做的事」那一句摆在名字下面，进行中也看得见（2026-12-06）；没弹确认卡、直接做了的，
                     结果那一句在它下面（2026-11-05，同电脑版 ToolStrip wrote） -->
                <p v-if="item.tool.brief?.said" class="tool-said" data-kind="data">{{ item.tool.brief.said }}</p>
                <p v-if="item.tool.wrote && item.done && item.tool.result" class="tool-summary" data-kind="data">{{ item.tool.result }}</p>
                <div v-if="item.open" class="tool-detail">
                  <BriefBlock :brief="item.tool.brief" :raw="item.tool.arguments" where="tool" />
                  <template v-if="item.done">
                    <span class="cap">{{ zh.name.toolResult }}</span>
                    <pre class="body-text" data-kind="data">{{ item.tool.result }}</pre>
                  </template>
                </div>
              </div>
              <p v-else-if="item.kind === 'notice'" class="notice" :class="item.tone" data-kind="data">{{ item.text }}</p>
              <div v-else-if="item.kind === 'card'" class="card">
                <p class="card-title" data-kind="data">{{ cardTitle(item.card) }}</p>
                <template v-if="cardMany(item.card)">
                  <!-- 几项合成一张卡（2026-11-05）：每一项一个勾（缺省勾上），勾选框里是这一项要做的事那一句
                       （2026-12-06；没有那一句的写它的叫法），下面逐项几行与各自的原始参数；结果按卡上的先后写回 -->
                  <div v-for="(it, i) in item.card.items" :key="it.call_id || i" class="card-item">
                    <a-checkbox v-model:checked="item.picks[i]" :disabled="item.state !== 'waiting'" class="card-item-name"
                                :aria-label="it.title || it.zh || it.name">
                      <span data-kind="data">{{ it.brief?.said || it.title || it.zh || it.name }}</span></a-checkbox>
                    <BriefBlock :brief="it.brief" :raw="it.arguments" foldable class="card-item-brief" />
                    <p v-if="item.results[i]" class="card-state" data-kind="data">{{ item.results[i] }}</p>
                  </div>
                </template>
                <template v-else>
                  <p v-if="item.card.brief?.said" class="card-said" data-kind="data">{{ item.card.brief.said }}</p>
                  <BriefBlock :brief="item.card.brief" :raw="item.card.arguments" />
                </template>
                <div v-if="item.state === 'waiting'" class="card-buttons">
                  <a-button type="primary" :disabled="cardMany(item.card) && !item.picks.some((p) => p)"
                            @click="decideCard(item, true)">{{ zh.name.confirmRun }}</a-button>
                  <a-button @click="decideCard(item, false)">{{ zh.name.cancel }}</a-button>
                </div>
                <p v-else-if="!(cardMany(item.card) && item.state === 'done')" class="card-state" data-kind="data">{{
                  item.state === 'running' ? zh.result.confirmedRunning
                  : item.state === 'cancelled' && !item.result ? zh.result.cardCancelled : item.result }}</p>
              </div>
              <div v-else-if="item.kind === 'product'" class="file-card">
                <span class="file-name" data-kind="data">{{ item.name }}</span>
                <span v-if="item.note" class="file-info" data-kind="data">{{ item.note }}</span>
                <div class="file-buttons">
                  <a-button size="small" :loading="item.saving" @click="openProductFolder($event, item)">{{ zh.name.saveToFolder }}</a-button>
                  <a-button size="small" @click="downloadProduct(item)">{{ zh.name.download }}</a-button>
                </div>
                <span v-if="item.said" class="file-info" data-kind="data">{{ item.said }}</span>
              </div>
              <div v-else-if="item.kind === 'drop'" class="file-card">
                <span class="file-name" data-kind="data">{{ item.drop.name }}</span>
                <span class="file-info" data-kind="data">{{ item.drop.detail }}</span>
                <a-button v-if="item.drop.pageTotal > 1 && item.drop.state !== 'busy'" size="small" class="pages"
                          @click="pagesFor = item.drop">{{ pagesLabel(item.drop) }}</a-button>
                <a-button v-if="showCheck(item.drop)" size="small" class="pages" :title="checkLabel(item.drop)"
                          :loading="item.drop.checkBusy" @click="openCheck(item.drop)">{{ checkLabel(item.drop) }}</a-button>
                <div v-if="item.drop.state === 'undecided'" class="file-buttons">
                  <a-button type="primary" size="small" @click="decideFile(item.drop, 'register')">{{ zh.name.letAiRead }}</a-button>
                  <a-button size="small" :disabled="!item.drop.canParse" @click="parseFor = item.drop">{{ zh.name.parseIn }}</a-button>
                  <a-button size="small" @click="decideFile(item.drop, 'cancel')">{{ zh.name.cancel }}</a-button>
                </div>
                <p v-if="item.drop.result" class="file-said" data-kind="data">{{ item.drop.result }}</p>
                <p v-if="item.drop.said" class="file-said" data-kind="data">{{ item.drop.said }}</p>
              </div>
              <div v-else-if="item.kind === 'choices'" class="choices">
                <p v-if="item.question" class="choices-question" data-kind="data">{{ item.question }}</p>
                <div class="choices-row">
                  <a-button v-for="o in item.options" :key="o" size="small" :disabled="item.retired"
                            @click="sendChoice(item, o)">{{ o }}</a-button>
                </div>
              </div>
              <div v-else-if="item.kind === 'form'" class="form-link">
                <a-button type="primary" @click="go('form', { form: 'contract' })">{{ zh.name.openContractForm }}</a-button>
              </div>
            </template>
          </div>
        </div>
        <div ref="composerWrap" class="composer-wrap">
          <div v-if="toolsOpen && tools.length" class="tools-bar">
            <button v-for="t in tools" :key="t.key" type="button" class="tool-chip" @click="useTool(t.key)">
              <LineIcon :name="t.icon" :size="16" />
              <span>{{ t.label }}</span>
            </button>
          </div>
          <div class="composer" :class="{ focused }" data-tour="input">
            <textarea ref="inputEl" v-model="chat.input" class="input" rows="1" :readonly="chat.busy"
                      :aria-label="zh.name.send" @keydown="onKey" @paste="onPaste" @focus="focused = true"
                      @blur="focused = false" />
            <div class="actions">
              <!-- 岗位用不了的键不摆（2026-11-02，session.can）：放文件（chat.files）、常用工具栏（chat.tools）、模式切换（chat.modes） -->
              <IconButton v-if="can('chat.files')" icon="plus" :name="zh.name.file" data-tour="file" @click="pickFromDisk" />
              <IconButton v-if="tools.length && can('chat.tools')" icon="toolbox" :name="zh.name.tools" :class="{ on: toolsOpen }"
                          data-tour="tools" @click="toolsOpen = !toolsOpen" />
              <IconButton icon="panel-right" :name="zh.name.sidePanel" :class="{ on: chat.sideOpen }" @click="toggleSide" />
              <button v-if="!chat.busy && can('chat.modes')" type="button" class="mode-btn" data-tour="mode" @click="openModeMenu">{{ zh.name.modeSwitch }}</button>
              <span v-else class="spinner" />
              <span class="busy-hint" data-kind="data">{{ chat.busyHint }}</span>
              <span class="grow" />
              <IconButton v-if="chat.busy" icon="stop" :name="zh.name.stop" @click="stop" />
              <button v-else type="button" class="send" :aria-label="zh.name.send" :title="zh.name.send" @click="submit">
                <LineIcon name="send" :size="18" />
              </button>
            </div>
          </div>
          <p class="hint" data-kind="data">{{ chat.hint }}</p>
        </div>
      </div>
      <aside v-if="chat.historyOpen || chat.sideOpen" class="right">
        <section v-if="chat.historyOpen" class="sessions">
          <a-button block @click="onNew">{{ zh.name.startChat }}</a-button>
          <p class="caption">{{ zh.name.chatHistory }}</p>
          <ul class="list">
            <li v-for="s in chat.sessions" :key="s.id" :class="{ on: s.id === chat.current }" data-kind="data"
                @click="openSession(s.id)" @contextmenu.prevent="(ev: MouseEvent) => sessionMenu(ev, s.id)">{{ s.label }}</li>
          </ul>
        </section>
        <section v-if="chat.sideOpen" class="side">
          <p class="caption">{{ zh.name.sideContext }}</p>
          <template v-if="side?.context && 'order_id' in side.context">
            <p class="side-note" data-kind="data">{{ side.context.who }}<br>{{ side.context.no }}</p>
            <a-button size="small" @click="go('orders', { order_id: (side.context as { order_id: number }).order_id, focus: 'folder' })">
              {{ zh.name.viewLedger }}</a-button>
            <p v-if="side.context.stage" class="side-note" data-kind="data">{{ side.context.stage }}</p>
          </template>
          <p v-else-if="side?.why" class="side-note" data-kind="data">{{ side.why }}</p>
          <p v-else-if="side" class="side-note" data-kind="data">{{ zh.data.noOrders }}</p>
          <p class="caption">{{ zh.name.sideTools }}</p>
          <p v-if="!sideTools.length" class="side-note" data-kind="data">{{ zh.data.noTools }}</p>
          <p v-for="(t, i) in sideTools" :key="i" class="side-note" data-kind="data">{{ zh.data.toolLine(t) }}</p>
        </section>
      </aside>
    </div>
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items"
                 @pick="(k: string) => { menu.open = false; menu.on(k) }" @close="menu.open = false" />
    <WorkModeDialog :open="modeDialog.open" :mode="modeDialog.mode" @close="modeDialog = { open: false, mode: null }" />
    <RuleOptimizeDialog :open="optimizeOpen" :layouts="chat.meta?.layouts ?? []" :picked="chat.optimizeLayouts"
                        @start="onOptimize" @close="optimizeOpen = false" />
    <ParseTargetDialog :open="!!parseFor" :name="parseFor?.name || ''" :detail="parseFor?.detail || ''" :current="currentFolder"
                       @pick="onParseChosen" @close="onParseCancelled" />
    <CheckItemsDialog :open="!!checkFor" :name="checkFor?.name || ''" :catalog="checkFor?.catalog ?? null"
                      :pick="checkFor?.check ?? null" :focus="focusMeta" @pick="onCheckPicked" @close="checkFor = null" />
    <FolderPickerDialog :open="productPick.open" what="" url="chat/files/folders" :current="currentFolder"
                        @done="onProductPicked" />
    <PdfPagesDialog :open="!!pagesFor" :src="pagesFor ? pagesSrc(pagesFor) : ''" :name="pagesFor?.name || ''"
                    :total="pagesFor?.pageTotal || 0" :selected="pagesFor?.pages || []" @pick="onPages"
                    @close="pagesFor = null" />
  </section>
</template>

<style scoped>
.chat {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg-chat);
}

.chat.host-panel {
  border-left: 1px solid var(--border-subtle);
}

.chat.dragging {
  outline: 2px solid var(--accent-primary);
  outline-offset: -2px;
}

.head {
  flex: none;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 10px;
  border-bottom: 1px solid var(--border-subtle);
}

.title {
  font-weight: 600;
}

.mode-tag {
  margin-left: 6px;
  padding: 0 8px;
  border-radius: var(--radius-chip);
  background: var(--bg-chip);
  color: var(--text-secondary);
}

.grow {
  flex: 1;
}

.icon-button.on {
  color: var(--accent-primary);
  background: var(--accent-soft);
}

.body {
  flex: 1;
  min-height: 0;
  display: flex;
}

.main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.stream {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.column {
  max-width: 820px;
  margin: 0 auto;
  padding: 16px 20px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.earlier {
  align-self: center;
  border: 0;
  background: transparent;
  color: var(--accent-primary);
  cursor: pointer;
}

.empty {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  margin-top: 10vh;
}

.greeting {
  font-size: calc(22px * var(--font-scale, 1));
  font-weight: 600;
  margin: 0 0 8px;
}

.chip {
  max-width: 100%;
  text-align: left;
  white-space: normal;
  padding: 6px 12px;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-pill);
  background: var(--bg-card);
  color: var(--text-primary);
  cursor: pointer;
}

.chip:hover:not(:disabled) {
  border-color: var(--accent-primary);
}

.msg {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.msg.user {
  padding: 10px 14px 12px;
  background: var(--bg-hover);
  border-left: 2px solid var(--accent-primary);
  border-radius: var(--radius-button);
}

.role {
  color: var(--text-hint);
  font-size: calc(13px * var(--font-scale, 1));
}

.msg.assistant .role {
  color: var(--accent-primary);
}

.text {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--text-primary);
}

.msg.user .text {
  color: var(--text-secondary);
}

.cursor {
  display: inline-block;
  width: 7px;
  height: 1em;
  margin-left: 2px;
  vertical-align: text-bottom;
  background: var(--accent-primary);
  animation: blink 1s steps(2, start) infinite;
}

@keyframes blink {
  to {
    visibility: hidden;
  }
}

.tool {
  padding: 7px 12px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-button);
  background: var(--bg-app);
}

.tool-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tool-title {
  color: var(--text-hint);
}

.tool-state {
  color: var(--text-faint);
}

.tool-state.done {
  color: var(--text-secondary);
}

.tool-said {
  margin: 4px 0 0;
  color: var(--text-primary);
  white-space: pre-wrap;
  word-break: break-word;
}

.tool-summary {
  margin: 4px 0 0;
  color: var(--text-secondary);
  white-space: pre-wrap;
  word-break: break-word;
}

.toggle {
  border: 0;
  background: transparent;
  color: var(--accent-primary);
  cursor: pointer;
}

.tool-detail {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 6px;
}

.cap {
  color: var(--text-faint);
  font-size: calc(13px * var(--font-scale, 1));
}

.body-text {
  margin: 0;
  overflow: visible;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  color: var(--text-hint);
}

.choices {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 14px;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-button);
  background: var(--bg-card);
}

.choices-question {
  margin: 0;
}

.choices-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.notice {
  margin: 0;
  color: var(--text-hint);
  white-space: pre-wrap;
}

.notice.warn {
  color: var(--state-warn);
}

.notice.error {
  color: var(--state-error);
}

.card {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 11px 14px 12px;
  border: 1px solid var(--border-card);
  border-left: 3px solid var(--accent-primary);
  border-radius: var(--radius-button);
  background: var(--bg-card);
}

.card-title {
  margin: 0;
  color: var(--accent-primary);
  font-weight: 600;
}

.card-said {
  margin: 0;
  color: var(--text-primary);
  white-space: pre-wrap;
  word-break: break-word;
}

.card-buttons {
  display: flex;
  gap: 8px;
}

.card-item {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.card-item-name {
  align-items: flex-start;
  color: var(--text-primary);
}

/* 那一句折成几行时，勾选框停在第一行（不跟着居中） */
.card-item-name :deep(.ant-checkbox) {
  align-self: flex-start;
  margin-top: 4px;
}

.card-item-brief {
  margin-left: 24px;
}

.card-state {
  margin: 0;
  color: var(--text-hint);
  white-space: pre-wrap;
}

.file-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  padding: 10px 14px;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-button);
  background: var(--bg-card);
}

.file-name {
  font-weight: 600;
  word-break: break-all;
}

.file-info,
.file-said {
  margin: 0;
  color: var(--text-secondary);
  white-space: pre-wrap;
}

.file-buttons {
  display: flex;
  gap: 8px;
}

.composer-wrap {
  flex: none;
  max-width: 820px;
  width: 100%;
  margin: 0 auto;
  padding: 0 20px 10px;
}

.tools-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 6px;
}

.tool-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--border-ctrl);
  border-radius: var(--radius-button);
  background: var(--bg-card);
  color: var(--text-primary);
  font: inherit;
  padding: 4px 10px;
  cursor: pointer;
}

.tool-chip:hover {
  background: var(--bg-hover);
}

.tool-chip :deep(svg) {
  color: var(--accent-icon);
}

.composer {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 4px 6px 6px 4px;
  border: 1px solid var(--border-ctrl);
  border-radius: var(--radius-prompt);
  background: var(--bg-input);
}

.composer.focused {
  border-color: var(--accent-primary);
}

.input {
  width: 100%;
  min-height: 44px;
  max-height: 168px;
  padding: 8px 10px;
  resize: none;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--text-primary);
  font: inherit;
}

.actions {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-left: 6px;
}

.mode-btn {
  border: 0;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  padding: 4px 8px;
  border-radius: var(--radius-button);
}

.mode-btn:hover {
  background: var(--bg-hover);
  color: var(--accent-primary);
}

.spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--border-ctrl);
  border-top-color: var(--accent-primary);
  border-radius: 50%;
  animation: spin 0.9s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.busy-hint {
  color: var(--text-hint);
}

.send {
  display: grid;
  place-items: center;
  width: 40px;
  height: 36px;
  border: 0;
  border-radius: var(--radius-button);
  background: var(--accent-primary);
  color: var(--text-inverse);
  cursor: pointer;
}

.hint {
  margin: 4px 0 0;
  min-height: 1.2em;
  color: var(--text-hint);
  white-space: pre-wrap;
}

.right {
  flex: none;
  width: 240px;
  display: flex;
  flex-direction: column;
  border-left: 1px solid var(--border-subtle);
  background: var(--bg-rail);
}

.sessions,
.side {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px 10px 12px;
  overflow: auto;
}

.side {
  border-top: 1px solid var(--border-subtle);
}

.sessions + .side {
  flex: 1;
}

.caption {
  margin: 4px 0 0;
  color: var(--text-faint);
}

.list {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow: auto;
}

.list li {
  padding: 6px 8px;
  border-radius: var(--radius-button);
  cursor: pointer;
  color: var(--text-primary);
  word-break: break-all;
}

.list li:hover {
  background: var(--bg-card);
}

.list li.on {
  background: var(--bg-active);
  border-left: 2px solid var(--accent-primary);
}

.side-note {
  margin: 0;
  color: var(--text-secondary);
  white-space: pre-wrap;
}
</style>
