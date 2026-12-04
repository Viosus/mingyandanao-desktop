"""LibreDWG 读图通道（2026-10-22 用户：「win7不能下oda convertor的问题有办法解决嘛？」「只要保证win7可以读cad就行了」）。

锁住的口径（为什么见 `bll/dwg/libredwg.py` 文件头）：
- 转完逐对过一遍：被劈在两段里的汉字挪回去（只动这一种）、块定义里有而引用上没有的属性有一条就整份不交；
- 配置写 `oda`（模板缺省）而 ODA 找不到时退到它；`auto` 排在 ODA、CAD 之后；明写 `libredwg` 就用它；
- 只读：写 DWG 直说做不到，设置页「测试转换」改读随包那份 probe.dwg；
- 天正实体它不输出，读图那几处的「图里有 N 个天正对象读不出来」从类表上补数；
- 打包：取回脚本按钉死的 sha256 核，发布前检查（Win7）缺一样就不放行。
装了 LibreDWG（`python tools/fetch_libredwg.py`）的机器多跑一组真转换。
"""

from __future__ import annotations

import os
import stat
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.dwg import channels, libredwg  # noqa: E402
from bll.dwg.channels import DwgChannelError, DwgStopped, NullChannel, OdaChannel  # noqa: E402
from bll.dwg.libredwg import LibreDwgChannel, check_and_repair  # noqa: E402

BUNDLE = ROOT / "packaging" / "win7" / "libredwg"
HAVE_REAL = (BUNDLE / "dwg2dxf.exe").is_file() and all((BUNDLE / d).is_file() for d in libredwg.NEEDED_DLLS)


# ---------------------------------------------------------------- 合成 DXF

def _pairs(*pairs) -> bytes:
    """[(组码, 值), …] → DXF 字节（CRLF，同 LibreDWG 在 Windows 上写的）。值可以是 str 或 bytes。"""
    out = b""
    for code, value in pairs:
        v = value if isinstance(value, bytes) else str(value).encode("utf-8")
        out += f"{code:>3}".encode() + b"\r\n" + v + b"\r\n"
    return out


def _header(ver: str = "AC1024") -> list:
    return [(0, "SECTION"), (2, "HEADER"), (9, "$ACADVER"), (1, ver), (0, "ENDSEC")]


def test_a_chinese_character_split_across_two_chunks_is_put_back(tmp_path) -> None:
    jia = "家".encode("utf-8")                     # 三个字节
    first = "请玻璃厂".encode("utf-8") + jia[:1]
    second = jia[1:] + "根据计算确定".encode("utf-8")
    raw = _pairs(*_header("AC1024"), (0, "SECTION"), (2, "ENTITIES"),
                 (0, "MTEXT"), (3, first), (1, second), (0, "ENDSEC"), (0, "EOF"))
    src, dst = tmp_path / "in.dxf", tmp_path / "out.dxf"
    src.write_bytes(raw)
    rep = check_and_repair(src, dst)
    assert rep.version == "AC1024" and rep.repaired == 1
    fixed = dst.read_bytes()
    fixed.decode("utf-8")                          # 每一行都是完整的 UTF-8 了
    assert "请玻璃厂".encode() + b"\r\n  1\r\n" + "家根据计算确定".encode() in fixed
    assert len(fixed) == len(raw)                  # 只挪了字节，一个没多一个没少


def test_two_byte_and_four_byte_splits_are_put_back_too(tmp_path) -> None:
    for ch in ("é", "\U0001F600"):
        b = ch.encode("utf-8")
        raw = _pairs(*_header("AC1032"), (0, "MTEXT"), (3, b"ab" + b[:1]), (1, b[1:] + b"cd"), (0, "EOF"))
        src, dst = tmp_path / "in.dxf", tmp_path / "out.dxf"
        src.write_bytes(raw)
        assert check_and_repair(src, dst).repaired == 1
        assert ("ab\r\n  1\r\n" + ch + "cd").encode() in dst.read_bytes()


def test_codepage_dxf_before_2007_is_left_byte_for_byte(tmp_path) -> None:
    """2004 及更早的 DXF 按 $DWGCODEPAGE（GBK）写，不是 UTF-8，一个字节都不动。"""
    gbk = "玻璃".encode("gbk")
    raw = _pairs(*_header("AC1018"), (0, "MTEXT"), (3, gbk[:3]), (1, gbk[3:]), (0, "EOF"))
    src, dst = tmp_path / "in.dxf", tmp_path / "out.dxf"
    src.write_bytes(raw)
    rep = check_and_repair(src, dst)
    assert rep.repaired == 0 and dst.read_bytes() == raw


def test_a_bad_byte_that_is_not_a_split_is_left_alone(tmp_path) -> None:
    raw = _pairs(*_header("AC1032"), (0, "MTEXT"), (3, b"ab\xe5"), (1, b"cd"), (0, "EOF"))
    src, dst = tmp_path / "in.dxf", tmp_path / "out.dxf"
    src.write_bytes(raw)
    assert check_and_repair(src, dst).repaired == 0 and dst.read_bytes() == raw


def _attr_doc(path: Path, *, drop: bool) -> None:
    """一个块两条可填属性一条常量属性；模型空间两个引用，`drop` 时第二个少一条属性；块里还嵌一个引用。"""
    import ezdxf

    doc = ezdxf.new("R2018")
    blk = doc.blocks.new("GLASS")
    blk.add_attdef("BH", (0, 0))
    blk.add_attdef("BZ", (0, 100))
    const = blk.add_attdef("LOGO", (0, 200), text="明之言")
    const.dxf.flags = 2                           # 常量属性：引用上不出现，不算缺
    outer = doc.blocks.new("FRAME")
    nested = outer.add_blockref("GLASS", (0, 0))
    nested.add_auto_attribs({"BH": "N-1", "BZ": "6钢"})
    msp = doc.modelspace()
    a = msp.add_blockref("GLASS", (0, 0))
    a.add_auto_attribs({"BH": "BL-1", "BZ": "6钢+12A+6钢"})
    b = msp.add_blockref("GLASS", (2000, 0))
    if drop:                                      # add_auto_attribs 会把块里每一条都补上，少一条得手加
        b.add_attrib("BH", "BL-2", (2000, 0))
    else:
        b.add_auto_attribs({"BH": "BL-2", "BZ": "8钢"})
    msp.add_blockref("FRAME", (5000, 0))
    doc.saveas(str(path))


def test_attribute_count_reports_what_a_reference_is_missing(tmp_path) -> None:
    full, short = tmp_path / "full.dxf", tmp_path / "short.dxf"
    _attr_doc(full, drop=False)
    _attr_doc(short, drop=True)
    rep_full = check_and_repair(full, tmp_path / "f.dxf")
    rep_short = check_and_repair(short, tmp_path / "s.dxf")
    assert rep_full.inserts == 3 and rep_full.missing_attribs == 0        # 两个在模型空间、一个嵌在块里
    assert rep_short.inserts == 3 and rep_short.missing_attribs == 1
    # 没有要补的字时原样照抄
    assert (tmp_path / "f.dxf").read_bytes() == full.read_bytes()


def _one_block_doc(path: Path, defs: list[str], refs: list[list[str]]) -> None:
    """一个块带 `defs` 几条可填属性；模型空间每一个引用带 `refs[i]` 那几条 tag。"""
    import ezdxf

    doc = ezdxf.new("R2018")
    blk = doc.blocks.new("TK")
    for i, tag in enumerate(defs):
        blk.add_attdef(tag, (0, i * 100))
    msp = doc.modelspace()
    for n, tags in enumerate(refs):
        ref = msp.add_blockref("TK", (n * 3000, 0))
        for tag in tags:
            ref.add_attrib(tag, "x", (n * 3000, 0))
    doc.saveas(str(path))


def test_the_same_tag_written_two_ways_is_not_missing(tmp_path) -> None:
    """2026-12-04 示范区平立面那份：块定义里 LibreDWG 把 GBK 的「平面图」写成 `\\U+00C6\\U+00BD…`、引用上写成那几个字节本身，
    原先逐字比、16 条全算「转丢了」整份不交；ODA 转出来的引用上是正经的「平面图」。三种写法都是同一个 tag。"""
    src = tmp_path / "a.dxf"
    _one_block_doc(src, ["QQTAG", "BH"], [["QQTAG", "BH"], ["QQTAG", "BH"]])
    raw = src.read_bytes()
    assert raw.count(b"\nQQTAG\r\n") + raw.count(b"\nQQTAG\n") == 3
    eol = b"\r\n" if b"\nQQTAG\r\n" in raw else b"\n"
    escaped = "".join(f"\\U+{b:04X}" for b in "平面图".encode("gbk")).encode("ascii")
    parts = raw.split(b"\nQQTAG" + eol)
    raw = (parts[0] + b"\n" + escaped + eol + parts[1] + b"\n" + "平面图".encode("gbk") + eol
           + parts[2] + b"\n" + "平面图".encode("utf-8") + eol + parts[3])
    src.write_bytes(raw)
    rep = check_and_repair(src, tmp_path / "b.dxf")
    assert rep.inserts == 2 and rep.missing_attribs == 0


def test_a_multi_line_attribute_split_into_numbered_tags_is_not_missing(tmp_path) -> None:
    """LibreDWG 0.15 把多行属性按行拆成「工程名称_001」「工程名称_002」…写；块定义自己就有 `_001` 那一条时不替它顶。"""
    src = tmp_path / "a.dxf"
    _one_block_doc(src, ["工程名称", "工号"], [["工程名称_001", "工程名称_002", "工号"]])
    assert check_and_repair(src, tmp_path / "b.dxf").missing_attribs == 0
    _one_block_doc(src, ["X", "X_001"], [["X_001"]])
    assert check_and_repair(src, tmp_path / "c.dxf").missing_attribs == 1


def test_a_few_references_without_any_attribute_are_tolerated_but_not_many(tmp_path) -> None:
    """一条属性都没有的引用：块定义后来加了属性、老引用没同步，ODA 转出来同样没有（08fa… 那份 1 个）——几个以内不算转丢的；
    多了照数（LibreDWG 读 R12 的图会把每个引用的属性整个丢光，不许由这一条放过去）。"""
    src = tmp_path / "a.dxf"
    full = ["BH", "BZ"]
    _one_block_doc(src, full, [full] * 40 + [[]])
    rep = check_and_repair(src, tmp_path / "b.dxf")
    assert (rep.inserts, rep.bare_inserts, rep.missing_attribs) == (41, 1, 0)
    _one_block_doc(src, full, [[]] * 5)
    rep = check_and_repair(src, tmp_path / "c.dxf")
    assert (rep.bare_inserts, rep.missing_attribs) == (5, 10)
    _one_block_doc(src, full, [full] * 2 + [[]] * 4)        # 4 个超过 3 个，也超过 6 个的 5%
    assert check_and_repair(src, tmp_path / "d.dxf").missing_attribs == 8
    _one_block_doc(src, full, [["BH"]] + [[]] * 2)          # 少一条的照数，一条都没有的两个放过
    assert check_and_repair(src, tmp_path / "e.dxf").missing_attribs == 1


def test_r13_and_r14_drawings_are_written_as_r2000(tmp_path) -> None:
    """R13 / R14 照原样写出来的 R13 版 DXF ezdxf 读不回来；R12 及更早写成 R2000 结构会坏，照原样；2000 起照原样。"""
    for head, want in ((b"AC1012", ["--as", "r2000"]), (b"AC1014", ["--as", "r2000"]),
                       (b"AC1009", []), (b"AC1015", []), (b"AC1032", []), (b"", [])):
        p = tmp_path / "in.dwg"
        p.write_bytes(head + b"\0" * 64)
        assert libredwg.out_version_args(p) == want
    assert libredwg.out_version_args(tmp_path / "nope.dwg") == []


# ---------------------------------------------------------------- 通道怎么挑

def _fake_libredwg(root: Path, *, dlls: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / libredwg.EXE).write_bytes(b"MZ fake")
    if dlls:
        for d in libredwg.NEEDED_DLLS:
            (root / d).write_bytes(b"MZ fake")
    return root


def _fake_oda(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    exe = root / "ODAFileConverter.exe"
    exe.write_bytes(b"MZ fake")
    return exe


def _no_oda_search(monkeypatch) -> None:
    monkeypatch.setattr(channels, "_search_roots", lambda: [])


def test_oda_falls_back_to_libredwg_only_when_oda_is_missing(monkeypatch, tmp_path) -> None:
    _no_oda_search(monkeypatch)
    lib_dir = _fake_libredwg(tmp_path / "lrd")
    cfg = {"channel": "oda", "oda_converter_path": "TODO(plant)", "libredwg_path": str(lib_dir)}
    ch = channels.get_channel(cfg)
    assert isinstance(ch, LibreDwgChannel) and ch.available() == (True, "")

    cfg["oda_converter_path"] = str(_fake_oda(tmp_path / "oda"))
    assert isinstance(channels.get_channel(cfg), OdaChannel)

    # 本机没有 LibreDWG（Win10 安装包不带、测试里不自动找）：照旧交 ODA 通道，原因还是 ODA 那一句
    ch = channels.get_channel({"channel": "oda", "oda_converter_path": "TODO(plant)"})
    assert isinstance(ch, OdaChannel)
    assert "ODA File Converter" in ch.available()[1]


def test_auto_and_explicit_libredwg(monkeypatch, tmp_path) -> None:
    _no_oda_search(monkeypatch)
    monkeypatch.setattr(channels.ComChannel, "available", lambda self: (False, "没装 CAD"))
    lib_dir = _fake_libredwg(tmp_path / "lrd")
    assert isinstance(channels.get_channel({"channel": "auto", "libredwg_path": str(lib_dir)}), LibreDwgChannel)
    assert isinstance(channels.get_channel({"channel": "auto"}), NullChannel)
    ch = channels.get_channel({"channel": "libredwg"})
    assert isinstance(ch, LibreDwgChannel) and ch.available() == (False, "本机没有 LibreDWG 读图通道。")
    bad = channels.get_channel({"channel": "teigha"})
    assert isinstance(bad, NullChannel) and "libredwg" in bad.available()[1]


def test_libredwg_path_can_be_the_exe_or_its_folder_and_dlls_must_be_there(tmp_path) -> None:
    lib_dir = _fake_libredwg(tmp_path / "lrd")
    exe = str(lib_dir / libredwg.EXE)
    assert libredwg.find_libredwg({"libredwg_path": exe}) == (exe, "配置")
    assert libredwg.find_libredwg({"libredwg_path": str(lib_dir)}) == (exe, "配置")
    half = _fake_libredwg(tmp_path / "half", dlls=False)
    ok, why = LibreDwgChannel({"libredwg_path": str(half)}).available()
    assert not ok and "缺" in why and "libredwg-0.dll" in why


def test_auto_find_looks_in_the_bundle_and_is_off_in_tests(monkeypatch, tmp_path) -> None:
    assert libredwg.AUTO_FIND is False                   # conftest 关着
    lib_dir = _fake_libredwg(tmp_path / "toolchain" / "libredwg")
    monkeypatch.setattr(libredwg, "_bundle_dirs", lambda: [lib_dir])
    assert libredwg.find_libredwg({}) == ("", "")
    monkeypatch.setattr(libredwg, "AUTO_FIND", True)
    assert libredwg.find_libredwg({}) == (str(lib_dir / libredwg.EXE), "随程序带的")


def test_it_is_read_only(tmp_path) -> None:
    ch = LibreDwgChannel({"libredwg_path": str(_fake_libredwg(tmp_path / "lrd"))})
    with pytest.raises(DwgChannelError, match="写不了 DWG"):
        ch.dxf_to_dwg(str(tmp_path / "a.dxf"), str(tmp_path / "a.dwg"))


# ---------------------------------------------------------------- 跑转换器的几种结局（假进程）

class _FakeProc:
    """在 cwd 里按剧本写 out.dxf，然后按给定的退出码结束；`hang` 就一直不结束。"""

    script: dict = {}

    def __init__(self, argv, cwd=None, **_kw):
        self.argv, self.cwd = argv, Path(cwd)
        self.returncode = None
        self.killed = False
        s = type(self).script
        if s.get("write") is not None:
            (self.cwd / "out.dxf").write_bytes(s["write"])
        self._code = s.get("code", 0)
        self._hang = s.get("hang", False)

    def poll(self):
        if self._hang and not self.killed:
            return None
        self.returncode = -9 if self.killed else self._code
        return self.returncode

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return self.poll()


def _run_fake(monkeypatch, tmp_path, script: dict, **kw):
    lib_dir = _fake_libredwg(tmp_path / "lrd")
    _FakeProc.script = script
    monkeypatch.setattr(libredwg.subprocess, "Popen", _FakeProc)
    src = tmp_path / "图纸.dwg"
    src.write_bytes(b"AC1032 fake")
    out = tmp_path / "cache" / "x.dxf"
    ch = LibreDwgChannel({"libredwg_path": str(lib_dir), "oda_temp_root": str(tmp_path / "tmp")})
    return ch, src, out


def test_success_delivers_the_repaired_dxf(monkeypatch, tmp_path) -> None:
    jia = "家".encode()
    raw = _pairs(*_header("AC1032"), (0, "MTEXT"), (3, b"x" + jia[:2]), (1, jia[2:] + b"y"), (0, "EOF"))
    ch, src, out = _run_fake(monkeypatch, tmp_path, {"write": raw})
    assert ch.dwg_to_dxf(str(src), str(out)) == str(out)
    assert ("x\r\n  1\r\n家y").encode() in out.read_bytes()
    assert not list((tmp_path / "tmp").iterdir())                    # 临时目录清掉了


def test_a_read_only_source_still_leaves_no_temp_dir(monkeypatch, tmp_path) -> None:
    """源图纸只读时临时目录照样删干净（copy2 会把只读位拷过去、rmtree 删不掉，2026-11-09）。"""
    raw = _pairs(*_header("AC1032"), (0, "EOF"))
    ch, src, out = _run_fake(monkeypatch, tmp_path, {"write": raw})
    os.chmod(src, stat.S_IREAD)
    try:
        assert ch.dwg_to_dxf(str(src), str(out)) == str(out)
        assert not list((tmp_path / "tmp").iterdir())
    finally:
        os.chmod(src, stat.S_IWRITE | stat.S_IREAD)


def test_a_crash_is_an_error_not_a_half_drawing(monkeypatch, tmp_path) -> None:
    ch, src, out = _run_fake(monkeypatch, tmp_path, {"write": b"  0\r\nSECTION\r\n", "code": 3221225477})
    with pytest.raises(DwgChannelError, match="中途出错退出") as exc:
        ch.dwg_to_dxf(str(src), str(out))
    assert "图纸.dwg" in str(exc.value) and not out.exists()


def test_a_half_file_with_exit_code_zero_is_refused(monkeypatch, tmp_path) -> None:
    ch, src, out = _run_fake(monkeypatch, tmp_path, {"write": _pairs(*_header())})
    with pytest.raises(DwgChannelError, match="半截"):
        ch.dwg_to_dxf(str(src), str(out))
    assert not out.exists()


def test_lost_block_attributes_mean_nothing_is_delivered(monkeypatch, tmp_path) -> None:
    short = tmp_path / "short.dxf"
    _attr_doc(short, drop=True)
    ch, src, out = _run_fake(monkeypatch, tmp_path, {"write": short.read_bytes()})
    with pytest.raises(DwgChannelError, match="丢了 1 条块属性"):
        ch.dwg_to_dxf(str(src), str(out))
    assert not out.exists()


def test_stop_kills_the_converter(monkeypatch, tmp_path) -> None:
    ch, src, out = _run_fake(monkeypatch, tmp_path, {"hang": True})
    with pytest.raises(DwgStopped):
        ch.dwg_to_dxf(str(src), str(out), should_stop=lambda: True)
    assert not out.exists()


def test_service_passes_the_stop_button_on(monkeypatch, tmp_path) -> None:
    from bll.dwg import service

    seen = {}

    class _Ch(LibreDwgChannel):
        def dwg_to_dxf(self, dwg_path, out_dxf, **opts):
            seen.update(opts)
            return out_dxf

    service._to_dxf(_Ch({}), tmp_path / "a.dwg", tmp_path / "a.dxf", lambda: False)
    assert "should_stop" in seen


# ---------------------------------------------------------------- 天正实体：类表补数

def _fake_doc(classes, types):
    cls = [SimpleNamespace(dxf=SimpleNamespace(get=lambda k, d=None, _c=c: _c.get(k, d))) for c in classes]
    ents = [SimpleNamespace(dxftype=lambda _t=t: _t) for t in types]
    return SimpleNamespace(classes=cls, entitydb=SimpleNamespace(values=lambda: iter(ents)))


def test_dropped_tch_counts_from_the_class_table_only_when_no_proxy_made_it() -> None:
    from bll.dwg.geom import dropped_tch

    tch = [{"name": "TCH_DIMENSION2", "is_an_entity": 1, "instance_count": 220},
           {"name": "TCH_DBCONFIG", "is_an_entity": 0, "instance_count": 1},          # 不是实体类
           {"name": "ARC_DIMENSION", "is_an_entity": 1, "instance_count": 5}]         # 不是天正
    assert dropped_tch(_fake_doc(tch, ["LINE", "TEXT"])) == 220                      # LibreDWG：一个代理实体都没有
    assert dropped_tch(_fake_doc(tch, ["LINE", "ACAD_PROXY_ENTITY"])) == 0           # ODA：读图那几处自己数得到
    assert dropped_tch(_fake_doc([], ["LINE"])) == 0
    assert dropped_tch(object()) == 0                                               # 类表读不了按没有算


def test_the_readers_report_the_dropped_count(monkeypatch, tmp_path) -> None:
    import ezdxf

    from bll.dwg import geom, pieces, sheets
    from bll.dwg.dxf_reader import read_dxf

    path = tmp_path / "a.dxf"
    doc = ezdxf.new("R2018")
    doc.modelspace().add_text("BL-1")
    doc.saveas(str(path))
    monkeypatch.setattr(geom, "dropped_tch", lambda _doc: 7)
    monkeypatch.setattr(pieces, "dropped_tch", lambda _doc: 7)
    monkeypatch.setattr(sheets, "dropped_tch", lambda _doc: 7)
    assert any("7 个天正" in w for w in read_dxf(path).warnings)
    doc = ezdxf.readfile(str(path))
    # 切小图那一处只在切出了小图时才报（一张都没切出来就早早返回，ODA 那条路也一样），这张图没有图框
    si = sheets.read_sheet_index(path, doc=doc)
    assert any("7 个天正" in u for u in pieces.read_pieces(doc, si, path=str(path)).unreadable)


# ---------------------------------------------------------------- 设置页、关于页

def test_channel_status_and_about_rows_say_libredwg(monkeypatch, tmp_path) -> None:
    import bll.config as cfg_mod
    from bll.dwg import service

    lib_dir = _fake_libredwg(tmp_path / "lrd")
    conf = {"channel": "oda", "oda_converter_path": "TODO(plant)", "libredwg_path": str(lib_dir)}
    monkeypatch.setattr(cfg_mod, "load_dwg_config", lambda: dict(conf))
    monkeypatch.setattr(channels, "load_dwg_config", lambda: dict(conf))
    _no_oda_search(monkeypatch)
    st = service.channel_status()
    assert st["ok"] and st["channel"] == "libredwg" and st["source"] == "配置"
    assert st["exe"] == str(lib_dir / libredwg.EXE)

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    from activity.about_activity import AboutActivity

    rows = dict(AboutActivity._cad_rows())  # noqa: SLF001
    assert rows["当前通道"].startswith("LibreDWG 读图通道")
    assert rows["ODA 转换器"].startswith("未就绪")
    assert rows["LibreDWG"] == st["exe"]


def test_probe_reads_the_bundled_drawing_for_a_read_only_channel(monkeypatch, tmp_path) -> None:
    from bll.dwg import service

    class _NoProbe(LibreDwgChannel):
        def available(self):
            return True, ""

        def probe_file(self):
            return None

    monkeypatch.setattr(service, "get_channel", lambda cfg=None: _NoProbe({}))
    ok, said = service.probe_channel()
    assert not ok and "probe.dwg" in said


# ---------------------------------------------------------------- 打包

def test_fetch_check_reports_missing_and_wrong_files(tmp_path) -> None:
    from tools import fetch_libredwg as fl

    problems = fl.check(tmp_path)
    assert any("dwg2dxf.exe" in p for p in problems) and any("probe.dwg" in p for p in problems)
    (tmp_path / "dwg2dxf.exe").write_bytes(b"not it")
    assert any("dwg2dxf.exe 的 sha256 不对" in p for p in fl.check(tmp_path))
    for item in [fl.ZIP, *fl.SOURCES]:
        assert len(item["sha256"]) == 64 and item["url"].startswith("https://")
    assert all(len(s) == 64 for s in fl.MEMBERS.values())
    assert set(fl.MEMBERS) == {libredwg.EXE, *libredwg.NEEDED_DLLS}


def test_committed_files_are_in_the_repo() -> None:
    for name in ("README.txt", "COPYING", "COPYING.LIB", "probe.dwg"):
        assert (BUNDLE / name).is_file(), name
    assert (BUNDLE / "probe.dwg").read_bytes()[:6] == b"AC1032"
    assert "GNU GENERAL PUBLIC LICENSE" in (BUNDLE / "COPYING").read_text(encoding="utf-8")


def test_win7_build_fetches_and_bundles_it_and_win10_does_not() -> None:
    spec7 = (ROOT / "ERPF_win7.spec").read_text(encoding="utf-8")
    assert "fetch_libredwg" in spec7 and "toolchain/libredwg" in spec7
    assert "_LRD_ROOT_DUPES" in spec7            # PyInstaller 往包根多收的那两个 DLL 要删掉（第一次打包实见 31MB）
    assert "fetch_libredwg" not in (ROOT / "ERPF.spec").read_text(encoding="utf-8")
    ps1 = (ROOT / "tools" / "build_win7.ps1").read_text(encoding="utf-8-sig")
    assert "fetch_libredwg.py" in ps1 and ps1.index("fetch_libredwg.py") < ps1.index("-m PyInstaller")


def test_verify_dist_checks_the_win7_bundle(tmp_path) -> None:
    from tools import verify_dist

    dist = tmp_path / "ERPF-win7"
    (dist / "_internal" / "toolchain" / "libredwg").mkdir(parents=True)
    assert verify_dist.libredwg_problems(dist)
    if HAVE_REAL:
        shutil.copytree(BUNDLE, dist / "_internal" / "toolchain" / "libredwg", dirs_exist_ok=True)
        assert verify_dist.libredwg_problems(dist) == []


# ---------------------------------------------------------------- 真转换（装了 LibreDWG 才跑）

@pytest.mark.skipif(not HAVE_REAL, reason="本机没取回 LibreDWG（python tools/fetch_libredwg.py）")
def test_real_libredwg_reads_the_probe_drawing(monkeypatch, tmp_path) -> None:
    from bll.dwg import service
    from bll.dwg.dxf_reader import read_dxf

    ch = LibreDwgChannel({"libredwg_path": str(BUNDLE), "oda_temp_root": str(tmp_path / "tmp")})
    out = Path(ch.dwg_to_dxf(str(BUNDLE / "probe.dwg"), str(tmp_path / "中文 目录" / "probe.dxf")))
    doc = read_dxf(out)
    texts = {t.text for t in doc.texts}
    assert {"测试图纸 探针", "TZ-01", "6钢+12A+6钢 中空玻璃"} <= texts and "ERPF-探针" in doc.layers

    monkeypatch.setattr(service, "get_channel", lambda cfg=None: ch)
    ok, said = service.probe_channel()
    assert ok and "通道已打通" in said and "LibreDWG" in said
