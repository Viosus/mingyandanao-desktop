// 订单右键里写的那几项（2026-10-26 网页版第 2 期），资源页与首页同一份（同电脑版 OrdersActivity 的 rename_order /
// set_order_status / _delete_order_rows / delete_current_order）：填 / 改订单号、改状态、删除。
// 订单号 2026-12-12 起一个文件夹能记几个（第一个当订单号）：弹「订单号」那一窗（askList），整组交给服务端换。
// 问人用应用里那一份小窗（dialogs.ts）；结果那一句交给 `say`，做完叫 `after` 重列（库里的东西变了，侧栏角标也跟着重算）。
import { askConfirm, askList } from '../dialogs'
import { zh } from '../locale/zh-CN'
import { refreshBadges } from '../shell/badges'
import { currentOrderNos, deleteNow, deleteQuestion, setOrderNos, setStatus, type ActionResult } from './resourceActions'

export interface OrderWrites {
  /** `oldNos`：列出来那一刻这一单记着的号（第一个是订单号）。只是调用方手上的那一份；那一窗摆的是打开之前现读的（currentOrderNos） */
  rename: (id: number, oldNos: string[]) => Promise<void>
  status: (ids: number[], code: string) => Promise<void>
  /** `via`：右键菜单（「确认删除」那一扇）还是订单概况那颗「删除订单」 */
  remove: (ids: number[], via?: 'menu' | 'button') => Promise<void>
}

export function makeOrderWrites(say: (text: string, bad?: boolean) => void, after: (r: ActionResult) => Promise<void> | void):
OrderWrites {
  // 先重列再说那一句：重列会把结果行清掉（同电脑版 refresh 之后才 setText）
  const done = async (r: ActionResult) => {
    if (!r.bad) {
      void refreshBadges()
      await after(r)
    }
    say(r.text, r.bad)
  }
  return {
    async rename(id) {
      // 列表与文件夹里带的号是列出来那一刻的：打开之前现读一次，整组换时交回它（服务端比一下，窗开着时被别处改过就不改）
      const fresh = await currentOrderNos(id)
      if ('error' in fresh) {
        say(fresh.error, true)
        return
      }
      const old = fresh.nos.map((n) => (n || '').trim()).filter((n) => n)
      const typed = await askList({
        title: old.length ? zh.name.changeOrderNo : zh.name.fillOrderNo, label: zh.name.orderNo, values: old,
        firstTag: zh.name.orderNo, restTag: zh.name.orderNoExtra, add: zh.name.addOrderNo, drop: zh.name.dropOrderNo,
        first: zh.name.makeOrderNoFirst,
      })
      if (typed === null) {
        say(zh.result.orderNoUnchanged)
        return
      }
      if (!typed.length && !old.length) {
        say(zh.result.noOrderNoFilled)
        return
      }
      await done(await setOrderNos(id, typed, fresh.nos))
    },
    async status(ids, code) {
      if (!ids.length) {
        say(zh.result.noOrderSelected, true)
        return
      }
      await done(await setStatus(ids, code))
    },
    async remove(ids, via = 'menu') {
      if (!ids.length) {
        say(zh.result.noOrderSelected, true)
        return
      }
      const q = await deleteQuestion('orders', ids, via)
      if (!q.ask) {
        if (q.said) say(q.said.text, q.said.bad)
        return
      }
      const button = via === 'button'
      const yes = await askConfirm({
        title: button ? zh.name.deleteOrder : zh.name.confirmDelete, body: q.ask,
        ok: button ? zh.name.deleteOrder : zh.name.delete, danger: true,
        cancel: button ? zh.name.thinkAgain : undefined,
      })
      if (!yes) return
      await done(await deleteNow('orders', ids))
    },
  }
}
