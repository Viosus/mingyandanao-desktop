<!-- 返回圆钮（2026-10-26 网页版第 0 期），照电脑版 ui/widgets/back_fab.py：工作区右下角一枚实心主色圆，
     读屏名与悬停就是「返回」；没得回就藏起来。先问当前页有没有页内那一层（文件夹、详情），再退应用内的上一页。 -->
<script setup lang="ts">
import LineIcon from '../components/LineIcon.vue'
import { zh } from '../locale/zh-CN'

defineProps<{ visible: boolean }>()
const emit = defineEmits<{ (e: 'back'): void }>()
</script>

<template>
  <button v-if="visible" class="back-fab" type="button" :aria-label="zh.name.back" :title="zh.name.back"
          @click="emit('back')">
    <LineIcon name="chevron-left" :size="18" />
  </button>
</template>

<style scoped>
.back-fab {
  position: absolute;
  right: 24px;
  bottom: 20px;
  width: 52px;
  height: 52px;
  border-radius: 50%;
  border: 0;
  display: grid;
  place-items: center;
  background: var(--accent-primary);
  color: var(--text-inverse);
  cursor: pointer;
  z-index: 10;
}

.back-fab:active {
  transform: translateY(1px);
}
</style>
