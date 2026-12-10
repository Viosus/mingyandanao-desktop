"""数据盘根用不了时，自动更新的安装包照样有地方落；登录存不进配置时，整个盘不在要说没有那个盘（2026-11-22）。

由来：1.20.0 及以前，没配过数据盘根的新电脑指着 `D:/明之言ERPF系统_data`。没有 D 盘的电脑登录时报
「账号配置：存不进这台电脑的数据目录（D:\\明之言ERPF系统_data\\config）：文件或文件夹不在了」，而自动更新也往同一个
数据盘根里下安装包——服务器日志实查，那几台取到了 1.20.2 的清单，安装包一次都没下下来，只能人去下载页重装。
1.20.2 起没配过的新电脑用本机缺省（`bll.config._data_root`）；这里钉的是另外两件：
① `bll/update/client.updates_dir`：数据盘根那里建不起来 / 写不进就退到系统临时文件夹，下次数据盘根再出什么事，更新照样进得来；
② `bll/auth/provision._write_failed`：整个盘不在时说「这台电脑上没有 X 盘」，不说成「文件或文件夹不在了」。
零联网（MockTransport）、不碰真数据盘与真临时文件夹（都换成 tmp_path 下面的）。
"""

from __future__ import annotations

import hashlib
import os
import string
import sys
import tempfile
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import config, errtext  # noqa: E402
from bll.auth import provision  # noqa: E402
from bll.update import client, launcher, service  # noqa: E402

BODY = b"installer-12"


def _transport():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=BODY, headers={"content-length": str(len(BODY))})
    return httpx.MockTransport(handler)


def _info():
    return service.UpdateInfo(version="9.9.9", file="ERPF-Setup-9.9.9.exe", size=len(BODY),
                              sha256=hashlib.sha256(BODY).hexdigest(),
                              url="http://106.15.230.133/erpf/ERPF-Setup-9.9.9.exe", variant="win10")


def _broken_root(tmp_path: Path) -> Path:
    """一个建不起子文件夹的数据盘根：它的上一层是个文件（同没有那个盘一样，`mkdir` 抛 OSError）。"""
    blocker = tmp_path / "not-a-folder"
    blocker.write_bytes(b"x")
    return blocker / "明之言ERPF系统_data"


def _missing_letter() -> str:
    for letter in reversed(string.ascii_uppercase[3:]):
        if not os.path.exists(f"{letter}:\\"):
            return letter
    pytest.skip("这台电脑上每个盘符都占着")


def test_updates_go_into_the_data_root_when_it_is_usable(tmp_path, monkeypatch):
    root = tmp_path / "data"
    monkeypatch.setattr(config, "_data_root", lambda: root)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "temp"))
    assert client.updates_dir() == root / "cache" / "updates"
    assert (root / "cache" / "updates").is_dir()
    assert not list((root / "cache" / "updates").iterdir())            # 试写的那个文件不留


def test_updates_fall_back_to_the_temp_folder_when_the_data_root_cannot_be_made(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_data_root", lambda: _broken_root(tmp_path))
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "temp"))
    got = client.updates_dir()
    assert got == tmp_path / "temp" / client.FALLBACK_DIR_NAME and got.is_dir()


def test_an_update_still_downloads_and_plans_when_the_data_root_is_broken(tmp_path, monkeypatch):
    """1.20.0 卡住的就是这一步：清单取到了，安装包下不下来。"""
    monkeypatch.setattr(config, "_data_root", lambda: _broken_root(tmp_path))
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "temp"))
    got, why = service.download_update(_info(), transport=_transport())
    assert why == "" and got == tmp_path / "temp" / client.FALLBACK_DIR_NAME / "ERPF-Setup-9.9.9.exe"
    assert got.read_bytes() == BODY
    cmd, cwd = launcher.plan(got)                                      # 装完重开的脚本也落得下
    assert Path(cwd) == got.parent and (got.parent / launcher.BAT_NAME).is_file()
    assert str(got) in cmd


@pytest.mark.skipif(os.name != "nt", reason="盘符只有 Windows 上有")
def test_missing_drive_names_the_drive_and_only_the_drive():
    letter = _missing_letter()
    assert errtext.missing_drive(f"{letter}:/明之言ERPF系统_data/config") == f"这台电脑上没有 {letter} 盘"
    assert errtext.missing_drive(f"{letter.lower()}:\\x") == f"这台电脑上没有 {letter} 盘"
    system = os.environ.get("SystemDrive", "C:")
    assert errtext.missing_drive(system + "\\Windows") == ""
    assert errtext.missing_drive(r"\\server\share\x") == ""            # 网络路径不判
    assert errtext.missing_drive("相对路径/x") == ""
    assert errtext.missing_drive(None) == ""


@pytest.mark.skipif(os.name != "nt", reason="盘符只有 Windows 上有")
def test_login_says_the_drive_is_missing_instead_of_a_missing_file(monkeypatch):
    letter = _missing_letter()
    folder = Path(f"{letter}:/明之言ERPF系统_data/config")
    monkeypatch.setattr(config, "user_config_dir", lambda: folder)
    exc = FileNotFoundError(3, "系统找不到指定的路径。", str(folder))
    said = provision._write_failed("账号配置", exc)                    # noqa: SLF001
    assert said == f"账号配置：存不进这台电脑的数据目录（{folder}）：这台电脑上没有 {letter} 盘。"
    assert "不在了" not in said


def test_login_keeps_the_old_reason_when_the_drive_is_there(tmp_path, monkeypatch):
    folder = tmp_path / "data" / "config"
    monkeypatch.setattr(config, "user_config_dir", lambda: folder)
    said = provision._write_failed("账号配置", FileNotFoundError(2, "x", str(folder / "auth.yaml")))   # noqa: SLF001
    assert said.endswith("：文件或文件夹不在了。")
    said = provision._write_failed("账号配置", PermissionError(13, "x"))                          # noqa: SLF001
    assert "没有权限" in said
