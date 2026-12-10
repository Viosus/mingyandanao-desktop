# -*- coding: utf-8 -*-
"""一键下载安装 ODA 转换器（2026-10-12 用户：「把 ODA converter 直接包进安装包，不要让用户自己下了」；ODA 协议不许随商业
软件分发，拍板改成「应用内一键下载安装」，见 bll/dwg/oda_install.py 文件头）。

锁：下载只认 https 与名单上的主机（每一跳都判、不跟随自动跳转）、大小与 MSI 魔数都对才改名、停下 / 不对都不留半截；
签名要 Valid 且签名人是 ODA 才放行；msiexec 退出码说成人话；Windows 10 以前不做；断网闸门；模板与代码缺省逐格相等。
设置页那颗键：下载 → 核签名 → 起 ODA 的安装程序 → 退出后认上转换器写进配置；已经装了就不下载；整理页放进 DWG、
本机没有转换器时问一句、点了就去设置页开始装。全程 MockTransport / 打桩，零联网、不起真 msiexec。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.dwg import oda_install  # noqa: E402

_app = QApplication.instance() or QApplication([])

START = oda_install.INSTALL_DEFAULTS["url"]
S3 = "https://oda-qt.s3.eu-central-1.amazonaws.com/ODAFileConverter_QT6_vc16_amd64dll_27.9.msi?X-Amz-Signature=x"
MSI = oda_install.MSI_MAGIC + b"\0" * 4096


def _conf(**over):
    conf = dict(oda_install.INSTALL_DEFAULTS)
    conf.update({"min_mb": 0.001, "max_mb": 1})
    conf.update(over)
    return conf


def _transport(final: bytes = MSI, *, redirect_to: str = S3, length=None):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "www.opendesign.com":
            return httpx.Response(301, headers={"location": redirect_to})
        headers = {"content-type": "application/x-msi"}
        if length is not None:
            headers["content-length"] = str(length)
        return httpx.Response(200, content=final, headers=headers)

    return httpx.MockTransport(handler), seen


# ---------------------------------------------------------------- bll

def test_the_template_and_the_code_agree() -> None:
    import yaml

    tpl = yaml.safe_load((ROOT / "config" / "dwg.example.yaml").read_text(encoding="utf-8"))
    assert tpl["oda_install"] == oda_install.INSTALL_DEFAULTS


def test_hosts_must_be_https_and_on_the_list() -> None:
    hosts = oda_install.INSTALL_DEFAULTS["hosts"]
    assert oda_install.host_allowed(START, hosts)
    assert oda_install.host_allowed(S3, hosts)
    assert not oda_install.host_allowed(START.replace("https", "http"), hosts)
    assert not oda_install.host_allowed("https://evil.example.com/a.msi", hosts)
    assert not oda_install.host_allowed("https://www.opendesign.com.evil.com/a.msi", hosts)
    assert not oda_install.host_allowed("https://user@www.opendesign.com/a.msi", hosts)


def test_download_follows_the_one_allowed_redirect_and_names_the_file(tmp_path) -> None:
    tmp_path = tmp_path / "dl"      # conftest 在 tmp_path 里另放了别的目录
    transport, seen = _transport(length=len(MSI))
    reports = []
    path, why = oda_install.download(tmp_path, transport=transport, conf=_conf(),
                                     report=lambda got, total: reports.append((got, total)))
    assert why == "" and path == tmp_path / "ODAFileConverter_QT6_vc16_amd64dll_27.9.msi"
    assert path.read_bytes() == MSI
    assert seen[0] == START and seen[1].startswith("https://oda-qt.s3")
    assert reports and reports[-1] == (len(MSI), len(MSI))
    assert not list(tmp_path.glob("*.part"))


def test_a_redirect_off_the_list_is_refused(tmp_path) -> None:
    tmp_path = tmp_path / "dl"      # conftest 在 tmp_path 里另放了别的目录
    transport, seen = _transport(redirect_to="https://cdn.evil.example.com/x.msi")
    path, why = oda_install.download(tmp_path, transport=transport, conf=_conf())
    assert path is None and "名单外" in why
    assert len(seen) == 1 and not list(tmp_path.iterdir())


def test_not_an_msi_or_too_big_leaves_nothing(tmp_path) -> None:
    tmp_path = tmp_path / "dl"      # conftest 在 tmp_path 里另放了别的目录
    transport, _ = _transport(final=b"<html>not found</html>" + b"\0" * 4096)
    path, why = oda_install.download(tmp_path, transport=transport, conf=_conf())
    assert path is None and why == oda_install.SAID_BAD_FILE and not list(tmp_path.iterdir())
    transport, _ = _transport(length=10 * 1024 * 1024)
    path, why = oda_install.download(tmp_path, transport=transport, conf=_conf())
    assert path is None and why == oda_install.SAID_BAD_FILE


def test_stopping_leaves_no_half_file(tmp_path) -> None:
    tmp_path = tmp_path / "dl"      # conftest 在 tmp_path 里另放了别的目录
    transport, _ = _transport()
    path, why = oda_install.download(tmp_path, transport=transport, conf=_conf(), should_stop=lambda: True)
    assert path is None and why == oda_install.SAID_STOPPED and not list(tmp_path.iterdir())


def test_system_proxy_is_read_and_tried_first(monkeypatch) -> None:
    """2026-11-23 用户「ODA convertor 因为连不上官网所以下载不了」：这里原先一律直连（`trust_env=False`），
    而能上 ODA 官网的电脑多半靠系统代理出去（Clash 这类开「系统代理」写进 Windows 设置的就是它）。
    先走代理、连不上再直连；只认 http / https 代理。"""
    import urllib.request

    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "127.0.0.1:7897"})
    assert oda_install.system_proxy() == "http://127.0.0.1:7897"
    assert oda_install._client_options(None) == [{"proxy": "http://127.0.0.1:7897"}, {}]   # noqa: SLF001
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "socks5://127.0.0.1:7891"})
    assert oda_install.system_proxy() == ""
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {})
    assert oda_install._client_options(None) == [{}]                                      # noqa: SLF001
    t = httpx.MockTransport(lambda r: httpx.Response(200))
    assert oda_install._client_options(t) == [{"transport": t}]                            # noqa: SLF001


def _unreachable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connect failed", request=request)

    return httpx.MockTransport(handler)


def test_when_one_way_cannot_connect_the_next_is_tried(tmp_path, monkeypatch) -> None:
    tmp_path = tmp_path / "dl"
    monkeypatch.setattr(oda_install, "_BLOCKED", "")
    ok, seen = _transport(length=len(MSI))
    monkeypatch.setattr(oda_install, "_client_options", lambda _t: [{"transport": _unreachable()},
                                                                    {"transport": ok}])
    path, why = oda_install.download(tmp_path, conf=_conf())
    assert why == "" and path is not None and path.read_bytes() == MSI
    assert seen[0] == START, "换一种连法要从官网那个地址重新起（S3 的签名链接 60 秒过期）"


def test_all_ways_failing_says_no_net_and_leaves_no_half_file(tmp_path, monkeypatch) -> None:
    tmp_path = tmp_path / "dl"
    monkeypatch.setattr(oda_install, "_BLOCKED", "")

    class _Broken(httpx.SyncByteStream):
        def __iter__(self):
            yield MSI[:16]
            raise httpx.ReadError("connection reset")

    def mid_way(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.opendesign.com":
            return httpx.Response(301, headers={"location": S3})
        return httpx.Response(200, stream=_Broken())

    monkeypatch.setattr(oda_install, "_client_options",
                        lambda _t: [{"transport": httpx.MockTransport(mid_way)}, {"transport": _unreachable()}])
    path, why = oda_install.download(tmp_path, conf=_conf())
    assert path is None and why == oda_install.SAID_NO_NET
    assert not list(tmp_path.glob("*.part")), "下到一半断了不留半截"


def test_a_picked_installer_is_checked_like_a_downloaded_one(tmp_path) -> None:
    """「从文件安装…」（2026-11-23）：官网怎么都连不上的机器，人在别的电脑上下好拷过来——照样核后缀、大小、魔数、签名。"""
    good = lambda _cmd: (0, "Valid\nCN=OPEN DESIGN ALLIANCE, O=OPEN DESIGN ALLIANCE, C=US\n")  # noqa: E731
    other = lambda _cmd: (0, "Valid\nCN=SOMEONE ELSE\n")  # noqa: E731
    msi = tmp_path / "ODAFileConverter_QT6_vc16_amd64dll_27.10.msi"
    msi.write_bytes(MSI)
    assert oda_install.check_file(msi, conf=_conf(), run=good) == (True, "")
    assert oda_install.check_file(msi, conf=_conf(), run=other) == (False, oda_install.SAID_BAD_SIGNATURE)
    exe = tmp_path / "setup.exe"
    exe.write_bytes(MSI)
    assert oda_install.check_file(exe, conf=_conf(), run=good) == (False, oda_install.SAID_NOT_MSI)
    fake = tmp_path / "fake.msi"
    fake.write_bytes(b"<html>" + b"\0" * 4096)
    assert oda_install.check_file(fake, conf=_conf(), run=good) == (False, oda_install.SAID_PICKED_BAD)
    assert oda_install.check_file(tmp_path / "gone.msi", conf=_conf(), run=good) == (False, oda_install.SAID_NO_FILE)
    assert msi.exists() and fake.exists(), "人选的那份核不过也不删"


def test_the_network_gate_is_shut_in_tests(tmp_path) -> None:
    assert oda_install.network_blocked()
    path, why = oda_install.download(tmp_path)
    assert path is None and why == oda_install.network_blocked()


def test_signature_must_be_valid_and_from_oda(tmp_path) -> None:
    good = lambda _cmd: (0, "Valid\nCN=OPEN DESIGN ALLIANCE, O=OPEN DESIGN ALLIANCE, C=US\n")  # noqa: E731
    assert oda_install.verify_signature(tmp_path / "a.msi", run=good) == (True, "")
    unsigned = lambda _cmd: (0, "NotSigned\n\n")  # noqa: E731
    assert oda_install.verify_signature(tmp_path / "a.msi", run=unsigned) == (False, oda_install.SAID_BAD_SIGNATURE)
    other = lambda _cmd: (0, "Valid\nCN=SOMEONE ELSE\n")  # noqa: E731
    assert oda_install.verify_signature(tmp_path / "a.msi", run=other) == (False, oda_install.SAID_BAD_SIGNATURE)

    def boom(_cmd):
        raise OSError("no powershell")

    assert oda_install.verify_signature(tmp_path / "a.msi", run=boom) == (False, oda_install.SAID_CANT_VERIFY)


def test_installer_exit_codes_are_said_in_words() -> None:
    assert oda_install.result_said(0)[0] and oda_install.result_said(3010)[0]
    assert oda_install.result_said(1602) == (False, "ODA 的安装程序被取消了，没有装。")
    assert "1603" in oda_install.result_said(1603)[1]


def test_old_windows_is_not_offered(monkeypatch) -> None:
    if os.name != "nt":
        pytest.skip("只在 Windows 上判版本")

    class _V:
        major = 6

    monkeypatch.setattr(sys, "getwindowsversion", lambda: _V())
    ok, why = oda_install.supported()
    assert not ok and why == oda_install.SAID_OLD_WINDOWS


def test_launch_runs_msiexec_with_our_qt_env_stripped(monkeypatch, tmp_path) -> None:
    got = {}
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    def fake_popen(cmd, **kw):
        got["cmd"], got["env"] = cmd, kw.get("env")
        return object()

    oda_install.launch_installer(tmp_path / "x.msi", popen=fake_popen)
    assert got["cmd"][:2] == ["msiexec.exe", "/i"] and got["cmd"][2].endswith("x.msi")
    assert not any(k.upper().startswith("QT_") for k in got["env"])


# ---------------------------------------------------------------- 设置页

class _Proc:
    def __init__(self, codes):
        self._codes = list(codes)

    def poll(self):
        return self._codes.pop(0) if self._codes else 0


@pytest.fixture
def settings_page(monkeypatch):
    from activity import settings_activity

    if not oda_install.supported()[0]:
        pytest.skip("这台机器不摆那颗键")
    monkeypatch.setattr(settings_activity._OdaFetch, "start", lambda self: (self.run(), self.finished.emit()))
    page = settings_activity.SettingsActivity()
    yield page
    page.deleteLater()


def test_the_settings_key_downloads_verifies_installs_and_picks_it_up(settings_page, monkeypatch, tmp_path) -> None:
    from bll.dwg import channels

    msi = tmp_path / "oda.msi"
    msi.write_bytes(MSI)
    exe = tmp_path / "ODA" / "ODAFileConverter.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    found = {"path": ""}
    monkeypatch.setattr(channels, "find_oda_converter", lambda *a, **k: found["path"])
    monkeypatch.setattr(oda_install, "download", lambda dest, **kw: (msi, ""))
    monkeypatch.setattr(oda_install, "verify_signature", lambda path, **kw: (True, ""))
    launched = []
    settings_page._oda_launcher = lambda path: launched.append(path) or _Proc([None, 0])  # noqa: SLF001
    assert settings_page.install_oda() == "正在从 ODA 官网下载转换器。"
    assert launched == [msi]
    assert settings_page._hint.text() == "签名核对过了，ODA 的安装程序已经打开。"   # noqa: SLF001
    settings_page._poll_oda_installer()                                        # noqa: SLF001 - 还没退出
    assert settings_page._oda_proc is not None                                 # noqa: SLF001
    found["path"] = str(exe)
    settings_page._poll_oda_installer()                                        # noqa: SLF001
    assert settings_page._hint.text() == f"ODA 转换器装好了：{exe}。"           # noqa: SLF001
    assert not msi.exists(), "装完安装包不留"
    from bll.config import load_dwg_config

    assert load_dwg_config()["oda_converter_path"] == str(exe).replace("\\", "/")


def test_a_bad_signature_never_launches_the_installer(settings_page, monkeypatch, tmp_path) -> None:
    from bll.dwg import channels

    msi = tmp_path / "oda.msi"
    msi.write_bytes(MSI)
    monkeypatch.setattr(channels, "find_oda_converter", lambda *a, **k: "")
    monkeypatch.setattr(oda_install, "download", lambda dest, **kw: (msi, ""))
    monkeypatch.setattr(oda_install, "verify_signature", lambda path, **kw: (False, oda_install.SAID_BAD_SIGNATURE))
    settings_page._oda_launcher = lambda path: pytest.fail("签名不对不许起安装程序")  # noqa: SLF001
    settings_page.install_oda()
    assert settings_page._hint.text() == f"ODA 转换器没装上：{oda_install.SAID_BAD_SIGNATURE}"  # noqa: SLF001
    assert not msi.exists()


def test_installing_from_a_picked_file_keeps_that_file(settings_page, monkeypatch, tmp_path) -> None:
    from bll.dwg import channels

    msi = tmp_path / "我下好的.msi"
    msi.write_bytes(MSI)
    exe = tmp_path / "ODA" / "ODAFileConverter.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    found = {"path": ""}
    monkeypatch.setattr(channels, "find_oda_converter", lambda *a, **k: found["path"])
    monkeypatch.setattr(oda_install, "download", lambda *a, **k: pytest.fail("从文件装不下载"))
    monkeypatch.setattr(oda_install, "settings", lambda: _conf())        # 测试里那份假安装包只有 4 KB
    monkeypatch.setattr(oda_install, "verify_signature", lambda path, **kw: (True, ""))
    launched = []
    settings_page._oda_launcher = lambda path: launched.append(path) or _Proc([0])  # noqa: SLF001
    assert settings_page.install_oda_from_file(str(msi)) == "正在核对安装包的签名。"
    assert launched == [msi]
    found["path"] = str(exe)
    settings_page._poll_oda_installer()                                        # noqa: SLF001
    assert settings_page._hint.text() == f"ODA 转换器装好了：{exe}。"           # noqa: SLF001
    assert msi.exists(), "人自己选的那份安装包不删"
    assert settings_page._oda_install_btn.isEnabled() and settings_page._oda_file_btn.isEnabled()  # noqa: SLF001

    # 选错了文件：说原因、不起安装程序
    bad = tmp_path / "别的.msi"
    bad.write_bytes(b"not an msi" + b"\0" * 4096)
    settings_page._oda_launcher = lambda path: pytest.fail("不是 ODA 的安装包不许起安装程序")  # noqa: SLF001
    settings_page.install_oda_from_file(str(bad))
    assert settings_page._hint.text() == f"ODA 转换器没装上：{oda_install.SAID_PICKED_BAD}"  # noqa: SLF001
    assert bad.exists()


def test_already_installed_means_no_download(settings_page, monkeypatch, tmp_path) -> None:
    from bll.dwg import channels

    exe = tmp_path / "ODAFileConverter.exe"
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(channels, "find_oda_converter", lambda *a, **k: str(exe))
    monkeypatch.setattr(oda_install, "download", lambda *a, **k: pytest.fail("装了就不下载"))
    assert settings_page.install_oda() == f"本机已经装了 ODA 转换器：{exe}。"


def test_the_format_page_offers_to_install_when_a_dwg_comes_in(monkeypatch, tmp_path) -> None:
    from activity.format_activity import FormatActivity
    from bll.dwg import service

    if not oda_install.supported()[0]:
        pytest.skip("Windows 10 以前不问")
    monkeypatch.setattr(FormatActivity, "_oda_offered", False)
    monkeypatch.setattr(service, "channel_status", lambda *a, **k: {"ok": False})
    page = FormatActivity()
    try:
        page._exec_dialogs = True                                              # noqa: SLF001
        asked, went = [], []
        monkeypatch.setattr(page, "_ask_oda_install", lambda: asked.append(1) or True)
        page.navigate.connect(lambda key, params: went.append((key, params)))
        dxf = tmp_path / "a.dxf"
        dxf.write_text("0\nSECTION\n", encoding="utf-8")
        assert page._offer_oda_install(str(dxf)) is False, "DXF 不用转换器"   # noqa: SLF001
        dwg = tmp_path / "a.dwg"
        dwg.write_bytes(b"AC1032" + b"\0" * 64)
        assert page._offer_oda_install(str(dwg)) is True                       # noqa: SLF001
        assert went == [("settings", {"focus": "cad", "install_oda": True})]
        assert page._offer_oda_install(str(dwg)) is False, "这一回只问一次"   # noqa: SLF001
        assert asked == [1]
    finally:
        page.deleteLater()
