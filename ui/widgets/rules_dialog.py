"""在应用里改「转换规则」那份知识库（2026-09-18 用户：「规则需要能在应用里面改，
在格式界面里面设置一个按键，可以打开规则进行修改」）。

改的是 `config/prompt_doc_format.md`——转格式时喂给 qwen 的那份格式细节
（需方怎么认、日期怎么写、加工要求怎么排…）。用户那句设计原话是
「通过知识库维护 prompt，通过 prompt 维护功能」，这扇窗就是那句话的入口。

**三条别退回去的**：

① **存到数据盘那份，不存仓库那份**。装出来的程序里仓库 `config/` 在 `_internal/` 下，
   装在 Program Files 就是只读的——往那儿写会静默失败，人改了却存不下还不知道为什么
   （同 `bll/config` 文件头记的写入口径）。所以窗上要**把两条路径都写出来**：
   现在读的是哪一份、保存会写到哪一份。

② **不开记事本，自己摆一个编辑器**。本仓 2026-09-15 已经把「链接本机盘」的接口全部弃用；
   而且真到了客户机器上，记事本能不能打开、用什么编码存回来都不由我们说了算
   （UTF-8 BOM 会让第一节的 `## common` 认不出来）。自己读自己写，编码就是确定的。

③ **保存之前先看一眼节名还在不在**。整份文件的用处就是那几节
   （`## common` / `## contract` …），节名被改没了就是「规矩静默不生效」——
   这条链上最难发现的失败。存还是照存（人有权写一份半成品），但要当场说出来。

纯文字、无图标（铁律 5）。所有读写在 `bll/config`，这里只摆控件。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll import config as _cfg
from ui.styles.loader import set_btn_role

#: 这扇窗改的是哪一份
RULES_NAME = "prompt_doc_format.md"

#: 这份文件非有不可的那几节（少一节就是那一种单据的规矩整段不生效）
_WANT_SECTIONS = ("common", "contract")


class RulesDialog(QDialog):
    """「转换规则」编辑窗。`changed` 为真表示存过，调用方据此说一句话。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.changed = False
        self.setWindowTitle("转换规则（喂给 AI 的格式细节）")
        self.setMinimumSize(760, 560)

        box = QVBoxLayout(self)
        head = QLabel(
            "转格式时会把这份规矩连同原件一起交给模型：需方和项目名称怎么分、日期写成什么样子、"
            "玻璃配置写全称、加工要求怎么编号、哪几条不往合同上印。改完保存，下一次转换就按新的来，"
            "不用重启。\n"
            "写法：「## 键」起一节，键是版式的 key（common 每种单据都接，"
            "另有 contract / order / detail / statement）；节里的正文原样发给模型。")
        head.setWordWrap(True)
        head.setProperty("class", "infoText")
        box.addWidget(head)

        self._where = QLabel("")
        self._where.setWordWrap(True)
        self._where.setProperty("class", "infoText")
        box.addWidget(self._where)

        self._edit = QPlainTextEdit()
        self._edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._edit.setTabChangesFocus(True)
        box.addWidget(self._edit, stretch=1)

        self._note = QLabel("")
        self._note.setWordWrap(True)
        self._note.setProperty("class", "infoText")
        box.addWidget(self._note)

        row = QHBoxLayout()
        self._reset_btn = QPushButton("恢复出厂那一份")
        set_btn_role(self._reset_btn, "ghost")
        self._reset_btn.setToolTip("把这台机器上改过的那一份丢掉，回到随程序发出去的规矩。"
                                   "点了还要再按「保存」才落盘。")
        self._reset_btn.clicked.connect(self._on_reset)
        row.addWidget(self._reset_btn)
        row.addStretch()

        buttons = QDialogButtonBox()
        self._save_btn = buttons.addButton("保存", QDialogButtonBox.ButtonRole.AcceptRole)
        set_btn_role(self._save_btn, "primary")
        close_btn = buttons.addButton("关闭", QDialogButtonBox.ButtonRole.RejectRole)
        set_btn_role(close_btn, "outline")
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        box.addLayout(row)

        self._load()

    # ------------------------------------------------------------------ 读写

    def _load(self) -> None:
        text, where = _cfg.load_prompt_text(RULES_NAME)
        target = _cfg.user_config_dir() / RULES_NAME
        if where is None:
            # 一份都没有：这台机器上转格式只剩通用规则，说清楚，别让人以为编辑器是空的就没事
            self._edit.setPlainText(_cfg.builtin_prompt_text(RULES_NAME))
            self._where.setText(f"这台机器上还没有这份规矩。保存会写到：{target}")
        else:
            self._edit.setPlainText(text)
            self._where.setText(f"现在生效的是：{where}\n保存会写到：{target}"
                                + ("（就是这一份）" if where == target else
                                   "（存了之后就按数据盘那一份来，随程序发的那份不动）"))
        self._say()

    def _on_reset(self) -> None:
        builtin = _cfg.builtin_prompt_text(RULES_NAME)
        if not builtin.strip():
            self._note.setText("找不到随程序发出去的那一份，这次没动你编辑框里的内容。")
            return
        self._edit.setPlainText(builtin)
        self._note.setText("已经把出厂那一份放回编辑框里了——还没落盘，按「保存」才算数。")

    def _on_save(self) -> None:
        text = self._edit.toPlainText()
        try:
            path = _cfg.save_prompt_text(RULES_NAME, text)
        except PermissionError as exc:
            self._note.setText(str(exc))
            return
        except OSError:
            self._note.setText(f"存不下去：写不了 {_cfg.user_config_dir() / RULES_NAME}。"
                               "数据盘可能不在、或者这个目录没有写权限。")
            return
        self.changed = True
        self._where.setText(f"现在生效的是：{path}\n保存会写到：{path}（就是这一份）")
        self._note.setText(f"已经存好了：{path}。下一次转换就按新的来。" + self._missing_note())

    # ------------------------------------------------------------------ 说人话

    def _missing_note(self) -> str:
        """节名少了就当场说——静默不生效是这条链上最难发现的失败。"""
        from bll.formats.ai_form import _sections  # noqa: PLC2701 - 同仓，共用同一份判据

        got = _sections(self._edit.toPlainText())
        missing = [k for k in _WANT_SECTIONS if not got.get(k)]
        if not missing:
            return ""
        return ("　要注意的：这份规矩里没有「## " + "」「## ".join(missing)
                + "」这一节，对应的那些规矩这一次一条都不会发给模型。")

    def _say(self) -> None:
        note = self._missing_note()
        self._note.setText(note.lstrip("　") if note else "")
