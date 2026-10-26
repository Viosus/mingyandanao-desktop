<!-- 会话记录列表上的一张卡（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/brain/visit_list.VisitCard：
     顶上一行加粗的标题 + 淡字「客户 · 时间」+ 状态徽章 +「···」；灰色播放条（播放键 + 录音时长，右边「纪要」「转写」两个文字键；
     笔记没有）；元信息行、转写中那一行或失败原因、主题标签；底下小标签 + 「9月23日 10:36 录音」+「查看解析 / 查看」。
     正在从这里上传的那一场徽章写「上传中」、四颗键灰着（不说为什么）。电话子记录缩进挂在现场那场之下（depth 1），
     现场那场不在眼前这一批里的（孤儿）那一行注明挂在哪一场之下。字全是服务端照 meeting_view.card 写好的。 -->
<script setup lang="ts">
import type { MeetingCard } from '../../brainTypes'
import IconButton from '../IconButton.vue'

const props = defineProps<{
  card: MeetingCard
  depth: number
  orphan: boolean
  names: Record<string, string>
}>()
const emit = defineEmits<{
  (e: 'open', tab: string): void
  (e: 'menu', ev: MouseEvent): void
  (e: 'play'): void
}>()

function more(ev: MouseEvent) {
  if (props.card.menu) emit('menu', ev)
}
</script>

<template>
  <div class="visit-card panel" :class="{ child: depth > 0 }" tabindex="0" @click="emit('open', '')"
       @keydown.enter="emit('open', '')" @contextmenu.prevent="more">
    <div class="top">
      <span class="title" :title="card.title" data-kind="data">{{ card.title }}</span>
      <span class="sub" :title="card.sub" data-kind="data">{{ card.sub }}</span>
      <span class="gap" />
      <span class="chip" :class="card.chip.tone" data-kind="data">{{ card.chip.text }}</span>
      <IconButton icon="more" :name="names.more || ''" :disabled="!card.menu" @click.stop="more" />
    </div>
    <div v-if="card.bar" class="bar" @click.stop>
      <IconButton icon="play" :name="names.play || ''" :disabled="!card.bar.play" @click="emit('play')" />
      <span class="bar-text" data-kind="data">{{ card.bar.text }}</span>
      <button type="button" class="link" :disabled="!card.bar.minutes" @click="emit('open', 'review')">
        {{ names.minutes_link }}</button>
      <button type="button" class="link" :disabled="!card.bar.transcript" @click="emit('open', 'outline')">
        {{ names.transcript_link }}</button>
    </div>
    <div v-if="orphan ? card.meta_orphan : card.meta" class="meta" data-kind="data">
      {{ orphan ? card.meta_orphan : card.meta }}</div>
    <div v-if="card.working" class="working" data-kind="data">{{ card.working }}</div>
    <div v-else-if="card.fail" class="fail" data-kind="data">{{ card.fail }}</div>
    <div v-if="card.topics.length" class="topics">
      <span v-for="(t, i) in card.topics" :key="i" class="topic" data-kind="data">{{ t }}</span>
    </div>
    <div class="bottom">
      <span v-for="(t, i) in card.tags" :key="i" class="tag" data-kind="data">{{ t }}</span>
      <span class="gap" />
      <span class="when" data-kind="data">{{ card.when }}</span>
      <span class="open" data-kind="data">{{ card.open }}</span>
    </div>
  </div>
</template>

<style scoped>
.visit-card {
  padding: 12px 12px 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  cursor: pointer;
  border: 1px solid var(--border-card);
}

.visit-card:hover,
.visit-card:focus-visible {
  border-color: var(--accent-primary);
  outline: none;
}

.visit-card.child {
  margin-left: 32px;
}

.top,
.bar,
.bottom {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.title {
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 50%;
}

.sub {
  color: var(--text-hint);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}

.gap {
  flex: 1;
}

.chip {
  flex: none;
  font-size: 0.75rem;
  padding: 1px 8px;
  border-radius: var(--radius-pill);
  background: var(--bg-chip);
  color: var(--text-secondary);
}

.chip.accent {
  background: var(--accent-soft);
  color: var(--accent-primary);
}

.chip.warn {
  color: var(--state-warn);
}

.chip.error {
  color: var(--state-error);
}

.chip.done {
  color: var(--state-minor);
}

.bar {
  padding: 2px 8px;
  border-radius: var(--radius-button);
  background: var(--bg-panel);
  cursor: default;
}

.bar-text {
  flex: 1;
  color: var(--text-secondary);
}

.link {
  border: 0;
  background: transparent;
  color: var(--accent-primary);
  font: inherit;
  cursor: pointer;
}

.link:disabled {
  color: var(--text-faint);
  cursor: default;
}

.meta,
.when,
.open {
  color: var(--text-hint);
  font-size: 0.875rem;
}

.open {
  color: var(--accent-primary);
}

.working {
  color: var(--state-info);
}

.fail {
  color: var(--state-error);
}

.topics {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.topic,
.tag {
  font-size: 0.75rem;
  padding: 1px 8px;
  border-radius: var(--radius-chip);
  background: var(--bg-chip);
  color: var(--text-secondary);
}

.topic {
  background: var(--accent-soft);
  color: var(--accent-primary);
}
</style>
