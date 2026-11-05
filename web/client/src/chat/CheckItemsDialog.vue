<!-- 对话里文件卡片上的「核对项」那一扇（2026-11-05 对齐电脑版 ui/widgets/file_drop.py → ui/widgets/check_items_dialog.py）。
     摆法与判据同核对页那一扇（pages/CheckPage.vue 的 openItems / itemsOk）：
     - 上面一排勾选框是这份文件里有的样子（普通表格是它的列名），缺省全勾 = 样样都核；
     - 下面一张表是读出来的一行一行，第一列勾选，缺省全勾 = 每一片都核；「搜索」只把行筛给人看，「全选」「全不选」管眼前筛出来的那几行；
     - 「确定」才算数，「取消」什么都不改。全勾的那一格交空（= 不限）。
     窗上只有名字（铁律 12），名字由服务端照电脑版 bll/check/focus 交（chat/meta 的 focus）。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Catalog, ItemPick } from '../pages/checkState'
import type { FocusMeta } from './chatTypes'

const props = defineProps<{ open: boolean; name: string; catalog: Catalog | null; pick: ItemPick | null; focus: FocusMeta | null }>()
const emit = defineEmits<{ (e: 'pick', pick: ItemPick | null): void; (e: 'close'): void }>()

const search = ref('')
const options = ref<{ key: string; label: string; on: boolean }[]>([])
const rows = ref<{ key: string; cells: string[]; on: boolean }[]>([])

const title = computed(() => {
  const head = props.focus?.items_title || ''
  return props.name ? `${head} · ${props.name}` : head
})

watch(() => props.open, (open) => {
  if (!open) return
  search.value = ''
  const cat = props.catalog
  const f = props.focus
  if (!cat || !f) {
    options.value = []
    rows.value = []
    return
  }
  const byColumn = cat.kind === 'table'
  const want = new Set(byColumn ? props.pick?.columns ?? [] : props.pick?.aspects ?? [])
  options.value = (byColumn ? cat.columns.filter((c) => c !== cat.key_header).map((c) => ({ key: c, label: c }))
    : cat.aspects.filter((a) => f.aspects[a]).map((a) => ({ key: a, label: f.aspects[a] })))
    .map((o) => ({ ...o, on: !want.size || want.has(o.key) }))
  const picked = new Set((props.pick?.items ?? []).map((k) => k.toLowerCase()))
  rows.value = cat.rows.map((r) => ({ ...r, on: !picked.size || picked.has(r.key.toLowerCase()) }))
}, { immediate: true })

const shownRows = computed(() => {
  const want = search.value.trim().toLowerCase()
  return rows.value.filter((r) => !want || r.cells.join(' ').toLowerCase().includes(want))
})

function setAll(on: boolean) {
  for (const r of shownRows.value) r.on = on
}

function ok() {
  const cat = props.catalog
  if (!cat) {
    emit('close')
    return
  }
  const keys = Array.from(new Set(rows.value.map((r) => r.key)))
  const on = Array.from(new Set(rows.value.filter((r) => r.on).map((r) => r.key)))
  const checked = options.value.filter((o) => o.on).map((o) => o.key)
  const limited = checked.length && checked.length < options.value.length ? checked : []
  const pick: ItemPick = { items: on.length && on.length < keys.length ? on : [], aspects: [], columns: [] }
  if (cat.kind === 'table') pick.columns = limited
  else pick.aspects = limited
  emit('pick', pick.items.length || pick.aspects.length || pick.columns.length ? pick : null)
}
</script>

<template>
  <a-modal :open="open" :title="title" :footer="null" centered destroy-on-close width="760px" @cancel="emit('close')">
    <div v-if="options.length" class="item-aspects">
      <a-checkbox v-for="o in options" :key="o.key" v-model:checked="o.on">{{ o.label }}</a-checkbox>
    </div>
    <template v-if="rows.length">
      <a-input v-model:value="search" class="item-search" :placeholder="focus?.search" allow-clear />
      <div class="item-table" role="table">
        <div class="item-row head" role="row">
          <span class="item-check" />
          <span v-for="h in catalog?.show ?? []" :key="h">{{ h }}</span>
        </div>
        <label v-for="(r, k) in shownRows" :key="`${r.key}-${k}`" class="item-row" role="row" data-kind="data">
          <span class="item-check"><a-checkbox v-model:checked="r.on" /></span>
          <span v-for="(c, j) in r.cells" :key="j">{{ c }}</span>
        </label>
      </div>
    </template>
    <div class="keys">
      <template v-if="rows.length">
        <a-button @click="setAll(true)">{{ focus?.all_on }}</a-button>
        <a-button @click="setAll(false)">{{ focus?.all_off }}</a-button>
        <span class="item-count" data-kind="data">{{ rows.filter((r) => r.on).length }} / {{ rows.length }}</span>
      </template>
      <span class="grow" />
      <a-button @click="emit('close')">{{ focus?.cancel }}</a-button>
      <a-button type="primary" @click="ok">{{ focus?.ok }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.item-aspects {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin-bottom: 8px;
}

.item-search {
  margin-bottom: 6px;
}

.item-table {
  max-height: 50vh;
  overflow: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
}

.item-row {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(64px, 1fr);
  grid-template-columns: 32px;
  gap: 6px;
  padding: 3px 8px;
  align-items: center;
  cursor: pointer;
}

.item-row.head {
  position: sticky;
  top: 0;
  background: var(--table-header);
  color: var(--text-secondary);
  cursor: default;
}

.item-row span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-count {
  color: var(--text-secondary);
  align-self: center;
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}

.keys .grow {
  flex: 1;
}
</style>
