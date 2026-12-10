// 文件框里那几行的多选（2026-11-28 用户：「所有文件列表都需要可以多选」），照资源管理器（电脑版 CheckDropBox 同一套）：
// - 单击一行只选中这一行（不再弹框的菜单）；Ctrl（Mac 上 Command）点加减一行；Shift 点从上一次点的那一行选到这一行（Ctrl+Shift 加一段）；
//   点框的标题或空白处清掉选中、照旧弹框的菜单（那一下由页面调 `clear` 再弹）；
// - 框有焦点时 Ctrl+A 全选、Delete / Backspace 拿掉选中的、Esc 清掉选中（`onKey`）；
// - 右键点在没选中的那一行上先只选它（`ensure`），菜单打在选中的那几行上（`picks`）；
// - 按住选中的一行拖 = 拖选中的全部，按住没选中的一行拖只拖那一行（`dragKeys`）；
// - 几个框各管各的选中（同电脑版每个框一个清单），框里没有了的那几份从选中里去掉（`lists` 一变就修剪）；不跨刷新记着。
// 键是每一行在框里的标识（来源 `lib-<编号>` / `staged-<号>`、文件编号……），框的键由页面定（核对页是框的 uid）。
import { reactive, watch } from 'vue'

/** 框的键 → 这个框此刻那几行的键（照框里的先后） */
export type FileLists = Record<string, string[]>

export function useFileSelection(lists: () => FileLists) {
  const picked = reactive<Record<string, string[]>>({})
  const anchors: Record<string, string> = {}

  function keysOf(box: string): string[] {
    return lists()[box] ?? []
  }

  function put(box: string, keys: string[]) {
    if (keys.length) picked[box] = keys
    else delete picked[box]
  }

  function isPicked(box: string, key: string): boolean {
    return (picked[box] ?? []).includes(key)
  }

  /** 框里此刻选中的那几行（照框里的先后） */
  function picks(box: string): string[] {
    const now = picked[box] ?? []
    return keysOf(box).filter((k) => now.includes(k))
  }

  function count(box: string): number {
    return picks(box).length
  }

  function click(box: string, key: string, ev?: MouseEvent) {
    const all = keysOf(box)
    if (!all.includes(key)) return
    const now = picked[box] ?? []
    const anchor = anchors[box]
    const adding = !!ev && (ev.ctrlKey || ev.metaKey)
    if (ev?.shiftKey && anchor !== undefined && all.includes(anchor)) {
      const a = all.indexOf(anchor)
      const b = all.indexOf(key)
      const range = all.slice(Math.min(a, b), Math.max(a, b) + 1)
      put(box, adding ? all.filter((k) => now.includes(k) || range.includes(k)) : range)
      return
    }
    anchors[box] = key
    if (adding) {
      put(box, now.includes(key) ? now.filter((k) => k !== key) : all.filter((k) => now.includes(k) || k === key))
      return
    }
    put(box, [key])
  }

  /** 右键点在没选中的那一行上：先只选它 */
  function ensure(box: string, key: string) {
    if (isPicked(box, key)) return
    put(box, [key])
    anchors[box] = key
  }

  function clear(box: string) {
    delete picked[box]
  }

  function selectAll(box: string) {
    put(box, [...keysOf(box)])
  }

  /** 按住这一行拖起来拖的是哪几行：它选中着 = 选中的全部，没选中 = 只它一行 */
  function dragKeys(box: string, key: string): string[] {
    return isPicked(box, key) ? picks(box) : [key]
  }

  /** 框（那张清单）上的按键：Ctrl+A 全选、Delete / Backspace 拿掉选中的（`remove` 一次交全部）、Esc 清掉选中。
   *  焦点在输入框里不管。Esc 真清掉了东西才不往外传（外面是对话框时第一下先清选中、第二下才关窗，同资源管理器） */
  function onKey(ev: KeyboardEvent, box: string, remove: (keys: string[]) => void) {
    const t = ev.target as HTMLElement | null
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.shiftKey && ev.key.toLowerCase() === 'a') {
      ev.preventDefault()
      selectAll(box)
      return
    }
    if (ev.key === 'Delete' || ev.key === 'Backspace') {
      const keys = picks(box)
      if (!keys.length) return
      ev.preventDefault()
      remove(keys)
      return
    }
    if (ev.key === 'Escape' && (picked[box] ?? []).length) {
      ev.stopPropagation()
      clear(box)
    }
  }

  // 框里没有了的那几份（拿掉、挪走、服务端回来不认了、框去掉了）从选中里去掉
  watch(lists, (now) => {
    for (const box of Object.keys(picked)) {
      const all = now[box]
      if (!all) {
        delete picked[box]
        delete anchors[box]
        continue
      }
      const keep = picked[box].filter((k) => all.includes(k))
      if (keep.length !== picked[box].length) put(box, keep)
      if (anchors[box] !== undefined && !all.includes(anchors[box])) delete anchors[box]
    }
  }, { deep: true })

  return { isPicked, picks, count, click, ensure, clear, selectAll, dragKeys, onKey }
}
