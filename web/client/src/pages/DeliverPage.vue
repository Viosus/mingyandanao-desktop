<!-- 交付页（2026-10-26 网页版第 2 期），照电脑版 activity/deliver_activity.py：
     - 一排四颗：导出提料分单（下车间版，不含价格）/ 导出带价料单（没有看价权限就灰着，不说为什么）/ 导出生产任务单 /
       生成合同文书（去表单页；地址上带着 order_id 就按那一单预填，否则按库里最新建的那一单，那一句写在底栏）；
     - 导出历史（files 里 doc_kind='export' 的登记，新的在前）；双击或右键「下载」取回那一份；文件那一格悬停是云端状态（数据）；
       能多选（Ctrl / Shift、方向键、Ctrl+A），右键还有复制「X」/ 复制整行、全选、问 AI（2026-11-05 网页版对齐，同电脑版
       install_row_menu(label="导出记录")），Ctrl+C 一行复制那一格、几行复制整行；
     - 底下一行：动作的结果，与「没有导出记录。」这种事实。
     三条导出都是**全库导出**，不按单分。数与字都是服务端照电脑版同一份（bll/exports_flow.py）给的。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { useSelection } from '../composables/selection'
import type { DeliverPayload, DeliverRow, ExportResult, JobStarted } from '../deliverTypes'
import { downloadExport } from '../exportFiles'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { go } from '../router'
import { can } from '../session'
import { notice } from '../shell/notice'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'
import type { MenuEntry } from '../types'
import { isBuilt } from './registry'

const route = useRoute()
const payload = ref<DeliverPayload | null>(null)
const result = ref('')
const bad = ref(false)
const busy = ref(false)
const menu = ref({ open: false, x: 0, y: 0, id: null as number | null, ids: [] as number[], cell: '' })
let job: JobHandle | null = null
let transfer = ''

const rows = computed(() => payload.value?.rows ?? [])
const sel = useSelection<number>(() => rows.value.map((r) => r.id))
// 文件那一格（第三格）的悬停是这份文件在云端的状态（数据；同电脑版 item_data_tip(history_cloud)）
const tableRows = computed(() => rows.value.map((r) => ({ id: r.id, values: r.values, tips: ['', '', r.cloud] })))
const orderId = computed(() => {
  const n = Number(route.query.order_id)
  return Number.isInteger(n) && n > 0 ? n : null
})
const note = computed(() => payload.value?.note ?? '')

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

async function load() {
  try {
    const q = orderId.value !== null ? `?order_id=${orderId.value}` : ''
    payload.value = await api<DeliverPayload>(`deliver${q}`)
    sel.keep()
  } catch (err) {
    say(errorText(err), true)
  }
}

function finish() {
  busy.value = false
  job = null
  if (transfer) endTransfer(transfer)
  transfer = ''
}

async function runExport(what: 'plain' | 'priced' | 'sheets') {
  if (busy.value) return
  busy.value = true
  say(zh.result.exporting)
  transfer = startTransfer()
  reportTransfer(transfer, 0, -1, '', zh.data.verbExport)
  try {
    const started = await api<JobStarted>('deliver/export', { method: 'POST', body: { what } })
    job = followJob<ExportResult>(started.job_id, {
      done: (r) => {
        finish()
        say(r?.said || '', !r?.ok)
        if (r?.ok) void load()
      },
      error: (message) => {
        finish()
        say(message, true)
      },
    })
  } catch (err) {
    finish()
    say(errorText(err), true)
  }
}

function openContract() {
  const said = payload.value?.contract.said ?? ''
  const oid = payload.value?.contract.order_id ?? null
  const params: Record<string, unknown> = { form_key: 'contract' }
  if (oid !== null) params.order_id = oid
  if (said) notice(said)
  go('form', params)
}

async function download(row: DeliverRow | undefined) {
  if (!row) return
  try {
    await downloadExport(row.id, row.name)
  } catch (err) {
    say(errorText(err), true)
  }
}

function rowOf(id: number | null): DeliverRow | undefined {
  return id === null ? undefined : rows.value.find((r) => r.id === id)
}

/** 右键：点在没选中的那一行上先选它；点在空白处不动选中（同电脑版）。「下载」讲点着的那一行，空白处只在正好选着一行时讲它 */
function onMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) sel.ensure(id)
  const ids = rows.value.map((r) => r.id).filter((i) => sel.selected.value.includes(i))
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, id: id ?? (ids.length === 1 ? ids[0] : null), ids,
    cell: cellTextAt(ev) }
}

const menuItems = computed<MenuEntry[]>(() => {
  const row = rowOf(menu.value.id)
  const n = menu.value.ids.length
  const [copyLabel] = copyLabels(n, false)
  const items: MenuEntry[] = [
    { key: 'download', label: zh.name.download, disabled: !row },
    { key: 'sep1', label: '', divider: true },
    copyCellEntry(menu.value.cell),
    { key: 'copy', label: copyLabel, disabled: !n },
    { key: 'sep2', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !rows.value.length },
  ]
  if (isBuilt('chat') && can('chat')) items.push({ key: 'sep3', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !n })
  return items
})

async function onMenuPick(key: string) {
  const ids = menu.value.ids
  if (key === 'download') {
    const row = rowOf(menu.value.id)
    if (row) await download(row)
  } else if (key === 'copycell') say(await copyCell(menu.value.cell))
  else if (key === 'copy') {
    const [, what] = copyLabels(ids.length, false)
    say(await copyText(ids.map((i) => rowOf(i)?.values.join('\t') ?? '').join('\n'), what))
  } else if (key === 'all') sel.selectAll()
  // 问 AI：导出记录那几行没有电脑版认得出的标识格，问句只说几条（同电脑版 default_question）
  else if (key === 'ask') void askAi({ kind: 'table', table: 'export_log', rows: ids.map(() => ({})) })
}

onMounted(() => void load())
onBeforeUnmount(() => {
  job?.close()
  if (transfer) endTransfer(transfer)
})
</script>

<template>
  <div class="page-root deliver">
    <header class="head">
      <h1 class="page-title">{{ zh.name.deliver }}</h1>
    </header>

    <div class="keys">
      <a-button type="primary" :disabled="busy" @click="runExport('plain')">{{ zh.name.exportPlain }}</a-button>
      <a-button :disabled="busy || !payload?.can_price" @click="runExport('priced')">{{ zh.name.exportPriced }}</a-button>
      <a-button :disabled="busy" @click="runExport('sheets')">{{ zh.name.exportSheets }}</a-button>
      <a-button :disabled="!payload" @click="openContract">{{ zh.name.contractForm }}</a-button>
    </div>

    <div class="caption">{{ zh.name.exportHistory }}</div>
    <div class="table">
      <DetailsTable :columns="payload?.columns ?? []" :rows="tableRows" :selected="sel.selected.value" arrows
                    @pick="(id: number, ev: MouseEvent) => sel.click(id, ev)" @open="(id: number) => download(rowOf(id))"
                    @menu="(ev: MouseEvent, id: number | null) => onMenu(ev, id)" @clear="sel.clear()"
                    @selectall="sel.selectAll()" @copied="(s: string) => say(s)" />
    </div>

    <div class="note" data-kind="data">{{ note }}</div>
    <div class="result-line" :class="{ bad }" role="status">{{ result }}</div>

    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menuItems"
                 @pick="onMenuPick" @close="menu.open = false" />
  </div>
</template>

<style scoped>
.deliver {
  height: 100%;
  box-sizing: border-box;
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.page-title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
  flex: 1;
}

.keys {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.caption {
  color: var(--text-secondary);
  font-weight: 600;
}

.table {
  flex: 1;
  min-height: 0;
}

.note {
  min-height: 1.5em;
  color: var(--text-secondary);
}
</style>
