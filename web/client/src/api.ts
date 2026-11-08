// 和网页版服务端说话的唯一出口（2026-10-26 网页版第 0 期）。
// - 路径一律相对（api/…）：前端挂在 /brain/ 下，nginx 按 cookie brain_company 把请求送到那家厂的进程（2026-11-08 只有一个网址）；
// - 改数据的请求带 X-Requested-With（挡跨站表单）与 X-CSRF-Token（会话里那一份，登录后由 session 设进来）；
// - 出错时把服务端回的中文原因（detail）原样交出去；服务端没给（或给的不是一句话）才用 locale 里那句；
// - 401 交给 session（会话没了就回登录页），由调用方决定要不要接着处理。
import { zh } from './locale/zh-CN'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

let csrfToken = ''
let onUnauthorized: (() => void) | null = null

export function setCsrf(token: string): void {
  csrfToken = token || ''
}

/** 会话里那一份校验（自己发请求的地方要带上它：上传文件用的 XMLHttpRequest） */
export function csrf(): string {
  return csrfToken
}

export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn
}

export interface ApiOptions {
  method?: string
  body?: unknown
  signal?: AbortSignal
  /** 401 时不去通知 session（登录接口自己处理「账号或密码不对」） */
  quiet401?: boolean
}

export async function api<T>(path: string, opts: ApiOptions = {}): Promise<T> {
  const method = (opts.method || 'GET').toUpperCase()
  const headers: Record<string, string> = { Accept: 'application/json' }
  // 交一个文件（换头像）时请求体就是它本身；别的一律 JSON
  const raw = typeof Blob !== 'undefined' && opts.body instanceof Blob
  if (opts.body !== undefined) headers['Content-Type'] = raw ? ((opts.body as Blob).type || 'application/octet-stream') : 'application/json'
  if (method !== 'GET' && method !== 'HEAD') {
    headers['X-Requested-With'] = 'brain-web'
    if (csrfToken) headers['X-CSRF-Token'] = csrfToken
  }
  let resp: Response
  try {
    resp = await fetch('api/' + path.replace(/^\/+/, ''), {
      method,
      headers,
      body: opts.body === undefined ? undefined : raw ? (opts.body as Blob) : JSON.stringify(opts.body),
      credentials: 'same-origin',
      signal: opts.signal,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(0, zh.result.unreachable)
  }
  const text = await resp.text()
  let data: unknown = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = null
  }
  if (!resp.ok) {
    const detail = data && typeof (data as { detail?: unknown }).detail === 'string'
      ? (data as { detail: string }).detail
      : zh.result.serverError(resp.status)
    if (resp.status === 401 && !opts.quiet401 && onUnauthorized) onUnauthorized()
    throw new ApiError(resp.status, detail)
  }
  return data as T
}

export function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.message
  return zh.result.unreachable
}
