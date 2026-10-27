// 订单右键里写的那几项（2026-10-26 网页版第 2 期），资源页与首页同一份（同电脑版 OrdersActivity 的 rename_order /
// set_order_status / _delete_order_rows / delete_current_order）：填 / 改订单号、改状态、删除。
// 问人用应用里那一份小窗（dialogs.ts）；结果那一句交给 `say`，做完叫 `after` 重列（库里的东西变了，侧栏角标也跟着重算）。
import { askConfirm, askText } from '../dialogs'
import { zh } from '../locale/zh-CN'
import { refreshBadges } from '../shell/badges'
import { deleteNow, deleteQuestion, setOrderNo, setStatus, type ActionResult } from './resourceActions'

export interface OrderWrites {
  rename: (id: number, oldNo: string) => Promise<void>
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
    async rename(id, oldNo) {
      const old = (oldNo || '').trim()
      const typed = await askText({ title: old ? zh.name.changeOrderNo : zh.name.fillOrderNo, label: zh.name.orderNo,
        value: old })
      if (typed === null) {
        say(zh.result.orderNoUnchanged)
        return
      }
      if (!typed.trim() && !old) {
        say(zh.result.noOrderNoFilled)
        return
      }
      await done(await setOrderNo(id, typed.trim()))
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
