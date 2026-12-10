<!-- 表单页（2026-10-26 网页版第 2 期），照电脑版 activity/form_activity.py + form_flow.py + ui/widgets/chat_form.FormCard：
     地址 #/form?form_key=contract&order_id=N（电脑版的参数名 form 也认）；没点名哪一单时服务端按库里最新录入的那一单预填并说出来。
     一张表单长什么样、怎么存草稿 / 确认 / 出单据见 components/FormCard.vue。
     2026-11-05 网页版对齐电脑版：表单一张张叠在这一页上（同电脑版那一栏卡片），开着的那几张与填了一半的值放在页面之外
     （pages/formState.ts）——换页再回来还是原样，出单据的那一趟人换了页结果照样收得到；
     为另一单开同一种表单另开一张摆在最下面，为同一单（或没点名哪一单）再开就把开着的那张滚出来（同电脑版 apply_params；
     已经锁住了的那张不算开着，另开一张）；地址上没点名哪种表单、这一页又已经开着几张时只是回到这一页。
     改过没存成草稿的值在关标签页 / 刷新之前由浏览器问一句（formState 里的 beforeunload）；换了人整份清掉。 -->
<script setup lang="ts">
import { computed, nextTick, onMounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import FormCard from '../components/FormCard.vue'
import { zh } from '../locale/zh-CN'
import { addCard, ensureOwner, formState, openCardFor } from './formState'

const route = useRoute()

const named = computed(() => !!(route.query.form_key || route.query.form))
const formKey = computed(() => String(route.query.form_key || route.query.form || 'contract'))
const orderId = computed(() => {
  const n = Number(route.query.order_id)
  return Number.isInteger(n) && n > 0 ? n : null
})

function scrollTo(id: number) {
  void nextTick(() => {
    document.querySelector<HTMLElement>(`[data-form-card="${id}"]`)?.scrollIntoView({ block: 'start' })
  })
}

/** 地址点名了哪一张：开着就滚过去，没开着就另开一张；没点名而这一页已经开着几张时只是回到这一页 */
function openFromRoute() {
  ensureOwner()
  if (!named.value && formState.cards.length) return
  const card = openCardFor(formKey.value, orderId.value) ?? addCard(formKey.value, orderId.value)
  scrollTo(card.id)
}

watch(() => [route.name, formKey.value, orderId.value, named.value] as const, () => {
  if (route.name === 'form') openFromRoute()
})
onMounted(openFromRoute)
</script>

<template>
  <div class="page-root form-page">
    <header class="head">
      <h1 class="page-title">{{ zh.name.form }}</h1>
    </header>
    <div class="scroll">
      <FormCard v-for="c in formState.cards" :key="c.id" :entry="c" />
    </div>
  </div>
</template>

<style scoped>
.form-page {
  height: 100%;
  box-sizing: border-box;
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.head {
  display: flex;
  align-items: center;
}

.page-title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
}

.scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
</style>
