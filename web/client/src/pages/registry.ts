// 网页版已经做好的页面（2026-10-26 网页版第 0 期）。
// 页面名册、侧栏分组、「打开某页落到哪」都由服务端从电脑版同一份判据交过来（/api/shell）；
// 这里只登记「这一页网页版做好了没有」——侧栏、Ctrl+K、返回只摆做好了的页。每一期做好一页就加一行，
// 对齐账本 docs/claude/平台/29-网页版.md 同一笔里改。小眼睛、页签 / 分屏 / 拖出窗口不做（用户 2026-10-26 排除）。
import type { Component } from 'vue'

export const BUILT_PAGES: Record<string, () => Promise<{ default: Component }>> = {
  home: () => import('./HomePage.vue'),
  todos: () => import('./TodosPage.vue'),
  orders: () => import('./OrdersPage.vue'),
  dict: () => import('./KnowledgePage.vue'),
  customers: () => import('./CustomersPage.vue'),
  meetings: () => import('./MeetingsPage.vue'),
  settings: () => import('./SettingsPage.vue'),
  excel: () => import('./ExcelPage.vue'),
  deliver: () => import('./DeliverPage.vue'), form: () => import('./FormPage.vue'),
  check: () => import('./CheckPage.vue'),
  // 2026-11-08「AI审单」：各云文件夹缺什么、几份散文件先审（电脑版 activity/audit_activity.py）
  audit: () => import('./AuditPage.vue'),
  chat: () => import('./ChatPage.vue'),
  pricing: () => import('./QuotePage.vue'),
  format: () => import('./FormatPage.vue'),
  access: () => import('./AccessPage.vue'),
  outsource: () => import('./OutsourcePage.vue'),
}

export function isBuilt(key: string): boolean {
  return Object.prototype.hasOwnProperty.call(BUILT_PAGES, key)
}
