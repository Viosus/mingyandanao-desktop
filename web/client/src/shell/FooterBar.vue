<!-- 底部细状态条（2026-10-26 网页版第 0 期），照电脑版 ui/widgets/footer_bar.py：
     左边只在出事时写一句（连不上公司库：「公司数据库未连接：第一句」，全文在悬停里，点它去设置页「账号与权限」）；
     中间是库里的统计（按这个人的限制数）；右边是北京时间（不跟浏览器所在时区走，同 bll/clock.py）。闲着的时候一个多余的字都不写。
     统计左边：有活在传 / 在跑时一枚环 + 一句「正在上传 料单.xls　35%」（全名与字节数在悬停里，数据；shell/progress.ts）。 -->
<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import RingProgress from '../components/RingProgress.vue'
import { footerNotice } from './notice'
import { currentTransfer } from './progress'
import type { Footer } from '../types'

const props = defineProps<{ tick: number }>()
const emit = defineEmits<{ (e: 'alarm'): void }>()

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

.transfer {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}
</style>
