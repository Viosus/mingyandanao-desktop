<!-- 挑一个（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/brain/choice_dialog.ChoiceDialog：标题、一句问题、几颗选项，
     有值时多一颗「清掉」那一类的键（解除关联 / 不指定联系人 / 清除标注 / 清除）。服务器上的值不在选项里时多摆一项保住它。
     字全由调用方从服务端交进来。 -->
<script setup lang="ts">
import { computed } from 'vue'
import { zh } from '../../locale/zh-CN'

interface Option {
  value: string | number
  label: string
}

const props = defineProps<{
  open: boolean
  title: string
  prompt?: string
  note?: string
  options: Option[]
  current: string | number | null
  clearText?: string
}>()
const emit = defineEmits<{ (e: 'pick', v: string | number | null): void; (e: 'cancel'): void }>()

const items = computed(() => {
  const list = [...props.options]
  const cur = props.current
  if (cur !== null && cur !== '' && !list.some((o) => o.value === cur)) list.push({ value: cur, label: String(cur) })
  return list
})
</script>

<template>
  <a-modal :open="open" :title="title" :width="440" centered :footer="null" @cancel="emit('cancel')">
    <p v-if="prompt" class="prompt" data-kind="data">{{ prompt }}</p>
    <p v-if="note" class="note" data-kind="data">{{ note }}</p>
    <div class="options">
      <a-button v-for="o in items" :key="String(o.value)" :type="o.value === current ? 'primary' : 'default'"
                class="option" @click="emit('pick', o.value)">{{ o.label }}</a-button>
    </div>
    <div class="keys">
      <a-button v-if="clearText" @click="emit('pick', null)">{{ clearText }}</a-button>
      <span class="gap" />
      <a-button @click="emit('cancel')">{{ zh.name.cancel }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.prompt {
  margin: 4px 0 6px;
}

.note {
  margin: 0 0 8px;
  color: var(--text-hint);
}

.options {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 50vh;
  overflow: auto;
}

.option {
  text-align: left;
  white-space: normal;
  height: auto;
}

.keys {
  display: flex;
  margin-top: 14px;
  gap: 8px;
}

.gap {
  flex: 1;
}
</style>
