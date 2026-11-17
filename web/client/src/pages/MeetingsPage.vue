<!-- 侧栏「会话记录」页（2026-10-26 网页版第 1 期），照电脑版 activity/meetings_activity.py：明言大脑服务器上自己录的拜访录音与笔记。
     - 列表：会话记录 · 数目 · 搜索（关键词在这里筛，停手才重摆）· 状态筛选 · 刷新 · 上传录音；「只看某家」那一行带清除键；
       按月份分组，电话子记录缩进挂在现场那场之下；卡片（点开、「···」/ 右键：查看、关联客户…、复制纪要、删除这场录音）；
       加载更多（多要一页、从头整段重取）；有一场在转写就隔 poll.interval_s 秒安静重取一次，盯满 poll.max_minutes 分钟就停；
     - 详情：返回会话记录 · 抬头 · 状态说明条 · 动作行（播放录音、复制纪要、生成复盘、重新生成复盘、删除这场录音、本场信息）·
       页签（复盘 / 纲要与转写 / 补充资料；笔记是笔记 / 补充资料）；勾待办；本场信息里改客户 / 联系人 / 目的 / 性质 / 共享；
     - 上传录音：先在浏览器里拿大小与开头 16 字节问一次，再选「当面谈话 / 电话录音」，整份交给服务端往明言大脑传；传着的时候
       状态条上「正在上传录音……」带「停止」，那一场卡片写「上传中」、几颗键灰着；
     - 团队共享（只给运营管理账号）：只读，卡片点开看总结、复制总结。
     几道闸（录音超时已停的场不放录音、哪些场能生成 / 重新生成复盘、重新生成说不准之后按住几分钟、上传的预检与收拾）全在服务端
     （bll/brain/meeting_flow / meeting_view，电脑版转引的同一份）。参数：{meeting_id, tab?, notice?}、{customer_id, customer_name?}、
     {team: true}、{focus: 'upload'}（浏览器不许程序替人打开选文件的窗，停在「我的」列表上）。
     详情、团队共享、团队共享的一场都是这一页里的一层，记在地址上（返回圆钮先回这一页的上一层，同电脑版 handle_back）。
     录音还在从浏览器交给网页版服务器的那一段，关标签页之前浏览器先问一句；交到之后服务器接着往明言大脑传，回到这一页接着跟。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorText } from '../api'
import { audioProblem, downloadAttachment, downloadPpt, headOf, uploadRecording } from '../brainFiles'
import type {
  ArchiveCard, ArchiveDetail, ArchivePayload, AttachmentRow, InfoRow, JobResult, MeetingCard, MeetingDetail,
  MeetingsMeta, MeetingsPayload, PickRow, TranscriptLine,
} from '../brainTypes'
import ChoiceModal from '../components/brain/ChoiceModal.vue'
import CustomerPick from '../components/brain/CustomerPick.vue'
import MeetingBlocks from '../components/brain/MeetingBlocks.vue'
import VisitCard from '../components/brain/VisitCard.vue'
import ChoiceChips from '../components/ChoiceChips.vue'
import ConfirmBox from '../components/ConfirmBox.vue'
import ContextMenu from '../components/ContextMenu.vue'
import IconButton from '../components/IconButton.vue'
import StateLine from '../components/StateLine.vue'
import { copyText } from '../composables/copy'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { go, goBack, router, trail } from '../router'
import { can, session } from '../session'
import type { MenuEntry } from '../types'

interface StateMsg {
  text: string
  tone: string
  busy?: boolean
  action?: string
  fn?: () => void
}

const route = useRoute()
const meta = ref<MeetingsMeta | null>(null)
const pageTitle = computed(() => session.shell?.pages?.meetings || '')
const names = computed(() => meta.value?.names ?? {})
const said = computed(() => meta.value?.said ?? {})

/** 服务端交来的样子（`{mid}` / `{name}` 是空位）填上这一次的值 */
function fill(tmpl: string, values: Record<string, string>): string {
  return Object.entries(values).reduce((s, [k, v]) => s.split(`{${k}}`).join(v), tmpl || '')
}

const scope = ref<'mine' | 'team'>('mine')
const view = ref<'list' | 'detail' | 'team'>('list')

// ---- 「我的」列表
const payload = ref<MeetingsPayload | null>(null)
const limit = ref(0)
const search = ref('')
const searchNow = ref('')
const status = ref<string | null>('')
const customer = ref<{ id: number; name: string } | null>(null)
const listState = ref<StateMsg>({ text: '', tone: 'info' })
const loading = ref(false)
let listSeq = 0
let searchTimer: number | undefined

// ---- 详情
const detail = ref<MeetingDetail | null>(null)
const tab = ref('')
const detailState = ref<StateMsg>({ text: '', tone: 'info' })
const transcript = ref<TranscriptLine[] | null>(null)
const transcriptState = ref<StateMsg>({ text: '', tone: 'info' })
const attachments = ref<AttachmentRow[] | null>(null)
const attachmentsState = ref<StateMsg>({ text: '', tone: 'info' })
const audioSrc = ref('')
let detailSeq = 0

// ---- 团队共享
const team = ref<ArchivePayload | null>(null)
const teamLimit = ref(0)
const teamState = ref<StateMsg>({ text: '', tone: 'info' })
const teamLoading = ref(false)
let teamSeq = 0
const teamDetail = ref<ArchiveDetail | null>(null)
const teamDetailState = ref<StateMsg>({ text: '', tone: 'info' })
/** 团队共享那一场打开着（取回来之前也算：取的时候就摆在那一页上说「正在取」，同电脑版） */
const teamDetailOpen = ref(false)
let archiveSeq = 0

// ---- 弹窗
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
const confirm = ref<{ title: string; body: string; ok: string; danger: boolean; then: () => void } | null>(null)
const infoOpen = ref(false)
const choice = ref<{ title: string; prompt: string; note: string; options: { value: string | number; label: string }[];
  current: string | number | null; clearText: string; then: (v: string | number | null) => void } | null>(null)
const picking = ref<{ current: number | null; clearText: string; then: (row: PickRow | null) => void } | null>(null)
const uploadKind = ref<{ file: File } | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)

// ---- 正在跑的
const uploadJob = ref<JobHandle | null>(null)
const uploadText = ref('')
/** 录音正在从浏览器交给网页版服务器（这一段关掉标签页就断了） */
const sending = ref(false)
const writeJobs = new Map<number, JobHandle>()
let pollTimer: number | undefined
let pollSince = 0

// ================================================================ 列表

interface Row {
  head?: string
  card?: MeetingCard
  depth: number
  orphan: boolean
}

const shown = computed<MeetingCard[]>(() => {
  const q = searchNow.value.trim()
  const st = status.value || ''
  return (payload.value?.cards ?? []).filter((c) => (!st || c.status === st) && (!q || c.hay.includes(q)))
})

/** 照 present.group_children：子记录挂在现场那场之下；现场那场不在这一批里的按顶层摆、那一行注明挂在哪场之下 */
const rows = computed<Row[]>(() => {
  const cards = shown.value
  const ids = new Set(cards.map((c) => c.id).filter((id): id is number => id !== null))
  const children = new Map<number, MeetingCard[]>()
  for (const c of cards) {
    if (c.parent_id !== null) children.set(c.parent_id, [...(children.get(c.parent_id) ?? []), c])
  }
  const out: Row[] = []
  let month = ''
  for (const c of cards) {
    if (c.parent_id !== null && ids.has(c.parent_id)) continue
    if (c.month !== month) {
      out.push({ head: c.month, depth: 0, orphan: false })
      month = c.month
    }
    out.push({ card: c, depth: 0, orphan: c.parent_id !== null })
    for (const ch of c.id !== null ? children.get(c.id) ?? [] : []) out.push({ card: ch, depth: 1, orphan: false })
  }
  return out
})

const listEmpty = computed(() => {
  if (!payload.value) return ''
  if (!payload.value.cards.length) return payload.value.empty
  return shown.value.length ? '' : said.value.no_match || ''
})

const count = computed(() => (payload.value ? payload.value.total ?? payload.value.loaded : null))

async function loadMeta() {
  if (meta.value) return
  try {
    meta.value = await api<MeetingsMeta>('meetings/meta')
  } catch (err) {
    listState.value = { text: errorText(err), tone: 'error' }
  }
}

/** 上一次（不安静的）整页读取没取回来、那句原因正摆着：再取成了就撤掉它 */
let listFailed = false

async function load(quiet = false) {
  const seq = ++listSeq
  if (!limit.value) limit.value = meta.value?.page_size ?? 30
  if (!quiet) {
    loading.value = true
    // 「正在上传」那一句护着不摘（「停止」只挂在它上面），同电脑版
    if ((!payload.value || listFailed) && !uploadText.value) {
      listState.value = { text: said.value.list_loading || '', tone: 'info', busy: true }
    }
  }
  const c = customer.value
  const qs = `limit=${limit.value}` + (c ? `&customer_id=${c.id}&customer_name=${encodeURIComponent(c.name)}` : '')
  try {
    const p = await api<MeetingsPayload>(`meetings?${qs}`)
    if (seq !== listSeq) return
    payload.value = p
    if ((listFailed || listState.value.busy) && !uploadText.value) listState.value = { text: '', tone: 'info' }
    listFailed = false
    syncUpload(p)
    syncPoll()
  } catch (err) {
    if (seq !== listSeq) return
    if (!quiet) {
      listFailed = true
      listState.value = uploadText.value
        ? { text: uploadText.value + errorText(err), tone: 'error', busy: true, action: names.value.stop,
            fn: () => void stopUpload() }
        : { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => void load() }
    }
    stopPoll()
  } finally {
    if (seq === listSeq) loading.value = false
  }
}

function loadMore() {
  limit.value += meta.value?.page_size ?? 30
  void load()
}

function onSearch() {
  window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => { searchNow.value = search.value }, 250)
}

function clearCustomer() {
  // 筛选也记在地址上：清掉就开一个不带客户的列表（applyRoute 换掉那份、从头取）
  void router.push({ name: 'meetings' })
}

function syncPoll() {
  const busy = (view.value === 'list' && payload.value?.transcribing)
    || (view.value === 'detail' && detail.value?.status === 'transcribing')
  if (!busy) {
    stopPoll()
    return
  }
  const p = meta.value?.poll ?? { interval_s: 8, max_minutes: 30 }
  if (!pollSince) pollSince = Date.now()
  if (Date.now() - pollSince > p.max_minutes * 60_000) {
    stopPoll()
    return
  }
  window.clearTimeout(pollTimer)
  pollTimer = window.setTimeout(() => {
    if (view.value === 'detail' && detail.value) void loadDetail(detail.value.id, true)
    else void load(true)
  }, p.interval_s * 1000)
}

function stopPoll() {
  window.clearTimeout(pollTimer)
  pollTimer = undefined
  pollSince = 0
}

function cardMenu(ev: MouseEvent, card: MeetingCard) {
  if (card.id === null) return
  const mid = card.id
  menu.value = {
    open: true, x: ev.clientX, y: ev.clientY,
    // 岗位用不了「删除记录」（meetings.delete，2026-11-02）的人：那一项不摆
    items: [
      { key: 'view', label: names.value.menu_view || '' },
      { key: 'link', label: names.value.menu_link || '' },
      { key: 'copy', label: names.value.menu_copy || '', disabled: card.status !== 'analyzed' },
      ...(can('meetings.delete')
        ? [{ key: 'd1', label: '', divider: true }, { key: 'delete', label: names.value.menu_delete || '', danger: true }]
        : []),
    ],
    on: (key) => {
      if (key === 'view') showMeeting(mid)
      else if (key === 'link') void pickCustomerFor(mid, null, listState)
      else if (key === 'copy') void copyMinutes(mid, listState)
      else if (key === 'delete') askDelete(mid, listState)
    },
  }
}

// ================================================================ 地址
// 一场的详情、团队共享、团队共享的一场都是这一页里的一层，记在地址上（返回圆钮先回这一页的上一层，同电脑版 handle_back）：
// #/meetings[?customer_id&customer_name]、…&meeting_id=N[&tab][&notice]、?team=true、?team=true&archive_id=N。

function listQuery(): Record<string, string> {
  const c = customer.value
  return c ? { customer_id: String(c.id), customer_name: c.name } : {}
}

function isMineListPath(path: string): boolean {
  return /^\/meetings(\?|$)/.test(path) && !/[?&](meeting_id|team|archive_id)=/.test(path)
}

function isTeamListPath(path: string): boolean {
  return /^\/meetings\?/.test(path) && /[?&]team=true(&|$)/.test(path) && !/[?&](meeting_id|archive_id)=/.test(path)
}

/** 卡片上那颗播放键：打开那一场之后接着放（放得了才放） */
let playAfterOpen: number | null = null

function showMeeting(mid: number, wantTab = '', notice = '', thenPlay = false) {
  const query: Record<string, string> = { ...listQuery(), meeting_id: String(mid) }
  if (wantTab) query.tab = wantTab
  if (notice) query.notice = notice
  playAfterOpen = thenPlay ? mid : null
  void router.push({ name: 'meetings', query })
}

/** 回「我的」列表：上一步就是那个列表就退回去（不在历史里多攒一条），否则开列表 */
function backToList() {
  const prev = trail.value[trail.value.length - 2] || ''
  if (isMineListPath(prev)) goBack()
  else void router.push({ name: 'meetings', query: listQuery() })
}

function showArchive(card: ArchiveCard) {
  if (card.id !== null) void router.push({ name: 'meetings', query: { team: 'true', archive_id: String(card.id) } })
}

function backToTeam() {
  const prev = trail.value[trail.value.length - 2] || ''
  if (isTeamListPath(prev)) goBack()
  else void router.push({ name: 'meetings', query: { team: 'true' } })
}

// ================================================================ 详情

async function openMeeting(mid: number, wantTab = '', notice = '') {
  view.value = 'detail'
  detail.value = null
  transcript.value = null
  attachments.value = null
  audioSrc.value = ''
  tab.value = wantTab
  detailState.value = notice ? { text: notice, tone: 'info' } : { text: '', tone: 'info' }
  await loadDetail(mid, false, wantTab)
  if (playAfterOpen === mid) {
    playAfterOpen = null
    const d = detail.value as MeetingDetail | null     // 上面清空过，读回来之后才有
    if (d && d.id === mid && d.actions.play.show && d.actions.play.enabled) play()
  }
}

/** 详情收起来（不碰地址）：在跑的读取作废、轮询停掉、正在放的录音停掉 */
function stopDetail() {
  if (view.value === 'detail') view.value = scope.value === 'team' ? 'team' : 'list'
  detail.value = null
  audioSrc.value = ''
  detailSeq++
  stopPoll()
}

async function loadDetail(mid: number, quiet = false, wantTab = '') {
  const seq = ++detailSeq
  if (!quiet && !detailState.value.text) {
    detailState.value = { text: fill(said.value.detail_loading || '', { mid: String(mid) }), tone: 'info', busy: true }
  }
  try {
    const d = await api<MeetingDetail>(`meetings/${mid}${wantTab ? `?tab=${encodeURIComponent(wantTab)}` : ''}`)
    if (seq !== detailSeq || view.value !== 'detail') return
    const statusChanged = detail.value && detail.value.status !== d.status
    detail.value = d
    if (!tab.value || !d.tabs.some((t) => t.key === tab.value)) tab.value = d.tab || d.tabs[0]?.key || ''
    if (statusChanged) {
      transcript.value = null
      attachments.value = null
    }
    if (detailState.value.busy && !writeJobs.has(mid)) detailState.value = { text: '', tone: 'info' }
    void loadTab()
    syncPoll()
  } catch (err) {
    if (seq !== detailSeq) return
    detailState.value = { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => {
      detailState.value = { text: '', tone: 'info' }
      void loadDetail(mid)
    } }
    stopPoll()
  }
}

/** 转写 / 补充资料正在取的是哪一场（同一场不重复发；取回来时已经换了一场的不摆） */
let transcriptFor: number | null = null
let attachmentsFor: number | null = null

async function loadTab() {
  const d = detail.value
  if (!d) return
  const blocks = d.content[tab.value] ?? []
  const current = () => detail.value?.id === d.id && view.value === 'detail'
  if (blocks.some((b) => b.type === 'transcript') && transcript.value === null && transcriptFor !== d.id) {
    transcriptFor = d.id
    transcriptState.value = { text: said.value.transcript_loading || '', tone: 'info', busy: true }
    try {
      const got = await api<{ lines: TranscriptLine[]; empty: string }>(`meetings/${d.id}/transcript`)
      if (current()) {
        transcript.value = got.lines
        transcriptState.value = { text: got.empty, tone: 'info' }
      }
    } catch (err) {
      if (current()) {
        transcriptState.value = { text: errorText(err), tone: 'error', action: zh.name.retry,
          fn: () => { transcript.value = null; void loadTab() } }
      }
    } finally {
      if (transcriptFor === d.id) transcriptFor = null
    }
  }
  if (blocks.some((b) => b.type === 'attachments') && attachments.value === null && attachmentsFor !== d.id) {
    attachmentsFor = d.id
    attachmentsState.value = { text: said.value.attachments_loading || '', tone: 'info', busy: true }
    try {
      const got = await api<{ rows: AttachmentRow[]; empty: string }>(`meetings/${d.id}/attachments`)
      if (current()) {
        attachments.value = got.rows
        attachmentsState.value = { text: got.empty, tone: 'info' }
      }
    } catch (err) {
      if (current()) {
        attachmentsState.value = { text: errorText(err), tone: 'error', action: zh.name.retry,
          fn: () => { attachments.value = null; void loadTab() } }
      }
    } finally {
      if (attachmentsFor === d.id) attachmentsFor = null
    }
  }
}

watch(tab, () => void loadTab())

function play() {
  const d = detail.value
  if (!d) return
  audioSrc.value = `api/meetings/${d.id}/audio`
}

async function onAudioError() {
  const d = detail.value
  if (!d) return
  audioSrc.value = ''
  const why = await audioProblem(d.id)
  if (why) detailState.value = { text: why, tone: 'warn' }
}

async function openAttachment(row: AttachmentRow) {
  const d = detail.value
  if (!d || row.id === null) return
  detailState.value = { text: said.value.attachment_busy || '', tone: 'info', busy: true }
  try {
    await downloadAttachment(d.id, row.id, row.name)
    detailState.value = { text: '', tone: 'info' }
  } catch (err) {
    detailState.value = { text: errorText(err), tone: 'warn' }
  }
}

async function copyMinutes(mid: number, panel = detailState) {
  panel.value = { text: said.value.minutes_busy || '', tone: 'info', busy: true }
  try {
    const got = await api<{ text: string; said: string; ok: boolean }>(`meetings/${mid}/minutes`)
    if (got.ok) await copyText(got.text, '')
    panel.value = { text: got.said, tone: got.ok ? 'info' : 'warn' }
  } catch (err) {
    panel.value = { text: errorText(err), tone: 'error' }
  }
}

// 手机 v0.30：对客纪要（服务端确定性拼、只带客户能确认的）与汇报 PPT（没生成过先生成）
async function copyClientMinutes(mid: number) {
  detailState.value = { text: said.value.client_minutes_busy || '', tone: 'info', busy: true }
  try {
    const got = await api<{ text: string; said: string; ok: boolean }>(`meetings/${mid}/client_minutes`)
    if (got.ok) await copyText(got.text, '')
    detailState.value = { text: got.said, tone: got.ok ? 'info' : 'warn' }
  } catch (err) {
    detailState.value = { text: errorText(err), tone: 'error' }
  }
}

async function openPpt(mid: number) {
  detailState.value = { text: said.value.ppt_busy || '', tone: 'info', busy: true }
  try {
    await downloadPpt(mid)
    detailState.value = { text: '', tone: 'info' }
  } catch (err) {
    detailState.value = { text: errorText(err), tone: 'warn' }
  }
}

async function tickTodo(cardId: number, done: boolean) {
  const d = detail.value
  if (!d) return
  try {
    await api(`meetings/${d.id}/cards/${cardId}`, { method: 'PUT', body: { resolved: done } })
  } catch (err) {
    detailState.value = { text: errorText(err), tone: 'error' }
  }
  void loadDetail(d.id, true)
}

// ---- 写：生成 / 重新生成复盘（后台任务）、删除、本场信息

function followWrite(mid: number, jobId: string, busy: string, panel = detailState) {
  panel.value = { text: busy, tone: 'info', busy: true }
  const handle = followJob<JobResult>(jobId, {
    done: (r) => {
      writeJobs.delete(mid)
      panel.value = { text: r?.text || '', tone: r?.tone || 'info' }
      if (detail.value?.id === mid) void loadDetail(mid, true)
      void load(true)
    },
    error: (message) => {
      writeJobs.delete(mid)
      panel.value = { text: message, tone: 'error' }
      if (detail.value?.id === mid) void loadDetail(mid, true)
    },
  })
  writeJobs.set(mid, handle)
}

async function finish() {
  const d = detail.value
  if (!d) return
  try {
    const chk = await api<{ ok: boolean; text: string; confirm: boolean }>(`meetings/${d.id}/finish_check`)
    if (!chk.ok) {
      detailState.value = { text: chk.text, tone: 'warn' }
      return
    }
    const send = async () => {
      const r = await api<{ job_id: string }>(`meetings/${d.id}/finish`, { method: 'POST' })
      followWrite(d.id, r.job_id, said.value.finish_busy || '')
    }
    if (chk.confirm) {
      const [title, body, ok] = meta.value?.confirms.finish ?? ['', '', '']
      confirm.value = { title, body, ok, danger: false, then: () => void send().catch(fail) }
    } else {
      await send()
    }
  } catch (err) {
    fail(err)
  }
}

function fail(err: unknown) {
  detailState.value = { text: errorText(err), tone: 'error' }
}

async function rerun() {
  const d = detail.value
  if (!d) return
  try {
    const chk = await api<{ ok: boolean; text: string }>(`meetings/${d.id}/rerun_check`)
    if (!chk.ok) {
      detailState.value = { text: chk.text, tone: 'warn' }
      return
    }
    const [title, body, ok] = meta.value?.confirms.rerun ?? ['', '', '']
    confirm.value = {
      title, body, ok, danger: false,
      then: async () => {
        try {
          const r = await api<{ job_id: string; text: string }>(`meetings/${d.id}/rerun`, { method: 'POST' })
          if (!r.job_id) {
            detailState.value = { text: r.text, tone: 'warn' }
            return
          }
          followWrite(d.id, r.job_id, said.value.rerun_busy || '')
          void loadDetail(d.id, true)
        } catch (err) {
          fail(err)
        }
      },
    }
  } catch (err) {
    fail(err)
  }
}

function askDelete(mid: number, panel = detailState) {
  const [title, body, ok] = meta.value?.confirms.delete ?? ['', '', '']
  confirm.value = {
    title, body, ok, danger: true,
    then: async () => {
      panel.value = { text: said.value.deleting || '', tone: 'info', busy: true }
      try {
        const r = await api<{ text: string }>(`meetings/${mid}/delete`, { method: 'POST' })
        if (view.value === 'detail' && detail.value?.id === mid) backToList()
        listState.value = { text: r.text, tone: 'info' }
        void load(true)
      } catch (err) {
        panel.value = { text: errorText(err), tone: 'error' }
      }
    },
  }
}

async function patchInfo(mid: number, field: string, value: unknown, shown: string | null, panel = detailState) {
  panel.value = { text: meta.value?.patch_busy?.[field] || '', tone: 'info', busy: true }
  try {
    const r = await api<{ text: string; detail: MeetingDetail }>(`meetings/${mid}/info`, {
      method: 'POST', body: { field, value, shown },
    })
    if (detail.value?.id === mid) detail.value = { ...r.detail, tab: tab.value }
    panel.value = { text: r.text, tone: 'info' }
    void load(true)
  } catch (err) {
    panel.value = { text: errorText(err), tone: 'error' }
  }
}

function pickCustomerFor(mid: number, current: number | null, panel = detailState) {
  picking.value = {
    current, clearText: current !== null ? names.value.clear_customer || '' : '',
    then: (row) => void patchInfo(mid, 'customer', row ? row.id : null, row ? row.name : null, panel),
  }
}

async function runInfo(row: InfoRow) {
  const d = detail.value
  infoOpen.value = false
  if (!d || row.blocked) return
  const mid = d.id
  if (row.action === 'customer') {
    pickCustomerFor(mid, d.customer_id)
  } else if (row.action === 'contact') {
    detailState.value = { text: said.value.contacts_busy || '', tone: 'info', busy: true }
    try {
      const got = await api<{ options: { value: number; label: string; shown: string }[]; current: number | null;
        note: string; said: string }>(`meetings/${mid}/contacts`)
      if (!got.options.length) {
        detailState.value = { text: got.said, tone: 'warn' }
        return
      }
      detailState.value = { text: '', tone: 'info' }
      const shownOf = new Map(got.options.map((o) => [o.value, o.shown]))
      choice.value = {
        title: names.value.contact_title || '', prompt: names.value.contact_prompt || '', note: got.note,
        options: got.options, current: got.current, clearText: got.current !== null ? names.value.clear_contact || '' : '',
        then: (v) => void patchInfo(mid, 'contact', v, v === null ? null : shownOf.get(v as number) ?? null),
      }
    } catch (err) {
      fail(err)
    }
  } else if (row.action === 'purpose') {
    choice.value = {
      title: names.value.purpose_title || '', prompt: names.value.purpose_prompt || '', note: '',
      options: (meta.value?.purposes ?? []).map((p) => ({ value: p, label: p })), current: d.purpose || null,
      clearText: d.purpose ? names.value.clear_purpose || '' : '',
      then: (v) => void patchInfo(mid, 'purpose', v, null),
    }
  } else if (row.action === 'kind') {
    choice.value = {
      title: names.value.kind_title || '', prompt: names.value.kind_prompt || '', note: '',
      options: meta.value?.kinds ?? [], current: d.kind_code || null,
      clearText: d.kind_code ? names.value.kind_clear || '' : '',
      then: (v) => void patchInfo(mid, 'kind', v, null),
    }
  } else if (row.action === 'share') {
    const busy = d.share_state === 'shared' ? said.value.unsharing : said.value.sharing
    detailState.value = { text: busy || '', tone: 'info', busy: true }
    try {
      const r = await api<{ text: string; tone: string; detail: MeetingDetail | null }>(`meetings/${mid}/share`,
        { method: 'POST' })
      if (r.detail) detail.value = { ...r.detail, tab: tab.value }
      detailState.value = { text: r.text, tone: r.tone }
    } catch (err) {
      fail(err)
    }
  }
}

function buildCustomer(name: string) {
  const d = detail.value
  if (d) go('customers', { focus: 'new', name, link_meeting_id: d.id })
}

// ================================================================ 上传录音

function chooseFile() {
  if (uploadJob.value) {
    listState.value = { text: uploadText.value || said.value.upload_busy || '', tone: 'info', busy: true,
      action: names.value.stop, fn: () => void stopUpload() }
    return
  }
  fileInput.value?.click()
}

async function onFile(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const pre = await api<{ ok: boolean; text: string }>('meetings/upload/precheck', {
      method: 'POST', body: { size: file.size, head: await headOf(file) },
    })
    if (!pre.ok) {
      listState.value = { text: pre.text, tone: 'warn' }
      return
    }
    uploadKind.value = { file }
  } catch (err) {
    listState.value = { text: errorText(err), tone: 'error' }
  }
}

async function startUpload(kind: string | number | null) {
  const pending = uploadKind.value
  uploadKind.value = null
  if (!pending) return
  if (kind === null) {
    listState.value = { text: said.value.upload_no_kind || '', tone: 'warn' }
    return
  }
  // 上传的是自己的记录：先回「我的」列表，筛着的先不筛（新传的那一场没挂客户、筛着就看不见它）
  uploadText.value = said.value.upload_receiving || ''
  if (!isMineListPath(route.fullPath) || customer.value) void router.push({ name: 'meetings' })
  status.value = ''
  search.value = ''
  searchNow.value = ''
  listState.value = { text: uploadText.value, tone: 'info', busy: true }
  sending.value = true
  try {
    const r = await uploadRecording<{ job_id: string; text: string }>(pending.file, String(kind))
    followUpload(r.job_id)
    void load(true)
  } catch (err) {
    uploadText.value = ''
    listState.value = { text: errorText(err), tone: 'warn' }
  } finally {
    sending.value = false
  }
}

function cancelKind() {
  uploadKind.value = null
  listState.value = { text: said.value.upload_no_kind || '', tone: 'warn' }
}

function followUpload(jobId: string) {
  let result: JobResult | null = null
  uploadText.value = said.value.upload_busy || ''
  const showBusy = () => {
    listState.value = { text: uploadText.value, tone: 'info', busy: true, action: names.value.stop,
      fn: () => void stopUpload() }
  }
  showBusy()
  const finishUp = (r: JobResult | null, fallback: string) => {
    uploadJob.value = null
    uploadText.value = ''
    listState.value = { text: r?.text || fallback, tone: r?.tone || 'warn' }
    void load(true).then(() => {
      if (r?.ok && r.mid && view.value === 'list' && scope.value === 'mine') showMeeting(r.mid, '', r.text)
    })
  }
  uploadJob.value = followJob<JobResult>(jobId, {
    progress: (d) => {
      if (typeof d.text === 'string' && d.text) {
        uploadText.value = d.text
        if (view.value === 'list') showBusy()
      }
    },
    event: (kind, d) => {
      if (kind === 'notice' && d.kind === 'created') void load(true)
      if (kind === 'notice' && d.kind === 'result') result = d as unknown as JobResult
      if (kind === 'stopping') {
        uploadText.value = said.value.upload_stopping || ''
        listState.value = { text: uploadText.value, tone: 'info', busy: true }
      }
    },
    done: (r) => finishUp(r ?? result, ''),
    error: (message) => finishUp(result, message),
  })
}

async function stopUpload() {
  try {
    const r = await api<{ text: string }>('meetings/upload/stop', { method: 'POST' })
    if (r.text) {
      uploadText.value = r.text
      listState.value = { text: r.text, tone: 'info', busy: true }
    }
  } catch (err) {
    listState.value = { text: errorText(err), tone: 'error' }
  }
}

function syncUpload(p: MeetingsPayload) {
  // 页面重开了、可那一段还在传：接着跟它（任务号由服务端记着）
  if (p.upload && p.upload.job_id && !uploadJob.value) followUpload(p.upload.job_id)
}

// ================================================================ 团队共享

function setScope(s: 'mine' | 'team') {
  void router.push({ name: 'meetings', query: s === 'team' ? { team: 'true' } : listQuery() })
}

async function loadTeam(more = false) {
  if (!teamLimit.value || !more) teamLimit.value = teamLimit.value || meta.value?.page_size || 30
  if (more) teamLimit.value += meta.value?.page_size || 30
  const seq = ++teamSeq
  teamLoading.value = true
  teamState.value = { text: said.value.team_loading || '', tone: 'info', busy: true }
  try {
    const got = await api<ArchivePayload>(`archive?limit=${teamLimit.value}`)
    if (seq !== teamSeq) return
    team.value = got
    teamState.value = { text: got.cards.length ? '' : got.empty, tone: 'info' }
  } catch (err) {
    if (seq !== teamSeq) return
    teamState.value = { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => void loadTeam() }
  } finally {
    if (seq === teamSeq) teamLoading.value = false
  }
}

const teamShown = computed<ArchiveCard[]>(() => {
  const q = searchNow.value.trim()
  return (team.value?.cards ?? []).filter((c) => !q || c.hay.includes(q))
})

async function openArchive(mid: number) {
  const seq = ++archiveSeq
  view.value = 'team'
  teamDetail.value = null
  teamDetailOpen.value = true
  teamDetailState.value = { text: fill(said.value.team_detail_loading || '', { mid: String(mid) }), tone: 'info',
    busy: true }
  try {
    const got = await api<ArchiveDetail>(`archive/${mid}`)
    if (seq !== archiveSeq || !teamDetailOpen.value) return
    teamDetail.value = got
    teamDetailState.value = { text: '', tone: 'info' }
  } catch (err) {
    if (seq !== archiveSeq || !teamDetailOpen.value) return
    teamDetailState.value = { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => void openArchive(mid) }
  }
}

/** 「重新取这一场共享记录」（2026-11-05，同电脑版 `_on_team_detail_refresh`）：已经摆着的那一份留着（安静地重取），
 *  还没摆上的照进门那样转圈；没取回来照实说、给「重试」 */
async function refreshArchive() {
  const mid = Number(route.query.archive_id)
  if (!Number.isInteger(mid) || mid <= 0) return
  if (!teamDetail.value) {
    void openArchive(mid)
    return
  }
  const seq = ++archiveSeq
  teamDetailState.value = { text: '', tone: 'info' }
  try {
    const got = await api<ArchiveDetail>(`archive/${mid}`)
    if (seq !== archiveSeq || !teamDetailOpen.value) return
    teamDetail.value = got
  } catch (err) {
    if (seq !== archiveSeq || !teamDetailOpen.value) return
    teamDetailState.value = { text: errorText(err), tone: 'error', action: zh.name.retry, fn: () => void refreshArchive() }
  }
}

function closeArchive() {
  archiveSeq++
  teamDetailOpen.value = false
  teamDetail.value = null
}

async function copySummary() {
  const d = teamDetail.value
  if (!d) return
  if (!d.can_copy) {
    teamDetailState.value = { text: said.value.team_copy_empty || '', tone: 'warn' }
    return
  }
  await copyText(d.summary, '')
  teamDetailState.value = { text: said.value.team_copied || '', tone: 'info' }
}

// ================================================================ 进页

async function applyRoute() {
  await loadMeta()
  const q = route.query
  const mid = Number(q.meeting_id)
  const aid = Number(q.archive_id)
  const cid = Number(q.customer_id)
  const notice = typeof q.notice === 'string' ? q.notice : ''
  const wantTab = typeof q.tab === 'string' ? q.tab : ''
  if (q.team === 'true' && q.meeting_id === undefined) {
    stopDetail()
    if (!meta.value?.admin) {
      // 不是运营管理账号：一个请求都不发、照实说为什么，停在「我的」（同电脑版）
      closeArchive()
      scope.value = 'mine'
      view.value = 'list'
      listState.value = { text: said.value.team_not_admin || '', tone: 'warn' }
      await load(!!payload.value)
      return
    }
    scope.value = 'team'
    view.value = 'team'
    const fresh = !team.value
    if (Number.isInteger(aid) && aid > 0) {
      if (fresh) void loadTeam()
      if (!(teamDetailOpen.value && teamDetail.value?.id === aid)) await openArchive(aid)
      return
    }
    closeArchive()
    if (fresh) await loadTeam()
    return
  }
  closeArchive()
  scope.value = 'mine'
  const want = Number.isInteger(cid) && cid > 0
    ? { id: cid, name: typeof q.customer_name === 'string' ? q.customer_name : '' } : null
  if ((want?.id ?? null) !== (customer.value?.id ?? null)) {
    // 换了「只看某家」（或清掉了）：手上那一份是别的范围，整个换掉、从头取
    customer.value = want
    limit.value = 0
    payload.value = null
    listFailed = false
  }
  if (Number.isInteger(mid) && mid > 0) {
    if (!payload.value) void load(true)
    if (view.value === 'detail' && detail.value?.id === mid) {
      if (wantTab) tab.value = wantTab
      return
    }
    await openMeeting(mid, wantTab, notice)
    return
  }
  stopDetail()
  view.value = 'list'
  if (notice) listState.value = { text: notice, tone: 'info' }
  await load(!!payload.value)
}

function beforeUnload(ev: BeforeUnloadEvent) {
  // 录音还在从浏览器交给网页版服务器的那一段：关掉标签页就断了（交到之后服务器接着传，关了不碍事）
  if (sending.value) {
    ev.preventDefault()
    ev.returnValue = ''
  }
}

watch(() => route.fullPath, () => { if (route.name === 'meetings') void applyRoute() })
onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload)
  void applyRoute()
})
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', beforeUnload)
  stopPoll()
  window.clearTimeout(searchTimer)
  uploadJob.value?.close()
  for (const h of writeJobs.values()) h.close()
  listSeq++
  detailSeq++
})
</script>

<template>
  <div class="meetings">
    <input ref="fileInput" type="file" class="hidden-file" accept="audio/*,.amr,.m4a,.wma" @change="onFile" />

    <template v-if="view !== 'detail' && !(view === 'team' && teamDetailOpen)">
      <header class="head">
        <h1 class="title">{{ pageTitle }}</h1>
        <span v-if="scope === 'mine' && count !== null" class="count" data-kind="data">{{ count }}</span>
        <a-radio-group v-if="meta?.admin" :value="scope" size="small" @change="(e: any) => setScope(e.target.value)">
          <a-radio-button value="mine">{{ names.scope_mine }}</a-radio-button>
          <a-radio-button value="team">{{ names.scope_team }}</a-radio-button>
        </a-radio-group>
        <a-input v-model:value="search" class="search" allow-clear :placeholder="zh.ph.search" :aria-label="zh.name.search"
                 @input="onSearch" @press-enter="searchNow = search" />
        <IconButton icon="refresh" :name="zh.name.refresh" @click="scope === 'team' ? loadTeam() : load()" />
        <IconButton v-if="scope === 'mine' && can('meetings.upload')" icon="upload" :name="names.upload || ''" data-tour="upload"
                    @click="chooseFile" />
      </header>
      <template v-if="scope === 'mine'">
        <ChoiceChips v-model:value="status" :options="meta?.filters ?? []" :clearable="false" />
        <div v-if="customer && payload?.filter_note" class="filter">
          <span data-kind="data">{{ payload.filter_note }}</span>
          <IconButton icon="close" :name="zh.name.filterClear" :size="14" @click="clearCustomer" />
        </div>
        <StateLine :text="listState.text || listEmpty" :tone="listState.text ? listState.tone : 'info'"
                   :busy="listState.busy" :action="listState.action" @action="listState.fn?.()" />
        <div class="body" data-tour="list">
          <template v-for="(r, i) in rows" :key="i">
            <div v-if="r.head" class="month" data-kind="data">{{ r.head }}</div>
            <VisitCard v-else-if="r.card" :card="r.card" :depth="r.depth" :orphan="r.orphan" :names="names"
                       @open="(t) => r.card && r.card.id !== null && showMeeting(r.card.id, t)"
                       @menu="(ev) => r.card && cardMenu(ev, r.card)"
                       @play="() => r.card && r.card.id !== null && showMeeting(r.card.id, '', '', true)" />
          </template>
          <div v-if="payload?.has_more" class="more">
            <a-button :disabled="loading" @click="loadMore">{{ loading ? said.more_busy : payload.more_text }}</a-button>
          </div>
        </div>
      </template>
      <template v-else>
        <StateLine :text="teamState.text || (team && team.cards.length && !teamShown.length ? said.team_no_match || '' : '')"
                   :tone="teamState.tone" :busy="teamState.busy" :action="teamState.action" @action="teamState.fn?.()" />
        <div class="body">
          <div v-for="c in teamShown" :key="String(c.id)" class="archive-card panel" tabindex="0"
               @click="showArchive(c)" @keydown.enter="showArchive(c)">
            <div class="a-title" data-kind="data">{{ c.title }}</div>
            <div class="a-sub" data-kind="data">{{ c.sub }}</div>
            <div v-if="c.topics.length" class="a-topics">
              <span v-for="(t, i) in c.topics" :key="i" class="topic" data-kind="data">{{ t }}</span>
            </div>
            <div class="a-bottom">
              <span v-if="c.customer" class="tag" data-kind="data">{{ c.customer }}</span>
              <span class="gap" />
              <span class="when" data-kind="data">{{ c.when }}</span>
              <span class="open" data-kind="data">{{ c.open }}</span>
            </div>
          </div>
          <div v-if="team?.has_more" class="more">
            <a-button :disabled="teamLoading" @click="loadTeam(true)">
              {{ teamLoading ? said.more_busy : team.more_text }}</a-button>
          </div>
        </div>
      </template>
    </template>

    <template v-else-if="view === 'team' && teamDetailOpen">
      <header class="head">
        <a-button @click="backToTeam">{{ names.back_team }}</a-button>
        <span class="gap" />
        <IconButton icon="refresh" :name="zh.name.refetchTeamMeeting" @click="refreshArchive" />
        <IconButton icon="copy" :name="names.copy_summary || ''" :disabled="!teamDetail?.can_copy" @click="copySummary" />
      </header>
      <StateLine :text="teamDetailState.text" :tone="teamDetailState.tone" :busy="teamDetailState.busy"
                 :action="teamDetailState.action" @action="teamDetailState.fn?.()" />
      <div v-if="teamDetail" class="body detail">
        <h2 class="d-title" data-kind="data">{{ teamDetail.title }}</h2>
        <div class="d-sub" data-kind="data">{{ teamDetail.sub }}</div>
        <div v-if="teamDetail.topics.length" class="a-topics">
          <span v-for="(t, i) in teamDetail.topics" :key="i" class="topic" data-kind="data">{{ t }}</span>
        </div>
        <pre class="summary panel" data-kind="data">{{ teamDetail.summary }}</pre>
      </div>
    </template>

    <template v-else>
      <header class="head">
        <a-button @click="backToList">{{ names.back }}</a-button>
        <span class="gap" />
        <IconButton icon="refresh" :name="zh.name.refetchMeeting" @click="detail && loadDetail(detail.id)" />
      </header>
      <StateLine :text="detailState.text" :tone="detailState.tone" :busy="detailState.busy" :action="detailState.action"
                 @action="detailState.fn?.()" />
      <div v-if="detail" class="body detail">
        <div class="d-top">
          <h2 class="d-title" data-kind="data">{{ detail.title }}</h2>
          <span class="chip" :class="detail.chip.tone" data-kind="data">{{ detail.chip.text }}</span>
        </div>
        <div v-if="detail.sub" class="d-sub" data-kind="data">{{ detail.sub }}</div>
        <div v-if="detail.topics.length" class="a-topics">
          <span v-for="(t, i) in detail.topics" :key="i" class="topic" data-kind="data">{{ t }}</span>
        </div>
        <div v-if="detail.lead" class="d-line" :class="detail.lead_tone">
          <span data-kind="data">{{ detail.lead }}</span>
          <a-button v-if="detail.parent_id !== null" size="small" type="link"
                    @click="showMeeting(detail.parent_id as number)">{{ names.back_parent }}</a-button>
        </div>
        <div v-if="detail.unlinked" class="d-line warn">
          <span data-kind="data">{{ detail.unlinked_text }}</span>
          <a-button size="small" type="link" :disabled="detail.uploading"
                    @click="pickCustomerFor(detail.id, null)">{{ names.link_customer }}</a-button>
        </div>
        <div class="d-line">
          <span data-kind="data">{{ detail.summary }}</span>
          <a-button size="small" type="link" :disabled="!detail.actions.info.enabled"
                    @click="infoOpen = true">{{ names.info }}</a-button>
        </div>
        <div v-if="detail.build" class="d-bar">
          <span data-kind="data">{{ detail.build.text }}</span>
          <a-button size="small" @click="buildCustomer(detail.build.name)">{{ names.build_customer }}</a-button>
        </div>
        <div v-for="(n, i) in detail.notes" :key="i" class="d-bar" :class="n.tone">
          <span data-kind="data">{{ n.text }}</span>
          <span v-if="n.raw" class="muted" data-kind="data">{{ n.raw }}</span>
        </div>

        <div class="actions">
          <IconButton v-if="detail.actions.play.show" icon="play" :name="names.play || ''"
                      :disabled="!detail.actions.play.enabled" @click="play" />
          <IconButton icon="copy" :name="names.copy || ''" :disabled="!detail.actions.copy.enabled"
                      @click="copyMinutes(detail.id)" />
          <a-button v-if="detail.actions.client_minutes?.show" :disabled="!detail.actions.client_minutes.enabled"
                    @click="copyClientMinutes(detail.id)">{{ names.client_minutes }}</a-button>
          <a-button v-if="detail.actions.ppt?.show" :disabled="!detail.actions.ppt.enabled"
                    @click="openPpt(detail.id)">{{ names.ppt }}</a-button>
          <a-button v-if="detail.actions.finish.show" :disabled="!detail.actions.finish.enabled" @click="finish">
            {{ names.finish }}</a-button>
          <a-button v-if="detail.actions.rerun.show && can('meetings.rerun')" :disabled="!detail.actions.rerun.enabled" @click="rerun">
            {{ names.rerun }}</a-button>
          <span class="gap" />
          <a-button v-if="can('meetings.delete')" danger :disabled="!detail.actions.delete.enabled" @click="askDelete(detail.id)">
            {{ names.delete }}</a-button>
        </div>
        <audio v-if="audioSrc" class="player" :src="audioSrc" controls autoplay @error="onAudioError" />

        <a-tabs v-if="detail.tabs.length" v-model:active-key="tab">
          <a-tab-pane v-for="t in detail.tabs" :key="t.key" :tab="t.name" />
        </a-tabs>
        <MeetingBlocks v-if="tab" :blocks="detail.content[tab] ?? []" @todo="tickTodo">
          <template #transcript>
            <StateLine :text="transcriptState.text" :tone="transcriptState.tone" :busy="transcriptState.busy"
                       :action="transcriptState.action" @action="transcriptState.fn?.()" />
            <template v-for="(l, i) in transcript ?? []" :key="i">
              <div v-if="l.kind === 'break'" class="d-bar warn">
                <span data-kind="data">{{ l.text }}</span>
                <a-button v-if="l.child_id" size="small" type="link"
                          @click="showMeeting(l.child_id as number)">{{ names.child_call }}</a-button>
              </div>
              <div v-else class="t-line">
                <div v-if="l.head" class="muted" data-kind="data">{{ l.head }}</div>
                <div class="t-text" data-kind="data">{{ l.text }}</div>
              </div>
            </template>
          </template>
          <template #attachments>
            <StateLine :text="attachmentsState.text" :tone="attachmentsState.tone" :busy="attachmentsState.busy"
                       :action="attachmentsState.action" @action="attachmentsState.fn?.()" />
            <div v-for="(a, i) in attachments ?? []" :key="i" class="att panel">
              <div class="att-text">
                <div class="att-name" data-kind="data">{{ a.name }}</div>
                <div class="muted" data-kind="data">{{ a.meta }}</div>
                <div v-if="a.note" data-kind="data">{{ a.note }}</div>
              </div>
              <a-button size="small" :disabled="a.id === null" @click="openAttachment(a)">{{ names.open_attachment }}</a-button>
            </div>
          </template>
        </MeetingBlocks>
      </div>
    </template>

    <a-modal :open="infoOpen && !!detail" :title="names.info_title" :width="460" centered :footer="null"
             @cancel="infoOpen = false">
      <div v-if="detail" class="info">
        <template v-for="row in detail.info" :key="row.action">
          <span class="info-label">{{ row.label }}</span>
          <span class="info-value" :class="{ muted: row.blocked }" data-kind="data">{{ row.value }}</span>
          <a-button size="small" type="link" :disabled="row.blocked" @click="runInfo(row)">{{ row.button }}</a-button>
        </template>
      </div>
      <div class="info-keys">
        <a-button v-if="can('meetings.delete')" danger @click="infoOpen = false; detail && askDelete(detail.id)">{{ names.delete }}</a-button>
        <span class="gap" />
        <a-button @click="infoOpen = false">{{ zh.name.close }}</a-button>
      </div>
    </a-modal>

    <ChoiceModal :open="!!choice" :title="choice?.title || ''" :prompt="choice?.prompt" :note="choice?.note"
                 :options="choice?.options ?? []" :current="choice?.current ?? null" :clear-text="choice?.clearText"
                 @pick="(v) => { const c = choice; choice = null; c?.then(v) }" @cancel="choice = null" />
    <CustomerPick :open="!!picking" :title="names.customer_title || ''" :loading="said.pick_loading || ''"
                  :clear-text="picking?.clearText" :current="picking?.current ?? null"
                  @pick="(r) => { const p = picking; picking = null; p?.then(r) }" @cancel="picking = null" />
    <ChoiceModal :open="!!uploadKind" :title="names.upload_kind_title || ''" :prompt="names.upload_kind_prompt"
                 :note="uploadKind ? fill(said.upload_kind_note || '', { name: uploadKind.file.name }) : ''" :options="meta?.upload_kinds ?? []" :current="null"
                 @pick="startUpload" @cancel="cancelKind" />
    <ConfirmBox :open="!!confirm" :title="confirm?.title || ''" :body="confirm?.body || ''" :ok="confirm?.ok || ''"
                :danger="confirm?.danger" @ok="() => { const c = confirm; confirm = null; c?.then() }"
                @cancel="confirm = null" />
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
  </div>
</template>

<style scoped>
.meetings {
  height: 100%;
  box-sizing: border-box;
  padding: 16px 24px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.hidden-file {
  display: none;
}

.head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
}

.count {
  min-width: 22px;
  padding: 0 7px;
  border-radius: 11px;
  background: var(--accent-soft);
  color: var(--accent-primary);
  text-align: center;
}

.search {
  width: 220px;
  margin-left: auto;
}

.gap {
  flex: 1;
}

.filter {
  display: flex;
  align-items: center;
  gap: 4px;
  color: var(--text-secondary);
}

.body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.month {
  color: var(--text-secondary);
  font-weight: 600;
  padding-top: 6px;
}

.more {
  display: flex;
  justify-content: center;
  padding: 8px 0;
}

.detail {
  max-width: 1040px;
  width: 100%;
  align-self: center;
  gap: 10px;
}

.d-top {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.d-title {
  margin: 0;
  flex: 1;
  font-size: 1.25rem;
  font-weight: 700;
}

.d-sub,
.muted,
.when {
  color: var(--text-hint);
  font-size: 0.875rem;
}

.d-line {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--text-secondary);
}

.d-line.warn {
  color: var(--state-warn);
}

.d-bar {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 12px;
  border-radius: var(--radius-card);
  background: var(--bg-panel);
  border-left: 3px solid var(--state-info);
}

.d-bar.warn {
  border-left-color: var(--state-warn);
}

.actions {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 0;
}

.player {
  width: 100%;
}

.chip {
  flex: none;
  font-size: 0.75rem;
  padding: 1px 8px;
  border-radius: var(--radius-pill);
  background: var(--bg-chip);
  color: var(--text-secondary);
}

.chip.accent {
  background: var(--accent-soft);
  color: var(--accent-primary);
}

.chip.warn {
  color: var(--state-warn);
}

.chip.error {
  color: var(--state-error);
}

.a-topics {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.topic,
.tag {
  font-size: 0.75rem;
  padding: 1px 8px;
  border-radius: var(--radius-chip);
  background: var(--bg-chip);
  color: var(--text-secondary);
}

.topic {
  background: var(--accent-soft);
  color: var(--accent-primary);
}

.archive-card {
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  cursor: pointer;
  border: 1px solid var(--border-card);
}

.archive-card:hover {
  border-color: var(--accent-primary);
}

.a-title {
  font-weight: 700;
}

.a-sub {
  color: var(--text-hint);
}

.a-bottom {
  display: flex;
  align-items: center;
  gap: 8px;
}

.open {
  color: var(--accent-primary);
  font-size: 0.875rem;
}

.summary {
  padding: 14px 16px;
  white-space: pre-wrap;
  font: inherit;
  user-select: text;
}

.t-line {
  padding: 2px 0;
}

.t-text {
  white-space: pre-wrap;
  user-select: text;
}

.att {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
}

.att-text {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.att-name {
  font-weight: 600;
}

.info {
  display: grid;
  grid-template-columns: max-content 1fr max-content;
  gap: 10px 14px;
  align-items: center;
}

.info-label {
  color: var(--text-secondary);
}

.info-keys {
  display: flex;
  margin-top: 16px;
  gap: 8px;
}
</style>
