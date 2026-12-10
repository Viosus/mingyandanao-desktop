"""任意格式图纸的统一入口（用户反馈第 7 条：手绘与 PDF 没做兼容）。

最要紧的一条：**手绘图与拍照件没有可靠的自动读取路径，所以不许假装读出了内容**。
它们只出预览 + 一句实话，`readable` 恒为 False。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.drawings import open_any_drawing  # noqa: E402

SAMPLES = ROOT / "samples"
SCAN_PDF = SAMPLES / "26.8.17山东冠鲁回传合同.pdf"
TEXT_PDF = SAMPLES / "ReportServer.pdf"
DWG = (SAMPLES / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804"
       / "01-玻璃加工图_t3.dwg")

_PNG = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)


def test_missing_file_says_so(tmp_path):
    out = open_any_drawing(tmp_path / "根本不存在.dwg")
    assert out.readable is False
    assert "找不到文件" in out.note


def test_unknown_format_says_so(tmp_path):
    junk = tmp_path / "随手记.txt"
    junk.write_text("不是图纸", encoding="utf-8")
    out = open_any_drawing(junk)
    assert out.readable is False
    assert "认不出" in out.note
    assert "DWG" in out.note and "PDF" in out.note      # 告诉用户支持什么


def test_hand_drawn_image_never_pretends_to_read(tmp_path):
    """**手绘图没有可靠的自动读取路径**——只给预览和一句实话。"""
    img = tmp_path / "手绘料单.png"
    img.write_bytes(_PNG)

    out = open_any_drawing(img, thumbnail_dir=tmp_path / "thumbs")
    assert out.fmt == "image"
    assert out.readable is False
    assert out.texts == []                    # 一个字都没编
    assert "读不出图内文字" in out.note
    # 2026-10-15：不再接「得走识别 + 自检 + 逐格人工核对那条路」那半句（不留提醒）；不读的闸门照旧
    assert "人工核对" not in out.note and "不能直接入库" not in out.note


@pytest.mark.skipif(not SCAN_PDF.is_file(), reason="samples/ 不在本机")
def test_scanned_pdf_never_pretends_to_read(tmp_path):
    out = open_any_drawing(SCAN_PDF, thumbnail_dir=tmp_path / "thumbs")
    assert out.fmt == "pdf_scan"
    assert out.readable is False
    assert out.texts == []
    assert "扫描件" in out.note and "读不出图内文字" in out.note


@pytest.mark.skipif(not SCAN_PDF.is_file(), reason="samples/ 不在本机")
def test_scanned_pdf_still_gets_a_preview(tmp_path):
    """读不出内容，但要能看图——不然用户连它是什么都不知道。"""
    pytest.importorskip("pypdfium2")
    out = open_any_drawing(SCAN_PDF, thumbnail_dir=tmp_path / "thumbs")
    assert out.thumbnail_path
    assert Path(out.thumbnail_path).is_file()


@pytest.mark.skipif(not TEXT_PDF.is_file(), reason="samples/ 不在本机")
def test_text_pdf_is_read(tmp_path):
    """有文字层的 PDF 能确定性地读出来（第 7 条要的 PDF 兼容）。"""
    pytest.importorskip("pdfplumber")
    out = open_any_drawing(TEXT_PDF)
    assert out.fmt == "pdf_text"
    assert out.readable is True
    assert out.page_count > 0
    assert len(out.texts) > 10
    assert "有文字层" in out.note and str(out.page_count) in out.note


@pytest.mark.skipif(not TEXT_PDF.is_file(), reason="samples/ 不在本机")
def test_text_pdf_finds_drawing_numbers(tmp_path):
    """图号是图纸与单据的连接键，PDF 里也要能认出来。"""
    pytest.importorskip("pdfplumber")
    out = open_any_drawing(TEXT_PDF)
    # ReportServer 的加工要求列里写着「图号：XXX」
    assert out.drawing_nos, "应当从任务单 PDF 里读出图号"


@pytest.mark.skipif(not DWG.is_file(), reason="samples/ 不在本机")
def test_dwg_degrades_honestly_without_channel(tmp_path, monkeypatch):
    """CAD 通道没配好时如实说读不了文字，**不假装图里没文字**。"""
    from bll.dwg import channels, service

    # 假通道照真接口长（继承 DwgChannel，`require()` 跟着来）。原先自己写了个 `to_dxf`——真接口里
    # 没有这个名字，转换入口第一句调的 `require()` 它也没有
    class _NullChannel(channels.DwgChannel):
        label = "未配置"
        name = "null"

        def available(self):
            return False, "还没有配 CAD 通道"

        def dwg_to_dxf(self, dwg_path, out_dxf):
            raise channels.DwgChannelError("还没有配 CAD 通道")

        def dxf_to_dwg(self, dxf_path, out_dwg):
            raise channels.DwgChannelError("还没有配 CAD 通道")

    monkeypatch.setattr(channels, "get_channel", lambda *a, **k: _NullChannel())
    monkeypatch.setattr(service, "get_channel", lambda *a, **k: _NullChannel())
    # 隔离转换缓存，否则命中缓存就绕过通道了。**名字换错了要当场红**（不写 raising=False）：
    # 原先换的是一个不存在的 `_cache_dir`、静默没生效，转换缓存一直落在真数据盘的 cache/dxf，
    # 那里有这张图转好的那一份，这条用例就一直走「命中缓存、读得出来」那条路绿着、`if` 里的话
    # 一句都没验过——2026-10-04「data_root 只认一处」把缓存隔离住才露出来。
    monkeypatch.setattr(service, "_cache_root", lambda: tmp_path / "cache")

    out = open_any_drawing(DWG, thumbnail_dir=tmp_path / "thumbs")
    assert out.fmt == "dwg"
    assert not out.readable, "通道没配、缓存是空的，读不出来才对"
    assert "CAD 通道" in out.note
    assert out.texts == []


def test_preview_failure_does_not_break_opening(tmp_path, monkeypatch):
    """预览做不出来也要能打开文件（预览是锦上添花）。"""
    from bll import drawings

    monkeypatch.setattr(drawings, "_make_preview",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("盘满了")))
    img = tmp_path / "手绘.png"
    img.write_bytes(_PNG)
    with pytest.raises(OSError):
        # 打桩成抛异常是为了确认我们**没有**把异常吞掉伪装成成功；
        # 真实实现里 _make_preview 自己 return "" 不抛
        open_any_drawing(img, thumbnail_dir=tmp_path)


def test_real_preview_failure_returns_empty(tmp_path):
    """真实实现：预览失败返回空串，不抛。"""
    from bll.drawings import _make_preview

    broken = tmp_path / "坏的.pdf"
    broken.write_bytes("%PDF-1.4 这不是个正经 PDF".encode("utf-8"))
    assert _make_preview(broken, tmp_path / "thumbs") == ""
