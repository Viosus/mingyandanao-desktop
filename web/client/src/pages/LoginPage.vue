<!-- 登录（2026-10-26 网页版第 0 期）：公司账号与密码交给网页版服务端，由它转给账号服务、用那一家的密钥验签。
     只有一个网址、按账号进各自的库（2026-11-08）：能进几家网页版的号先摆那几家（名字是数据），点哪家就进哪家。
     占位只写字段名（铁律 12）；没登上就照服务端回的原因说一句（「账号或密码不对」「账号已停用」「你的账号所属的公司还没开通网页版」…）。 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import { errorText } from '../api'
import { zh } from '../locale/zh-CN'
import { login, session } from '../session'
import type { CompanyChoice } from '../session'
import logoLight from '../../../../ui/assets/logo_light.png'
import logoDark from '../../../../ui/assets/logo_dark.png'

const username = ref('')
const password = ref('')
const busy = ref(false)
const result = ref('')
/** 这个号能进的那几家（还没挑）；空 = 没有要挑的 */
const choices = ref<CompanyChoice[]>([])
const logo = computed(() => (session.prefs.theme === 'dark' ? logoDark : logoLight))

async function submit(company = '') {
  if (busy.value) return
  busy.value = true
  result.value = ''
  let keep = false
  try {
    const found = await login(username.value.trim(), password.value, company)
    if (found && found.length) {
      // 要先挑一家：口令留在框里，点哪家就带着它再登一次
      choices.value = found
      result.value = zh.result.companiesFor(found.length)
      keep = true
    } else {
      choices.value = []
    }
  } catch (err) {
    choices.value = []
    result.value = errorText(err)
  } finally {
    busy.value = false
    if (!keep) password.value = ''
  }
}

/** 改了账号或口令，上一次交回的那几家就不算数了 */
function edited() {
  if (choices.value.length) {
    choices.value = []
    result.value = ''
  }
}
</script>

<template>
  <div class="page-root login">
    <form class="card panel" @submit.prevent="submit()">
      <img class="logo" :src="logo" alt="" />
      <h1 class="title">{{ zh.name.app }}</h1>
      <a-input v-model:value="username" size="large" :placeholder="zh.ph.username" :aria-label="zh.name.username"
               autocomplete="username" @input="edited" />
      <a-input-password v-model:value="password" size="large" :placeholder="zh.ph.password"
                        :aria-label="zh.name.password" autocomplete="current-password" @input="edited" />
      <template v-if="choices.length">
        <div class="result-line" role="status">{{ result }}</div>
        <a-button v-for="(c, i) in choices" :key="c.company" :type="i === 0 ? 'primary' : 'default'" size="large"
                  block :loading="busy" @click="submit(c.company)">{{ c.name }}</a-button>
      </template>
      <template v-else>
        <a-button type="primary" size="large" html-type="submit" block :loading="busy">{{ zh.name.login }}</a-button>
        <div class="result-line bad" role="status">{{ result }}</div>
      </template>
    </form>
  </div>
</template>

<style scoped>
.login {
  height: 100%;
  display: grid;
  place-items: center;
}

.card {
  width: min(380px, 90vw);
  padding: 32px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.logo {
  height: 56px;
  object-fit: contain;
}

.title {
  margin: 0 0 8px;
  text-align: center;
  font-size: 1.375rem;
  font-weight: 600;
}
</style>
