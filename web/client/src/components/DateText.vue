<!-- 能手敲、框尾有月历的日期格（2026-10-26 网页版第 2 期），照电脑版 ui/widgets/date_field.DateField(editable=True)：
     写的是日期、却也可能写一句约定的格（合同「交期」可以是 2026-09-30，也可以是「定金到账后 15 个工作日」）。
     照旧是一个能打字的输入框；框尾那枚月历图标（读屏名与悬停就是「日历」）点了、或在框里按 F4 / 下箭头，弹月历，
     点一天写成 YYYY-MM-DD；点框本身是放光标，不弹。哪一格用它由服务端按 bll/widgets/date_kind.looks_like_date 判（电脑版同一份）。 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import { zh } from '../locale/zh-CN'
import IconButton from './IconButton.vue'

const props = withDefaults(defineProps<{ value: string; label: string; disabled?: boolean; placeholder?: string }>(),
  { disabled: false, placeholder: '' })
const emit = defineEmits<{ (e: 'update:value', v: string): void }>()

const open = ref(false)
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/

/** 框里写的正好是一个日子时月历停在那一天；写的是一句约定就不预选 */
const picked = computed(() => (DATE_RE.test(props.value.trim()) ? props.value.trim() : undefined))

function onPick(v: unknown) {
  if (typeof v === 'string' && v) emit('update:value', v)
  open.value = false
}

function onKey(ev: KeyboardEvent) {
  if (ev.key === 'F4' || ev.key === 'ArrowDown') {
    ev.preventDefault()
    if (!props.disabled) open.value = true
  }
}
</script>

<template>
  <div class="date-text">
    <a-input class="text" :value="value" :placeholder="placeholder" :aria-label="label" :disabled="disabled"
             @update:value="(v: string) => emit('update:value', v)" @keydown="onKey" />
    <IconButton icon="calendar" :name="zh.name.calendar" :disabled="disabled" @click="open = !open" />
    <a-date-picker class="anchor" :open="open" :value="picked" value-format="YYYY-MM-DD" placement="bottomRight"
                   :tabindex="-1" aria-hidden="true" @change="onPick" @open-change="(o: boolean) => (open = o)" />
  </div>
</template>

<style scoped>
.date-text {
  position: relative;
  display: flex;
  align-items: center;
  gap: 4px;
}

.text {
  flex: 1;
  min-width: 0;
}

/* 月历挂在这枚看不见的点上（框尾、贴着输入框底边），它自己的输入框不摆出来 */
.anchor {
  position: absolute;
  right: 0;
  bottom: 0;
  width: 1px;
  height: 1px;
  padding: 0;
  border: 0;
  opacity: 0;
  overflow: hidden;
  pointer-events: none;
}
</style>
