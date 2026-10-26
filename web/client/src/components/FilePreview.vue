<!-- 预览一份文件（2026-10-26 网页版第 1 期）：电脑版「应用内预览」那扇窗的网页版本。PDF 交给浏览器自己的阅读器（翻页、缩放、旋转都有），
     图片照原样摆、纯文字照原样摆；别的类型不预览（「下载」）。底下两颗键「下载」「关闭」。
     文件一个字节都不动；取不到时那一句原因（没上云、看不到）照服务端说的摆。画笔与点亮是第 2 期预览窗的事。 -->
<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { errorText } from '../api'
import { downloadFile, fetchFile } from '../files'
import { zh } from '../locale/zh-CN'
import type { FileRowJson } from '../types'

const props = defineProps<{ file: FileRowJson | null }>()
const emit = defineEmits<{ (e: 'close'): void }>()

const url = ref('')
const text = ref('')
const why = ref('')
const loading = ref(false)
let seq = 0

function release() {
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
  text.value = ''
  why.value = ''
}

watch(() => props.file, async (file) => {
  release()
  const mine = ++seq
  if (!file || file.preview === 'download') return
  loading.value = true
  try {
    const blob = await fetchFile(file.id, true)
    if (mine !== seq) return
    if (file.preview === 'text') text.value = await blob.text()
    else url.value = URL.createObjectURL(blob)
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
  <a-modal :open="!!file" :title="file?.file_name" width="90vw" :footer="null" centered destroy-on-close
           wrap-class-name="file-preview-wrap" @cancel="emit('close')">
    <div class="preview-body">
      <iframe v-if="url && file?.preview === 'pdf'" class="pdf" :src="url" :title="file?.file_name" />
      <img v-else-if="url && file?.preview === 'image'" class="image" :src="url" :alt="file?.file_name" />
      <pre v-else-if="file?.preview === 'text' && !why" class="text" data-kind="data">{{ text }}</pre>
      <div v-if="why" class="why result-line bad" role="status">{{ why }}</div>
    </div>
    <div class="keys">
      <a-button type="primary" @click="onDownload">{{ zh.name.download }}</a-button>
      <a-button @click="emit('close')">{{ zh.name.close }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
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

.pdf {
  width: 100%;
  height: 100%;
  border: 0;
}

.image {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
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
