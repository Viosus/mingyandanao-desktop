# -*- coding: utf-8 -*-
"""整理页填表那条链的步数只许持平或变少（CLAUDE.md 铁律 14 第 3 条，2026-12-08 立）。

用户：「我担心工作流会因为各种缝缝补补更加庞大导致熵增。」量下来 `ai_form.fill_doc_form` 与 `_build` 是这条路上补丁堆得最多的两处：
撞上一个错就在出错处多调一步，各步改同一份数据、先后有依赖，第 N 步要和前面每一步都不打架。这里数这两个函数直接调的步骤
（`ai_form` 自己的函数 + 别的 bll 模块的函数，不数 `obj.get` / `flags.append` 这种），**只许持平或变少**：

- 加一步要同一笔删一步（或者把几步收成一步）；
- 真要净加（新功能，不是补丁），在提交说明里写清为什么，再把下面的上限往上改——**上限平时只许往下改**：
  这一份数少了就把上限一起改小，免得之后的人悄悄长回去。

这是速度带不是证明：拆成更多小函数、把一步藏进另一步都骗得过它。它管的是「随手再加一道」这件事有人看得见。
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AI_FORM = ROOT / "bll" / "formats" / "ai_form.py"

#: 2026-12-08 数的（铁律 14 立的那天）：两个函数各自直接调的步骤个数。只许往下改。
#: 2026-12-09 `_build` 57 → 54：批六那几道里回放证明不了的两道删了（丁基胶 / 结构胶牌子、「膜玻客户提供」），膜面那道挪进程序规则的条件
#: 2026-12-15 `fill_doc_form` 76 → 75：问模型对列那一步（`_ask_columns`）挪进 `bll/formats/column_map`，整理与解析入库共用一份
CEILING = {"fill_doc_form": 75, "_build": 54}

#: 标准库与第三方的模块名不算步骤
_NOT_STEPS = {"json", "copy", "re", "math", "os", "sys", "typing", "dataclasses", "logging", "decimal", "itertools",
              "functools", "collections", "unicodedata", "datetime", "pathlib", "threading", "time", "contextlib"}


def steps_of(source: str, name: str) -> set[str]:
    """`name` 这个函数直接调的步骤：本模块的函数，加上 import 进来的本仓模块的函数（含函数里就地 import 的）。"""
    tree = ast.parse(source)
    funcs = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    mods: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods.update((a.asname or a.name).split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            mods.update(a.asname or a.name for a in n.names)
    mods -= _NOT_STEPS
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    got: set[str] = set()
    for c in ast.walk(fn):
        if not isinstance(c, ast.Call):
            continue
        f = c.func
        if isinstance(f, ast.Name) and f.id in funcs and f.id != name:
            got.add(f.id)
        elif isinstance(f, ast.Name) and f.id in mods:
            got.add(f.id)
        elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in mods:
            got.add(f"{f.value.id}.{f.attr}")
    return {g for g in got if not g.rsplit(".", 1)[-1][:1].isupper()}  # 建一个对象不算一步


def test_the_fill_chain_does_not_grow() -> None:
    source = AI_FORM.read_text(encoding="utf-8")
    over = []
    for name, ceiling in CEILING.items():
        got = steps_of(source, name)
        if len(got) > ceiling:
            over.append(f"ai_form.{name} 直接调了 {len(got)} 步，上限 {ceiling}。加一步要同一笔删一步"
                        f"（CLAUDE.md 铁律 14 第 3 条）。现在调的：{sorted(got)}")
    assert not over, "\n".join(over)


def test_the_ceiling_follows_the_chain_down() -> None:
    """数少了上限跟着改小，不留给下一个人悄悄长回去的余量。"""
    source = AI_FORM.read_text(encoding="utf-8")
    slack = {name: (len(steps_of(source, name)), ceiling) for name, ceiling in CEILING.items()
             if len(steps_of(source, name)) < ceiling}
    assert not slack, "".join(f"ai_form.{n} 现在只调 {got} 步，把 CEILING 里的 {c} 改成 {got}。" for n, (got, c) in slack.items())


def test_the_counter_counts_what_it_says() -> None:
    src = (
        "import json\n"
        "from bll.formats import wording_pass\n"
        "def _a(x):\n    return x\n"
        "def _b(x):\n    return x\n"
        "def f(obj, flags):\n"
        "    from bll.formats import twice\n"
        "    flags.append(json.dumps(obj))\n"
        "    obj.get('k')\n"
        "    _a(_b(obj))\n"
        "    wording_pass.run(obj)\n"
        "    twice.compare(obj, obj)\n"
        "    return f(obj, flags)\n"
    )
    assert steps_of(src, "f") == {"_a", "_b", "wording_pass.run", "twice.compare"}
