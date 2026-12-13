<!-- 首页（2026-10-26 网页版第 1 期），照电脑版 activity/home_activity.py，自上而下：
     - 会话框「有什么可以帮到你的吗？」（第 4 期，components/HomePrompt.vue）：交给明言AI，结果与没交出去的原因写在下面那一行；
     - 「你还可以」：卡片名册与先后是服务端照电脑版 home_actions.registry 交的；这里只摆网页版做得了的那几张
       （目标页做好了、那件事网页上也做得了：`ACTIONS`）。2026-11-01 跟上电脑版 10-26 那一笔：标题右边「管理」
       （components/QuickActionsDialog.vue：勾摆哪几张、排先后）、卡片右键「不显示「X」」/「管理…」、一排放不下左右滑
       （components/QuickActionRow.vue）；两张单子按人存在服务器上（web/server/routers/home.py，判据 bll/widgets/quick_actions）。
       全关掉了「管理」还在（不然再也找不回来）；
     - 「待办事项」：只摆到点了、没做完的（服务端 todos 交的 home）；记一条、勾、删、点一条去那一页；
       2026-12-12（用户第 7 条）起清单在条里面滚、点一条没去处的开「改待办」（components/TodoEditDialog.vue，「待办」页同一扇）、
       右键一行（修改 / 完成 / 清掉提醒时间 / 去会话记录 / 删除）、「还有 N 条」去「待办」页，同电脑版；
     - 「订单文件夹」：资源页那一份（同一个检索栏、同一个排法），首页自己的「大图标 / 详细信息」一格，一行最多 4 张；
       单击只选中，双击去资源页进那个文件夹，右键是资源页那一份菜单；「筛选」去资源页展开检索栏。
     2026-11-05 网页版对齐：表头照电脑版摆「按 … 筛选」那一句与「清除」（清掉资源页那一份检索栏，收件状态一起），
     筛空了网格正中写「按现在的筛选列出来 0 个订单文件夹（…）」（样子由服务端 home/folders/words 照 folder_text.filtered_none 交）；
     列文件夹带上检索栏「收件状态」那一格（同资源页）。文件拖到页面上任何地方、在输入框外 Ctrl+V，挂进会话框
     （HomePrompt.attach，同电脑版 home_activity.on_files_dropped / paste_files）。「新建订单文件夹」那张卡灰不灰由服务端交（disabled）。
     说话只在一处：「你还可以」下面那一行（结果、拒绝原因都写这儿）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ApiError, api, errorText } from '../api'
import CardGrid from '../components/CardGrid.vue'
import ContextMenu from '../components/ContextMenu.vue'
import CustomerProfileDialog from '../components/CustomerProfileDialog.vue'
import DetailsTable from '../components/DetailsTable.vue'
import IconButton from '../components/IconButton.vue'
import TodoBar from '../components/TodoBar.vue'
import TodoEditDialog from '../components/TodoEditDialog.vue'
import HomePrompt from '../components/HomePrompt.vue'
import QuickActionRow, { type QuickCard } from '../components/QuickActionRow.vue'
import QuickActionsDialog, { type QuickEntry } from '../components/QuickActionsDialog.vue'
import { orderMenu, type OrderMenuHost } from '../composables/orderMenu'
import { useSelection } from '../composables/selection'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { go, openTarget } from '../router'
import { can, session } from '../session'
import { setTodoBadge, todoPulse } from '../shell/badges'
import type { CardJson, MenuEntry, OrdersPayload, TodoItem, TodosPayload } from '../types'
import { makeOrderWrites } from '../composables/orderWrites'
import { exportDocOf } from '../exportsFlow'
import { isBuilt } from './registry'
import { emptyFilters, rememberViews, resourcesState as state } from './resourcesState'
import { filesIn } from '../uploads'
import { LIBRARY_MIME, libraryFilesIn } from '../libraryClipboard'
import FolderPickerDialog from '../components/format/FolderPickerDialog.vue'

const HOME_KEY = 'brain-web.home'

/** 网页版做得了的「你还可以」：key → 点了做什么。目标页没做好的卡本来就不摆（isBuilt），
 *  这里再收一道：那件事网页上还做不了的（导出合同 / 图纸信息提取要整理页，第 5 期）不摆。
 *  「新建订单文件夹」（第 2 期）：去资源页弹「新建订单」那一扇，建好进那个文件夹（同电脑版 home_actions._new_order_folder）。 */
const ACTIONS: Record<string, () => boolean> = {
  add_customer: () => go('customers', { focus: 'new' }),
  new_order_folder: () => go('orders', { focus: 'new_folder' }),
  // 第 5 期（整理页）：先挑云文件夹、挑完直接进整理页，缺省「转 Excel · 加工承揽合同 / 玻璃尺寸统计 / 订单」
  // （同电脑版 home_actions._to_format_via_folder）；「转格式」「核对文件」「新建报价」「记待办」「添加公司知识」直接去那一页
  export_contract: () => pickFolder('export_contract', 'contract'),
  drawing_extract: () => pickFolder('drawing_extract', 'glass_takeoff'),
  export_order: () => pickFolder('export_order', 'order'),
  convert_file: () => go('format'),
  check_files: () => go('check'),
  new_quote: () => go('pricing', { focus: 'quote' }),
  add_todo: () => go('todos'),
  add_knowledge: () => go('dict', { focus: 'pages' }),
}

const folderPick = ref<{ open: boolean; what: string; option: string }>({ open: false, what: '', option: '' })

function pickFolder(key: string, option: string): boolean {
  if (!isBuilt('format')) return false
  const card = (quick.value?.catalog ?? session.shell?.quick_actions ?? []).find((a) => a.key === key)
  folderPick.value = { open: true, what: card?.title || '', option }
  return true
}

function onFolderPicked(got: { kind: 'picked'; id: number } | { kind: 'skip' } | null, said: string) {
  const { option } = folderPick.value
  folderPick.value = { open: false, what: '', option: '' }
  if (!got) {
    if (said) say(said)
    return
  }
  const params: Record<string, unknown> = { target: 'xlsx', option }
  if (got.kind === 'picked') Object.assign(params, { order_id: got.id, focus: 'pick_order_file' })
  if (!go('format', params)) say(zh.result.noTarget, true)
}

function restoreHome(): { view: 'cards' | 'rows'; todosCollapsed: boolean } {
  try {
    const raw = JSON.parse(localStorage.getItem(HOME_KEY) || '{}')
    return { view: raw.view === 'rows' ? 'rows' : 'cards', todosCollapsed: raw.todosCollapsed === true }
  } catch {
    return { view: 'cards', todosCollapsed: false }
  }
}

const saved = restoreHome()
const view = ref<'cards' | 'rows'>(saved.view)
const todosCollapsed = ref(saved.todosCollapsed)
const note = ref('')
const bad = ref(false)
const list = ref<OrdersPayload | null>(null)
const listWhy = ref('')
const todos = ref<TodosPayload | null>(null)
const todoNote = ref('')
/** 正在拉会后待办（服务端 meeting_job 在跑）：待办栏表头转个圈（同电脑版 TodoBar.set_busy） */
const todoBusy = ref(false)
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
let job: JobHandle | null = null
let listSeq = 0

function rememberHome() {
  try {
    localStorage.setItem(HOME_KEY, JSON.stringify({ view: view.value, todosCollapsed: todosCollapsed.value }))
  } catch {
    // 存不了就算了
  }
}

function say(text: string, isBad = false) {
  note.value = text
  bad.value = isBad
}

// ---- 「你还可以」：摆哪几张、管理窗、右键（判据与字都在服务端 bll/widgets/quick_actions） ----

interface QuickPayload {
  cards: QuickCard[]
  /** 灰着的那几张（只看标过「信息收集完全」的账号：「新建订单文件夹」） */
  disabled?: string[]
  catalog: (QuickCard & { shown: boolean })[]
  words: { manage: string; title: string; manage_menu: string; up: string; down: string; ok: string; cancel: string
    edges: { left?: string; right?: string }; hide: string }
  result: string
}

const quick = ref<QuickPayload | null>(null)
const manageOpen = ref(false)

/** 网页版做得了的那一张（目标页做好了、那件事网页上也做得了） */
function doable(a: { key: string; page: string }): boolean {
  return isBuilt(openTarget(a.page)[0]) && Object.prototype.hasOwnProperty.call(ACTIONS, a.key)
}

const actions = computed<QuickCard[]>(() => (quick.value?.cards ?? session.shell?.quick_actions ?? []).filter(doable))
const manageEntries = computed<QuickEntry[]>(() => (quick.value?.catalog ?? []).filter(doable)
  .map((a) => ({ key: a.key, title: a.title, shown: a.shown })))

function applyQuick(p: QuickPayload) {
  quick.value = p
  // 别处（挑云文件夹那一扇的标题）也照这个人现在摆的那几张
  if (session.shell) session.shell.quick_actions = p.cards
  if (p.result) say(p.result)
}

async function loadQuick() {
  try {
    applyQuick(await api<QuickPayload>('home/quick'))
  } catch {
    // 取不到就照外壳那一份摆（session.shell.quick_actions），管理与右键等取到了再说
  }
}

async function saveQuick(shown: string[], hidden: string[]) {
  manageOpen.value = false
  try {
    applyQuick(await api<QuickPayload>('home/quick', { method: 'PUT', body: { shown, hidden } }))
  } catch (err) {
    say(errorText(err), true)
  }
}

async function hideQuick(key: string) {
  try {
    applyQuick(await api<QuickPayload>('home/quick/hide', { method: 'POST', body: { key } }))
  } catch (err) {
    say(errorText(err), true)
  }
}

function onQuickMenu(ev: MouseEvent, card: QuickCard) {
  const w = quick.value?.words
  if (!w) return
  const items: MenuEntry[] = [
    { key: 'hide', label: w.hide.replace('{title}', card.title) },
    { key: '-', label: '', divider: true },
    { key: 'manage', label: w.manage_menu },
  ]
  menu.value = {
    open: true, x: ev.clientX, y: ev.clientY, items,
    on: (k: string) => {
      menu.value.open = false
      if (k === 'hide') void hideQuick(card.key)
      else if (k === 'manage') manageOpen.value = true
    },
  }
}

function runAction(key: string) {
  const fn = ACTIONS[key]
  if (fn && !fn()) say(zh.result.noTarget, true)
}

// ---- 待办 ----

const homeItems = computed<TodoItem[]>(() => {
  const keys = new Set(todos.value?.home ?? [])
  return (todos.value?.items ?? []).filter((t) => keys.has(t.key))
})

function applyTodos(p: TodosPayload) {
  todos.value = p
  todoNote.value = p.note
  setTodoBadge(p.home.length)
  if (p.meeting_job && job?.id !== p.meeting_job) {
    job?.close()
    todoBusy.value = true
    job = followJob(p.meeting_job, {
      progress: (d) => { if (typeof d.text === 'string' && d.text) todoNote.value = d.text },
      done: () => { job = null; todoBusy.value = false; void loadTodos() },
      error: () => { job = null; todoBusy.value = false; void loadTodos() },
    })
  } else if (!p.meeting_job && !job) {
    todoBusy.value = false
  }
}

async function loadTodos() {
  try {
    applyTodos(await api<TodosPayload>('todos'))
  } catch (err) {
    todoNote.value = errorText(err)
  }
}

async function todoCall(path: string, opts: Parameters<typeof api>[1]) {
  try {
    const p = await api<TodosPayload>(path, opts)
    applyTodos(p)
    if (p.result) say(p.result)
  } catch (err) {
    say(errorText(err), true)
  }
}

function onTodoActivate(item: TodoItem) {
  if (item.target) {
    if (!go(item.target.page, item.target.params)) say(zh.result.noTarget, true)
    return
  }
  // 2026-12-12 起点一下不再勾掉它：能改的开「改待办」（同电脑版 home_activity._on_todo_activated）
  if (item.can_edit || item.can_remind) todoEditing.value = item
}

/** 「改待办」小窗开着的那一条（没开是 null） */
const todoEditing = ref<TodoItem | null>(null)
const todoSaving = ref(false)

async function saveTodoEdit(title: string, remindAt: string) {
  const item = todoEditing.value
  if (!item) return
  todoSaving.value = true
  try {
    const body: Record<string, unknown> = { remind_at: remindAt }
    if (item.can_edit) body.title = title                // AI 提的不交内容（同电脑版 apply_todo_edit）
    const p = await api<TodosPayload>(`todos/${encodeURIComponent(item.key)}`, { method: 'PUT', body })
    applyTodos(p)
    if (p.result) say(p.result)
    todoEditing.value = null
  } catch (err) {
    say(errorText(err), true)
  } finally {
    todoSaving.value = false
  }
}

/** 待办一行的右键（同电脑版 todo_bar.build_row_menu：名字同「待办」页那一份，多一项完成 / 取消完成） */
function onTodoMenu(ev: MouseEvent, item: TodoItem) {
  const editable = !!item.can_edit
  const remindable = !!(item.can_edit || item.can_remind)
  const items: MenuEntry[] = [
    { key: 'edit', label: zh.name.edit, disabled: !remindable },
    { key: 'done', label: item.done ? zh.name.undone : zh.name.done, disabled: item.can_toggle === false },
    { key: 'clearRemind', label: zh.name.clearRemind, disabled: !(remindable && item.remind_at) },
    { key: 'meeting', label: zh.name.toMeeting, disabled: !(item.kind === 'meeting' && item.target) },
    { key: 'sep', label: '', divider: true },
    { key: 'delete', label: zh.name.delete, disabled: !editable, danger: true },
  ]
  menu.value = {
    open: true, x: ev.clientX, y: ev.clientY, items,
    on: (k: string) => {
      menu.value.open = false
      if (k === 'edit') todoEditing.value = item
      else if (k === 'done') void onTodoDone(item, !item.done)
      else if (k === 'clearRemind') void todoCall(`todos/${encodeURIComponent(item.key)}`, { method: 'PUT', body: { remind_at: '' } })
      else if (k === 'meeting') onTodoActivate(item)
      else if (k === 'delete') onTodoRemove(item)
    },
  }
}

function onTodoDone(item: TodoItem, done: boolean) {
  return todoCall(`todos/${encodeURIComponent(item.key)}`, { method: 'PUT', body: { done } })
}

function onTodoAdd(title: string) {
  void todoCall('todos', { method: 'POST', body: { title, remind_at: '' } })
}

function onTodoRemove(item: TodoItem) {
  void todoCall(`todos/${encodeURIComponent(item.key)}`, { method: 'DELETE' })
}

function toggleTodos() {
  todosCollapsed.value = !todosCollapsed.value
  rememberHome()
}

// ---- 订单文件夹（资源页那一份） ----

const orderSel = useSelection<number>(() => (list.value?.rows ?? []).map((r) => r.id))
const count = computed(() => (list.value && !listWhy.value ? list.value.rows.length : null))
const currentNote = computed(() => (list.value?.current ? zh.data.currentOrder(list.value.current.name) : ''))
const filterNote = computed(() => (list.value && !listWhy.value ? String(list.value.filter_note || '') : ''))
/** 筛空了那一句的样子（`{note}` 是空位；服务端照 folder_text.filtered_none 交） */
const folderWords = ref<{ filtered_none: string } | null>(null)
const emptyText = computed(() => {
  if (listWhy.value) return listWhy.value
  if (!list.value) return ''
  if (list.value.rows.length) return ''
  if (filterNote.value && folderWords.value) return folderWords.value.filtered_none.split('{note}').join(filterNote.value)
  return zh.data.noFolders
})

function query(): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(state.filters)) {
    if (String(v || '').trim()) q.set(k, String(v).trim())
  }
  if (state.sort) q.set('sort', state.sort)
  // 检索栏「收件状态」那一格也是筛选（同资源页；电脑版首页拿的就是资源页那一份）
  if (state.inbox) q.set('inbox', state.inbox)
  return q.toString()
}

async function loadFolderWords() {
  try {
    folderWords.value = await api<{ filtered_none: string }>('home/folders/words')
  } catch {
    // 取不到就照「没有订单文件夹」那一句摆
  }
}

/** 「清除」：清掉资源页那一份检索栏（收件状态一起），重列（同电脑版 feed.clear_filters） */
function clearFilters() {
  state.filters = emptyFilters()
  state.inbox = ''
  void loadFolders()
}

async function loadFolders() {
  const mine = ++listSeq
  try {
    const got = await api<OrdersPayload>(`resources/orders?${query()}`)
    if (mine !== listSeq) return
    list.value = got
    listWhy.value = ''
    state.sort = got.sort
    state.inbox = got.inbox ?? ''
    orderSel.keep()
  } catch (err) {
    if (mine !== listSeq) return
    listWhy.value = err instanceof ApiError && err.status === 503 ? zh.result.listGate(err.message) : errorText(err)
  }
}

/** 会话框「收入文件夹」放成了：库里多了文件（也可能多了一单），订单文件夹那一块重列（岗位看不到那一块就不列） */
function onPacked() {
  if (can('home.folders')) void loadFolders()
}

function openFolder(id: number) {
  go('orders', { order_id: id })
}

function setView(v: 'cards' | 'rows') {
  view.value = v
  rememberHome()
}

function onSort({ key }: { key: string | number }) {
  state.sort = String(key)
  rememberViews()
  void loadFolders()
}

const orderHost: OrderMenuHost = {
  rows: () => list.value?.rows ?? [],
  cards: () => list.value?.cards ?? [],
  cardView: () => view.value === 'cards',
  selected: () => orderSel.selected.value,
  selectAll: () => orderSel.selectAll(),
  open: openFolder,
  refilter: loadFolders,
  say,
  // 写的那几项与资源页同一份（同电脑版首页卡片右键：install_folder_menu(from_elsewhere=True)）
  writes: makeOrderWrites(say, async () => { await loadFolders() }),
  statuses: () => list.value?.statuses ?? [],
  extra: {
    profile: (customer: string) => { profile.value = { open: true, name: customer } },
    exportDoc: (id: number, kind: 'order' | 'contract') => void exportDocOf(id, kind, say),
  },
}

const profile = ref({ open: false, name: '' })

function onProfileClosed(text: string, saved: boolean) {
  profile.value = { open: false, name: '' }
  if (saved) void loadFolders().then(() => say(text))
  else say(text)
}

function onOrderMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) orderSel.ensure(id)
  else orderSel.clear()
  const { items, on } = orderMenu(orderHost, id, ev)
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on }
}

// ---- 文件拖到首页上任何地方 / 在输入框外粘贴：挂进会话框（同电脑版 home_activity.on_files_dropped / paste_files） ----

const prompt = ref<InstanceType<typeof HomePrompt> | null>(null)
const dragging = ref(false)

function takesFiles(): boolean {
  return !!prompt.value && can('chat.files')
}

function onPageDragOver(ev: DragEvent) {
  if (!takesFiles()) return
  const types = Array.from(ev.dataTransfer?.types || [])
  if (!types.includes('Files') && !types.includes(LIBRARY_MIME)) return
  ev.preventDefault()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
  dragging.value = true
}

function onPageDragLeave(ev: DragEvent) {
  const to = ev.relatedTarget as Node | null
  if (!to || !(ev.currentTarget as HTMLElement).contains(to)) dragging.value = false
}

function onPageDrop(ev: DragEvent) {
  dragging.value = false
  // 落在会话框上的那一下会话框自己收了（defaultPrevented），这里不再挂一遍
  if (ev.defaultPrevented || !takesFiles()) return
  const lib = libraryFilesIn(ev.dataTransfer)
  const { files } = filesIn(ev.dataTransfer)
  if (!lib.length && !files.length) return
  ev.preventDefault()
  prompt.value?.attach(files, lib)
}

function onPagePaste(ev: ClipboardEvent) {
  if (ev.defaultPrevented || !takesFiles()) return
  const t = ev.target as HTMLElement | null
  // 光标在输入框里交给输入框（粘的是字；会话框自己的输入框自己收文件）；开着小窗时不收
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  if (t?.closest?.('.ant-modal-root, .ant-modal-wrap')) return
  const lib = libraryFilesIn(ev.clipboardData)
  const { files } = filesIn(ev.clipboardData, { paste: true })
  if (!lib.length && !files.length) return
  ev.preventDefault()
  prompt.value?.attach(files, lib)
}

watch(todoPulse, () => { if (can('home.todos') && can('todos')) void loadTodos() })
onMounted(() => {
  window.addEventListener('paste', onPagePaste)
  // 岗位用不了的那一块（2026-11-02，session.can）不摆、也不去取
  if (can('home.quick')) void loadQuick()
  if (can('home.todos') && can('todos')) void loadTodos()
  if (can('home.folders')) {
    void loadFolderWords()
    void loadFolders()
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('paste', onPagePaste)
  job?.close()
})
</script>

<template>
  <div class="page-root home" :class="{ dragging }" @dragover="onPageDragOver" @dragleave="onPageDragLeave"
       @drop="onPageDrop">
    <div class="column">
      <HomePrompt v-if="isBuilt('chat') && can('chat')" ref="prompt" data-tour="prompt"
                  @said="(text: string, isBad: boolean) => say(text, isBad)" @packed="onPacked" />
      <template v-if="can('home.quick') && (actions.length || quick)">
        <div class="qa-head">
          <span class="section-title">{{ zh.name.youCanAlso }}</span>
          <span class="gap" />
          <IconButton v-if="quick" icon="edit" :name="quick.words.manage" @click="manageOpen = true" />
        </div>
        <QuickActionRow v-if="actions.length" :cards="actions" :edges="quick?.words.edges ?? {}"
                        :disabled="quick?.disabled ?? []" @run="runAction" @menu="onQuickMenu" />
      </template>
      <div v-if="note" class="result-line" :class="{ bad }" role="status">{{ note }}</div>

      <TodoBar v-if="can('home.todos') && can('todos')" :items="homeItems" :note="todoNote" :collapsed="todosCollapsed"
               :busy="todoBusy"
               @toggle="toggleTodos" @activate="onTodoActivate" @done="onTodoDone" @add="onTodoAdd" @remove="onTodoRemove"
               @edit="(t: TodoItem) => (todoEditing = t)" @menu="onTodoMenu" @more="go('todos')" />
      <TodoEditDialog :item="todoEditing" :busy="todoSaving" @save="saveTodoEdit" @cancel="todoEditing = null" />

      <div v-if="can('home.folders')" class="folders-head">
        <span class="section-title">{{ zh.name.orderFolders }}</span>
        <span v-if="count !== null" class="count" data-kind="data">{{ count }}</span>
        <IconButton icon="refresh" :name="zh.name.refreshFolders" @click="loadFolders" />
        <span v-if="currentNote" class="current" :title="currentNote" data-kind="data">{{ currentNote }}</span>
        <span v-if="filterNote" class="current" :title="filterNote" data-kind="data">{{ filterNote }}</span>
        <IconButton v-if="filterNote" icon="close" :name="zh.name.filterClear" @click="clearFilters" />
        <span class="gap" />
        <IconButton icon="filter" :name="zh.name.filter" @click="go('orders', { focus: 'filter' })" />
        <a-dropdown :trigger="['click']">
          <IconButton icon="sort" :name="zh.name.sort" />
          <template #overlay>
            <a-menu :selected-keys="[list?.sort || state.sort]" @click="onSort">
              <a-menu-item v-for="s in list?.sorts ?? []" :key="s.key">{{ s.label }}</a-menu-item>
            </a-menu>
          </template>
        </a-dropdown>
        <IconButton icon="grid" :name="zh.name.viewCards" :class="{ on: view === 'cards' }" @click="setView('cards')" />
        <IconButton icon="list" :name="zh.name.viewRows" :class="{ on: view === 'rows' }" @click="setView('rows')" />
      </div>
      <div v-if="can('home.folders')" class="grid-box" data-tour="folders">
        <CardGrid v-if="view === 'cards'" :items="list?.cards ?? []" :selected="orderSel.selected.value" kind="folder"
                  :max-columns="4" :min-width="200" :empty-text="emptyText" :chip-colors="list?.chip_colors"
                  @pick="(k, ev) => orderSel.click(k as number, ev)" @clear="orderSel.clear()"
                  @open="(c: CardJson) => openFolder(Number(c.key))"
                  @menu="(ev, c) => onOrderMenu(ev, c ? Number(c.key) : null)" />
        <DetailsTable v-else :columns="list?.columns ?? []" :rows="list?.rows ?? []" :selected="orderSel.selected.value"
                      :empty-text="emptyText" @pick="(k, ev) => orderSel.click(k, ev)" @clear="orderSel.clear()"
                      @open="openFolder" @menu="(ev, id) => onOrderMenu(ev, id)" />
      </div>
    </div>
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
    <FolderPickerDialog :open="folderPick.open" :what="folderPick.what" :current="state.openFolder ?? null"
                        @done="onFolderPicked" />
    <CustomerProfileDialog :open="profile.open" :name="profile.name" :customer-id="null" @close="onProfileClosed" />
    <QuickActionsDialog v-if="quick" :open="manageOpen" :entries="manageEntries" :words="quick.words"
                        @done="saveQuick" @close="manageOpen = false" />
  </div>
</template>

<style scoped>
.home {
  height: 100%;
  box-sizing: border-box;
  padding: 16px 24px;
  display: flex;
  justify-content: center;
  outline: 2px solid transparent;
  outline-offset: -2px;
}

.home.dragging {
  outline-color: var(--accent-primary);
}

.column {
  width: 100%;
  max-width: 1120px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
}

.section-title {
  font-weight: 600;
  font-size: 1.0625rem;
  margin: 0;
}

.qa-head {
  display: flex;
  align-items: center;
  gap: 6px;
}

.folders-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 10px;
}

.count {
  min-width: 20px;
  padding: 0 6px;
  border-radius: 10px;
  background: var(--bg-badge);
  color: var(--text-hint);
  font-size: 0.8125rem;
  text-align: center;
}

.current {
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 320px;
}

.gap {
  flex: 1;
}

.icon-button.on {
  background: var(--bg-active);
  color: var(--accent-primary);
}

.grid-box {
  flex: 1;
  min-height: 0;
  overflow: auto;
}
</style>
