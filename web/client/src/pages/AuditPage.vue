<!-- 「AI审单」页（2026-11-08，照电脑版 activity/audit_activity.py；判法在 bll/inbox/loose.py，字在 bll/widgets/audit_text.py）。
     用户：「AI审单没有一个单独的界面，也没有在侧边栏里显而易见……随便放进去几个文件也应该能审，所以需要单独界面」→「先审不建单」。
     - 云文件夹：资源页那一条（GET resources/orders，卡片右上角挂角标、inbox_counts 各组几单）；点一组只列那一组，双击进那一单。
     - 审几个文件：拖进来 / 选文件 → 暂存 → POST audit/loose（登记成散件、不建单、交后台读）→ GET audit/loose 只读的审单详情；
       在读时隔几秒问一次 audit/loose/state，版本变了再取；「放进云文件夹」追加进已有（挑一单）或新建（客户照读出来的预填）。
       这一组文件记在本机（按人），刷新页面照旧。界面只写名字、数据、结果。
       「要审的文件」那几行能多选（2026-11-28，照资源管理器，同整理页那个框）：单击只选中、Ctrl / Shift 点加选、Ctrl+A 全选、Esc 清掉；
       Delete 与右键「拿掉」把选中的几份从这一组里拿掉、剩下的照这一组重新审（读过的不再读），右键「下载」下载选中的几份。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { api, errorText } from '../api'
import { copyText } from '../composables/copy'
import { useFileSelection } from '../composables/fileSelection'
import { askForm } from '../dialogs'
import { downloadFile } from '../files'
import { waitJob } from '../inbox/run'
import { zh } from '../locale/zh-CN'
import { go } from '../router'
import { can, session } from '../session'
import type { CardJson, MenuEntry } from '../types'
import { libraryFilesIn } from '../libraryClipboard'
import { filesIn, pickFiles, uploadFiles } from '../uploads'
import CardGrid from '../components/CardGrid.vue'
import ContextMenu from '../components/ContextMenu.vue'
import FolderPickerDialog, { type FolderWords } from '../components/format/FolderPickerDialog.vue'

interface GroupCount { key: string; label: string; level: string; count: number }
interface Listing {
  cards: CardJson[]
  chip_colors: Record<string, [string, string, number]>
  inbox_counts?: GroupCount[]
  inbox_version?: number
  inbox_busy?: boolean
  empty_text?: string
}
interface LooseFile { id: number; name: string; state: string; elsewhere: number[] }
interface LoosePiece { cells: string[]; file_id: number | null }
interface LooseItem {
  key: string; label: string; value: string; where: string; tooltip: string; file_id: number | null; name: string
  important_missing?: boolean; pieces?: LoosePiece[]
}
interface LooseRow { cells: string[]; tooltip?: string; span?: boolean; file_id?: number | null }
interface LooseGroup { title: string; key: string; open: boolean; kind: string; lead?: string; items?: LooseItem[]; rows?: LooseRow[]; subs?: LooseGroup[] }
interface LoosePayload { summary: string; columns: string[]; groups: LooseGroup[] }
interface LooseState { audit_key: string; reading: boolean; queued: boolean; said: string; left: number; busy: boolean; version: number }
interface LooseLook {
  audit_key: string; files: LooseFile[]; dropped_said: string; inbox: LoosePayload | null; chip: string; level: string
  corner: string; followup: string; prefill: Record<string, string>; state: LooseState
}

const tab = ref<'folders' | 'files'>(can('audit.files') && !can('orders.inbox') ? 'files' : 'folders')
const note = ref('')
const listing = ref<Listing | null>(null)
const group = ref('')
const look = ref<LooseLook | null>(null)
const ids = ref<number[]>([])
const busy = ref(false)
const dragging = ref(false)
const picking = ref(false)
const folded = reactive<Record<string, boolean>>({})
/** 「要审的文件」那几行的多选（2026-11-28 用户「所有文件列表都需要可以多选」，照资源管理器）；键是文件编号 */
const AUDIT_BOX = 'files'
const fileSel = useFileSelection(() => ({ [AUDIT_BOX]: (look.value?.files ?? []).map((f) => String(f.id)) }))
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
let timer: number | undefined
let lastVersion = -1
let looseSeq = 0

const storeKey = computed(() => `brain-web.audit.${session.me?.company ?? ''}.${session.me?.username ?? ''}`)
const counts = computed<GroupCount[]>(() => listing.value?.inbox_counts ?? [])
const total = computed(() => counts.value.reduce((n, g) => n + g.count, 0))
const reading = computed(() => !!look.value && (look.value.state.reading || look.value.state.queued))

function say(text: string) {
  note.value = text
}

function remember() {
  try {
    localStorage.setItem(storeKey.value, JSON.stringify({ ids: ids.value }))
  } catch { /* 本机记不下也照常用 */ }
}

function restore() {
  try {
    const got = JSON.parse(localStorage.getItem(storeKey.value) || '{}')
    if (Array.isArray(got.ids)) ids.value = got.ids.filter((x: unknown) => Number.isInteger(x))
  } catch { ids.value = [] }
}

// ---------------------------------------------------------------- 云文件夹

async function loadFolders() {
  try {
    const q = group.value ? `?inbox=${encodeURIComponent(group.value)}` : ''
    listing.value = await api<Listing>(`resources/orders${q}`)
  } catch (err) {
    say(errorText(err))
  }
}

function pickGroup(key: string) {
  group.value = key
  void loadFolders()
}

function openFolder(card: CardJson) {
  const id = Number(card.key)
  if (Number.isInteger(id)) go('orders', { order_id: id })
}

// ---------------------------------------------------------------- 审几个文件

async function loadLoose() {
  const seq = ++looseSeq
  if (!ids.value.length) {
    look.value = null
    return
  }
  try {
    const got = await api<LooseLook>(`audit/loose?ids=${ids.value.join(',')}`)
    if (seq !== looseSeq) return                 // 期间又放了文件 / 清空了：晚到的这一份作废
    look.value = got
    ids.value = look.value.files.map((f) => f.id)
    lastVersion = look.value.state.version
    remember()
    if (look.value.dropped_said) say(look.value.dropped_said)
  } catch (err) {
    if (seq === looseSeq) say(errorText(err))
  }
}

async function addFiles(files: File[], library: number[] = []) {
  if ((!files.length && !library.length) || busy.value) return
  busy.value = true
  try {
    const staged = files.length ? await uploadFiles(files) : []
    const more = library.filter((i) => !ids.value.includes(i))
    const started = await api<{ job_id: string }>('audit/loose', {
      method: 'POST', body: { tokens: staged.map((s) => s.token), library: [...ids.value, ...more] },
    })
    const got = await waitJob<{ file_ids: number[]; said: string }>(started.job_id)
    ids.value = got.file_ids
    if (got.said) say(got.said)
    await loadLoose()
  } catch (err) {
    say(errorText(err))
  } finally {
    busy.value = false
  }
}

async function onPick() {
  void addFiles(await pickFiles({ multiple: true }))
}

function onDrop(ev: DragEvent) {
  dragging.value = false
  void addFiles(filesIn(ev.dataTransfer).files)
}

/** Ctrl+V（2026-11-24 用户「在所有可以放文件的框里加上黏贴功能」，同电脑版 AuditActivity.paste_files）：资源页复制的库里的文件
 *  按编号放进来（不再上传一遍），从资源管理器复制的文件与截图照拖进来那样传。焦点在输入框里不抢。 */
function onPaste(ev: ClipboardEvent) {
  if (tab.value !== 'files' || !can('audit.files')) return
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  const lib = libraryFilesIn(ev.clipboardData)
  if (lib.length) {
    ev.preventDefault()
    void addFiles([], lib.map((r) => r.id))
    return
  }
  const { files } = filesIn(ev.clipboardData, { paste: true })
  if (!files.length) return
  ev.preventDefault()
  void addFiles(files)
}

async function readAgain(includeOld: boolean) {
  if (!ids.value.length) return
  try {
    await api('audit/loose/read', { method: 'POST', body: { ids: ids.value, include_old: includeOld } })
    await loadLoose()
  } catch (err) {
    say(errorText(err))
  }
}

async function stopReading() {
  if (!look.value) return
  try {
    await api('audit/loose/stop', { method: 'POST', body: { key: look.value.audit_key } })
    await loadLoose()
  } catch (err) {
    say(errorText(err))
  }
}

async function copyFollowup() {
  if (look.value?.followup) say(await copyText(look.value.followup, zh.name.copyFollowup))
}

function clearFiles() {
  const key = look.value?.audit_key
  if (key && reading.value) void api('audit/loose/stop', { method: 'POST', body: { key } }).catch(() => undefined)
  looseSeq++
  ids.value = []
  look.value = null
  remember()
  say('')
}

/** 拿掉这一组里的几份（右键「拿掉」、Delete）：剩下的按这一组重新审（读过的不再读，同电脑版从头再审）；几份一起拿只问一次 */
async function removeFiles(gone: number[]) {
  if (busy.value) return
  const drop = new Set(gone)
  const keep = ids.value.filter((i) => !drop.has(i))
  if (keep.length === ids.value.length) return
  if (!keep.length) {
    clearFiles()
    return
  }
  const unread = (look.value?.files ?? []).some((f) => keep.includes(f.id) && f.state === 'unread')
  const wasReading = reading.value
  looseSeq++
  ids.value = keep
  remember()
  if (wasReading || unread) {
    try {
      await api('audit/loose/read', { method: 'POST', body: { ids: keep, include_old: false } })
    } catch (err) {
      say(errorText(err))
    }
  }
  await loadLoose()
}

/** 那一行的右键：点在没选中的那一行上先只选它，菜单打在选中的那几行上（下载 / 拿掉） */
function fileMenu(ev: MouseEvent, f: LooseFile) {
  fileSel.ensure(AUDIT_BOX, String(f.id))
  const keys = fileSel.picks(AUDIT_BOX)
  const rows = (look.value?.files ?? []).filter((x) => keys.includes(String(x.id)))
  const n = rows.length
  menu.value = {
    open: true, x: ev.clientX, y: ev.clientY,
    items: [
      { key: 'download', label: n > 1 ? zh.name.downloadN(n) : zh.name.download },
      { key: 'sep', label: '', divider: true },
      { key: 'remove', label: n > 1 ? zh.name.takeOutN(n) : zh.name.takeOut, disabled: busy.value },
    ],
    on: (key) => {
      if (key === 'download') void downloadRows(rows)
      else if (key === 'remove') void removeFiles(rows.map((x) => x.id))
    },
  }
}

/** 几份一份一份下载；一份没下成就说原因、接着下别的 */
async function downloadRows(rows: LooseFile[]) {
  for (const f of rows) {
    try {
      await downloadFile(f.id, f.name)
    } catch (err) {
      say(errorText(err))
    }
  }
}

function openSource(fileId: number | null | undefined) {
  if (!fileId) return
  const name = look.value?.files.find((f) => f.id === fileId)?.name || ''
  void downloadFile(fileId, name)
}

async function intoNew() {
  let data: FolderWords
  try {
    data = await api<FolderWords>('resources/into_folder?what=new')
  } catch (err) {
    say(errorText(err))
    return
  }
  if (data.why || !data.new) {
    say(data.why || data.cancelled)
    return
  }
  const nf = data.new
  const prefill = look.value?.prefill ?? {}
  const values = await askForm({
    title: nf.title, ok: nf.ok,
    fields: nf.fields.map((f) => ({ key: f.key, label: f.label, date: f.date, check: f.check,
      options: f.key === 'customer' ? nf.customers : undefined })),
    values: Object.fromEntries(nf.fields.map((f) => [f.key, f.key === 'order_date' ? (prefill.order_date || nf.today)
      : (prefill[f.key] || '')])),
  })
  if (!values) {
    say(data.cancelled)
    return
  }
  await putInto({ new_order: values })
}

function onFolderPicked(got: { kind: 'picked'; id: number } | { kind: 'skip' } | null, said: string) {
  picking.value = false
  if (!got || got.kind !== 'picked') {
    if (said) say(said)
    return
  }
  void putInto({ order_id: got.id })
}

async function putInto(target: { order_id?: number; new_order?: Record<string, string> }) {
  busy.value = true
  try {
    const started = await api<{ job_id: string }>('audit/loose/put', { method: 'POST', body: { ids: ids.value, ...target } })
    const done = await waitJob<{ said: string; ok: boolean; order: { order_id: number } | null }>(started.job_id)
    say(done.said)
    if (done.ok && done.order) {
      clearFiles()                                   // 顺手停掉后台那一组（已经放进那一单，那一单照常核对）
      say(done.said)
      lastOrder.value = done.order.order_id
    }
  } catch (err) {
    say(errorText(err))
  } finally {
    busy.value = false
  }
}

const lastOrder = ref<number | null>(null)

function isOpen(g: LooseGroup): boolean {
  return folded[g.key] === undefined ? g.open : !folded[g.key]
}

// ---------------------------------------------------------------- 隔几秒问一次

async function tick() {
  if (tab.value === 'files' && look.value && reading.value) {
    try {
      const st = await api<LooseState>(`audit/loose/state?key=${encodeURIComponent(look.value.audit_key)}`)
      if (st.version !== lastVersion) await loadLoose()
      else if (look.value) look.value.state = st
    } catch { /* 问不到下一次再问 */ }
  } else if (tab.value === 'folders' && listing.value?.inbox_busy) {
    try {
      const v = await api<{ version: number; busy: boolean }>('inbox-version')
      if (v.version !== listing.value?.inbox_version || !v.busy) await loadFolders()
    } catch { /* 问不到下一次再问 */ }
  }
}

onMounted(() => {
  restore()
  if (can('orders.inbox')) void loadFolders()
  if (ids.value.length) void loadLoose()
  timer = window.setInterval(() => { void tick() }, 3000)
  window.addEventListener('paste', onPaste)
})

onBeforeUnmount(() => {
  if (timer !== undefined) window.clearInterval(timer)
  window.removeEventListener('paste', onPaste)
})
</script>

<template>
  <div class="audit-page">
    <div class="head">
      <h1 class="page-title" data-kind="data">{{ zh.name.auditTitle }}</h1>
      <span class="grow" />
      <div class="segments" role="tablist">
        <button v-if="can('orders.inbox')" type="button" :class="{ on: tab === 'folders' }" role="tab"
                @click="tab = 'folders'">{{ zh.name.auditFolders }}</button>
        <button v-if="can('audit.files')" type="button" :class="{ on: tab === 'files' }" role="tab" data-tour="files"
                @click="tab = 'files'">{{ zh.name.auditFiles }}</button>
      </div>
    </div>
    <div v-if="note" class="note" data-kind="data">{{ note }}</div>

    <section v-if="tab === 'folders' && can('orders.inbox')" class="folders" data-tour="groups">
      <div class="groups">
        <a-button size="small" :type="group === '' ? 'primary' : 'default'" @click="pickGroup('')">
          {{ zh.name.auditAll }}（{{ total }}）</a-button>
        <a-button v-for="g in counts" :key="g.key" size="small" :type="group === g.key ? 'primary' : 'default'"
                  @click="pickGroup(g.key)">{{ g.label }}（{{ g.count }}）</a-button>
      </div>
      <CardGrid v-if="listing" :items="listing.cards" :selected="[]" :chip-colors="listing.chip_colors" kind="folder"
                :empty-text="listing.empty_text ?? ''" @open="openFolder" />
    </section>

    <section v-if="tab === 'files' && can('audit.files')" class="files">
      <div class="drop" :class="{ on: dragging }" @dragover.prevent="dragging = true"
           @dragleave="dragging = false" @drop.prevent="onDrop" @click.self="fileSel.clear(AUDIT_BOX)">
        <div class="drop-title" data-kind="data" @click="fileSel.clear(AUDIT_BOX)">{{ zh.name.auditBox }}</div>
        <ul v-if="look?.files.length" class="file-list" tabindex="0" role="listbox" aria-multiselectable="true"
            :aria-label="zh.name.auditBox" @click.self="fileSel.clear(AUDIT_BOX)"
            @keydown="(ev: KeyboardEvent) => fileSel.onKey(ev, AUDIT_BOX, (keys) => void removeFiles(keys.map(Number)))">
          <li v-for="f in look?.files ?? []" :key="f.id" class="file" role="option" data-kind="data"
              :aria-selected="fileSel.isPicked(AUDIT_BOX, String(f.id))" :class="{ on: fileSel.isPicked(AUDIT_BOX, String(f.id)) }"
              @click="(ev: MouseEvent) => fileSel.click(AUDIT_BOX, String(f.id), ev)"
              @contextmenu.prevent.stop="(ev: MouseEvent) => fileMenu(ev, f)">{{ f.name }}</li>
        </ul>
      </div>
      <div class="actions">
        <a-button size="small" :disabled="busy" @click="onPick">{{ zh.name.auditPick }}</a-button>
        <a-dropdown v-if="can('orders.import')" :disabled="busy || !ids.length" :trigger="['click']">
          <a-button size="small">{{ zh.name.auditInto }}</a-button>
          <template #overlay>
            <a-menu>
              <a-menu-item key="existing" @click="picking = true">{{ zh.name.auditIntoExisting }}</a-menu-item>
              <a-menu-item v-if="can('orders.new')" key="new" @click="intoNew">{{ zh.name.auditIntoNew }}</a-menu-item>
            </a-menu>
          </template>
        </a-dropdown>
        <a-button v-if="lastOrder" size="small" @click="go('orders', { order_id: lastOrder })">{{ zh.name.auditOpenFolder }}</a-button>
        <a-button v-if="look" size="small" :disabled="!look.followup" @click="copyFollowup">{{ zh.name.copyFollowup }}</a-button>
        <a-button v-if="look" size="small" :disabled="busy" @click="readAgain(true)">{{ zh.name.aiReadAgain }}</a-button>
        <a-button v-if="look" size="small" :disabled="busy" @click="readAgain(false)">{{ zh.name.recheck }}</a-button>
        <a-button v-if="look && reading" size="small" @click="stopReading">{{ zh.name.stop }}</a-button>
        <a-button size="small" :disabled="busy || !ids.length" @click="clearFiles">{{ zh.name.auditClear }}</a-button>
      </div>
      <div v-if="look?.inbox" class="result">
        <div class="summary" data-kind="data">
          <span v-if="look.corner" class="corner" data-kind="data">{{ look.corner }}</span>{{ look.inbox.summary }}
        </div>
        <table class="tree">
          <thead><tr><th v-for="c in look.inbox.columns" :key="c">{{ c }}</th></tr></thead>
          <tbody v-for="g in look.inbox.groups" :key="g.key">
            <tr class="group-row">
              <td :colspan="look.inbox.columns.length">
                <button type="button" class="group-head" @click="folded[g.key] = isOpen(g)">{{ g.title }}</button>
              </td>
            </tr>
            <template v-if="isOpen(g)">
              <tr v-if="g.lead" data-kind="data">
                <td :colspan="look.inbox.columns.length" class="lead">{{ g.lead }}</td>
              </tr>
              <template v-for="it in g.items ?? []" :key="it.key">
                <tr :title="it.tooltip" data-kind="data" @dblclick="openSource(it.file_id)">
                  <td :class="{ important: it.important_missing }">{{ it.label }}</td>
                  <td :class="{ important: it.important_missing }">{{ it.value }}</td><td>{{ it.where }}</td>
                </tr>
                <tr v-for="(pc, k) in it.pieces ?? []" :key="`${it.key}-p${k}`" class="piece" data-kind="data"
                    @dblclick="openSource(pc.file_id)">
                  <td v-for="(c, j) in pc.cells" :key="j">{{ c }}</td>
                </tr>
              </template>
              <tr v-for="(r, i) in g.rows ?? []" :key="`r${i}`" :title="r.tooltip" data-kind="data"
                  @dblclick="openSource(r.file_id)">
                <td v-if="r.span" :colspan="look.inbox.columns.length">{{ r.cells[0] }}</td>
                <template v-else><td v-for="(c, j) in r.cells" :key="j">{{ c }}</td></template>
              </tr>
              <template v-for="s in g.subs ?? []" :key="s.key">
                <tr class="sub-row"><td :colspan="look.inbox.columns.length">{{ s.title }}</td></tr>
                <tr v-for="(r, i) in s.rows ?? []" :key="`${s.key}${i}`" :title="r.tooltip" data-kind="data">
                  <td v-for="(c, j) in r.cells" :key="j">{{ c }}</td>
                </tr>
              </template>
            </template>
          </tbody>
        </table>
      </div>
    </section>
    <FolderPickerDialog :open="picking" what="existing" url="resources/into_folder" :current="null" @done="onFolderPicked" />
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items"
                 @pick="(k: string) => { menu.open = false; menu.on(k) }" @close="menu.open = false" />
  </div>
</template>

<style scoped>
.audit-page {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 20px 24px;
  min-height: 100%;
  box-sizing: border-box;
}

.head {
  display: flex;
  align-items: center;
  gap: 12px;
}

.grow {
  flex: 1;
}

.segments {
  display: flex;
  gap: 2px;
  padding: 3px;
  border-radius: 8px;
  background: var(--bg-hover);
}

.segments button {
  border: none;
  background: transparent;
  padding: 4px 14px;
  border-radius: 6px;
  color: var(--text-secondary);
  cursor: pointer;
}

.segments button.on {
  background: var(--bg-card);
  color: var(--text-primary);
  font-weight: 600;
}

.note {
  color: var(--text-secondary);
}

.groups,
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.folders,
.files {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.drop {
  border: 1px dashed var(--border-ctrl);
  border-radius: var(--radius-card);
  padding: 12px 14px;
  min-height: 72px;
  background: var(--bg-card);
}

.drop.on {
  border: 2px dashed var(--accent-primary);
  background: var(--bg-active);
}

.drop-title {
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 6px;
}

.file-list {
  list-style: none;
  margin: 0;
  padding: 0;
  user-select: none;
  outline: none;
}

.file-list:focus-visible {
  outline: 1px solid var(--accent-primary);
  outline-offset: -1px;
}

.file {
  color: var(--text-secondary);
  font-size: 0.875rem;
  padding: 2px 4px;
  border-radius: var(--radius-chip);
  cursor: pointer;
}

/* 选中的那几行（2026-11-28 多选）：同整理页、核对页框里选中的颜色 */
.file.on {
  background: var(--table-sel);
}

.summary {
  color: var(--text-primary);
  margin-bottom: 6px;
}

.corner {
  display: inline-block;
  margin-right: 8px;
  padding: 0 8px;
  border-radius: 999px;
  box-shadow: inset 0 0 0 1px var(--border-ctrl);
  font-size: 0.75rem;
  font-weight: 600;
}

.tree {
  width: 100%;
  border-collapse: collapse;
}

.tree th,
.tree td {
  text-align: left;
  padding: 4px 8px;
  border-bottom: 1px solid var(--border-card);
  vertical-align: top;
}

.group-head {
  border: none;
  background: transparent;
  font-weight: 700;
  color: var(--text-primary);
  cursor: pointer;
  padding: 0;
}

.sub-row td {
  color: var(--text-secondary);
  font-weight: 600;
}

.lead {
  color: var(--text-secondary);
}

.piece td {
  color: var(--text-secondary);
  font-size: 0.8125rem;
  padding-left: 20px;
}

.important {
  color: var(--state-error);
}
</style>
