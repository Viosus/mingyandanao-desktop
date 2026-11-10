<!-- 「整理分类」的审核窗（2026-11-08 网页版），照电脑版 activity/kb_sort_dialog.py：一页一行「应用 / 标题 / 文件夹 / 标签」。
     用户 2026-11-07 拍板：导入时不让 AI 自动归类，归类靠「整理分类」——建议只是建议，人勾了才放：
     - 「文件夹」每行一个下拉：未分类、已有的路径、这一次建议新建的路径（名字后面带「（新建）」，服务端交的那几项）；
     - 「标签」照建议预填（现有 + 建议），能改；
     - 有变化的预先勾上；「应用选中」把勾了的那几行交回页面（页面交给 `knowledge/sort/apply`，服务端整份重新核一遍），「关闭」不放。
     窗上只有名字与数据（标题、路径、标签都是数据）；那一句结果写在窗底下（铁律 12）。 -->
<script setup lang="ts">
import { ref, watch } from 'vue'
import { zh } from '../../locale/zh-CN'
import type { KbSuggestion } from '../../types'

interface Choice { id: string; folder: number | string; tags: string[] }

const props = defineProps<{
  open: boolean
  title: string
  items: KbSuggestion[]
  folders: { key: string; label: string }[]
  /** 正在交给服务端（键灰着） */
  busy?: boolean
  /** 那一句结果（应用没成的原因、没勾选） */
  said?: string
  /** 标签框的候选（这个页签里他看得见的那几页上已有的标签） */
  vocabulary?: string[]
}>()
const emit = defineEmits<{ (e: 'apply', choices: Choice[]): void; (e: 'close'): void }>()

interface Line { id: string; title: string; on: boolean; folder: string; tags: string[] }

const lines = ref<Line[]>([])
const local = ref('')

/** 一条建议那一格下拉的初值：已有的文件夹 `id:编号`，新建的 `new:路径` */
function folderKey(s: KbSuggestion): string {
  if (s.folder_id !== null && s.folder_id !== undefined) return `id:${s.folder_id}`
  return `new:${s.folder.join(' / ')}`
}

watch(() => [props.open, props.items] as const, ([open]) => {
  if (!open) return
  local.value = ''
  lines.value = props.items.map((s) => ({ id: s.id, title: s.title, on: !!s.changed, folder: folderKey(s),
    tags: [...(s.prefill || [])] }))
}, { immediate: true })

/** 下拉选的那一项交回去的样子：编号是整数（0 = 未分类），新建的是路径（服务端只把整数当编号） */
function folderValue(key: string): number | string {
  if (key.startsWith('id:')) return Number(key.slice(3)) || 0
  if (key.startsWith('new:')) return key.slice(4)
  return 0
}

function applyPicked() {
  const picked = lines.value.filter((l) => l.on)
  if (!picked.length) {
    local.value = zh.result.nothingPicked
    return
  }
  local.value = ''
  emit('apply', picked.map((l) => ({ id: l.id, folder: folderValue(l.folder), tags: [...l.tags] })))
}

function folderTip(key: string): string {
  return props.folders.find((f) => f.key === key)?.label ?? ''
}
</script>

<template>
  <a-modal :open="open" :title="title" :footer="null" width="900px" :mask-closable="false" @cancel="emit('close')">
    <div class="sort">
      <table>
        <thead>
          <tr>
            <th class="on">{{ zh.name.applyCol }}</th>
            <th>{{ zh.name.title }}</th>
            <th class="folder">{{ zh.name.folder }}</th>
            <th class="tags">{{ zh.name.tags }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="l in lines" :key="l.id">
            <td class="on"><a-checkbox v-model:checked="l.on" :aria-label="zh.name.applyCol" /></td>
            <td class="title" :title="l.title" data-kind="data">{{ l.title }}</td>
            <td class="folder">
              <a-select v-model:value="l.folder" class="wide" :title="folderTip(l.folder)" :aria-label="zh.name.folder"
                        :options="folders.map((f) => ({ value: f.key, label: f.label }))" />
            </td>
            <td class="tags">
              <a-select v-model:value="l.tags" mode="tags" class="wide" :aria-label="zh.name.tags"
                        :options="(vocabulary ?? []).map((t) => ({ value: t, label: t }))" />
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="local || said" class="said" role="status" data-kind="data">{{ local || said }}</div>
    <div class="keys">
      <a-button type="primary" :loading="busy" @click="applyPicked">{{ zh.name.applySelected }}</a-button>
      <a-button @click="emit('close')">{{ zh.name.close }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.sort {
  max-height: 60vh;
  overflow: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
}

th {
  position: sticky;
  top: 0;
  background: var(--table-header);
  color: var(--text-secondary);
  font-weight: 600;
  text-align: left;
  padding: 6px 8px;
  border-bottom: 1px solid var(--border-subtle);
  z-index: 1;
}

td {
  padding: 4px 8px;
  vertical-align: middle;
}

tbody tr:nth-child(even) {
  background: var(--table-rowAlt);
}

th.on,
td.on {
  width: 48px;
  text-align: center;
}

td.title {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

th.folder,
td.folder {
  width: 260px;
}

th.tags,
td.tags {
  width: 260px;
}

.wide {
  width: 100%;
}

.said {
  margin-top: 10px;
  color: var(--text-secondary);
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}
</style>
