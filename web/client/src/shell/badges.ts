// 侧栏角标与「待办变了」的信号（2026-10-26 网页版第 1 期），全应用一份。
// - 角标由服务端照电脑版 Sidebar.set_states / set_todo_count 算好（/api/badges）：阶段卡住的红、正在做的普通、待办到点的条数用主色；
// - 什么时候重问：登录后、换页、每分钟一次、待办页改了东西、到点提醒弹过之后（同电脑版：库里一有变动、待办一变就重算）；
// - todoPulse：待办在别处变了（到点提醒弹过 / 稍后再提醒），待办页与首页那一条看它重读。
import { reactive, ref } from 'vue'
import { api } from '../api'
import type { Badge } from '../types'

export const badges = reactive<{ items: Record<string, Badge> }>({ items: {} })
export const todoPulse = ref(0)

let inFlight: Promise<void> | null = null

export function refreshBadges(): Promise<void> {
  if (inFlight) return inFlight
  inFlight = (async () => {
    try {
      badges.items = (await api<{ items: Record<string, Badge> }>('badges')).items || {}
    } catch {
      // 角标问不出来就照旧摆上一回那份（算不出不等于没有，同电脑版不清角标）
    } finally {
      inFlight = null
    }
  })()
  return inFlight
}

export function setTodoBadge(n: number): void {
  const next = { ...badges.items }
  if (n > 0) next.todos = { text: String(n), tone: 'due' }
  else delete next.todos
  badges.items = next
}

export function todosChanged(): void {
  todoPulse.value += 1
  void refreshBadges()
}
