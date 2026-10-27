<!-- 「详细信息」表格（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/details_table.py：无格线、隔行色、表头只有一条底边；
     列名与每一格都是服务端交的（同卡片同一份行、同一个顺序）；选中、双击、右键同卡片网格（composables/selection.ts）。
     数字那几列（大小）右对齐；格子放不下就省略，悬停是那一格的全文（数据）。 -->
<script setup lang="ts">
withDefaults(defineProps<{
  columns: string[]
  rows: { id: number | string; values: string[] }[]
  selected: (number | string)[]
  numberColumns?: number[]
  emptyText?: string
  /** 行能不能按住拖出去（文件那一张：拖到桌面 = 下载） */
  dragOut?: boolean
}>(), { numberColumns: () => [], emptyText: '', dragOut: false })

const emit = defineEmits<{
  (e: 'pick', key: any, ev: MouseEvent): void
  (e: 'open', id: any): void
  (e: 'menu', ev: MouseEvent, id: any): void
  (e: 'clear'): void
  (e: 'dragout', ev: DragEvent, id: any): void
}>()
</script>

<template>
  <div class="details" @click.self="emit('clear')" @contextmenu.self.prevent="emit('menu', $event, null)">
    <table>
      <thead>
        <tr>
          <th v-for="(c, i) in columns" :key="c" :class="{ num: numberColumns.includes(i) }">{{ c }}</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="row.id"
          :class="{ on: selected.includes(row.id) }"
          :data-card-key="row.id"
          :draggable="dragOut"
          @dragstart="(ev: DragEvent) => emit('dragout', ev, row.id)"
          @click="(ev: MouseEvent) => emit('pick', row.id, ev)"
          @dblclick="emit('open', row.id)"
          @contextmenu.prevent="(ev: MouseEvent) => emit('menu', ev, row.id)"
        >
          <td v-for="(v, i) in row.values" :key="i" :class="{ num: numberColumns.includes(i) }" :title="v"
              data-kind="data">{{ v }}</td>
        </tr>
      </tbody>
    </table>
    <div v-if="!rows.length && emptyText" class="empty" data-kind="data">{{ emptyText }}</div>
  </div>
</template>

<style scoped>
.details {
  min-height: 100%;
  background: var(--bg-panel);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  overflow: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  table-layout: auto;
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
  white-space: nowrap;
  z-index: 1;
}

td {
  height: 30px;
  padding: 0 12px;
  max-width: 480px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  user-select: none;
}

tbody tr:nth-child(even) {
  background: var(--table-rowAlt);
}

tbody tr:hover {
  background: var(--bg-hover);
}

tbody tr.on {
  background: var(--table-sel);
}

.num {
  text-align: right;
}

.empty {
  padding: 40px 0;
  text-align: center;
  color: var(--text-hint);
}
</style>
