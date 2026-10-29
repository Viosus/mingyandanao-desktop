// 起一件后台任务并等它做完（2026-10-27 网页版第 7 期，收件箱与规则中心共用）：接口回 {job}，这里跟 SSE 等结果。
// 出错 / 停了照服务端那一句 reject 成 ApiError（调用方照旧用 errorText 说出来）。接口当场就回了结果（没有 job）的原样交回。
import { ApiError, api } from '../api'
import { followJob } from '../jobs'

export function waitJob<T>(id: string, onProgress?: (data: Record<string, unknown>) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    followJob<T>(id, {
      progress: onProgress,
      done: (result) => resolve(result),
      error: (message) => reject(new ApiError(0, message)),
    })
  })
}

/** POST 一下：回 {job} 就等它；回的是别的（当场就有结果）原样交回 */
export async function postAndWait<T>(path: string, body: unknown,
                                     onProgress?: (data: Record<string, unknown>) => void): Promise<T> {
  const got = await api<{ job?: string } & Record<string, unknown>>(path, { method: 'POST', body })
  if (got && typeof got.job === 'string' && got.job) return waitJob<T>(got.job, onProgress)
  return got as unknown as T
}
