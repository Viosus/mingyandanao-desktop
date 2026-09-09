"""会话删除（反馈第 2 条）与话术库新增（反馈第 1 条）。

两条抱怨的共同点：**能力不对称**。
- 会话能建不能删——`delete_session` 全库 grep 零命中，界面也没有任何入口；
- 归一词典页签有完整增删改，话术库页签只能查和删，加不了。

删除这一条尤其要小心：`chat_turns.session_id` 上**既没有外键也没有 CASCADE**
（全库都靠列名约定连表），只删会话表会留下永远读不到的孤儿轮次。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.ai.chat_service import ChatService  # noqa: E402
from bll.remarks.library import add_template, known_processes  # noqa: E402
from bll.store import db  # noqa: E402


@pytest.fixture
def svc(tmp_path):
    return ChatService(db_path=str(tmp_path / "erpf.db"), cfg={"mock": True})


# ---------------------------------------------------------------- 会话删除

def test_delete_session_takes_its_turns_with_it(svc) -> None:
    """删会话必须连轮次一起删干净——没有外键兜底，靠的是同事务两条 DELETE。"""
    sid = svc.create_session("要删掉的")
    keep = svc.create_session("要留着的")
    svc._save_turn(sid, "user", "第一句")       # noqa: SLF001
    svc._save_turn(sid, "assistant", "回一句")  # noqa: SLF001
    svc._save_turn(keep, "user", "别动我")      # noqa: SLF001

    said = svc.delete_session(sid)
    assert "已删除" in said and "2 条" in said

    conn = db.connect(svc._db_path)             # noqa: SLF001
    try:
        assert conn.execute("SELECT COUNT(*) FROM chat_sessions").fetchone()[0] == 1
        orphans = conn.execute(
            "SELECT COUNT(*) FROM chat_turns WHERE session_id = ?", (sid,)).fetchone()[0]
        assert orphans == 0, "留下了读不到的孤儿轮次"
        assert conn.execute(
            "SELECT COUNT(*) FROM chat_turns WHERE session_id = ?",
            (keep,)).fetchone()[0] == 1, "把别的会话也删了"
    finally:
        conn.close()


def test_delete_missing_session_says_so(svc) -> None:
    """删一个已经不在的会话：如实说，不假装删成功（铁律 3）。"""
    assert "不在了" in svc.delete_session(9999)


def test_session_list_has_a_delete_entry() -> None:
    """界面上真的有删除入口——bll 有能力而界面没入口，等于用户还是删不掉。"""
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    from PySide6.QtCore import Qt

    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    # 枚举名两边取法不同：PySide6 的 .name 是 str，PySide2（Win7 版）是 bytes。
    # 比对枚举值本身，两个绑定都稳。
    assert (page._session_list.contextMenuPolicy()                             # noqa: SLF001
            == Qt.ContextMenuPolicy.CustomContextMenu)
    assert callable(page._session_menu)                                        # noqa: SLF001
    assert callable(page._delete_session)                                      # noqa: SLF001


# ---------------------------------------------------------------- 话术库新增

@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def test_add_template_lands_as_pending(conn) -> None:
    """人手加的也走「待确认」——手滑打错的话术不该直接被当成标准话术引用。"""
    created, said = add_template(conn, "中空", "充氩气、黑色结构胶")
    assert created and "待确认" in said
    row = conn.execute("SELECT process, text, status, source_ref"
                       " FROM remark_templates").fetchone()
    assert row["process"] == "中空" and row["status"] == "pending"


def test_add_template_counts_instead_of_duplicating(conn) -> None:
    """同一句话第二次进来是计数，不是存两条。"""
    add_template(conn, "包装", "木箱、竖片")
    created, said = add_template(conn, "包装", "木箱、竖片")
    assert not created and "已经有了" in said
    assert conn.execute("SELECT COUNT(*) FROM remark_templates").fetchone()[0] == 1
    # 出现次数记到 2：这句话在两份单据里都出现过，本来就该计数
    assert conn.execute("SELECT seen_count FROM remark_templates").fetchone()[0] == 2


def test_add_template_rejects_unknown_process(conn) -> None:
    """工序名不在名册里就明确拒绝，并把可用的列出来（铁律 6 说人话）。"""
    created, said = add_template(conn, "抛光打蜡", "随便写点")
    assert not created and "不在工序名册里" in said
    assert conn.execute("SELECT COUNT(*) FROM remark_templates").fetchone()[0] == 0


def test_add_template_rejects_empty_text(conn) -> None:
    created, said = add_template(conn, "钢化", "   ")
    assert not created and "空的" in said


def test_global_line_has_no_process(conn) -> None:
    """全局说明行（没有工序前缀）是合法的——ERP 备注里第一行常常就是它。"""
    created, _said = add_template(conn, "", "本产品所有玻璃均为钢化")
    assert created
    assert conn.execute("SELECT process FROM remark_templates").fetchone()[0] == ""


def test_process_roster_comes_from_config() -> None:
    """工序名册来自 config，不是写死在页面里（铁律 4）。"""
    names = known_processes()
    assert "中空" in names and "钢化" in names


def test_ai_tool_and_page_share_one_write_path() -> None:
    """AI 工具与词典页调的是同一个函数——两处各写一遍迟早口径分叉。"""
    src = (ROOT / "bll" / "ai" / "tools.py").read_text(encoding="utf-8")
    assert "from bll.remarks.library import add_template" in src
    page = (ROOT / "activity" / "dict_activity.py").read_text(encoding="utf-8")
    assert "from bll.remarks.library import add_template" in page
    # 页面不许反过来 import AI 工具层
    assert "from bll.ai.tools import" not in page
