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
import DetailsTable from '../components/DetailsTable.vue'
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
                      :selected="currentId === null ? [] : [currentId]"
                      @pick="(id: number) => loadFolder(id)" @open="(id: number) => loadFolder(id)" />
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
                      @open="(id: number) => { fileSel.ensure(id); openPicker() }" @clear="fileSel.clear()" />
        <div class="result-line" role="status" data-kind="data">{{ fileNote }}</div>
        <StateLine :text="said" :tone="saidTone" />
      </section>
    </div>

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
