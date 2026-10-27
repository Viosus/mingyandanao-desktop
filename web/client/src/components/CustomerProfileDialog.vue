<!-- 「客户资料」那扇窗（2026-10-26 网页版第 2 期），照电脑版 ui/widgets/customer_dialog.CustomerDialog：本厂公司库 customers 表里
     那一家的联系人、电话、地址、税号、开户行……（合同落款、报价、AI 用的那一份；不是侧栏「客户」页那份手机端档案）。
     资源页「更多 → 客户资料…」、订单右键「客户资料…」、订单概况那颗人像键都开它：交进来一个客户名（`name`，照电脑版：
     检索栏客户框精确命中的标准名 / 当前单的客户 / 那一行的客户），或者交 `customerId`。
     - 打开：名字先认标准名、再认简称别名；认出来 = 改那一家（名字只读，下面摆来源事实），认不出 = 新建（名字照填进来的、能改）；
       名字空着不开窗，直接 `close(那一句)`。打不开数据库也是直接 `close(原因)`。
     - 存：名字空着、哪一格过不了校验都不存、窗不关、在窗底下说那一句；改已有的只写打开之后改过的格子（服务端比打开时的样子）。
     - 关：点「取消」、按 Esc、点遮罩 = `close(「没有改动客户资料。」, false)`；存了 = `close(结果那一句, true)`（资源页写进提示条、刷新）。
     判据与字全在服务端（bll/widgets/customer_profile_text.py，电脑版同一份）。 -->
<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { api, errorText } from '../api'
import type { OpenResult, Profile, ProfileMeta, SaveResult } from '../customerProfileTypes'
import { profileMeta } from '../customerProfiles'

const props = withDefaults(defineProps<{ open: boolean; name?: string; customerId?: number | null }>(),
  { name: '', customerId: null })
const emit = defineEmits<{ (e: 'close', text: string, saved: boolean): void }>()

const meta = ref<ProfileMeta | null>(null)
const profile = ref<Profile | null>(null)
const shown = ref(false)
const name = ref('')
const values = reactive<Record<string, string>>({})
const problem = ref('')
const saving = ref(false)
let original: Record<string, string> = {}
let seq = 0

function finish(text: string, saved: boolean) {
  seq++
  shown.value = false
  profile.value = null
  saving.value = false
  emit('close', text, saved)
}

async function load() {
  const mine = ++seq
  problem.value = ''
  try {
    const m = await profileMeta()
    const id = props.customerId
    const got = id !== null && id !== undefined
      ? await api<OpenResult>(`customer_profiles/${encodeURIComponent(String(id))}`)
      : await api<OpenResult>(`customer_profiles/open?name=${encodeURIComponent(props.name || '')}`)
    if (mine !== seq) return
    if (!got.opened || !got.profile) {
      finish(got.text || '', false)
      return
    }
    meta.value = m
    profile.value = got.profile
    name.value = got.profile.name
    for (const k of Object.keys(values)) delete values[k]
    Object.assign(values, got.profile.values)
    original = { ...got.profile.values }
    shown.value = true
  } catch (err) {
    if (mine !== seq) return
    finish(errorText(err), false)
  }
}

watch(() => props.open, (open) => {
  if (open) void load()
  else {
    seq++
    shown.value = false
  }
}, { immediate: true })

function cancel() {
  if (saving.value) return
  finish(meta.value?.said.unchanged || '', false)
}

async function save() {
  const p = profile.value
  if (!p || saving.value) return
  saving.value = true
  problem.value = ''
  const mine = seq
  try {
    const r = await api<SaveResult>('customer_profiles/save', {
      method: 'POST',
      body: { name: name.value, values: { ...values }, customer_id: p.id, original: p.is_new ? null : original },
    })
    if (mine !== seq) return
    if (r.outcome === 'invalid') {
      problem.value = r.text
      saving.value = false
      return
    }
    finish(r.text, true)
  } catch (err) {
    if (mine !== seq) return
    problem.value = errorText(err)
    saving.value = false
  }
}
</script>

<template>
  <a-modal :open="open && shown" :title="profile?.title || ''" :width="560" centered :mask-closable="!saving"
           :keyboard="!saving" :footer="null" @cancel="cancel">
    <form v-if="profile && meta" class="form" @submit.prevent="save">
      <div class="fields">
        <label class="row">
          <span class="label">{{ meta.name_label }}</span>
          <a-input v-model:value="name" :readonly="!profile.is_new" :disabled="saving" :aria-label="meta.name_label" />
        </label>
        <div v-for="r in profile.readonly" :key="r.key" class="row">
          <span class="label">{{ r.label }}</span>
          <span class="value" data-kind="data">{{ r.value }}</span>
        </div>
        <label v-for="f in meta.fields" :key="f.key" class="row">
          <span class="label">{{ f.label }}</span>
          <a-textarea v-if="f.multiline" v-model:value="values[f.key]" :auto-size="{ minRows: 2, maxRows: 4 }"
                      :disabled="saving" :aria-label="f.label" />
          <a-input v-else v-model:value="values[f.key]" :placeholder="meta.missing" :disabled="saving"
                   :aria-label="f.label" />
        </label>
      </div>
      <p v-if="problem" class="problem" role="status" data-kind="data">{{ problem }}</p>
      <div class="keys">
        <a-button :disabled="saving" @click="cancel">{{ meta.cancel }}</a-button>
        <a-button type="primary" html-type="submit" :loading="saving">{{ meta.save }}</a-button>
      </div>
    </form>
  </a-modal>
</template>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.fields {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 62vh;
  overflow: auto;
  padding-right: 4px;
}

.row {
  display: grid;
  grid-template-columns: 7.5em 1fr;
  align-items: center;
  gap: 10px;
}

.label {
  color: var(--text-secondary);
  text-align: right;
}

.value {
  color: var(--text-secondary);
  user-select: text;
}

.problem {
  margin: 4px 0 0;
  color: var(--state-warn);
  white-space: pre-wrap;
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 10px;
}
</style>
