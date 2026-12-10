<!-- 「检查项」窗（2026-10-27 网页版第 7 期），照电脑版 ui/widgets/inbox_items_dialog.py 与 activity/inbox_items_flow.py：
     一张清单（随程序发的那几项 + 本厂加的、停了的），新增 / 修改 / 级别 / 停用 / 恢复 / 删除；新加与修改在小窗里填，
     存之前问服务端那一道（`/inbox-items/check`，同 store 写入口），有原因「保存」灰着、原因摆在窗底下（数据）。
     公司共享、要审核：有「审核确认」的人交了当场生效（服务端照电脑版说那一句）。 -->
<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, errorText } from '../../api'
import { zh } from '../../locale/zh-CN'
import type { ItemButtons, ItemRow, ItemsPayload } from '../../inbox/types'
import DetailsTable from '../DetailsTable.vue'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'changed'): void }>()

const data = ref<ItemsPayload | null>(null)
const picked = ref<string[]>([])
const buttons = ref<ItemButtons | null>(null)
const result = ref('')
const bad = ref(false)

const rows = computed(() => (data.value?.rows ?? []).map((r) => ({ id: r.key, values: r.values })))

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

async function call(path: string, body?: unknown) {
  try {
    const p = await api<ItemsPayload>(path, body === undefined ? {} : { method: 'POST', body })
    data.value = p
    picked.value = picked.value.filter((k) => p.rows.some((r) => r.key === k))
    say(p.result, p.ok === false)
    if (body !== undefined && p.ok !== false) emit('changed')
    return p
  } catch (err) {
    say(errorText(err), true)
    return null
  }
}

watch(() => props.open, (open) => {
  if (open) {
    picked.value = []
    say('')
    void call('inbox-items')
  }
}, { immediate: true })

watch(picked, async (keys) => {
  if (!keys.length) {
    buttons.value = null
    return
  }
  try {
    buttons.value = await api<ItemButtons>('inbox-items/buttons', { method: 'POST', body: { keys } })
  } catch {
    buttons.value = null
  }
})

function pick(key: string, ev: MouseEvent) {
  if (ev.ctrlKey || ev.metaKey) {
    picked.value = picked.value.includes(key) ? picked.value.filter((k) => k !== key) : [...picked.value, key]
  } else {
    picked.value = [key]
  }
}

const one = computed<ItemRow | null>(() => (picked.value.length === 1
  ? data.value?.rows.find((r) => r.key === picked.value[0]) ?? null : null))

// ---- 新加 / 修改那一扇 ----

const edit = reactive({ open: false, ref: '', title: '', label: '', kind: 'text', options: '', required: true,
  when: '', whenPicked: [] as string[], extra: [] as [string, string[]][], hint: '', reason: '',
  problems: [] as string[], canSave: false })
let checkSeq = 0

function openEdit(row: ItemRow | null) {
  const d = row?.draft
  const first = d?.conds?.[0]
  Object.assign(edit, {
    open: true, ref: row?.ref ?? '', title: row ? zh.data.editItemTitle(d?.label ?? '') : zh.name.newCheckItem,
    label: d?.label ?? '', kind: d?.kind ?? 'text', options: (d?.options ?? []).join('\n'), required: d?.required ?? true,
    when: first ? first[0] : '', whenPicked: first ? [...first[1]] : [], extra: (d?.conds ?? []).slice(1),
    hint: d?.hint ?? '', reason: d?.reason ?? '', problems: [], canSave: false,
  })
}

const control = computed(() => data.value?.controls.find((c) => c.key === edit.when) ?? null)
const whenOptions = computed(() => [{ value: '', label: data.value?.no_condition ?? '' },
  ...(data.value?.controls ?? []).map((c) => ({ value: c.key, label: c.name }))])
const extraText = computed(() => edit.extra.map(([c, v]) => {
  const name = data.value?.controls.find((x) => x.key === c)?.name ?? c
  return v.map((x) => zh.data.condLabel(name, x)).join('、')
}).join('；'))

function draftBody() {
  return { ref: edit.ref, label: edit.label, kind: edit.kind,
    options: edit.options.split(/[\n、,，]/).map((s) => s.trim()).filter((s) => s),
    required: edit.required, when: edit.when, picked: edit.when ? edit.whenPicked : [], extra: edit.extra,
    hint: edit.hint, reason: edit.reason }
}

watch(() => [edit.open, edit.label, edit.kind, edit.options, edit.required, edit.when, edit.whenPicked.join('|')] as const,
  async () => {
    if (!edit.open) return
    const mine = ++checkSeq
    try {
      const got = await api<{ problems: string[]; can_save: boolean }>('inbox-items/check',
        { method: 'POST', body: draftBody() })
      if (mine !== checkSeq) return
      edit.problems = got.problems
      edit.canSave = got.can_save
    } catch {
      if (mine === checkSeq) edit.canSave = false
    }
  })

watch(() => edit.when, (now, before) => {
  if (now !== before) edit.whenPicked = []
})

async function saveEdit() {
  if (!edit.canSave) return
  const p = await call('inbox-items', draftBody())
  if (p && p.ok !== false) edit.open = false
}

// ---- 定级别那一扇 ----

const level = reactive({ open: false, title: '', value: '', reason: '' })

function openLevel() {
  const labels = (data.value?.rows ?? []).filter((r) => picked.value.includes(r.key)).map((r) => r.draft.label)
  Object.assign(level, { open: true, title: zh.data.levelTitle(labels.join('、')), value: buttons.value?.level_now ?? '',
    reason: '' })
}

async function saveLevel() {
  if (!level.value) return
  const p = await call('inbox-items/levels', { keys: picked.value, level: level.value, reason: level.reason })
  if (p) level.open = false
}
</script>

<template>
  <a-modal :open="open" :title="zh.name.itemsTitle" :footer="null" width="860px" :mask-closable="false"
           @cancel="emit('close')">
    <div class="items-box">
      <div class="table">
        <DetailsTable :columns="data?.columns ?? []" :rows="rows" :selected="picked"
                      @pick="(k, ev) => pick(String(k), ev)" @clear="picked = []"
                      @open="(k) => { picked = [String(k)]; if (one?.custom) openEdit(one) }" />
      </div>
      <div class="keys">
        <a-button @click="openEdit(null)">{{ zh.name.addNew }}</a-button>
        <a-button :disabled="!buttons?.edit || !one" @click="openEdit(one)">{{ zh.name.edit }}</a-button>
        <a-button :disabled="!buttons?.level" @click="openLevel">{{ zh.name.level }}</a-button>
        <a-button :disabled="!buttons?.stop" @click="call('inbox-items/stop', { keys: picked })">{{ zh.name.stopUse }}</a-button>
        <a-button :disabled="!buttons?.restore" @click="call('inbox-items/restore', { keys: picked })">{{ zh.name.restore }}</a-button>
        <a-button danger :disabled="!buttons?.delete" @click="call('inbox-items/delete', { keys: picked })">{{ zh.name.delete }}</a-button>
        <span class="gap" />
        <a-button @click="emit('close')">{{ zh.name.close }}</a-button>
      </div>
      <div class="result-line" :class="{ bad }" role="status">{{ result }}</div>
    </div>
  </a-modal>

  <a-modal :open="edit.open" :title="edit.title" :footer="null" width="560px" :mask-closable="false"
           @cancel="edit.open = false">
    <div class="form">
      <label class="field"><span>{{ zh.name.itemName }}</span><a-input v-model:value="edit.label" :aria-label="zh.name.itemName" /></label>
      <label class="field">
        <span>{{ zh.name.itemKind }}</span>
        <a-select v-model:value="edit.kind" :options="(data?.kinds ?? []).map((k) => ({ value: k.key, label: k.label }))"
                  :aria-label="zh.name.itemKind" />
      </label>
      <label v-if="edit.kind === 'choice'" class="field">
        <span>{{ zh.name.options }}</span>
        <a-textarea v-model:value="edit.options" :auto-size="{ minRows: 2, maxRows: 6 }" :aria-label="zh.name.options" />
      </label>
      <a-checkbox v-model:checked="edit.required">{{ zh.name.required }}</a-checkbox>
      <label class="field">
        <span>{{ zh.name.whenAsk }}</span>
        <a-select v-model:value="edit.when" :options="whenOptions" :aria-label="zh.name.whenAsk" />
      </label>
      <a-checkbox-group v-if="control" v-model:value="edit.whenPicked"
                        :options="control.options.map((o) => ({ value: o, label: o }))" />
      <div v-if="extraText" class="note" data-kind="data">{{ zh.data.moreConds(extraText) }}</div>
      <label class="field"><span>{{ zh.name.howRead }}</span><a-input v-model:value="edit.hint" :aria-label="zh.name.howRead" /></label>
      <label class="field"><span>{{ zh.name.reason }}</span><a-input v-model:value="edit.reason" :aria-label="zh.name.reason" /></label>
      <div v-if="edit.problems.length" class="problems" data-kind="data">{{ zh.result.cantSave(edit.problems.join('；')) }}</div>
      <div class="keys">
        <span class="gap" />
        <a-button @click="edit.open = false">{{ zh.name.cancel }}</a-button>
        <a-button type="primary" :disabled="!edit.canSave" @click="saveEdit">{{ zh.name.save }}</a-button>
      </div>
    </div>
  </a-modal>

  <a-modal :open="level.open" :title="level.title" :footer="null" width="460px" :mask-closable="false"
           @cancel="level.open = false">
    <div class="form">
      <label class="field">
        <span>{{ zh.name.level }}</span>
        <a-select v-model:value="level.value" :options="(data?.levels ?? []).map((v) => ({ value: v, label: v }))"
                  :aria-label="zh.name.level" />
      </label>
      <label class="field"><span>{{ zh.name.reason }}</span><a-input v-model:value="level.reason" :aria-label="zh.name.reason" /></label>
      <div class="keys">
        <span class="gap" />
        <a-button @click="level.open = false">{{ zh.name.cancel }}</a-button>
        <a-button type="primary" :disabled="!level.value" @click="saveLevel">{{ zh.name.ok }}</a-button>
      </div>
    </div>
  </a-modal>
</template>

<style scoped>
.items-box,
.form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.table {
  height: 420px;
  overflow: auto;
}

.keys {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
}

.gap {
  flex: 1;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.note {
  color: var(--text-secondary);
}

.problems,
.result-line.bad {
  color: var(--state-error);
}
</style>
