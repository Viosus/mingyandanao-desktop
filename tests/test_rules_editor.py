"""「转换规则」能在应用里改（2026-09-18 用户：「规则需要能在应用里面改，
在格式界面里面设置一个按键，可以打开规则进行修改」）。

改的是 `config/prompt_doc_format.md`——转成厂里那几种单据时喂给 qwen 的格式细节。
这份用例锁四件事：

① **改的那一份就是转换时读的那一份**。查找顺序只此一处（`bll.config.load_prompt_text`），
   两边各写一份判据的下场就是「改了没反应」；
② **只有这一份允许界面改**。`prompt_chat.md` / `prompt_check_ai.md` 里写着铁律
   （「涉及库里数据必须先调工具」「你一个数都不算」），界面上给改就等于给了一个
   「把护栏拆掉」的按钮，而拆掉之后不会有任何一处报警；
③ **写进数据盘那份，不写仓库那份**。装出来的程序里仓库 config 在 `_internal/` 下，
   装在 Program Files 就是只读的，往那儿写会静默失败；
④ **节名少了要当场说**。整份文件的用处就是那几节，节名被改没了就是「规矩静默不生效」
   ——这条链上最难发现的失败。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

NAME = "prompt_doc_format.md"


# ---------------------------------------------------------------- ①②③ 读写口径

def test_the_file_the_dialog_writes_is_the_file_the_conversion_reads() -> None:
    from bll import config as cfg
    from bll.formats.ai_form import _RULES_PATH, _rules_text, format_rules

    assert _RULES_PATH.name == NAME
    assert cfg.prompt_search_paths(NAME)[0] == cfg.user_config_dir() / NAME

    cfg.save_prompt_text(NAME, "## common 通用\n只写这一条：需方照抄红章。\n")
    assert "只写这一条" in _rules_text()
    rules, why = format_rules("contract")
    assert "只写这一条" in rules and not why


def test_resetting_falls_back_to_the_shipped_copy() -> None:
    from bll import config as cfg
    from bll.formats.ai_form import _rules_text

    cfg.save_prompt_text(NAME, "## common 通用\n改过的\n")
    assert "改过的" in _rules_text()
    assert cfg.reset_prompt_text(NAME) is not None
    assert "改过的" not in _rules_text()
    assert "需方和项目名称是两样东西" in _rules_text(), "该回到随程序发出去的那一份"
    assert cfg.reset_prompt_text(NAME) is None       # 再删一次：没有就是没有，不报错


def test_only_the_format_rules_may_be_written_from_the_ui() -> None:
    """对话与核对那两份提示词里写着铁律，界面上不给改。"""
    from bll import config as cfg

    for name in ("prompt_chat.md", "prompt_check_ai.md"):
        with pytest.raises(PermissionError):
            cfg.save_prompt_text(name, "随便什么")
        with pytest.raises(PermissionError):
            cfg.reset_prompt_text(name)


def test_saving_never_touches_the_repo_copy() -> None:
    from bll import config as cfg

    repo = ROOT / "config" / NAME
    before = repo.read_text(encoding="utf-8")
    path = cfg.save_prompt_text(NAME, "## common 通用\n随手改一句\n")
    assert path != repo
    assert repo.read_text(encoding="utf-8") == before


# ---------------------------------------------------------------- ④ 那扇窗

@pytest.fixture
def dlg():
    from ui.widgets.rules_dialog import RulesDialog

    _app = QApplication.instance() or QApplication([])
    return RulesDialog()


def test_the_dialog_shows_both_paths(dlg) -> None:
    """现在读的是哪一份、保存会写到哪一份——两条都要写出来（铁律 6）。"""
    from bll import config as cfg

    said = dlg._where.text()                                    # noqa: SLF001
    assert str(cfg.user_config_dir() / NAME) in said, "没说保存会写到哪儿"
    assert NAME in said
    assert "需方和项目名称是两样东西" in dlg._edit.toPlainText()  # noqa: SLF001


def test_the_dialog_saves_and_takes_effect(dlg) -> None:
    from bll.formats.ai_form import _rules_text

    dlg._edit.setPlainText("## common 通用\n## contract 合同\n窗里改的这一句\n")  # noqa: SLF001
    dlg._on_save()                                              # noqa: SLF001
    assert dlg.changed
    assert "窗里改的这一句" in _rules_text(), "存完下一次转换就该读到新的"
    assert "已经存好了" in dlg._note.text()                      # noqa: SLF001


def test_a_missing_section_is_said_out_loud(dlg) -> None:
    """节名被改没了 = 那一种单据的规矩整段不发给模型。照存，但要当场说。

    2026-09-18 这扇窗改成按条目编辑之后，「整份文件」不再摆在一个文本框里
    （那正是用户点名要改掉的「裸露的 prompt」），所以这一条改从**文档模型**那一侧造场景
    ——验的还是同一件事：少了 `## contract` 就要当场说出来。
    """
    from bll.formats import rules_doc

    dlg._set_doc(rules_doc.parse("## common 通用\n\n- 只剩通用这一节\n"))   # noqa: SLF001
    dlg._on_save()                                              # noqa: SLF001
    said = dlg._note.text()                                     # noqa: SLF001
    assert "contract" in said and "一条都不会发给模型" in said, said


def test_reset_button_puts_the_shipped_text_back_but_does_not_save(dlg) -> None:
    from bll import config as cfg

    cfg.save_prompt_text(NAME, "## common 通用\n机器上改过的\n")
    dlg._load()                                                 # noqa: SLF001
    assert "机器上改过的" in dlg._edit.toPlainText()             # noqa: SLF001
    dlg._on_reset()                                             # noqa: SLF001
    assert "需方和项目名称是两样东西" in dlg._edit.toPlainText()  # noqa: SLF001
    # **还没落盘**：点了恢复就直接写文件，等于没给人反悔的机会
    assert "机器上改过的" in cfg.load_prompt_text(NAME)[0]
    # 结果里如实写「还没保存」这个状态（2026-09-28 铁律 12：不再接「按「保存」才算数」的指路）
    assert "还没保存" in dlg._note.text()                        # noqa: SLF001


def test_the_dialog_is_plain_text(dlg) -> None:
    """铁律 5：文字里禁 emoji 与象形字符。"""
    import re

    texts = [dlg.windowTitle(), dlg._where.text(),               # noqa: SLF001
             dlg._reset_btn.text(), dlg._save_btn.text()]        # noqa: SLF001
    bad = re.compile(r"[\U0001F000-\U0001FAFF←-⇿■-◿☀-➿]")
    for t in texts:
        assert not bad.search(t), t


# ---------------------------------------------------------------- 格式页上的按钮

def test_the_format_page_has_the_button() -> None:
    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])
    page = FormatActivity()
    names = [b.text() for b in page.findChildren(QPushButton)]
    assert "转换规则" in names, names
    btn = next(b for b in page.findChildren(QPushButton) if b.text() == "转换规则")
    # **常驻**：人多半是先看见转出来的东西不对，才想起来去改规矩，
    # 那时候他手上未必正选着合同版式
    assert btn.isEnabled()
    assert not btn.isHidden()
    # 带字的按钮只有名字，不挂悬停说明（2026-09-28 铁律 12；原先这里反过来要求它有一段说明）
    assert btn.toolTip() == ""
