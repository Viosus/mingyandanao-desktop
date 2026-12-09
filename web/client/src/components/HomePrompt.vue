<!-- 首页会话框「有什么可以帮到你的吗？」（2026-10-27 网页版第 4 期），照电脑版 ui/widgets/prompt_box.PromptBox：
     输入框（Enter 发送、Shift+Enter 换行；拖文件 / 粘文件进来挂成附件）、右上角「展开」（去整页明言AI 接着写）、附件、发送。
     交给明言AI 的那两条路在 chat/chatState.ts（submitFromHome / expandFromHome，同电脑版 MainWindow.submit_to_ai / expand_to_ai）：
     交出去了才清框；没交出去话和附件都留着，原因经 `said` 交给首页写在下面那一行。
     资源页拖过来的库里的文件挂成附件（只挂名字），发出去时按编号交给明言AI、不再登记。
     「收入文件夹」（2026-11-05，同电脑版 home_activity._into_folder）：只在挂着附件时露出来，岗位用不了「导入资料」或「放文件」时不摆；
     点了在键下面弹「追加进已有 / 新建文件夹」（名字与「能不能新建」由服务端交，/api/shell 的 into_folder），挑一单 / 填新建那一扇，
     定了才把本机文件交进暂存、在后台放（POST resources/into_folder，判据是整理页「放进云文件夹」那一份 bll/formats/to_folder）。
     附件放完照留在框里（人可能接着要问明言AI 这几份）；这期间那颗键灰着，同一批不放两回。结果那一句交给首页写在下面那一行。
     `attach(files, library)`（2026-11-05 网页版对齐）：首页别处拖进来、在输入框外 Ctrl+V 粘进来的文件由首页交过来挂成附件
     （同电脑版 home_activity.on_files_dropped / paste_files）；岗位用不了「放文件」（chat.files）时一概不收、回 false。 -->
<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { api, errorText } from '../api'
import { expandFromHome, submitFromHome } from '../chat/chatState'
import { askForm } from '../dialogs'
import { followJob } from '../jobs'
import { zh } from '../locale/zh-CN'
import { can, session } from '../session'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'
import type { MenuEntry } from '../types'
import { filesIn, pickFiles, uploadFiles } from '../uploads'
import { libraryFilesIn, type LibraryFile } from '../libraryClipboard'
import ContextMenu from './ContextMenu.vue'
import FolderPickerDialog, { type FolderWords } from './format/FolderPickerDialog.vue'
import IconButton from './IconButton.vue'
import LineIcon from './LineIcon.vue'

const emit = defineEmits<{
  (e: 'said', text: string, bad: boolean): void
  /** 放进了云文件夹（库里多了文件，也可能多了一单）：首页重列订单文件夹 */
  (e: 'packed'): void
}>()

const LIBRARY_MIME = 'application/x-brain-files'
const text = ref('')
const files = ref<File[]>([])
const library = ref<{ id: number; name: string }[]>([])
const focused = ref(false)
const busy = ref(false)
const input = ref<HTMLTextAreaElement | null>(null)

const canSend = computed(() => !!text.value.trim() || files.value.length > 0 || library.value.length > 0)

function autosize() {
  const el = input.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(Math.max(el.scrollHeight, 52), 160)}px`
}
watch(text, () => void nextTick(autosize))

function clear() {
  text.value = ''
  files.value = []
  library.value = []
}

function addFiles(list: File[]) {
  if (!list.length) return
  files.value = [...files.value, ...list.filter((f) => !files.value.some((x) => x.name === f.name && x.size === f.size))]
  emit('said', zh.result.attached(list.length), false)
}

/** 库里的文件（资源页拖来、复制来的 {id, name}）挂成附件：只挂名字，同一份不挂两回 */
function addLibrary(rows: LibraryFile[]) {
  for (const r of rows) if (!library.value.some((x) => x.id === r.id)) library.value.push({ id: r.id, name: r.name })
}

/** 首页别处交过来的（拖到页面上、在输入框外粘贴）：挂进会话框。岗位用不了「放文件」时不收、回 false */
function attachGiven(local: File[], lib: LibraryFile[]): boolean {
  if (!can('chat.files') || (!local.length && !lib.length)) return false
  addLibrary(lib)
  if (local.length) {
    files.value = [...files.value, ...local.filter((f) => !files.value.some((x) => x.name === f.name && x.size === f.size))]
  }
  emit('said', zh.result.attached(local.length + lib.length), false)
  return true
}

defineExpose({ attach: attachGiven })

async function submit() {
  if (!canSend.value || busy.value) return
  busy.value = true
  try {
    const why = await submitFromHome(text.value, files.value, library.value)
    if (why) emit('said', why, true)
    else {
      clear()
      emit('said', '', false)
    }
  } finally {
    busy.value = false
  }
}

async function expand() {
  if (busy.value) return
  busy.value = true
  try {
    const why = await expandFromHome(text.value, files.value, library.value)
    if (why) emit('said', why, true)
    else {
      clear()
      emit('said', '', false)
    }
  } finally {
    busy.value = false
  }
}

function onKey(ev: KeyboardEvent) {
  if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
    ev.preventDefault()
    void submit()
  }
}

async function attach() {
  addFiles(await pickFiles({ multiple: true }))
}

function onDragOver(ev: DragEvent) {
  // 岗位用不了「放文件」（chat.files，2026-11-02）：拖进来、粘进来一概不收，那颗附件键也不摆
  if (!can('chat.files')) return
  const types = Array.from(ev.dataTransfer?.types || [])
  if (!types.includes('Files') && !types.includes(LIBRARY_MIME)) return
  ev.preventDefault()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
}

function onDrop(ev: DragEvent) {
  const data = ev.dataTransfer
  if (!data || !can('chat.files')) return
  if (Array.from(data.types || []).includes(LIBRARY_MIME)) {
    ev.preventDefault()
    const rows = libraryFilesIn(data)
    if (rows.length) {
      addLibrary(rows)
      emit('said', zh.result.attached(rows.length), false)
    }
    return
  }
  const got = filesIn(data).files
  if (!got.length) return
  ev.preventDefault()
  addFiles(got)
}

function onPaste(ev: ClipboardEvent) {
  if (!can('chat.files')) return
  // 资源页「复制文件」/ Ctrl+C 复制来的库里的文件（2026-11-05）：挂成附件（只挂名字），那段名字不插进输入框
  const lib = libraryFilesIn(ev.clipboardData)
  if (lib.length) {
    ev.preventDefault()
    addLibrary(lib)
    emit('said', zh.result.attached(lib.length), false)
    return
  }
  const got = filesIn(ev.clipboardData, { paste: true }).files
  if (!got.length) return
  ev.preventDefault()
  addFiles(got)
}

// ================================================================ 收入文件夹（2026-11-05）

const into = computed(() => session.shell?.into_folder ?? null)
const canInto = computed(() => !!into.value && can('orders.import') && can('chat.files'))
const packing = ref(false)
const intoMenu = ref<{ open: boolean; x: number; y: number }>({ open: false, x: 0, y: 0 })
const picking = ref(false)

const intoItems = computed<MenuEntry[]>(() => {
  const w = into.value
  if (!w) return []
  const out: MenuEntry[] = [{ key: 'existing', label: w.existing }]
  if (w.new) out.push({ key: 'new', label: w.new })
  return out
})

function openIntoMenu(ev: MouseEvent) {
  if (packing.value) return
  const box = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  intoMenu.value = { open: true, x: box.left, y: box.bottom + 4 }
}

async function onIntoPick(key: string) {
  intoMenu.value.open = false
  if (!files.value.length && !library.value.length) {
    emit('said', into.value?.nothing || '', true)
    return
  }
  if (key === 'existing') {
    picking.value = true
    return
  }
  if (key !== 'new') return
  let data: FolderWords
  try {
    data = await api<FolderWords>('resources/into_folder?what=new')
  } catch (err) {
    emit('said', errorText(err), true)
    return
  }
  if (data.why) {
    emit('said', data.why, true)
    return
  }
  const nf = data.new
  if (!nf) {
    emit('said', data.cancelled, false)
    return
  }
  const values = await askForm({
    title: nf.title, ok: nf.ok,
    fields: nf.fields.map((f) => ({ key: f.key, label: f.label, date: f.date, check: f.check,
      options: f.key === 'customer' ? nf.customers : undefined })),
    values: Object.fromEntries(nf.fields.map((f) => [f.key, f.key === 'order_date' ? nf.today : ''])),
  })
  if (!values) {
    emit('said', data.cancelled, false)
    return
  }
  await pack({ new_order: values })
}

function onFolderPicked(got: { kind: 'picked'; id: number } | { kind: 'skip' } | null, said: string) {
  picking.value = false
  if (!got || got.kind !== 'picked') {
    if (said) emit('said', said, false)
    return
  }
  void pack({ order_id: got.id })
}

/** 定了那一单：本机文件先交进暂存，再在后台放进去。附件照留在框里 */
async function pack(target: { order_id?: number; new_order?: Record<string, string> }) {
  const local = files.value.slice()
  const lib = library.value.slice()
  if (!local.length && !lib.length) {
    emit('said', into.value?.nothing || '', true)
    return
  }
  packing.value = true
  let transfer = ''
  try {
    const staged = local.length ? await uploadFiles(local) : []
    const started = await api<{ said: string; ok?: boolean; job_id?: string }>('resources/into_folder', {
      method: 'POST', body: { tokens: staged.map((x) => x.token), library: lib, ...target },
    })
    emit('said', started.said, started.ok === false)
    if (!started.job_id) {
      packing.value = false
      return
    }
    followJob<{ said: string; ok: boolean }>(started.job_id, {
      progress: (d) => {
        if (!d.verb) return
        if (!transfer) transfer = startTransfer()
        reportTransfer(transfer, Number(d.done) || 0, Number(d.total) || 0, String(d.label || ''), String(d.verb || ''))
      },
      done: (r) => {
        if (transfer) endTransfer(transfer)
        packing.value = false
        if (!r) return
        emit('said', r.said, !r.ok)
        if (r.ok) emit('packed')
      },
      error: (message) => {
        if (transfer) endTransfer(transfer)
        packing.value = false
        emit('said', message, true)
      },
    })
  } catch (err) {
    if (transfer) endTransfer(transfer)
    packing.value = false
    emit('said', errorText(err), true)
  }
}
</script>

<template>
  <div class="prompt" :class="{ focused }" @dragover="onDragOver" @drop="onDrop">
    <div class="top">
      <textarea ref="input" v-model="text" class="input" rows="2" :placeholder="zh.ph.ask" :aria-label="zh.ph.ask"
                @keydown="onKey" @paste="onPaste" @focus="focused = true" @blur="focused = false" />
      <IconButton icon="expand" :name="zh.name.expand" @click="expand" />
    </div>
    <div v-if="files.length || library.length" class="chips">
      <span v-for="(f, i) in files" :key="`f${i}`" class="chip" data-kind="data">
        {{ f.name }}
        <IconButton icon="close" :name="zh.name.remove" :size="14" @click="files = files.filter((_x, k) => k !== i)" />
      </span>
      <span v-for="r in library" :key="`l${r.id}`" class="chip" data-kind="data">
        {{ r.name }}
        <IconButton icon="close" :name="zh.name.remove" :size="14" @click="library = library.filter((x) => x.id !== r.id)" />
      </span>
    </div>
    <div class="bottom">
      <IconButton v-if="can('chat.files')" icon="paperclip" :name="zh.name.attach" @click="attach" />
      <a-button v-if="canInto && (files.length || library.length)" size="small" class="into" :disabled="packing"
                @click="openIntoMenu">{{ into?.name }}</a-button>
      <span class="grow" />
      <button type="button" class="send" :disabled="!canSend || busy" :aria-label="zh.name.send" :title="zh.name.send"
              @click="submit">
        <LineIcon name="send" :size="18" />
      </button>
    </div>
    <ContextMenu :open="intoMenu.open" :x="intoMenu.x" :y="intoMenu.y" :items="intoItems" @pick="onIntoPick"
                 @close="intoMenu.open = false" />
    <FolderPickerDialog :open="picking" what="existing" url="resources/into_folder" :current="null"
                        @done="onFolderPicked" />
  </div>
</template>

<style scoped>
.prompt {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 10px 10px 14px;
  border: 1px solid var(--border-ctrl);
  border-radius: var(--radius-prompt);
  background: var(--bg-input);
  margin-bottom: 1.25rem;
}

.prompt.focused {
  border-color: var(--accent-primary);
}

.top {
  display: flex;
  align-items: flex-start;
  gap: 6px;
}

.input {
  flex: 1;
  min-height: 52px;
  resize: none;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--text-primary);
  font: inherit;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 0 0 0 10px;
  border-radius: var(--radius-chip);
  background: var(--bg-chip);
  color: var(--text-secondary);
}

.bottom {
  display: flex;
  align-items: center;
}

.grow {
  flex: 1;
}

.into {
  margin-left: 6px;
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

.send:disabled {
  background: var(--bg-disabled);
  color: var(--text-faint);
  cursor: default;
}
</style>
