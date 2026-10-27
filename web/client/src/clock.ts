// 北京时间（2026-10-26 网页版第 2 期）：不跟浏览器所在时区走，同 bll/clock.py（厂里的钟、共库的钟都是 +8）。
export function beijingToday(): string {
  return new Date(Date.now() + 8 * 3600 * 1000).toISOString().slice(0, 10)
}
