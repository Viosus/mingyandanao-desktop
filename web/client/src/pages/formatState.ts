// 整理页留在页面之外的那一点状态（2026-10-27 网页版第 5 期）：框里放着什么、临时信息写了什么、选的目标与那一条、点名的那一单。
// 电脑版的整理页是个单例、开着就一直在，换页回来框里的文件、临时信息、选的格式都还在；网页上换页会把组件卸掉，所以放在这里。
// 资源页右键「放进整理」、「导出订单/合同」、首页「导出合同」「图纸信息提取」交过来的也先放这里（`handToFormat`），整理页一进门就收走。
import { reactive } from 'vue'

/** 框里的一份：`lib-<编号>`（库里的）或 `staged-<号>`（从电脑上交进暂存的）。kind / zh / pages / sheets 是服务端放进来那一刻判的；
 *  `pickSheets`：勾了哪几张工作表（null = 全读）；`pickPages`：选了哪几页（null = 全部，从 0 数） */
export interface FmtSource {
  src: string
  name: string
  kind: string
  zh: string
  pages: number
  sheets: string[]
  pickSheets: string[] | null
  pickPages: number[] | null
}

export const formatState = reactive({
  sources: [] as FmtSource[],
  notes: '',
  /** AI 收件箱带进「临时信息」的那一段（原样还在框里时才算它的；人动过就记进 carryDropped、这一单不再放回去） */
  carried: '',
  carriedOid: null as number | null,
  carryDropped: [] as number[],
  /** 工艺审核那一句（接在当前单那一行后面，只跟着它那一单摆） */
  review: '',
  reviewOid: null as number | null,
  /** 审单详情里人定的那几项那一句（2026-12-12，接在当前单那一行后面、只跟着它那一单摆）；那一段不进框，转换时服务端现算接在最后 */
  decided: '',
  decidedOid: null as number | null,
  target: 'xlsx',
  option: '',
  /** 人明确点过的那一条（换了目标再换回来要接着选上） */
  keep: '',
  /** 「其他」那张空白表 */
  template: null as FmtSource | null,
  /** 那张空白表是什么单据（2026-11-13 放表后的小窗定的版式 key；空 = 没定，只带「都适用」的规则） */
  templateKind: '',
  /** 别处点名交过来的那一单，与点名那一刻资源页开着的文件夹（资源页的当前单一变，点名的就作废，同电脑版 order_context） */
  pinned: null as { orderId: number; base: number | null } | null,
  hint: '',
  bad: false,
})

/** 别处交过来、整理页一进门就收走的：库里的几份文件 */
export const formatHandoff = reactive({ files: [] as { id: number; name: string }[] })

export function handToFormat(files: { id: number; name: string }[]): void {
  formatHandoff.files = files.slice()
}
