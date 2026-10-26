<!-- 一个视图一条状态（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/brain/state_panel.StatePanel：
     正在取 / 一句结果 / 没取回来的原因，外加最多一颗动作键（重试、刷新列表、重新读一遍、现在决定……这些都是动作，不是指路）。
     「列不出」绝不说成「没有」：说的话全由服务端给（结果与原因），这里只摆；语气：info / warn / error。 -->
<script setup lang="ts">
defineProps<{ text: string; tone?: string; busy?: boolean; action?: string }>()
const emit = defineEmits<{ (e: 'action'): void }>()
</script>

<template>
  <div v-if="text" class="state-line" :class="[tone || 'info', { busy }]" role="status">
    <span v-if="busy" class="spin" aria-hidden="true" />
    <span class="text" data-kind="data">{{ text }}</span>
    <a-button v-if="action" size="small" @click="emit('action')">{{ action }}</a-button>
  </div>
</template>

<style scoped>
.state-line {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-radius: var(--radius-button);
  background: var(--bg-panel);
  color: var(--text-secondary);
  user-select: text;
}

.state-line.warn {
  color: var(--state-warn);
}

.state-line.error {
  color: var(--state-error);
}

.text {
  flex: 1;
  min-width: 0;
  white-space: pre-wrap;
}

.spin {
  flex: none;
  width: 14px;
  height: 14px;
  border: 2px solid var(--border-ctrl);
  border-top-color: var(--accent-primary);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
