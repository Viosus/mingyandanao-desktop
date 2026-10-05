"""退休绿 `brand.green` / `state.ok` 删掉之后，应用里没有一处还在取它们（2026-10-04 用户拍板 D15「按推荐」）。

两支绿 2026-09-15 起就从界面退休了，只是值一直留在主题表里（一支被测试锁着值，一支说是「留给报表层」，
而报表 / 导出层的绿是那边自己写的色值，从没走过主题表）。删掉之后，谁再写一句 `T.token("state.ok")`
就是在运行时抛 KeyError——那正是「点了没反应」那一类。所以这里扫源码，不等它在界面上炸：

1. `activity/ bll/ ui/ tools/ packaging/ main.py` 里的 Python 字符串（不算 docstring：文件头里留档说它们
   删了是对的）不许是这两个名字，也不许带 `@{brand.green` / `@{state.ok`；
2. 同一批目录里的 `.qss` 不许引用它们（`test_single_accent` 只扫 `ui/styles`，这里把射程放到全仓）；
3. 不许按拼接取 `state.` / `brand.` 一族（`f"state.{level}"`、`"brand." + x`）——那样的写法静态扫不到，
   有一处就等于第 1 条形同虚设。

2026-10-04 第五波又删了五个：四维度键 `accent.order / check / chat / dwg`（值一直等于 accent.primary，
只为 QSS 兼容留着，QSS 改写完就没人用了）与 `bg.index`（2026-09-24 退休的索引栏那一档）。同一道扫描
一起盯着；第 3 条的拼接只管 `state.` / `brand.` 两族（`accent.` / `bg.` 全仓没有拼接取色名的写法）。

Python 3.8 能跑（Win7 那一版）：只用 `ast.Constant` / `ast.JoinedStr` / `ast.BinOp`。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_GONE = ("brand.green", "state.ok",
         # 2026-10-04 第五波
         "accent.order", "accent.check", "accent.chat", "accent.dwg", "bg.index")
_DIRS = ("activity", "bll", "ui", "tools", "packaging")
_FAMILIES = ("state.", "brand.")


def _py_files():
    for name in _DIRS:
        base = ROOT / name
        if base.is_dir():
            yield from sorted(p for p in base.rglob("*.py") if "__pycache__" not in p.parts)
    main = ROOT / "main.py"
    if main.is_file():
        yield main


def _docstring_ids(tree: ast.AST) -> set:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def _str_const(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _offences(path: Path, root: Path = ROOT) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    skip = _docstring_ids(tree)
    bad: list[str] = []
    rel = path.relative_to(root).as_posix()
    for node in ast.walk(tree):
        text = _str_const(node)
        if text is not None and id(node) not in skip:
            if text.strip() in _GONE or any(f"@{{{k}" in text for k in _GONE):
                bad.append(f"{rel}:{node.lineno}: {text.strip()[:60]!r}")
        if isinstance(node, ast.JoinedStr) and node.values:
            head = _str_const(node.values[0])
            if head is not None and head.endswith(_FAMILIES) and len(node.values) > 1:
                bad.append(f"{rel}:{node.lineno}: 按 f-string 拼 {head!r}…")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            head = _str_const(node.left)
            if head is not None and head.endswith(_FAMILIES):
                bad.append(f"{rel}:{node.lineno}: 按 + 拼 {head!r}…")
    return bad


def test_no_python_code_reads_the_deleted_green_tokens() -> None:
    bad = [hit for path in _py_files() for hit in _offences(path)]
    assert not bad, "还在取删掉的退休绿（或按拼接取 state. / brand. 一族）：\n" + "\n".join(bad)


def test_no_stylesheet_anywhere_references_them() -> None:
    bad = []
    for name in _DIRS:
        base = ROOT / name
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.qss")):
            body = path.read_text(encoding="utf-8")
            for key in _GONE:
                if f"@{{{key}}}" in body or f"@{{{key}|" in body:
                    bad.append(f"{path.relative_to(ROOT).as_posix()}: @{{{key}}}")
    assert not bad, "QSS 里还在引用删掉的退休绿：\n" + "\n".join(bad)


def test_the_tables_no_longer_carry_them() -> None:
    from bll.widgets import theme

    for mode in ("dark", "light"):
        table = theme.tokens(mode)
        for key in _GONE:
            assert key not in table, f"{mode}: {key}"


def test_the_scan_catches_what_it_is_meant_to(tmp_path) -> None:
    """护栏得真逮得住：字面量、f-string 拼、+ 拼各一处；docstring 里留档的不算。"""
    sample = tmp_path / "x.py"
    sample.write_text(
        '"""文件头留档：brand.green 删了。"""\n'
        'a = T.token("state.ok")\n'
        'b = f"state.{level}"\n'
        'c = "brand." + name\n'
        'd = "QLabel { color: @{brand.green}; }"\n',
        encoding="utf-8")
    hits = _offences(sample, root=tmp_path)
    assert len(hits) == 4, hits
