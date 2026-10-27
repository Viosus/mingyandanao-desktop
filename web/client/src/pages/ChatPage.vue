<!-- 整页明言AI（2026-10-27 网页版第 4 期）：侧栏「明言AI」点进来就是它，同电脑版占满工作区那一种摆法。
     这一页不铺网格底（同电脑版 backdrop_grid = False：大段文字的阅读面要干净）。
     内容与右半边 AI 栏是同一份（chat/ChatPanel.vue + chat/chatState.ts）；这一页开着时右半边那一栏不摆。 -->
<script setup lang="ts">
import ChatPanel from '../chat/ChatPanel.vue'
</script>

<template>
  <div class="page-root plain chat-page">
    <ChatPanel host="page" />
  </div>
</template>

<style scoped>
.chat-page {
  height: 100%;
  padding: 0;
}
</style>
