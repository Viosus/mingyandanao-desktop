<!-- 知识库（2026-10-26 网页版第 1 期），照电脑版 activity/dict_activity.py：页头「知识库」+ 四段（名册服务端交，电脑版
     activity/nav_map.KNOWLEDGE_SEGMENTS 同一份）：
     - 归一词典：类型 + 变体写法 + 标准名 +「添加」、刷新；「自动整理」「确认选中」「删除选中」（确认要「审核确认」、删要「维护 AI 规则」，
       灰着不说为什么；没有「维护 AI 规则」的人添加的是待确认的提议，那一句服务端照电脑版说）；
     - AI 规矩 / 公司知识 / 行业通识：搜索、状态、用在哪（规矩那边多一个归属）筛子；列表照电脑版面板（bll/knowledge/listing.py）；
       第 7 期起能维护（电脑版 activity/knowledge_pages_panel.py 同一份判据，在 bll/knowledge/maintain.py）：新增、从文件导入、
       确认 / 驳回 / 关掉 / 删除选中、导出给别人、放进 / 放回行业通识；点一行（没按 Ctrl / Shift）开编辑小窗（components/knowledge/
       PageEditor.vue）；「AI 规矩」多一列「冲突」，有待确认的、看的人有「审核确认」、这一批没体检过就起一件体检任务；
       「公司知识」「行业通识」收拖进来的文件（先问一句「确认导入」，后台读全文、写要点）；地址 ?feature= 筛好、?select= 选中那一条；
     - 用户记忆：只摆自己的；选中一条在下面改、「保存」「删除选中」「刷新」。
     四张表都有右键（2026-11-05，同电脑版 install_row_menu）：复制「X」、复制整行、全选、问 AI；规矩 / 知识 / 记忆多「从列表中删除」
     （先问一句）；公司知识与行业通识再加挪段与「退回随程序发的」「连随程序发的一起关」（判据在 bll/knowledge/maintain）。
     地址 ?focus=normalize|skills|pages|memory 直接落到那一段（同电脑版 apply_params 的 focus）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import IconButton from '../components/IconButton.vue'
import PageEditor from '../components/knowledge/PageEditor.vue'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { askConfirm } from '../dialogs'
import { postAndWait } from '../inbox/run'
import { useSelection } from '../composables/selection'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { can, session } from '../session'
import type { KnowledgeRow, MemoryPayload, MenuEntry, NormalizePayload, PagesPayload } from '../types'
import { filesIn, pickFiles, uploadFiles } from '../uploads'
import { libraryFilesIn } from '../libraryClipboard'
import { isBuilt } from './registry'

/** 服务端这一页签多交的几样（2026-11-05 右键）：每一行是不是随包那一页的改法、右键那几项特有的名字 */
type PageRow = KnowledgeRow & { shipped_edit?: boolean }
type PagesMenuNames = { back_to_shipped: string; hide_with_shipped: string; section: string;
  internal_on?: string; internal_off?: string }

const route = useRoute()
const segments = computed(() => session.shell?.knowledge_segments ?? [])
const current = ref('normalize')
const result = ref('')
const bad = ref(false)

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

// ---- 归一词典 ----

const norm = ref<NormalizePayload | null>(null)
const nType = ref('')
const nVariant = ref('')
const nStandard = ref('')
const tidying = ref(false)
let tidyJob: JobHandle | null = null
const normSel = useSelection<number>(() => (norm.value?.rows ?? []).map((r) => r.id))

function applyNorm(p: NormalizePayload) {
  norm.value = p
  if (!nType.value && p.types.length) nType.value = p.types[0]
  normSel.keep()
  say(p.result || p.note)
}

async function normCall(path: string, opts: Parameters<typeof api>[1] = {}) {
  try {
    const p = await api<NormalizePayload>(path, opts)
    applyNorm(p)
    return p
  } catch (err) {
    say(errorText(err), true)
    return null
  }
}

async function addNorm() {
  const p = await normCall('knowledge/normalize', {
    method: 'POST', body: { dict_type: nType.value, variant: nVariant.value, standard: nStandard.value },
  })
  if (p?.ok) {
    nVariant.value = ''
    nStandard.value = ''
  }
}

function idsBody() {
  return { ids: [...normSel.selected.value] }
}

async function tidy() {
  try {
    const got = await api<{ job: string; result: string }>('knowledge/normalize/tidy', { method: 'POST' })
    if (!got.job) {
      say(got.result)
      return
    }
    tidying.value = true
    tidyJob = followJob<{ result: string }>(got.job, {
      done: async (res) => {
        tidying.value = false
        await normCall('knowledge/normalize')
        if (res?.result) say(res.result)
      },
      error: async (message) => {
        tidying.value = false
        await normCall('knowledge/normalize')
        say(message, true)
      },
    })
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- AI 规矩 / 公司知识（只看） ----

const pages = ref<PagesPayload | null>(null)
const pKeyword = ref('')
const pStatus = ref('')
const pFeature = ref('')
const pOwner = ref('')
const pageSel = useSelection<string>(() => (pages.value?.rows ?? []).map((r) => r.id))

async function loadPages(quiet = false) {
  const mine = ++pagesSeq
  const q = new URLSearchParams({ tab: current.value })
  if (pKeyword.value.trim()) q.set('keyword', pKeyword.value.trim())
  if (pStatus.value) q.set('status', pStatus.value)
  if (pFeature.value) q.set('feature', pFeature.value)
  if (pOwner.value) q.set('owner_filter', pOwner.value)
  try {
    const got = await api<PagesPayload>(`knowledge/pages?${q.toString()}`)
    if (mine !== pagesSeq) return
    pages.value = got
    pageSel.keep()
    if (wantSelect.value) {
      const row = got.rows.find((r) => String(r.db_id ?? '') === wantSelect.value || r.id === wantSelect.value)
      wantSelect.value = ''
      if (row) {
        pageSel.selected.value = [row.id]
        openEditor(row)
      }
    }
    if (!quiet) say([got.note, got.conflict_note].filter((s) => s).join(' '))
    if (got.audit && !auditing.value) void runAudit()
  } catch (err) {
    if (mine === pagesSeq) say(errorText(err), true)
  }
}

// ---- 维护（第 7 期） ----

let pagesSeq = 0
const wantSelect = ref('')
const auditing = ref(false)
const editor = ref<{ open: boolean; row: KnowledgeRow | null }>({ open: false, row: null })
const rulesTab = computed(() => current.value === 'skills')
const caps = computed(() => pages.value?.caps ?? { review: false, edit: false })
const selectedRows = computed(() => (pages.value?.rows ?? []).filter((r) => pageSel.selected.value.includes(r.id)))
const canSection = computed(() => current.value !== 'skills' && selectedRows.value.some((r) => r.reference || r.industry))

function openEditor(row: KnowledgeRow | null) {
  editor.value = { open: true, row }
}

function onPagePick(key: string, ev: MouseEvent) {
  pageSel.click(key, ev)
  if (!ev.ctrlKey && !ev.metaKey && !ev.shiftKey) {
    const row = pages.value?.rows.find((r) => r.id === key) ?? null
    if (row) openEditor(row)
  }
}

async function onEditorDone(said: string) {
  await loadPages()
  say(said)
}

async function runAudit() {
  auditing.value = true
  try {
    await postAndWait('knowledge/audit', {})
    await loadPages(true)     // 体检完只换「冲突」那一列，结果行上人刚做的那一下的结果别冲掉
  } catch {
    // 体检没成：列表照旧（不说 AI 怎么干的活，2026-10-15）
  } finally {
    auditing.value = false
  }
}

async function maintainCall(path: string, extra: Record<string, unknown> = {}) {
  const ids = [...pageSel.selected.value]
  const body = { tab: current.value, ids, ...extra }
  try {
    let got = await api<{ result?: string; ok?: boolean; ask?: string; title?: string; ok_text?: string }>(
      `knowledge/${path}`, { method: 'POST', body })
    if (got.ask) {
      const yes = await askConfirm({ title: got.title || '', body: got.ask, ok: got.ok_text || zh.name.ok, danger: true })
      if (!yes) return
      got = await api(`knowledge/${path}`, { method: 'POST', body: { ...body, confirm: true } })
    }
    if (editor.value.row && ids.includes(editor.value.row.id)) editor.value = { open: false, row: null }
    await loadPages()
    say(got.result || '', got.ok === false)
  } catch (err) {
    say(errorText(err), true)
  }
}

async function importFiles() {
  const files = await pickFiles({ multiple: true })
  if (!files.length) return
  try {
    const staged = await uploadFiles(files)
    const got = await api<{ result: string }>('knowledge/import', {
      method: 'POST', body: { tab: current.value, tokens: staged.map((s) => s.token), owner: '' },
    })
    await loadPages()
    say(got.result)
  } catch (err) {
    say(errorText(err), true)
  }
}

async function exportRows() {
  try {
    const got = await api<{ text?: string; name?: string; result: string; ok: boolean }>('knowledge/export',
      { method: 'POST', body: { tab: current.value, ids: [...pageSel.selected.value] } })
    if (got.ok && got.text) {
      const url = URL.createObjectURL(new Blob([got.text], { type: 'text/markdown;charset=utf-8' }))
      const a = document.createElement('a')
      a.href = url
      a.download = got.name || 'export.md'
      a.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    }
    say(got.result, !got.ok)
  } catch (err) {
    say(errorText(err), true)
  }
}

// 拖文件进「公司知识」「行业通识」（2026-10-13）：先问一句「确认导入」，后台逐份读全文、写要点
const LIBRARY_MIME = 'application/x-brain-files'
const dropping = ref(false)
const takesFiles = computed(() => current.value === 'pages' || current.value === 'industry')

function onDragOver(ev: DragEvent) {
  if (!takesFiles.value) return
  const types = Array.from(ev.dataTransfer?.types ?? [])
  if (!types.includes('Files') && !types.includes(LIBRARY_MIME)) return
  ev.preventDefault()
  dropping.value = true
}

async function onDrop(ev: DragEvent) {
  dropping.value = false
  if (!takesFiles.value) return
  ev.preventDefault()
  const data = ev.dataTransfer
  let library: { id: number; name: string }[] = []
  try {
    library = JSON.parse(data?.getData(LIBRARY_MIME) || '[]')
  } catch {
    library = []
  }
  const { files } = filesIn(data)
  await importDropped(library, files)
}

/** 粘贴（「公司知识」「行业通识」两段，同电脑版 dict_activity.paste_files）：剪贴板上的文件、资源页复制来的库里的文件
 *  同拖进来；光标在输入框里时交给输入框（粘的是字） */
function onPaste(ev: ClipboardEvent) {
  if (!takesFiles.value) return
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  const library = libraryFilesIn(ev.clipboardData)
  const { files } = filesIn(ev.clipboardData, { paste: true })
  if (!library.length && !files.length) return
  ev.preventDefault()
  void importDropped(library, files)
}
window.addEventListener('paste', onPaste)
onBeforeUnmount(() => window.removeEventListener('paste', onPaste))

async function importDropped(library: { id: number; name: string }[], files: File[]) {
  if (!files.length && !library.length) return
  try {
    const ask = await api<{ title: string; body: string; ok_text: string }>('knowledge/drop/ask', {
      method: 'POST', body: { tab: current.value, files: library, tokens: files.map((f) => ({ name: f.name })) },
    })
    if (!await askConfirm({ title: ask.title, body: ask.body, ok: ask.ok_text })) return
    const staged = files.length ? await uploadFiles(files) : []
    const got = await postAndWait<{ result: string }>('knowledge/drop', {
      tab: current.value, files: library, tokens: staged.map((s) => ({ token: s.token, name: s.name })),
    }, (p) => { if (typeof p.said === 'string') say(p.said) })
    await loadPages()
    say(got.result)
  } catch (err) {
    say(errorText(err), true)
  }
}

const statusOptions = computed(() => [{ value: '', label: pages.value?.all_status ?? '' },
  ...(pages.value?.statuses ?? []).map((s) => ({ value: s.key, label: s.label }))])
const featureOptions = computed(() => [{ value: '', label: pages.value?.all_features ?? '' },
  ...(pages.value?.features ?? []).map((s) => ({ value: s.key, label: s.label }))])
const ownerOptions = computed(() => (pages.value?.owners ?? []).map((s) => ({ value: s.key, label: s.label })))

// ---- 用户记忆 ----

const memory = ref<MemoryPayload | null>(null)
const memSel = useSelection<number>(() => (memory.value?.rows ?? []).map((r) => r.id))
const memText = ref('')
const memPicked = computed(() => (memSel.selected.value.length === 1
  ? memory.value?.rows.find((r) => r.id === memSel.selected.value[0]) ?? null : null))

watch(memPicked, (row) => { memText.value = row ? row.text : '' })

async function memCall(path: string, opts: Parameters<typeof api>[1] = {}) {
  try {
    const p = await api<MemoryPayload>(path, opts)
    memory.value = p
    memSel.keep()
    say(p.result || p.note)
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- 右键（2026-11-05，同电脑版四张表的 install_row_menu）----
// 归一词典：复制「X」、复制整行、全选、问 AI；AI 规矩 / 公司知识 / 行业通识：再加「从列表中删除」，公司知识与行业通识
// 另有「放进行业通识 / 放回公司知识」（选中的里面有能挪的参考资料）与「退回随程序发的」「连随程序发的一起关」（选中的里面有
// 随程序发的那一页的改法，`maintain.shipped_menu` 同一份判据）；用户记忆：「从列表中删除」（先问一句）、问 AI。
// 右键点在没选中的那一行上先选它；点在空白处选中照旧（同电脑版）

const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })

function askable(): boolean {
  return isBuilt('chat') && can('chat')
}

function rowsText(rows: { id: number | string; values: string[] }[], ids: (number | string)[]): string {
  const by = new Map(rows.map((r) => [r.id, r.values.join('\t')]))
  return ids.map((id) => by.get(id) ?? '').filter((s) => s !== '').join('\n')
}

/** 四张表共用的那几项：复制「X」、复制整行、全选；`extra` 接在全选后面（删除那一项），然后问 AI；`tail` 在问 AI 后面
 *  （挪段、「关掉」那两种做法——同电脑版 install_row_menu 的 extra 接在「问 AI」之后） */
function baseItems(cell: string, picked: number, total: number, extra: MenuEntry[] = [],
  tail: MenuEntry[] = []): MenuEntry[] {
  const [copyLabel] = copyLabels(picked, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !picked },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !total },
    ...extra,
  ]
  if (askable()) items.push({ key: 'sep2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !picked })
  items.push(...tail)
  return items
}

function deleteEntry(n: number): MenuEntry {
  return { key: 'delete', label: n > 1 ? zh.name.deleteFromList + zh.data.rowsCount(n) : zh.name.deleteFromList,
    danger: true, disabled: !n }
}

function showMenu(ev: MouseEvent, items: MenuEntry[], on: (key: string) => void) {
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    on(key)
  } }
}

function normMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) normSel.ensure(id)
  const ids = [...normSel.selected.value]
  const rows = norm.value?.rows ?? []
  const cell = cellTextAt(ev)
  const [, copyWhat] = copyLabels(ids.length, false)
  showMenu(ev, baseItems(cell, ids.length, rows.length), (key) => {
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(rows, ids), copyWhat).then((s) => say(s))
    else if (key === 'all') normSel.selectAll()
    // 词典的行没有标识那几格（同电脑版：问句只说几条）
    else if (key === 'ask') void askAi({ kind: 'table', table: 'normalize', rows: ids.map(() => ({})) })
  })
}

function pagesMenu(ev: MouseEvent, id: string | null) {
  if (id !== null) pageSel.ensure(id)
  const ids = [...pageSel.selected.value]
  const rows = (pages.value?.rows ?? []) as PageRow[]
  const picked = rows.filter((r) => ids.includes(r.id))
  const cell = cellTextAt(ev)
  const [, copyWhat] = copyLabels(ids.length, false)
  const extra: MenuEntry[] = [deleteEntry(ids.length)]
  const tail: MenuEntry[] = []
  const names = (pages.value as (PagesPayload & { menu?: PagesMenuNames }) | null)?.menu
  const editable = !!caps.value.edit
  if (!rulesTab.value && names) {
    // 挪段：库里的、公司共享的参考资料（服务端 `reference`，同 `maintain.section_ids`）
    if (names.section && picked.some((r) => r.reference)) {
      tail.push({ key: 'sep-section', label: '', divider: true },
        { key: 'section', label: names.section, disabled: !editable })
    }
    // 设为 / 不再当内控标准（2026-11-08，`maintain.internal_menu`）：公司知识页签里库里的、公司共享的参考资料
    const refs = picked.filter((r) => r.reference)
    if (names.internal_on && refs.some((r) => !r.internal)) {
      tail.push({ key: 'internal-on', label: names.internal_on, disabled: !editable })
    }
    if (names.internal_off && refs.some((r) => r.internal)) {
      tail.push({ key: 'internal-off', label: names.internal_off, disabled: !editable })
    }
    // 「关掉」的两种做法（`maintain.shipped_menu`：有已确认的随包改法才摆「退回随程序发的」）
    const mine = picked.filter((r) => r.shipped_edit)
    if (mine.length) {
      tail.push({ key: 'sep-shipped', label: '', divider: true })
      if (mine.some((r) => r.status === 'confirmed')) {
        tail.push({ key: 'back', label: names.back_to_shipped, disabled: !editable })
      }
      tail.push({ key: 'hide-shipped', label: names.hide_with_shipped, disabled: !editable })
    }
  }
  showMenu(ev, baseItems(cell, ids.length, rows.length, extra, tail), (key) => {
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(rows, ids), copyWhat).then((s) => say(s))
    else if (key === 'all') pageSel.selectAll()
    else if (key === 'delete') void maintainCall('delete', { menu: true })
    else if (key === 'section') void maintainCall('section')
    else if (key === 'internal-on') void maintainCall('internal', { internal: true })
    else if (key === 'internal-off') void maintainCall('internal', { internal: false })
    else if (key === 'back') void maintainCall('hide')
    else if (key === 'hide-shipped') void maintainCall('hide', { with_shipped: true })
    else if (key === 'ask') {
      void askAi({ kind: 'table', table: rulesTab.value ? 'rules' : 'pages', rows: picked.map((r) => ({ title: r.title })) })
    }
  })
}

function memMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) memSel.ensure(id)
  const ids = [...memSel.selected.value]
  const rows = memory.value?.rows ?? []
  const cell = cellTextAt(ev)
  const [, copyWhat] = copyLabels(ids.length, false)
  showMenu(ev, baseItems(cell, ids.length, rows.length, [deleteEntry(ids.length)]), (key) => {
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(rows, ids), copyWhat).then((s) => say(s))
    else if (key === 'all') memSel.selectAll()
    else if (key === 'delete') void deleteMemoryAsked(ids)
    else if (key === 'ask') {
      const titles = rows.filter((r) => ids.includes(r.id)).map((r) => ({ title: (r as { title?: string }).title ?? '' }))
      void askAi({ kind: 'table', table: 'memory', rows: titles })
    }
  })
}

/** 用户记忆右键「从列表中删除」：先问那一句（服务端照电脑版 table_menu._delete 给），点了「删除」才删 */
async function deleteMemoryAsked(ids: number[]) {
  if (!ids.length) return
  try {
    const got = await api<{ ask?: string }>('knowledge/memory/delete', { method: 'POST', body: { ids, menu: true } })
    if (got.ask && !await askConfirm({ title: zh.name.confirmDelete, body: got.ask, ok: zh.name.delete, danger: true })) return
    await memCall('knowledge/memory/delete', { method: 'POST', body: { ids, menu: true, confirm: true } })
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- 换段 ----

function load(key: string) {
  say('')
  if (key === 'normalize') void normCall('knowledge/normalize')
  else if (key === 'memory') void memCall('knowledge/memory')
  else {
    pages.value = null
    pageSel.clear()
    pKeyword.value = ''
    pStatus.value = ''
    pFeature.value = typeof route.query.feature === 'string' ? route.query.feature : ''
    pOwner.value = ''
    wantSelect.value = route.query.select !== undefined ? String(route.query.select) : ''
    editor.value = { open: false, row: null }
    void loadPages()
  }
}

function pick(key: string) {
  if (current.value === key && (key !== 'normalize' || norm.value)) return
  current.value = key
  load(key)
}

watch(() => [route.query.focus, route.query.feature, route.query.select] as const, ([focus]) => {
  const key = String(focus || '')
  const keys = segments.value.map((s) => s.key)
  // 服务端只交这个人看得到、用得了的几段（限制 + 岗位，2026-11-02）：点名的、记着的那一段不在名册上就落到第一段
  current.value = keys.includes(key) ? key : (keys.includes(current.value) ? current.value : (keys[0] || current.value))
  load(current.value)
}, { immediate: true })

onBeforeUnmount(() => tidyJob?.close())
</script>

<template>
  <div class="page-root knowledge">
    <header class="head">
      <h1 class="page-title">{{ session.shell?.pages?.dict }}</h1>
      <div class="segments" role="tablist" data-tour="tabs">
        <button v-for="s in segments" :key="s.key" type="button" role="tab" class="segment"
                :class="{ on: s.key === current }" :aria-selected="s.key === current" @click="pick(s.key)">{{ s.label }}</button>
      </div>
    </header>

    <template v-if="current === 'normalize'">
      <div class="bar">
        <a-select v-model:value="nType" class="type" :options="(norm?.types ?? []).map((t) => ({ value: t, label: t }))"
                  :aria-label="zh.name.dictType" />
        <a-input v-model:value="nVariant" class="grow" :placeholder="zh.ph.variant" :aria-label="zh.name.variant"
                 @press-enter="addNorm" />
        <a-input v-model:value="nStandard" class="grow" :placeholder="zh.ph.standard" :aria-label="zh.name.standard"
                 @press-enter="addNorm" />
        <IconButton icon="plus" :name="zh.name.add" @click="addNorm" />
        <IconButton icon="refresh" :name="zh.name.refresh" @click="normCall('knowledge/normalize')" />
      </div>
      <div class="bar">
        <a-button :disabled="tidying" @click="tidy">{{ zh.name.autoTidy }}</a-button>
        <a-button type="primary" :disabled="!norm?.caps.review || !normSel.selected.value.length"
                  @click="normCall('knowledge/normalize/confirm', { method: 'POST', body: idsBody() })">{{ zh.name.confirmSelected }}</a-button>
        <a-button danger :disabled="!norm?.caps.rules_edit || !normSel.selected.value.length"
                  @click="normCall('knowledge/normalize/delete', { method: 'POST', body: idsBody() })">{{ zh.name.deleteSelected }}</a-button>
      </div>
      <div class="table-box">
        <DetailsTable :columns="norm?.columns ?? []" :rows="norm?.rows ?? []" :selected="normSel.selected.value"
                      @pick="(k, ev) => normSel.click(k, ev)" @clear="normSel.clear()" @menu="normMenu" />
      </div>
    </template>

    <template v-else-if="current === 'memory'">
      <div class="table-box">
        <DetailsTable :columns="memory?.columns ?? []" :rows="memory?.rows ?? []" :selected="memSel.selected.value"
                      @pick="(k, ev) => memSel.click(k, ev)" @clear="memSel.clear()" @menu="memMenu" />
      </div>
      <a-textarea v-model:value="memText" class="mem-body" :auto-size="{ minRows: 3, maxRows: 8 }"
                  :aria-label="zh.name.content" />
      <div class="bar">
        <a-button :disabled="!memPicked" @click="memPicked && memCall(`knowledge/memory/${memPicked.id}`, { method: 'PUT', body: { text: memText } })">{{ zh.name.save }}</a-button>
        <a-button :disabled="!memSel.selected.value.length"
                  @click="memCall('knowledge/memory/delete', { method: 'POST', body: { ids: [...memSel.selected.value] } })">{{ zh.name.deleteSelected }}</a-button>
        <a-button @click="memCall('knowledge/memory')">{{ zh.name.refresh }}</a-button>
      </div>
    </template>

    <template v-else>
      <div class="bar">
        <a-input v-model:value="pKeyword" class="grow" :placeholder="zh.ph.search" :aria-label="zh.name.search"
                 @press-enter="loadPages()" />
        <IconButton icon="search" :name="zh.name.filterSearch" @click="loadPages()" />
        <a-select v-model:value="pStatus" class="narrow" :options="statusOptions" :aria-label="zh.name.status"
                  @change="loadPages()" />
        <a-select v-if="pages?.features?.length" v-model:value="pFeature" class="narrow" :options="featureOptions"
                  :aria-label="zh.name.usedIn"
                  @change="loadPages()" />
        <a-select v-if="ownerOptions.length" v-model:value="pOwner" class="narrow" :options="ownerOptions"
                  :aria-label="zh.name.owner" @change="loadPages()" />
      </div>
      <div class="bar">
        <a-button @click="openEditor(null)">{{ rulesTab ? zh.name.addRule : zh.name.addPage }}</a-button>
        <a-button @click="importFiles">{{ zh.name.importFromFile }}</a-button>
        <a-button type="primary" :disabled="!caps.review || !pageSel.selected.value.length"
                  @click="maintainCall('confirm')">{{ zh.name.confirmSelected }}</a-button>
        <a-button v-if="rulesTab" :disabled="!caps.review || !pageSel.selected.value.length"
                  @click="maintainCall('reject')">{{ zh.name.rejectSelected }}</a-button>
        <a-button :disabled="!caps.edit || !pageSel.selected.value.length" @click="maintainCall('hide')">{{ zh.name.hideSelected }}</a-button>
        <a-button danger :disabled="!caps.edit || !pageSel.selected.value.length"
                  @click="maintainCall('delete')">{{ zh.name.deleteSelected }}</a-button>
        <a-button v-if="!rulesTab" :disabled="!caps.edit || !canSection" @click="maintainCall('section')">
          {{ current === 'industry' ? zh.name.toCompany : zh.name.toIndustry }}
        </a-button>
        <span class="grow" />
        <a-button @click="exportRows">{{ zh.name.exportToOthers }}</a-button>
      </div>
      <div class="table-box" :class="{ dropping }" @dragover="onDragOver" @dragleave="dropping = false" @drop="onDrop">
        <DetailsTable :columns="pages?.columns ?? []" :rows="pages?.rows ?? []" :selected="pageSel.selected.value"
                      @pick="(k, ev) => onPagePick(String(k), ev)" @clear="pageSel.clear()"
                      @menu="(ev, k) => pagesMenu(ev, k === null ? null : String(k))" />
      </div>
      <PageEditor :open="editor.open" :tab="current" :row="editor.row" :rows="pages?.rows ?? []"
                  @close="editor.open = false" @done="onEditorDone" />
    </template>

    <div class="result-line" :class="{ bad }" role="status">{{ result }}</div>
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
  </div>
</template>

<style scoped>
.knowledge {
  height: 100%;
  box-sizing: border-box;
  padding: 20px 24px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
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

.bar {
  display: flex;
  align-items: center;
  gap: 6px;
}

.type {
  width: 120px;
}

.grow {
  flex: 1;
}

.narrow {
  width: 150px;
}

.table-box {
  flex: 1;
  min-height: 160px;
  overflow: auto;
}

.mem-body {
  flex: none;
}

.table-box.dropping {
  outline: 2px solid var(--accent-primary);
  outline-offset: -2px;
  background: var(--accent-soft);
}

.detail {
  flex: none;
  max-height: 42%;
  overflow: auto;
  padding: 14px 18px;
}

.detail-title {
  margin: 0 0 8px;
  font-size: 1rem;
  font-weight: 600;
}

.facts {
  grid-template-columns: max-content 1fr max-content 1fr max-content 1fr;
  margin-bottom: 10px;
}

.detail-body {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: inherit;
}
</style>
