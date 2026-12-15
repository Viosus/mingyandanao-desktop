"""一张表逐行跑同一项检查，合成一条用例（2026-12-14 用例瘦身，用户：「目前每次测试要过15000个脚本，能缩减一下嘛？」）。

写法同 `@pytest.mark.parametrize`：参数名串、取值表、`ids=`，叠几层 = 笛卡尔积。区别只在不再一行展开成一条用例——
这一条里逐行跑完，**没过的每一行都列出来**（不在第一处就停），第一处的堆栈接在报告后面。

每一行拿到新的 `tmp_path` 子目录与新的 `monkeypatch`（这一行跑完就撤），行与行之间不串。
用到别的函数级夹具（库、页面、会话、假服务器…）的表别用它：那些夹具一条用例只建一份，行与行会串数据，照旧 parametrize。
带 `marks=` 的 `pytest.param`、`indirect=` 也照旧 parametrize。
"""

from __future__ import annotations

import contextlib
import functools
import inspect
import itertools

import pytest

#: 这几种值直接拿来当这一行的名字（同 pytest 起 id 的口径）；别的值叫「参数名 + 第几行」
_SIMPLE = (str, int, float, bool, type(None))

#: 一行没过时报告里最多摘几行原话
_SAID_LINES = 8


def _names(argnames) -> list:
    if isinstance(argnames, str):
        return [s.strip() for s in argnames.split(",") if s.strip()]
    return list(argnames)


def _is_param(value) -> bool:
    """`pytest.param(...)` 交来的那种（ParameterSet：values / marks / id 三格的具名元组）。"""
    return isinstance(value, tuple) and all(hasattr(value, f) for f in ("values", "marks", "id"))


def _label(value, name: str, index: int) -> str:
    if isinstance(value, _SIMPLE):
        text = str(value)
        return text if len(text) <= 40 else text[:37] + "..."
    return f"{name}{index}"


def _rows(argnames, argvalues, ids=None) -> list:
    """一层表 → [(这一行的名字, {参数名: 值})]。"""
    names = _names(argnames)
    out = []
    for index, raw in enumerate(argvalues):
        given = None
        if _is_param(raw):
            if raw.marks:
                raise TypeError("every_row 不接带 marks 的 pytest.param，这张表照旧用 parametrize")
            given, values = raw.id, tuple(raw.values)
        else:
            values = (raw,) if len(names) == 1 else tuple(raw)
        if len(values) != len(names):
            raise TypeError(f"第 {index + 1} 行有 {len(values)} 个值，参数名是 {names}")
        if given is None and ids is not None:
            if callable(ids):
                parts = [ids(v) for v in values]
                given = "-".join(p if p is not None else _label(v, n, index)
                                 for p, v, n in zip(parts, values, names))
            else:
                given = ids[index]
        if given is None:
            given = "-".join(_label(v, n, index) for v, n in zip(values, names))
        out.append((str(given), dict(zip(names, values))))
    return out


def _said(exc: BaseException) -> str:
    lines = (str(exc) or type(exc).__name__).splitlines() or [""]
    head = f"{type(exc).__name__}: {lines[0]}"
    rest = lines[1:_SAID_LINES]
    more = ["      ..."] if len(lines) > _SAID_LINES else []
    return "\n".join([head] + ["      " + line for line in rest] + more)


def _run(fn, grids: list, fixtures: dict) -> None:
    axes = [_rows(*grid) for grid in grids]
    failed, skipped, first = [], [], None
    total = 0
    for number, combo in enumerate(itertools.product(*axes), 1):
        total += 1
        label = "-".join(name for name, _ in combo)
        kwargs = dict(fixtures)
        for _name, values in combo:
            kwargs.update(values)
        with contextlib.ExitStack() as stack:
            if "tmp_path" in fixtures:
                own = fixtures["tmp_path"] / f"row{number}"
                own.mkdir()
                kwargs["tmp_path"] = own
            if "monkeypatch" in fixtures:
                kwargs["monkeypatch"] = stack.enter_context(pytest.MonkeyPatch.context())
            try:
                fn(**kwargs)
            except (pytest.skip.Exception, pytest.xfail.Exception) as exc:
                skipped.append(f"[{label}] {exc}")
            except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001 - 每一行没过都要记下，接着跑下一行
                failed.append(f"  [{label}] {_said(exc)}")
                first = first or exc
    if failed:
        raise AssertionError(f"{len(failed)} / {total} 行没过：\n" + "\n".join(failed)) from first
    if skipped and len(skipped) == total:
        pytest.skip(skipped[0])


def every_row(argnames, argvalues, ids=None):
    """同 `pytest.mark.parametrize(argnames, argvalues, ids=…)` 的写法，整张表合成一条用例逐行跑。"""
    grid = (argnames, argvalues, ids)

    def wrap(fn):
        inner = getattr(fn, "_every_row_inner", fn)
        grids = [grid] + list(getattr(fn, "_every_row_grids", ()))
        taken = {name for g in grids for name in _names(g[0])}

        @functools.wraps(inner)
        def one_case(**fixtures):
            _run(inner, grids, fixtures)

        sig = inspect.signature(inner)
        one_case.__signature__ = sig.replace(
            parameters=[p for p in sig.parameters.values() if p.name not in taken])
        one_case._every_row_inner = inner
        one_case._every_row_grids = grids
        return one_case

    return wrap
