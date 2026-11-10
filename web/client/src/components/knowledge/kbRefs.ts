// 知识库那张表拖出来的几行（2026-11-08，照电脑版 ui/widgets/folder_tree.make_refs_mime / refs_in）：
// 拖到左边文件夹树上某一格 = 放进那个文件夹。格式 JSON {section: 页签键, refs: [页的编号…]}，页签对不上不收
// （公司知识的行拖不进行业通识那棵树）。只给复制（effectAllowed copy）：拖到桌面、资源管理器上什么都不会被搬走。

export const KB_REFS_MIME = 'application/x-brain-kb-refs'

/** 起拖时把这几页装进去；一页都没有回 false（调用方据此不起拖） */
export function putRefs(data: DataTransfer | null, section: string, refs: string[]): boolean {
  const picked = refs.map((r) => String(r ?? '')).filter((r) => r.trim())
  if (!data || !picked.length) return false
  data.setData(KB_REFS_MIME, JSON.stringify({ section, refs: picked }))
  data.effectAllowed = 'copy'
  return true
}

/** 拆出这一棵树（`section`）收的那几页：不是这个格式回 null；格式对、页签对不上或内容坏了回空 */
export function refsIn(data: DataTransfer | null, section: string): string[] | null {
  if (!data || !Array.from(data.types || []).includes(KB_REFS_MIME)) return null
  try {
    const got = JSON.parse(data.getData(KB_REFS_MIME) || '{}')
    if (!got || typeof got !== 'object' || String(got.section || '') !== section || !Array.isArray(got.refs)) return []
    return got.refs.map((r: unknown) => String(r ?? '')).filter((r: string) => r.trim())
  } catch {
    return []
  }
}
