<!-- 报价页「价目表」→「约定价」那一页（2026-12-06，原「基价与加价规则」整页重排；页签 key 仍是 books），
     照电脑版 activity/agreed_prices_panel.py。摆什么、每一条怎么读成一句话、小窗有哪几格、怎么存、搜什么全在
     bll/pricing/agreed.py（电脑版同一份），这里只摆、只把人点的交过去：
     - 左边「价目表」一张表：每一本给谁用、现在怎么样（在用 / 被哪一本顶掉 / 空的 / 停用…），点一行右边就换成它；下面三颗建表键
       （从合同建表 / 从料单建表 / 新建空表；报价页里没有「当前单」，从合同 / 从料单先挑一单）；
     - 右边是选中那一本：抬头一行 + 「改这一本…」；「单价」「另加的费用」两张表，每条读成一句话；各一排 新增… / 修改… / 删除；
       底下一行「试算」：写一个规格照这一本算一遍，几行摆在下面、对上的那几条在两张表里选中（不写库）；
     - 新增、修改、改这一本都先向服务端取那扇小窗的格子（`prices/form`）再开 components/FieldsDialog.vue；没存成留着窗、
       那一句写在窗底下；删除先问一句（问题 + 对象名）；
     - 权限：新增与三颗建表键谁看得到价谁就能点；修改、删除、改这一本要「维护价格」（`meta.can_edit`），没有就灰着，
       服务端照样判；
     - 两张表右键（同电脑版 install_row_menu：约定单价 / 另加的费用）：复制「X」、复制整行、全选、修改…、删除、问 AI；
       双击一行 = 修改…；Ctrl+C、Ctrl+A、上下键、Shift 点选一段；
     - 搜索（报价页那一排页签右边的搜索框交来 `q`）：筛由服务端做（`agreed.page(..., q)`），读与写都带着 `q`；带着搜索词加的那一条
       被挡住时服务端交回没筛过的并标 `dropped`，这里发 `query-dropped` 让报价页把搜索框清掉；
     - 左右两栏窄了折成上下（开着明言AI 时工作区只有一半宽）。
     改了价发 `changed`（报价页切回「报价」时按新的重算）；结果一句交给报价页底下那一行（`say`）。 -->
<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { orderPicker } from '../composables/resourceActions'
import { useSelection } from '../composables/selection'
import { askChoice, askConfirm } from '../dialogs'
import { zh } from '../locale/zh-CN'
import { isBuilt } from '../pages/registry'
import type { AgreedPage, AgreedRow, DialogField, PriceFormSpec, PriceMeta, TrialReply } from '../quoteTypes'
import { can } from '../session'
import type { MenuEntry } from '../types'
import ContextMenu from './ContextMenu.vue'
import DetailsTable from './DetailsTable.vue'
import FieldsDialog from './FieldsDialog.vue'

type Which = 'items' | 'rules'

const props = defineProps<{ meta: PriceMeta; q?: string; tab?: string }>()
const emit = defineEmits<{ (e: 'say', text: string, bad: boolean): void; (e: 'changed'): void;
  (e: 'query-dropped'): void }>()

const data = ref<AgreedPage | null>(null)
const bookId = ref<number | null>(null)
const busy = ref(false)
// 选中规则同别的表（composables/selection：单击选一行、Ctrl 点加减、Shift 点选一段）
const itemPick = useSelection<number>(() => (data.value?.items ?? []).map((r) => r.id))
const rulePick = useSelection<number>(() => (data.value?.rules ?? []).map((r) => r.id))
const itemSel = itemPick.selected
const ruleSel = rulePick.selected
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
const trial = ref({ text: '', lines: [] as string[] })
const itemsBox = ref<HTMLElement | null>(null)
const rulesBox = ref<HTMLElement | null>(null)

const n = computed(() => props.meta.agreed_names ?? {})
const canEdit = computed(() => Boolean(props.meta.can_edit))
const kinds = ['text', 'num', 'date', 'choice', 'list']

function say(text: string, bad = false) {
  emit('say', text, bad)
}

function query(): string {
  return (props.q ?? '').trim()
}

function pickOf(which: Which) {
  return which === 'items' ? itemPick : rulePick
}

function rowsOf(which: Which): AgreedRow[] {
  return which === 'items' ? data.value?.items ?? [] : data.value?.rules ?? []
}

function take(p: AgreedPage) {
  data.value = p
  bookId.value = p.book_id
  itemPick.keep()
  rulePick.keep()
  if (p.result !== undefined && p.result !== '') say(p.result, Boolean(p.bad))
  if (p.dropped) emit('query-dropped')
}

/** 读的代次：连着换搜索词、换价目表时，晚到的旧回应不摆（同整理页、报价文件那几处「按代次丢」） */
let loadSeq = 0

async function load(id: number | null = bookId.value) {
  const qs = new URLSearchParams()
  if (id !== null) qs.set('book_id', String(id))
  if (query()) qs.set('q', query())
  const tail = qs.toString()
  const mine = ++loadSeq
  try {
    const p = await api<AgreedPage>(`prices/books${tail ? `?${tail}` : ''}`)
    if (mine === loadSeq) take(p)
  } catch (err) {
    if (mine === loadSeq) say(errorText(err), true)
  }
}

/** 写一下（带着搜索词）：交回那一页与那一句。回 [那一页（没到服务端是 null）, 成没成, 那一句] */
async function post(path: string, body: Record<string, unknown>): Promise<[AgreedPage | null, boolean, string]> {
  busy.value = true
  try {
    const p = await api<AgreedPage>(path, { method: 'POST', body: { ...body, q: query() } })
    loadSeq += 1
    take(p)
    if (!p.bad) emit('changed')
    return [p, !p.bad, p.result || '']
  } catch (err) {
    const said = errorText(err)
    say(said, true)
    return [null, false, said]
  } finally {
    busy.value = false
  }
}

function onBook(id: number) {
  if (id === bookId.value) return
  itemPick.clear()
  rulePick.clear()
  trial.value.lines = []
  void load(id)
}

// ---------------------------------------------------------------- 三颗建表键

async function seed(kind: 'contract' | 'material') {
  const p = await orderPicker()
  if (!('orders' in p)) {
    say(p.text, true)
    return
  }
  const names = props.meta.names ?? {}
  const got = await askChoice({
    title: names.pick_title || '',
    prompt: '',
    options: p.orders.map((o) => ({ key: String(o.id), label: o.label })),
    ok: names.pick_ok || '',
  })
  if (got === null) return
  const oid = Number(got)
  if (!Number.isInteger(oid)) return
  await post('prices/seed', { kind, order_id: oid })
}

async function newBook() {
  await post('prices/new-book', {})
}

// ---------------------------------------------------------------- 小窗：新增 / 修改 / 改这一本

const dlg = ref<{ open: boolean; title: string; ok: string; fields: DialogField[];
  save: ((v: Record<string, unknown>) => Promise<[boolean, string]>) | null }>(
  { open: false, title: '', ok: '', fields: [], save: null })

function toField(f: PriceFormSpec['fields'][number]): DialogField {
  const kind = (kinds.includes(f.kind) ? f.kind : 'text') as DialogField['kind']
  return { key: f.key, name: f.name, kind, value: f.value ?? '', options: f.options ?? [], shownWhen: f.shown_when }
}

/** 先向服务端取那扇小窗的格子（改的时候带着现值），再开窗；存成了选中那一条 */
async function openForm(kind: 'item' | 'rule' | 'book', id: number | null) {
  if (bookId.value === null) return
  const qs = new URLSearchParams({ kind, book_id: String(bookId.value) })
  if (id !== null) qs.set('id', String(id))
  let spec: PriceFormSpec
  try {
    spec = await api<PriceFormSpec>(`prices/form?${qs.toString()}`)
  } catch (err) {
    say(errorText(err), true)
    return
  }
  const which: Which = kind === 'rule' ? 'rules' : 'items'
  const path = kind === 'book' ? 'prices/book' : kind === 'item' ? 'prices/items' : 'prices/rules'
  dlg.value = { open: true, title: spec.title, ok: spec.ok, fields: spec.fields.map(toField),
    save: async (values) => {
      const before = new Set(rowsOf(which).map((r) => r.id))
      const [page, ok, said] = await post(path, { book_id: bookId.value, id, values })
      if (ok && page && kind !== 'book') {
        // 选中刚改的 / 刚加的那一条（刚加的 = 原先没有的里面编号最大的：带着搜索词时原先摆的只是筛过的那几条）
        const fresh = rowsOf(which).map((r) => r.id).filter((x) => !before.has(x))
        const one = id !== null ? id : fresh.length ? Math.max(...fresh) : null
        if (one !== null && rowsOf(which).some((r) => r.id === one)) pickOf(which).selected.value = [one]
      }
      return [ok, said]
    } }
}

function editSelected(which: Which) {
  const ids = pickOf(which).selected.value
  if (!canEdit.value || ids.length !== 1) return
  void openForm(which === 'items' ? 'item' : 'rule', ids[0])
}

/** 删除（要「维护价格」）：先问一句——问题 + 对象名（一条写它的配置 / 名字，几条写哪张表几行） */
async function removeSelected(which: Which) {
  const ids = [...pickOf(which).selected.value]
  if (!canEdit.value || !ids.length) return
  const one = ids.length === 1 ? rowsOf(which).find((r) => r.id === ids[0]) : null
  const what = one ? one.cells[1] || one.cells[0] || ''
    : zh.data.withNote((which === 'items' ? n.value.items : n.value.rules) || '', zh.data.copyRowsWhat(ids.length))
  const name = n.value.delete || zh.name.delete
  if (!(await askConfirm({ title: name, body: zh.data.deleteNamedAsk(what), ok: name, danger: true }))) return
  await post('prices/delete', { table: which === 'items' ? 'price_items' : 'price_rules', ids, book_id: bookId.value })
}

// ---------------------------------------------------------------- 试算

/** 写一个规格照这一本算一遍：几行摆在下面，对上的单价、加上的费用在两张表里选中；那一句交给底下那一行。不写库 */
async function runTrial() {
  if (bookId.value === null || busy.value) return
  busy.value = true
  try {
    const got = await api<TrialReply>('prices/trial', { method: 'POST',
      body: { book_id: bookId.value, text: trial.value.text } })
    trial.value.lines = got.lines ?? []
    say(got.said || '', !got.ok)
    const items = new Set(rowsOf('items').map((r) => r.id))
    const rules = new Set(rowsOf('rules').map((r) => r.id))
    itemSel.value = (got.item_ids ?? []).filter((id) => items.has(id))
    ruleSel.value = (got.rule_ids ?? []).filter((id) => rules.has(id))
  } catch (err) {
    say(errorText(err), true)
  } finally {
    busy.value = false
  }
}

// ---------------------------------------------------------------- 两张表：点、双击、右键

function pickRow(which: Which, id: number, ev: MouseEvent) {
  pickOf(which).click(id, ev)
}

function openRow(which: Which, id: number) {
  if (canEdit.value) void openForm(which === 'items' ? 'item' : 'rule', id)
}

function rowsText(which: Which, ids: number[]): string {
  const by = new Map(rowsOf(which).map((r) => [r.id, r.cells.join('\t')]))
  return ids.map((id) => by.get(id) ?? '').filter(Boolean).join('\n')
}

/** 右键（同电脑版 install_row_menu：kind=price_item 叫「约定单价」、kind=price_rule 叫「另加的费用」）：
 *  复制「X」、复制整行、全选、修改…、删除、问 AI */
function rowMenu(which: Which, ev: MouseEvent, id: number | null) {
  const pick = pickOf(which)
  if (id === null) pick.clear()
  else pick.ensure(id)
  const ids = [...pick.selected.value]
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(ids.length, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !rowsOf(which).length },
    { key: 'sep2', label: '', divider: true },
    { key: 'edit', label: n.value.edit || '', disabled: !canEdit.value || ids.length !== 1 },
    { key: 'delete', label: n.value.delete || '', disabled: !canEdit.value || !ids.length, danger: true },
  ]
  if (isBuilt('chat') && can('chat')) items.push({ key: 'sep3', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  ev.preventDefault()
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(which, ids), copyWhat).then((s) => say(s))
    else if (key === 'all') pick.selectAll()
    else if (key === 'edit') editSelected(which)
    else if (key === 'delete') void removeSelected(which)
    else if (key === 'ask') {
      // 问句里认的标识同电脑版那一行的行缓存：另加的费用带名字（「关于另加的费用X…」），单价没有可认的那一格（「选中的这 N 条约定单价…」）
      const by = new Map(rowsOf(which).map((r) => [r.id, r]))
      void askAi({ kind: 'table', table: which === 'items' ? 'price_item' : 'price_rule',
        rows: ids.map((i) => (which === 'rules' ? { name: by.get(i)?.name || '' } : {})) })
    }
  } }
}

const bookRows = computed(() => (data.value?.books ?? []).map((b) => ({ id: b.id, values: b.cells })))
const bookSel = computed(() => (bookId.value === null ? [] : [bookId.value]))
const itemRows = computed(() => (data.value?.items ?? []).map((r) => ({ id: r.id, values: r.cells })))
const ruleRows = computed(() => (data.value?.rules ?? []).map((r) => ({ id: r.id, values: r.cells })))

/** 老的 `focus=items|rules`：把那张表滚到眼前（同电脑版 show_part） */
function showPart(tab: string | undefined) {
  const el = tab === 'rules' ? rulesBox.value : tab === 'items' ? itemsBox.value : null
  if (el) void nextTick(() => el.scrollIntoView({ block: 'nearest' }))
}

watch(() => props.tab, (t) => showPart(t))
// 搜索词变了（报价页那边去抖过）：照新的重读
watch(() => props.q, () => void load())

onMounted(async () => {
  await load(null)
  showPart(props.tab)
})
</script>

<template>
  <div class="agreed-wrap">
    <div class="agreed">
      <section class="side">
        <span class="block-title">{{ n.books }}</span>
        <div class="table books-table">
          <DetailsTable :columns="meta.book_columns" :rows="bookRows" :selected="bookSel" arrows :copy-keys="false"
                        @pick="(id: number) => onBook(id)" @open="() => {}" @menu="() => {}" @clear="() => {}" />
        </div>
        <div class="acts">
          <a-button type="primary" :disabled="busy" @click="seed('contract')">{{ n.from_contract }}</a-button>
          <a-button :disabled="busy" @click="seed('material')">{{ n.from_material }}</a-button>
          <a-button :disabled="busy" @click="newBook">{{ n.new_book }}</a-button>
        </div>
      </section>

      <section class="main">
        <div class="row">
          <span class="head" data-kind="data" :title="data?.head">{{ data?.head }}</span>
          <a-button :disabled="busy || !canEdit || bookId === null" @click="openForm('book', null)">{{ n.edit_book }}</a-button>
        </div>

        <div ref="itemsBox" class="block">
          <div class="row">
            <span class="block-title">{{ n.items }}</span>
            <div class="acts right">
              <a-button :disabled="busy || bookId === null" @click="openForm('item', null)">{{ n.add }}</a-button>
              <a-button :disabled="busy || !canEdit || itemSel.length !== 1" @click="editSelected('items')">{{ n.edit }}</a-button>
              <a-button danger :disabled="busy || !canEdit || !itemSel.length" @click="removeSelected('items')">{{ n.delete }}</a-button>
            </div>
          </div>
          <div class="table">
            <DetailsTable :columns="meta.item_columns" :rows="itemRows" :selected="itemSel" arrows
                          @selectall="itemPick.selectAll()" @copied="(s: string) => say(s)"
                          @pick="(id: number, ev: MouseEvent) => pickRow('items', id, ev)"
                          @open="(id: number) => openRow('items', id)"
                          @menu="(ev: MouseEvent, id: number | null) => rowMenu('items', ev, id)" @clear="itemPick.clear()" />
          </div>
        </div>

        <div ref="rulesBox" class="block">
          <div class="row">
            <span class="block-title">{{ n.rules }}</span>
            <div class="acts right">
              <a-button :disabled="busy || bookId === null" @click="openForm('rule', null)">{{ n.add }}</a-button>
              <a-button :disabled="busy || !canEdit || ruleSel.length !== 1" @click="editSelected('rules')">{{ n.edit }}</a-button>
              <a-button danger :disabled="busy || !canEdit || !ruleSel.length" @click="removeSelected('rules')">{{ n.delete }}</a-button>
            </div>
          </div>
          <div class="table">
            <DetailsTable :columns="meta.rule_columns" :rows="ruleRows" :selected="ruleSel" arrows
                          @selectall="rulePick.selectAll()" @copied="(s: string) => say(s)"
                          @pick="(id: number, ev: MouseEvent) => pickRow('rules', id, ev)"
                          @open="(id: number) => openRow('rules', id)"
                          @menu="(ev: MouseEvent, id: number | null) => rowMenu('rules', ev, id)" @clear="rulePick.clear()" />
          </div>
        </div>

        <div class="row">
          <a-input v-model:value="trial.text" class="spec" :placeholder="n.spec" :aria-label="n.spec" allow-clear
                   @press-enter="runTrial" />
          <a-button :disabled="busy || bookId === null" @click="runTrial">{{ n.trial }}</a-button>
        </div>
        <ul class="trial-lines" data-kind="data">
          <li v-for="(line, i) in trial.lines" :key="i">{{ line }}</li>
        </ul>
      </section>
    </div>

    <FieldsDialog :open="dlg.open" :title="dlg.title" :fields="dlg.fields" :ok-text="dlg.ok" :busy="busy" :save="dlg.save"
                  @close="dlg.open = false" />
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on"
                 @close="menu.open = false" />
  </div>
</template>

<style scoped>
.agreed-wrap {
  container-type: inline-size;
}

.agreed {
  display: grid;
  grid-template-columns: minmax(220px, 320px) minmax(0, 1fr);
  gap: 12px;
  align-items: start;
}

/* 窄了（开着明言AI 时工作区只有一半宽）：价目表在上、条目在下 */
@container (max-width: 760px) {
  .agreed {
    grid-template-columns: minmax(0, 1fr);
  }
}

.side,
.main,
.block {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.acts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.right {
  margin-left: auto;
}

.block-title {
  font-weight: 600;
  color: var(--text-primary);
}

.head {
  flex: 1;
  min-width: 0;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.table {
  height: calc(200px * var(--font-scale, 1));
}

.books-table {
  height: calc(240px * var(--font-scale, 1));
}

.spec {
  flex: 1;
  min-width: 160px;
}

.trial-lines {
  margin: 0;
  padding: 0 0 0 4px;
  list-style: none;
  color: var(--text-primary);
}
</style>
