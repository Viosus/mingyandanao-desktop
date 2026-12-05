<!-- 报价页「价目表」→「流动价格」那一张表（2026-12-04 报价改版），照电脑版 activity/brand_table_panel.py：材料类别 × 厂家品牌 → 价。
     - 列照服务端交的 `brand_columns`（序号 / 材料类别 / 厂家品牌 / 价格 / 单位 / 生效日期 / 最近改动）；一类一块，类别那一格只在这一类第一行写；
     - 「其他」能展开（右键「展开」或双击品牌那一格），成员一行一行摆在它下面、价格写「同其他」；服务端恒把成员行交过来，
       收没收由这里按那一行「其他」的编号记（缺省收着，同电脑版）；
     - **双击「价格」那一格直接改**（回车写库，Esc 不改）；在成员那一行改价 = 把它从「其他」里**单列出来**、带上这个价；
     - 右键（同电脑版 build_menu，做不了的不摆）：改价 / 展开、收起 / 其他里包含 / 并回其他 / 设为缺省 / 改名 / 上移 / 下移 / 删除；
       成员行「单列出来」；每一行都有 加一个品牌 / 改这一类 / 上移这一类、下移这一类（这一类第一行）/ 删除这一类；问 AI；
     - 顶上一排：加一类 / 加一个品牌 / 导入调价单（调价单 2026-12-04 起改投到这张表）；表下面「改动记录」摆选中那一行的历史（数据）；
     - 几扇小窗（加一类、改一类、加一个品牌、改价带生效日期、改名、其他里包含）一扇通吃（同电脑版 brand_row_dialog.FieldsDialog）：
       没成留着窗、那一句写在窗底下，成了就关；「种类」选的不是原片时颜色与厚度那几格藏起来。
     只给有「维护价格」的人（报价页那一段按 `meta.can_edit` 摆这个页签，服务端照样 403）。判权限、核、写、记历史全在
     bll/pricing/brand_table（电脑版同一份），这里只摆、只把人点的交过去；改了价发 `changed`。 -->
<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { api, errorText } from '../api'
import { prefill } from '../chat/chatState'
import { askConfirm } from '../dialogs'
import { zh } from '../locale/zh-CN'
import { isBuilt } from '../pages/registry'
import type { BrandBlock, BrandLine, BrandPayload, BrandTableRow, NoticeRow, PriceMeta } from '../quoteTypes'
import { can } from '../session'
import type { MenuEntry } from '../types'
import { pickFiles, uploadFiles } from '../uploads'
import ContextMenu from './ContextMenu.vue'

const props = defineProps<{ meta: PriceMeta }>()
const emit = defineEmits<{ (e: 'say', text: string, bad: boolean): void; (e: 'changed'): void }>()

const RAW_GLASS = 'raw_glass'

const rows = ref<BrandTableRow[]>([])
const blocks = ref<BrandBlock[]>([])
/** 展开着的「其他」（那一行的编号） */
const expanded = ref<number[]>([])
/** 选中的那一行（单选，同电脑版 SingleSelection） */
const cur = ref('')
/** 正在改价的那一格 */
const editing = ref<{ key: string; text: string; start: string } | null>(null)
const editInput = ref<HTMLInputElement | null>(null)
const busy = ref(false)
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })

const names = computed(() => props.meta.brand_names ?? {})
const columns = computed(() => props.meta.brand_columns ?? [])
const priceCol = computed(() => {
  const at = columns.value.indexOf(names.value.price || '')
  return at >= 0 ? at : 3
})
const brandCol = computed(() => {
  const at = columns.value.indexOf(names.value.brand || '')
  return at >= 0 ? at : 2
})

function keyOf(r: BrandTableRow): string {
  return `${r.kind}:${r.rule_id}:${r.brand}`
}

const shown = computed(() => rows.value.filter((r) => r.kind !== 'member' || expanded.value.includes(r.rule_id)))
const current = computed(() => shown.value.find((r) => keyOf(r) === cur.value) ?? null)

function say(text: string, bad = false) {
  emit('say', text, bad)
}

function take(p: BrandPayload) {
  rows.value = p.rows
  blocks.value = p.blocks
  const withMembers = new Set(p.rows.filter((r) => r.kind === 'brand' && r.members?.length).map((r) => r.rule_id))
  expanded.value = expanded.value.filter((id) => withMembers.has(id))
  if (cur.value && !p.rows.some((r) => keyOf(r) === cur.value)) cur.value = ''
  if (p.result) say(p.result, Boolean(p.bad))
}

async function load() {
  try {
    take(await api<BrandPayload>('prices/brands'))
  } catch (err) {
    say(errorText(err), true)
  }
}

/** 做一件事（op 只认服务端 BRAND_OPS 那几样）→ 整张表与那一句；成了发 `changed`。回 [成没成, 那一句] */
async function run(op: string, args: Record<string, unknown>, select = ''): Promise<[boolean, string]> {
  busy.value = true
  try {
    const p = await api<BrandPayload>('prices/brand-op', { method: 'POST', body: { op, args } })
    take(p)
    if (select && p.rows.some((r) => keyOf(r) === select)) cur.value = select
    if (!p.bad) emit('changed')
    return [!p.bad, p.result || '']
  } catch (err) {
    const said = errorText(err)
    say(said, true)
    return [false, said]
  } finally {
    busy.value = false
  }
}

function blockOf(cat: string): BrandBlock | null {
  return blocks.value.find((b) => b.cat === cat) ?? null
}

function lineOf(ruleId: number): { block: BrandBlock | null; line: BrandLine | null } {
  for (const b of blocks.value) {
    const line = b.brands.find((x) => x.rule_id === ruleId)
    if (line) return { block: b, line }
  }
  return { block: null, line: null }
}

function numText(v: number | null | undefined): string {
  return v === null || v === undefined ? '' : String(v)
}

/** 改价那一格的输入框（在 v-for 里，用函数 ref 拿那一个） */
function setEditInput(el: unknown) {
  editInput.value = (el as HTMLInputElement | null) ?? null
}

const history = computed(() => {
  const r = current.value
  if (!r || r.kind !== 'brand') return [] as string[]
  return lineOf(r.rule_id).line?.history ?? []
})

function toggle(ruleId: number) {
  expanded.value = expanded.value.includes(ruleId) ? expanded.value.filter((x) => x !== ruleId) : [...expanded.value, ruleId]
}

// ---------------------------------------------------------------- 双击：改价 / 展开收起

function cellDblClick(r: BrandTableRow, col: number) {
  if (col === priceCol.value && (r.kind === 'brand' || r.kind === 'member')) {
    const start = r.kind === 'brand' ? numText(lineOf(r.rule_id).line?.amount) : ''
    editing.value = { key: keyOf(r), text: start, start }
    void nextTick(() => {
      editInput.value?.focus()
      editInput.value?.select()
    })
    return
  }
  if (col === brandCol.value && r.members?.length) toggle(r.rule_id)
}

function cancelEdit() {
  editing.value = null
}

/** 改完回车（或点别处）：品牌那一行就地改价，成员那一行单列出来带上这个价；没改就不交 */
async function commitEdit() {
  const ed = editing.value
  if (!ed) return
  editing.value = null
  const text = ed.text.trim()
  if (text === ed.start.trim()) return
  const r = rows.value.find((x) => keyOf(x) === ed.key)
  if (!r) return
  if (r.kind === 'brand') await run('edit_price', { rule_id: r.rule_id, amount: text }, ed.key)
  else if (r.kind === 'member') {
    if (!text || text === names.value.same_as_other) return
    await run('split', { rule_id: r.rule_id, member: r.brand, amount: text })
  }
}

function onEditKey(ev: KeyboardEvent) {
  if (ev.key === 'Enter') {
    ev.preventDefault()
    void commitEdit()
  } else if (ev.key === 'Escape') {
    ev.preventDefault()
    cancelEdit()
  }
}

// ---------------------------------------------------------------- 小窗（同电脑版 FieldsDialog）

interface Field {
  key: string
  name: string
  /** text / num / date / choice / list（几个名字，逗号顿号隔开） */
  kind: 'text' | 'num' | 'date' | 'choice' | 'list'
  value: string
  options?: { value: string; label: string }[]
  /** 只在另一格是这几个值时才摆 */
  shownWhen?: [string, string[]]
}

const dlg = ref<{ open: boolean; title: string; fields: Field[]; values: Record<string, string>; said: string;
  save: ((v: Record<string, unknown>) => Promise<[boolean, string]>) | null }>(
  { open: false, title: '', fields: [], values: {}, said: '', save: null })

function openDialog(title: string, fields: Field[], save: (v: Record<string, unknown>) => Promise<[boolean, string]>) {
  const values: Record<string, string> = {}
  for (const f of fields) values[f.key] = f.value
  dlg.value = { open: true, title, fields, values, said: '', save }
}

function fieldShown(f: Field): boolean {
  if (!f.shownWhen) return true
  return f.shownWhen[1].includes(dlg.value.values[f.shownWhen[0]] ?? '')
}

/** 眼下填的那几格（藏着的不交；list 那种拆成几个名字） */
function dialogValues(): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const f of dlg.value.fields) {
    if (!fieldShown(f)) continue
    const v = String(dlg.value.values[f.key] ?? '').trim()
    out[f.key] = f.kind === 'list' ? v.split(/[,，、]/).map((x) => x.trim()).filter(Boolean) : v
  }
  return out
}

async function saveDialog() {
  const save = dlg.value.save
  if (!save) return
  const [ok, said] = await save(dialogValues())
  dlg.value.said = said
  if (ok) dlg.value.open = false
}

function categoryFields(block?: BrandBlock): Field[] {
  const n = names.value
  const kinds = props.meta.brand_kinds ?? []
  const glassOn: [string, string[]] | undefined = block ? undefined : ['kind', [RAW_GLASS]]
  const out: Field[] = []
  if (!block) {
    out.push({ key: 'kind', name: n.kind || '', kind: 'choice', options: kinds,
      value: kinds.find((k) => k.value === RAW_GLASS)?.value ?? kinds[0]?.value ?? '' })
  }
  out.push({ key: 'name', name: n.name || '', kind: 'text', value: block?.name ?? '' })
  if (!block || block.kind === RAW_GLASS) {
    const glass = props.meta.glass_choices ?? []
    out.push(
      { key: 'glass', name: n.glass || '', kind: 'choice', value: block?.glass || glass[0] || '',
        options: glass.map((g) => ({ value: g, label: g })), shownWhen: glassOn },
      { key: 'thickness_min', name: n.thickness_min || '', kind: 'num', value: numText(block?.thickness_min), shownWhen: glassOn },
      { key: 'thickness_max', name: n.thickness_max || '', kind: 'num', value: numText(block?.thickness_max), shownWhen: glassOn },
    )
  }
  return out
}

function addCategory() {
  openDialog(names.value.add_category || '', categoryFields(), (v) => run('add_category', v))
}

function editCategory(cat: string) {
  const blk = blockOf(cat)
  if (!blk) return
  openDialog(zh.data.editNamed(blk.name), categoryFields(blk), (v) => {
    const args: Record<string, unknown> = { cat, name: v.name }
    if (blk.kind === RAW_GLASS) Object.assign(args, { glass: v.glass, thickness_min: v.thickness_min, thickness_max: v.thickness_max })
    return run('edit_category', args)
  })
}

function addBrand(cat = '') {
  const want = cat || current.value?.cat || blocks.value[0]?.cat || ''
  const blk = blockOf(want)
  if (!blk) {
    say(zh.result.noBrandCategory, true)
    return
  }
  const n = names.value
  openDialog(zh.data.withNote(n.add_brand || '', blk.name), [
    { key: 'brand', name: n.brand || '', kind: 'text', value: '' },
    { key: 'amount', name: n.price || '', kind: 'num', value: '' },
    { key: 'members', name: n.members || '', kind: 'list', value: '' },
  ], (v) => run('add_brand', { cat: blk.cat, brand: v.brand, amount: v.amount, members: v.members }))
}

function priceDialog(ruleId: number) {
  const { block, line } = lineOf(ruleId)
  if (!block || !line) return
  const n = names.value
  openDialog(zh.data.withNote(zh.name.editPrice, `${block.name} ${line.brand}`), [
    { key: 'amount', name: n.price || '', kind: 'num', value: numText(line.amount) },
    { key: 'valid_from', name: n.valid_from || '', kind: 'date', value: '' },
  ], (v) => run('edit_price', { rule_id: ruleId, amount: v.amount, valid_from: v.valid_from },
    `brand:${ruleId}:${line.brand}`))
}

function renameDialog(ruleId: number) {
  const { line } = lineOf(ruleId)
  if (!line) return
  openDialog(names.value.rename || '', [{ key: 'name', name: names.value.brand || '', kind: 'text', value: line.brand }],
    (v) => run('rename', { rule_id: ruleId, name: v.name }))
}

function membersDialog(ruleId: number) {
  const { line } = lineOf(ruleId)
  if (!line) return
  openDialog(names.value.members || '', [{ key: 'members', name: names.value.members || '', kind: 'list',
    value: line.members.join('、') }], (v) => run('members', { rule_id: ruleId, members: v.members }))
}

async function askDelete(what: string): Promise<boolean> {
  const n = names.value.delete || zh.name.delete
  return askConfirm({ title: n, body: zh.data.deleteNamedAsk(what), ok: n, danger: true })
}

// ---------------------------------------------------------------- 右键（同电脑版 build_menu：只有名字，做不了的不摆）

function pickRow(r: BrandTableRow) {
  cur.value = keyOf(r)
}

function firstOf(cat: string): BrandTableRow | null {
  return shown.value.find((r) => r.cat === cat) ?? null
}

function rowMenu(ev: MouseEvent, r: BrandTableRow) {
  ev.preventDefault()
  pickRow(r)
  if (!props.meta.can_edit) return
  const n = names.value
  const blk = blockOf(r.cat)
  const rid = r.rule_id
  const entries: MenuEntry[] = []
  const acts: Record<string, () => void> = {}
  const add = (key: string, label: string, fn: () => void, danger = false) => {
    entries.push({ key, label, danger })
    acts[key] = fn
  }
  const sep = () => {
    if (entries.length && !entries[entries.length - 1].divider) entries.push({ key: `sep${entries.length}`, label: '', divider: true })
  }
  if (r.kind === 'brand') {
    add('price', zh.name.editPrice, () => priceDialog(rid))
    if (r.members?.length) {
      add('toggle', expanded.value.includes(rid) ? zh.name.collapse : zh.name.expand, () => toggle(rid))
      add('members', n.members || '', () => membersDialog(rid))
    } else if (!r.is_other && rows.value.some((x) => x.cat === r.cat && x.kind === 'brand' && x.is_other)) {
      add('merge', n.merge || '', () => void run('merge', { rule_id: rid }))
    }
    if (r.is_other && !r.members?.length) add('members', n.members || '', () => membersDialog(rid))
    add('default', n.default || '', () => void run('default', { cat: r.cat, brand: r.brand }))
    add('rename', n.rename || '', () => renameDialog(rid))
    add('up', n.up || '', () => void run('move', { rule_id: rid, delta: -1 }, keyOf(r)))
    add('down', n.down || '', () => void run('move', { rule_id: rid, delta: 1 }, keyOf(r)))
    sep()
    add('delete', n.delete || '', () => void askDelete(r.brand).then((yes) => (yes ? run('delete', { rule_id: rid }) : null)), true)
  } else if (r.kind === 'member') {
    add('split', n.split || '', () => void run('split', { rule_id: rid, member: r.brand }))
  }
  if (blk) {
    sep()
    add('add_brand', n.add_brand || '', () => addBrand(r.cat))
    add('edit_cat', zh.name.editCategory, () => editCategory(r.cat))
    if (r.kind === 'cat' || (r.kind === 'brand' && firstOf(r.cat) === r)) {
      add('cat_up', zh.name.moveCategoryUp, () => void run('move', { rule_id: blk.rule_id, delta: -1 }))
      add('cat_down', zh.name.moveCategoryDown, () => void run('move', { rule_id: blk.rule_id, delta: 1 }))
    }
    add('delete_cat', zh.name.deleteCategory,
      () => void askDelete(blk.name).then((yes) => (yes ? run('delete_category', { cat: r.cat }) : null)), true)
  }
  if (isBuilt('chat') && can('chat')) {
    sep()
    add('ask', zh.name.askAi, () => prefill(zh.data.brandAsk(blk?.name ?? '', r.brand)))
  }
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items: entries, on: (key: string) => {
    menu.value.open = false
    acts[key]?.()
  } }
}

// ---------------------------------------------------------------- 调价单（2026-12-04 起改投到这张表）

const notice = ref({ open: false, token: '', file: '', text: '', supplier: '', validFrom: '', rows: [] as NoticeRow[],
  picks: [] as number[], said: '' })

/** 厂家那一格的补全：表里原片那几类的品牌名（「其他」那一行不算，同 brand_table.suppliers） */
const suppliers = computed(() => {
  const others = new Set(rows.value.filter((r) => r.kind === 'brand' && r.is_other).map((r) => r.rule_id))
  const out: string[] = []
  for (const b of blocks.value) {
    if (b.kind !== RAW_GLASS) continue
    for (const line of b.brands) {
      for (const name of others.has(line.rule_id) ? line.members : [line.brand]) {
        if (name && !out.includes(name)) out.push(name)
      }
    }
  }
  return out
})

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
  return { token: n.text.trim() ? '' : n.token, text: n.text, supplier: n.supplier, valid_from: n.validFrom }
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
  busy.value = true
  try {
    const p = await api<BrandPayload>('prices/notice/apply', { method: 'POST', body: { ...noticeBody(), picks: notice.value.picks } })
    take(p)
    if (!p.bad) {
      notice.value.open = false
      emit('changed')
    } else notice.value.said = p.result || ''
  } catch (err) {
    notice.value.said = errorText(err)
  } finally {
    busy.value = false
  }
}

onMounted(() => void load())
</script>

<template>
  <div class="brands">
    <div class="acts">
      <a-button :disabled="busy" @click="addCategory">{{ names.add_category }}</a-button>
      <a-button :disabled="busy" @click="addBrand()">{{ names.add_brand }}</a-button>
      <a-button class="notice-btn" type="primary" :disabled="busy" @click="openNotice">{{ meta.names.notice }}</a-button>
    </div>
    <div class="table" tabindex="0">
      <table>
        <thead>
          <tr><th v-for="c in columns" :key="c">{{ c }}</th></tr>
        </thead>
        <tbody>
          <tr v-for="r in shown" :key="keyOf(r)" :class="{ on: keyOf(r) === cur, member: r.kind === 'member' }"
              @click="pickRow(r)" @contextmenu="(ev: MouseEvent) => rowMenu(ev, r)">
            <td v-for="(v, i) in r.cells" :key="i" :title="v" data-kind="data" @dblclick="cellDblClick(r, i)">
              <input v-if="editing && editing.key === keyOf(r) && i === priceCol" :ref="setEditInput" v-model="editing.text"
                     class="edit" :aria-label="names.price" @keydown="onEditKey" @blur="commitEdit" @click.stop
                     @dblclick.stop />
              <template v-else>{{ v }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <span class="history-title">{{ names.history }}</span>
    <ul class="history" data-kind="data">
      <li v-for="(line, i) in history" :key="i">{{ line }}</li>
    </ul>

    <a-modal :open="dlg.open" :title="dlg.title" width="440px" @cancel="dlg.open = false">
      <div class="param-form">
        <template v-for="f in dlg.fields" :key="f.key">
          <template v-if="fieldShown(f)">
            <span class="param-label">{{ f.name }}</span>
            <a-select v-if="f.kind === 'choice'" v-model:value="dlg.values[f.key]" :options="f.options" :aria-label="f.name" />
            <a-date-picker v-else-if="f.kind === 'date'" :value="dlg.values[f.key] || undefined" value-format="YYYY-MM-DD"
                           :aria-label="f.name"
                           @change="(v: unknown) => (dlg.values[f.key] = typeof v === 'string' ? v : '')" />
            <a-input v-else v-model:value="dlg.values[f.key]" :aria-label="f.name" @press-enter="saveDialog" />
          </template>
        </template>
      </div>
      <span class="said" data-kind="data">{{ dlg.said }}</span>
      <template #footer>
        <a-button @click="dlg.open = false">{{ zh.name.cancel }}</a-button>
        <a-button type="primary" :disabled="busy" @click="saveDialog">{{ zh.name.ok }}</a-button>
      </template>
    </a-modal>

    <a-modal :open="notice.open" :title="meta.names.notice_title" :ok-text="meta.names.notice_apply"
             :ok-button-props="{ disabled: !notice.picks.length || busy }" width="720px"
             @ok="applyNotice" @cancel="notice.open = false">
      <div class="notice">
        <div class="acts">
          <a-button @click="noticeFile">{{ meta.names.notice_file }}</a-button>
          <span class="file" data-kind="data">{{ notice.file }}</span>
        </div>
        <textarea v-model="notice.text" class="notice-text" rows="4" :placeholder="meta.names.notice_text"
                  :aria-label="meta.names.notice_text" />
        <div class="acts">
          <a-auto-complete v-model:value="notice.supplier" class="field" :placeholder="meta.names.supplier"
                           :aria-label="meta.names.supplier" :options="suppliers.map((s) => ({ value: s }))" />
          <a-date-picker class="field" :value="notice.validFrom || undefined" value-format="YYYY-MM-DD"
                         :placeholder="meta.names.valid_from" :aria-label="meta.names.valid_from"
                         @change="(v: unknown) => (notice.validFrom = typeof v === 'string' ? v : '')" />
          <a-button @click="readNotice">{{ meta.names.notice_read }}</a-button>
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
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on"
                 @close="menu.open = false" />
  </div>
</template>

<style scoped>
.brands {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.acts {
  display: flex;
  gap: 6px;
  align-items: center;
}

.notice-btn {
  margin-left: auto;
}

.table {
  height: calc(360px * var(--font-scale, 1));
  background: var(--bg-panel);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  overflow: auto;
  outline: none;
}

table {
  width: 100%;
  border-collapse: collapse;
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
  max-width: 360px;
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

tbody tr.member td {
  color: var(--text-secondary);
}

.edit {
  width: 100%;
  font: inherit;
  padding: 2px 6px;
  border: 1px solid var(--accent-primary);
  border-radius: var(--radius-button);
  background: var(--bg-input);
  color: var(--text-primary);
  box-sizing: border-box;
}

.history-title {
  color: var(--text-secondary);
}

.history {
  margin: 0;
  padding: 0 0 0 4px;
  list-style: none;
  max-height: calc(130px * var(--font-scale, 1));
  overflow: auto;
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

.notice {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.notice-text {
  width: 100%;
  font: inherit;
}

.field {
  flex: 1;
  min-width: 0;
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
  position: static;
  height: auto;
  max-width: none;
}

.notice-table tr.off td {
  color: var(--text-faint);
}

.file,
.said {
  color: var(--text-secondary);
}
</style>
