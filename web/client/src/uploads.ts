// 把浏览器里的文件交给服务端（2026-10-26 网页版第 2 期）：先交进这个人的暂存目录拿一个号，真干活的接口再收号
// （web/server/staging.py）。用 XMLHttpRequest 不用 fetch：只有它报得出「上传了多少字节」，底栏那枚环要它。
// - 几份一起交时按先后一份一份交，底栏摆整批的进度（同电脑版 importer.import_paths 的整批进度：只往前走）；
// - 出错时把服务端回的中文原因原样交出去（ApiError），一份没交成就整批停下；交成了的那几份留给调用方去拿掉；
// - 选文件的窗：浏览器不许程序替人打开它，只能在人点了那一下里调 `pickFiles`。
import { ApiError, csrf } from './api'
import { endTransfer, reportTransfer, startTransfer } from './shell/progress'
import { session } from './session'
import { zh } from './locale/zh-CN'

export interface Staged {
  token: string
  name: string
  size: number
}

function sendOne(file: Blob, name: string, pasted: boolean, onBytes: (sent: number) => void): Promise<Staged> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    const q = `name=${encodeURIComponent(name)}${pasted ? '&pasted=1' : ''}`
    xhr.open('POST', `api/uploads?${q}`)
    xhr.setRequestHeader('X-Requested-With', 'brain-web')
    const token = csrf()
    if (token) xhr.setRequestHeader('X-CSRF-Token', token)
    xhr.setRequestHeader('Content-Type', file.type || 'application/octet-stream')
    xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) onBytes(ev.loaded) }
    xhr.onerror = () => reject(new ApiError(0, zh.result.unreachable))
    xhr.onload = () => {
      let data: unknown = null
      try {
        data = xhr.responseText ? JSON.parse(xhr.responseText) : null
      } catch {
        data = null
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data as Staged)
        return
      }
      const detail = data && typeof (data as { detail?: unknown }).detail === 'string'
        ? (data as { detail: string }).detail
        : zh.result.serverError(xhr.status)
      reject(new ApiError(xhr.status, detail))
    }
    xhr.send(file)
  })
}

/** 交几份文件；底栏照整批报进度。`pasted` 的那几份由服务端照电脑版起名（粘贴的图片_<北京时间>.png） */
export async function uploadFiles(files: File[], opts: { pasted?: boolean } = {}): Promise<Staged[]> {
  const total = files.reduce((n, f) => n + f.size, 0)
  const id = startTransfer()
  const verb = session.shell?.progress.verb_upload || ''
  const out: Staged[] = []
  let before = 0
  let shown = 0
  try {
    for (const f of files) {
      const report = (sent: number) => {
        shown = Math.max(shown, Math.min(total, before + sent))
        reportTransfer(id, shown, total, f.name, verb)
      }
      report(0)
      out.push(await sendOne(f, f.name, Boolean(opts.pasted), report))
      before += f.size
      report(f.size)
    }
  } finally {
    endTransfer(id)
  }
  return out
}

/** 暂存了但不用了（框里拿掉 / 人取消了）：删掉服务器上那一份。删不成不碍事（过一阵子会被扫掉） */
export async function dropStaged(staged: Staged[]): Promise<void> {
  for (const s of staged) {
    try {
      await fetch(`api/uploads/${encodeURIComponent(s.token)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: { 'X-Requested-With': 'brain-web', 'X-CSRF-Token': csrf() },
      })
    } catch {
      // 删不成就算了：没人用的过 uploads.keep_hours 小时会被扫掉
    }
  }
}

/** 让人从电脑上选文件（只能在人点了那一下里调）。没选就是空的 */
export function pickFiles(opts: { multiple?: boolean; accept?: string } = {}): Promise<File[]> {
  return new Promise((resolve) => {
    const input = document.createElement('input')
    input.type = 'file'
    input.multiple = opts.multiple !== false
    if (opts.accept) input.accept = opts.accept
    input.style.display = 'none'
    let settled = false
    const finish = (files: File[]) => {
      if (settled) return
      settled = true
      input.remove()
      resolve(files)
    }
    input.addEventListener('change', () => finish(Array.from(input.files || [])))
    input.addEventListener('cancel', () => finish([]))
    document.body.appendChild(input)
    input.click()
  })
}

/** 拖进来 / 粘贴进来的东西里有哪些文件。粘贴时（`paste`）照电脑版 ui/widgets/paste_files.image_in：
 *  从 Excel / Word 复制的表格与文字附着一张图，算字不算图（一份文件都不交）；剪贴板上只有一张截图时，
 *  交的时候按「粘贴的图片」起名（`pastedImage`） */
export function filesIn(data: DataTransfer | null, opts: { paste?: boolean } = {}): { files: File[]; pastedImage: boolean } {
  if (!data) return { files: [], pastedImage: false }
  const files = Array.from(data.files || [])
  if (!files.length || !opts.paste) return { files, pastedImage: false }
  const allImages = files.every((f) => f.type.startsWith('image/'))
  const textual = data.types.includes('text/plain') || data.types.includes('text/html')
  if (allImages && textual) return { files: [], pastedImage: false }
  const pastedImage = files.length === 1 && allImages && (files[0].name === 'image.png' || files[0].name === '')
  return { files, pastedImage }
}
