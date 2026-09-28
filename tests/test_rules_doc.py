"""「转换规则」按条目编辑（2026-09-18 用户：「修改规则一栏显示了裸露的 prompt，
应该按序号显示为一条条的条目，可以选择新增或者删除条目」）。

**这份用例真正盯的是「往返无损」**。那份 md 装的是厂里的人一条条攒出来的经验
（需方怎么认、日期怎么写、哪几条不往合同上印）；解析再重组要是丢一行，
丢的就是别人现场踩出来的东西，而且**没有任何一处会报错**——下一次转出来的单据
只是「格式有点不对」，没人会想到是编辑器吃掉的。所以第一条用真文件逐字比。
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

REAL = ROOT / "config" / "prompt_doc_format.md"


# ---------------------------------------------------------------- 往返

def test_the_real_file_survives_a_round_trip_byte_for_byte() -> None:
    """**最要紧的一条**：拆开再拼回去，与原文逐字相同。"""
    from bll.formats import rules_doc

    text = REAL.read_text(encoding="utf-8")
    assert rules_doc.build(rules_doc.parse(text)) == text


@pytest.mark.parametrize("text", [
    "",
    "只有开头，没有任何一节\n",
    "# 抬头\n\n## common 通用\n\n一、第一条。\n- 细则\n\n二、第二条。\n",
    "## order 订单\n\n- 一条\n- 又一条\n  续行\n",
    "## a 甲\n## b 乙\n",                      # 空节紧挨着
    "## common 通用\n\n没有序号也没有条目符号的一段话\n",
    "## a 甲\r\n\r\n- 一条\r\n",               # CRLF：行尾会归一，内容一个字不许少
    "## a 甲\n\n- 一条",                       # 末尾没换行
    "## a 甲\n\n\n\n- 一条\n\n\n",             # 末尾一堆空行
    "﻿# 抬头\n\n## a 甲\n\n- 一条\n",      # BOM
    "  - 缩进的不算顶格条目\n",
    "## a 甲\n\n十一、第十一条。\n十二、第十二条。\n",
])
def test_odd_shapes_keep_every_line_of_content(text) -> None:
    """**准确的不变量**：每一行的内容逐字保留、顺序不变。

    行尾风格（CRLF → LF）与文件末尾的空白会归一——那是 `splitlines` / `join` 的性质，
    只动空白、不动内容。**别把这条说成「逐字相同」**：说了没做到的话比没说更糟。
    """
    from bll.formats import rules_doc

    got = rules_doc.build(rules_doc.parse(text))
    assert got.replace("\r\n", "\n").rstrip("\n") == text.replace("\r\n", "\n").rstrip("\n"), \
        (repr(text), repr(got))


def test_a_second_pass_changes_nothing_more() -> None:
    """归一只发生一次——跑第二遍必须一个字符都不再动，否则反复开关会把文件磨没。"""
    from bll.formats import rules_doc

    for text in ("## a 甲\r\n\r\n- 一条\r\n", "## a 甲\n\n- 一条", "## a 甲\n\n- 一条\n\n\n"):
        once = rules_doc.build(rules_doc.parse(text))
        assert rules_doc.build(rules_doc.parse(once)) == once, repr(once)


def test_entries_are_split_the_way_a_person_reads_them() -> None:
    """一节里有中文序号就**只按序号切**——序号下面那几个 `- ` 是这一条的细则，
    不该各自成条（人在文件里看到的就是「一、二、三」）。"""
    from bll.formats import rules_doc

    doc = rules_doc.parse(REAL.read_text(encoding="utf-8"))
    common = doc.section("common")
    assert common is not None
    # 2026-09-28 用户拍板删掉 common 七（「固定话术不要自己写」）：它和「逐字照抄」打架，
    # 而那几句一直由代码贴、由代码去重（ai_form._apply_wording），所以 8 条变 7 条
    assert len(common.entries) == 7, [e.label for e in common.entries]
    assert common.entries[0].label.startswith("一、")
    assert "- `customer`" in common.entries[0].text, "序号下面的细则要跟着这一条走"

    order = doc.section("order")          # 这一节没有中文序号，按顶格的 `- ` 切
    assert order is not None and len(order.entries) == 2


def test_the_ordinals_in_the_text_are_never_renumbered() -> None:
    """**不替人重排序号**：正文里有「按上面第四条排好」「照 common 第四条排」这种
    互相指路的说法，删一条就把序号顺下来，会把那些指路悄悄指到别的条上。"""
    from bll.formats import rules_doc

    doc = rules_doc.parse(REAL.read_text(encoding="utf-8"))
    common = doc.section("common")
    del common.entries[2]                                  # 删掉「二、日期…」
    out = rules_doc.build(doc)
    assert "三、玻璃配置" in out, "后面那几条的序号一个字都不该动"
    assert "四、`requirements`" in out
    assert "二、日期一律写成" not in out


# ---------------------------------------------------------------- 这扇窗

@pytest.fixture
def dlg(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    import bll.config as cfg

    monkeypatch.setattr(cfg, "user_config_dir", lambda: tmp_path)
    from ui.widgets.rules_dialog import RulesDialog

    return RulesDialog()


def test_the_window_lists_entries_not_raw_markdown(dlg) -> None:
    """用户点名要改掉的就是这个：左边是一条条带序号的条目，不是一整坨 prompt。"""
    rows = [dlg._list.item(i).text() for i in range(dlg._list.count())]   # noqa: SLF001
    assert rows, "至少要列得出 common 那一节的条目"
    assert rows[0].startswith("1."), rows[0]
    said = " ".join(rows)
    assert "##" not in said, "列表里不该出现 markdown 的节名记号"
    # 用户点名的就是「裸露的 prompt」：加粗记号与反引号不该摆在人眼前
    assert "**" not in said and "`" not in said, said
    # 但**正文里那些记号一个字符都不许动**——它们是发给模型的
    assert "**" in dlg.text(), "正文里的强调记号不该被擦掉"
    # 编辑框里装的是**选中那一条**，不是整份文件
    shown = dlg._edit.toPlainText()                                      # noqa: SLF001
    assert shown and "## common" not in shown


def test_add_and_delete_change_only_that_one_entry(dlg) -> None:
    from bll.formats import rules_doc

    before = rules_doc.parse(dlg.text())
    n = len(before.section("common").entries)

    dlg._on_add()                                                        # noqa: SLF001
    got = rules_doc.parse(dlg.text())
    assert len(got.section("common").entries) == n + 1
    assert len(got.section("contract").entries) == \
        len(before.section("contract").entries), "别的节一条都不该动"

    dlg._list.setCurrentRow(dlg._list.count() - 1)                       # noqa: SLF001
    dlg._on_del()                                                        # noqa: SLF001
    assert len(rules_doc.parse(dlg.text()).section("common").entries) == n
    # 删了就当场说结果与状态「还没保存」（不弹确认框，退路是不保存就关窗）；
    # 2026-09-28 铁律 12 起不再接「没保存之前按「关闭」就不算数」那句指路（erpf-35 同意改这条）
    said = dlg._note.text()                                              # noqa: SLF001
    assert "已经删掉" in said and "还没保存" in said, said
    assert "按「关闭」" not in said, said


@pytest.mark.parametrize("key", ["common", "order"])
def test_a_new_entry_survives_being_reparsed(dlg, key) -> None:
    """**新加的一条，存完再打开还要在。**

    2026-09-18 写这条用例时当场抓到的：新条目若以普通文字开头，在按中文序号切的那种节里
    会被**并进上一条**——列表上看着加了一条，重新打开就没了，而且一处都不会报错。
    所以两种节各验一遍（common 按序号切、order 按 `- ` 切）。
    """
    from bll.formats import rules_doc

    dlg._sec.setCurrentIndex(                                            # noqa: SLF001
        [dlg._sec.itemData(i) for i in range(dlg._sec.count())].index(key))  # noqa: SLF001
    n = len(rules_doc.parse(dlg.text()).section(key).entries)
    dlg._on_add()                                                        # noqa: SLF001
    again = rules_doc.parse(dlg.text()).section(key)
    assert len(again.entries) == n + 1, [e.label for e in again.entries]
    assert "新的一条规矩" in again.entries[-1].text


def test_editing_one_entry_is_kept_when_you_click_another(dlg) -> None:
    """**换选中项之前要先把编辑框收回去**——不然人刚改完就切走，那几个字一声不吭地没了。"""
    dlg._list.setCurrentRow(0)                                           # noqa: SLF001
    dlg._edit.setPlainText("一、改过的第一条。\n")                        # noqa: SLF001
    dlg._list.setCurrentRow(1)                                           # noqa: SLF001
    assert "改过的第一条" in dlg.text()


def test_moving_an_entry_says_the_ordinals_did_not_follow(dlg) -> None:
    """挪了位置但正文里的「一、二、三」没跟着改——要说出来，别让人以为程序顺手改了。"""
    dlg._list.setCurrentRow(0)                                           # noqa: SLF001
    dlg._move(1)                                                         # noqa: SLF001
    assert "序号" in dlg._note.text(), dlg._note.text()                   # noqa: SLF001


def test_a_section_preamble_is_visible_and_editable(tmp_path, monkeypatch) -> None:
    """既不是「一、」也不是 `- ` 的段落会落在节的开头。

    **界面上必须看得见**：不显示的话人既看不见也改不了，还会以为这一节是空的
    ——而它照样在发给模型。
    """
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    import bll.config as cfg

    monkeypatch.setattr(cfg, "user_config_dir", lambda: tmp_path)
    (tmp_path / "prompt_doc_format.md").write_text(
        "## common 通用\n\n这是一段没有序号的话\n\n一、有序号的一条。\n",
        encoding="utf-8")
    from ui.widgets.rules_dialog import RulesDialog

    d = RulesDialog()
    rows = [d._list.item(i).text() for i in range(d._list.count())]      # noqa: SLF001
    assert rows[0].startswith("开头的说明"), rows
    d._list.setCurrentRow(0)                                             # noqa: SLF001
    assert "这是一段没有序号的话" in d._edit.toPlainText()                # noqa: SLF001
    assert not d._del_btn.isEnabled(), "开头那一段删不得"                 # noqa: SLF001
