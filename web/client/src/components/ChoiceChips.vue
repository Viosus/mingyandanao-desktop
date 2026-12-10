<!-- 一排可选的小标签（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/brain/choice_chips.ChoiceChips：
     点一颗选中、再点一下取消（clearable 时）；**服务器上的值不在选项里时多摆一颗保住它**（不许悄悄换成别的、也不许丢）。
     选项与值都是数据（客户类型、企业性质、决策角色，或会话记录的状态筛选），字由服务端给。 -->
<script setup lang="ts">
import { computed } from 'vue'

interface Option {
  value: string
  label: string
}

const props = withDefaults(defineProps<{
  options: (string | Option)[]
  value: string | null
  clearable?: boolean
  disabled?: boolean
}>(), { clearable: true, disabled: false })

const emit = defineEmits<{ (e: 'update:value', v: string | null): void }>()

const items = computed<Option[]>(() => {
  const list = props.options.map((o) => (typeof o === 'string' ? { value: o, label: o } : o))
  const cur = props.value
  if (cur !== null && cur !== '' && !list.some((o) => o.value === cur)) list.push({ value: cur, label: cur })
  return list
})

function pick(v: string) {
  if (props.disabled) return
  if (v === props.value) {
    if (props.clearable) emit('update:value', null)
    return
  }
  emit('update:value', v)
}
</script>

<template>
  <div class="chips" role="radiogroup">
    <button
      v-for="o in items"
      :key="o.value"
      type="button"
      class="chip"
      role="radio"
      :aria-checked="o.value === value"
      :class="{ on: o.value === value }"
      :disabled="disabled"
      data-kind="data"
      @click="pick(o.value)"
    >{{ o.label }}</button>
  </div>
</template>

<style scoped>
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.chip {
  padding: 3px 12px;
  border: 1px solid var(--border-ctrl);
  border-radius: 999px;
  background: var(--bg-card);
  color: var(--text-secondary);
  font: inherit;
  font-size: 0.875rem;
  cursor: pointer;
}

.chip:hover:not(:disabled) {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
}

.chip.on {
  border-color: var(--accent-primary);
  background: var(--accent-soft);
  color: var(--accent-primary);
}

.chip:disabled {
  cursor: default;
  color: var(--text-faint);
}
</style>
