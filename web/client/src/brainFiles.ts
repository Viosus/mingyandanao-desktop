// 会话记录页的三样「不是 JSON」的请求（2026-10-26 网页版第 1 期）：上传录音（请求体就是文件）、下载补充资料、
// 问一下录音为什么放不了。出错时把服务端那句中文原因原样交出去（同 api.ts / files.ts）。
import { ApiError } from './api'
import { zh } from './locale/zh-CN'
import { session } from './session'

async function detailOf(resp: Response): Promise<string> {
  try {
    const data = await resp.json()
    if (data && typeof data.detail === 'string') return data.detail
  } catch {
    // 不是 JSON：用通用那句
  }
  return zh.result.serverError(resp.status)
}

/** 整份交上去；成了回服务端那份 JSON（任务号与开始那一句）。 */
export async function uploadRecording<T>(file: File, kind: string): Promise<T> {
  let resp: Response
  try {
    resp = await fetch(`api/meetings/upload?kind=${encodeURIComponent(kind)}&name=${encodeURIComponent(file.name)}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/octet-stream',
        'X-Requested-With': 'brain-web',
        'X-CSRF-Token': session.me?.csrf || '',
      },
      body: file,
    })
  } catch {
    throw new ApiError(0, zh.result.unreachable)
  }
  if (!resp.ok) throw new ApiError(resp.status, await detailOf(resp))
  return (await resp.json()) as T
}

/** 文件开头 16 字节（base64），给服务端先嗅一下格式。 */
export async function headOf(file: File): Promise<string> {
  const buf = new Uint8Array(await file.slice(0, 16).arrayBuffer())
  let s = ''
  for (const b of buf) s += String.fromCharCode(b)
  return btoa(s)
}

/** 补充资料：取回来交给浏览器存（一律当附件，不在页面里直接开）。 */
export async function downloadAttachment(mid: number, aid: number, name: string): Promise<void> {
  let resp: Response
  try {
    resp = await fetch(`api/meetings/${mid}/attachments/${aid}/file`, { credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, zh.result.unreachable)
  }
  if (!resp.ok) throw new ApiError(resp.status, await detailOf(resp))
  const url = URL.createObjectURL(await resp.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name || String(aid)
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

/** 汇报 PPT（手机 v0.30）：没生成过服务端先生成（十几秒），取回来交给浏览器存。 */
export async function downloadPpt(mid: number, name?: string): Promise<void> {
  let resp: Response
  try {
    resp = await fetch(`api/meetings/${mid}/ppt`, { credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, zh.result.unreachable)
  }
  if (!resp.ok) throw new ApiError(resp.status, await detailOf(resp))
  const url = URL.createObjectURL(await resp.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name || zh.data.pptFile(mid)
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

/** 录音放不了的时候（<audio> 只会报错、不说为什么）：再问一次，把那句原因拿回来。 */
export async function audioProblem(mid: number): Promise<string> {
  try {
    const resp = await fetch(`api/meetings/${mid}/audio`, { credentials: 'same-origin', headers: { Range: 'bytes=0-0' } })
    return resp.ok ? '' : await detailOf(resp)
  } catch {
    return zh.result.unreachable
  }
}
