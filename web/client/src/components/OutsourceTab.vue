<!-- 资源页文件夹「外协」页签（2026-12-07 用户第 8 条），照电脑版 activity/orders_activity.py 外协那一段：
     一张表列这一单发给外协的与直接放进来的那几份（文件名 / 大小 / 登记时间 / 给谁看）；能外发的人另有「放入外协」「给哪几位看」
     「移出外协」三颗键（挑人那一扇同侧栏「外协管理」的 PeoplePickerDialog，缺省勾这一单上一次给过的那几位）。外协人员进来
     只有这一张表（只看发给他自己的，服务端筛）。数与字全是服务端照 bll/store/outsource_tab 给的；双击 / 「预览」交给页面那一套。
     停在这个页签上拖进来、粘贴进来的由页面交给 `putFiles`。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, errorText } from '../api'
import ContextMenu from './ContextMenu.vue'
import DetailsTable from './DetailsTable.vue'
import IconButton from './IconButton.vue'
import PeoplePickerDialog from './PeoplePickerDialog.vue'
import { putOutsourceFiles } from '../composables/resourceActions'
import { useSelection } from '../composables/selection'
import { zh } from '../locale/zh-CN'
import { pickFiles } from '../uploads'
import type { FileRowJson, MenuEntry } from '../types'

interface OutsourceRow extends FileRowJson { shared_to: string[] }
interface Person { username: string; name: string; label: string }
interface OutsourceState {
  columns: string[]
  files: OutsourceRow[]
  note: string
  can_write: boolean
  people: Person[]
  people_note: string
  last: string[]
  texts: Record<string, string>
  ok?: boolean
  said?: string
}

const props = defineProps<{ orderId: number; stamp?: number }>()
const emit = defineEmits<{
  (e: 'said', text: string, bad: boolean): void
  (e: 'changed'): void
  (e: 'open', row: FileRowJson): void
  (e: 'download', row: FileRowJson): void
}>()

const data = ref<OutsourceState | null>(null)
const sel = useSelection<number>(() => (data.value?.files ?? []).map((f) => f.id))
const picker = ref<{ open: boolean; title: string; picked: string[] }>({ open: false, title: '', picked: [] })
let pending: ((keys: string[] | null) => void) | null = null
const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })
let seq = 0
/** 正在读的那一趟（「移到 ▸ 外协」从「文件」页签跳过来时先等它读完：要名单与缺省勾谁） */
let loading: Promise<void> | null = null

const people = computed(() => (data.value?.people ?? []).map((p) => ({ key: p.username, label: p.label })))
const picked = computed(() => (data.value?.files ?? []).filter((f) => sel.selected.value.includes(f.id)))
const anchor = computed(() => (picked.value.length === 1 ? picked.value[0] : null))

function load(): Promise<void> {
  loading = loadNow()
  return loading
}

async function loadNow() {
  const my = ++seq
  try {
    const r = await api<OutsourceState>(`resources/folder/${props.orderId}/outsource`)
    if (my !== seq) return
    data.value = r
    sel.keep()
    if (r.people_note) emit('said', r.people_note, false)
  } catch (err) {
    if (my === seq) emit('said', errorText(err), true)
  }
}

watch(() => [props.orderId, props.stamp], () => void load(), { immediate: true })

/** 挑哪几位外协看：本公司一个外协人员都没有时不弹（交空名单），取消回 null */
function askPeople(start: string[]): Promise<string[] | null> {
  if (!people.value.length) return Promise.resolve([])
  return new Promise((resolve) => {
    pending = resolve
    picker.value = { open: true, title: data.value?.texts.pick_title || '', picked: [...start] }
  })
}

function onPicked(_all: boolean, keys: string[]) {
  picker.value = { ...picker.value, open: false }
  const done = pending
  pending = null
  done?.(keys)
}

function onPickerClose() {
  picker.value = { ...picker.value, open: false }
  const done = pending
  pending = null
  done?.(null)
}

/** 拖进来 / 「放入外协」：先挑人（缺省这一单上一次给过的那几位），再放进去 */
async function putFiles(files: File[]) {
  if (!files.length) return
  const chosen = await askPeople(data.value?.last ?? [])
  if (chosen === null) {
    emit('said', zh.result.outsourceNotPut, false)
    return
  }
  emit('said', zh.result.outsourceStarted(files.length), false)
  const r = await putOutsourceFiles(files, props.orderId, chosen)
  emit('said', r.text, r.bad)
  await load()
  emit('changed')
}

async function pickAndPut() {
  const files = await pickFiles({ multiple: true })
  if (!files.length) {
    emit('said', zh.result.noFilesChosen, false)
    return
  }
  await putFiles(files)
}

async function write(path: string, ids: number[], usernames: string[] = []) {
  try {
    const r = await api<OutsourceState>(`resources/folder/${props.orderId}/outsource/${path}`, {
      method: 'POST', body: { file_ids: ids, usernames },
    })
    data.value = r
    sel.keep()
    emit('said', String(r.said || ''), !r.ok)
    emit('changed')
  } catch (err) {
    emit('said', errorText(err), true)
  }
}

async function share(rows: OutsourceRow[]) {
  if (!rows.length) {
    emit('said', data.value?.texts.no_files_picked || zh.result.noFileSelected, true)
    return
  }
  if (!people.value.length) {
    emit('said', data.value?.texts.no_outsourcers || '', true)
    return
  }
  // 先勾着的是这几份都发给了的人（同电脑版 share_outsource）
  let common: string[] | null = null
  for (const r of rows) {
    const got = new Set<string>(r.shared_to)
    common = common === null ? [...got] : common.filter((u: string) => got.has(u))
  }
  const chosen = await askPeople(common ?? [])
  if (chosen === null) return
  await write('share', rows.map((r) => r.id), chosen)
}

/** 「文件」页签右键「移到 ▸ 外协」：挑给哪几位看（缺省这一单上一次给过的那几位），挪进来 */
async function moveIn(ids: number[]) {
  if (loading) await loading
  if (!data.value?.can_write) return
  const chosen = await askPeople(data.value.last ?? [])
  if (chosen === null) return
  await write('move_in', ids, chosen)
}

async function remove(rows: OutsourceRow[]) {
  if (!rows.length) {
    emit('said', data.value?.texts.no_files_picked || zh.result.noFileSelected, true)
    return
  }
  await write('remove', rows.map((r) => r.id))
}

function rowMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) sel.ensure(id)
  const rows = picked.value
  const one = id !== null ? data.value?.files.find((f) => f.id === id) ?? null : anchor.value
  const items: MenuEntry[] = [
    { key: 'open', label: zh.name.preview, disabled: !one || one.preview === 'download' },
    { key: 'download', label: zh.name.download, disabled: !one },
  ]
  if (data.value?.can_write) {
    items.push({ key: 'sep', label: '', divider: true },
      { key: 'share', label: zh.name.outsourceShare, disabled: !rows.length },
      { key: 'moveto', label: zh.name.moveTo, disabled: !rows.length,
        children: [{ key: 'remove', label: zh.name.moveFiles, disabled: !rows.length }] })
  }
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value = { ...menu.value, open: false }
    if (key === 'open' && one) emit('open', one)
    else if (key === 'download' && one) emit('download', one)
    else if (key === 'share') void share(rows)
    else if (key === 'remove') void remove(rows)
  } }
}

defineExpose({ putFiles, moveIn, reload: load })
</script>

<template>
  <div class="outsource-tab">
    <div class="file-keys">
      <template v-if="data?.can_write">
        <a-button type="primary" @click="pickAndPut">{{ zh.name.outsourcePut }}</a-button>
        <a-button @click="share(picked)">{{ zh.name.outsourceShare }}</a-button>
      </template>
      <IconButton icon="eye" :name="zh.name.preview" :disabled="!anchor || anchor.preview === 'download'"
                  @click="anchor && emit('open', anchor)" />
      <IconButton icon="download" :name="zh.name.download" :disabled="!anchor" @click="anchor && emit('download', anchor)" />
      <IconButton v-if="data?.can_write" icon="close" :name="zh.name.outsourceRemove" @click="remove(picked)" />
      <span class="gap" />
      <span class="note" data-kind="data">{{ data?.note || '' }}</span>
    </div>
    <div class="file-body">
      <DetailsTable :columns="data?.columns ?? []" :rows="data?.files ?? []" :selected="sel.selected.value"
                    :number-columns="[1]" arrows :copy-keys="false" @selectall="sel.selectAll()"
                    @pick="(k, ev) => sel.click(k, ev)" @clear="sel.clear()"
                    @open="(id: number) => { const f = data?.files.find((x) => x.id === id); if (f) emit('open', f) }"
                    @menu="(ev, id) => rowMenu(ev, id)" />
    </div>
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items" @pick="menu.on"
                 @close="menu = { ...menu, open: false }" />
    <PeoplePickerDialog :open="picker.open" :title="picker.title" :people="people" :picked="picker.picked"
                        :scope-mode="false" @done="onPicked" @close="onPickerClose" />
  </div>
</template>

<style scoped>
.outsource-tab {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
  flex: 1;
}

.file-keys {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.gap {
  flex: 1;
}

.note {
  color: var(--text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.file-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
</style>
