<!-- 首页会话框「有什么可以帮到你的吗？」（2026-10-27 网页版第 4 期），照电脑版 ui/widgets/prompt_box.PromptBox：
     输入框（Enter 发送、Shift+Enter 换行；拖文件 / 粘文件进来挂成附件）、右上角「展开」（去整页明言AI 接着写）、附件、发送。
     交给明言AI 的那两条路在 chat/chatState.ts（submitFromHome / expandFromHome，同电脑版 MainWindow.submit_to_ai / expand_to_ai）：
     交出去了才清框；没交出去话和附件都留着，原因经 `said` 交给首页写在下面那一行。
     资源页拖过来的库里的文件挂成附件（只挂名字），发出去时按编号交给明言AI、不再登记。 -->
<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { expandFromHome, submitFromHome } from '../chat/chatState'
import { zh } from '../locale/zh-CN'
import { can } from '../session'
import { filesIn, pickFiles } from '../uploads'
import IconButton from './IconButton.vue'
import LineIcon from './LineIcon.vue'

const emit = defineEmits<{ (e: 'said', text: string, bad: boolean): void }>()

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
    try {
      const rows = JSON.parse(data.getData(LIBRARY_MIME) || '[]')
      for (const r of Array.isArray(rows) ? rows : []) {
        const id = Number(r?.id)
        if (Number.isInteger(id) && !library.value.some((x) => x.id === id)) library.value.push({ id, name: String(r.name || '') })
      }
      emit('said', zh.result.attached(rows.length || 0), false)
    } catch {
      // 认不出就不收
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
  const got = filesIn(ev.clipboardData, { paste: true }).files
  if (!got.length) return
  ev.preventDefault()
  addFiles(got)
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
      <span class="grow" />
      <button type="button" class="send" :disabled="!canSend || busy" :aria-label="zh.name.send" :title="zh.name.send"
              @click="submit">
        <LineIcon name="send" :size="18" />
      </button>
    </div>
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
