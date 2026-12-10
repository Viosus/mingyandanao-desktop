<!-- 「有几格没读出来，就这样出吗？」（2026-10-27 网页版第 5 期），照电脑版 ui/widgets/missing_info_dialog.py：
     问题 + 对象名、每一格一行（名字后面带「（按你记下的）」「（本厂缺省）」这类值从哪儿来的数据）、两遍不一样的那几格是能自己写的下拉
     （下拉里是两遍各自的值，编辑框照旧空着开、一个都不替人选）、能记的那几格旁边「以后都这样」、日期格能点月历、还有几格没列出来那一句。
     「就这样出」交回 {filled, keep}（空着的格不交——空与没填是一回事）；「先不出」交回 {cancel: true}。字全是服务端照电脑版给的。 -->
<script setup lang="ts">
import { reactive, watch } from 'vue'
import DateText from '../DateText.vue'

export interface MissingRow {
  key: string
  label: string
  name: string
  value: string
  choices: string[]
  rememberable: boolean
  remembered: boolean
  date: boolean
}

export interface MissingPage {
  index: number
  window: string
  question: string
  rows: MissingRow[]
  more: string
  ok: string
  cancel: string
  remember: string
}

const props = defineProps<{ open: boolean; page: MissingPage | null }>()
const emit = defineEmits<{ (e: 'done', answer: { cancel?: boolean; filled?: Record<string, string>; keep?: Record<string, boolean> }): void }>()

const values = reactive<Record<string, string>>({})
const keep = reactive<Record<string, boolean>>({})

watch(() => [props.open, props.page], () => {
  for (const k of Object.keys(values)) delete values[k]
  for (const k of Object.keys(keep)) delete keep[k]
  for (const r of props.page?.rows ?? []) {
    values[r.key] = r.value || ''
    keep[r.key] = !!r.remembered
  }
}, { immediate: true })

function ok() {
  const filled: Record<string, string> = {}
  for (const [k, v] of Object.entries(values)) if (String(v || '').trim()) filled[k] = String(v).trim()
  emit('done', { filled, keep: { ...keep } })
}
</script>

<template>
  <a-modal :open="open" :title="page?.window" :footer="null" centered destroy-on-close @cancel="emit('done', { cancel: true })">
    <div class="question" data-kind="data">{{ page?.question }}</div>
    <div class="rows">
      <div v-for="r in page?.rows ?? []" :key="r.key" class="row">
        <label class="name" data-kind="data">{{ r.label }}</label>
        <a-auto-complete v-if="r.choices.length" v-model:value="values[r.key]" class="field" :aria-label="r.name"
                         :options="r.choices.map((c) => ({ value: c }))" />
        <DateText v-else-if="r.date" v-model:value="values[r.key]" class="field" :label="r.name" />
        <a-input v-else v-model:value="values[r.key]" class="field" :aria-label="r.name" />
        <a-checkbox v-if="r.rememberable" v-model:checked="keep[r.key]">{{ page?.remember }}</a-checkbox>
      </div>
    </div>
    <div v-if="page?.more" class="more" data-kind="data">{{ page.more }}</div>
    <div class="keys">
      <a-button type="primary" @click="ok">{{ page?.ok }}</a-button>
      <a-button @click="emit('done', { cancel: true })">{{ page?.cancel }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.question {
  margin-bottom: 10px;
}

.rows {
  max-height: 56vh;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.row {
  display: grid;
  grid-template-columns: 9em 1fr auto;
  align-items: center;
  gap: 8px;
}

.field {
  width: 100%;
}

.more {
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
