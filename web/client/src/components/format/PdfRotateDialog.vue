<!-- 转换之前先看一眼 PDF 正不正，人确认方向再转（2026-10-27 网页版第 5 期），照电脑版 ui/widgets/pdf_rotate_dialog.py：
     左边一列这一趟要转的那几页的缩略图（选了页的只摆那几页），点一页右边换成那一页的大图；「这一页…」三颗只转选中那一页，
     「全部…」四颗管全部页（只有一页时不摆）；转过的页缩略图换方向、描一道主色的框，页码下面写转了多少；
     有文字的页服务端先按字的方向替人摆好了（suggested，人动过的不覆盖）。转只在视图上转，原件一个字节不动；
     点「按这个方向转」把每一页的角度交回去（{页序号（原件里从 0 数）: 顺时针度数}，0 度的不列）。字全是服务端照电脑版给的。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'

export interface RotateAsk {
  src: string
  name: string
  pages: number[]
  total: number
  suggested: Record<string, number>
}

export interface RotateWords {
  title: string
  ok: string
  cancel: string
  one: { key: string; label: string; deg: number | null }[]
  all: { key: string; label: string; deg: number | null }[]
  title_many: string
  question: string
  page: string
  turns: Record<string, string>
  note_none: string
  note_turn: string
  note_count: string
  note_suggested: string
  no_render: string
}

const props = defineProps<{ open: boolean; ask: RotateAsk | null; index: number; count: number; words: RotateWords | null }>()
const emit = defineEmits<{ (e: 'done', turns: Record<string, number> | null): void }>()

const turns = ref<Record<number, number>>({})
const touched = ref<Set<number>>(new Set())
const current = ref(0)
/** 渲不出来的那几页（大预览那一格换成一句话） */
const broken = ref<Set<number>>(new Set())

const pages = computed(() => props.ask?.pages ?? [])

watch(() => [props.open, props.ask?.src], () => {
  if (!props.open || !props.ask) return
  const next: Record<number, number> = {}
  for (const [k, v] of Object.entries(props.ask.suggested || {})) next[Number(k)] = ((Number(v) % 360) + 360) % 360
  turns.value = next
  touched.value = new Set()
  broken.value = new Set()
  current.value = pages.value[0] ?? 0
}, { immediate: true })

function fill(t: string, vals: Record<string, string | number>): string {
  let out = t || ''
  for (const [k, v] of Object.entries(vals)) out = out.split(`{${k}}`).join(String(v))
  return out
}

const title = computed(() => {
  const w = props.words
  if (!w) return ''
  return props.count > 1 ? fill(w.title_many, { index: props.index, total: props.count }) : w.title
})

function turnText(deg: number): string {
  return props.words?.turns[String(((deg % 360) + 360) % 360)] || ''
}

function pageLabel(i: number): string {
  const w = props.words
  if (!w) return ''
  const t = turnText(turns.value[i] || 0)
  return fill(w.page, { n: i + 1 }) + (t ? `\n${t}` : '')
}

function add(deg: number | null, all: boolean) {
  const next = { ...turns.value }
  const targets = all ? pages.value : [current.value]
  for (const i of targets) {
    next[i] = deg === null ? 0 : (((next[i] || 0) + deg) % 360 + 360) % 360
    touched.value.add(i)
  }
  turns.value = next
}

const turned = computed(() => pages.value.filter((i) => turns.value[i]).length)

const note = computed(() => {
  const w = props.words
  if (!w) return ''
  const t = turnText(turns.value[current.value] || 0)
  const bits = [t ? fill(w.note_turn, { turn: t }) : w.note_none]
  if (turned.value) bits.push(fill(w.note_count, { n: turned.value }))
  const sug = Object.keys(props.ask?.suggested || {}).map(Number).filter((i) => !touched.value.has(i))
  if (sug.length) bits.push(fill(w.note_suggested, { pages: sug.sort((a, b) => a - b).map((i) => i + 1).join('、') }))
  return bits.join('　')
})

function thumb(i: number, px: number): string {
  return `api/format/page?src=${encodeURIComponent(props.ask?.src || '')}&n=${i}&px=${px}`
}

function ok() {
  const out: Record<string, number> = {}
  for (const i of pages.value) if (turns.value[i]) out[String(i)] = turns.value[i]
  emit('done', out)
}
</script>

<template>
  <a-modal :open="open" :title="title" :footer="null" centered :width="'min(1100px, 94vw)'" destroy-on-close
           @cancel="emit('done', null)">
    <div class="question" data-kind="data">{{ words ? fill(words.question, { name: ask?.name || '' }) : '' }}</div>
    <div class="body">
      <ul v-if="pages.length > 1" class="thumbs">
        <li v-for="i in pages" :key="i" :class="{ on: i === current, turned: !!turns[i] }" @click="current = i">
          <img :src="thumb(i, 200)" alt="" :style="{ transform: `rotate(${turns[i] || 0}deg)` }" loading="lazy" />
          <span class="label" data-kind="data">{{ pageLabel(i) }}</span>
        </li>
      </ul>
      <div class="view">
        <div v-if="broken.has(current)" class="no-render" role="status">{{ words?.no_render }}</div>
        <img v-else-if="ask" :src="thumb(current, 1000)" alt="" :style="{ transform: `rotate(${turns[current] || 0}deg)` }"
             @error="broken = new Set([...broken, current])" />
      </div>
    </div>
    <div class="note" data-kind="data">{{ note }}</div>
    <div class="row">
      <a-button v-for="b in words?.one ?? []" :key="b.key" @click="add(b.deg, false)">{{ b.label }}</a-button>
    </div>
    <div v-if="pages.length > 1" class="row">
      <a-button v-for="b in words?.all ?? []" :key="b.key" @click="add(b.deg, true)">{{ b.label }}</a-button>
    </div>
    <div class="keys">
      <a-button type="primary" @click="ok">{{ words?.ok }}</a-button>
      <a-button @click="emit('done', null)">{{ words?.cancel }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.question {
  margin-bottom: 8px;
}

.body {
  display: flex;
  gap: 12px;
  height: min(62vh, 640px);
}

.thumbs {
  list-style: none;
  margin: 0;
  padding: 0 4px 0 0;
  width: 150px;
  flex: none;
  overflow-y: auto;
}

.thumbs li {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 6px;
  margin-bottom: 6px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
  cursor: pointer;
}

.thumbs li.on {
  background: var(--table-sel);
}

.thumbs li.turned {
  border: 2px solid var(--accent-primary);
}

.thumbs img {
  max-width: 120px;
  max-height: 120px;
}

.label {
  white-space: pre-line;
  text-align: center;
  font-size: 0.875rem;
  color: var(--text-secondary);
}

.view {
  position: relative;
  flex: 1;
  display: grid;
  place-items: center;
  overflow: hidden;
  background: var(--bg-panel);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
}

.no-render {
  color: var(--text-secondary);
}

.view img {
  position: absolute;
  inset: 8px;
  width: calc(100% - 16px);
  height: calc(100% - 16px);
  object-fit: contain;
  transition: transform 0.15s;
}

.note {
  margin: 8px 0;
  color: var(--text-secondary);
}

.row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
