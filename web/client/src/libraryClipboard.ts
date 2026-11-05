// 「库里的文件」放进剪贴板、从剪贴板里认出来（2026-11-05，照电脑版 2026-10-13 ui/widgets/library_mime + paste_files）：
// 资源页文件那一块 Ctrl+C / 右键「复制文件」，剪贴板里是那几份文件的 {id, name}（自定义格式 application/x-brain-files，
// 与资源页拖出去的同一个格式）+ 原来那段文字；粘进整理、核对、报价、明言AI、首页会话框、知识库、Excel 页是那几份文件，
// 粘进输入框还是那段文字。
//
// 只用 copy / paste 事件里的 clipboardData：Chrome / Edge 在那里认任意格式（存成它自己的「网页自定义格式」，同一个浏览器里
// 粘得回来），用不着读剪贴板的权限。菜单那一下没有键盘事件，借 `document.execCommand('copy')` 在人点的那一刻里触发一次 copy 事件。
export const LIBRARY_MIME = 'application/x-brain-files'

export interface LibraryFile {
  id: number
  name: string
}

let pending: { rows: LibraryFile[]; text: string } | null = null

/** 往一次 copy 事件里装这几份文件（键盘 Ctrl+C 那一条路：页面自己的 copy 监听里调） */
export function fillCopy(ev: ClipboardEvent, rows: LibraryFile[], text: string): boolean {
  const data = ev.clipboardData
  if (!data || !rows.length) return false
  data.setData('text/plain', text)
  data.setData(LIBRARY_MIME, JSON.stringify(rows.map((r) => ({ id: r.id, name: r.name }))))
  ev.preventDefault()
  return true
}

function onCopy(ev: ClipboardEvent) {
  if (pending) fillCopy(ev, pending.rows, pending.text)
}

/** 菜单「复制文件」那一条路：在人点的那一刻里复制。成了回 true */
export function copyLibraryFiles(rows: LibraryFile[], text = ''): boolean {
  if (!rows.length) return false
  pending = { rows, text: text || rows.map((r) => r.name).join('\n') }
  document.addEventListener('copy', onCopy)
  try {
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    document.removeEventListener('copy', onCopy)
    pending = null
  }
}

/** 拖进来 / 粘进来的那一份里有没有库里的文件（资源页拖出去、复制来的）；没有回空 */
export function libraryFilesIn(data: DataTransfer | null): LibraryFile[] {
  if (!data || !Array.from(data.types || []).includes(LIBRARY_MIME)) return []
  try {
    const rows = JSON.parse(data.getData(LIBRARY_MIME) || '[]')
    return Array.isArray(rows)
      ? rows.filter((r) => Number.isInteger(Number(r?.id)) && r?.id !== null && r?.id !== '')
        .map((r) => ({ id: Number(r.id), name: String(r.name || '') }))
      : []
  } catch {
    return []
  }
}
