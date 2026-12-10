<!-- 左侧边栏（2026-10-26 网页版第 0 期），照电脑版 ui/widgets/sidebar.py：
     - 常态 72px 图标轨；鼠标挪进来 120ms 后展开到 220px、盖在内容上（不挤工作区），挪开 350ms 后收起；头像菜单开着不收；
     - 顶上公司 logo（按主题取深字 / 白字版，只此一份：电脑版 ui/assets），展开时接一行应用名；
     - 搜索框就是 Ctrl+K 的入口，右边两个小键帽；
     - 分组与项全由服务端交（电脑版 activity/nav_map 同一份），只摆网页版做好了的页；
     - 最下面：本厂资料写了 ERP 地址才有的「ERP」（新标签页打开）、设置、头像块（名字 + 等级；点开是「关于」「退出」）。
     第 8 期：右键一项 =「打开『X』」+ 收进这一项的那几页（交付归资源、关于归设置，照电脑版 FOLDED_OWNER，服务端交）；
     电脑版那条「开到单独的窗口」网页版没有（拖出窗口用户 2026-10-26 排除，浏览器自己能开新标签页）。
     新手引导认门那一圈期间 `hold` 按住展开（同电脑版 Sidebar.hold_open）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import ContextMenu from '../components/ContextMenu.vue'
import LineIcon from '../components/LineIcon.vue'
import type { MenuEntry } from '../types'
import { zh } from '../locale/zh-CN'
import { isBuilt } from '../pages/registry'
import { openTarget } from '../router'
import { can, session } from '../session'
import { badges } from './badges'
import logoLight from '../../../../ui/assets/logo_light.png'
import logoDark from '../../../../ui/assets/logo_dark.png'

const props = defineProps<{ current: string; avatarVersion?: number; hold?: boolean }>()
const emit = defineEmits<{
  (e: 'navigate', key: string): void
  (e: 'search'): void
  (e: 'about'): void
  (e: 'logout'): void
  (e: 'account'): void
  (e: 'avatar'): void
  (e: 'avatarReset'): void
}>()

const EXPAND_DELAY_MS = 120
const COLLAPSE_DELAY_MS = 350

const expanded = ref(false)
const menuOpen = ref(false)
let timer: number | undefined

function clearTimer() {
  if (timer !== undefined) window.clearTimeout(timer)
  timer = undefined
}

function onEnter() {
  clearTimer()
  timer = window.setTimeout(() => { expanded.value = true }, EXPAND_DELAY_MS)
}

function onLeave() {
  clearTimer()
  if (menuOpen.value || props.hold || navMenu.value.open) return
  timer = window.setTimeout(() => { expanded.value = false }, COLLAPSE_DELAY_MS)
}

function onMenuOpen(open: boolean) {
  menuOpen.value = open
  if (!open) onLeave()
}

onBeforeUnmount(clearTimer)

watch(() => props.hold, (hold) => {
  clearTimer()
  if (hold) expanded.value = true
  else onLeave()
})

// ---- 右键一项（同电脑版 Sidebar._build_nav_menu，少「开到单独的窗口」那一条） ----

const navMenu = ref<{ open: boolean; x: number; y: number; items: MenuEntry[] }>({ open: false, x: 0, y: 0, items: [] })

function labelOf(key: string): string {
  const all = [...(session.shell?.nav ?? []).flatMap((g) => g.items), ...(session.shell?.capped ?? []),
    ...(session.shell?.admin ?? []),
    ...(session.shell?.bottom ?? [])]
  return all.find((i) => i.key === key)?.label ?? session.shell?.pages?.[key] ?? key
}

function openNavMenu(key: string, ev: MouseEvent) {
  const label = labelOf(key)
  const items: MenuEntry[] = [{ key, label: zh.name.openPage(label) }]
  // 收进这一项的那几页：岗位用不了的（2026-11-02，session.can）不摆
  const folded = Object.entries(session.shell?.folded ?? {})
    .filter(([k, owner]) => owner === key && isBuilt(openTarget(k)[0]) && can(k) && (session.shell?.pages?.[k] ?? k) !== label)
    .map(([k]) => k)
  if (folded.length) {
    items.push({ key: '-', label: '', divider: true })
    for (const k of folded) items.push({ key: k, label: zh.name.openPage(session.shell?.pages?.[k] ?? k) })
  }
  navMenu.value = { open: true, x: ev.clientX, y: ev.clientY, items }
}

function onNavPick(key: string) {
  navMenu.value = { ...navMenu.value, open: false }
  emit('navigate', key)
}

function onNavMenuClose() {
  navMenu.value = { ...navMenu.value, open: false }
  onLeave()
}

const logo = computed(() => (session.prefs.theme === 'dark' ? logoDark : logoLight))

const groups = computed(() => (session.shell?.nav ?? [])
  .map((g) => ({ title: g.title, items: g.items.filter((i) => isBuilt(openTarget(i.key)[0])) }))
  .filter((g) => g.items.length > 0))

// 只给本厂管理员的「权限管理」摆在「设置」上方（同电脑版 nav_map.NAV_ADMIN，服务端按身份交）
const bottom = computed(() => [...(session.shell?.capped ?? []), ...(session.shell?.admin ?? []),
  ...(session.shell?.bottom ?? [])]
  .filter((i) => isBuilt(openTarget(i.key)[0])))
const links = computed(() => session.shell?.links ?? [])

/** 这一项挂的角标；图标轨上只摆卡住的（红点）与待办到点的（主色点），同电脑版 NavButton._render_badge */
function badgeOf(key: string) {
  const b = badges.items[key]
  if (!b || !b.text) return null
  if (!expanded.value && b.tone !== 'blocked' && b.tone !== 'due') return null
  return b
}

function activeKey(key: string): boolean {
  return openTarget(key)[0] === props.current
}

const initial = computed(() => (session.me?.name || session.me?.username || '').slice(0, 1))

// 头像菜单（同电脑版 sidebar 头像菜单）：账号与权限 / 更换头像 /（换过才有）恢复默认头像 / 关于 / 退出。
// 「检查更新」网页版没有（网页天然是最新的）
function onMenu({ key }: { key: string | number }) {
  menuOpen.value = false
  if (key === 'account') emit('account')
  if (key === 'avatar') emit('avatar')
  if (key === 'avatar_reset') emit('avatarReset')
  if (key === 'about') emit('about')
  if (key === 'logout') emit('logout')
}
</script>

<template>
  <div class="seat">
    <nav
      class="sidebar"
      :class="{ expanded }"
      @mouseenter="onEnter"
      @mouseleave="onLeave"
    >
      <div class="head">
        <img class="logo" :src="logo" :alt="session.shell?.vendor || ''" />
        <span class="wordmark">{{ zh.name.app }}</span>
      </div>

      <button class="search" type="button" data-tour="search" :aria-label="zh.name.search"
              :title="expanded ? undefined : zh.name.search"
              @click="emit('search')">
        <LineIcon name="search" :size="16" />
        <span class="label">{{ zh.name.search }}</span>
        <span class="caps"><kbd>Ctrl</kbd><kbd>K</kbd></span>
      </button>

      <div class="groups">
        <section v-for="g in groups" :key="g.title" class="group">
          <div v-if="g.title" class="caption"><span>{{ g.title }}</span></div>
          <button
            v-for="item in g.items"
            :key="item.key"
            type="button"
            class="item"
            :class="{ active: activeKey(item.key) }"
            :aria-label="item.label"
            :title="expanded ? undefined : item.label"
            :data-tour="`sidebar:${item.key}`"
            @click="emit('navigate', item.key)"
            @contextmenu.prevent="openNavMenu(item.key, $event)"
          >
            <LineIcon :name="item.icon" :size="18" />
            <span class="label">{{ item.label }}</span>
            <span v-if="badgeOf(item.key)" class="badge" :class="[badgeOf(item.key)!.tone, { dot: !expanded }]"
                  data-kind="data">{{ expanded ? badgeOf(item.key)!.text : '' }}</span>
          </button>
        </section>
      </div>

      <div class="foot">
        <a
          v-for="link in links"
          :key="link.key"
          class="item"
          :href="link.url"
          target="_blank"
          rel="noopener noreferrer"
          :aria-label="link.label"
          :title="expanded ? undefined : link.label"
        >
          <LineIcon :name="link.icon" :size="18" />
          <span class="label">{{ link.label }}</span>
        </a>
        <button
          v-for="item in bottom"
          :key="item.key"
          type="button"
          class="item"
          :class="{ active: activeKey(item.key) }"
          :aria-label="item.label"
          :title="expanded ? undefined : item.label"
          :data-tour="`sidebar:${item.key}`"
          @click="emit('navigate', item.key)"
          @contextmenu.prevent="openNavMenu(item.key, $event)"
        >
          <LineIcon :name="item.icon" :size="18" />
          <span class="label">{{ item.label }}</span>
          <span v-if="badgeOf(item.key)" class="badge" :class="[badgeOf(item.key)!.tone, { dot: !expanded }]"
                data-kind="data">{{ expanded ? badgeOf(item.key)!.text : '' }}</span>
        </button>

        <a-dropdown :trigger="['click']" placement="topLeft" @open-change="onMenuOpen">
          <button class="avatar" type="button" :aria-label="zh.name.avatar" data-tour="account">
            <img v-if="session.me?.avatar" class="disc photo" :src="`api/avatar?v=${avatarVersion || 0}`" alt="" />
            <span v-else class="disc">{{ initial }}</span>
            <span class="who">
              <span class="name">{{ session.me?.name }}</span>
              <span class="level">{{ session.me?.membership_label }}</span>
            </span>
          </button>
          <template #overlay>
            <a-menu @click="onMenu">
              <a-menu-item key="account">{{ zh.name.account }}</a-menu-item>
              <a-menu-item key="avatar">{{ zh.name.changeAvatar }}</a-menu-item>
              <a-menu-item v-if="session.me?.avatar" key="avatar_reset">{{ zh.name.resetAvatar }}</a-menu-item>
              <a-menu-item key="about">{{ zh.name.about }}</a-menu-item>
              <a-menu-item key="logout">{{ zh.name.logout }}</a-menu-item>
            </a-menu>
          </template>
        </a-dropdown>
      </div>
    </nav>
    <ContextMenu :open="navMenu.open" :x="navMenu.x" :y="navMenu.y" :items="navMenu.items"
                 @pick="onNavPick" @close="onNavMenuClose" />
  </div>
</template>

<style scoped>
.seat {
  position: relative;
  width: 72px;
  flex: none;
  z-index: 20;
}

.sidebar {
  position: absolute;
  inset: 0 auto 0 0;
  width: 72px;
  box-sizing: border-box;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: var(--bg-sidebar);
  overflow: hidden;
  transition: width 160ms ease;
}

.sidebar.expanded {
  width: 220px;
  border-right: 1px solid var(--border-subtle);
}

.head {
  height: 32px;
  display: flex;
  align-items: center;
  gap: 8px;
}

.logo {
  max-width: 48px;
  max-height: 32px;
  object-fit: contain;
  transition: max-width 160ms ease;
}

.expanded .logo {
  max-width: 68px;
}

.wordmark {
  font-size: 1.125rem;
  font-weight: 600;
  white-space: nowrap;
}

.label,
.wordmark,
.caps,
.who,
.caption span {
  opacity: 0;
  transition: opacity 120ms ease;
  white-space: nowrap;
}

.expanded .label,
.expanded .wordmark,
.expanded .caps,
.expanded .who,
.expanded .caption span {
  opacity: 1;
  transition-delay: 100ms;
}

.search,
.item,
.avatar {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  border: 0;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  text-align: left;
  cursor: pointer;
  text-decoration: none;
  border-radius: var(--radius-pill);
  box-sizing: border-box;
}

.search {
  height: 44px;
  padding: 0 12px;
  background: var(--bg-search);
  border: 1px solid var(--border-search);
}

.caps {
  margin-left: auto;
  display: flex;
  gap: 4px;
}

kbd {
  font: inherit;
  font-size: 0.8125rem;
  padding: 0 4px;
  border: 1px solid var(--border-subtle);
  border-radius: 4px;
  color: var(--text-hint);
}

.groups {
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
}

.group {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-bottom: 8px;
}

.caption {
  height: 24px;
  display: flex;
  align-items: center;
  font-size: 0.875rem;
  color: var(--text-hint);
  position: relative;
}

.caption::before {
  content: "";
  position: absolute;
  left: 12px;
  right: 12px;
  top: 50%;
  border-top: 1px solid var(--border-subtle);
  transition: opacity 120ms ease;
}

.expanded .caption::before {
  opacity: 0;
}

.item {
  position: relative;
  height: 48px;
  padding: 0 10px;
}

/* 角标（同电脑版 QLabel#navBadge）：展开时是一枚小签，图标轨上是图标右上角一个点 */
.badge {
  margin-left: auto;
  flex: none;
  padding: 0 6px;
  border-radius: 8px;
  background: var(--bg-badge);
  color: var(--text-hint);
  font-size: 0.8125rem;
  line-height: 1.5;
  white-space: nowrap;
}

.badge.blocked {
  color: var(--state-error);
}

.badge.due {
  color: var(--accent-primary);
}

.badge.dot {
  position: absolute;
  top: 10px;
  left: 30px;
  width: 8px;
  height: 8px;
  padding: 0;
  border-radius: 4px;
  background: var(--state-error);
}

.badge.dot.due {
  background: var(--accent-primary);
}

.item:hover,
.search:hover,
.avatar:hover {
  background: var(--bg-navHover);
}

.item.active {
  background: var(--bg-navActive);
  color: var(--accent-primary);
}

.foot {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.avatar {
  height: 56px;
  padding: 0 4px;
}

.disc {
  flex: none;
  width: 40px;
  height: 40px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--accent-soft);
  color: var(--accent-primary);
  font-weight: 600;
  font-size: 1.0625rem;
}

.disc.photo {
  object-fit: cover;
  background: transparent;
}

.who {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
  overflow: hidden;
}

.name {
  color: var(--text-primary);
  font-size: 0.9375rem;
  overflow: hidden;
  text-overflow: ellipsis;
}

.level {
  color: var(--text-hint);
  font-size: 0.8125rem;
}
</style>
