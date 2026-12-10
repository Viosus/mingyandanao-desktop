// 交付页、表单页、导出那几个接口回的样子（2026-10-26 网页版第 2 期）：web/server/routers/exports.py 与 forms.py。

export interface ProductJson {
  /** files 里的编号（登记没成是 null，取不回来） */
  id: number | null
  name: string
  on_cloud: boolean
  preview: string
}

/** 后台任务做完的结果：成没成、那一句、产物 */
export interface ExportResult {
  ok: boolean
  said: string
  file?: ProductJson | null
  files?: ProductJson[]
}

export interface DeliverRow {
  id: number
  values: string[]
  cloud: string
  name: string
  preview: string
}

export interface DeliverPayload {
  columns: string[]
  rows: DeliverRow[]
  note: string
  can_price: boolean
  contract: { order_id: number | null; said: string }
}

export interface JobStarted {
  job_id: string
}

export interface PrecheckPayload {
  /** form 开表单 / quote 有片没价（网页版没有报价页，摆 stay_said）/ none 不出 */
  kind: 'form' | 'quote' | 'none'
  said: string
  stay_said: string
  page: string
  params: Record<string, unknown>
}

export interface FormFieldJson {
  key: string
  label: string
  /** choice / multiline / date（只能点月历）/ date_text（能手敲、框尾有月历）/ readonly / text */
  editor: string
  emphasis: boolean
  required: boolean
  options: string[]
  value: string
  /** 这一项为什么带不出来（带出来了是空串） */
  missing: string
}

export interface ReadoutEntryJson {
  title: string
  parsed: boolean
  reason: string
  rows: { text: string; blank: boolean }[]
}

export interface FormPayload {
  form_key: string
  order_id: number | null
  title: string
  opened: string
  draft: { line: string; values: Record<string, string> }
  readout: { caption: string; entries: ReadoutEntryJson[] } | null
  groups: { caption: string; fields: FormFieldJson[] }[]
  cancelled: string
  declined: string
}

export interface ConfirmPayload {
  problem: string
  title?: string
  lines?: string[]
}
