<!-- 设置（2026-10-26 网页版第 0 期）：电脑版设置页里网页版用得上的三组——账号与权限、外观、关于。
     - 账号与权限：那几行由服务端照电脑版 _account_rows 的措辞拼好（数据）；「刷新配置」马上向账号服务换一张令牌、「登出」；
     - 外观：主题两种、字号四档（与电脑版一样），按人存在服务端，改完当场生效；
     - 关于：软件、数据库、CAD 通道三框（服务端给）。电脑版的「模型」「CAD 通道」「高级」几组到对应那一期再做，
       「维护权限」第 1 期做；眼睛那一格网页版没有。
     地址里 ?focus=about / account / appearance / model 直接落到那一组（同电脑版 apply_params 的 focus）。
     第 8 期：「模型」那一组（运行模式、两段模型、key 配没配、公司数据库、云存储与待上云、文件缓存；字由服务端照
     bll/widgets/model_text 给，网页上不摆主机、库名、桶名与 key 的字）；「清理缓存」只给管理员（服务器上一家公司共用那一份）；
     外观里「新手引导：重新看一遍」（同电脑版）。左边那条二级导航是新手引导「nav」那两步的锚。
     第 6 期在这里做的「价目表」那一组 2026-12-04 挪回报价页「价目表」那一段（同电脑版 settings_activity `_PRICE_MOVED`）：
     老的 ?focus=prices&tab=… 转到报价页 ?focus=prices&tab=…（router.replace，不另记一格历史）。
     2026-11-26：账号那一组多「修改密码」（components/ChangePasswordDialog.vue，同电脑版设置页那一扇）；现在的密码是统一的初始密码时
     那几行里多一行「密码」（服务端 account_rows 拼），改好了跟着没。 -->
<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorText } from '../api'
import { zh } from '../locale/zh-CN'
import { router } from '../router'
import { can, changePassword, logout, refreshAccount, savePrefs, session } from '../session'
import { restartTour } from '../shell/tour'
import type { AboutSection } from '../types'
import ChangePasswordDialog from '../components/ChangePasswordDialog.vue'
import type { PasswordBody } from '../components/ChangePasswordDialog.vue'

const route = useRoute()
// 「模型」那一组按岗位摆（2026-11-02，settings.model，session.can）；账号、外观、关于谁都收不走
const SECTIONS = computed(() => [
  { key: 'account', label: zh.name.account },
  ...(can('settings.model') ? [{ key: 'model', label: zh.name.model }] : []),
  { key: 'appearance', label: zh.name.appearance },
  { key: 'about', label: zh.name.about },
])
/** 「价目表」那一组 2026-12-04 挪回报价页（同电脑版 settings_activity `_PRICE_MOVED`）：老调用的 focus 转过去 */
const PRICE_MOVED = 'prices'
const current = ref('account')
const result = ref('')
const bad = ref(false)
const busy = ref(false)
const about = ref<AboutSection[]>([])

// 「模型」那一组（第 8 期）：放在 focus 那个 immediate 的 watch 之前——带着 ?focus=model 进门时它第一下就要读
interface ModelPayload {
  rows: [string, string][]
  cache: string
  can_clear: boolean
}

const model = ref<ModelPayload | null>(null)
const cacheSaid = ref('')

function pick(key: string) {
  current.value = SECTIONS.value.some((s) => s.key === key) ? key : 'account'
  result.value = ''
  if (current.value === 'about') void loadAbout()
  if (current.value === 'model') void loadModel()
}

watch(() => route.query.focus, (focus) => {
  if (String(focus || '') === PRICE_MOVED) {
    void router.replace({ name: 'pricing', query: { focus: 'prices', tab: String(route.query.tab || '') } })
    return
  }
  pick(String(focus || 'account'))
}, { immediate: true })

async function loadAbout() {
  try {
    about.value = (await api<{ sections: AboutSection[] }>('about')).sections
  } catch (err) {
    about.value = []
    say(errorText(err), true)
  }
}

// ---- 模型（第 8 期） ----

async function loadModel() {
  try {
    model.value = await api<ModelPayload>('settings/model')
  } catch (err) {
    model.value = null
    say(errorText(err), true)
  }
}

async function onClearCache() {
  busy.value = true
  try {
    const got = await api<{ said: string; cache: string }>('settings/cache/clear', { method: 'POST' })
    if (model.value) model.value.cache = got.cache
    cacheSaid.value = got.said
  } catch (err) {
    say(errorText(err), true)
  } finally {
    busy.value = false
  }
}

async function onRestartTour() {
  try {
    await restartTour()
  } catch (err) {
    say(errorText(err), true)
  }
}

function say(text: string, isBad = false) {
  result.value = text
  bad.value = isBad
}

async function onRefresh() {
  busy.value = true
  try {
    await refreshAccount()
    say(zh.result.refreshed)
  } catch (err) {
    say(errorText(err), true)
  } finally {
    busy.value = false
  }
}

// ---- 修改密码（2026-11-26，同电脑版设置页「修改密码…」） ----

const pw = ref({ open: false, busy: false, said: '' })
const pwTexts = computed(() => session.me?.password ?? null)

function openPassword() {
  pw.value = { open: true, busy: false, said: '' }
}

async function submitPassword(body: PasswordBody) {
  pw.value = { ...pw.value, busy: true, said: pwTexts.value?.busy ?? '' }
  try {
    const said = await changePassword(body.old, body.new, body.again)
    pw.value = { open: false, busy: false, said: '' }
    say(said)
  } catch (err) {
    pw.value = { ...pw.value, busy: false, said: errorText(err) }
  }
}

async function onTheme(value: string) {
  try {
    await savePrefs({ theme: value === 'dark' ? 'dark' : 'light' })
  } catch (err) {
    say(errorText(err), true)
  }
}

async function onScale(value: number) {
  try {
    await savePrefs({ font_scale: value })
  } catch (err) {
    say(errorText(err), true)
  }
}

/** 字体（2026-11-05 对齐电脑版设置页「字体」那一格）：选项由服务端交（跟随系统 + 电脑版那几种） */
async function onFontFamily(value: string) {
  try {
    await savePrefs({ font_family: String(value ?? '') })
  } catch (err) {
    say(errorText(err), true)
  }
}

const rows = computed(() => session.me?.rows ?? [])

onMounted(() => {
  if (current.value === 'about' && about.value.length === 0) void loadAbout()
})

watch(current, () => { cacheSaid.value = '' })
</script>

<template>
  <div class="page-root settings">
    <nav class="rail panel" data-tour="nav">
      <button
        v-for="s in SECTIONS"
        :key="s.key"
        type="button"
        class="rail-item"
        :class="{ on: s.key === current }"
        @click="pick(s.key)"
      >{{ s.label }}</button>
    </nav>

    <section class="body panel">
      <template v-if="current === 'account'">
        <h2 class="section-title">{{ zh.name.account }}</h2>
        <dl class="data-rows">
          <template v-for="[label, value] in rows" :key="label">
            <dt>{{ label }}</dt>
            <dd>{{ value || zh.data.notProvided }}</dd>
          </template>
        </dl>
        <div class="actions">
          <a-button :loading="busy" @click="onRefresh">{{ zh.name.refreshAccount }}</a-button>
          <a-button @click="logout">{{ zh.name.signOut }}</a-button>
          <a-button v-if="pwTexts" @click="openPassword">{{ pwTexts.title }}</a-button>
        </div>
        <ChangePasswordDialog :open="pw.open" :texts="pwTexts" :busy="pw.busy" :said="pw.said"
                              @submit="submitPassword" @close="pw.open = false" />
      </template>

      <template v-else-if="current === 'model'">
        <h2 class="section-title">{{ zh.name.model }}</h2>
        <dl v-if="model" class="data-rows">
          <template v-for="[label, value] in model.rows" :key="label">
            <dt>{{ label }}</dt>
            <dd data-kind="data">{{ value || zh.data.notProvided }}</dd>
          </template>
          <dt>{{ zh.name.fileCache }}</dt>
          <dd>
            <span data-kind="data">{{ model.cache }}{{ cacheSaid ? `　${cacheSaid}` : '' }}</span>
            <a-button v-if="model.can_clear" class="inline-btn" :loading="busy" @click="onClearCache">{{ zh.name.clearCache }}</a-button>
          </dd>
        </dl>
        <div class="actions">
          <a-button :loading="busy" @click="onRefresh">{{ zh.name.refreshAccount }}</a-button>
        </div>
      </template>

      <template v-else-if="current === 'appearance'">
        <h2 class="section-title">{{ zh.name.appearance }}</h2>
        <dl class="data-rows">
          <dt>{{ zh.name.theme }}</dt>
          <dd>
            <a-radio-group :value="session.prefs.theme" @change="(e: any) => onTheme(e.target.value)">
              <a-radio-button v-for="t in session.prefs.themes" :key="t.value" :value="t.value">{{ t.label }}</a-radio-button>
            </a-radio-group>
          </dd>
          <dt>{{ zh.name.fontScale }}</dt>
          <dd>
            <a-radio-group :value="session.prefs.font_scale" @change="(e: any) => onScale(e.target.value)">
              <a-radio-button v-for="f in session.prefs.font_scales" :key="f.value" :value="f.value">{{ f.label }}</a-radio-button>
            </a-radio-group>
          </dd>
          <template v-if="session.prefs.font_families.length">
            <dt>{{ zh.name.fontFamily }}</dt>
            <dd>
              <a-select class="font-select" :value="session.prefs.font_family" :aria-label="zh.name.fontFamily"
                        :options="session.prefs.font_families.map((f) => ({ label: f.label, value: f.value }))"
                        @change="(v: unknown) => onFontFamily(String(v ?? ''))" />
            </dd>
          </template>
          <dt>{{ zh.name.tour }}</dt>
          <dd><a-button @click="onRestartTour">{{ zh.name.tourAgain }}</a-button></dd>
        </dl>
      </template>

      <template v-else>
        <h2 class="section-title">{{ zh.name.about }}</h2>
        <div v-for="s in about" :key="s.key" class="about-box">
          <h3 class="box-title">{{ s.title }}</h3>
          <dl class="data-rows">
            <template v-for="[label, value] in s.rows" :key="label">
              <dt>{{ label }}</dt>
              <dd>{{ value || zh.data.notProvided }}</dd>
            </template>
          </dl>
        </div>
      </template>

      <div class="result-line" :class="{ bad }" role="status">{{ result }}</div>
    </section>
  </div>
</template>

<style scoped>
.settings {
  height: 100%;
  box-sizing: border-box;
  padding: 24px;
  display: flex;
  gap: 16px;
  align-items: flex-start;
}

.rail {
  width: 200px;
  flex: none;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.rail-item {
  border: 0;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  text-align: left;
  padding: 10px 12px;
  border-radius: var(--radius-button);
  cursor: pointer;
}

.rail-item:hover {
  background: var(--bg-hover);
}

.rail-item.on {
  background: var(--bg-active);
  color: var(--accent-primary);
}

.body {
  flex: 1;
  min-width: 0;
  padding: 20px 24px;
}

.actions {
  display: flex;
  gap: 10px;
  margin-top: 20px;
}

.inline-btn {
  margin-left: 12px;
}

.font-select {
  min-width: 220px;
}

.about-box + .about-box {
  margin-top: 20px;
}

.box-title {
  margin: 0 0 8px;
  font-size: 1rem;
  font-weight: 600;
}

.result-line {
  margin-top: 16px;
}

</style>
