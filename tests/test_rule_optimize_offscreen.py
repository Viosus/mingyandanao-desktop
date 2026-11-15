# -*- coding: utf-8 -*-
"""明言AI 常用工具栏与「优化转换规则」那扇窗（2026-11-01）：对话页那一半。

用户原话：「这个功能带来的还有ai会话窗口的常用工具栏，平常收起为一个图标，点击可以展开。用户需要可以自行选择修改的规则的分类。」

钉住的口径：
- 输入框那一排有一枚「常用工具」图标键；工具栏缺省收起，点一下展开（键勾上）、再点收起；点了其中一样也收起；
- 工具栏先只有「优化转换规则」一样，键上只有名字；
- 那扇窗：两个框（人工做的只装一份、输入带临时信息）+「改哪几类规则」那一排勾选；人工那份有了、输入有文件或写了临时信息，
  「开始优化」才亮；拖进来的库里的文件取回本机后记住编号；
- 「开始优化」：开一个「总结规则」模式的新对话、记下任务、文件按角色记进对话（库里的直接记编号、本机的登记之后记）、
  替人发出那一句；输入框里有半句、没人工那份时不开始、说原因。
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

_app = QApplication.instance() or QApplication([])

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402


@pytest.fixture
def page(tmp_path, monkeypatch):
    from activity.chat_activity import ChatActivity
    from bll.ai.chat_service import ChatService
    from bll.store import db

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("zhy", "basic", "cloud", "jxqc"))
    path = str(tmp_path / "opt_ui.db")
    db.connect(path).close()
    p = ChatActivity()
    p._exec_dialogs = False                                       # noqa: SLF001
    p._service = ChatService(db_path=path, cfg={"mock": True})   # noqa: SLF001
    p._reload_sessions()                                          # noqa: SLF001
    sent: list = []
    p._dispatch = lambda text: sent.append(text)                 # noqa: SLF001 - 不真起一轮
    p.sent = sent
    yield p
    p.close()
    p.deleteLater()


def test_the_tools_bar_is_one_icon_until_clicked(page) -> None:
    btn, bar = page._tools_btn, page._tools_bar                  # noqa: SLF001
    assert btn.accessibleName() == "常用工具" and btn.toolTip() == "常用工具" and btn.isCheckable()
    assert bar.isHidden() and not btn.isChecked(), "平常收起为一个图标"
    btn.click()
    assert not bar.isHidden() and btn.isChecked()
    chip = bar.button("rule_optimize")
    assert chip is not None and chip.text() == "优化转换规则" and chip.toolTip() == ""
    btn.click()
    assert bar.isHidden() and not btn.isChecked()
    btn.click()
    chip.click()                                       # 点了其中一样也收起（弹不了窗的环境只收起）
    assert bar.isHidden() and not btn.isChecked()


def test_the_dialog_needs_the_human_file_and_some_input(tmp_path) -> None:
    from ui.widgets.rule_optimize_dialog import RuleOptimizeDialog

    human = tmp_path / "员工开的.xlsx"
    source = tmp_path / "下单资料.txt"
    for p in (human, source):
        p.write_bytes(b"x")
    dlg = RuleOptimizeDialog(layouts="contract")
    try:
        assert dlg.windowTitle() == "优化转换规则" and not dlg._start.isEnabled()   # noqa: SLF001
        dlg._human.add_paths([str(human)])                                         # noqa: SLF001
        assert not dlg._start.isEnabled(), "只有人工那份还不行"                     # noqa: SLF001
        dlg._inputs.set_notes_text("全是超白")                                      # noqa: SLF001
        assert dlg._start.isEnabled(), "只写了临时信息也算有输入"                   # noqa: SLF001
        dlg._inputs.add_paths([str(source)])                                       # noqa: SLF001
        for box in (dlg._human, dlg._inputs):                                      # noqa: SLF001
            assert box._state.text() == "1 份文件", "这扇窗里没人读文件，不许挂着「正在读…」"   # noqa: SLF001
        dlg._layouts.set_value("contract,order")                                   # noqa: SLF001
        got = dlg.values()
        assert got["human"] == [{"path": dlg._human.paths()[0], "name": "员工开的.xlsx"}]   # noqa: SLF001
        assert [e["name"] for e in got["inputs"]] == ["下单资料.txt"]
        assert got["notes"] == "全是超白" and got["layouts"] == "contract,order"
        texts = [w.text() for w in dlg.findChildren(type(dlg._start))]               # noqa: SLF001
        assert "开始优化" in texts and "取消" in texts
    finally:
        dlg.deleteLater()


def test_library_files_dropped_on_the_dialog_keep_their_numbers(tmp_path) -> None:
    from ui.widgets.rule_optimize_dialog import RuleOptimizeDialog

    fetched = tmp_path / "缓存里的哈希名.xlsx"
    fetched.write_bytes(b"x")
    asked: list = []

    def fetch(rows, done):
        asked.append([r["id"] for r in rows])
        done([(str(fetched), "员工开的合同.xls", rows[0]["id"])], "")
        return ""

    dlg = RuleOptimizeDialog(fetch_library=fetch)
    try:
        dlg._human.library_handler([{"id": 37, "name": "员工开的合同.xls"}])         # noqa: SLF001
        assert asked == [[37]]
        assert dlg.values()["human"][0]["file_id"] == 37
        assert dlg.values()["human"][0]["name"] == "员工开的合同.xls"
    finally:
        dlg.deleteLater()


def test_start_opens_a_rule_learn_chat_with_the_task_and_sends_the_request(page, tmp_path) -> None:
    from bll.rules import optimize

    source = tmp_path / "下单资料.txt"
    source.write_text("下单资料\n8mm超白钢化 1200*2400 2块", encoding="utf-8")
    values = {"human": [{"file_id": 77, "name": "员工开的.xls", "path": str(tmp_path / "x.xls")}],
              "inputs": [{"path": str(source), "name": "下单资料.txt"}],
              "notes": "全是超白", "layouts": "contract"}
    before = page._session_id                                     # noqa: SLF001
    assert page.start_rule_optimize(values) == ""
    sid = page._session_id                                        # noqa: SLF001
    assert sid is not None and sid != before and page._mode == "rule_learn"    # noqa: SLF001
    assert optimize.load(sid) == optimize.make("contract", "全是超白")
    rows = page.context_files()
    assert {r["file_id"]: r.get("role") for r in rows}[77] == "human"
    inputs = [r for r in rows if r.get("role") == "input"]
    assert len(inputs) == 1 and inputs[0]["name"] == "下单资料.txt", "本机那份登记之后按角色记进对话"
    assert page.sent == [optimize.request_text(optimize.make("contract", "全是超白"), ["员工开的.xls"],
                                               ["下单资料.txt"])]
    title = next(s["title"] for s in page._service.sessions_with_history(with_history=False)["sessions"] if s["id"] == sid)   # noqa: SLF001
    assert title == "优化转换规则（加工承揽合同）", title


def test_start_refuses_without_the_human_file_or_with_a_half_written_line(page) -> None:
    before = page._session_id                                     # noqa: SLF001
    said = page.start_rule_optimize({"human": [], "inputs": [{"file_id": 1, "name": "a"}], "layouts": "contract"})
    assert said == "没有人工做的文件，没开始优化。" and page._session_id == before   # noqa: SLF001
    page._input.setPlainText("半句")                             # noqa: SLF001
    said = page.start_rule_optimize({"human": [{"file_id": 1, "name": "a"}], "inputs": [{"file_id": 2, "name": "b"}],
                                     "layouts": "contract"})
    assert said == "对话框里还有你没发的半句，没开始优化。" and page._session_id == before   # noqa: SLF001
    assert page.sent == []
