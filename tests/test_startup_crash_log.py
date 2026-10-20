"""启动失败要留下痕迹（2026-09-17 用户报「应用重启不出来了」查出来的洞）。

查实：`main.py` 原先一个 `except` 都没有、一行日志都不写，而 `启动.bat` 用的是
**pythonw——没有控制台，stderr 整个丢掉**。于是启动路上出任何错，进程就这么没了，
**不留一个字**：用户看到的是「双击了，什么都没发生」，而「为什么」在设计上就问不出来。
同 data_root 那条「全程没有一句话说过这不是云库」是一族教训（铁律 6）。

这份用例盯三样：日志真的落下来、堆栈只进日志、给用户的话是中文人话且指了路。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAIN = ROOT / "main.py"


def _run_failing_start(tmp_path: Path) -> subprocess.CompletedProcess:
    """真起一次 main.py，但让 MainWindow 的导入当场炸掉。

    日志用 `_crash_log_path` 那条兜底路（程序目录）会脏仓库，所以把 data_root
    指到 tmp——**验证动作不许改生产数据**（2026-09-11 那次事故的口径）。
    """
    code = (
        "import sys; sys.path.insert(0, r'{root}')\n"
        "import bll.config as _c\n"
        "_c.data_root = lambda: __import__('pathlib').Path(r'{tmp}')\n"
        "import builtins; _imp = builtins.__import__\n"
        "def boom(name, *a, **k):\n"
        "    if name == 'activity.main_window':\n"
        "        raise RuntimeError('假装这一层坏了')\n"
        "    return _imp(name, *a, **k)\n"
        "builtins.__import__ = boom\n"
        "exec(open(r'{main}', encoding='utf-8').read(), "
        "{{'__name__': '__main__', '__file__': r'{main}'}})\n"
    ).format(root=ROOT, tmp=tmp_path, main=MAIN)
    # 子进程的 stderr 默认跟控制台代码页（本机 936）走，按 utf-8 读就是一片乱码
    # ——那是**这里的读法**不对，不是产品的毛病，所以钉死子进程的编码再读。
    import os

    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    kw: dict = {}
    if sys.platform == "win32":
        # 跑测试的那个壳不一定有控制台（自动化壳里起的 python.exe 就没有）：子进程没有控制台时
        # main.py 按设计弹原生错误框、最多等 600 秒，比这里的 180 秒长，用例就超时（2026-10-19 在出差
        # 笔记本上撞到）。给子进程一个藏起来的控制台，它就只往 stderr 说、不弹框
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0          # SW_HIDE
        kw = {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": si}
    return subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, encoding="utf-8", errors="replace",
                          timeout=180, cwd=str(ROOT), env=env, **kw)


def test_a_failed_start_leaves_a_log_behind(tmp_path) -> None:
    """最要紧的一条：起不来的时候，盘上留得下「为什么」。"""
    got = _run_failing_start(tmp_path)
    assert got.returncode == 1, got.stderr

    log = tmp_path / "启动出错.log"
    assert log.is_file(), "启动失败必须留下日志，否则这件事没法问"
    said = log.read_text(encoding="utf-8")
    assert "假装这一层坏了" in said and "Traceback" in said, "堆栈要进日志"
    assert "python" in said and "工作目录" in said, "要带环境，换机换盘那类问题靠它定位"


def test_the_user_is_told_in_plain_chinese_and_pointed_somewhere(tmp_path) -> None:
    """给用户看的是中文人话 + 去哪儿看，**堆栈一个字都不给**（铁律 6）。"""
    got = _run_failing_start(tmp_path)
    said = got.stderr or ""
    assert "没能启动" in said
    assert "启动出错.log" in said, "光说失败不指路，等于没说"
    assert "Traceback" not in said and "RuntimeError" not in said, "异常类名/堆栈只进日志"


def test_a_normal_exit_is_not_recorded_as_a_crash(tmp_path) -> None:
    """`--selftest` 跑完是 `sys.exit(0)`（正常退出），不许被记成事故——
    把正常退出写进故障日志，日志就没人看了。"""
    got = subprocess.run([sys.executable, str(MAIN), "--selftest"],
                         capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=600, cwd=str(ROOT))
    assert got.returncode == 0, got.stdout + got.stderr
    assert "selftest ok" in got.stdout
    assert not (tmp_path / "启动出错.log").exists()


def _load_main():
    import importlib.util

    spec = importlib.util.spec_from_file_location("_erpf_main_probe", MAIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # main() 在 __main__ 守卫里，不会跑起来
    return mod


def test_a_failed_selftest_never_writes_the_real_data_disk(tmp_path, monkeypatch) -> None:
    """自检 / 截图起不来时日志写系统临时目录，不写数据盘（2026-09-25：一次串了 PYTHONPATH 的自检
    往真数据盘的 `启动出错.log` 里追加了一条假事故）。正常启动仍然写数据盘。"""
    import tempfile

    import bll.config as cfg

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(cfg, "data_root", lambda: data)
    mod = _load_main()
    for argv in (["main.py", "--selftest"], ["main.py", "--shots", str(tmp_path / "shots")]):
        monkeypatch.setattr(sys, "argv", argv)
        got = mod._crash_log_path()       # noqa: SLF001
        assert got.parent == Path(tempfile.gettempdir()), argv
        assert data not in got.parents
    monkeypatch.setattr(sys, "argv", ["main.py"])
    assert mod._crash_log_path() == data / "启动出错.log"   # noqa: SLF001


def test_the_dialog_only_pops_when_nobody_can_see_the_console() -> None:
    """弹窗是阻塞的：有控制台时印出来就够了，再弹一个会把自动化挂死；
    **没有控制台（pythonw / 打包出来的 exe）才必须弹**，那正是用户什么都看不见的情形。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_erpf_main_probe", MAIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # main() 在 __main__ 守卫里，不会跑起来
    assert mod._has_console() is True     # noqa: SLF001 - pytest 在 sys.modules 里
