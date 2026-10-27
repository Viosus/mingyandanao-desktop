<!-- 逐格核对识别结果（2026-10-27 网页版第 5 期），照电脑版 format_activity._ensure_review_dialog：抬头（哪份文件、读出了什么、
     自检查出几行有问题，数据）、一张表（「入库」那一列勾选 + 料单的那几列，改一格当场复检）、下面一行问题清单。
     有问题的行勾不上（服务端回那一句原因）；点「用勾上的行转」交回 true，「取消」交回 false。料单表只会是 Excel 逐格读出来的那一张，
     没有原图那一半（电脑版那一栏对 Excel 料单本来就是空的）。 -->
<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, errorText } from '../../api'

interface TableRow { selected: boolean; issues: string[]; cells: Record<string, string> }
interface TablePayload {
  head: string
  columns: { key: string; label: string }[]
  check_column: string
  rows: TableRow[]
  issues: string
}

const props = defineProps<{ open: boolean; title: string; ok: string; cancel: string }>()
const emit = defineEmits<{ (e: 'done', yes: boolean): void; (e: 'said', text: string): void }>()

const table = ref<TablePayload | null>(null)
const why = ref('')
const editing = ref<{ row: number; key: string; value: string } | null>(null)

watch(() => props.open, async (open) => {
  if (!open) return
  why.value = ''
  try {
    table.value = await api<TablePayload>('format/table')
  } catch (err) {
    why.value = errorText(err)
  }
}, { immediate: true })

async function post(body: Record<string, unknown>) {
  try {
    const got = await api<TablePayload & { said?: string }>('format/table/cell', { method: 'POST', body })
    table.value = got
    if (got.said) emit('said', got.said)
  } catch (err) {
    emit('said', errorText(err))
  }
}

function tick(row: number, ev: Event) {
  void post({ row, checked: (ev.target as HTMLInputElement).checked })
}

function startEdit(row: number, key: string) {
  editing.value = { row, key, value: table.value?.rows[row]?.cells[key] ?? '' }
}

async function commit() {
  const e = editing.value
  editing.value = null
  if (!e || (table.value?.rows[e.row]?.cells[e.key] ?? '') === e.value) return
  await post({ row: e.row, key: e.key, value: e.value })
}
</script>

<template>
  <a-modal :open="open" :title="title" :footer="null" centered :width="'94vw'" destroy-on-close @cancel="emit('done', false)">
    <div class="head" data-kind="data">{{ why || table?.head }}</div>
    <div class="grid">
      <table v-if="table">
        <thead>
          <tr>
            <th>{{ table.check_column }}</th>
            <th v-for="c in table.columns" :key="c.key">{{ c.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(r, i) in table.rows" :key="i" :class="{ bad: r.issues.length }" :title="r.issues.join('；')">
            <td class="check"><input type="checkbox" :checked="r.selected" :aria-label="table.check_column"
                                     @change="(ev: Event) => tick(i, ev)" /></td>
            <td v-for="c in table.columns" :key="c.key" data-kind="data" @dblclick="startEdit(i, c.key)">
              <input v-if="editing && editing.row === i && editing.key === c.key" v-model="editing.value" class="cell"
                     :aria-label="c.label" autofocus @blur="commit" @keydown.enter="commit" @keydown.esc="editing = null" />
              <span v-else>{{ r.cells[c.key] }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="issues" data-kind="data">{{ table?.issues }}</div>
    <div class="keys">
      <a-button type="primary" @click="emit('done', true)">{{ ok }}</a-button>
      <a-button @click="emit('done', false)">{{ cancel }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.head {
  margin-bottom: 8px;
}

.grid {
  max-height: 64vh;
  overflow: auto;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
}

table {
  border-collapse: collapse;
  width: 100%;
}

th {
  position: sticky;
  top: 0;
  background: var(--table-header);
  text-align: left;
  padding: 4px 8px;
  border-bottom: 1px solid var(--border-subtle);
  white-space: nowrap;
}

td {
  padding: 2px 8px;
  white-space: nowrap;
}

tr:nth-child(even) td {
  background: var(--table-rowAlt);
}

tr.bad td {
  color: var(--state-error);
}

.check {
  text-align: center;
}

.cell {
  width: 100%;
  min-width: 60px;
}

.issues {
  margin: 8px 0;
  color: var(--text-secondary);
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
