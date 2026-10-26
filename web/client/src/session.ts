// 登录状态、外壳名册、外观偏好（2026-10-26 网页版第 0 期）。全应用只有这一份。
// - 一进来先问 /api/me：有会话就接着拿外壳名册与偏好，没有就停在登录页；
// - 任何接口回 401（会话过期、账号被停用、权限被收）都回到登录页，不弹窗；
// - 外观（主题、字号）按人存在服务端；登录页还没有人，就用这台浏览器上一次用过的（只是一个方便，读不出就是缺省）。
import { reactive } from 'vue'
import { api, setCsrf, setUnauthorizedHandler } from './api'
import { DEFAULT_MODE } from './theme/tokens'
import type { Me, Prefs, Shell } from './types'

const LOCAL_KEY = 'brain-web.appearance'

export const session = reactive({
  ready: false,
  me: null as Me | null,
  shell: null as Shell | null,
  prefs: { theme: DEFAULT_MODE, font_scale: 1, themes: [], font_scales: [] } as Prefs,
})

export function applyAppearance(theme: string, fontScale: number): void {
  const root = document.documentElement
  root.dataset.theme = theme === 'dark' ? 'dark' : 'light'
  root.style.setProperty('--font-scale', String(fontScale || 1))
  try {
    localStorage.setItem(LOCAL_KEY, JSON.stringify({ theme, font_scale: fontScale }))
  } catch {
    // 本机存不了就算了：这只是登录页的一个方便
  }
}

function restoreLocalAppearance(): void {
  try {
    const raw = JSON.parse(localStorage.getItem(LOCAL_KEY) || '{}')
    if (raw && typeof raw === 'object') {
      session.prefs.theme = raw.theme === 'dark' ? 'dark' : 'light'
      session.prefs.font_scale = typeof raw.font_scale === 'number' ? raw.font_scale : 1
    }
  } catch {
    // 读不出就用缺省
  }
  applyAppearance(session.prefs.theme, session.prefs.font_scale)
}

function signedOut(): void {
  session.me = null
  session.shell = null
  setCsrf('')
}

setUnauthorizedHandler(signedOut)

async function afterLogin(me: Me): Promise<void> {
  session.me = me
  setCsrf(me.csrf)
  const [shell, prefs] = await Promise.all([api<Shell>('shell'), api<Prefs>('prefs')])
  session.shell = shell
  session.prefs = prefs
  applyAppearance(prefs.theme, prefs.font_scale)
}

export async function boot(): Promise<void> {
  restoreLocalAppearance()
  try {
    await afterLogin(await api<Me>('me', { quiet401: true }))
  } catch {
    // 没有会话（401）或连不上服务器：都停在登录页，登录那一下会照实说原因
    signedOut()
  } finally {
    session.ready = true
  }
}

export async function login(username: string, password: string): Promise<void> {
  const me = await api<Me>('login', { method: 'POST', body: { username, password }, quiet401: true })
  await afterLogin(me)
}

export async function logout(): Promise<void> {
  try {
    await api('logout', { method: 'POST' })
  } finally {
    signedOut()
  }
}

export async function refreshAccount(): Promise<void> {
  const me = await api<Me>('account/refresh', { method: 'POST' })
  session.me = me
  setCsrf(me.csrf)
}

export async function savePrefs(change: Partial<Pick<Prefs, 'theme' | 'font_scale'>>): Promise<void> {
  const prefs = await api<Prefs>('prefs', { method: 'PUT', body: change })
  session.prefs = prefs
  applyAppearance(prefs.theme, prefs.font_scale)
}
