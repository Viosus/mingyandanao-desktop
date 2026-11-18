// 「客户」「会话记录」两页的接口形状（2026-10-26 网页版第 1 期），照 web/server/routers/brain_pages.py。
// 字全是服务端从 bll/brain（customer_flow / meeting_flow / meeting_view，电脑版两页转引的同一份）给的，浏览器只摆。
import type { CardJson } from './types'

export interface ContactDraft {
  id: number | null
  name: string
  role: string
  phone: string
  wechat: string
  note: string
  decision_role: string | null
  is_primary: boolean
}

export interface CustomerDraft {
  name: string
  short_name: string
  company_type: string | null
  enterprise_nature: string | null
  staff_size_text: string
  industry: string
  source_channel: string
  tax_no: string
  bank_name: string
  bank_account: string
  address: string
  credit_note: string
  /** 开票信息三格（手机版服务器契约 v0.31） */
  invoice_title: string
  invoice_address: string
  invoice_phone: string
  contacts: ContactDraft[]
}

export interface CustomerPayload {
  id: number | null
  raw: Record<string, unknown>
  title: string
  draft: CustomerDraft
  last_contact: string
}

export interface CustomerCard extends CardJson {
  copy: string
}

export interface CustomersPayload {
  cards: CustomerCard[]
  total: number | null
  admin: boolean
  page_full: boolean
  query: string
  more_text: string
  count_tip: string
  empty: string
}

export interface CustomersMeta {
  labels: Record<string, string>
  contact_labels: Record<string, string>
  groups: Record<string, string>
  names: Record<string, string>
  said: Record<string, string>
  choices: { company_types: string[]; enterprise_natures: string[]; contact_roles: string[] }
  /** 营业执照与开票申请的名字与列（同电脑版 `bll/brain/invoice_form.py`） */
  billing?: BillingMeta
  debounce_ms: number
  page_size: number
}

export interface BillingMeta {
  [k: string]: unknown
  read_labels: Record<string, string>
  buyer_rows: [string, string][]
  item_columns: [string, string][]
}

/** 营业执照原件的元数据（契约 customer.license） */
export interface LicenseMeta {
  file_name?: string
  content_type?: string
  size_bytes?: number
  uploaded_at?: string
  uploaded_by?: string
}

/** 开票申请预检（契约 invoice_request_draft + 网页版补的 tax_rate_text） */
export interface InvoiceDraft {
  customer_name?: string
  buyer: Record<string, string | null>
  missing: string[]
  warnings: string[]
  applicant?: string
  date?: string
  units?: string[]
  max_items?: number
  tax_rate_text?: string
}

export interface SaveOutcome {
  outcome: 'invalid' | 'nothing' | 'created' | 'saved' | 'already' | 'already_same' | 'conflict' | 'unsure' | 'failed'
  text: string
  linked?: boolean
  link_meeting_id?: number | null
  customer?: CustomerPayload | null
  fresh?: CustomerPayload
  name?: string
  since?: string
  needs_login?: boolean
}

export interface CreatedVerdict {
  state: '' | 'found' | 'undecided'
  note: string
  act: boolean
  tone: 'info' | 'warn'
  checking: string
}

export interface RecheckResult {
  kind: 'already' | 'rebased' | 'conflict' | 'not_saved' | 'not_saved_changed'
  text: string
  fresh: CustomerPayload
  draft?: CustomerDraft
}

export interface HistoryRow {
  id: number | null
  title: string
  line: string
  status: string
  tone: string
}

export interface HistoryPayload {
  rows: HistoryRow[]
  empty: string
  more: string
}

export interface RecapRow {
  text: string
  meta: string
  meeting_id: number | null
}

export interface RecapPayload {
  title: string
  header: string
  sections: { key: string; title: string; rows: RecapRow[]; empty: string }[]
}

export interface PickRow {
  id: number
  name: string
  text: string
}

// ---- 会话记录

export interface Chip {
  text: string
  tone: string
}

export interface MeetingCard {
  id: number | null
  parent_id: number | null
  month: string
  status: string
  hay: string
  title: string
  sub: string
  chip: Chip
  note: boolean
  uploading: boolean
  bar: { text: string; play: boolean; minutes: boolean; transcript: boolean } | null
  meta: string
  meta_orphan: string
  working: string
  fail: string
  topics: string[]
  tags: string[]
  when: string
  open: string
  menu: boolean
}

export interface UploadInfo {
  job_id: string
  mid: number | null
  stopping: boolean
  line: string
}

export interface MeetingsPayload {
  cards: MeetingCard[]
  total: number | null
  loaded: number
  has_more: boolean
  empty: string
  filter_note: string
  more_text: string
  transcribing: boolean
  upload: UploadInfo | null
}

export interface MeetingsMeta {
  filters: { value: string; label: string }[]
  purposes: string[]
  kinds: { value: string; label: string }[]
  poll: { interval_s: number; max_minutes: number }
  page_size: number
  upload_max_bytes: number
  admin: boolean
  upload_kinds: { value: string; label: string }[]
  names: Record<string, string>
  confirms: Record<string, [string, string, string]>
  said: Record<string, string>
  /** 本场信息里改一样、正在存的那一句（键 = customer / contact / purpose / kind） */
  patch_busy: Record<string, string>
}

export interface BlockItem {
  t: string
  text?: string
  tag?: string
  clock?: string
  id?: number | null
  done?: boolean
  details?: string[]
  rows?: [string, string, boolean][]
  lines?: string[]
  tone?: string
  title?: string
  body?: string
}

export interface Block {
  type: 'section' | 'bar' | 'fold' | 'alerts' | 'transcript' | 'attachments'
  title?: string
  tone?: string
  items?: BlockItem[]
  key?: string
  open?: boolean
  expand?: string
  collapse?: string
  when_open?: Block | null
  when_closed?: Block | null
}

export interface InfoRow {
  action: string
  label: string
  value: string
  button: string
  blocked: boolean
}

export interface MeetingDetail {
  id: number
  title: string
  chip: Chip
  sub: string
  topics: string[]
  lead: string
  lead_tone: string
  parent_id: number | null
  unlinked: boolean
  unlinked_text: string
  customer_id: number | null
  summary: string
  build: { text: string; name: string } | null
  notes: { text: string; tone: string; raw: string }[]
  note: boolean
  status: string
  uploading: boolean
  actions: {
    play: { show: boolean; enabled: boolean }
    copy: { enabled: boolean }
    /** 手机 v0.30：复制对客纪要 / 汇报 PPT（老网页版服务端没这两键，可选） */
    client_minutes?: { show: boolean; enabled: boolean }
    ppt?: { show: boolean; enabled: boolean }
    finish: { show: boolean; enabled: boolean }
    rerun: { show: boolean; enabled: boolean }
    delete: { enabled: boolean }
    info: { enabled: boolean }
  }
  tabs: { key: string; name: string }[]
  content: Record<string, Block[]>
  info: InfoRow[]
  kind_code: string
  purpose: string
  contact_id: number | null
  share_state: string
  tab: string
}

export interface TranscriptLine {
  kind: 'line' | 'break'
  head?: string
  text: string
  child_id?: number | null
}

export interface AttachmentRow {
  id: number | null
  name: string
  meta: string
  note: string
}

export interface ArchiveCard {
  id: number | null
  title: string
  sub: string
  topics: string[]
  customer: string
  when: string
  open: string
  hay: string
}

export interface ArchivePayload {
  cards: ArchiveCard[]
  total: number | null
  loaded: number
  has_more: boolean
  empty: string
  more_text: string
}

export interface ArchiveDetail {
  id: number | null
  title: string
  sub: string
  topics: string[]
  summary: string
  can_copy: boolean
}

export interface JobResult {
  ok: boolean
  text: string
  tone: string
  mid?: number | null
  unsure?: boolean
}
