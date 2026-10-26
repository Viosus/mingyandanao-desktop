<!-- 网页版的外壳（2026-10-26 网页版第 0 期），照电脑版 activity/main_window.py 的结构：左侧边栏 + 工作区 + 底部细状态条。
     不做的（用户 2026-10-26 排除）：小眼睛、页签 / 分屏 / 拖出窗口；浏览器自己的地址栏与标签页顶替电脑版的标题栏。
     明言AI 的右半边开关等明言AI 那一期做好再摆（没做好的东西不摆出来）。
     Ctrl+K（Mac 上 Cmd+K）开快速跳转；返回圆钮只在应用内有得回时露出来。
     按钮上两个汉字不让 antd 自己插空格（「登 录」）：电脑版的键上没有，字也不该变。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import zhCN from 'ant-design-vue/es/locale/zh_CN'
import LoginPage from './pages/LoginPage.vue'
import AppSidebar from './shell/AppSidebar.vue'
import BackFab from './shell/BackFab.vue'
import FooterBar from './shell/FooterBar.vue'
import QuickSwitcher from './shell/QuickSwitcher.vue'
import TodoReminder from './shell/TodoReminder.vue'
import { refreshBadges } from './shell/badges'
import { canGoBack, firstBuiltPage, go, goBack, router, trail } from './router'
import { logout, session } from './session'
import { antTheme } from './theme/antTheme'
import type { SearchHit } from './types'

const route = useRoute()
const switcherOpen = ref(false)
const tick = ref(0)

const themeConfig = computed(() => antTheme(session.prefs.theme, session.prefs.font_scale))
const currentKey = computed(() => String(route.name || ''))
const showBack = computed(() => trail.value.length > 1 && canGoBack())

function landOnFirstPage() {
  if (!session.me || !session.shell) return
  if (route.name === 'root') {
    const first = firstBuiltPage()
    if (first) void router.replace({ name: first })
  }
}

watch(() => [session.me, session.shell, route.name], landOnFirstPage, { immediate: true })
watch(() => route.fullPath, () => {
  tick.value += 1
  if (session.me) void refreshBadges()
})
watch(() => session.me, (me) => { if (me) void refreshBadges() })

const BADGE_EVERY_MS = 60 * 1000
let badgeTimer: number | undefined

function onKey(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && session.me) {
    event.preventDefault()
    switcherOpen.value = true
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKey)
  badgeTimer = window.setInterval(() => { if (session.me && !document.hidden) void refreshBadges() }, BADGE_EVERY_MS)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  window.clearInterval(badgeTimer)
})

function onPick(hit: SearchHit) {
  switcherOpen.value = false
  go(hit.page, hit.params)
}
</script>

<template>
  <a-config-provider :theme="themeConfig" :locale="zhCN" :auto-insert-space-in-button="false">
    <div v-if="!session.ready" class="blank" />
    <LoginPage v-else-if="!session.me" />
    <div v-else class="app">
      <AppSidebar
        :current="currentKey"
        @navigate="(key: string) => go(key)"
        @search="switcherOpen = true"
        @about="go('about')"
        @logout="logout"
      />
      <div class="column">
        <main class="work">
          <router-view />
          <BackFab :visible="showBack" @back="goBack" />
          <TodoReminder />
        </main>
        <FooterBar :tick="tick" @alarm="go('settings', { focus: 'account' })" />
      </div>
      <QuickSwitcher :open="switcherOpen" @close="switcherOpen = false" @pick="onPick" />
    </div>
  </a-config-provider>
</template>

<style scoped>
.blank {
  height: 100%;
  background: var(--bg-app);
}

.app {
  height: 100%;
  display: flex;
  min-width: 1200px;
}

.column {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.work {
  flex: 1;
  min-height: 0;
  position: relative;
  overflow: auto;
  background: var(--bg-work);
  border-top-left-radius: var(--radius-panel);
}
</style>
