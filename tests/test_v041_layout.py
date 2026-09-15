"""v0.4.1（2026-08-30 二轮反馈）：会话优先级最高的布局语义、表单进工作区、
核对忽略、订单双击定位到页。

用户原话拆成的规则：
1. 没开任何功能 → 对话一直全屏；开启任何界面 → 与会话**五五分**；
2. 索引不自动开启；会话历史不默认开启；（功能栏同理——一切只听按钮）；
3. 会话展开时优先级最高——表单这类功能占**工作区**的位置，不占会话；
4. 订单页双击 → 打开文件并**精准定位到那张任务单所在的页**；
5. 核对页右键错误/提醒 → 「忽略」；忽略跨核对生效、可恢复、如实计数。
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

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.store import db  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    return w


# ---------------------------------------------------------------- 规则 1：五五分

def test_opening_a_page_splits_fifty_fifty(win) -> None:
    win._go("check")                                   # noqa: SLF001
    _app.processEvents()
    chat, _mid, work = win._split.sizes()              # noqa: SLF001
    assert abs(chat - work) <= 2, f"不是五五分:{[chat, work]}"


def test_expand_after_collapse_is_fifty_fifty_not_the_old_layout(win) -> None:
    """收起对话再展开 → 五五分。**不许还原收起前的 400px 老界面**（用户抱怨原话）。"""
    win._go("check")                                   # noqa: SLF001
    win._split.setSizes([400, 0, 1038])                # noqa: SLF001 - 模拟老宽度
    _app.processEvents()
    win.toggle_chat()      # 收
    win.toggle_chat()      # 展
    _app.processEvents()
    chat, _mid, work = win._split.sizes()              # noqa: SLF001
    assert abs(chat - work) <= 2, f"展开回到了老界面:{[chat, work]}"


def test_expand_with_no_workspace_goes_fullscreen(win) -> None:
    """工作区没开时展开对话 = 全屏对话，不是五五分一片空工作区。"""
    assert not win.is_workspace_open()
    win.toggle_chat()      # 收（会先展开工作区）
    _app.processEvents()
    # 手动把工作区收回去再展对话：模拟「对话收着、工作区也收着」不可达，
    # 直接验证启动态本身就是全屏
    from activity.main_window import MainWindow

    w2 = MainWindow()
    w2.resize(1440, 900)
    w2.show()
    _app.processEvents()
    sizes = w2._split.sizes()                          # noqa: SLF001
    assert sizes[2] == 0 and sizes[0] > 1200


def test_expanding_chat_never_summons_the_index(win) -> None:
    """展开对话不许把索引顺手唤出（用户抱怨「甚至还有老的索引界面」）。"""
    win._go("check")                                   # noqa: SLF001
    win.toggle_chat()
    win.toggle_chat()
    _app.processEvents()
    assert not win.is_index_open()
    assert win._index.isHidden()                       # noqa: SLF001


def test_index_open_survives_chat_toggle_and_splits_the_rest(win) -> None:
    """索引是用户自己开的就保持；五五分是刨掉索引后的对半。"""
    win._go("check")                                   # noqa: SLF001
    win.toggle_index()
    _app.processEvents()
    win.toggle_chat()
    win.toggle_chat()
    _app.processEvents()
    chat, mid, work = win._split.sizes()               # noqa: SLF001
    assert win.is_index_open() and mid > 0
    assert abs(chat - work) <= 2


# ---------------------------------------------------------------- 规则 2：不自动开

def test_session_sidebar_is_off_by_default(win) -> None:
    chat = win._chat                                   # noqa: SLF001
    assert chat._sidebar.isHidden()                    # noqa: SLF001
    # 2026-09-15 起收放按钮不在输入框那一排了，挪到最左边缘悬浮：没碰之前它也藏着。
    # 「够不够得着」由 tests/test_sidebar_toggles.py 那几条盯。
    assert chat._sessions_btn.isHidden()               # noqa: SLF001
    win.resize(1700, 950)
    _app.processEvents()
    assert chat._sidebar.isHidden(), "拖宽窗口自动打开了会话历史"   # noqa: SLF001


def test_side_panel_never_auto_shows(win) -> None:
    """功能栏也只听按钮——对话全屏够宽也不自动冒出来。"""
    chat = win._chat                                   # noqa: SLF001
    assert chat._side_panel.isHidden()                 # noqa: SLF001
    chat._sync_compact(1400)                           # noqa: SLF001 - 模拟超宽
    assert chat._side_panel.isHidden()                 # noqa: SLF001
    chat._toggle_side_panel()                          # noqa: SLF001
    assert chat._side_panel.isVisible()                # noqa: SLF001


# ---------------------------------------------------------------- 规则 3：表单进工作区

def test_form_opens_in_workspace_not_in_chat(win) -> None:
    """交付页点「生成合同文书」→ 表单页占工作区，会话一根手指都不动。"""
    win._go("deliver")                                 # noqa: SLF001
    chat_before = win._split.sizes()[0]                # noqa: SLF001
    n_msgs = win._chat._messages.count()               # noqa: SLF001

    page = win._pages["deliver"]                       # noqa: SLF001
    page._contract_btn.click()                         # noqa: SLF001
    _app.processEvents()

    assert win._stack.currentWidget() is win._pages["form"]   # noqa: SLF001
    assert win._pages["form"]._form_cards, "表单没开出来"      # noqa: SLF001
    assert win._split.sizes()[0] == chat_before, "开表单动了会话的宽度"  # noqa: SLF001
    assert win._chat._messages.count() == n_msgs, "表单挤进会话消息流了"  # noqa: SLF001


def test_ai_open_form_lands_on_the_form_page() -> None:
    from activity.ui_actions import resolve

    page, params, problem = resolve("open_form", {"form": "contract"})
    assert not problem
    assert page == "form", "AI 开表单还落在会话里——会话优先级最高，不许占"
    assert params == {"form": "contract"}


def test_chat_form_param_redirects_to_workspace(win) -> None:
    """旧链路 `_go("chat", {"form": …})` 也要转到工作区的表单页。"""
    said = win._go("chat", {"form": "contract"})       # noqa: SLF001
    _app.processEvents()
    assert win._stack.currentWidget() is win._pages["form"]   # noqa: SLF001
    assert "表单" in said


# ---------------------------------------------------------------- 规则 4：双击定位到页

def test_open_at_page_uses_page_anchor(tmp_path, monkeypatch) -> None:
    from bll import files_open

    pdf = tmp_path / "ReportServer.pdf"
    pdf.write_bytes(b"%PDF-1.4 x")
    launched = []
    monkeypatch.setattr(files_open.os, "startfile", lambda t: launched.append(t),
                        raising=False)
    ok, said = files_open.open_at_page(pdf, 37)
    assert ok and "第 37 页" in said
    assert launched and launched[0].startswith("microsoft-edge:")
    assert launched[0].endswith("#page=37")


def test_open_at_page_falls_back_honestly(tmp_path, monkeypatch) -> None:
    """Edge 打不开就退回普通打开，并把页码**告诉用户手动翻**——不假装定位了。"""
    from bll import files_open

    pdf = tmp_path / "单.pdf"
    pdf.write_bytes(b"%PDF-1.4 x")

    def fake_start(target):
        if str(target).startswith("microsoft-edge:"):
            raise OSError("协议被禁")

    monkeypatch.setattr(files_open.os, "startfile", fake_start, raising=False)
    ok, said = files_open.open_at_page(pdf, 5)
    assert ok and "手动翻到第 5 页" in said


def test_open_at_page_non_pdf_just_opens(tmp_path, monkeypatch) -> None:
    from bll import files_open

    xls = tmp_path / "料单.xls"
    xls.write_bytes(b"x")
    launched = []
    monkeypatch.setattr(files_open.os, "startfile", lambda t: launched.append(t),
                        raising=False)
    ok, _said = files_open.open_at_page(xls, 3)
    assert ok and launched == [str(xls)], "非 PDF 没有页的概念，不该拼页码参数"


def test_orders_double_click_is_wired(win) -> None:
    page = win._pages["orders"]                        # noqa: SLF001
    assert hasattr(page, "_open_row_at_page")
    page.refresh()
    if page._rows:                                     # noqa: SLF001
        assert "page_no" in page._rows[0], "行缓存没带 page_no，定位不了页"  # noqa: SLF001


# ---------------------------------------------------------------- 规则 5：核对忽略

@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def _seed_run(conn, findings) -> int:
    conn.execute("INSERT INTO check_runs(passed) VALUES(0)")
    run_id = conn.execute("SELECT id FROM check_runs ORDER BY id DESC").fetchone()[0]
    for sev, rule, where in findings:
        conn.execute(
            "INSERT INTO check_findings(check_run_id, severity, rule_id, where_text)"
            " VALUES(?,?,?,?)", (run_id, sev, rule, where))
    conn.commit()
    return run_id


def test_dismiss_hides_and_survives_rerun(conn) -> None:
    """忽略要跨核对生效：重跑生成的新行按签名自动标掉。"""
    from bll.check.dismiss import apply_dismissals, dismiss_findings

    _seed_run(conn, [("error", "area-formula", "料单/第 3 行"),
                     ("warning", "flow-remark-consistency", "料单/表尾")])
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM check_findings WHERE rule_id='area-formula'")]
    said = dismiss_findings(conn, ids)
    assert "已忽略 1 条错误" in said

    # 重跑：同签名的新行自动被标掉
    run2 = _seed_run(conn, [("error", "area-formula", "料单/第 3 行"),
                            ("error", "area-formula", "料单/第 9 行")])
    n = apply_dismissals(conn, run2)
    assert n == 1, "签名只匹配同一处，不许把别处的错误也吞掉"
    visible = conn.execute(
        "SELECT COUNT(*) FROM check_findings WHERE check_run_id=? AND dismissed=0",
        (run2,)).fetchone()[0]
    assert visible == 1


def test_restore_undoes_both_row_and_signature(conn) -> None:
    from bll.check.dismiss import apply_dismissals, dismiss_findings, restore_findings

    run1 = _seed_run(conn, [("warning", "flow-remark-consistency", "料单/表尾")])
    ids = [r[0] for r in conn.execute("SELECT id FROM check_findings")]
    dismiss_findings(conn, ids)
    said = restore_findings(conn, ids)
    assert "已恢复 1 条" in said
    assert conn.execute("SELECT COUNT(*) FROM check_dismissals").fetchone()[0] == 0
    run2 = _seed_run(conn, [("warning", "flow-remark-consistency", "料单/表尾")])
    assert apply_dismissals(conn, run2) == 0, "恢复之后签名还在，重跑又被吞了"


def test_dismissed_excluded_from_stage_and_pipeline(conn) -> None:
    """忽略过的错误不算进阶段角标，也不拦流水线——但都如实带一句。"""
    from bll.check.dismiss import dismiss_findings
    from bll.workflow.stages import _stage_check

    _seed_run(conn, [("error", "area-formula", "料单/第 3 行")])
    st = _stage_check(conn, None)
    assert st.state == "blocked"

    ids = [r[0] for r in conn.execute("SELECT id FROM check_findings")]
    dismiss_findings(conn, ids)
    st = _stage_check(conn, None)
    assert st.state != "blocked", "忽略了还挡着推进"
    assert "已忽略" in st.detail, "角标不算了但要如实说有几条被忽略"


def test_check_report_tool_mentions_ignored(conn) -> None:
    from bll.ai.tools import TOOLS
    from bll.check.dismiss import dismiss_findings

    _seed_run(conn, [("error", "area-formula", "料单/第 3 行"),
                     ("warning", "flow-remark-consistency", "料单/表尾")])
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM check_findings WHERE severity='error'")]
    dismiss_findings(conn, ids)
    out = TOOLS["get_check_report"].handler(conn, {})
    assert "被用户忽略" in out
    assert "area-formula" not in out, "已忽略的还出现在主列表里"


def test_check_page_menu_and_toggle(win) -> None:
    page = win._pages["check"]                         # noqa: SLF001
    assert hasattr(page, "_extend_menu") and hasattr(page, "_toggle_dismissed")
    assert page._dismissed_btn.text() == "看已忽略"     # noqa: SLF001


def test_no_duplicate_keys_in_migration_dict() -> None:
    """_ADDED_COLUMNS 不许有重键——dict 重键静默覆盖，迁移会悄悄失效
    （2026-08-30 踩过：dismissed 那段被 v0.3 的 check_findings 段吞了）。"""
    import ast

    src = (ROOT / "bll" / "store" / "db.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        # 带类型标注的赋值是 AnnAssign 不是 Assign（这里就栽过一次）
        target = getattr(node, "target", None)
        if isinstance(node, ast.AnnAssign) and getattr(target, "id", "") == "_ADDED_COLUMNS":
            keys = [k.value for k in node.value.keys if isinstance(k, ast.Constant)]
            assert len(keys) == len(set(keys)), f"迁移表有重键:{sorted(keys)}"
            break
    else:
        raise AssertionError("没找到 _ADDED_COLUMNS")
