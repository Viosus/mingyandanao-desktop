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
  /** 现在的密码是统一的初始密码（2026-11-26，账号服务交的；登录那一下在底栏说一次 `password.initial_said`） */
  password_initial?: boolean
  /** 「修改密码」那一扇的字（bll/auth/password，电脑版设置页同一份） */
  password?: PasswordTexts
}

export interface PasswordTexts {
  title: string
  submit: string
  busy: string
  fields: { key: string; label: string }[]
  initial_said: string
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
  /** 只给本厂管理员摆的页（「权限管理」，摆在「设置」上方） */
  admin: NavItem[]
  /** 只给有「外发给外协」的人摆的页（外协管理，2026-11-02），摆在 admin 前面 */
  capped: NavItem[]
  links: NavLink[]
  pages: Record<string, string>
  open_targets: Record<string, [string, Record<string, unknown>]>
  /** 收进别处的页 → 它归哪一项（电脑版 nav_map.FOLDED_OWNER） */
  folded: Record<string, string>
  quick_actions: { key: string; title: string; icon: string; page: string }[]
  knowledge_segments: { key: string; label: string }[]
  /** 知识库页头「引导录入」那颗键的名字（2026-11-22）；这个人用不了知识库引导时是空串、不摆 */
  kb_guide?: string
  /** 它左边那颗「AI 维护」的名字（2026-11-24）；这个人用不了知识库维护时是空串、不摆 */
  kb_maintain?: string
  /** 报价页「价目表」那一段页头「AI 维护」的名字（2026-12-06）；这个人用不了价目表维护时是空串、不摆 */
  price_maintain?: string
  progress: ProgressTemplates
  /** 首页会话框「收入文件夹」（2026-11-05）：键名与菜单那两项；这个账号不能新建时 `new` 空着、不摆 */
  into_folder?: { name: string; existing: string; new: string; nothing: string }
  /** 岗位（2026-11-02，bll/auth/features）：这个人用不了的全部键（页 + 子功能，含页面 key 的别名）——session.can(key) 查它；
   *  岗位名（没岗位是空串）；登录后落在哪一页（首页用不了就落在能用的第一页） */
  hidden: string[]
  role: string
  first_page: string
  /** 更新公告（2026-12-07，底栏「公告」）：键与窗上的名字、摆哪几节（最新在前）、这个人有没有没看过的 */
  release_notes?: ReleaseNotes
}

export interface ReleaseNotes {
  button: string
  title: string
  close: string
  empty: string
  sections: { heading: string; lines: string[] }[]
  unseen: boolean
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
  /** 勾得掉吗（会后与手写；同电脑版 `TodoItem.can_toggle`） */
  can_toggle?: boolean
  /** 能改内容、能删吗（2026-11-05 三端互通：AI 提的不能，同电脑版 `can_edit`） */
  can_edit?: boolean
  /** 能设提醒吗（手写的、服务器上的都能，同电脑版 `can_remind`） */
  can_remind?: boolean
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
  /** AI 收件箱那枚状态片（第 7 期）：字与级别；颜色按 OrdersPayload.chip_colors 取 */
  status?: string
  status_level?: string
  /** 2026-11-08 起状态片缩成角标挂在文件夹右上角（「缺3」「冲突2」「完单」…，服务端 `card_text.inbox_badge` 给）；整句在 tooltip 里 */
  corner?: string
}

export interface OrderRowJson {
  id: number
  values: string[]
  customer: string
  order_no: string
  /** 这一单记着的全部订单号（第一个是订单号、后面是这个文件夹另记的，2026-12-12） */
  order_nos?: string[]
  /** 状态码（`card_text.canonical_status`）：右键「改状态」里给当前那一个打勾 */
  status: string
  /** 「详细信息」那一行的悬停：收件那一句（第 7 期） */
  tip?: string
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
  /** 检索栏「收件状态」（第 7 期）：选项、选着哪一组、状态片颜色、后台那一份的版本与在不在跑、筛掉了说一句 */
  inbox_groups?: KeyLabel[]
  inbox?: string
  chip_colors?: Record<string, [string, string, number]>
  inbox_version?: number
  inbox_busy?: boolean
  filter_note?: string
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
  order: { values: string[]; customer: string; order_no: string; order_nos?: string[]; status: string }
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
  /** 「新建订单」那一扇摆不摆「不公开」（2026-12-08：登录了公司账号的人才有） */
  can_private?: boolean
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
  /** 维护那一半（第 7 期）：冲突那一格、编辑器要的格子、能不能改 */
  conflict?: string
  fields?: Record<string, string>
  status?: string
  source?: string
  in_db?: boolean
  db_id?: number | null
  program?: boolean
  inbox?: boolean
  editing?: boolean
  readout?: string
  reference?: boolean
  industry?: boolean
  /** 内控标准（2026-11-08）：右键「设为内控标准 / 不再当内控标准」摆哪一项 */
  internal?: boolean
  /** 随程序发的那一页的改法（2026-11-05 右键「退回随程序发的」「连随程序发的一起关」） */
  shipped_edit?: boolean
  /** 文件夹与标签（2026-11-08，公司知识 / 行业通识）：编号（0 = 未分类）、路径、几个标签 */
  folder_id?: number
  folder?: string
  tags?: string[]
  /** 挂着的原件（看不见的与没有的一样是 null） */
  original?: KbOriginal | null
  /** 他改不改得动这一页的文件夹与标签（灰着不说为什么） */
  labelable?: boolean
}

/** 知识页挂着的原件（2026-11-08，`originals.Original.to_dict`，预览方式是网页上的那几种） */
export interface KbOriginal {
  file_id: number
  name: string
  size_text: string
  on_cloud: boolean
  preview: string
}

/** 知识库文件夹树上的一格（2026-11-08，`classify.nodes`）：全部（all）/ 未分类（none）/ 文件夹（编号的字串）；
 *  `parent` 是上一层那一格的键（顶层的是空串），`count` 含子文件夹 */
export interface KbNode {
  key: string
  name: string
  count: number
  depth: number
  folder_id: number | null
  parent: string
  path: string
}

/** 树上、行上、标签下拉右键那几项与几颗键的名字（服务端照 `maintain.MENU_*` 交，电脑版同一份） */
export interface KbClassifyMenu {
  to_folder: string
  add_tag: string
  remove_tag: string
  new_folder: string
  new_sub: string
  rename: string
  delete_folder: string
  tag_drop: string
  sort: string
  none: string
  all: string
}

/** 整理分类的一条建议（`knowledge_classify._suggestion_json`）：已有的文件夹给编号，新建的给路径（`folder_id` 是 null） */
export interface KbSuggestion {
  id: string
  title: string
  current_path: string
  current_tags: string[]
  folder: string[]
  folder_id: number | null
  folder_text: string
  new: boolean
  tags: string[]
  prefill: string[]
  changed: boolean
}

/** 整理分类那件任务做完交回的样子 */
export interface KbSortResult {
  ok: boolean
  result: string
  stopped?: boolean
  items?: KbSuggestion[]
  /** 审核窗「文件夹」那一格的下拉：`id:编号`（含未分类）/ `new:路径`（名字后面带「（新建）」） */
  folders?: { key: string; label: string }[]
  can_create?: boolean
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
  /** 维护那一半（第 7 期） */
  conflict_note?: string
  audit?: boolean
  audited?: boolean
  caps?: { review: boolean; edit: boolean }
  /** 文件夹与标签（2026-11-08，公司知识 / 行业通识；AI 规矩那一页签这几样是空的）：树、标签与带它的页数、平铺的路径 */
  tree?: KbNode[]
  tags?: { tag: string; count: number }[]
  folders?: { id: number; path: string }[]
  /** 两张表在不在（`ok`）、能不能动文件夹、能不能整理分类；`said` = 表不在时人点分类动作那一句 */
  classify?: { ok: boolean; can_edit: boolean; can_sort: boolean; said: string }
  /** 在浏览器里筛空了时那一句：留着 {folder} / {tag} 两个空位（同 `listing.empty_fact`） */
  empty_shapes?: { folder?: string; tag?: string; both?: string }
  classify_menu?: KbClassifyMenu
}

/** 侧栏「权限管理」（2026-11-02，web/server/routers/access.py）：一个人一行 */
export interface AccessMember {
  username: string
  name: string
  membership_label: string
  /** 管理员：恒全有、恒看全部，不给改 */
  fixed: boolean
  key: string
  /** null = 全部文件夹；否则存着的那几个人（不含自己，键已并到账号上） */
  scope: string[] | null
  scope_text: string
  /** 那六格勾选框（键见 AccessState.switch_keys） */
  switches: Record<string, boolean>
  /** 岗位（2026-11-02）：id（null = 没岗位）与那一格的字（管理员写「全部」） */
  role: number | null
  role_text: string
  /** 等级的码（2026-11-26）：basic / pro / admin；`editable_membership` = 页上是下拉（不是管理员、码是普通 / 高级） */
  membership?: string
  editable_membership?: boolean
}

/** 岗位表的一行（access_admin.Role）：存着的那一串、展开的具体键、那一格的字、上面的人 */
export interface AccessRole {
  id: number
  name: string
  features: string[]
  granted: string[]
  all: boolean
  text: string
  members: string[]
  count: number
  builtin: boolean
}

/** 功能目录（bll/auth/features.PAGES）：一页一个父勾，下面是子功能 */
export interface FeaturePage {
  key: string
  label: string
  subs: { key: string; label: string }[]
}

export interface AccessFolder {
  id: number
  order_no: string
  customer: string
  project_name: string
  auto_text: string
  manual_text: string
  manual: string[]
  unknown: boolean
}

export interface AccessState {
  segments: { key: string; label: string }[]
  filters: { key: string; label: string }[]
  member_columns: string[]
  switch_keys: string[]
  folder_columns: string[]
  texts: Record<string, string>
  members: AccessMember[] | null
  people: { key: string; label: string }[]
  people_note: string
  folders: AccessFolder[] | null
  folder_note: string
  /** 岗位那一段（2026-11-02）：岗位表（读不出 null）、表头、人员那一段「岗位」下拉的选项、功能目录、恒勾着的那几页、那一句 */
  roles: AccessRole[] | null
  role_columns: string[]
  role_choices: { id: number | null; label: string }[]
  catalog: FeaturePage[]
  always: string[]
  role_note: string
  /** 人员那一段「等级」下拉的两个选项（2026-11-26，access_admin.MEMBERSHIP_CHOICES） */
  memberships?: { key: string; label: string }[]
  /** 车间那一段（2026-12-09，bll/shop/service.crew_board）：名单读不出 null，原因在 shop_note */
  shop?: { rows: CrewRow[]; steps: string[] } | null
  shop_columns?: string[]
  shop_texts?: Record<string, string>
  shop_note?: string
}

/** 车间名单的一行（2026-12-09）：role = worker / planner；listed = 名单里有没有（没有的没改不存）；admin = 管理员恒是排单的人 */
export interface CrewRow {
  username: string
  name: string
  role: string
  steps: string[]
  active: boolean
  listed: boolean
  admin: boolean
  post: string
}
