// 把浏览器里的文件交给服务端（2026-10-26 网页版第 2 期）：先交进这个人的暂存目录拿一个号，真干活的接口再收号
// （web/server/staging.py）。用 XMLHttpRequest 不用 fetch：只有它报得出「上传了多少字节」，底栏那枚环要它。
// - 几份一起交时按先后一份一份交，底栏摆整批的进度（同电脑版 importer.import_paths 的整批进度：只往前走）；
// - 出错时把服务端回的中文原因原样交出去（ApiError），一份没交成就整批停下；交成了的那几份留给调用方去拿掉；
//   不想整批停下的用 `uploadEach`（2026-11-09）：一份没交成照交后面的，交成的、没交成的（带原因）都交回去；
// - 选文件的窗：浏览器不许程序替人打开它，只能在人点了那一下里调 `pickFiles`。
import { ApiError, csrf, errorText } from './api'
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

/** 一份一份交、一份没交成不拦后面的（2026-11-09 武清 checkui-3）：原先几份一起交，文件夹里一份 309 MB 的 .3dm 超过上传上限，
 *  整批都没进框，提示还不说是哪一份。交成的带着它在 `files` 里是第几份（文件夹那两条要按它对上相对路径），没交成的带着原因
 *  （服务器回的原话；连不上照 `errorText`）。`maxBytes` 给了就先不交超过它的那几份——服务器反正不收、省得白传几百 MB，
 *  原因交 `tooLarge`（服务端 meta 给的那一句，这里不拼中文）。底栏照整批报进度，一整批一枚环。 */
export async function uploadEach(files: File[], opts: { pasted?: boolean; maxBytes?: number; tooLarge?: string } = {}):
  Promise<{ staged: { index: number; staged: Staged }[]; failed: { index: number; file: File; why: string }[] }> {
  const staged: { index: number; staged: Staged }[] = []
  const failed: { index: number; file: File; why: string }[] = []
  const send: number[] = []
  files.forEach((f, index) => {
    if (opts.maxBytes && opts.tooLarge && f.size > opts.maxBytes) failed.push({ index, file: f, why: opts.tooLarge })
    else send.push(index)
  })
  if (!send.length) return { staged, failed }
  const total = send.reduce((n, k) => n + files[k].size, 0)
  const id = startTransfer()
  const verb = session.shell?.progress.verb_upload || ''
  let before = 0
  let shown = 0
  try {
    for (const index of send) {
      const f = files[index]
      const report = (sent: number) => {
        shown = Math.max(shown, Math.min(total, before + sent))
        reportTransfer(id, shown, total, f.name, verb)
      }
      report(0)
      try {
        staged.push({ index, staged: await sendOne(f, f.name, Boolean(opts.pasted), report) })
      } catch (err) {
        failed.push({ index, file: f, why: errorText(err) })
      }
      before += f.size
      report(f.size)
    }
  } finally {
    endTransfer(id)
  }
  failed.sort((a, b) => a.index - b.index)
  return { staged, failed }
}

/** 文件名对不对得上服务端扫文件夹时跳过的那几个模式（`scanner.skip_patterns` 交出来的那一份，同 Python 的 fnmatch：
 *  `*` 任意几个字、`?` 一个字、`[…]` 其中一个（`[!…]` 不是其中的），不分大小写）。只拿来先不传——收不收照旧由服务端定 */
export function skippedByName(name: string, patterns: readonly string[] = []): boolean {
  const lower = name.toLowerCase()
  return patterns.some((p) => globRegExp(p.toLowerCase())?.test(lower) ?? false)
}

/** fnmatch 的模式 → 正则；写不成正则的（「[z-a]」这种倒着的范围）回 null，那一条就不先挑，交给服务端 */
function globRegExp(pattern: string): RegExp | null {
  let out = ''
  for (let i = 0; i < pattern.length; i++) {
    const ch = pattern[i]
    if (ch === '*') out += '[\\s\\S]*'
    else if (ch === '?') out += '[\\s\\S]'
    else if (ch === '[') {
      let j = i + 1
      if (pattern[j] === '!') j++
      if (pattern[j] === ']') j++
      while (j < pattern.length && pattern[j] !== ']') j++
      if (j >= pattern.length) {
        out += '\\['                                   // 没有收尾的「]」：当一个字（同 fnmatch）
        continue
      }
      const raw = pattern.slice(i + 1, j)
      const neg = raw.startsWith('!')
      const body = (neg ? raw.slice(1) : raw).replace(/[\\\]\[^]/g, '\\$&')
      out += `[${neg ? '^' : ''}${body}]`
      i = j
    } else out += ch.replace(/[.+^${}()|\\/\]]/g, '\\$&')
  }
  try {
    return new RegExp(`^${out}$`)
  } catch {
    return null
  }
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

/** 拖进来的一个文件夹：文件夹名、里面的每一份（`rel` = 相对这个文件夹的路径，不带文件夹名，同核对页「整个文件夹都放进来…」
 *  交给 `check/folder` / `format/folder` 的那一格） */
export interface DroppedFolder {
  name: string
  files: { file: File; rel: string }[]
}

/** 拖进来的东西摊开（2026-11-05 网页版对齐电脑版 `check_drop_box.add_paths` → `from_files.expand_paths`「文件夹会摊平成里面的单据」）：
 *  `files` 是直接拖进来的那几份文件，`folders` 是拖进来的文件夹（每个里面的文件一层层读出来）。
 *  **条目在拖放那一刻同步取下**（`DataTransfer` 过了这一下就空了），读文件夹里有什么是异步的；浏览器不认 `webkitGetAsEntry` 时
 *  退回 `data.files`（文件夹认不出，同 `filesIn`）。哪几份算单据由服务端照电脑版那一套口径挑（`scanner.scan_uploaded`），这里不挑。 */
export async function filesInDeep(data: DataTransfer | null): Promise<{ files: File[]; folders: DroppedFolder[] }> {
  if (!data) return { files: [], folders: [] }
  const items = Array.from(data.items || []).filter((it) => it.kind === 'file')
  const entries = items.map((it) => (typeof it.webkitGetAsEntry === 'function' ? it.webkitGetAsEntry() : null))
  const loose = Array.from(data.files || [])
  if (!entries.length || entries.some((e) => e === null)) return { files: loose, folders: [] }
  const files: File[] = []
  const folders: DroppedFolder[] = []
  for (const entry of entries as FileSystemEntry[]) {
    if (entry.isFile) {
      const f = await fileOf(entry as FileSystemFileEntry)
      if (f) files.push(f)
    } else if (entry.isDirectory) {
      const got: { file: File; rel: string }[] = []
      await walk(entry as FileSystemDirectoryEntry, '', got)
      folders.push({ name: entry.name, files: got })
    }
  }
  return { files, folders }
}

function fileOf(entry: FileSystemFileEntry): Promise<File | null> {
  return new Promise((resolve) => entry.file((f) => resolve(f), () => resolve(null)))
}

function readBatch(reader: FileSystemDirectoryReader): Promise<FileSystemEntry[]> {
  return new Promise((resolve) => reader.readEntries((batch) => resolve(batch), () => resolve([])))
}

/** 一层层读：`readEntries` 一次只交一批（Chrome 一批最多 100 个），读到空的那一批为止 */
async function walk(dir: FileSystemDirectoryEntry, prefix: string, out: { file: File; rel: string }[]): Promise<void> {
  const reader = dir.createReader()
  for (;;) {
    const batch = await readBatch(reader)
    if (!batch.length) break
    for (const entry of batch) {
      const rel = prefix ? `${prefix}/${entry.name}` : entry.name
      if (entry.isFile) {
        const f = await fileOf(entry as FileSystemFileEntry)
        if (f) out.push({ file: f, rel })
      } else if (entry.isDirectory) {
        await walk(entry as FileSystemDirectoryEntry, rel, out)
      }
    }
  }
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
