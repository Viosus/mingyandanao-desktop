"""转换规则那扇窗 2026-09-23 用户报的四条，一份用例钉住：

3. 「ai 会话框和 ai 转格式功能可以有读规则的权限，但不能有改写权限，现在会出现 common 的规则
   被自动放进 contract 的规则，且 contract 也交换了一个规则回去，甚至顶掉了用户写的一条。」
   查实**不是 AI 写的**：规则窗换节时 `currentIndexChanged` 是下拉已经换到新一节之后才发的，
   那时 `_commit` 按「下拉现在指的那一节」写回，就把编辑框里（旧一节第 N 条）的正文写进了
   新一节的第 N 条。真文件上就是这么把 contract 的「一、抬头那几格」写进 common 与 statement
   的第 1 条、把 common 的「七」顶掉 contract 的「八」的。写回只许认「人刚才在改的那一节」。
2. 「同一账号在不同电脑上需要用到同一个规则……需要有一个云同步的按键。」
4. 「导出规则的功能现在只能错误的导出一部分规则……理应全部导出。」
5. 「现在没有测试过导入规则的功能，不知道是否可以正确的把导出的内容区分成每一条。」
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

NAME = "prompt_doc_format.md"

_FOUR_SECTIONS = (
    "# 头上的说明\n\n---\n\n"
    "## common 每种单据都适用\n\n一、第一条。\n\n- 细则甲\n\n一之二、第二条。\n\n二、第三条。\n\n"
    "## contract 加工承揽合同\n\n一、合同一。\n\n二、合同二。\n\n"
    "## order 订单\n\n- 订单只有条目符号。\n- 第二条。\n\n"
    "## statement 对账单\n\n- 对账单那一条。\n"
)


def _counts(text: str) -> dict:
    from bll.formats import rules_doc

    return {s.key: len(s.entries) for s in rules_doc.parse(text).sections}


def _conn(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    path = str(tmp_path / "rules.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return real(path)


@pytest.fixture
def dlg(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    import bll.config as cfg
    from ui.widgets import rules_dialog as rd

    monkeypatch.setattr(cfg, "user_config_dir", lambda: tmp_path)
    monkeypatch.setattr(rd.RulesDialog, "_pull_once", lambda self: "")
    return rd.RulesDialog()


def _texts(dlg) -> dict:
    return {s.key: [e.text for e in s.entries] for s in dlg._doc.sections}   # noqa: SLF001


# ---------------------------------------------------------------- 3. 换节不许把条目带到另一节

def test_switching_sections_never_moves_an_entry_between_them(dlg) -> None:
    """只是来回切节、什么都没改，各节的条目不许变（真文件上就是这么换错的）。"""
    before = _texts(dlg)
    sec = dlg._sec                                                          # noqa: SLF001
    sec.setCurrentIndex(sec.findData("contract"))
    dlg._list.setCurrentRow(dlg._offset())                                  # noqa: SLF001
    sec.setCurrentIndex(sec.findData("common"))
    dlg._list.setCurrentRow(dlg._offset() + 2)                              # noqa: SLF001
    sec.setCurrentIndex(sec.findData("contract"))
    sec.setCurrentIndex(sec.findData("statement"))
    sec.setCurrentIndex(sec.findData("common"))
    assert _texts(dlg) == before


def test_an_edit_stays_in_the_section_it_was_made_in(dlg) -> None:
    """在 contract 第 1 条里改了字、再切去 common：改动留在 contract，common 一个字不变。"""
    before = _texts(dlg)
    sec = dlg._sec                                                          # noqa: SLF001
    sec.setCurrentIndex(sec.findData("contract"))
    dlg._list.setCurrentRow(dlg._offset())                                  # noqa: SLF001
    dlg._edit.setPlainText(dlg._edit.toPlainText() + "\n- 只在合同这一节加的这句。")  # noqa: SLF001
    sec.setCurrentIndex(sec.findData("common"))
    after = _texts(dlg)
    assert after["common"] == before["common"], "common 不许被合同那条的正文顶掉"
    assert "只在合同这一节加的这句" in after["contract"][0]
    assert after["contract"][1:] == before["contract"][1:]
    sec.setCurrentIndex(sec.findData("contract"))
    dlg._list.setCurrentRow(dlg._offset())                                  # noqa: SLF001
    assert "只在合同这一节加的这句" in dlg._edit.toPlainText()               # noqa: SLF001


def test_ai_and_conversion_code_only_read_the_rules_never_write() -> None:
    """能写 `prompt_doc_format.md` 的只有规则窗那一处（保存 / 同步 / 从公司库取回）；
    对话工具与转格式代码里不许出现写规则的调用。"""
    writers = re.compile(r"save_prompt_text|reset_prompt_text|rules_store\.(push|pull|sync)")
    offenders = []
    for folder in (ROOT / "bll" / "ai", ROOT / "bll" / "formats", ROOT / "activity"):
        for src in folder.rglob("*.py"):
            if src.name == "rules_store.py":
                continue            # 它就是规则的存取层，窗调它
            if writers.search(src.read_text(encoding="utf-8")):
                offenders.append(str(src.relative_to(ROOT)))
    assert offenders == [], offenders
    from bll.ai.tools import TOOLS

    assert not any("prompt_doc_format" in (spec.description or "") for spec in TOOLS.values())


# ---------------------------------------------------------------- 4. 导出要整份

def test_export_carries_every_section_and_every_entry(tmp_path) -> None:
    from bll.formats.rules_store import EXPORT_SUFFIX, Owner, export_to, import_from, outline

    out = export_to(tmp_path / ("规则" + EXPORT_SUFFIX), _FOUR_SECTIONS, owner=Owner(username="a"))
    body, _ = import_from(out)
    assert body == _FOUR_SECTIONS
    assert _counts(body) == {"common": 3, "contract": 2, "order": 2, "statement": 1}
    said = outline(_FOUR_SECTIONS)
    assert "共 4 节 8 条" in said and "order 2 条" in said and "statement 1 条" in said


def test_the_dialog_exports_all_sections_even_with_unsaved_edits(dlg, tmp_path, monkeypatch) -> None:
    """从窗里导出：四节都在，连刚在某一节里改的字也在（导的是眼前这一份），并把节数条数说出来。"""
    from PySide6.QtWidgets import QFileDialog

    from bll.formats import rules_doc
    from bll.formats.rules_store import EXPORT_SUFFIX, import_from

    dlg._set_doc(rules_doc.parse(_FOUR_SECTIONS))                            # noqa: SLF001
    sec = dlg._sec                                                          # noqa: SLF001
    sec.setCurrentIndex(sec.findData("order"))
    dlg._list.setCurrentRow(0)                                              # noqa: SLF001
    dlg._edit.setPlainText("- 订单只有条目符号，还没保存就导出。")             # noqa: SLF001
    target = tmp_path / ("导出" + EXPORT_SUFFIX)
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(target), "")))
    dlg._on_export()                                                        # noqa: SLF001
    body, _ = import_from(target)
    assert _counts(body) == {"common": 3, "contract": 2, "order": 2, "statement": 1}
    assert "还没保存就导出" in body
    assert "共 4 节 8 条" in dlg._note.text()                                # noqa: SLF001


# ---------------------------------------------------------------- 5. 导入要拆得开

@pytest.mark.parametrize("variant", ["utf8", "utf8-bom", "crlf", "gbk"])
def test_importing_splits_the_file_into_the_same_entries(tmp_path, variant) -> None:
    """四种别人可能给过来的样子（原样 / 记事本 UTF-8 带 BOM / Windows 换行 / 记事本 ANSI）
    都要拆成同样的节与条。"""
    from bll.formats import rules_doc
    from bll.formats.rules_store import Owner, export_text, import_from

    raw = export_text(_FOUR_SECTIONS, owner=Owner(username="a"))
    p = tmp_path / f"{variant}.erpfrules.md"
    if variant == "utf8":
        p.write_bytes(raw.encode("utf-8"))
    elif variant == "utf8-bom":
        p.write_bytes(b"\xef\xbb\xbf" + raw.encode("utf-8"))
    elif variant == "crlf":
        p.write_bytes(raw.replace("\n", "\r\n").encode("utf-8"))
    else:
        p.write_bytes(raw.encode("gbk"))
    body, said = import_from(p)
    assert "来自 a" in said, said
    doc = rules_doc.parse(body)
    assert [s.key for s in doc.sections] == ["common", "contract", "order", "statement"]
    assert _counts(body) == {"common": 3, "contract": 2, "order": 2, "statement": 1}
    labels = [e.label for e in doc.section("common").entries]
    assert labels == ["一、第一条。", "一之二、第二条。", "二、第三条。"]
    assert doc.section("order").entries[1].label == "第二条。"
    assert doc.head and doc.head[0].startswith("# 头上的说明"), "BOM 不许留在第一行里"


def test_the_dialog_import_lists_the_entries_and_says_how_many(dlg, tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QFileDialog

    from bll.formats.rules_store import EXPORT_SUFFIX, Owner, export_to

    src = export_to(tmp_path / ("别人的" + EXPORT_SUFFIX), _FOUR_SECTIONS, owner=Owner(username="b"))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(src), "")))
    dlg._on_import()                                                        # noqa: SLF001
    assert [dlg._sec.itemData(i) for i in range(dlg._sec.count())] == [    # noqa: SLF001
        "common", "contract", "order", "statement"]
    sec = dlg._sec                                                          # noqa: SLF001
    sec.setCurrentIndex(sec.findData("order"))
    rows = [dlg._list.item(i).text() for i in range(dlg._list.count())]    # noqa: SLF001
    assert rows == ["1.　订单只有条目符号。", "2.　第二条。"]
    assert "共 4 节 8 条" in dlg._note.text() and "还没保存" in dlg._note.text()  # noqa: SLF001
    assert "看一眼" not in dlg._note.text(), "结果只说状态，不接下一步（铁律 12）"   # noqa: SLF001


# ---------------------------------------------------------------- 2. 与公司库同步

def test_sync_takes_the_cloud_copy_and_backs_up_the_local_one(tmp_path, monkeypatch) -> None:
    from bll import config as cfg
    from bll.formats.rules_store import Owner, push, sync

    monkeypatch.setattr(cfg, "user_config_dir", lambda: tmp_path)
    cfg.save_prompt_text(NAME, "## common\n一、本机这份\n")
    conn = _conn(tmp_path, monkeypatch)
    try:
        who = Owner(username="zhangsan")
        push(conn, "## common\n一、公司库那份\n", owner=who)
        got = sync(conn, "## common\n一、本机这份\n", owner=who)
        assert got.ok and got.body == "## common\n一、公司库那份\n"
        assert got.backup and Path(got.backup).read_text(encoding="utf-8") == "## common\n一、本机这份\n"
        assert "公司库那一份为准" in got.said and "备份在" in got.said
        got = sync(conn, "## common\n一、公司库那份\n", owner=who)
        assert got.ok and not got.body and "一致" in got.said
    finally:
        conn.close()


def test_sync_pushes_when_the_cloud_has_nothing_yet(tmp_path, monkeypatch) -> None:
    from bll.formats.rules_store import Owner, fetch, sync

    conn = _conn(tmp_path, monkeypatch)
    try:
        who = Owner(username="lisi")
        got = sync(conn, "## common\n一、第一次用\n", owner=who)
        assert got.ok and not got.body and "原来没有" in got.said and "存上去" in got.said
        assert fetch(conn, who)[0] == "## common\n一、第一次用\n"
    finally:
        conn.close()


def test_sync_without_an_account_or_table_says_so_and_touches_nothing(tmp_path, monkeypatch) -> None:
    from bll import config as cfg
    from bll.formats.rules_store import Owner, sync

    monkeypatch.setattr(cfg, "user_config_dir", lambda: tmp_path)
    got = sync(None, "x", owner=Owner(standalone=True))
    assert not got.ok and "没有登录" in got.said
    got = sync(None, "x", owner=Owner(username="a"))
    assert not got.ok and "没连上" in got.said
    assert not list(tmp_path.glob("*.bak")), "没同步成不许留下备份文件冒充同步过"


def test_the_dialog_sync_button_brings_the_cloud_copy_in(dlg, tmp_path, monkeypatch) -> None:
    """按下「与公司库同步」：公司库那份换进窗里、存到本机、备份留着。"""
    from PySide6.QtWidgets import QPushButton

    from bll import config as cfg
    from bll.formats import rules_doc
    from bll.formats.rules_store import Owner, push
    from ui.widgets import rules_dialog as rd

    names = [b.text() for b in dlg.findChildren(QPushButton)]
    assert "与公司库同步" in names, names
    conn = _conn(tmp_path, monkeypatch)
    who = Owner(username="zhangsan")
    push(conn, "## common\n一、公司库那份\n\n## contract\n一、合同那份\n", owner=who)
    monkeypatch.setattr(rd.RulesDialog, "_owner", lambda self: who)
    monkeypatch.setattr(rd.RulesDialog, "_with_conn", lambda self, fn: fn(conn))
    dlg._set_doc(rules_doc.parse("## common\n一、本机这份\n"))                # noqa: SLF001
    dlg._on_sync()                                                          # noqa: SLF001
    assert [s.key for s in dlg._doc.sections] == ["common", "contract"]     # noqa: SLF001
    assert "公司库那份" in dlg.text()
    assert "公司库那份" in cfg.load_prompt_text(NAME)[0], "取回的那份要落到本机工作副本"
    assert list(tmp_path.glob(NAME + ".*.bak")), "本机原来那份要有备份"
    assert "公司库那一份为准" in dlg._note.text()                            # noqa: SLF001
    conn.close()
