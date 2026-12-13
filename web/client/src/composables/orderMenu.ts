// 订单的右键菜单（2026-10-26 网页版第 1 期），资源页与首页同一份（同电脑版 OrdersActivity._orders_menu_extra + install_card_menu）：
// 打开 / 复制全部信息（或复制整行）/ 全选 / 从列表中删除 / 只看这一单 / 只看客户「X」/ 看这一单的文件 /
// 填（改）订单号 / 客户资料 / 改状态（子菜单，当前那一个打勾）/ 按库里这一单出订单、出合同。
// 第 2 期加了写的那几项（composables/orderWrites.ts）；客户资料、按库里这一单出单据由页面交来（`host.extra`），没交就不摆。
// 「问 AI」（第 4 期）：问句由服务端照电脑版 table_menu 的兜底拼法给，只填进明言AI 的输入框、不替人发。
// 「只看这一单 / 这个客户」填检索栏哪一格、说哪一句由服务端照 bll/widgets/folder_text.narrow_plan 给（电脑版同一份）。
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import { isBuilt } from '../pages/registry'
import { zh } from '../locale/zh-CN'
import { resourcesState } from '../pages/resourcesState'
import { can } from '../session'
import type { CardJson, KeyLabel, MenuEntry, NarrowPlan, OrderRowJson } from '../types'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from './copy'
import type { OrderWrites } from './orderWrites'

/** 右键里由页面交来的那几项（客户资料、按库里这一单出订单 / 合同）：交了才摆 */
export interface OrderMenuExtra {
  profile?: (customer: string) => void
  exportDoc?: (id: number, kind: 'order' | 'contract') => void
}

export interface OrderMenuHost {
  rows: () => OrderRowJson[]
  cards: () => CardJson[]
  cardView: () => boolean
  selected: () => number[]
  selectAll: () => void
  open: (id: number) => void
  /** 检索栏改过了：重列（资源页还要回到列表那一层） */
  refilter: () => Promise<void>
  say: (text: string, bad?: boolean) => void
  /** 写的那几项（第 2 期）；不给 = 不摆 */
  writes?: OrderWrites
  /** 右键「改状态」里能手改的那两种（服务端照电脑版 card_text.MANUAL_STATUSES 给） */
  statuses?: () => KeyLabel[]
  extra?: OrderMenuExtra
}

export function copyTextOf(host: OrderMenuHost, ids: number[]): string {
  if (host.cardView()) {
    const cards = new Map(host.cards().filter((c) => c.kind === 'folder').map((c) => [c.key, c.copy]))
    return ids.map((id) => cards.get(id) ?? '').join('\n')
  }
  const rows = new Map(host.rows().map((r) => [r.id, r.values.join('\t')]))
  return ids.map((id) => rows.get(id) ?? '').join('\n')
}

export async function narrowTo(host: OrderMenuHost, id: number, byCustomer: boolean): Promise<void> {
  try {
    const plan = await api<NarrowPlan>(`resources/narrow/${id}${byCustomer ? '?by_customer=1' : ''}`)
    if (plan.customer === null && plan.order_no === null) {
      host.say(plan.result)
      return
    }
    if (plan.order_no !== null) resourcesState.filters.order_no = plan.order_no
    if (plan.customer !== null) resourcesState.filters.customer = plan.customer
    await host.refilter()
    host.say(plan.result)
  } catch (err) {
    host.say(errorText(err), true)
  }
}

/** 这一次右键要摆的项与点了做什么。`id` 是右键点在哪一张（点在空白处是 null：讲选着的那几张，「这一单」那几项只在正好选着
 *  一张时讲它，同电脑版 table_menu._anchor_number）。 */
export function orderMenu(host: OrderMenuHost, id: number | null, ev: MouseEvent | null = null): { items: MenuEntry[]; on: (key: string) => void } {
  const ids = [...host.selected()]
  const anchorId = id ?? (ids.length === 1 ? ids[0] : null)
  const anchor = anchorId !== null ? host.rows().find((r) => r.id === anchorId) ?? null : null
  const [copyLabel, copyWhat] = copyLabels(ids.length, host.cardView())
  // 「复制「X」」：指针下面那一格 / 那一项（同电脑版 table_menu：复制两项放最前）
  const cell = cellTextAt(ev)
  const writes = host.writes
  const extra = host.extra || {}
  const items: MenuEntry[] = [
    { key: 'open', label: zh.name.open, disabled: !anchor },
    { key: 'sep1', label: '', divider: true },
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep2', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !host.rows().length },
  ]
  // 岗位用不了的项不摆（2026-11-02，session.can）：删除（orders.delete）、填 / 改订单号与改状态（orders.edit）、
  // 按库里这一单出订单 / 合同（orders.export）、问 AI（chat）
  if (writes && can('orders.delete')) {
    items.push({ key: 'delete', label: ids.length > 1 ? zh.name.deleteFromList + zh.data.rowsCount(ids.length) : zh.name.deleteFromList,
      danger: true, disabled: !ids.length })
  }
  if (isBuilt('chat') && can('chat')) {
    items.push({ key: 'sep-ask', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !ids.length })
  }
  items.push(
    { key: 'sep3', label: '', divider: true },
    { key: 'one', label: zh.name.onlyThisOrder, disabled: !anchor },
    { key: 'customer', label: anchor?.customer ? zh.name.onlyCustomerNamed(anchor.customer) : zh.name.onlyCustomer,
      disabled: !anchor?.customer },
    { key: 'files', label: zh.name.filesOfOrder, disabled: !anchor },
  )
  if (writes && can('orders.edit')) {
    items.push({ key: 'rename', label: anchor?.order_no ? zh.name.changeOrderNo : zh.name.fillOrderNo, disabled: !anchor })
  }
  if (extra.profile) items.push({ key: 'profile', label: zh.name.customerProfile, disabled: !anchor })
  if (writes && host.statuses && can('orders.edit')) {
    const rows = new Map(host.rows().map((r) => [r.id, r]))
    const current = new Set(ids.map((i) => rows.get(i)?.status ?? ''))
    items.push({
      key: 'status', label: ids.length > 1 ? zh.name.changeStatusN(ids.length) : zh.name.changeStatus,
      disabled: !ids.length,
      children: host.statuses().map((s) => ({ key: `status:${s.key}`, label: s.label,
        checked: current.size === 1 && current.has(s.key) })),
    })
  }
  if (extra.exportDoc && can('orders.export')) {
    items.push(
      { key: 'sep4', label: '', divider: true },
      { key: 'export:order', label: zh.name.exportOrderFromDb, disabled: !anchor },
      { key: 'export:contract', label: zh.name.exportContractFromDb, disabled: !anchor },
    )
  }
  const on = (key: string) => {
    if (key === 'open' || key === 'files') {
      if (anchor) host.open(anchor.id)
      else host.say(zh.result.noOrderSelected, true)
    } else if (key === 'copycell') {
      void copyCell(cell).then((said) => host.say(said))
    } else if (key === 'copy') {
      void copyText(copyTextOf(host, ids), copyWhat).then((said) => host.say(said))
    } else if (key === 'all') host.selectAll()
    else if ((key === 'one' || key === 'customer') && anchor) void narrowTo(host, anchor.id, key === 'customer')
    else if (key === 'delete' && writes) void writes.remove(ids)
    else if (key === 'ask') void askAi({ kind: 'orders', ids })
    else if (key === 'rename' && writes && anchor) {
      void writes.rename(anchor.id, anchor.order_nos ?? (anchor.order_no ? [anchor.order_no] : []))
    } else if (key.startsWith('status:') && writes) void writes.status(ids, key.slice('status:'.length))
    else if (key === 'profile' && extra.profile && anchor) {
      // 看这一单的客户（不退回检索栏里的客户，那是别的单的）：没有客户名就照电脑版说一句
      if (anchor.customer) extra.profile(anchor.customer)
      else host.say(zh.result.noCustomerName, true)
    } else if (key.startsWith('export:') && extra.exportDoc && anchor) {
      extra.exportDoc(anchor.id, key === 'export:order' ? 'order' : 'contract')
    }
  }
  return { items, on }
}
