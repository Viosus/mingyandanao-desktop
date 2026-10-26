<!-- 资源页只读浏览（2026-10-26 网页版第 1 期），照电脑版 activity/orders_activity.py 的读那一半：
     - 面包屑「资源 > 项目名」；页眉那行库里统计 + 当前单（数据）；
     - 全局检索栏：客户、订单号（都能补全）、项目名称、业务员、等级、起始日期、截止日期；缺省折叠到只剩填了的几格；
       回车、选了一项、点「检索」就重列；「清除」放回全空。收件状态那一格是第 7 期（AI 收件箱）的事，这里没有；
     - 订单文件夹：大图标 / 详细信息两种看法、刷新、所有文件（当前范围）、排序（按下单日期 / 按最近改动 / 按订单号）；
       单击只选中，双击或回车进那一单的文件夹，右键：打开、复制、全选、只看这一单、只看这个客户、看这一单的文件；
     - 文件夹里四个页签：文件（两种看法；双击预览 PDF / 图片 / 纯文字，别的下载）、订单概况、更改记录、已制合同；
       「所有文件」视图是前三个，照检索栏；
     - 写的那些（导入、新建、改号、改状态、删除、归到订单、改单据类型、出单据、客户资料）是第 2 期，这一期不摆。
     地址：#/orders（列表）、?folder=<订单编号>（文件夹）、?scope=1（所有文件）；别处点名一单带 order_id（同电脑版 apply_params）。
     数与字全是服务端照电脑版同一份判据给的（customer_overview / card_text / folder_text）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, errorText } from '../api'
import CardGrid from '../components/CardGrid.vue'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import FilePreview from '../components/FilePreview.vue'
import IconButton from '../components/IconButton.vue'
import LineIcon from '../components/LineIcon.vue'
import { useSelection } from '../composables/selection'
import { downloadFile } from '../files'
import { zh } from '../locale/zh-CN'
import { session } from '../session'
import type {
  CardJson, FileRowJson, FolderPayload, MenuEntry, NarrowPlan, OrdersPayload, ResourceChoices, ScopePayload,
} from '../types'
import { emptyFilters, rememberViews, resourcesState as state, type FilterFields } from './resourcesState'

const route = useRoute()
const router = useRouter()

const list = ref<OrdersPayload | null>(null)
const folder = ref<FolderPayload | null>(null)
const scopeData = ref<ScopePayload | null>(null)
const choices = ref<ResourceChoices>({ grades: [], salesmen: [], customers: [], order_numbers: [] })
const result = ref('')
const bad = ref(false)
const tab = ref('files')
const previewing = ref<FileRowJson | null>(null)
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

async function loadList() {
  const mine = ++listSeq
  try {
    const got = await api<OrdersPayload>(`resources/orders?${query()}`)
    if (mine !== listSeq) return
    list.value = got
    state.sort = got.sort
    orderSel.keep()
  } catch (err) {
    if (mine === listSeq) say(errorText(err), true)
  }
}

async function loadFolder(id: number) {
  const mine = ++folderSeq
  try {
    const got = await api<FolderPayload>(`resources/folder/${id}`)
    if (mine !== folderSeq) return
    folder.value = got
    fileSel.keep()
  } catch (err) {
    if (mine !== folderSeq) return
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
  void refresh()
}

// ---- 进出文件夹 ----

function enterFolder(id: number) {
  if (folderId.value !== id) folder.value = null
  tab.value = 'files'
  fileSel.clear()
  void router.push({ name: 'orders', query: { folder: String(id) } })
}

function enterScope() {
  scopeData.value = null
  tab.value = 'files'
  fileSel.clear()
  void router.push({ name: 'orders', query: { scope: '1' } })
}

function toList() {
  if (inside.value) void router.push({ name: 'orders' })
}

watch(() => [folderId.value, inScope.value] as const, ([id, scoped], old) => {
  if (id !== null) void loadFolder(id)
  else if (scoped) void loadScope()
  // 刚出来的那张卡片画成选中（同电脑版）
  const was = old ? old[0] : null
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
    void router.replace({ name: 'orders', query: { folder: String(oid) } })
    if (['files', 'summary', 'log', 'final'].includes(focus)) tab.value = focus
    return
  }
  if (Object.keys(fields).length) {
    state.filters = { ...emptyFilters(), ...fields }
    void router.replace({ name: 'orders' })
    void refresh()
  }
  if (['files', 'summary', 'log', 'final'].includes(focus)) tab.value = focus
}, { immediate: true })

// ---- 看法与排法 ----

function setFolderView(v: 'cards' | 'rows') {
  state.folderView = v
  rememberViews()
}

function setFileView(v: 'cards' | 'rows') {
  state.fileView = v
  rememberViews()
}

function onSort({ key }: { key: string | number }) {
  state.sort = String(key)
  rememberViews()
  void loadList()
}

// ---- 复制 ----

async function copy(text: string, what: string) {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    const area = document.createElement('textarea')
    area.value = text
    document.body.appendChild(area)
    area.select()
    document.execCommand('copy')
    area.remove()
  }
  say(zh.result.copied(what, text.length <= 40 ? text : `${text.slice(0, 40)}…`))
}

function orderCopyText(ids: number[]): string {
  if (state.folderView === 'cards') {
    const cards = new Map((list.value?.cards ?? []).filter((c) => c.kind === 'folder').map((c) => [c.key, c.copy]))
    return ids.map((id) => cards.get(id) ?? '').join('\n')
  }
  const rows = new Map((list.value?.rows ?? []).map((r) => [r.id, r.values.join('\t')]))
  return ids.map((id) => rows.get(id) ?? '').join('\n')
}

function fileCopyText(ids: number[]): string {
  if (state.fileView === 'cards') {
    const cards = new Map((part.value?.file_cards ?? []).map((c) => [c.key, c.copy]))
    return ids.map((id) => cards.get(id) ?? '').join('\n')
  }
  const rows = new Map((part.value?.files ?? []).map((r) => [r.id, r.values.join('\t')]))
  return ids.map((id) => rows.get(id) ?? '').join('\n')
}

function copyLabels(n: number, cards: boolean): [string, string] {
  if (cards) return [n > 1 ? zh.data.copyAllN(n) : zh.name.copyAll, n > 1 ? zh.data.copyCardsWhat(n) : zh.data.copyAllWhat]
  return [n > 1 ? zh.data.copyRowN(n) : zh.name.copyRow, n > 1 ? zh.data.copyRowsWhat(n) : zh.data.copyRowWhat]
}

// ---- 右键菜单 ----

function openMenu(ev: MouseEvent, items: MenuEntry[], on: (key: string) => void) {
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on }
}

function orderMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) orderSel.ensure(id)
  else orderSel.clear()
  const ids = [...orderSel.selected.value]
  const anchor = id !== null ? (list.value?.rows ?? []).find((r) => r.id === id) ?? null : null
  const [copyLabel, copyWhat] = copyLabels(ids.length, state.folderView === 'cards')
  openMenu(ev, [
    { key: 'open', label: zh.name.open, disabled: !anchor },
    { key: 'sep1', label: '', divider: true },
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep2', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !(list.value?.rows.length) },
    { key: 'sep3', label: '', divider: true },
    { key: 'one', label: zh.name.onlyThisOrder, disabled: !anchor },
    { key: 'customer', label: anchor?.customer ? zh.name.onlyCustomerNamed(anchor.customer) : zh.name.onlyCustomer,
      disabled: !anchor?.customer },
    { key: 'files', label: zh.name.filesOfOrder, disabled: !anchor },
  ], (key) => {
    if (key === 'open' || key === 'files') {
      if (anchor) enterFolder(anchor.id)
      else say(zh.result.noOrderSelected, true)
    } else if (key === 'copy') void copy(orderCopyText(ids), copyWhat)
    else if (key === 'all') orderSel.selectAll()
    else if ((key === 'one' || key === 'customer') && anchor) void narrow(anchor.id, key === 'customer')
  })
}

async function narrow(id: number, byCustomer: boolean) {
  try {
    const plan = await api<NarrowPlan>(`resources/narrow/${id}${byCustomer ? '?by_customer=1' : ''}`)
    if (plan.customer === null && plan.order_no === null) {
      say(plan.result)
      return
    }
    if (plan.order_no !== null) state.filters.order_no = plan.order_no
    if (plan.customer !== null) state.filters.customer = plan.customer
    if (inside.value) void router.push({ name: 'orders' })
    await refresh()
    say(plan.result)
  } catch (err) {
    say(errorText(err), true)
  }
}

function fileById(id: number | null): FileRowJson | null {
  if (id === null) return null
  return (part.value?.files ?? []).find((f) => f.id === id) ?? (folder.value?.final ?? []).find((f) => f.id === id) ?? null
}

function fileMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) fileSel.ensure(id)
  else fileSel.clear()
  const ids = [...fileSel.selected.value]
  const anchor = fileById(id)
  const [copyLabel, copyWhat] = copyLabels(ids.length, state.fileView === 'cards')
  openMenu(ev, [
    { key: 'preview', label: zh.name.preview, disabled: !anchor || anchor.preview === 'download' },
    { key: 'download', label: zh.name.download, disabled: !anchor },
    { key: 'sep1', label: '', divider: true },
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep2', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !(part.value?.files.length) },
  ], (key) => {
    if (key === 'preview' && anchor) openFile(anchor)
    else if (key === 'download' && anchor) void download(anchor)
    else if (key === 'copy') void copy(fileCopyText(ids), copyWhat)
    else if (key === 'all') fileSel.selectAll()
  })
}

function openFile(f: FileRowJson | null) {
  if (!f) return
  if (f.preview === 'download') void download(f)
  else previewing.value = f
}

async function download(f: FileRowJson) {
  try {
    await downloadFile(f.id, f.file_name)
  } catch (err) {
    say(errorText(err), true)
  }
}

const selectedFile = computed(() => (fileSel.selected.value.length === 1 ? fileById(fileSel.selected.value[0]) : null))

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
  void loadChoices()
  void loadList()
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))

const FILE_NUMBER_COLUMNS = [3]
const FINAL_NUMBER_COLUMNS = [1]
const tabLabel = (key: string) => tabs.value.find((t) => t.key === key)?.label ?? ''

function setDate(key: 'date_from' | 'date_to', value: unknown) {
  state.filters[key] = typeof value === 'string' ? value : ''
  search()
}
</script>

<template>
  <div class="page-root resources">
    <header class="head">
      <button type="button" class="crumb-root" :class="{ link: inside }" @click="toList">{{ pageTitle }}</button>
      <template v-if="inside">
        <LineIcon name="chevron-right" :size="12" class="crumb-sep" />
        <span class="crumb-title" :class="{ missing: crumbMissing }" :title="crumbTitle" data-kind="data">{{ crumbTitle }}</span>
      </template>
    </header>
    <div class="stats" data-kind="data">{{ stats }}</div>

    <div class="filters">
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
      <div class="filter-keys">
        <a-button @click="state.collapsed = !state.collapsed">{{ collapseLabel }}</a-button>
        <IconButton icon="search" :name="zh.name.filterSearch" @click="search" />
        <IconButton icon="close" :name="zh.name.filterClear" @click="clearFilters" />
      </div>
    </div>

    <template v-if="!inside">
      <div class="section-head">
        <span class="section-name">{{ zh.name.orderFolders }}</span>
        <span class="selection-note" data-kind="data">{{ list?.selection }}</span>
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
      <div class="body">
        <CardGrid v-if="state.folderView === 'cards'" :items="list?.cards ?? []" :selected="orderSel.selected.value"
                  kind="folder" @pick="(k, ev) => orderSel.click(k as number, ev)" @clear="orderSel.clear()"
                  @open="(c: CardJson) => enterFolder(Number(c.key))" @menu="(ev, c) => orderMenu(ev, c ? Number(c.key) : null)" />
        <DetailsTable v-else :columns="list?.columns ?? []" :rows="list?.rows ?? []" :selected="orderSel.selected.value"
                      @pick="(k, ev) => orderSel.click(k, ev)" @clear="orderSel.clear()" @open="enterFolder"
                      @menu="(ev, id) => orderMenu(ev, id)" />
      </div>
    </template>

    <template v-else>
      <div class="folder-meta" data-kind="data">{{ meta }}</div>
      <a-tabs v-model:active-key="tab" class="folder-tabs">
        <a-tab-pane v-for="t in tabs" :key="t.key" :tab="tabLabel(t.key)" />
      </a-tabs>
      <div v-if="part" class="body">
        <template v-if="tab === 'files'">
          <div class="file-keys">
            <IconButton icon="grid" :name="zh.name.viewCards" :class="{ on: state.fileView === 'cards' }"
                        @click="setFileView('cards')" />
            <IconButton icon="list" :name="zh.name.viewRows" :class="{ on: state.fileView === 'rows' }"
                        @click="setFileView('rows')" />
            <IconButton icon="refresh" :name="zh.name.refresh" @click="refresh" />
            <span class="gap" />
            <IconButton icon="eye" :name="zh.name.preview" :disabled="!selectedFile || selectedFile.preview === 'download'"
                        @click="openFile(selectedFile)" />
            <IconButton icon="download" :name="zh.name.download" :disabled="!selectedFile"
                        @click="selectedFile && download(selectedFile)" />
          </div>
          <div class="file-body">
            <CardGrid v-if="state.fileView === 'cards'" :items="part.file_cards" :selected="fileSel.selected.value" kind="file"
                      :empty-text="part.files.length ? '' : part.files_note"
                      @pick="(k, ev) => fileSel.click(k as number, ev)" @clear="fileSel.clear()"
                      @open="(c: CardJson) => openFile(fileById(Number(c.key)))"
                      @menu="(ev, c) => fileMenu(ev, c ? Number(c.key) : null)" />
            <DetailsTable v-else :columns="part.file_columns" :rows="part.files" :selected="fileSel.selected.value"
                          :number-columns="FILE_NUMBER_COLUMNS" :empty-text="part.files.length ? '' : part.files_note"
                          @pick="(k, ev) => fileSel.click(k, ev)" @clear="fileSel.clear()"
                          @open="(id: number) => openFile(fileById(id))" @menu="(ev, id) => fileMenu(ev, id)" />
          </div>
          <div class="note" data-kind="data">{{ part.files.length ? part.files_note : '' }}</div>
        </template>
        <template v-else-if="tab === 'summary'">
          <div class="summary panel">
            <h3 class="box-title" data-kind="data">{{ part.summary_title }}</h3>
            <div v-for="(line, i) in part.summary" :key="i" class="summary-line" data-kind="data">{{ line }}</div>
          </div>
        </template>
        <template v-else-if="tab === 'log'">
          <div class="file-body">
            <DetailsTable :columns="part.log_columns" :rows="part.logs.map((v, i) => ({ id: i, values: v }))" :selected="[]" />
          </div>
          <div class="note" data-kind="data">{{ part.log_note }}</div>
        </template>
        <template v-else-if="tab === 'final' && folder">
          <div class="file-body">
            <DetailsTable :columns="folder.final_columns" :rows="folder.final" :selected="fileSel.selected.value"
                          :number-columns="FINAL_NUMBER_COLUMNS" @pick="(k, ev) => fileSel.click(k, ev)"
                          @clear="fileSel.clear()" @open="(id: number) => openFile(fileById(id))"
                          @menu="(ev, id) => fileMenu(ev, id)" />
          </div>
        </template>
      </div>
    </template>

    <div class="result-line" :class="{ bad }" role="status">{{ result }}</div>

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
    <FilePreview :file="previewing" @close="previewing = null" />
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
