<!-- 设置（2026-10-26 网页版第 0 期）：电脑版设置页里网页版用得上的三组——账号与权限、外观、关于。
     - 账号与权限：那几行由服务端照电脑版 _account_rows 的措辞拼好（数据）；「刷新配置」马上向账号服务换一张令牌、「登出」；
     - 外观：主题两种、字号四档（与电脑版一样），按人存在服务端，改完当场生效；
     - 关于：软件、数据库、CAD 通道三框（服务端给）。电脑版的「模型」「CAD 通道」「高级」几组到对应那一期再做，
       「维护权限」第 1 期做；眼睛那一格网页版没有。
     地址里 ?focus=about / account / appearance / model 直接落到那一组（同电脑版 apply_params 的 focus）。
     第 8 期：「模型」那一组（运行模式、两段模型、key 配没配、公司数据库、云存储与待上云、文件缓存；字由服务端照
     bll/widgets/model_text 给，网页上不摆主机、库名、桶名与 key 的字）；「清理缓存」只给管理员（服务器上一家公司共用那一份）；
     外观里「新手引导：重新看一遍」（同电脑版）。左边那条二级导航是新手引导「nav」那两步的锚。
     第 6 期：「价目表」那一组（components/PriceBooksSection.vue，同电脑版 price_books_panel）；?focus=prices&tab=items|rules 落到那一段。 -->
<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, errorText } from '../api'
import { zh } from '../locale/zh-CN'
import { logout, refreshAccount, savePrefs, session } from '../session'
import { restartTour } from '../shell/tour'
import type { AboutSection, CapsMember, CapsPayload } from '../types'
import PriceBooksSection from '../components/PriceBooksSection.vue'

const route = useRoute()
const SECTIONS = [
  { key: 'account', label: zh.name.account },
  { key: 'model', label: zh.name.model },
  { key: 'appearance', label: zh.name.appearance },
  { key: 'prices', label: zh.name.prices },
  { key: 'about', label: zh.name.about },
]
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
  current.value = SECTIONS.some((s) => s.key === key) ? key : 'account'
  result.value = ''
  if (current.value === 'about') void loadAbout()
  if (current.value === 'model') void loadModel()
}

watch(() => route.query.focus, (focus) => pick(String(focus || 'account')), { immediate: true })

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

const rows = computed(() => session.me?.rows ?? [])

// ---- 维护权限（只给管理员，同电脑版设置页那一块：列出本公司的人、勾三项、只发改过的人） ----

const capsCols = ref<string[]>([])
const capKeys = ref<string[]>([])
const members = ref<CapsMember[]>([])
const edits = ref<Record<string, string[]>>({})
const capsHint = ref('')
const capsBusy = ref(false)

function applyCaps(p: CapsPayload) {
  capsCols.value = p.columns
  capKeys.value = p.caps
  if (p.members) {
    members.value = p.members
    edits.value = Object.fromEntries(p.members.map((m) => [m.username, [...m.caps]]))
  }
  capsHint.value = p.result
}

async function listMembers() {
  capsBusy.value = true
  try {
    applyCaps(await api<CapsPayload>('caps/members'))
  } catch (err) {
    capsHint.value = errorText(err)
  } finally {
    capsBusy.value = false
  }
}

function toggleCap(username: string, cap: string, on: boolean) {
  const now = new Set(edits.value[username] ?? [])
  if (on) now.add(cap)
  else now.delete(cap)
  edits.value = { ...edits.value, [username]: capKeys.value.filter((c) => now.has(c)) }
}

async function saveCaps() {
  const changes = members.value
    .filter((m) => !m.fixed)
    .map((m) => ({ username: m.username, caps: edits.value[m.username] ?? [] }))
    .filter((c) => {
      const before = members.value.find((m) => m.username === c.username)?.caps ?? []
      return before.length !== c.caps.length || before.some((x) => !c.caps.includes(x))
    })
  capsBusy.value = true
  try {
    applyCaps(await api<CapsPayload>('caps', { method: 'POST', body: { changes } }))
  } catch (err) {
    capsHint.value = errorText(err)
  } finally {
    capsBusy.value = false
  }
}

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
        </div>
        <section v-if="session.me?.can_admin" class="caps-box">
          <div class="caps-bar">
            <span class="box-title">{{ zh.name.caps }}</span>
            <a-button :disabled="capsBusy" @click="listMembers">{{ zh.name.listMembers }}</a-button>
            <a-button type="primary" :disabled="capsBusy || !members.length" @click="saveCaps">{{ zh.name.saveCaps }}</a-button>
          </div>
          <table v-if="members.length" class="caps-table">
            <thead>
              <tr><th v-for="c in capsCols" :key="c">{{ c }}</th></tr>
            </thead>
            <tbody>
              <tr v-for="m in members" :key="m.username">
                <td data-kind="data">{{ m.username }}</td>
                <td data-kind="data">{{ m.name }}</td>
                <td data-kind="data">{{ m.membership_label }}</td>
                <td v-for="(cap, i) in capKeys" :key="cap">
                  <a-checkbox :checked="(edits[m.username] ?? []).includes(cap)" :disabled="m.fixed"
                              :aria-label="capsCols[3 + i]"
                              @change="(e: any) => toggleCap(m.username, cap, e.target.checked)" />
                </td>
              </tr>
            </tbody>
          </table>
          <div class="result-line" role="status">{{ capsHint }}</div>
        </section>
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
          <dt>{{ zh.name.tour }}</dt>
          <dd><a-button @click="onRestartTour">{{ zh.name.tourAgain }}</a-button></dd>
        </dl>
      </template>

      <template v-else-if="current === 'prices'">
        <h2 class="section-title">{{ zh.name.prices }}</h2>
        <PriceBooksSection :tab="String(route.query.tab || '')" @say="say" />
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

.caps-box {
  margin-top: 24px;
}

.caps-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.caps-table {
  border-collapse: collapse;
  width: 100%;
}

.caps-table th {
  text-align: left;
  color: var(--text-secondary);
  font-weight: 600;
  padding: 6px 10px;
  border-bottom: 1px solid var(--border-subtle);
}

.caps-table td {
  padding: 4px 10px;
  border-bottom: 1px solid var(--border-subtle);
}
</style>
