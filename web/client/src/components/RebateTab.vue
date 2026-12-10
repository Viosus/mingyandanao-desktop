<!-- 资源页文件夹「返利明细」页签（2026-12-07 用户第 6 条），照电脑版 activity/rebate_tab.py：
     那张返利审批表能改、能下载、能打印。带出什么、几格怎么算、人改了存哪儿都是服务端照 bll/rebate_form 给的：
     - 进这个页签才读（`GET resources/folder/<单>/rebate`），改一格停一会儿存整张（`POST`），交回重算过的那一张（结算面积、返利总计、合计）；
     - 「照合同重新带出」先问一句（服务端给的问句，只留问题），扔掉改过的那一张；「加一行」「删掉选中的行」；
     - 「下载」= 服务端照眼前这一张（含还没存的）渲成 xlsx 交回来；「打印」= 服务端拼好的那份打印用的 HTML 在一个隐藏的框里交给浏览器打印。
     没有看价权限这个页签根本不摆（服务端 `folder_tabs.rebate_open`）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { api, errorText } from '../api'
import { askConfirm } from '../dialogs'
import { downloadSource } from '../files'
import { zh } from '../locale/zh-CN'

interface RebateRow {
  product: string
  height: string
  width: string
  qty: string
  contract_price: string
  rebate_price: string
  area: string
  total: string
}
interface RebateState {
  customer: string
  project: string
  rows: RebateRow[]
  edited: boolean
  note: string
  said: string
  totals: { qty: string; area: string; total: string }
  totals_line: string
  columns: string[]
  editable: string[]
  texts: Record<string, string>
  printable: string
}

/** 表上八列对应的格（结算面积、返利总计是算出来的、不能改） */
const KEYS: (keyof RebateRow)[] = ['product', 'height', 'width', 'qty', 'area', 'contract_price', 'rebate_price', 'total']
const SAVE_DELAY_MS = 800

const props = defineProps<{ orderId: number }>()
const emit = defineEmits<{ (e: 'said', text: string, bad: boolean): void }>()

const data = ref<RebateState | null>(null)
const picked = ref<Set<number>>(new Set())
let timer: ReturnType<typeof setTimeout> | null = null
let saving = false
let dirty = false
let seq = 0

/** 表下面那一行合计（数据）：服务端照 bll/rebate_form.totals_line 拼好交来，存完一次换一次 */
const totalsLine = computed(() => data.value?.totals_line || '')

async function load() {
  const my = ++seq
  try {
    const r = await api<RebateState>(`resources/folder/${props.orderId}/rebate`)
    if (my !== seq) return
    data.value = r
    picked.value = new Set()
  } catch (err) {
    if (my === seq) emit('said', errorText(err), true)
  }
}

watch(() => props.orderId, () => {
  void flush()
  void load()
}, { immediate: true })

onBeforeUnmount(() => void flush())

function body() {
  const d = data.value
  if (!d) return null
  return {
    customer: d.customer, project: d.project,
    rows: d.rows.map((r) => ({ product: r.product, height: r.height, width: r.width, qty: r.qty,
                               contract_price: r.contract_price, rebate_price: r.rebate_price })),
  }
}

function changed() {
  dirty = true
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => void save(), SAVE_DELAY_MS)
}

async function flush() {
  if (timer) {
    clearTimeout(timer)
    timer = null
  }
  if (dirty) await save()
}

/** 存整张；存的时候又改了就接着再存（一次只存一趟） */
async function save() {
  const b = body()
  if (!b || !dirty) return
  if (saving) {
    changed()
    return
  }
  saving = true
  dirty = false
  const forOrder = props.orderId
  try {
    const r = await api<RebateState>(`resources/folder/${forOrder}/rebate`, { method: 'POST', body: b })
    if (forOrder !== props.orderId || !data.value) return
    // 只换算出来的那几格与合计（人此刻可能还在改别的格，别把他刚打的字盖回去）
    r.rows.forEach((row, i) => {
      const mine = data.value?.rows[i]
      if (mine) {
        mine.area = row.area
        mine.total = row.total
      }
    })
    data.value.totals = r.totals
    data.value.totals_line = r.totals_line
    data.value.edited = true
    data.value.note = r.note
  } catch (err) {
    dirty = true
    emit('said', errorText(err), true)
  } finally {
    saving = false
  }
}

function edit(i: number, key: keyof RebateRow, value: string) {
  const row = data.value?.rows[i]
  if (!row || key === 'area' || key === 'total') return
  row[key] = value
  changed()
}

function editHead(key: 'customer' | 'project', value: string) {
  if (!data.value) return
  data.value[key] = value
  changed()
}

function addRow() {
  if (!data.value) return
  data.value.rows.push({ product: '', height: '', width: '', qty: '', contract_price: '', rebate_price: '', area: '', total: '' })
  changed()
}

function dropRows() {
  const d = data.value
  if (!d) return
  if (!picked.value.size) {
    emit('said', d.texts.no_rows_picked, true)
    return
  }
  d.rows = d.rows.filter((_r, i) => !picked.value.has(i))
  picked.value = new Set()
  changed()
}

function togglePick(i: number, ev: MouseEvent) {
  const next = new Set(ev.ctrlKey || ev.metaKey ? picked.value : [])
  if (next.has(i) && (ev.ctrlKey || ev.metaKey)) next.delete(i)
  else next.add(i)
  picked.value = next
}

async function rebuild() {
  const d = data.value
  if (!d) return
  if (d.edited && !(await askConfirm({ title: d.texts.rebuild, body: d.texts.rebuild_question, ok: d.texts.rebuild }))) return
  if (timer) clearTimeout(timer)
  dirty = false
  try {
    const r = await api<RebateState>(`resources/folder/${props.orderId}/rebate/rebuild`, { method: 'POST' })
    data.value = r
    picked.value = new Set()
    emit('said', r.said, false)
  } catch (err) {
    emit('said', errorText(err), true)
  }
}

/** 下载：服务端照眼前这一张（含还没存的）渲成 xlsx、交回暂存里的来源，再照预览那条老路取下来 */
async function download() {
  const b = body()
  if (!b) return
  try {
    const r = await api<{ source: string; name: string }>(`resources/folder/${props.orderId}/rebate/download`,
      { method: 'POST', body: b })
    await downloadSource(r.source, r.name)
  } catch (err) {
    emit('said', errorText(err), true)
  }
}

/** 打印：先存（服务端拼的打印 HTML 照存过的那一张），再在一个隐藏的框里交给浏览器打印 */
async function printNow() {
  await flush()
  let html = data.value?.printable || ''
  try {
    const r = await api<RebateState>(`resources/folder/${props.orderId}/rebate`)
    html = r.printable
  } catch (err) {
    emit('said', errorText(err), true)
    return
  }
  if (!html) return
  const frame = document.createElement('iframe')
  frame.style.position = 'fixed'
  frame.style.width = '0'
  frame.style.height = '0'
  frame.style.border = '0'
  document.body.appendChild(frame)
  const doc = frame.contentDocument
  if (!doc || !frame.contentWindow) {
    frame.remove()
    return
  }
  doc.open()
  doc.write(html)
  doc.close()
  frame.contentWindow.focus()
  frame.contentWindow.print()
  setTimeout(() => frame.remove(), 60_000)
}

defineExpose({ flush })
</script>

<template>
  <div class="rebate-tab">
    <div class="file-keys">
      <a-button :disabled="!data" @click="rebuild">{{ data?.texts.rebuild }}</a-button>
      <a-button :disabled="!data" @click="addRow">{{ data?.texts.add }}</a-button>
      <a-button :disabled="!data" @click="dropRows">{{ data?.texts.drop }}</a-button>
      <a-button :disabled="!data" @click="download">{{ data?.texts.download }}</a-button>
      <a-button :disabled="!data" @click="printNow">{{ data?.texts.print }}</a-button>
      <span class="gap" />
      <span class="note" data-kind="data">{{ data?.note || '' }}</span>
    </div>
    <div v-if="data" class="head">
      <label>{{ zh.name.rebateCustomer }}</label>
      <a-input :value="data.customer" @update:value="(v: string) => editHead('customer', v)" />
      <label>{{ zh.name.rebateProject }}</label>
      <a-input :value="data.project" @update:value="(v: string) => editHead('project', v)" />
    </div>
    <div class="table-wrap">
      <table v-if="data" class="rebate-table">
        <thead>
          <tr>
            <th v-for="c in data.columns" :key="c">{{ c }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, i) in data.rows" :key="i" :class="{ picked: picked.has(i) }" @click="togglePick(i, $event)">
            <td v-for="k in KEYS" :key="k" :class="{ num: k !== 'product', calc: k === 'area' || k === 'total' }">
              <span v-if="k === 'area' || k === 'total'" data-kind="data">{{ row[k] }}</span>
              <input v-else :value="row[k]" @click.stop @input="edit(i, k, ($event.target as HTMLInputElement).value)" />
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="note" data-kind="data">{{ totalsLine }}</div>
  </div>
</template>

<style scoped>
.rebate-tab {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
  flex: 1;
}

.file-keys,
.head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.head .ant-input {
  flex: 1;
  min-width: 120px;
}

.gap {
  flex: 1;
}

.note {
  color: var(--text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.table-wrap {
  flex: 1;
  min-height: 96px;
  overflow: auto;
}

.rebate-table {
  width: 100%;
  border-collapse: collapse;
}

.rebate-table th {
  text-align: left;
  font-weight: normal;
  color: var(--text-secondary);
  border-bottom: 1px solid var(--border-subtle);
  padding: 4px 6px;
  white-space: nowrap;
}

.rebate-table td {
  padding: 2px 4px;
  border-bottom: 1px solid var(--border-subtle);
}

.rebate-table td input {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid transparent;
  background: transparent;
  padding: 3px 4px;
  font: inherit;
  color: inherit;
}

.rebate-table td input:focus {
  border-color: var(--accent-primary);
  outline: none;
  background: var(--bg-card);
}

.rebate-table td.num input,
.rebate-table td.num span {
  text-align: right;
  display: block;
}

.rebate-table td.calc span {
  padding: 3px 4px;
}

.rebate-table tr.picked td {
  background: var(--table-sel);
}
</style>
