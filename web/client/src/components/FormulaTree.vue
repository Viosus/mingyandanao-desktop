<!-- 计算明细树（2026-10-27 网页版第 6 期），照电脑版 ui/widgets/formula_tree.py：
     - 一行一张卡片：收放箭头、名字（第 0、1 层加粗）、名字后面一段小字（公式那一格，算不出时是原因、用出错色）、最右边是值，单位小一号；
       名字下面一行小字是数据（备注、原值、底价、尾差）；有子节点的卡片铺淡强调色底，叶子铺卡片底；
     - 公式那一格与下面那一行小字由服务端照 bll/widgets/quote_text 算好（slot / meta），这里一个字都不自己判；
     - 收放按路径记（同一个 key 在树里会出现好几次）：根与它的直接子节点展开，再往下收着；树换了照记下的开 / 收；
     - 能在本单改的值用强调色，双击（或回车、F2）在原地改：回车 / 失焦提交、Esc 放弃，跟原值一样不发；低于底价的用出错色；
       改不了、有子节点的那一行双击 / 回车是收放（同电脑版 setExpandsOnDoubleClick 与 keyPressEvent）；
     - 方向键在行与行之间走（同电脑版 QTreeView）：上下一行、Home / End 头尾、右方向键展开或进到第一个子节点、左方向键收起或回到上一层；
     - 右键：改这一格（能改的）/ 恢复原值（改过的）/ 复制。只有名字（铁律 12）。 -->
<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { copyText } from '../composables/copy'
import type { MenuEntry } from '../types'
import type { FormulaNode as Node } from '../quoteTypes'
import ContextMenu from './ContextMenu.vue'
import LineIcon from './LineIcon.vue'

const props = defineProps<{ tree: Node | null | undefined; names: Record<string, string>; editKey?: string }>()
const emit = defineEmits<{
  (e: 'edit', key: string, text: string): void
  (e: 'reset', key: string): void
  (e: 'select', key: string): void
  (e: 'copied', said: string): void
}>()

interface Row {
  path: string
  node: Node
  depth: number
  kids: boolean
}

/** 记下的开 / 收（路径 → 开没开）；没记过的照缺省：第 0、1 层开着 */
const open = ref<Record<string, boolean>>({})
const current = ref('')
const editing = ref('')
const draft = ref('')
const editor = ref<HTMLInputElement[] | null>(null)
const root = ref<HTMLElement | null>(null)
const menu = ref<{ open: boolean; x: number; y: number; items: MenuEntry[]; path: string }>(
  { open: false, x: 0, y: 0, items: [], path: '' })

function isOpen(path: string, depth: number): boolean {
  const got = open.value[path]
  return got === undefined ? depth <= 1 : got
}

const rows = computed<Row[]>(() => {
  const out: Row[] = []
  const walk = (node: Node, parent: string, seg: string, depth: number) => {
    const path = parent ? `${parent}\n${seg}` : seg
    const kids = (node.children || []).length > 0
    out.push({ path, node, depth, kids })
    if (!kids || !isOpen(path, depth)) return
    const seen: Record<string, number> = {}
    for (const c of node.children) {
      seen[c.key] = (seen[c.key] || 0) + 1
      walk(c, path, seen[c.key] > 1 ? `${c.key}#${seen[c.key]}` : c.key, depth + 1)
    }
  }
  if (props.tree && props.tree.key) walk(props.tree, '', props.tree.key, 0)
  return out
})

const byPath = computed(() => Object.fromEntries(rows.value.map((r) => [r.path, r])))

function toggle(r: Row) {
  if (!r.kids) return
  open.value = { ...open.value, [r.path]: !isOpen(r.path, r.depth) }
}

function pick(r: Row) {
  current.value = r.path
  emit('select', r.node.key)
}

async function startEdit(r: Row) {
  if (!r.node.editable) return
  current.value = r.path
  editing.value = r.path
  draft.value = r.node.value ?? ''
  await nextTick()
  const el = editor.value?.[0]
  el?.focus()
  el?.select()
}

function commit() {
  const path = editing.value
  if (!path) return
  editing.value = ''
  const r = byPath.value[path]
  if (!r) return
  const text = draft.value.trim()
  if (text === String(r.node.value ?? '').trim()) return
  emit('edit', r.node.key, text)
}

function cancel() {
  editing.value = ''
}

/** 双击 / 回车（同电脑版 keyPressEvent 与 setExpandsOnDoubleClick）：能改的那一格打开来改，改不了、有子节点的收放 */
function activate(r: Row) {
  if (r.node.editable) void startEdit(r)
  else if (r.kids) toggle(r)
}

/** 把键盘停到第 i 行（选中它、焦点挪过去、滚到看得见） */
async function moveTo(i: number) {
  const r = rows.value[i]
  if (!r) return
  pick(r)
  await nextTick()
  const el = root.value?.querySelector<HTMLElement>(`[data-row="${i}"]`)
  el?.focus()
  el?.scrollIntoView({ block: 'nearest' })
}

function parentIndex(i: number): number {
  const depth = rows.value[i]?.depth ?? 0
  for (let k = i - 1; k >= 0; k--) if (rows.value[k].depth < depth) return k
  return -1
}

function onKey(ev: KeyboardEvent, r: Row) {
  if (editing.value) return
  const i = rows.value.indexOf(r)
  // 方向键在行与行之间走（同电脑版 QTreeView）：上下一行、Home / End 头尾；右方向键展开 / 进到第一个子节点，左方向键收起 / 回到上一层
  if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp' || ev.key === 'Home' || ev.key === 'End') {
    ev.preventDefault()
    const last = rows.value.length - 1
    const to = ev.key === 'ArrowDown' ? Math.min(last, i + 1) : ev.key === 'ArrowUp' ? Math.max(0, i - 1)
      : ev.key === 'Home' ? 0 : last
    void moveTo(to)
  } else if (ev.key === 'ArrowRight') {
    ev.preventDefault()
    if (r.kids && !isOpen(r.path, r.depth)) toggle(r)
    else if (r.kids) void moveTo(i + 1)
  } else if (ev.key === 'ArrowLeft') {
    ev.preventDefault()
    if (r.kids && isOpen(r.path, r.depth)) toggle(r)
    else {
      const p = parentIndex(i)
      if (p >= 0) void moveTo(p)
    }
  } else if (ev.key === 'Enter') {
    ev.preventDefault()
    activate(r)
  } else if (ev.key === 'F2') {
    ev.preventDefault()
    void startEdit(r)
  } else if (ev.key === 'ContextMenu' || (ev.shiftKey && ev.key === 'F10')) {
    ev.preventDefault()
    const rect = (ev.currentTarget as HTMLElement).getBoundingClientRect()
    openMenu(r, rect.left + 24, rect.bottom)
  }
}

function openMenu(r: Row, x: number, y: number) {
  pick(r)
  const items: MenuEntry[] = []
  if (r.node.editable) items.push({ key: 'edit', label: props.names.edit || '' })
  if (r.node.resettable) items.push({ key: 'reset', label: props.names.reset || '' })
  items.push({ key: 'copy', label: props.names.copy || '' })
  menu.value = { open: true, x, y, items, path: r.path }
}

async function onMenu(key: string) {
  const r = byPath.value[menu.value.path]
  menu.value = { ...menu.value, open: false }
  if (!r) return
  if (key === 'edit') await startEdit(r)
  if (key === 'reset') emit('reset', r.node.key)
  if (key === 'copy') {
    emit('copied', await copyText(r.node.copy, r.node.name))
  }
}

/** 整棵树里第一格 key 是它、能改的那一格的路径（收着的也找） */
function pathOf(key: string): string[] | null {
  const walk = (node: Node, chain: string[], seg: string): string[] | null => {
    const path = [...chain, seg]
    if (node.key === key && node.editable) return path
    const seen: Record<string, number> = {}
    for (const c of node.children || []) {
      seen[c.key] = (seen[c.key] || 0) + 1
      const got = walk(c, path, seen[c.key] > 1 ? `${c.key}#${seen[c.key]}` : c.key)
      if (got) return got
    }
    return null
  }
  return props.tree && props.tree.key ? walk(props.tree, [], props.tree.key) : null
}

/** 「让价」那颗键：把计算明细里这一格展开到看得见、选中并打开编辑（同电脑版 edit_key） */
watch(() => props.editKey, async (key) => {
  if (!key) return
  const segs = pathOf(key)
  if (!segs) return
  const next = { ...open.value }
  for (let i = 1; i < segs.length; i++) next[segs.slice(0, i).join('\n')] = true
  open.value = next
  await nextTick()
  const r = byPath.value[segs.join('\n')]
  if (r) await startEdit(r)
})

function valueTone(n: Node): string {
  if ((n.flags || []).includes('below_floor')) return 'error'
  return n.editable ? 'accent' : ''
}
</script>

<template>
  <div ref="root" class="formula-tree" role="tree">
    <div
      v-for="(r, i) in rows"
      :key="r.path"
      class="card"
      :class="{ branch: r.kids, current: current === r.path }"
      :style="{ marginLeft: `${r.depth * 12}px` }"
      role="treeitem"
      :aria-expanded="r.kids ? isOpen(r.path, r.depth) : undefined"
      :data-row="i"
      tabindex="0"
      @click="pick(r)"
      @dblclick="activate(r)"
      @keydown="(ev: KeyboardEvent) => onKey(ev, r)"
      @contextmenu.prevent="(ev: MouseEvent) => openMenu(r, ev.clientX, ev.clientY)"
    >
      <button v-if="r.kids" type="button" class="chev" :class="{ open: isOpen(r.path, r.depth) }"
              :aria-label="r.node.name" tabindex="-1" @click.stop="toggle(r)" @dblclick.stop>
        <LineIcon name="chevron-right" :size="12" />
      </button>
      <span v-else class="leaf" />
      <div class="body">
        <div class="line">
          <span class="name" :class="{ strong: r.depth <= 1 }" data-kind="data">{{ r.node.name }}</span>
          <span v-if="r.node.slot.text" class="slot" :class="r.node.slot.tone" data-kind="data">{{ r.node.slot.text }}</span>
        </div>
        <div v-if="r.node.meta" class="meta" data-kind="data">{{ r.node.meta }}</div>
      </div>
      <div class="value" :class="valueTone(r.node)">
        <input v-if="editing === r.path" ref="editor" v-model="draft" class="editor" :aria-label="r.node.name"
               @keydown.stop @keydown.enter.prevent="commit" @keydown.esc.prevent="cancel" @keydown.tab.prevent="commit"
               @blur="commit" @click.stop @dblclick.stop />
        <template v-else-if="r.node.value !== null">
          <span class="num" data-kind="data">{{ r.node.text }}</span>
          <span v-if="r.node.unit" class="unit" data-kind="data">{{ r.node.unit }}</span>
        </template>
      </div>
    </div>
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="onMenu"
                 @close="menu = { ...menu, open: false }" />
  </div>
</template>

<style scoped>
.formula-tree {
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow-y: auto;
  min-height: 0;
}

.card {
  /* 不许被滚动列挤扁（挤扁了第二行小字与长公式会被下一张卡片盖住） */
  flex: none;
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 8px 10px;
  border-radius: var(--radius-card);
  background: var(--bg-card);
  border: 1px solid var(--border-card);
  outline: none;
  cursor: default;
  min-height: 36px;
  box-sizing: border-box;
}

.card.branch {
  background: var(--accent-soft);
  border-color: transparent;
}

.card.current {
  border-color: var(--accent-primary);
}

.chev {
  flex: none;
  width: 14px;
  height: 20px;
  border: 0;
  padding: 0;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  display: grid;
  place-items: center;
}

.chev.open :deep(svg) {
  transform: rotate(90deg);
}

.leaf {
  flex: none;
  width: 14px;
  height: 20px;
  position: relative;
}

.leaf::before {
  content: "";
  position: absolute;
  left: 3px;
  right: 3px;
  top: 50%;
  border-top: 1px solid var(--text-faint);
}

.body {
  flex: 1;
  min-width: 0;
}

.line {
  line-height: 1.5;
}

.name {
  font-size: 0.9375rem;
  color: var(--text-primary);
  margin-right: 6px;
}

.name.strong {
  font-weight: 600;
}

.slot {
  font-size: 0.8125rem;
  color: var(--text-hint);
  word-break: break-all;
}

.slot.error {
  color: var(--state-error);
}

.meta {
  font-size: 0.75rem;
  color: var(--text-hint);
  margin-top: 2px;
}

.value {
  flex: none;
  margin-left: 12px;
  text-align: right;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.value.accent {
  color: var(--accent-primary);
}

.value.error {
  color: var(--state-error);
}

.num {
  font-size: 0.9375rem;
}

.unit {
  font-size: 0.75rem;
  margin-left: 3px;
}

.editor {
  width: 120px;
  font: inherit;
  text-align: right;
  padding: 2px 6px;
  border: 1px solid var(--accent-primary);
  border-radius: var(--radius-button);
  background: var(--bg-input);
  color: var(--text-primary);
}
</style>
