// 报价页与「价目表」的数据形状（2026-10-27 网页版第 6 期），照服务端 web/server/routers/quote.py / prices.py 交的样子。
// 2026-12-04 报价改版：价目表从设置页挪回报价页（第三段），多了流动价格表、报价时的品牌与利润系数。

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
  /** 利润系数那一格摆的（2026-12-04 报价改版：本厂缺省先填着；没有报价时是空串） */
  profit: string
  /** 这一单用到的流动价格表那几类（只有名字没有价；空 = 「品牌」那一行与「品牌…」不摆） */
  brands: QuoteBrandRow[]
  /** 「品牌」那一行（数据，「12超白：金晶（缺省）」） */
  brands_line: string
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

/** 报价时选材料品牌的一类（2026-12-04，服务端照 bll/quote/session.brand_rows / item_brand_rows 给；同电脑版 quote_brand_dialog） */
export interface QuoteBrandRow {
  cat: string
  name: string
  kind: string
  kind_zh: string
  /** 能选的品牌名（「其他」的成员也在里面） */
  brands: string[]
  /** 表上的缺省那一家（没设是空串） */
  default: string
  /** 成员名 → 它挂在哪一行（「其他」）：下拉里写「奥华（其他）」 */
  others: Record<string, string>
  /** 这一单 / 这一条单选的那一家（空 = 跟缺省 / 跟这一单） */
  chosen: string
  /** 某一条的窗里：这一单选的那一家（第一项「跟这一单（X）」） */
  quote_chosen?: string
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
  /** 报价 / 报价文件 / 价目表（2026-12-04「价目表」从设置页挪回来） */
  sections: KeyLabel[]
  /** 「价目表」那一段的几个页签：流动价格 / 加工费 / 基价与加价规则 / 本厂参数 */
  price_tabs: KeyLabel[]
  /** 老调用的 tab（items / rules / cost / prices）落到哪个页签 */
  price_tab_aliases: Record<string, string>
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
  /** 有「维护价格」（2026-12-03）：流动价格、加工费、本厂参数三个页签与「加一格」只给这样的人（2026-12-04） */
  can_edit?: boolean
  /** 成本模型那本一格一行的表头、「金额」在第几列、调价单那张表的表头（2026-12-02） */
  cost_columns: string[]
  cost_amount_col: number
  notice_columns: string[]
  /** 流动价格那一页（2026-12-04，bll/pricing/brand_table）：列名、几颗键与几格的名字、能加的种类、原片颜色 */
  brand_columns: string[]
  brand_names: Record<string, string>
  brand_kinds: { value: string; label: string }[]
  glass_choices: string[]
  /** 没有「维护价格」时那一句 */
  no_price_edit: string
}

/** 流动价格表上的一行（2026-12-04，`brand_table.flat_rows`）：类别（还没有品牌的那一类）/ 品牌 / 「其他」的成员。
 *  成员那一行的 `rule_id` 是它挂的那一行「其他」的编号 */
export interface BrandTableRow {
  kind: 'cat' | 'brand' | 'member'
  cat: string
  rule_id: number
  brand: string
  members?: string[]
  is_other?: boolean
  cells: string[]
}

export interface BrandLine {
  rule_id: number
  brand: string
  amount: number | null
  members: string[]
  history: string[]
  is_default: boolean
}

/** 一类的样子（改一类那扇窗照它先填；改价那扇窗取它的名字） */
export interface BrandBlock {
  cat: string
  rule_id: number
  name: string
  kind: string
  kind_zh: string
  glass: string
  thickness_min: number | null
  thickness_max: number | null
  default: string
  unit: string
  brands: BrandLine[]
}

export interface BrandPayload {
  rows: BrandTableRow[]
  blocks: BrandBlock[]
  result?: string
  bad?: boolean
}

export interface PriceRow {
  id: number
  cells: string[]
  /** 加价规则的名字（「问 AI」的问句里认它，同电脑版那一行的 name；价目行没有） */
  name?: string
  /** 成本模型那本一格的改动记录（新的在前，2026-12-02） */
  history?: string[]
}

/** 调价单读成的一行（2026-12-02）：照 notice_columns 的几格、能不能改 */
export interface NoticeRow {
  cells: string[]
  ok: boolean
  why: string
}

export interface PricePayload {
  books: { id: number; label: string }[]
  book_id: number | null
  items: PriceRow[]
  rules: PriceRow[]
  /** 眼下摆的是成本模型那本（一格一行、金额能改，只给管理员；2026-12-02） */
  cost?: boolean
  suppliers?: string[]
  result?: string
  bad?: boolean
  /** 「本厂参数」存成了（2026-12-03 起；2026-12-04 从一扇窗改成页签）：存过之后那一页摆的（没存成是 null） */
  ok?: boolean
  params?: CostParamsView | null
  /** 「加一格」加上的那一格的编号（没加上是 null） */
  added_id?: number | null
}

/** 「本厂参数」那一页（2026-12-03，服务端照 bll/pricing/company_params 给）：表单那几格、改动记录 */
export interface CostParamField {
  section: string
  key: string
  label: string
  /** num 数、int 整数、choice 下拉、bool 开关 */
  kind: 'num' | 'int' | 'choice' | 'bool'
  choices: { value: string; label: string }[]
}

export interface CostParamsView {
  title: string
  fields: CostParamField[]
  /** {段: {键: 字 / 开关}}：现在报价用的那一份，摆成表单上的样子（2026-12-04 起没有利润系数表，只有缺省利润系数那一格） */
  values: Record<string, Record<string, string | boolean>>
  history: string[]
}

/** 「加一格」那扇窗（2026-12-03，服务端照 bll/pricing/cost_schema 给）：哪几类、每一类有哪几格、照选中那一格先填好的 */
export interface CostCellKey {
  key: string
  label: string
  numeric: boolean
  suggest: string[]
}

export interface CostCharge {
  value: string
  label: string
  unit: string
  keys: CostCellKey[]
}

export interface CostCellView {
  charges: CostCharge[]
  template: { charge: string; amount: string; values: Record<string, string> } | null
}
