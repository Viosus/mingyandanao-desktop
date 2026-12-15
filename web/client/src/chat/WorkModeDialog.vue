<!-- 「改助手」那一扇（2026-10-27 网页版第 4 期，原「创建 / 改工作模式」），照电脑版 ui/widgets/work_mode_dialog.py：
     名称、什么时候用（2026-12-15）、指令、打开的工具（逐组勾）、全程用强模型、归属（我自己 / 公司共享；改的时候归属不变、灰着）。
     2026-12-15 人建的叫「助手」，建由明言AI 带着（「创建助手」），这一扇只从「改助手」打开。
     存不成的那一句写在窗底下、窗不关（同电脑版：on_save 回 False 时留着）；存成了关窗，那一句写在对话下面。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { zh } from '../locale/zh-CN'
import type { WorkMode } from './chatTypes'
import { chat, saveMode } from './chatState'

const props = defineProps<{ open: boolean; mode: WorkMode | null }>()
const emit = defineEmits<{ (e: 'close'): void }>()

const name = ref('')
const when = ref('')
const instructions = ref('')
const groups = ref<string[]>([])
const strong = ref(false)
const shared = ref(false)
const said = ref('')
const saving = ref(false)

const editing = computed(() => props.mode !== null)
const canMine = computed(() => !!chat.modes?.can_mine)
const canShare = computed(() => !!chat.modes?.can_share)

watch(() => [props.open, props.mode], () => {
  if (!props.open) return
  const m = props.mode
  name.value = m?.name || ''
  when.value = m?.when || ''
  instructions.value = m?.instructions || ''
  groups.value = m ? [...m.groups] : []
  strong.value = !!m?.strong
  shared.value = m ? m.shared : !canMine.value
  said.value = ''
}, { immediate: true })

async function save() {
  saving.value = true
  try {
    const got = await saveMode({ db_id: props.mode?.db_id ?? null, name: name.value, instructions: instructions.value,
      groups: groups.value, strong: strong.value, shared: shared.value, when: when.value })
    if (got.ok) emit('close')
    else said.value = got.said
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <a-modal :open="open" :title="editing ? zh.name.editMode : zh.name.createMode" :width="560" :ok-text="zh.name.save"
           :cancel-text="zh.name.cancel" :confirm-loading="saving" destroy-on-close @ok="save" @cancel="emit('close')">
    <label class="field">
      <span class="label">{{ zh.name.modeName }}</span>
      <a-input v-model:value="name" :maxlength="chat.meta?.name_max || 12" :aria-label="zh.name.modeName" />
    </label>
    <label class="field">
      <span class="label">{{ zh.name.modeWhen }}</span>
      <a-input v-model:value="when" :maxlength="chat.meta?.when_max || 60" :aria-label="zh.name.modeWhen" />
    </label>
    <label class="field">
      <span class="label">{{ zh.name.modeInstructions }}</span>
      <a-textarea v-model:value="instructions" :auto-size="{ minRows: 4, maxRows: 10 }"
                  :maxlength="chat.meta?.instructions_max || 2000" :aria-label="zh.name.modeInstructions" />
    </label>
    <div class="field">
      <span class="label">{{ zh.name.modeGroups }}</span>
      <a-checkbox-group v-model:value="groups" class="groups">
        <a-checkbox v-for="g in chat.meta?.groups || []" :key="g.key" :value="g.key">{{ g.label }}</a-checkbox>
      </a-checkbox-group>
    </div>
    <a-checkbox v-model:checked="strong">{{ zh.name.modeStrong }}</a-checkbox>
    <div class="field">
      <span class="label">{{ zh.name.modeOwner }}</span>
      <a-radio-group v-model:value="shared" :disabled="editing">
        <a-radio :value="false" :disabled="!canMine">{{ zh.name.modeMine }}</a-radio>
        <a-radio :value="true" :disabled="!canShare">{{ zh.name.modeShared }}</a-radio>
      </a-radio-group>
    </div>
    <p v-if="said" class="said" data-kind="data">{{ said }}</p>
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

.groups {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
}

.said {
  margin: 8px 0 0;
  color: var(--state-error);
}
</style>
