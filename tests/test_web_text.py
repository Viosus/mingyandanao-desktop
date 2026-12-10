# -*- coding: utf-8 -*-
"""网页版前端的字（2026-10-26 网页版第 0 期）：铁律 5、铁律 12、2026-10-15 照电脑版一样管。

电脑版靠 `test_plain_text_ui`（运行时扫控件上的字）与 `test_no_hints_ui`（源码扫描）管；网页版没有 Qt 控件可扫，
改成管住字的来源：
1. 组件（.vue / .ts）里不许有中文字面量（注释除外）——界面上的字一律在 `web/client/src/locale/zh-CN.ts`；
2. 那一份里：每一句都不许有象形字符、Markdown 记号、教下一步的记号、说 AI 怎么干活的记号（常量直接取电脑版那两份测试，不另抄）；
   `name.*` 要像个名字（不超过 12 个字、不带句读）；`ph.*` 只许是字段名（不超过 8 个字、不带标点）；
3. 样式与脚本里不许写裸色值（`#xxxxxx`、`rgb(`、`hsl(`）——颜色一律 `var(--…)`，由 `tools/make_web_theme.py` 从
   `bll/widgets/theme.py` 生成（电脑版「只留一支强调色」那条，这样才管得住）。
放行只有两类：生成出来的文件（tokens、图标）与下面 `PLACEHOLDER_OK` 里登记的占位（照搬电脑版 `tests/hint_allowlist.py` 的那条）。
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

SRC = ROOT / "web" / "client" / "src"
LOCALE = SRC / "locale" / "zh-CN.ts"
GENERATED = {SRC / "theme" / "tokens.ts", SRC / "theme" / "tokens.css", SRC / "icons" / "lineIcons.ts"}

#: 占位放行（2026-09-24 用户点名要的首页那一句，电脑版 hint_allowlist 里同一条）
PLACEHOLDER_OK = {"有什么可以帮到你的吗？"}

_CJK = re.compile(r"[一-鿿]")
_SECTION = re.compile(r"^  (\w+): \{\s*$")
_ENTRY = re.compile(r"^    (\w+): (?:\([^)]*\) => )?(['`])(.*)\2,?\s*$")


def locale_entries() -> list[tuple[str, str, str]]:
    """(段, 键, 字)。只认 `  段: {` 下面一行一条的写法；写成别的样子这里就读不到——下面那条用例会逮住。"""
    out = []
    section = ""
    for line in LOCALE.read_text(encoding="utf-8").splitlines():
        m = _SECTION.match(line)
        if m:
            section = m.group(1)
            continue
        m = _ENTRY.match(line)
        if m and section:
            out.append((section, m.group(1), m.group(3)))
    return out


def _strip_comments(text: str) -> str:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(^|[\s;{}(),])//[^\n]*", r"\1", text)


def _sources(*suffixes: str) -> list[Path]:
    return sorted(p for p in SRC.rglob("*") if p.suffix in suffixes and p not in GENERATED)


def test_every_locale_line_is_read():
    """每一行带引号的都得被认出来：写成别的样子就逃过了下面几道扫描。"""
    entries = locale_entries()
    assert len(entries) >= 10
    quoted = [ln for ln in LOCALE.read_text(encoding="utf-8").splitlines()
              if re.match(r"^    \w+: ", ln) and _CJK.search(ln)]
    assert len(quoted) == sum(1 for _s, _k, v in entries if _CJK.search(v)), "locale 里有一行没按格式写"
    assert {s for s, _k, _v in entries} <= {"name", "ph", "data", "result"}


def test_components_carry_no_chinese_literals():
    hits = []
    for p in _sources(".vue", ".ts"):
        if p == LOCALE:
            continue
        for i, line in enumerate(_strip_comments(p.read_text(encoding="utf-8")).splitlines(), 1):
            if _CJK.search(line):
                hits.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()[:60]}")
    assert not hits, "界面上的字写进 locale/zh-CN.ts：\n" + "\n".join(hits)


def test_locale_text_follows_the_iron_rules():
    from tests.test_no_hints_ui import _PLACEHOLDER_MARKS, _PLACEHOLDER_MAX, _is_name, _reminder_marker, _tail_marker
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in

    hits = []
    for section, key, text in locale_entries():
        where = f"{section}.{key}「{text}」"
        if _pictograph_in(text):
            hits.append(f"{where} 有象形字符")
        if any(m in text for m in _MARKDOWN_MARKERS):
            hits.append(f"{where} 有 Markdown 记号")
        marker = _tail_marker(text) or _reminder_marker(text)
        if marker:
            hits.append(f"{where} 带「{marker}」（铁律 12 / 2026-10-15）")
        if section == "name" and not _is_name(text):
            hits.append(f"{where} 不像个名字")
        if section == "ph" and text not in PLACEHOLDER_OK and (
                len(text) > _PLACEHOLDER_MAX or any(c in text for c in _PLACEHOLDER_MARKS)):
            hits.append(f"{where} 占位只许是字段名")
    assert not hits, "\n".join(hits)


_HEX = re.compile(r"(?<![\w&])#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{1}|[0-9a-fA-F]{3}|[0-9a-fA-F]{5})?\b")
_FUNC = re.compile(r"\b(?:rgba?|hsla?)\s*\(")


def test_styles_use_theme_variables_only():
    hits = []
    for p in _sources(".vue", ".css", ".ts"):
        text = _strip_comments(p.read_text(encoding="utf-8"))
        if p.suffix == ".vue":
            text = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", text, flags=re.S)
                             + re.findall(r"<script[^>]*>(.*?)</script>", text, flags=re.S))
        for m in list(_HEX.finditer(text)) + list(_FUNC.finditer(text)):
            hits.append(f"{p.relative_to(ROOT)}: {m.group(0)}")
    assert not hits, "颜色一律 var(--…)（tools/make_web_theme.py 从 theme.py 生成）：" + "、".join(hits)
