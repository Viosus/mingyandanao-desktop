"""运行记录（`bll/runlog.py`，2026-10-14 1.0 实战测试版前查缺补漏）。

装出来的 exe 没有控制台，「只进日志」那些话原先哪儿都没进。这里钉住：接上之后 print / logging / 没接住的异常
都落进 `<data_root>/logs/运行记录.log`；超上限留一份老的；写不下去不抛；只在真正启动那条路上接；
已有的打印里不记密钥口令令牌。全部写临时目录，用完把 sys / logging 原样放回。
"""
from __future__ import annotations

import io
import logging
import re
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import runlog  # noqa: E402


@pytest.fixture()
def fresh(monkeypatch):
    """每条用例一份干净的接法；结束把 sys 的几个流、两个 excepthook、logging 根上的 handler 都放回。

    流要在用例**里**换（`fresh()` 一调）：pytest 的输出捕获在 setup 与 call 之间会把 sys.stderr 换回它自己的。"""
    console = io.StringIO()

    def use():
        monkeypatch.setattr(sys, "stderr", console)
        monkeypatch.setattr(sys, "stdout", io.StringIO())
        return console

    monkeypatch.setattr(sys, "stderr", sys.stderr)
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "excepthook", sys.__excepthook__)
    # `threading.__excepthook__` 3.10 才有；Win7 那套 3.8 上进门时的那一个就是原装的
    monkeypatch.setattr(threading, "excepthook", getattr(threading, "__excepthook__", threading.excepthook))
    monkeypatch.setattr(runlog, "_installed", None)
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    yield use
    tee = runlog._installed
    if tee is not None and tee._fh is not None:
        tee._fh.close()
    for h in list(root.handlers):
        if h not in before:
            root.removeHandler(h)
    root.setLevel(level)


def test_prints_logging_and_uncaught_errors_land_in_the_file(tmp_path, fresh) -> None:
    console = fresh()
    path = runlog.install(tmp_path, cfg={})
    assert path == tmp_path / runlog.FILE_NAME
    print("[llm] model=qwen 耗时=2.0s", file=sys.stderr)
    print("普通输出")
    logging.getLogger("bll.test").warning("公司知识：没删成：OSError: [WinError 32]")
    logging.getLogger("httpx").info("HTTP Request: GET https://x/?Signature=abc")   # INFO 不记
    try:
        raise ValueError("坏了")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    text = path.read_text(encoding="utf-8")
    assert "[错误] [llm] model=qwen" in text
    assert "[信息] 普通输出" in text
    assert "bll.test WARNING 公司知识：没删成" in text
    assert "Signature" not in text
    assert "没接住的异常" in text and "ValueError: 坏了" in text
    # 每一行开头都是北京时间
    lines = [ln for ln in text.splitlines() if ln.strip()]
    assert all(re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", ln) or ln.startswith(("  ", "Traceback", "ValueError"))
               for ln in lines), lines
    # 源码运行时控制台照样看得到
    assert "[llm] model=qwen" in console.getvalue()
    # 再调一次不重复接
    assert runlog.install(tmp_path, cfg={}) == path


def test_a_thread_that_dies_is_written_down(tmp_path, fresh) -> None:
    fresh()
    path = runlog.install(tmp_path, cfg={})

    def boom():
        raise RuntimeError("线程里坏了")

    t = threading.Thread(target=boom, name="probe")
    t.start()
    t.join()
    text = path.read_text(encoding="utf-8")
    assert "线程 probe 里没接住的异常" in text and "RuntimeError: 线程里坏了" in text


def test_an_oversized_log_keeps_one_old_copy(tmp_path, fresh) -> None:
    fresh()
    big = tmp_path / runlog.FILE_NAME
    big.write_text("x" * 300_000, encoding="utf-8")
    (tmp_path / runlog.OLD_NAME).write_text("更老的", encoding="utf-8")
    path = runlog.install(tmp_path, cfg={"log": {"max_mb": 0.1}})
    assert (tmp_path / runlog.OLD_NAME).stat().st_size == 300_000
    assert path.stat().st_size < 1000


def test_limits_fall_back_on_bad_values() -> None:
    d = runlog.DEFAULTS["max_mb"] * 1024 * 1024
    for bad in ({"log": {"max_mb": "x"}}, {"log": {"max_mb": float("nan")}}, {"log": {"max_mb": 1e9}},
                {"log": "x"}, {}):
        assert runlog.max_bytes(bad) == d, bad
    assert runlog.max_bytes({"log": {"max_mb": 1}}) == 1024 * 1024
    import yaml

    shipped = yaml.safe_load((ROOT / "config" / "app.example.yaml").read_text(encoding="utf-8"))
    assert shipped["log"] == runlog.DEFAULTS


def test_a_log_that_cannot_be_written_never_raises(tmp_path, fresh) -> None:
    console = fresh()
    blocker = tmp_path / "blocker"
    blocker.write_text("不是目录", encoding="utf-8")
    assert runlog.install(blocker / "sub", cfg={}) is None       # 目录建不了：不接、不抛
    path = runlog.install(tmp_path, cfg={})
    runlog._installed._fh.close()                                 # 文件中途写不进去了
    print("照样不抛", file=sys.stderr)
    assert "照样不抛" in console.getvalue() and path.is_file()


def test_only_the_real_startup_path_installs_it() -> None:
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    assert src.count("runlog.install()") == 1
    at = src.index("runlog.install()")
    isolate = src.index("_isolate_db_for_selftest()      # 必须在建窗口之前")
    real = src.index("    else:\n", isolate)
    assert isolate < real < at < src.index("from PySide6.QtCore import QTimer", at)


def test_existing_prints_and_logs_carry_no_secrets() -> None:
    """接上之后这些话真落盘了，所以打印与 logging 里不许带密钥口令令牌（只看调用那一行）。"""
    bad = re.compile(r"(print|_LOG\.\w+|logging\.\w+|log\.\w+)\(.*\b(api_key|password|passwd|access_key_secret|"
                     r"secret_key|session_token)\b")
    hits = []
    for d in ("bll", "activity", "ui"):
        for p in (ROOT / d).rglob("*.py"):
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if bad.search(line):
                    hits.append(f"{p.relative_to(ROOT)}:{n}")
    assert not hits, hits
