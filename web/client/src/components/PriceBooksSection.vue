<!-- 设置 →「价目表」那一组（2026-10-27 网页版第 6 期），照电脑版 activity/price_books_panel.py：
     - 价目表下拉 + 四颗建表键（从合同建表 / 从料单建表 / 导入成本模型价表 / 新建空表），两行两列；
       设置页里没有「当前单」：从合同 / 从料单建表先挑一单（订单名册同资源页那一份）；
     - 「基价」「加价规则」两段，各一排输入框 + 添加 / 删除选中 + 一张表（删除选中只给管理员，灰着不说为什么）；
     - 两张表右键（2026-11-05，同电脑版 install_row_menu：价目行 / 加价规则）：复制「X」、复制整行、全选、问 AI；Ctrl+C、Ctrl+A；
       Shift 点选一段；数字框里 0 摆成「—」（不限，同电脑版 _spin）；
     - 成本模型那本只给管理员看（下拉里不摆、规则表里那几格不摆）；导入成本模型价表要管理员；
     - 看不到价的账号进来只摆那一句没权限，一个数都不摆；
     - 成本模型那本（只给管理员，2026-12-02）：表换成一格一行（哪一格、金额、厂家、生效日期、现在作数、最近改动），
       双击一行改金额，选中一行下面摆它的改动记录，「导入调价单…」弹窗读文件或粘贴的调价通知、勾着的点「改价」才写。
     - 「成本模型系数」「加一格」两颗键（2026-12-03，同电脑版 cost_params_dialog / cost_cell_dialog；只给有「维护价格」的人，
       `meta.can_edit`）：系数窗一格一格 + 利润系数表（加一行 / 删掉选中的行）+ 改动记录，「存」写进公司库、没存成的原因摆在窗底下；
       加一格窗挑哪一类、填那几格与金额，成本模型那张表上选中了一格就照它先填好。判权限、核、写全在 bll（company_params / price_updates）。
     名字、列名、每一格、添加之前查什么全是服务端照 bll/pricing/books 同一份给的；结果一句交给设置页底下那一行（`say`）。 -->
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
import type { CostCellView, CostParamField, CostParamsView, NoticeRow, PriceMeta, PricePayload, PriceRow } from '../quoteTypes'
import { pickFiles, uploadFiles } from '../uploads'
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

/** 成本模型那本双击一行：改金额（2026-12-02，同电脑版双击「金额」那一格） */
async function editCost(id: number) {
  if (!data.value?.cost) return
  const row = (data.value.rules ?? []).find((r) => r.id === id)
  if (!row) return
  const col = meta.value?.cost_amount_col ?? 2
  const got = await askText({ title: names.value.edit_amount || '', label: row.cells[1] || '', value: row.cells[col] || '',
    ok: names.value.edit_amount || '' })
  if (got === null) return
  await post('prices/cost-edit', { rule_id: id, text: got, book_id: bookId.value })
}

const costHistory = computed(() => {
  if (!data.value?.cost || ruleSel.value.length !== 1) return [] as string[]
  return (data.value.rules ?? []).find((r) => r.id === ruleSel.value[0])?.history ?? []
})

const notice = ref({ open: false, token: '', file: '', text: '', supplier: '', validFrom: '', rows: [] as NoticeRow[],
  picks: [] as number[], said: '' })

function openNotice() {
  notice.value = { open: true, token: '', file: '', text: '', supplier: '', validFrom: '', rows: [], picks: [], said: '' }
}

async function noticeFile() {
  const files = await pickFiles({ multiple: false, accept: '.xls,.xlsx,.csv,.doc,.docx,.pdf,.txt' })
  if (!files.length) return
  try {
    const [st] = await uploadFiles(files)
    notice.value.token = st.token
    notice.value.file = st.name
    await readNotice()
  } catch (err) {
    notice.value.said = errorText(err)
  }
}

function noticeBody(): Record<string, unknown> {
  const n = notice.value
  return { token: n.text.trim() ? '' : n.token, text: n.text, supplier: n.supplier, valid_from: n.validFrom,
    book_id: bookId.value }
}

async function readNotice() {
  try {
    const got = await api<{ rows: NoticeRow[]; supplier: string; valid_from: string; result: string }>(
      'prices/notice/read', { method: 'POST', body: noticeBody() })
    const n = notice.value
    if (got.supplier && !n.supplier) n.supplier = got.supplier
    if (got.valid_from && !n.validFrom) n.validFrom = got.valid_from
    n.rows = got.rows
    n.picks = got.rows.map((r, i) => (r.ok ? i : -1)).filter((i) => i >= 0)
    n.said = got.result
  } catch (err) {
    notice.value.said = errorText(err)
  }
}

function toggleNotice(i: number, on: boolean) {
  const picks = new Set(notice.value.picks)
  if (on) picks.add(i)
  else picks.delete(i)
  notice.value.picks = [...picks].sort((a, b) => a - b)
}

async function applyNotice() {
  const p = await post('prices/notice/apply', { ...noticeBody(), picks: notice.value.picks })
  if (p && !p.bad) notice.value.open = false
}

// ---- 「成本模型系数」「加一格」两扇窗（2026-12-03，同电脑版 open_cost_params / add_cost_cell） ----

const params = ref<{ open: boolean; view: CostParamsView | null; values: Record<string, Record<string, string | boolean>>;
  profit: Record<string, string>[]; picked: number[]; said: string }>(
  { open: false, view: null, values: {}, profit: [], picked: [], said: '' })

function showParams(view: CostParamsView) {
  const values: Record<string, Record<string, string | boolean>> = {}
  for (const [sec, got] of Object.entries(view.values)) values[sec] = { ...got }
  params.value = { open: true, view, values, profit: view.profit.map((r) => ({ ...r })), picked: [], said: '' }
}

async function openParams() {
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

function addProfitRow() {
  params.value.profit.push({})
}

function toggleProfit(i: number, on: boolean) {
  const picks = new Set(params.value.picked)
  if (on) picks.add(i)
  else picks.delete(i)
  params.value.picked = [...picks].sort((a, b) => a - b)
}

/** 删掉勾着的几行（同电脑版 _drop_profit_rows：一行都没勾就在窗底下说一句） */
function dropProfitRows() {
  const gone = new Set(params.value.picked)
  if (!gone.size) {
    params.value.said = zh.result.noRowPicked
    return
  }
  params.value.profit = params.value.profit.filter((_r, i) => !gone.has(i))
  params.value.picked = []
  params.value.said = ''
}

/** 表单上眼下填的那一份（同电脑版 CostParamsDialog.params：三段；空着的格子不写，利润系数表空着的行不交） */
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
  const cols = params.value.view?.profit_columns ?? []
  const rows = params.value.profit.map((r) => {
    const row: Record<string, string> = {}
    for (const c of cols) {
      const text = String(r[c.key] ?? '').trim()
      if (text) row[c.key] = text
    }
    return row
  }).filter((r) => Object.keys(r).length)
  ;(out.cost_model ?? (out.cost_model = {})).profit = rows
  return out
}

async function saveParams() {
  busy.value = true
  try {
    const p = await api<PricePayload>('prices/cost-params', { method: 'POST', body: { params: paramsBody(), book_id: bookId.value } })
    take(p)
    params.value.said = p.result || ''
    if (p.ok) params.value.open = false
  } catch (err) {
    params.value.said = errorText(err)
  } finally {
    busy.value = false
  }
}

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

/** 「加一格」：成本模型那张表上选中了一格就照它先填好 */
async function openCell() {
  const one = data.value?.cost && ruleSel.value.length === 1 ? ruleSel.value[0] : null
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
      current.value = 'rules'
      ruleSel.value = [p.added_id]
    }
  } catch (err) {
    cell.value.said = errorText(err)
  } finally {
    busy.value = false
  }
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
        <template v-if="meta.can_edit">
          <a-button :disabled="busy" @click="openParams">{{ zh.name.costParams }}</a-button>
          <a-button :disabled="busy" @click="openCell">{{ zh.name.addCostCell }}</a-button>
        </template>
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
        <div v-if="data?.cost" class="acts">
          <a-button type="primary" :disabled="busy" @click="openNotice">{{ names.notice }}</a-button>
          <a-button danger :disabled="busy || !meta.can_admin" @click="removeSelected('price_rules')">{{ names.delete }}</a-button>
        </div>
        <div v-else class="fields">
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
          <DetailsTable :columns="data?.cost ? meta.cost_columns : meta.rule_columns" :rows="ruleRows" :selected="ruleSel"
                        @pick="(id: number, ev: MouseEvent) => pickRow('rules', id, ev)" @open="(id: number) => editCost(id)"
                        @menu="(ev: MouseEvent, id: number | null) => rowMenu('rules', ev, id)" @clear="rulePick.clear()" />
        </div>
        <template v-if="data?.cost">
          <span class="history-title">{{ names.history }}</span>
          <ul class="history" data-kind="data">
            <li v-for="(line, i) in costHistory" :key="i">{{ line }}</li>
          </ul>
        </template>
      </section>
      <a-modal :open="notice.open" :title="names.notice_title" :ok-text="names.notice_apply"
               :ok-button-props="{ disabled: !notice.picks.length || busy }" width="720px"
               @ok="applyNotice" @cancel="notice.open = false">
        <div class="notice">
          <div class="acts">
            <a-button @click="noticeFile">{{ names.notice_file }}</a-button>
            <span class="file" data-kind="data">{{ notice.file }}</span>
          </div>
          <textarea v-model="notice.text" class="notice-text" rows="4" :placeholder="names.notice_text"
                    :aria-label="names.notice_text" />
          <div class="acts">
            <a-auto-complete v-model:value="notice.supplier" class="field" :placeholder="names.supplier"
                             :aria-label="names.supplier" :options="(data?.suppliers ?? []).map((s) => ({ value: s }))" />
            <a-input v-model:value="notice.validFrom" class="field" :placeholder="names.valid_from"
                     :aria-label="names.valid_from" />
            <a-button @click="readNotice">{{ names.notice_read }}</a-button>
          </div>
          <table class="notice-table">
            <thead><tr><th />
              <th v-for="c in meta.notice_columns" :key="c">{{ c }}</th></tr></thead>
            <tbody>
              <tr v-for="(r, i) in notice.rows" :key="i" :class="{ off: !r.ok }">
                <td><a-checkbox :checked="notice.picks.includes(i)" :disabled="!r.ok"
                                @change="(e: { target: { checked: boolean } }) => toggleNotice(i, e.target.checked)" /></td>
                <td v-for="(c, j) in r.cells" :key="j" data-kind="data">{{ c }}</td>
              </tr>
            </tbody>
          </table>
          <span class="said" data-kind="data">{{ notice.said }}</span>
        </div>
      </a-modal>
      <a-modal :open="params.open" :title="params.view?.title" width="640px" @cancel="params.open = false">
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
          <span class="history-title">{{ zh.name.profitTable }}</span>
          <table class="notice-table">
            <thead><tr><th />
              <th v-for="c in params.view.profit_columns" :key="c.key">{{ c.label }}</th></tr></thead>
            <tbody>
              <tr v-for="(row, i) in params.profit" :key="i">
                <td><a-checkbox :checked="params.picked.includes(i)"
                                @change="(e: { target: { checked: boolean } }) => toggleProfit(i, e.target.checked)" /></td>
                <td v-for="c in params.view.profit_columns" :key="c.key">
                  <a-input v-model:value="row[c.key]" size="small" :aria-label="c.label" />
                </td>
              </tr>
            </tbody>
          </table>
          <div class="acts">
            <a-button @click="addProfitRow">{{ zh.name.addOneRow }}</a-button>
            <a-button @click="dropProfitRows">{{ zh.name.dropPickedRows }}</a-button>
          </div>
          <span class="history-title">{{ names.history }}</span>
          <ul class="history" data-kind="data">
            <li v-for="(line, i) in params.view.history" :key="i">{{ line }}</li>
          </ul>
        </div>
        <span class="said" data-kind="data">{{ params.said }}</span>
        <template #footer>
          <a-button @click="params.open = false">{{ zh.name.cancel }}</a-button>
          <a-button type="primary" :disabled="busy" @click="saveParams">{{ zh.name.storeIt }}</a-button>
        </template>
      </a-modal>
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

.notice {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.notice-text {
  width: 100%;
  font: inherit;
}

.notice-table {
  width: 100%;
  border-collapse: collapse;
}

.notice-table th,
.notice-table td {
  text-align: left;
  padding: 3px 6px;
  border-bottom: 1px solid var(--border-ctrl);
}

.notice-table tr.off td {
  color: var(--text-faint);
}

.file,
.said {
  color: var(--text-secondary);
}

.cost-params {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 62vh;
  overflow: auto;
  padding-right: 6px;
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
