<!-- 审单详情「钢化」那一行旁边「逐片…」那扇窗（2026-12-07 用户第 12 条），照电脑版 ui/widgets/temper_pick_dialog.py：
     同一种配置一组，组那一行每一片玻璃一个下拉；组能展开到每一行，每一行每一片一个下拉。每个下拉第一项是「照上一级」
     （组那一级「资料：全钢」/「一起选：全钢」，行那一级「同组：全钢」——组改了行的这一项跟着改字）。
     数据与窗上的字都由服务端给（`GET inbox/<单>/temper` = `temper_pick.dialog_data`），存走 `POST inbox/<单>/temper`。
     一格都不替人选：一开始摆的是存着的选择（铁律 3）。没展开过的组，行的选择不交（存着的照旧）。 -->
<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, errorText } from '../../api'
import { zh } from '../../locale/zh-CN'
import type { InboxPayload, TemperDialogData, TemperGroup } from '../../inbox/types'
import LineIcon from '../LineIcon.vue'

const props = defineProps<{ open: boolean; orderId: number }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'saved', payload: InboxPayload): void }>()

const data = ref<TemperDialogData | null>(null)
const groupPicks = reactive<Record<string, string[]>>({})
const rowPicks = reactive<Record<string, string[]>>({})
const opened = reactive<Record<string, boolean>>({})
const result = ref('')
const busy = ref(false)

function text(key: string): string {
  return data.value?.texts?.[key] ?? ''
}

function fill(template: string, value: string) {
  return template.replace('{x}', value).replace('{n}', value).replace('{i}', value)
}

/** 最多几片：每一片一列（几片的组都对齐成一格一格，同电脑版） */
const panes = computed(() => Math.max(1, ...(data.value?.groups ?? []).map((g) => g.layers.length)))

watch(() => props.open, async (open) => {
  if (!open) return
  result.value = ''
  data.value = null
  for (const k of Object.keys(groupPicks)) delete groupPicks[k]
  for (const k of Object.keys(rowPicks)) delete rowPicks[k]
  for (const k of Object.keys(opened)) delete opened[k]
  try {
    const got = await api<TemperDialogData>(`inbox/${props.orderId}/temper`)
    data.value = got
    for (const g of got.groups) {
      groupPicks[g.key] = [...g.picks]
      for (const r of g.rows) rowPicks[r.key] = [...r.picks]
    }
  } catch (err) {
    result.value = errorText(err)
  }
}, { immediate: true })

/** 组那一级每一片眼下算哪一种（组的下拉选了就是它，没选就照一起选 / 资料） */
function level(g: TemperGroup): string[] {
  const picks = groupPicks[g.key] ?? []
  const all = data.value?.all ?? ''
  return g.layers.map((layer, i) => picks[i] || all || layer.doc)
}

function groupOptions(g: TemperGroup, i: number) {
  const all = data.value?.all ?? ''
  const doc = g.layers[i]?.doc || text('blank')
  const first = all ? fill(text('group_all'), all) : fill(text('group_doc'), doc)
  return [{ value: '', label: first }, ...(data.value?.options ?? []).map((o) => ({ value: o, label: o }))]
}

function rowOptions(g: TemperGroup, i: number) {
  const shown = level(g)[i] || text('blank')
  return [{ value: '', label: fill(text('row'), shown) }, ...(data.value?.options ?? []).map((o) => ({ value: o, label: o }))]
}

function setGroup(g: TemperGroup, i: number, value: unknown) {
  const next = [...(groupPicks[g.key] ?? [])]
  next[i] = String(value ?? '')
  groupPicks[g.key] = next
}

function setRow(key: string, i: number, value: unknown) {
  const next = [...(rowPicks[key] ?? [])]
  next[i] = String(value ?? '')
  rowPicks[key] = next
}

async function save() {
  if (!data.value || busy.value) return
  const groups: Record<string, string[]> = {}
  const pieces: Record<string, string[]> = {}
  for (const g of data.value.groups) {
    if (!g.layers.length) continue
    groups[g.key] = groupPicks[g.key] ?? []
    if (!opened[g.key]) continue
    for (const r of g.rows) pieces[r.key] = rowPicks[r.key] ?? []
  }
  busy.value = true
  try {
    const p = await api<InboxPayload>(`inbox/${props.orderId}/temper`, { method: 'POST', body: { groups, pieces } })
    emit('saved', p)
    emit('close')
  } catch (err) {
    result.value = errorText(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <a-modal :open="open" :title="text('title')" :footer="null" width="900px" :mask-closable="false" @cancel="emit('close')">
    <div class="temper-box">
      <table v-if="data" class="temper-table">
        <thead>
          <tr>
            <th>{{ text('glass') }}</th>
            <th v-for="i in panes" :key="i">{{ fill(text('pane'), String(i)) }}</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="g in data.groups" :key="g.key">
            <tr class="group">
              <td>
                <button v-if="g.rows.length && g.layers.length" type="button" class="expander" :aria-label="g.config"
                        @click="opened[g.key] = !opened[g.key]">
                  <LineIcon :name="opened[g.key] ? 'chevron-down' : 'chevron-right'" :size="10" />
                </button>
                <span data-kind="data">{{ g.text }}</span>
              </td>
              <td v-if="!g.layers.length" :colspan="panes" data-kind="data">{{ text('unreadable') }}</td>
              <td v-for="i in (g.layers.length ? panes : 0)" :key="i">
                <a-select v-if="i <= g.layers.length" class="combo" :value="(groupPicks[g.key] ?? [])[i - 1] ?? ''"
                          :options="groupOptions(g, i - 1)" :aria-label="g.layers[i - 1]?.name"
                          @change="(v: unknown) => setGroup(g, i - 1, v)" />
              </td>
            </tr>
            <template v-if="opened[g.key]">
              <tr v-for="r in g.rows" :key="r.key" class="row">
                <td class="indent" data-kind="data">{{ r.text }}</td>
                <td v-for="i in panes" :key="i">
                  <a-select v-if="i <= g.layers.length" class="combo" :value="(rowPicks[r.key] ?? [])[i - 1] ?? ''"
                            :options="rowOptions(g, i - 1)" :aria-label="g.layers[i - 1]?.name"
                            @change="(v: unknown) => setRow(r.key, i - 1, v)" />
                </td>
              </tr>
              <tr v-if="g.more" class="row">
                <td class="indent" :colspan="panes + 1" data-kind="data">{{ fill(text('more'), String(g.more)) }}</td>
              </tr>
            </template>
          </template>
        </tbody>
      </table>
      <div v-if="result" class="result" data-kind="data">{{ result }}</div>
      <div class="buttons">
        <a-button @click="emit('close')">{{ zh.name.cancel }}</a-button>
        <a-button type="primary" :loading="busy" :disabled="!data" @click="save">{{ zh.name.save }}</a-button>
      </div>
    </div>
  </a-modal>
</template>

<style scoped>
.temper-box { display: flex; flex-direction: column; gap: 10px; }
.temper-table { width: 100%; border-collapse: collapse; }
.temper-table th { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border-subtle); }
.temper-table td { padding: 4px 8px; vertical-align: middle; border-bottom: 1px solid var(--border-subtle); }
.temper-table tbody { display: table-row-group; }
.group td:first-child { font-weight: 600; }
.indent { padding-left: 28px !important; }
.combo { width: 100%; min-width: 140px; }
.expander { width: 20px; margin-right: 4px; border: none; background: transparent; cursor: pointer; }
.buttons { display: flex; justify-content: flex-end; gap: 8px; }
.result { color: var(--state-error); }
</style>
