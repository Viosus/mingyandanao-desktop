"""v0.4.1（2026-08-30 二轮反馈）：会话优先级最高的布局语义、表单进工作区、
核对忽略、订单双击定位到页。

用户原话拆成的规则：
1. 没开任何功能 → 对话一直全屏；开启任何界面 → 与会话**五五分**；
2. 索引不自动开启；会话历史不默认开启；（功能栏同理——一切只听按钮）；
3. 会话展开时优先级最高——表单这类功能占**工作区**的位置，不占会话；
4. 订单页双击 → 打开文件并**精准定位到那张任务单所在的页**；
5. 核对页右键错误/提醒 → 「忽略」；忽略跨核对生效、可恢复、如实计数。

2026-09-24 照抄得到大脑改版（CLAUDE.md「外壳换成得到大脑那样」第 2、4 点，用户明说要照抄才改的）
把规则 1 换成了新形态：「没开功能时对话全屏」变成「侧栏点明言AI 时对话占满工作区」；
「开任何界面就五五分」变成「**AI 栏打开时五五分；AI 开页面时对话留在右边**」。启动态改成
首页、AI 栏收着（tests/test_v04_pages.py 与 tests/test_shell_layout_offscreen.py 锁）。
索引栏退休，规则 2 里「索引不自动开」那半句没有对象了（索引的活由 Ctrl+K 快速跳转接了，
tests/test_quick_search.py 锁）；「会话历史 / 功能栏只听按钮」照旧。
判「开没开、多宽」一律走 `is_*()` / `ps.work_width(win)` / `chat_width()`，不拿 `sizes()[n]` 数格子。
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
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()


#: 五五分的容差：两格中间那条 8px 的缝（`main_window._PANEL_GAP`）怎么摊是 Qt 的事，
#: 摊不匀最多差这一条缝；老界面（400 对 1000 上下）差的是几百像素，一眼分得出来
_HALF_SLACK = 8


# ---------------------------------------------------------------- 规则 1：五五分

def test_opening_a_page_from_the_ai_page_splits_fifty_fifty(win) -> None:
    """人在明言AI 页上（对话占满），AI 开核对页：页面在左、对话留在右，**五五分**。

    这是「开启任何界面就与会话五五分」的新形态（`_go_keep_chat`）。从 AI 栏收着的状态
    打开 AI 栏那条五五分由 tests/test_shell_layout_offscreen.py 锁。
    """
    win._go("chat")                                    # noqa: SLF001
    _app.processEvents()
    said = win._chat.navigate_handler("check", None)   # noqa: SLF001 - AI 发起的跳转
    _app.processEvents()
    assert said
    assert win.current_page_key() == "check"
    assert win.chat_mode() == "panel", "AI 开了页面，对话被整个收掉了"
    work, chat = ps.work_width(win), win.chat_width()
    assert abs(chat - work) <= _HALF_SLACK, f"不是五五分:{[work, chat]}"


def test_expand_after_collapse_is_fifty_fifty_not_the_old_layout(win) -> None:
    """收起对话再展开 → 五五分。**不许还原收起前的 400px 老界面**（用户抱怨原话）。"""
    win._go("check")                                   # noqa: SLF001
    win.open_ai_panel(focus=False)
    win._split.setSizes([1038, 400])                   # noqa: SLF001 - 模拟老宽度
    _app.processEvents()
    assert win.toggle_chat() is False      # 收
    assert win.toggle_chat() is True       # 展
    _app.processEvents()
    work, chat = ps.work_width(win), win.chat_width()
    assert chat > 0 and abs(chat - work) <= _HALF_SLACK, f"展开回到了老界面:{[work, chat]}"


def test_the_ai_page_fills_the_column_not_half_an_empty_workspace(win) -> None:
    """工作区没开时对话 = 占满，不是五五分摆半边空工作区。

    旧版这条锁的是「启动态本身就是全屏对话」；启动改成首页之后（2026-09-24），
    工作区收着的唯一形态是侧栏点「明言AI」。眼睛那条路（主窗口在桌面上时点「明言AI」那个泡、
    双击眼睛，都走 `EyeController._open_chat_in_window`）在这种形态下也只许保持占满，不许劈出一半空白。
    （原先这里调的是旧名字 `MainWindow.show_chat()`，2026-10-04 只剩用例在调、删了，改走眼睛这条活路。）
    """
    win._go("chat")                                    # noqa: SLF001
    _app.processEvents()
    assert win.is_chat_page() and not win.is_workspace_open()
    assert ps.work_width(win) == 0
    assert win.chat_width() >= win._split.width() - 2, (    # noqa: SLF001
        f"对话没占满:{win.chat_width()} / {win._split.width()}")   # noqa: SLF001

    win._eye_ctl.on_bubble_picked("chat")             # noqa: SLF001
    _app.processEvents()
    assert win.is_chat_page() and ps.work_width(win) == 0, "工作区没开，展开对话却劈出了半边空白"


def test_expanding_chat_never_summons_other_panels(win) -> None:
    """展开对话不许把别的栏顺手唤出（用户抱怨「甚至还有老的索引界面」）。

    索引栏 2026-09-24 退休，分栏里只剩 [工作区 | AI 栏] 两格；AI 栏里的会话列表、
    右侧功能栏也一样——展开对话只展开对话，别的都还是人上次摆的样子（这里是收着）。
    """
    win._go("check")                                   # noqa: SLF001
    win.toggle_chat()
    win.toggle_chat()
    win.toggle_chat()
    _app.processEvents()
    chat = win._chat                                   # noqa: SLF001
    assert win.chat_mode() == "panel"
    assert win._split.count() == 2, "分栏里多出了一格"   # noqa: SLF001
    assert not hasattr(win, "_index"), "老的索引栏又回来了"
    assert chat._sidebar.isHidden(), "展开对话顺手把会话历史打开了"   # noqa: SLF001
    assert chat._side_panel.isHidden(), "展开对话顺手把功能栏打开了"  # noqa: SLF001


# 原先这里还有 test_index_open_survives_chat_toggle_and_splits_the_rest（索引开着时五五分
# 刨掉索引再对半）。索引栏 2026-09-24 整个退休（ui/widgets/index_panel.py 已删），这条组合
# 没有对象了；索引「客户、合同树、常用功能」的活由 Ctrl+K 快速跳转接了，见
# tests/test_quick_search.py 与 tests/test_shell_layout_offscreen.py 的 test_ctrl_k_opens_the_quick_switcher。


# ---------------------------------------------------------------- 规则 2：不自动开

def test_session_sidebar_is_off_by_default(win) -> None:
    """会话历史默认收着，拖宽窗口也不自动开。

    2026-09-24 起启动时对话整个收着：先把它摆成最宽的那种（占满工作区）再看，
    不然测的是一个藏着的东西；再挪到右半边看一次。
    """
    chat = win._chat                                   # noqa: SLF001
    win.show_chat_page(focus=False)
    _app.processEvents()
    assert chat._sidebar.isHidden()                    # noqa: SLF001
    # 收放键是面板头上的「对话历史」（2026-09-26 起列表开在消息流右边那一列）：没点之前
    # 那一列也不占位。「够不够得着」由 tests/test_sidebar_toggles.py 那几条盯。
    assert chat._right_col.isHidden()                  # noqa: SLF001
    win.resize(1700, 950)
    _app.processEvents()
    assert chat._sidebar.isHidden(), "拖宽窗口自动打开了会话历史"   # noqa: SLF001

    win.open_ai_panel(focus=False)
    _app.processEvents()
    assert chat._sidebar.isHidden(), "挪到右半边时自动打开了会话历史"  # noqa: SLF001


def test_side_panel_never_auto_shows(win) -> None:
    """功能栏也只听按钮——对话占满够宽也不自动冒出来。"""
    chat = win._chat                                   # noqa: SLF001
    win.show_chat_page(focus=False)                    # 先把对话摆出来（启动时收着）
    _app.processEvents()
    assert chat._side_panel.isHidden()                 # noqa: SLF001
    chat._sync_compact(1400)                           # noqa: SLF001 - 模拟超宽
    assert chat._side_panel.isHidden()                 # noqa: SLF001
    chat._toggle_side_panel()                          # noqa: SLF001
    assert chat._side_panel.isVisible()                # noqa: SLF001


# ---------------------------------------------------------------- 规则 3：表单进工作区

def test_form_opens_in_workspace_not_in_chat(win) -> None:
    """交付页点「生成合同文书」，表单页占工作区，会话一根手指都不动。

    2026-09-24 起会话在右半边、启动时收着：先把它打开，才谈得上「不动它」。
    """
    win.open_ai_panel(focus=False)
    win._go("deliver")                                 # noqa: SLF001
    _app.processEvents()
    chat_before = win.chat_width()
    assert chat_before > 0
    n_msgs = win._chat._messages.count()               # noqa: SLF001

    page = win._pages["deliver"]                       # noqa: SLF001
    page._contract_btn.click()                         # noqa: SLF001
    _app.processEvents()

    assert win._stack.currentWidget() is win._pages["form"]   # noqa: SLF001
    assert win._pages["form"]._form_cards, "表单没开出来"      # noqa: SLF001
    assert win.chat_mode() == "panel", "开表单把会话收掉了"
    assert win.chat_width() == chat_before, "开表单动了会话的宽度"
    assert win._chat._messages.count() == n_msgs, "表单挤进会话消息流了"  # noqa: SLF001


def test_ai_open_form_lands_on_the_form_page() -> None:
    from activity.ui_actions import resolve

    page, params, problem = resolve("open_form", {"form": "contract"})
    assert not problem
    assert page == "form", "AI 开表单还落在会话里——会话优先级最高，不许占"
    assert params == {"form": "contract"}


def test_chat_form_param_redirects_to_workspace(win) -> None:
    """旧链路 `_go("chat", {"form": …})` 也要转到工作区的表单页。

    会话优先级最高：表单占工作区，对话留在右边（2026-09-24 起对话在右半边），不是被表单顶掉。
    """
    said = win._go("chat", {"form": "contract"})       # noqa: SLF001
    _app.processEvents()
    assert win._stack.currentWidget() is win._pages["form"]   # noqa: SLF001
    assert "表单" in said
    assert win.chat_mode() == "panel", "开表单把对话收掉了"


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
    """Edge 打不开就退回普通打开，并把页码**如实说出来**——不假装定位了。

    2026-09-28 铁律 12：页码是数据照说，原先后面那句「请手动翻到第 N 页」是下一步，删了；
    锁的仍是「没定位成就不许说定位了」，以及页码一个字不少。"""
    from bll import files_open

    pdf = tmp_path / "单.pdf"
    pdf.write_bytes(b"%PDF-1.4 x")

    def fake_start(target):
        if str(target).startswith("microsoft-edge:"):
            raise OSError("协议被禁")

    monkeypatch.setattr(files_open.os, "startfile", fake_start, raising=False)
    ok, said = files_open.open_at_page(pdf, 5)
    assert ok and "第 5 页" in said, said
    assert "定位到第" not in said, "没定位成就不许说定位了"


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
    """资源页双击订单行 = 进这一单的文件夹。任务单明细表连同它的「双击定位到 PDF 那一页」
    2026-10-04 D2 删了（那张表 2026-09-08 起就不在布局里）；`open_at_page` 核对页还在用，上面三条锁着。"""
    page = win._pages["orders"]                        # noqa: SLF001
    assert not hasattr(page, "_open_row_at_page")
    page.refresh()
    if page._order_rows:                               # noqa: SLF001
        oid = page._order_rows[0].get("id")            # noqa: SLF001
        page._orders_table.cellDoubleClicked.emit(0, 0)    # noqa: SLF001
        assert page.folder_key() == oid
        page.leave_folder()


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
    """「看已忽略」2026-09-27 起是右上角「···」里一条可勾选的菜单项（那颗键没了）。"""
    page = win._pages["check"]                         # noqa: SLF001
    assert hasattr(page, "_extend_menu") and hasattr(page, "_toggle_dismissed")
    assert not hasattr(page, "_dismissed_btn")
    page._exec_dialogs = False                         # noqa: SLF001
    act = next(a for a in page.show_page_menu().actions() if a.text() == "看已忽略的发现")
    assert act.isCheckable() and not act.isChecked()
    page._show_dismissed = True                        # noqa: SLF001
    act = next(a for a in page.show_page_menu().actions() if a.text() == "看已忽略的发现")
    assert act.isChecked(), "勾的状态要跟着现在显不显示已忽略走"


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
