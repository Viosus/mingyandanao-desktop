<!-- 「转换规则」小窗（2026-10-27 网页版第 5 期只看；2026-11-01 能维护），照电脑版 activity/format_rules_window.py 里那个面板
     （PagesPanel 给了 scope 的样子，2026-10-12 / 10-15 / 10-17 那三段）：
     - 最上面一排：「公司共享 / 我自己」两栏（打开先摆「我自己」，没登录摆公司共享）+「新增一条」（两栏都有）+ 末尾「下一次会带 N 条规则（M 字）」；
     - 表格只摆 哪一组 / 状态 / 标题，至少摆得下 6 行；编辑区只有标题、版式、正文（至少 6 行）、「保存这一条」；
     - 我自己的规则存了就生效；公司共享的新加 / 改都是交一份改法，有「审核确认」的当场生效、没有的待确认；程序执行的规则两栏都只读；
       一格没改就点保存什么都不存；确认 / 驳回 / 关掉 / 删除不在这里（到知识库「AI 规矩」那一页做）。
     列哪几条、能不能改、存那一步、那几句话全是服务端照 bll/formats/rules_window（电脑版同一份）交的；不经过 AI、不带规则的那几种只摆一句事实。
     右键（2026-11-05 网页版对齐，同电脑版 `install_row_menu(kind="knowledge_page", label="规则")`）：复制「X」/ 复制整行 / 全选 / 问 AI；
     Ctrl / Shift 点多选（同电脑版那张表），单击一行照旧摆进编辑区。 -->
<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, errorText } from '../../api'
import { askAi } from '../../chat/chatState'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../../composables/copy'
import { useSelection } from '../../composables/selection'
import { postAndWait } from '../../inbox/run'
import { zh } from '../../locale/zh-CN'
import { isBuilt } from '../../pages/registry'
import { can } from '../../session'
import type { MenuEntry } from '../../types'
import ContextMenu from '../ContextMenu.vue'

export interface RuleRow {
  id: string; title: string; body: string; group: string; status: string; carried: boolean; owner: string
  layout: string; program: boolean; editable: boolean
}
export interface RulesPayload {
  title: string
  said: string
  rules: RuleRow[]
  count_line?: string
  over?: boolean
  tab?: 'mine' | 'shared'
  tabs?: Record<string, { can_add: boolean; empty: string }>
  offline?: boolean
  note?: string
  layout?: string
  layouts?: { key: string; label: string }[]
  rows_min?: number
  body_lines?: number
}

const props = defineProps<{
  open: boolean
  payload: RulesPayload | null
  columns: string[]
  tabs: { key: string; label: string }[]
  /** 框里此刻装着什么（交给服务端重新判这一条转换带哪一类规则） */
  request: () => Record<string, unknown>
}>()
const emit = defineEmits<{ (e: 'close'): void }>()

const data = ref<RulesPayload | null>(null)
const tab = ref<'mine' | 'shared'>('shared')
const editId = ref('')
const f = reactive({ title: '', text: '', layout: 'any' })
const said = ref('')
const bad = ref(false)
const saving = ref(false)

function say(text: string, isBad = false) {
  said.value = text
  bad.value = isBad
}

const shown = computed(() => (data.value?.rules ?? []).filter((r) => r.owner === tab.value))
/** 表格里选中的那几行（右键复制 / 问 AI 打在它们身上；编辑区摆的是单击的那一行） */
const sel = useSelection<string>(() => shown.value.map((r) => r.id))
const current = computed(() => (editId.value ? shown.value.find((r) => r.id === editId.value) ?? null : null))
const canAdd = computed(() => !!data.value?.tabs?.[tab.value]?.can_add)
// 编辑区能不能改：新的一条看这一栏能不能新加，选中的那一条看它自己（服务端 rules_window.editable）
const editable = computed(() => (current.value ? current.value.editable : canAdd.value))
const emptyText = computed(() => (data.value && !shown.value.length ? data.value.tabs?.[tab.value]?.empty ?? '' : ''))
const rowsMin = computed(() => data.value?.rows_min ?? 6)
const bodyLines = computed(() => data.value?.body_lines ?? 6)

function blank() {
  editId.value = ''
  sel.clear()
  Object.assign(f, { title: '', text: '', layout: data.value?.layout || 'any' })
}

function pick(r: RuleRow) {
  editId.value = r.id
  Object.assign(f, { title: r.title, text: r.body, layout: r.layout || 'any' })
}

// ---- 选中与右键 ----

/** 点一行：Ctrl / Shift 只改选中；单击选中它并摆进编辑区 */
function onRowClick(r: RuleRow, ev: MouseEvent) {
  sel.click(r.id, ev)
  if (!ev.ctrlKey && !ev.metaKey && !ev.shiftKey) pick(r)
}

const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })

function rowsText(ids: string[]): string {
  return shown.value.filter((r) => ids.includes(r.id)).map((r) => [r.group, r.status, r.title].join('\t')).join('\n')
}

function rowMenu(ev: MouseEvent, r: RuleRow | null) {
  if (r) sel.ensure(r.id)
  else sel.clear()
  const ids = sel.selected.value.slice()
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(ids.length, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !shown.value.length },
  ]
  if (isBuilt('chat') && can('chat')) items.push({ key: 'sep2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    if (key === 'copycell') void copyCell(cell).then((s) => say(s))
    else if (key === 'copy') void copyText(rowsText(ids), copyWhat).then((s) => say(s))
    else if (key === 'all') sel.selectAll()
    else if (key === 'ask') {
      void askAi({ kind: 'table', table: 'rules',
        rows: shown.value.filter((x) => ids.includes(x.id)).map((x) => ({ title: x.title })) })
    }
  } }
}

watch(() => props.open, (open) => {
  if (!open) return
  data.value = props.payload
  tab.value = props.payload?.tab === 'mine' ? 'mine' : 'shared'
  say(props.payload?.note || '')
  blank()
}, { immediate: true })

function switchTab(key: 'mine' | 'shared') {
  tab.value = key
  blank()
}

function addNew() {
  blank()
}

// 版式：「都适用」单独一格；勾了它就是都适用（同知识库编辑小窗）
const pickedLayouts = computed<string[]>({
  get: () => (f.layout === 'any' || !f.layout ? [] : f.layout === 'forms' ? ['contract', 'order', 'statement']
    : f.layout.split(',').filter((s) => s)),
  set: (keys) => { f.layout = keys.length ? keys.join(',') : 'any' },
})
const allLayouts = computed({ get: () => f.layout === 'any' || !f.layout, set: (on: boolean) => { f.layout = on ? 'any' : 'contract' } })

async function reload(keepId = '', keepTitle = '') {
  const got = await api<RulesPayload>('format/rules', { method: 'POST', body: props.request() })
  data.value = got
  if (!got.rules) return
  const hit = (keepId && shown.value.find((r) => r.id === keepId))
    || (keepTitle && shown.value.find((r) => r.title === keepTitle)) || null
  if (hit) {
    pick(hit)
    sel.click(hit.id)
  } else blank()
}

async function save() {
  if (!f.title.trim() || saving.value || !editable.value) return
  saving.value = true
  try {
    const got = await postAndWait<{ result: string; ok: boolean; id?: string }>('format/rules/save', {
      ...props.request(), tab: tab.value, edit_id: editId.value, title: f.title, text: f.text, layout: f.layout,
    })
    if (got.ok) await reload(got.id || '', f.title.trim())
    say(got.result, !got.ok)
  } catch (err) {
    say(errorText(err), true)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <a-modal :open="open" :title="data?.title || ''" :footer="null" centered width="min(900px, 94vw)" destroy-on-close
           @cancel="emit('close')">
    <div v-if="data?.said" class="said" role="status">{{ data.said }}</div>
    <template v-else-if="data">
      <div class="bar">
        <a-radio-group :value="tab" size="small" @update:value="switchTab">
          <a-radio-button v-for="t in tabs" :key="t.key" :value="t.key">{{ t.label }}</a-radio-button>
        </a-radio-group>
        <a-button size="small" :disabled="!canAdd" @click="addNew">{{ zh.name.addRule }}</a-button>
        <span class="count" :class="{ over: data.over }" data-kind="data">{{ data.count_line }}</span>
      </div>
      <div class="list" :style="{ minHeight: `calc(${rowsMin} * 2em + 2.2em)` }"
           @contextmenu.self.prevent="(ev: MouseEvent) => rowMenu(ev, null)">
        <table>
          <thead><tr><th v-for="c in columns" :key="c">{{ c }}</th></tr></thead>
          <tbody>
            <tr v-for="r in shown" :key="r.id" :class="{ on: sel.isSelected(r.id), off: !r.carried }"
                @click="(ev: MouseEvent) => onRowClick(r, ev)" @contextmenu.prevent="(ev: MouseEvent) => rowMenu(ev, r)">
              <td data-kind="data">{{ r.group }}</td>
              <td data-kind="data">{{ r.status }}</td>
              <td data-kind="data">{{ r.title }}</td>
            </tr>
          </tbody>
        </table>
        <div v-if="emptyText" class="empty" data-kind="data">{{ emptyText }}</div>
      </div>
      <div class="editor">
        <label class="field"><span>{{ zh.name.title }}</span>
          <a-input v-model:value="f.title" :disabled="!editable" :aria-label="zh.name.title" />
        </label>
        <div class="field">
          <span>{{ zh.name.layout }}</span>
          <div class="layouts">
            <a-checkbox v-model:checked="allLayouts" :disabled="!editable">{{ zh.name.allLayouts }}</a-checkbox>
            <a-checkbox-group v-model:value="pickedLayouts" :disabled="!editable || allLayouts"
                              :options="(data.layouts ?? []).map((o) => ({ value: o.key, label: o.label }))" />
          </div>
        </div>
        <a-textarea v-model:value="f.text" :auto-size="{ minRows: bodyLines, maxRows: 18 }" :placeholder="zh.ph.body"
                    :disabled="!editable" :aria-label="zh.name.body" />
        <div class="keys">
          <a-button v-if="editable" type="primary" :disabled="!f.title.trim()" :loading="saving" @click="save">
            {{ zh.name.saveRule }}</a-button>
        </div>
      </div>
      <div v-if="said" class="result" :class="{ bad }" role="status" data-kind="data">{{ said }}</div>
    </template>
    <!-- 菜单放在窗里：窗开着之后才挂上，压得住窗（同 z-index 时后挂的在上面） -->
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items"
                 @pick="(k: string) => menu.on(k)" @close="menu.open = false" />
  </a-modal>
</template>

<style scoped>
.said {
  padding: 12px 0;
}

.bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
}

.count {
  margin-left: auto;
  color: var(--text-secondary);
}

.count.over {
  color: var(--state-warn);
}

.list {
  max-height: 40vh;
  overflow: auto;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
}

table {
  width: 100%;
  border-collapse: collapse;
}

th {
  position: sticky;
  top: 0;
  background: var(--table-header);
  text-align: left;
  padding: 4px 8px;
}

td {
  padding: 4px 8px;
  line-height: 1.5em;
  cursor: pointer;
  user-select: none;
}

tr.on td {
  background: var(--table-sel);
}

tr.off td {
  color: var(--text-hint);
}

.empty {
  padding: 8px;
  color: var(--text-secondary);
}

.editor {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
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

.keys {
  display: flex;
  gap: 6px;
  align-items: center;
}

.result {
  margin-top: 8px;
  color: var(--text-secondary);
}

.result.bad {
  color: var(--state-error);
}
</style>
