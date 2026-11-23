<!-- 外协单的确认窗（2026-11-23 网页版跟上），照电脑版 ui/widgets/outsource_confirm_dialog.py：
     上面四格（外协厂家、外协工序、委托日期、交货日期），中间一种产品一组、一片一行——组那一行的勾管它下面全部的行、
     最右一格是这一种的单价；每一行带着工艺审核对它的结论与理由（数据，全文在悬停里）。工艺审核判外协的缺省勾着，
     人勾上 / 去掉的说了算；一行都没勾「确认」灰着。下面是已勾几行（数据）与备注。
     交回 {picked, defaults, head, prices}（bll/inbox/outsource_doc.apply_answer 认的样子）：抬头只交人动过的那几格
     （委托日期恒交），单价只交动过的；卖给客户的价不在这扇窗里。字全是服务端照电脑版给的（choice_payload），这里不抄。 -->
<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import DateText from './DateText.vue'

export interface OutsourceRow {
  key: string
  glass_no: string
  config: string
  height: string
  width: string
  qty: string
  review: string
  review_full: string
  status: string
  default: boolean
  picked: boolean
}

export interface OutsourceChoice {
  title: string
  confirm_label: string
  labels: Record<string, string>
  columns: Record<string, string>
  picked_shape: string
  no_name: string
  confirmed: boolean
  priced: boolean
  head: Record<string, string>
  prices: Record<string, string>
  rows: OutsourceRow[]
}

export interface OutsourceAnswer {
  picked: string[]
  defaults: string[]
  head: Record<string, string>
  prices: Record<string, string>
}

const props = defineProps<{ open: boolean; choice: OutsourceChoice | null; cancelLabel: string }>()
const emit = defineEmits<{ (e: 'done', answer: OutsourceAnswer): void; (e: 'close'): void }>()

const HEAD_KEYS = ['outsourcer', 'outsource_process', 'order_date', 'delivery_date', 'requirements']

const head = reactive<Record<string, string>>({})
const prices = reactive<Record<string, string>>({})
const ticked = ref<Set<string>>(new Set())

watch(() => [props.open, props.choice], () => {
  for (const k of Object.keys(head)) delete head[k]
  for (const k of Object.keys(prices)) delete prices[k]
  const c = props.choice
  for (const k of HEAD_KEYS) head[k] = String(c?.head?.[k] ?? '')
  for (const g of groupNames(c)) prices[g] = String(c?.prices?.[g] ?? '')
  ticked.value = new Set((c?.rows ?? []).filter((r) => r.picked).map((r) => r.key))
}, { immediate: true })

function groupNames(c: OutsourceChoice | null): string[] {
  const seen: string[] = []
  for (const r of c?.rows ?? []) if (!seen.includes(r.config)) seen.push(r.config)
  return seen
}

/** 一种产品一组（照第一次出现的先后） */
const groups = computed(() => groupNames(props.choice).map((config) => ({
  config, rows: (props.choice?.rows ?? []).filter((r) => r.config === config),
})))

const count = computed(() => ticked.value.size)
const countText = computed(() => (props.choice?.picked_shape ?? '').replace('{n}', String(count.value)))

function groupState(rows: OutsourceRow[]): { all: boolean; some: boolean } {
  const n = rows.filter((r) => ticked.value.has(r.key)).length
  return { all: n > 0 && n === rows.length, some: n > 0 && n < rows.length }
}

function setRow(key: string, on: boolean) {
  const next = new Set(ticked.value)
  if (on) next.add(key)
  else next.delete(key)
  ticked.value = next
}

function setGroup(rows: OutsourceRow[], on: boolean) {
  const next = new Set(ticked.value)
  for (const r of rows) {
    if (on) next.add(r.key)
    else next.delete(r.key)
  }
  ticked.value = next
}

function ok() {
  const c = props.choice
  if (!c || !count.value) return
  const changed: Record<string, string> = {}
  for (const k of HEAD_KEYS) {
    const now = k === 'requirements' ? head[k].replace(/\s+$/, '') : head[k].trim()
    const before = String(c.head?.[k] ?? '').replace(/\s+$/, '')
    if (now !== before || k === 'order_date') changed[k] = now
  }
  const priced: Record<string, string> = {}
  if (c.priced) {
    for (const [g, v] of Object.entries(prices)) {
      if (v.trim() !== String(c.prices?.[g] ?? '').trim()) priced[g] = v.trim()
    }
  }
  emit('done', {
    picked: c.rows.filter((r) => ticked.value.has(r.key)).map((r) => r.key),
    defaults: c.rows.filter((r) => r.default).map((r) => r.key),
    head: changed,
    prices: priced,
  })
}
</script>

<template>
  <a-modal :open="open" :title="choice?.title" :footer="null" centered width="960px" destroy-on-close
           @cancel="emit('close')">
    <div v-if="choice" class="outsource-confirm">
      <div class="head">
        <label class="name">{{ choice.labels.outsourcer }}</label>
        <a-input v-model:value="head.outsourcer" class="field" :aria-label="choice.labels.outsourcer" />
        <label class="name">{{ choice.labels.outsource_process }}</label>
        <a-input v-model:value="head.outsource_process" class="field" :aria-label="choice.labels.outsource_process" />
        <label class="name">{{ choice.labels.order_date }}</label>
        <a-date-picker class="field" :value="head.order_date || undefined" value-format="YYYY-MM-DD"
                       :aria-label="choice.labels.order_date" @change="(v: unknown) => (head.order_date = String(v || ''))" />
        <label class="name">{{ choice.labels.delivery_date }}</label>
        <DateText v-model:value="head.delivery_date" class="field" :label="choice.labels.delivery_date" />
      </div>
      <div class="rows">
        <table>
          <thead>
            <tr>
              <th class="no">{{ choice.columns.glass_no }}</th>
              <th class="num">{{ choice.columns.height }}</th>
              <th class="num">{{ choice.columns.width }}</th>
              <th class="num">{{ choice.columns.qty }}</th>
              <th>{{ choice.columns.review }}</th>
              <th v-if="choice.priced" class="price">{{ choice.columns.price }}</th>
            </tr>
          </thead>
          <tbody v-for="g in groups" :key="g.config">
            <tr class="group">
              <td :colspan="5">
                <a-checkbox :checked="groupState(g.rows).all" :indeterminate="groupState(g.rows).some"
                            @change="(ev: { target: { checked: boolean } }) => setGroup(g.rows, ev.target.checked)">
                  <span data-kind="data">{{ g.config || choice.no_name }}</span>
                </a-checkbox>
              </td>
              <td v-if="choice.priced" class="price">
                <a-input v-model:value="prices[g.config]" :aria-label="choice.columns.price" />
              </td>
            </tr>
            <tr v-for="r in g.rows" :key="r.key">
              <td class="no">
                <a-checkbox :checked="ticked.has(r.key)"
                            @change="(ev: { target: { checked: boolean } }) => setRow(r.key, ev.target.checked)">
                  <span data-kind="data">{{ r.glass_no }}</span>
                </a-checkbox>
              </td>
              <td class="num" data-kind="data">{{ r.height }}</td>
              <td class="num" data-kind="data">{{ r.width }}</td>
              <td class="num" data-kind="data">{{ r.qty }}</td>
              <td class="review" data-kind="data" :title="r.review_full">{{ r.review }}</td>
              <td v-if="choice.priced" />
            </tr>
          </tbody>
        </table>
      </div>
      <div class="count" data-kind="data">{{ countText }}</div>
      <label class="name">{{ choice.labels.requirements }}</label>
      <a-textarea v-model:value="head.requirements" :rows="4" :aria-label="choice.labels.requirements" />
      <div class="keys">
        <span class="gap" />
        <a-button type="primary" :disabled="!count" @click="ok">{{ choice.confirm_label }}</a-button>
        <a-button @click="emit('close')">{{ cancelLabel }}</a-button>
      </div>
    </div>
  </a-modal>
</template>

<style scoped>
.outsource-confirm {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.head {
  display: grid;
  grid-template-columns: auto 1fr auto 1fr;
  gap: 8px;
  align-items: center;
}

.name {
  color: var(--text-secondary);
  white-space: nowrap;
}

.field {
  min-width: 0;
  width: 100%;
}

.rows {
  max-height: 46vh;
  overflow: auto;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
}

.rows table {
  width: 100%;
  border-collapse: collapse;
}

.rows th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--table-header);
  color: var(--text-secondary);
  font-weight: 400;
  text-align: left;
  padding: 6px 8px;
  white-space: nowrap;
}

.rows td {
  padding: 4px 8px;
  border-top: 1px solid var(--border-subtle);
}

.rows tr.group td {
  font-weight: 700;
}

.rows td.no {
  padding-left: 28px;
}

.rows .num {
  text-align: right;
  white-space: nowrap;
}

.rows .price {
  width: 140px;
}

.rows td.review {
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.count {
  color: var(--text-secondary);
}

.keys {
  display: flex;
  gap: 8px;
}

.gap {
  flex: 1;
}
</style>
