// 资源页留在页面之外的那一点状态（2026-10-26 网页版第 1 期）：检索栏写了什么、两种看法、排法。
// 电脑版的资源页是个单例、开着就一直在；网页上换页会把组件卸掉，所以检索栏的字放在这里，回来还是原样。
// 看法与排法是这台浏览器上的一个方便（电脑版记在 ui.yaml），读不出就用缺省。
import { reactive } from 'vue'

const KEY = 'brain-web.resources'

export interface FilterFields {
  customer: string
  order_no: string
  project_name: string
  salesman: string
  quality_grade: string
  date_from: string
  date_to: string
}

export function emptyFilters(): FilterFields {
  return { customer: '', order_no: '', project_name: '', salesman: '', quality_grade: '', date_from: '', date_to: '' }
}

function restore(): { folderView: string; fileView: string; sort: string; previewFolded: boolean } {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '{}')
    return {
      folderView: raw.folderView === 'rows' ? 'rows' : 'cards',
      fileView: raw.fileView === 'rows' ? 'rows' : 'cards',
      sort: typeof raw.sort === 'string' ? raw.sort : '',
      previewFolded: raw.previewFolded === true,
    }
  } catch {
    return { folderView: 'cards', fileView: 'cards', sort: '', previewFolded: false }
  }
}

const saved = restore()

export const resourcesState = reactive({
  filters: emptyFilters(),
  /** 开着的那个订单文件夹（核对页「当前单」看它，同电脑版 order_context：开着的那一单的文件夹，否则检索栏里写全的订单号） */
  openFolder: null as number | null,
  collapsed: true,
  folderView: saved.folderView as 'cards' | 'rows',
  fileView: saved.fileView as 'cards' | 'rows',
  sort: saved.sort,
  /** 检索栏「收件状态」那一格选的组（第 7 期；`card_text.INBOX_GROUPS` 的组键，空 = 全部） */
  inbox: '',
  /** 文件夹里那张合同预览摆哪一种版式（2026-11-05）：这一页记着，换一单还是这一种（同电脑版 _preview_layout）；空 = 服务端缺省那一种 */
  previewLayout: '',
  /** 「文件」页签里文件那一块占多高（像素；文件在上、预览在下，中间那条能拖；0 = 缺省那种分法） */
  filesHeight: 0,
  /** 合同预览收着没有（2026-11-19，同电脑版 ui.yaml 的 `folds.orders.preview`）：收着只剩那一行，文件那一块拿到全部高度 */
  previewFolded: saved.previewFolded,
})

export function rememberViews(): void {
  try {
    localStorage.setItem(KEY, JSON.stringify({
      folderView: resourcesState.folderView, fileView: resourcesState.fileView, sort: resourcesState.sort,
      previewFolded: resourcesState.previewFolded,
    }))
  } catch {
    // 存不了就算了
  }
}
