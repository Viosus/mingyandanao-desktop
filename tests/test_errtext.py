"""出错时给人看的那一句（`bll/errtext.py`，铁律 6，2026-10-14 1.0 实战测试版前查缺补漏）。

钉住两件事：① 已经是中文人话的原样交回（DbUnavailable、各模块自己 raise 的中文 ValueError），
`[Errno 13] Permission denied: 'D:\\…'` 这类原文换成一句中文、原文进运行记录；
② 界面那两层（activity / ui）里，`except … as exc` 接住的异常不许再直接拼进字符串（只许经 `errtext.said`），
打印与日志那几行不算。
"""
from __future__ import annotations

import ast
import errno
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import errtext  # noqa: E402
from bll.store.dbapi import DbUnavailable  # noqa: E402


def test_human_chinese_reasons_pass_through_unchanged() -> None:
    for exc in (DbUnavailable("数据根目录 D:/明言大脑电脑版_data 不存在——现在连的是本机 SQLite。"),
                ValueError("模板里找不到「合计」那一行"),
                OSError("公司数据库拒绝了这台机器的口令，多半是管理员换过口令了。")):
        assert errtext.said(exc) == str(exc)


def test_raw_os_errors_become_one_plain_sentence(capsys) -> None:
    perm = PermissionError(errno.EACCES, "Permission denied", r"D:\exports\合同.xlsx")
    assert errtext.said(perm) == "没有权限，或文件正被别的程序（比如 Excel、WPS）打开着"
    # Windows 自己的中文原文也带编号，照样换
    busy = OSError(None, "另一个程序正在使用此文件，进程无法访问。", r"D:\a.xlsx", 32)
    assert "被别的程序" in errtext.said(busy)
    assert errtext.said(FileNotFoundError(errno.ENOENT, "No such file", "x")) == "文件或文件夹不在了"
    assert errtext.said(OSError(errno.ENOSPC, "No space left on device")) == "磁盘满了"
    assert errtext.said(ConnectionResetError(10054, "远程主机强迫关闭了一个现有的连接。")) == "网络连不上"
    assert errtext.said(TimeoutError("timed out")) == "等了太久没有回音"
    assert errtext.said(RuntimeError("boom")) == errtext.FALLBACK
    assert errtext.said(RuntimeError("boom"), "没导出成") == "没导出成"
    # 原文进运行记录（没接上时就是 stderr）
    assert "Permission denied" in capsys.readouterr().err


def test_db_unavailable_keeps_its_reason_even_with_technical_bits() -> None:
    exc = DbUnavailable("连不上公司数据库（OperationalError 2003）：等了 8 秒没有回音。")
    assert errtext.said(exc) == str(exc)


def _bad_uses() -> list[str]:
    """activity / ui 里 `except … as NAME` 接住的 NAME 直接进了 f-string 或 str()（打印、日志、比较除外）。"""
    logs = {"print", "_log", "log"}
    out = []
    for d in ("activity", "ui"):
        for p in sorted((ROOT / d).rglob("*.py")):
            tree = ast.parse(p.read_text(encoding="utf-8"))
            parents = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}

            def in_log(n):
                while n in parents:
                    n = parents[n]
                    if isinstance(n, ast.Call):
                        f = n.func
                        if isinstance(f, ast.Name) and f.id in logs:
                            return True
                        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and (
                                f.value.id in ("_LOG", "logging", "log", "logger", "_logger", "LOG")):
                            return True
                    if isinstance(n, (ast.FunctionDef, ast.ExceptHandler)):
                        return False
                return False

            for h in ast.walk(tree):
                if not (isinstance(h, ast.ExceptHandler) and h.name):
                    continue
                for sub in ast.walk(ast.Module(body=h.body, type_ignores=[])):
                    hit = None
                    if (isinstance(sub, ast.FormattedValue) and isinstance(sub.value, ast.Name)
                            and sub.value.id == h.name and sub.conversion in (-1, 115)):
                        hit = sub
                    elif (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "str"
                          and len(sub.args) == 1 and isinstance(sub.args[0], ast.Name) and sub.args[0].id == h.name
                          and not isinstance(parents.get(sub), (ast.Compare, ast.Attribute))):
                        hit = sub
                    if hit is not None and not in_log(hit):
                        out.append(f"{p.relative_to(ROOT)}:{hit.lineno}")
    return out


def test_ui_layers_do_not_paste_caught_exceptions_into_text() -> None:
    bad = _bad_uses()
    assert not bad, "用 errtext.said(exc)：" + ", ".join(bad)
