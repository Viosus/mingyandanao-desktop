// 路由（2026-10-26 网页版第 0 期）：hash 模式（/#/settings），挂在任何前缀下都不用服务端兜底。
// - 「打开某页」先照服务端交来的 open_targets 改道（关于 → 设置的「关于」一组），同电脑版 ui_actions.open_page_target；
// - 根路径落到侧栏上第一个做好了的页；
// - 记一份应用内的历史，返回圆钮只在有得回的时候露出来（同电脑版：没得回就藏）。
import { ref } from 'vue'
import { createRouter, createWebHashHistory, type RouteLocationRaw } from 'vue-router'
import { BUILT_PAGES, isBuilt } from './pages/registry'
import { can, session } from './session'
import { installStaleBuildReload, onRouteLoadError } from './shell/staleBuild'

const routes = [
  { path: '/', name: 'root', component: { render: () => null } },
  ...Object.entries(BUILT_PAGES).map(([key, load]) => ({ path: `/${key}`, name: key, component: load })),
  { path: '/:rest(.*)*', redirect: '/' },
]

export const router = createRouter({ history: createWebHashHistory(), routes })

// 浏览器手里是上一版、取不到这一页的脚本：刷新一次、落到要去的那一页（shell/staleBuild.ts，2026-11-08）。
// 换页时脚本还没取到，地址还停在上一页，所以记着这一刻正要去哪
let pendingTarget = ''
router.beforeEach((to) => {
  pendingTarget = to.fullPath
  return true
})
router.afterEach(() => {
  pendingTarget = ''
})
router.onError((err, to) => onRouteLoadError(err, to.fullPath))
installStaleBuildReload(() => pendingTarget)

/** 应用内走过的页（只记做好了的页，返回圆钮看它） */
export const trail = ref<string[]>([])
let popping = false

router.afterEach((to, _from, failure) => {
  if (failure) return
  const key = String(to.name || '')
  if (!isBuilt(key)) return
  if (popping) {
    popping = false
    return
  }
  // router.replace 来的（改道：order_id → 文件夹、清掉用过的 focus……）换掉最后一格、不另记一格——不然「返回」会退到那个改道的地址、
  // 又被改道回来，原地打转。vue-router 4 在 history.state.replaced 里记着这一次是不是 replace
  const replaced = !!(window.history.state && (window.history.state as { replaced?: boolean }).replaced)
  if (replaced && trail.value.length) {
    trail.value = [...trail.value.slice(0, -1), to.fullPath]
    return
  }
  trail.value = [...trail.value, to.fullPath].slice(-50)
})

export function canGoBack(): boolean {
  return trail.value.length > 1
}

export function goBack(): void {
  if (trail.value.length < 2) return
  const before = trail.value
  const next = trail.value.slice(0, -1)
  const target = next[next.length - 1]
  trail.value = next
  popping = true
  void router.push(target).then((failure) => {
    // 没走成（页面离开前那一问点了「继续编辑」、或本来就在那儿）：历史放回原样
    if (failure) {
      popping = false
      trail.value = before
    }
  })
}

/** 登录后落在哪一页：服务端照岗位给的那一页（bll/auth/features.first_page，首页用不了就落在能用的第一页）做好了就是它，
 *  否则侧栏上第一个做好了、也用得了的页 */
export function firstBuiltPage(): string {
  const shell = session.shell
  if (!shell) return ''
  const [first] = openTarget(shell.first_page || '')
  if (first && isBuilt(first) && can(first)) return first
  const keys = [...shell.nav.flatMap((s) => s.items.map((i) => i.key)), ...shell.bottom.map((i) => i.key)]
  for (const key of keys) {
    const [target] = openTarget(key)
    if (isBuilt(target) && can(target)) return target
  }
  return Object.keys(BUILT_PAGES).find((k) => can(k)) || ''
}

/** (页面, 参数)：「打开 key」实际落到哪 */
export function openTarget(key: string, params: Record<string, unknown> = {}): [string, Record<string, unknown>] {
  const hop = session.shell?.open_targets?.[key]
  if (!hop) return [key, { ...params }]
  return [hop[0], { ...hop[1], ...params }]
}

// 岗位用不了的页（2026-11-02）：地址栏直接敲进来也落到登录后那一页，页面根本不摆（同电脑版硬走到只说一句）
router.beforeEach((to) => {
  const key = String(to.name || '')
  if (!session.shell || !isBuilt(key) || can(key)) return true
  const first = firstBuiltPage()
  return first && first !== key ? { name: first } : { name: 'root' }
})

export function go(key: string, params: Record<string, unknown> = {}): boolean {
  const [target, query] = openTarget(key, params)
  if (!isBuilt(target) || !can(target)) return false
  const raw: RouteLocationRaw = { name: target, query: Object.fromEntries(
    Object.entries(query).map(([k, v]) => [k, String(v)])) }
  void router.push(raw)
  return true
}
