<!-- 网页版的外壳（2026-10-26 网页版第 0 期），照电脑版 activity/main_window.py 的结构：左侧边栏 + 工作区 + 底部细状态条。
     不做的（用户 2026-10-26 排除）：小眼睛、页签 / 分屏 / 拖出窗口；浏览器自己的地址栏与标签页顶替电脑版的标题栏。
     明言AI（第 4 期）：右半边 AI 栏（同电脑版五五分；开关在底栏最右边那颗「明言AI」），侧栏点「明言AI」是整页那一种；
     明言AI 要跳页时对话留在右边（chat/chatState.ts 的 navigate）；人从整页明言AI 点侧栏去别处，AI 栏跟着收（同电脑版）。
     Ctrl+K（Mac 上 Cmd+K）开快速跳转；返回圆钮只在应用内有得回时露出来。
     右半边 AI 栏与工作区之间那条缝能拖（2026-11-05 对齐电脑版 QSplitter：工作区至少 600、AI 栏至少 320，同 main_window
     `_WORK_MIN_W` / `_CHAT_MIN_W`）；拖到哪儿按人记在这台浏览器上（localStorage，存不了就算了）。
     新手引导（第 8 期，shell/tour.ts）：登录之后首页摆好 400ms 再判要不要认门（同电脑版 main._first_enter）；
     每换一页、右半边明言AI 打开都告诉它一声；认门那一圈期间侧栏按住展开。
     按钮上两个汉字不让 antd 自己插空格（「登 录」）：电脑版的键上没有，字也不该变。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import zhCN from 'ant-design-vue/es/locale/zh_CN'
import LoginPage from './pages/LoginPage.vue'
import AppSidebar from './shell/AppSidebar.vue'
import ChatPanel from './chat/ChatPanel.vue'
import { chat } from './chat/chatState'
import BackFab from './shell/BackFab.vue'
import FooterBar from './shell/FooterBar.vue'
import GlobalDialogs from './components/GlobalDialogs.vue'
import QuickSwitcher from './shell/QuickSwitcher.vue'
import TodoReminder from './shell/TodoReminder.vue'
import TourGuide from './shell/TourGuide.vue'
import { loadTour, onPageShown, resetTour, startIfFirstRun, tour } from './shell/tour'
import { refreshBadges } from './shell/badges'
import { notice } from './shell/notice'
import { api, errorText } from './api'
import { canGoBack, firstBuiltPage, go, goBack, router, trail } from './router'
import { isBuilt } from './pages/registry'
import { can, fontStack, logout, session } from './session'
import { antTheme } from './theme/antTheme'
import type { SearchHit } from './types'

const route = useRoute()
const switcherOpen = ref(false)
const tick = ref(0)

const themeConfig = computed(() => {
  const base = antTheme(session.prefs.theme, session.prefs.font_scale)
  // 设置「外观」里选了字体（2026-11-05 对齐电脑版）：antd 那些组件跟着换；跟随系统 = 原来那一串
  return { ...base, token: { ...base.token, fontFamily: fontStack(session.prefs.font_family) } }
})
const currentKey = computed(() => String(route.name || ''))
// 岗位用不了「明言AI」（2026-11-02，session.can）：底栏那颗键、右半边 AI 栏、首页的会话框都不摆
const aiName = computed(() => (isBuilt('chat') && can('chat') ? session.shell?.ai_name || session.shell?.pages?.chat || '' : ''))
/** 右半边 AI 栏露着没有（整页明言AI 时不摆这一栏） */
const aiShown = computed(() => isBuilt('chat') && can('chat') && chat.panelOpen && currentKey.value !== 'chat')

/** 侧栏点一页：从整页明言AI 点去别处，AI 栏跟着收（同电脑版「人从明言AI 页点去别处 AI 栏跟着收」） */
function onNavigate(key: string) {
  if (currentKey.value === 'chat') chat.panelOpen = false
  go(key)
}

/** 底栏那颗「明言AI」：开 / 收右半边；整页明言AI 时点它回到底下那一页 */
function toggleAi() {
  if (currentKey.value === 'chat') {
    chat.panelOpen = false
    if (canGoBack()) goBack()
    else {
      const first = firstBuiltPage()
      if (first && first !== 'chat') void router.push({ name: first })
    }
    return
  }
  chat.panelOpen = !chat.panelOpen
}
const showBack = computed(() => trail.value.length > 1 && canGoBack())

// ---- 右半边 AI 栏的宽（拖中间那条缝；同电脑版 QSplitter） ----

/** 工作区、AI 栏最窄多少（像素，同电脑版 main_window `_WORK_MIN_W` / `_CHAT_MIN_W`）、那条缝多宽（`_PANEL_GAP`） */
const WORK_MIN_PX = 600
const CHAT_MIN_PX = 320
const DIVIDER_PX = 8
/** AI 栏占这一栏多宽（0～1）；缺省五五分 */
const AI_RATIO_DEFAULT = 0.5
const aiRatio = ref(AI_RATIO_DEFAULT)
const splitEl = ref<HTMLElement | null>(null)
const resizing = ref(false)

function ratioKey(): string {
  const me = session.me
  return me ? `brain-web.ai-ratio:${me.company || ''}|${me.username}` : ''
}

function loadRatio() {
  aiRatio.value = AI_RATIO_DEFAULT
  const key = ratioKey()
  if (!key) return
  try {
    const n = Number(localStorage.getItem(key))
    if (Number.isFinite(n) && n > 0.05 && n < 0.95) aiRatio.value = n
  } catch {
    // 本机存不了 / 读不出就是五五分
  }
}

function saveRatio() {
  const key = ratioKey()
  if (!key) return
  try {
    localStorage.setItem(key, String(Math.round(aiRatio.value * 10000) / 10000))
  } catch {
    // 存不了就算了：下次照五五分
  }
}

watch(() => session.me?.username, loadRatio, { immediate: true })

function ratioAt(clientX: number): number | null {
  const box = splitEl.value?.getBoundingClientRect()
  if (!box || box.width <= 0) return null
  const room = box.width - DIVIDER_PX
  const chatW = Math.min(Math.max(box.right - clientX - DIVIDER_PX / 2, CHAT_MIN_PX), Math.max(CHAT_MIN_PX, room - WORK_MIN_PX))
  return chatW / box.width
}

function onDividerDown(ev: PointerEvent) {
  if (ev.button !== 0) return
  ev.preventDefault()
  resizing.value = true
  ;(ev.currentTarget as HTMLElement).setPointerCapture?.(ev.pointerId)
}

function onDividerMove(ev: PointerEvent) {
  if (!resizing.value) return
  const r = ratioAt(ev.clientX)
  if (r !== null) aiRatio.value = r
}

function onDividerUp(ev: PointerEvent) {
  if (!resizing.value) return
  resizing.value = false
  ;(ev.currentTarget as HTMLElement).releasePointerCapture?.(ev.pointerId)
  saveRatio()
}

const aiSideStyle = computed(() => ({ width: `${(aiRatio.value * 100).toFixed(3)}%` }))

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

// ---- 新手引导 ----

/** 登录之后首页摆好多久再判要不要认门（同电脑版 main._first_enter 的 400 毫秒） */
const TOUR_START_MS = 400

watch(() => session.me?.username, (name) => {
  resetTour()
  if (name) void loadTour()
}, { immediate: true })

watch(() => [tour.data, currentKey.value] as const, ([data, key]) => {
  if (!data || !key || key === 'root' || !isBuilt(key)) return
  onPageShown(key)
  if (!tour.checked) window.setTimeout(startIfFirstRun, TOUR_START_MS)
})

watch(aiShown, (shown) => { if (shown && tour.data) onPageShown('chat') })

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

// ---- 头像（同电脑版 MainWindow._change_avatar / _reset_avatar：结果一句写底栏） ----

const avatarInput = ref<HTMLInputElement | null>(null)
const avatarVersion = ref(0)

function pickAvatar() {
  avatarInput.value?.click()
}

async function onAvatarFile(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const got = await api<{ result: string }>('avatar', { method: 'PUT', body: file })
    if (session.me) session.me.avatar = true
    avatarVersion.value += 1
    notice(got.result)
  } catch (err) {
    notice(errorText(err))
  }
}

async function resetAvatar() {
  try {
    const got = await api<{ result: string }>('avatar', { method: 'DELETE' })
    if (session.me) session.me.avatar = false
    avatarVersion.value += 1
    notice(got.result)
  } catch (err) {
    notice(errorText(err))
  }
}

function onPick(hit: SearchHit) {
  switcherOpen.value = false
  go(hit.page, hit.params)
}
</script>

<template>
  <a-config-provider :theme="themeConfig" :locale="zhCN" :auto-insert-space-in-button="false">
    <div v-if="!session.ready" class="blank" />
    <LoginPage v-else-if="!session.me" />
    <div v-else class="app" :class="{ resizing }">
      <AppSidebar
        :current="currentKey"
        :avatar-version="avatarVersion"
        :hold="tour.holdSidebar"
        @navigate="onNavigate"
        @search="switcherOpen = true"
        @about="go('about')"
        @account="go('settings', { focus: 'account' })"
        @avatar="pickAvatar"
        @avatar-reset="resetAvatar"
        @logout="logout"
      />
      <input ref="avatarInput" class="hidden-file" type="file" accept="image/*" @change="onAvatarFile" />
      <div class="column">
        <div ref="splitEl" class="split">
          <main class="work" :class="{ half: aiShown }">
            <router-view />
            <BackFab :visible="showBack" @back="goBack" />
            <TodoReminder />
          </main>
          <div v-if="aiShown" class="divider" role="separator" aria-orientation="vertical" @pointerdown="onDividerDown"
               @pointermove="onDividerMove" @pointerup="onDividerUp" @pointercancel="onDividerUp" />
          <aside v-if="aiShown" class="ai-side" :style="aiSideStyle">
            <ChatPanel host="panel" />
          </aside>
        </div>
        <FooterBar :tick="tick" :ai-name="aiName" :ai-open="aiShown || currentKey === 'chat'"
                   :notes="session.shell?.release_notes"
                   @alarm="go('settings', { focus: 'account' })" @toggle-ai="toggleAi" />
      </div>
      <QuickSwitcher :open="switcherOpen" @close="switcherOpen = false" @pick="onPick" />
      <GlobalDialogs />
      <TourGuide />
    </div>
  </a-config-provider>
</template>

<style scoped>
.hidden-file {
  display: none;
}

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

.split {
  flex: 1;
  min-height: 0;
  display: flex;
}

.work {
  flex: 1;
  min-width: 0;
  min-height: 0;
  position: relative;
  overflow: auto;
  background: var(--bg-work);
  border-top-left-radius: var(--radius-panel);
}

/* AI 栏打开时：缺省五五分（同电脑版），中间那条缝拖得动；工作区至少 600、AI 栏至少 320（同电脑版） */
.work.half {
  flex: 1 1 0;
  min-width: 600px;
}

.divider {
  flex: none;
  width: 8px;
  cursor: col-resize;
  background: var(--bg-chrome);
  touch-action: none;
}

.divider:hover,
.app.resizing .divider {
  background: var(--accent-soft);
}

.ai-side {
  flex: none;
  min-width: 320px;
  max-width: calc(100% - 608px);
  min-height: 0;
}

.app.resizing {
  cursor: col-resize;
  user-select: none;
}
</style>
