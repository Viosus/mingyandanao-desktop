"""双击打开文件看后缀；从云端取回来的老版 Office 打「来自网络」标记（2026-11-04 安全评估 A7）。

文件来自云端，`erpf_files` 谁都能写——库里一行字的后缀就是双击时 Windows 交给谁去跑。
在此之前 `files_open.open_file` 什么后缀都交给 `os.startfile`：往库里插一行 .hta / .lnk / .exe，
同事双击就执行；一份带宏的老版 .xls 从缓存里打开是满权限，因为我们自己下的文件没有
浏览器、微信都会打的那个「来自网络」标记。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll import files_open, motw  # noqa: E402


@pytest.fixture()
def started(monkeypatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr(files_open.os, "startfile", lambda p, *a: calls.append(str(p)), raising=False)
    monkeypatch.setattr(files_open, "_shell_execute", lambda p: (False, "测试里不开"))
    return calls


@pytest.mark.parametrize("name", ["报价.exe", "a.HTA", "说明.lnk", "x.vbs", "宏.xlsm", "宏.DOCM",
                                  "加载项.xlam", "镜像.iso", "页.html", "图.svg", "a.ps1", "a.url"])
def test_dangerous_suffixes_are_never_handed_to_windows(tmp_path, started, name) -> None:
    f = tmp_path / name
    f.write_bytes(b"x")
    ok, said = files_open.open_file(f)
    assert not ok and "不直接打开" in said and f.suffix.lower() in said
    assert started == []


@pytest.mark.parametrize("name", ["料单.xls", "合同.pdf", "图.dwg", "明细.xlsx", "扫描.jpg", "说明.docx"])
def test_ordinary_documents_still_open(tmp_path, started, name) -> None:
    f = tmp_path / name
    f.write_bytes(b"x")
    ok, _said = files_open.open_file(f)
    assert ok and started == [str(f)]


def test_config_can_only_add_to_the_list(tmp_path, started, monkeypatch) -> None:
    """`open_file.extra_blocked_suffixes` 只许往里加：写进去的拦，代码里那一份减不掉。"""
    monkeypatch.setattr("bll.config.load_app_config",
                        lambda: {"open_file": {"extra_blocked_suffixes": ["xyz", ".EXE", ""]}})
    for name, should_open in (("a.xyz", False), ("a.exe", False), ("a.pdf", True)):
        f = tmp_path / name
        f.write_bytes(b"x")
        ok, _ = files_open.open_file(f)
        assert ok is should_open, name
    assert ".exe" in files_open.BLOCKED_SUFFIXES


def test_a_broken_config_still_blocks(tmp_path, started, monkeypatch) -> None:
    def _boom():
        raise RuntimeError("坏了")

    monkeypatch.setattr("bll.config.load_app_config", _boom)
    f = tmp_path / "a.exe"
    f.write_bytes(b"x")
    assert files_open.open_file(f)[0] is False and started == []


def test_open_at_page_goes_through_the_same_gate(tmp_path, started) -> None:
    f = tmp_path / "a.hta"
    f.write_bytes(b"x")
    ok, said = files_open.open_at_page(f, page=3)
    assert not ok and "不直接打开" in said and started == []


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="「来自网络」标记是 NTFS 的备用数据流")
def test_old_office_formats_get_the_mark_of_the_web(tmp_path) -> None:
    old, new = tmp_path / "料单.xls", tmp_path / "明细.xlsx"
    old.write_bytes(b"x")
    new.write_bytes(b"x")
    assert motw.mark_if_macro_capable(old) is True
    assert motw.mark_if_macro_capable(new) is False
    try:
        zone = Path(str(old) + ":Zone.Identifier").read_text(encoding="ascii")
    except OSError:
        pytest.skip("这块盘不是 NTFS")
    assert "ZoneId=3" in zone


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="「来自网络」标记是 NTFS 的备用数据流")
def test_blob_cache_marks_old_office_files_it_writes(tmp_path) -> None:
    from bll.store import blobs

    target = tmp_path / "cache" / "桶" / "k.xls"
    assert blobs._put_cache(target, b"data")
    try:
        zone = Path(str(target) + ":Zone.Identifier").read_text(encoding="ascii")
    except OSError:
        pytest.skip("这块盘不是 NTFS")
    assert "ZoneId=3" in zone
