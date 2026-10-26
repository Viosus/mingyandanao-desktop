// 路由（2026-10-26 网页版第 0 期）：hash 模式（/#/settings），挂在任何前缀下都不用服务端兜底。
// - 「打开某页」先照服务端交来的 open_targets 改道（关于 → 设置的「关于」一组），同电脑版 ui_actions.open_page_target；
// - 根路径落到侧栏上第一个做好了的页；
// - 记一份应用内的历史，返回圆钮只在有得回的时候露出来（同电脑版：没得回就藏）。
import { ref } from 'vue'
import { createRouter, createWebHashHistory, type RouteLocationRaw } from 'vue-router'
import { BUILT_PAGES, isBuilt } from './pages/registry'
import { session } from './session'

const routes = [
  { path: '/', name: 'root', component: { render: () => null } },
  ...Object.entries(BUILT_PAGES).map(([key, load]) => ({ path: `/${key}`, name: key, component: load })),
  { path: '/:rest(.*)*', redirect: '/' },
]

export const router = createRouter({ history: createWebHashHistory(), routes })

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

export function firstBuiltPage(): string {
  const shell = session.shell
  if (!shell) return ''
  const keys = [...shell.nav.flatMap((s) => s.items.map((i) => i.key)), ...shell.bottom.map((i) => i.key)]
  for (const key of keys) {
    const [target] = openTarget(key)
    if (isBuilt(target)) return target
  }
  return Object.keys(BUILT_PAGES)[0] || ''
}

/** (页面, 参数)：「打开 key」实际落到哪 */
export function openTarget(key: string, params: Record<string, unknown> = {}): [string, Record<string, unknown>] {
  const hop = session.shell?.open_targets?.[key]
  if (!hop) return [key, { ...params }]
  return [hop[0], { ...hop[1], ...params }]
}

export function go(key: string, params: Record<string, unknown> = {}): boolean {
  const [target, query] = openTarget(key, params)
  if (!isBuilt(target)) return false
  const raw: RouteLocationRaw = { name: target, query: Object.fromEntries(
    Object.entries(query).map(([k, v]) => [k, String(v)])) }
  void router.push(raw)
  return true
}
