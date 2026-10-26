<!-- 会话记录详情里一个页签的内容块（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/brain/visit_detail.VisitDetail：
     一节（标题 + 几行）、说明条（错误 / 提醒色）、订单信息核对那一块（能折起来；展开时缺漏与风险挪进这一块、过程提醒里不再摆）、
     转写全文与补充资料两块由页面另取（这里只占位置）。每一行的字都是服务端照 bll/brain/meeting_view 写好的，这里只按种类摆：
     topic 加粗、body 正文、muted 淡字、sub 小标题、row「[标签] 时间 原话」、todo 勾选框、kv 两列、cardbar 一张小条、warnbar 提醒色几行。 -->
<script setup lang="ts">
import { ref } from 'vue'
import type { Block, BlockItem } from '../../brainTypes'

defineProps<{ blocks: Block[] }>()
const emit = defineEmits<{ (e: 'todo', id: number, done: boolean): void }>()

const folded = ref<Record<string, boolean>>({})

function isOpen(b: Block): boolean {
  const key = b.key || ''
  return key in folded.value ? !folded.value[key] : !!b.open
}

function toggle(b: Block) {
  const key = b.key || ''
  folded.value = { ...folded.value, [key]: isOpen(b) }
}

function orderOpen(blocks: Block[]): boolean {
  const fold = blocks.find((b) => b.type === 'fold' && b.key === 'order')
  return fold ? isOpen(fold) : false
}

function alertsFor(b: Block, blocks: Block[]): Block | null {
  return (orderOpen(blocks) ? b.when_open : b.when_closed) ?? null
}

function items(b: Block | null | undefined): BlockItem[] {
  return b?.items ?? []
}
</script>

<template>
  <div class="blocks">
    <template v-for="(b, bi) in blocks" :key="bi">
      <section v-if="b.type === 'bar'" class="bar" :class="b.tone">
        <div v-if="b.title" class="bar-title" data-kind="data">{{ b.title }}</div>
        <div v-for="(it, i) in items(b)" :key="i" :class="it.t" data-kind="data">{{ it.text }}</div>
      </section>

      <section v-else-if="b.type === 'fold'" class="section">
        <div class="fold-head">
          <span class="section-title" data-kind="data">{{ b.title }}</span>
          <button type="button" class="link" @click="toggle(b)">{{ isOpen(b) ? b.collapse : b.expand }}</button>
        </div>
        <template v-if="isOpen(b)">
          <template v-for="(it, i) in items(b)" :key="i">
            <div v-if="it.t === 'kv'" class="kv">
              <template v-for="(r, j) in it.rows" :key="j">
                <span class="kv-k" data-kind="data">{{ r[0] }}</span>
                <span class="kv-v" :class="{ missing: r[2] }" data-kind="data">{{ r[1] }}</span>
              </template>
            </div>
            <div v-else-if="it.t === 'cardbar'" class="bar" :class="it.tone">
              <div class="bar-title" data-kind="data">{{ it.title }}</div>
              <div v-if="it.body" class="text" data-kind="data">{{ it.body }}</div>
            </div>
            <div v-else :class="it.t" data-kind="data">{{ it.text }}</div>
          </template>
        </template>
      </section>

      <template v-else-if="b.type === 'alerts'">
        <section v-if="alertsFor(b, blocks)" class="section">
          <div class="section-title" data-kind="data">{{ alertsFor(b, blocks)?.title }}</div>
          <div v-for="(it, i) in items(alertsFor(b, blocks))" :key="i" class="bar" :class="it.tone">
            <div class="bar-title" data-kind="data">{{ it.title }}</div>
            <div v-if="it.body" class="text" data-kind="data">{{ it.body }}</div>
          </div>
        </section>
      </template>

      <section v-else-if="b.type === 'transcript' || b.type === 'attachments'" class="section">
        <div class="section-title" data-kind="data">{{ b.title }}</div>
        <slot :name="b.type" />
      </section>

      <section v-else class="section">
        <div class="section-title" data-kind="data">{{ b.title }}</div>
        <template v-for="(it, i) in items(b)" :key="i">
          <div v-if="it.t === 'row'" class="row">
            <span v-if="it.tag" class="tag" data-kind="data">{{ it.tag }}</span>
            <span v-if="it.clock" class="clock" data-kind="data">{{ it.clock }}</span>
            <span class="body" data-kind="data">{{ it.text }}</span>
          </div>
          <label v-else-if="it.t === 'todo'" class="todo">
            <a-checkbox :checked="it.done" :disabled="it.id === null || it.id === undefined"
                        @change="(e: any) => it.id != null && emit('todo', it.id, e.target.checked)" />
            <span class="todo-text">
              <span :class="{ done: it.done }" data-kind="data">{{ it.text }}</span>
              <span v-for="(d, j) in it.details" :key="j" class="muted" data-kind="data">{{ d }}</span>
            </span>
          </label>
          <div v-else-if="it.t === 'warnbar'" class="bar warn">
            <div v-for="(line, j) in it.lines" :key="j" data-kind="data">{{ line }}</div>
          </div>
          <div v-else-if="it.t === 'cardbar'" class="bar" :class="it.tone">
            <div class="bar-title" data-kind="data">{{ it.title }}</div>
            <div v-if="it.body" class="text" data-kind="data">{{ it.body }}</div>
          </div>
          <div v-else :class="it.t" data-kind="data">{{ it.text }}</div>
        </template>
      </section>
    </template>
  </div>
</template>

<style scoped>
.blocks {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.section-title {
  font-weight: 600;
  font-size: 1rem;
}

.fold-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  border-radius: var(--radius-card);
  background: var(--bg-panel);
}

.link {
  border: 0;
  background: transparent;
  color: var(--accent-primary);
  font: inherit;
  cursor: pointer;
}

.bar {
  padding: 8px 12px;
  border-radius: var(--radius-card);
  background: var(--bg-panel);
  border-left: 3px solid var(--state-info);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.bar.warn {
  border-left-color: var(--state-warn);
}

.bar.error {
  border-left-color: var(--state-error);
}

.bar-title,
.topic {
  font-weight: 600;
}

.sub {
  font-weight: 600;
  color: var(--text-secondary);
  margin-top: 4px;
}

.note,
.muted,
.clock {
  color: var(--text-hint);
  font-size: 0.875rem;
}

.body,
.text {
  white-space: pre-wrap;
  user-select: text;
}

.row {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.tag {
  flex: none;
  font-size: 0.75rem;
  padding: 0 6px;
  border-radius: var(--radius-chip);
  background: var(--accent-soft);
  color: var(--accent-primary);
}

.todo {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.todo-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.done {
  color: var(--text-hint);
  text-decoration: line-through;
}

.kv {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 4px 14px;
}

.kv-k {
  color: var(--text-secondary);
}

.kv-v.missing {
  color: var(--text-hint);
}
</style>
