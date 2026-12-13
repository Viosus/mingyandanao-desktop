// 资源页写那一半（2026-10-26 网页版第 2 期）：导入、放入已制合同、改单据类型、归到订单、删除、新建、订单号、状态。
// 照电脑版 activity/orders_activity.py 那几颗键与右键菜单；干活的是服务端（web/server/routers/resources_write.py → 电脑版同一份 bll）。
// - 导入 / 放入已制合同：先把文件交进暂存（uploads.ts，底栏的环报「正在上传」），再起一件后台任务（底栏换成「正在导入」），
//   做完那一句结果交给调用方；交上去却没开工（任务没起来）的那几份从暂存里拿掉；
// - 删除：先问服务端要问的那一句（电脑版确认框同一句），人点了确认才真删；
// - 别的都是一来一回，回来的那一句就是结果（铁律 12：只说结果与原因）。
import { api, errorText } from '../api'
import { followJob } from '../jobs'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'
import { dropStaged, uploadFiles, type Staged } from '../uploads'

export interface ActionResult {
  text: string
  bad: boolean
  /** 导入：真落进去的那几单（电脑版按 result.order_id 说落到了哪一单） */
  orderIds?: number[]
  /** 新建：新那一单的编号 */
  orderId?: number
}

const ok = (text: string, extra: Partial<ActionResult> = {}): ActionResult => ({ text, bad: false, ...extra })
const fail = (err: unknown): ActionResult => ({ text: errorText(err), bad: true })

interface JobResult {
  result: string
  order_ids?: number[]
  ok?: boolean
}

function runJob(jobId: string): Promise<ActionResult> {
  return new Promise((resolve) => {
    const tid = startTransfer()
    followJob<JobResult>(jobId, {
      progress: (d) => {
        reportTransfer(tid, Number(d.done) || 0, Number(d.total ?? -1), String(d.label || ''), String(d.verb || ''))
      },
      done: (r) => {
        endTransfer(tid)
        resolve(ok(String(r?.result || ''), { orderIds: r?.order_ids }))
      },
      error: (message) => {
        endTransfer(tid)
        resolve({ text: message, bad: true })
      },
    })
  })
}

async function stageThen(files: File[], pasted: boolean, start: (staged: Staged[]) => Promise<{ job_id: string }>):
Promise<ActionResult> {
  let staged: Staged[] = []
  try {
    staged = await uploadFiles(files, { pasted })
  } catch (err) {
    return fail(err)
  }
  let jobId = ''
  try {
    jobId = (await start(staged)).job_id
  } catch (err) {
    void dropStaged(staged)
    return fail(err)
  }
  return runJob(jobId)
}

/** 导入资料：归到 `orderId` 那一单（开着的文件夹 / 拖到的那张卡片）或 `customer` 名下（检索栏里的客户） */
export function importFiles(files: File[], target: { orderId?: number | null; customer?: string }, pasted = false):
Promise<ActionResult> {
  return stageThen(files, pasted, (staged) => api('resources/import', {
    method: 'POST',
    body: { tokens: staged.map((s) => s.token), order_id: target.orderId ?? null, customer: target.customer || '' },
  }))
}

/** 放入外协（2026-12-07，同电脑版 import_outsource_files）：登记档案不解析 + 上云 + 单据类型外协资料 + 发给挑的那几位 */
export function putOutsourceFiles(files: File[], orderId: number, usernames: string[], pasted = false):
Promise<ActionResult> {
  return stageThen(files, pasted, (staged) => api(`resources/folder/${orderId}/outsource/put`, {
    method: 'POST', body: { tokens: staged.map((s) => s.token), usernames },
  }))
}

/** 放入已制合同（登记档案不解析 + 上云 + 单据类型记成已制合同） */
export function putFinalContracts(files: File[], orderId: number): Promise<ActionResult> {
  return stageThen(files, false, (staged) => api('resources/final_contracts', {
    method: 'POST', body: { tokens: staged.map((s) => s.token), order_id: orderId },
  }))
}

async function post(path: string, body: unknown, extra: (r: Record<string, unknown>) => Partial<ActionResult> = () => ({})):
Promise<ActionResult> {
  try {
    const r = await api<Record<string, unknown>>(path, { method: 'POST', body })
    return ok(String(r.result || ''), extra(r))
  } catch (err) {
    return fail(err)
  }
}

export const setDocKind = (ids: number[], kind: string) => post('resources/files/doc_kind', { ids, kind })
export const bindFiles = (ids: number[], orderId: number | null) => post('resources/files/bind', { ids, order_id: orderId })
export const setStatus = (ids: number[], status: string) => post('resources/orders/status', { ids, status })
export const setOrderNo = (id: number, orderNo: string) => post(`resources/orders/${id}/order_no`, { order_no: orderNo })
/** 「订单号」那一窗整组换（2026-12-12：第一个当订单号、其余另记；空表 = 都清掉，服务端 `order_ops.set_order_numbers`）。
 *  `before`：那一窗打开时现读的那几个号（`currentOrderNos`）；库里现在的不一样服务端不改、照实说（窗开着时被别处改过） */
export const setOrderNos = (id: number, orderNos: string[], before?: string[]) =>
  post(`resources/orders/${id}/order_nos`, { order_nos: orderNos, before: before ?? null })

/** 打开「订单号」那一窗之前现读这一单记着的全部订单号（列表与文件夹里带的那一份是列出来那一刻的，ERP 录入另记的不在里面） */
export async function currentOrderNos(id: number): Promise<{ nos: string[] } | { error: string }> {
  try {
    const r = await api<{ order_nos?: string[] }>(`resources/orders/${id}/order_nos`)
    return { nos: (r.order_nos || []).map((n) => String(n || '')) }
  } catch (err) {
    return { error: errorText(err) }
  }
}
/** 「改成不公开 / 改成公开」（2026-12-08，服务端 `order_private.set_private` 判谁能改） */
export const setPrivate = (id: number, yes: boolean) => post(`resources/orders/${id}/private`, { private: yes })

export interface NewOrderFields {
  customer: string
  order_no: string
  project_name: string
  order_date: string
  delivery_date: string
  /** 建成「不公开」（2026-12-08） */
  private?: boolean
}

export const createOrder = (fields: NewOrderFields) =>
  post('resources/orders', fields, (r) => ({ orderId: Number(r.order_id) || undefined }))

/** 删除前要问的那一句（服务端照电脑版确认框给）；回空串 = 不用问（没选中什么，那一句结果在 `said` 里） */
export async function deleteQuestion(what: 'files' | 'orders', ids: number[], via: 'menu' | 'button' = 'menu'):
Promise<{ ask: string; said: ActionResult | null }> {
  try {
    const r = await api<{ ask?: string; result?: string }>(`resources/${what}/delete`, {
      method: 'POST', body: { ids, via },
    })
    return { ask: r.ask || '', said: r.ask ? null : ok(r.result || '') }
  } catch (err) {
    return { ask: '', said: fail(err) }
  }
}

export const deleteNow = (what: 'files' | 'orders', ids: number[]) =>
  post(`resources/${what}/delete`, { ids, confirm: true })

export interface OrderPicker {
  title: string
  prompt: string
  unbind: string
  orders: { id: number; label: string }[]
}

export async function orderPicker(customer = ''): Promise<OrderPicker | ActionResult> {
  try {
    return await api<OrderPicker>(`resources/order_picker${customer ? `?customer=${encodeURIComponent(customer)}` : ''}`)
  } catch (err) {
    return fail(err)
  }
}

export interface DocKinds {
  kinds: { key: string; label: string }[]
  final: string
  title: string
  /** 「把选中的 {n} 份文件改成：」 */
  prompt: string
}

let kindsCache: DocKinds | null = null

export async function docKinds(): Promise<DocKinds | null> {
  if (kindsCache) return kindsCache
  try {
    kindsCache = await api<DocKinds>('resources/doc_kinds')
  } catch {
    return null
  }
  return kindsCache
}
