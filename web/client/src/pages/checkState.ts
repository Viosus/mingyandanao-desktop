// 核对页留在页面之外的那一点状态（2026-10-26 网页版第 3 期）：几个核对框里放着什么、眼前摆的是哪一份报告。
// 电脑版的核对页是个单例、开着就一直在，换页回来框里的文件与报告都还在；网页上换页会把组件卸掉，所以放在这里。
// 资源页右键「放进核对框 1 / 2」交过来的库里的文件也先放这里（`handToCheck`），核对页一进门就收走。
import { reactive } from 'vue'

/** 框里的一份：`lib-<编号>`（库里的）或 `staged-<号>`（从电脑上交进暂存的）；`sheets` 是勾了哪几张工作表（null = 全读）；
 *  `pick` 是「核对项」勾的那几行、那几样（2026-11-04，null = 全部核） */
export interface BoxSource {
  src: string
  name: string
  sheets?: string[] | null
  pick?: ItemPick | null
}

/** 「核对项」勾的（同电脑版 CheckDropBox.item_picks 那一格） */
export interface ItemPick {
  items: string[]
  aspects: string[]
  columns: string[]
}

/** 一份文件读出来的、可以挑的东西（服务端 `_catalog_json`，电脑版 bll/check/focus.FileCatalog） */
export interface Catalog {
  kind: string
  key_header: string
  show: string[]
  aspects: string[]
  columns: string[]
  total: number
  /** `hay`：这一行几格各自照 bll/check/focus.fold 折过再接起来（「核对项」那一扇搜的就是它，服务端算好交） */
  rows: { key: string; cells: string[]; hay?: string }[]
}

/** 比字用（照电脑版 bll/check/focus.fold）：NFKC + 小写 + 去掉空白——全角半角、大小写、空格一律不算不一样 */
export function foldText(text: string | null | undefined): string {
  return String(text ?? '').normalize('NFKC').toLowerCase().replace(/\s+/gu, '')
}

export interface BoxState {
  uid: number
  sources: BoxSource[]
  /** 框上那一行（「2 份文件，正在读…」「1 份文件：料单 1 份」）——数据 */
  summary: string
  /** 每一份读出了什么 / 为什么没读（来源 → 那一句） */
  notes: Record<string, string>
}

export interface ReportLine {
  text: string
  finding: number
  /** 合成的那几行（「对上了」「没核」）的悬停：每一条的原话（2026-11-04） */
  tip?: string
}

export interface ReportFinding {
  id: number | null
  severity: string
  rule_id: string
  tip: string
  /** 出处那一句（「问 AI」的问句里带它，同电脑版 orchestrate.ask_about） */
  where?: string
  bucket: string
}

export interface ReportView {
  lines: ReportLine[]
  findings: ReportFinding[]
  counts: Record<string, number>
  default_bucket: string
  copy: string
}

export interface KeyChoices {
  visible: boolean
  items: { label: string; value: string }[]
  selected: string
  why: string
}

let nextUid = 1

export function newBox(): BoxState {
  return { uid: nextUid++, sources: [], summary: '', notes: {} }
}

export const checkState = reactive({
  boxes: [] as BoxState[],
  /** 眼前那一份报告：boxes = 按框核对的，db = 库里最近那一次，'' = 什么都没摆 */
  mode: '' as '' | 'boxes' | 'db',
  view: null as ReportView | null,
  run: '',
  summary: '',
  tip: '',
  key: { visible: false, items: [], selected: '', why: '' } as KeyChoices,
  keyColumn: '',
  /** 「核对要求」那一格（2026-11-04）：打好、回车或离开那一格之后的那一句（交给服务端的就是它） */
  focus: '',
  /** 每份文件读出来的、可以挑的东西（来源 → 那一份；核对跑完时换） */
  catalogs: {} as Record<string, Catalog>,
  /** 分区（2026-11-04 起页面上不摆三颗分区键，缺省停在「全部」；按级别筛时照旧用它） */
  bucket: 'all',
  bucketTouched: false,
  /** 此刻按哪一级筛着（明言AI / 阶段条交过来的，「看全部」清掉）；'' = 不筛 */
  filter: '',
  showDismissed: false,
  result: '',
  bad: false,
  /** 离开这一页时还有一趟没跑完（或刚放了文件、还没开跑）：回来时按框里现在的文件再对一遍 */
  resume: false,
})

/** 资源页右键「放进核对框 N」交过来、还没收的那几份 */
export const checkHandoff = reactive({ box: 0, files: [] as { id: number; name: string }[],
  sources: [] as { src: string; name: string }[] })

export function handToCheck(box: number, files: { id: number; name: string }[]): void {
  checkHandoff.box = box
  checkHandoff.files = files.slice()
}

/** 整理页框里 / 转出来的文件「发送到 ▸ 核对框 N」（2026-12-07）：来源原样交（lib- / staged-，同一个人的暂存），
 *  核对页一进门就收进那个框 */
export function handSourcesToCheck(box: number, sources: { src: string; name: string }[]): void {
  checkHandoff.box = box
  checkHandoff.sources = sources.slice()
}
