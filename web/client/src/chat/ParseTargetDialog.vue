<!-- 「解析入库 · 挂到哪一单」（2026-10-27 网页版第 4 期），照电脑版 ui/widgets/parse_target_dialog.py：
     文件名与判读（数据）、「挂到哪一单」：当前锁定的这一单（资源页开着的那个文件夹，有才摆、缺省选它）/ 挂到已有的一单（下拉）/ 先不挂单
     （没有当前单时缺省它——绝不替人挑一个已有的单）。「开始解析」/「取消」；取消 = 这份文件没有动。 -->
<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, errorText } from '../api'
import { zh } from '../locale/zh-CN'
import type { ParseChoice } from './chatState'

const props = defineProps<{ open: boolean; name: string; detail: string; current: number | null }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'pick', choice: ParseChoice): void }>()

interface Targets {
  orders: { id: number; label: string }[]
  current: { order_id: number; order_no: string; project: string } | null
}

const targets = ref<Targets>({ orders: [], current: null })
const where = ref<'current' | 'pick' | 'none'>('none')
const picked = ref<number | null>(null)
const why = ref('')

watch(() => props.open, async (open) => {
  if (!open) return
  why.value = ''
  where.value = 'none'
  picked.value = null
  try {
    const q = props.current !== null ? `?current=${props.current}` : ''
    targets.value = await api<Targets>(`chat/parse-targets${q}`)
    if (targets.value.current) where.value = 'current'
    picked.value = targets.value.orders[0]?.id ?? null
  } catch (err) {
    targets.value = { orders: [], current: null }
    why.value = errorText(err)
  }
}, { immediate: true })

function onPickOrder(v: number) {
  picked.value = v
  where.value = 'pick'
}

function ok() {
  if (where.value === 'current' && targets.value.current) {
    emit('pick', { where: 'current', orderId: targets.value.current.order_id })
  } else if (where.value === 'pick' && picked.value !== null) {
    emit('pick', { where: 'pick', orderId: picked.value })
  } else {
    emit('pick', { where: 'none', orderId: null })
  }
}
</script>

<template>
  <a-modal :open="open" :title="zh.name.parseIn" :width="520" :ok-text="zh.name.startParse" :cancel-text="zh.name.cancel"
           destroy-on-close @ok="ok" @cancel="emit('close')">
    <p class="file" data-kind="data">{{ name }}</p>
    <p v-if="detail" class="detail" data-kind="data">{{ detail }}</p>
    <p class="caption">{{ zh.name.attachTo }}</p>
    <a-radio-group v-model:value="where" class="choices">
      <a-radio v-if="targets.current" value="current">
        {{ zh.data.currentOrderOpt(targets.current.order_no, targets.current.project) }}
      </a-radio>
      <a-radio value="pick" :disabled="!targets.orders.length">{{ zh.name.attachPick }}</a-radio>
      <a-select class="orders" :value="targets.orders.length ? picked : undefined" :disabled="!targets.orders.length"
                :placeholder="zh.data.noOrdersOpt" show-search option-filter-prop="label"
                :options="targets.orders.map((o) => ({ value: o.id, label: o.label }))"
                @change="(v: number) => onPickOrder(v)" />
      <a-radio value="none">{{ zh.name.attachNone }}</a-radio>
    </a-radio-group>
    <p v-if="why" class="why" data-kind="data">{{ why }}</p>
  </a-modal>
</template>

<style scoped>
.file {
  margin: 0 0 4px;
  font-weight: 600;
  word-break: break-all;
}

.detail {
  margin: 0 0 12px;
  color: var(--text-secondary);
}

.caption {
  margin: 0 0 6px;
}

.choices {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.orders {
  width: 100%;
}

.why {
  margin: 8px 0 0;
  color: var(--state-error);
}
</style>
