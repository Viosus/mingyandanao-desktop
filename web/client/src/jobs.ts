// 跟一件后台任务（2026-10-26 网页版第 1 期）：订阅 api/jobs/<id>/events（SSE），把进度、结果、出错交给调用方。
// EventSource 断线会自己重连并带上 Last-Event-ID，服务端按序号接着推（web/server/jobs.py），不丢不重。
// 结束（done / error / stopped）就关掉连接；调用方随时可以叫停（POST stop）。
import { api } from './api'

export interface JobHandlers<T> {
  progress?: (data: Record<string, unknown>) => void
  event?: (kind: string, data: Record<string, unknown>) => void
  done?: (result: T) => void
  error?: (message: string, state: 'error' | 'stopped') => void
}

export interface JobHandle {
  id: string
  stop: () => Promise<void>
  close: () => void
}

const TERMINAL = ['done', 'error', 'stopped'] as const

export function followJob<T>(id: string, handlers: JobHandlers<T>): JobHandle {
  const source = new EventSource(`api/jobs/${encodeURIComponent(id)}/events`)
  let closed = false
  const close = () => {
    if (!closed) {
      closed = true
      source.close()
    }
  }
  const parse = (ev: MessageEvent) => {
    try {
      return JSON.parse(ev.data || '{}') as Record<string, unknown>
    } catch {
      return {}
    }
  }
  source.addEventListener('progress', (ev) => handlers.progress?.(parse(ev as MessageEvent)))
  // chat：明言AI 一轮里的事件（分片、工具条、确认卡、跳页……，web/server/chat.py），不撞任务器自己的 done / error
  for (const kind of ['queued', 'started', 'stopping', 'waiting', 'notice', 'chat']) {
    source.addEventListener(kind, (ev) => handlers.event?.(kind, parse(ev as MessageEvent)))
  }
  for (const kind of TERMINAL) {
    source.addEventListener(kind, (ev) => {
      const data = parse(ev as MessageEvent)
      close()
      if (kind === 'done') handlers.done?.(data.result as T)
      else handlers.error?.(String(data.error || ''), kind)
    })
  }
  return {
    id,
    close,
    stop: async () => {
      await api(`jobs/${encodeURIComponent(id)}/stop`, { method: 'POST' })
    },
  }
}
