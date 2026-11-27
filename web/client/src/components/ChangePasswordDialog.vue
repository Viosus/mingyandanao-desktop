<!-- 「修改密码」那一扇（2026-11-26 网页版设置「账号与权限」），照电脑版 ui/widgets/change_password_dialog.py：
     原密码、新密码、再输一次新密码（三格都是密码框）。
     纯界面：点那颗键交回填的三格（submit），请求由页面发；改成了页面关窗，没改成那一句（said）写在窗底、窗不关。
     窗题、那颗键、三格的名字由服务端照电脑版 bll/auth/password 同一份交（/api/me 的 password）；只有名字（铁律 12）。
     关窗就把填的清掉，不在页面里留着口令。 -->
<script setup lang="ts">
import { reactive, watch } from 'vue'
import { zh } from '../locale/zh-CN'
import type { PasswordTexts } from '../types'

export interface PasswordBody {
  old: string
  new: string
  again: string
}

const props = withDefaults(defineProps<{
  open: boolean
  texts: PasswordTexts | null
  busy?: boolean
  said?: string
}>(), { busy: false, said: '' })
const emit = defineEmits<{ (e: 'submit', body: PasswordBody): void; (e: 'close'): void }>()

const values = reactive<Record<string, string>>({ old: '', new: '', again: '' })

watch(() => props.open, () => {
  values.old = ''
  values.new = ''
  values.again = ''
}, { immediate: true })

function submit() {
  if (props.busy) return
  emit('submit', { old: values.old, new: values.new, again: values.again })
}
</script>

<template>
  <a-modal :open="open" :title="texts?.title ?? ''" :width="420" :ok-text="texts?.submit ?? ''" :cancel-text="zh.name.cancel"
           :confirm-loading="busy" centered destroy-on-close @ok="submit" @cancel="emit('close')">
    <label v-for="f in texts?.fields ?? []" :key="f.key" class="field">
      <span class="label">{{ f.label }}</span>
      <a-input-password v-model:value="values[f.key]" :placeholder="f.label" :aria-label="f.label"
                        :autocomplete="f.key === 'old' ? 'current-password' : 'new-password'" @press-enter="submit" />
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
