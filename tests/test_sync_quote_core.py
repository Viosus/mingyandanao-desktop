"""`tools/sync_quote_core.py`：拷过去之后逐字节一样，多出来的旧文件删掉，`--check` 对不上返回 1。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import sync_quote_core as sync  # noqa: E402


def test_apply_then_check_is_clean(tmp_path):
    dst = tmp_path / "quote_core"
    assert sync.main(["--check", str(dst)]) == 1            # 还没拷
    (dst).mkdir()
    (dst / "old_gone.py").write_text("x = 1\n", encoding="utf-8")
    assert sync.main(["--apply", str(dst)]) == 0
    assert not (dst / "old_gone.py").exists()
    assert sync.main(["--check", str(dst)]) == 0
    assert (dst / "golden_cases.json").is_file() and "CORE_VERSION" in (dst / "VENDORED.txt").read_text(encoding="utf-8")
    (dst / "build.py").write_text("# 改坏了\n", encoding="utf-8")
    assert sync.compare(dst) == ["build.py 不一样"]


def test_the_vendored_copy_runs_on_its_own(tmp_path):
    """拷过去的那一份不靠 bll 也能跑金标准（服务端就是这么用的）。"""
    import subprocess

    dst = tmp_path / "pkg" / "quote_core"
    assert sync.main(["--apply", str(dst)]) == 0
    # -I：不带 bll、不带当前目录；只把拷过去的那一份放上路径
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from quote_core.golden import check_all; "
            "bad = check_all(); print(bad); sys.exit(1 if bad else 0)")
    out = subprocess.run([sys.executable, "-I", "-c", code, str(dst.parent)], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
