"""图纸服务层集成测试：读图分发、通道缺失降级、图号关联、AI 图纸工具。

开发机没有 ODA 转换器也没有 CAD，所以「DWG 转换成功」这条路径用打桩验证；
「通道不可用时如实降级」这条路径用真实样例 DWG 验证（这正是本机的真实状态）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import db

SAMPLES = ROOT / "samples"
DWG_2018 = SAMPLES / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804" / "01-玻璃加工图_t3.dwg"


def _make_dxf(path: Path, texts: list[str]) -> Path:
    import ezdxf

    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    for i, t in enumerate(texts):
        msp.add_text(t, dxfattribs={"insert": (0, i * 10), "height": 2.5})
    doc.saveas(str(path))
    return path


def test_open_drawing_reads_dxf(tmp_path) -> None:
    from bll.dwg.service import open_drawing

    path = _make_dxf(tmp_path / "图纸.dxf", ["图号：BLJG-201", "1736×4653.8"])
    doc = open_drawing(path)
    assert doc.channel == "dxf"
    assert "BLJG-201" in doc.drawing_nos
    assert any("1736" in t.text for t in doc.texts)


def test_open_drawing_rejects_non_cad(tmp_path) -> None:
    from bll.dwg.service import open_drawing

    bad = tmp_path / "不是图纸.txt"
    bad.write_text("随便写点什么", encoding="utf-8")
    with pytest.raises(ValueError) as ei:
        open_drawing(bad)
    assert "不是 DWG/DXF" in str(ei.value)


@pytest.mark.skipif(not DWG_2018.is_file(), reason="本机无样例 DWG")
def test_open_dwg_degrades_without_channel(tmp_path, monkeypatch) -> None:
    """通道不可用时：给出版本号+缩略图+中文提示，而不是抛错、更不猜内容。

    2026-08-27 起开发机装了 ODA，真实通道可用，所以这里**打桩一个不可用通道**
    来验证降级路径（原先靠"本机恰好没装"来触发，装了之后那个前提就没了）。

    同时把缓存目录指到 tmp_path：转换产物是带缓存的，这张图先前被转过，
    不隔离缓存就会直接命中、根本不碰通道。
    （顺带说明一个有意的设计：**缓存命中时通道坏了也照样能看图**——
    转换过一次的图纸不会因为转换器出问题而失联。）
    """
    import bll.dwg.service as svc
    from bll.dwg.channels import NullChannel
    from bll.dwg.service import open_drawing

    monkeypatch.setattr(svc, "get_channel",
                        lambda cfg=None: NullChannel("还没有配置可用的 CAD 通道"))
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")

    doc = open_drawing(DWG_2018, thumbnail_dir=tmp_path)
    assert doc.dwg_version == "AC1032"
    assert doc.warnings, "通道不可用时必须如实给出说明"
    assert any("一" <= ch <= "鿿" for ch in doc.warnings[0])  # 中文人话
    assert doc.thumbnail_path and Path(doc.thumbnail_path).is_file()
    assert doc.texts == []  # 读不到就是读不到，不猜


@pytest.mark.skipif(not DWG_2018.is_file(), reason="本机无样例 DWG")
def test_open_dwg_uses_channel_when_available(tmp_path, monkeypatch) -> None:
    """打桩一个可用通道：转换产物应被读取，且身份仍是源 DWG。"""
    import bll.dwg.service as svc

    fake_dxf = _make_dxf(tmp_path / "converted.dxf", ["图号：FKJG-108J"])

    class FakeChannel:
        name = "oda"
        label = "ODA 转换器"

        def available(self):
            return True, ""

        def require(self):
            return None

        def dwg_to_dxf(self, src, out):
            Path(out).write_bytes(fake_dxf.read_bytes())
            return out

    monkeypatch.setattr(svc, "get_channel", lambda cfg=None: FakeChannel())
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")

    doc = svc.open_drawing(DWG_2018, thumbnail_dir=tmp_path)
    assert doc.source_format == "dwg"
    assert doc.source_file == str(DWG_2018)      # 身份是源 DWG 不是中间 DXF
    assert doc.dwg_version == "AC1032"
    assert doc.channel == "oda"
    assert "FKJG-108J" in doc.drawing_nos
    assert not any("需先转 DXF" in w for w in doc.warnings)


def test_convert_uses_cache(tmp_path, monkeypatch) -> None:
    import bll.dwg.service as svc

    calls = {"n": 0}
    src = tmp_path / "图.dwg"
    src.write_bytes(b"AC1032" + b"\x00" * 100)

    class CountingChannel:
        name = "oda"
        label = "ODA 转换器"

        def available(self):
            return True, ""

        def require(self):
            return None

        def dwg_to_dxf(self, s, out):
            calls["n"] += 1
            # 产物得像一份写完的 DXF（以 EOF 收尾），2026-09-21 起半截产物会被拒
            Path(out).write_text("  0\nSECTION\n  0\nENDSEC\n  0\nEOF\n", encoding="utf-8")
            return out

    monkeypatch.setattr(svc, "get_channel", lambda cfg=None: CountingChannel())
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")

    first = svc.convert_dwg_to_dxf(src)
    second = svc.convert_dwg_to_dxf(src)
    assert first == second
    assert calls["n"] == 1, "第二次应命中缓存不再调转换器"


def test_truncated_cached_dxf_is_reconverted(tmp_path, monkeypatch) -> None:
    """缓存里躺着一份没写完的 DXF（2026-09-21 在 cache/dxf 里实见一份缺 ENDSEC/EOF 的）：
    命中它就等于这张图永远打不开。要扔掉重转；转出来仍是半截的要如实拒绝，不交半截。"""
    import bll.dwg.service as svc
    from bll.dwg.channels import DwgChannelError

    src = tmp_path / "图.dwg"
    src.write_bytes(b"AC1032" + b"\x00" * 100)
    cache = tmp_path / "cache" / "dxf"
    cache.mkdir(parents=True)
    stale = cache / f"{src.stem}_{svc._file_key(src)}.dxf"
    stale.write_text("  0\nSECTION\n  2\nENTITIES\n", encoding="utf-8")     # 半截
    products = iter(["  0\nSECTION\n  0\nENDSEC\n  0\nEOF\n", "  0\nSECTION\n"])
    calls = {"n": 0}

    class Channel:
        name = "oda"
        label = "ODA 转换器"

        def available(self):
            return True, ""

        def require(self):
            return None

        def dwg_to_dxf(self, s, out):
            calls["n"] += 1
            Path(out).write_text(next(products), encoding="utf-8")
            return out

    monkeypatch.setattr(svc, "get_channel", lambda cfg=None: Channel())
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")

    assert not svc.dxf_complete(stale)
    got = svc.convert_dwg_to_dxf(src)
    assert calls["n"] == 1 and svc.dxf_complete(got)
    # 第二份图：转换器只吐半截 → 拒绝，且说的是中文人话
    src2 = tmp_path / "图2.dwg"
    src2.write_bytes(b"AC1032" + b"\x01" * 100)
    with pytest.raises(DwgChannelError) as ei:
        svc.convert_dwg_to_dxf(src2)
    assert "不完整" in str(ei.value)


def test_half_dxf_from_oda_is_retried_with_audit_and_the_report_is_told(tmp_path, monkeypatch) -> None:
    """真实案例（2026-09-22，客户微信发来的「格拉斯1045」加工图）：图里一批面域实体让转换器建模失败，
    缺省设置吐出半截 DXF 却退出码 0；开「审核并修复」才转全。转出半截 → 自动按审核修复重转；
    转换器的报告要随产物留下并在读图时说出来。"""
    import bll.dwg.service as svc
    from bll.dwg.channels import OdaChannel

    src = tmp_path / "格拉斯.dwg"
    src.write_bytes(b"AC1024" + b"\x00" * 100)
    seen: list[dict] = []

    class HalfThenFull(OdaChannel):
        def available(self):
            return True, ""

        def dwg_to_dxf(self, s, out, **opts):
            seen.append(dict(opts))
            p = Path(out)
            if opts.get("audit"):
                p.write_text("  0\nSECTION\n  0\nENDSEC\n  0\nEOF\n", encoding="utf-8")
                OdaChannel.report_path(p).write_text(
                    "# audit=1 version=ACAD2018\nODA Warning: General modeling failure\nAcDbRegion(55F7B1)\n"
                    "ODA Warning: General modeling failure\nAcDbRegion(55F7B4)\n", encoding="utf-8")
            else:
                p.write_text("  0\nSECTION\n  2\nTABLES\n", encoding="utf-8")      # 半截
            return out

    monkeypatch.setattr(svc, "get_channel", lambda cfg=None: HalfThenFull())
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")

    got = svc.convert_dwg_to_dxf(src)
    assert svc.dxf_complete(got)
    assert seen == [{}, {"audit": True}], "第一次按缺省，半截了才按审核修复补一枪"
    notes = svc.conversion_notes(got)
    assert len(notes) == 1
    assert "2 处实体转换失败" in notes[0] and "面域" in notes[0] and "审核并修复" in notes[0]
    # 第二次命中缓存：产物完整，不再叫转换器
    seen.clear()
    assert svc.convert_dwg_to_dxf(src) == got and seen == []


def test_half_dxf_even_after_audit_is_refused_and_not_cached(tmp_path, monkeypatch) -> None:
    import bll.dwg.service as svc
    from bll.dwg.channels import DwgChannelError, OdaChannel

    src = tmp_path / "坏图.dwg"
    src.write_bytes(b"AC1024" + b"\x01" * 100)

    class AlwaysHalf(OdaChannel):
        def available(self):
            return True, ""

        def dwg_to_dxf(self, s, out, **opts):
            Path(out).write_text("  0\nSECTION\n", encoding="utf-8")
            return out

    monkeypatch.setattr(svc, "get_channel", lambda cfg=None: AlwaysHalf())
    monkeypatch.setattr(svc, "_cache_root", lambda: tmp_path / "cache")
    with pytest.raises(DwgChannelError) as ei:
        svc.convert_dwg_to_dxf(src)
    assert "不完整" in str(ei.value) and "审核并修复" in str(ei.value) and "处理不了" in str(ei.value)
    assert "另存" not in str(ei.value), "2026-09-28 铁律 12：只说原因，不接「用 CAD 另存…再放进来」"
    assert not list((tmp_path / "cache" / "dxf").glob("*.dxf")), "半截产物不许留在缓存里"


def test_channel_hint_points_to_settings_only_when_the_channel_is_down(monkeypatch) -> None:
    """2026-09-22 用户「说是要配通道，但是通道已经有了」：通道通着时不许说成通道没配。
    2026-09-28 铁律 12：两句都只说原因，通道不通也不再指去设置页。"""
    import bll.dwg.service as svc

    monkeypatch.setattr(svc, "channel_status", lambda: {"ok": True})
    up = svc.channel_hint()
    assert "不是通道没配" in up and "设置页" not in up
    monkeypatch.setattr(svc, "channel_status", lambda: {"ok": False, "why": "没装"})
    down = svc.channel_hint()
    assert "CAD 通道" in down and "设置页" not in down


def test_oda_subprocess_does_not_inherit_our_qt_environment(monkeypatch, tmp_path) -> None:
    """ODA File Converter 是 Qt 程序：继承 QT_QPA_PLATFORM=offscreen 会当场崩（0xC0000409，2026-09-22 实测）。"""
    from bll.dwg import channels

    captured: dict = {}

    class Done:
        returncode = 0
        stderr = b""

    def fake_run(argv, **kwargs):
        captured.update(kwargs)
        return Done()

    monkeypatch.setattr(channels.subprocess, "run", fake_run)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("QT_PLUGIN_PATH", r"C:\nowhere")
    channels.OdaChannel()._run(["oda.exe"], 5.0, tmp_path / "x.dwg")
    env = captured.get("env")
    assert env is not None
    assert not any(k.upper().startswith("QT_") for k in env), sorted(k for k in env if k.upper().startswith("QT"))
    assert "PATH" in env or "Path" in env


def test_open_drawing_full_reads_text_sheets_and_pieces_in_one_pass(tmp_path) -> None:
    import ezdxf

    from bll.dwg.service import open_drawing_full

    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (1500, 0), (1500, 2000), (0, 2000)], close=True)
    msp.add_text("C001", dxfattribs={"height": 100}).set_placement((700, 1000))
    msp.add_text("图号：BLJG-201").set_placement((0, -500))
    path = tmp_path / "图.dxf"
    doc.saveas(str(path))

    got = open_drawing_full(path)
    assert got.doc is not None and not got.why
    assert "BLJG-201" in got.doc.drawing_nos
    assert got.sheets is not None and got.sheets.sheets == []
    assert got.pieces is not None and [p.glass_no for p in got.pieces.pieces] == ["C001"]
    # 读不了要说人话，不抛
    bad = open_drawing_full(tmp_path / "没有.dwg")
    assert bad.doc is None and "找不到" in bad.why


def test_link_drawing_nos(tmp_path) -> None:
    from bll.dwg.service import link_drawing_nos, summarize_links

    conn = db.connect(str(tmp_path / "link.db"))
    conn.execute(
        "INSERT INTO material_lists(project_name, has_price, sheet_count)"
        " VALUES('某项目', 1, 1)")
    conn.execute(
        "INSERT INTO material_lines(material_list_id, sheet_name, seq, glass_no,"
        " product_config, width_mm, height_mm, qty, drawing_no, frame_drawing_no)"
        " VALUES(1,'1-玻璃单',1,'BL-101','8超白',1736,4653.8,1,'BLJG-101','FKJG-101')")
    conn.execute(
        "INSERT INTO task_sheets(task_no, customer, project_name) VALUES('JX260801004.1','某客户','某项目')")
    conn.execute(
        "INSERT INTO task_lines(task_sheet_id, seq, glass_no, width_mm, height_mm, qty,"
        " process_req) VALUES(1,1,'BL-101',1736,4653.8,1,'中空 图号：BLJG-101')")
    conn.commit()

    links = link_drawing_nos(conn, ["BLJG-101", "FKJG-101", "BLJG-999"])
    by_no = {x.drawing_no: x for x in links}
    assert len(by_no["BLJG-101"].material_lines) == 1
    assert len(by_no["BLJG-101"].task_lines) == 1
    # 2026-10-23：任务单那一侧交出去的是订单号（任务单还没挂单时用任务单号去掉分单序），任务单号本身不交
    task = by_no["BLJG-101"].task_lines[0]
    assert task["order_no"] == "JX260801004" and "task_no" not in task
    assert len(by_no["FKJG-101"].material_lines) == 1   # 副框图号也能对上
    assert not by_no["BLJG-999"].matched

    summary = summarize_links(links)
    assert "BLJG-101" in summary and "BLJG-999" in summary
    assert "未找到对应的" in summary
    assert summarize_links([]) == "图里没有识别出图号"
    conn.close()


def test_ai_drawing_tools(tmp_path) -> None:
    """AI 工具层：读图与图号关联都注册且可用（只读，自动执行）。"""
    from bll.ai.tools import TOOLS

    assert TOOLS["read_drawing_text"].readonly
    assert TOOLS["link_drawing_no"].readonly

    conn = db.connect(str(tmp_path / "tools.db"))
    # 读图工具只认 file_id（2026-09-15 用户「所有链接本地盘的接口全都弃用」）：
    # 库里没有这个编号时如实说，并指去 order_files——不再说「找不到图纸文件」，
    # 那句在文件只在云端时是假话（见 tests/test_ai_file_tools.py）
    out = TOOLS["read_drawing_text"].handler(conn, {"file_id": 424242})
    assert "424242" in out and "order_files" in out
    # 读一个真 DXF：登记成一条还没上云的 files 行，取件走 blobs.materialize 第 1 步（本机那份）
    path = _make_dxf(tmp_path / "t.dxf", ["图号：BLJG-201"])
    fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                       ("t", str(path), "drawing")).lastrowid
    out = TOOLS["read_drawing_text"].handler(conn, {"file_id": fid})
    assert "BLJG-201" in out
    # 图号关联：参数缺失如实说
    assert "参数缺失" in TOOLS["link_drawing_no"].handler(conn, {})
    out = TOOLS["link_drawing_no"].handler(conn, {"drawing_nos": ["BLJG-201"]})
    assert "summary" in out
    conn.close()
