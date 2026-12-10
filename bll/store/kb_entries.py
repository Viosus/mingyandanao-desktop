"""记录库 / 常用功能（`kb_entries`）剩下的最后一件事：把老的「罕见情况」挪进公司知识（2026-10-08）。

这张表的来历：原名记录库（罕见情况 kind=note + 常用功能 kind=action），2026-09-29 收了写入口、加了「待确认」；
2026-10-08 上午改名「常用功能」（只管一键跳到某一页的快捷），罕见情况挪进公司知识的「案例」；
**同日下午常用功能整个删了**（用户：「常用功能这个库直接删掉，用户的操作习惯可以 ai 总结直接存进个人记忆」）——
知识库那一段、Ctrl+K 的「知识库」「常用功能」两组、对话右栏的「快捷动作」、AI 的 kb_search / kb_add / kb_update /
kb_confirm 一起删了；操作习惯改由程序在后台按使用记录总结进用户记忆（`bll/knowledge/profile.py`）。

**表本身还在**（同日撤掉的话术库 `remark_templates` 一样）：老客户端的 `verify_schema` 还要求它在，等每一台机器都升上来
之后再照 2026-10-05「退役的五张表」那一套一起退役。程序这一侧只剩下面这一个函数还读它——老单机库里可能还躺着罕见情况，
挪过去一条不丢。kind='action' 的行（常用功能）不挪、不删：一键跳转的快捷没有对应的去处，留在表里等整张表退役。
"""

from __future__ import annotations


def move_notes_to_knowledge(conn) -> tuple[int, str]:
    """把老的「罕见情况」（kind=note）挪进公司知识，类型记成「案例」（2026-10-08 用户拍板：记录库改成「常用功能」，
    罕见情况和公司知识的案例是一回事）。返回 (挪了几条, 没挪成时为什么——空串 = 都挪了或本来就没有)。

    - 交成**待确认**的公司共享页（`store.add_page`，提议人人可，不看谁在跑），审核的人在「公司知识」里确认才发给 AI；
      来历写「从记录库挪来（编号 N）」；
    - **幂等**：页的 slug 固定是 `kb-note-<编号>`，公司库里已经有这一页就不再交（别的电脑先挪过、或上一次插进去了
      却没删成）；交成了（或本来就有）才删掉 `kb_entries` 那一行——交不成就留着，下次再试，一条都不丢；
    - 公司知识那张表还没建、库连不上：一条都不删，原因原样交回去。
    启动时在后台跑一次（`bll/knowledge/startup.warm`）。2026-10-08 实查锦绣前程公司库 `kb_entries` 是 0 行。
    """
    from bll.knowledge import store
    from bll.knowledge.model import Page

    try:
        rows = conn.execute("SELECT id, title, body FROM kb_entries WHERE kind = 'note' ORDER BY id").fetchall()
    except Exception as exc:  # noqa: BLE001 - 表没有（新装、将来退役之后）就没什么可挪的；别的错照实交回去
        msg = str(exc).lower()
        if "no such table" in msg or "1146" in msg or "doesn't exist" in msg:
            return 0, ""
        return 0, f"罕见情况没挪进公司知识：读不出老表（{type(exc).__name__}）"
    moved = 0
    for r in rows:
        nid = int(r["id"])
        slug = f"kb-note-{nid}"
        try:
            found = conn.execute(f"SELECT id FROM {store.TABLE} WHERE owner = '' AND slug = ?", (slug,)).fetchone()
        except Exception as exc:  # noqa: BLE001 - 表没建 / 库断了：一条都不删
            return moved, store._trouble(exc, "罕见情况没挪进公司知识")      # noqa: SLF001
        if found is None:
            title = str(r["title"] or "").strip() or f"记录库第 {nid} 条"
            page = Page(slug=slug, title=title, body=str(r["body"] or "").strip() or title, kind="case",
                        feature="any", status="pending", owner="", source="db",
                        source_ref=f"从记录库挪来（编号 {nid}）")
            ok, said = store.add_page(conn, page, updated_by="程序（记录库撤掉）")
            if not ok:
                return moved, said
        conn.execute("DELETE FROM kb_entries WHERE id = ? AND kind = 'note'", (nid,))
        conn.commit()
        moved += 1
    return moved, ""
