"""CAD 通道「打通」闭环（2026-09-08 用户「CAD 的链接通道没有打通」）。

查明的根因：装好的程序没有任何地方能填转换器路径（安装包只带占位模板、数据盘没有 dwg.yaml），
装了转换器也不认。锁定三件事：
- 设置页有「CAD 通道」组：看状态、选路径 / 自动查找（写进数据盘 dwg.yaml）、测试转换；
- 选错文件、路径不存在如实拒绝；写进去之后状态当场变可用；
- probe_channel 真跑一次往返转换才算通（这里用假通道验证判定逻辑，不碰真转换器）。
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _isolate_dwg_config(monkeypatch):
    """dwg.yaml 只认沙箱里的那份（仓库的真配置指向出差包转换器，会把用例变成「可用」）。"""
    import bll.config as cfg_mod
    from bll.dwg import channels, service

    sandbox = cfg_mod.user_config_dir()          # conftest 已指到临时目录

    def load():
        p = Path(sandbox) / "dwg.yaml"
        if not p.is_file():
            return {}
        with open(p, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    monkeypatch.setattr(cfg_mod, "load_dwg_config", load)
    monkeypatch.setattr(channels, "load_dwg_config", load)
    monkeypatch.setattr(channels, "_search_roots", lambda: [])
    return Path(sandbox), service


def _fake_oda(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    exe = root / "ODAFileConverter.exe"
    exe.write_bytes(b"MZ fake")
    return exe


class _FakeChannel:
    """假通道：转换 = 拷贝（往返之后就是原图），用来验证 probe 的判定逻辑。"""

    name = "oda"
    label = "ODA 转换器通道"

    def __init__(self, ok=True, why=""):
        self._ok, self._why = ok, why

    def available(self):
        return self._ok, self._why

    def dxf_to_dwg(self, src, out):
        shutil.copy2(src, out)
        return out

    def dwg_to_dxf(self, src, out):
        shutil.copy2(src, out)
        return out


# ---------------------------------------------------------------- 设置页

def test_cad_section_reports_missing_then_saves_picked_path(monkeypatch, tmp_path) -> None:
    sandbox, _service = _isolate_dwg_config(monkeypatch)
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page.show_section("cad")
    page.refresh()
    assert "不可用" in page._cad_state.text() and "ODA File Converter" in page._cad_state.text()  # noqa: SLF001
    assert page._oda_path.text() == ""  # noqa: SLF001

    # 选错文件 / 不存在的路径：如实拒绝，不写配置
    said = page._save_oda_path(str(tmp_path / "没有的.exe"))  # noqa: SLF001
    assert "不存在" in said and not (sandbox / "dwg.yaml").exists()
    other = tmp_path / "notepad.exe"
    other.write_bytes(b"MZ")
    said = page._save_oda_path(str(other))  # noqa: SLF001
    assert "不是 ODA" in said and not (sandbox / "dwg.yaml").exists()

    exe = _fake_oda(tmp_path / "ODA" / "ODAFileConverter 27.1.0")
    said = page._save_oda_path(str(exe))  # noqa: SLF001
    assert "已记下转换器" in said
    saved = yaml.safe_load((sandbox / "dwg.yaml").read_text(encoding="utf-8"))
    assert saved["channel"] == "oda" and Path(saved["oda_converter_path"]) == exe
    assert "可用" in page._cad_state.text() and "按配置" in page._cad_state.text()  # noqa: SLF001
    assert Path(page._oda_path.text()) == exe  # noqa: SLF001


def test_cad_section_auto_find_writes_config(monkeypatch, tmp_path) -> None:
    sandbox, _service = _isolate_dwg_config(monkeypatch)
    from activity.settings_activity import SettingsActivity
    from bll.dwg import channels

    page = SettingsActivity()
    said = page._auto_find_oda()  # noqa: SLF001
    assert "没找到" in said and not (sandbox / "dwg.yaml").exists()

    exe = _fake_oda(tmp_path / "tools" / "ODAFileConverter")
    monkeypatch.setattr(channels, "_search_roots", lambda: [tmp_path / "tools"])
    said = page._auto_find_oda()  # noqa: SLF001
    assert "已记下转换器" in said
    saved = yaml.safe_load((sandbox / "dwg.yaml").read_text(encoding="utf-8"))
    assert Path(saved["oda_converter_path"]) == exe


def test_about_page_shows_channel_state(monkeypatch, tmp_path) -> None:
    _isolate_dwg_config(monkeypatch)
    from activity.about_activity import AboutActivity

    rows = dict(AboutActivity._cad_rows())  # noqa: SLF001
    # 只说现状与原因；原先关于页自己接在后面的「（到设置页「CAD 通道」处理）」是下一步，
    # 2026-09-28 铁律 12 删了（原因那一截是通道自己给的原文，照写）
    assert rows["ODA 转换器"].startswith("未就绪")
    assert not rows["ODA 转换器"].endswith("（到设置页「CAD 通道」处理）")


# ---------------------------------------------------------------- 真转一次才算通

def test_probe_round_trip_with_fake_channel(monkeypatch) -> None:
    _sandbox, service = _isolate_dwg_config(monkeypatch)
    monkeypatch.setattr(service, "get_channel", lambda cfg=None: _FakeChannel())
    ok, said = service.probe_channel()
    assert ok and "通道已打通" in said and "秒" in said

    monkeypatch.setattr(service, "get_channel",
                        lambda cfg=None: _FakeChannel(False, "还没有找到 ODA File Converter"))
    ok, said = service.probe_channel()
    assert not ok and "还没有找到" in said


def test_settings_test_button_runs_probe_in_background(monkeypatch) -> None:
    _sandbox, service = _isolate_dwg_config(monkeypatch)
    monkeypatch.setattr(service, "get_channel", lambda cfg=None: _FakeChannel())
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page._test_cad_channel()  # noqa: SLF001
    if page._cad_worker is not None:               # noqa: SLF001 - 等测试跑完并把结果送进界面
        page._cad_worker.wait(300000)              # noqa: SLF001
    for _ in range(3):
        QApplication.processEvents()
    assert "通道已打通" in page._hint.text()  # noqa: SLF001
    assert page._cad_test_btn.isEnabled()      # noqa: SLF001
