<!-- 双端同步的清单窗（2026-10-26 网页版第 2 期），照电脑版 ui/widgets/brain/customer_sync_dialog.CustomerSyncDialog：
     读好的两边摆成五个页签（没有内容的藏起来），人认「可能是同一家」、勾要建 / 要补的、选两边不一样的格子用哪边，点「同步」才写。
     这扇窗**一个字都不写**：认一对就让服务端拿同一份快照重算（`POST api/customer_sync/decide`），勾选与选择记在这里、
     每动一下问一次「照现在的会写多少」（`totals`）；点「同步」把勾选与选择交给客户页（`sync`），由它起写的那一段；
     「取消」、Esc、点遮罩 = `cancel`（一个都不写）。
     「可能是同一家」那一页只增不减（服务端记着摆过的每一对）：认过的留在原处、改得回来；已经不成问题、又没人认过的灰掉。
     页签名带条数、表头是名字、下拉项是名字；最上面那一行读到多少、最下面那一行会写多少，都是数据（铁律 12）。字全由服务端交。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, errorText } from '../api'
import type { SyncMeta, SyncRow, SyncTabKey, SyncView } from '../customerProfileTypes'

const props = defineProps<{ open: boolean; meta: SyncMeta | null }>()
const emit = defineEmits<{
  (e: 'sync', choices: { ticks: Record<string, boolean>; picks: Record<string, string> }): void
  (e: 'cancel'): void
  (e: 'failed', text: string): void
}>()

const view = ref<SyncView | null>(null)
const ticks = ref<Record<string, boolean>>({})
const picks = ref<Record<string, string>>({})
const totals = ref('')
const active = ref<SyncTabKey>('candidates')
const busy = ref(false)
const problem = ref('')
let viewSeq = 0
let totalsSeq = 0

const visibleTabs = computed(() => (view.value?.tabs ?? []).filter((t) => t.count > 0))
const heads = computed(() => props.meta?.heads)

function choices() {
  return { ticks: { ...ticks.value }, picks: { ...picks.value } }
}

function settleTab() {
  const keys = visibleTabs.value.map((t) => t.key)
  if (!keys.includes(active.value) && keys.length) active.value = keys[0]
}

async function loadView() {
  const mine = ++viewSeq
  problem.value = ''
  try {
    const v = await api<SyncView>('customer_sync/review', { method: 'POST', body: choices() })
    if (mine !== viewSeq) return
    view.value = v
    totals.value = v.totals
    const keys = v.tabs.filter((t) => t.count > 0).map((t) => t.key)
    active.value = keys[0] ?? 'candidates'
  } catch (err) {
    if (mine !== viewSeq) return
    emit('failed', errorText(err))
  }
}

watch(() => props.open, (open) => {
  if (open) {
    ticks.value = {}
    picks.value = {}
    view.value = null
    void loadView()
  } else {
    viewSeq++
    totalsSeq++
  }
}, { immediate: true })

async function decide(lid: number, sid: number, value: string) {
  if (busy.value) return
  busy.value = true
  const mine = ++viewSeq
  try {
    const v = await api<SyncView>('customer_sync/decide', { method: 'POST', body: { lid, sid, value, ...choices() } })
    if (mine !== viewSeq) return
    view.value = v
    totals.value = v.totals
    settleTab()
  } catch (err) {
    if (mine === viewSeq) problem.value = errorText(err)
  } finally {
    if (mine === viewSeq) busy.value = false
  }
}

async function refreshTotals() {
  const mine = ++totalsSeq
  try {
    const r = await api<{ totals: string }>('customer_sync/totals', { method: 'POST', body: choices() })
    if (mine === totalsSeq) totals.value = r.totals
  } catch (err) {
    if (mine === totalsSeq) problem.value = errorText(err)
  }
}

function ticked(row: SyncRow): boolean {
  return ticks.value[row.key] ?? Boolean(row.on)
}

function setTick(row: SyncRow, on: boolean) {
  ticks.value = { ...ticks.value, [row.key]: on }
  void refreshTotals()
}

function setPick(key: string, value: string) {
  const next = { ...picks.value }
  if (value) next[key] = value
  else delete next[key]
  picks.value = next
  void refreshTotals()
}

function sync() {
  if (busy.value) return
  emit('sync', choices())
}

function cancel() {
  emit('cancel')
}
</script>

<template>
  <a-modal :open="open" :title="meta?.title || ''" :width="1000" centered :footer="null" :mask-closable="!busy"
           @cancel="cancel">
    <div v-if="meta" class="sync">
      <div v-if="view" class="head" data-kind="data">{{ view.head }}</div>
      <a-tabs v-if="view" v-model:active-key="active" class="tabs">
        <a-tab-pane v-for="t in visibleTabs" :key="t.key" :tab="t.title">
          <div class="table-wrap">
            <table v-if="t.key === 'candidates'">
              <thead><tr><th v-for="h in heads?.candidates" :key="h">{{ h }}</th></tr></thead>
              <tbody>
                <tr v-for="c in view.candidates" :key="`${c.lid}:${c.sid}`" :class="{ off: !c.enabled }">
                  <td class="wrap" :title="c.local" data-kind="data">{{ c.local }}</td>
                  <td class="wrap" :title="c.server" data-kind="data">{{ c.server }}</td>
                  <td data-kind="data">{{ c.why }}</td>
                  <td class="pick">
                    <a-select :value="c.decision" :disabled="!c.enabled || busy" :options="meta.decisions.map((d) => ({ value: d.value, label: d.text }))"
                              :aria-label="heads?.candidates[3]" @change="(v: any) => decide(c.lid, c.sid, String(v ?? ''))" />
                  </td>
                </tr>
              </tbody>
            </table>
            <table v-else-if="t.key === 'server_only' || t.key === 'local_only' || t.key === 'changes'">
              <thead><tr><th v-for="h in heads?.[t.key]" :key="h">{{ h }}</th></tr></thead>
              <tbody>
                <tr v-for="r in view[t.key]" :key="r.key">
                  <td class="tick">
                    <a-checkbox :checked="ticked(r)" :aria-label="heads?.[t.key][0]"
                                @change="(e: any) => setTick(r, Boolean(e.target.checked))" />
                  </td>
                  <td v-for="(v, i) in r.cells" :key="i" class="wrap" :title="v" data-kind="data">{{ v }}</td>
                </tr>
              </tbody>
            </table>
            <table v-else>
              <thead><tr><th v-for="h in heads?.conflicts" :key="h">{{ h }}</th></tr></thead>
              <tbody>
                <tr v-for="r in view.conflicts" :key="r.key">
                  <td v-for="(v, i) in r.cells" :key="i" class="wrap" :title="v" data-kind="data">{{ v }}</td>
                  <td class="pick">
                    <a-select :value="picks[r.key] || ''" :options="meta.picks.map((p) => ({ value: p.value, label: p.text }))"
                              :aria-label="heads?.conflicts[7]" @change="(v: any) => setPick(r.key, String(v ?? ''))" />
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </a-tab-pane>
      </a-tabs>
      <div v-if="view" class="totals" data-kind="data">{{ totals }}</div>
      <p v-if="problem" class="problem" role="status" data-kind="data">{{ problem }}</p>
      <div class="keys">
        <a-button @click="cancel">{{ meta.cancel }}</a-button>
        <a-button type="primary" :disabled="!view || busy" @click="sync">{{ meta.sync }}</a-button>
      </div>
    </div>
  </a-modal>
</template>

<style scoped>
.sync {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 420px;
}

.head,
.totals {
  white-space: pre-wrap;
  user-select: text;
}

.totals {
  color: var(--text-secondary);
}

.table-wrap {
  max-height: 52vh;
  overflow: auto;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  background: var(--bg-panel);
}

table {
  width: 100%;
  border-collapse: collapse;
}

th {
  position: sticky;
  top: 0;
  z-index: 1;
  padding: 6px 8px;
  border-bottom: 1px solid var(--border-card);
  background: var(--table-header);
  color: var(--text-secondary);
  font-weight: 500;
  text-align: left;
  white-space: nowrap;
}

td {
  padding: 6px 8px;
  vertical-align: top;
  border-bottom: 1px solid var(--border-card);
}

tbody tr:nth-child(even) {
  background: var(--table-rowAlt);
}

tr.off td {
  color: var(--text-faint);
}

.wrap {
  white-space: pre-wrap;
  word-break: break-word;
  user-select: text;
}

.tick {
  width: 1%;
  text-align: center;
}

.pick {
  width: 150px;
}

.pick :deep(.ant-select) {
  width: 140px;
}

.problem {
  margin: 0;
  color: var(--state-warn);
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
