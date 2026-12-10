// 新手引导（2026-10-27 网页版第 8 期），照电脑版 activity/tour_controller.py 的流程：
// - 第一次登录、首页露出来之后认一圈门（`app`）；看完记 `app`，接着冒眼前这一页的引导；中途「跳过」= 以后都不冒（`*`）；
// - 第一次进某一页（`page:<key>`）说几句；看完或跳过都只记这一页；没看完就切走也算这一页看过；
// - 认门那一圈期间侧栏一直展开（标签看得见）；锚找不到的照服务端给的办法：跳过或居中摆；
// - 文案、锚、键上的名字都由服务端交（电脑版 config/prompt_tour.md 同一份），这里一个字都不写；
// - 看过记在服务端这个人名下（/api/tour/seen），设置 → 外观「重新看一遍」清掉重来（/api/tour/reset）。
import { reactive } from 'vue'
import { api } from '../api'

export interface TourStep {
  anchor: string
  text: string
  /** 先在页面里找的记号（不含侧栏） */
  page: string[]
  /** 再在侧栏里找的记号 */
  shell: string[]
  /** 找不到怎么办：skip 跳过这一步，center 居中摆 */
  missing: 'skip' | 'center'
}

export interface TourData {
  app: TourStep[]
  pages: Record<string, TourStep[]>
  aliases: Record<string, string>
  seen: string[]
  all: string
  app_key: string
  buttons: { next: string; skip: string; done: string }
  note: string
}

/** 进一页之后多久才冒那一页的引导（同电脑版 PAGE_DELAY_MS）：页面先摆好 */
const PAGE_DELAY_MS = 300
/** 侧栏展开要的时间（AppSidebar 的 transition 160ms）之后再量锚的位置 */
const SETTLE_MS = 220

export const tour = reactive({
  data: null as TourData | null,
  kind: null as null | 'app' | 'page',
  key: '',
  steps: [] as TourStep[],
  i: -1,
  /** 这一步摆在哪：锚的矩形；null = 居中 */
  rect: null as null | { left: number; top: number; width: number; height: number },
  /** 这一步的锚在侧栏上（气泡摆在侧栏右边，不压着下面那几项，同电脑版） */
  onSidebar: false,
  /** 要不要把侧栏按住展开 */
  holdSidebar: false,
  /** 认门那一圈还在跑时进的页，跑完接着冒它的 */
  pendingPage: '',
  /** 这一次打开浏览器已经判过要不要认门了（同电脑版 `_done_this_session`） */
  checked: false,
  /** 眼前那一页（壳层告诉我们的） */
  current: '',
})

let pageTimer: number | undefined
let gen = 0

function pageKey(key: string): string {
  const aliases = tour.data?.aliases ?? {}
  return aliases[key] || key
}

function isSeen(key: string): boolean {
  const seen = tour.data?.seen ?? []
  return seen.includes(tour.data?.all ?? '*') || seen.includes(key)
}

function visible(el: Element): boolean {
  if (!(el instanceof HTMLElement)) return false
  if (el.getClientRects().length === 0) return false
  const style = window.getComputedStyle(el)
  return style.visibility !== 'hidden' && style.display !== 'none'
}

function find(names: string[], inSidebar: boolean): HTMLElement | null {
  for (const name of names) {
    const all = document.querySelectorAll(`[data-tour="${CSS.escape(name)}"]`)
    for (const el of Array.from(all)) {
      const onBar = !!el.closest('.sidebar')
      if (onBar !== inSidebar) continue
      if (visible(el)) return el as HTMLElement
    }
  }
  return null
}

/** 这一步指着哪个元素；null 且 missing=skip 就跳过 */
function resolve(step: TourStep): { el: HTMLElement | null; onSidebar: boolean } {
  const inPage = find(step.page, false)
  if (inPage) return { el: inPage, onSidebar: false }
  const onBar = find(step.shell, true)
  if (onBar) return { el: onBar, onSidebar: true }
  return { el: null, onSidebar: false }
}

function measure(): void {
  const step = tour.steps[tour.i]
  if (!step) {
    tour.rect = null
    return
  }
  const { el, onSidebar } = resolve(step)
  tour.onSidebar = onSidebar
  if (!el) {
    tour.rect = null
    return
  }
  const r = el.getBoundingClientRect()
  tour.rect = { left: r.left, top: r.top, width: r.width, height: r.height }
}

function wantsSidebar(step: TourStep): boolean {
  return step.page.length === 0 && step.shell.length > 0
}

function skippable(step: TourStep): boolean {
  if (step.missing !== 'skip') return false
  // 侧栏上的锚：认门那一圈期间侧栏是展开的，收着时元素也在（只是窄），所以找得到就算有
  return resolve(step).el === null
}

function showFrom(i: number): void {
  const steps = tour.steps
  while (i < steps.length && skippable(steps[i])) i += 1
  if (i >= steps.length) {
    finish(false)
    return
  }
  tour.i = i
  tour.holdSidebar = tour.kind === 'app' || wantsSidebar(steps[i])
  measure()
  window.setTimeout(measure, SETTLE_MS)
}

/** 这一步之后还有没有能摆出来的（没有了键上写「知道了」） */
export function isLast(): boolean {
  return !tour.steps.slice(tour.i + 1).some((s) => !skippable(s))
}

function begin(kind: 'app' | 'page', key: string, steps: TourStep[]): void {
  tour.kind = kind
  tour.key = key
  tour.steps = steps
  tour.i = -1
  showFrom(0)
}

async function markSeen(keys: string[]): Promise<void> {
  if (!tour.data) return
  for (const k of keys) if (!tour.data.seen.includes(k)) tour.data.seen.push(k)
  try {
    const got = await api<{ seen: string[] }>('tour/seen', { method: 'POST', body: { keys } })
    if (tour.data) tour.data.seen = got.seen
  } catch {
    // 记不下只是下次再冒一次，不拦人干活
  }
}

function finish(skipped: boolean): void {
  const kind = tour.kind
  const key = tour.key
  gen += 1
  tour.kind = null
  tour.key = ''
  tour.steps = []
  tour.i = -1
  tour.rect = null
  tour.holdSidebar = false
  if (kind === 'app') {
    // 跳过 = 「别再冒了」（电脑版用户拍板）；看完只记认门那一圈，接着冒排着的那一页
    void markSeen([skipped ? (tour.data?.all ?? '*') : (tour.data?.app_key ?? 'app')])
    if (!skipped) {
      const pending = tour.pendingPage || tour.current
      tour.pendingPage = ''
      maybePageTour(pending, 0)
    }
  } else if (kind === 'page' && key) {
    void markSeen([key])
  }
}

export function advance(): void {
  if (tour.kind) showFrom(tour.i + 1)
}

export function skip(): void {
  if (tour.kind) finish(true)
}

function maybePageTour(key: string, delay: number): void {
  key = pageKey(key)
  if (!key || tour.kind || !tour.data) return
  const steps = tour.data.pages[key] ?? []
  if (!steps.length || isSeen(key)) return
  gen += 1
  const mine = gen
  window.clearTimeout(pageTimer)
  pageTimer = window.setTimeout(() => {
    if (mine !== gen || tour.kind || isSeen(key)) return
    if (pageKey(tour.current) !== key) return
    begin('page', key, steps)
  }, delay)
}

/** 第一次露出主窗口（登录之后、首页摆好）：该认门就认门，不该就接着冒眼前这一页的 */
export function startIfFirstRun(): void {
  if (!tour.data || tour.checked) return
  tour.checked = true
  const appKey = tour.data.app_key
  if (!isSeen(appKey) && tour.data.app.length) {
    begin('app', '', tour.data.app)
    return
  }
  const key = tour.pendingPage || tour.current
  tour.pendingPage = ''
  maybePageTour(key, 0)
}

/** 壳层：某一页摆到人眼前了（路由换了、右半边明言AI 开了） */
export function onPageShown(key: string): void {
  tour.current = key
  if (!tour.data) return
  const k = pageKey(key)
  if (tour.kind === 'app') {
    tour.pendingPage = k
    return
  }
  if (tour.kind === 'page') {
    if (tour.key === k) return
    finish(true) // 没看完就切走了：这一页算看过
  }
  if (!tour.checked) {
    tour.pendingPage = k
    return
  }
  maybePageTour(k, PAGE_DELAY_MS)
}

export async function loadTour(): Promise<void> {
  try {
    tour.data = await api<TourData>('tour')
  } catch {
    tour.data = null
  }
}

/** 登出：收起、忘掉这个人 */
export function resetTour(): void {
  gen += 1
  window.clearTimeout(pageTimer)
  Object.assign(tour, {
    data: null, kind: null, key: '', steps: [], i: -1, rect: null, onSidebar: false, holdSidebar: false,
    pendingPage: '', checked: false,
  })
}

/** 设置 → 外观「重新看一遍」：服务端清掉记录，从认门那一圈重来 */
export async function restartTour(): Promise<void> {
  gen += 1
  window.clearTimeout(pageTimer)
  tour.kind = null
  tour.steps = []
  tour.i = -1
  tour.rect = null
  tour.holdSidebar = false
  tour.data = await api<TourData>('tour/reset', { method: 'POST' })
  tour.checked = false
  startIfFirstRun()
}

/** 窗口大小变了、页面滚了：这一步按新位置再量一遍 */
export function remeasure(): void {
  if (tour.kind) measure()
}
