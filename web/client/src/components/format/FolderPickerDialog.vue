<!-- 挑云文件夹（= 一单）（2026-10-27 网页版第 5 期），照电脑版 ui/widgets/order_picker_dialog.py（给了 skip_text 那一种）：
     一格「搜索」、一列订单（资源页正开着的那一单先高亮）、三颗键「取消」「不选文件夹」「打开这个文件夹」。回车 = 就用高亮的那一单。
     首页「导出合同」「图纸信息提取」「导出订单」用：挑了一单交回 {kind: 'picked', id}，不选交回 {kind: 'skip'}，取消交回 null。
     整理页「放进云文件夹」（2026-11-02）带 mode="pack"：第三颗键叫「新建文件夹」（服务端交回空串时不摆——只看收集完全的账号不能新建），
     点了交回 {kind: 'skip'}，第四个参数是服务端那一份（含新建那一扇的几格、客户名册）。
     首页会话框「收入文件夹」的「追加进已有」（2026-11-05）带 `url`="resources/into_folder"：服务端交回的第三颗键空着、不摆
     （新建是菜单里另一项，同电脑版 home_activity._ask_folder）——那条路不经过整理页（岗位用不了整理照样能收）。
     字与每一行的写法全是服务端照电脑版给的（bll/widgets/format_text）。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, errorText } from '../../api'
import { zh } from '../../locale/zh-CN'

interface Folders {
  title: string
  confirm: string
  skip: string
  cancel: string
  empty: string
  no_match: string
  cancelled: string
  rows: { id: number; label: string; hay: string }[]
  current: number | null
  why?: string
  /** mode=pack 时才有：新建那一扇（标题、确认键、几格、客户名册、今天） */
  new?: {
    title: string
    ok: string
    customers: string[]
    today: string
    fields: { key: string; label: string; date: boolean; check?: boolean }[]
  }
}

export type FolderWords = Folders

const props = defineProps<{ open: boolean; what: string; current: number | null; mode?: string; url?: string }>()
const emit = defineEmits<{
  (e: 'done', got: { kind: 'picked'; id: number } | { kind: 'skip' } | null, said: string, data?: Folders | null): void
}>()

const data = ref<Folders | null>(null)
const key = ref('')
const on = ref<number | null>(null)
const why = ref('')

watch(() => props.open, async (open) => {
  if (!open) return
  key.value = ''
  why.value = ''
  data.value = null
  try {
    const q = new URLSearchParams({ what: props.what })
    if (props.current !== null) q.set('current', String(props.current))
    if (props.mode) q.set('mode', props.mode)
    data.value = await api<Folders>(`${props.url || 'format/folders'}?${q.toString()}`)
    if (data.value.why) why.value = data.value.why
    on.value = props.current !== null && data.value.rows.some((r) => r.id === props.current)
      ? props.current : (data.value.rows[0]?.id ?? null)
  } catch (err) {
    why.value = errorText(err)
  }
})

const shown = computed(() => {
  const needle = key.value.trim().toLowerCase()
  const rows = data.value?.rows ?? []
  return needle ? rows.filter((r) => r.hay.toLowerCase().includes(needle)) : rows
})

const emptyText = computed(() => {
  if (why.value) return why.value
  if (!data.value) return ''
  if (!data.value.rows.length) return data.value.empty
  if (!shown.value.length) return data.value.no_match.replace('{key}', key.value.trim())
  return ''
})

watch(shown, (rows) => {
  if (rows.length && !rows.some((r) => r.id === on.value)) on.value = rows[0].id
})

function ok() {
  if (on.value === null || !shown.value.some((r) => r.id === on.value)) return
  emit('done', { kind: 'picked', id: on.value }, '', data.value)
}

function cancel() {
  emit('done', null, why.value || data.value?.cancelled || '')
}
</script>

<template>
  <a-modal :open="open" :title="data?.title || ''" :footer="null" centered destroy-on-close @cancel="cancel">
    <a-input v-model:value="key" :placeholder="zh.ph.search" :aria-label="zh.name.search" @press-enter="ok" />
    <ul class="rows">
      <li v-for="r in shown" :key="r.id" :class="{ on: r.id === on }" data-kind="data" @click="on = r.id" @dblclick="ok">
        {{ r.label }}
      </li>
    </ul>
    <div v-if="emptyText" class="empty" role="status">{{ emptyText }}</div>
    <div class="keys">
      <a-button @click="cancel">{{ data?.cancel }}</a-button>
      <a-button v-if="data?.skip" @click="emit('done', { kind: 'skip' }, '', data)">{{ data?.skip }}</a-button>
      <a-button type="primary" :disabled="on === null || !shown.length" @click="ok">{{ data?.confirm }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.rows {
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
  max-height: 50vh;
  overflow: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
}

.rows li {
  padding: 4px 10px;
  cursor: pointer;
  user-select: none;
}

.rows li.on {
  background: var(--table-sel);
}

.empty {
  margin-top: 8px;
  color: var(--text-secondary);
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}
</style>
