// 明言AI 网页版的数据形状（2026-10-27 网页版第 4 期），照服务端 web/server/routers/chat.py 与 web/server/chat.py 交的。

export interface ChatMeta {
  greeting: string
  examples: string[]
  history_turns: number
  groups: { key: string; label: string }[]
  name_max: number
  instructions_max: number
  maintenance_ready: boolean
  /** 常用工具栏：这个人此刻能用的那几样（电脑版 bll/widgets/chat_text.CHAT_TOOLS） */
  tools: { key: string; label: string; icon: string }[]
  /** 「优化转换规则」那扇窗「改哪几类规则」那一排（第一项是「都适用」） */
  layouts: { key: string; label: string }[]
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

export interface ToolJson {
  name: string
  zh: string
  arguments: string
  result: string
  cancelled: boolean
}

export interface TurnJson {
  role: 'user' | 'assistant' | string
  text: string
  parts?: LinkPart[]
  tools: ToolJson[] | null
}

export interface CardJson {
  name: string
  zh: string
  facts: string
  arguments: string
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
  | { kind: 'card'; uid: number; card: CardJson; state: 'waiting' | 'running' | 'cancelled' | 'done'; result: string }
  | { kind: 'product'; uid: number; name: string; note: string; file_id: number | null; token: string; preview: string }
  | { kind: 'drop'; uid: number; drop: DropFile }
  | { kind: 'form'; uid: number }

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
}

export interface ChatEvent {
  k: string
  text?: string
  parts?: LinkPart[]
  name?: string
  zh?: string
  arguments?: string
  result?: string
  cancelled?: boolean
  card?: CardJson
  page?: string
  params?: Record<string, unknown>
  note?: string
  file_id?: number | null
  token?: string
  preview?: string
}

export interface TurnResult {
  state: 'done' | 'confirm' | 'error'
  card?: CardJson | null
  error?: string
  todos?: boolean
  sessions?: boolean
  wrote?: boolean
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
