# -*- coding: utf-8 -*-
"""网页版服务端的护栏（2026-10-26 网页版第 0 期）。

电脑版那几道源码扫描只扫 bll / activity / ui（`test_clock`、`test_no_arrow_literals`、`test_no_infra_in_ui_strings`、
`test_no_hints_ui`），`web/server` 在射程外——这里给它补同一套判据（直接用那几份测试里的常量，不另抄一份），外加网页版自己的几条：
- 服务端在 Linux 上跑、没有 Qt：`web/server` 用到的每一个模块在干净的子进程里 import 完，`sys.modules` 里不许有 PySide / shiboken；
- 不许碰电脑版专有的路：Qt、win32com、`os.startfile`、`bll.files_open`、起 Edge 开 ERP（`open_erp`）；activity 里只许读两份纯数据
  （`nav_map`、`ui_actions`）；关掉自动更新 / ODA 下载的那几个开关只在 `boot.py` 里碰；
- 服务器上是 Python 3.10：`web/server` 与 `bll/context.py` 按 3.10 的语法解析得过；
- 电脑版一行都不 import `web`（不然 PyInstaller 会把它收进安装包）。
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SERVER = ROOT / "web" / "server"


def _server_files() -> list[Path]:
    return sorted(SERVER.rglob("*.py"))


def _strings(path: Path):
    """(行号, 字面量) —— 文档串不算（给维护的人看的，不上屏）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node.lineno, node.value


def _imports(path: Path) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.add(node.module)
    return out


def test_server_reads_beijing_time_only_through_bll_clock():
    pat = re.compile(r"\bdatetime\.now\(\)|\bdate\.today\(\)")
    hits = [f"{p.relative_to(ROOT)}:{i}" for p in _server_files()
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if not line.lstrip().startswith("#") and pat.search(line)
            and p.name != "testing.py"]   # 测试夹具签令牌的有效期是本机时间自己跟自己比（同 bll/auth）
    assert not hits, "业务时间走 bll/clock.py：" + "、".join(hits)


def test_server_strings_have_no_arrows_or_pictographs():
    from tests.test_no_arrow_literals import _PICTO

    hits = [f"{p.relative_to(ROOT)}:{n} {s[:30]!r}" for p in _server_files() for n, s in _strings(p) if _PICTO.search(s)]
    assert not hits, hits


def test_server_strings_name_no_private_server_directory():
    from tests.test_no_infra_in_ui_strings import _TOKENS

    hits = [f"{p.relative_to(ROOT)}:{n}" for p in _server_files() for n, s in _strings(p)
            if any(t in s for t in _TOKENS)]
    assert not hits, hits


def test_server_messages_carry_no_next_step_or_ai_status_words():
    """铁律 12 与 2026-10-15：会上屏的话只说结果与原因，不教下一步、不说 AI 怎么干的活。"""
    from tests.test_no_hints_ui import _reminder_marker, _tail_marker

    hits = []
    for p in _server_files():
        for n, s in _strings(p):
            if not re.search(r"[一-鿿]", s):
                continue
            marker = _tail_marker(s) or _reminder_marker(s)
            if marker:
                hits.append(f"{p.relative_to(ROOT)}:{n} [{marker}] {s[:40]}")
    assert not hits, hits


#: web/server 里不许出现的 import（Linux 上没有、或是电脑版专有的那条路）
_BANNED_IMPORTS = ("PySide6", "PySide2", "shiboken6", "shiboken2", "win32com", "pythoncom",
                   "bll.files_open", "bll.ai.stream", "bll.widgets.cjk_font", "ui")
#: 只有这里能碰电脑版那几个后台开关（为了关掉它们）
_BOOT_ONLY = ("bll.update", "bll.dwg.oda_install")
#: activity 里只许读这几份纯数据
#: （home_actions 2026-10-26 加：首页「你还可以」的名册，只有 dataclass 与读 ui.yaml，零 Qt）
_ACTIVITY_OK = {"activity.nav_map", "activity.ui_actions", "activity.home_actions"}


def test_server_avoids_desktop_only_paths():
    hits = []
    for p in _server_files():
        rel = p.relative_to(ROOT).as_posix()
        for mod in _imports(p):
            if any(mod == b or mod.startswith(b + ".") for b in _BANNED_IMPORTS):
                hits.append(f"{rel}: import {mod}")
            if any(mod == b or mod.startswith(b + ".") for b in _BOOT_ONLY) and p.name != "boot.py":
                hits.append(f"{rel}: import {mod}（只许 boot.py 碰）")
            if (mod == "activity" or mod.startswith("activity.")) and mod not in _ACTIVITY_OK:
                hits.append(f"{rel}: import {mod}")
        text = p.read_text(encoding="utf-8")
        for bad in ("os.startfile", "open_erp(", "msedge"):
            if bad in text:
                hits.append(f"{rel}: {bad}")
    assert not hits, hits


#: 网页服务端会 import 的 bll 新模块（2026-11-08 知识库文件夹与标签、原件、整理分类）：同样只许 3.10 的写法
_NEW_310_MODULES = ("bll/knowledge/classify.py", "bll/knowledge/originals.py", "bll/knowledge/sorting.py")


def test_server_and_context_parse_as_python_310():
    for p in [*_server_files(), ROOT / "bll" / "context.py", *(ROOT / m for m in _NEW_310_MODULES)]:
        ast.parse(p.read_text(encoding="utf-8"), filename=str(p), feature_version=(3, 10))


def test_the_desktop_never_imports_web():
    hits = []
    for top in ("bll", "activity", "ui", "schemas", "tools"):
        for p in sorted((ROOT / top).rglob("*.py")):
            for mod in _imports(p):
                if mod == "web" or mod.startswith("web."):
                    hits.append(f"{p.relative_to(ROOT)}: {mod}")
    for mod in _imports(ROOT / "main.py"):
        if mod == "web" or mod.startswith("web."):
            hits.append(f"main.py: {mod}")
    assert not hits, "电脑版不许 import web（会被收进安装包）：" + "、".join(hits)


def test_every_module_the_server_touches_imports_without_qt():
    mods = set()
    for p in _server_files():
        mods.update(m for m in _imports(p)
                    if m.split(".")[0] in ("bll", "activity", "web", "schemas"))
    code = (
        "import importlib, sys\n"
        f"mods = {sorted(mods)!r}\n"
        "for m in mods:\n"
        "    importlib.import_module(m)\n"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('PySide6', 'PySide2', 'shiboken6', 'shiboken2'))\n"
        "print('QT:' + ','.join(bad))\n"
    )
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=str(ROOT), capture_output=True,
                         text=True, encoding="utf-8", timeout=180)
    assert out.returncode == 0, out.stderr[-2000:]
    line = [ln for ln in out.stdout.splitlines() if ln.startswith("QT:")][-1]
    assert line == "QT:", f"服务端用到的模块把 Qt 拉进来了：{line}"
