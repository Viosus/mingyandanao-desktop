<!-- 首页「待办事项」那一条（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/todo_bar.py：
     - 表头：「待办事项」+ 没做完的条数 +「记一条待办」（加号）+ 收起 / 展开（折角，图标键）；收起了表头还在、条数照写；
     - 最多 8 行，多的写「还有 N 条」；一行 = 勾选框（完成）+ 待办原文（放不下就省略，悬停是全文）+ 种类（手写 / 会后）+
       手写的那几条一枚删除键（常显，删不问——删错了再写一条就是）；点一行：有去处的去那一页，没有的当勾了一下；
     - 「记一条」：点加号露出一行输入框（收起着也记得了），回车记、Esc 取消，空的不记；
     - 空着只写「没有待办」；数据那边有一句（取会后待办没成之类）就只写那一句——取不到不等于没有。
     本件只摆、只发事件，做什么由首页决定。字只有名字与数据（铁律 12）。 -->
<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import IconButton from './IconButton.vue'
import { zh } from '../locale/zh-CN'
import type { TodoItem } from '../types'

const MAX_ROWS = 8

const props = defineProps<{ items: TodoItem[]; note: string; collapsed: boolean }>()
const emit = defineEmits<{
  (e: 'toggle'): void
  (e: 'activate', item: TodoItem): void
  (e: 'done', item: TodoItem, done: boolean): void
  (e: 'add', title: string): void
  (e: 'remove', item: TodoItem): void
}>()

const adding = ref(false)
const draft = ref('')
const editor = ref<{ focus: () => void } | null>(null)

const shown = computed(() => props.items.slice(0, MAX_ROWS))
const more = computed(() => Math.max(0, props.items.length - MAX_ROWS))
const openCount = computed(() => props.items.filter((t) => !t.done).length)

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
      <div
        v-for="t in shown"
        :key="t.key"
        class="todo-line"
        tabindex="0"
        @click="emit('activate', t)"
        @keydown.enter="emit('activate', t)"
        @keydown.space.prevent="emit('done', t, !t.done)"
      >
        <a-checkbox :checked="t.done" :aria-label="zh.name.done" @click.stop
                    @change="(e: any) => emit('done', t, e.target.checked)" />
        <span class="line-title" :class="{ finished: t.done }" :title="t.detail || t.title" data-kind="data">{{ t.title }}</span>
        <span class="tag" data-kind="data">{{ t.kind_zh }}</span>
        <IconButton v-if="t.kind === 'manual'" icon="trash" :name="zh.name.removeTodo" :size="14"
                    @click.stop="emit('remove', t)" />
      </div>
      <div v-if="more" class="more" data-kind="data">{{ zh.data.moreRows(more) }}</div>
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
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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
</style>
