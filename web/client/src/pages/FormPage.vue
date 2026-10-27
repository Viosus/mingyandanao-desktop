<!-- 表单页（2026-10-26 网页版第 2 期），照电脑版 activity/form_activity.py + form_flow.py + ui/widgets/chat_form.FormCard：
     地址 #/form?form_key=contract&order_id=N（电脑版的参数名 form 也认）；没点名哪一单时服务端按库里最新录入的那一单预填并说出来。
     - 头上那一句：开了哪张、按哪一单、哪几项带不出来（结果）；
     - 「从文件读出来的信息」：这一单每份文件读出了什么，默认收起，「展开」「收起」；
     - 分组 + 每一格：名字（必填 / 建议填只加粗，不写「（必填）」）、编辑器（哪一格挂月历由服务端照
       bll/widgets/date_kind.looks_like_date 判：只能点月历的、能手敲框尾有月历的）、带不出来的那一格底下一句为什么；
     - 「载入上次」（有草稿才摆）/「保存草稿」/「生成」/「取消」；按「生成」先自检必填（缺了逐项说、不生成），
       过了弹确认窗把终值原样回显（铁律 2），点「确认执行」才在后台出单据；出成了列出文件、能下载。
     出成了 / 没出成 / 取消了，表单就锁住（同电脑版：按钮收起、格子只读）。字全是服务端照电脑版同一份给的或在 locale 里（名字）。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorText } from '../api'
import DateText from '../components/DateText.vue'
import type { ConfirmPayload, ExportResult, FormFieldJson, FormPayload, JobStarted, ProductJson } from '../deliverTypes'
import { downloadExport } from '../exportFiles'
import { followJob, type JobHandle } from '../jobs'
import { zh } from '../locale/zh-CN'
import { endTransfer, reportTransfer, startTransfer } from '../shell/progress'

const route = useRoute()
const payload = ref<FormPayload | null>(null)
const values = reactive<Record<string, string>>({})
const draftLine = ref('')
const loadError = ref('')
const problem = ref('')
const result = ref('')
const bad = ref(false)
const busy = ref(false)
const locked = ref(false)
const expanded = ref(false)
const products = ref<ProductJson[]>([])
const confirming = ref<{ title: string; lines: string[] } | null>(null)
const resultLine = ref<HTMLElement | null>(null)
let job: JobHandle | null = null
let transfer = ''
let seq = 0

const formKey = computed(() => String(route.query.form_key || route.query.form || 'contract'))
const orderId = computed(() => {
  const n = Number(route.query.order_id)
  return Number.isInteger(n) && n > 0 ? n : null
})
const fields = computed<FormFieldJson[]>(() => (payload.value?.groups ?? []).flatMap((g) => g.fields))
const readout = computed(() => payload.value?.readout ?? null)

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

async function load() {
  const mine = ++seq
  job?.close()
  payload.value = null
  loadError.value = ''
  problem.value = ''
  locked.value = false
  products.value = []
  confirming.value = null
  expanded.value = false
  say('')
  for (const key of Object.keys(values)) delete values[key]
  try {
    const q = orderId.value !== null ? `?order_id=${orderId.value}` : ''
    const got = await api<FormPayload>(`forms/${encodeURIComponent(formKey.value)}${q}`)
    if (mine !== seq) return
    payload.value = got
    draftLine.value = got.draft.line
    for (const f of got.groups.flatMap((g) => g.fields)) values[f.key] = f.value
  } catch (err) {
    if (mine === seq) loadError.value = errorText(err)
  }
}

function body() {
  return { order_id: payload.value?.order_id ?? null, values: { ...values } }
}

function loadDraft() {
  const draft = payload.value?.draft.values ?? {}
  for (const f of fields.value) {
    if (f.editor === 'readonly') continue
    if (Object.prototype.hasOwnProperty.call(draft, f.key)) values[f.key] = String(draft[f.key] ?? '')
  }
}

async function saveDraft() {
  try {
    const got = await api<{ draft_line: string }>(`forms/${encodeURIComponent(formKey.value)}/draft`,
      { method: 'POST', body: body() })
    draftLine.value = got.draft_line
    problem.value = ''
  } catch (err) {
    problem.value = errorText(err)
  }
}

async function submit() {
  try {
    const got = await api<ConfirmPayload>(`forms/${encodeURIComponent(formKey.value)}/confirm`,
      { method: 'POST', body: body() })
    if (got.problem) {
      problem.value = got.problem
      return
    }
    problem.value = ''
    confirming.value = { title: got.title || '', lines: got.lines || [] }
  } catch (err) {
    problem.value = errorText(err)
  }
}

function lock(text: string, isBad = false) {
  locked.value = true
  say(text, isBad)
  // 结果那一行在表单最底下：滚过去（出成了的文件就列在它下面）
  void nextTick(() => resultLine.value?.scrollIntoView({ block: 'start' }))
}

function finish() {
  busy.value = false
  job = null
  if (transfer) endTransfer(transfer)
  transfer = ''
}

async function decide(approved: boolean) {
  confirming.value = null
  if (!approved) {
    lock(payload.value?.declined || '')
    return
  }
  busy.value = true
  say(zh.result.generating)
  transfer = startTransfer()
  reportTransfer(transfer, 0, -1, payload.value?.title || '', zh.data.verbGenerate)
  try {
    const started = await api<JobStarted>(`forms/${encodeURIComponent(formKey.value)}/generate`,
      { method: 'POST', body: body() })
    job = followJob<ExportResult>(started.job_id, {
      done: (r) => {
        finish()
        products.value = r?.files ?? []
        lock(r?.said || '', !r?.ok)
      },
      error: (message) => {
        finish()
        lock(message, true)
      },
    })
  } catch (err) {
    finish()
    say(errorText(err), true)
  }
}

function cancel() {
  lock(payload.value?.cancelled || '')
}

async function download(p: ProductJson) {
  if (p.id === null) return
  try {
    await downloadExport(p.id, p.name)
  } catch (err) {
    say(errorText(err), true)
  }
}

function optionsOf(f: FormFieldJson) {
  return f.options.map((o) => ({ value: o }))
}

watch(() => [formKey.value, orderId.value] as const, () => void load(), { immediate: true })
onBeforeUnmount(() => {
  job?.close()
  if (transfer) endTransfer(transfer)
})
</script>

<template>
  <div class="page-root form-page">
    <header class="head">
      <h1 class="page-title">{{ zh.name.form }}</h1>
    </header>
    <div v-if="loadError" class="result-line bad" role="status">{{ loadError }}</div>

    <div v-if="payload" class="scroll">
      <section class="card panel">
        <h2 class="form-title">{{ payload.title }}</h2>
        <div class="opened" data-kind="data">{{ payload.opened }}</div>
        <div v-if="draftLine" class="draft-line" data-kind="data">{{ draftLine }}</div>

        <div v-if="readout" class="readout">
          <div class="readout-head">
            <span class="readout-caption" data-kind="data">{{ readout.caption }}</span>
            <a-button v-if="readout.entries.length" size="small" @click="expanded = !expanded">
              {{ expanded ? zh.name.collapse : zh.name.expand }}
            </a-button>
          </div>
          <div v-if="expanded" class="readout-body">
            <div v-for="(e, i) in readout.entries" :key="i" class="readout-entry">
              <div class="readout-file" :class="{ unparsed: !e.parsed }" data-kind="data">{{ e.title }}</div>
              <div v-if="e.reason" class="readout-reason" data-kind="data">{{ e.reason }}</div>
              <div v-for="(r, j) in e.rows" :key="j" class="readout-row" :class="{ blank: r.blank }" data-kind="data">
                {{ r.text }}
              </div>
            </div>
          </div>
        </div>

        <template v-for="(g, gi) in payload.groups" :key="gi">
          <div v-if="g.caption" class="group-caption">{{ g.caption }}</div>
          <div v-for="f in g.fields" :key="f.key" class="field">
            <label class="field-label" :class="{ emphasis: f.emphasis }" :for="`field-${f.key}`">{{ f.label }}</label>
            <a-auto-complete v-if="f.editor === 'choice'" :id="`field-${f.key}`" v-model:value="values[f.key]"
                             :options="optionsOf(f)" :filter-option="false" :disabled="locked" allow-clear
                             :placeholder="zh.data.notProvided" :aria-label="f.label" />
            <a-textarea v-else-if="f.editor === 'multiline'" :id="`field-${f.key}`" v-model:value="values[f.key]"
                        :auto-size="{ minRows: 3, maxRows: 8 }" :disabled="locked"
                        :placeholder="values[f.key] ? '' : zh.data.notProvided" :aria-label="f.label" />
            <a-date-picker v-else-if="f.editor === 'date'" :id="`field-${f.key}`" class="date-input"
                           :value="values[f.key] || undefined" value-format="YYYY-MM-DD" :input-read-only="true"
                           :disabled="locked" :placeholder="zh.data.notProvided" :aria-label="f.label"
                           @update:value="(v: unknown) => (values[f.key] = typeof v === 'string' ? v : '')" />
            <DateText v-else-if="f.editor === 'date_text'" :id="`field-${f.key}`" v-model:value="values[f.key]"
                      :label="f.label" :disabled="locked" :placeholder="zh.data.notProvided" />
            <a-input v-else :id="`field-${f.key}`" v-model:value="values[f.key]"
                     :readonly="f.editor === 'readonly'" :disabled="locked && f.editor !== 'readonly'"
                     :placeholder="zh.data.notProvided" :aria-label="f.label" />
            <div v-if="f.missing" class="field-missing" data-kind="data">{{ f.missing }}</div>
          </div>
        </template>

        <div v-if="problem" class="result-line bad" role="status">{{ problem }}</div>

        <div v-if="!locked" class="keys">
          <a-button v-if="draftLine" :disabled="busy" @click="loadDraft">{{ zh.name.loadDraft }}</a-button>
          <span class="spacer" />
          <a-button :disabled="busy" @click="saveDraft">{{ zh.name.saveDraft }}</a-button>
          <a-button type="primary" :disabled="busy" @click="submit">{{ zh.name.generate }}</a-button>
          <a-button :disabled="busy" @click="cancel">{{ zh.name.cancel }}</a-button>
        </div>

        <div ref="resultLine" class="result-line result" :class="{ bad }" role="status">{{ result }}</div>
        <ul v-if="products.length" class="products">
          <li v-for="(p, i) in products" :key="i">
            <span class="product-name" data-kind="data">{{ p.name }}</span>
            <a-button size="small" :disabled="p.id === null" @click="download(p)">{{ zh.name.download }}</a-button>
          </li>
        </ul>
      </section>
    </div>

    <a-modal :open="!!confirming" :title="confirming?.title" :width="520" centered :mask-closable="false"
             :footer="null" @cancel="decide(false)">
      <div class="confirm-caption">{{ zh.name.writeContent }}</div>
      <pre class="confirm-lines" data-kind="data">{{ (confirming?.lines ?? []).join('\n') }}</pre>
      <div class="confirm-keys">
        <a-button type="primary" @click="decide(true)">{{ zh.name.confirmRun }}</a-button>
        <a-button autofocus @click="decide(false)">{{ zh.name.cancel }}</a-button>
      </div>
    </a-modal>
  </div>
</template>

<style scoped>
.form-page {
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
}

.page-title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
}

.scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.card {
  max-width: 760px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  background: var(--bg-card);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-card);
}

.form-title {
  margin: 0;
  font-size: 1.125rem;
  font-weight: 600;
}

.opened,
.draft-line {
  color: var(--text-secondary);
  white-space: pre-wrap;
}

.readout {
  padding: 8px 10px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-panel);
  background: var(--bg-panel);
}

.readout-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.readout-caption {
  flex: 1;
}

.readout-body {
  margin-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.readout-file {
  font-weight: 600;
}

.readout-file.unparsed,
.readout-reason {
  color: var(--text-secondary);
}

.readout-row.blank {
  color: var(--text-hint);
}

.group-caption {
  margin-top: 6px;
  font-weight: 600;
  color: var(--text-secondary);
}

.field {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.field-label.emphasis {
  font-weight: 600;
}

.field-missing {
  color: var(--state-warn);
}

.date-input {
  width: 100%;
}

.keys {
  display: flex;
  gap: 8px;
  align-items: center;
}

.spacer {
  flex: 1;
}

.result {
  white-space: pre-wrap;
}

.products {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.products li {
  display: flex;
  align-items: center;
  gap: 8px;
}

.product-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.confirm-caption {
  color: var(--text-secondary);
  margin-bottom: 4px;
}

.confirm-lines {
  margin: 0 0 16px;
  padding: 8px 10px;
  max-height: 50vh;
  overflow: auto;
  white-space: pre-wrap;
  font-family: inherit;
  background: var(--bg-panel);
  border-radius: var(--radius-button);
}

.confirm-keys {
  display: flex;
  gap: 8px;
}
</style>
