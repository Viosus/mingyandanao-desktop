<!-- 表单页里的一张表单（2026-11-05 从 pages/FormPage.vue 拆出来：表单页从此能叠几张，同电脑版 ui/widgets/chat_form.FormCard）。
     这一张的状态与做事的那几件（存草稿、自检必填、确认回显、后台出单据）都在 pages/formState.ts（页面之外，换页回来照旧）；
     这里只摆、只把人点的交过去。照电脑版：
     - 头上那一句：开了哪张、按哪一单、哪几项带不出来（结果）；
     - 「从文件读出来的信息」：这一单每份文件读出了什么，默认收起，「展开」「收起」；
     - 分组 + 每一格：名字（必填 / 建议填只加粗，不写「（必填）」）、编辑器（哪一格挂月历由服务端照
       bll/widgets/date_kind.looks_like_date 判：只能点月历的、能手敲框尾有月历的）、带不出来的那一格底下一句为什么；
     - 「载入上次」（有草稿才摆）/「保存草稿」/「生成」/「取消」；按「生成」先自检必填（缺了逐项说、不生成），
       过了弹确认窗把终值原样回显（铁律 2），点「确认执行」才在后台出单据；出成了列出文件、能下载。
     出成了 / 没出成 / 取消了，表单就锁住（同电脑版：按钮收起、格子只读）。字全是服务端照电脑版同一份给的或在 locale 里（名字）。 -->
<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { errorText } from '../api'
import DateText from './DateText.vue'
import type { FormFieldJson, ProductJson } from '../deliverTypes'
import { downloadExport } from '../exportFiles'
import { zh } from '../locale/zh-CN'
import { cancel, decide, loadDraft, saveDraft, submit, type FormEntry } from '../pages/formState'

const props = defineProps<{ entry: FormEntry }>()

const resultLine = ref<HTMLElement | null>(null)
const e = computed(() => props.entry)
const readout = computed(() => e.value.payload?.readout ?? null)

function scrollToResult() {
  // 结果那一行在表单最底下：滚过去（出成了的文件就列在它下面）
  void nextTick(() => resultLine.value?.scrollIntoView({ block: 'start' }))
}

function onDecide(approved: boolean) {
  void decide(e.value, approved, scrollToResult)
}

function onCancel() {
  cancel(e.value)
  scrollToResult()
}

async function download(p: ProductJson) {
  if (p.id === null) return
  try {
    await downloadExport(p.id, p.name)
  } catch (err) {
    e.value.result = errorText(err)
    e.value.bad = true
  }
}

function optionsOf(f: FormFieldJson) {
  return f.options.map((o) => ({ value: o }))
}
</script>

<template>
  <section class="card panel" :data-form-card="entry.id">
    <div v-if="entry.loadError" class="result-line bad" role="status">{{ entry.loadError }}</div>
    <template v-if="entry.payload">
      <h2 class="form-title">{{ entry.payload.title }}</h2>
      <div class="opened" data-kind="data">{{ entry.payload.opened }}</div>
      <div v-if="entry.draftLine" class="draft-line" data-kind="data">{{ entry.draftLine }}</div>

      <div v-if="readout" class="readout">
        <div class="readout-head">
          <span class="readout-caption" data-kind="data">{{ readout.caption }}</span>
          <a-button v-if="readout.entries.length" size="small" @click="entry.expanded = !entry.expanded">
            {{ entry.expanded ? zh.name.collapse : zh.name.expand }}
          </a-button>
        </div>
        <div v-if="entry.expanded" class="readout-body">
          <div v-for="(r, i) in readout.entries" :key="i" class="readout-entry">
            <div class="readout-file" :class="{ unparsed: !r.parsed }" data-kind="data">{{ r.title }}</div>
            <div v-if="r.reason" class="readout-reason" data-kind="data">{{ r.reason }}</div>
            <div v-for="(row, j) in r.rows" :key="j" class="readout-row" :class="{ blank: row.blank }" data-kind="data">
              {{ row.text }}
            </div>
          </div>
        </div>
      </div>

      <template v-for="(g, gi) in entry.payload.groups" :key="gi">
        <div v-if="g.caption" class="group-caption">{{ g.caption }}</div>
        <div v-for="f in g.fields" :key="f.key" class="field">
          <label class="field-label" :class="{ emphasis: f.emphasis }" :for="`field-${entry.id}-${f.key}`">{{ f.label }}</label>
          <a-auto-complete v-if="f.editor === 'choice'" :id="`field-${entry.id}-${f.key}`" v-model:value="entry.values[f.key]"
                           :options="optionsOf(f)" :filter-option="false" :disabled="entry.locked" allow-clear
                           :placeholder="zh.data.notProvided" :aria-label="f.label" />
          <a-textarea v-else-if="f.editor === 'multiline'" :id="`field-${entry.id}-${f.key}`" v-model:value="entry.values[f.key]"
                      :auto-size="{ minRows: 3, maxRows: 8 }" :disabled="entry.locked"
                      :placeholder="entry.values[f.key] ? '' : zh.data.notProvided" :aria-label="f.label" />
          <a-date-picker v-else-if="f.editor === 'date'" :id="`field-${entry.id}-${f.key}`" class="date-input"
                         :value="entry.values[f.key] || undefined" value-format="YYYY-MM-DD" :input-read-only="true"
                         :disabled="entry.locked" :placeholder="zh.data.notProvided" :aria-label="f.label"
                         @update:value="(v: unknown) => (entry.values[f.key] = typeof v === 'string' ? v : '')" />
          <DateText v-else-if="f.editor === 'date_text'" :id="`field-${entry.id}-${f.key}`" v-model:value="entry.values[f.key]"
                    :label="f.label" :disabled="entry.locked" :placeholder="zh.data.notProvided" />
          <a-input v-else :id="`field-${entry.id}-${f.key}`" v-model:value="entry.values[f.key]"
                   :readonly="f.editor === 'readonly'" :disabled="entry.locked && f.editor !== 'readonly'"
                   :placeholder="zh.data.notProvided" :aria-label="f.label" />
          <div v-if="f.missing" class="field-missing" data-kind="data">{{ f.missing }}</div>
        </div>
      </template>

      <div v-if="entry.problem" class="result-line bad" role="status">{{ entry.problem }}</div>

      <div v-if="!entry.locked" class="keys">
        <a-button v-if="entry.draftLine" :disabled="entry.busy" @click="loadDraft(entry)">{{ zh.name.loadDraft }}</a-button>
        <span class="spacer" />
        <a-button :disabled="entry.busy" @click="saveDraft(entry)">{{ zh.name.saveDraft }}</a-button>
        <a-button type="primary" :disabled="entry.busy" @click="submit(entry)">{{ zh.name.generate }}</a-button>
        <a-button :disabled="entry.busy" @click="onCancel">{{ zh.name.cancel }}</a-button>
      </div>

      <div ref="resultLine" class="result-line result" :class="{ bad: entry.bad }" role="status">{{ entry.result }}</div>
      <ul v-if="entry.products.length" class="products">
        <li v-for="(p, i) in entry.products" :key="i">
          <span class="product-name" data-kind="data">{{ p.name }}</span>
          <a-button size="small" :disabled="p.id === null" @click="download(p)">{{ zh.name.download }}</a-button>
        </li>
      </ul>
    </template>

    <a-modal :open="!!entry.confirming" :title="entry.confirming?.title" :width="520" centered :mask-closable="false"
             :footer="null" @cancel="onDecide(false)">
      <div class="confirm-caption">{{ zh.name.writeContent }}</div>
      <pre class="confirm-lines" data-kind="data">{{ (entry.confirming?.lines ?? []).join('\n') }}</pre>
      <div class="confirm-keys">
        <a-button type="primary" @click="onDecide(true)">{{ zh.name.confirmRun }}</a-button>
        <a-button autofocus @click="onDecide(false)">{{ zh.name.cancel }}</a-button>
      </div>
    </a-modal>
  </section>
</template>

<style scoped>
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
