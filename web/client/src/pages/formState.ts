// 表单页开着的那几张表单（2026-11-05 网页版对齐电脑版 activity/form_activity.py）：电脑版的表单页是个单例、卡片一张张叠在那一栏里，
// 换页再回来、填了一半的值都还在；为另一单开同一种表单另开一张，为同一单再开就把开着的那张滚出来（form_activity.apply_params）。
// 网页上换页会把组件卸掉，所以卡片与值放在这里（页面之外），回来还是原样；出单据的那一趟也挂在这里，人换了页结果照样收得到。
//
// 和电脑版不一样的一处：电脑版为同一单再开同一种表单时，哪怕那张已经出过单据、锁住了，也只把它滚出来；
// 这里锁住了的不再算「开着」，另开一张（不然这个标签页不刷新就再也出不了第二份）。
// 换了人（登出再登录别的账号）整份清掉——上一个人填的值不留给下一个人。只在这个标签页的内存里：刷新、关掉就没了，
// 有改过没存成草稿的值时关标签页 / 刷新先由浏览器问一句（beforeunload，浏览器自己的话，不另写字）。
import { reactive } from 'vue'
import { api, errorText } from '../api'
import type { ConfirmPayload, ExportResult, FormPayload, JobStarted, ProductJson } from '../deliverTypes'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { session } from '../session'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'

export interface FormEntry {
  /** 这一张在这个标签页里的编号（滚到它、模板里的 key） */
  id: number
  formKey: string
  /** 地址上点名的那一单（null = 没点名：服务端按库里最新录入的那一单预填并说出来） */
  askedOrder: number | null
  payload: FormPayload | null
  loadError: string
  values: Record<string, string>
  /** 刚开出来 / 刚存成草稿时的值：和它不一样就是改过没存（关标签页前问一句） */
  base: Record<string, string>
  draftLine: string
  problem: string
  result: string
  bad: boolean
  busy: boolean
  locked: boolean
  expanded: boolean
  products: ProductJson[]
  confirming: { title: string; lines: string[] } | null
}

export const formState = reactive({
  cards: [] as FormEntry[],
  /** 这几张是谁开的（换了人整份清掉） */
  owner: '',
})

let nextId = 1
/** 每张卡在跟的那一趟（出单据）与底栏那一格进度：不放进 reactive（不必响应，也不该被代理） */
const jobs = new Map<number, { job: JobHandle | null; transfer: string }>()

function ownerNow(): string {
  return session.me ? `${session.me.company}|${session.me.username}` : ''
}

function closeJobs() {
  for (const j of jobs.values()) {
    j.job?.close()
    if (j.transfer) endTransfer(j.transfer)
  }
  jobs.clear()
}

/** 换了人：整份清掉（上一个人的那几张不留着） */
export function ensureOwner(): void {
  const now = ownerNow()
  if (formState.owner !== now) {
    closeJobs()
    formState.cards = []
    formState.owner = now
  }
}

function orderOf(entry: FormEntry): number | null {
  return entry.payload?.order_id ?? entry.askedOrder
}

/** 地址点名的那一张（同一种表单、同一单或没点名哪一单、还没锁住）；没有就是 null */
export function openCardFor(formKey: string, orderId: number | null): FormEntry | null {
  for (let i = formState.cards.length - 1; i >= 0; i--) {
    const c = formState.cards[i]
    if (c.formKey !== formKey || c.locked || c.loadError) continue
    if (orderId === null || orderId === orderOf(c)) return c
  }
  return null
}

/** 另开一张（摆在最下面），开表单那一趟在后台取 */
export function addCard(formKey: string, orderId: number | null): FormEntry {
  const entry: FormEntry = {
    id: nextId++, formKey, askedOrder: orderId, payload: null, loadError: '', values: {}, base: {}, draftLine: '',
    problem: '', result: '', bad: false, busy: false, locked: false, expanded: false, products: [], confirming: null,
  }
  formState.cards.push(entry)
  const card = formState.cards[formState.cards.length - 1]
  void load(card)
  return card
}

async function load(entry: FormEntry) {
  try {
    const q = entry.askedOrder !== null ? `?order_id=${entry.askedOrder}` : ''
    const got = await api<FormPayload>(`forms/${encodeURIComponent(entry.formKey)}${q}`)
    entry.payload = got
    entry.draftLine = got.draft.line
    const values: Record<string, string> = {}
    for (const f of got.groups.flatMap((g) => g.fields)) values[f.key] = f.value
    entry.values = values
    entry.base = { ...values }
  } catch (err) {
    entry.loadError = errorText(err)
  }
}

export function isDirty(entry: FormEntry): boolean {
  if (!entry.payload || entry.locked) return false
  return Object.keys(entry.values).some((k) => (entry.values[k] ?? '') !== (entry.base[k] ?? ''))
}

function body(entry: FormEntry) {
  return { order_id: entry.payload?.order_id ?? null, values: { ...entry.values } }
}

function say(entry: FormEntry, text: string, isBad = false) {
  entry.result = text
  entry.bad = isBad
}

export function loadDraft(entry: FormEntry): void {
  const draft = entry.payload?.draft.values ?? {}
  for (const f of (entry.payload?.groups ?? []).flatMap((g) => g.fields)) {
    if (f.editor === 'readonly') continue
    if (Object.prototype.hasOwnProperty.call(draft, f.key)) entry.values[f.key] = String(draft[f.key] ?? '')
  }
}

export async function saveDraft(entry: FormEntry): Promise<void> {
  const sent = { ...entry.values }
  try {
    const got = await api<{ draft_line: string }>(`forms/${encodeURIComponent(entry.formKey)}/draft`,
      { method: 'POST', body: body(entry) })
    entry.draftLine = got.draft_line
    entry.problem = ''
    entry.base = sent
  } catch (err) {
    entry.problem = errorText(err)
  }
}

export async function submit(entry: FormEntry): Promise<void> {
  try {
    const got = await api<ConfirmPayload>(`forms/${encodeURIComponent(entry.formKey)}/confirm`,
      { method: 'POST', body: body(entry) })
    if (got.problem) {
      entry.problem = got.problem
      return
    }
    entry.problem = ''
    entry.confirming = { title: got.title || '', lines: got.lines || [] }
  } catch (err) {
    entry.problem = errorText(err)
  }
}

function lock(entry: FormEntry, text: string, isBad = false) {
  entry.locked = true
  say(entry, text, isBad)
}

function finish(entry: FormEntry) {
  entry.busy = false
  const j = jobs.get(entry.id)
  if (j?.transfer) endTransfer(j.transfer)
  jobs.delete(entry.id)
}

/** 确认窗点了「确认执行」/「取消」。锁住了（出成了 / 没出成 / 取消了）就调 `done`（页面把结果那一行滚出来） */
export async function decide(entry: FormEntry, approved: boolean, done: () => void): Promise<void> {
  entry.confirming = null
  if (!approved) {
    lock(entry, entry.payload?.declined || '')
    done()
    return
  }
  entry.busy = true
  say(entry, zh.result.generating)
  const transfer = startTransfer()
  jobs.set(entry.id, { job: null, transfer })
  reportTransfer(transfer, 0, -1, entry.payload?.title || '', zh.data.verbGenerate)
  try {
    const started = await api<JobStarted>(`forms/${encodeURIComponent(entry.formKey)}/generate`,
      { method: 'POST', body: body(entry) })
    const handle = followJob<ExportResult>(started.job_id, {
      done: (r) => {
        finish(entry)
        entry.products = r?.files ?? []
        lock(entry, r?.said || '', !r?.ok)
        done()
      },
      error: (message) => {
        finish(entry)
        lock(entry, message, true)
        done()
      },
    })
    const j = jobs.get(entry.id)
    if (j) j.job = handle
    else handle.close()
  } catch (err) {
    finish(entry)
    say(entry, errorText(err), true)
  }
}

export function cancel(entry: FormEntry): void {
  lock(entry, entry.payload?.cancelled || '')
}

/** 有改过没存成草稿的、或正在出单据的：关标签页 / 刷新之前由浏览器问一句 */
function beforeUnload(ev: BeforeUnloadEvent) {
  if (formState.cards.some((c) => isDirty(c) || c.busy)) {
    ev.preventDefault()
    ev.returnValue = ''
  }
}

window.addEventListener('beforeunload', beforeUnload)
