<!-- 一扇通吃的小窗（2026-12-06 从 BrandTableSection.vue 抽出来，同电脑版 ui/widgets/brand_row_dialog.FieldsDialog）：
     流动价格那几扇（加一类、改一类、加一个品牌、改价、改名、其他里包含）与约定价那三扇（单价、另加的费用、改这一本）共用。
     - 几格照 `fields` 摆：text / num 一格字、date 日期、choice 下拉、list 几个名字（逗号顿号隔开，交出去拆成几个）；
       带 `shownWhen` 的那一格只在另一格是那几个值时才摆，藏着的不交；
     - 点确定把眼下填的交给 `save`，它回 [成没成, 那一句]：**没成留着窗、那一句写在窗底下，成了就关**；
     - 窗上只有名字（标题、每一格的名字、两颗键）与那一句结果；确定键上的字由调用方给（没给就是「确定」）。 -->
<script setup lang="ts">
import { ref, watch } from 'vue'
import { zh } from '../locale/zh-CN'
import type { DialogField } from '../quoteTypes'

const props = defineProps<{
  open: boolean
  title: string
  fields: DialogField[]
  /** 确定那颗键上的字 */
  okText?: string
  /** 外面正忙着（别的请求在路上）：确定键灰着 */
  busy?: boolean
  /** 存：交眼下填的那几格，回 [成没成, 那一句] */
  save: ((values: Record<string, unknown>) => Promise<[boolean, string]>) | null
}>()
const emit = defineEmits<{ (e: 'close'): void }>()

const values = ref<Record<string, string>>({})
const said = ref('')
const saving = ref(false)

/** 每开一次（或换了一批格子）照 `fields` 的现值重摆、那一句清掉 */
watch(() => [props.open, props.fields] as const, ([open]) => {
  if (!open) return
  const next: Record<string, string> = {}
  for (const f of props.fields) next[f.key] = f.value
  values.value = next
  said.value = ''
}, { immediate: true })

function shown(f: DialogField): boolean {
  if (!f.shownWhen) return true
  return f.shownWhen[1].includes(values.value[f.shownWhen[0]] ?? '')
}

/** 眼下填的那几格（藏着的不交；list 那种拆成几个名字） */
function current(): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const f of props.fields) {
    if (!shown(f)) continue
    const v = String(values.value[f.key] ?? '').trim()
    out[f.key] = f.kind === 'list' ? v.split(/[,，、]/).map((x) => x.trim()).filter(Boolean) : v
  }
  return out
}

async function submit() {
  if (!props.save || saving.value || props.busy) return
  saving.value = true
  try {
    const [ok, text] = await props.save(current())
    said.value = text
    if (ok) emit('close')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <a-modal :open="open" :title="title" width="440px" @cancel="emit('close')">
    <div class="fields-form">
      <template v-for="f in fields" :key="f.key">
        <template v-if="shown(f)">
          <span class="fields-label">{{ f.name }}</span>
          <a-select v-if="f.kind === 'choice'" v-model:value="values[f.key]" :options="f.options" :aria-label="f.name" />
          <a-date-picker v-else-if="f.kind === 'date'" :value="values[f.key] || undefined" value-format="YYYY-MM-DD"
                         :aria-label="f.name"
                         @change="(v: unknown) => (values[f.key] = typeof v === 'string' ? v : '')" />
          <a-input v-else v-model:value="values[f.key]" :aria-label="f.name" @press-enter="submit" />
        </template>
      </template>
    </div>
    <span class="fields-said" data-kind="data">{{ said }}</span>
    <template #footer>
      <a-button @click="emit('close')">{{ zh.name.cancel }}</a-button>
      <a-button type="primary" :disabled="busy || saving" @click="submit">{{ okText || zh.name.ok }}</a-button>
    </template>
  </a-modal>
</template>

<style scoped>
.fields-form {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  align-items: center;
  gap: 6px 10px;
}

.fields-label {
  color: var(--text-secondary);
}

.fields-said {
  color: var(--text-secondary);
}
</style>
