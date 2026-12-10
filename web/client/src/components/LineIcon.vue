<!-- 线条图标：数据由 tools/make_web_icons.py 从电脑版 ui/widgets/line_icons.py 生成，名字两端一样。
     图标是界面元素不是文字（铁律 5 管文字）；读屏名与悬停由用它的那颗键给（就是那颗键的名字）。 -->
<script setup lang="ts">
import { computed } from 'vue'
import { ALIASES, ICONS, STROKE } from '../icons/lineIcons'

const props = withDefaults(defineProps<{ name: string; size?: number }>(), { size: 16 })

const body = computed(() => ICONS[ALIASES[props.name] ?? props.name] ?? '')
const box = computed(() => `calc(${props.size}px * var(--font-scale, 1) * var(--icon-scale, 1.5))`)
</script>

<template>
  <svg
    class="line-icon"
    :style="{ width: box, height: box }"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="STROKE"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
    v-html="body"
  />
</template>

<style scoped>
.line-icon {
  flex: none;
  display: block;
}
</style>
