// 卡片网格与「详细信息」表格共用的选中规则（2026-10-26 网页版第 1 期），照电脑版 card_grid / DetailsTable：
// 单击只选中这一张（不做别的事）；Ctrl 点加 / 减一张；Shift 点从上一次点的那张选到这一张；点空白处清掉选中；
// 右键点在没选中的那张上先选它。键只认能选的（月份组头不在里面）。
import { ref, type Ref } from 'vue'

export function useSelection<K extends string | number>(keys: () => K[]) {
  const selected: Ref<K[]> = ref([]) as Ref<K[]>
  let anchor: K | null = null

  function isSelected(key: K): boolean {
    return selected.value.includes(key)
  }

  function click(key: K, ev?: MouseEvent | KeyboardEvent) {
    const all = keys()
    if (ev && ev.shiftKey && anchor !== null && all.includes(anchor)) {
      const a = all.indexOf(anchor)
      const b = all.indexOf(key)
      const [lo, hi] = a < b ? [a, b] : [b, a]
      selected.value = all.slice(lo, hi + 1)
      return
    }
    if (ev && (ev.ctrlKey || ev.metaKey)) {
      selected.value = isSelected(key) ? selected.value.filter((k) => k !== key) : [...selected.value, key]
      anchor = key
      return
    }
    selected.value = [key]
    anchor = key
  }

  function ensure(key: K) {
    if (!isSelected(key)) {
      selected.value = [key]
      anchor = key
    }
  }

  function clear() {
    selected.value = []
  }

  function selectAll() {
    selected.value = [...keys()]
  }

  function keep() {
    const all = new Set(keys())
    selected.value = selected.value.filter((k) => all.has(k))
  }

  return { selected, isSelected, click, ensure, clear, selectAll, keep }
}
