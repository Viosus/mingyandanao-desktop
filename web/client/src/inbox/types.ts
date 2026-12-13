// AI 收件箱页签与「检查项」窗交回来的那几样（2026-10-27 网页版第 7 期）。形状照服务端 `bll/inbox/view.payload` 与
// `web/server/routers/inbox.py`；字与先后都是电脑版 `ui/widgets/inbox_panel.py` 同一份判据算好的，浏览器只摆。

export interface InboxOption {
  value: string
  label: string
}

/** 「值」那一格下拉里的一项（2026-12-12，`view.cell_entries`）：`note` 是哪份资料说的（出处，数据），`said` = 资料里写着的那几种 */
export interface InboxChoiceEntry {
  value: string
  label: string
  note: string
  said: boolean
}

/** 有冲突那一行几份资料各写的什么（2026-12-12，`view.said_values`） */
export interface InboxSaid {
  value: string
  label: string
  source: string
}

export interface InboxMenuEntry {
  key: string
  label: string
}

/** 「产品明细」「尺寸」下面展开的那一行 */
export interface InboxPiece {
  cells: string[]
  file_id: number | null
  quote: string
  /** 没写宽高或数量的那一行：标红（2026-11-17） */
  problem?: boolean
  /** 右键那几项（电脑版这一行的菜单：有出处文件时「打开出处文件」） */
  menu?: InboxMenuEntry[]
}

/** 清单上的一项（项 / 值 / 从哪来 三格 + 右键、双击、下拉要用的） */
export interface InboxItem {
  key: string
  label: string
  name: string
  value: string
  where: string
  tooltip: string
  status: string
  important_missing: boolean
  /** 有问题（算缺 / 有冲突）：名字与值标红（2026-11-17，`bll/inbox/view.row_problem`） */
  problem?: boolean
  file_id: number | null
  quote: string
  menu: InboxMenuEntry[]
  double: string
  kind: string
  shown: string
  can_clear: boolean
  excusable: boolean
  inferred: string
  options: InboxOption[]
  rule_ref: number | null
  /** 「值」那一格的下拉：摆着哪一个、列哪几项（有冲突时几份资料各写的排在前面，填空题末尾「其他…」，`other` 是它的值） */
  choice?: { picked: string; missing: boolean; rest: string; options?: InboxChoiceEntry[]; other?: string }
  /** 有冲突时几份资料各写的什么（补答那一扇里能挑） */
  said?: InboxSaid[]
  /** 这一行此刻文件上写着的几种（归一后，2026-12-12 复核）：填这一格时原样交回，服务端只把人看见过的那几种记成「看过」 */
  heard?: string[]
  pieces?: InboxPiece[]
  /** 展开的那几行（产品明细、尺寸）收放按什么记（同电脑版那棵树重摆时记收放的键） */
  fold_key?: string
  /** 「钢化」那一行旁边那颗键的名字（逐片、逐层选钢化，2026-12-07，`view.temper_pickable`）；没有就不摆 */
  temper_pick?: string
}

/** 逐片选钢化那扇窗里的一行玻璃（`temper_pick.dialog_data`） */
export interface TemperRow {
  key: string
  label: string
  text: string
  qty: string
  source: string
  picks: string[]
}

/** 逐片选钢化那扇窗里的一组（同一种配置） */
export interface TemperGroup {
  key: string
  config: string
  text: string
  lines: number
  readable: boolean
  layers: { name: string; doc: string }[]
  picks: string[]
  level: string[]
  rows: TemperRow[]
  more: number
}

/** 逐片选钢化那扇窗要的数据与窗上的字（`GET inbox/<单>/temper`） */
export interface TemperDialogData {
  options: string[]
  all: string
  groups: TemperGroup[]
  stale: number
  texts: Record<string, string>
}

/** 工艺审核、工厂能不能做、客户标准对国标、说明那几组里的一行 */
export interface InboxRow {
  cells: string[]
  tooltip: string
  file_id?: number | null
  quote?: string
  /** 三格各自的悬停（客户标准对国标那几行，同电脑版）；没有就整行一个 */
  tips?: string[]
  /** 右键那几项（客户标准对国标那几行：有出处文件时「打开出处文件」） */
  menu?: InboxMenuEntry[]
  /** 跨三列摆（「说明」那几行，同电脑版 setFirstColumnSpanned） */
  span?: boolean
  /** 标红（有问题的那几行：不存在的玻璃、外协 / 要确认、与标准不同，2026-11-17，同电脑版） */
  important?: boolean
}

export interface InboxSub {
  title: string
  key: string
  open: boolean
  /** 这一小组有问题（外协 / 要确认）：名字标红（2026-11-17） */
  problem?: boolean
  rows: InboxRow[]
}

export interface InboxGroup {
  title: string
  key: string
  open: boolean
  /** 这一组有问题：组名标红（收着也看得见，2026-11-17） */
  problem?: boolean
  kind: 'review' | 'capability' | 'standards' | 'items' | 'notes' | string
  lead: string
  subs: InboxSub[]
  rows: InboxRow[]
  items?: InboxItem[]
}

export interface InboxDialogField {
  key: string
  label: string
  kind: string
  options: InboxOption[]
  date: boolean
}

/** 下拉里选了一个要写具体的 / 后面跟着要问几项的：那扇小窗摆什么（一格都不预填，铁律 3） */
export interface InboxPickPlan {
  key: string
  title: string
  label: string
  choices: InboxOption[]
  detail: string[]
  follow: Record<string, string[]>
  fields: InboxDialogField[]
  preset: string
}

export interface InboxPayload {
  /** 顶上那一句：只说有问题的几样（2026-11-17 `InboxResult.headline`） */
  summary: string
  /** 完整那一句（悬停） */
  summary_full?: string
  columns: string[]
  groups: InboxGroup[]
  has_items?: boolean
  order_id?: number
  result: string
  ok: boolean
  busy: boolean
  rules_on: boolean
  version: number
  id: number
  dialog?: InboxPickPlan
}

export interface ExcuseInfo {
  title: string
  label: string
  key: string
  allow_rule: boolean
  customer: string
  classes: { key: string; name: string; values: string[] }[]
  actions: { key: string; label: string }[]
}

export interface ExcusePreview {
  text: string
  trial: string[]
  problems: string[]
  ready: boolean
}

export interface ItemDraft {
  label: string
  kind: string
  options: string[]
  required: boolean
  conds: [string, string[]][]
  hint: string
  reason: string
}

export interface ItemRow {
  key: string
  values: string[]
  source: string
  status: string
  ref: string
  level: string
  level_ref: string
  custom: boolean
  draft: ItemDraft
}

export interface ItemsPayload {
  columns: string[]
  rows: ItemRow[]
  controls: { key: string; name: string; options: string[] }[]
  kinds: { key: string; label: string }[]
  levels: string[]
  no_condition: string
  result: string
  ok?: boolean
}

export interface ItemButtons {
  edit: boolean
  level: boolean
  stop: boolean
  restore: boolean
  delete: boolean
  level_now: string
}

/** 跳回原件那一句：停到哪一页 / 哪一行、点亮哪一串 */
export interface LocateSpot {
  kind: 'pdf' | 'scan' | 'image' | 'sheet' | string
  page: number | null
  needle: string
  sheet: string
  row: number | null
  src: string
  file_id: number
}
