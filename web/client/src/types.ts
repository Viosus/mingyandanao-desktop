// 服务端交回来的几种形状（2026-10-26 网页版第 0 期）。字段名与 web/server/routers 里的一致。

export interface Me {
  rows: [string, string][]
  username: string
  name: string
  membership: string
  membership_label: string
  company: string
  caps: string[]
  cap_labels: Record<string, string>
  limits: string[]
  limit_labels: string[]
  can_see_price: boolean
  can_admin: boolean
  avatar: boolean
  csrf: string
}

export interface NavItem {
  key: string
  label: string
  icon: string
}

export interface NavLink extends NavItem {
  url: string
}

export interface Shell {
  app_name: string
  desktop_name: string
  vendor: string
  ai_name: string
  version: string
  display_version: string
  company: { id: string; name: string }
  nav: { title: string; items: NavItem[] }[]
  bottom: NavItem[]
  links: NavLink[]
  pages: Record<string, string>
  open_targets: Record<string, [string, Record<string, unknown>]>
  /** 收进别处的页 → 它归哪一项（电脑版 nav_map.FOLDED_OWNER） */
  folded: Record<string, string>
  quick_actions: { key: string; title: string; icon: string; page: string }[]
  knowledge_segments: { key: string; label: string }[]
  progress: ProgressTemplates
}

/** 底栏那枚环旁边那一句的样子（服务端交，电脑版 bll/widgets/progress_text 同一份） */
export interface ProgressTemplates {
  line: string
  line_no_name: string
  line_unknown: string
  line_unknown_no_name: string
  tip: string
  tip_unknown: string
  verb_upload: string
  verb_work: string
  label_max: number
}

export interface Choice<T> {
  label: string
  value: T
}

export interface Prefs {
  theme: 'light' | 'dark'
  font_scale: number
  themes: Choice<string>[]
  font_scales: Choice<number>[]
}

export interface Footer {
  stats: string
  alarm: string
  alarm_full: string
}

export interface SearchHit {
  group: string
  title: string
  subtitle: string
  page: string
  params: Record<string, unknown>
  ask: string
}

export interface SearchResult {
  q: string
  problems: string[]
  hits: SearchHit[]
}

export interface AboutSection {
  key: string
  title: string
  rows: [string, string][]
}

export interface TodoTarget {
  page: string
  params: Record<string, unknown>
}

export interface TodoItem {
  key: string
  kind: 'manual' | 'meeting' | string
  kind_zh: string
  title: string
  detail: string
  done: boolean
  remind_at: string
  when: string
  created_at: string
  notified: boolean
  target: TodoTarget | null
  group: string
  due: boolean
}

export interface TodosPayload {
  groups: { key: string; name: string }[]
  items: TodoItem[]
  home: string[]
  open_count: number
  note: string
  meeting_job: string
  result: string
  now: string
}

export interface DueTodos {
  items: TodoItem[]
  next: string
  now: string
}

export interface Badge {
  text: string
  tone: 'blocked' | 'normal' | 'due' | string
}

export interface MenuEntry {
  key: string
  label: string
  disabled?: boolean
  danger?: boolean
  divider?: boolean
  /** 打勾的那一项（电脑版 QAction 的 checkable，「改状态」里当前那一个） */
  checked?: boolean
  /** 子菜单（电脑版 menu.addMenu）：悬停这一项往右展开 */
  children?: MenuEntry[]
}

export interface CardJson {
  kind: 'folder' | 'file' | 'header' | string
  key: number | string
  title: string
  title_missing: boolean
  lines: string[]
  footer: string
  badge: string
  tooltip: string
  copy: string
}

export interface OrderRowJson {
  id: number
  values: string[]
  customer: string
  order_no: string
  /** 状态码（`card_text.canonical_status`）：右键「改状态」里给当前那一个打勾 */
  status: string
}

export interface KeyLabel {
  key: string
  label: string
}

export interface OrdersPayload {
  columns: string[]
  rows: OrderRowJson[]
  cards: CardJson[]
  sort: string
  sorts: { key: string; label: string }[]
  stats: string
  current: { id: number; name: string } | null
  where: string
  describe: string
  selection: string
  /** 「更多」的项（null = 分隔线）、「导入资料」两条来路、右键「改状态」能手改的两种（电脑版同一份名字） */
  more_menu: (KeyLabel | null)[]
  import_menu: KeyLabel[]
  statuses: KeyLabel[]
}

export interface FileRowJson {
  id: number
  values: string[]
  file_name: string
  preview: 'pdf' | 'image' | 'text' | 'excel' | 'download' | string
  on_cloud: boolean
  /** 单据类型码（「改单据类型」那一扇缺省停在它上面） */
  doc_kind: string
}

/** 预览窗要的那三样（库里的一份文件行就够；核对页跳原件时拼一个，第 3 期） */
export interface PreviewTarget {
  id: number
  file_name: string
  preview: 'pdf' | 'image' | 'text' | 'excel' | 'download' | string
}

export interface FilesPart {
  tabs: { key: string; label: string }[]
  file_columns: string[]
  files: FileRowJson[]
  file_cards: CardJson[]
  files_note: string
  summary_title: string
  summary: string[]
  log_columns: string[]
  logs: string[][]
  log_note: string
}

export interface FolderPayload extends FilesPart {
  id: number
  title: string
  title_missing: boolean
  meta: string
  current_name: string
  stats: string
  final_columns: string[]
  final: FileRowJson[]
  final_note: string
  order: { values: string[]; customer: string; order_no: string; status: string }
}

export interface ScopePayload extends FilesPart {
  title: string
  meta: string
}

export interface ResourceChoices {
  grades: string[]
  salesmen: string[]
  customers: string[]
  order_numbers: string[]
}

export interface NarrowPlan {
  customer: string | null
  order_no: string | null
  result: string
}

export interface KeyLabel {
  key: string
  label: string
}

export interface NormalizePayload {
  columns: string[]
  types: string[]
  rows: { id: number; values: string[]; pending: boolean }[]
  note: string
  result: string
  ok?: boolean
  caps: { review: boolean; rules_edit: boolean; kb_edit: boolean }
}

export interface MemoryPayload {
  columns: string[]
  rows: { id: number; values: string[]; text: string }[]
  note: string
  result: string
}

export interface KnowledgeRow {
  id: string
  values: string[]
  title: string
  body: string
  facts: [string, string][]
}

export interface PagesPayload {
  columns: string[]
  rows: KnowledgeRow[]
  note: string
  statuses: KeyLabel[]
  features: KeyLabel[]
  owners: KeyLabel[]
  all_status: string
  all_features: string
}

export interface CapsMember {
  username: string
  name: string
  membership_label: string
  caps: string[]
  fixed: boolean
}

export interface CapsPayload {
  columns: string[]
  caps: string[]
  members: CapsMember[] | null
  result: string
}
