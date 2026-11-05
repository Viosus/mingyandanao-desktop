<!-- 知识库「AI 规矩」「公司知识」「行业通识」的编辑小窗（2026-10-27 网页版第 7 期），照电脑版 activity/knowledge_pages_panel.py 的
     编辑区（2026-10-20 起点一行 / 「新增」才开的小窗）：标题、适用、版式（勾选的几种，「都适用」单独一格）、阶段、类型、级别、归属、
     客户、命中词、正文；规则那边阶段与级别由 AI 判（2026-10-08）、客户与命中词不填。选项、能不能改、正文下面程序读到的那一句、
     「正在改」那一行、历史版本、冲突那个框都由服务端 `bll/knowledge/maintain` 交（电脑版同一份）。存是后台任务（规则要先让 AI 定阶段）。
     冲突那个框里「对照着改」开两栏的对照窗（电脑版 activity/rule_conflict_window.py）：左这一条、右跟它打架的那一条，摆打架的那一句。
     2026-11-05 对齐电脑版：「适用」换成收件核对时锁住版式 / 阶段 / 客户 / 命中词 / 归属 / 级别、空正文摆六行骨架、换回来照摆原值；
     换成报价时阶段钉成报价、灰着；「客户」那一格打几个字下面列出名字里带着这几个字的客户（名册服务端交）。 -->
<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, errorText } from '../../api'
import { postAndWait } from '../../inbox/run'
import { zh } from '../../locale/zh-CN'
import type { KnowledgeRow, MenuEntry } from '../../types'
import ContextMenu from '../ContextMenu.vue'

interface Opt { key: string | number; label: string }
interface Other {
  id: string; title: string; body: string; why: string; kind: string; by: string; editable: boolean; meta: string
  quote_left: string; quote_right: string; guard: boolean
}
interface Pair {
  text: string; keep_a: string; keep_b: string; can_keep: boolean; can_dismiss: boolean; can_merge: boolean
  can_use_merge: boolean; a: string; b: string; left_editable: boolean; left_meta: string; others: Other[]
  title: string; merge: { title: string; body: string } | null
}
interface Editor {
  choices: { features: Opt[]; layouts: Opt[]; stages: Opt[]; kinds: Opt[]; priorities: Opt[]; owners: Opt[];
    inbox_feature: string; quote_feature: string; quote_stage?: string }
  caps: { review: boolean; edit: boolean }
  skeleton: string
  owner: string
  history: boolean
  workbench: string
  pair: Pair | null
  /** 「客户」那一格的名册（数据，2026-11-05，同电脑版 QCompleter 那一份 `customer_overview.customer_choices`） */
  customers?: string[]
}

/** 收件规则锁住的那几格换进去之前的值（换回来照摆，同电脑版 `_locked_values`） */
interface Locked { layout: string; stage: string; owner: string; priority: number; customer: string; terms: string }

const props = defineProps<{ open: boolean; tab: string; row: KnowledgeRow | null; rows: KnowledgeRow[] }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'done', said: string, ok: boolean): void }>()

const rules = computed(() => props.tab === 'skills')
const editor = ref<Editor | null>(null)
const f = reactive({ title: '', body: '', feature: 'any', layout: 'any', stage: 'global', kind: 'doc', priority: 2,
  owner: '', customer: '', terms: '' })
const readout = ref('')
const said = ref('')
const bad = ref(false)
const saving = ref(false)
const historyMenu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[] })
const compare = reactive({ open: false, index: 0, left: '', right: '' })
let seq = 0
let readSeq = 0
/** 正在把一条摆进编辑区（同电脑版 `_filling`）：换「适用」那一格的联动这时只管灰不灰、不动值与正文 */
let filling = false
let beforeInbox: Locked | null = null

function say(text: string, isBad = false) {
  said.value = text
  bad.value = isBad
}

const editable = computed(() => !props.row?.program)
const title = computed(() => (props.row ? props.row.title : rules.value ? zh.name.addRule : zh.name.addPage))

async function load() {
  const mine = ++seq
  const q = new URLSearchParams({ tab: props.tab })
  if (props.row) q.set('edit_id', props.row.id)
  try {
    const got = await api<Editor>(`knowledge/editor?${q.toString()}`)
    if (mine !== seq) return
    editor.value = got
    const fields = props.row?.fields ?? {}
    filling = true
    try {
      Object.assign(f, {
        title: fields.title ?? '', body: fields.body ?? '', feature: fields.feature || 'any', layout: fields.layout || 'any',
        stage: fields.stage || 'global', kind: fields.kind || (props.tab === 'skills' ? 'rule' : 'doc'),
        priority: Number(fields.priority ?? 2) || 2, owner: fields.owner ?? '',
        customer: fields.customer ?? '', terms: fields.terms ?? '',
      })
    } finally {
      filling = false
    }
    beforeInbox = null
    readout.value = props.row?.readout ?? ''
  } catch (err) {
    if (mine === seq) say(errorText(err), true)
  }
}

watch(() => [props.open, props.row?.id, props.tab] as const, ([open]) => {
  if (!open) return
  say('')
  editor.value = null
  void load()
}, { immediate: true })

// 版式：「都适用」单独一格；勾了它就是都适用。适用不是转格式 / 都适用时整排定在都适用、灰着（装配只在转格式里看版式）
const layoutLocked = computed(() => f.feature !== 'format' && f.feature !== 'any')
const pickedLayouts = computed<string[]>({
  get: () => (f.layout === 'any' || !f.layout ? [] : f.layout === 'forms' ? ['contract', 'order', 'statement']
    : f.layout.split(',').filter((s) => s)),
  set: (keys) => { f.layout = keys.length ? keys.join(',') : 'any' },
})
const allLayouts = computed({ get: () => f.layout === 'any' || !f.layout, set: (on: boolean) => { f.layout = on ? 'any' : 'contract' } })
watch(layoutLocked, (locked) => { if (locked && !props.row) f.layout = 'any' })

const ownerOptions = computed(() => (editor.value?.choices.owners ?? []).map((o) => ({ value: o.key, label: o.label })))
const opts = (list: Opt[] | undefined) => (list ?? []).map((o) => ({ value: o.key, label: o.label }))

// 「适用」那一格的联动（同电脑版 `_on_feature_changed`，2026-11-05）：
// - 「AI 规矩」换成收件核对：版式、阶段、客户、命中词、归属、级别灰掉并摆回缺省，正文空着就摆出六行句式骨架；换走时把换进去之前
//   那几格的值照摆回去、正文还是没动过的骨架就清掉（不然存成别的规则时被当成收件规则拦下）；
// - 「公司知识」换成报价：阶段钉成报价、灰着。
// 正在摆一条进来（`filling`）时只管灰不灰，不动值与正文。同步跑：摆一条进来那一下要看得见 `filling`
const isInbox = computed(() => rules.value && !!editor.value && f.feature === editor.value.choices.inbox_feature)
const isQuote = computed(() => !rules.value && !!editor.value && f.feature === editor.value.choices.quote_feature)

watch(() => f.feature, (feature, old) => {
  const ed = editor.value
  if (filling || !ed || feature === old) return
  if (rules.value) {
    const inboxNow = feature === ed.choices.inbox_feature
    const inboxWas = old === ed.choices.inbox_feature
    if (inboxNow && !inboxWas) {
      if (!beforeInbox) {
        beforeInbox = { layout: f.layout, stage: f.stage, owner: f.owner, priority: f.priority, customer: f.customer,
          terms: f.terms }
      }
      Object.assign(f, { layout: 'any', stage: 'global', owner: '', priority: 2, customer: '', terms: '' })
      if (!f.body.trim()) f.body = ed.skeleton
    } else if (!inboxNow && inboxWas) {
      if (beforeInbox) {
        Object.assign(f, beforeInbox)
        beforeInbox = null
      }
      if (ed.skeleton && f.body.trim() === ed.skeleton.trim()) f.body = ''
    }
  } else if (feature === ed.choices.quote_feature && ed.choices.quote_stage) {
    f.stage = ed.choices.quote_stage
  }
}, { flush: 'sync' })

/** 「客户」那一格打几个字，下面列出名字里带着这几个字的客户（按包含、不分大小写，同电脑版 QCompleter MatchContains） */
const customerOptions = computed(() => {
  const t = (f.customer || '').trim().toLowerCase()
  if (!t) return []
  return (editor.value?.customers ?? []).filter((v) => v.toLowerCase().includes(t)).slice(0, 50).map((v) => ({ value: v }))
})

function fields() {
  return { ...f, layout: layoutLocked.value ? 'any' : f.layout }
}

// 正文下面程序读到的那一句（收件规则；程序执行的规则：参数），随人敲的字现读
watch(() => [f.body, f.feature, f.title] as const, () => {
  if (!props.open || !rules.value) return
  const mine = ++readSeq
  window.setTimeout(async () => {
    if (mine !== readSeq) return
    try {
      const got = await api<{ readout: string }>('knowledge/readout',
        { method: 'POST', body: { tab: props.tab, edit_id: props.row?.id ?? '', fields: fields() } })
      if (mine === readSeq) readout.value = got.readout
    } catch {
      // 读不出就不摆那一句
    }
  }, 400)
})

async function save() {
  if (!f.title.trim() || saving.value) return
  saving.value = true
  try {
    const got = await postAndWait<{ result: string; ok: boolean; id?: string }>('knowledge/save',
      { tab: props.tab, edit_id: props.row?.id ?? '', fields: fields() })
    if (got.ok) {
      emit('done', got.result, true)
      emit('close')
    } else {
      say(got.result, true)
    }
  } catch (err) {
    say(errorText(err), true)
  } finally {
    saving.value = false
  }
}

// ---- 历史版本 ----

async function showHistory(ev: MouseEvent) {
  if (!props.row) return
  try {
    const got = await api<{ items: { id: number; label: string; can: boolean }[]; result: string }>(
      `knowledge/history?id=${encodeURIComponent(props.row.id)}`)
    if (got.result) {
      say(got.result)
      return
    }
    const box = (ev.currentTarget as HTMLElement).getBoundingClientRect()
    historyMenu.value = { open: true, x: box.left, y: box.bottom,
      items: got.items.map((v) => ({ key: String(v.id), label: v.label, disabled: !v.can })) }
  } catch (err) {
    say(errorText(err), true)
  }
}

async function rollback(version: string) {
  historyMenu.value.open = false
  if (!props.row) return
  try {
    const got = await api<{ result: string; ok: boolean }>('knowledge/rollback',
      { method: 'POST', body: { id: props.row.id, version: Number(version) } })
    if (got.ok) {
      emit('done', got.result, true)
      emit('close')
    } else {
      say(got.result, true)
    }
  } catch (err) {
    say(errorText(err), true)
  }
}

// ---- 冲突那个框 ----

const pair = computed(() => editor.value?.pair ?? null)

async function pairCall(path: string, keepFirst = true, b?: string) {
  const p = pair.value
  if (!p) return
  try {
    const got = await postAndWait<{ result: string; ok: boolean }>(`knowledge/${path}`,
      { a: p.a, b: b ?? p.b, keep_first: keepFirst })
    if (got.ok && path !== 'merge') {
      emit('done', got.result, true)
      compare.open = false
      emit('close')
      return
    }
    say(got.result, !got.ok)
    if (path === 'merge') await load()
  } catch (err) {
    say(errorText(err), true)
  }
}

const other = computed(() => pair.value?.others[compare.index] ?? null)

function openCompare() {
  compare.index = 0
  compare.left = f.body
  compare.right = pair.value?.others[0]?.body ?? ''
  compare.open = true
}

watch(() => compare.index, () => { compare.right = other.value?.body ?? '' })

async function saveSide(left: boolean) {
  const target = left ? props.row : props.rows.find((r) => r.id === other.value?.id) ?? null
  if (!target?.fields) return
  try {
    const got = await postAndWait<{ result: string; ok: boolean }>('knowledge/save', {
      tab: 'skills', edit_id: target.id, confirm_now: true,
      fields: { ...target.fields, body: left ? compare.left : compare.right },
    })
    if (got.ok) {
      emit('done', got.result, true)
      compare.open = false
      emit('close')
    } else {
      say(got.result, true)
    }
  } catch (err) {
    say(errorText(err), true)
  }
}
</script>

<template>
  <a-drawer :open="open" :title="title" :width="640" :mask="false" placement="right" @close="emit('close')">
    <div v-if="editor" class="form">
      <div v-if="row?.editing" class="note" data-kind="data">{{ row.editing }}</div>
      <label class="field"><span>{{ zh.name.title }}</span>
        <a-input v-model:value="f.title" :disabled="!editable" :aria-label="zh.name.title" />
      </label>
      <div class="row">
        <label class="field"><span>{{ zh.name.feature }}</span>
          <a-select v-model:value="f.feature" :options="opts(editor.choices.features)" :disabled="!editable"
                    :aria-label="zh.name.feature" />
        </label>
        <label v-if="!rules" class="field"><span>{{ zh.name.stage }}</span>
          <a-select v-model:value="f.stage" :options="opts(editor.choices.stages)" :disabled="!editable || isQuote || isInbox"
                    :aria-label="zh.name.stage" />
        </label>
        <label v-if="!rules" class="field"><span>{{ zh.name.itemKind }}</span>
          <a-select v-model:value="f.kind" :options="opts(editor.choices.kinds)" :disabled="!editable"
                    :aria-label="zh.name.itemKind" />
        </label>
        <label v-if="!rules" class="field"><span>{{ zh.name.level }}</span>
          <a-select v-model:value="f.priority" :options="opts(editor.choices.priorities)" :disabled="!editable || isInbox"
                    :aria-label="zh.name.level" />
        </label>
        <label v-if="ownerOptions.length > 1" class="field"><span>{{ zh.name.owner }}</span>
          <a-select v-model:value="f.owner" :options="ownerOptions" :disabled="!editable || isInbox"
                    :aria-label="zh.name.owner" />
        </label>
      </div>
      <div class="field">
        <span>{{ zh.name.layout }}</span>
        <div class="layouts">
          <a-checkbox v-model:checked="allLayouts" :disabled="!editable || layoutLocked">{{ zh.name.allLayouts }}</a-checkbox>
          <a-checkbox-group v-model:value="pickedLayouts" :disabled="!editable || layoutLocked || allLayouts"
                            :options="editor.choices.layouts.map((o) => ({ value: String(o.key), label: o.label }))" />
        </div>
      </div>
      <div v-if="!rules" class="row">
        <label class="field"><span>{{ zh.name.customerName }}</span>
          <a-auto-complete v-model:value="f.customer" :options="customerOptions" :disabled="!editable || isInbox"
                           :aria-label="zh.name.customerName" />
        </label>
        <label class="field"><span>{{ zh.name.terms }}</span>
          <a-input v-model:value="f.terms" :disabled="!editable || isInbox" :aria-label="zh.name.terms" />
        </label>
      </div>
      <a-textarea v-model:value="f.body" :auto-size="{ minRows: 6, maxRows: 16 }" :placeholder="zh.ph.body"
                  :disabled="!editable" :aria-label="zh.name.body" />
      <div v-if="readout" class="note" data-kind="data">{{ readout }}</div>
      <pre v-if="editor.workbench" class="workbench" data-kind="data">{{ editor.workbench }}</pre>

      <section v-if="pair" class="pair">
        <div class="pair-text" data-kind="data">{{ pair.text }}</div>
        <div class="keys">
          <a-button v-if="pair.can_keep" :disabled="!editor.caps.review" @click="pairCall('resolve', true)">{{ pair.keep_a }}</a-button>
          <a-button v-if="pair.can_keep" :disabled="!editor.caps.review" @click="pairCall('resolve', false)">{{ pair.keep_b }}</a-button>
          <a-button v-if="pair.can_dismiss" :disabled="!editor.caps.review" @click="pairCall('dismiss')">{{ zh.name.notConflict }}</a-button>
          <a-button v-if="pair.can_merge" @click="pairCall('merge')">{{ zh.name.writeMerge }}</a-button>
          <a-button v-if="pair.can_use_merge" :disabled="!editor.caps.review" @click="pairCall('use-merge')">{{ zh.name.useMerge }}</a-button>
          <a-button @click="openCompare">{{ zh.name.compareEdit }}</a-button>
        </div>
        <div v-if="pair.merge" class="merge" data-kind="data">
          <strong>{{ pair.merge.title }}</strong>
          <pre>{{ pair.merge.body }}</pre>
        </div>
      </section>

      <div v-if="said" class="said" :class="{ bad }" data-kind="data">{{ said }}</div>
      <div class="keys">
        <a-button v-if="editor.history" @click="showHistory">{{ zh.name.history }}</a-button>
        <span class="gap" />
        <a-button @click="emit('close')">{{ zh.name.cancel }}</a-button>
        <a-button type="primary" :disabled="!editable || !f.title.trim()" :loading="saving"
                  @click="save">{{ rules ? zh.name.saveRule : zh.name.savePage }}</a-button>
      </div>
    </div>
    <ContextMenu :open="historyMenu.open" :x="historyMenu.x" :y="historyMenu.y" :items="historyMenu.items"
                 @pick="rollback" @close="historyMenu.open = false" />
  </a-drawer>

  <a-modal :open="compare.open && !!pair" :title="pair?.title" :footer="null" width="1000px" :mask-closable="false"
           @cancel="compare.open = false">
    <div v-if="pair && other" class="compare">
      <div class="pane">
        <div class="meta" data-kind="data">{{ pair.left_meta }}</div>
        <a-textarea v-model:value="compare.left" :auto-size="{ minRows: 10, maxRows: 22 }" :disabled="!pair.left_editable"
                    :aria-label="zh.name.body" />
        <div v-if="other.quote_left" class="quote" data-kind="data">{{ other.quote_left }}</div>
        <div class="keys">
          <a-button v-if="pair.can_keep && !other.guard" :disabled="!editor?.caps.review"
                    @click="pairCall('resolve', true, other.id)">{{ zh.name.keepLeft }}</a-button>
          <span class="gap" />
          <a-button v-if="pair.left_editable" @click="saveSide(true)">{{ zh.name.saveRule }}</a-button>
        </div>
      </div>
      <div class="pane">
        <a-select v-if="pair.others.length > 1" v-model:value="compare.index" :aria-label="zh.name.conflictsOf"
                  :options="pair.others.map((o, i) => ({ value: i, label: o.title }))" />
        <div class="meta" data-kind="data">{{ other.meta }}</div>
        <a-textarea v-model:value="compare.right" :auto-size="{ minRows: 10, maxRows: 22 }" :disabled="!other.editable"
                    :aria-label="zh.name.body" />
        <div v-if="other.quote_right" class="quote" data-kind="data">{{ other.quote_right }}</div>
        <div class="why" data-kind="data">{{ other.why }}</div>
        <div class="keys">
          <a-button v-if="pair.can_keep && !other.guard" :disabled="!editor?.caps.review"
                    @click="pairCall('resolve', false, other.id)">{{ zh.name.keepRight }}</a-button>
          <span class="gap" />
          <a-button v-if="other.editable" @click="saveSide(false)">{{ zh.name.saveRule }}</a-button>
        </div>
      </div>
    </div>
    <div class="keys bottom">
      <a-button v-if="pair?.can_dismiss" :disabled="!editor?.caps.review" @click="pairCall('dismiss', true, other?.id)">{{ zh.name.notConflict }}</a-button>
      <span class="gap" />
      <a-button @click="compare.open = false">{{ zh.name.close }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.row {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}

.row .field {
  flex: 1;
  min-width: 140px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.layouts {
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
}

.note,
.meta,
.why {
  color: var(--text-secondary);
}

.workbench,
.merge pre {
  margin: 0;
  white-space: pre-wrap;
  font-family: inherit;
  padding: 6px 8px;
  border-radius: var(--radius-button);
  background: var(--bg-strip);
}

.pair {
  padding: 10px 12px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-panel);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.keys {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
}

.keys.bottom {
  margin-top: 10px;
}

.gap {
  flex: 1;
}

.said.bad {
  color: var(--state-error);
}

.compare {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}

.pane {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.quote {
  padding: 4px 8px;
  border-left: 3px solid var(--accent-primary);
  background: var(--accent-soft);
}
</style>
