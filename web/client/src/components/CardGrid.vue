<!-- 卡片网格（2026-10-26 网页版第 1 期），照电脑版 ui/widgets/card_grid.py：
     - 一行最多 6 张、每张不窄于 168px、空隙 12px、文件夹卡片高 136、文件卡片高 116（同电脑版 ui.yaml cards 段的缺省）；
     - 月份组头占满一行，选不中；
     - 文件夹卡片：最大那行是项目名称（缺了用浅灰、不加粗，免得像真名字），下面客户 / 订单号，左下角时间；
       文件卡片：左上一枚类型角标（几个 ASCII 字母），加粗的文件名、单据类型，左下角时间；
     - 单击只选中；Ctrl / Shift 多选；点空白处清掉选中；双击或回车打开；右键先选中再弹菜单（composables/selection.ts）。
     卡片上的字全是服务端照电脑版 card_text 算好的数据；悬停是这张卡片的全文（数据）。
     第 2 期：每张卡片带 `data-card-key`（拖文件进来时页面按它认落在哪一张上），`dropKey` 那一张画成拖放高亮（界面元素）。 -->
<script setup lang="ts">
import { computed } from 'vue'
import type { CardJson } from '../types'

const props = withDefaults(defineProps<{
  items: CardJson[]
  selected: (number | string)[]
  kind?: 'folder' | 'file'
  emptyText?: string
  /** 一行最多几张（资源页 6；首页 4，首页的卡大一号，同电脑版 home.folder_max_columns） */
  maxColumns?: number
  minWidth?: number
  /** 拖着文件停在哪一张上（画成拖放高亮） */
  dropKey?: number | string | null
  /** 卡片能不能按住拖出去（文件卡片：拖到桌面 = 下载） */
  dragOut?: boolean
  /** AI 收件箱状态片的颜色（第 7 期）：级别 → [字色变量, 底色变量, 底色透明度 0～255]，服务端照电脑版
   *  card_text.INBOX_COLORS 交过来；颜色一律 var(--…) */
  chipColors?: Record<string, [string, string, number]>
}>(), { kind: 'folder', emptyText: '', maxColumns: 6, minWidth: 168, dropKey: null, dragOut: false,
  chipColors: () => ({}) })

/** 状态片的样子：字色、底色；透明度小于 255 的底由 ::before 那一层按这个透明度铺（同电脑版 _paint_status）。
 *  认不得的级别按 ok 画 */
function chipStyle(level: string): Record<string, string> {
  const got = props.chipColors[level] || props.chipColors.ok
  if (!got) return {}
  const [fg, bg, alpha] = got
  return { '--chip-fg': `var(${fg})`, '--chip-bg': `var(${bg})`, '--chip-alpha': String(Math.max(0, Math.min(255, alpha)) / 255) }
}

const emit = defineEmits<{
  (e: 'pick', key: number | string, ev: MouseEvent | KeyboardEvent): void
  (e: 'open', item: CardJson): void
  (e: 'menu', ev: MouseEvent, item: CardJson | null): void
  (e: 'clear'): void
  (e: 'dragout', ev: DragEvent, item: CardJson): void
}>()

const cards = computed(() => props.items.filter((c) => c.kind !== 'header'))

function isOn(item: CardJson) {
  return props.selected.includes(item.key)
}

function onKey(ev: KeyboardEvent) {
  const list = cards.value
  if (!list.length) return
  const cur = list.findIndex((c) => props.selected.includes(c.key))
  if (ev.key === 'Enter' && cur >= 0) {
    ev.preventDefault()
    emit('open', list[cur])
    return
  }
  const step = ev.key === 'ArrowRight' || ev.key === 'ArrowDown' ? 1 : ev.key === 'ArrowLeft' || ev.key === 'ArrowUp' ? -1 : 0
  if (!step) return
  ev.preventDefault()
  const next = list[Math.max(0, Math.min(list.length - 1, (cur < 0 ? 0 : cur + step)))]
  emit('pick', next.key, ev)
}
</script>

<template>
  <div class="card-grid" :class="kind" :style="{ '--cols': maxColumns, '--min': `${minWidth}px` }" tabindex="0"
       @keydown="onKey" @click.self="emit('clear')"
       @contextmenu.self.prevent="emit('menu', $event, null)">
    <template v-for="item in items" :key="`${item.kind}:${item.key}`">
      <div v-if="item.kind === 'header'" class="group-head" data-kind="data" @click="emit('clear')">{{ item.title }}</div>
      <div
        v-else
        class="card"
        :class="{ on: isOn(item), drop: dropKey !== null && dropKey === item.key }"
        :data-card-key="item.key"
        :draggable="dragOut"
        :title="item.tooltip"
        data-kind="data"
        @click="(ev: MouseEvent) => emit('pick', item.key, ev)"
        @dblclick="emit('open', item)"
        @contextmenu.prevent="(ev: MouseEvent) => emit('menu', ev, item)"
        @dragstart="(ev: DragEvent) => emit('dragout', ev, item)"
      >
        <div class="top">
          <span v-if="item.badge" class="badge">{{ item.badge }}</span>
          <span class="title" :class="{ missing: item.title_missing }">{{ item.title }}</span>
        </div>
        <div v-for="(line, i) in item.lines" :key="i" class="line">{{ line }}</div>
        <div class="footer">
          <span class="footer-text">{{ item.footer }}</span>
          <span v-if="item.status" class="chip" :style="chipStyle(item.status_level ?? '')" data-kind="data">{{ item.status }}</span>
        </div>
      </div>
    </template>
    <div v-if="!cards.length && emptyText" class="empty" data-kind="data">{{ emptyText }}</div>
  </div>
</template>

<style scoped>
.card-grid {
  --gap: 12px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(max(var(--min, 168px), calc((100% - (var(--cols, 6) - 1) * var(--gap)) / var(--cols, 6))), 1fr));
  gap: var(--gap);
  align-content: start;
  outline: none;
  min-height: 100%;
}

.group-head {
  grid-column: 1 / -1;
  color: var(--text-secondary);
  font-weight: 600;
  padding: 6px 2px 0;
}

.card {
  box-sizing: border-box;
  height: 136px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  background: var(--bg-card);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-card);
  cursor: default;
  user-select: none;
  overflow: hidden;
}

.file .card {
  height: 116px;
}

.card:hover {
  border-color: var(--border-ctrl);
  background: var(--bg-hover);
}

.card.on {
  border-color: var(--accent-primary);
  background: var(--table-sel);
}

.card.drop {
  border: 2px solid var(--accent-primary);
  background: var(--bg-active);
}

.top {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.badge {
  flex: none;
  font-size: 0.75rem;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--accent-soft);
  color: var(--accent-primary);
}

.title {
  font-size: 1.0625rem;
  font-weight: 700;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file .title {
  font-size: 0.9375rem;
}

.title.missing {
  font-weight: 400;
  color: var(--text-hint);
}

.line {
  color: var(--text-secondary);
  font-size: 0.875rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.footer {
  margin-top: auto;
  color: var(--text-hint);
  font-size: 0.8125rem;
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.footer-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* AI 收件箱状态片（第 7 期，同电脑版 card_grid._paint_status）：一块圆角淡底 + 状态词 */
.chip {
  position: relative;
  flex: none;
  max-width: 60%;
  padding: 1px 8px;
  border-radius: 4px;
  color: var(--chip-fg);
  font-size: 0.75rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  isolation: isolate;
}

.chip::before {
  content: '';
  position: absolute;
  inset: 0;
  z-index: -1;
  border-radius: 4px;
  background: var(--chip-bg);
  opacity: var(--chip-alpha);
}

.empty {
  grid-column: 1 / -1;
  padding: 40px 0;
  text-align: center;
  color: var(--text-hint);
}
</style>
