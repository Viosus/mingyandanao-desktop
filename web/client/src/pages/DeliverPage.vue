<!-- 交付页（2026-10-26 网页版第 2 期），照电脑版 activity/deliver_activity.py：
     - 一排四颗：导出提料分单（下车间版，不含价格）/ 导出带价料单（没有看价权限就灰着，不说为什么）/ 导出生产任务单 /
       生成合同文书（去表单页；地址上带着 order_id 就按那一单预填，否则按库里最新建的那一单，那一句写在底栏）；
     - 导出历史（files 里 doc_kind='export' 的登记，新的在前）；双击或右键「下载」取回那一份；文件那一格悬停是云端状态（数据）；
     - 底下一行：动作的结果，与「没有导出记录。」这种事实。
     三条导出都是**全库导出**，不按单分。数与字都是服务端照电脑版同一份（bll/exports_flow.py）给的。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorText } from '../api'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import { copyText } from '../composables/copy'
import type { DeliverPayload, DeliverRow, ExportResult, JobStarted } from '../deliverTypes'
import { downloadExport } from '../exportFiles'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { go } from '../router'
import { notice } from '../shell/notice'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'
import type { MenuEntry } from '../types'

const route = useRoute()
const payload = ref<DeliverPayload | null>(null)
const result = ref('')
const bad = ref(false)
const busy = ref(false)
const selected = ref<number[]>([])
const menu = ref({ open: false, x: 0, y: 0, id: null as number | null })
let job: JobHandle | null = null
let transfer = ''

const rows = computed(() => payload.value?.rows ?? [])
const tableRows = computed(() => rows.value.map((r) => ({ id: r.id, values: r.values })))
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

function onPick(id: number) {
  selected.value = [id]
}

function onMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) selected.value = [id]
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, id }
}

const menuItems = computed<MenuEntry[]>(() => {
  const row = rowOf(menu.value.id)
  return [
    { key: 'download', label: zh.name.download, disabled: !row },
    { key: 'copy', label: zh.name.copyRow, disabled: !row },
  ]
})

async function onMenuPick(key: string) {
  const row = rowOf(menu.value.id)
  if (!row) return
  if (key === 'download') await download(row)
  else if (key === 'copy') say(await copyText(row.values.join('\t'), zh.data.copyRowWhat))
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
      <DetailsTable :columns="payload?.columns ?? []" :rows="tableRows" :selected="selected"
                    @pick="(id: number) => onPick(id)" @open="(id: number) => download(rowOf(id))"
                    @menu="(ev: MouseEvent, id: number | null) => onMenu(ev, id)" @clear="selected = []" />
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
