<!-- 问一句（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/confirm_dialog.ConfirmDialog：只留问题 + 对象名（铁律 12 / 2026-10-15），
     危险的动作缺省焦点在「取消」（不把「删除」做成回车就按下的那颗）。按 Esc、点遮罩、点「取消」都算没确认。
     字（标题、问题、确认键的名字）由调用方从服务端拿来交进来。 -->
<script setup lang="ts">
import { zh } from '../locale/zh-CN'

withDefaults(defineProps<{ open: boolean; title: string; body: string; ok: string; cancel?: string; danger?: boolean }>(),
  { cancel: '', danger: false })
const emit = defineEmits<{ (e: 'ok'): void; (e: 'cancel'): void }>()
</script>

<template>
  <a-modal :open="open" :title="title" :width="420" centered :mask-closable="true" :footer="null"
           @cancel="emit('cancel')">
    <p class="body" data-kind="data">{{ body }}</p>
    <div class="keys">
      <a-button autofocus @click="emit('cancel')">{{ cancel || zh.name.cancel }}</a-button>
      <a-button type="primary" :danger="danger" @click="emit('ok')">{{ ok }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.body {
  margin: 8px 0 20px;
  white-space: pre-wrap;
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
