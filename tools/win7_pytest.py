# -*- coding: utf-8 -*-
r"""在 Win7 那套环境（Python 3.8 + PySide2 + ezdxf 1.1.4）上把全套测试分组并着跑（2026-12-02 恢复 Win7 构建时加的）。

为什么要它：Win7 版与 Win10 版出自同一份源码，但 3.9 以后才有的写法——运行时求值的 `list[str]`、`dict | dict`、
`str.removeprefix`、新版第三方库才有的接口——在开发机的 Python 3.14 上一路绿，装到 Win7 上才抛。Win7 三关
（`win7_qt_scan` / `win7_click_sweep` / `win7_dialog_sweep`）只走到界面那一层，bll 里的要靠全套测试照出来。
Win7 构建环境没装 pytest-xdist（那是构建环境，不往里添开发工具），所以这里自己把测试文件分成 N 组、每组一个 pytest 进程。

用法（先 `.\tools\build_win7.ps1 -SyncOnly` 把工作树同步到构建根\src，再用 3.8 那个解释器跑**同步过去的这一份**）：
    D:\erpf7\venv\Scripts\python.exe -X utf8 D:\erpf7\src\tools\win7_pytest.py              # 六组，约十分钟
    D:\erpf7\venv\Scripts\python.exe -X utf8 D:\erpf7\src\tools\win7_pytest.py --only 4,5   # 只重跑第 4、5 组

- 日志落 `<构建根>\logs38\g<i>.log`，末尾打每一组的最后一行与没过的用例名；有一组没过退出码是 1。
- 网页版的测试（`tests/test_web_*.py`）不跑：网页版服务端不在 Win7 包里，那套环境也没装 fastapi。
- 同步过去的树不带 `.git`、不带 git 忽略的真实单据：要 git 的、要 samples 的用例在那里会跳过或红，不算 Win7 的毛病——
  拿同一条在开发机上的结果对着看。

只用标准库，Python 3.8 起都跑得了。
"""

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
LOGS = SRC.parent / "logs38"


def groups_of(n: int) -> list:
    """测试文件按大小排开、轮流分到 n 组（大文件不扎堆）；网页版的不要。组的编号不随有没有网页版的文件变。"""
    files = sorted((SRC / "tests").glob("test_*.py"), key=lambda p: (-p.stat().st_size, p.name))
    out = [[] for _ in range(n)]
    for i, f in enumerate(files):
        if not f.name.startswith("test_web_"):
            out[i % n].append("tests/" + f.name)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="在 Python 3.8 + PySide2 上分组并着跑全套测试")
    ap.add_argument("--groups", type=int, default=6, help="分几组（缺省 6）")
    ap.add_argument("--only", default="", help="只跑这几组，逗号隔开（重跑用）")
    args = ap.parse_args(argv)
    if sys.version_info[:2] != (3, 8):
        print("这一份要用 Win7 那个 Python 3.8 环境跑（构建根\\venv\\Scripts\\python.exe），现在是 "
              + sys.version.split()[0] + "。")
        return 2
    only = {int(x) for x in args.only.split(",") if x.strip()} if args.only else None
    LOGS.mkdir(exist_ok=True)
    env = dict(os.environ)
    # 让 `import PySide6` 落到转发给 PySide2 的垫片上。写成绝对路径：有几条用例另起子进程、换了工作目录，
    # 相对路径到了那里就找不到垫片（第一轮里两条用例因此报「No module named 'PySide6'」）
    env["PYTHONPATH"] = str(SRC / "packaging" / "win7")
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONIOENCODING"] = "utf-8"
    procs = []
    t0 = time.time()
    for i, group in enumerate(groups_of(max(1, args.groups))):
        if not group or (only is not None and i not in only):
            continue
        log = open(str(LOGS / "g{}.log".format(i)), "w", encoding="utf-8", errors="replace")
        cmd = [sys.executable, "-X", "utf8", "-m", "pytest"] + group + [
            "-q", "-p", "no:cacheprovider", "-W", "ignore", "--tb=short", "--continue-on-collection-errors"]
        procs.append((i, subprocess.Popen(cmd, cwd=str(SRC), env=env, stdout=log, stderr=subprocess.STDOUT), log))
    bad = 0
    for i, proc, log in procs:
        code = proc.wait()
        log.close()
        text = (LOGS / "g{}.log".format(i)).read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        print("第 {} 组（退出码 {}）：{}".format(i, code, lines[-1] if lines else "没有输出"))
        for name in re.findall(r"^(?:FAILED|ERROR) (\S+)", text, flags=re.M):
            print("    " + name)
        bad += 1 if code else 0
    print("用了 {} 秒；日志在 {}".format(int(time.time() - t0), LOGS))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
