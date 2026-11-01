// AI 收件箱页签上哪几组展开着、哪几组收着（2026-11-01）。
// 口径照电脑版 `ui/widgets/inbox_panel.InboxPanel.show_result`：按组的名字记（去掉后面的条数，`bll/inbox/view.group_key`，
// 服务端交在每一组 / 小组的 `key`、展开的那一行的 `fold_key` 上），不按哪一单记——收起「能做」那一组，刷新、换一单再回来照样收着；
// 人没动过的照服务端交的缺省（`open`）。电脑版记在那棵树上、程序开着就在；网页上刷新页面也是常事，所以按人记在这台浏览器上
// （同一个人、同一种组，收放跟着人走；换个账号是另一份）。读不出、存不了就照缺省，不说什么。
import { ref } from 'vue'
import { session } from '../session'

const PREFIX = 'brain-web.inbox-folds'
/** 一个人最多记多少个组的收放（组名是有数的几十个，展开的那一行按「3. 尺寸」这种名字记；超了丢最早的） */
const MAX_KEYS = 200

/** 读过的那几份（普通对象，画的时候读它不算改）；`tick` 是让页签跟着重画的那一下 */
const store: Record<string, Record<string, boolean>> = {}
const tick = ref(0)

function storeKey(): string {
  const me = session.me
  return `${PREFIX}|${me?.company || ''}|${me?.username || ''}`
}

function mine(): Record<string, boolean> {
  const k = storeKey()
  if (!(k in store)) {
    let got: Record<string, boolean> = {}
    try {
      const raw = JSON.parse(localStorage.getItem(k) || '{}')
      if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
        for (const [key, open] of Object.entries(raw)) if (typeof open === 'boolean') got[key] = open
      }
    } catch {
      got = {}
    }
    store[k] = got
  }
  return store[k]
}

/** 这一组现在展开着吗：人动过就照人的，没动过照缺省 */
export function foldOpen(key: string, dflt: boolean): boolean {
  void tick.value
  const got = mine()
  return key in got ? got[key] : dflt
}

/** 人点了这一组的收放 */
export function setFold(key: string, open: boolean): void {
  const got = mine()
  delete got[key]
  got[key] = open
  const keys = Object.keys(got)
  for (const old of keys.slice(0, Math.max(0, keys.length - MAX_KEYS))) delete got[old]
  tick.value += 1
  try {
    localStorage.setItem(storeKey(), JSON.stringify(got))
  } catch {
    // 存不了就算了：这一回照样收着，刷新之后照缺省
  }
}
