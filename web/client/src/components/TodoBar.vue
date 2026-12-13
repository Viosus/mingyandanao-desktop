<!-- 首页「待办事项」那一条（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/todo_bar.py：
     - 表头：「待办事项」+ 没做完的条数 +「记一条待办」（加号）+ 收起 / 展开（折角，图标键）；收起了表头还在、条数照写；
     - 2026-12-12（用户第 7 条「待办显示的地方太小，有时滚不动」）起清单在条里面滚：一屏 VISIBLE_ROWS 条那么高、最多摆 MAX_ROWS 条，
       再多那一行「还有 N 条」点了去「待办」页（`more`）；一行 = 勾选框（完成）+ 待办原文（放不下就省略，悬停是全文）+ 种类（手写 / 会后）+
       手写的那几条一枚删除键（常显，删不问——删错了再写一条就是）；点一行：有去处的去那一页，没有的开「改待办」（`edit`，
       **点一下不再等于勾掉它**，同电脑版）；右键一行发 `menu`（首页摆 ContextMenu：修改 / 完成 / 清掉提醒时间 / 去会话记录 / 删除）；
     - 「记一条」：点加号露出一行输入框（收起着也记得了），回车记、Esc 取消，空的不记；
     - 空着只写「没有待办」；数据那边有一句（取会后待办没成之类）就只写那一句——取不到不等于没有。
     2026-11-05 网页版对齐：一行照电脑版 ui/widgets/todo_bar._TodoRow 的先后摆——勾选框、种类、待办原文、说明（自己一列，
     放不下省略、悬停全文）、删除键；勾选框只给勾得掉的那两种（会后 / 手写，`TodoItem.can_toggle`）；拉会后待办时表头转个圈（`busy`）。
     本件只摆、只发事件，做什么由首页决定。字只有名字与数据（铁律 12）。 -->
<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import IconButton from './IconButton.vue'
import { zh } from '../locale/zh-CN'
import type { TodoItem } from '../types'

/** 一屏露出几条那么高、最多摆几条（同电脑版 activity/home_actions.HOME_DEFAULT["todos"] 的 visible_rows / max_rows） */
const VISIBLE_ROWS = 8
const MAX_ROWS = 100
/** 一行约多高（像素，同下面 .todo-line 的 min-height 加上行距）：清单那一块最高 VISIBLE_ROWS 行再露半行 */
const ROW_PX = 36
const rowsMax = `${Math.round((VISIBLE_ROWS + 0.5) * ROW_PX)}px`

const props = defineProps<{ items: TodoItem[]; note: string; collapsed: boolean; busy?: boolean }>()
const emit = defineEmits<{
  (e: 'toggle'): void
  (e: 'activate', item: TodoItem): void
  (e: 'done', item: TodoItem, done: boolean): void
  (e: 'add', title: string): void
  (e: 'remove', item: TodoItem): void
  (e: 'edit', item: TodoItem): void
  (e: 'menu', ev: MouseEvent, item: TodoItem): void
  (e: 'more'): void
}>()

const adding = ref(false)
const draft = ref('')
const editor = ref<{ focus: () => void } | null>(null)

const shown = computed(() => props.items.slice(0, MAX_ROWS))
const more = computed(() => Math.max(0, props.items.length - MAX_ROWS))
const openCount = computed(() => props.items.filter((t) => !t.done).length)

/** 勾得掉吗（服务端照电脑版 `TodoItem.can_toggle` 交 `can_toggle`；没交这一格时当勾得掉，同原先） */
function canToggle(t: TodoItem): boolean {
  return (t as TodoItem & { can_toggle?: boolean }).can_toggle !== false
}

/** 点一行：有去处的去那一页；能改的开「改待办」（2026-12-12 起点一下不再勾掉它） */
function open(t: TodoItem) {
  if (t.target) emit('activate', t)
  else if (t.can_edit || t.can_remind) emit('edit', t)
}

async function startAdd() {
  adding.value = true
  await nextTick()
  editor.value?.focus()
}

function commit() {
  const title = draft.value.trim()
  if (title) emit('add', title)
  draft.value = ''
  adding.value = false
}

function cancel() {
  draft.value = ''
  adding.value = false
}
</script>

<template>
  <section class="todo-bar panel">
    <header class="bar-head">
      <span class="bar-title">{{ zh.name.todoItems }}</span>
      <span v-if="openCount" class="count" data-kind="data">{{ openCount }}</span>
      <a-spin v-if="busy" size="small" class="spin" />
      <span class="gap" />
      <IconButton icon="plus" :name="zh.name.addTodoItem" @click="startAdd" />
      <IconButton :icon="collapsed ? 'chevron-down' : 'chevron-up'"
                  :name="collapsed ? zh.name.expandTodos : zh.name.collapseTodos" @click="emit('toggle')" />
    </header>
    <div v-if="adding" class="add-row">
      <a-input ref="editor" v-model:value="draft" :placeholder="zh.ph.todo" :aria-label="zh.name.todos"
               @press-enter="commit" @keydown.esc="cancel" @blur="() => { if (!draft.trim()) cancel() }" />
    </div>
    <template v-if="!collapsed">
      <div v-if="shown.length" class="rows" :style="{ maxHeight: rowsMax }">
      <div
        v-for="t in shown"
        :key="t.key"
        class="todo-line"
        tabindex="0"
        @click="open(t)"
        @keydown.enter="open(t)"
        @keydown.space.prevent="canToggle(t) && emit('done', t, !t.done)"
        @contextmenu.prevent="emit('menu', $event, t)"
      >
        <a-checkbox v-if="canToggle(t)" :checked="t.done" :aria-label="zh.name.done" @click.stop
                    @change="(e: any) => emit('done', t, e.target.checked)" />
        <span class="tag" data-kind="data">{{ t.kind_zh }}</span>
        <span class="line-title" :class="{ finished: t.done }" :title="t.title" data-kind="data">{{ t.title }}</span>
        <span v-if="t.detail" class="line-detail" :title="t.detail" data-kind="data">{{ t.detail }}</span>
        <IconButton v-if="t.can_edit" icon="trash" :name="zh.name.removeTodo" :size="14"
                    @click.stop="emit('remove', t)" />
      </div>
      </div>
      <a v-if="more" class="more" href="#" data-kind="data" @click.prevent="emit('more')">{{ zh.data.moreRows(more) }}</a>
      <div v-if="note" class="bar-note" :title="note" data-kind="data">{{ note }}</div>
      <div v-else-if="!items.length" class="bar-note" data-kind="data">{{ zh.data.noTodos }}</div>
    </template>
  </section>
</template>

<style scoped>
.todo-bar {
  padding: 8px 12px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.bar-head {
  display: flex;
  align-items: center;
  gap: 6px;
}

.bar-title {
  font-weight: 600;
}

.count {
  min-width: 20px;
  padding: 0 6px;
  border-radius: 10px;
  background: var(--accent-soft);
  color: var(--accent-primary);
  font-size: 0.8125rem;
  text-align: center;
}

.gap {
  flex: 1;
}

.add-row {
  padding: 4px 0;
}

/* 清单在条里面滚（2026-12-12）：最高一屏 VISIBLE_ROWS 条，多的在这里面滚 */
.rows {
  display: flex;
  flex-direction: column;
  gap: 2px;
  overflow-y: auto;
}

.todo-line {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  padding: 0 6px;
  border-radius: var(--radius-button);
  cursor: pointer;
}

.todo-line:hover,
.todo-line:focus-visible {
  background: var(--bg-hover);
  outline: none;
}

.line-title {
  flex: 3;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 说明那一列（同电脑版 homeTodoDetail：原文占 3 份、说明占 2 份） */
.line-detail {
  flex: 2;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-secondary);
}

.spin {
  line-height: 0;
}

.line-title.finished {
  color: var(--text-hint);
  text-decoration: line-through;
}

.tag {
  flex: none;
  color: var(--text-hint);
  font-size: 0.8125rem;
}

.more,
.bar-note {
  padding: 2px 6px;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.more {
  align-self: flex-start;
  text-decoration: none;
}

.more:hover,
.more:focus-visible {
  color: var(--accent-primary);
}
</style>
