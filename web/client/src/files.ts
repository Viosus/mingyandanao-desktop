// 取一份库里的文件（2026-10-26 网页版第 1 期）：预览与下载都走 api/files/<编号>/content。
// 先把整份取回来再交出去（预览用对象网址、下载用 <a download>）：取不到时服务端回的是一句中文原因（没上云、看不到、云端没取回来），
// 照原样交给调用方说，不让浏览器把那句话当成一个文件存下来。
import { ApiError } from './api'
import { zh } from './locale/zh-CN'

async function detailOf(resp: Response): Promise<string> {
  try {
    const data = await resp.json()
    if (data && typeof data.detail === 'string') return data.detail
  } catch {
    // 不是 JSON：用通用那句
  }
  return zh.result.serverError(resp.status)
}

export async function fetchFile(id: number, inline: boolean): Promise<Blob> {
  let resp: Response
  try {
    resp = await fetch(`api/files/${id}/content${inline ? '?inline=1' : ''}`, { credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, zh.result.unreachable)
  }
  if (!resp.ok) throw new ApiError(resp.status, await detailOf(resp))
  return await resp.blob()
}

/** 按来源取一份（第 3 期，核对页跳原件）：`lib-<编号>` 是库里那一份，`staged-<号>` 是这个人交上来还在暂存的那一份 */
export async function fetchSource(src: string, inline: boolean): Promise<Blob> {
  let resp: Response
  try {
    resp = await fetch(`api/preview/src/${encodeURIComponent(src)}/content${inline ? '?inline=1' : ''}`,
      { credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, zh.result.unreachable)
  }
  if (!resp.ok) throw new ApiError(resp.status, await detailOf(resp))
  return await resp.blob()
}

export async function downloadSource(src: string, name: string): Promise<void> {
  const blob = await fetchSource(src, false)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name || src
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

export async function downloadFile(id: number, name: string): Promise<void> {
  const blob = await fetchFile(id, false)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name || String(id)
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
