<!-- 登录（2026-10-26 网页版第 0 期）：公司账号与密码交给网页版服务端，由它转给账号服务、用本厂密钥验签。
     占位只写字段名（铁律 12）；没登上就照服务端回的原因说一句（「账号或密码不对」「账号已停用」「你的账号不属于这家公司」…）。 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import { errorText } from '../api'
import { zh } from '../locale/zh-CN'
import { login, session } from '../session'
import logoLight from '../../../../ui/assets/logo_light.png'
import logoDark from '../../../../ui/assets/logo_dark.png'

const username = ref('')
const password = ref('')
const busy = ref(false)
const result = ref('')
const logo = computed(() => (session.prefs.theme === 'dark' ? logoDark : logoLight))

async function submit() {
  if (busy.value) return
  busy.value = true
  result.value = ''
  try {
    await login(username.value.trim(), password.value)
  } catch (err) {
    result.value = errorText(err)
  } finally {
    busy.value = false
    password.value = ''
  }
}
</script>

<template>
  <div class="page-root login">
    <form class="card panel" @submit.prevent="submit">
      <img class="logo" :src="logo" alt="" />
      <h1 class="title">{{ zh.name.app }}</h1>
      <a-input v-model:value="username" size="large" :placeholder="zh.ph.username" :aria-label="zh.name.username"
               autocomplete="username" />
      <a-input-password v-model:value="password" size="large" :placeholder="zh.ph.password"
                        :aria-label="zh.name.password" autocomplete="current-password" />
      <a-button type="primary" size="large" html-type="submit" block :loading="busy">{{ zh.name.login }}</a-button>
      <div class="result-line bad" role="status">{{ result }}</div>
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
