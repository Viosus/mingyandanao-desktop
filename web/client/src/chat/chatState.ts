// 明言AI 留在页面之外的那一份（2026-10-27 网页版第 4 期），照电脑版 activity/chat_activity.py。
// 电脑版的对话页是个单例：右半边 AI 栏、整页明言AI、换页回来都是同一个对象；网页上组件会被卸掉，所以对话、消息流、
// 正在跟的那一件任务都放在这里，两种摆法（右半边 / 整页）的 ChatPanel 读的是同一份。
// - 一轮是服务端的一件后台任务（web/server/chat.py）：事件 `chat` 逐条摆进消息流；离开这一页、刷新浏览器都不打断，
//   回来时按任务号接着跟（事件按序号重放）；
// - 确认卡（铁律 2）：写操作挂起、点了确认才另起一件任务执行；
// - 明言AI 要跳页：服务端发 navigate，这里跳过去，对话留在右半边（同电脑版 `_go_keep_chat`）；
// - 放进对话的文件：先交进暂存拿号、问服务端判读出卡片；「让 AI 读 / 解析入库」是后台任务，拿到编号的记进这个对话的文件名单。
// 字一律在 locale 里，或是服务端照电脑版给的那一句。
import { reactive, watch } from 'vue'
import { api, errorText } from '../api'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { BUILT_PAGES } from '../pages/registry'
import { go } from '../router'
import { session } from '../session'
import { refreshBadges } from '../shell/badges'
import { dropStaged, uploadFiles, type Staged } from '../uploads'
import type { Catalog, ItemPick } from '../pages/checkState'
import type {
  CardJson, ChatEvent, ChatItem, ChatMeta, DropFile, FileJobResult, ModesPayload, OptimizeEntry, SessionDetail,
  SessionFile, SessionRow, TurnJson, TurnResult,
} from './chatTypes'

let uid = 1
const nextUid = () => uid++

/** 一张确认卡在消息流里的样子（2026-11-05：几项合成一张卡时每一项一个勾，缺省勾上） */
function cardItem(card: CardJson): ChatItem {
  const n = card.items?.length || 0
  return { kind: 'card', uid: nextUid(), card, state: 'waiting', result: '',
    picks: Array.from({ length: n }, () => true), results: Array.from({ length: n }, () => '') }
}

/** 等人点卡时输入框上面那一句（几项的卡说几项） */
function waitingHint(card: CardJson | null | undefined): string {
  const n = card?.items?.length || 0
  return n > 1 ? zh.result.waitingConfirmMany(n) : zh.result.waitingConfirm
}

/** 多项卡（两项以上）才逐项摆勾选框 */
export function cardMany(card: CardJson): boolean {
  return (card.items?.length || 0) > 1
}

export const chat = reactive({
  meta: null as ChatMeta | null,
  /** 右半边 AI 栏开着没有（整页明言AI 时不算） */
  panelOpen: false,
  sessions: [] as SessionRow[],
  modes: null as ModesPayload | null,
  current: null as number | null,
  title: '',
  mode: 'normal',
  modeName: '',
  items: [] as ChatItem[],
  /** 还没摆出来的较早记录（「更早的对话」一批一批往上补） */
  older: [] as TurnJson[],
  files: [] as SessionFile[],
  /** 一轮在答（或等文件传完再发） */
  busy: false,
  busyHint: '',
  /** 输入框下面那一行：动作的结果（打不开库、没发出去的原因） */
  hint: '',
  input: '',
  historyOpen: false,
  sideOpen: false,
  turnTools: [] as string[],
  loading: false,
  /** 这个对话里正在导入、还没拿到编号的份数 */
  importing: 0,
  /** 等文件传完再发的那一句 */
  held: '',
  /** 这一轮有没有写过东西 / 改过待办 / 删过对话（做完了刷新侧栏角标、待办、对话列表） */
  sideTick: 0,
  /** 明言AI 改过价目表的次数（2026-12-06「价目表维护」）：报价页盯着它，变了就把价目表那几张表重读、眼前的报价重算 */
  pricesTick: 0,
  /** 「优化转换规则」「改哪几类规则」一开始勾哪几类：这一回上一次点「开始优化」时勾的（同电脑版 `_optimize_layouts`，
   *  整个程序里一份——右半边与整页明言AI 换着开也是这一份），没有就加工承揽合同 */
  optimizeLayouts: 'contract',
})

let handle: JobHandle | null = null
/** 正在流式写的那一块 */
let streamingUid = 0

function clearStream() {
  streamingUid = 0
}

export function resetChat(): void {
  handle?.close()
  handle = null
  Object.assign(chat, {
    meta: null, panelOpen: false, sessions: [], modes: null, current: null, title: '', mode: 'normal', modeName: '',
    items: [], older: [], files: [], busy: false, busyHint: '', hint: '', input: '', historyOpen: false, sideOpen: false,
    turnTools: [], loading: false, importing: 0, held: '', optimizeLayouts: 'contract',
  })
  clearStream()
}

// 换人（登出、另一个账号登进来）：上一个人的对话一样都不留
watch(() => session.me?.username, (now, before) => {
  if (now !== before) resetChat()
})

function builtPages(): string[] {
  return Object.keys(BUILT_PAGES)
}

// ---------------------------------------------------------------- 名册

export async function ensureMeta(): Promise<void> {
  if (chat.meta) return
  try {
    chat.meta = await api<ChatMeta>('chat/meta')
  } catch (err) {
    chat.hint = errorText(err)
  }
}

export async function loadSessions(): Promise<void> {
  try {
    const got = await api<{ sessions: SessionRow[] } & ModesPayload>('chat/sessions')
    chat.sessions = got.sessions
    chat.modes = { modes: got.modes, why: got.why, can_create: got.can_create, can_share: got.can_share,
      can_mine: got.can_mine }
  } catch (err) {
    chat.hint = errorText(err)
  }
}

let entering: Promise<void> | null = null

/** 进明言AI（右半边或整页）：名册、对话列表；还没打开对话就打开最新的那一个（一个都没有就开一个新的）。
 *  几处同时来（打开 AI 栏的那一下、首页会话框交过来的那一句）只跑一遍：后来的等前一遍跑完——不然后到的那一遍
 *  会把前一遍刚打开、正在答的对话换掉 */
export function enterChat(): Promise<void> {
  if (!entering) {
    entering = (async () => {
      await ensureMeta()
      await loadSessions()
      if (chat.current !== null) return
      if (chat.sessions.length) await openSession(chat.sessions[0].id, { force: true })
      else await newSession({ force: true })
    })().finally(() => { entering = null })
  }
  return entering
}

// ---------------------------------------------------------------- 一条记录摆成什么

function turnItems(turn: TurnJson): ChatItem[] {
  const out: ChatItem[] = [{ kind: 'msg', uid: nextUid(), role: turn.role, text: turn.text, parts: turn.parts }]
  if (turn.tools === null) {
    out.push({ kind: 'notice', uid: nextUid(), text: zh.result.brokenTools, tone: 'warn' })
    return out
  }
  for (const t of turn.tools) out.push({ kind: 'tool', uid: nextUid(), tool: t, done: !!t.result, open: false })
  return out
}

function show(detail: SessionDetail): void {
  handle?.close()
  handle = null
  clearStream()
  chat.current = detail.id
  chat.title = detail.title
  chat.mode = detail.mode
  chat.modeName = detail.mode_name
  chat.files = detail.files || []
  chat.turnTools = []
  chat.busy = false
  chat.busyHint = ''
  chat.held = ''
  chat.importing = 0
  chat.items = []
  chat.older = []
  if (detail.history_error) {
    chat.items = [{ kind: 'notice', uid: nextUid(), text: zh.result.historyUnreadable(detail.history_error), tone: 'error' }]
    return
  }
  const n = Math.max(1, chat.meta?.history_turns || 40)
  const history = detail.history || []
  chat.older = history.length > n ? history.slice(0, -n) : []
  for (const turn of history.slice(-n)) chat.items.push(...turnItems(turn))
  if (detail.card) {
    chat.items.push(cardItem(detail.card))
    chat.busyHint = waitingHint(detail.card)
  }
  if (detail.job_id) {
    chat.busy = true
    chat.busyHint = zh.result.thinking
    follow(detail.job_id)
  }
}

/** 「更早的对话」：往最上面补一批 */
export function showEarlier(): void {
  const n = Math.max(1, chat.meta?.history_turns || 40)
  const batch = chat.older.slice(-n)
  chat.older = chat.older.slice(0, -n)
  const add: ChatItem[] = []
  for (const turn of batch) add.push(...turnItems(turn))
  chat.items = [...add, ...chat.items]
}

function refuse(why: string): string {
  chat.hint = why
  return why
}

export async function openSession(id: number, opts: { force?: boolean } = {}): Promise<void> {
  if (!opts.force && id === chat.current) return
  if (!opts.force && chat.busy) {
    refuse(zh.result.busyNoSwitch)
    return
  }
  chat.loading = true
  try {
    show(await api<SessionDetail>(`chat/sessions/${id}`))
    chat.hint = ''
  } catch (err) {
    chat.hint = errorText(err)
  } finally {
    chat.loading = false
  }
}

/** 开新对话：接着用眼前这个对话的模式（维护模式除外，服务端也这么收） */
export async function newSession(opts: { force?: boolean } = {}): Promise<string> {
  if (!opts.force && chat.busy) return refuse(zh.result.busyNoNew)
  try {
    const got = await api<{ id: number; mode: string }>('chat/sessions', { method: 'POST', body: { mode: chat.mode } })
    await loadSessions()
    await openSession(got.id, { force: true })
    return ''
  } catch (err) {
    return refuse(errorText(err))
  }
}

export async function renameSession(id: number, title: string): Promise<void> {
  try {
    await api(`chat/sessions/${id}`, { method: 'PATCH', body: { title } })
    if (id === chat.current) chat.title = title
    await loadSessions()
  } catch (err) {
    chat.hint = errorText(err)
  }
}

export async function deleteSession(id: number): Promise<void> {
  try {
    const got = await api<{ result: string }>(`chat/sessions/${id}`, { method: 'DELETE' })
    if (id === chat.current) {
      chat.current = null
      chat.items = []
      chat.older = []
    }
    await loadSessions()
    if (chat.current === null) {
      if (chat.sessions.length) await openSession(chat.sessions[0].id, { force: true })
      else await newSession({ force: true })
    }
    chat.hint = got.result
  } catch (err) {
    chat.hint = errorText(err)
  }
}

// ---------------------------------------------------------------- 发一句

/** 现在往对话里交一句话会不会被拒（同电脑版 refusal_reason）：拒就回原因、写在输入框下面 */
export function refusal(opts: { checkInput?: boolean } = {}): string {
  if (chat.busy) return refuse(zh.result.busyNotSent)
  if (chat.items.some((i) => i.kind === 'card' && i.state === 'waiting')) return refuse(zh.result.waitingNotSent)
  if (opts.checkInput !== false && chat.input.trim()) return refuse(zh.result.halfTyped)
  return ''
}

/** 把输入框里那一句发出去（`text` 给了就发它：首页会话框、示例问题） */
export async function send(text?: string): Promise<string> {
  const said = (text ?? chat.input).trim()
  if (!said) return refuse(zh.result.noContent)
  if (chat.busy) return refuse(zh.result.busyNotSent)
  if (chat.items.some((i) => i.kind === 'card' && i.state === 'waiting')) return refuse(zh.result.waitingNotSent)
  if (chat.current === null) {
    const why = await newSession({ force: true })
    if (why) return why
  }
  if (text === undefined) chat.input = ''
  chat.hint = ''
  // 他往下说了一句：之前摆的选项都灰掉，点不了老问题（同电脑版 `_retire_choices`）
  for (const item of chat.items) if (item.kind === 'choices') item.retired = true
  const mine = nextUid()
  chat.items.push({ kind: 'msg', uid: mine, role: 'user', text: said })
  // 放进来还没点的文件卡片按「让 AI 读」处理，正在传的等它传完再发（同电脑版 `_send`）
  for (const item of chat.items) {
    if (item.kind === 'drop' && item.drop.state === 'undecided' && item.drop.session === chat.current) {
      void decideFile(item.drop, 'register')
    }
  }
  if (chat.importing > 0) {
    chat.held = said
    chat.busy = true
    chat.busyHint = zh.result.waitingFiles
    return ''
  }
  const why = await dispatch(said)
  if (why) {
    // 服务端没收下：这一句没发出去，从消息流里拿掉、话放回输入框（别让人以为发出去了）
    chat.items = chat.items.filter((i) => i.uid !== mine)
    if (text === undefined && !chat.input) chat.input = said
  }
  return why
}

async function dispatch(text: string): Promise<string> {
  const sid = chat.current
  if (sid === null) return refuse(zh.result.noSession)
  chat.busy = true
  chat.busyHint = zh.result.thinking
  chat.turnTools = []
  clearStream()
  try {
    const got = await api<{ job_id: string }>(`chat/sessions/${sid}/turns`, {
      method: 'POST', body: { text, pages: builtPages() } })
    follow(got.job_id)
    void loadSessions()
    return ''
  } catch (err) {
    chat.busy = false
    chat.busyHint = ''
    return refuse(errorText(err))
  }
}

export async function stop(): Promise<void> {
  if (chat.held) {
    chat.held = ''
    chat.busy = false
    chat.busyHint = zh.result.notSent
    return
  }
  if (!handle) return
  chat.busyHint = zh.result.stopping
  finishStreaming()
  try {
    await handle.stop()
  } catch (err) {
    chat.hint = errorText(err)
  }
}

// ---------------------------------------------------------------- 跟一件任务

function finishStreaming(): void {
  const block = chat.items.find((i) => i.kind === 'msg' && i.uid === streamingUid)
  if (block && block.kind === 'msg') block.streaming = false
}

/** 工具条 / 文件卡 / 确认卡来了：撤掉空着的那一块流式（同电脑版 `_discard_empty_block`） */
function discardEmptyBlock(): void {
  const i = chat.items.findIndex((x) => x.kind === 'msg' && x.uid === streamingUid)
  if (i >= 0) {
    const block = chat.items[i]
    if (block.kind === 'msg' && !block.text) chat.items.splice(i, 1)
    else if (block.kind === 'msg') block.streaming = false
  }
  clearStream()
}

function ensureBlock() {
  let block = chat.items.find((i) => i.kind === 'msg' && i.uid === streamingUid)
  if (!block) {
    streamingUid = nextUid()
    block = { kind: 'msg', uid: streamingUid, role: 'assistant', text: '', streaming: true }
    chat.items.push(block)
    block = chat.items[chat.items.length - 1]
  }
  return block as Extract<ChatItem, { kind: 'msg' }>
}

function onEvent(ev: ChatEvent): void {
  switch (ev.k) {
    case 'chunk':
      ensureBlock().text += ev.text || ''
      return
    case 'tool_call': {
      discardEmptyBlock()
      chat.items.push({ kind: 'tool', uid: nextUid(), done: false, open: false,
        tool: { name: ev.name || '', zh: ev.zh || '', title: ev.title || '', brief: ev.brief || null,
          arguments: ev.arguments || '', result: '', cancelled: false, wrote: !!ev.wrote } })
      chat.turnTools.push(ev.name || '')
      return
    }
    case 'tool_result': {
      const live = [...chat.items].reverse().find((i) => i.kind === 'tool' && !i.done && i.tool.name === ev.name)
      if (live && live.kind === 'tool') {
        live.tool.result = ev.result || ''
        live.tool.cancelled = !!ev.cancelled
        live.done = true
        return
      }
      // 写操作没有工具条（确认卡把它替下去了）：结果写回那张卡。几项合成一张卡时按卡上的先后一项一项写回，
      // 都有结果了这张卡才算做完（2026-11-05）
      const card = [...chat.items].reverse().find((i) => i.kind === 'card' && i.state === 'running' && !cardSettled(i))
      if (card && card.kind === 'card') {
        const items = card.card.items || []
        if (items.length > 1) {
          let at = items.findIndex((it, i) => !card.results[i] && it.name === ev.name)
          if (at < 0) at = card.results.findIndex((r) => !r)
          if (at >= 0) card.results[at] = ev.result || ''
          if (card.results.every((r) => r)) card.state = 'done'
        } else {
          card.state = 'done'
          card.result = ev.result || ''
        }
      }
      return
    }
    case 'confirm':
      discardEmptyBlock()
      if (ev.card) chat.items.push(cardItem(ev.card))
      chat.busyHint = waitingHint(ev.card)
      return
    case 'navigate':
      if (ev.page) {
        // 对话留在右边（同电脑版 `_go_keep_chat`）：整页明言AI 时也是开右半边、再跳
        chat.panelOpen = true
        go(ev.page, ev.params || {})
      }
      return
    case 'file':
      discardEmptyBlock()
      chat.items.push({ kind: 'product', uid: nextUid(), name: ev.name || '', note: ev.note || '',
        file_id: ev.file_id ?? null, token: ev.token || '', preview: ev.preview || 'download' })
      return
    case 'choices': {
      const options = (ev.options || []).filter((o) => o.trim())
      if (!options.length) return
      discardEmptyBlock()
      chat.items.push({ kind: 'choices', uid: nextUid(), question: ev.question || '', options, retired: false })
      return
    }
    case 'notice':
      chat.items.push({ kind: 'notice', uid: nextUid(), text: ev.text || '', tone: 'warn' })
      return
    case 'done': {
      const block = ensureBlock()
      block.text = ev.text || ''
      block.parts = ev.parts
      block.streaming = false
      clearStream()
      return
    }
    case 'error':
      discardEmptyBlock()
      chat.items.push({ kind: 'notice', uid: nextUid(), text: ev.text || '', tone: 'error' })
      return
  }
}

function follow(jobId: string): void {
  handle?.close()
  handle = followJob<TurnResult>(jobId, {
    event: (kind, data) => { if (kind === 'chat') onEvent(data as unknown as ChatEvent) },
    done: (result) => {
      handle = null
      finishStreaming()
      clearStream()
      chat.busy = false
      chat.busyHint = result?.state === 'confirm' ? waitingHint(result.card) : ''
      if (result?.wrote || result?.todos) {
        chat.sideTick += 1
        void refreshBadges()
      }
      if (result?.prices) chat.pricesTick += 1
      if (result?.sessions || result?.wrote) void loadSessions()
    },
    error: (message, state) => {
      handle = null
      finishStreaming()
      clearStream()
      chat.busy = false
      chat.busyHint = ''
      if (state === 'error' && message) chat.items.push({ kind: 'notice', uid: nextUid(), text: message, tone: 'error' })
    },
  })
}

// ---------------------------------------------------------------- 确认卡

export async function decideCard(item: Extract<ChatItem, { kind: 'card' }>, approved: boolean): Promise<void> {
  const sid = chat.current
  if (sid === null || item.state !== 'waiting') return
  item.state = approved ? 'running' : 'cancelled'
  chat.busyHint = ''
  chat.busy = true
  chat.turnTools = []
  const skip = (item.card.items || []).filter((_it, i) => !item.picks[i]).map((it) => it.call_id)
  try {
    const got = await api<{ job_id: string }>(`chat/sessions/${sid}/confirm`, {
      method: 'POST', body: { approved, pages: builtPages(), skip } })
    follow(got.job_id)
  } catch (err) {
    chat.busy = false
    item.result = errorText(err)
  }
}

export function cardTitle(card: CardJson): string {
  return cardMany(card) ? zh.data.confirmManyTitle(card.items?.length || 0)
    : zh.data.confirmTitle(card.title || card.zh || card.name)
}

/** 多项卡每一项都有结果了（一项的卡看 state） */
function cardSettled(item: Extract<ChatItem, { kind: 'card' }>): boolean {
  return cardMany(item.card) ? item.results.every((r) => r) : item.state === 'done'
}

// ---------------------------------------------------------------- 放进对话的文件

export async function offerFiles(files: File[]): Promise<void> {
  if (!files.length) return
  if (chat.current === null) {
    const why = await newSession({ force: true })
    if (why) return
  }
  let staged: Staged[] = []
  try {
    staged = await uploadFiles(files)
  } catch (err) {
    chat.hint = errorText(err)
    return
  }
  await cardsFor(staged.map((s) => s.token))
}

/** 交进暂存的几份 → 对话里一份一张卡片（让 AI 读 / 解析入库 / 取消，同电脑版 file_drop 那张卡） */
async function cardsFor(tokens: string[]): Promise<void> {
  for (const token of tokens) {
    try {
      const d = await api<{ token: string; name: string; fmt: string; detail: string; can_parse: boolean; pages: number;
        can_check?: boolean }>('chat/describe', { method: 'POST', body: { token } })
      chat.items.push({ kind: 'drop', uid: nextUid(), drop: {
        token: d.token, name: d.name, detail: d.detail, fmt: d.fmt, canParse: d.can_parse, pageTotal: d.pages || 0,
        pages: [], state: 'undecided', result: '', fileId: null, session: chat.current, canCheck: !!d.can_check,
        check: null, catalog: null, checkBusy: false, said: '' } })
    } catch (err) {
      chat.hint = errorText(err)
    }
  }
}

/** 整理页「转出来的文件」拖过来的那几份（2026-11-01）：服务端另挂一份暂存号（整理页那一份照旧在），之后同放进来的本机文件 */
export async function offerProducts(rows: { src: string; name: string }[]): Promise<void> {
  if (!rows.length) return
  if (chat.current === null) {
    const why = await newSession({ force: true })
    if (why) return
  }
  const tokens: string[] = []
  for (const r of rows) {
    try {
      const got = await api<{ token: string; name: string }>('chat/stage-copy', { method: 'POST', body: { src: r.src } })
      tokens.push(got.token)
    } catch (err) {
      chat.hint = errorText(err)
    }
  }
  await cardsFor(tokens)
}

/** 资源页 / 整理页文件右键「发送到 ▸ 明言AI」（2026-12-07 第 9 条，同电脑版 MainWindow.give_files_to_ai）：
 *  右边 AI 栏打开，库里的文件记成这一回放进来的文件；不替人发话 */
export async function giveFilesToChat(rows: { id: number; name: string }[]): Promise<void> {
  if (!rows.length) return
  chat.panelOpen = true
  await enterChat()
  await addLibraryFiles(rows)
}

/** 整理页框里 / 转出来的文件「发送到 ▸ 明言AI」（2026-12-07）：库里的（lib-）按编号记进这个对话，暂存的（staged-）
 *  另挂一份出卡片（同拖过来的「转出来的文件」）；右边 AI 栏打开，不替人发话 */
export async function giveSourcesToChat(rows: { src: string; name: string }[]): Promise<void> {
  if (!rows.length) return
  chat.panelOpen = true
  await enterChat()
  const lib = rows.filter((r) => r.src.startsWith('lib-'))
    .map((r) => ({ id: Number(r.src.slice('lib-'.length)), name: r.name })).filter((r) => Number.isFinite(r.id))
  const staged = rows.filter((r) => r.src.startsWith('staged-'))
  if (lib.length) await addLibraryFiles(lib)
  if (staged.length) await offerProducts(staged)
}

/** 资源页拖过来的库里的文件：本来就登记着，直接记进这个对话 */
export async function addLibraryFiles(rows: { id: number; name: string }[]): Promise<void> {
  if (!rows.length) return
  if (chat.current === null) {
    const why = await newSession({ force: true })
    if (why) return
  }
  try {
    const got = await api<{ files: SessionFile[]; result: string }>(`chat/sessions/${chat.current}/library`, {
      method: 'POST', body: { files: rows } })
    chat.files = got.files
    chat.items.push({ kind: 'notice', uid: nextUid(), text: got.result, tone: 'info' })
  } catch (err) {
    chat.hint = errorText(err)
  }
}

export interface ParseChoice {
  where: 'current' | 'pick' | 'none'
  orderId: number | null
}

export async function decideFile(drop: DropFile, action: 'register' | 'parse' | 'cancel',
  choice: ParseChoice | null = null): Promise<void> {
  if (drop.state !== 'undecided') return
  if (action === 'cancel') {
    drop.state = 'done'
    drop.result = zh.result.fileCancelled
    await dropStaged([{ token: drop.token, name: drop.name, size: 0 }])
    return
  }
  const sid = drop.session
  if (sid === null) return
  drop.state = 'busy'
  chat.importing += 1
  const finish = () => {
    chat.importing = Math.max(0, chat.importing - 1)
    releaseHeld()
  }
  try {
    const got = await api<{ job_id: string }>(`chat/sessions/${sid}/files`, { method: 'POST', body: {
      token: drop.token, action, where: choice?.where || 'none', order_id: choice?.orderId ?? null,
      pages: drop.pages, page_total: drop.pageTotal, check: drop.check } })
    followJob<FileJobResult>(got.job_id, {
      done: (result) => {
        drop.state = 'done'
        drop.result = result.result
        drop.fileId = result.file_id
        if (result.files && sid === chat.current) chat.files = result.files
        if (result.pipeline && sid === chat.current) {
          for (const step of result.pipeline.steps) chat.items.push({ kind: 'notice', uid: nextUid(), text: step, tone: 'info' })
          if (result.pipeline.suggestion === 'open_contract_form') chat.items.push({ kind: 'form', uid: nextUid() })
        }
        if (result.ok) void refreshBadges()
        finish()
      },
      error: (message) => {
        drop.state = 'done'
        drop.result = message
        finish()
      },
    })
  } catch (err) {
    drop.state = 'undecided'
    drop.result = errorText(err)
    finish()
  }
}

function releaseHeld(): void {
  if (chat.importing > 0 || !chat.held) return
  const text = chat.held
  chat.held = ''
  chat.busy = false
  chat.busyHint = ''
  void dispatch(text)
}

// ---------------------------------------------------------------- 常用工具栏：优化转换规则（2026-11-02）

/** 「开始优化」（同电脑版 `ChatActivity.start_rule_optimize`）：电脑上选的那几份先交进暂存；服务端开一个「总结规则」模式的
 *  新对话、记下任务、文件按角色记进去，交回替人发的那一句。这里打开那个对话、发出那一句——电脑上交进来的还在后台登记时
 *  照「等文件传完再发」那一套排着（chat.importing / chat.held）。回空串 = 发出去了（或排着），否则是为什么没开始。 */
export async function startRuleOptimize(v: { human: OptimizeEntry[]; inputs: OptimizeEntry[]; notes: string;
  layouts: string }): Promise<string> {
  chat.panelOpen = true
  if (chat.busy) return refuse(zh.result.busyNotSent)
  if (chat.items.some((i) => i.kind === 'card' && i.state === 'waiting')) return refuse(zh.result.waitingNotSent)
  if (chat.input.trim()) return refuse(zh.result.halfTyped)
  const pack = async (entries: OptimizeEntry[]) => {
    const local = entries.filter((e) => e.file)
    const staged = local.length ? await uploadFiles(local.map((e) => e.file as File)) : []
    return [...entries.filter((e) => e.id !== undefined).map((e) => ({ file_id: e.id, name: e.name })),
      ...staged.map((s) => ({ token: s.token, name: s.name }))]
  }
  let got: { id: number; text: string; files: SessionFile[]; job_id: string | null }
  try {
    const human = await pack(v.human)
    const inputs = await pack(v.inputs)
    got = await api('chat/rule-optimize', { method: 'POST', body: { human, inputs, notes: v.notes, layouts: v.layouts } })
  } catch (err) {
    return refuse(errorText(err))
  }
  chat.optimizeLayouts = v.layouts || 'contract'
  await loadSessions()
  await openSession(got.id, { force: true })
  if (chat.current !== got.id) return chat.hint
  chat.files = got.files
  if (got.job_id) {
    chat.importing += 1
    const sid = got.id
    followJob<{ files: SessionFile[]; result: string }>(got.job_id, {
      done: (result) => {
        if (sid === chat.current) {
          chat.files = result.files
          if (result.result) chat.items.push({ kind: 'notice', uid: nextUid(), text: result.result, tone: 'info' })
        }
        chat.importing = Math.max(0, chat.importing - 1)
        releaseHeld()
      },
      error: (message) => {
        chat.hint = message
        chat.importing = Math.max(0, chat.importing - 1)
        releaseHeld()
      },
    })
  }
  return send(got.text)
}

// ---------------------------------------------------------------- 知识库引导（2026-11-22）

/** 「知识库引导」（知识库页的「引导录入」与常用工具栏那一样，同电脑版 `ChatActivity.start_kb_guide`）：服务端开一个
 *  「知识库引导」模式的新对话、交回替人发的头一句，这里打开那个对话、发出那一句。回空串 = 发出去了，否则是为什么没开始。 */
export async function startKbGuide(): Promise<string> {
  chat.panelOpen = true
  if (chat.busy) return refuse(zh.result.busyNotSent)
  if (chat.items.some((i) => i.kind === 'card' && i.state === 'waiting')) return refuse(zh.result.waitingNotSent)
  if (chat.input.trim()) return refuse(zh.result.halfTyped)
  let got: { id: number; text: string }
  try {
    got = await api('chat/kb-guide', { method: 'POST' })
  } catch (err) {
    return refuse(errorText(err))
  }
  await loadSessions()
  await openSession(got.id, { force: true })
  if (chat.current !== got.id) return chat.hint
  return send(got.text)
}

/** 「创建助手」（2026-12-15；「模式切换」里那一项与常用工具栏那一样，同电脑版 `ChatActivity.start_agent_build`）：服务端开一个
 *  「创建助手」模式的新对话、交回替人发的头一句，这里打开那个对话、发出那一句——明言AI 一次问一件事、带着建。
 *  回空串 = 发出去了，否则是为什么没开始。 */
export async function startAgentBuild(): Promise<string> {
  chat.panelOpen = true
  if (chat.busy) return refuse(zh.result.busyNotSent)
  if (chat.items.some((i) => i.kind === 'card' && i.state === 'waiting')) return refuse(zh.result.waitingNotSent)
  if (chat.input.trim()) return refuse(zh.result.halfTyped)
  let got: { id: number; text: string }
  try {
    got = await api('chat/agent-build', { method: 'POST' })
  } catch (err) {
    return refuse(errorText(err))
  }
  await loadSessions()
  await openSession(got.id, { force: true })
  if (chat.current !== got.id) return chat.hint
  return send(got.text)
}

/** 点了一颗选项：那几个字当他的下一句发出去（对话框里打了一半的字照留，`send(text)` 不碰输入框）。灰掉的不发。 */
export function sendChoice(item: Extract<ChatItem, { kind: 'choices' }>, option: string): Promise<string> {
  if (item.retired) return Promise.resolve('')
  return send(option)
}

/** 「知识库维护」（2026-11-24；知识库页的「AI 维护」与常用工具栏那一样，同电脑版 `ChatActivity.start_kb_maintain`）：
 *  服务端开一个「知识库维护」模式的新对话，这里打开它、光标放进对话框，**不替人发话**。回空串 = 开好了，否则是为什么没开始。 */
export function startKbMaintain(): Promise<string> {
  return startQuietMode('chat/kb-maintain')
}

/** 「价目表维护」（2026-12-06；报价页「价目表」那一段的「AI 维护」与常用工具栏那一样，同电脑版
 *  `ChatActivity.start_price_maintain`）：同上，开的是「价目表维护」模式的新对话，不替人发话。 */
export function startPriceMaintain(): Promise<string> {
  return startQuietMode('chat/price-maintain')
}

/** 开一个不替人发话的模式对话（知识库维护、价目表维护同一份）：服务端建好对话，这里打开它、光标放进对话框。
 *  正在答、有确认卡等着、对话框里有半句话都不开始（同电脑版 `ChatActivity._start_quiet_mode`）。 */
async function startQuietMode(path: string): Promise<string> {
  chat.panelOpen = true
  if (chat.busy) return refuse(zh.result.busyNotSent)
  if (chat.items.some((i) => i.kind === 'card' && i.state === 'waiting')) return refuse(zh.result.waitingNotSent)
  if (chat.input.trim()) return refuse(zh.result.halfTyped)
  let got: { id: number }
  try {
    got = await api(path, { method: 'POST' })
  } catch (err) {
    return refuse(errorText(err))
  }
  await loadSessions()
  await openSession(got.id, { force: true })
  if (chat.current !== got.id) return chat.hint
  focusTick.value += 1
  return ''
}

/** PDF 选页改了：还没「让 AI 读」的只记在卡片上；读过的那一份名单里跟着改，下一句起照新选的读 */
export async function setDropPages(drop: DropFile, pages: number[]): Promise<void> {
  drop.pages = pages
  if (drop.fileId === null || drop.session === null) return
  try {
    const got = await api<{ files: SessionFile[] }>(`chat/sessions/${drop.session}/files/${drop.fileId}/pages`, {
      method: 'PUT', body: { pages, page_total: drop.pageTotal } })
    if (drop.session === chat.current) chat.files = got.files
  } catch (err) {
    chat.hint = errorText(err)
  }
}

// ---------------------------------------------------------------- 文件卡片上的「核对项」（2026-11-05 对齐电脑版 file_drop）

/** 读这一份可以挑的那几样（读过就用读过的）：还没「让 AI 读」的按暂存号读，读过的按文件编号取回再读。
 *  读没成交回 null，那一句写在卡片最下面一行（`drop.said`） */
export async function loadDropCatalog(drop: DropFile): Promise<Catalog | null> {
  if (drop.catalog) return drop.catalog
  if (drop.checkBusy) return null
  drop.checkBusy = true
  drop.said = ''
  const finish = (cat: Catalog | null, said: string) => {
    drop.checkBusy = false
    drop.said = said
    if (cat) drop.catalog = cat
    return cat
  }
  try {
    const got = await api<{ job_id: string | null; catalog?: Catalog | null; said?: string }>('chat/catalog', {
      method: 'POST', body: { token: drop.token, file_id: drop.fileId } })
    if (!got.job_id) return finish(got.catalog ?? null, got.said || '')
    return await new Promise<Catalog | null>((resolve) => {
      followJob<{ catalog: Catalog | null; said: string }>(got.job_id as string, {
        done: (result) => resolve(finish(result?.catalog ?? null, result?.said || '')),
        error: (message) => resolve(finish(null, message)),
      })
    })
  } catch (err) {
    return finish(null, errorText(err))
  }
}

/** 「核对项」勾的改了：还没「让 AI 读」的只记在卡片上（登记那一下一起交）；读过的那一份名单里跟着改，下一句起照新勾的核 */
export async function setDropCheck(drop: DropFile, pick: ItemPick | null): Promise<void> {
  const before = JSON.stringify(drop.check ?? null)
  drop.check = pick && (pick.items.length || pick.aspects.length || pick.columns.length) ? pick : null
  if (JSON.stringify(drop.check ?? null) === before) return
  if (drop.fileId === null || drop.session === null) return
  try {
    const got = await api<{ files: SessionFile[] }>(`chat/sessions/${drop.session}/files/${drop.fileId}/check`, {
      method: 'PUT', body: { check: drop.check ?? {} } })
    if (drop.session === chat.current) chat.files = got.files
  } catch (err) {
    chat.hint = errorText(err)
  }
}

// ---------------------------------------------------------------- 工作模式

export async function switchMode(key: string, passphrase = ''): Promise<void> {
  if (chat.current === null || key === chat.mode) return
  if (chat.busy) {
    refuse(zh.result.busyNoMode)
    return
  }
  try {
    const got = await api<{ mode: string; mode_name: string; result: string }>(`chat/sessions/${chat.current}/mode`, {
      method: 'PUT', body: { mode: key, passphrase } })
    chat.mode = got.mode
    chat.modeName = got.mode_name
    chat.hint = got.result
    await loadSessions()
  } catch (err) {
    chat.hint = errorText(err)
  }
}

export async function saveMode(draft: Record<string, unknown>): Promise<{ ok: boolean; said: string }> {
  try {
    const got = await api<{ ok: boolean; result: string } & ModesPayload>('chat/modes', { method: 'POST', body: draft })
    chat.modes = { modes: got.modes, why: got.why, can_create: got.can_create, can_share: got.can_share,
      can_mine: got.can_mine }
    if (got.ok) {
      chat.hint = got.result
      await loadSessions()
    }
    return { ok: got.ok, said: got.result }
  } catch (err) {
    return { ok: false, said: errorText(err) }
  }
}

export async function deleteMode(key: string): Promise<void> {
  try {
    const got = await api<{ result: string } & ModesPayload>(`chat/modes/${encodeURIComponent(key)}`, { method: 'DELETE' })
    chat.modes = { modes: got.modes, why: got.why, can_create: got.can_create, can_share: got.can_share,
      can_mine: got.can_mine }
    chat.hint = got.result
    await loadSessions()
    const still = chat.modes.modes.some((m) => m.key === chat.mode)
    if (!still) chat.modeName = ''
  } catch (err) {
    chat.hint = errorText(err)
  }
}

// ---------------------------------------------------------------- 别处交过来的一句

/** 「问 AI」：把一句话填进输入框，**不替人按发送**（同电脑版 prefill_input）；正在答或框里已有半句时只把栏打开 */
export function prefill(text: string): void {
  chat.panelOpen = true
  if (chat.busy || chat.input.trim()) return
  chat.input = text
  focusTick.value += 1
}

/** 让输入框拿到焦点（ChatPanel 盯着它） */
export const focusTick = reactive({ value: 0 })

/** 「问 AI」那一句由服务端照电脑版拼（表格右键兜底、核对报告、Excel 页、AI收件箱页签） */
export async function askAi(body: { kind: 'orders' | 'files' | 'final' | 'customers' | 'check' | 'excel' | 'inbox'
    | 'accounts' | 'folders' | 'doc_preview' | 'outsource_folders' | 'table';
  ids?: number[]; rows?: Record<string, unknown>[]; file_id?: number | null; name?: string;
  order_id?: number | null;
  /** kind='table' 时是哪一张表（服务端 routers/chat.py 的 ASK_TABLES：change_log / check_finding / excel_row / export_log /
   *  products / rules / pages / memory / normalize / roles / price_item / price_rule / quote_doc / scan_row）；
   *  rows 只交标识那几格（order_no / glass_no / drawing_no / task_no / rule_id / title / name / text） */
  table?: string }): Promise<void> {
  try {
    const got = await api<{ text: string }>('chat/ask-text', { method: 'POST', body })
    if (got.text) prefill(got.text)
  } catch (err) {
    chat.hint = errorText(err)
    chat.panelOpen = true
  }
}

// ---------------------------------------------------------------- 首页会话框交过来的

/** 首页会话框按了发送（同电脑版 MainWindow.submit_to_ai）：回空串 = 交出去了（首页清框），否则是为什么没交。
 *  带附件时只放进对话、话填进输入框、**不替人按发送**（附件那张卡上有「让 AI 读 / 解析入库」两条路，选哪条是人的事）；
 *  填之前先问对话接不接得住，接不住就一样都不放（话和附件留在首页框里）。库里的文件本来就登记着，记成这一回的文件、话照常发 */
export async function submitFromHome(text: string, files: File[], library: { id: number; name: string }[]): Promise<string> {
  chat.panelOpen = true
  await enterChat()
  const said = text.trim()
  if (files.length) {
    if (said) {
      const why = refusal()
      if (why) return why
    }
    if (library.length) await addLibraryFiles(library)
    await offerFiles(files)
    if (said) prefill(said)
    return ''
  }
  if (library.length) {
    if (said) {
      const why = refusal()
      if (why) return why
    }
    await addLibraryFiles(library)
    if (!said) return ''
  }
  const why = refusal()
  if (why) return why
  return send(said)
}

/** 首页会话框右上角「展开」：去明言AI 页接着写（话与附件带过去，不发；同电脑版 expand_to_ai） */
export async function expandFromHome(text: string, files: File[], library: { id: number; name: string }[]): Promise<string> {
  await enterChat()
  if (text.trim()) {
    const why = refusal()
    if (why) {
      chat.panelOpen = true
      return why
    }
  }
  go('chat')
  if (library.length) await addLibraryFiles(library)
  if (files.length) await offerFiles(files)
  if (text.trim()) {
    chat.input = text
    focusTick.value += 1
  }
  return ''
}
