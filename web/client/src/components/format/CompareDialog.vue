<!-- 原件与产物对照（2026-10-27 网页版第 5 期），照电脑版 ui/widgets/compare_dialog.py：左边原件、右边产物，两边各自翻（不联动）。
     几份时那一边上面一个下拉挑看哪一份。PDF / 图片用预览窗（DocViewer，按来源打开），Excel / CSV 一张只读表（产物带合并格），
     Word / txt / 临时信息是只读文字，别的照服务端那一句说为什么摆不出来。读法是 bll/formats/compare_view（电脑版同一份）。
     2026-11-05 网页版对齐：表只摆了前几行时表下面写「前 N 行 / 共 M 行」（服务端照 `compare_view.cut_note` 交，电脑版同一句）；
     两边中间那一条按住左右拖，两边一宽一窄（同电脑版 QSplitter）。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, errorText } from '../../api'
import type { PreviewTarget } from '../../types'
import DocViewer from '../DocViewer.vue'

interface Side { src: string; name: string }
interface Loaded {
  kind: string
  name: string
  grid?: string[][]
  spans?: number[][]
  rows?: number
  cols?: number
  text?: string
  why?: string
  /** 表只摆了前几行时那一句（数据） */
  note?: string
}

const props = defineProps<{
  open: boolean
  title: string
  originals: Side[]
  products: Side[]
  notes: string
  names: { original: string; product: string; notes: string }
}>()
const emit = defineEmits<{ (e: 'close'): void }>()

const leftPick = ref('')
const rightPick = ref('')
const left = ref<Loaded | null>(null)
const right = ref<Loaded | null>(null)

const leftChoices = computed(() => [
  ...props.originals.map((s) => ({ value: s.src, label: s.name })),
  ...(props.notes ? [{ value: '__notes__', label: props.names.notes }] : []),
])

watch(() => props.open, (open) => {
  if (!open) return
  leftPick.value = props.originals[props.originals.length - 1]?.src || (props.notes ? '__notes__' : '')
  rightPick.value = props.products[0]?.src || ''
}, { immediate: true })

async function load(src: string, merges: boolean): Promise<Loaded | null> {
  if (!src) return null
  if (src === '__notes__') return { kind: 'text', name: props.names.notes, text: props.notes }
  try {
    return await api<Loaded>(`format/compare/side?src=${encodeURIComponent(src)}&merges=${merges ? 'true' : 'false'}`)
  } catch (err) {
    return { kind: 'none', name: '', why: errorText(err) }
  }
}

watch(leftPick, async (src) => { left.value = await load(src, false) })
watch(rightPick, async (src) => { right.value = await load(src, true) })

function target(side: Loaded | null, src: string): PreviewTarget {
  return { id: 0, file_name: side?.name || '', preview: side?.kind || 'download' }
}

function hidden(side: Loaded, r: number, c: number): boolean {
  return (side.spans || []).some(([r0, c0, rs, cs]) => r >= r0 && r < r0 + rs && c >= c0 && c < c0 + cs && !(r === r0 && c === c0))
}

function span(side: Loaded, r: number, c: number): { rowspan: number; colspan: number } {
  const hit = (side.spans || []).find(([r0, c0]) => r0 === r && c0 === c)
  return hit ? { rowspan: hit[2], colspan: hit[3] } : { rowspan: 1, colspan: 1 }
}

// ---- 中间那一条：按住左右拖（左边占多少，百分比；每一边至少留两成） ----

const panes = ref<HTMLElement | null>(null)
const leftShare = ref(50)
let splitDrag: { x: number; share: number; width: number } | null = null

watch(() => props.open, (open) => { if (open) leftShare.value = 50 })

function onSplitDown(ev: PointerEvent) {
  const box = panes.value
  if (!box) return
  splitDrag = { x: ev.clientX, share: leftShare.value, width: Math.max(1, box.clientWidth) }
  ;(ev.currentTarget as HTMLElement).setPointerCapture(ev.pointerId)
}

function onSplitMove(ev: PointerEvent) {
  if (!splitDrag) return
  const next = splitDrag.share + ((ev.clientX - splitDrag.x) / splitDrag.width) * 100
  leftShare.value = Math.round(Math.max(20, Math.min(80, next)) * 10) / 10
}

function onSplitUp() {
  splitDrag = null
}
</script>

<template>
  <a-modal :open="open" :title="title" width="96vw" :footer="null" centered destroy-on-close @cancel="emit('close')">
    <div ref="panes" class="panes">
      <template v-for="(side, k) in [left, right]" :key="k">
        <div v-if="k === 1" class="split-bar" role="separator" aria-orientation="vertical" @pointerdown="onSplitDown"
             @pointermove="onSplitMove" @pointerup="onSplitUp" @pointercancel="onSplitUp" />
        <section class="pane" :style="k === 0 ? { flex: `0 0 ${leftShare}%` } : { flex: '1 1 0' }">
          <div class="pane-head">
            <span class="name">{{ k === 0 ? names.original : names.product }}</span>
            <a-select v-if="(k === 0 ? leftChoices.length : products.length) > 1" size="small" class="pick"
                      :value="k === 0 ? leftPick : rightPick"
                      :options="k === 0 ? leftChoices : products.map((s) => ({ value: s.src, label: s.name }))"
                      @change="(v: string) => (k === 0 ? (leftPick = v) : (rightPick = v))" />
            <span v-else class="file" data-kind="data">{{ side?.name }}</span>
          </div>
          <div class="pane-body">
            <DocViewer v-if="side && (side.kind === 'pdf' || side.kind === 'image')"
                       :file="target(side, k === 0 ? leftPick : rightPick)" :src="k === 0 ? leftPick : rightPick" />
            <div v-else-if="side && side.kind === 'table'" class="table-wrap">
              <table>
                <tbody>
                  <tr v-for="(row, r) in side.grid" :key="r">
                    <template v-for="(cell, c) in row" :key="c">
                      <td v-if="!hidden(side, r, c)" :rowspan="span(side, r, c).rowspan"
                          :colspan="span(side, r, c).colspan" data-kind="data">{{ cell }}</td>
                    </template>
                  </tr>
                </tbody>
              </table>
            </div>
            <pre v-else-if="side && side.kind === 'text'" class="text" data-kind="data">{{ side.text }}</pre>
            <div v-else-if="side" class="why" role="status">{{ side.why }}</div>
          </div>
          <div v-if="side && side.kind === 'table' && side.note" class="note" data-kind="data">{{ side.note }}</div>
        </section>
      </template>
    </div>
  </a-modal>
</template>

<style scoped>
.panes {
  display: flex;
  gap: 4px;
  height: 80vh;
}

.pane {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.split-bar {
  flex: 0 0 8px;
  cursor: col-resize;
  border-radius: 4px;
}

.split-bar:hover {
  background: var(--bg-hover);
}

.note {
  color: var(--text-secondary);
}

.pane-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
}

.pick {
  min-width: 200px;
}

.file {
  font-weight: normal;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pane-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  background: var(--bg-panel);
}

.table-wrap table {
  border-collapse: collapse;
}

.table-wrap td {
  border: 1px solid var(--border-subtle);
  padding: 2px 6px;
  white-space: nowrap;
}

.text {
  margin: 0;
  padding: 10px 14px;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: inherit;
}

.why {
  padding: 12px;
  color: var(--text-secondary);
}
</style>
