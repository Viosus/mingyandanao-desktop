// 报价页与设置「价目表」的数据形状（2026-10-27 网页版第 6 期），照服务端 web/server/routers/quote.py / prices.py 交的样子。

export interface KeyLabel {
  key: string
  label: string
}

/** 计算明细树的一格（bll/quote_core/views.view_of 交的，服务端照 bll/widgets/quote_text.annotate 补了 slot / meta / copy） */
export interface FormulaNode {
  key: string
  name: string
  kind: string
  unit: string
  value: string | null
  text: string
  missing: string
  status: string
  children: FormulaNode[]
  formula?: string
  shown?: string
  source?: string
  editable?: boolean
  default?: string | null
  floor?: string | null
  overridden?: boolean
  flags?: string[]
  note?: string
  /** 公式那一格摆什么、用哪种色（plain / error） */
  slot: { text: string; tone: string }
  /** 名字下面那一行小字：备注、原值、底价、尾差（数据） */
  meta: string
  /** 右键「复制」那一句 */
  copy: string
  /** 右键「恢复原值」摆不摆 */
  resettable: boolean
}

export interface QuoteView {
  view?: string
  total_text?: string
  tree?: FormulaNode
  warnings?: string[]
}

export interface QuoteItemRow {
  key: string
  config: string
  checked: boolean
  look: boolean
  head: string
  line: string
}

export interface QuoteSource {
  src: string
  name: string
  note: string
  sheets: string[] | null
}

export interface QuoteState {
  sources: QuoteSource[]
  text: string
  has_quote: boolean
  doc_id: number | null
  title: string
  customer: string
  total_text: string
  total_missing: boolean
  warnings: string
  items: QuoteItemRow[]
  count_text: string
  view: QuoteView
  last: Record<string, string>
  kb: { count: number; why: string; label: string; show: boolean }
  saved: boolean
  returning: { action: string; extra: string } | null
}

export interface QuoteReply {
  state: QuoteState
  result: string
  bad?: boolean
  edit_key?: string
  go?: { page: string; params: Record<string, unknown> }
  stale?: boolean
  stopped?: boolean
}

export interface QuoteMeta {
  sections: KeyLabel[]
  moved: string[]
  file_columns: string[]
  names: Record<string, string>
  debounce_ms: number
  can_see: boolean
  denied: string
  can_admin: boolean
  page_title: string
}

export interface QuoteFileRow {
  id: number
  title: string
  customer: string
  cells: string[]
}

export interface PriceMeta {
  tabs: KeyLabel[]
  item_columns: string[]
  rule_columns: string[]
  item_fields: KeyLabel[]
  rule_fields: KeyLabel[]
  kinds: { value: string; label: string }[]
  names: Record<string, string>
  can_see: boolean
  denied: string
  can_admin: boolean
}

export interface PriceRow {
  id: number
  cells: string[]
  /** 加价规则的名字（「问 AI」的问句里认它，同电脑版那一行的 name；价目行没有） */
  name?: string
}

export interface PricePayload {
  books: { id: number; label: string }[]
  book_id: number | null
  items: PriceRow[]
  rules: PriceRow[]
  result?: string
  bad?: boolean
}
