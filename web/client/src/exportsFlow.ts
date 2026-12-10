// 资源页要接的两样出口（2026-10-26 网页版第 2 期），照电脑版资源页 export_ledger 与订单右键「按库里这一单出订单 / 合同…」：
// - exportLedger：「更多」→「导出台账」。照检索栏的条件当场查任务单（后台任务，底栏进度环）；先说「正在导出台账……」，
//   做完说那一句结果（服务端照 bll/exports_flow 同一份给），产物交给 onFile（要下载就 downloadExport）；
// - exportDocOf：订单右键那两项。服务端照 bll/exports_flow.precheck 判这一下落到哪：开表单就去表单页、那一句写在底栏；
//   有片没价要转报价页——报价页做好了（第 6 期）就去，没做好就在原地说 stay_said（同一个原因，结尾说「没有导出」）；
//   没明细没价档就说那一句。
import { api, errorText } from './api'
import type { ExportResult, JobStarted, PrecheckPayload, ProductJson } from './deliverTypes'
import { followJob, type JobHandle } from './jobs'
import { zh } from './locale/zh-CN'
import type { FilterFields } from './pages/resourcesState'
import { go } from './router'
import { notice } from './shell/notice'
import { endTransfer, reportTransfer, startTransfer } from './shell/progress'

export type Say = (text: string, bad?: boolean) => void

export async function exportLedger(filters: FilterFields, orderId: number | null, say: Say,
  onFile?: (file: ProductJson) => void): Promise<JobHandle | null> {
  say(zh.result.exportingLedger)
  const transfer = startTransfer()
  reportTransfer(transfer, 0, -1, '', zh.data.verbLedger)
  try {
    const started = await api<JobStarted>('exports/ledger', { method: 'POST', body: { ...filters, order_id: orderId } })
    return followJob<ExportResult>(started.job_id, {
      done: (r) => {
        endTransfer(transfer)
        say(r?.said || '', !r?.ok)
        if (r?.ok && r.file && onFile) onFile(r.file)
      },
      error: (message) => {
        endTransfer(transfer)
        say(message, true)
      },
    })
  } catch (err) {
    endTransfer(transfer)
    say(errorText(err), true)
    return null
  }
}

export async function exportDocOf(orderId: number, formKey: 'order' | 'contract', say: Say): Promise<void> {
  try {
    const plan = await api<PrecheckPayload>(
      `exports/precheck?order_id=${encodeURIComponent(String(orderId))}&form_key=${encodeURIComponent(formKey)}`)
    if (plan.page && go(plan.page, plan.params)) {
      notice(plan.said)
      return
    }
    say(plan.stay_said || plan.said)
  } catch (err) {
    say(errorText(err), true)
  }
}
