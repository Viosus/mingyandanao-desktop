<!-- 确认卡与工具条共用的那一块（2026-12-06 用户点名要的自然语言说明），照电脑版 ui/widgets/chat_bubbles.py 的 BriefBlock：
     - 逐项行：两列「中文名  值」，值自己折行；值在行里截短了的，全文在悬停里（数据）；
     - 逐件行（每格 / 每条一句）：先摆前几条，其余点一次「另有 N 格」再补一块，直到摆完；存档时没留下的只写还有几条；
     - 原始参数：收在「展开原始参数」后面，点开才摆那一块 JSON（铁律 2：一字不差，只是不摆在面上）；
     - `foldable`（多项卡的每一项）：逐项行与逐件行能「收起明细 / 展开明细」。
     「要做的事」那一句不在这一块里：卡片把它摆在标题下面（多项卡摆在勾选框里），工具条把它摆在名字下面。
     数据由服务端 bll/ai/tool_brief 出、两端同一份；限值由 chat/meta 带来（bll/widgets/chat_text）。 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import { zh } from '../locale/zh-CN'
import { chat } from './chatState'
import type { BriefJson } from './chatTypes'

const props = defineProps<{
  brief?: BriefJson | null
  /** 原始参数那一块（空的不摆那颗键） */
  raw?: string
  foldable?: boolean
  /** 摆在哪儿：卡片上原始参数那一块带框，工具条里不带 */
  where?: 'card' | 'tool'
}>()

const rows = computed(() => props.brief?.rows || [])
const lines = computed(() => props.brief?.lines || [])
const unit = computed(() => props.brief?.unit || '')
const firstCount = computed(() => Math.max(1, chat.meta?.lines_shown || 8))
const pageCount = computed(() => Math.max(1, chat.meta?.lines_page || 300))
/** 点「另有 N 格」补出来的条数 */
const extra = ref(0)
const visible = computed(() => lines.value.slice(0, firstCount.value + extra.value))
const rest = computed(() => Math.max(0, lines.value.length - visible.value.length))
/** 存档时没留下的还有几条（重开的对话） */
const dropped = computed(() => Math.max(0, props.brief?.more || 0))
const hasDetails = computed(() => rows.value.length > 0 || lines.value.length > 0 || dropped.value > 0)
const folded = ref(false)
const rawOpen = ref(false)

function showMore() {
  extra.value += Math.min(pageCount.value, rest.value)
}
</script>

<template>
  <div v-if="hasDetails || raw" class="brief">
    <template v-if="hasDetails && !(foldable && folded)">
      <div v-if="rows.length" class="brief-rows">
        <template v-for="(row, i) in rows" :key="i">
          <span class="brief-name">{{ row.name }}</span>
          <span class="brief-value" data-kind="data" :title="row.full || undefined">{{ row.value }}</span>
        </template>
      </div>
      <p v-if="visible.length" class="brief-lines" data-kind="data">{{ visible.join('\n') }}</p>
      <button v-if="rest" type="button" class="brief-key" @click="showMore">{{ zh.data.moreLines(rest, unit) }}</button>
      <p v-else-if="dropped" class="brief-lines" data-kind="data">{{ zh.data.moreLines(dropped, unit) }}</p>
    </template>
    <div v-if="(foldable && hasDetails) || raw" class="brief-keys">
      <button v-if="foldable && hasDetails" type="button" class="brief-key" @click="folded = !folded">
        {{ folded ? zh.name.rowsUnfold : zh.name.rowsFold }}</button>
      <button v-if="raw" type="button" class="brief-key" @click="rawOpen = !rawOpen">
        {{ rawOpen ? zh.name.rawArgsClose : zh.name.rawArgsOpen }}</button>
    </div>
    <pre v-if="raw && rawOpen" class="brief-raw" :class="where || 'card'" data-kind="data">{{ raw }}</pre>
  </div>
</template>

<style scoped>
.brief {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 4px;
  min-width: 0;
}

.brief-rows {
  display: grid;
  grid-template-columns: max-content 1fr;
  column-gap: 12px;
  row-gap: 2px;
}

.brief-name {
  max-width: 8em;
  color: var(--text-hint);
}

.brief-value {
  min-width: 0;
  color: var(--text-primary);
  white-space: pre-wrap;
  word-break: break-word;
}

.brief-lines {
  margin: 0;
  color: var(--text-secondary);
  white-space: pre-wrap;
  word-break: break-word;
}

.brief-keys {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.brief-key {
  align-self: flex-start;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--accent-primary);
  font-size: calc(13px * var(--font-scale, 1));
  cursor: pointer;
}

.brief-key:hover {
  text-decoration: underline;
}

.brief-raw {
  margin: 0;
  overflow: visible;
  color: var(--text-hint);
  font-family: inherit;
  white-space: pre-wrap;
  word-break: break-word;
}

.brief-raw.card {
  padding: 8px 10px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-button);
  background: var(--bg-panel);
  color: var(--text-secondary);
}
</style>
