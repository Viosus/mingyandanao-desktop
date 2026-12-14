<!-- 预览一份文件（2026-10-26 网页版第 1 期；第 2 期 PDF 与图片换成预览窗）：电脑版「应用内预览」那扇窗的网页版本。
     - PDF 与图片：预览窗（DocViewer：翻页、转、缩放、画笔都只在视图上，同电脑版 doc_viewer），窗开得几乎满屏（电脑版是最大化）；
     - 纯文字照原样摆；Word（.docx，2026-11-05 网页版对齐，同电脑版资源页「预览」一份 Word：看文字）摆服务端抽出来的全文
       （files/{id}/docx_text 或 preview/src/{来源}/docx_text，抽法 bll/widgets/viewer_text.docx_text_or_empty），一个字都没读出来时
       摆那半句原因；别的类型不预览（「下载」）。
     文件一个字节都不动；取不到时那一句原因（没上云、看不到）照服务端说的摆。
     第 3 期（核对页双击跳原件）：`src` / `page` / `highlight` 交给预览窗（按来源打开、停到页、点亮那串字），
     点亮那半句经 `highlighted` 交回调用方。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { api, errorText } from '../api'
import { downloadFile, downloadSource, fetchFile, fetchSource } from '../files'
import { zh } from '../locale/zh-CN'
import type { PreviewTarget } from '../types'
import DocViewer from './DocViewer.vue'

const props = defineProps<{ file: PreviewTarget | null; src?: string; page?: number; highlight?: string; rects?: number[][] }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'highlighted', said: string): void }>()

const text = ref('')
const why = ref('')
/** Word 看文字那扇窗的标题（服务端照 viewer_text.docx_title 交：「预览：X」，同电脑版） */
const docxTitle = ref('')
const loading = ref(false)
let seq = 0

const viewer = computed(() => props.file?.preview === 'pdf' || props.file?.preview === 'image')
/** Word 看文字：服务端交 preview='docx'，或交来的文件名是 .docx（老服务端那一格还写着 download） */
const isDocx = computed(() => !viewer.value && !!props.file
  && (props.file.preview === 'docx' || String(props.file.file_name || '').toLowerCase().endsWith('.docx')))
const showsText = computed(() => props.file?.preview === 'text' || isDocx.value)

function release() {
  text.value = ''
  why.value = ''
  docxTitle.value = ''
}

watch(() => props.file, async (file) => {
  release()
  const mine = ++seq
  if (!file || !showsText.value) return
  loading.value = true
  try {
    if (isDocx.value) {
      const path = props.src ? `preview/src/${encodeURIComponent(props.src)}/docx_text` : `files/${file.id}/docx_text`
      const got = await api<{ title: string; text: string; said: string }>(path)
      if (mine === seq) {
        text.value = got.text
        why.value = got.said
        docxTitle.value = got.title
      }
      return
    }
    const blob = props.src ? await fetchSource(props.src, true) : await fetchFile(file.id, true)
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
    if (props.src) await downloadSource(props.src, props.file.file_name)
    else await downloadFile(props.file.id, props.file.file_name)
  } catch (err) {
    why.value = errorText(err)
  }
}
</script>

<template>
  <a-modal :open="!!file && viewer" :title="file?.file_name" width="96vw" :footer="null" centered destroy-on-close
           :closable="false" wrap-class-name="file-preview-wrap" @cancel="emit('close')">
    <div class="viewer-body">
      <DocViewer v-if="file && viewer" :file="file" :src="src" :start-page="page" :highlight="highlight" :rects="rects"
                 @download="onDownload" @close="emit('close')" @highlighted="(s: string) => emit('highlighted', s)" />
    </div>
    <div v-if="why" class="result-line bad" role="status">{{ why }}</div>
  </a-modal>
  <a-modal :open="!!file && !viewer" :title="docxTitle || file?.file_name" width="90vw" :footer="null" centered destroy-on-close
           wrap-class-name="file-preview-wrap" @cancel="emit('close')">
    <div class="preview-body">
      <pre v-if="showsText && !why" class="text" data-kind="data">{{ text }}</pre>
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
