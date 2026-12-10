<!-- 右键菜单（2026-10-26 网页版第 1 期）：摆在鼠标那一点，点了一项、点别处、按 Esc 就收。
     项只有名字；灰着的项灰着、不说为什么（铁律 12）。危险的项（删除）用错误色。放不下就往左 / 往上挪进窗里。
     第 2 期：子菜单（「改状态」那种，悬停往右展开，右边放不下往左）与打勾的项（当前那一个），同电脑版 QMenu.addMenu / checkable。 -->
<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import type { MenuEntry } from '../types'
import LineIcon from './LineIcon.vue'

const props = defineProps<{ open: boolean; x: number; y: number; items: MenuEntry[] }>()
const emit = defineEmits<{ (e: 'pick', key: string): void; (e: 'close'): void }>()

const box = ref<HTMLElement | null>(null)
const pos = ref({ left: 0, top: 0 })
/** 展开着的子菜单是哪一项、往哪边开 */
const sub = ref<{ key: string; left: boolean } | null>(null)

function showSub(entry: MenuEntry, ev: MouseEvent) {
  if (!entry.children?.length || entry.disabled) {
    sub.value = null
    return
  }
  const row = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  sub.value = { key: entry.key, left: row.right + 180 > window.innerWidth }
}

function place() {
  const el = box.value
  const w = el?.offsetWidth ?? 0
  const h = el?.offsetHeight ?? 0
  pos.value = {
    left: Math.max(4, Math.min(props.x, window.innerWidth - w - 4)),
    top: Math.max(4, Math.min(props.y, window.innerHeight - h - 4)),
  }
}

function onDown(ev: MouseEvent) {
  if (box.value && !box.value.contains(ev.target as Node)) emit('close')
}

function onKey(ev: KeyboardEvent) {
  if (ev.key === 'Escape') emit('close')
}

function arm(on: boolean) {
  const fn = on ? window.addEventListener : window.removeEventListener
  fn('mousedown', onDown, true)
  fn('keydown', onKey, true)
  fn('blur', close)
  fn('resize', close)
}

function close() {
  emit('close')
}

watch(() => props.open, async (open) => {
  arm(open)
  if (open) {
    pos.value = { left: props.x, top: props.y }
    sub.value = null
    await nextTick()
    place()
  }
})

onBeforeUnmount(() => arm(false))

function pick(entry: MenuEntry) {
  if (entry.disabled || entry.divider || entry.children?.length) return
  emit('close')
  emit('pick', entry.key)
}
</script>

<template>
  <Teleport to="body">
    <div v-if="open" ref="box" class="context-menu" role="menu"
         :style="{ left: `${pos.left}px`, top: `${pos.top}px` }" @contextmenu.prevent>
      <template v-for="entry in items" :key="entry.key">
        <div v-if="entry.divider" class="divider" role="separator" />
        <div v-else-if="entry.children?.length" class="parent" @mouseenter="showSub(entry, $event)">
          <button type="button" role="menuitem" class="entry" aria-haspopup="menu" :disabled="entry.disabled"
                  @click="showSub(entry, $event)">
            {{ entry.label }}<LineIcon name="chevron-right" :size="12" class="more" />
          </button>
          <div v-if="sub?.key === entry.key" class="context-menu sub" :class="{ left: sub.left }" role="menu">
            <button v-for="child in entry.children" :key="child.key" type="button" role="menuitemradio"
                    class="entry" :aria-checked="!!child.checked" :class="{ danger: child.danger }"
                    :disabled="child.disabled" @click="pick(child)">
              <span class="mark"><LineIcon v-if="child.checked" name="check" :size="12" /></span>{{ child.label }}
            </button>
          </div>
        </div>
        <button v-else type="button" role="menuitem" class="entry"
                :class="{ danger: entry.danger }" :disabled="entry.disabled" @mouseenter="sub = null" @click="pick(entry)">
          {{ entry.label }}
        </button>
      </template>
    </div>
  </Teleport>
</template>

<style scoped>
.context-menu {
  position: fixed;
  z-index: 1000;
  min-width: 160px;
  padding: 4px;
  background: var(--menu-bg);
  color: var(--menu-text);
  border: 1px solid var(--border-ctrl);
  border-radius: var(--radius-card);
  box-shadow: 0 6px 14px -8px var(--shadow-base);
}

.entry {
  display: block;
  width: 100%;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  padding: 6px 12px;
  border-radius: var(--radius-button);
  cursor: pointer;
  white-space: nowrap;
}

.entry:hover:not(:disabled) {
  background: var(--menu-sel);
}

.entry:disabled {
  color: var(--text-faint);
  cursor: default;
}

.entry.danger:not(:disabled) {
  color: var(--state-error);
}

.divider {
  margin: 4px 0;
  border-top: 1px solid var(--border-subtle);
}

.parent {
  position: relative;
}

.parent > .entry {
  display: flex;
  align-items: center;
}

.more {
  margin-left: auto;
  padding-left: 12px;
  color: var(--text-hint);
}

.mark {
  display: inline-flex;
  width: 16px;
  margin-left: -4px;
}

.sub {
  position: absolute;
  top: -4px;
  left: 100%;
}

.sub.left {
  left: auto;
  right: 100%;
}
</style>
