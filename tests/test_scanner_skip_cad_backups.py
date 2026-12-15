# -*- coding: utf-8 -*-
"""扫文件夹跳过 CAD 自己写的自动备份与锁文件（2026-11-09 武清 critic-3）。

AutoCAD 每存一次图在同一个文件夹里留一份 `.bak`（里面也是 DWG，按内容判档就是一张图纸）、自动保存的 `.sv$`、
打开时的锁文件 `.dwl` / `.dwl2`。武清那个文件夹里就有 4 份 `.bak`：把放图纸的文件夹整个放进核对框 1，`.bak` 当一张图纸读，
同一批玻璃在框 1 里算两遍，报了 61 处假的「数量对不上」；整理页出玻璃尺寸表多出一张旧版的工作表、还排在前面。

钉住的：
- 桌面版拖文件夹（`scan_folder`）、网页版交上来的文件夹（`scan_uploaded`）都跳过这四种，不分大小写（网页版服务器在 Linux 上）；
- **升级上来的机器**装机那天铺的 sources.yaml 只有老的五条，程序照样跳过新加的四条（配置读出来的那一份并上兜底那一份）；
- 模板与程序里那份兜底逐项相同；核对框摊平文件夹（`from_files.expand_paths`）收不进 `.bak`；
- 单独拖进来的一份 `.bak`（人明着挑的）照收——跳过的只是「整个文件夹放进来」时扫出来的那几份。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.sources import scanner  # noqa: E402
from bll.sources.scanner import scan_folder, scan_uploaded, skip_patterns  # noqa: E402
from tests.every_row import every_row

#: 一份 DWG 的开头（按内容判档就是一张图纸，`.bak` 里装的就是这个）
_DWG_HEAD = b"AC1032" + b"\x00" * 64
#: 改动之前随包模板里的那五条（升级上来的机器上 sources.yaml 就是这样，装机那天铺的、之后不覆盖）
_OLD_PATTERNS = ["~$*", ".~lock.*", "*.tmp", "Thumbs.db", ".DS_Store"]
_CAD_JUNK = ("加工图.bak", "加工图.sv$", "加工图.dwl", "加工图.dwl2", "旧版.BAK")


def _folder(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "加工图.dwg").write_bytes(_DWG_HEAD)
    for name in _CAD_JUNK:
        (root / name).write_bytes(_DWG_HEAD if name.lower().endswith((".bak", ".sv$")) else b"lock\r\n")
    (root / "~$尺寸表.xlsx").write_bytes(b"lock")
    return root


def test_scanning_a_drawing_folder_skips_the_cad_backups_and_locks(tmp_path) -> None:
    found = {Path(i.path).name for i in scan_folder(_folder(tmp_path / "图纸")).items}
    assert found == {"加工图.dwg"}, found


def test_an_upgraded_machine_with_the_old_sources_yaml_still_skips_them(tmp_path, monkeypatch) -> None:
    """升级上来的机器：config/sources.yaml 是装机那天铺的、只有老的五条（bll/config 命中第一份就整份返回、不与模板合并）。"""
    monkeypatch.setattr(scanner, "_cfg", lambda: {"scan": {"max_depth": 6, "max_files": 5000,
                                                           "skip_dirs": [".git"], "skip_patterns": list(_OLD_PATTERNS)}})
    folder = _folder(tmp_path / "图纸")
    assert {Path(i.path).name for i in scan_folder(folder).items} == {"加工图.dwg"}
    entries = [(name, folder / name) for name in ("加工图.dwg",) + _CAD_JUNK]
    assert [Path(i.path).name for i in scan_uploaded(entries, root_name="图纸").items] == ["加工图.dwg"]
    # 配置里写着的照旧算（只能往里加）
    assert set(_OLD_PATTERNS) <= set(skip_patterns()) and "*.bak" in skip_patterns()


def test_a_site_can_add_patterns_but_not_drop_the_built_in_ones(monkeypatch) -> None:
    monkeypatch.setattr(scanner, "_cfg", lambda: {"scan": {"skip_patterns": ["*.old"]}})
    got = skip_patterns()
    assert got[0] == "*.old"
    assert set(scanner._FALLBACK["skip_patterns"]) <= set(got)                    # noqa: SLF001
    assert len(got) == len(set(got)), "同一条只算一次"


def test_uploaded_folders_skip_them_in_any_case_and_in_subfolders(tmp_path) -> None:
    """网页版：浏览器交上来的一份份文件（目录只在相对路径里），服务器在 Linux 上——「X.BAK」也得跳过。"""
    folder = _folder(tmp_path / "up")
    entries = [(f"子目录/{name}", folder / name) for name in ("加工图.dwg",) + _CAD_JUNK]
    kept = [i.rel_path for i in scan_uploaded(entries, root_name="武清").items]
    assert kept == ["子目录/加工图.dwg"], kept


@every_row("name, skipped", [
    ("示范区平立面_0930.bak", True), ("A.BAK", True), ("x.Sv$", True), ("x.DWL2", True), ("x.dwl", True),
    ("x.dwl3", False), ("x.bakup", False), ("bak.dwg", False), ("Thumbs.db", True), ("thumbs.DB", True),
    ("~$天津武清区示范区.xlsx", True), ("x.tmp", True), ("x.TMP", True), ("x.tmpx", False),
])
def test_matching_is_case_insensitive_on_every_platform(name, skipped) -> None:
    assert scanner._should_skip_file(name, skip_patterns()) is skipped              # noqa: SLF001


def test_the_template_lists_the_same_patterns_as_the_built_in_fallback() -> None:
    import yaml

    data = yaml.safe_load((ROOT / "config" / "sources.example.yaml").read_text(encoding="utf-8"))
    assert list(data["scan"]["skip_patterns"]) == list(scanner._FALLBACK["skip_patterns"])   # noqa: SLF001
    for p in ("*.bak", "*.sv$", "*.dwl", "*.dwl2"):
        assert p in data["scan"]["skip_patterns"]


def test_check_box_folder_expansion_leaves_the_backup_out(tmp_path) -> None:
    from bll.check.from_files import expand_paths

    files, note = expand_paths([str(_folder(tmp_path / "图纸"))])
    assert [Path(f).name for f in files] == ["加工图.dwg"]
    assert note == "文件夹「图纸」里收进 1 份单据"


def test_a_backup_dragged_in_on_its_own_is_still_taken(tmp_path) -> None:
    """跳过的只是「整个文件夹放进来」时扫出来的那几份；人单独挑一份 .bak 放进框是他明着要的，照收。"""
    from bll.check.from_files import expand_paths

    one = tmp_path / "旧版.bak"
    one.write_bytes(_DWG_HEAD)
    files, note = expand_paths([str(one)])
    assert files == [str(one)] and note == ""


def test_the_real_wuqing_folder_no_longer_brings_its_four_backups() -> None:
    folder = ROOT / "docs" / "比对组" / "天津武清区示范区"
    if not folder.is_dir():
        pytest.skip("docs/比对组/天津武清区示范区 不在（真实客户数据，不进 git）")
    names = [Path(i.path).name for i in scan_folder(folder).items]
    assert not [n for n in names if n.lower().endswith(".bak")], names
    assert "第一批东立面，下沉庭院加工图.dwg" in names and "1F玻璃加工图.dwg" in names
