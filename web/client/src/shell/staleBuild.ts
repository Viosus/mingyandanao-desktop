// 浏览器手里还是上一版、取不到这一页的脚本时自动刷新一次（2026-11-08 用户报「网页版的侧边栏根本没法用」查出）。
// 病根：页面按需加载（pages/registry 里每一页一份带指纹的脚本），一次发布之后上一版的那几份不在了；
// 一个开着很久的标签页、或浏览器按启发式缓存留着的旧首页，点侧栏去取的全是 404，看起来就是点了没反应。
// 服务端从这一笔起给首页 no-cache、带指纹的脚本长缓存（web/server/app.py 的 FrontendFiles），发布时上一版的脚本留两周
// （web/deploy/publish_web.sh）；这里兜最后一道：取不到就整页刷新一次、落到要去的那一页，拿到的就是新版。
// 30 秒内不刷第二次（真缺了文件时不会原地打转）；浏览器存不了 sessionStorage 就不刷（没有那道防打转的闸）。
import { notice } from './notice'
import { zh } from '../locale/zh-CN'

const RELOAD_KEY = 'brain-web.stale-reload'
/** 两次自动刷新至少隔多久（毫秒） */
const RELOAD_GAP_MS = 30 * 1000

let reloading = false
/** 上一回说「取不到」是什么时候：页面脚本取不到时 Vite 那一下和路由那一下各来一次，只说一遍 */
let toldAt = 0

function tell() {
  if (Date.now() - toldAt < 1000) return
  toldAt = Date.now()
  notice(zh.result.pageFilesMissing)
}

/** 这个错是不是「按需加载的脚本 / 样式取不到」（各家浏览器的说法不一样） */
export function isChunkLoadError(err: unknown): boolean {
  const text = String((err as { message?: string } | null)?.message ?? err ?? '')
  return /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|Unable to preload CSS|Loading chunk .* failed/i
    .test(text)
}

/** 整页刷新一次、落到 `target`（hash 路由的那一截，如 `/orders?x=1`）；刷不了（30 秒内刷过、存不了）回 false */
export function reloadForNewBuild(target = ''): boolean {
  if (reloading) return true
  try {
    const last = Number(window.sessionStorage.getItem(RELOAD_KEY)) || 0
    if (Date.now() - last < RELOAD_GAP_MS) return false
    window.sessionStorage.setItem(RELOAD_KEY, String(Date.now()))
  } catch {
    return false
  }
  reloading = true
  if (target) {
    // 只换地址、不触发路由（replaceState 不发 popstate），刷新之后落在要去的那一页
    window.history.replaceState(window.history.state, '', `#${target.startsWith('/') ? target : `/${target}`}`)
  }
  window.location.reload()
  return true
}

/** 装上：Vite 取不到按需加载的东西时发 `vite:preloadError`（页面脚本、它带的样式、页面里按需开的小窗都走这一条）；
 *  `pending` 给出这一刻正要去的页（路由还没换过去时它是 `to.fullPath`），没有就刷新在原地 */
export function installStaleBuildReload(pending: () => string): void {
  window.addEventListener('vite:preloadError', () => {
    if (!reloadForNewBuild(pending())) tell()
  })
}

/** 路由那一侧：换页时取不到页面脚本（`router.onError`）——刷新过、刷不了都由这里说，别的错不管 */
export function onRouteLoadError(err: unknown, target: string): void {
  if (!isChunkLoadError(err)) return
  if (!reloadForNewBuild(target)) tell()
}
