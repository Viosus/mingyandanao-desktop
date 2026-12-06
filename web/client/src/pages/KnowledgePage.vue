<!-- 知识库（2026-10-26 网页版第 1 期），照电脑版 activity/dict_activity.py：页头「知识库」+ 四段（名册服务端交，电脑版
     activity/nav_map.KNOWLEDGE_SEGMENTS 同一份）：
     - 归一词典：类型 + 变体写法 + 标准名 +「添加」、刷新；「自动整理」「确认选中」「删除选中」（确认要「审核确认」、删要「维护 AI 规则」，
       灰着不说为什么；没有「维护 AI 规则」的人添加的是待确认的提议，那一句服务端照电脑版说）；
     - AI 规矩 / 公司知识 / 行业通识：搜索、状态、用在哪（规矩那边多一个归属）筛子；列表照电脑版面板（bll/knowledge/listing.py）；
       第 7 期起能维护（电脑版 activity/knowledge_pages_panel.py 同一份判据，在 bll/knowledge/maintain.py）：新增、从文件导入、
       确认 / 驳回 / 关掉 / 删除选中、导出给别人、放进 / 放回行业通识；点一行（没按 Ctrl / Shift）开编辑小窗（components/knowledge/
       PageEditor.vue）；「AI 规矩」多一列「冲突」，有待确认的、看的人有「审核确认」、这一批没体检过就起一件体检任务；
       「公司知识」「行业通识」收拖进来的文件（先问一句「确认导入」，后台读全文、写要点）；地址 ?feature= 筛好、?select= 选中那一条；
     - 用户记忆：只摆自己的；选中一条在下面改、「保存」「删除选中」「刷新」。
     四张表都有右键（2026-11-05，同电脑版 install_row_menu）：复制「X」、复制整行、全选、问 AI；规矩 / 知识 / 记忆多「从列表中删除」
     （先问一句）；公司知识与行业通识再加挪段与「退回随程序发的」「连随程序发的一起关」（判据在 bll/knowledge/maintain）。
     地址 ?focus=normalize|skills|pages|memory 直接落到那一段（同电脑版 apply_params 的 focus）。
     2026-11-08「公司知识」「行业通识」多文件夹、标签与原件（电脑版 activity/knowledge_classify_pane.py，判据在 bll/knowledge/classify.py /
     originals.py / sorting.py；用户 2026-11-07「也需要一个用文件夹和 tag 分类的知识管理格式」）：
     - 左右分栏：左边「新建文件夹」（图标键）、「整理分类」与文件夹树（components/knowledge/FolderTree.vue），右边标签下拉（「全部标签」+
       「钢化（6）」…，右键「改名」「从所有页去掉」）与那张表（多一列「标签」）。**点树上一格、换标签在浏览器里筛**（行里带着文件夹与
       标签、树带着上一层是谁），数随标签重数；选中按编号留着，被筛掉的不再选中；
     - 拖进来、粘进来、从文件导入落在树上选中的那个文件夹（全部 / 未分类 = 不指定，落未分类）；把文件直接拖到树上某一格 = 导进那一格；
       把表里的几行拖到树上某一格 = 放进那个文件夹；
     - 树右键（全部 / 未分类：新建文件夹、整理分类；文件夹：新建子文件夹、改名、删除文件夹——先问一句）；行右键多「放进文件夹」
       「加标签…」「去掉标签」「整理分类」，有原件的那一行多「打开所属文件」「下载」；
     - 地址 ?folder= 停到那个文件夹（明言AI 带进来的；认不出说一句）、?keyword= 填好搜索；换段与 AI 带参数进来先把树与标签复位；
     - 两张表没建：树只有「全部」，标签下拉、「标签」那一列不摆，点「新建文件夹」「整理分类」照实说那一句（服务端交的 classify.said）。
     没权限的灰着、不说为什么（铁律 12）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorText } from '../api'
import { askAi, startKbGuide, startKbMaintain } from '../chat/chatState'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import FilePreview from '../components/FilePreview.vue'
import IconButton from '../components/IconButton.vue'
import FolderTree from '../components/knowledge/FolderTree.vue'
import { putRefs } from '../components/knowledge/kbRefs'
import PageEditor from '../components/knowledge/PageEditor.vue'
import SortDialog from '../components/knowledge/SortDialog.vue'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { askConfirm, askForm, askText } from '../dialogs'
import { downloadFile } from '../files'
import { postAndWait } from '../inbox/run'
import { useSelection } from '../composables/selection'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { can, session } from '../session'
import type {
  KbClassifyMenu, KbNode, KbSortResult, KbSuggestion, KnowledgeRow, MemoryPayload, MenuEntry, NormalizePayload,
  PagesPayload, PreviewTarget,
} from '../types'
import { filesIn, pickFiles, uploadFiles } from '../uploads'
import { libraryFilesIn } from '../libraryClipboard'
import { isBuilt } from './registry'

/** 服务端这一页签多交的几样（2026-11-05 右键）：每一行是不是随包那一页的改法、右键那几项特有的名字 */
type PageRow = KnowledgeRow
type PagesMenuNames = { back_to_shipped: string; hide_with_shipped: string; section: string;
  internal_on?: string; internal_off?: string }

const route = useRoute()
const segments = computed(() => session.shell?.knowledge_segments ?? [])
// 页头最右边「引导录入」（2026-11-22，同电脑版 knowledge_header）：在明言AI 里开一个「知识库引导」对话，一类一类问该放什么；
// 名字由服务端给，用不了的人是空串、不摆
const guideName = computed(() => session.shell?.kb_guide ?? '')
/** 「AI 维护」（2026-11-24）：右半边明言AI 开一个「知识库维护」对话 */
const maintainName = computed(() => session.shell?.kb_maintain ?? '')
const current = ref('normalize')
const result = ref('')
const bad = ref(false)

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

// ---- 归一词典 ----

const norm = ref<NormalizePayload | null>(null)
const nType = ref('')
const nScope = ref('')
const nVariant = ref('')
const nStandard = ref('')
const tidying = ref(false)
let tidyJob: JobHandle | null = null
const normSel = useSelection<number>(() => (norm.value?.rows ?? []).map((r) => r.id))

function applyNorm(p: NormalizePayload) {
  norm.value = p
  if (!nType.value && p.types.length) nType.value = p.types[0]
  normSel.keep()
  say(p.result || p.note)
}

async function normCall(path: string, opts: Parameters<typeof api>[1] = {}) {
  try {
    const p = await api<NormalizePayload>(path, opts)
    applyNorm(p)
    return p
  } catch (err) {
    say(errorText(err), true)
    return null
  }
}

async function addNorm() {
  const p = await normCall('knowledge/normalize', {
    method: 'POST',
    body: { dict_type: nType.value, variant: nVariant.value, standard: nStandard.value, scope: nScope.value },
  })
  if (p?.ok) {
    nVariant.value = ''
    nStandard.value = ''
  }
}

function idsBody() {
  return { ids: [...normSel.selected.value] }
}

async function tidy() {
  try {
    const got = await api<{ job: string; result: string }>('knowledge/normalize/tidy', { method: 'POST' })
    if (!got.job) {
      say(got.result)
      return
    }
    tidying.value = true
    tidyJob = followJob<{ result: string }>(got.job, {
      done: async (res) => {
        tidying.value = false
        await normCall('knowledge/normalize')
        if (res?.result) say(res.result)
      },
      error: async (message) => {
        tidying.value = false
        await normCall('knowledge/normalize')
        say(message, true)
      },
    })
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- AI 规矩 / 公司知识（只看） ----

const pages = ref<PagesPayload | null>(null)
const pKeyword = ref('')
const pStatus = ref('')
const pFeature = ref('')
const pOwner = ref('')

// ---- 文件夹与标签（2026-11-08，公司知识 / 行业通识；电脑版 knowledge_classify_pane 同一份口径） ----

const ALL = 'all'
const NONE = 'none'
/** 树上选中的那一格（all / none / 文件夹编号的字串）与标签下拉选中的那一个（空 = 全部标签） */
const node = ref(ALL)
const tagSel = ref('')
/** 地址带进来的文件夹（明言AI 跳过来的）：列完一次再停过去 */
const wantFolder = ref('')
const sectionTab = computed(() => current.value === 'pages' || current.value === 'industry')
const cls = computed(() => pages.value?.classify ?? { ok: false, can_edit: false, can_sort: false, said: '' })
const classified = computed(() => sectionTab.value && cls.value.ok)
const cmenu = computed<KbClassifyMenu>(() => pages.value?.classify_menu ?? {
  to_folder: '', add_tag: '', remove_tag: '', new_folder: '', new_sub: '', rename: '', delete_folder: '', tag_drop: '',
  sort: '', none: '', all: '',
})
const treeNodes = computed<KbNode[]>(() => pages.value?.tree ?? [])
const nodeByKey = computed(() => new Map(treeNodes.value.map((n) => [n.key, n])))

/** 同电脑版 `classify.fold`：全角半角、大小写不分（标签按它认同一个） */
function fold(text: string): string {
  return String(text || '').normalize('NFKC').toLowerCase().trim()
}

function hasTag(r: KnowledgeRow, tag: string): boolean {
  const want = fold(tag)
  return !!want && (r.tags ?? []).some((t) => fold(t) === want)
}

/** 一行落在树上哪一格：文件夹不在这一棵树上的算「未分类」（服务端已经这样交，这里再兜一次） */
function rowNode(r: KnowledgeRow): string {
  const f = Number(r.folder_id ?? 0)
  return f > 0 && nodeByKey.value.has(String(f)) ? String(f) : NONE
}

/** 一格连同它下面的子文件夹（按 parent 链认） */
function subtree(key: string): Set<string> {
  const out = new Set<string>([key])
  let grew = true
  while (grew) {
    grew = false
    for (const n of treeNodes.value) {
      if (n.parent && out.has(n.parent) && !out.has(n.key)) {
        out.add(n.key)
        grew = true
      }
    }
  }
  return out
}

function inNode(rows: KnowledgeRow[], key: string): KnowledgeRow[] {
  if (key === ALL) return rows
  if (key === NONE) return rows.filter((r) => rowNode(r) === NONE)
  const under = subtree(key)
  return rows.filter((r) => under.has(rowNode(r)))
}

/** 表上摆的那几行：两张表在时按树上那一格（含子文件夹）与标签筛 */
const shownRows = computed<KnowledgeRow[]>(() => {
  const rows = pages.value?.rows ?? []
  if (!classified.value) return rows
  const kept = inNode(rows, node.value)
  return tagSel.value ? kept.filter((r) => hasTag(r, tagSel.value)) : kept
})

/** 树上那几格的数：按眼前的标签重数（除文件夹外都筛过的那一份；文件夹的数含子文件夹，同 `classify.nodes`） */
const treeShown = computed<KbNode[]>(() => {
  const nodes = treeNodes.value
  if (!classified.value) return nodes
  const rows = (pages.value?.rows ?? []).filter((r) => !tagSel.value || hasTag(r, tagSel.value))
  const direct = new Map<string, number>()
  let none = 0
  for (const r of rows) {
    const k = rowNode(r)
    if (k === NONE) none += 1
    else direct.set(k, (direct.get(k) ?? 0) + 1)
  }
  const totals = new Map<string, number>()
  for (const [k, n] of direct) {
    let cur = k
    const seen = new Set<string>()
    while (cur && nodeByKey.value.has(cur) && !seen.has(cur)) {
      seen.add(cur)
      totals.set(cur, (totals.get(cur) ?? 0) + n)
      cur = nodeByKey.value.get(cur)?.parent ?? ''
    }
  }
  return nodes.map((n) => ({ ...n, count: n.key === ALL ? rows.length : n.key === NONE ? none : (totals.get(n.key) ?? 0) }))
})

/** 标签下拉：「全部标签」+「钢化（6）」…（只数树上那一格里的行；多的在前、同样多按名字）；选中的那个一页都没有时照样留着 */
const tagChoices = computed(() => {
  const counts = new Map<string, { tag: string; n: number }>()
  for (const r of inNode(pages.value?.rows ?? [], node.value)) {
    for (const t of r.tags ?? []) {
      const k = fold(t)
      if (!k) continue
      const hit = counts.get(k)
      if (hit) hit.n += 1
      else counts.set(k, { tag: t, n: 1 })
    }
  }
  const list = [...counts.values()].sort((a, b) => b.n - a.n || a.tag.localeCompare(b.tag, 'zh-CN', { numeric: true }))
  if (tagSel.value && !list.some((e) => fold(e.tag) === fold(tagSel.value))) list.push({ tag: tagSel.value, n: 0 })
  return [{ value: '', label: zh.name.allTags }, ...list.map((e) => ({ value: e.tag, label: zh.data.groupCount(e.tag, e.n) }))]
})

/** 这一页签他看得见的那几页上已有的标签（加标签、整理分类的候选） */
const vocabulary = computed(() => (pages.value?.tags ?? []).map((t) => t.tag))

/** 树上那一格的路径（「工艺 / 钢化」「未分类」；全部是空串） */
function nodePath(key: string): string {
  if (key === ALL) return ''
  const n = nodeByKey.value.get(key)
  return n ? (n.path || n.name) : ''
}

/** 在浏览器里筛空了时那一句（服务端照 `listing.empty_fact` 交的样子，填上文件夹与标签） */
const emptyText = computed(() => {
  if (!classified.value || shownRows.value.length || !(pages.value?.rows ?? []).length) return ''
  const shapes = pages.value?.empty_shapes ?? {}
  const folder = nodePath(node.value)
  const fill = (s: string | undefined) => String(s ?? '').replace('{folder}', folder).replace('{tag}', tagSel.value)
  if (folder && tagSel.value) return fill(shapes.both)
  if (folder) return fill(shapes.folder)
  if (tagSel.value) return fill(shapes.tag)
  return ''
})

/** 树上选中的那一格是不是一个文件夹：是就回它的编号（导入、新的一页落在那里）；全部 / 未分类回 null */
function nodeFolder(key = node.value): number | null {
  if (key === ALL || key === NONE) return null
  const n = Number(key)
  return Number.isInteger(n) && n > 0 ? n : null
}

/** 「工艺/钢化」「未分类」「全部」→ 树上那一格（按名字比：全角半角、大小写、空白都不分，同 `classify.name_key`）；认不出 null */
function nodeForPath(text: string): string | null {
  const t = String(text || '').trim()
  if (!t || t === ALL || fold(t) === fold(cmenu.value.all)) return ALL
  if (t === NONE || fold(t) === fold(cmenu.value.none)) return NONE
  const key = (s: string) => s.split(/[/／\\]/).map((x) => fold(x).replace(/\s+/g, '')).filter((x) => x).join('/')
  const want = key(t)
  const hit = treeNodes.value.find((n) => n.key !== ALL && n.key !== NONE && key(n.path || n.name) === want)
  return hit ? hit.key : null
}

const pageSel = useSelection<string>(() => shownRows.value.map((r) => r.id))
// 换了树上那一格 / 标签：选中按编号留着，被筛掉的不再选中（不许按行号留——确认 / 关掉 / 删除会打在没选的页上）
watch(() => shownRows.value.map((r) => r.id).join('\n'), () => pageSel.keep())

async function loadPages(quiet = false) {
  const mine = ++pagesSeq
  const q = new URLSearchParams({ tab: current.value })
  if (pKeyword.value.trim()) q.set('keyword', pKeyword.value.trim())
  if (pStatus.value) q.set('status', pStatus.value)
  if (pFeature.value) q.set('feature', pFeature.value)
  if (pOwner.value) q.set('owner_filter', pOwner.value)
  try {
    const got = await api<PagesPayload>(`knowledge/pages?${q.toString()}`)
    if (mine !== pagesSeq) return
    pages.value = got
    // 选中的那一格刷新之后照留（文件夹没了退回全部）
    if (!nodeByKey.value.has(node.value)) node.value = ALL
    let folderSaid = ''
    if (wantFolder.value) {
      const want = wantFolder.value
      wantFolder.value = ''
      const key = got.classify?.ok ? nodeForPath(want) : null
      if (key !== null) node.value = key
      else if (got.classify?.ok) folderSaid = zh.result.noSuchFolder(want)
      // 两张分类表读不出（没建 / 没权限 / 库没开成）：照那一句说，同电脑版——说「没有这个文件夹」是假话
      else folderSaid = got.classify?.said || ''
    }
    pageSel.keep()
    if (wantSelect.value) {
      const row = got.rows.find((r) => String(r.db_id ?? '') === wantSelect.value || r.id === wantSelect.value)
      wantSelect.value = ''
      if (row) {
        // 要的那一页被树上那一格 / 标签筛掉了：先把两样退回全部（同电脑版 select_page）
        if (!shownRows.value.some((r) => r.id === row.id)) {
          node.value = ALL
          tagSel.value = ''
        }
        pageSel.selected.value = [row.id]
        openEditor(row)
      }
    }
    if (!quiet) say([got.note, got.conflict_note, folderSaid].filter((s) => s).join(' '))
    if (got.audit && !auditing.value) void runAudit()
  } catch (err) {
    if (mine === pagesSeq) say(errorText(err), true)
  }
}

// ---- 维护（第 7 期） ----

let pagesSeq = 0
const wantSelect = ref('')
const auditing = ref(false)
const editor = ref<{ open: boolean; row: KnowledgeRow | null }>({ open: false, row: null })
const rulesTab = computed(() => current.value === 'skills')
const caps = computed(() => pages.value?.caps ?? { review: false, edit: false })
const selectedRows = computed(() => shownRows.value.filter((r) => pageSel.selected.value.includes(r.id)))
const canSection = computed(() => current.value !== 'skills' && selectedRows.value.some((r) => r.reference || r.industry))

function openEditor(row: KnowledgeRow | null) {
  editor.value = { open: true, row }
}

function onPagePick(key: string, ev: MouseEvent) {
  pageSel.click(key, ev)
  if (!ev.ctrlKey && !ev.metaKey && !ev.shiftKey) {
    const row = pages.value?.rows.find((r) => r.id === key) ?? null
    if (row) openEditor(row)
  }
}

async function onEditorDone(said: string) {
  await loadPages()
  say(said)
}

async function runAudit() {
  auditing.value = true
  try {
    await postAndWait('knowledge/audit', {})
    await loadPages(true)     // 体检完只换「冲突」那一列，结果行上人刚做的那一下的结果别冲掉
  } catch {
    // 体检没成：列表照旧（不说 AI 怎么干的活，2026-10-15）
  } finally {
    auditing.value = false
  }
}

async function maintainCall(path: string, extra: Record<string, unknown> = {}) {
  const ids = [...pageSel.selected.value]
  const body = { tab: current.value, ids, ...extra }
  try {
    let got = await api<{ result?: string; ok?: boolean; ask?: string; title?: string; ok_text?: string }>(
      `knowledge/${path}`, { method: 'POST', body })
    if (got.ask) {
      const yes = await askConfirm({ title: got.title || '', body: got.ask, ok: got.ok_text || zh.name.ok, danger: true })
      if (!yes) return
      got = await api(`knowledge/${path}`, { method: 'POST', body: { ...body, confirm: true } })
    }
    if (editor.value.row && ids.includes(editor.value.row.id)) editor.value = { open: false, row: null }
    await loadPages()
    say(got.result || '', got.ok === false)
  } catch (err) {
    say(errorText(err), true)
  }
}

/** 「从文件导入」（2026-11-08 起是后台任务：PDF / Word 要读全文、登记原件）：落在树上选中的那个文件夹 */
async function importFiles() {
  const files = await pickFiles({ multiple: true })
  if (!files.length) return
  try {
    const staged = await uploadFiles(files)
    const got = await postAndWait<{ result: string }>('knowledge/import', {
      tab: current.value, tokens: staged.map((s) => s.token), owner: '',
      folder_id: sectionTab.value ? nodeFolder() : null,
    }, (p) => { if (typeof p.said === 'string') say(p.said) })
    await loadPages(true)
    say(got.result)
  } catch (err) {
    say(errorText(err), true)
  }
}

async function exportRows() {
  try {
    const got = await api<{ text?: string; name?: string; result: string; ok: boolean }>('knowledge/export',
      { method: 'POST', body: { tab: current.value, ids: [...pageSel.selected.value] } })
    if (got.ok && got.text) {
      const url = URL.createObjectURL(new Blob([got.text], { type: 'text/markdown;charset=utf-8' }))
      const a = document.createElement('a')
      a.href = url
      a.download = got.name || 'export.md'
      a.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    }
    say(got.result, !got.ok)
  } catch (err) {
    say(errorText(err), true)
  }
}

// 拖文件进「公司知识」「行业通识」（2026-10-13）：先问一句「确认导入」，后台逐份读全文、写要点
const LIBRARY_MIME = 'application/x-brain-files'
const dropping = ref(false)
const takesFiles = computed(() => current.value === 'pages' || current.value === 'industry')

function onDragOver(ev: DragEvent) {
  if (!takesFiles.value) return
  const types = Array.from(ev.dataTransfer?.types ?? [])
  if (!types.includes('Files') && !types.includes(LIBRARY_MIME)) return
  ev.preventDefault()
  dropping.value = true
}

async function onDrop(ev: DragEvent) {
  dropping.value = false
  if (!takesFiles.value) return
  ev.preventDefault()
  const data = ev.dataTransfer
  let library: { id: number; name: string }[] = []
  try {
    library = JSON.parse(data?.getData(LIBRARY_MIME) || '[]')
  } catch {
    library = []
  }
  const { files } = filesIn(data)
  await importDropped(library, files)
}

/** 粘贴（「公司知识」「行业通识」两段，同电脑版 dict_activity.paste_files）：剪贴板上的文件、资源页复制来的库里的文件
 *  同拖进来；光标在输入框里时交给输入框（粘的是字） */
function onPaste(ev: ClipboardEvent) {
  if (!takesFiles.value) return
  const t = ev.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  const library = libraryFilesIn(ev.clipboardData)
  const { files } = filesIn(ev.clipboardData, { paste: true })
  if (!library.length && !files.length) return
  ev.preventDefault()
  void importDropped(library, files)
}
window.addEventListener('paste', onPaste)
onBeforeUnmount(() => window.removeEventListener('paste', onPaste))

/** 拖进来 / 粘进来的那几份（先问一句「确认导入」）：落在 `folderId` 那个文件夹——缺省是树上选中的那一格，拖到树上某一格
 *  就是那一格（全部 / 未分类 = 不指定，落未分类） */
async function importDropped(library: { id: number; name: string }[], files: File[],
  folderId: number | null = nodeFolder()) {
  if (!files.length && !library.length) return
  try {
    const ask = await api<{ title: string; body: string; ok_text: string }>('knowledge/drop/ask', {
      method: 'POST',
      body: { tab: current.value, files: library, tokens: files.map((f) => ({ name: f.name })), folder_id: folderId },
    })
    if (!await askConfirm({ title: ask.title, body: ask.body, ok: ask.ok_text })) return
    const staged = files.length ? await uploadFiles(files) : []
    const got = await postAndWait<{ result: string }>('knowledge/drop', {
      tab: current.value, files: library, tokens: staged.map((s) => ({ token: s.token, name: s.name })),
      folder_id: folderId,
    }, (p) => { if (typeof p.said === 'string') say(p.said) })
    await loadPages(true)
    say(got.result)
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- 文件夹、标签、原件与整理分类那几样动作（2026-11-08） ----

/** 两张表不在时人点了分类动作：照实说那一句（服务端交的，刷新时不说） */
function sayMissing(): boolean {
  if (classified.value) return false
  say(cls.value.said)
  return true
}

/** POST 一下 `knowledge/<path>`（带上页签）：回问句就先问，答了「是」带 confirm 再交；做完安静地重列一次、说那一句 */
async function classifyCall(path: string, body: Record<string, unknown>, danger = true): Promise<boolean> {
  const sent = { tab: current.value, ...body }
  try {
    let got = await api<{ result?: string; ok?: boolean; ask?: string; title?: string; ok_text?: string }>(
      `knowledge/${path}`, { method: 'POST', body: sent })
    if (got.ask) {
      const yes = await askConfirm({ title: got.title || '', body: got.ask, ok: got.ok_text || zh.name.ok, danger })
      if (!yes) return false
      got = await api(`knowledge/${path}`, { method: 'POST', body: { ...sent, confirm: true } })
    }
    await loadPages(true)
    say(got.result || '', got.ok === false)
    return got.ok !== false
  } catch (err) {
    say(errorText(err), true)
    return false
  }
}

/** 「新建文件夹」（`parentId` 0 = 最上一层）/「新建子文件夹」 */
async function newFolder(parentId: number) {
  if (sayMissing()) return
  const name = await askText({ title: parentId ? cmenu.value.new_sub : cmenu.value.new_folder, label: zh.name.folderName,
    ok: zh.name.ok })
  if (name === null) return               // 点了取消；空着照样交，服务端说「文件夹名是空的。」（2026-11-26，同电脑版）
  await classifyCall('folders', { name, parent_id: parentId })
}

async function renameFolder(key: string) {
  if (sayMissing()) return
  const n = nodeByKey.value.get(key)
  const id = nodeFolder(key)
  if (!n || id === null) return
  const name = await askText({ title: cmenu.value.rename, label: zh.name.folderName, value: n.name, ok: zh.name.ok })
  if (name === null) return               // 空着、没改照样交：服务端说「文件夹名是空的。」「名字没有变。」
  await classifyCall('folders/rename', { id, name })
}

async function deleteFolder(key: string) {
  if (sayMissing()) return
  const id = nodeFolder(key)
  if (id === null) return
  await classifyCall('folders/delete', { id })
}

/** 放进文件夹（0 = 放回未分类）、加 / 去标签：只改分类，页本身一个字不动 */
async function labelsCall(ids: string[], body: Record<string, unknown>) {
  if (sayMissing()) return
  if (!ids.length) return
  await classifyCall('labels', { ids, ...body })
}

async function addTag(ids: string[]) {
  if (sayMissing()) return
  const title = cmenu.value.add_tag.replace(/[….]+$/u, '')
  const got = await askForm({ title, fields: [{ key: 'tag', label: zh.name.tags, options: vocabulary.value, required: true }],
    values: { tag: '' }, ok: zh.name.ok })
  if (!got) return                         // 点了取消；什么都没写照样交，服务端说「标签名是空的。」
  await labelsCall(ids, { add: [String(got.tag || '')] })
}

/** 标签下拉右键「改名」：这一页签里他看得见、改得动的页上的这个标签都改；下拉正筛着它就接着筛改过名的那一个 */
async function renameTag(tag: string) {
  if (sayMissing() || !tag) return
  const name = await askText({ title: cmenu.value.rename, label: zh.name.tagName, value: tag, ok: zh.name.ok })
  if (name === null) return               // 空着照样交：服务端说「新的标签名是空的。」
  const filtering = fold(tagSel.value) === fold(tag)
  const ok = await classifyCall('tags/rename', { tag, new: name })
  if (ok && filtering) tagSel.value = name.trim().replace(/^[#＃]+/u, '').trim()
}

/** 标签下拉右键「从所有页去掉」：先问一句 */
async function dropTag(tag: string) {
  if (sayMissing() || !tag) return
  const filtering = fold(tagSel.value) === fold(tag)
  const ok = await classifyCall('tags/remove', { tag })
  if (ok && filtering) tagSel.value = ''
}

// 整理分类：后台问模型要建议，回来摆审核窗；人勾了「应用选中」才放（服务端整份重新核一遍）
const sorting = ref(false)
const sortDlg = ref<{ open: boolean; tab: string; items: KbSuggestion[]; folders: { key: string; label: string }[];
  said: string; busy: boolean }>({ open: false, tab: '', items: [], folders: [], said: '', busy: false })

/** 「整理分类」那颗键 / 树上与行上的右键：范围 = 给的那几页；没给 = 这一页签「未分类」里的全部 */
async function startSort(ids: string[]) {
  if (sayMissing() || sorting.value) return
  const tab = current.value
  sorting.value = true
  say(zh.result.sorting)
  try {
    const got = await postAndWait<KbSortResult>('knowledge/sort/suggest', { tab, ids })
    // 等的这段时间换到了别的段：那一棵树的建议不摆在这一段上（审核窗与它那几句都不出来）
    if (current.value !== tab) return
    if (!got.ok || !got.items?.length) {
      say(got.result || '', got.ok === false)
      return
    }
    sortDlg.value = { open: true, tab, items: got.items, folders: got.folders ?? [], said: '', busy: false }
    say(got.result || '')
  } catch (err) {
    if (current.value === tab) say(errorText(err), true)
  } finally {
    sorting.value = false
  }
}

async function applySort(choices: { id: string; folder: number | string; tags: string[] }[]) {
  sortDlg.value.busy = true
  try {
    const got = await api<{ result: string; ok: boolean }>('knowledge/sort/apply',
      { method: 'POST', body: { tab: sortDlg.value.tab, items: choices } })
    if (got.ok) {
      sortDlg.value.open = false
      await loadPages(true)
      say(got.result)
    } else {
      sortDlg.value.said = got.result
    }
  } catch (err) {
    sortDlg.value.said = errorText(err)
  } finally {
    sortDlg.value.busy = false
  }
}

/** 「整理分类」能不能点：给了几页时——能动文件夹结构的，或这几页他都改得动（自己的个人页）；没给时照服务端那一格 */
function sortAllowed(rows: KnowledgeRow[]): boolean {
  if (!rows.length) return cls.value.can_sort
  return cls.value.can_edit || rows.every((r) => r.labelable)
}

// 树上的事件
function onTreeMenu(ev: MouseEvent, key: string) {
  const folder = nodeFolder(key) !== null
  const edit = cls.value.can_edit
  const items: MenuEntry[] = folder
    ? [{ key: 'new-sub', label: cmenu.value.new_sub, disabled: !edit },
      { key: 'rename', label: cmenu.value.rename, disabled: !edit },
      { key: 'delete-folder', label: cmenu.value.delete_folder, disabled: !edit, danger: true }]
    : [{ key: 'new-folder', label: cmenu.value.new_folder, disabled: !edit },
      { key: 'sort', label: cmenu.value.sort, disabled: !cls.value.can_sort || sorting.value }]
  showMenu(ev, items, (k) => {
    if (k === 'new-sub') void newFolder(nodeFolder(key) ?? 0)
    else if (k === 'rename') void renameFolder(key)
    else if (k === 'delete-folder') void deleteFolder(key)
    else if (k === 'new-folder') void newFolder(0)
    else if (k === 'sort') void startSort([])
  })
}

/** 表里的几行拖到了树上某一格：放进那个文件夹（「未分类」= 放回未分类） */
function onTreeRows(key: string, refs: string[]) {
  const id = key === NONE ? 0 : nodeFolder(key)
  if (id === null) return
  void labelsCall(refs, { folder_id: id })
}

/** 文件拖到了树上某一格：导进那一格（先问「确认导入」） */
function onTreeFiles(key: string, files: File[], library: { id: number; name: string }[]) {
  void importDropped(library, files, nodeFolder(key))
}

/** 表里的行拖出去：选中的那几页（拖的是没选中的那一行就只拖它） */
function onRowDrag(ev: DragEvent, id: number | string) {
  const key = String(id)
  const ids = pageSel.selected.value.includes(key) ? [...pageSel.selected.value] : [key]
  if (!putRefs(ev.dataTransfer, current.value, ids)) ev.preventDefault()
}

/** 标签下拉的右键：「改名」「从所有页去掉」（选的是「全部标签」时两项都灰着） */
function onTagMenu(ev: MouseEvent) {
  ev.preventDefault()
  const tag = tagSel.value
  const can = !!tag && (pages.value?.rows ?? []).some((r) => hasTag(r, tag) && r.labelable)
  showMenu(ev, [{ key: 'rename', label: cmenu.value.rename, disabled: !can },
    { key: 'drop', label: cmenu.value.tag_drop, disabled: !can, danger: true }], (k) => {
    if (k === 'rename') void renameTag(tag)
    else if (k === 'drop') void dropTag(tag)
  })
}

// 原件：打开（预览窗）、下载
const previewing = ref<PreviewTarget | null>(null)

function openOriginalOf(row: KnowledgeRow | undefined) {
  const o = row?.original
  if (o) previewing.value = { id: o.file_id, file_name: o.name, preview: o.preview }
}

async function downloadOriginalOf(row: KnowledgeRow | undefined) {
  const o = row?.original
  if (!o) return
  try {
    await downloadFile(o.file_id, o.name)
  } catch (err) {
    say(errorText(err), true)
  }
}

async function onEditorChanged(said: string) {
  await loadPages(true)
  say(said)
}

const statusOptions = computed(() => [{ value: '', label: pages.value?.all_status ?? '' },
  ...(pages.value?.statuses ?? []).map((s) => ({ value: s.key, label: s.label }))])
const featureOptions = computed(() => [{ value: '', label: pages.value?.all_features ?? '' },
  ...(pages.value?.features ?? []).map((s) => ({ value: s.key, label: s.label }))])
const ownerOptions = computed(() => (pages.value?.owners ?? []).map((s) => ({ value: s.key, label: s.label })))

// ---- 用户记忆 ----

const memory = ref<MemoryPayload | null>(null)
const memSel = useSelection<number>(() => (memory.value?.rows ?? []).map((r) => r.id))
const memText = ref('')
const memPicked = computed(() => (memSel.selected.value.length === 1
  ? memory.value?.rows.find((r) => r.id === memSel.selected.value[0]) ?? null : null))

watch(memPicked, (row) => { memText.value = row ? row.text : '' })

async function memCall(path: string, opts: Parameters<typeof api>[1] = {}) {
  try {
    const p = await api<MemoryPayload>(path, opts)
    memory.value = p
    memSel.keep()
    say(p.result || p.note)
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- 右键（2026-11-05，同电脑版四张表的 install_row_menu）----
// 归一词典：复制「X」、复制整行、全选、问 AI；AI 规矩 / 公司知识 / 行业通识：再加「从列表中删除」，公司知识与行业通识
// 另有「放进行业通识 / 放回公司知识」（选中的里面有能挪的参考资料）与「退回随程序发的」「连随程序发的一起关」（选中的里面有
// 随程序发的那一页的改法，`maintain.shipped_menu` 同一份判据）；用户记忆：「从列表中删除」（先问一句）、问 AI。
// 右键点在没选中的那一行上先选它；点在空白处选中照旧（同电脑版）

const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })

function askable(): boolean {
  return isBuilt('chat') && can('chat')
}

function rowsText(rows: { id: number | string; values: string[] }[], ids: (number | string)[]): string {
  const by = new Map(rows.map((r) => [r.id, r.values.join('\t')]))
  return ids.map((id) => by.get(id) ?? '').filter((s) => s !== '').join('\n')
}

/** 四张表共用的那几项：复制「X」、复制整行、全选；`extra` 接在全选后面（删除那一项），然后问 AI；`tail` 在问 AI 后面
 *  （挪段、「关掉」那两种做法——同电脑版 install_row_menu 的 extra 接在「问 AI」之后） */
function baseItems(cell: string, picked: number, total: number, extra: MenuEntry[] = [],
  tail: MenuEntry[] = []): MenuEntry[] {
  const [copyLabel] = copyLabels(picked, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !picked },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !total },
    ...extra,
  ]
  if (askable()) items.push({ key: 'sep2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !picked })
  items.push(...tail)
  return items
}

function deleteEntry(n: number): MenuEntry {
  return { key: 'delete', label: n > 1 ? zh.name.deleteFromList + zh.data.rowsCount(n) : zh.name.deleteFromList,
    danger: true, disabled: !n }
}

function showMenu(ev: MouseEvent, items: MenuEntry[], on: (key: string) => void) {
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    on(key)
  } }
}

function normMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) normSel.ensure(id)
  const ids = [...normSel.selected.value]
  const rows = norm.value?.rows ?? []
  const cell = cellTextAt(ev)
  const [, copyWhat] = copyLabels(ids.length, false)
  showMenu(ev, baseItems(cell, ids.length, rows.length), (key) => {
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(rows, ids), copyWhat).then((s) => say(s))
    else if (key === 'all') normSel.selectAll()
    // 词典的行没有标识那几格（同电脑版：问句只说几条）
    else if (key === 'ask') void askAi({ kind: 'table', table: 'normalize', rows: ids.map(() => ({})) })
  })
}

function pagesMenu(ev: MouseEvent, id: string | null) {
  if (id !== null) pageSel.ensure(id)
  const ids = [...pageSel.selected.value]
  // 表上摆着的那几行（两张表在时按树上那一格与标签筛过；「全选」也只选这几行）
  const rows = shownRows.value as PageRow[]
  const picked = rows.filter((r) => ids.includes(r.id))
  const cell = cellTextAt(ev)
  const [, copyWhat] = copyLabels(ids.length, false)
  const extra: MenuEntry[] = []
  // 有原件的那一行（2026-11-08）：「打开所属文件」走预览窗、「下载」就是下载（一次一份，同电脑版 table_menu）
  const owning = picked.length === 1 && picked[0].original ? picked[0] : undefined
  if (!rulesTab.value && picked.some((r) => r.original)) {
    extra.push({ key: 'open-original', label: zh.name.openOwnFile, disabled: !owning },
      { key: 'download-original', label: zh.name.download, disabled: !owning })
  }
  extra.push(deleteEntry(ids.length))
  const tail: MenuEntry[] = []
  const names = (pages.value as (PagesPayload & { menu?: PagesMenuNames }) | null)?.menu
  const editable = !!caps.value.edit
  if (!rulesTab.value && names) {
    // 挪段：库里的、公司共享的参考资料（服务端 `reference`，同 `maintain.section_ids`）
    if (names.section && picked.some((r) => r.reference)) {
      tail.push({ key: 'sep-section', label: '', divider: true },
        { key: 'section', label: names.section, disabled: !editable })
    }
    // 设为 / 不再当内控标准（2026-11-08，`maintain.internal_menu`）：公司知识页签里库里的、公司共享的参考资料
    const refs = picked.filter((r) => r.reference)
    if (names.internal_on && refs.some((r) => !r.internal)) {
      tail.push({ key: 'internal-on', label: names.internal_on, disabled: !editable })
    }
    if (names.internal_off && refs.some((r) => r.internal)) {
      tail.push({ key: 'internal-off', label: names.internal_off, disabled: !editable })
    }
    // 「关掉」的两种做法（`maintain.shipped_menu`：有已确认的随包改法才摆「退回随程序发的」）
    const mine = picked.filter((r) => r.shipped_edit)
    if (mine.length) {
      tail.push({ key: 'sep-shipped', label: '', divider: true })
      if (mine.some((r) => r.status === 'confirmed')) {
        tail.push({ key: 'back', label: names.back_to_shipped, disabled: !editable })
      }
      tail.push({ key: 'hide-shipped', label: names.hide_with_shipped, disabled: !editable })
    }
  }
  // 文件夹与标签（2026-11-08，同电脑版 knowledge_classify_pane.add_row_menu）：「放进文件夹」（未分类 + 平铺的路径）、「加标签…」、
  // 「去掉标签」（这几页上有的）、「整理分类」；两张表不在时只摆「整理分类」（点下去照实说那一句）
  if (sectionTab.value) {
    tail.push({ key: 'sep-classify', label: '', divider: true })
    if (classified.value) {
      const canLabel = picked.length > 0 && picked.every((r) => r.labelable)
      tail.push({ key: 'to-folder', label: cmenu.value.to_folder, disabled: !canLabel,
        children: (pages.value?.folders ?? []).map((f) => ({ key: `folder:${f.id}`, label: f.path })) })
      tail.push({ key: 'add-tag', label: cmenu.value.add_tag, disabled: !canLabel })
      const have: string[] = []
      for (const r of picked) {
        for (const t of r.tags ?? []) if (!have.some((x) => fold(x) === fold(t))) have.push(t)
      }
      have.sort((a, b) => a.localeCompare(b, 'zh-CN', { numeric: true }))
      tail.push({ key: 'remove-tag', label: cmenu.value.remove_tag, disabled: !canLabel || !have.length,
        children: have.map((t) => ({ key: `untag:${t}`, label: t })) })
    }
    tail.push({ key: 'sort', label: cmenu.value.sort, disabled: !picked.length || !sortAllowed(picked) || sorting.value })
  }
  showMenu(ev, baseItems(cell, ids.length, rows.length, extra, tail), (key) => {
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(rows, ids), copyWhat).then((s) => say(s))
    else if (key === 'all') pageSel.selectAll()
    else if (key === 'open-original') openOriginalOf(owning)
    else if (key === 'download-original') void downloadOriginalOf(owning)
    else if (key.startsWith('folder:')) void labelsCall(ids, { folder_id: Number(key.slice(7)) || 0 })
    else if (key === 'add-tag') void addTag(ids)
    else if (key.startsWith('untag:')) void labelsCall(ids, { remove: [key.slice(6)] })
    else if (key === 'sort') void startSort(ids)
    else if (key === 'delete') void maintainCall('delete', { menu: true })
    else if (key === 'section') void maintainCall('section')
    else if (key === 'internal-on') void maintainCall('internal', { internal: true })
    else if (key === 'internal-off') void maintainCall('internal', { internal: false })
    else if (key === 'back') void maintainCall('hide')
    else if (key === 'hide-shipped') void maintainCall('hide', { with_shipped: true })
    else if (key === 'ask') {
      void askAi({ kind: 'table', table: rulesTab.value ? 'rules' : 'pages', rows: picked.map((r) => ({ title: r.title })) })
    }
  })
}

function memMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) memSel.ensure(id)
  const ids = [...memSel.selected.value]
  const rows = memory.value?.rows ?? []
  const cell = cellTextAt(ev)
  const [, copyWhat] = copyLabels(ids.length, false)
  showMenu(ev, baseItems(cell, ids.length, rows.length, [deleteEntry(ids.length)]), (key) => {
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(rows, ids), copyWhat).then((s) => say(s))
    else if (key === 'all') memSel.selectAll()
    else if (key === 'delete') void deleteMemoryAsked(ids)
    else if (key === 'ask') {
      const titles = rows.filter((r) => ids.includes(r.id)).map((r) => ({ title: (r as { title?: string }).title ?? '' }))
      void askAi({ kind: 'table', table: 'memory', rows: titles })
    }
  })
}

/** 用户记忆右键「从列表中删除」：先问那一句（服务端照电脑版 table_menu._delete 给），点了「删除」才删 */
async function deleteMemoryAsked(ids: number[]) {
  if (!ids.length) return
  try {
    const got = await api<{ ask?: string }>('knowledge/memory/delete', { method: 'POST', body: { ids, menu: true } })
    if (got.ask && !await askConfirm({ title: zh.name.confirmDelete, body: got.ask, ok: zh.name.delete, danger: true })) return
    await memCall('knowledge/memory/delete', { method: 'POST', body: { ids, menu: true, confirm: true } })
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- 换段 ----

function load(key: string) {
  say('')
  if (key === 'normalize') void normCall('knowledge/normalize')
  else if (key === 'memory') void memCall('knowledge/memory')
  else {
    pages.value = null
    pageSel.clear()
    // 换段 / AI 带参数进来：树与标签先复位，再停到地址上点名的那个文件夹（`route.query.folder`，同电脑版 `_apply_tab`）
    node.value = ALL
    tagSel.value = ''
    // 文件夹与关键词只给地址上点名的那一段（换到别的段不把它们带过去）
    const named = String(route.query.focus || '') === key
    wantFolder.value = named && typeof route.query.folder === 'string' ? route.query.folder : ''
    pKeyword.value = named && typeof route.query.keyword === 'string' ? route.query.keyword : ''
    pStatus.value = ''
    pFeature.value = typeof route.query.feature === 'string' ? route.query.feature : ''
    pOwner.value = ''
    wantSelect.value = route.query.select !== undefined ? String(route.query.select) : ''
    editor.value = { open: false, row: null }
    sortDlg.value.open = false
    void loadPages()
  }
}

function pick(key: string) {
  if (current.value === key && (key !== 'normalize' || norm.value)) return
  current.value = key
  load(key)
}

watch(() => [route.query.focus, route.query.feature, route.query.select, route.query.folder,
  route.query.keyword] as const, ([focus]) => {
  const key = String(focus || '')
  const keys = segments.value.map((s) => s.key)
  // 服务端只交这个人看得到、用得了的几段（限制 + 岗位，2026-11-02）：点名的、记着的那一段不在名册上就落到第一段
  current.value = keys.includes(key) ? key : (keys.includes(current.value) ? current.value : (keys[0] || current.value))
  load(current.value)
}, { immediate: true })

onBeforeUnmount(() => tidyJob?.close())
</script>

<template>
  <div class="page-root knowledge">
    <header class="head">
      <h1 class="page-title">{{ session.shell?.pages?.dict }}</h1>
      <div class="segments" role="tablist" data-tour="tabs">
        <button v-for="s in segments" :key="s.key" type="button" role="tab" class="segment"
                :class="{ on: s.key === current }" :aria-selected="s.key === current" @click="pick(s.key)">{{ s.label }}</button>
      </div>
      <div v-if="guideName || maintainName" class="head-actions">
        <a-button v-if="maintainName" class="maintain" @click="startKbMaintain()">{{ maintainName }}</a-button>
        <a-button v-if="guideName" class="guide" data-tour="guide" @click="startKbGuide()">{{ guideName }}</a-button>
      </div>
    </header>

    <template v-if="current === 'normalize'">
      <div class="bar">
        <a-select v-model:value="nType" class="type" :options="(norm?.types ?? []).map((t) => ({ value: t, label: t }))"
                  :aria-label="zh.name.dictType" />
        <a-input v-model:value="nScope" class="grow" :placeholder="zh.ph.termScope" :aria-label="zh.name.termScope"
                 @press-enter="addNorm" />
        <a-input v-model:value="nVariant" class="grow" :placeholder="zh.ph.variant" :aria-label="zh.name.variant"
                 @press-enter="addNorm" />
        <a-input v-model:value="nStandard" class="grow" :placeholder="zh.ph.standard" :aria-label="zh.name.standard"
                 @press-enter="addNorm" />
        <IconButton icon="plus" :name="zh.name.add" @click="addNorm" />
        <IconButton icon="refresh" :name="zh.name.refresh" @click="normCall('knowledge/normalize')" />
      </div>
      <div class="bar">
        <a-button :disabled="tidying" @click="tidy">{{ zh.name.autoTidy }}</a-button>
        <a-button type="primary" :disabled="!norm?.caps.review || !normSel.selected.value.length"
                  @click="normCall('knowledge/normalize/confirm', { method: 'POST', body: idsBody() })">{{ zh.name.confirmSelected }}</a-button>
        <a-button danger :disabled="!norm?.caps.rules_edit || !normSel.selected.value.length"
                  @click="normCall('knowledge/normalize/delete', { method: 'POST', body: idsBody() })">{{ zh.name.deleteSelected }}</a-button>
      </div>
      <div class="table-box">
        <DetailsTable :columns="norm?.columns ?? []" :rows="norm?.rows ?? []" :selected="normSel.selected.value"
                      @pick="(k, ev) => normSel.click(k, ev)" @clear="normSel.clear()" @menu="normMenu" />
      </div>
    </template>

    <template v-else-if="current === 'memory'">
      <div class="table-box">
        <DetailsTable :columns="memory?.columns ?? []" :rows="memory?.rows ?? []" :selected="memSel.selected.value"
                      @pick="(k, ev) => memSel.click(k, ev)" @clear="memSel.clear()" @menu="memMenu" />
      </div>
      <a-textarea v-model:value="memText" class="mem-body" :auto-size="{ minRows: 3, maxRows: 8 }"
                  :aria-label="zh.name.content" />
      <div class="bar">
        <a-button :disabled="!memPicked" @click="memPicked && memCall(`knowledge/memory/${memPicked.id}`, { method: 'PUT', body: { text: memText } })">{{ zh.name.save }}</a-button>
        <a-button :disabled="!memSel.selected.value.length"
                  @click="memCall('knowledge/memory/delete', { method: 'POST', body: { ids: [...memSel.selected.value] } })">{{ zh.name.deleteSelected }}</a-button>
        <a-button @click="memCall('knowledge/memory')">{{ zh.name.refresh }}</a-button>
      </div>
    </template>

    <template v-else>
      <div class="bar">
        <a-input v-model:value="pKeyword" class="grow" :placeholder="zh.ph.search" :aria-label="zh.name.search"
                 @press-enter="loadPages()" />
        <IconButton icon="search" :name="zh.name.filterSearch" @click="loadPages()" />
        <a-select v-model:value="pStatus" class="narrow" :options="statusOptions" :aria-label="zh.name.status"
                  @change="loadPages()" />
        <a-select v-if="pages?.features?.length" v-model:value="pFeature" class="narrow" :options="featureOptions"
                  :aria-label="zh.name.usedIn"
                  @change="loadPages()" />
        <a-select v-if="ownerOptions.length" v-model:value="pOwner" class="narrow" :options="ownerOptions"
                  :aria-label="zh.name.owner" @change="loadPages()" />
      </div>
      <div class="bar">
        <a-button @click="openEditor(null)">{{ rulesTab ? zh.name.addRule : zh.name.addPage }}</a-button>
        <a-button @click="importFiles">{{ zh.name.importFromFile }}</a-button>
        <a-button type="primary" :disabled="!caps.review || !pageSel.selected.value.length"
                  @click="maintainCall('confirm')">{{ zh.name.confirmSelected }}</a-button>
        <a-button v-if="rulesTab" :disabled="!caps.review || !pageSel.selected.value.length"
                  @click="maintainCall('reject')">{{ zh.name.rejectSelected }}</a-button>
        <a-button :disabled="!caps.edit || !pageSel.selected.value.length" @click="maintainCall('hide')">{{ zh.name.hideSelected }}</a-button>
        <a-button danger :disabled="!caps.edit || !pageSel.selected.value.length"
                  @click="maintainCall('delete')">{{ zh.name.deleteSelected }}</a-button>
        <a-button v-if="!rulesTab" :disabled="!caps.edit || !canSection" @click="maintainCall('section')">
          {{ current === 'industry' ? zh.name.toCompany : zh.name.toIndustry }}
        </a-button>
        <span class="grow" />
        <a-button @click="exportRows">{{ zh.name.exportToOthers }}</a-button>
      </div>
      <div v-if="sectionTab" class="split">
        <aside class="left" data-name="kbFolders">
          <div class="left-head">
            <IconButton icon="folder-plus" :name="cmenu.new_folder" :disabled="!cls.can_edit"
                        @click="newFolder(nodeFolder() ?? 0)" />
            <a-button :disabled="!cls.can_sort || sorting" @click="startSort([...pageSel.selected.value])">{{ cmenu.sort }}</a-button>
          </div>
          <FolderTree :nodes="treeShown" :current="node" :section="current" @pick="(k: string) => (node = k)"
                      @menu="onTreeMenu" @rows="onTreeRows" @files="onTreeFiles" />
        </aside>
        <section class="right">
          <div v-if="classified" class="bar">
            <a-select v-model:value="tagSel" class="narrow" :options="tagChoices" :aria-label="zh.name.tags"
                      @contextmenu="onTagMenu" />
          </div>
          <div class="table-box" :class="{ dropping }" @dragover="onDragOver" @dragleave="dropping = false" @drop="onDrop">
            <DetailsTable :columns="pages?.columns ?? []" :rows="shownRows" :selected="pageSel.selected.value"
                          :empty-text="emptyText" drag-out
                          @pick="(k, ev) => onPagePick(String(k), ev)" @clear="pageSel.clear()"
                          @dragout="onRowDrag"
                          @menu="(ev, k) => pagesMenu(ev, k === null ? null : String(k))" />
          </div>
        </section>
      </div>
      <div v-else class="table-box">
        <DetailsTable :columns="pages?.columns ?? []" :rows="pages?.rows ?? []" :selected="pageSel.selected.value"
                      @pick="(k, ev) => onPagePick(String(k), ev)" @clear="pageSel.clear()"
                      @menu="(ev, k) => pagesMenu(ev, k === null ? null : String(k))" />
      </div>
      <PageEditor :open="editor.open" :tab="current" :row="editor.row" :rows="pages?.rows ?? []"
                  :folder-id="nodeFolder() ?? 0"
                  @close="editor.open = false" @done="onEditorDone" @changed="onEditorChanged" />
      <SortDialog :open="sortDlg.open" :title="cmenu.sort" :items="sortDlg.items" :folders="sortDlg.folders"
                  :busy="sortDlg.busy" :said="sortDlg.said" :vocabulary="vocabulary"
                  @apply="applySort" @close="sortDlg.open = false" />
      <FilePreview :file="previewing" @close="previewing = null" />
    </template>

    <div class="result-line" :class="{ bad }" role="status">{{ result }}</div>
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on" @close="menu.open = false" />
  </div>
</template>

<style scoped>
.knowledge {
  height: 100%;
  box-sizing: border-box;
  padding: 20px 24px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.head {
  display: flex;
  align-items: center;
  gap: 20px;
}

.page-title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
}

.head-actions {
  margin-left: auto;
  display: flex;
  gap: 8px;
}

.segments {
  display: flex;
  gap: 4px;
  padding: 3px;
  border-radius: var(--radius-button);
  background: var(--bg-strip);
}

.segment {
  border: 0;
  background: transparent;
  font: inherit;
  color: var(--text-secondary);
  padding: 4px 14px;
  border-radius: var(--radius-button);
  cursor: pointer;
}

.segment.on {
  background: var(--bg-card);
  color: var(--accent-primary);
  font-weight: 600;
}

.bar {
  display: flex;
  align-items: center;
  gap: 6px;
}

.type {
  width: 120px;
}

.grow {
  flex: 1;
}

.narrow {
  width: 150px;
}

.table-box {
  flex: 1;
  min-height: 160px;
  overflow: auto;
}

/* 公司知识 / 行业通识：左边文件夹树、右边标签下拉与那张表（同电脑版 knowledgeClassifySplit：左栏最窄 120、开头 180、能拉宽） */
.split {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 10px;
}

.left {
  flex: none;
  width: 200px;
  min-width: 120px;
  max-width: 50%;
  resize: horizontal;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.left-head {
  display: flex;
  align-items: center;
  gap: 6px;
}

.right {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.mem-body {
  flex: none;
}

.table-box.dropping {
  outline: 2px solid var(--accent-primary);
  outline-offset: -2px;
  background: var(--accent-soft);
}

.detail {
  flex: none;
  max-height: 42%;
  overflow: auto;
  padding: 14px 18px;
}

.detail-title {
  margin: 0 0 8px;
  font-size: 1rem;
  font-weight: 600;
}

.facts {
  grid-template-columns: max-content 1fr max-content 1fr max-content 1fr;
  margin-bottom: 10px;
}

.detail-body {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: inherit;
}
</style>
