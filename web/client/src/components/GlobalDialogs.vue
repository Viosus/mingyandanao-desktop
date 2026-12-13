<!-- 问人的那几扇小窗（2026-10-26 网页版第 2 期），整个应用只摆一份（dialogs.ts）。
     问一句：问题 + 对象名，危险的动作缺省焦点在「取消」（同电脑版 ConfirmDialog）；填一格字 / 挑一项 / 几格表 / 一串字：
     窗上只有那几格的名字（铁律 12），回车 = 确定，Esc / 点遮罩 / 取消 = 没答。
     一串字（2026-12-12「订单号」那一窗）：一行一格，第一行标「订单号」、后面几行标「另记」，每一行「设为订单号」「删掉」，
     底下「加一个号」；号对不对由服务端判（`order_ops.set_order_numbers`），不对那一句照实说在结果行。 -->
<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { answer, dialog } from '../dialogs'
import { zh } from '../locale/zh-CN'

const text = ref('')
const choice = ref('')
const form = ref<Record<string, string>>({})
const list = ref<string[]>([])
const input = ref<{ focus: () => void } | null>(null)

const cur = computed(() => dialog.current)
const title = computed(() => cur.value?.ask.title || '')
const okText = computed(() => {
  const c = cur.value
  if (!c) return ''
  return ('ok' in c.ask && c.ask.ok) || zh.name.ok
})

watch(() => dialog.current, async (c) => {
  if (!c) return
  if (c.kind === 'text') text.value = c.ask.value || ''
  if (c.kind === 'choice') choice.value = c.ask.value || c.ask.options[0]?.key || ''
  if (c.kind === 'form') form.value = { ...c.ask.values }
  if (c.kind === 'list') list.value = c.ask.values.length ? [...c.ask.values] : ['']
  await nextTick()
  input.value?.focus()
})

/** 几格表里有该填（`required`）却空着的格子：「确定」灰着、回车不交 */
const okBlocked = computed(() => {
  const c = cur.value
  return c?.kind === 'form' && c.ask.fields.some((f) => f.required && !String(form.value[f.key] ?? '').trim())
})

function ok() {
  const c = cur.value
  if (!c || okBlocked.value) return
  if (c.kind === 'confirm') answer(true)
  else if (c.kind === 'text') {
    const got = text.value
    if (c.ask.password) text.value = ''        // 口令答完就不留在这一格里
    answer(got)
  } else if (c.kind === 'choice') answer(choice.value)
  else if (c.kind === 'list') answer([...list.value])
  else answer({ ...form.value })
}

/** 「订单号」那一窗：加一行 / 删一行 / 把一行挪到最上面（它就成了订单号） */
function addRow() {
  list.value.push('')
}

function dropRow(i: number) {
  list.value.splice(i, 1)
}

function firstRow(i: number) {
  if (i <= 0) return
  const [v] = list.value.splice(i, 1)
  list.value.unshift(v ?? '')
}

function cancel() {
  const c = cur.value
  if (!c) return
  if (c.kind === 'text' && c.ask.password) text.value = ''
  answer(c.kind === 'confirm' ? false : null)
}

function options(all: string[] | undefined, typed: string) {
  const t = (typed || '').trim().toLowerCase()
  return (all || []).filter((v) => !t || v.toLowerCase().includes(t)).slice(0, 50).map((v) => ({ value: v }))
}
</script>

<template>
  <a-modal :open="!!cur" :title="title" :width="cur?.kind === 'form' || cur?.kind === 'list' ? 460 : 420" centered
           :mask-closable="true" :footer="null" destroy-on-close @cancel="cancel">
    <template v-if="cur?.kind === 'confirm'">
      <p class="body" data-kind="data">{{ cur.ask.body }}</p>
    </template>
    <template v-else-if="cur?.kind === 'text'">
      <label class="field">
        <span class="label">{{ cur.ask.label }}</span>
        <a-input-password v-if="cur.ask.password" ref="input" v-model:value="text" :aria-label="cur.ask.label"
                          :visibility-toggle="false" autocomplete="off" @press-enter="ok" />
        <a-input v-else ref="input" v-model:value="text" :aria-label="cur.ask.label" @press-enter="ok" />
      </label>
    </template>
    <template v-else-if="cur?.kind === 'choice'">
      <p v-if="cur.ask.prompt" class="body" data-kind="data">{{ cur.ask.prompt }}</p>
      <a-select v-model:value="choice" class="wide" :options="cur.ask.options.map((o) => ({ value: o.key, label: o.label }))"
                :placeholder="cur.ask.title" :aria-label="cur.ask.prompt || cur.ask.title" show-search option-filter-prop="label" />
    </template>
    <template v-else-if="cur?.kind === 'list'">
      <div v-for="(_v, i) in list" :key="i" class="listRow">
        <span class="label" data-kind="data">{{ i === 0 ? cur.ask.firstTag : cur.ask.restTag }}</span>
        <a-input v-model:value="list[i]" :autofocus="i === 0" :aria-label="cur.ask.label" @press-enter="ok" />
        <a-button v-if="i > 0" size="small" @click="firstRow(i)">{{ cur.ask.first }}</a-button>
        <span v-else />
        <a-button size="small" @click="dropRow(i)">{{ cur.ask.drop }}</a-button>
      </div>
      <a-button size="small" class="addRow" @click="addRow">{{ cur.ask.add }}</a-button>
    </template>
    <template v-else-if="cur?.kind === 'form'">
      <label v-for="(f, i) in cur.ask.fields" :key="f.key" class="field">
        <span class="label">{{ f.check ? '' : f.label }}</span>
        <a-checkbox v-if="f.check" :checked="form[f.key] === '1'" :aria-label="f.label"
                    @change="(e: { target: { checked: boolean } }) => (form[f.key] = e.target.checked ? '1' : '')">
          {{ f.label }}
        </a-checkbox>
        <a-date-picker v-else-if="f.date" :value="form[f.key] || undefined" class="wide" value-format="YYYY-MM-DD"
                       :placeholder="f.label" :aria-label="f.label" @change="(v: unknown) => (form[f.key] = typeof v === 'string' ? v : '')" />
        <a-auto-complete v-else-if="f.options" v-model:value="form[f.key]" class="wide" :autofocus="i === 0"
                         :options="options(f.options, form[f.key])" :aria-label="f.label" />
        <a-input v-else v-model:value="form[f.key]" :autofocus="i === 0" :aria-label="f.label" @press-enter="ok" />
      </label>
    </template>
    <div class="keys">
      <a-button :autofocus="cur?.kind === 'confirm'" @click="cancel">
        {{ (cur?.kind === 'confirm' && cur.ask.cancel) || zh.name.cancel }}
      </a-button>
      <a-button type="primary" :danger="cur?.kind === 'confirm' && !!cur.ask.danger" :disabled="okBlocked" @click="ok">{{ okText }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.body {
  margin: 8px 0 16px;
  white-space: pre-wrap;
}

.field {
  display: grid;
  grid-template-columns: 6em 1fr;
  align-items: center;
  gap: 8px;
  margin: 8px 0;
}

.label {
  color: var(--text-secondary);
}

.wide {
  width: 100%;
}

.listRow {
  display: grid;
  grid-template-columns: 4em 1fr auto auto;
  align-items: center;
  gap: 8px;
  margin: 8px 0;
}

.addRow {
  margin-top: 4px;
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}
</style>
