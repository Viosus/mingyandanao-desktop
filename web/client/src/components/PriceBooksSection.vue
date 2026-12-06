<!-- 报价页「价目表」里的两个页签（2026-12-04 报价改版，照电脑版 activity/price_maintenance.py；原先 2026-10-27 网页版第 6 期在设置页
     「价目表」那一组）。一个组件按 `part` 摆两样，名字、列名、每一格、加之前查什么全是服务端照 bll/pricing 同一份给的：
     - `part="fees"`「加工费」（同电脑版 PriceBooksPanel）：只摆成本模型那本、一格一行（原片 / PVB / 间隔条那几类挪进了
       「流动价格」，这里不摆），双击一行改金额、选中一行下面摆它的改动记录、「导入成本模型价表」「加一格」「删除选中」；
     - `part="params"`「本厂参数」（同电脑版 cost_params_dialog.CostParamsForm，原先「成本模型系数」那扇窗）：一格一格 + 改动记录 + 「存」，
       2026-12-04 起**没有利润系数表**（只有缺省利润系数那一格，报价时那个框先填它）。
     2026-12-06「基价与加价规则」那一页整页重排成「约定价」、拆去了 components/AgreedPricesSection.vue，这里不再有 `part="books"`。
     加工费那张表右键（同电脑版 install_row_menu，问句里叫「加工费」）：复制「X」、复制整行、全选、问 AI；Ctrl+C、Ctrl+A；Shift 点选一段。
     搜索（2026-12-06，报价页那一排页签右边的搜索框交来 `q`）：加工费由服务端筛（搜「哪一格」与「厂家」，判据只在 bll），读与写都带着
     `q`；带着搜索词加的那一格被挡住时服务端交回没筛过的并标 `dropped`，这里发 `query-dropped` 让报价页把搜索框清掉。本厂参数不搜。
     两页都只给有「维护价格」的人（报价页那一段按 `meta.can_edit` 摆页签，服务端照样 403）。
     改了价或参数发 `changed`（报价页切回「报价」时按新的重算）；结果一句交给报价页底下那一行（`say`）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { useSelection } from '../composables/selection'
import { askText } from '../dialogs'
import { zh } from '../locale/zh-CN'
import { isBuilt } from '../pages/registry'
import type { CostCellView, CostParamField, CostParamsView, PriceMeta, PricePayload, PriceRow } from '../quoteTypes'
import { can } from '../session'
import type { MenuEntry } from '../types'
import ContextMenu from './ContextMenu.vue'
import DetailsTable from './DetailsTable.vue'

const props = defineProps<{ part: 'fees' | 'params'; meta: PriceMeta; q?: string }>()
const emit = defineEmits<{ (e: 'say', text: string, bad: boolean): void; (e: 'changed'): void;
  (e: 'query-dropped'): void }>()

const data = ref<PricePayload | null>(null)
const bookId = ref<number | null>(null)
const busy = ref(false)
// 选中规则同别的表（composables/selection：单击选一行、Ctrl 点加减、Shift 点选一段）
const rulePick = useSelection<number>(() => (data.value?.rules ?? []).map((r) => r.id))
const ruleSel = rulePick.selected
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
/** 最后点中的那一格（Ctrl+C 一行选中时复制它，同电脑版 copy_current） */
let lastCell: { id: number | null; text: string } = { id: null, text: '' }

const meta = computed(() => props.meta)
const names = computed(() => props.meta.names ?? {})
const fees = computed(() => props.part === 'fees')

function say(text: string, bad = false) {
  emit('say', text, bad)
}

function query(): string {
  return (props.q ?? '').trim()
}

/** 交回来的那一份：带着加工费那张表就换上（没有「维护价格」的人被 bll 拒了之后只有那一句，表不动） */
function take(p: PricePayload) {
  if (Array.isArray(p.rules)) {
    data.value = p
    bookId.value = p.book_id
    ruleSel.value = ruleSel.value.filter((id) => p.rules.some((r) => r.id === id))
  }
  if (p.result !== undefined && p.result !== '') say(p.result, Boolean(p.bad))
  if (p.dropped) emit('query-dropped')
}

/** 「加工费」：成本模型那本一格一行（2026-12-04 `prices/fees`），照搜索词筛过 */
let loadSeq = 0

async function loadFees() {
  const mine = ++loadSeq       // 连着换搜索词时晚到的旧回应不摆
  try {
    const p = await api<PricePayload>(`prices/fees${query() ? `?q=${encodeURIComponent(query())}` : ''}`)
    if (mine === loadSeq) take(p)
  } catch (err) {
    if (mine === loadSeq) say(errorText(err), true)
  }
}

/** 加工费那一页的写（改金额、删除选中、导入成本模型价表）：接口交回的就是加工费那张表（照搜索词筛过）与那一句 */
async function postFees(path: string, body: Record<string, unknown>): Promise<boolean> {
  busy.value = true
  try {
    const p = await api<PricePayload>(path, { method: 'POST', body: { ...body, q: query() } })
    loadSeq += 1
    take(p)
    if (!p.bad) emit('changed')
    return !p.bad
  } catch (err) {
    say(errorText(err), true)
    return false
  } finally {
    busy.value = false
  }
}

async function seedCost() {
  await postFees('prices/seed', { kind: 'cost' })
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
      body: { charge: cell.value.charge, values, amount: cell.value.amount.trim(), book_id: bookId.value, q: query() } })
    loadSeq += 1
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

/** 「删除选中」（要「维护价格」，服务端判、每条记一笔更改记录）：交回加工费那张表 */
async function removeSelected() {
  if (await postFees('prices/delete', { table: 'price_rules', ids: ruleSel.value, book_id: bookId.value, fees: true })) {
    ruleSel.value = []
  }
}

function pickRow(id: number, ev: MouseEvent) {
  lastCell = { id, text: cellTextAt(ev) }
  rulePick.click(id, ev)
}

function rows(): PriceRow[] {
  return data.value?.rules ?? []
}

function rowsText(ids: number[]): string {
  const by = new Map(rows().map((r) => [r.id, r.cells.join('\t')]))
  return ids.map((id) => by.get(id) ?? '').filter(Boolean).join('\n')
}

/** 右键（同电脑版 install_row_menu：加工费那张表，问句里叫「加工费」）：复制「X」、复制整行、全选、问 AI。
 *  删除照旧是上面那颗「删除选中」 */
function rowMenu(ev: MouseEvent, id: number | null) {
  const pickOf = rulePick
  if (id === null) pickOf.clear()
  else pickOf.ensure(id)
  const ids = [...pickOf.selected.value]
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(ids.length, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !rows().length },
  ]
  if (isBuilt('chat') && can('chat')) items.push({ key: 'sep2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  ev.preventDefault()
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(ids), copyWhat).then((s) => say(s))
    else if (key === 'all') pickOf.selectAll()
    else if (key === 'ask') {
      // 问句里认的标识同电脑版那一行的行缓存：这一格的名字（「关于加工费X…」）
      const by = new Map(rows().map((r) => [r.id, r]))
      void askAi({ kind: 'table', table: 'price_fee', rows: ids.map((i) => ({ name: by.get(i)?.name || '' })) })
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
  const ids = [...ruleSel.value]
  if (!ids.length || !ev.clipboardData) return
  const one = ids.length === 1 ? rows().find((r) => r.id === ids[0]) : null
  const text = one ? (lastCell.id === one.id && lastCell.text ? lastCell.text : (one.cells[0] ?? '')) : rowsText(ids)
  if (!text) return
  ev.clipboardData.setData('text/plain', text)
  ev.preventDefault()
  const shown = text.length <= 40 ? text : `${text.slice(0, 40)}…`
  say(zh.result.copied(ids.length > 1 ? zh.data.copyRowsWhat(ids.length) : '', shown))
}

function onTableKey(ev: KeyboardEvent) {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
    ev.preventDefault()
    rulePick.selectAll()
  }
}

const ruleRows = computed(() => (data.value?.rules ?? []).map((r) => ({ id: r.id, values: r.cells })))

// 搜索词变了（报价页那边去抖过）：加工费照新的重读；本厂参数不搜
watch(() => props.q, () => { if (props.part === 'fees') void loadFees() })

onBeforeUnmount(() => window.removeEventListener('copy', onCopy))

onMounted(async () => {
  window.addEventListener('copy', onCopy)
  if (props.part === 'fees') await loadFees()
  else await loadParams()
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
    <template v-else>
      <div class="acts">
        <a-button :disabled="busy" @click="seedCost">{{ names.cost_model }}</a-button>
        <a-button v-if="meta.can_edit" :disabled="busy" @click="openCell">{{ zh.name.addCostCell }}</a-button>
        <a-button danger :disabled="busy || !meta.can_admin" @click="removeSelected">{{ names.delete }}</a-button>
      </div>
      <div class="table" tabindex="0" @keydown="onTableKey">
        <DetailsTable :columns="meta.cost_columns" :rows="ruleRows" :selected="ruleSel"
                      @pick="(id: number, ev: MouseEvent) => pickRow(id, ev)" @open="(id: number) => editCost(id)"
                      @menu="(ev: MouseEvent, id: number | null) => rowMenu(ev, id)" @clear="rulePick.clear()" />
      </div>
      <span class="history-title">{{ names.history }}</span>
      <ul class="history" data-kind="data">
        <li v-for="(line, i) in costHistory" :key="i">{{ line }}</li>
      </ul>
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
