<!-- 挑一家客户（关联客户用，2026-10-26 网页版第 1 期），照电脑版 ui/widgets/brain/customer_pick_dialog.CustomerPickDialog：
     搜索（打字停手才问）、一行「客户名　简称 · 类型　主联系人」、点一行就选它；已关联的多一颗「解除关联」。
     列不出说原因、不说成没有；字（一行的写法、空态）由服务端照 meeting_view 给。 -->
<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, errorText } from '../../api'
import type { PickRow } from '../../brainTypes'
import { zh } from '../../locale/zh-CN'
import StateLine from '../StateLine.vue'

const props = defineProps<{ open: boolean; title: string; loading: string; clearText?: string; current: number | null }>()
const emit = defineEmits<{ (e: 'pick', row: PickRow | null): void; (e: 'cancel'): void }>()

const q = ref('')
const rows = ref<PickRow[]>([])
const state = ref({ text: '', tone: 'info', busy: false })
let seq = 0
let timer: number | undefined

async function load() {
  const my = ++seq
  state.value = { text: props.loading, tone: 'info', busy: true }
  try {
    const got = await api<{ rows: PickRow[]; empty: string }>(`customers/pick?q=${encodeURIComponent(q.value.trim())}`)
    if (my !== seq) return
    rows.value = got.rows
    state.value = { text: got.empty, tone: 'info', busy: false }
  } catch (err) {
    if (my !== seq) return
    rows.value = []
    state.value = { text: errorText(err), tone: 'error', busy: false }
  }
}

function onInput() {
  window.clearTimeout(timer)
  timer = window.setTimeout(() => void load(), 400)
}

watch(() => props.open, (open) => {
  if (open) {
    q.value = ''
    void load()
  }
})
</script>

<template>
  <a-modal :open="open" :title="title" :width="520" centered :footer="null" @cancel="emit('cancel')">
    <a-input v-model:value="q" allow-clear :placeholder="zh.ph.search" :aria-label="zh.name.search"
             @input="onInput" @press-enter="load" />
    <StateLine class="state" :text="state.text" :tone="state.tone" :busy="state.busy" />
    <div class="rows">
      <button v-for="r in rows" :key="r.id" type="button" class="row" :class="{ on: r.id === current }"
              data-kind="data" @click="emit('pick', r)">{{ r.text }}</button>
    </div>
    <div class="keys">
      <a-button v-if="clearText" @click="emit('pick', null)">{{ clearText }}</a-button>
      <span class="gap" />
      <a-button @click="emit('cancel')">{{ zh.name.cancel }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.state {
  margin-top: 8px;
}

.rows {
  margin-top: 8px;
  max-height: 50vh;
  overflow: auto;
  display: flex;
  flex-direction: column;
}

.row {
  padding: 8px 10px;
  border: 0;
  border-radius: var(--radius-button);
  background: transparent;
  color: var(--text-primary);
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.row:hover,
.row.on {
  background: var(--bg-hover);
}

.keys {
  display: flex;
  margin-top: 12px;
  gap: 8px;
}

.gap {
  flex: 1;
}
</style>
