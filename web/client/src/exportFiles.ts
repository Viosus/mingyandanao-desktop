// 取一份导出产物（2026-10-26 网页版第 2 期）：走 api/exports/files/<编号>/content——上了云的由服务端交给资源页那个接口，
// 没上成云、本体就在服务器导出目录里的（网页版自己导出的）直接从磁盘交。取不到时服务端那一句中文原因照原样交给调用方说，
// 不让浏览器把那句话当成一个文件存下来（同 files.ts）。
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

export async function downloadExport(id: number, name: string): Promise<void> {
  let resp: Response
  try {
    resp = await fetch(`api/exports/files/${id}/content`, { credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, zh.result.unreachable)
  }
  if (!resp.ok) throw new ApiError(resp.status, await detailOf(resp))
  const blob = await resp.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name || String(id)
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
