// 底栏那一句结果（2026-10-26 网页版第 1 期），同电脑版 footer_bar.notice：不属于哪一页的那几下（换头像、恢复默认头像）
// 做完说一句，摆一阵子就收（不挂成闲话）。连不上库那一句（alarm）压过它。
import { ref } from 'vue'

export const footerNotice = ref('')
const SHOW_MS = 8000
let timer: number | undefined

export function notice(text: string): void {
  footerNotice.value = text
  window.clearTimeout(timer)
  timer = window.setTimeout(() => { footerNotice.value = '' }, SHOW_MS)
}
