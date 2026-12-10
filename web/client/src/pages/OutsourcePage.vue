<!-- 侧栏「外协管理」（2026-11-02 网页版），对齐电脑版「外协（第一步）」那一笔（手册十八章）：
     只给有「外发给外协」权限的人（侧栏那一项由外壳按同一份判据摆；别人进来接口 403、照实说一句）。
     - 左边一张订单文件夹表（订单号 / 客户 / 项目名称 / 发出去的文件），上面一个搜索框只筛摆着的行；单选一个就读它的文件；
     - 右边这一单的文件表（文件名 / 单据类型 / 登记时间 / 外协可见），多选；表上面「外协可见…」键（没选文件灰着）开挑人小窗
       （名单 = 本公司的外协人员，预勾 = 选中那几份都发给了的人），「确定」就整份换掉这几份的「外协可见」（一个都不勾 = 收回）；
       外协名单空着不开窗、摆那一句。结果那一句摆在文件表下面。
     表头、页名、窗题、那几句全由服务端照电脑版同一份交（bll/auth/outsource_admin）；这里只有键的名字（铁律 12）。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { downloadFile } from '../files'
import { can } from '../session'
import type { MenuEntry } from '../types'
import { isBuilt } from './registry'
import IconButton from '../components/IconButton.vue'
import PeoplePickerDialog from '../components/PeoplePickerDialog.vue'
import StateLine from '../components/StateLine.vue'
import { useSelection } from '../composables/selection'
import { zh } from '../locale/zh-CN'

interface Folder { id: number; order_no: string; customer: string; project_name: string; shared: number; shared_text: string }
interface Outsourcer { username: string; name: string; label: string }
interface OutsourceState {
  folders: Folder[]
  outsourcers: Outsourcer[]
  note: string
  folder_note: string
  columns: { folders: string[]; files: string[] }
  texts: Record<string, string>
}
interface FileRow { id: number; name: string; doc_kind_zh: string; created_at: string; shared_to: string[]; shared_text: string }
interface FolderFiles { id: number; order_no: string; customer: string; project_name: string; files: FileRow[]; note: string }
interface ShareResult { ok: boolean; said: string; files: FileRow[]; note: string }

const state = ref<OutsourceState | null>(null)
const error = ref('')
const busy = ref(false)
const needle = ref('')
const currentId = ref<number | null>(null)
const folder = ref<FolderFiles | null>(null)
const said = ref('')
const saidTone = ref('info')

const texts = computed(() => state.value?.texts ?? {})
const title = computed(() => texts.value.title ?? '')
const folders = computed(() => {
  const rows = state.value?.folders ?? []
  const n = needle.value.trim().toLowerCase()
  return n ? rows.filter((r) => [r.order_no, r.customer, r.project_name].some((v) => v.toLowerCase().includes(n))) : rows
})
const folderRows = computed(() => folders.value.map((r) => ({
  id: r.id, values: [r.order_no, r.customer, r.project_name, r.shared_text] })))
const files = computed(() => folder.value?.files ?? [])
const fileRows = computed(() => files.value.map((f) => ({ id: f.id, values: [f.name, f.doc_kind_zh, f.created_at, f.shared_text] })))
const fileSel = useSelection<number>(() => files.value.map((f) => f.id))
const folderSel = useSelection<number>(() => folders.value.map((f) => f.id))
const people = computed(() => (state.value?.outsourcers ?? []).map((o) => ({ key: o.username, label: o.label })))
/** 右边那张表上面写着在看哪一单（数据）；没点中哪一单就是服务端那一句 */
const folderName = computed(() => {
  const f = folder.value
  if (!f) return texts.value.no_folder ?? ''
  return [f.order_no, f.customer, f.project_name].filter(Boolean).join(' · ')
})
const fileNote = computed(() => folder.value?.note ?? '')

async function loadState() {
  state.value = await api<OutsourceState>('outsource')
  error.value = ''
}

async function loadFolder(id: number) {
  currentId.value = id
  fileSel.clear()
  said.value = ''
  try {
    folder.value = await api<FolderFiles>(`outsource/folder/${id}`)
  } catch (err) {
    folder.value = null
    said.value = errorText(err)
    saidTone.value = 'error'
  }
}

async function refresh() {
  busy.value = true
  try {
    await loadState()
    const id = currentId.value
    if (id !== null && !(state.value?.folders ?? []).some((f) => f.id === id)) {
      currentId.value = null
      folder.value = null
      fileSel.clear()
    } else if (id !== null) {
      await loadFolder(id)
    }
  } catch (err) {
    error.value = errorText(err)
  } finally {
    busy.value = false
  }
}

// ---------------------------------------------------------------- 外协可见…

const picker = ref<{ open: boolean; title: string; picked: string[] }>({ open: false, title: '', picked: [] })

function openPicker() {
  const picked = files.value.filter((f) => fileSel.selected.value.includes(f.id))
  if (!picked.length) {
    said.value = texts.value.no_files_picked ?? ''
    saidTone.value = 'info'
    return
  }
  if (!people.value.length) {
    said.value = state.value?.note || (texts.value.no_outsourcers ?? '')
    saidTone.value = 'info'
    return
  }
  let common = new Set(picked[0].shared_to)
  for (const f of picked.slice(1)) common = new Set([...common].filter((u) => f.shared_to.includes(u)))
  // 一份写它的文件名，几份写「N 份文件」（服务端那两句，同电脑版）
  const name = picked.length === 1 ? picked[0].name : (texts.value.files_count ?? '').replace('{n}', String(picked.length))
  const title = (texts.value.share_title ?? '').replace('{name}', name)
  picker.value = { open: true, title, picked: [...common] }
}

async function onPicked(_allOn: boolean, keys: string[]) {
  picker.value = { ...picker.value, open: false }
  const id = currentId.value
  if (id === null) return
  busy.value = true
  try {
    const got = await api<ShareResult>('outsource/share', {
      method: 'POST', body: { oid: id, file_ids: [...fileSel.selected.value], usernames: keys } })
    said.value = got.said
    saidTone.value = got.ok ? 'info' : 'warn'
    if (folder.value && folder.value.id === id) folder.value = { ...folder.value, files: got.files, note: got.note }
    fileSel.keep()
    // 左边「发出去的文件」那一列跟着变
    await loadState()
  } catch (err) {
    said.value = errorText(err)
    saidTone.value = 'error'
  } finally {
    busy.value = false
  }
}

// ---------------------------------------------------------------- 右键（2026-11-05，同电脑版两张表的 install_row_menu）
// 订单文件夹那张：复制「X」、复制整行、全选、问 AI；文件那张：复制「X」、复制整行、下载（= 电脑版「打开所属文件」「另存为」）、全选、问 AI

const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })

function tell(text: string) {
  said.value = text
  saidTone.value = 'info'
}

function rowsText(rows: { id: number; values: string[] }[], ids: number[]): string {
  const by = new Map(rows.map((r) => [r.id, r.values.join('\t')]))
  return ids.map((id) => by.get(id) ?? '').filter(Boolean).join('\n')
}

function pickFolder(id: number, ev: MouseEvent) {
  folderSel.click(id, ev)
  if (!ev.ctrlKey && !ev.metaKey && !ev.shiftKey) void loadFolder(id)
}

function askable(): boolean {
  return isBuilt('chat') && can('chat')
}

function folderMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) folderSel.ensure(id)
  else folderSel.clear()
  const ids = [...folderSel.selected.value]
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(ids.length, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !folderRows.value.length },
  ]
  if (askable()) items.push({ key: 'sep2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    if (key === 'copycell') void copyCell(cell).then(tell)
    else if (key === 'copy') void copyText(rowsText(folderRows.value, ids), copyWhat).then(tell)
    else if (key === 'all') folderSel.selectAll()
    else if (key === 'ask') void askAi({ kind: 'outsource_folders', ids })
  } }
}

function fileMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) fileSel.ensure(id)
  else fileSel.clear()
  const ids = [...fileSel.selected.value]
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(ids.length, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'download', label: zh.name.download, disabled: !ids.length },
    { key: 'sep2', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !fileRows.value.length },
  ]
  if (askable()) items.push({ key: 'sep3', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    if (key === 'copycell') void copyCell(cell).then(tell)
    else if (key === 'copy') void copyText(rowsText(fileRows.value, ids), copyWhat).then(tell)
    else if (key === 'download') {
      for (const fid of ids) {
        const f = files.value.find((x) => x.id === fid)
        if (f) void downloadFile(f.id, f.name).catch((err) => { said.value = errorText(err); saidTone.value = 'error' })
      }
    } else if (key === 'all') fileSel.selectAll()
    else if (key === 'ask') void askAi({ kind: 'files', ids })
  } }
}

onMounted(refresh)
</script>

<template>
  <div class="page-root outsource">
    <header class="head">
      <h1 class="page-title">{{ title }}</h1>
      <span class="gap" />
      <IconButton icon="refresh" :name="zh.name.refresh" :disabled="busy" @click="refresh" />
    </header>

    <StateLine :text="error" tone="error" />

    <div v-if="state" class="body">
      <section class="folders">
        <a-input v-model:value="needle" class="search" :placeholder="zh.ph.search" :aria-label="zh.ph.search" allow-clear />
        <DetailsTable class="table" :columns="state.columns.folders" :rows="folderRows"
                      :selected="folderSel.selected.value.length ? folderSel.selected.value : (currentId === null ? [] : [currentId])"
                      @pick="pickFolder" @open="(id: number) => loadFolder(id)" @clear="folderSel.clear()"
                      @menu="folderMenu" />
        <div class="result-line" role="status" data-kind="data">{{ state.folder_note }}</div>
      </section>

      <section class="files">
        <div class="keys">
          <span class="where" data-kind="data">{{ folderName }}</span>
          <span class="gap" />
          <a-button type="primary" :disabled="busy || !folder || !fileSel.selected.value.length" @click="openPicker">
            {{ zh.name.shareOut }}
          </a-button>
        </div>
        <DetailsTable class="table" :columns="state.columns.files" :rows="fileRows" :selected="fileSel.selected.value"
                      @pick="(id: number, ev: MouseEvent) => fileSel.click(id, ev)"
                      @open="(id: number) => { fileSel.ensure(id); openPicker() }" @clear="fileSel.clear()"
                      @menu="fileMenu" />
        <div class="result-line" role="status" data-kind="data">{{ fileNote }}</div>
        <StateLine :text="said" :tone="saidTone" />
      </section>
    </div>

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
    <PeoplePickerDialog :open="picker.open" :title="picker.title" :people="people" :picked="picker.picked"
                        :scope-mode="false" @done="onPicked" @close="picker = { ...picker, open: false }" />
  </div>
</template>

<style scoped>
.outsource {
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
  gap: 20px;
}

.page-title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
}

.gap {
  flex: 1;
}

.body {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 16px;
}

.folders {
  flex: 2;
  min-width: 320px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
}

.files {
  flex: 3;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
}

.search {
  max-width: 320px;
}

.keys {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
}

.where {
  color: var(--text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.table {
  flex: 1;
  min-height: 0;
}

.result-line {
  color: var(--text-secondary);
  min-height: 1.5em;
}
</style>
