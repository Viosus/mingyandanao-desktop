<!-- Ctrl+K 快速跳转（2026-10-26 网页版第 0 期），照电脑版 ui/widgets/quick_switcher.py：
     - 占位只写「搜索」；查询交给服务端（bll/search/quick：页面、订单、客户、文件），按组摆；
     - 没查完只说「正在查」，**查完了、查的正是眼前这几个字、零条**才说没有找到（空 ≠ 没查成，电脑版 2026-09-24 那条）；
     - 某一组列不出来，服务端给的原因照摆（数据）；
     - 只摆网页版做好了的页能接住的结果；交给明言AI 的那一类等明言AI 做好再摆；
     - 框里什么都没打时列出全部页面（2026-11-05 对齐电脑版：空词不查库，只摆页面名册）。
     上下键选、回车去、Esc 关。 -->
<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import LineIcon from '../components/LineIcon.vue'
import { api } from '../api'
import { zh } from '../locale/zh-CN'
import { isBuilt } from '../pages/registry'
import { openTarget } from '../router'
import type { SearchHit, SearchResult } from '../types'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'pick', hit: SearchHit): void }>()

const DEBOUNCE_MS = 200

const text = ref('')
const done = ref('')            // 查完了的那几个字
const hits = ref<SearchHit[]>([])
const problems = ref<string[]>([])
const selected = ref(0)
const input = ref<HTMLInputElement | null>(null)
let timer: number | undefined
let inflight: AbortController | null = null

const visible = computed(() => hits.value.filter((h) => h.page && !h.ask && isBuilt(openTarget(h.page)[0])))
const groups = computed(() => {
  const out: { name: string; items: { hit: SearchHit; index: number }[] }[] = []
  visible.value.forEach((hit, index) => {
    let g = out.find((x) => x.name === hit.group)
    if (!g) {
      g = { name: hit.group, items: [] }
      out.push(g)
    }
    g.items.push({ hit, index })
  })
  return out
})
const pending = computed(() => text.value.trim() !== '' && text.value.trim() !== done.value)
const nothing = computed(() => !pending.value && done.value !== '' && visible.value.length === 0)

async function run(q: string) {
  inflight?.abort()
  const ctrl = new AbortController()
  inflight = ctrl
  try {
    const got = await api<SearchResult>(`search?q=${encodeURIComponent(q)}`, { signal: ctrl.signal })
    if (ctrl.signal.aborted || q !== text.value.trim()) return
    hits.value = got.hits
    problems.value = got.problems
    selected.value = 0
    done.value = q
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') return
    if (q !== text.value.trim()) return
    hits.value = []
    problems.value = [err instanceof Error ? err.message : zh.result.unreachable]
    done.value = q
  }
}

watch(text, (value) => {
  if (timer !== undefined) window.clearTimeout(timer)
  const q = value.trim()
  if (!q) {
    // 空词：当场列全部页面（服务端不查库，同电脑版）
    hits.value = []
    problems.value = []
    done.value = ''
    void run('')
    return
  }
  timer = window.setTimeout(() => { void run(q) }, DEBOUNCE_MS)
})

watch(() => props.open, async (open) => {
  if (!open) return
  if (text.value === '') void run('')
  else text.value = ''
  await nextTick()
  input.value?.focus()
})

function onKey(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    emit('close')
  } else if (event.key === 'ArrowDown') {
    event.preventDefault()
    selected.value = Math.min(selected.value + 1, Math.max(visible.value.length - 1, 0))
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    selected.value = Math.max(selected.value - 1, 0)
  } else if (event.key === 'Enter') {
    const hit = visible.value[selected.value]
    if (hit && !pending.value) emit('pick', hit)
  }
}
</script>

<template>
  <div v-if="open" class="veil" @mousedown.self="emit('close')">
    <div class="box" role="dialog" :aria-label="zh.name.search" @keydown="onKey">
      <div class="bar">
        <LineIcon name="search" :size="16" />
        <input ref="input" v-model="text" class="field" :placeholder="zh.ph.search" :aria-label="zh.name.search" />
        <button class="close" type="button" :aria-label="zh.name.close" :title="zh.name.close" @click="emit('close')">
          <LineIcon name="close" :size="14" />
        </button>
      </div>
      <div class="list">
        <div v-if="pending" class="state">{{ zh.result.searching }}</div>
        <div v-else-if="nothing" class="state">{{ zh.result.notFound(done) }}</div>
        <section v-for="g in groups" :key="g.name">
          <div class="group">{{ g.name }}</div>
          <button
            v-for="row in g.items"
            :key="row.index"
            type="button"
            class="hit"
            :class="{ on: row.index === selected }"
            @mouseenter="selected = row.index"
            @click="emit('pick', row.hit)"
          >
            <span class="title">{{ row.hit.title }}</span>
            <span v-if="row.hit.subtitle" class="sub">{{ row.hit.subtitle }}</span>
          </button>
        </section>
        <div v-for="p in problems" :key="p" class="problem">{{ p }}</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.veil {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding-top: 12vh;
}

.box {
  width: min(640px, 90vw);
  background: var(--menu-bg);
  color: var(--menu-text);
  border: 1px solid var(--border-main);
  border-radius: var(--radius-prompt);
  overflow: hidden;
}

.bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-subtle);
  color: var(--text-hint);
}

.field {
  flex: 1;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--text-primary);
  font: inherit;
  font-size: 1.0625rem;
}

.close {
  border: 0;
  background: transparent;
  color: var(--text-hint);
  cursor: pointer;
  display: grid;
  place-items: center;
  padding: 4px;
  border-radius: var(--radius-chip);
}

.close:hover {
  background: var(--bg-hover);
}

.list {
  max-height: 60vh;
  overflow-y: auto;
  padding: 6px 0;
}

.state,
.problem {
  padding: 10px 16px;
  color: var(--text-hint);
}

.group {
  padding: 8px 16px 4px;
  font-size: 0.8125rem;
  color: var(--text-hint);
}

.hit {
  display: flex;
  align-items: baseline;
  gap: 12px;
  width: 100%;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  padding: 8px 16px;
  cursor: pointer;
}

.hit.on {
  background: var(--menu-sel);
}

.title {
  color: var(--text-primary);
}

.sub {
  color: var(--text-hint);
  font-size: 0.875rem;
}
</style>
