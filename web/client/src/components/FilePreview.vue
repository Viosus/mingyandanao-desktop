<!-- 预览一份文件（2026-10-26 网页版第 1 期；第 2 期 PDF 与图片换成预览窗）：电脑版「应用内预览」那扇窗的网页版本。
     - PDF 与图片：预览窗（DocViewer：翻页、转、缩放、画笔都只在视图上，同电脑版 doc_viewer），窗开得几乎满屏（电脑版是最大化）；
     - 纯文字照原样摆；别的类型不预览（「下载」）。
     文件一个字节都不动；取不到时那一句原因（没上云、看不到）照服务端说的摆。点亮（找字）随核对那一期。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { errorText } from '../api'
import { downloadFile, fetchFile } from '../files'
import { zh } from '../locale/zh-CN'
import type { FileRowJson } from '../types'
import DocViewer from './DocViewer.vue'

const props = defineProps<{ file: FileRowJson | null }>()
const emit = defineEmits<{ (e: 'close'): void }>()

const text = ref('')
const why = ref('')
const loading = ref(false)
let seq = 0

const viewer = computed(() => props.file?.preview === 'pdf' || props.file?.preview === 'image')

function release() {
  text.value = ''
  why.value = ''
}

watch(() => props.file, async (file) => {
  release()
  const mine = ++seq
  if (!file || file.preview !== 'text') return
  loading.value = true
  try {
    const blob = await fetchFile(file.id, true)
    if (mine === seq) text.value = await blob.text()
  } catch (err) {
    if (mine === seq) why.value = errorText(err)
  } finally {
    if (mine === seq) loading.value = false
  }
}, { immediate: true })

onBeforeUnmount(release)

async function onDownload() {
  if (!props.file) return
  try {
    await downloadFile(props.file.id, props.file.file_name)
  } catch (err) {
    why.value = errorText(err)
  }
}
</script>

<template>
  <a-modal :open="!!file && viewer" :title="file?.file_name" width="96vw" :footer="null" centered destroy-on-close
           :closable="false" wrap-class-name="file-preview-wrap" @cancel="emit('close')">
    <div class="viewer-body">
      <DocViewer v-if="file && viewer" :file="file" @download="onDownload" @close="emit('close')" />
    </div>
    <div v-if="why" class="result-line bad" role="status">{{ why }}</div>
  </a-modal>
  <a-modal :open="!!file && !viewer" :title="file?.file_name" width="90vw" :footer="null" centered destroy-on-close
           wrap-class-name="file-preview-wrap" @cancel="emit('close')">
    <div class="preview-body">
      <pre v-if="file?.preview === 'text' && !why" class="text" data-kind="data">{{ text }}</pre>
      <div v-if="why" class="why result-line bad" role="status">{{ why }}</div>
    </div>
    <div class="keys">
      <a-button type="primary" @click="onDownload">{{ zh.name.download }}</a-button>
      <a-button @click="emit('close')">{{ zh.name.close }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.viewer-body {
  height: 84vh;
}

.preview-body {
  height: 75vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-work);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
  overflow: auto;
}

.text {
  align-self: stretch;
  width: 100%;
  margin: 0;
  padding: 12px 16px;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: inherit;
}

.keys {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}
</style>
