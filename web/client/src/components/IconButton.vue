<!-- 只有图标的键（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/line_icons.IconButton：
     读屏名与悬停就是这颗键的名字本身（铁律 12：不接「：一句说明」）；灰着就是灰着，不说为什么。 -->
<script setup lang="ts">
import LineIcon from './LineIcon.vue'

withDefaults(defineProps<{ icon: string; name: string; size?: number; disabled?: boolean }>(),
  { size: 16, disabled: false })
const emit = defineEmits<{ (e: 'click', ev: MouseEvent): void }>()
</script>

<template>
  <button class="icon-button" type="button" :aria-label="name" :title="name" :disabled="disabled"
          @click="(ev: MouseEvent) => emit('click', ev)">
    <LineIcon :name="icon" :size="size" />
  </button>
</template>

<style scoped>
.icon-button {
  flex: none;
  display: grid;
  place-items: center;
  width: calc(36px * var(--font-scale, 1));
  height: calc(36px * var(--font-scale, 1));
  padding: 0;
  border: 0;
  border-radius: var(--radius-button);
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}

.icon-button:hover:not(:disabled) {
  background: var(--bg-hover);
  color: var(--accent-primary);
}

.icon-button:active:not(:disabled) {
  transform: translateY(1px);
}

.icon-button:disabled {
  color: var(--text-faint);
  cursor: default;
}
</style>
