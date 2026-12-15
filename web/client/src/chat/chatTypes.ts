// 明言AI 网页版的数据形状（2026-10-27 网页版第 4 期），照服务端 web/server/routers/chat.py 与 web/server/chat.py 交的。
import type { Catalog, ItemPick } from '../pages/checkState'

/** 「核对项」那一扇的几个名字与那一格上的字（服务端照电脑版 bll/check/focus 交，同核对页 check/meta 的 focus） */
export interface FocusMeta {
  name: string
  items_title: string
  search: string
  all_on: string
  all_off: string
  ok: string
  cancel: string
  aspects: Record<string, string>
  picks_all: string
  picks_prefix: string
  picks_items: string
  picks_of: string
  picks_sep: string
}

export interface ChatMeta {
  greeting: string
  examples: string[]
  history_turns: number
  /** 确认卡与工具条上逐件那几行：先摆几条、点一次「另有 N 格」再补几条（电脑版 bll/widgets/chat_text 的同一份限值） */
  lines_shown?: number
  lines_page?: number
  groups: { key: string; label: string }[]
  name_max: number
  instructions_max: number
  when_max?: number
  maintenance_ready: boolean
  /** 常用工具栏：这个人此刻能用的那几样（电脑版 bll/widgets/chat_text.CHAT_TOOLS） */
  tools: { key: string; label: string; icon: string }[]
  /** 「优化转换规则」那扇窗「改哪几类规则」那一排（第一项是「都适用」） */
  layouts: { key: string; label: string }[]
  /** 文件卡片上「核对项」那一扇（2026-11-05 对齐电脑版 file_drop） */
  focus?: FocusMeta
}

/** 「优化转换规则」那扇窗交出来的一份文件：从电脑上选的（file）或资源页拖来的库里的文件（id） */
export interface OptimizeEntry {
  name: string
  file?: File
  id?: number
}

export interface WorkMode {
  key: string
  name: string
  builtin: boolean
  shared: boolean
  instructions: string
  groups: string[]
  strong: boolean
  /** 什么时候用（2026-12-15「助手」） */
  when?: string
  db_id: number | null
  can_change: boolean
}

export interface ModesPayload {
  modes: WorkMode[]
  why: string
  can_create: boolean
  can_share: boolean
  can_mine: boolean
}

export interface SessionRow {
  id: number
  title: string
  mode: string
  label: string
  updated_at: string
  running: boolean
  waiting: boolean
}

export interface LinkPart {
  t: 'text' | 'url'
  v: string
}

/** 「要做的事」那一句与逐项「中文名：值」的几行（2026-12-06；服务端 bll/ai/tool_brief 出，电脑版同一份） */
export interface BriefRow {
  name: string
  value: string
  /** 值在行里截短了时的全文（悬停看） */
  full?: string
}

export interface BriefJson {
  title: string
  said: string
  rows: BriefRow[]
  /** 逐件的几行（每格 / 每条一句） */
  lines: string[]
  /** 逐件那几行的量词（格、条、项…） */
  unit: string
  /** 存档时没留下的还有几条 */
  more?: number
}

export interface ToolJson {
  name: string
  zh: string
  /** 工具条的名字：这一次要做的事的叫法（没有就用 zh） */
  title?: string
  brief?: BriefJson | null
  arguments: string
  result: string
  cancelled: boolean
  /** 没弹确认卡、直接做了的写操作（2026-11-05 只新增的直接做）：结果那一句摆在名字下面 */
  wrote?: boolean
}

export interface TurnJson {
  role: 'user' | 'assistant' | string
  text: string
  parts?: LinkPart[]
  tools: ToolJson[] | null
}

export interface CardItemJson {
  call_id: string
  name: string
  zh: string
  title?: string
  brief?: BriefJson | null
  facts: string
  arguments: string
}

export interface CardJson {
  name: string
  zh: string
  title?: string
  brief?: BriefJson | null
  facts: string
  arguments: string
  /** 模型一次交来几项要确认的写操作时合成一张卡（2026-11-05）；一项的卡也带着这一项 */
  items?: CardItemJson[]
}

export interface SessionFile {
  file_id: number
  name: string
  seq: number
  pages?: number[]
  page_total?: number
}

export interface SessionDetail {
  id: number
  title: string
  mode: string
  mode_name: string
  history: TurnJson[]
  history_error: string
  card: CardJson | null
  job_id: string
  files: SessionFile[]
  sends: number
}

/** 消息流里的一样东西（照电脑版对话页：消息块、工具条、确认卡、文件卡、一行提示、接力那颗键） */
export type ChatItem =
  | { kind: 'msg'; uid: number; role: string; text: string; parts?: LinkPart[]; streaming?: boolean }
  | { kind: 'tool'; uid: number; tool: ToolJson; done: boolean; open: boolean }
  | { kind: 'notice'; uid: number; text: string; tone: 'info' | 'warn' | 'error' }
  | { kind: 'card'; uid: number; card: CardJson; state: 'waiting' | 'running' | 'cancelled' | 'done'; result: string
      /** 多项卡：每一项勾没勾（缺省勾上）、写回的结果（按卡上的先后） */
      picks: boolean[]; results: string[] }
  | { kind: 'product'; uid: number; name: string; note: string; file_id: number | null; token: string; preview: string;
      /** 「存进文件夹」那一句结果、正在存（2026-12-03） */
      said?: string; saving?: boolean }
  | { kind: 'drop'; uid: number; drop: DropFile }
  | { kind: 'form'; uid: number }
  /** 明言AI 问话时带的几颗选项（2026-12-15 `ask_choices`，电脑版 ui/widgets/choice_card.py）：点一颗当下一句发；
   *  他往下说了任何一句就灰掉（`retired`） */
  | { kind: 'choices'; uid: number; question: string; options: string[]; retired: boolean }

/** 拖进对话的一份（电脑版 FileDropCard） */
export interface DropFile {
  token: string
  name: string
  detail: string
  fmt: string
  canParse: boolean
  pageTotal: number
  /** 选了哪几页（从 0 数）；空 = 全部 */
  pages: number[]
  state: 'undecided' | 'busy' | 'done'
  result: string
  fileId: number | null
  /** 放的时候在哪个对话里 */
  session: number | null
  /** 这一种能不能挑「核对项」（电脑版 file_drop._CHECK_PICK_FMTS，服务端判） */
  canCheck: boolean
  /** 「核对项」勾的（null = 全部核） */
  check: ItemPick | null
  /** 读出来的、可以挑的那几样（点了「核对项」才读，读过就留着） */
  catalog: Catalog | null
  /** 正在读那一份 */
  checkBusy: boolean
  /** 读没成时那一句（同电脑版卡片最下面那一行） */
  said: string
}

export interface ChatEvent {
  k: string
  text?: string
  parts?: LinkPart[]
  name?: string
  zh?: string
  title?: string
  brief?: BriefJson | null
  arguments?: string
  result?: string
  cancelled?: boolean
  wrote?: boolean
  card?: CardJson
  page?: string
  params?: Record<string, unknown>
  note?: string
  file_id?: number | null
  token?: string
  preview?: string
  /** 选项卡（`k: 'choices'`） */
  question?: string
  options?: string[]
}

export interface TurnResult {
  state: 'done' | 'confirm' | 'error'
  card?: CardJson | null
  error?: string
  todos?: boolean
  sessions?: boolean
  wrote?: boolean
  /** 这一轮改过价目表（2026-12-06「价目表维护」）：报价页那几张表跟着重读 */
  prices?: boolean
}

export interface FileJobResult {
  result: string
  ok: boolean
  file_id: number | null
  parsed: boolean
  order_id: number | null
  pipeline: { steps: string[]; suggestion: string } | null
  files?: SessionFile[]
}

export interface SideContext {
  context: { order_id: number; who: string; no: string; stage: string } | Record<string, never> | null
  why: string
}
