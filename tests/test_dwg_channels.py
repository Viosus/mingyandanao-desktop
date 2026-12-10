"""DWG 双通道适配器测试：全部用 monkeypatch 打桩，零外部依赖、零联网、不碰真 CAD。

⚠ 覆盖范围声明（2026-08-27）：开发机既没装 ODA File Converter 也没装任何 CAD，
本文件**验证不了真实转换**，只验证我们这边能控制的部分：
  - ODA：命令行参数拼装（临时目录/版本/类型/递归/审核/过滤）、超时、非零退出码、
    产物缺失、产物取回、临时目录清理、配置项生效；
  - COM：pywin32 缺失/ProgID 未注册/vendor 写错时的中文原因、探测不拉起 CAD、
    另存格式代号取值来源、用完释放（自己启的才 Quit）、异常转中文；
  - 选型：get_channel 按配置选、auto_channel 降级顺序、NullChannel 抛中文错。
真机行为（转换器退出码语义、各家 CAD 的 acSaveAsType 实际取值、中文路径下的表现）
必须装机后现场验证，清单见 docs/CAD通道装机指引.md。
"""

from __future__ import annotations

import subprocess
import os
import stat
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.dwg import channels                                   # noqa: E402
from bll.dwg.channels import (                                 # noqa: E402
    ComChannel,
    DwgChannelError,
    NullChannel,
    OdaChannel,
    auto_channel,
    get_channel,
)

#: 真的那个（下面的自动夹具把它换成空名单）
_REAL_SEARCH_ROOTS = channels._search_roots


@pytest.fixture(autouse=True)
def _no_auto_find(monkeypatch):
    """2026-09-08 起通道会自动找转换器；开发机（出差包）旁边就有一份，会把「没配路径」的用例
    全变成可用。这里统一关掉，自动查找在下面单独测。"""
    monkeypatch.setattr(channels, "_search_roots", lambda: [])


# ---------- 自动查找转换器（2026-09-08「通道没有打通」） ----------

def _fake_oda(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    exe = root / "ODAFileConverter.exe"
    exe.write_bytes(b"MZ fake")
    return exe


def test_find_oda_converter_prefers_newest_version_dir(tmp_path, monkeypatch):
    oda = tmp_path / "ODA"
    _fake_oda(oda / "ODAFileConverter 25.12.0")
    newest = _fake_oda(oda / "ODAFileConverter 27.1.0")
    monkeypatch.setattr(channels, "_search_roots", lambda: [oda])
    assert channels.find_oda_converter() == str(newest)


def test_find_oda_converter_direct_dir_and_nothing(tmp_path, monkeypatch):
    exe = _fake_oda(tmp_path / "tools" / "ODAFileConverter")
    monkeypatch.setattr(channels, "_search_roots", lambda: [tmp_path / "tools"])
    assert channels.find_oda_converter() == str(exe)
    monkeypatch.setattr(channels, "_search_roots", lambda: [tmp_path / "nothing"])
    assert channels.find_oda_converter() == ""


def test_oda_channel_uses_auto_found_converter_when_config_blank(tmp_path, monkeypatch):
    exe = _fake_oda(tmp_path / "ODA" / "ODAFileConverter 27.1.0")
    monkeypatch.setattr(channels, "_search_roots", lambda: [tmp_path / "ODA"])
    ch = OdaChannel({"oda_converter_path": "TODO(plant)"})
    assert ch.available() == (True, "")
    assert ch.resolve_exe() == (str(exe), "自动找到")
    # 配置填了且文件在 → 配置优先
    ch2 = OdaChannel({"oda_converter_path": str(_fake_oda(tmp_path / "mine"))})
    assert ch2.resolve_exe()[1] == "配置"
    # 关掉自动查找就回到「没填路径」
    ch3 = OdaChannel({"oda_converter_path": "TODO(plant)", "oda_auto_find": False})
    ok, why = ch3.available()
    assert ok is False and "oda_converter_path" in why
    assert_human_chinese(why)


# ---------- 公共断言：给用户看的话必须是中文人话（铁律 5、6） ----------

_TECH_TOKENS = ("Traceback", "Exception", "Error:", "errno", "0x", "subprocess", "COM_ERROR")


def _has_chinese(text: str) -> bool:
    return any("一" <= ch <= "鿿" for ch in text)


def _has_emoji(text: str) -> bool:
    return any(ord(ch) >= 0x1F000 or 0x2190 <= ord(ch) <= 0x2BFF for ch in text)


def assert_human_chinese(text: str) -> None:
    assert text, "不可用/失败时必须给出原因，不能是空串"
    assert _has_chinese(text), f"提示必须是中文人话：{text!r}"
    assert not _has_emoji(text), f"UI 文案禁 emoji/图形符号：{text!r}"
    for token in _TECH_TOKENS:
        assert token not in text, f"技术细节不该给用户看（{token}）：{text!r}"


# ---------- ODA 打桩 ----------

def _oda_cfg(exe: Path, **extra) -> dict:
    cfg = {
        "channel": "oda",
        "oda_converter_path": str(exe),
        "dxf_version": "ACAD2018",
        "com": {"vendor": "autocad", "visible": False},
    }
    cfg.update(extra)
    return cfg


def _fake_exe(tmp_path: Path) -> Path:
    exe = tmp_path / "ODAFileConverter.exe"
    exe.write_text("not a real exe", encoding="utf-8")
    return exe


class FakeRun:
    """替身 subprocess.run：记录 argv/kwargs，并按需在输出目录造出产物。"""

    def __init__(self, *, returncode=0, product=True, raise_exc=None, stderr=b""):
        self.returncode = returncode
        self.product = product
        self.raise_exc = raise_exc
        self.stderr = stderr
        self.argv: list[str] = []
        self.kwargs: dict = {}
        self.in_files: list[str] = []

    def __call__(self, argv, **kwargs):
        self.argv = list(argv)
        self.kwargs = dict(kwargs)
        in_dir, out_dir, out_type = Path(argv[1]), Path(argv[2]), argv[4]
        self.in_files = sorted(p.name for p in in_dir.iterdir())
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.product and self.in_files:
            stem = Path(self.in_files[0]).stem
            (out_dir / f"{stem}.{out_type.lower()}").write_text(
                f"FAKE-{out_type}", encoding="utf-8"
            )
        return types.SimpleNamespace(returncode=self.returncode, stdout=b"", stderr=self.stderr)


def _patch_run(monkeypatch, fake: FakeRun) -> FakeRun:
    monkeypatch.setattr(channels.subprocess, "run", fake)
    return fake


def _src_dwg(tmp_path: Path, name: str = "BLJG-001.dwg") -> Path:
    src = tmp_path / name
    src.write_text("fake dwg bytes", encoding="utf-8")
    return src


# ---------- ODA：可用性 ----------

def test_oda_available_when_path_is_placeholder(tmp_path):
    ok, why = OdaChannel({"oda_converter_path": "TODO(plant)"}).available()
    assert ok is False
    assert_human_chinese(why)
    assert "oda_converter_path" in why


def test_oda_available_when_path_empty():
    ok, why = OdaChannel({}).available()
    assert ok is False
    assert_human_chinese(why)


def test_oda_available_when_exe_not_found(tmp_path):
    missing = tmp_path / "nowhere" / "ODAFileConverter.exe"
    ok, why = OdaChannel(_oda_cfg(missing)).available()
    assert ok is False
    assert_human_chinese(why)
    assert str(missing) in why          # 把实际路径回显给用户，方便核对


def test_oda_available_ok(tmp_path):
    ok, why = OdaChannel(_oda_cfg(_fake_exe(tmp_path))).available()
    assert (ok, why) == (True, "")


def test_oda_available_never_raises_on_broken_config():
    class Boom(dict):
        def get(self, *a, **k):
            raise RuntimeError("配置炸了")

    ok, why = OdaChannel(Boom()).available()
    assert ok is False
    assert_human_chinese(why)


# ---------- ODA：命令行拼装 ----------

def test_oda_dwg_to_dxf_command_and_product(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    out = tmp_path / "产出" / "BLJG-001.dxf"
    fake = _patch_run(monkeypatch, FakeRun())

    result = OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(src), str(out))

    assert result == str(out)
    assert out.read_text(encoding="utf-8") == "FAKE-DXF"
    # 官方参数序：exe 输入目录 输出目录 版本 类型 递归 审核 过滤
    assert fake.argv[0] == str(exe)
    assert fake.argv[3] == "ACAD2018"
    assert fake.argv[4] == "DXF"
    assert fake.argv[5] == "0"          # 递归恒 0：临时目录是我们自己建的
    assert fake.argv[6] == "0"          # 审核默认关
    assert fake.argv[7] == "*.DWG"      # 过滤跟源文件后缀走
    assert len(fake.argv) == 8
    # 按目录批量转 → 源文件必须被拷进临时输入目录
    assert fake.in_files == ["BLJG-001.dwg"]
    assert Path(fake.argv[1]) != src.parent
    assert Path(fake.argv[1]).name == "in" and Path(fake.argv[2]).name == "out"


def test_oda_dxf_to_dwg_command(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = tmp_path / "编号图.dxf"
    src.write_text("fake dxf", encoding="utf-8")
    out = tmp_path / "编号图.dwg"
    fake = _patch_run(monkeypatch, FakeRun())

    result = OdaChannel(_oda_cfg(exe)).dxf_to_dwg(str(src), str(out))

    assert result == str(out)
    assert out.is_file()
    assert fake.argv[4] == "DWG"
    assert fake.argv[7] == "*.DXF"


def test_oda_temp_dir_is_cleaned_up(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    fake = _patch_run(monkeypatch, FakeRun())

    OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(src), str(tmp_path / "o.dxf"))

    base = Path(fake.argv[1]).parent
    assert not base.exists(), "临时目录必须清理干净"


def test_oda_temp_dir_is_cleaned_up_when_the_source_is_read_only(tmp_path, monkeypatch):
    """源图纸只读时（微信收来、解压出来的常这样）临时目录照样要删干净。

    2026-11-09 开发机上攒了 383 个 erpf_oda_*（2.9 GB），每个都只剩 in\\ 里那份只读的 DWG：
    copy2 把只读位拷了过去，rmtree(ignore_errors=True) 在 Windows 上删不掉又不吭声。"""
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    os.chmod(src, stat.S_IREAD)
    fake = _patch_run(monkeypatch, FakeRun())
    try:
        OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(src), str(tmp_path / "o.dxf"))
        base = Path(fake.argv[1]).parent
        assert not base.exists(), "源文件只读时临时目录也必须清理干净"
        assert not os.access(src, os.W_OK), "源文件本身一个属性都不许动"
    finally:
        os.chmod(src, stat.S_IWRITE | stat.S_IREAD)


def test_oda_temp_root_from_config(tmp_path, monkeypatch):
    """中文用户名踩坑的逃生口：临时目录可指到纯英文路径。"""
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    temp_root = tmp_path / "ascii_temp"
    fake = _patch_run(monkeypatch, FakeRun())

    cfg = _oda_cfg(exe, oda_temp_root=str(temp_root))
    OdaChannel(cfg).dwg_to_dxf(str(src), str(tmp_path / "o.dxf"))

    # 不用 Path.is_relative_to：那是 Python 3.9+，Win7 版跑在 3.8 上
    assert os.path.commonpath([str(Path(fake.argv[1])), str(temp_root)]) == str(temp_root)


def test_oda_timeout_and_audit_from_config(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    fake = _patch_run(monkeypatch, FakeRun())

    cfg = _oda_cfg(exe, oda_timeout_s=7, oda_audit=True)
    OdaChannel(cfg).dwg_to_dxf(str(src), str(tmp_path / "o.dxf"))

    assert fake.kwargs["timeout"] == 7.0
    assert fake.argv[6] == "1"


def test_oda_default_timeout_when_not_configured(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    fake = _patch_run(monkeypatch, FakeRun())

    OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(src), str(tmp_path / "o.dxf"))

    assert fake.kwargs["timeout"] == channels._DEFAULTS["oda_timeout_s"]


def test_oda_version_from_config(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    fake = _patch_run(monkeypatch, FakeRun())

    OdaChannel(_oda_cfg(exe, dxf_version="acad2013")).dwg_to_dxf(
        str(src), str(tmp_path / "o.dxf")
    )

    assert fake.argv[3] == "ACAD2013"


def test_oda_rejects_unknown_version(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    fake = _patch_run(monkeypatch, FakeRun())

    with pytest.raises(DwgChannelError) as e:
        OdaChannel(_oda_cfg(exe, dxf_version="ACAD2077")).dwg_to_dxf(
            str(src), str(tmp_path / "o.dxf")
        )

    assert_human_chinese(str(e.value))
    assert "ACAD2018" in str(e.value)    # 把可选项列给用户
    assert fake.argv == [], "版本不合法就不该真去跑转换器"


# ---------- ODA：错误分支 ----------

def test_oda_missing_source_file(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    fake = _patch_run(monkeypatch, FakeRun())

    with pytest.raises(DwgChannelError) as e:
        OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(tmp_path / "没有这个.dwg"), str(tmp_path / "o.dxf"))

    assert_human_chinese(str(e.value))
    assert fake.argv == []


def test_oda_unavailable_raises_same_chinese_reason(tmp_path):
    missing = tmp_path / "ODAFileConverter.exe"
    channel = OdaChannel(_oda_cfg(missing))
    _, why = channel.available()

    with pytest.raises(DwgChannelError) as e:
        channel.dwg_to_dxf(str(_src_dwg(tmp_path)), str(tmp_path / "o.dxf"))

    assert str(e.value) == why
    assert_human_chinese(str(e.value))


def test_oda_timeout_gives_chinese_hint(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    boom = subprocess.TimeoutExpired(cmd=[str(exe)], timeout=120)
    fake = _patch_run(monkeypatch, FakeRun(raise_exc=boom))

    with pytest.raises(DwgChannelError) as e:
        OdaChannel(_oda_cfg(exe, oda_timeout_s=30)).dwg_to_dxf(str(src), str(tmp_path / "o.dxf"))

    msg = str(e.value)
    assert_human_chinese(msg)
    assert "30" in msg and "超过" in msg
    assert "TimeoutExpired" not in msg
    assert not Path(fake.argv[1]).parent.exists(), "超时也要清临时目录"


def test_oda_launch_failure_gives_chinese_hint(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    _patch_run(monkeypatch, FakeRun(raise_exc=OSError(2, "No such file")))

    with pytest.raises(DwgChannelError) as e:
        OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(src), str(tmp_path / "o.dxf"))

    assert_human_chinese(str(e.value))
    assert "No such file" not in str(e.value)


def test_oda_nonzero_returncode_gives_chinese_hint(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    fake = _patch_run(monkeypatch, FakeRun(returncode=3, product=False,
                                           stderr="ODAFileConverter: fatal".encode()))

    with pytest.raises(DwgChannelError) as e:
        OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(src), str(tmp_path / "o.dxf"))

    msg = str(e.value)
    assert_human_chinese(msg)
    assert "3" in msg
    assert "fatal" not in msg, "stderr 只进日志"
    assert not Path(fake.argv[1]).parent.exists()


def test_oda_no_product_gives_chinese_hint(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    out = tmp_path / "o.dxf"
    _patch_run(monkeypatch, FakeRun(product=False))

    with pytest.raises(DwgChannelError) as e:
        OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(src), str(out))

    assert_human_chinese(str(e.value))
    assert "BLJG-001.dwg" in str(e.value)
    assert not out.exists(), "没转出来就不能留半个产物"


def test_oda_overwrites_existing_target(tmp_path, monkeypatch):
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)
    out = tmp_path / "o.dxf"
    out.write_text("旧的产物", encoding="utf-8")
    _patch_run(monkeypatch, FakeRun())

    OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(src), str(out))

    assert out.read_text(encoding="utf-8") == "FAKE-DXF"


def test_oda_picks_product_by_extension_when_renamed(tmp_path, monkeypatch):
    """转换器万一改了产物文件名，只要后缀对也认（真机命名规则待现场确认）。"""
    exe = _fake_exe(tmp_path)
    src = _src_dwg(tmp_path)

    class Renaming(FakeRun):
        def __call__(self, argv, **kwargs):
            result = super().__call__(argv, **kwargs)
            produced = next(Path(argv[2]).glob("*.dxf"))
            produced.rename(produced.with_name("别的名字.dxf"))
            return result

    _patch_run(monkeypatch, Renaming())
    out = tmp_path / "o.dxf"
    assert OdaChannel(_oda_cfg(exe)).dwg_to_dxf(str(src), str(out)) == str(out)
    assert out.is_file()


# ---------- COM 打桩 ----------

class FakeDoc:
    def __init__(self, log, *, save_error=None, write_product=True):
        self.log = log
        self.save_error = save_error
        self.write_product = write_product

    def SaveAs(self, path, fmt=None, *rest):
        self.log.append(("SaveAs", str(path), fmt))
        if self.save_error is not None:
            raise self.save_error
        if self.write_product:
            Path(path).write_text("fake product", encoding="utf-8")

    def Close(self, save_changes=True):
        self.log.append(("Close", save_changes))


class FakeDocuments:
    def __init__(self, log, *, open_error=None, doc_kwargs=None):
        self.log = log
        self.open_error = open_error
        self.doc_kwargs = doc_kwargs or {}

    def Open(self, path, *rest):
        self.log.append(("Open", str(path)))
        if self.open_error is not None:
            raise self.open_error
        return FakeDoc(self.log, **self.doc_kwargs)


class FakeApp:
    def __init__(self, log, **docs_kwargs):
        self.log = log
        self.Documents = FakeDocuments(log, **docs_kwargs)
        self.Visible = None

    def Quit(self):
        self.log.append(("Quit",))


class FakeCom:
    """假的 pywin32：registered=注册表里有的 ProgID，active=已经开着的 CAD。"""

    def __init__(self, *, registered=(), active=None, dispatch=None):
        self.registered = set(registered)
        self.active = dict(active or {})
        self.dispatch = dict(dispatch or {})
        self.progid_lookups: list[str] = []
        self.active_calls: list[str] = []
        self.dispatch_calls: list[str] = []
        self.coinit = 0
        self.councoinit = 0
        self.log: list[tuple] = []


def install_fake_com(monkeypatch, com: FakeCom) -> FakeCom:
    pythoncom = types.ModuleType("pythoncom")

    def clsid_from_progid(progid):
        com.progid_lookups.append(progid)
        if progid in com.registered:
            return "{FAKE-CLSID}"
        raise OSError("ProgID 未注册")       # 真机是 pythoncom.com_error

    def co_initialize():
        com.coinit += 1

    def co_uninitialize():
        com.councoinit += 1

    pythoncom.CLSIDFromProgID = clsid_from_progid
    pythoncom.CoInitialize = co_initialize
    pythoncom.CoUninitialize = co_uninitialize

    def get_active_object(progid):
        com.active_calls.append(progid)
        if progid in com.active:
            return com.active[progid]
        raise OSError("没有正在运行的实例")

    def dispatch(progid):
        com.dispatch_calls.append(progid)
        if progid in com.dispatch:
            return com.dispatch[progid]
        raise OSError("启动失败")

    client = types.ModuleType("win32com.client")
    client.GetActiveObject = get_active_object
    client.Dispatch = dispatch
    win32com = types.ModuleType("win32com")
    win32com.client = client

    monkeypatch.setitem(sys.modules, "pythoncom", pythoncom)
    monkeypatch.setitem(sys.modules, "win32com", win32com)
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    return com


def uninstall_pywin32(monkeypatch) -> None:
    """让 `import pythoncom` 抛 ImportError（本开发机的真实状态）。"""
    monkeypatch.setitem(sys.modules, "pythoncom", None)
    monkeypatch.setitem(sys.modules, "win32com", None)
    monkeypatch.setitem(sys.modules, "win32com.client", None)


def _com_cfg(vendor="autocad", **com_extra) -> dict:
    com = {"vendor": vendor, "visible": False}
    com.update(com_extra)
    return {"channel": "com", "dxf_version": "ACAD2018", "com": com}


# ---------- COM：可用性 ----------

def test_com_module_imports_without_pywin32():
    """铁律：pywin32 没装也不能让模块顶层 import 崩掉。"""
    assert channels.ComChannel is ComChannel


def test_com_available_without_pywin32(monkeypatch):
    uninstall_pywin32(monkeypatch)
    ok, why = ComChannel(_com_cfg()).available()
    assert ok is False
    assert_human_chinese(why)
    # 2026-09-28 铁律 12：只说缺什么（pywin32），不接「pip install pywin32」那句下一步
    assert "pywin32" in why and "pip install" not in why


def test_com_available_when_progid_not_registered(monkeypatch):
    com = install_fake_com(monkeypatch, FakeCom(registered=()))
    ok, why = ComChannel(_com_cfg("zwcad")).available()
    assert ok is False
    assert_human_chinese(why)
    assert "中望" in why
    assert com.progid_lookups == ["ZWCAD.Application"]


def test_com_available_when_registered(monkeypatch):
    com = install_fake_com(monkeypatch, FakeCom(registered={"AutoCAD.Application"}))
    ok, why = ComChannel(_com_cfg()).available()
    assert (ok, why) == (True, "")
    assert com.progid_lookups == ["AutoCAD.Application"]


def test_com_available_does_not_launch_cad(monkeypatch):
    """探测可用性只查注册表，绝不能把 CAD 拉起来。"""
    com = install_fake_com(monkeypatch, FakeCom(registered={"AutoCAD.Application"}))
    ComChannel(_com_cfg()).available()
    assert com.dispatch_calls == [] and com.active_calls == []


def test_com_gcad_tries_both_progids(monkeypatch):
    """浩辰两种 ProgID 都试，前一个不在就试后一个。"""
    com = install_fake_com(monkeypatch, FakeCom(registered={"GCAD.Application"}))
    ok, why = ComChannel(_com_cfg("gcad")).available()
    assert (ok, why) == (True, "")
    assert com.progid_lookups == ["GstarCAD.Application", "GCAD.Application"]


def test_com_unknown_vendor(monkeypatch):
    install_fake_com(monkeypatch, FakeCom(registered={"AutoCAD.Application"}))
    ok, why = ComChannel(_com_cfg("solidworks")).available()
    assert ok is False
    assert_human_chinese(why)
    for expected in ("autocad", "zwcad", "gcad"):
        assert expected in why


def test_com_progid_override_from_config(monkeypatch):
    com = install_fake_com(monkeypatch, FakeCom(registered={"MyCAD.Application"}))
    ok, _ = ComChannel(_com_cfg("autocad", progid="MyCAD.Application")).available()
    assert ok is True
    assert com.progid_lookups == ["MyCAD.Application"]


# ---------- COM：转换 ----------

def test_com_dwg_to_dxf_saves_and_releases(tmp_path, monkeypatch):
    com = FakeCom(registered={"AutoCAD.Application"})
    app = FakeApp(com.log)
    com.dispatch["AutoCAD.Application"] = app
    install_fake_com(monkeypatch, com)

    src = _src_dwg(tmp_path)
    out = tmp_path / "出图" / "BLJG-001.dxf"
    result = ComChannel(_com_cfg()).dwg_to_dxf(str(src), str(out))

    assert result == str(out) and out.is_file()
    kinds = [row[0] for row in com.log]
    assert kinds == ["Open", "SaveAs", "Close", "Quit"]
    assert com.log[0][1] == str(src)
    assert com.log[1][1] == str(out)
    assert com.log[2][1] is False, "SaveAs 之后关文档不能再存一次"
    assert com.coinit == 1 and com.councoinit == 1
    assert app.Visible is False


def test_com_does_not_quit_cad_it_did_not_start(tmp_path, monkeypatch):
    """蹭运营已经开着的 CAD 时绝不 Quit——那会关掉人家没存的图。"""
    com = FakeCom(registered={"AutoCAD.Application"})
    com.active["AutoCAD.Application"] = FakeApp(com.log)
    install_fake_com(monkeypatch, com)

    src = _src_dwg(tmp_path)
    ComChannel(_com_cfg()).dwg_to_dxf(str(src), str(tmp_path / "o.dxf"))

    kinds = [row[0] for row in com.log]
    assert "Quit" not in kinds
    assert kinds == ["Open", "SaveAs", "Close"]
    assert com.dispatch_calls == [], "有现成的实例就不该再拉一个"


def test_com_saveas_type_from_config_wins(tmp_path, monkeypatch):
    """现场核实出来的格式代号写进 config 即生效，不用改代码（铁律 4）。"""
    com = FakeCom(registered={"ZWCAD.Application"})
    com.dispatch["ZWCAD.Application"] = FakeApp(com.log)
    install_fake_com(monkeypatch, com)

    cfg = _com_cfg("zwcad", saveas_type={"dxf": 999, "dwg": 888})
    ComChannel(cfg).dwg_to_dxf(str(_src_dwg(tmp_path)), str(tmp_path / "o.dxf"))

    assert com.log[1] == ("SaveAs", str(tmp_path / "o.dxf"), 999)


def test_com_saveas_type_falls_back_to_builtin_table(tmp_path, monkeypatch):
    """没配就用内置表（标注待现场核实），取值必须来自那张表、不是随手写的。"""
    com = FakeCom(registered={"AutoCAD.Application"})
    com.dispatch["AutoCAD.Application"] = FakeApp(com.log)
    install_fake_com(monkeypatch, com)

    ComChannel(_com_cfg()).dxf_to_dwg(str(_src_dwg(tmp_path, "a.dxf")), str(tmp_path / "o.dwg"))

    assert com.log[1][2] == channels._ACAD_SAVEAS_FALLBACK[("ACAD2018", "dwg")]


def test_com_saveas_type_bad_config_value(tmp_path, monkeypatch):
    com = FakeCom(registered={"AutoCAD.Application"})
    com.dispatch["AutoCAD.Application"] = FakeApp(com.log)
    install_fake_com(monkeypatch, com)

    cfg = _com_cfg("autocad", saveas_type={"dxf": "六十五"})
    with pytest.raises(DwgChannelError) as e:
        ComChannel(cfg).dwg_to_dxf(str(_src_dwg(tmp_path)), str(tmp_path / "o.dxf"))

    assert_human_chinese(str(e.value))
    assert "com.saveas_type.dxf" in str(e.value)
    assert com.log == [], "参数不合法就不该去动 CAD"


def test_com_saveas_type_missing_for_old_version(tmp_path, monkeypatch):
    com = FakeCom(registered={"AutoCAD.Application"})
    com.dispatch["AutoCAD.Application"] = FakeApp(com.log)
    install_fake_com(monkeypatch, com)

    cfg = _com_cfg()
    cfg["dxf_version"] = "ACAD12"        # 内置表没这么老的
    with pytest.raises(DwgChannelError) as e:
        ComChannel(cfg).dwg_to_dxf(str(_src_dwg(tmp_path)), str(tmp_path / "o.dxf"))

    msg = str(e.value)
    assert_human_chinese(msg)
    assert "com.saveas_type" in msg, "要告诉用户到哪填代号，而不是瞎猜一个数值"


def test_com_open_failure_is_chinese_and_releases(tmp_path, monkeypatch):
    com = FakeCom(registered={"AutoCAD.Application"})
    app = FakeApp(com.log, open_error=RuntimeError("com_error (-2147352567, ...)"))
    com.dispatch["AutoCAD.Application"] = app
    install_fake_com(monkeypatch, com)

    with pytest.raises(DwgChannelError) as e:
        ComChannel(_com_cfg()).dwg_to_dxf(str(_src_dwg(tmp_path)), str(tmp_path / "o.dxf"))

    assert_human_chinese(str(e.value))
    assert "com_error" not in str(e.value)
    assert ("Quit",) in com.log, "出错也要把自己启的 CAD 关掉"
    assert com.councoinit == 1


def test_com_busy_error_tells_user_to_check_cad_dialog(tmp_path, monkeypatch):
    com = FakeCom(registered={"AutoCAD.Application"})
    com.dispatch["AutoCAD.Application"] = FakeApp(
        com.log, open_error=RuntimeError("Call was rejected by callee.")
    )
    install_fake_com(monkeypatch, com)

    with pytest.raises(DwgChannelError) as e:
        ComChannel(_com_cfg()).dwg_to_dxf(str(_src_dwg(tmp_path)), str(tmp_path / "o.dxf"))

    assert "正忙" in str(e.value)
    assert_human_chinese(str(e.value))


def test_com_cannot_start_cad(tmp_path, monkeypatch):
    """注册表里有、实际拉不起来（常见于装了但坏了）。"""
    install_fake_com(monkeypatch, FakeCom(registered={"AutoCAD.Application"}))

    with pytest.raises(DwgChannelError) as e:
        ComChannel(_com_cfg()).dwg_to_dxf(str(_src_dwg(tmp_path)), str(tmp_path / "o.dxf"))

    assert_human_chinese(str(e.value))
    assert "AutoCAD" in str(e.value)


def test_com_reports_when_product_missing(tmp_path, monkeypatch):
    """CAD 说存了但文件没出现——多半是格式代号不对，要说清楚，不能假装成功。"""
    com = FakeCom(registered={"AutoCAD.Application"})
    com.dispatch["AutoCAD.Application"] = FakeApp(com.log, doc_kwargs={"write_product": False})
    install_fake_com(monkeypatch, com)

    with pytest.raises(DwgChannelError) as e:
        ComChannel(_com_cfg()).dwg_to_dxf(str(_src_dwg(tmp_path)), str(tmp_path / "o.dxf"))

    msg = str(e.value)
    assert_human_chinese(msg)
    assert "com.saveas_type" in msg
    assert ("Quit",) in com.log


def test_com_unavailable_raises_same_chinese_reason(tmp_path, monkeypatch):
    uninstall_pywin32(monkeypatch)
    channel = ComChannel(_com_cfg())
    _, why = channel.available()

    with pytest.raises(DwgChannelError) as e:
        channel.dwg_to_dxf(str(_src_dwg(tmp_path)), str(tmp_path / "o.dxf"))

    assert str(e.value) == why


def test_com_missing_source_file(tmp_path, monkeypatch):
    com = FakeCom(registered={"AutoCAD.Application"})
    com.dispatch["AutoCAD.Application"] = FakeApp(com.log)
    install_fake_com(monkeypatch, com)

    with pytest.raises(DwgChannelError) as e:
        ComChannel(_com_cfg()).dwg_to_dxf(str(tmp_path / "没有.dwg"), str(tmp_path / "o.dxf"))

    assert_human_chinese(str(e.value))
    assert com.log == []


# ---------- 选型与兜底 ----------

def test_get_channel_picks_oda(tmp_path):
    channel = get_channel(_oda_cfg(_fake_exe(tmp_path)))
    assert isinstance(channel, OdaChannel)
    assert channel.name == "oda"


def test_get_channel_picks_com(monkeypatch):
    install_fake_com(monkeypatch, FakeCom(registered={"AutoCAD.Application"}))
    channel = get_channel(_com_cfg())
    assert isinstance(channel, ComChannel)
    assert channel.name == "com"


def test_get_channel_unknown_value_returns_null(tmp_path):
    channel = get_channel({"channel": "微软画图"})
    assert isinstance(channel, NullChannel)
    ok, why = channel.available()
    assert ok is False
    assert_human_chinese(why)
    assert "oda" in why and "com" in why


def test_get_channel_auto_delegates(tmp_path, monkeypatch):
    uninstall_pywin32(monkeypatch)
    cfg = _oda_cfg(_fake_exe(tmp_path))
    cfg["channel"] = "auto"
    assert isinstance(get_channel(cfg), OdaChannel)


def test_auto_channel_prefers_oda(tmp_path, monkeypatch):
    install_fake_com(monkeypatch, FakeCom(registered={"AutoCAD.Application"}))
    cfg = _oda_cfg(_fake_exe(tmp_path))
    assert isinstance(auto_channel(cfg), OdaChannel)


def test_auto_channel_falls_back_to_com(tmp_path, monkeypatch):
    install_fake_com(monkeypatch, FakeCom(registered={"AutoCAD.Application"}))
    cfg = _oda_cfg(tmp_path / "不存在.exe")      # ODA 不可用
    assert isinstance(auto_channel(cfg), ComChannel)


def test_auto_channel_null_when_nothing_available(tmp_path, monkeypatch):
    uninstall_pywin32(monkeypatch)
    cfg = _oda_cfg(tmp_path / "不存在.exe")
    channel = auto_channel(cfg)

    assert isinstance(channel, NullChannel)
    ok, why = channel.available()
    assert ok is False
    assert_human_chinese(why)
    assert "pywin32" in why, "两条通道各自的原因都要说明白"
    assert "不存在.exe" in why


def test_null_channel_raises_chinese_on_both_directions(tmp_path):
    channel = NullChannel()
    assert channel.name == "none"
    for call in (channel.dwg_to_dxf, channel.dxf_to_dwg):
        with pytest.raises(DwgChannelError) as e:
            call(str(tmp_path / "a"), str(tmp_path / "b"))
        assert_human_chinese(str(e.value))
        assert "CAD 通道" in str(e.value) and "设置页" not in str(e.value)


def test_all_channels_share_the_interface():
    for cls in (OdaChannel, ComChannel, NullChannel):
        for method in ("available", "dwg_to_dxf", "dxf_to_dwg", "require"):
            assert callable(getattr(cls, method)), f"{cls.__name__} 少了 {method}"


def test_program_files_wins_over_the_data_disk_tools_dir(tmp_path, monkeypatch):
    """数据盘根谁都写得进，同名 exe 放在那里不许排在 Program Files 前面（2026-11-09 安全评估 B10）。"""
    import bll.config as config

    pf = tmp_path / "pf"
    real = pf / "ODA" / "ODAFileConverter 27.1.0" / channels._ODA_EXE
    planted = tmp_path / "data" / "tools" / channels._ODA_EXE
    for exe in (real, planted):
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"x")
    monkeypatch.setenv("ProgramFiles", str(pf))
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "data" / "config")
    monkeypatch.setattr(channels, "_search_roots", _REAL_SEARCH_ROOTS)
    roots = channels._search_roots()
    assert roots[0] == pf / "ODA" and roots[-1] == tmp_path / "data" / "tools"
    assert channels.find_oda_converter() == str(real)


def test_a_converter_outside_program_files_must_carry_the_oda_signature(tmp_path, monkeypatch):
    """数据盘的 dwg.yaml 谁都写得进：配置里指向别处的 exe，没验过 ODA 的签名不跑（2026-11-09 安全评估复核）。"""
    if os.name != "nt":
        pytest.skip("只管 Windows")
    from bll.dwg import oda_install

    pf = tmp_path / "pf"
    pf.mkdir()
    planted = tmp_path / "data" / "tools" / channels._ODA_EXE
    planted.parent.mkdir(parents=True)
    planted.write_bytes(b"x")
    monkeypatch.setenv("ProgramFiles", str(pf))
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.setattr(channels, "SIGNATURE_CHECK", True)
    monkeypatch.setattr(channels, "_SIGNATURE_SEEN", {})
    asked = []

    def unsigned(path, **_kw):
        asked.append(str(path))
        return False, oda_install.SAID_BAD_SIGNATURE
    monkeypatch.setattr(oda_install, "verify_signature", unsigned)
    ch = OdaChannel({"oda_converter_path": str(planted), "oda_auto_find": False})
    assert ch.resolve_exe(ch._conf()) == ("", "")
    ok, why = ch.available()
    assert not ok and "数字签名" in why and str(planted) in why
    assert len(asked) == 1                         # 同一份只验一次

    # 签名对得上（真 ODA 拷了一份放在别处）就照用
    monkeypatch.setattr(channels, "_SIGNATURE_SEEN", {})
    monkeypatch.setattr(oda_install, "verify_signature", lambda path, **_kw: (True, ""))
    assert ch.resolve_exe(ch._conf()) == (str(planted), "配置")


def test_a_converter_under_program_files_needs_no_signature_check(tmp_path, monkeypatch):
    if os.name != "nt":
        pytest.skip("只管 Windows")
    from bll.dwg import oda_install

    pf = tmp_path / "pf"
    exe = pf / "ODA" / "ODAFileConverter 27.1.0" / channels._ODA_EXE
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x")
    monkeypatch.setenv("ProgramFiles", str(pf))
    monkeypatch.setattr(channels, "SIGNATURE_CHECK", True)
    monkeypatch.setattr(oda_install, "verify_signature",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该去验签名")))
    assert channels.exe_trusted(str(exe))
