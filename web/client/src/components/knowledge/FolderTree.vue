<!-- 知识库「公司知识」「行业通识」左边那棵文件夹树（2026-11-08 网页版），照电脑版 ui/widgets/folder_tree.py，写法照 components/FormulaTree.vue
     （不用 a-tree：要收三种拖放、要照服务端交的那一份节点原样摆）。用户 2026-11-07：「也需要一个用文件夹和 tag 分类的知识管理格式。」
     这棵树只画、只发事件，业务一件不碰（判据都在 bll/knowledge/classify.py，节点是服务端 `classify.nodes` 交的那一份，数量由页面按眼前的
     标签重数过）：
     - 每一格写「名字（数量）」；文件夹那几格的悬停是它的全路径（数据）；全部展开，有子文件夹的那一格前面一枚收放箭头；
     - `pick(键)`：人点了哪一格（全部 all / 未分类 none / 文件夹编号的字串）；方向键在格与格之间走（上下、Home / End，右键头展开、
       左键头收起或回到上一层），同电脑版 QTreeWidget；
     - `menu(事件, 键)`：在哪一格上要了右键菜单（空白处算「全部」；菜单键 / Shift+F10 也算）；
     - `rows(键, 页的编号)`：知识库那张表拖出来的几行放到了哪一格上（「放进那个文件夹」）——格式是 `KB_REFS_MIME`，
       JSON {section, refs}，**页签对不上不收**（公司知识的行拖不进行业通识那棵树）；
     - `files(键, 本机文件, 库里的文件)`：本机文件、资源页拖来的库里的文件放到了哪一格上（「导进那一格」，问「确认导入」由页面做）；
     - **「全部」与空白处不收**（「全部」不是一个能放东西的地方），「未分类」收；只回复制（dropEffect copy）。
     界面上的字只有名字与数据（铁律 12）。 -->
<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { type LibraryFile, LIBRARY_MIME, libraryFilesIn } from '../../libraryClipboard'
import { zh } from '../../locale/zh-CN'
import type { KbNode } from '../../types'
import { filesIn } from '../../uploads'
import LineIcon from '../LineIcon.vue'
import { KB_REFS_MIME, refsIn } from './kbRefs'

const props = defineProps<{ nodes: KbNode[]; current: string; section: string }>()
const emit = defineEmits<{
  (e: 'pick', key: string): void
  (e: 'menu', ev: MouseEvent, key: string): void
  (e: 'rows', key: string, refs: string[]): void
  (e: 'files', key: string, files: File[], library: LibraryFile[]): void
}>()

const ALL = 'all'
/** 收起来的那几格（键）；没记过的都展开（同电脑版 expandAll） */
const closed = ref<Set<string>>(new Set())
/** 拖着东西停在哪一格上（画出能放进去的样子） */
const over = ref('')
const root = ref<HTMLElement | null>(null)

const hasKids = computed(() => {
  const out = new Set<string>()
  for (const n of props.nodes) if (n.parent) out.add(n.parent)
  return out
})

const byKey = computed(() => new Map(props.nodes.map((n) => [n.key, n])))

/** 摆出来的那几格：收起来的那一格下面的子孙不摆 */
const shown = computed<KbNode[]>(() => props.nodes.filter((n) => {
  let up = n.parent
  const seen = new Set<string>()
  while (up && !seen.has(up)) {
    if (closed.value.has(up)) return false
    seen.add(up)
    up = byKey.value.get(up)?.parent ?? ''
  }
  return true
}))

function isOpen(key: string): boolean {
  return !closed.value.has(key)
}

function toggle(key: string) {
  if (!hasKids.value.has(key)) return
  const next = new Set(closed.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  closed.value = next
}

function label(n: KbNode): string {
  return zh.data.groupCount(n.name, n.count)
}

function tip(n: KbNode): string {
  return n.key === ALL || n.key === 'none' ? label(n) : (n.path || n.name)
}

async function moveTo(i: number) {
  const n = shown.value[i]
  if (!n) return
  emit('pick', n.key)
  await nextTick()
  const el = root.value?.querySelector<HTMLElement>(`[data-node="${i}"]`)
  el?.focus()
  el?.scrollIntoView({ block: 'nearest' })
}

function parentIndex(n: KbNode): number {
  return n.parent ? shown.value.findIndex((x) => x.key === n.parent) : -1
}

function onKey(ev: KeyboardEvent, n: KbNode) {
  const i = shown.value.indexOf(n)
  const last = shown.value.length - 1
  if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp' || ev.key === 'Home' || ev.key === 'End') {
    ev.preventDefault()
    const to = ev.key === 'ArrowDown' ? Math.min(last, i + 1) : ev.key === 'ArrowUp' ? Math.max(0, i - 1)
      : ev.key === 'Home' ? 0 : last
    void moveTo(to)
  } else if (ev.key === 'ArrowRight') {
    ev.preventDefault()
    if (hasKids.value.has(n.key) && !isOpen(n.key)) toggle(n.key)
    else if (hasKids.value.has(n.key)) void moveTo(i + 1)
  } else if (ev.key === 'ArrowLeft') {
    ev.preventDefault()
    if (hasKids.value.has(n.key) && isOpen(n.key)) toggle(n.key)
    else {
      const p = parentIndex(n)
      if (p >= 0) void moveTo(p)
    }
  } else if (ev.key === 'ContextMenu' || (ev.shiftKey && ev.key === 'F10')) {
    ev.preventDefault()
    const rect = (ev.currentTarget as HTMLElement).getBoundingClientRect()
    emit('pick', n.key)
    emit('menu', new MouseEvent('contextmenu', { clientX: Math.round(rect.left + 24), clientY: Math.round(rect.bottom) }),
      n.key)
  }
}

function onMenu(ev: MouseEvent, n: KbNode) {
  ev.preventDefault()
  ev.stopPropagation()
  emit('pick', n.key)
  emit('menu', ev, n.key)
}

function onBlankMenu(ev: MouseEvent) {
  ev.preventDefault()
  emit('menu', ev, ALL)
}

/** 拖着的是不是这棵树收的那几种（行、本机文件、库里的文件）；dragover 时只看得见格式，看不见内容 */
function acceptable(ev: DragEvent): boolean {
  const types = Array.from(ev.dataTransfer?.types ?? [])
  return types.includes(KB_REFS_MIME) || types.includes('Files') || types.includes(LIBRARY_MIME)
}

function onDragOver(ev: DragEvent, n: KbNode) {
  if (n.key === ALL || !acceptable(ev)) return
  ev.preventDefault()
  ev.stopPropagation()
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
  over.value = n.key
}

function onDragLeave(n: KbNode) {
  if (over.value === n.key) over.value = ''
}

function onDrop(ev: DragEvent, n: KbNode) {
  over.value = ''
  if (n.key === ALL) return
  ev.preventDefault()
  ev.stopPropagation()
  const data = ev.dataTransfer
  const refs = refsIn(data, props.section)
  if (refs !== null) {
    if (refs.length) emit('rows', n.key, refs)
    return
  }
  const library = libraryFilesIn(data)
  const { files } = filesIn(data)
  if (files.length || library.length) emit('files', n.key, files, library)
}
</script>

<template>
  <div ref="root" class="folder-tree" role="tree" :aria-label="zh.name.folder" @contextmenu="onBlankMenu">
    <div
      v-for="(n, i) in shown"
      :key="n.key"
      class="node"
      :class="{ current: current === n.key, over: over === n.key }"
      :style="{ paddingLeft: `${6 + n.depth * 14}px` }"
      role="treeitem"
      :aria-selected="current === n.key"
      :aria-expanded="hasKids.has(n.key) ? isOpen(n.key) : undefined"
      :data-node="i"
      :data-key="n.key"
      :title="tip(n)"
      tabindex="0"
      @click="emit('pick', n.key)"
      @keydown="(ev: KeyboardEvent) => onKey(ev, n)"
      @contextmenu="(ev: MouseEvent) => onMenu(ev, n)"
      @dragover="(ev: DragEvent) => onDragOver(ev, n)"
      @dragleave="onDragLeave(n)"
      @drop="(ev: DragEvent) => onDrop(ev, n)"
    >
      <button v-if="hasKids.has(n.key)" type="button" class="chev" :class="{ open: isOpen(n.key) }"
              :aria-label="n.name" tabindex="-1" @click.stop="toggle(n.key)">
        <LineIcon name="chevron-right" :size="12" />
      </button>
      <span v-else class="leaf" />
      <span class="name" data-kind="data">{{ label(n) }}</span>
    </div>
  </div>
</template>

<style scoped>
.folder-tree {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 4px 0;
  background: var(--bg-panel);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
}

.node {
  display: flex;
  align-items: center;
  gap: 4px;
  height: 30px;
  padding-right: 8px;
  cursor: default;
  outline: none;
  white-space: nowrap;
  border-radius: var(--radius-button);
  margin: 0 4px;
}

.node:hover {
  background: var(--bg-hover);
}

.node.current {
  background: var(--table-sel);
}

.node:focus-visible {
  outline: 1px solid var(--accent-primary);
  outline-offset: -1px;
}

.node.over {
  outline: 2px solid var(--accent-primary);
  outline-offset: -2px;
  background: var(--accent-soft);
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
}

.name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
