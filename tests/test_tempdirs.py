"""`bll/tempdirs.py`：临时目录按前缀自己收拾（2026-11-09 清 C 盘时攒了 9000 个、12 GB）。

钉住的口径：只删名字对得上、而且里面每一样东西都早于期限的目录；只读文件也删得掉；新的、
深处刚写过的、名字对不上的、文件、留着的那一个都不碰；前缀太短不认；永不抛；
建自检沙箱、ODA / LibreDWG 临时目录之前真的会收拾。
"""

from __future__ import annotations

import os
import stat
import time
from pathlib import Path

import pytest

from bll import tempdirs

OLD = time.time() - 3 * 24 * 3600


@pytest.fixture(autouse=True)
def _fresh_memo(monkeypatch):
    monkeypatch.setattr(tempdirs, "_DONE", set())


def _age(path: Path, when: float = OLD) -> None:
    """把一棵目录里每一样东西（连目录本身）的修改时间都拨到 when；先拨里面的、最后拨目录本身。"""
    for root, dirs, files in os.walk(path, topdown=False):
        for name in files + dirs:
            os.utime(os.path.join(root, name), (when, when))
        os.utime(root, (when, when))


def _sandbox(parent: Path, name: str, *, read_only: bool = False) -> Path:
    d = parent / name
    (d / "in").mkdir(parents=True)
    f = d / "in" / "图纸.dwg"
    f.write_bytes(b"AC1032")
    if read_only:
        os.chmod(f, stat.S_IREAD)
    _age(d)
    return d


def test_an_old_sandbox_is_removed_even_with_read_only_files_inside(tmp_path) -> None:
    d = _sandbox(tmp_path, "erpf_oda_abc123", read_only=True)
    assert tempdirs.prune("erpf_oda_", 24 * 3600, parent=tmp_path) == 1
    assert not d.exists()


def test_recent_or_still_written_or_unrelated_things_are_left_alone(tmp_path) -> None:
    new = tmp_path / "erpf_oda_new"
    new.mkdir()
    busy = _sandbox(tmp_path, "erpf_oda_busy")
    (busy / "in" / "图纸.dwg").write_bytes(b"still writing")  # 深处刚写过，目录本身的时间没变
    os.utime(busy, (OLD, OLD))
    os.utime(busy / "in", (OLD, OLD))
    other = _sandbox(tmp_path, "erpf_lrd_xyz")                # 名字对不上
    a_file = tmp_path / "erpf_oda_file.txt"                   # 文件不碰
    a_file.write_text("x", encoding="utf-8")
    os.utime(a_file, (OLD, OLD))
    kept = _sandbox(tmp_path, "erpf_oda_keepme")              # 点名留着的

    assert tempdirs.prune("erpf_oda_", 24 * 3600, parent=tmp_path, keep=[kept]) == 0
    assert new.exists() and busy.exists() and other.exists() and a_file.exists() and kept.exists()


def test_short_prefixes_and_bad_arguments_never_remove_anything(tmp_path) -> None:
    d = _sandbox(tmp_path, "tmpabc")
    assert tempdirs.prune("tmp", 3600, parent=tmp_path) == 0
    assert tempdirs.prune("", 3600, parent=tmp_path) == 0
    assert tempdirs.prune("tmpabc", 0, parent=tmp_path) == 0
    assert tempdirs.prune("tmpabcdef", 3600, parent=tmp_path / "不存在") == 0
    assert d.exists()


def test_once_per_process_and_the_limit_spreads_a_backlog_over_runs(tmp_path) -> None:
    for i in range(5):
        _sandbox(tmp_path, f"erpf-selftest-{i}")
    assert tempdirs.prune("erpf-selftest-", 3600, parent=tmp_path, limit=2) == 2
    assert tempdirs.prune("erpf-selftest-", 3600, parent=tmp_path, limit=2) == 0   # 这个进程收拾过了
    assert tempdirs.prune("erpf-selftest-", 3600, parent=tmp_path, limit=10, once=False) == 3
    assert not list(tmp_path.glob("erpf-selftest-*"))


def test_a_link_is_never_followed(tmp_path) -> None:
    target = _sandbox(tmp_path, "real_data")
    link = tmp_path / "erpf_oda_link"
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("这台机器建不了符号链接")
    assert tempdirs.prune("erpf_oda_", 3600, parent=tmp_path) == 0
    assert (target / "in" / "图纸.dwg").exists()


def test_the_oda_channel_clears_old_leftovers_before_making_its_own(tmp_path) -> None:
    from bll.dwg.channels import OdaChannel

    root = tmp_path / "oda_tmp"
    root.mkdir()
    old = _sandbox(root, "erpf_oda_leftover", read_only=True)
    fresh = root / "erpf_oda_running"
    fresh.mkdir()
    made = OdaChannel({"oda_temp_root": str(root)})._temp_base({"oda_temp_root": str(root)})
    assert made.exists() and fresh.exists() and not old.exists()


def test_the_libredwg_channel_clears_old_leftovers_too(tmp_path) -> None:
    from bll.dwg.libredwg import LibreDwgChannel

    root = tmp_path / "lrd_tmp"
    root.mkdir()
    old = _sandbox(root, "erpf_lrd_leftover", read_only=True)
    made = LibreDwgChannel({"oda_temp_root": str(root)})._temp_base()
    assert made.exists() and not old.exists()


def test_the_selftest_sandbox_prunes_its_old_siblings(tmp_path) -> None:
    """`main._isolate_db_for_selftest` 建沙箱之前收拾 6 小时以前的同类；在子进程里跑，不动这个进程的模块状态。"""
    import subprocess
    import sys

    base = tmp_path / "temp"
    base.mkdir()
    old = _sandbox(base, "erpf-selftest-old")
    young = _sandbox(base, "erpf-selftest-young")
    _age(young, time.time() - 3600)          # 一小时前：别的会话可能还在用
    repo = Path(__file__).resolve().parents[1]
    env = dict(os.environ, TEMP=str(base), TMP=str(base), QT_QPA_PLATFORM="offscreen")
    code = "import main; print(main._isolate_db_for_selftest())"
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=str(repo), env=env,
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    made = Path(out.stdout.strip().splitlines()[-1])
    assert made.parent.resolve() == base.resolve() and made.exists()
    assert not old.exists() and young.exists()
