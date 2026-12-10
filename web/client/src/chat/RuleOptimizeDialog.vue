<!-- 「优化转换规则」那一扇窗（2026-11-02 网页版，明言AI 常用工具栏的第一样），照电脑版 ui/widgets/rule_optimize_dialog.py：
     两个文件框——「人工做的文件」（只装一份）、「输入的文件」（几份都行，底下照整理页那样一个「临时信息」小文本框）——
     与「改哪几类规则」那一排勾选（同「AI 规矩」里「版式」那一排：都适用 + 五种单据，最后一种取不掉），底下「取消」「开始优化」。
     **人工那份和输入分两个框放，程序就不用让模型猜哪份是哪份**。「开始优化」要人工那份有了、输入有文件或写了临时信息才亮
     （灰着不说为什么，铁律 12）。点框从电脑上选；拖文件进框；资源页拖来的库里的文件记编号（服务端直接记，不再登记一遍）。
     纯界面：点「开始优化」只是把这几样交出去（窗关上），开新对话、登记文件、发那句话是 chatState.startRuleOptimize 的事。
     「输入的文件」那几行能多选（2026-11-28 用户「所有文件列表都需要可以多选」，照资源管理器，同整理页那个框）：单击只选中、
     Ctrl / Shift 点加选、Ctrl+A 全选、Delete 拿掉选中的、Esc 清掉选中、右键「拿掉」打在选中的那几行上；「人工做的文件」只装一份，不多选。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, toRaw, watch } from 'vue'
import ContextMenu from '../components/ContextMenu.vue'
import IconButton from '../components/IconButton.vue'
import { useFileSelection } from '../composables/fileSelection'
import { zh } from '../locale/zh-CN'
import type { MenuEntry } from '../types'
import { filesIn, pickFiles } from '../uploads'
import type { OptimizeEntry } from './chatTypes'

const LIBRARY_MIME = 'application/x-brain-files'

const props = defineProps<{ open: boolean; layouts: { key: string; label: string }[]; picked: string }>()
const emit = defineEmits<{
  (e: 'start', v: { human: OptimizeEntry[]; inputs: OptimizeEntry[]; notes: string; layouts: string }): void
  (e: 'close'): void
}>()

const human = ref<OptimizeEntry[]>([])
const inputs = ref<OptimizeEntry[]>([])
const notes = ref('')
const anyOn = ref(false)
const chosen = ref<string[]>([])
const over = ref('')
/** 指针停在哪个框上（Ctrl+V 进那个框；不在框上进「输入的文件」） */
const hover = ref<'' | 'human' | 'inputs'>('')
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })

/** 「输入的文件」那几行在多选里的键：一份一个（放进来那一刻起的，同名的两份也分得开） */
const INPUTS = 'inputs'
const entryKeys = new WeakMap<OptimizeEntry, string>()
let nextKey = 0
function keyOf(e: OptimizeEntry): string {
  const raw = toRaw(e)
  let k = entryKeys.get(raw)
  if (!k) {
    k = `e${++nextKey}`
    entryKeys.set(raw, k)
  }
  return k
}
const fileSel = useFileSelection(() => ({ [INPUTS]: inputs.value.map(keyOf) }))

const kinds = computed(() => props.layouts.filter((l) => l.key !== 'any'))
const anyLabel = computed(() => props.layouts.find((l) => l.key === 'any')?.label ?? '')

watch(() => props.open, (open) => {
  if (!open) return
  human.value = []
  inputs.value = []
  notes.value = ''
  over.value = ''
  const want = (props.picked || 'contract').split(',').map((s) => s.trim()).filter(Boolean)
  anyOn.value = want.includes('any')
  chosen.value = anyOn.value ? kinds.value.map((k) => k.key) : want.filter((k) => kinds.value.some((x) => x.key === k))
  if (!chosen.value.length) chosen.value = [kinds.value[0]?.key ?? 'contract']
}, { immediate: true })

const canStart = computed(() => human.value.length > 0 && (inputs.value.length > 0 || notes.value.trim() !== ''))
const layoutValue = computed(() => (anyOn.value ? 'any' : chosen.value.join(',')))

function onAny(on: boolean) {
  anyOn.value = on
  chosen.value = kinds.value.map((k) => k.key)            // 勾上：五种一起勾着、灰着；取消：五种放开，缺省全勾
}

function onKinds(next: string[]) {
  if (!next.length) return                               // 最后一个取不掉：一种都不勾的规则哪儿都用不上
  chosen.value = kinds.value.map((k) => k.key).filter((k) => next.includes(k))
}

function libraryRows(data: DataTransfer | null): OptimizeEntry[] {
  if (!data || !Array.from(data.types || []).includes(LIBRARY_MIME)) return []
  try {
    const rows = JSON.parse(data.getData(LIBRARY_MIME) || '[]')
    return Array.isArray(rows) ? rows.filter((r) => Number.isInteger(Number(r?.id)))
      .map((r) => ({ id: Number(r.id), name: String(r.name || '') })) : []
  } catch {
    return []
  }
}

function put(box: 'human' | 'inputs', entries: OptimizeEntry[]) {
  if (!entries.length) return
  if (box === 'human') human.value = [entries[entries.length - 1]]
  else inputs.value = [...inputs.value, ...entries]
}

async function pick(box: 'human' | 'inputs') {
  const files = await pickFiles({ multiple: box === 'inputs' })
  put(box, files.map((f) => ({ name: f.name, file: f })))
}

function onDrop(box: 'human' | 'inputs', ev: DragEvent) {
  over.value = ''
  const lib = libraryRows(ev.dataTransfer)
  put(box, lib.length ? lib : filesIn(ev.dataTransfer).files.map((f) => ({ name: f.name, file: f })))
}

/** Ctrl+V（2026-11-24 用户「在所有可以放文件的框里加上黏贴功能」，同电脑版 RuleOptimizeDialog.paste_files）：
 *  资源页复制的库里的文件记编号，从资源管理器复制的文件与截图照拖进来那样放；在「临时信息」里打字时不抢。 */
function onPaste(ev: ClipboardEvent) {
  if (!props.open) return
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  const box = hover.value || 'inputs'
  const lib = libraryRows(ev.clipboardData)
  const entries = lib.length ? lib : filesIn(ev.clipboardData, { paste: true }).files.map((f) => ({ name: f.name, file: f }))
  if (!entries.length) return
  ev.preventDefault()
  put(box, entries)
}

watch(() => props.open, (open) => {
  if (open) window.addEventListener('paste', onPaste)
  else window.removeEventListener('paste', onPaste)
}, { immediate: true })

onBeforeUnmount(() => window.removeEventListener('paste', onPaste))

function remove(box: 'human' | 'inputs', i: number) {
  if (box === 'human') human.value = []
  else inputs.value = inputs.value.filter((_e, j) => j !== i)
}

/** 拿掉「输入的文件」里的几份（右键「拿掉」、Delete） */
function removeInputs(keys: string[]) {
  const drop = new Set(keys)
  inputs.value = inputs.value.filter((e) => !drop.has(keyOf(e)))
}

/** 点框的标题或空白处：清掉选中、从电脑上选（同原来） */
function clickBox(box: 'human' | 'inputs') {
  if (box === 'inputs') fileSel.clear(INPUTS)
  void pick(box)
}

function rowClick(box: 'human' | 'inputs', e: OptimizeEntry, ev: MouseEvent) {
  if (box === 'inputs') fileSel.click(INPUTS, keyOf(e), ev)
}

function rowKey(box: 'human' | 'inputs', ev: KeyboardEvent) {
  if (box === 'inputs') fileSel.onKey(ev, INPUTS, removeInputs)
}

/** 「输入的文件」那一行的右键：点在没选中的那一行上先只选它，「拿掉」打在选中的那几行上 */
function rowMenu(box: 'human' | 'inputs', e: OptimizeEntry, ev: MouseEvent) {
  if (box !== 'inputs') return
  ev.preventDefault()
  fileSel.ensure(INPUTS, keyOf(e))
  const keys = fileSel.picks(INPUTS)
  const n = keys.length
  menu.value = {
    open: true, x: ev.clientX, y: ev.clientY,
    items: [{ key: 'remove', label: n > 1 ? zh.name.takeOutN(n) : zh.name.takeOut }],
    on: (k) => {
      if (k === 'remove') removeInputs(keys)
    },
  }
}

function start() {
  if (!canStart.value) return
  emit('start', { human: human.value, inputs: inputs.value, notes: notes.value.trim(), layouts: layoutValue.value })
}
</script>

<template>
  <a-modal :open="open" :title="zh.name.ruleOptimize" :footer="null" centered width="640px" destroy-on-close
           @cancel="emit('close')">
    <div class="boxes">
      <section v-for="box in (['human', 'inputs'] as const)" :key="box" class="box" :class="{ over: over === box }"
               @dragover.prevent="over = box" @dragleave="over = ''" @drop.prevent="onDrop(box, $event)"
               @mouseenter="hover = box" @mouseleave="hover = ''">
        <button type="button" class="box-title" @click="clickBox(box)">
          {{ box === 'human' ? zh.name.humanFile : zh.name.inputFiles }}
        </button>
        <ul class="list" :tabindex="box === 'inputs' ? 0 : undefined" :role="box === 'inputs' ? 'listbox' : undefined"
            :aria-multiselectable="box === 'inputs' ? 'true' : undefined"
            :aria-label="box === 'inputs' ? zh.name.inputFiles : undefined"
            @click.self="clickBox(box)" @keydown="(ev: KeyboardEvent) => rowKey(box, ev)">
          <li v-for="(e, i) in (box === 'human' ? human : inputs)" :key="box === 'inputs' ? keyOf(e) : `${e.name}-${i}`"
              :role="box === 'inputs' ? 'option' : undefined"
              :aria-selected="box === 'inputs' ? fileSel.isPicked(INPUTS, keyOf(e)) : undefined"
              :class="{ on: box === 'inputs' && fileSel.isPicked(INPUTS, keyOf(e)) }"
              @click="(ev: MouseEvent) => rowClick(box, e, ev)" @contextmenu="(ev: MouseEvent) => rowMenu(box, e, ev)">
            <span class="name" data-kind="data" :title="e.name">{{ e.name }}</span>
            <IconButton icon="close" :name="zh.name.remove"
                        @click="(ev: MouseEvent) => { ev.stopPropagation(); remove(box, i) }" />
          </li>
        </ul>
        <a-textarea v-if="box === 'inputs'" v-model:value="notes" class="notes" :rows="3"
                    :placeholder="zh.name.notes" :aria-label="zh.name.notes" />
      </section>
    </div>
    <p class="caption">{{ zh.name.whichRules }}</p>
    <div class="layouts">
      <a-checkbox :checked="anyOn" @change="(e: any) => onAny(e.target.checked)">{{ anyLabel }}</a-checkbox>
      <a-checkbox-group :value="chosen" :disabled="anyOn" :options="kinds.map((k) => ({ value: k.key, label: k.label }))"
                        @change="(v: any) => onKinds(v as string[])" />
    </div>
    <div class="keys">
      <span class="gap" />
      <a-button @click="emit('close')">{{ zh.name.cancel }}</a-button>
      <a-button type="primary" :disabled="!canStart" @click="start">{{ zh.name.startOptimize }}</a-button>
    </div>
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items"
                 @pick="(k: string) => { menu.open = false; menu.on(k) }" @close="menu.open = false" />
  </a-modal>
</template>

<style scoped>
.boxes {
  display: flex;
  gap: 10px;
}

.box {
  flex: 1;
  min-height: 220px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
  border: 1px dashed var(--border-ctrl);
  border-radius: var(--radius-panel);
}

.box.over {
  border: 2px solid var(--accent-primary);
  background: var(--accent-soft);
  padding: 7px;
}

.box-title {
  border: 0;
  background: transparent;
  font: inherit;
  font-weight: 600;
  text-align: left;
  padding: 0;
  cursor: pointer;
  color: var(--text-primary);
}

.list {
  flex: 1;
  margin: 0;
  padding: 0;
  list-style: none;
  cursor: pointer;
  min-height: 80px;
  user-select: none;
  outline: none;
}

.list:focus-visible {
  outline: 1px solid var(--accent-primary);
  outline-offset: -1px;
}

.list li {
  display: flex;
  align-items: center;
  gap: 4px;
  cursor: default;
  padding: 0 4px;
  border-radius: var(--radius-chip);
}

/* 选中的那几行（2026-11-28 多选）：同整理页、核对页框里选中的颜色 */
.list li.on {
  background: var(--table-sel);
}

.name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.caption {
  margin: 12px 0 6px;
}

.layouts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.keys {
  margin-top: 14px;
  display: flex;
  gap: 8px;
}

.gap {
  flex: 1;
}
</style>
