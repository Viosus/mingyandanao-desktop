"""底栏闲着时一个字不说（离屏，2026-09-28 铁律 12「界面上不写提示」）。

用户原话：「你做设计的习惯太差，很喜欢在一个功能旁边加很多备注，我现在需要你系统性地排查所有的提示，
不管有没有用，全部都删掉，如果我需要我会让你加回来。」底栏上删掉的是：
- 左边那句「系统运行正常」（没人查过的闲话；连上库之后左边就是空的）；
- 右边统计在读出来之前挂着的「正在读取统计…」（开机时空着，读出来才有字）；
- 时钟的悬停说明「厂里的时间（北京时间…）」；
- 连不上库那句后面的「（点这里去登录）」（点一下照旧去设置页，只是不写出来）。

留着的：数据（统计、时钟、上传进度与它悬停里的全名）、结果（连不上库与原因、补传报警、几秒钟的一句话）。
右边那句原因被截成第一句时，悬停里是全文——那是**数据**，打 `tipKind="data"`。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def test_a_fresh_footer_says_nothing_but_the_clock() -> None:
    from ui.widgets.footer_bar import FooterBar

    bar = FooterBar()
    try:
        assert bar.status_text == ""
        assert bar._alarm_text.text() == ""                       # noqa: SLF001
        assert bar._stats.text() == "", "开机时不挂「正在读取统计…」"  # noqa: SLF001
        assert bar._clock.text(), "时钟是数据，照走"                 # noqa: SLF001
        assert bar._clock.toolTip() == "", "时钟不配悬停说明"         # noqa: SLF001
        assert not bool(bar._alarm_msg)
    finally:
        bar.deleteLater()


def test_clearing_the_status_leaves_it_empty_not_a_claim() -> None:
    from ui.widgets.footer_bar import FooterBar

    bar = FooterBar()
    try:
        bar.set_status("公司数据库未连接")
        assert bar._alarm_text.text() == "公司数据库未连接"        # noqa: SLF001
        bar.set_status("")
        assert bar.status_text == "" and bar._alarm_text.text() == ""  # noqa: SLF001
        bar.notice("没有可返回的上一页", ms=600)
        assert bar._alarm_text.text() == "没有可返回的上一页"       # noqa: SLF001
        bar._end_notice()                                         # noqa: SLF001
        assert bar._alarm_text.text() == "", "一句话过时之后回到空，不补「系统运行正常」"  # noqa: SLF001
    finally:
        bar.deleteLater()


def test_the_full_reason_behind_a_shortened_line_is_marked_as_data() -> None:
    from ui.widgets.footer_bar import FooterBar

    bar = FooterBar()
    try:
        bar.set_stats("公司数据库未连接：这台机器还没登录过公司账号",
                      tooltip="这台机器还没登录过公司账号。公司数据库要登录之后才能连。", problem=True)
        assert bar._stats.property("tipKind") == "data"           # noqa: SLF001
        bar.set_stats("订单 3")
        assert bar._stats.toolTip() == ""                         # noqa: SLF001
        assert bar._stats.property("tipKind") in ("", None)        # noqa: SLF001
        bar.set_progress(35, 100, "料单.xls")
        assert bar._ring_text.property("tipKind") == "data"       # noqa: SLF001
        bar.clear_progress()
        assert bar._ring_text.toolTip() == ""                     # noqa: SLF001
    finally:
        bar.deleteLater()


def test_the_shell_never_writes_the_unchecked_all_good_line(monkeypatch) -> None:
    """连得上库：右边是统计、左边空着；连不上：左边「公司数据库未连接」、右边原因（不接「点这里去登录」）。"""
    from activity.main_window import MainWindow
    from bll.store import db, dbapi

    win = MainWindow()
    try:
        win.refresh_footer_stats()
        assert win._footer.status_text == ""                      # noqa: SLF001
        assert "系统运行正常" not in win._footer._alarm_text.text()  # noqa: SLF001

        def boom(*_a, **_k):
            raise dbapi.DbUnavailable("这台机器还没登录过公司账号。公司数据库要登录之后才能连。")

        monkeypatch.setattr(db, "connect", boom)
        win.refresh_footer_stats()
        shown = win._footer._stats.text()                         # noqa: SLF001
        assert shown == "公司数据库未连接：这台机器还没登录过公司账号", shown
        assert "点这里" not in shown and "登录）" not in shown
        assert win._footer.status_text == "公司数据库未连接"        # noqa: SLF001
        clicked = []
        win._go = lambda key, params=None: clicked.append((key, params)) or ""  # noqa: SLF001
        win._on_footer_stats_clicked()                            # noqa: SLF001
        assert clicked == [("settings", {"focus": "account"})], "点一下照旧去设置页（动作留着）"
    finally:
        win.__dict__.pop("_go", None)
        win.close()
