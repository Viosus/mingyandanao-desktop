"""资源页「按关键词定位」不再翻一张看不见的表（2026-10-04 卡顿与瘦身 D2，离屏）。

资源页原先建着两张不挂进任何布局的表（任务单明细、沟通记录），连同右键移动 / 删除、双击定位到 PDF
那一页、「导入聊天记录」——人一样都够不着。AI 带关键词跳过来时，为了在那张表的格子里找字，界面线程上
把**全部**任务单整行取回来（共库上几百行）再逐格摆进去。用户拍板「全部按建议删」之后：

1. 按关键词定位只走一次连库两句（COUNT + LIMIT 1，`order_filter.locate_task_sheet`），一行任务单明细
   都不整行取、一条沟通记录都不取；没命中只一句；
2. 回的那句话照旧：「含「X」的有 N 张，已定位到第一张「…」」/「已定位到「…」」，归了单就进那一单的
   文件夹，没归单如实说；任务单没命中而订单命中时照旧打开那一单；
3. 叠着检索栏现在的条件找；
4. 那两张表与它们的处理函数不再回来（源码扫描）。
"""

from __future__ import annotations

import os
import re
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


class _Count:
    def __init__(self) -> None:
        self.connects = 0
        self.statements: list[str] = []
        self.on = False

    def reset(self) -> None:
        self.connects = 0
        self.statements = []
        self.on = True

    def stmt(self, sql: str) -> None:
        if self.on and threading.current_thread() is threading.main_thread():
            self.statements.append(" ".join(str(sql).split()))


def _page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "locate.db")
    real = db_mod.connect
    conn = real(db_path)
    oid = conn.execute("INSERT INTO orders(contract_no, customer, project_name)"
                       " VALUES('JX-A', '山东冠鲁玻璃', '歇甲庄')").lastrowid
    conn.execute("INSERT INTO orders(contract_no, customer, project_name)"
                 " VALUES('JX-B', '别家', '只有订单的项目')")
    for i in range(30):
        conn.execute("INSERT INTO task_sheets(order_id, task_no, customer, project_name, order_date)"
                     " VALUES(?,?,?,?,?)",
                     (oid if i % 2 == 1 else None, f"T{i:03d}", "山东冠鲁玻璃" if i < 20 else "别家",
                      "歇甲庄", "2026-08-01"))
    conn.execute("INSERT INTO chat_messages(order_id, customer, sender, content, sent_at)"
                 " VALUES(?, '山东冠鲁玻璃', '张三', '玻璃什么时候到', '2026-09-10 10:00')", (oid,))
    conn.commit()
    conn.close()
    count = _Count()

    def counted(p=None):
        c = real(db_path)
        if count.on and threading.current_thread() is threading.main_thread():
            count.connects += 1
        c.set_trace_callback(count.stmt)
        return c

    monkeypatch.setattr(db_mod, "connect", counted)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    monkeypatch.setattr(page.inbox_board, "recheck", lambda *a, **k: None)
    page.refresh()
    return page, oid, count


def test_keyword_locating_is_one_connection_and_two_statements(monkeypatch, tmp_path) -> None:
    page, _oid, count = _page(monkeypatch, tmp_path)
    count.reset()
    said = page.apply_params({"keyword": "T01"})          # T010..T019，T010 没归单：留在列表层
    assert said == "已打开资源页，含「T01」的有 10 张，已定位到第一张「T010」，这张任务单还没归到任何一单。", said
    assert count.connects == 1, count.connects
    assert len(count.statements) == 2, count.statements
    locate = [s for s in count.statements if "task_sheets" in s and "LIKE" in s]
    assert len(locate) == 2, count.statements
    assert locate[0].startswith("SELECT COUNT(*)") and locate[1].endswith("LIMIT 1"), locate
    assert not any(s.startswith("SELECT * FROM task_sheets") and "LIMIT" not in s
                   for s in count.statements), "又把全部任务单整行取回来了"
    assert not any("chat_messages" in s and "UNION" not in s for s in count.statements), "又在取沟通记录"


def test_no_hit_is_one_statement_and_says_not_found(monkeypatch, tmp_path) -> None:
    page, _oid, count = _page(monkeypatch, tmp_path)
    count.reset()
    said = page.apply_params({"keyword": "查无此单"})
    assert said == "已打开资源页，订单台账里没找到含「查无此单」的单据。"
    assert count.connects == 1 and len(count.statements) == 1, count.statements


def test_reply_sentences_and_folder_jump(monkeypatch, tmp_path) -> None:
    page, oid, _count = _page(monkeypatch, tmp_path)
    said = page.apply_params({"keyword": "T003"})            # 归在 JX-A 名下
    assert "已定位到「T003」" in said and page.folder_key() == oid, said
    said = page.apply_params({"keyword": "T002"})            # 没归单：留在列表层
    assert "已定位到「T002」，这张任务单还没归到任何一单" in said and page.folder_key() is None, said
    said = page.apply_params({"keyword": "只有订单"})         # 任务单没命中、订单命中：打开那一单
    assert "JX-B" in said and page.folder_key() is not None, said


def test_keyword_search_respects_the_search_box(monkeypatch, tmp_path) -> None:
    page, _oid, _count = _page(monkeypatch, tmp_path)
    assert "含「歇甲庄」的有 30 张" in page.apply_params({"keyword": "歇甲庄"})
    page._f_customer.setText("别家")                          # noqa: SLF001 - T020..T029
    page.refresh()
    said = page.apply_params({"keyword": "歇甲庄"})
    assert "含「歇甲庄」的有 10 张，已定位到第一张「T020」" in said, said


def test_hidden_sub_uis_stay_deleted() -> None:
    src = (ROOT / "activity" / "orders_activity.py").read_text(encoding="utf-8")
    for gone in ("_build_sheets_box", "_build_chat_tab", "want_hidden_tables", "_ensure_hidden_tables",
                 "import_chat_path", "_fill_chat", "_fill_ledger_table", "_move_rows", "_open_row_at_page",
                 "delete_selected_sheets", "filter_task_sheets(conn, **self._filters"):
        assert gone not in src, gone
    # 资源页不取沟通记录：每一处 build_overview 都明写 include_chat=False
    calls = [src[m.end():m.end() + 160] for m in re.finditer(r"build_overview\(", src)]
    assert calls and all("include_chat=False" in c for c in calls), calls
