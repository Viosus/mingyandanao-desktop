<!-- 报价页「价目表」里的三个页签（2026-12-04 报价改版，照电脑版 activity/price_maintenance.py；原先 2026-10-27 网页版第 6 期在设置页
     「价目表」那一组）。一个组件按 `part` 摆三样，名字、列名、每一格、添加之前查什么全是服务端照 bll/pricing 同一份给的：
     - `part="books"`「基价与加价规则」（同电脑版 PriceBooksPanel(part="books")）：价目表下拉（不摆成本模型那本）+ 三颗建表键
       （从合同建表 / 从料单建表 / 新建空表；报价页「价目表」里没有「当前单」，从合同 / 从料单先挑一单）、「基价」「加价规则」两段，
       各一排输入框 + 添加 / 删除选中 + 一张表（删除选中只给管理员，灰着不说为什么）；
     - `part="fees"`「加工费」（同电脑版 PriceBooksPanel(part="fees")）：只摆成本模型那本、一格一行（原片 / PVB / 间隔条那几类挪进了
       「流动价格」，这里不摆），双击一行改金额、选中一行下面摆它的改动记录、「导入成本模型价表」「加一格」「删除选中」；
     - `part="params"`「本厂参数」（同电脑版 cost_params_dialog.CostParamsForm，原先「成本模型系数」那扇窗）：一格一格 + 改动记录 + 「存」，
       2026-12-04 起**没有利润系数表**（只有缺省利润系数那一格，报价时那个框先填它）。
     两张表右键（2026-11-05，同电脑版 install_row_menu：价目行 / 加价规则）：复制「X」、复制整行、全选、问 AI；Ctrl+C、Ctrl+A；
     Shift 点选一段；数字框里 0 摆成「—」（不限，同电脑版 _spin）。
     加工费、本厂参数只给有「维护价格」的人（报价页那一段按 `meta.can_edit` 摆页签，服务端照样 403）。
     改了价或参数发 `changed`（报价页切回「报价」时按新的重算）；结果一句交给报价页底下那一行（`say`）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { orderPicker } from '../composables/resourceActions'
import { useSelection } from '../composables/selection'
import { askChoice, askText } from '../dialogs'
import { zh } from '../locale/zh-CN'
import { isBuilt } from '../pages/registry'
import type { CostCellView, CostParamField, CostParamsView, PriceMeta, PricePayload, PriceRow } from '../quoteTypes'
import { can } from '../session'
import type { MenuEntry } from '../types'
import ContextMenu from './ContextMenu.vue'
import DetailsTable from './DetailsTable.vue'

const props = defineProps<{ part: 'books' | 'fees' | 'params'; meta: PriceMeta; tab?: string }>()
const emit = defineEmits<{ (e: 'say', text: string, bad: boolean): void; (e: 'changed'): void }>()

const data = ref<PricePayload | null>(null)
const bookId = ref<number | null>(null)
const current = ref(props.part === 'fees' ? 'rules' : 'items')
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
const rule = ref<Record<string, string | number | null>>({ kind: props.meta.kinds[0]?.value ?? '' })

const meta = computed(() => props.meta)
const names = computed(() => props.meta.names ?? {})
const fees = computed(() => props.part === 'fees')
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

/** 「加工费」：成本模型那本一格一行（2026-12-04 `prices/fees`） */
async function loadFees() {
  try {
    take(await api<PricePayload>('prices/fees'))
  } catch (err) {
    say(errorText(err), true)
  }
}

async function post(path: string, body: Record<string, unknown>): Promise<PricePayload | null> {
  busy.value = true
  try {
    const p = await api<PricePayload>(path, { method: 'POST', body })
    take(p)
    if (!p.bad) emit('changed')
    return p
  } catch (err) {
    say(errorText(err), true)
    return null
  } finally {
    busy.value = false
  }
}

/** 加工费那一页的写（改金额、删除选中、导入成本模型价表）：那几个接口交回的是「基价与加价规则」那一份（下拉不摆成本模型那本），
 *  所以只取那一句结果、再把成本模型那本重读一遍 */
async function postFees(path: string, body: Record<string, unknown>): Promise<boolean> {
  busy.value = true
  try {
    const p = await api<PricePayload>(path, { method: 'POST', body })
    if (p.result) say(p.result, Boolean(p.bad))
    await loadFees()
    if (!p.bad) emit('changed')
    return !p.bad
  } catch (err) {
    say(errorText(err), true)
    return false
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
  await postFees('prices/seed', { kind: 'cost' })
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
  for (const f of meta.value.item_fields ?? []) {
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

/** 加工费那一页双击一行：改金额（2026-12-02，同电脑版双击「金额」那一格） */
async function editCost(id: number) {
  if (!fees.value) return
  const row = (data.value?.rules ?? []).find((r) => r.id === id)
  if (!row) return
  const col = meta.value.cost_amount_col ?? 2
  const got = await askText({ title: names.value.edit_amount || '', label: row.cells[1] || '', value: row.cells[col] || '',
    ok: names.value.edit_amount || '' })
  if (got === null) return
  await postFees('prices/cost-edit', { rule_id: id, text: got, book_id: bookId.value })
}

const costHistory = computed(() => {
  if (!fees.value || ruleSel.value.length !== 1) return [] as string[]
  return (data.value?.rules ?? []).find((r) => r.id === ruleSel.value[0])?.history ?? []
})

// ---- 「本厂参数」（2026-12-03 起；2026-12-04 从「成本模型系数」那扇窗改成页签本身，同电脑版 CostParamsForm） ----

const params = ref<{ view: CostParamsView | null; values: Record<string, Record<string, string | boolean>>; said: string }>(
  { view: null, values: {}, said: '' })

function showParams(view: CostParamsView) {
  const values: Record<string, Record<string, string | boolean>> = {}
  for (const [sec, got] of Object.entries(view.values)) values[sec] = { ...got }
  params.value = { view, values, said: params.value.said }
}

async function loadParams() {
  try {
    showParams(await api<CostParamsView>('prices/cost-params'))
  } catch (err) {
    say(errorText(err), true)
  }
}

function paramOf(f: CostParamField): string | boolean {
  return params.value.values[f.section]?.[f.key] ?? (f.kind === 'bool' ? true : '')
}

function setParam(f: CostParamField, value: string | boolean) {
  const sec = params.value.values[f.section] ?? (params.value.values[f.section] = {})
  sec[f.key] = value
}

/** 表单上眼下填的那一份（同电脑版 CostParamsForm.params：几段；空着的格子不写；没有利润系数表——bll 存的时候原样带过去） */
function paramsBody(): Record<string, Record<string, unknown>> {
  const out: Record<string, Record<string, unknown>> = {}
  for (const f of params.value.view?.fields ?? []) {
    const sec = out[f.section] ?? (out[f.section] = {})
    const v = params.value.values[f.section]?.[f.key]
    if (f.kind === 'bool') sec[f.key] = Boolean(v)
    else if (f.kind === 'choice') sec[f.key] = String(v ?? '')
    else {
      const text = String(v ?? '').trim()
      if (text) sec[f.key] = text
    }
  }
  return out
}

async function saveParams() {
  busy.value = true
  try {
    const p = await api<PricePayload>('prices/cost-params', { method: 'POST', body: { params: paramsBody() } })
    params.value.said = p.result || ''
    if (p.result) say(p.result, Boolean(p.bad))
    if (p.ok && p.params) {
      showParams(p.params)
      emit('changed')
    }
  } catch (err) {
    params.value.said = errorText(err)
  } finally {
    busy.value = false
  }
}

// ---- 「加一格」那扇窗（2026-12-03，同电脑版 add_cost_cell；2026-12-04 只在「加工费」那一页） ----

const cell = ref<{ open: boolean; view: CostCellView | null; charge: string; values: Record<string, string>; amount: string;
  said: string }>({ open: false, view: null, charge: '', values: {}, amount: '', said: '' })
const cellCharge = computed(() => cell.value.view?.charges.find((c) => c.value === cell.value.charge) ?? null)

/** 换「哪一类」：跟先填好的那一格同一类就照它填，不同类就空着、金额也清掉（同电脑版 _fill_form） */
function pickCharge(code: string) {
  const tpl = cell.value.view?.template ?? null
  const same = Boolean(tpl && tpl.charge === code)
  cell.value.charge = code
  cell.value.values = same && tpl ? { ...tpl.values } : {}
  if (!same) cell.value.amount = ''
}

/** 「加一格」：加工费那张表上选中了一格就照它先填好 */
async function openCell() {
  const one = fees.value && ruleSel.value.length === 1 ? ruleSel.value[0] : null
  try {
    const view = await api<CostCellView>(`prices/cost-cell${one !== null ? `?rule_id=${one}` : ''}`)
    const tpl = view.template
    const first = view.charges.find((c) => c.value === tpl?.charge)?.value ?? view.charges[0]?.value ?? ''
    cell.value = { open: true, view, charge: '', values: {}, amount: tpl?.amount ?? '', said: '' }
    pickCharge(first)
  } catch (err) {
    say(errorText(err), true)
  }
}

async function addCell() {
  const values: Record<string, string> = {}
  for (const k of cellCharge.value?.keys ?? []) {
    const text = String(cell.value.values[k.key] ?? '').trim()
    if (text) values[k.key] = text
  }
  busy.value = true
  try {
    const p = await api<PricePayload>('prices/cost-cell', { method: 'POST',
      body: { charge: cell.value.charge, values, amount: cell.value.amount.trim(), book_id: bookId.value } })
    take(p)
    cell.value.said = p.result || ''
    if (p.added_id !== undefined && p.added_id !== null) {
      cell.value.open = false
      ruleSel.value = [p.added_id]
      emit('changed')
    }
  } catch (err) {
    cell.value.said = errorText(err)
  } finally {
    busy.value = false
  }
}

async function removeSelected(table: 'price_items' | 'price_rules') {
  const ids = table === 'price_items' ? itemSel.value : ruleSel.value
  if (fees.value) {
    if (await postFees('prices/delete', { table, ids, book_id: bookId.value })) ruleSel.value = []
    return
  }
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
  if (props.part === 'params') return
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

watch(() => props.tab, (t) => { if (props.part === 'books' && (t === 'items' || t === 'rules')) current.value = t },
  { immediate: true })

onBeforeUnmount(() => window.removeEventListener('copy', onCopy))

onMounted(async () => {
  window.addEventListener('copy', onCopy)
  if (props.part === 'fees') await loadFees()
  else if (props.part === 'params') await loadParams()
  else await load(null)
})
</script>

<template>
  <div class="prices">
    <!-- 本厂参数：一格一格 + 改动记录 + 「存」 -->
    <template v-if="part === 'params'">
      <div v-if="params.view" class="cost-params">
        <div class="param-form">
          <template v-for="f in params.view.fields" :key="`${f.section}.${f.key}`">
            <span class="param-label">{{ f.label }}</span>
            <a-checkbox v-if="f.kind === 'bool'" :checked="Boolean(paramOf(f))" :aria-label="f.label"
                        @change="(e: { target: { checked: boolean } }) => setParam(f, e.target.checked)" />
            <a-select v-else-if="f.kind === 'choice'" :value="String(paramOf(f))" :options="f.choices"
                      :aria-label="f.label" @change="(v: string) => setParam(f, String(v))" />
            <a-input v-else :value="String(paramOf(f))" :aria-label="f.label"
                     @update:value="(v: string) => setParam(f, v)" />
          </template>
        </div>
        <span class="history-title">{{ names.history }}</span>
        <ul class="history" data-kind="data">
          <li v-for="(line, i) in params.view.history" :key="i">{{ line }}</li>
        </ul>
      </div>
      <div class="acts save-row">
        <span class="said" data-kind="data">{{ params.said }}</span>
        <a-button type="primary" :disabled="busy || !params.view" @click="saveParams">{{ zh.name.storeIt }}</a-button>
      </div>
    </template>

    <!-- 加工费：成本模型那本一格一行 -->
    <template v-else-if="part === 'fees'">
      <div class="acts">
        <a-button :disabled="busy" @click="seedCost">{{ names.cost_model }}</a-button>
        <a-button v-if="meta.can_edit" :disabled="busy" @click="openCell">{{ zh.name.addCostCell }}</a-button>
        <a-button danger :disabled="busy || !meta.can_admin" @click="removeSelected('price_rules')">{{ names.delete }}</a-button>
      </div>
      <div class="table" tabindex="0" @keydown="(ev: KeyboardEvent) => onTableKey('rules', ev)">
        <DetailsTable :columns="meta.cost_columns" :rows="ruleRows" :selected="ruleSel"
                      @pick="(id: number, ev: MouseEvent) => pickRow('rules', id, ev)" @open="(id: number) => editCost(id)"
                      @menu="(ev: MouseEvent, id: number | null) => rowMenu('rules', ev, id)" @clear="rulePick.clear()" />
      </div>
      <span class="history-title">{{ names.history }}</span>
      <ul class="history" data-kind="data">
        <li v-for="(line, i) in costHistory" :key="i">{{ line }}</li>
      </ul>
    </template>

    <!-- 基价与加价规则 -->
    <template v-else>
      <a-select class="book" :value="bookId ?? undefined" :aria-label="names.book" :placeholder="names.book"
                :options="(data?.books ?? []).map((b) => ({ value: b.id, label: b.label }))"
                @change="(v: number) => onBook(Number(v))" />
      <div class="seed">
        <a-button type="primary" :disabled="busy" @click="seed('contract')">{{ names.from_contract }}</a-button>
        <a-button :disabled="busy" @click="seed('material')">{{ names.from_material }}</a-button>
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

    <a-modal :open="cell.open" :title="zh.name.addCostCell" width="480px" @cancel="cell.open = false">
      <div v-if="cell.view" class="param-form">
        <span class="param-label">{{ zh.name.costCharge }}</span>
        <a-select :value="cell.charge" :options="cell.view.charges.map((c) => ({ value: c.value, label: c.label }))"
                  :aria-label="zh.name.costCharge" @change="(v: string) => pickCharge(String(v))" />
        <template v-for="k in cellCharge?.keys ?? []" :key="`${cell.charge}.${k.key}`">
          <span class="param-label">{{ k.label }}</span>
          <a-input v-if="k.numeric" v-model:value="cell.values[k.key]" :aria-label="k.label" />
          <a-auto-complete v-else v-model:value="cell.values[k.key]" :aria-label="k.label"
                           :options="k.suggest.map((s) => ({ value: s }))" />
        </template>
        <span class="param-label">{{ zh.name.costAmount }}</span>
        <div class="amount">
          <a-input v-model:value="cell.amount" :aria-label="zh.name.costAmount" />
          <span class="unit" data-kind="data">{{ cellCharge?.unit }}</span>
        </div>
      </div>
      <span class="said" data-kind="data">{{ cell.said }}</span>
      <template #footer>
        <a-button @click="cell.open = false">{{ zh.name.cancel }}</a-button>
        <a-button type="primary" :disabled="busy || !cell.charge" @click="addCell">{{ zh.name.addIt }}</a-button>
      </template>
    </a-modal>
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

.save-row {
  align-items: center;
  justify-content: flex-end;
  max-width: 640px;
}

.save-row .said {
  flex: 1;
}

.table {
  height: calc(320px * var(--font-scale, 1));
}

.table:focus {
  outline: none;
}

.history-title {
  color: var(--text-secondary);
}

.history {
  margin: 0;
  padding: 0 0 0 4px;
  list-style: none;
  max-height: calc(110px * var(--font-scale, 1));
  overflow: auto;
}

.said {
  color: var(--text-secondary);
}

.cost-params {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-width: 640px;
}

.param-form {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  align-items: center;
  gap: 6px 10px;
}

.param-label {
  color: var(--text-secondary);
}

.amount {
  display: flex;
  align-items: center;
  gap: 6px;
}

.unit {
  color: var(--text-secondary);
  white-space: nowrap;
}
</style>
