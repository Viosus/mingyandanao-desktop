<!-- 设置 →「价目表」那一组（2026-10-27 网页版第 6 期），照电脑版 activity/price_books_panel.py：
     - 价目表下拉 + 四颗建表键（从合同建表 / 从料单建表 / 导入成本模型价表 / 新建空表），两行两列；
       设置页里没有「当前单」：从合同 / 从料单建表先挑一单（订单名册同资源页那一份）；
     - 「基价」「加价规则」两段，各一排输入框 + 添加 / 删除选中 + 一张表（删除选中只给管理员，灰着不说为什么）；
     - 成本模型那本只给管理员看（下拉里不摆、规则表里那几格不摆）；导入成本模型价表要管理员；
     - 看不到价的账号进来只摆那一句没权限，一个数都不摆。
     名字、列名、每一格、添加之前查什么全是服务端照 bll/pricing/books 同一份给的；结果一句交给设置页底下那一行（`say`）。 -->
<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { api, errorText } from '../api'
import { orderPicker } from '../composables/resourceActions'
import { askChoice } from '../dialogs'
import type { PriceMeta, PricePayload } from '../quoteTypes'
import DetailsTable from './DetailsTable.vue'

const props = defineProps<{ tab?: string }>()
const emit = defineEmits<{ (e: 'say', text: string, bad: boolean): void }>()

const meta = ref<PriceMeta | null>(null)
const denied = ref('')
const data = ref<PricePayload | null>(null)
const bookId = ref<number | null>(null)
const current = ref('items')
const busy = ref(false)
const itemSel = ref<number[]>([])
const ruleSel = ref<number[]>([])
const item = ref<Record<string, string | number | null>>({})
const rule = ref<Record<string, string | number | null>>({ kind: '' })

const names = computed(() => meta.value?.names ?? {})
const NUMBER_FIELDS = ['thickness_mm', 'unit_price', 'area_min_m2', 'area_max_m2', 'min_charge_m2']

function say(text: string, bad = false) {
  emit('say', text, bad)
}

function take(p: PricePayload) {
  data.value = p
  bookId.value = p.book_id
  itemSel.value = itemSel.value.filter((id) => p.items.some((r) => r.id === id))
  ruleSel.value = ruleSel.value.filter((id) => p.rules.some((r) => r.id === id))
  if (p.result !== undefined && p.result !== '') say(p.result, Boolean(p.bad))
}

async function load(id: number | null = bookId.value) {
  try {
    take(await api<PricePayload>(`prices/books${id !== null ? `?book_id=${id}` : ''}`))
  } catch (err) {
    say(errorText(err), true)
  }
}

async function post(path: string, body: Record<string, unknown>): Promise<PricePayload | null> {
  busy.value = true
  try {
    const p = await api<PricePayload>(path, { method: 'POST', body })
    take(p)
    return p
  } catch (err) {
    say(errorText(err), true)
    return null
  } finally {
    busy.value = false
  }
}

function onBook(id: number) {
  itemSel.value = []
  ruleSel.value = []
  void load(id)
}

async function seed(kind: 'contract' | 'material') {
  const p = await orderPicker()
  if (!('orders' in p)) {
    say(p.text, true)
    return
  }
  const got = await askChoice({
    title: names.value.pick_title || '',
    prompt: '',
    options: p.orders.map((o) => ({ key: String(o.id), label: o.label })),
    ok: names.value.pick_ok || '',
  })
  if (got === null) return
  const oid = Number(got)
  if (!Number.isInteger(oid)) return
  if (await post('prices/seed', { kind, order_id: oid })) current.value = 'items'
}

async function seedCost() {
  await post('prices/seed', { kind: 'cost' })
}

async function newBook() {
  if (await post('prices/new-book', {})) current.value = 'items'
}

function numberOf(v: string | number | null | undefined): number {
  const n = Number(v ?? 0)
  return Number.isFinite(n) ? n : 0
}

async function addItem() {
  const body: Record<string, unknown> = { book_id: bookId.value }
  for (const f of meta.value?.item_fields ?? []) {
    body[f.key] = NUMBER_FIELDS.includes(f.key) ? numberOf(item.value[f.key]) : String(item.value[f.key] ?? '')
  }
  const p = await post('prices/items', body)
  if (p && !p.bad) item.value = {}
}

async function addRule() {
  const p = await post('prices/rules', {
    book_id: bookId.value, name: String(rule.value.name ?? ''), kind: String(rule.value.kind ?? ''),
    amount: numberOf(rule.value.amount), trigger: String(rule.value.trigger ?? ''),
  })
  if (p && !p.bad) rule.value = { kind: rule.value.kind }
}

async function removeSelected(table: 'price_items' | 'price_rules') {
  const ids = table === 'price_items' ? itemSel.value : ruleSel.value
  const p = await post('prices/delete', { table, ids, book_id: bookId.value })
  if (p) {
    if (table === 'price_items') itemSel.value = []
    else ruleSel.value = []
  }
}

function pickRow(which: 'items' | 'rules', id: number, ev: MouseEvent) {
  const sel = which === 'items' ? itemSel : ruleSel
  if (ev.ctrlKey || ev.metaKey) sel.value = sel.value.includes(id) ? sel.value.filter((x) => x !== id) : [...sel.value, id]
  else sel.value = [id]
}

const itemRows = computed(() => (data.value?.items ?? []).map((r) => ({ id: r.id, values: r.cells })))
const ruleRows = computed(() => (data.value?.rules ?? []).map((r) => ({ id: r.id, values: r.cells })))

watch(() => props.tab, (t) => { if (t === 'items' || t === 'rules') current.value = t }, { immediate: true })

onMounted(async () => {
  try {
    meta.value = await api<PriceMeta>('prices/meta')
  } catch (err) {
    say(errorText(err), true)
    return
  }
  if (!meta.value.can_see) {
    denied.value = meta.value.denied
    return
  }
  rule.value = { kind: meta.value.kinds[0]?.value ?? '' }
  await load(null)
})
</script>

<template>
  <div class="prices">
    <div v-if="denied" class="denied" data-kind="data">{{ denied }}</div>
    <template v-else-if="meta">
      <a-select class="book" :value="bookId ?? undefined" :aria-label="names.book" :placeholder="names.book"
                :options="(data?.books ?? []).map((b) => ({ value: b.id, label: b.label }))"
                @change="(v: number) => onBook(Number(v))" />
      <div class="seed">
        <a-button type="primary" :disabled="busy" @click="seed('contract')">{{ names.from_contract }}</a-button>
        <a-button :disabled="busy" @click="seed('material')">{{ names.from_material }}</a-button>
        <a-button :disabled="busy" @click="seedCost">{{ names.cost_model }}</a-button>
        <a-button :disabled="busy" @click="newBook">{{ names.new_book }}</a-button>
      </div>
      <div class="segments" role="tablist">
        <button v-for="t in meta.tabs" :key="t.key" type="button" role="tab" class="segment"
                :class="{ on: t.key === current }" :aria-selected="t.key === current" @click="current = t.key">{{ t.label }}</button>
      </div>

      <section v-if="current === 'items'" class="page">
        <div class="fields">
          <template v-for="f in meta.item_fields" :key="f.key">
            <a-input-number v-if="NUMBER_FIELDS.includes(f.key)" v-model:value="item[f.key]" :min="0" :placeholder="f.label"
                            :aria-label="f.label" class="field" />
            <a-input v-else v-model:value="item[f.key]" :placeholder="f.label" :aria-label="f.label" class="field" />
          </template>
          <div class="acts">
            <a-button type="primary" :disabled="busy" @click="addItem">{{ names.add }}</a-button>
            <a-button danger :disabled="busy || !meta.can_admin" @click="removeSelected('price_items')">{{ names.delete }}</a-button>
          </div>
        </div>
        <div class="table">
          <DetailsTable :columns="meta.item_columns" :rows="itemRows" :selected="itemSel"
                        @pick="(id: number, ev: MouseEvent) => pickRow('items', id, ev)" @open="() => {}"
                        @menu="() => {}" @clear="itemSel = []" />
        </div>
      </section>

      <section v-else class="page">
        <div class="fields">
          <a-input v-model:value="rule.name" :placeholder="meta.rule_fields[0]?.label" :aria-label="meta.rule_fields[0]?.label"
                   class="field" />
          <a-select v-model:value="rule.kind" :options="meta.kinds" :aria-label="meta.rule_fields[1]?.label" class="field" />
          <a-input-number v-model:value="rule.amount" :min="0" :placeholder="meta.rule_fields[2]?.label"
                          :aria-label="meta.rule_fields[2]?.label" class="field" />
          <a-input v-model:value="rule.trigger" :placeholder="meta.rule_fields[3]?.label" :aria-label="meta.rule_fields[3]?.label"
                   class="field" />
          <div class="acts">
            <a-button type="primary" :disabled="busy" @click="addRule">{{ names.add }}</a-button>
            <a-button danger :disabled="busy || !meta.can_admin" @click="removeSelected('price_rules')">{{ names.delete }}</a-button>
          </div>
        </div>
        <div class="table">
          <DetailsTable :columns="meta.rule_columns" :rows="ruleRows" :selected="ruleSel"
                        @pick="(id: number, ev: MouseEvent) => pickRow('rules', id, ev)" @open="() => {}"
                        @menu="() => {}" @clear="ruleSel = []" />
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.prices {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.denied {
  color: var(--text-secondary);
}

.book {
  width: 100%;
  max-width: 420px;
}

.seed {
  display: grid;
  grid-template-columns: repeat(2, max-content);
  gap: 6px;
}

.segments {
  display: flex;
  align-self: flex-start;
  gap: 4px;
  padding: 3px;
  border-radius: var(--radius-button);
  background: var(--bg-strip);
}

.segment {
  border: 0;
  background: transparent;
  font: inherit;
  color: var(--text-secondary);
  padding: 4px 14px;
  border-radius: var(--radius-button);
  cursor: pointer;
}

.segment.on {
  background: var(--bg-card);
  color: var(--accent-primary);
  font-weight: 600;
}

.page {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  max-width: 640px;
}

.field {
  width: 100%;
}

.acts {
  display: flex;
  gap: 6px;
}

.table {
  height: calc(320px * var(--font-scale, 1));
}
</style>
