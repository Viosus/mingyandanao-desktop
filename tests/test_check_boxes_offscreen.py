"""核对页的新使用逻辑（离屏）。2026-09-11 用户拍板。

原话：「去掉跑核对按键，把文件拖进核对框1、核对框2进行自动核对，点击核对框可以打开当前
订单文件夹或者选择一个订单文件夹，以选择其中文件，设置一个右上角按钮增加核对框数量。」

锁五条：
- 「跑核对」按钮没了，但**发起核对的入口没少**：框里文件一变自动跑；
- 点框给的是「从哪儿选文件」的菜单，没有当前单时第一项置灰（铁律 3）；
- 右上角能加框，框不能少于两个（少于两个就没有「框对框」这回事）；
- 按框比对的结果**不落库**，界面要把这句说在明处，且不给「忽略」这个选项
  （按框发现没有库里的主键，点了只会弹一句内部话，违反铁律 6）；
- 拖进来的文件夹要摊平成里面的单据，同一份文件拖两次只算一次。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

_app = QApplication.instance() or QApplication([])

_CTX = {"order_id": 1, "order_no": "JX260801001", "doc_no": "",
        "customer": "河北金昌达玻璃制品有限公司", "project": "一期"}


def _page(monkeypatch, tmp_path, *, ctx: dict | None = None):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "check_boxes.db")
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO orders(order_no, customer, project_name)"
                 " VALUES('JX260801001','河北金昌达玻璃制品有限公司','一期')")
    conn.commit()
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.check_activity import CheckActivity

    page = CheckActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page.context_provider = (lambda: ctx) if ctx is not None else None
    return page


# ---------------------------------------------------------------- 布局

def test_two_boxes_and_no_run_button(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    assert len(page._boxes) == 2                            # noqa: SLF001
    assert [b.title() for b in page._boxes] == ["核对框 1", "核对框 2"]   # noqa: SLF001
    assert not hasattr(page, "_run_btn"), "「跑核对」按钮该去掉了"
    assert page._add_box_btn.text() == "增加核对框"           # noqa: SLF001


def test_add_and_remove_boxes(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    page.add_box()
    assert [b.title() for b in page._boxes][-1] == "核对框 3"   # noqa: SLF001
    page.remove_box(page._boxes[-1])                          # noqa: SLF001
    assert len(page._boxes) == 2                              # noqa: SLF001


def test_cannot_go_below_two_boxes(monkeypatch, tmp_path) -> None:
    """少于两个框就没有「框对框」这回事——拒绝并说人话，不静默不动。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    said = page.remove_box(page._boxes[0])                    # noqa: SLF001
    assert "至少要留 2 个" in said
    assert len(page._boxes) == 2                              # noqa: SLF001


def test_boxes_are_renumbered_after_removal(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    page.add_box()
    page.remove_box(page._boxes[0])                           # noqa: SLF001
    assert [b.title() for b in page._boxes] == ["核对框 1", "核对框 2"]   # noqa: SLF001


# ---------------------------------------------------------------- 自动核对

def test_files_in_a_box_schedule_a_check_automatically(monkeypatch, tmp_path) -> None:
    """拖进去就自动核对——这就是「去掉跑核对按键」之后的入口。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    f = tmp_path / "料单.xls"
    f.write_bytes(b"not really an xls")
    page._boxes[0].add_paths([str(f)])                        # noqa: SLF001
    assert page._debounce.isActive(), "框里文件变了却没有安排核对"   # noqa: SLF001


def test_drops_are_merged_into_one_run(monkeypatch, tmp_path) -> None:
    """连拖三份文件只跑一次（每份跑一次的话，前两次白读几秒）。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    runs: list = []
    monkeypatch.setattr(page, "run_box_check", lambda: runs.append(1) or "")
    for i in range(3):
        f = tmp_path / f"{i}.xls"
        f.write_bytes(b"x")
        page._boxes[0].add_paths([str(f)])                    # noqa: SLF001
    assert runs == [], "还没到时间就跑了"
    assert page._debounce.isActive()                          # noqa: SLF001


def test_debounce_is_short_for_modules_and_long_for_ai(monkeypatch, tmp_path) -> None:
    """合并连续拖入的那一拍分两档（2026-09-27 模型可用就缺省走 AI）：模块 250ms、AI 1500ms
    ——AI 一趟十几秒到一分钟，人拖第二份慢半拍就白跑一趟；模块一趟一两秒，多等没意义。"""
    from activity import check_activity as ca
    from bll.ai import availability

    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    monkeypatch.setattr(page, "run_box_check", lambda: "")
    monkeypatch.setattr(availability, "llm_available",
                        lambda *a, **k: (False, "模型是演示（mock）模式"))
    f = tmp_path / "a.xls"
    f.write_bytes(b"x")
    page._boxes[0].add_paths([str(f)])                        # noqa: SLF001
    assert page._debounce.interval() == ca._DEBOUNCE_MS == 250   # noqa: SLF001
    page._debounce.stop()                                     # noqa: SLF001
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    g = tmp_path / "b.xls"
    g.write_bytes(b"y")
    page._boxes[1].add_paths([str(g)])                        # noqa: SLF001
    assert page._debounce.isActive()                          # noqa: SLF001
    assert page._debounce.interval() == ca._AI_DEBOUNCE_MS == 1500   # noqa: SLF001


def test_same_file_twice_counts_once(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    f = tmp_path / "料单.xls"
    f.write_bytes(b"x")
    n1, _ = page._boxes[0].add_paths([str(f)])                # noqa: SLF001
    n2, said = page._boxes[0].add_paths([str(f)])             # noqa: SLF001
    assert (n1, n2) == (1, 0) and "已经有了" in said
    assert len(page._boxes[0].paths()) == 1                   # noqa: SLF001


def test_a_dropped_folder_is_flattened_into_its_documents(monkeypatch, tmp_path) -> None:
    """整个订单文件夹拖进来是常事——摊平成里面认得出的单据（口径同客户资料源扫描）。"""
    from bll.check.from_files import expand_paths

    folder = tmp_path / "JX-1"
    folder.mkdir()
    (folder / "料单.xlsx").write_bytes(b"PK\x03\x04" + b"0" * 64)
    (folder / "笔记.txt").write_text("这不是单据", encoding="utf-8")
    files, note = expand_paths([str(folder)])
    assert [Path(p).name for p in files] == ["料单.xlsx"], files
    assert "JX-1" in note and "1 份" in note


def test_empty_boxes_say_so_instead_of_running(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    said = page.run_box_check()
    assert "核对框都是空的" in said


# ---------------------------------------------------------------- 点框选文件

def test_clicking_a_box_offers_where_to_pick_files_from(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    menu = page.show_box_menu(page._boxes[0])                 # noqa: SLF001
    assert isinstance(menu, QMenu)
    texts = [a.text() for a in menu.actions() if a.text()]
    # 2026-09-11 用户报「核对功能没法从云数据库里拉文件」后加的那条排在最前：
    # 它认的是 files 表而不是某个目录，只在云端的文件也拉得回来（真库 79 份里 78 份
    # 本机根本没有实体）。原先那几条本地路径照旧留着。
    assert texts[0] == "从这一单的文件里选（含云端）"
    assert "从电脑上选文件…" in texts
    assert "整个文件夹都放进来…" in texts
    assert "清空这个框" in texts
    # 2026-09-15 用户「所有链接本地盘的接口全都弃用」：三条走本机归档目录 / 已链接目录的路删了
    for gone in ("从本机备份文件夹里选", "从已链接的客户文件夹里选", "在文件管理器里打开当前单文件夹",
                 "选择一个订单文件夹…"):
        assert gone not in texts, f"本地盘入口「{gone}」又长回来了"


def test_without_a_locked_order_the_cloud_item_is_disabled(
        monkeypatch, tmp_path) -> None:
    """没有当前单时**不猜**是哪一单：置灰（铁律 3）。

    2026-09-28 铁律 12：灰着就是灰着，悬停里不再说为什么（原先写「先到资源页点中那一单」）。
    """
    page = _page(monkeypatch, tmp_path, ctx={"order_id": None})
    menu = page.show_box_menu(page._boxes[0])                 # noqa: SLF001
    act = menu.actions()[0]
    assert act.text() == "从这一单的文件里选（含云端）"
    assert not act.isEnabled()
    assert "资源页" not in act.toolTip()
    # 走到这条路上（AI、Win7 扫描直调）也照样不猜：如实说没锁定，不弹对话框
    said = page._pick_from_order_files(page._boxes[0])        # noqa: SLF001
    assert said == "没有当前单。"


def test_the_page_no_longer_has_any_local_folder_route(monkeypatch, tmp_path) -> None:
    """核对页身上不许再有「按本机归档目录找文件」的方法（2026-09-15）。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    for name in ("order_folder", "_pick_from_order_folder", "_open_order_folder",
                 "_pick_from_sources", "_import_from_sources"):
        assert not hasattr(page, name), f"本地盘那条路 {name} 又长回来了"


# ---------------------------------------------------------------- 结果呈现

def _report_and_boxes():
    from bll.check.from_files import Box, BoxFile
    from schemas.order import CheckFinding, CheckReport

    a = Box(label="核对框 1", files=[BoxFile(path="料单.xls", name="料单.xls",
                                             read=True, note="料单，1 张分表共 2 行。")])
    b = Box(label="核对框 2", files=[BoxFile(path="任务单.pdf", name="任务单.pdf",
                                             read=True, note="生产任务单 1 张。")])
    report = CheckReport(
        findings=[CheckFinding(rule_id="box-piece-diff", severity="error",
                               message="玻璃编号「BL-101」两边数量对不上",
                               expected="核对框 1：2", actual="核对框 2：5",
                               where="核对框 1 × 核对框 2")],
        checked_rules=["box-piece-diff"], passed=False,
        summary="核对 1 条规则，发现 1 处错误。")
    return [a, b], report


def test_box_findings_land_in_the_table_with_chinese_rule_names(
        monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    boxes, report = _report_and_boxes()
    page._on_box_checked(boxes, report, "")                   # noqa: SLF001
    # 2026-09-20 起这张表装的是**报告**（一列、一条发现占好几行），不再是五列发现表
    from PySide6.QtCore import Qt

    assert page._table.columnCount() == 1                     # noqa: SLF001
    text = "\n".join(page._table.item(r, 0).text()            # noqa: SLF001
                     for r in range(page._table.rowCount())    # noqa: SLF001
                     if page._table.item(r, 0))                # noqa: SLF001
    assert "两框逐片对账" in text, "规则名要用中文摆出来"
    assert "[必改]" in text, "错误那一条要标出来"
    at = next(r for r in range(page._table.rowCount())         # noqa: SLF001
              if page._finding_at(r) == 0)                     # noqa: SLF001
    rid = page._table.item(at, 0).data(Qt.ItemDataRole.UserRole)   # noqa: SLF001
    assert rid == "box-piece-diff", "原始 rule_id 要留在数据里供追溯"


def test_the_page_says_what_was_read_and_no_longer_says_not_saved(monkeypatch, tmp_path) -> None:
    """跑完说这一次读了哪几份（数据）。「结果不写进数据库。」原先是 09-28 留下的那个事实，
    2026-10-15 用户「检查所有页面上的提醒文字，全删」按提醒删了（不落库这件事本身没变）。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    boxes, report = _report_and_boxes()
    page._on_box_checked(boxes, report, "")                   # noqa: SLF001
    said = page._hint.text()                                  # noqa: SLF001
    assert "不写进数据库" not in said and "核对框 1" in said, said
    # 2026-09-28 铁律 12：只留这个事实，不接「要留档请用右上角「···」里的…」那条下一步
    assert "要留档" not in said and "导入文件到这一单" not in said, said
    assert "按框核对" in page._summary.text()                  # noqa: SLF001
    # 右上角那一句的悬停是这一次用的是哪几份——数据，打着 tipKind
    assert "核对框 1" in page._summary.toolTip()               # noqa: SLF001
    assert page._summary.property("tipKind") == "data"        # noqa: SLF001


def test_box_findings_offer_no_dismiss_option(monkeypatch, tmp_path) -> None:
    """按框发现没有库里的主键，给「忽略」只会弹一句「没有带出主键」（铁律 6）。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    boxes, report = _report_and_boxes()
    page._on_box_checked(boxes, report, "")                   # noqa: SLF001
    menu = QMenu()
    page._extend_menu(menu, page._rows)                       # noqa: SLF001
    assert not [a.text() for a in menu.actions() if "忽略" in a.text()]


def test_db_findings_still_offer_dismiss(monkeypatch, tmp_path) -> None:
    """按库里那一单核对的发现照旧能忽略——新功能不许把旧功能挤掉。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    menu = QMenu()
    page._extend_menu(menu, [{"id": 7, "severity": "error"}])  # noqa: SLF001
    assert [a.text() for a in menu.actions() if "忽略" in a.text()]


def test_refresh_does_not_wipe_the_box_results(monkeypatch, tmp_path) -> None:
    """按框比对正显示着时，刷新（进页、阶段条重算）不许把表格冲成库里那一次。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    boxes, report = _report_and_boxes()
    page._on_box_checked(boxes, report, "")                   # noqa: SLF001
    page.refresh()
    assert page._table.rowCount() > 1, "报告至少有抬头 + 那一条"   # noqa: SLF001
    assert any(page._finding_at(r) == 0                        # noqa: SLF001
               for r in range(page._table.rowCount())), "那一条发现还在"  # noqa: SLF001


def test_box_worker_runs_off_the_gui_thread(monkeypatch, tmp_path) -> None:
    """读一份 380 页的任务单要几秒，必须在工作线程里跑（公司 worker 范式）。"""
    src = (ROOT / "activity" / "check_activity.py").read_text(encoding="utf-8")
    assert "class _BoxCheckWorker(QThread)" in src
    assert "线程里不碰任何 Qt 控件" in src


# ------------------------------------------------- 2026-09-11 用户报的三件

def test_counts_are_on_the_bucket_buttons(monkeypatch, tmp_path) -> None:
    """条数明写在分区按钮上——**总结区 2026-09-17 砍掉之后，这是条数唯一的落点**。

    用户 2026-09-11 报「核对功能没有出总结，很难一眼看出问题在哪里」时加的那段总结区，
    2026-09-17 按用户要求整块砍掉（「总结的功能也没有砍掉」）。它原先摆的三样都没有丢：
    **条数**在这三个按钮上，**对上了什么 / 最集中的几类**在「复制核对报告」那三节里
    （`bll/check/report_text.build`，有 `tests/test_check_report.py` 钉着）。
    页面上不再摆第二处结论——同一件事两个地方说，正是 09-14「晦涩难懂」的成因。
    """
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    page._set_bucket("all")                                      # noqa: SLF001
    page._show_findings([                                        # noqa: SLF001
        {"rule_id": "piece-size", "severity": "error", "message": "料单 1520，任务单 1540",
         "where_text": "编号 A-12"},
        {"rule_id": "piece-size", "severity": "error", "message": "差 20", "where_text": "编号 A-13"},
        {"rule_id": "remark-slot", "severity": "warning", "message": "包装没写箱数",
         "where_text": "备注"},
        {"rule_id": "qty-reconcile", "severity": "info", "message": "任务单未提供",
         "where_text": ""},
    ])
    assert "要处理的（3）" in page._todo_btn.text()               # noqa: SLF001
    assert "没核成的（1）" in page._blocked_btn.text()            # noqa: SLF001
    assert "全部（4）" in page._all_btn.text()                    # noqa: SLF001
    assert not hasattr(page, "_digest"), "总结区应该已经没有了"


def test_an_empty_result_says_which_kind_of_empty_it_is(monkeypatch, tmp_path) -> None:
    """一条发现都没有时，「核对没问题」与「没人忽略过东西」必须分得出来。

    这条保证原先住在总结区的 `_empty_digest_text` 里；总结区砍掉之后挪到了提示条。
    两种处境共用一句话的话，人在「看已忽略」里看到「这一次没有发现问题」
    会以为核对本身没问题（铁律 3）。
    """
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    page._show_findings([])                                      # noqa: SLF001
    assert "没有发现问题" in page._hint.text()                    # noqa: SLF001

    page._show_dismissed = True                                  # noqa: SLF001
    page._show_findings([])                                      # noqa: SLF001
    said = page._hint.text()                                     # noqa: SLF001
    assert "忽略" in said and "没有发现问题" not in said


def test_box_menu_can_pull_this_orders_files_from_the_cloud(monkeypatch, tmp_path) -> None:
    """「核对功能没法从云数据库里拉文件」：要有一条按 files 表挑、且会 ensure_local 的路。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    page._exec_dialogs = False                                   # noqa: SLF001
    # 没有登记文件时如实说、不猜（2026-09-28 铁律 12：只说事实，不再指路去资源页）
    said = page._pick_from_order_files(page._boxes[0])           # noqa: SLF001
    assert "没有单据文件" in said and "资源页" not in said, said

    # 库里有记录（本机没有实体、只有云端）时，要能列出来
    from bll.store import db

    conn = db.connect()
    try:
        conn.execute("INSERT INTO files(order_id, src_path, oss_key, kind, doc_kind)"
                     " VALUES(?, 'C:/nowhere/料单.xlsx', 'erpf/blobs/aa/bb.xlsx',"
                     " 'material_xls', 'material_list')", (_CTX["order_id"],))
        conn.commit()
    finally:
        conn.close()
    rows, _why = page.order_file_rows_or_why()
    assert len(rows) == 1
    assert rows[0]["name"] == "料单.xlsx" and rows[0]["kind_zh"] == "料单"
    assert rows[0]["local"] is False, "本机没有实体——正是要靠云端拉回来的那一类"
    assert page._pick_from_order_files(page._boxes[0]) == "1 份可选。"   # noqa: SLF001


# ---------------------------------------------------------------- 核对报告（2026-09-15）

def test_copy_report_button_really_runs(monkeypatch, tmp_path) -> None:
    """「复制核对报告」按钮真按一次。

    离屏用例的老毛病是只测打桩那条路（Win7 那次 1174 个测试全绿、真机一点就崩，
    根因就是 `_exec_dialogs = False` 把模态整条跳过了）。这里直接 `click()`，
    走的是真槽函数、真剪贴板。
    """
    from schemas.order import CheckTally

    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    page._report_rules = ["area-formula", "contract-vs-material"]     # noqa: SLF001
    page._report_tallies = [                                          # noqa: SLF001
        CheckTally(rule_id="area-formula", compared=75, unit="行"),
        CheckTally(rule_id="contract-vs-material", compared=8, unit="个价档"),
    ]
    page._report_scope = "核对框 1：合同 1 份；核对框 2：料单 1 份（75 行）"  # noqa: SLF001
    page._show_findings([{"rule_id": "material-dup", "severity": "warning",  # noqa: SLF001
                          "where_text": "料单「x.xls」/1-玻璃单/玻璃编号 BL-503",
                          "message": "玻璃编号「BL-503」在这份料单里出现了 2 次"}])

    page._report_btn.click()                                          # noqa: SLF001
    said = page._hint.text()                                          # noqa: SLF001
    assert "核对报告已复制" in said or "取不到剪贴板" in said, said

    from PySide6.QtWidgets import QApplication

    board = QApplication.clipboard()
    if board is None:
        return                      # 这台机器没有剪贴板，上面那句已经如实说了
    text = board.text()
    assert "二、其他可关注的" in text
    assert "合同与料单对账：比了 8 个价档，都对" in text
    assert "面积算得平不平：比了 75 行，都对" in text
    assert "一、要核实的（1 处）" in text
    assert "BL-503" in text


def test_report_button_tooltip_is_just_its_name(monkeypatch, tmp_path) -> None:
    """「复制核对报告」是只有图标的键：悬停与读屏名就是这个名字本身（2026-09-28 铁律 12）。

    接替原先那条「tooltip 照报告真有的那几节说」——那是说明，删了。报告真有哪几节
    由 `report_text` 自己的用例钉着（`test_check_report.py`）。
    """
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    btn = page._report_btn                                             # noqa: SLF001
    assert btn.toolTip() == btn.accessibleName() == "复制核对报告", btn.toolTip()
    more = page._more_btn                                              # noqa: SLF001
    assert more.toolTip() == more.accessibleName() == "更多", more.toolTip()


def test_copy_report_says_so_when_there_is_nothing_to_report(monkeypatch, tmp_path) -> None:
    """还没跑过核对时按它，如实说出不了，不许交一份空报告（铁律 3 / 6）；不再接下一步（铁律 12）。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    said = page._copy_report()                                        # noqa: SLF001
    assert said == "还没有核对结果，出不了报告。", said
    assert page._hint.text() == said                                  # noqa: SLF001


def test_the_report_says_what_reconciled(monkeypatch, tmp_path) -> None:
    """要正面说一句「对上了什么」——**总结区砍掉之后这句话住在核对报告第一节**。

    2026-09-15 用户报「核对两个 excel 竟然有 9 处没核对上」的成因：那一跑里
    8 个价档逐档对上、75 行面积全算平，界面上一个字都没有，只剩 9 条「没核成」。
    那次的修法是在总结区正面说一句；2026-09-17 总结区按用户要求砍掉，
    这句话**没有跟着丢**，它本来就同时写进了报告（报告才是拿去发给人的那份）。
    """
    from schemas.order import CheckTally

    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    page._report_tallies = [                                          # noqa: SLF001
        CheckTally(rule_id="contract-vs-material", compared=8, unit="个价档")]
    page._report_rules = ["contract-vs-material", "drawing-crossref"]  # noqa: SLF001
    page._report_heading = "核对报告 · 按框核对"                       # noqa: SLF001
    page._show_findings([{"rule_id": "drawing-crossref", "severity": "info",  # noqa: SLF001
                          "where_text": "", "message": "没有图纸参与本次核对"}])
    page._copy_report()                                               # noqa: SLF001
    from bll.check.report_text import build

    text = build(page._rows, checked_rules=page._report_rules,        # noqa: SLF001
                 tallies=page._report_tallies)                        # noqa: SLF001
    assert "合同与料单对账：比了 8 个价档，都对" in text


def test_the_report_never_invents_a_count(monkeypatch, tmp_path) -> None:
    """没有计数就一个字都不说——不许拿零条发现反推成「都对」（铁律 3）。"""
    from bll.check.report_text import build

    text = build([], checked_rules=[], tallies=[])
    assert "对上了" not in text and "都对" not in text


def test_emptying_the_boxes_clears_the_report(monkeypatch, tmp_path) -> None:
    """把框清空之后，「复制核对报告」不许再出上一次那份报告。

    2026-09-16 用户报「什么都不放会出现两框逐片对账」的另一半：出报告要用的那四样
    只在跑出结果时换，没人在「这一次没结果」时清过。于是拿掉文件后表格空了，
    报告却照出——抬头「按框核对」、第一节点名「两框逐片对账…跑完没报问题」，
    而框里此刻什么都没放；更糟的是 `_rows` 已空，第二三节全空，
    **残留下来的恰好只有报喜的那一半**。
    """
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    page._report_rules = ["area-formula", "box-piece-diff"]        # noqa: SLF001
    page._report_scope = "核对框 1：料单 1 份（75 行）"              # noqa: SLF001
    page._report_heading = "核对报告 · 按框核对"                    # noqa: SLF001

    said = page.run_box_check()                     # 框里一份文件都没有
    assert "都是空的" in said, said
    assert page._report_rules == [] and not page._report_scope     # noqa: SLF001
    assert "还没有核对结果" in page._copy_report()                  # noqa: SLF001


def test_not_logged_in_is_not_reported_as_no_files(monkeypatch, tmp_path) -> None:
    """2026-09-15：公司库要登录才连（388d6f8）。没登录时「从这一单的文件里选」原先说
    「名下库里还没有登记任何单据文件」——对着一张没打开的库说它是空的。原因要原样带给用户。"""
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    page = _page(monkeypatch, tmp_path,
                 ctx={"order_id": 7, "order_no": "JX260801001", "customer": "甲", "project": "乙"})

    def refuse():
        raise DbUnavailable("这台机器还没登录过公司账号。公司数据库要登录之后才能连。")

    monkeypatch.setattr(db, "connect", refuse)
    said = page._pick_from_order_files(page._boxes[0])            # noqa: SLF001
    assert "还没登录" in said, said
    assert "还没有登记" not in said, "不许把没登录说成没文件"
    assert page.order_file_rows_or_why()[0] == []
