<!-- 新手引导的气泡（2026-10-27 网页版第 8 期），照电脑版 ui/widgets/coach_mark.py：
     - 气泡贴在锚的下面（放不下摆上面、再不行摆右边），一枚三角指过去；锚上一圈会呼吸的描边；锚找不到就居中摆；
     - 「第几步 / 共几步」、「跳过」、「下一步」（最后一步写「知道了」）——键上的名字由服务端交，同电脑版气泡一份；
     - Esc = 跳过；窗口大小变了、页面滚了按新位置再摆。
     网页上没有小眼睛，所以气泡上也不画那只眼睛。 -->
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { zh } from '../locale/zh-CN'
import { advance, isLast, remeasure, skip, tour } from './tour'

const BUBBLE_W = 340
const GAP = 12
const MARGIN = 8

const bubble = ref<HTMLElement | null>(null)
const pos = ref({ left: 0, top: 0, arrow: 'up' as 'up' | 'down' | 'left' | 'none', arrowAt: 24 })

const step = computed(() => (tour.kind ? tour.steps[tour.i] : null))
const counter = computed(() => `${tour.i + 1} / ${Math.max(1, tour.steps.length)}`)
const nextName = computed(() => (isLast() ? tour.data?.buttons.done : tour.data?.buttons.next) ?? '')

function place() {
  const el = bubble.value
  if (!el || !step.value) return
  const w = el.offsetWidth || BUBBLE_W
  const h = el.offsetHeight || 120
  const vw = window.innerWidth
  const vh = window.innerHeight
  const r = tour.rect
  if (!r) {
    pos.value = { left: (vw - w) / 2, top: Math.max(MARGIN, (vh - h) / 2), arrow: 'none', arrowAt: 0 }
    return
  }
  const clampX = (x: number) => Math.max(MARGIN, Math.min(x, vw - w - MARGIN))
  const cx = r.left + r.width / 2
  const cy = r.top + r.height / 2
  const besideTop = Math.max(MARGIN, Math.min(cy - h / 2, vh - h - MARGIN))
  if (tour.onSidebar && r.left + r.width + GAP + w <= vw - MARGIN) {
    // 侧栏上的那一项：摆在侧栏右边，不压着下面那几项（下一步要指的正是它们）
    pos.value = { left: r.left + r.width + GAP, top: besideTop, arrow: 'left', arrowAt: Math.max(16, Math.min(cy - besideTop, h - 16)) }
    return
  }
  if (r.top + r.height + GAP + h <= vh - MARGIN) {
    const left = clampX(cx - w / 2)
    pos.value = { left, top: r.top + r.height + GAP, arrow: 'up', arrowAt: Math.max(16, Math.min(cx - left, w - 16)) }
    return
  }
  if (r.top - GAP - h >= MARGIN) {
    const left = clampX(cx - w / 2)
    pos.value = { left, top: r.top - GAP - h, arrow: 'down', arrowAt: Math.max(16, Math.min(cx - left, w - 16)) }
    return
  }
  pos.value = { left: clampX(r.left + r.width + GAP), top: besideTop, arrow: 'left',
    arrowAt: Math.max(16, Math.min(cy - besideTop, h - 16)) }
}

watch(() => [tour.rect, tour.i, tour.kind, tour.onSidebar], async () => {
  await nextTick()
  place()
}, { deep: true })

function onKey(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && tour.kind) {
    ev.preventDefault()
    skip()
  }
}

let follow: number | undefined

function onResize() {
  remeasure()
}

onMounted(() => {
  window.addEventListener('keydown', onKey)
  window.addEventListener('resize', onResize)
  window.addEventListener('scroll', onResize, true)
  // 锚会跟着页面内容挪（列表刚读回来、侧栏刚展开），露着的时候隔一会儿再量一遍
  follow = window.setInterval(() => { if (tour.kind) remeasure() }, 400)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('resize', onResize)
  window.removeEventListener('scroll', onResize, true)
  window.clearInterval(follow)
})

const ring = computed(() => {
  const r = tour.rect
  if (!r) return null
  return { left: `${r.left - 4}px`, top: `${r.top - 4}px`, width: `${r.width + 8}px`, height: `${r.height + 8}px` }
})
</script>

<template>
  <template v-if="step">
    <div v-if="ring" class="tour-ring" :style="ring" />
    <div
      ref="bubble"
      class="tour-bubble"
      role="dialog"
      :aria-label="zh.name.tour"
      :style="{ left: `${pos.left}px`, top: `${pos.top}px`, width: `${BUBBLE_W}px` }"
    >
      <span v-if="pos.arrow !== 'none'" class="arrow" :class="pos.arrow"
            :style="pos.arrow === 'left' ? { top: `${pos.arrowAt}px` } : { left: `${pos.arrowAt}px` }" />
      <p class="text" data-kind="data">{{ step.text }}</p>
      <div class="bar">
        <span class="step" data-kind="data">{{ counter }}</span>
        <a-button size="small" type="text" @click="skip">{{ tour.data?.buttons.skip }}</a-button>
        <a-button size="small" type="primary" @click="advance">{{ nextName }}</a-button>
      </div>
    </div>
  </template>
</template>

<style scoped>
.tour-ring {
  position: fixed;
  z-index: 1999;
  pointer-events: none;
  border: 2px solid var(--accent-primary);
  border-radius: var(--radius-button);
  animation: tour-breathe 1100ms ease-in-out infinite;
}

@keyframes tour-breathe {
  0%,
  100% {
    opacity: 0.45;
  }
  50% {
    opacity: 1;
  }
}

.tour-bubble {
  position: fixed;
  z-index: 2000;
  box-sizing: border-box;
  padding: 14px 16px 10px;
  background: var(--bg-card);
  color: var(--text-primary);
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  box-shadow: 0 8px 20px -10px var(--shadow-base);
}

.text {
  margin: 0 0 10px;
  line-height: 1.6;
}

.bar {
  display: flex;
  align-items: center;
  gap: 6px;
}

.step {
  margin-right: auto;
  color: var(--text-hint);
  font-size: 0.875rem;
}

.arrow {
  position: absolute;
  width: 12px;
  height: 12px;
  background: var(--bg-card);
  border: 1px solid var(--border-card);
  transform: rotate(45deg);
}

.arrow.up {
  top: -7px;
  margin-left: -6px;
  border-right: 0;
  border-bottom: 0;
}

.arrow.down {
  bottom: -7px;
  margin-left: -6px;
  border-left: 0;
  border-top: 0;
}

.arrow.left {
  left: -7px;
  margin-top: -6px;
  border-right: 0;
  border-top: 0;
}
</style>
