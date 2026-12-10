<!-- 环形进度（2026-10-26 网页版第 2 期），照电脑版 ui/widgets/ring_progress.py：一枚小圆环，走到几分之几就画几分之几的弧，
     底下一圈底轨；不知道总量时像转圈一样转。圈里不画字（铁律 5 管的是文字，圈本身是界面元素）。颜色一律 var(--…)。 -->
<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ fraction: number; indeterminate?: boolean; size?: number }>()

const px = computed(() => props.size ?? 16)
const r = computed(() => px.value / 2 - px.value * 0.14 / 2 - 0.5)
const circ = computed(() => 2 * Math.PI * r.value)
const dash = computed(() => {
  const f = props.indeterminate ? 0.75 : Math.max(0, Math.min(1, props.fraction))
  return `${circ.value * f} ${circ.value}`
})
</script>

<template>
  <svg class="ring" :class="{ spin: indeterminate }" :width="px" :height="px" :viewBox="`0 0 ${px} ${px}`" aria-hidden="true">
    <circle class="track" :cx="px / 2" :cy="px / 2" :r="r" :stroke-width="px * 0.14" fill="none" />
    <circle class="arc" :cx="px / 2" :cy="px / 2" :r="r" :stroke-width="px * 0.14" fill="none"
            :stroke-dasharray="dash" stroke-linecap="round" :transform="`rotate(-90 ${px / 2} ${px / 2})`" />
  </svg>
</template>

<style scoped>
.ring {
  flex: none;
}

.track {
  stroke: var(--border-ctrl);
}

.arc {
  stroke: var(--accent-primary);
}

.spin {
  animation: ring-spin 1s linear infinite;
}

@keyframes ring-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
