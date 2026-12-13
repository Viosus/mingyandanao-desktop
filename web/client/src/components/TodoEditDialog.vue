<!-- 「改待办」小窗（2026-12-12 从 pages/TodosPage.vue 挪出来，首页那一条与「待办」页共用），照电脑版
     ui/widgets/todo_edit_dialog.py：内容 + 提醒日期 + 提醒时刻；日期清掉 = 不提醒；AI 提的（`can_edit` 为假）内容那一格灰着、只改提醒。
     2026-12-12 用户第 7 条「写了新的也不能修改」：首页点一条手写的待办原先等于勾掉它，现在开这一扇。
     本件只摆、只交回人填的那两样（`save(title, remind_at)`），写服务器由用它的那一页做。字只有名字（铁律 12）。 -->
<script setup lang="ts">
import { ref, watch } from 'vue'
import { zh } from '../locale/zh-CN'
import type { TodoItem } from '../types'

const DEFAULT_TIME = '09:00'

const props = defineProps<{ item: TodoItem | null; busy?: boolean }>()
const emit = defineEmits<{
  (e: 'save', title: string, remindAt: string): void
  (e: 'cancel'): void
}>()

const title = ref('')
const date = ref<string | undefined>(undefined)
const time = ref(DEFAULT_TIME)

watch(
  () => props.item,
  (item) => {
    if (!item) return
    title.value = item.title
    const [day, at] = (item.remind_at || '').split(' ')
    date.value = day || undefined
    time.value = at || DEFAULT_TIME
  },
  { immediate: true },
)

/** 日期 + 时刻 拼成提醒时间（`YYYY-MM-DD HH:MM`）；日期空着 = 不提醒 */
function remindFrom(day: string | undefined, at: string): string {
  return day ? `${day} ${at || DEFAULT_TIME}` : ''
}

function save() {
  emit('save', title.value.trim(), remindFrom(date.value, time.value))
}
</script>

<template>
  <a-modal :open="!!item" :title="zh.name.editTodo" :mask-closable="false" :width="440" @cancel="emit('cancel')">
    <div class="edit-body">
      <a-input v-model:value="title" :placeholder="zh.ph.todo" :aria-label="zh.name.todos"
               :disabled="!item?.can_edit" @press-enter="save" />
      <div class="edit-when">
        <a-date-picker v-model:value="date" class="date-input" value-format="YYYY-MM-DD"
                       :placeholder="zh.ph.remindDate" :aria-label="zh.name.remindDate" />
        <a-time-picker v-model:value="time" class="time-input" format="HH:mm" value-format="HH:mm"
                       :allow-clear="false" :placeholder="zh.ph.remindTime" :aria-label="zh.name.remindTime" />
      </div>
    </div>
    <template #footer>
      <a-button type="primary" :disabled="busy" @click="save">{{ zh.name.save }}</a-button>
      <a-button @click="emit('cancel')">{{ zh.name.cancel }}</a-button>
    </template>
  </a-modal>
</template>

<style scoped>
.edit-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.edit-when {
  display: flex;
  gap: 6px;
}

.date-input {
  flex: 1;
  min-width: 150px;
}

.time-input {
  width: 110px;
}
</style>
