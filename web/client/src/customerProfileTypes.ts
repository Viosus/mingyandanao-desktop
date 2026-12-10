// 「客户资料」那扇窗（本厂公司库 customers 表那一份）与客户页「双端同步」的形状（2026-10-26 网页版第 2 期）。
// 字段名与 web/server/routers/customer_profiles.py、customer_sync.py 交回来的一致；字全由服务端从 bll 那一份交。

export interface ProfileField {
  key: string
  label: string
  multiline: boolean
}

export interface ProfileMeta {
  title_edit: string
  title_new: string
  name_label: string
  save: string
  cancel: string
  missing: string
  menu: string
  button: string
  fields: ProfileField[]
  said: { no_current: string; row_no_customer: string; unchanged: string; no_file_picked: string }
  import: { menu: string; title: string; filter_name: string; suffix: string; verb: string }
}

export interface Profile {
  id: number | null
  is_new: boolean
  title: string
  name: string
  readonly: { key: string; label: string; value: string }[]
  values: Record<string, string>
}

export interface OpenResult {
  opened: boolean
  text?: string
  profile?: Profile
}

export interface SaveResult {
  outcome: 'invalid' | 'saved'
  text: string
}

export interface ImportResult {
  text: string
  parsed_any: boolean
}

// ---- 双端同步

export interface SyncMeta {
  label: string
  title: string
  sync: string
  cancel: string
  stop: string
  review_action: string
  said: { reading: string; syncing: string; running: string; ready: string; dropped: string }
  tabs: { key: SyncTabKey; name: string }[]
  heads: Record<SyncTabKey, string[]>
  decisions: { value: string; text: string }[]
  picks: { value: string; text: string }[]
}

export type SyncTabKey = 'candidates' | 'server_only' | 'local_only' | 'changes' | 'conflicts'

export interface SyncNotice {
  text: string
  tone: string
}

export interface SyncState {
  phase: '' | 'reading' | 'review' | 'writing'
  job: string
  waiting: boolean
  notice: SyncNotice | null
}

export interface SyncStart {
  started: boolean
  job?: string
  text: string
  tone: string
}

export interface SyncCandidate {
  lid: number
  sid: number
  local: string
  server: string
  why: string
  decision: string
  enabled: boolean
}

export interface SyncRow {
  key: string
  on?: boolean
  cells: string[]
}

export interface SyncView {
  head: string
  tabs: { key: SyncTabKey; name: string; title: string; count: number }[]
  candidates: SyncCandidate[]
  server_only: SyncRow[]
  local_only: SyncRow[]
  changes: SyncRow[]
  conflicts: SyncRow[]
  totals: string
}
