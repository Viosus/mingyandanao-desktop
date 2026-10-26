// 服务端交回来的几种形状（2026-10-26 网页版第 0 期）。字段名与 web/server/routers 里的一致。

export interface Me {
  rows: [string, string][]
  username: string
  name: string
  membership: string
  membership_label: string
  company: string
  caps: string[]
  cap_labels: Record<string, string>
  limits: string[]
  limit_labels: string[]
  can_see_price: boolean
  can_admin: boolean
  csrf: string
}

export interface NavItem {
  key: string
  label: string
  icon: string
}

export interface NavLink extends NavItem {
  url: string
}

export interface Shell {
  app_name: string
  desktop_name: string
  vendor: string
  ai_name: string
  version: string
  display_version: string
  company: { id: string; name: string }
  nav: { title: string; items: NavItem[] }[]
  bottom: NavItem[]
  links: NavLink[]
  pages: Record<string, string>
  open_targets: Record<string, [string, Record<string, unknown>]>
}

export interface Choice<T> {
  label: string
  value: T
}

export interface Prefs {
  theme: 'light' | 'dark'
  font_scale: number
  themes: Choice<string>[]
  font_scales: Choice<number>[]
}

export interface Footer {
  stats: string
  alarm: string
  alarm_full: string
}

export interface SearchHit {
  group: string
  title: string
  subtitle: string
  page: string
  params: Record<string, unknown>
  ask: string
}

export interface SearchResult {
  q: string
  problems: string[]
  hits: SearchHit[]
}

export interface AboutSection {
  key: string
  title: string
  rows: [string, string][]
}
