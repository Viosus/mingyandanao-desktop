// 复制到剪贴板（2026-10-26 网页版第 1 期），照电脑版 table_menu.copy_text：复制完说一句「已复制X：前 40 个字…」。
// 「复制全部信息」（卡片，copy_values 那几格）与「复制整行」（表格，可见的那几格）两种叫法照电脑版。
import { zh } from '../locale/zh-CN'
import type { MenuEntry } from '../types'

export async function copyText(text: string, what: string): Promise<string> {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    // 不是安全上下文（只有 http）时剪贴板接口用不了：退回老办法
    const area = document.createElement('textarea')
    area.value = text
    document.body.appendChild(area)
    area.select()
    document.execCommand('copy')
    area.remove()
  }
  return zh.result.copied(what, text.length <= 40 ? text : `${text.slice(0, 40)}…`)
}

/** (菜单上那一项的名字, 结果那句里的「X」)：卡片说「全部信息」，表格说「整行」；几张 / 几行带数 */
export function copyLabels(n: number, cards: boolean): [string, string] {
  if (cards) return [n > 1 ? zh.data.copyAllN(n) : zh.name.copyAll, n > 1 ? zh.data.copyCardsWhat(n) : zh.data.copyAllWhat]
  return [n > 1 ? zh.data.copyRowN(n) : zh.name.copyRow, n > 1 ? zh.data.copyRowsWhat(n) : zh.data.copyRowWhat]
}

/** 右键那一下指针下面那一格的字（表格是那一个格子，卡片是那一行：项目名 / 客户 / 订单号……），同电脑版 table_menu 的
 *  「复制这一格」（卡片上复制的是指针下面那一项）。没有就是空串 */
export function cellTextAt(ev: MouseEvent | null): string {
  const el = ev?.target as HTMLElement | null
  const cell = el?.closest?.('td, .title, .line, .footer-text, .chip') as HTMLElement | null
  return (cell?.textContent ?? '').trim()
}

/** 菜单上「复制「X」」那一项（这一格是空的时叫「复制这一格」、灰着）；键是 `copycell` */
export function copyCellEntry(text: string): MenuEntry {
  const shown = text.length <= 24 ? text : `${text.slice(0, 24)}…`
  return { key: 'copycell', label: text ? zh.data.copyCell(shown) : zh.name.copyThisCell, disabled: !text }
}

/** 点了「复制「X」」：复制那一格，回那一句结果（同电脑版 copy_text 不带说法：「已复制：X」） */
export function copyCell(text: string): Promise<string> {
  if (!text) return Promise.resolve(zh.result.cellEmpty)
  return copyText(text, '')
}
