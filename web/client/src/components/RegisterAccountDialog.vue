<!-- 「新建账号」那一扇（2026-11-02 网页版「权限管理」人员那一段），照电脑版 ui/widgets/register_account_dialog.py：
     账号、姓名、等级（普通 / 高级）、岗位（「没有岗位」+ 页上已读回的岗位名单）、密码（空着 = 统一的初始密码 123456，2026-11-26 起）。
     纯界面：点「建账号」交回填的那几格（submit），请求由页面发；建成了页面关窗，没建成那一句（said）写在窗底、窗不关、填了的不丢。
     窗题、那颗键、几格的名字、等级的两个选项由服务端照电脑版 bll/auth/outsource_admin 同一份交；只有名字（铁律 12）。 -->
<script setup lang="ts">
import { ref, watch } from 'vue'
import { zh } from '../locale/zh-CN'

export interface RegisterTexts {
  title: string
  ok: string
  busy: string
  fields: Record<string, string>
  memberships: { key: string; label: string }[]
}

export interface RegisterBody {
  username: string
  name: string
  membership: string
  role_id: number | null
  password: string
}

const props = withDefaults(defineProps<{
  open: boolean
  texts: RegisterTexts | null
  roles: { id: number | null; label: string }[]
  busy?: boolean
  said?: string
}>(), { busy: false, said: '' })
const emit = defineEmits<{ (e: 'submit', body: RegisterBody): void; (e: 'close'): void }>()

/** 「没有岗位」在下拉里用空串占位（a-select 不认 null，同 AccessPage 人员那一格） */
const NO_ROLE = ''
const username = ref('')
const name = ref('')
const membership = ref('basic')
const role = ref(NO_ROLE)
const password = ref('')

watch(() => props.open, (open) => {
  if (!open) return
  username.value = ''
  name.value = ''
  membership.value = props.texts?.memberships[0]?.key ?? 'basic'
  role.value = NO_ROLE
  password.value = ''
}, { immediate: true })

function label(key: string): string {
  return props.texts?.fields[key] ?? ''
}

function submit() {
  if (props.busy) return
  emit('submit', {
    username: username.value.trim(), name: name.value.trim(), membership: membership.value,
    role_id: role.value === NO_ROLE ? null : Number(role.value), password: password.value,
  })
}
</script>

<template>
  <a-modal :open="open" :title="texts?.title ?? ''" :width="420" :ok-text="texts?.ok ?? ''" :cancel-text="zh.name.cancel"
           :confirm-loading="busy" centered destroy-on-close @ok="submit" @cancel="emit('close')">
    <label class="field">
      <span class="label">{{ label('username') }}</span>
      <a-input v-model:value="username" :placeholder="label('username')" :aria-label="label('username')" @press-enter="submit" />
    </label>
    <label class="field">
      <span class="label">{{ label('name') }}</span>
      <a-input v-model:value="name" :placeholder="label('name')" :aria-label="label('name')" @press-enter="submit" />
    </label>
    <div class="field">
      <span class="label">{{ label('membership') }}</span>
      <a-select v-model:value="membership" :aria-label="label('membership')"
                :options="(texts?.memberships ?? []).map((m) => ({ value: m.key, label: m.label }))" />
    </div>
    <div class="field">
      <span class="label">{{ label('role') }}</span>
      <a-select v-model:value="role" :aria-label="label('role')"
                :options="roles.map((r) => ({ value: r.id === null ? NO_ROLE : String(r.id), label: r.label }))" />
    </div>
    <label class="field">
      <span class="label">{{ label('password') }}</span>
      <a-input v-model:value="password" :placeholder="label('password')" :aria-label="label('password')" @press-enter="submit" />
    </label>
    <p v-if="said" class="said" :class="{ bad: !busy }" role="status" data-kind="data">{{ said }}</p>
  </a-modal>
</template>

<style scoped>
.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 12px;
}

.label {
  color: var(--text-secondary);
}

.said {
  margin: 8px 0 0;
  color: var(--text-secondary);
}

.said.bad {
  color: var(--state-error);
}
</style>
