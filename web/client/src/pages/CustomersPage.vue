<!-- 侧栏「客户」页（2026-10-26 网页版第 1 期），照电脑版 activity/customers_activity.py：明言大脑服务器上的客户档案，
     手机端与电脑版同一份，网页版不另存一份。两层：
     - 列表：客户 · 数目 · 搜索（打字停手才问、回车立刻问）· 刷新 · 双端同步 · 新建客户；卡片（双击 / 回车打开，右键：打开、复制全部信息、
       全选、在资源里找这家的合同、删除客户…）；「加载更多」——两次请求之间顺序变了（多了一家、少了一家）就从头整段重取；
     - 编辑区：返回客户列表 · 客户名 · 在资源里找这家的合同 → 一条状态 → 基本信息 / 开票与账期 / 联系人 → 历史记录 → 上次这家 →
       删除客户 / 保存。
     保存的几道闸全在服务端（bll/brain/customer_flow）：只发改了的；带联系人或开户行先重读，撞上别处改过回来问「仍然保存 / 重新载入」；
     新建超时说「不确定存上没有」、不给重试，给「刷新列表」按名字认刚才那一家（认过还要存，先停一下、再点才真的新建）；
     改已有的超时给「重新读一遍」，读回来认得出上一趟已经存上了。电话离开那一格去查是不是挂在别家名下，只提醒不拦。
     双端同步（2026-10-26 第 2 期）：手机端 ⇄ 本厂公司库的客户表，读两边、清单窗（components/CustomerSyncDialog.vue）里认 / 勾 / 选、
     点了「同步」才写；判据与字在 bll/brain/sync_customers.py、sync_view.py，服务端在 web/server/routers/customer_sync.py。
     参数：{focus:'new', name?, phone?, link_meeting_id?}、{customer_id}、{keyword}（同电脑版 apply_params）。
     编辑区是这一页里的一层，记在地址上（#/customers?customer_id=N、?focus=new）：返回圆钮先回客户列表（同电脑版 handle_back）；
     编辑区里有没保存的改动时，换到列表、另一家、别的页之前都先问一句「放弃改动 / 继续编辑」（草稿不悄悄丢）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, type RouteLocationNormalized } from 'vue-router'
import { api, errorText } from '../api'
import type {
  ContactDraft, CreatedVerdict, CustomerCard, CustomerDraft, CustomerPayload, CustomersMeta, CustomersPayload,
  HistoryPayload, InvoiceDraft, LicenseMeta, RecapPayload, RecheckResult, SaveOutcome,
} from '../brainTypes'
import { downloadInvoiceRequest, downloadLicense, uploadLicense } from '../brainFiles'
import CardGrid from '../components/CardGrid.vue'
import ChoiceChips from '../components/ChoiceChips.vue'
import ConfirmBox from '../components/ConfirmBox.vue'
import ContextMenu from '../components/ContextMenu.vue'
import CustomerSyncDialog from '../components/CustomerSyncDialog.vue'
import IconButton from '../components/IconButton.vue'
import StateLine from '../components/StateLine.vue'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { useSelection } from '../composables/selection'
import type { SyncMeta, SyncStart, SyncState } from '../customerProfileTypes'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { go, goBack, router, trail } from '../router'
import { can, session } from '../session'
import type { MenuEntry } from '../types'
import { askAi } from '../chat/chatState'
import { isBuilt } from './registry'

interface StateMsg {
  text: string
  tone: string
  busy?: boolean
  action?: string
  fn?: () => void
}

const route = useRoute()
const meta = ref<CustomersMeta | null>(null)
const view = ref<'list' | 'detail'>('list')
const pageTitle = computed(() => session.shell?.pages?.customers || '')

// ---- 列表
const cards = ref<CustomerCard[]>([])
const total = ref<number | null>(null)
const pageFull = ref(false)
const admin = ref(false)
const listed = ref(false)
const query = ref('')
const search = ref('')
const moreText = ref('')
const countTip = ref('')
const moreBusy = ref(false)
const listState = ref<StateMsg>({ text: '', tone: 'info' })
const sel = useSelection<number | string>(() => cards.value.map((c) => c.key))
let listSeq = 0
let debounce: number | undefined

// ---- 编辑区
const cid = ref<number | null>(null)
const isNew = ref(false)
const original = ref<CustomerPayload | null>(null)
const draft = ref<CustomerDraft>(emptyDraft())
const pristine = ref('')
const title = ref('')
const lastContact = ref('')
const linkMeetingId = ref<number | null>(null)
const detailState = ref<StateMsg>({ text: '', tone: 'info' })
const writing = ref(false)
const history = ref<HistoryPayload | null>(null)
const historyState = ref<StateMsg>({ text: '', tone: 'info' })
const recap = ref<RecapPayload | null>(null)
const recapState = ref<StateMsg>({ text: '', tone: 'info' })
const phoneNotes = reactive<Record<number, string>>({})
const unsureCreate = ref<{ name: string; since: string; state: string; note: string; act: boolean } | null>(null)
const unsureUpdate = ref<{ sent: CustomerDraft; original: CustomerPayload; note: string } | null>(null)
const conflict = ref<CustomerPayload | null>(null)
const ask = ref<{ title: string; body: string; ok: string; cancel: string; danger: boolean; then: () => void;
  no?: () => void } | null>(null)
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
let detailSeq = 0
// ---- 营业执照与开票申请（契约 v0.31）
const license = ref<LicenseMeta | null>(null)
const licenseBusy = ref('')
const licenseInput = ref<HTMLInputElement | null>(null)
const readBox = ref<{ values: Record<string, string>; checked: string[]; warnings: string[] } | null>(null)
const invoice = ref<{ draft: InvoiceDraft; rows: Record<string, string>[]; project: string; remark: string; fee: string;
  error: string; busy: boolean } | null>(null)
const billing = computed(() => (meta.value?.billing ?? null) as Record<string, any> | null)

const names = computed(() => meta.value?.names ?? {})
const said = computed(() => meta.value?.said ?? {})
const labels = computed(() => meta.value?.labels ?? {})
const contactLabels = computed(() => meta.value?.contact_labels ?? {})
const count = computed(() => (total.value !== null ? total.value : pageFull.value ? null : cards.value.length))
const hasMore = computed(() => listed.value && (total.value !== null ? cards.value.length < total.value : pageFull.value))
const dirty = computed(() => view.value === 'detail' && pristine.value !== snapshot(draft.value))

function emptyDraft(): CustomerDraft {
  return {
    name: '', short_name: '', company_type: null, enterprise_nature: null, staff_size_text: '', industry: '',
    source_channel: '', tax_no: '', bank_name: '', bank_account: '', address: '', credit_note: '',
    invoice_title: '', invoice_address: '', invoice_phone: '', contacts: [],
  }
}

function emptyContact(): ContactDraft {
  return { id: null, name: '', role: '', phone: '', wechat: '', note: '', decision_role: null, is_primary: false }
}

function snapshot(d: CustomerDraft): string {
  return JSON.stringify(d)
}

function fill(tmpl: string, values: Record<string, string>): string {
  return Object.entries(values).reduce((s, [k, v]) => s.split(`{${k}}`).join(v), tmpl || '')
}

function draftName(): string {
  return draft.value.name.trim() || title.value || names.value.new_title || ''
}

// ================================================================ 列表

async function loadMeta() {
  if (meta.value) return
  try {
    meta.value = await api<CustomersMeta>('customers/meta')
  } catch (err) {
    listState.value = { text: errorText(err), tone: 'error' }
  }
}

async function load(opts: { more?: boolean; resync?: number } = {}) {
  const more = !!opts.more
  const tail = more || (opts.resync ?? 0) > 0
  const q = tail ? query.value : search.value.trim()
  const offset = more ? cards.value.length : 0
  const pageSize = meta.value?.page_size ?? 50
  const limit = opts.resync && opts.resync > 0 ? opts.resync : pageSize
  const seq = ++listSeq
  if (more) moreBusy.value = true
  else if (!tail) listState.value = { text: said.value.list_loading || '', tone: 'info', busy: true }
  try {
    const p = await api<CustomersPayload>(
      `customers?q=${encodeURIComponent(q)}&offset=${offset}&limit=${limit}`)
    if (seq !== listSeq) return
    if (more) {
      const have = new Set(cards.value.map((c) => c.key))
      const fresh = p.cards.filter((c) => !have.has(c.key))
      const saysMore = p.total !== null && cards.value.length < p.total
      const shifted = p.total !== null && total.value !== null && p.total !== total.value
      if (fresh.length < p.cards.length || (!fresh.length && saysMore) || shifted) {
        // 两次请求之间顺序变了：接着拼会漏行、或一行都拼不上卡死在「加载更多」——从头整段重取（同电脑版 C14）
        moreBusy.value = false
        await load({ resync: cards.value.length + pageSize })
        return
      }
      cards.value = [...cards.value, ...fresh]
    } else {
      cards.value = p.cards
    }
    total.value = p.total
    pageFull.value = p.page_full
    admin.value = p.admin
    query.value = q
    listed.value = true
    moreText.value = p.more_text
    countTip.value = p.count_tip
    const empty = cards.value.length ? '' : p.empty
    listState.value = pendingList.value
      ? { ...pendingList.value, text: pendingList.value.text + empty }
      : { text: empty, tone: 'info' }
    pendingList.value = null
    sayLiveSync()
    sel.keep()
  } catch (err) {
    if (seq !== listSeq) return
    if (more || tail) {
      listState.value = { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => load({ more: true }) }
    } else {
      cards.value = []
      total.value = null
      listed.value = false
      listState.value = { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => load() }
    }
  } finally {
    if (seq === listSeq) moreBusy.value = false
  }
}

/** 攒着、等列表摆出来时一起说的那一句（「已保存「X」。」「已删除「X」。」） */
const pendingList = ref<StateMsg | null>(null)

function onSearchInput() {
  window.clearTimeout(debounce)
  debounce = window.setTimeout(() => void load(), meta.value?.debounce_ms ?? 400)
}

function searchNow() {
  window.clearTimeout(debounce)
  void load()
}

function cardByKey(key: number | string): CustomerCard | undefined {
  return cards.value.find((c) => c.key === key)
}

function openCard(card: CustomerCard) {
  if (writing.value) {
    listState.value = { text: said.value.busy_open || '', tone: 'warn' }
    return
  }
  if (typeof card.key !== 'number') {
    listState.value = { text: said.value.no_id_open || '', tone: 'warn' }
    return
  }
  // 编辑区是这一页里的一层：记进地址（返回圆钮先回客户列表，同电脑版 handle_back）
  void router.push({ name: 'customers', query: { customer_id: String(card.key) } })
}

function openNew() {
  void router.push({ name: 'customers', query: { focus: 'new' } })
}

function isListPath(path: string): boolean {
  return /^\/customers(\?|$)/.test(path) && !/[?&](customer_id|focus)=/.test(path)
}

/** 回客户列表：上一步就是列表就退回去（不在历史里多攒一条），否则开列表 */
function toList() {
  const prev = trail.value[trail.value.length - 2] || ''
  if (isListPath(prev)) goBack()
  else void router.push({ name: 'customers' })
}

function onCardMenu(ev: MouseEvent, card: CustomerCard | null) {
  if (card) sel.ensure(card.key)
  else sel.clear()
  const picked = sel.selected.value.map((k) => cardByKey(k)).filter((c): c is CustomerCard => !!c)
  const one = picked.length === 1 ? picked[0] : null
  const [copyLabel, copyWhat] = copyLabels(picked.length, true)
  // 「复制「X」」：指针下面那一项（项目名 / 客户 / 那几行，同电脑版 table_menu 卡片上的「复制这一格」）
  const cell = cellTextAt(ev)
  const items: MenuEntry[] = [
    { key: 'open', label: zh.name.open, disabled: !one },
    { key: 'd0', label: '', divider: true },
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !picked.length },
    { key: 'all', label: zh.name.selectAll, disabled: !cards.value.length },
    { key: 'd1', label: '', divider: true },
    { key: 'orders', label: names.value.find_orders || '', disabled: !one },
  ]
  // 岗位用不了的项不摆（2026-11-02，session.can）：删（customers.edit）、问 AI（chat）
  if (can('customers.edit')) {
    items.push({ key: 'delete', label: names.value.delete_menu || '', disabled: !one || typeof one.key !== 'number', danger: true })
  }
  // 问 AI（第 4 期，同电脑版卡片右键）：问句由服务端照电脑版兜底拼法给（卡片上那家客户的名字）
  if (isBuilt('chat') && can('chat')) items.push({ key: 'd2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !picked.length })
  menu.value = {
    open: true, x: ev.clientX, y: ev.clientY, items,
    on: (key) => {
      if (key === 'open' && one) openCard(one)
      else if (key === 'copycell') void copyCell(cell).then((s) => { listState.value = { text: s, tone: 'info' } })
      else if (key === 'copy') void copyText(picked.map((c) => c.copy).join('\n'), copyWhat).then((s) => {
        listState.value = { text: s, tone: 'info' }
      })
      else if (key === 'all') sel.selectAll()
      else if (key === 'orders' && one) findOrders(one.title_missing ? '' : one.title)
      else if (key === 'delete' && one && typeof one.key === 'number') confirmDelete(one.key, one.title, false)
      else if (key === 'ask') {
        void askAi({ kind: 'customers', rows: picked.map((c) => ({ id: c.key, name: c.title_missing ? '' : c.title })) })
      }
    },
  }
}

// ================================================================ 编辑区

function resetDetail() {
  detailSeq++
  original.value = null
  history.value = null
  recap.value = null
  historyState.value = { text: '', tone: 'info' }
  recapState.value = { text: '', tone: 'info' }
  detailState.value = { text: '', tone: 'info' }
  unsureCreate.value = null
  unsureUpdate.value = null
  for (const k of Object.keys(phoneNotes)) delete phoneNotes[Number(k)]
  license.value = null
  licenseBusy.value = ''
  readBox.value = null
  invoice.value = null
}

function putOriginal(c: CustomerPayload) {
  original.value = c
  unsureUpdate.value = null
  draft.value = JSON.parse(JSON.stringify(c.draft))
  pristine.value = snapshot(draft.value)
  title.value = c.title
  lastContact.value = c.last_contact
  license.value = (c.raw?.license as LicenseMeta | undefined) ?? null
}

// ================================================================ 营业执照与开票申请（契约 v0.31）

function licenseLine(): string {
  const m = license.value
  if (!m) return String(billing.value?.license_none ?? '')
  return [m.file_name || '', (m.uploaded_at || '').slice(0, 16), m.uploaded_by || ''].filter(Boolean).join(' · ')
}

function pickLicense() {
  licenseInput.value?.click()
}

async function onLicensePicked(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  const id = cid.value
  if (!file || id === null || licenseBusy.value) return
  licenseBusy.value = String(billing.value?.license_upload ?? '')
  try {
    const c = await uploadLicense<CustomerPayload>(id, file)
    if (cid.value !== id) return
    license.value = (c.raw?.license as LicenseMeta | undefined) ?? null
    detailState.value = { text: '', tone: 'info' }
    const empty = ['invoice_title', 'tax_no', 'invoice_address'].some((k) => !String((draft.value as any)[k] || '').trim())
    if (empty) void readLicense()
  } catch (err) {
    detailState.value = { text: errorText(err), tone: 'error' }
  } finally {
    licenseBusy.value = ''
  }
}

async function openLicense() {
  const id = cid.value
  if (id === null || licenseBusy.value) return
  try {
    await downloadLicense(id, license.value?.file_name || '')
  } catch (err) {
    detailState.value = { text: errorText(err), tone: 'error' }
  }
}

async function readLicense() {
  const id = cid.value
  if (id === null || licenseBusy.value) return
  licenseBusy.value = String(billing.value?.license_read ?? '')
  const current = { invoice_title: draft.value.invoice_title, tax_no: draft.value.tax_no,
    invoice_address: draft.value.invoice_address }
  try {
    const got = await api<{ values: Record<string, string>; checked: string[]; warnings: string[] }>(
      `customers/${id}/license/read`, { method: 'POST', body: { current } })
    if (cid.value !== id) return
    readBox.value = got
  } catch (err) {
    detailState.value = { text: errorText(err), tone: 'error' }
  } finally {
    licenseBusy.value = ''
  }
}

function applyRead() {
  const box = readBox.value
  readBox.value = null
  if (!box) return
  const d = draft.value
  for (const k of box.checked) {
    const v = box.values[k]
    if (!v) continue
    if (k === 'invoice_title') {
      d.invoice_title = v
      if (!d.name.trim()) d.name = v
    } else if (k === 'tax_no') d.tax_no = v
    else if (k === 'invoice_address') d.invoice_address = v
  }
}

function toggleRead(k: string, on: boolean) {
  const box = readBox.value
  if (!box) return
  box.checked = on ? [...new Set([...box.checked, k])] : box.checked.filter((x) => x !== k)
}

function deleteLicense() {
  const id = cid.value
  if (id === null || !license.value) return
  ask.value = {
    title: String(billing.value?.license_delete ?? ''), body: `「${title.value}」`, ok: names.value.delete_ok || '',
    cancel: names.value.delete_cancel || '', danger: true,
    then: async () => {
      licenseBusy.value = String(billing.value?.license_delete ?? '')
      try {
        const c = await api<CustomerPayload>(`customers/${id}/license/delete`, { method: 'POST', body: {} })
        if (cid.value === id) license.value = (c.raw?.license as LicenseMeta | undefined) ?? null
      } catch (err) {
        detailState.value = { text: errorText(err), tone: 'error' }
      } finally {
        licenseBusy.value = ''
      }
    },
  }
}

function blankRow(rate: string): Record<string, string> {
  const row: Record<string, string> = {}
  for (const [k] of billing.value?.item_columns ?? []) row[k] = k === 'tax_rate' ? rate : ''
  return row
}

async function openInvoice() {
  const id = cid.value
  if (id === null) return
  if (dirty.value) {
    detailState.value = { text: zh.result.invoiceUnsaved(draftName()), tone: 'warn' }
    return
  }
  try {
    const d = await api<InvoiceDraft>(`customers/${id}/invoice_request`)
    if (cid.value !== id) return
    invoice.value = { draft: d, rows: [blankRow(d.tax_rate_text || '')], project: '', remark: '', fee: '', error: '',
      busy: false }
  } catch (err) {
    detailState.value = { text: errorText(err), tone: 'error' }
  }
}

function addInvoiceRow() {
  const inv = invoice.value
  if (!inv || inv.rows.length >= (inv.draft.max_items || 20)) return
  inv.rows.push(blankRow(inv.draft.tax_rate_text || ''))
}

async function makeInvoice() {
  const inv = invoice.value
  const id = cid.value
  if (!inv || id === null || inv.busy) return
  inv.busy = true
  inv.error = ''
  try {
    await downloadInvoiceRequest(id, { rows: inv.rows, project: inv.project, remark: inv.remark, fee: inv.fee })
    invoice.value = null
  } catch (err) {
    inv.error = errorText(err)
  } finally {
    inv.busy = false
  }
}

async function openCustomer(id: number) {
  resetDetail()
  view.value = 'detail'
  isNew.value = false
  cid.value = id
  linkMeetingId.value = null
  title.value = ''
  lastContact.value = ''
  draft.value = emptyDraft()
  pristine.value = snapshot(draft.value)
  const seq = detailSeq
  detailState.value = { text: said.value.detail_loading || '', tone: 'info', busy: true }
  try {
    const c = await api<CustomerPayload>(`customers/${id}`)
    if (seq !== detailSeq) return
    putOriginal(c)
    detailState.value = { text: '', tone: 'info' }
    void loadSide()
  } catch (err) {
    if (seq !== detailSeq) return
    detailState.value = { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => void openCustomer(id) }
  }
}

function beginNew(prefill: { name?: string; phone?: string; link?: number | null }) {
  resetDetail()
  view.value = 'detail'
  isNew.value = true
  cid.value = null
  title.value = names.value.new_title || ''
  lastContact.value = ''
  linkMeetingId.value = prefill.link ?? null
  const d = emptyDraft()
  d.name = prefill.name || ''
  if (prefill.phone) d.contacts.push({ ...emptyContact(), phone: prefill.phone })
  draft.value = d
  pristine.value = snapshot(emptyDraft())
}

async function loadSide() {
  const id = cid.value
  if (id === null || isNew.value) return
  const seq = detailSeq
  historyState.value = { text: said.value.history_loading || '', tone: 'info', busy: true }
  recapState.value = { text: said.value.recap_loading || '', tone: 'info', busy: true }
  void api<HistoryPayload>(`customers/${id}/history`).then((h) => {
    if (seq !== detailSeq) return
    history.value = h
    historyState.value = { text: h.empty, tone: 'info' }
  }).catch((err) => {
    if (seq !== detailSeq) return
    historyState.value = { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => void loadSide() }
  })
  void api<RecapPayload>(`customers/${id}/recap`).then((r) => {
    if (seq !== detailSeq) return
    recap.value = r
    recapState.value = { text: '', tone: 'info' }
  }).catch((err) => {
    if (seq !== detailSeq) return
    recapState.value = { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => void loadSide() }
  })
}

/** 编辑区收起来、摆列表（不碰地址；草稿就此作废，不再算「没保存的改动」） */
function showList() {
  view.value = 'list'
  resetDetail()
  cid.value = null
  isNew.value = false
  pristine.value = snapshot(draft.value)
}

/** 存成了 / 删掉了之后回列表：那一句攒着、列表摆出来时一起说；地址还停在编辑区的就退回列表（applyRoute 摆、取一遍） */
function leaveDetail(notice = '') {
  showList()
  if (notice) pendingList.value = { text: notice, tone: 'info' }
  if (isListPath(route.fullPath)) void load()
  else toList()
}

/** 有没保存的改动时先问一句（放弃改动 / 继续编辑）；没有改动直接放行 */
function confirmDiscard(): Promise<boolean> {
  if (!dirty.value) return Promise.resolve(true)
  return new Promise((resolve) => {
    ask.value = {
      title: names.value.discard_title || '', body: fill(said.value.discard_body || '', { name: draftName() }),
      ok: names.value.discard_ok || '', cancel: names.value.discard_cancel || '', danger: true,
      then: () => resolve(true), no: () => resolve(false),
    }
  })
}

function back() {
  if (writing.value) return
  if (!isListPath(route.fullPath)) {
    toList()                                   // 没保存的改动由离开编辑区前那一问管（onBeforeRouteUpdate）
    return
  }
  void confirmDiscard().then((ok) => {
    if (ok) {
      showList()
      void load()
    }
  })
}

function findOrders(name: string) {
  const text = (name || '').trim()
  if (text) go('orders', { customer: text })
}

function openMeeting(mid: number | null) {
  if (mid !== null) go('meetings', { meeting_id: mid })
}

// ---- 联系人

function addContact() {
  draft.value.contacts.push(emptyContact())
}

function removeContact(i: number) {
  draft.value.contacts.splice(i, 1)
  delete phoneNotes[i]
}

function setPrimary(i: number, on: boolean) {
  draft.value.contacts.forEach((c, j) => { c.is_primary = on && j === i })
}

async function checkPhone(i: number) {
  const row = draft.value.contacts[i]
  if (!row) return
  const phone = row.phone
  const own = cid.value
  try {
    const got = await api<{ note: string }>(`customers/lookup?phone=${encodeURIComponent(phone)}${own !== null ? `&own=${own}` : ''}`)
    if (draft.value.contacts[i]?.phone !== phone) return     // 查的途中号码又改过：旧结果不写在新号码下面
    phoneNotes[i] = got.note
  } catch (err) {
    phoneNotes[i] = errorText(err)
  }
}

// ---- 写

function say(text: string, tone = 'info', action?: string, fn?: () => void) {
  detailState.value = { text, tone, action, fn }
}

async function save() {
  if (writing.value || view.value !== 'detail') return
  if (!isNew.value && !original.value) return
  if (isNew.value) {
    const u = unsureCreate.value
    if (u && u.state === 'confirm') {
      unsureCreate.value = null
    } else if (u && (u.state === 'found' || u.state === 'undecided')) {
      // 查过（已经有了 / 说不准）：提醒一次，再点才真的新建（C11）
      const note = (u.state === 'found' ? said.value.found_save : said.value.undecided_save) || ''
      Object.assign(u, { state: 'confirm', note })
      say(note, 'warn')
      return
    } else if (u) {
      await checkCreated(said.value.unsure_lead || '')
      return
    }
    await sendCreate()
    return
  }
  if (unsureUpdate.value) {
    await recheck(true)
    return
  }
  await write(() => api<SaveOutcome>(`customers/${cid.value}`, {
    method: 'PUT', body: { draft: draft.value, original: original.value?.raw },
  }), said.value.saving || '')
}

async function write(call: () => Promise<SaveOutcome>, busy: string) {
  writing.value = true
  say(busy, 'info')
  detailState.value.busy = true
  const sent = JSON.parse(JSON.stringify(draft.value)) as CustomerDraft
  const base = original.value
  try {
    const got = await call()
    onSaved(got, sent, base)
  } catch (err) {
    say(errorText(err), 'error', zh.name.retry, () => void save())
  } finally {
    writing.value = false
  }
}

function onSaved(got: SaveOutcome, sent: CustomerDraft, base: CustomerPayload | null) {
  switch (got.outcome) {
    case 'invalid':
    case 'nothing':
      say(got.text, got.outcome === 'invalid' ? 'warn' : 'info')
      return
    case 'saved':
    case 'already':
      leaveDetail(got.text)
      return
    case 'already_same':
      if (got.customer) putOriginal(got.customer)
      say(got.text)
      return
    case 'conflict':
      say(got.text, 'warn', names.value.conflict_decide, () => { conflict.value = got.fresh ?? null })
      conflict.value = got.fresh ?? null
      return
    case 'created':
      if (got.linked && got.link_meeting_id) {
        pristine.value = snapshot(draft.value)
        view.value = 'list'
        resetDetail()
        go('meetings', { meeting_id: got.link_meeting_id, notice: got.text })
        return
      }
      leaveDetail(got.linked ? got.text + '。' : got.text)
      return
    case 'unsure':
      if (isNew.value) {
        unsureCreate.value = { name: got.name || '', since: got.since || '', state: 'unsure', note: got.text, act: true }
        say(got.text, 'warn', names.value.unsure_action, () => void checkCreated())
      } else if (base) {
        unsureUpdate.value = { sent, original: base, note: got.text }
        say(got.text, 'warn', names.value.reread_action, () => void recheck(false))
      }
      return
    case 'failed':
      say(got.text, 'error', got.needs_login ? undefined : zh.name.retry, got.needs_login ? undefined : () => void save())
  }
}

async function sendCreate() {
  await write(() => api<SaveOutcome>('customers', {
    method: 'POST', body: { draft: draft.value, link_meeting_id: linkMeetingId.value },
  }), said.value.saving || '')
}

async function checkCreated(lead = '') {
  const u = unsureCreate.value
  if (!u) return
  say(fill(said.value.checking || '', { lead, name: u.name || names.value.new_title || '' }), 'info')
  detailState.value.busy = true
  try {
    const v = await api<CreatedVerdict>('customers/check_created', {
      method: 'POST', body: { name: u.name, since: u.since, link_meeting_id: linkMeetingId.value },
    })
    if (unsureCreate.value !== u) return
    if (v.state) {
      Object.assign(u, { state: v.state, note: v.note, act: v.act })
      say(v.note, 'warn', v.act ? names.value.unsure_action : undefined, v.act ? () => void checkCreated() : undefined)
      return
    }
    unsureCreate.value = null
    say(v.note, v.tone)
  } catch (err) {
    say(errorText(err), 'error', zh.name.retry, () => void checkCreated())
  }
}

async function recheck(thenSave: boolean) {
  const base = original.value
  if (!base || cid.value === null) return
  const sent = unsureUpdate.value && unsureUpdate.value.original === base ? unsureUpdate.value.sent : null
  say(said.value.rereading || '', 'info')
  detailState.value.busy = true
  try {
    const r = await api<RecheckResult>(`customers/${cid.value}/recheck`, {
      method: 'POST', body: { draft: draft.value, original: base.raw, sent },
    })
    unsureUpdate.value = null
    if (r.kind === 'already') {
      leaveDetail(r.text)
      return
    }
    if (r.kind === 'rebased' && r.draft) {
      // 换底：服务器上现在那份当成「打开时那一份」，只留之后改的那几格
      original.value = r.fresh
      pristine.value = snapshot(r.fresh.draft)
      draft.value = r.draft
      title.value = r.fresh.title
      lastContact.value = r.fresh.last_contact
      if (thenSave) return void save()
      say(r.text, 'warn', names.value.save, () => void save())
      return
    }
    if (r.kind === 'conflict') {
      say(r.text, 'warn', names.value.conflict_decide, () => { conflict.value = r.fresh })
      conflict.value = r.fresh
      return
    }
    if (thenSave) return void save()
    say(r.text, 'warn', zh.name.retry, () => void save())
  } catch (err) {
    say(errorText(err), 'error', zh.name.retry, () => void recheck(thenSave))
  }
}

async function resolveConflict(overwrite: boolean) {
  const fresh = conflict.value
  conflict.value = null
  if (!fresh || !original.value || cid.value === null) return
  if (!overwrite) {
    putOriginal(fresh)
    say(said.value.reloaded || '', 'warn')
    return
  }
  const base = original.value
  await write(() => api<SaveOutcome>(`customers/${cid.value}/overwrite`, {
    method: 'POST', body: { draft: draft.value, original: base.raw, fresh: fresh.raw },
  }), said.value.saving || '')
}

function confirmDelete(id: number, name: string, fromDetail: boolean) {
  ask.value = {
    title: names.value.delete_title || '', body: fill(said.value.delete_body || '', { name }),
    ok: names.value.delete_ok || '', cancel: names.value.delete_cancel || '', danger: true,
    then: () => void doDelete(id, name, fromDetail),
  }
}

async function doDelete(id: number, name: string, fromDetail: boolean) {
  writing.value = true
  const panel = fromDetail ? detailState : listState
  panel.value = { text: said.value.deleting || '', tone: 'info', busy: true }
  try {
    const got = await api<{ text: string }>(`customers/${id}/delete`, { method: 'POST', body: { name } })
    if (fromDetail) {
      pristine.value = snapshot(draft.value)
      leaveDetail(got.text)
    } else {
      pendingList.value = { text: got.text, tone: 'info' }
      void load()
    }
  } catch (err) {
    panel.value = { text: errorText(err), tone: 'error' }
  } finally {
    writing.value = false
  }
}

function runAsk() {
  const a = ask.value
  ask.value = null
  a?.then()
}

function cancelAsk() {
  const a = ask.value
  ask.value = null
  a?.no?.()
}

// ================================================================ 双端同步（手机端 ⇄ 本厂公司库的客户表）
// 照电脑版客户页那一段：先读两边、算清单（一个字不写）；读好了人在这一页就当场开清单窗，不在的回来时说「读好了，还没同步。」
// 并摆「看清单」；点「同步」才起写的那一段；读与写的时候状态条上有「停止」。这一份同步记在服务端（按这一次登录），
// 换页、刷新页面回来接着跟；两段活收尾那一句服务端记着，回到这一页说、说过就清（写的结果永远不丢）。

const syncMeta = ref<SyncMeta | null>(null)
const syncPhase = ref<SyncState['phase']>('')
const syncWaiting = ref(false)
const syncOpen = ref(false)
const syncProgress = ref('')
const syncBusy = computed(() => syncPhase.value === 'reading' || syncPhase.value === 'writing')
let syncHandle: JobHandle | null = null

async function loadSyncMeta() {
  // 岗位用不了「双端同步」（customers.sync，2026-11-02）：那颗键不摆、也不去问名字
  if (syncMeta.value || !can('customers.sync')) return
  try {
    syncMeta.value = await api<SyncMeta>('customer_sync/meta')
  } catch {
    // 取不到名字就不摆这颗键（不摆一颗没有名字的键）；列表那一句由列表自己说
  }
}

/** 一句话说在列表的状态条上；列表还在取、或人在编辑区里，就攒着等列表摆出来时说（同电脑版 `_hold_notice`） */
function sayOnList(msg: StateMsg) {
  if (view.value === 'list' && listed.value && !listState.value.busy) {
    listState.value = msg
    return
  }
  const prev = pendingList.value
  pendingList.value = prev ? { ...msg, text: prev.text + msg.text } : msg
}

/** 正在读 / 写：状态条上摆进度与「停止」；读好了等人看：在这一句后面接「读好了，还没同步。」与「看清单」。
 *  列表摆出来那一刻也调（不然列表那一句会把它盖掉）。 */
function sayLiveSync() {
  const m = syncMeta.value
  if (!m) return
  if (syncBusy.value) {
    const text = syncProgress.value || (syncPhase.value === 'writing' ? m.said.syncing : m.said.reading)
    listState.value = { text, tone: 'info', busy: true, action: m.stop, fn: stopSync }
    return
  }
  if (syncWaiting.value && !syncOpen.value) {
    const cur = listState.value
    if (cur.busy || (cur.action && cur.fn !== openSyncReview)) return
    const base = cur.fn === openSyncReview ? '' : cur.text
    listState.value = { text: base + m.said.ready, tone: cur.tone || 'info', action: m.review_action, fn: openSyncReview }
  }
}

function followSync(job: string) {
  syncHandle?.close()
  syncHandle = followJob(job, {
    progress: (d) => {
      syncProgress.value = String(d.text || '')
      if (syncBusy.value) sayLiveSync()
    },
    done: () => void afterSyncJob(),
    error: () => void afterSyncJob(),
  })
}

async function afterSyncJob() {
  syncHandle = null
  syncProgress.value = ''
  await checkSync(true)
}

/** 问服务端这一份同步在哪一步（进页时、一段活收尾时）。`fromJob` = 刚跟完一段：读好了就当场开清单（人就在这一页）。 */
async function checkSync(fromJob = false) {
  let st: SyncState
  try {
    st = await api<SyncState>('customer_sync/state')
  } catch (err) {
    if (fromJob) {
      syncPhase.value = ''
      sayOnList({ text: errorText(err), tone: 'error' })
    }
    return
  }
  syncPhase.value = st.phase
  syncWaiting.value = st.waiting
  if (syncBusy.value && st.job) {
    if (!syncHandle || syncHandle.id !== st.job) followSync(st.job)
    sayLiveSync()
    return
  }
  if (!syncBusy.value && listState.value.fn === stopSync) listState.value = { text: '', tone: 'info' }
  if (st.notice) {
    sayOnList({ text: st.notice.text, tone: st.notice.tone })
    void api('customer_sync/ack', { method: 'POST' }).catch(() => undefined)
  }
  if (st.waiting) {
    if (fromJob) openSyncReview()
    else sayLiveSync()
  }
}

/** 「双端同步」：起读两边那一段。连不上明言大脑就把原因当结果说（同电脑版硬调时那一句）；读好了还没看的那一份丢掉、重读。 */
async function syncBoth() {
  const m = syncMeta.value
  if (!m || syncBusy.value) return
  try {
    const r = await api<SyncStart>('customer_sync/read', { method: 'POST' })
    if (!r.started) {
      if (r.job) {
        syncPhase.value = 'reading'
        followSync(r.job)
        sayLiveSync()
      } else {
        sayOnList({ text: r.text, tone: r.tone })
      }
      return
    }
    syncWaiting.value = false
    syncPhase.value = 'reading'
    syncProgress.value = r.text
    sayLiveSync()
    if (r.job) followSync(r.job)
  } catch (err) {
    sayOnList({ text: errorText(err), tone: 'error' })
  }
}

function stopSync() {
  void syncHandle?.stop().catch(() => undefined)
}

function openSyncReview() {
  if (!syncWaiting.value || syncOpen.value) return
  if (listState.value.fn === openSyncReview) listState.value = { text: '', tone: 'info' }
  syncOpen.value = true
}

async function closeSync(sync: boolean, choices?: { ticks: Record<string, boolean>; picks: Record<string, string> }) {
  syncOpen.value = false
  try {
    const r = await api<SyncStart>('customer_sync/close', { method: 'POST', body: { sync, ...(choices || {}) } })
    syncWaiting.value = false
    if (r.started && r.job) {
      syncPhase.value = 'writing'
      syncProgress.value = r.text
      sayLiveSync()
      followSync(r.job)
      return
    }
    syncPhase.value = ''
    sayOnList({ text: r.text, tone: r.tone })
  } catch (err) {
    sayOnList({ text: errorText(err), tone: 'error' })
    void checkSync()
  }
}

/** 清单窗没取回来（那一份已经不在了 / 连不上）：照实说，回到「没在同步」 */
function syncDialogFailed(text: string) {
  syncOpen.value = false
  syncWaiting.value = false
  syncPhase.value = ''
  sayOnList({ text, tone: 'warn' })
}

// ================================================================ 进页

/** 地址说的是哪一层：编辑区（某一家 / 新建）还是列表 */
function detailOf(q: RouteLocationNormalized['query']): { id: number | null; isNew: boolean } | null {
  if (q.focus === 'new') return { id: null, isNew: true }
  const id = Number(typeof q.customer_id === 'string' ? q.customer_id : '')
  return Number.isInteger(id) && id > 0 ? { id, isNew: false } : null
}

/** 地址换到别处（列表、另一家、新建、别的页）之前：编辑区里有没保存的改动先问一句，草稿不悄悄丢 */
onBeforeRouteUpdate((to) => {
  const want = detailOf(to.query)
  if (want && !want.isNew && view.value === 'detail' && !isNew.value && cid.value === want.id) return true
  return confirmDiscard()
})
onBeforeRouteLeave(() => confirmDiscard())

async function applyRoute() {
  await loadMeta()
  const q = route.query
  const keyword = typeof q.keyword === 'string' ? q.keyword.trim() : ''
  const want = detailOf(q)
  if (want?.isNew) {
    const link = Number(q.link_meeting_id)
    beginNew({ name: typeof q.name === 'string' ? q.name : '', phone: typeof q.phone === 'string' ? q.phone : '',
      link: Number.isInteger(link) && link > 0 ? link : null })
    if (!listed.value) void load()
    return
  }
  if (want && want.id !== null) {
    if (!(view.value === 'detail' && !isNew.value && cid.value === want.id)) void openCustomer(want.id)
    if (!listed.value) void load()
    return
  }
  if (view.value === 'detail') showList()
  if (keyword) search.value = keyword
  void load()
}

function beforeUnload(ev: BeforeUnloadEvent) {
  if (dirty.value || writing.value) {
    ev.preventDefault()
    ev.returnValue = ''
  }
}

watch(() => route.fullPath, () => { if (route.name === 'customers') void applyRoute() })
onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload)
  void applyRoute()
  void (async () => {
    await loadSyncMeta()
    await checkSync()
  })()
})
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', beforeUnload)
  window.clearTimeout(debounce)
  listSeq++
  detailSeq++
  syncHandle?.close()
  syncHandle = null
})

const TEXT_BASIC: (keyof CustomerDraft)[] = ['industry', 'staff_size_text', 'source_channel', 'address']
const TEXT_BILLING: (keyof CustomerDraft)[] = ['invoice_title', 'tax_no', 'invoice_address', 'invoice_phone',
  'bank_name', 'bank_account', 'credit_note']
const TEXT_CONTACT: (keyof ContactDraft)[] = ['name', 'role', 'phone', 'wechat']
</script>

<template>
  <div class="customers">
    <template v-if="view === 'list'">
      <header class="head">
        <h1 class="title">{{ pageTitle }}</h1>
        <span v-if="count !== null" class="count" :title="countTip" data-kind="data">{{ count }}</span>
        <a-input v-model:value="search" class="search" allow-clear :placeholder="zh.ph.search" :aria-label="zh.name.search"
                 @input="onSearchInput" @press-enter="searchNow" />
        <IconButton icon="refresh" :name="zh.name.refresh" @click="load()" />
        <IconButton v-if="syncMeta && can('customers.sync')" icon="sync" :name="syncMeta.label" data-tour="sync" :disabled="syncBusy"
                    @click="syncBoth" />
        <span class="gap" />
        <a-button v-if="can('customers.new')" type="primary" :disabled="writing || !meta" @click="openNew">{{ names.new }}</a-button>
      </header>
      <StateLine :text="listState.text" :tone="listState.tone" :busy="listState.busy" :action="listState.action"
                 @action="listState.fn?.()" />
      <div class="body" data-tour="grid">
        <CardGrid :items="cards" :selected="sel.selected.value" kind="folder"
                  @pick="(k, ev) => sel.click(k, ev)" @clear="sel.clear()"
                  @open="(c) => openCard(c as CustomerCard)" @menu="(ev, c) => onCardMenu(ev, c as CustomerCard | null)" />
        <div v-if="hasMore" class="more">
          <a-button :disabled="moreBusy || listState.busy" @click="load({ more: true })">
            {{ moreBusy ? said.more_busy_text : moreText }}
          </a-button>
        </div>
      </div>
    </template>

    <template v-else>
      <header class="head">
        <a-button :disabled="writing" @click="back">{{ names.back }}</a-button>
        <h1 class="title detail-title" data-kind="data">{{ title }}</h1>
        <span class="gap" />
        <a-button v-if="!isNew" @click="findOrders(original?.draft.name || '')">{{ names.find_orders }}</a-button>
      </header>
      <StateLine :text="detailState.text" :tone="detailState.tone" :busy="detailState.busy"
                 :action="detailState.action" @action="detailState.fn?.()" />
      <div class="body editor" :class="{ blocked: writing }">
        <section class="group panel">
          <h2 class="group-title">{{ meta?.groups.basic }}</h2>
          <div v-if="!isNew && lastContact" class="hint" data-kind="data">{{ lastContact }}</div>
          <div class="grid2">
            <label class="field"><span>{{ labels.name }}</span><a-input v-model:value="draft.name" :disabled="writing" /></label>
            <label class="field"><span>{{ labels.short_name }}</span><a-input v-model:value="draft.short_name" :disabled="writing" /></label>
          </div>
          <div class="field"><span>{{ labels.company_type }}</span>
            <ChoiceChips v-model:value="draft.company_type" :options="meta?.choices.company_types ?? []" :disabled="writing" />
          </div>
          <div class="field"><span>{{ labels.enterprise_nature }}</span>
            <ChoiceChips v-model:value="draft.enterprise_nature" :options="meta?.choices.enterprise_natures ?? []" :disabled="writing" />
          </div>
          <div class="grid2">
            <label v-for="k in TEXT_BASIC" :key="k" class="field" :class="{ wide: k === 'address' }">
              <span>{{ labels[k] }}</span><a-input v-model:value="(draft[k] as string)" :disabled="writing" />
            </label>
          </div>
        </section>

        <section class="group panel">
          <h2 class="group-title">{{ meta?.groups.billing }}</h2>
          <div class="grid2">
            <label v-for="k in TEXT_BILLING" :key="k" class="field" :class="{ wide: k === 'credit_note' }">
              <span>{{ labels[k] }}</span><a-input v-model:value="(draft[k] as string)" :disabled="writing" />
            </label>
          </div>
          <div v-if="!isNew && billing"><a-button :disabled="writing" @click="openInvoice">{{ billing.invoice_button }}</a-button></div>
        </section>

        <section v-if="!isNew && billing" class="group panel">
          <h2 class="group-title">{{ billing.license_group }}</h2>
          <div class="hint" data-kind="data">{{ licenseBusy || licenseLine() }}</div>
          <input ref="licenseInput" type="file" :accept="String(billing.accept)" class="hidden-file" @change="onLicensePicked" />
          <div class="license-keys">
            <a-button v-if="can('customers.edit')" :disabled="writing || !!licenseBusy" @click="pickLicense">
              {{ license ? billing.license_replace : billing.license_upload }}</a-button>
            <a-button v-if="license" :disabled="!!licenseBusy" @click="openLicense">{{ billing.license_open }}</a-button>
            <a-button v-if="license" :disabled="!!licenseBusy" @click="readLicense">{{ billing.license_read }}</a-button>
            <a-button v-if="license && can('customers.edit')" danger :disabled="writing || !!licenseBusy"
                      @click="deleteLicense">{{ billing.license_delete }}</a-button>
          </div>
        </section>

        <section class="group panel">
          <h2 class="group-title">{{ meta?.groups.contacts }}</h2>
          <div v-if="!draft.contacts.length" class="hint" data-kind="data">{{ names.no_contacts }}</div>
          <div v-for="(c, i) in draft.contacts" :key="i" class="contact">
            <div class="contact-head">
              <a-checkbox :checked="c.is_primary" :disabled="writing" @change="(e: any) => setPrimary(i, e.target.checked)">
                {{ names.primary }}
              </a-checkbox>
              <span class="gap" />
              <a-button size="small" :disabled="writing" @click="removeContact(i)">{{ names.delete_contact }}</a-button>
            </div>
            <div class="grid2">
              <label v-for="k in TEXT_CONTACT" :key="k" class="field">
                <span>{{ contactLabels[k] }}</span>
                <a-input v-model:value="(c[k] as string)" :disabled="writing" @blur="k === 'phone' && checkPhone(i)" />
              </label>
            </div>
            <div v-if="phoneNotes[i]" class="phone-note" data-kind="data">{{ phoneNotes[i] }}</div>
            <div class="field"><span>{{ contactLabels.decision_role }}</span>
              <ChoiceChips v-model:value="c.decision_role" :options="meta?.choices.contact_roles ?? []" :disabled="writing" />
            </div>
            <label class="field"><span>{{ contactLabels.note }}</span><a-input v-model:value="c.note" :disabled="writing" /></label>
          </div>
          <div><a-button :disabled="writing" @click="addContact">{{ names.add_contact }}</a-button></div>
        </section>

        <section v-if="!isNew" class="group panel">
          <h2 class="group-title">{{ meta?.groups.history }}</h2>
          <StateLine :text="historyState.text" :tone="historyState.tone" :busy="historyState.busy"
                     :action="historyState.action" @action="historyState.fn?.()" />
          <button v-for="(h, i) in history?.rows ?? []" :key="i" type="button" class="row" :disabled="h.id === null"
                  data-kind="data" @click="openMeeting(h.id)">
            <span v-if="h.title" class="row-title">{{ h.title }}</span>
            <span class="row-line">{{ h.line }}<span v-if="h.status" class="tag" :class="h.tone">{{ h.status }}</span></span>
          </button>
          <div v-if="history?.more" class="hint" data-kind="data">{{ history.more }}</div>
        </section>

        <section v-if="!isNew" class="group panel">
          <h2 class="group-title">{{ recap?.title }}</h2>
          <StateLine :text="recapState.text" :tone="recapState.tone" :busy="recapState.busy"
                     :action="recapState.action" @action="recapState.fn?.()" />
          <template v-if="recap">
            <div class="hint" data-kind="data">{{ recap.header }}</div>
            <div v-for="s in recap.sections" :key="s.key" class="recap-section">
              <div class="recap-title">{{ s.title }}</div>
              <button v-for="(r, i) in s.rows" :key="i" type="button" class="row" :disabled="r.meeting_id === null"
                      data-kind="data" @click="openMeeting(r.meeting_id)">
                <span class="row-line">{{ r.text }}</span>
                <span v-if="r.meta" class="row-meta">{{ r.meta }}</span>
              </button>
              <div v-if="!s.rows.length" class="hint" data-kind="data">{{ s.empty }}</div>
            </div>
          </template>
        </section>

        <div class="keys">
          <a-button v-if="!isNew && cid !== null && can('customers.edit')" danger :disabled="writing"
                    @click="confirmDelete(cid, title, true)">{{ names.delete }}</a-button>
          <span class="gap" />
          <a-button v-if="isNew ? can('customers.new') : can('customers.edit')" type="primary" :disabled="writing" @click="save">
            {{ names.save }}</a-button>
        </div>
      </div>
    </template>

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
    <ConfirmBox :open="!!ask" :title="ask?.title || ''" :body="ask?.body || ''" :ok="ask?.ok || ''"
                :cancel="ask?.cancel || ''" :danger="ask?.danger"
                @ok="runAsk" @cancel="cancelAsk" />
    <ConfirmBox :open="!!conflict" :title="names.conflict_title || ''" :body="names.conflict_body || ''"
                :ok="names.conflict_ok || ''" :cancel="names.conflict_reload || ''"
                @ok="resolveConflict(true)" @cancel="resolveConflict(false)" />
    <a-modal :open="!!readBox" :title="String(billing?.read_title ?? '')" :ok-text="String(billing?.read_apply ?? '')"
             :cancel-text="zh.name.cancel" centered destroy-on-close @ok="applyRead" @cancel="readBox = null">
      <template v-if="readBox">
        <div v-for="(w, i) in readBox.warnings" :key="'w' + i" class="hint" data-kind="data">{{ w }}</div>
        <div v-for="(label, k) in billing?.read_labels ?? {}" :key="k" class="read-row">
          <a-checkbox :checked="readBox.checked.includes(String(k))" :disabled="!readBox.values[k]"
                      @change="(e: any) => toggleRead(String(k), e.target.checked)">{{ label }}</a-checkbox>
          <span class="read-value" data-kind="data">{{ readBox.values[k] || billing?.empty_cell }}</span>
        </div>
      </template>
    </a-modal>
    <a-modal :open="!!invoice" :title="String(billing?.invoice_title ?? '') + (invoice?.draft.customer_name ? ' · ' + invoice.draft.customer_name : '')"
             :footer="null" centered destroy-on-close width="960px" @cancel="invoice = null">
      <template v-if="invoice">
        <div v-for="[k, label] in billing?.buyer_rows ?? []" :key="k" class="read-row">
          <span class="buyer-label">{{ label }}</span>
          <span class="read-value" data-kind="data">{{ invoice.draft.buyer[k] || billing?.empty_cell }}</span>
        </div>
        <div v-for="(w, i) in invoice.draft.warnings" :key="'iw' + i" class="hint" data-kind="data">{{ w }}</div>
        <div v-if="invoice.draft.missing.length" class="hint" data-kind="data">{{ zh.data.missingCells(invoice.draft.missing.join('、')) }}</div>
        <div class="hint" data-kind="data">{{ zh.data.applicantLine(invoice.draft.applicant || '', invoice.draft.date || '') }}</div>
        <label class="field"><span>{{ billing?.field_project }}</span><a-input v-model:value="invoice.project" /></label>
        <label class="field"><span>{{ billing?.field_remark }}</span><a-textarea v-model:value="invoice.remark" :rows="2" /></label>
        <table class="items">
          <thead><tr><th v-for="[k, label] in billing?.item_columns ?? []" :key="k">{{ label }}</th><th /></tr></thead>
          <tbody>
            <tr v-for="(row, i) in invoice.rows" :key="i">
              <td v-for="[k] in billing?.item_columns ?? []" :key="k"><a-input v-model:value="row[k]" size="small" /></td>
              <td><a-button size="small" @click="invoice.rows.splice(i, 1)">{{ billing?.drop_row }}</a-button></td>
            </tr>
          </tbody>
        </table>
        <div class="license-keys">
          <a-button :disabled="invoice.rows.length >= (invoice.draft.max_items || 20)" @click="addInvoiceRow">{{ billing?.add_row }}</a-button>
          <span class="gap" />
          <span>{{ billing?.field_fee }}</span><a-input v-model:value="invoice.fee" class="fee" />
        </div>
        <div v-if="invoice.error" class="hint error" data-kind="data">{{ invoice.error }}</div>
        <div class="keys">
          <span class="gap" />
          <a-button @click="invoice = null">{{ zh.name.cancel }}</a-button>
          <a-button type="primary" :loading="invoice.busy" @click="makeInvoice">{{ billing?.invoice_make }}</a-button>
        </div>
      </template>
    </a-modal>
    <CustomerSyncDialog :open="syncOpen" :meta="syncMeta" @sync="(c) => closeSync(true, c)"
                        @cancel="closeSync(false)" @failed="syncDialogFailed" />
  </div>
</template>

<style scoped>
.hidden-file {
  display: none;
}

.license-keys {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.read-row {
  display: flex;
  gap: 12px;
  align-items: baseline;
  padding: 2px 0;
}

.buyer-label {
  min-width: 7em;
  color: var(--text-secondary);
}

.read-value {
  word-break: break-all;
}

.items {
  width: 100%;
  border-collapse: collapse;
  margin: 8px 0;
}

.items th {
  font-weight: 500;
  text-align: left;
  padding: 2px 4px;
}

.items td {
  padding: 2px 4px;
}

.fee {
  width: 10em;
}

.hint.error {
  color: var(--state-error);
}

.customers {
  height: 100%;
  box-sizing: border-box;
  padding: 16px 24px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
}

.detail-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.count {
  min-width: 22px;
  padding: 0 7px;
  border-radius: 11px;
  background: var(--accent-soft);
  color: var(--accent-primary);
  text-align: center;
}

.search {
  width: 220px;
}

.gap {
  flex: 1;
}

.body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.more {
  display: flex;
  justify-content: center;
  padding: 8px 0;
}

.editor {
  max-width: 820px;
  width: 100%;
  align-self: center;
}

.editor.blocked {
  opacity: 0.85;
}

.group {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.group-title {
  margin: 0;
  font-size: 1rem;
  font-weight: 600;
}

.grid2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px 12px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  color: var(--text-secondary);
  font-size: 0.875rem;
}

.field.wide {
  grid-column: 1 / -1;
}

.hint,
.row-meta {
  color: var(--text-hint);
  font-size: 0.875rem;
}

.contact {
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.contact-head {
  display: flex;
  align-items: center;
}

.phone-note {
  color: var(--state-warn);
  font-size: 0.875rem;
}

.row {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 6px 8px;
  border: 0;
  border-radius: var(--radius-button);
  background: transparent;
  color: var(--text-primary);
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.row:hover:not(:disabled) {
  background: var(--bg-hover);
}

.row:disabled {
  cursor: default;
}

.row-title {
  font-weight: 600;
}

.row-line {
  display: flex;
  gap: 8px;
  align-items: center;
}

.tag {
  font-size: 0.75rem;
  padding: 0 6px;
  border-radius: var(--radius-chip);
  background: var(--bg-chip);
  color: var(--text-secondary);
}

.tag.warn {
  color: var(--state-warn);
}

.tag.error {
  color: var(--state-error);
}

.recap-title {
  font-weight: 600;
  margin-top: 6px;
}

.keys {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-bottom: 12px;
}
</style>
