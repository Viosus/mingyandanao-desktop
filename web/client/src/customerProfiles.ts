// 本厂公司库「客户资料」那一份的几样共用件（2026-10-26 网页版第 2 期）：窗上的名字（服务端从 bll 交，取一次就记着）、
// 「导入客户资料表」（照电脑版资源页 `_import_customer_list`：选一份文件 → 交进暂存 → 后台导入，底栏那枚环跟着走）。
// 资源页「导入资料」菜单里那一项、首页之类的入口都调 `importCustomerWorkbook`，不另写一遍。
import { api, errorText } from './api'
import type { ImportResult, ProfileMeta } from './customerProfileTypes'
import { followJob } from './jobs'
import { endTransfer, reportTransfer, startTransfer } from './shell/progress'
import { dropStaged, pickFiles, uploadFiles } from './uploads'

let metaCache: ProfileMeta | null = null
let metaWait: Promise<ProfileMeta> | null = null

/** 窗上的名字与几句结果（`GET api/customer_profiles/meta`），取一次就记着 */
export function profileMeta(): Promise<ProfileMeta> {
  if (metaCache) return Promise.resolve(metaCache)
  if (!metaWait) {
    metaWait = api<ProfileMeta>('customer_profiles/meta').then((m) => {
      metaCache = m
      return m
    }).finally(() => {
      metaWait = null
    })
  }
  return metaWait
}

/** 资源页此刻的当前客户与当前单（同电脑版导入时交的 ctx；不在哪一单里就都空着） */
export interface ImportContext {
  customer?: string
  order_id?: number | null
}

export interface ImportOutcome {
  /** 那一句结果（导入汇总 / 没选文件 / 没导成的原因），资源页写进它的提示条 */
  text: string
  /** 真解析出了东西（客户资料表总是真） */
  parsedAny: boolean
  /** 导进去了没有（选了文件、任务跑完）；为真时资源页刷新列表 */
  imported: boolean
}

/**
 * 「导入客户资料表」：`files` 不给就让人从电脑上选一份（只能在人点了那一下里调）。
 * 选了 → 交进暂存 → `POST api/customer_profiles/import_xlsx` → 跟着后台任务，底栏那枚环照进度走 → 回那一句结果。
 */
export async function importCustomerWorkbook(ctx: ImportContext = {}, files?: File[]): Promise<ImportOutcome> {
  let meta: ProfileMeta
  try {
    meta = await profileMeta()
  } catch (err) {
    return { text: errorText(err), parsedAny: false, imported: false }
  }
  const picked = files ?? await pickFiles({ multiple: false, accept: meta.import.suffix })
  if (!picked.length) return { text: meta.said.no_file_picked, parsedAny: false, imported: false }
  let staged
  try {
    staged = await uploadFiles(picked)
  } catch (err) {
    return { text: errorText(err), parsedAny: false, imported: false }
  }
  let job: string
  try {
    const started = await api<{ job: string }>('customer_profiles/import_xlsx', {
      method: 'POST',
      body: { tokens: staged.map((s) => s.token), customer: ctx.customer || '', order_id: ctx.order_id ?? null },
    })
    job = started.job
  } catch (err) {
    await dropStaged(staged)
    return { text: errorText(err), parsedAny: false, imported: false }
  }
  const ring = startTransfer()
  return new Promise<ImportOutcome>((resolve) => {
    followJob<ImportResult>(job, {
      progress: (d) => reportTransfer(ring, Number(d.done) || 0, Number(d.total) || 0, String(d.name || ''),
        String(d.verb || meta.import.verb)),
      done: (r) => {
        endTransfer(ring)
        resolve({ text: r?.text || '', parsedAny: Boolean(r?.parsed_any), imported: true })
      },
      error: (message) => {
        endTransfer(ring)
        resolve({ text: message, parsedAny: false, imported: false })
      },
    })
  })
}
