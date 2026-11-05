<!-- 设置 →「价目表」那一组（2026-10-27 网页版第 6 期），照电脑版 activity/price_books_panel.py：
     - 价目表下拉 + 四颗建表键（从合同建表 / 从料单建表 / 导入成本模型价表 / 新建空表），两行两列；
       设置页里没有「当前单」：从合同 / 从料单建表先挑一单（订单名册同资源页那一份）；
     - 「基价」「加价规则」两段，各一排输入框 + 添加 / 删除选中 + 一张表（删除选中只给管理员，灰着不说为什么）；
     - 两张表右键（2026-11-05，同电脑版 install_row_menu：价目行 / 加价规则）：复制「X」、复制整行、全选、问 AI；Ctrl+C、Ctrl+A；
       Shift 点选一段；数字框里 0 摆成「—」（不限，同电脑版 _spin）；
     - 成本模型那本只给管理员看（下拉里不摆、规则表里那几格不摆）；导入成本模型价表要管理员；
     - 看不到价的账号进来只摆那一句没权限，一个数都不摆。
     名字、列名、每一格、添加之前查什么全是服务端照 bll/pricing/books 同一份给的；结果一句交给设置页底下那一行（`say`）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { orderPicker } from '../composables/resourceActions'
import { useSelection } from '../composables/selection'
import { askChoice } from '../dialogs'
import { zh } from '../locale/zh-CN'
import { isBuilt } from '../pages/registry'
import type { PriceMeta, PricePayload, PriceRow } from '../quoteTypes'
import { can } from '../session'
import type { MenuEntry } from '../types'
import ContextMenu from './ContextMenu.vue'
import DetailsTable from './DetailsTable.vue'

const props = defineProps<{ tab?: string }>()
const emit = defineEmits<{ (e: 'say', text: string, bad: boolean): void }>()

const meta = ref<PriceMeta | null>(null)
const denied = ref('')
const data = ref<PricePayload | null>(null)
const bookId = ref<number | null>(null)
const current = ref('items')
const busy = ref(false)
// 选中规则同别的表（composables/selection：单击选一行、Ctrl 点加减、Shift 点选一段）
const itemPick = useSelection<number>(() => (data.value?.items ?? []).map((r) => r.id))
const rulePick = useSelection<number>(() => (data.value?.rules ?? []).map((r) => r.id))
const itemSel = itemPick.selected
const ruleSel = rulePick.selected
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
/** 最后点中的那一格（Ctrl+C 一行选中时复制它，同电脑版 copy_current） */
let lastCell: { which: string; id: number | null; text: string } = { which: '', id: null, text: '' }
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

/** 数字框里 0 摆成「—」（不限，同电脑版 _spin 的 setSpecialValueText）；正在打字时照打的摆，空着就空着（摆字段名占位） */
function noLimitText(value: string | number | undefined, info: { userTyping: boolean; input: string }): string {
  if (info.userTyping) return info.input
  if (value === undefined || value === null || value === '') return ''
  return Number(value) === 0 ? zh.data.noLimitMark : String(value)
}

function noLimitParse(text: string | undefined): string {
  const t = String(text ?? '').trim()
  return t === zh.data.noLimitMark ? '0' : t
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
  lastCell = { which, id, text: cellTextAt(ev) }
  ;(which === 'items' ? itemPick : rulePick).click(id, ev)
}

function rowsOf(which: 'items' | 'rules'): PriceRow[] {
  return which === 'items' ? data.value?.items ?? [] : data.value?.rules ?? []
}

function rowsText(which: 'items' | 'rules', ids: number[]): string {
  const by = new Map(rowsOf(which).map((r) => [r.id, r.cells.join('\t')]))
  return ids.map((id) => by.get(id) ?? '').filter(Boolean).join('\n')
}

/** 右键（同电脑版 install_row_menu：kind=price_item 叫「价目行」、kind=price_rule 叫「加价规则」）：
 *  复制「X」、复制整行、全选、问 AI。删除照旧是上面那颗「删除选中」（只给管理员） */
function rowMenu(which: 'items' | 'rules', ev: MouseEvent, id: number | null) {
  const pickOf = which === 'items' ? itemPick : rulePick
  if (id === null) pickOf.clear()
  else pickOf.ensure(id)
  const ids = [...pickOf.selected.value]
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(ids.length, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !rowsOf(which).length },
  ]
  if (isBuilt('chat') && can('chat')) items.push({ key: 'sep2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  ev.preventDefault()
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(which, ids), copyWhat).then((s) => say(s))
    else if (key === 'all') pickOf.selectAll()
    else if (key === 'ask') {
      // 问句里认的标识同电脑版那一行的行缓存：加价规则带名字（「关于加价规则X…」），价目行没有可认的那一格（「选中的这 N 条价目行…」）
      const by = new Map(rowsOf(which).map((r) => [r.id, r]))
      void askAi({ kind: 'table', table: which === 'items' ? 'price_item' : 'price_rule',
        rows: ids.map((i) => (which === 'rules' ? { name: by.get(i)?.name || '' } : {})) })
    }
  } }
}

/** Ctrl+C（同电脑版 table_menu.copy_selection）：一行选中复制点中的那一格、几行选中按行拼起来。
 *  光标在输入框里、或页面上选着一段字时不管 */
function onCopy(ev: ClipboardEvent) {
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  if (String(window.getSelection?.() ?? '').trim()) return
  const which = current.value === 'rules' ? 'rules' : 'items'
  const ids = [...(which === 'items' ? itemSel.value : ruleSel.value)]
  if (!ids.length || !ev.clipboardData) return
  const one = ids.length === 1 ? rowsOf(which).find((r) => r.id === ids[0]) : null
  const text = one ? (lastCell.which === which && lastCell.id === one.id && lastCell.text ? lastCell.text : (one.cells[0] ?? ''))
    : rowsText(which, ids)
  if (!text) return
  ev.clipboardData.setData('text/plain', text)
  ev.preventDefault()
  const shown = text.length <= 40 ? text : `${text.slice(0, 40)}…`
  say(zh.result.copied(ids.length > 1 ? zh.data.copyRowsWhat(ids.length) : '', shown))
}

function onTableKey(which: 'items' | 'rules', ev: KeyboardEvent) {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
    ev.preventDefault()
    ;(which === 'items' ? itemPick : rulePick).selectAll()
  }
}

const itemRows = computed(() => (data.value?.items ?? []).map((r) => ({ id: r.id, values: r.cells })))
const ruleRows = computed(() => (data.value?.rules ?? []).map((r) => ({ id: r.id, values: r.cells })))

watch(() => props.tab, (t) => { if (t === 'items' || t === 'rules') current.value = t }, { immediate: true })

onBeforeUnmount(() => window.removeEventListener('copy', onCopy))

onMounted(async () => {
  window.addEventListener('copy', onCopy)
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
                            :aria-label="f.label" :formatter="noLimitText" :parser="noLimitParse" class="field" />
            <a-input v-else v-model:value="item[f.key]" :placeholder="f.label" :aria-label="f.label" class="field" />
          </template>
          <div class="acts">
            <a-button type="primary" :disabled="busy" @click="addItem">{{ names.add }}</a-button>
            <a-button danger :disabled="busy || !meta.can_admin" @click="removeSelected('price_items')">{{ names.delete }}</a-button>
          </div>
        </div>
        <div class="table" tabindex="0" @keydown="(ev: KeyboardEvent) => onTableKey('items', ev)">
          <DetailsTable :columns="meta.item_columns" :rows="itemRows" :selected="itemSel"
                        @pick="(id: number, ev: MouseEvent) => pickRow('items', id, ev)" @open="() => {}"
                        @menu="(ev: MouseEvent, id: number | null) => rowMenu('items', ev, id)" @clear="itemPick.clear()" />
        </div>
      </section>

      <section v-else class="page">
        <div class="fields">
          <a-input v-model:value="rule.name" :placeholder="meta.rule_fields[0]?.label" :aria-label="meta.rule_fields[0]?.label"
                   class="field" />
          <a-select v-model:value="rule.kind" :options="meta.kinds" :aria-label="meta.rule_fields[1]?.label" class="field" />
          <a-input-number v-model:value="rule.amount" :min="0" :placeholder="meta.rule_fields[2]?.label"
                          :aria-label="meta.rule_fields[2]?.label" :formatter="noLimitText" :parser="noLimitParse"
                          class="field" />
          <a-input v-model:value="rule.trigger" :placeholder="meta.rule_fields[3]?.label" :aria-label="meta.rule_fields[3]?.label"
                   class="field" />
          <div class="acts">
            <a-button type="primary" :disabled="busy" @click="addRule">{{ names.add }}</a-button>
            <a-button danger :disabled="busy || !meta.can_admin" @click="removeSelected('price_rules')">{{ names.delete }}</a-button>
          </div>
        </div>
        <div class="table" tabindex="0" @keydown="(ev: KeyboardEvent) => onTableKey('rules', ev)">
          <DetailsTable :columns="meta.rule_columns" :rows="ruleRows" :selected="ruleSel"
                        @pick="(id: number, ev: MouseEvent) => pickRow('rules', id, ev)" @open="() => {}"
                        @menu="(ev: MouseEvent, id: number | null) => rowMenu('rules', ev, id)" @clear="rulePick.clear()" />
        </div>
      </section>
    </template>
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on"
                 @close="menu.open = false" />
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

.table:focus {
  outline: none;
}
</style>
