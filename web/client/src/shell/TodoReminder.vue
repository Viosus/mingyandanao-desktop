<!-- 待办到点提醒（2026-10-26 网页版第 1 期），照电脑版 activity/todo_reminder.py + ui/widgets/todo_toast.py：
     - 对准下一个提醒时间问一次 api/todos/due（服务端交「下一个」与它的「现在」，按北京时间比，不看这台电脑的钟），最长 10 分钟醒一次；
       程序关着（标签页没开）时过了点的，下次打开那一下就弹；
     - 到点 → 先记成「弹过」（下次不再弹）→ 在工作区右下角摆一块：名字「待办提醒」、到点的那几条（最多 3 条，多的写「还有 N 条」，
       每条是待办原文与提醒时间——数据），三颗键「打开待办」「稍后再提醒」「知道了」；连着到点几条并进同一块，不叠一摞；
     - 这个标签页不在眼前（document.hidden）而人允许过通知时，另发一条浏览器通知（标题同名，正文是那几条原文），
       同电脑版「主窗口最小化也看得见」；
     - 「稍后再提醒」把这几条挪到 ui.yaml todos.snooze_minutes（缺省 10 分钟）以后，服务端算。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '../api'
import { zh } from '../locale/zh-CN'
import { go } from '../router'
import { todosChanged } from './badges'
import type { DueTodos, TodoItem } from '../types'

const MAX_ROWS = 3
const CHECK_MAX_MS = 10 * 60 * 1000

const shown = ref<TodoItem[]>([])
let timer: number | undefined
let stopped = false

const rows = computed(() => shown.value.slice(0, MAX_ROWS))
const more = computed(() => Math.max(0, shown.value.length - MAX_ROWS))

function parse(text: string): number {
  // 「YYYY-MM-DD HH:MM(:SS)」都是北京时间，只拿来互相减，不和这台电脑的钟比
  const m = /^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})(?::(\d{2}))?$/.exec(text || '')
  if (!m) return NaN
  return Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0))
}

function arm(due: DueTodos | null) {
  if (stopped) return
  window.clearTimeout(timer)
  let ms = CHECK_MAX_MS
  if (due?.next) {
    const gap = parse(due.next) - parse(due.now)
    if (Number.isFinite(gap)) ms = Math.max(1000, Math.min(CHECK_MAX_MS, gap + 500))
  }
  timer = window.setTimeout(() => void check(), ms)
}

function notifyBrowser(items: TodoItem[]) {
  if (typeof Notification === 'undefined' || Notification.permission !== 'granted' || !document.hidden) return
  try {
    const n = new Notification(zh.name.todoReminder, { body: items.map((t) => t.title).join('\n'), tag: 'brain-web-todos' })
    n.onclick = () => {
      window.focus()
      go('todos')
      n.close()
    }
  } catch {
    // 浏览器不让发就算了，页内那一块照样摆着
  }
}

async function check() {
  let due: DueTodos | null = null
  try {
    due = await api<DueTodos>('todos/due')
  } catch {
    due = null
  }
  if (due && due.items.length) {
    const keys = due.items.map((t) => t.key)
    try {
      await api('todos/notified', { method: 'POST', body: { keys } })
    } catch {
      // 记不上「弹过」也照样弹：下一轮还会再弹一次，比不弹好
    }
    const have = new Set(shown.value.map((t) => t.key))
    shown.value = [...shown.value, ...due.items.filter((t) => !have.has(t.key))]
    notifyBrowser(due.items)
    todosChanged()
  }
  arm(due)
}

function close() {
  shown.value = []
}

function openTodos() {
  close()
  go('todos')
}

async function snooze() {
  const keys = shown.value.map((t) => t.key)
  close()
  try {
    await api('todos/snooze', { method: 'POST', body: { keys } })
  } finally {
    todosChanged()
    void check()
  }
}

function onVisible() {
  if (!document.hidden) void check()
}

onMounted(() => {
  void check()
  document.addEventListener('visibilitychange', onVisible)
})

onBeforeUnmount(() => {
  stopped = true
  window.clearTimeout(timer)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<template>
  <div v-if="shown.length" class="todo-toast panel" role="status">
    <div class="toast-title">{{ zh.name.todoReminder }}</div>
    <div class="toast-rows">
      <div v-for="t in rows" :key="t.key" class="toast-row" :title="t.title" data-kind="data">
        {{ t.title }}　{{ t.remind_at }}
      </div>
      <div v-if="more" class="toast-more" data-kind="data">{{ zh.data.moreRows(more) }}</div>
    </div>
    <div class="toast-keys">
      <a-button type="primary" @click="openTodos">{{ zh.name.openTodos }}</a-button>
      <span class="gap" />
      <a-button @click="snooze">{{ zh.name.snooze }}</a-button>
      <a-button @click="close">{{ zh.name.dismiss }}</a-button>
    </div>
  </div>
</template>

<style scoped>
.todo-toast {
  position: absolute;
  right: 24px;
  bottom: 88px;
  width: 360px;
  box-sizing: border-box;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  z-index: 30;
  border-color: var(--border-ctrl);
  box-shadow: 0 8px 20px -10px var(--shadow-base);
}

.toast-title {
  font-weight: 600;
}

.toast-rows {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.toast-row {
  overflow-wrap: anywhere;
}

.toast-more {
  color: var(--text-hint);
}

.toast-keys {
  display: flex;
  gap: 6px;
}

.gap {
  flex: 1;
}
</style>
