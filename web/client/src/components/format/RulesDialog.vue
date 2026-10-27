<!-- 「转换规则」小窗（2026-10-27 网页版第 5 期），照电脑版 activity/format_rules_window.py：只列眼前这一条转换会带的那几条规则
     （哪一组 / 状态 / 标题，选中一条下面摆它的正文），右上角「下一次会带 N 条规则（M 字）」；不经过 AI、不带规则的那几种只摆一句事实，
     这一条本身转不了时摆那一句原因。挑哪几条是 bll/knowledge/assemble.rules_for（装配同一份判据），带哪一类是 bll/formats/planner。
     规则在这里只看：写新规则、改、确认、驳回都到知识库「AI 规矩」那一页做。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'

export interface RuleRow { title: string; body: string; group: string; status: string; carried: boolean; owner: string }

const props = defineProps<{
  open: boolean
  title: string
  said: string
  rules: RuleRow[]
  countLine: string
  over: boolean
  columns: string[]
  tabs: { key: string; label: string }[]
}>()
const emit = defineEmits<{ (e: 'close'): void }>()

const tab = ref<'mine' | 'shared'>('shared')
const picked = ref(-1)

watch(() => props.open, (open) => {
  if (!open) return
  tab.value = props.rules.some((r) => r.owner === 'mine') ? 'mine' : 'shared'
  picked.value = -1
})

const shown = computed(() => props.rules.filter((r) => r.owner === tab.value))
const current = computed(() => (picked.value >= 0 ? shown.value[picked.value] : null))
</script>

<template>
  <a-modal :open="open" :title="title" :footer="null" centered width="min(860px, 94vw)" destroy-on-close @cancel="emit('close')">
    <div v-if="said" class="said" role="status">{{ said }}</div>
    <template v-else>
      <div class="bar">
        <a-radio-group v-model:value="tab" size="small" @change="picked = -1">
          <a-radio-button v-for="t in tabs" :key="t.key" :value="t.key">{{ t.label }}</a-radio-button>
        </a-radio-group>
        <span class="count" :class="{ over }" data-kind="data">{{ countLine }}</span>
      </div>
      <div class="list">
        <table>
          <thead><tr><th v-for="c in columns" :key="c">{{ c }}</th></tr></thead>
          <tbody>
            <tr v-for="(r, i) in shown" :key="i" :class="{ on: i === picked, off: !r.carried }" @click="picked = i">
              <td data-kind="data">{{ r.group }}</td>
              <td data-kind="data">{{ r.status }}</td>
              <td data-kind="data">{{ r.title }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <pre v-if="current" class="body" data-kind="data">{{ current.body }}</pre>
    </template>
  </a-modal>
</template>

<style scoped>
.said {
  padding: 12px 0;
}

.bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
}

.count {
  margin-left: auto;
  color: var(--text-secondary);
}

.count.over {
  color: var(--state-warn);
}

.list {
  max-height: 40vh;
  overflow: auto;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
}

table {
  width: 100%;
  border-collapse: collapse;
}

th {
  position: sticky;
  top: 0;
  background: var(--table-header);
  text-align: left;
  padding: 4px 8px;
}

td {
  padding: 4px 8px;
}

tr.on td {
  background: var(--table-sel);
}

tr.off td {
  color: var(--text-hint);
}

.body {
  margin: 8px 0 0;
  padding: 10px 12px;
  max-height: 30vh;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: inherit;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
}
</style>
