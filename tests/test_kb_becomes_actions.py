"""知识库第一段「记录库」改成「常用功能」，老的「罕见情况」挪进公司知识的案例；话术库撤了（2026-10-08）。

用户：「话术库的功能和ai规矩重合了，可以直接砍掉……至于记录库是干什么的，现在有点意义不明，要明确一下用处」；
拍板「改成『常用功能』」（罕见情况挪进公司知识，类型记成「案例」）。

锁：
- `move_notes_to_knowledge`：每条罕见情况交成一页待确认的公司共享「案例」，来历写清，交成了才删原行；
  跑两遍不多交（slug 固定）；公司知识那张表没有时一条都不删；
- AI 工具里没有话术库那三个了；
- 知识库页头的名字。

**同日下午常用功能整个删了**（用户：「常用功能这个库直接删掉，用户的操作习惯可以 ai 总结直接存进个人记忆」）：
`kb_add` / `kb_search` 那两句断言跟着删，页头只剩四段；`move_notes_to_knowledge` 留着（老单机库里的罕见情况照挪），
表没有时当没得挪。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.store import db  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "kb.db"))
    yield c
    c.close()


def _note(conn, title, body="正文") -> int:
    cur = conn.execute("INSERT INTO kb_entries(kind, title, body, action_json) VALUES('note', ?, ?, '')",
                       (title, body))
    conn.commit()
    return int(cur.lastrowid)


def test_notes_move_into_company_knowledge_as_pending_cases(conn) -> None:
    from bll.knowledge import store
    from bll.store.kb_entries import move_notes_to_knowledge

    nid = _note(conn, "客户带料怎么开", "玻璃由客户提供时去掉切割。")
    conn.execute("INSERT INTO kb_entries(kind, title, body, action_json) VALUES('action', '月底对账', 'x', '')")
    conn.commit()
    moved, why = move_notes_to_knowledge(conn)
    assert (moved, why) == (1, "")
    pages, _ = store.list_pages(conn, owner=None, limit=50)
    case = next(p for p in pages if p.slug == f"kb-note-{nid}")
    assert (case.kind, case.status, case.owner, case.title) == ("case", "pending", "", "客户带料怎么开")
    assert case.body == "玻璃由客户提供时去掉切割。" and f"编号 {nid}" in case.source_ref
    kinds = [r[0] for r in conn.execute("SELECT kind FROM kb_entries")]
    assert kinds == ["action"], "罕见情况挪走了，常用功能一条不动"
    # 跑第二遍：没有可挪的了，也不多交
    assert move_notes_to_knowledge(conn) == (0, "")
    assert sum(1 for p in store.list_pages(conn, owner=None, limit=50)[0] if p.slug.startswith("kb-note-")) == 1


def test_a_note_already_in_knowledge_is_not_proposed_twice(conn) -> None:
    from bll.knowledge import store
    from bll.knowledge.model import Page
    from bll.store.kb_entries import move_notes_to_knowledge

    nid = _note(conn, "已经挪过的")
    store.add_page(conn, Page(slug=f"kb-note-{nid}", title="已经挪过的", body="正文", kind="case",
                              status="pending"))
    assert move_notes_to_knowledge(conn) == (1, "")
    assert sum(1 for p in store.list_pages(conn, owner=None, limit=50)[0] if p.slug.startswith("kb-note-")) == 1
    assert conn.execute("SELECT COUNT(*) FROM kb_entries").fetchone()[0] == 0


def test_without_the_knowledge_table_nothing_is_deleted(conn) -> None:
    from bll.store.kb_entries import move_notes_to_knowledge

    _note(conn, "留着的")
    conn.execute("DROP TABLE knowledge_pages")
    conn.commit()
    moved, why = move_notes_to_knowledge(conn)
    assert moved == 0 and why
    assert conn.execute("SELECT COUNT(*) FROM kb_entries").fetchone()[0] == 1


def test_ai_tools_drop_the_remark_library_and_kb_is_actions_only(conn) -> None:
    from bll.ai import tools

    for name in ("search_remarks", "add_remark_template", "confirm_remark_template"):
        assert name not in tools.TOOLS, name
    assert "compose_remark" in tools.TOOLS, "排版备注不碰话术库，留着"
    for name in ("kb_add", "kb_search", "kb_update", "kb_confirm"):
        assert name not in tools.TOOLS, name


def test_moving_notes_is_a_no_op_without_the_old_table(tmp_path) -> None:
    """kb_entries 将来退役、新装的库里没有它：没得挪就是没得挪，不报错。"""
    import sqlite3

    from bll.store.kb_entries import move_notes_to_knowledge

    c = sqlite3.connect(str(tmp_path / "bare.db"))
    c.row_factory = sqlite3.Row
    assert move_notes_to_knowledge(c) == (0, "")
    c.close()


def test_knowledge_header_names() -> None:
    from activity.knowledge_header import KNOWLEDGE_SEGMENTS

    assert [zh for _k, zh in KNOWLEDGE_SEGMENTS] == ["归一词典", "AI 规矩", "公司知识", "行业通识", "用户记忆"]
