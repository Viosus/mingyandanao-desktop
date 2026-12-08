"""更新公告（2026-12-07）。

用户原话：「每一次发版都必须在标题栏右上角发布更新公告，公告的更新要写进配置文件（指 CLAUDE.md）。」问过之后拍板：
**更新后第一次打开弹一次，之后键上挂红点**。

**正文只有一份**：随包 `config/prompt_release_notes.md`（打包口径同 `config/prompt_*.md`，两份 spec 与两份 iss 都是通配）。
一版一节，最新的在上：

    ## 1.30.0（2026-12-08）
    - 一句话一条，说用户看得见的变化。

`#` 开头的行是写给开发者的注释，不摆出来。随包发出去的文字，**不写客户名、单号、人名、服务器地址、模型名**
（`tests/test_packaging.py` 扫随包文本）；不许 emoji、箭头这些象形字符（铁律 5，`tests/test_release_notes.py` 扫）。
发版脚本 `tools/publish_release.py` 认这一份：这一版没有一节就拒发，更新清单的 `notes` 缺省取这一节。

**两端各一颗「公告」**：电脑版标题栏、更新键左边（`ui/widgets/notice_button.py` + `ui/widgets/release_notes_dialog.py`）；
网页版底栏右边（`/api/shell` 的 `release_notes`）。读的都是这一份。

**看过按机器 + 账号记**（同新手引导 `bll/onboarding/seen.py`），ui.yaml 的 `release_notes` 段：
- `seen: {账号: 看过的最新那一版}`；
- `baseline`：这台机器从哪一版起有公告记录。**新装的机器不弹**（`mark_machine` 记成新装那一版：新人没有「升级」可说）；
  老机器升级到第一个带公告的版本那一次记成空串 = 这一版的公告要看。之后每升一版、这一版有一节，就弹一次、挂红点。
网页版按人记在 `<data_root>/web/users/<人>/release_notes.json`（`web/server/routers/shell.py`），口径同这里。

`AUTO`：测试（conftest 会话级）与自检 / 截图（`main._isolate_db_for_selftest`）关掉——不弹、不挂红点、不写 ui.yaml。

铁律 12 下用户点名要回来的一处（同新手引导）：登在 CLAUDE.md 铁律 12 末尾与 `tests/hint_allowlist.py`（`RELEASE_NOTES`）。
纯 bll、零 Qt。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

#: 真正启动那条路为 True；测试与自检关掉
AUTO = True
#: 正文那一份（随包）
NOTES_FILE = "prompt_release_notes.md"
#: 窗与键上的名字（界面两端同一份）
BUTTON_NAME = "公告"
DIALOG_TITLE = "更新公告"
CLOSE_NAME = "知道了"
#: 一节都没有时窗里那一句（数据：这一版没写公告）
EMPTY_SAID = "没有公告。"
#: ui.yaml 里那一段的名字与代码层缺省（与 `config/ui.example.yaml` 逐格相等，用例钉着）
SECTION = "release_notes"
RELEASE_NOTES_DEFAULT: dict = {"baseline": "", "seen": {}}

_HEAD_RE = re.compile(r"^##\s*(\d+(?:\.\d+){1,3})\s*(?:[（(]\s*([^）)]*?)\s*[）)])?\s*$")
_ITEM_RE = re.compile(r"^\s*[-*]\s+")


@dataclass(frozen=True)
class Section:
    """公告里的一节（一版）。`lines` 是去掉开头「- 」之后的每一条。"""

    version: str
    date: str = ""
    lines: tuple[str, ...] = ()

    @property
    def heading(self) -> str:
        return f"{self.version}（{self.date}）" if self.date else self.version


def shipped_path() -> Path:
    """随包那一份在哪儿（不看数据盘：数据盘上一份老的会把这一版的公告盖掉）。"""
    return Path(__file__).resolve().parents[1] / "config" / NOTES_FILE


def parse(text: str) -> list[Section]:
    """按「## 版本（日期）」切节；`#` 开头的注释行、空行不算；第一个版本标题之前的内容不算。"""
    out: list[Section] = []
    version, date, lines = "", "", []

    def close() -> None:
        if version:
            out.append(Section(version=version, date=date, lines=tuple(lines)))

    for raw in str(text or "").splitlines():
        line = raw.rstrip()
        m = _HEAD_RE.match(line.strip())
        if m:
            close()
            version, date, lines = m.group(1), (m.group(2) or "").strip(), []
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or not version:
            continue
        lines.append(_ITEM_RE.sub("", stripped))
    close()
    return out


def read(path: Path | None = None) -> list[Section]:
    """读随包那一份；读不出回空（不拦界面）。"""
    p = path or shipped_path()
    try:
        return parse(p.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        print(f"[release_notes] 读不出公告: {exc!r}", file=sys.stderr, flush=True)
        return []


def section_for(version: str, sections: list[Section] | None = None) -> Section | None:
    from bll.update.versions import parse as vparse

    want = vparse(version)
    for s in sections if sections is not None else read():
        if vparse(s.version) == want:
            return s
    return None


def current_version() -> str:
    from bll.version import VERSION

    return VERSION


def is_later(a: str, b: str) -> bool:
    """`a` 比 `b` 新（严格大于；`bll.update.versions.is_newer` 那一份比法，网页版服务端不直接用更新那一层）。"""
    from bll.update.versions import is_newer

    return is_newer(a, b)


def as_text(sections: list[Section]) -> str:
    """摆给人看 / 交给更新清单的纯文字：每一节一个标题行，下面每条一行。"""
    return "\n\n".join("\n".join([s.heading] + list(s.lines)) for s in sections)


# ═════════════════════════════════════════════════════════════════ 谁看过

def _state(cfg: dict | None = None) -> dict:
    """ui.yaml 里的 `release_notes` 段，整理成 {"baseline": str, "seen": {账号: 版本}}；写坏了当缺省。"""
    if cfg is None:
        try:
            from bll.config import load_ui_config

            cfg = load_ui_config()
        except Exception:  # noqa: BLE001
            cfg = {}
    section = cfg.get(SECTION) if isinstance(cfg, dict) else None
    if not isinstance(section, dict):
        section = RELEASE_NOTES_DEFAULT
    seen = section.get("seen")
    return {"baseline": str(section.get("baseline") or "").strip(),
            "seen": {str(k): str(v).strip() for k, v in seen.items() if str(v or "").strip()}
            if isinstance(seen, dict) else {}}


def last_seen(user: str, cfg: dict | None = None) -> str:
    """这个人看过的最新那一版；没记过的照这台机器的起点（新装那一版）；都没有回空串（= 一版都没看过）。"""
    st = _state(cfg)
    return st["seen"].get(str(user or ""), "") or st["baseline"]


def shown_sections(*, sections: list[Section] | None = None, version: str | None = None) -> list[Section]:
    """公告窗里摆的：不比这一版新的每一节，最新的在前（还没发的那一节——源码里跑着上一版时——不摆）。"""
    from bll.update.versions import is_newer

    now = version or current_version()
    pool = sections if sections is not None else read()
    return [s for s in pool if not is_newer(s.version, now)]


def unseen_since(seen: str, *, sections: list[Section] | None = None, version: str | None = None) -> list[Section]:
    """比 `seen` 新、不比这一版新的那几节（`seen` 空 = 一版都没看过）。`AUTO` 关着恒空。网页版按人记的也走它。"""
    if not AUTO:
        return []
    from bll.update.versions import is_newer

    seen = str(seen or "").strip()
    return [s for s in shown_sections(sections=sections, version=version) if not seen or is_newer(s.version, seen)]


def unseen(user: str, *, cfg: dict | None = None, sections: list[Section] | None = None,
           version: str | None = None) -> list[Section]:
    """这个人还没看过的那几节，最新的在前。`AUTO` 关着恒空。"""
    return unseen_since(last_seen(user, cfg), sections=sections, version=version)


def _write(state: dict) -> bool:
    try:
        from bll.config import update_ui_config

        update_ui_config(**{SECTION: {"baseline": state.get("baseline", ""), "seen": dict(state.get("seen") or {})}})
        return True
    except Exception as exc:  # noqa: BLE001 - 记不下只是下次再弹一遍，不许拦住界面
        print(f"[release_notes] 记不下看过的公告: {exc!r}", file=sys.stderr, flush=True)
        return False


def mark_seen(user: str, version: str | None = None) -> bool:
    """记下这个人看过 `version`（缺省这一版）的公告。别人的记录一个不动；`AUTO` 关着不写。"""
    if not AUTO:
        return False
    from bll.update.versions import is_newer

    user = str(user or "").strip() or _guest()
    version = str(version or current_version())
    st = _state()
    have = st["seen"].get(user, "")
    if have and not is_newer(version, have):
        return True
    st["seen"][user] = version
    return _write(st)


def _guest() -> str:
    from bll.onboarding.seen import GUEST

    return GUEST


def _user_file_has_section() -> bool:
    from bll import config as _cfg

    path = _cfg.user_config_dir() / "ui.yaml"
    if not path.is_file():
        return False
    try:
        data = _cfg._read_yaml_file(path)  # noqa: SLF001 - 同一份读法（含缓存），同 onboarding.seen
    except Exception:  # noqa: BLE001
        return False
    return isinstance(data, dict) and isinstance(data.get(SECTION), dict)


def mark_machine() -> str:
    """真正启动时跑一次（排在新手引导的 `mark_existing_machine` **之前**：它会给全新机器写 ui.yaml，排在后面的话
    全新机器就像用过的机器）：用户那份 ui.yaml 已经有这一段就什么都不做；用过的机器（升级上来）记一段空的起点——
    这一版的公告要弹；全新机器把起点记成这一版——不弹。回一句做了什么（空串 = 早就跑过）。永不抛。"""
    if not AUTO:
        return ""
    try:
        if _user_file_has_section():
            return ""
        from bll.onboarding.seen import used_before

        if used_before():
            ok = _write({"baseline": "", "seen": {}})
            return "升级上来的机器：这一版的公告要弹一次" if ok else ""
        ok = _write({"baseline": current_version(), "seen": {}})
        return f"新装的机器：从 {current_version()} 起记公告" if ok else ""
    except Exception as exc:  # noqa: BLE001
        print(f"[release_notes] 记不下这台机器从哪一版起: {exc!r}", file=sys.stderr, flush=True)
        return ""
