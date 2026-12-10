<!-- 侧栏「待办」页（2026-10-26 网页版第 1 期），照电脑版 activity/todos_activity.py：
     - 头一行：「待办」+ 刷新（马上去明言大脑取一次会后待办，不等节流）；
     - 记一条：待办 + 提醒日期（月历）+ 提醒时刻（缺省 09:00）+「记下」；日期空着 = 不提醒、一直摆在「到点了」；
     - 四组：到点了 / 以后（按提醒时间排）/ 会后 / 做完的（分组判据在服务端，bll/todos/model.group_of 一份）；
       勾选框勾掉；手写的双击或右键「修改」开小窗改，右键「清掉提醒时间」「删除」；会后的双击去会话记录那一场；
     - 底下「修改」「删除」「清掉做完的」：能改内容的（手写的、服务器上手加的）都能改能删；AI 提的只能勾、改提醒时间
       （2026-11-05 三端互通，服务端交 `can_edit` / `can_remind`，同电脑版）；
     - 两行字：数据那边的一句（会后待办取的结果 / 没取的原因、一条都没有时「没有待办」），人刚做的那一下的结果。
     字全由服务端照电脑版逐字给（结果句）或在 locale 里（名字）。到点提醒在 shell/TodoReminder.vue。
     键盘（2026-11-05 网页版对齐，同电脑版那棵 QTreeWidget）：清单拿得到焦点，上下键在几条之间挪（组名那一行跳过，Home / End 到头到尾），
     空格勾掉 / 取消勾选中的那一条（只给勾得掉的：会后与手写，`can_toggle`）；勾选框只摆在勾得掉的那几条上。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, errorText } from '../api'
import ContextMenu from '../components/ContextMenu.vue'
import IconButton from '../components/IconButton.vue'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { isBuilt } from './registry'
import { go, openTarget } from '../router'
import { setTodoBadge, todoPulse } from '../shell/badges'
import type { MenuEntry, TodoItem, TodosPayload } from '../types'

const DEFAULT_TIME = '09:00'

const payload = ref<TodosPayload | null>(null)
const note = ref('')
const result = ref('')
const bad = ref(false)
const busy = ref(false)
const selected = ref('')

const newTitle = ref('')
const newDate = ref<string | undefined>(undefined)
const newTime = ref(DEFAULT_TIME)

const editing = ref<TodoItem | null>(null)
const editTitle = ref('')
const editDate = ref<string | undefined>(undefined)
const editTime = ref(DEFAULT_TIME)

const menu = ref({ open: false, x: 0, y: 0 })
let job: JobHandle | null = null

const items = computed(() => payload.value?.items ?? [])
const byKey = computed(() => new Map(items.value.map((t) => [t.key, t])))
const current = computed(() => byKey.value.get(selected.value) ?? null)
const editableSelected = computed(() => !!current.value?.can_edit)
const remindSelected = computed(() => !!(current.value?.can_edit || current.value?.can_remind))
const anyDoneEditable = computed(() => items.value.some((t) => t.done && t.can_edit))

const treeEl = ref<HTMLElement | null>(null)

const groups = computed(() => {
  const out: { key: string; name: string; rows: TodoItem[] }[] = []
  for (const g of payload.value?.groups ?? []) {
    let rows = items.value.filter((t) => t.group === g.key)
    if (g.key === 'later') rows = [...rows].sort((a, b) => a.remind_at.localeCompare(b.remind_at))
    if (rows.length) out.push({ key: g.key, name: g.name, rows })
  }
  return out
})

/** 清单上从上到下的那几条（组名那一行不算）：上下键照它挪 */
const flatRows = computed(() => groups.value.flatMap((g) => g.rows))

/** 勾得掉吗（服务端照电脑版 `TodoItem.can_toggle` 交 `can_toggle`；没交这一格时当勾得掉，同原先） */
function canToggle(t: TodoItem): boolean {
  return (t as TodoItem & { can_toggle?: boolean }).can_toggle !== false
}

function pickRow(item: TodoItem) {
  selected.value = item.key
  treeEl.value?.focus({ preventScroll: true })
}

function scrollToSelected() {
  void nextTick(() => {
    const el = treeEl.value?.querySelector<HTMLElement>(`tr[data-key="${CSS.escape(selected.value)}"]`)
    el?.scrollIntoView({ block: 'nearest' })
  })
}

/** 清单上的键：上下键挪选中（Home / End 到头到尾），空格勾掉 / 取消（同电脑版 QTreeWidget 的可勾项） */
function onTreeKey(ev: KeyboardEvent) {
  if (ev.target !== treeEl.value) return
  const rows = flatRows.value
  if (!rows.length) return
  const at = rows.findIndex((t) => t.key === selected.value)
  let next = -1
  if (ev.key === 'ArrowDown') next = at < 0 ? 0 : Math.min(rows.length - 1, at + 1)
  else if (ev.key === 'ArrowUp') next = at < 0 ? rows.length - 1 : Math.max(0, at - 1)
  else if (ev.key === 'Home') next = 0
  else if (ev.key === 'End') next = rows.length - 1
  else if (ev.key === ' ' || ev.key === 'Spacebar') {
    ev.preventDefault()
    const item = at >= 0 ? rows[at] : null
    if (item && canToggle(item) && !busy.value) void toggle(item, !item.done)
    return
  } else {
    return
  }
  ev.preventDefault()
  selected.value = rows[next].key
  scrollToSelected()
}

const noteText = computed(() => note.value || (payload.value && items.value.length === 0 ? zh.data.noTodos : ''))

function remindFrom(date: string | undefined, time: string): string {
  return date ? `${date} ${time || DEFAULT_TIME}` : ''
}

function apply(p: TodosPayload) {
  payload.value = p
  note.value = p.note
  setTodoBadge(p.home.length)
  if (selected.value && !p.items.some((t) => t.key === selected.value)) selected.value = ''
  follow(p.meeting_job)
}

function follow(id: string) {
  if (!id || job?.id === id) return
  job?.close()
  job = followJob(id, {
    progress: (d) => { if (typeof d.text === 'string' && d.text) note.value = d.text },
    done: () => { job = null; void load() },
    error: () => { job = null; void load() },
  })
}

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

async function call(path: string, opts: Parameters<typeof api>[1] = {}): Promise<TodosPayload | null> {
  busy.value = true
  try {
    const p = await api<TodosPayload>(path, opts)
    apply(p)
    if (p.result) say(p.result)
    return p
  } catch (err) {
    say(errorText(err), true)
    return null
  } finally {
    busy.value = false
  }
}

async function load() {
  try {
    apply(await api<TodosPayload>('todos'))
  } catch (err) {
    note.value = errorText(err)
  }
}

async function refresh() {
  await call('todos/refresh', { method: 'POST' })
}

function askNotify() {
  // 到点了、这个标签页又不在眼前时才用得上浏览器通知；只在人记下一条带提醒时间的那一下问一次
  if (typeof Notification !== 'undefined' && Notification.permission === 'default') {
    void Notification.requestPermission()
  }
}

async function add() {
  const remind = remindFrom(newDate.value, newTime.value)
  const p = await call('todos', { method: 'POST', body: { title: newTitle.value, remind_at: remind } })
  if (!p) return
  newTitle.value = ''
  newDate.value = undefined
  newTime.value = DEFAULT_TIME
  const added = p.items.filter((t) => t.kind === 'manual').sort((a, b) => b.created_at.localeCompare(a.created_at))[0]
  if (added) selected.value = added.key
  if (remind) askNotify()
}

async function toggle(item: TodoItem, done: boolean) {
  selected.value = item.key
  await call(`todos/${encodeURIComponent(item.key)}`, { method: 'PUT', body: { done } })
  // 勾完重摆了清单：键盘接着停在清单上（空格勾的那一下焦点本来就在这儿）
  scrollToSelected()
}

function openEdit(item: TodoItem | null = current.value) {
  if (!item || !(item.can_edit || item.can_remind)) return
  editing.value = item
  editTitle.value = item.title
  const [day, time] = (item.remind_at || '').split(' ')
  editDate.value = day || undefined
  editTime.value = time || DEFAULT_TIME
}

async function saveEdit() {
  const item = editing.value
  if (!item) return
  const p = await call(`todos/${encodeURIComponent(item.key)}`, {
    method: 'PUT', body: { title: editTitle.value.trim(), remind_at: remindFrom(editDate.value, editTime.value) },
  })
  if (p) editing.value = null
}

async function clearRemind(item: TodoItem | null = current.value) {
  if (!item || !(item.can_edit || item.can_remind)) return
  await call(`todos/${encodeURIComponent(item.key)}`, { method: 'PUT', body: { title: item.title, remind_at: '' } })
}

async function remove(item: TodoItem | null = current.value) {
  if (!item || !item.can_edit) return
  await call(`todos/${encodeURIComponent(item.key)}`, { method: 'DELETE' })
}

async function clearDone() {
  await call('todos/clear_done', { method: 'POST' })
}

function canGo(item: TodoItem | null): boolean {
  return !!item?.target && isBuilt(openTarget(item.target.page)[0])
}

function goTarget(item: TodoItem) {
  if (!item.target || !go(item.target.page, item.target.params)) say(zh.result.noTarget, true)
}

function onDouble(item: TodoItem) {
  selected.value = item.key
  if (item.can_edit) openEdit(item)
  else if (item.target) goTarget(item)
}

function onContext(ev: MouseEvent, item: TodoItem) {
  selected.value = item.key
  menu.value = { open: true, x: ev.clientX, y: ev.clientY }
}

const menuItems = computed<MenuEntry[]>(() => {
  const item = current.value
  const editable = !!item?.can_edit
  const remindable = !!(item?.can_edit || item?.can_remind)
  return [
    { key: 'edit', label: zh.name.edit, disabled: !remindable },
    { key: 'clearRemind', label: zh.name.clearRemind, disabled: !(remindable && item?.remind_at) },
    { key: 'meeting', label: zh.name.toMeeting, disabled: !(item?.kind === 'meeting' && canGo(item)) },
    { key: 'sep', label: '', divider: true },
    { key: 'delete', label: zh.name.delete, disabled: !editable, danger: true },
  ]
})

function onMenu(key: string) {
  const item = current.value
  if (!item) return
  if (key === 'edit') openEdit(item)
  else if (key === 'clearRemind') void clearRemind(item)
  else if (key === 'meeting') goTarget(item)
  else if (key === 'delete') void remove(item)
}

watch(todoPulse, () => void load())
onMounted(() => void load())
onBeforeUnmount(() => job?.close())
</script>

<template>
  <div class="page-root todos">
    <header class="head">
      <h1 class="page-title">{{ zh.name.todos }}</h1>
      <IconButton icon="refresh" :name="zh.name.refresh" :disabled="busy" @click="refresh" />
    </header>

    <div class="add-row">
      <a-input v-model:value="newTitle" class="title-input" :placeholder="zh.ph.todo" :aria-label="zh.name.todos"
               @press-enter="add" />
      <a-date-picker v-model:value="newDate" class="date-input" value-format="YYYY-MM-DD"
                     :placeholder="zh.ph.remindDate" :aria-label="zh.name.remindDate" />
      <a-time-picker v-model:value="newTime" class="time-input" format="HH:mm" value-format="HH:mm"
                     :allow-clear="false" :placeholder="zh.ph.remindTime" :aria-label="zh.name.remindTime" />
      <a-button type="primary" :disabled="busy" @click="add">{{ zh.name.addTodo }}</a-button>
    </div>

    <div ref="treeEl" class="tree panel" tabindex="0" @keydown="onTreeKey">
      <table>
        <thead>
          <tr>
            <th>{{ zh.name.todos }}</th>
            <th class="when">{{ zh.name.colRemind }}</th>
            <th class="kind">{{ zh.name.colSource }}</th>
          </tr>
        </thead>
        <tbody v-for="g in groups" :key="g.key">
          <tr class="group-row">
            <td colspan="3">{{ zh.data.groupCount(g.name, g.rows.length) }}</td>
          </tr>
          <tr
            v-for="t in g.rows"
            :key="t.key"
            class="todo-row"
            :data-key="t.key"
            :class="{ on: t.key === selected, done: t.done }"
            @click="pickRow(t)"
            @dblclick="onDouble(t)"
            @contextmenu.prevent="onContext($event, t)"
          >
            <td :title="t.detail || t.title" data-kind="data">
              <div class="title-cell">
                <a-checkbox v-if="canToggle(t)" :checked="t.done" :disabled="busy" :aria-label="t.title" tabindex="-1"
                            @click.stop @change="(e: any) => toggle(t, e.target.checked)" />
                <span class="todo-title">{{ t.title }}</span>
              </div>
            </td>
            <td class="when">{{ t.remind_at }}</td>
            <td class="kind">{{ t.kind_zh }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="keys">
      <a-button :disabled="!remindSelected || busy" @click="openEdit()">{{ zh.name.edit }}</a-button>
      <a-button danger :disabled="!editableSelected || busy" @click="remove()">{{ zh.name.delete }}</a-button>
      <a-button :disabled="!anyDoneEditable || busy" @click="clearDone">{{ zh.name.clearDone }}</a-button>
    </div>
    <div class="note" data-kind="data">{{ noteText }}</div>
    <div class="result-line" :class="{ bad }" role="status">{{ result }}</div>

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menuItems"
                 @pick="onMenu" @close="menu.open = false" />

    <a-modal :open="!!editing" :title="zh.name.editTodo" :mask-closable="false" :width="440"
             @cancel="editing = null">
      <div class="edit-body">
        <a-input v-model:value="editTitle" :placeholder="zh.ph.todo" :aria-label="zh.name.todos"
                 :disabled="!editing?.can_edit" @press-enter="saveEdit" />
        <div class="edit-when">
          <a-date-picker v-model:value="editDate" class="date-input" value-format="YYYY-MM-DD"
                         :placeholder="zh.ph.remindDate" :aria-label="zh.name.remindDate" />
          <a-time-picker v-model:value="editTime" class="time-input" format="HH:mm" value-format="HH:mm"
                         :allow-clear="false" :placeholder="zh.ph.remindTime" :aria-label="zh.name.remindTime" />
        </div>
      </div>
      <template #footer>
        <a-button type="primary" :disabled="busy" @click="saveEdit">{{ zh.name.save }}</a-button>
        <a-button @click="editing = null">{{ zh.name.cancel }}</a-button>
      </template>
    </a-modal>
  </div>
</template>

<style scoped>
.todos {
  height: 100%;
  box-sizing: border-box;
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.page-title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
  flex: 1;
}

.add-row {
  display: flex;
  gap: 6px;
  align-items: center;
}

.title-input {
  flex: 3;
}

.date-input {
  flex: 1;
  min-width: 150px;
}

.time-input {
  width: 110px;
}

.tree {
  flex: 1;
  min-height: 0;
  overflow: auto;
  outline: none;
}

.tree:focus-visible {
  box-shadow: inset 0 0 0 2px var(--accent-primary);
}

table {
  width: 100%;
  border-collapse: collapse;
}

th {
  position: sticky;
  top: 0;
  background: var(--table-header);
  color: var(--text-secondary);
  font-weight: 600;
  text-align: left;
  padding: 6px 12px;
  border-bottom: 1px solid var(--border-subtle);
  z-index: 1;
}

td {
  padding: 4px 12px;
  height: 30px;
  border-bottom: 1px solid var(--border-subtle);
}

.when {
  width: 170px;
  white-space: nowrap;
}

.kind {
  width: 80px;
  white-space: nowrap;
  color: var(--text-secondary);
}

.group-row td {
  font-weight: 600;
  background: var(--table-rowAlt);
}

.todo-row {
  cursor: default;
}

.todo-row:hover {
  background: var(--bg-hover);
}

.todo-row.on {
  background: var(--table-sel);
}

.title-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.todo-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.todo-row.done .todo-title {
  color: var(--text-hint);
}

.keys {
  display: flex;
  gap: 6px;
}

.note {
  min-height: 1.5em;
  color: var(--text-secondary);
}

.edit-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.edit-when {
  display: flex;
  gap: 6px;
}
</style>
