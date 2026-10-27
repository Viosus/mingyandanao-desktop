// 底栏那枚环（2026-10-26 网页版第 2 期），照电脑版 ui/widgets/footer_bar.set_progress：
// 一件在传 / 在跑的活报 (已做字节, 总字节, 文件名, 动词)；底栏摆最近报过的那一件。几件一起时先完的那件不把环灭掉，
// 都完了才藏（电脑版 `_clear_progress_if_idle`）。总量 < 0 = 不知道总量（像转圈一样转、不写百分比），总量 = 0 = 没东西可摆。
// 那一句怎么写由服务端交「样子」（/api/shell 的 progress，电脑版 bll/widgets/progress_text 同一份）。
import { computed, reactive } from 'vue'
import { session } from '../session'

interface Transfer {
  done: number
  total: number
  label: string
  verb: string
  at: number
}

const active = reactive(new Map<string, Transfer>())
let seq = 0

export function startTransfer(): string {
  seq += 1
  return `t${seq}`
}

export function reportTransfer(id: string, done: number, total: number, label = '', verb = ''): void {
  active.set(id, { done, total, label, verb, at: Date.now() + seq / 1e6 })
}

export function endTransfer(id: string): void {
  active.delete(id)
}

function shorten(name: string, max: number): string {
  if (name.length <= max) return name
  const head = Math.floor(max / 2)
  const tail = max - head - 1
  return name.slice(0, head) + '\u2026' + name.slice(name.length - tail)
}

function fill(tpl: string, data: Record<string, string | number>): string {
  return tpl.replace(/\{(\w+)\}/g, (_m, key) => String(data[key] ?? ''))
}

function mb(n: number): string {
  return (Math.max(0, n) / (1024 * 1024)).toFixed(1)
}

/** 底栏现在该摆的那一件：{line, tip, fraction, indeterminate}；没有在传的就是 null */
export const currentTransfer = computed(() => {
  const tpl = session.shell?.progress
  if (!tpl || active.size === 0) return null
  let latest: Transfer | null = null
  for (const t of active.values()) if (!latest || t.at > latest.at) latest = t
  if (!latest || latest.total === 0) return null
  const name = shorten(latest.label || '', tpl.label_max)
  if (latest.total < 0) {
    const verb = latest.verb || tpl.verb_work
    return {
      line: fill(name ? tpl.line_unknown : tpl.line_unknown_no_name, { verb, name }),
      tip: fill(tpl.tip_unknown, { verb: latest.verb || tpl.verb_upload, name: latest.label || '' }).trimEnd(),
      fraction: 0,
      indeterminate: true,
    }
  }
  const verb = latest.verb || tpl.verb_upload
  const done = Math.max(0, Math.min(latest.done, latest.total))
  const pct = Math.round((done / latest.total) * 100)
  return {
    line: fill(name ? tpl.line : tpl.line_no_name, { verb, name, pct }),
    tip: fill(tpl.tip, { verb, name: latest.label || '', done_mb: mb(done), total_mb: mb(latest.total) }),
    fraction: done / latest.total,
    indeterminate: false,
  }
})
