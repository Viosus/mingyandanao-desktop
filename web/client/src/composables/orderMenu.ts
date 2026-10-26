// 订单的右键菜单（2026-10-26 网页版第 1 期），资源页与首页同一份（同电脑版 OrdersActivity._orders_menu_extra + install_card_menu）：
// 打开 / 复制全部信息（或复制整行）/ 全选 / 只看这一单 / 只看客户「X」/ 看这一单的文件。写的那几项（改订单号、客户资料、改状态、
// 按库里这一单出订单 / 合同、从列表中删除）第 2 期再摆；「问 AI」随明言AI 那一期。
// 「只看这一单 / 这个客户」填检索栏哪一格、说哪一句由服务端照 bll/widgets/folder_text.narrow_plan 给（电脑版同一份）。
import { api, errorText } from '../api'
import { zh } from '../locale/zh-CN'
import { resourcesState } from '../pages/resourcesState'
import type { CardJson, MenuEntry, NarrowPlan, OrderRowJson } from '../types'
import { copyLabels, copyText } from './copy'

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
}

function copyTextOf(host: OrderMenuHost, ids: number[]): string {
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

/** 这一次右键要摆的项与点了做什么。`id` 是右键点在哪一张（点在空白处是 null）。 */
export function orderMenu(host: OrderMenuHost, id: number | null): { items: MenuEntry[]; on: (key: string) => void } {
  const ids = [...host.selected()]
  const anchor = id !== null ? host.rows().find((r) => r.id === id) ?? null : null
  const [copyLabel, copyWhat] = copyLabels(ids.length, host.cardView())
  const items: MenuEntry[] = [
    { key: 'open', label: zh.name.open, disabled: !anchor },
    { key: 'sep1', label: '', divider: true },
    { key: 'copy', label: copyLabel, disabled: !ids.length },
    { key: 'sep2', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !host.rows().length },
    { key: 'sep3', label: '', divider: true },
    { key: 'one', label: zh.name.onlyThisOrder, disabled: !anchor },
    { key: 'customer', label: anchor?.customer ? zh.name.onlyCustomerNamed(anchor.customer) : zh.name.onlyCustomer,
      disabled: !anchor?.customer },
    { key: 'files', label: zh.name.filesOfOrder, disabled: !anchor },
  ]
  const on = (key: string) => {
    if (key === 'open' || key === 'files') {
      if (anchor) host.open(anchor.id)
      else host.say(zh.result.noOrderSelected, true)
    } else if (key === 'copy') {
      void copyText(copyTextOf(host, ids), copyWhat).then((said) => host.say(said))
    } else if (key === 'all') host.selectAll()
    else if ((key === 'one' || key === 'customer') && anchor) void narrowTo(host, anchor.id, key === 'customer')
  }
  return { items, on }
}
