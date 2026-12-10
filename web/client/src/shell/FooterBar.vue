<!-- 底部细状态条（2026-10-26 网页版第 0 期），照电脑版 ui/widgets/footer_bar.py：
     左边只在出事时写一句（连不上公司库：「公司数据库未连接：第一句」，全文在悬停里，点它去设置页「账号与权限」）；
     中间是库里的统计（按这个人的限制数）；右边是北京时间（不跟浏览器所在时区走，同 bll/clock.py）。闲着的时候一个多余的字都不写。
     统计左边：有活在传 / 在跑时一枚环 + 一句「正在上传 料单.xls　35%」（全名与字节数在悬停里，数据；shell/progress.ts）。
     最右边（第 4 期）：明言AI 那颗开关（电脑版在标题栏上，网页版没有标题栏，摆在这儿）：开着右半边 AI 栏时按下的样子，名字就是「明言AI」。
     它左边（2026-12-07）：「公告」——电脑版在标题栏更新键左边，网页版摆在这儿；正文同一份（config/prompt_release_notes.md，
     服务端经 /api/shell 的 release_notes 交）。这个人有没看过的一节就挂红点、登录后弹一次；关窗记看过（POST release-notes/seen）。 -->
<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import LineIcon from '../components/LineIcon.vue'
import RingProgress from '../components/RingProgress.vue'
import { footerNotice } from './notice'
import { currentTransfer } from './progress'
import type { Footer, ReleaseNotes } from '../types'

const props = defineProps<{ tick: number; aiName?: string; aiOpen?: boolean; notes?: ReleaseNotes }>()
const emit = defineEmits<{ (e: 'alarm'): void; (e: 'toggle-ai'): void }>()

const notesOpen = ref(false)
const notesUnread = ref(false)
let notesPopped = false

function openNotes() {
  notesOpen.value = true
}

async function closeNotes() {
  notesOpen.value = false
  notesUnread.value = false
  try {
    await api('release-notes/seen', { method: 'POST' })
  } catch {
    // 记不下只是下次再挂红点
  }
}

// 外壳交来的公告：有没看过的一节就挂红点，登录后（首页摆好之后）弹一次，同电脑版 main._first_enter 那 1.5 秒
watch(() => props.notes, (notes) => {
  notesUnread.value = !!notes?.unseen
  if (notes?.unseen && !notesPopped) {
    notesPopped = true
    window.setTimeout(() => { if (notesUnread.value) notesOpen.value = true }, 1500)
  }
}, { immediate: true })

const stats = ref('')
const alarm = ref('')
const alarmFull = ref('')
const clock = ref('')
let clockTimer: number | undefined
let lastLoad = 0

function beijingNow(): string {
  const d = new Date(Date.now() + 8 * 3600 * 1000)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getUTCFullYear()}/${p(d.getUTCMonth() + 1)}/${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`
}

async function load(force = false) {
  const now = Date.now()
  if (!force && now - lastLoad < 30_000) return
  lastLoad = now
  try {
    const got = await api<Footer>('footer')
    stats.value = got.stats
    alarm.value = got.alarm
    alarmFull.value = got.alarm_full
  } catch {
    // 底栏读不出不拦别的：上一次的数照旧摆着
  }
}

onMounted(() => {
  clock.value = beijingNow()
  clockTimer = window.setInterval(() => { clock.value = beijingNow() }, 10_000)
  void load(true)
})

onBeforeUnmount(() => {
  if (clockTimer !== undefined) window.clearInterval(clockTimer)
})

watch(() => props.tick, () => { void load() })
</script>

<template>
  <footer class="footer">
    <button v-if="alarm" class="alarm" type="button" :title="alarmFull" @click="emit('alarm')">{{ alarm }}</button>
    <span v-else-if="footerNotice" class="notice" role="status" :title="footerNotice">{{ footerNotice }}</span>
    <span v-else class="spacer" />
    <span v-if="currentTransfer" class="transfer" :title="currentTransfer.tip">
      <RingProgress :fraction="currentTransfer.fraction" :indeterminate="currentTransfer.indeterminate" />
      <span class="transfer-text">{{ currentTransfer.line }}</span>
    </span>
    <span class="stats">{{ stats }}</span>
    <span class="clock">{{ clock }}</span>
    <button v-if="notes" type="button" class="notes" :aria-label="notes.button"
            @click="openNotes">
      {{ notes.button }}<span v-if="notesUnread" class="dot" />
    </button>
    <button v-if="aiName" type="button" class="ai" :class="{ on: aiOpen }" :aria-label="aiName" :title="aiName"
            :aria-pressed="!!aiOpen" @click="emit('toggle-ai')">
      <LineIcon name="chat" :size="16" />
    </button>
    <a-modal v-if="notes" :open="notesOpen" :title="notes.title" :footer="null" centered width="560px" @cancel="closeNotes">
      <div class="notes-body">
        <template v-for="(sec, i) in notes.sections" :key="i">
          <p class="notes-head">{{ sec.heading }}</p>
          <p v-for="(line, j) in sec.lines" :key="j" class="notes-line">{{ line }}</p>
        </template>
        <p v-if="!notes.sections.length" class="notes-line">{{ notes.empty }}</p>
      </div>
      <div class="notes-foot">
        <a-button type="primary" @click="closeNotes">{{ notes.close }}</a-button>
      </div>
    </a-modal>
  </footer>
</template>

<style scoped>
.footer {
  height: 32px;
  flex: none;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 16px;
  background: var(--bg-chrome);
  color: var(--text-secondary);
  font-size: 0.875rem;
}

.spacer {
  flex: 1;
}

.notice {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.alarm {
  flex: 1;
  text-align: left;
  border: 0;
  background: var(--brand-alarmRed);
  color: var(--text-onDanger);
  padding: 2px 10px;
  border-radius: var(--radius-chip);
  font: inherit;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.stats,
.clock {
  white-space: nowrap;
}

.ai {
  display: grid;
  place-items: center;
  width: 28px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: var(--radius-button);
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}

.ai:hover,
.ai.on {
  color: var(--accent-primary);
  background: var(--accent-soft);
}

.transfer {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}

.notes {
  position: relative;
  border: 0;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  padding: 2px 12px 2px 8px;
  border-radius: var(--radius-button);
  cursor: pointer;
  white-space: nowrap;
}

.notes:hover {
  background: var(--bg-captionHover);
}

.dot {
  position: absolute;
  top: 2px;
  right: 3px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--state-error);
}

.notes-body {
  max-height: 60vh;
  overflow: auto;
}

.notes-head {
  margin: 10px 0 4px;
  font-weight: 600;
}

.notes-line {
  margin: 2px 0;
}

.notes-foot {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
</style>
