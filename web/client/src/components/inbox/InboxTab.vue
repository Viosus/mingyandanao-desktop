<!-- 资源页文件夹「AI收件箱」页签（2026-10-27 网页版第 7 期），照电脑版 ui/widgets/inbox_panel.py：
     顶上一句结论（数据）+ 停止 / 复制追问清单 / 让 AI 读一遍 / 重新核对 / 收件规则 / 检查项；一句话写规矩那一行（整理 → 程序读到的那一句
     → 存 / 取消）；下面一组一组摆（工艺审核、工厂能不能做、客户标准对国标、清单那几组、说明）。字与先后全是服务端
     `bll/inbox/view.payload` 算好的（电脑版同一份），这里只摆。
     - 「值」那一格：能直接选的摆一个下拉（选了就记，要写具体的 / 后面跟着问的弹小窗、一格不预填，铁律 3）；
     - 右键照服务端交的菜单（填写… / 确认 / 撤回 / 不算缺… / 看规则 / 打开出处文件…）；双击照 `double`（answer / open）；
     - 后台在读（busy）时隔几秒问一次版本号，变了再取一次。
     2026-11-01 补上三样（第 7 期「没做的」）：
     - 照电脑版那棵树摆成几列：整棵树一行表头（服务端交的 `columns`），工艺审核、工厂能不能做、客户标准对国标那几组的
       每一行也是三格（`view.review_cells` 等，同电脑版那三列），说明那几行跨三列；
     - 组的收放记住（`inbox/folds.ts`）：按组的名字、按人记，刷新、换一单再回来照旧；
     - 右键多一项「问 AI」（电脑版这一页签没有，照资源页卡片那一套）：问句由服务端照 `view.ask_about` 拼，只填进明言AI 的输入框。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { api, errorText } from '../../api'
import { askAi } from '../../chat/chatState'
import { downloadSource } from '../../files'
import { zh } from '../../locale/zh-CN'
import { isBuilt } from '../../pages/registry'
import { go } from '../../router'
import type { MenuEntry, PreviewTarget } from '../../types'
import ContextMenu from '../ContextMenu.vue'
import FilePreview from '../FilePreview.vue'
import LineIcon from '../LineIcon.vue'
import type {
  ExcuseInfo, ExcusePreview, InboxItem, InboxMenuEntry, InboxPayload, InboxPickPlan, InboxPiece, InboxRow, LocateSpot,
} from '../../inbox/types'
import { foldOpen, setFold } from '../../inbox/folds'
import { postAndWait } from '../../inbox/run'
import InboxItemsDialog from './InboxItemsDialog.vue'
import TemperPickDialog from './TemperPickDialog.vue'

const props = defineProps<{ orderId: number }>()
const emit = defineEmits<{ (e: 'changed'): void }>()

const data = ref<InboxPayload | null>(null)
const result = ref('')
const bad = ref(false)
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
const preview = ref<{ file: PreviewTarget; src: string; page?: number; highlight?: string } | null>(null)
const itemsOpen = ref(false)
/** 「钢化」那一行旁边「逐片…」那扇窗（2026-12-07，逐片、逐层选钢化） */
const temperOpen = ref(false)
let seq = 0
let poll: number | null = null

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

/** 「值」那一格的下拉开着没有（2026-12-12）：开着时后台轮询取回来的那一份先不摆，等列表收起再取——
 *  不然几份资料各写的说法换了先后，人点下去的那一项挪了位置。下拉的值恒由服务端那一份定（`picked` 空着给 null，
 *  ant-design-vue 照占位摆），所以不用重建下拉：没记下（小窗取消了、写库没成）它自己就回到服务端那一份 */
const dropdownOpen = ref(false)
let reloadWanted = false

function onDropdown(open: boolean) {
  dropdownOpen.value = open
  if (!open && reloadWanted) {
    reloadWanted = false
    void load()
  }
}

function take(p: InboxPayload) {
  // 写之前已经发出去的那一次读作废：晚于这一份回来的话会把写之前的样子盖回来
  ++seq
  data.value = p
  if (p.result) say(p.result, !p.ok)
  if (p.dialog) openPick(p.dialog)
  keepPolling()
  emit('changed')
}

async function load(fresh = false) {
  const mine = ++seq
  try {
    const p = await api<InboxPayload>(`inbox/${props.orderId}${fresh ? '?fresh=1' : ''}`)
    if (mine !== seq) return
    data.value = p
    keepPolling()
  } catch (err) {
    if (mine === seq) say(errorText(err), true)
  }
}

async function post(path: string, body: unknown = {}) {
  try {
    take(await api<InboxPayload>(`inbox/${props.orderId}/${path}`, { method: 'POST', body }))
    return true
  } catch (err) {
    say(errorText(err), true)
    return false
  }
}

function stopPolling() {
  if (poll !== null) window.clearInterval(poll)
  poll = null
}

function keepPolling() {
  if (!data.value?.busy) {
    stopPolling()
    return
  }
  if (poll !== null) return
  poll = window.setInterval(async () => {
    try {
      const v = await api<{ version: number; busy: boolean }>('inbox-version')
      if (v.version !== data.value?.version || !v.busy) {
        if (dropdownOpen.value) reloadWanted = true
        else await load()
      }
    } catch {
      // 问不到就下一回再问
    }
  }, 3000)
}

watch(() => props.orderId, () => {
  data.value = null
  say('')
  void load(true)
}, { immediate: true })

onBeforeUnmount(stopPolling)

// ---- 顶上那几颗键 ----

async function copyFollowup() {
  try {
    const got = await api<{ text: string; result: string }>(`inbox/${props.orderId}/followup`)
    if (got.text) await navigator.clipboard.writeText(got.text)
    say(got.result)
  } catch (err) {
    say(errorText(err), true)
  }
}

function openRules(ref?: number | null) {
  const params: Record<string, unknown> = { focus: 'skills', feature: 'inbox' }
  if (ref) params.select = ref
  go('dict', params)
}

// ---- 一句话写规矩 ----

const sayText = ref('')
const sayBusy = ref(false)
const sayLines = ref<string[]>([])
const sayToken = ref('')

async function tidy() {
  if (!sayText.value.trim() || sayBusy.value) return
  sayBusy.value = true
  sayLines.value = []
  sayToken.value = ''
  try {
    const got = await postAndWait<{ lines: string[]; ok: boolean; token: string }>(
      `inbox/${props.orderId}/say`, { text: sayText.value })
    sayLines.value = got.lines ?? []
    sayToken.value = got.ok ? got.token : ''
  } catch (err) {
    say(errorText(err), true)
  } finally {
    sayBusy.value = false
  }
}

async function commitSay() {
  if (!sayToken.value) return
  if (await post('say/commit', { token: sayToken.value })) {
    sayText.value = ''
    sayLines.value = []
    sayToken.value = ''
  }
}

function cancelSay() {
  sayLines.value = []
  sayToken.value = ''
}

// ---- 组（收放按组的名字、按人记，`inbox/folds.ts`） ----

const groups = computed(() => data.value?.groups ?? [])

function isOpen(key: string, open: boolean) {
  return foldOpen(key, open)
}

function toggle(key: string, open: boolean) {
  setFold(key, !foldOpen(key, open))
}

/** 「产品明细」「尺寸」那一行展开着吗（电脑版缺省收着） */
function piecesOpen(item: InboxItem) {
  return foldOpen(item.fold_key || item.key, false)
}

function togglePieces(item: InboxItem) {
  setFold(item.fold_key || item.key, !piecesOpen(item))
}

/** 一行里第 j 格的悬停：那一格自己的（客户标准对国标），没有就整行那一句 */
function cellTip(r: InboxRow, j: number) {
  return r.tips?.[j] ?? r.tooltip
}

// ---- 跳回原件 ----

async function locate(fileId: number | null | undefined, quote = '') {
  if (!fileId) return
  try {
    const spot = await postAndWait<LocateSpot & { name: string }>('inbox-locate', { file_id: fileId, quote })
    const name = spot.name || ''
    if (spot.kind === 'pdf' || spot.kind === 'scan') {
      preview.value = { file: { id: fileId, file_name: name, preview: 'pdf' }, src: spot.src,
        page: spot.page ?? undefined, highlight: spot.kind === 'pdf' ? spot.needle : '' }
    } else if (spot.kind === 'image') {
      preview.value = { file: { id: fileId, file_name: name, preview: 'image' }, src: spot.src }
    } else if (spot.kind === 'sheet' || spot.kind === 'csv') {
      const params: Record<string, unknown> = { file_id: fileId }
      if (spot.sheet) params.sheet = spot.sheet
      if (spot.row) params.row = spot.row
      go('excel', params)
    } else {
      await downloadSource(spot.src, name)
    }
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- 一项：双击、右键、下拉 ----

function onDouble(item: InboxItem) {
  if (item.double === 'open') void locate(item.file_id, item.quote)
  else if (item.double === 'answer') openAnswer(item)
}

// ---- 右键：服务端交的那几项 + 「问 AI」（只填进明言AI 的输入框，发不发由人） ----

/** 「问 AI」那一项的键（服务端菜单里的 `ask` 是「这一单还是要问」，别撞上） */
const ASK_AI = 'ask-ai'

function openMenu(ev: MouseEvent, entries: InboxMenuEntry[], on: (key: string) => void) {
  const items: MenuEntry[] = entries.map((m) => ({ key: m.key, label: m.label }))
  if (isBuilt('chat')) {
    if (items.length) items.push({ key: 'sep-ask-ai', label: '', divider: true })
    items.push({ key: ASK_AI, label: zh.name.askAi })
  }
  if (!items.length) return
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on }
}

function onMenuPick(key: string) {
  const on = menu.value.on
  menu.value.open = false
  on(key)
}

function ask(rows: Record<string, unknown>[]) {
  void askAi({ kind: 'inbox', order_id: props.orderId, rows })
}

function onMenu(ev: MouseEvent, item: InboxItem) {
  openMenu(ev, item.menu, (key) => onItemPick(item, key))
}

/** 工艺审核 / 工厂能不能做 / 客户标准对国标 / 说明那几组里的一行；`where` = 它在哪一组、哪一小组 */
function rowMenu(ev: MouseEvent, r: InboxRow, where: string[]) {
  openMenu(ev, r.menu ?? [], (key) => {
    if (key === 'open') void locate(r.file_id, r.quote || '')
    else if (key === ASK_AI) ask([{ cells: r.cells, where }])
  })
}

/** 「产品明细」「尺寸」展开的那一行 */
function pieceMenu(ev: MouseEvent, item: InboxItem, p: InboxPiece) {
  openMenu(ev, p.menu ?? [], (key) => {
    if (key === 'open') void locate(p.file_id, p.quote)
    else if (key === ASK_AI) ask([{ cells: p.cells, where: [item.name] }])
  })
}

function onItemPick(item: InboxItem, key: string) {
  if (key === ASK_AI) ask([{ name: item.name, value: item.value }])
  else if (key === 'fill') openAnswer(item)
  else if (key === 'confirm') void post('answer', { key: item.key, action: 'confirm', value: item.inferred || item.shown })
  else if (key === 'clear') void post('answer', { key: item.key, action: 'clear' })
  else if (key === 'excuse') void openExcuse(item)
  else if (key === 'unexcuse') void post('answer', { key: item.key, action: 'unwaive' })
  else if (key === 'ask') void post('answer', { key: item.key, action: 'ask' })
  else if (key === 'unask') void post('answer', { key: item.key, action: 'unask' })
  else if (key === 'rules') openRules(item.rule_ref)
  else if (key === 'temper') temperOpen.value = true
  else if (key === 'open') void locate(item.file_id, item.quote)
}

/** 「值」那一格下拉里列哪几项：服务端照 `view.cell_entries` 排好的（有冲突时几份资料各写的排在前面、带出处，
 *  填空题末尾「其他…」）；老服务端没交就照清单上的选项 */
function choiceOptions(item: InboxItem) {
  const entries = item.choice?.options
  if (entries?.length) return entries.map((e) => ({ value: e.value, label: e.label, note: e.note }))
  return item.options.map((o) => ({ value: o.value, label: o.label, note: '' }))
}

/** 页签上摆着的那一行此刻文件上写着的几种（`heard`，2026-12-12 复核）：填这一格时原样交回——服务端只把人看见过的那几种
 *  记成「看过」，人看过之后后台才读出来的说法照旧和他的答案比冲突 */
function heardOf(key: string): string[] {
  for (const g of data.value?.groups ?? []) {
    for (const it of g.items ?? []) {
      if (it.key === key) return it.heard ?? []
    }
  }
  return []
}

function choose(item: InboxItem, option: unknown) {
  const value = String(option ?? '')
  if (!value) return
  if (value === (item.choice?.other || '__other__')) {
    // 「其他…」：自己写（补答那一扇）；下拉的值由服务端那一份定，照旧摆着原来那一个
    openAnswer(item)
    return
  }
  void post('choose', { key: item.key, option: value, heard: item.heard ?? [] })
}

// ---- 填写那一扇 ----

const answer = reactive({ open: false, item: null as InboxItem | null, value: '' })

function openAnswer(item: InboxItem) {
  answer.item = item
  answer.value = ''
  answer.open = true
}

async function answerDo(action: 'fill' | 'confirm' | 'clear' | 'excuse') {
  const item = answer.item
  if (!item) return
  if (action === 'fill' && !answer.value.trim()) return
  answer.open = false
  if (action === 'excuse') {
    await openExcuse(item)
    return
  }
  const value = action === 'confirm' ? item.inferred : answer.value.trim()
  await post('answer', { key: item.key, action, value, heard: item.heard ?? [] })
}

// ---- 下拉选了要写具体的那一扇 ----

const pick = reactive({ open: false, plan: null as InboxPickPlan | null, option: '', detail: '',
  fields: {} as Record<string, string> })

function openPick(plan: InboxPickPlan) {
  pick.plan = plan
  pick.option = plan.preset || (plan.choices.length === 1 ? plan.choices[0].value : '')
  pick.detail = ''
  pick.fields = {}
  pick.open = true
}

const pickFields = computed(() => {
  const plan = pick.plan
  if (!plan) return []
  const keys = plan.follow[pick.option] ?? []
  return plan.fields.filter((f) => keys.includes(f.key))
})
const wantsDetail = computed(() => !!pick.plan?.detail.includes(pick.option))
const canPick = computed(() => !!pick.option && (!wantsDetail.value || !!pick.detail.trim()))

async function pickSave() {
  const plan = pick.plan
  if (!plan || !canPick.value) return
  const picks: Record<string, [string, string]> = { [plan.key]: [pick.option, wantsDetail.value ? pick.detail.trim() : ''] }
  for (const f of pickFields.value) {
    const v = String(pick.fields[f.key] || '').trim()
    if (v) picks[f.key] = [v, '']
  }
  pick.open = false
  await post('answers', { picks, heard: Object.fromEntries(Object.keys(picks).map((k) => [k, heardOf(k)])) })
}

// ---- 不算缺那一扇 ----

const excuse = reactive({ open: false, info: null as ExcuseInfo | null, mode: 'once', why: '', scope: '',
  conds: [] as string[], action: '', alsoWaive: true, preview: null as ExcusePreview | null })
let previewSeq = 0

async function openExcuse(item: InboxItem) {
  try {
    const info = await api<ExcuseInfo>(`inbox/${props.orderId}/excuse/${encodeURIComponent(item.key)}`)
    Object.assign(excuse, { info, mode: 'once', why: '', scope: '', conds: [], alsoWaive: true, preview: null,
      action: info.actions.length === 1 ? info.actions[0].key : '' })
    excuse.open = true
  } catch (err) {
    say(errorText(err), true)
  }
}

function excuseBody() {
  return { mode: excuse.mode === 'rule' ? 'rule' : 'once', why: excuse.why, scope: excuse.scope,
    conds: excuse.conds.map((c) => c.split('\u0001')), action: excuse.action, also_waive: excuse.alsoWaive }
}

watch(() => [excuse.mode, excuse.why, excuse.scope, excuse.conds.join('|'), excuse.action] as const, async () => {
  if (!excuse.open || excuse.mode !== 'rule' || !excuse.info) return
  const mine = ++previewSeq
  try {
    const got = await api<ExcusePreview>(
      `inbox/${props.orderId}/excuse/${encodeURIComponent(excuse.info.key)}/preview`, { method: 'POST', body: excuseBody() })
    if (mine === previewSeq) excuse.preview = got
  } catch {
    if (mine === previewSeq) excuse.preview = null
  }
})

const canExcuse = computed(() => (excuse.mode === 'rule' ? !!excuse.preview?.ready : !!excuse.why.trim()))

async function excuseDo() {
  if (!excuse.info || !canExcuse.value) return
  excuse.open = false
  await post(`excuse/${encodeURIComponent(excuse.info.key)}`, excuseBody())
}

function itemsChanged() {
  void load(true)
}
</script>

<template>
  <div class="inbox">
    <div class="keys">
      <span class="summary" data-kind="data" :title="data?.summary_full || ''">{{ data?.summary }}</span>
      <span class="gap" />
      <a-button v-if="data?.busy" @click="post('stop')">{{ zh.name.stop }}</a-button>
      <a-button @click="copyFollowup">{{ zh.name.copyFollowup }}</a-button>
      <a-button @click="post('recheck', { include_old: true })">{{ zh.name.aiReadAgain }}</a-button>
      <a-button @click="post('recheck', { include_old: false })">{{ zh.name.recheck }}</a-button>
      <a-button v-if="data?.rules_on" @click="openRules()">{{ zh.name.inboxRules }}</a-button>
      <a-button @click="itemsOpen = true">{{ zh.name.checkItems }}</a-button>
    </div>
    <div class="say">
      <a-input v-model:value="sayText" class="grow" :placeholder="zh.ph.oneRule" :aria-label="zh.ph.oneRule"
               :disabled="sayBusy" @press-enter="tidy" />
      <a-button :disabled="sayBusy || !sayText.trim()" :loading="sayBusy" @click="tidy">{{ zh.name.tidyRule }}</a-button>
    </div>
    <div v-if="sayLines.length" class="say-out">
      <div v-for="(line, i) in sayLines" :key="i" class="say-line" data-kind="data">{{ line }}</div>
      <div class="say-keys">
        <a-button type="primary" :disabled="!sayToken" @click="commitSay">{{ zh.name.storeIt }}</a-button>
        <a-button @click="cancelSay">{{ zh.name.cancel }}</a-button>
      </div>
    </div>

    <div class="groups">
      <table v-if="groups.length" class="tree">
        <colgroup>
          <col class="c-label" />
          <col class="c-value" />
          <col />
        </colgroup>
        <thead>
          <tr><th v-for="c in data?.columns ?? []" :key="c">{{ c }}</th></tr>
        </thead>
        <tbody v-for="g in groups" :key="g.key">
          <tr class="head">
            <td colspan="3">
              <button type="button" class="group-head" :class="{ problem: g.problem }" @click="toggle(g.key, g.open)">
                <LineIcon :name="isOpen(g.key, g.open) ? 'chevron-down' : 'chevron-right'" :size="12" />
                <span data-kind="data">{{ g.title }}</span>
              </button>
            </td>
          </tr>
          <template v-if="isOpen(g.key, g.open)">
            <tr v-if="g.lead" class="data">
              <td colspan="3" class="d1" :title="g.lead" data-kind="data">{{ g.lead }}</td>
            </tr>
            <template v-for="item in g.items ?? []" :key="item.key">
              <tr class="data item" :title="item.tooltip" data-kind="data" @dblclick="onDouble(item)"
                  @contextmenu.prevent="(ev: MouseEvent) => onMenu(ev, item)">
                <td class="d1 label" :class="{ important: item.important_missing || item.problem, strong: item.important_missing }">
                  <button v-if="item.pieces?.length" type="button" class="expander" :aria-label="item.name"
                          @click.stop="togglePieces(item)">
                    <LineIcon :name="piecesOpen(item) ? 'chevron-down' : 'chevron-right'" :size="10" />
                  </button>
                  {{ item.name }}
                </td>
                <td class="value" :class="{ important: item.important_missing || item.problem }">
                  <!-- 接 select 不接 change：选的正是摆着的那一个时 change 不发（推断出来的那一项点它确认、
                       老冲突上重新选一次），select 每次都发 -->
                  <a-select v-if="item.choice" class="choice"
                            :value="item.choice.picked || null" :placeholder="zh.data.notProvided"
                            :options="choiceOptions(item)" :aria-label="item.name"
                            :dropdown-match-select-width="false" :dropdown-style="{ maxWidth: '480px' }"
                            @dropdown-visible-change="onDropdown"
                            @select="(v: unknown) => choose(item, v)">
                    <template #option="{ label, note }">
                      <span>{{ label }}</span><span v-if="note" class="choice-note" data-kind="data"> · {{ note }}</span>
                    </template>
                  </a-select>
                  <span v-if="item.choice?.rest" class="rest">{{ item.choice.rest }}</span>
                  <span v-if="!item.choice" :class="{ missing: !item.value }">{{ item.value || zh.data.notProvided }}</span>
                  <a-button v-if="item.temper_pick" size="small" class="temper-pick" @click.stop="temperOpen = true">
                    {{ item.temper_pick }}
                  </a-button>
                </td>
                <td class="where">{{ item.where }}</td>
              </tr>
              <template v-if="item.pieces?.length && piecesOpen(item)">
                <tr v-for="(p, i) in item.pieces" :key="`${item.key}-${i}`" class="data piece" :class="{ important: p.problem }"
                    data-kind="data"
                    @dblclick="locate(p.file_id, p.quote)"
                    @contextmenu.prevent="(ev: MouseEvent) => pieceMenu(ev, item, p)">
                  <td v-for="(c, j) in p.cells" :key="j" :class="{ d2: j === 0 }" :title="c">{{ c }}</td>
                </tr>
              </template>
            </template>
            <tr v-for="(r, i) in g.rows" :key="`r${i}`" class="data" :class="{ important: r.important }" data-kind="data"
                @dblclick="locate(r.file_id, r.quote || '')"
                @contextmenu.prevent="(ev: MouseEvent) => rowMenu(ev, r, [g.key])">
              <td v-if="r.span" colspan="3" class="d1" :title="r.tooltip">{{ r.cells[0] }}</td>
              <template v-else>
                <td v-for="(c, j) in r.cells" :key="j" :class="{ d1: j === 0 }" :title="cellTip(r, j)">{{ c }}</td>
              </template>
            </tr>
            <template v-for="s in g.subs" :key="s.key">
              <tr class="head sub">
                <td colspan="3">
                  <button type="button" class="sub-head" :class="{ problem: s.problem }" @click="toggle(s.key, s.open)">
                    <LineIcon :name="isOpen(s.key, s.open) ? 'chevron-down' : 'chevron-right'" :size="10" />
                    <span data-kind="data">{{ s.title }}</span>
                  </button>
                </td>
              </tr>
              <template v-if="isOpen(s.key, s.open)">
                <tr v-for="(r, i) in s.rows" :key="`${s.key}-${i}`" class="data" :class="{ important: r.important }"
                    data-kind="data"
                    @dblclick="locate(r.file_id, r.quote || '')"
                    @contextmenu.prevent="(ev: MouseEvent) => rowMenu(ev, r, [g.key, s.key])">
                  <td v-if="r.span" colspan="3" class="d2" :title="r.tooltip">{{ r.cells[0] }}</td>
                  <template v-else>
                    <td v-for="(c, j) in r.cells" :key="j" :class="{ d2: j === 0 }" :title="cellTip(r, j)">{{ c }}</td>
                  </template>
                </tr>
              </template>
            </template>
          </template>
        </tbody>
      </table>
    </div>

    <div class="result-line" :class="{ bad }" role="status">{{ result }}</div>

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="onMenuPick" @close="menu.open = false" />
    <FilePreview :file="preview?.file ?? null" :src="preview?.src" :page="preview?.page" :highlight="preview?.highlight"
                 @close="preview = null" />

    <a-modal :open="answer.open" :title="answer.item ? zh.data.fillTitle(answer.item.label) : ''" :footer="null"
             :mask-closable="false" @cancel="answer.open = false">
      <div v-if="answer.item" class="dialog">
        <div v-if="answer.item.inferred" data-kind="data">{{ zh.data.inferredValue(answer.item.inferred) }}</div>
        <a-auto-complete v-if="answer.item.kind === 'choice' && answer.item.options.length" v-model:value="answer.value"
                         :options="answer.item.options.map((o) => ({ value: o.value, label: o.label }))"
                         :aria-label="answer.item.label" />
        <a-auto-complete v-else-if="answer.item.said?.length" v-model:value="answer.value"
                         :options="answer.item.said.map((s) => ({ value: s.value, label: s.label }))"
                         :aria-label="answer.item.label" />
        <a-input v-else v-model:value="answer.value" :aria-label="answer.item.label" @press-enter="answerDo('fill')" />
        <div class="dialog-keys">
          <a-button v-if="answer.item.can_clear" @click="answerDo('clear')">{{ zh.name.withdraw }}</a-button>
          <a-button v-if="answer.item.excusable" @click="answerDo('excuse')">{{ zh.name.notCounted }}</a-button>
          <span class="gap" />
          <a-button @click="answer.open = false">{{ zh.name.cancel }}</a-button>
          <a-button v-if="answer.item.inferred" @click="answerDo('confirm')">{{ zh.name.confirmInferred }}</a-button>
          <a-button type="primary" :disabled="!answer.value.trim()" @click="answerDo('fill')">{{ zh.name.save }}</a-button>
        </div>
      </div>
    </a-modal>

    <a-modal :open="pick.open" :title="pick.plan?.title" :footer="null" :mask-closable="false" @cancel="pick.open = false">
      <div v-if="pick.plan" class="dialog">
        <a-select v-if="pick.plan.choices.length > 1" v-model:value="pick.option" :options="pick.plan.choices"
                  :aria-label="pick.plan.label" />
        <label v-if="wantsDetail" class="field">
          <span>{{ zh.name.content }}</span>
          <a-input v-model:value="pick.detail" :aria-label="zh.name.content" />
        </label>
        <label v-for="f in pickFields" :key="f.key" class="field">
          <span>{{ f.label }}</span>
          <a-select v-if="f.kind === 'choice' && f.options.length" v-model:value="pick.fields[f.key]" :options="f.options"
                    allow-clear :aria-label="f.label" />
          <a-input v-else v-model:value="pick.fields[f.key]" :aria-label="f.label" />
        </label>
        <div class="dialog-keys">
          <span class="gap" />
          <a-button @click="pick.open = false">{{ zh.name.cancel }}</a-button>
          <a-button type="primary" :disabled="!canPick" @click="pickSave">{{ zh.name.save }}</a-button>
        </div>
      </div>
    </a-modal>

    <a-modal :open="excuse.open" :title="excuse.info?.title" :footer="null" :mask-closable="false" width="560px"
             @cancel="excuse.open = false">
      <div v-if="excuse.info" class="dialog">
        <a-radio-group v-model:value="excuse.mode">
          <a-radio value="once">{{ zh.name.excuseOnce }}</a-radio>
          <a-radio v-if="excuse.info.allow_rule" value="rule">{{ zh.name.excuseAlways }}</a-radio>
        </a-radio-group>
        <label class="field">
          <span>{{ zh.name.reason }}</span>
          <a-input v-model:value="excuse.why" :aria-label="zh.name.reason" />
        </label>
        <template v-if="excuse.mode === 'rule'">
          <label class="field">
            <span>{{ zh.name.scope }}</span>
            <a-radio-group v-model:value="excuse.scope">
              <a-radio value="all">{{ zh.name.allCustomers }}</a-radio>
              <a-radio v-if="excuse.info.customer" value="mine">{{ zh.data.onlyThisCustomer(excuse.info.customer) }}</a-radio>
            </a-radio-group>
          </label>
          <div v-if="excuse.info.classes.length" class="field">
            <span>{{ zh.name.conditions }}</span>
            <a-checkbox-group v-model:value="excuse.conds">
              <template v-for="c in excuse.info.classes" :key="c.key">
                <a-checkbox v-for="v in c.values" :key="`${c.key}-${v}`" :value="`${c.key}\u0001${v}`">
                  {{ zh.data.condLabel(c.name, v) }}
                </a-checkbox>
              </template>
            </a-checkbox-group>
          </div>
          <label class="field">
            <span>{{ zh.name.handle }}</span>
            <a-select v-model:value="excuse.action" :options="excuse.info.actions.map((a) => ({ value: a.key, label: a.label }))"
                      :aria-label="zh.name.handle" />
          </label>
          <a-checkbox v-model:checked="excuse.alsoWaive">{{ zh.name.alsoWaive }}</a-checkbox>
          <div v-if="excuse.preview?.text" class="field">
            <span>{{ zh.name.ruleText }}</span>
            <pre class="rule-text" data-kind="data">{{ excuse.preview.text }}</pre>
          </div>
          <div v-for="(t, i) in excuse.preview?.trial ?? []" :key="i" class="trial" data-kind="data">{{ t }}</div>
        </template>
        <div class="dialog-keys">
          <span class="gap" />
          <a-button @click="excuse.open = false">{{ zh.name.cancel }}</a-button>
          <a-button type="primary" :disabled="!canExcuse" @click="excuseDo">{{ zh.name.ok }}</a-button>
        </div>
      </div>
    </a-modal>

    <InboxItemsDialog :open="itemsOpen" @close="itemsOpen = false" @changed="itemsChanged" />
    <TemperPickDialog :open="temperOpen" :order-id="orderId" @close="temperOpen = false" @saved="take" />
  </div>
</template>

<style scoped>
.inbox {
  display: flex;
  flex-direction: column;
  gap: 8px;
  height: 100%;
  min-height: 0;
}

.keys,
.say,
.say-keys,
.dialog-keys {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.summary {
  color: var(--text-primary);
}

.gap,
.grow {
  flex: 1;
}

.say-out {
  padding: 8px 12px;
  border-radius: var(--radius-button);
  background: var(--bg-strip);
}

.groups {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

/* 照电脑版那棵树：一行表头、三列（项 / 值 300 / 从哪来，同 inbox_panel 的列宽，第一列多留出缩进），组头跨三列；
   第一格按层缩进（组 → 项或一片 → 展开的那一行） */
.tree {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
}

.c-label {
  width: 210px;
}

.c-value {
  width: 300px;
}

.tree th {
  position: sticky;
  top: 0;
  z-index: 1;
  text-align: left;
  padding: 4px 8px;
  background: var(--table-header);
  color: var(--text-hint);
  font-weight: 500;
  border-bottom: 1px solid var(--border-subtle);
}

.tree td {
  text-align: left;
  padding: 4px 8px;
  vertical-align: middle;
  overflow-wrap: anywhere;
}

.data td {
  border-bottom: 1px solid var(--border-subtle);
  color: var(--text-secondary);
}

.data.item td {
  color: var(--text-primary);
}

.tree .d1 {
  padding-left: 22px;
}

.tree .d2 {
  padding-left: 40px;
}

.head td {
  padding: 2px 0;
}

.head.sub td {
  padding-left: 16px;
}

.group-head,
.sub-head,
.expander {
  border: 0;
  background: transparent;
  font: inherit;
  color: var(--text-primary);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 0;
}

.group-head {
  font-weight: 600;
}

.data.item .label.important,
.data.item .value.important,
tr.data.important td,
.group-head.problem,
.sub-head.problem {
  color: var(--state-error);
}

/* 重要的项没收到：另加粗（2026-11-17 起标红的不止它了） */
.data.item .label.strong {
  font-weight: 600;
}

.missing {
  color: var(--text-hint);
}

.choice {
  min-width: 160px;
}

.choice-note {
  color: var(--text-secondary);
}

.rest {
  margin-left: 6px;
  color: var(--text-secondary);
}

.temper-pick {
  margin-left: 6px;
}

.where {
  color: var(--text-secondary);
}

.dialog {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.rule-text {
  margin: 0;
  white-space: pre-wrap;
  font-family: inherit;
  padding: 6px 8px;
  border-radius: var(--radius-button);
  background: var(--bg-strip);
}

.trial {
  color: var(--text-secondary);
}

.result-line.bad {
  color: var(--state-error);
}
</style>
