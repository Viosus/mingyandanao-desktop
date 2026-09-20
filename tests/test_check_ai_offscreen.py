"""核对页的「AI 核对」按钮（离屏）。2026-09-16 用户拍板「ai 先看文件、理解语义，
遇到数字内容分配给模块去做」。

锁三条：按钮在、框空着时如实说；AI 的结果走按框核对同一条显示路，但标题、总结区
第一行、提示条都说明这是 AI 核对且数字由模块算；AI 那一步没成时提示条第一句就说。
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


def _page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "check_ai.db")
    conn = db_mod.connect(db_path)
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.check_activity import CheckActivity

    page = CheckActivity()
    page._exec_dialogs = False        # noqa: SLF001
    return page


def _box():
    from bll.check.from_files import Box, BoxFile

    return Box(label="核对框 1", files=[BoxFile(path="a.csv", fmt="csv", doc_kind="table",
                                                read=True, note="普通表格")])


def test_ai_button_exists_and_empty_boxes_say_so(monkeypatch, tmp_path) -> None:
    page = _page(monkeypatch, tmp_path)
    assert page._ai_btn.text() == "AI 核对"                   # noqa: SLF001
    said = page.run_ai_check()
    assert "空的" in said and page._ai_worker is None         # noqa: SLF001


def test_ai_result_is_shown_with_its_own_heading_and_notes(monkeypatch, tmp_path) -> None:
    from bll.check.ai_review import AI_PREFIX, AiCheckResult
    from schemas.order import CheckFinding, CheckReport

    page = _page(monkeypatch, tmp_path)
    box = _box()
    report = CheckReport(
        findings=[CheckFinding(rule_id="ai-semantic", severity="warning",
                               message=AI_PREFIX + "两边磨边写法不是一回事",
                               where="核对框 1 / a.csv / 加工要求")],
        checked_rules=["ai-semantic"], passed=True, summary="")
    res = AiCheckResult(boxes=[box], report=report, views=[], understanding={"files": []},
                        notes=["文件 1「a.csv」表「Sheet1」：AI 认成逐片明细，模块照这个映射读出 2 行"],
                        model="qwen-test", ok=True)
    page._on_ai_checked([box], res, "")                        # noqa: SLF001
    assert page._report_heading == "核对报告 · AI 核对"        # noqa: SLF001
    # AI 说的话有**自己那一块**（2026-09-17 用户「没有一个地方专门贴 ai 的输出」）：
    # 在此之前它是塞进总结区的，和模块算的混在同一段灰字里分不出谁说的；
    # 而总结区同日按用户要求整块砍掉了，不另开一块 AI 就一个字都没地方去。
    assert page._ai_scroll.isVisible() or not page.isVisible()  # noqa: SLF001
    assert page._ai_title.text().startswith("AI 核对（模型 qwen-test）")   # noqa: SLF001
    assert "数字全部由模块算" in page._ai_title.text()          # noqa: SLF001
    assert "读出 2 行" in page._ai_text.text()                  # noqa: SLF001
    # 2026-09-20 起这张表装的是**报告**（一条发现占好几行），不再是一行一条发现
    assert any(page._finding_at(r) == 0                         # noqa: SLF001
               for r in range(page._table.rowCount())), "那一条 AI 发现要在报告里"
    assert "需人工核实" in page._hint.text()                    # noqa: SLF001
    assert page._summary.text() == "AI 核对 · 1 个框"           # noqa: SLF001


def test_failed_ai_step_is_said_plainly(monkeypatch, tmp_path) -> None:
    from bll.check.ai_review import AiCheckResult
    from schemas.order import CheckReport

    page = _page(monkeypatch, tmp_path)
    box = _box()
    res = AiCheckResult(boxes=[box], report=CheckReport(), ok=False,
                        error="模型是演示（mock）模式，AI 这一步没有真的看文件。")
    page._on_ai_checked([box], res, "")                        # noqa: SLF001
    assert page._hint.text().startswith("AI 这一步没成")         # noqa: SLF001
    assert page._ai_title.text().startswith("AI 这一步没成")     # noqa: SLF001
