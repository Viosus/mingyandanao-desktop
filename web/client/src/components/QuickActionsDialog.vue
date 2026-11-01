<!-- 首页「你还可以」的「管理」窗（2026-11-01 网页版跟上），照电脑版 ui/widgets/quick_actions_dialog.py：
     一张清单列名册上全部的卡（服务端照 activity/home_actions.catalog 交）：勾着的摆在首页上，没勾的不摆；先后就是首页上的先后——
     选中一条点「上移」「下移」，或者按住拖。底下「确定」才算数，「取消」什么都不改。窗上只有名字（铁律 12）。
     纯界面：交回 (摆的 key 按先后, 不摆的 key)，收拾与存是服务端的事（bll/widgets/quick_actions.tidy）。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import IconButton from './IconButton.vue'

export interface QuickEntry { key: string; title: string; shown: boolean }

const props = defineProps<{
  open: boolean
  entries: QuickEntry[]
  words: { title?: string; up?: string; down?: string; ok?: string; cancel?: string }
}>()
const emit = defineEmits<{ (e: 'done', shown: string[], hidden: string[]): void; (e: 'close'): void }>()

const list = ref<QuickEntry[]>([])
const current = ref(0)
const dragFrom = ref(-1)

watch(() => props.open, (open) => {
  if (!open) return
  list.value = props.entries.map((e) => ({ ...e }))
  current.value = 0
}, { immediate: true })

const canUp = computed(() => current.value > 0)
const canDown = computed(() => current.value >= 0 && current.value < list.value.length - 1)

/** 选中那一条往上（-1）/ 往下（+1）挪一格 */
function move(step: number) {
  const row = current.value
  const target = row + step
  if (row < 0 || target < 0 || target >= list.value.length) return
  const next = list.value.slice()
  const [item] = next.splice(row, 1)
  next.splice(target, 0, item)
  list.value = next
  current.value = target
}

function onDrop(to: number) {
  const from = dragFrom.value
  dragFrom.value = -1
  if (from < 0 || from === to) return
  const next = list.value.slice()
  const [item] = next.splice(from, 1)
  next.splice(to, 0, item)
  list.value = next
  current.value = to
}

function onKey(ev: KeyboardEvent) {
  if (ev.key === 'ArrowUp' && current.value > 0) {
    current.value -= 1
    ev.preventDefault()
  } else if (ev.key === 'ArrowDown' && current.value < list.value.length - 1) {
    current.value += 1
    ev.preventDefault()
  } else if (ev.key === ' ' && list.value[current.value]) {
    list.value[current.value].shown = !list.value[current.value].shown
    ev.preventDefault()
  }
}

function ok() {
  emit('done', list.value.filter((e) => e.shown).map((e) => e.key), list.value.filter((e) => !e.shown).map((e) => e.key))
}
</script>

<template>
  <a-modal :open="open" :title="words.title" :footer="null" centered width="420px" destroy-on-close @cancel="emit('close')">
    <div class="body">
      <ul class="list" role="listbox" tabindex="0" @keydown="onKey">
        <li v-for="(e, i) in list" :key="e.key" :class="{ on: i === current, dragging: i === dragFrom }" role="option"
            :aria-selected="i === current" draggable="true" @click="current = i"
            @dragstart="dragFrom = i" @dragover.prevent @drop.prevent="onDrop(i)" @dragend="dragFrom = -1">
          <a-checkbox v-model:checked="e.shown" @click.stop>{{ e.title }}</a-checkbox>
        </li>
      </ul>
      <div class="side">
        <IconButton icon="chevron-up" :name="words.up || ''" :disabled="!canUp" @click="move(-1)" />
        <IconButton icon="chevron-down" :name="words.down || ''" :disabled="!canDown" @click="move(1)" />
      </div>
    </div>
    <div class="keys">
      <span class="gap" />
      <a-button @click="emit('close')">{{ words.cancel }}</a-button>
      <a-button type="primary" @click="ok">{{ words.ok }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.body {
  display: flex;
  gap: 8px;
  min-height: 320px;
}

.list {
  flex: 1;
  margin: 0;
  padding: 4px 0;
  list-style: none;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  overflow: auto;
  max-height: 50vh;
  outline: none;
}

.list:focus-visible {
  border-color: var(--accent-primary);
}

.list li {
  padding: 6px 10px;
  cursor: grab;
}

.list li.on {
  background: var(--table-sel);
}

.list li.dragging {
  opacity: 0.5;
}

.side {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.keys {
  margin-top: 12px;
  display: flex;
  gap: 8px;
  align-items: center;
}

.gap {
  flex: 1;
}
</style>
