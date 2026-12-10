"""手画图自动描线（bll/dwg/sketch_vector.py，2026-09-08 用户「当然不用百分百准确」）。

锁的是口径不是像素级结果：① 几何合并/正交吸附是纯函数、可精确断言；② 端到端在**含中文的路径**
（铁律 7）上跑一张合成草图，只断言范围（段数在合理区间、横平竖直的占多数、DXF 分层正确、底图跟着）——
真实照片效果因人而异，不锁具体数字；③ 缺图/白纸/没装 OpenCV 都如实说，不抛不猜。
"""

import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.dwg import sketch_vector as sv  # noqa: E402

P = dict(sv._DEFAULTS)  # noqa: SLF001


# ---------------------------------------------------------------- 纯几何（不需要 OpenCV）

def test_angle_diff_is_direction_free():
    assert sv._angle_diff(0, 180) == 0            # noqa: SLF001
    assert sv._angle_diff(10, 170) == 20          # noqa: SLF001
    assert sv._angle_diff(89, 91) == 2            # noqa: SLF001


def test_collinear_touching_segments_merge_into_one():
    a = sv.Segment(0, 0, 100, 0)
    b = sv.Segment(105, 1, 200, 1)                 # 同一条线、留 5px 口子、偏 1px
    m = sv.merge_segments([a, b], P)
    assert len(m) == 1 and m[0].length == pytest.approx(200, abs=2)
    # 笔画两侧的双边缘（平行、相距 6px、重叠）也并成一条
    c = sv.Segment(0, 6, 100, 6)
    assert len(sv.merge_segments([a, c], P)) == 1


def test_far_or_crossing_segments_do_not_merge():
    a = sv.Segment(0, 0, 100, 0)
    assert len(sv.merge_segments([a, sv.Segment(0, 40, 100, 40)], P)) == 2      # 平行但太远
    assert len(sv.merge_segments([a, sv.Segment(50, -50, 50, 50)], P)) == 2     # 垂直相交
    assert len(sv.merge_segments([a, sv.Segment(130, 0, 200, 0)], P)) == 2      # 共线但口子 30px 超过 merge_gap


def test_orthogonal_snap_only_within_tolerance():
    segs = [sv.Segment(0, 0, 100, 5),      # 2.9°：拉平
            sv.Segment(0, 0, 5, 100),      # 87.1°：拉直
            sv.Segment(0, 0, 100, 60)]     # 31°：不动
    out, n = sv.snap_orthogonal(segs, P)
    assert n == 2
    assert out[0].y1 == out[0].y2 and out[1].x1 == out[1].x2
    assert out[2].y1 != out[2].y2
    assert sv.snap_orthogonal(segs, dict(P, ortho_snap_deg=0))[1] == 0        # 0 = 关掉


def test_load_params_merges_and_coerces(monkeypatch):
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_dwg_config",
                        lambda: {"sketch": {"min_len_px": "50", "with_underlay": 0, "bogus": 1,
                                            "hough_threshold": "not a number"}})
    p = sv.load_params({"ortho_snap_deg": 3})
    assert p["min_len_px"] == 50.0 and p["with_underlay"] is False and p["ortho_snap_deg"] == 3.0
    assert "bogus" not in p
    assert p["hough_threshold"] == sv._DEFAULTS["hough_threshold"]   # noqa: SLF001 - 坏值回落缺省


# ---------------------------------------------------------------- 端到端（需要 OpenCV）

def _draw_sketch(path: Path, *, blank: bool = False) -> None:
    """合成一张"手画草图"：略灰的纸、粗笔、微抖的矩形 + 中竖线 + 一条斜线 + 噪点。"""
    from PIL import Image, ImageDraw

    random.seed(7)
    W, H = 1600, 1200
    im = Image.new("L", (W, H), 245)
    if not blank:
        d = ImageDraw.Draw(im)

        def wobbly(p, q, width=6, steps=24):
            (x1, y1), (x2, y2) = p, q
            pts = [(x1 + (x2 - x1) * i / steps + random.uniform(-2, 2),
                    y1 + (y2 - y1) * i / steps + random.uniform(-2, 2)) for i in range(steps + 1)]
            d.line(pts, fill=30, width=width, joint="curve")

        for p, q in (((300, 250), (1300, 250)), ((1300, 250), (1300, 900)),
                     ((1300, 900), (300, 900)), ((300, 900), (300, 250)),
                     ((800, 250), (800, 900)), ((300, 900), (800, 250))):
            wobbly(p, q)
        for _ in range(40):
            d.point((random.randint(0, W - 1), random.randint(0, H - 1)), fill=60)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, quality=88)


def test_sketch_to_dxf_end_to_end_on_chinese_path(tmp_path):
    pytest.importorskip("cv2")
    import ezdxf

    src = tmp_path / "手画图" / "草图.jpg"          # 铁律 7：中文路径必须能读能写
    _draw_sketch(src)
    out = tmp_path / "手画图" / "草图_自动描线.dxf"
    path, said, stats = sv.sketch_to_dxf(src, out)

    assert path and Path(path).is_file()
    # 理想 6 条（矩形 4 + 竖线 + 斜线）；抖动与笔画双边缘可能多出几条碎的，锁区间不锁精确值
    assert 5 <= stats["segments"] <= 14, stats
    assert stats["orthogonal"] >= 4, "矩形四边加中竖线至少 5 条应拉成横平竖直"
    assert stats["image_px"] == (1600, 1200)
    assert "参考稿" in said and "比例" in said and "圆弧" in said

    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    lines = [e for e in msp if e.dxftype() == "LINE"]
    assert lines and all(e.dxf.layer == sv.LAYER_LINES for e in lines)
    # 斜线要保留（没被吸附成横竖），且矩形的一条长边接近 1000px
    angles = [math.degrees(math.atan2(e.dxf.end.y - e.dxf.start.y, e.dxf.end.x - e.dxf.start.x)) % 180
              for e in lines]
    assert any(20 < a < 70 for a in angles), "斜线不该被拉直"
    lengths = [math.hypot(e.dxf.end.x - e.dxf.start.x, e.dxf.end.y - e.dxf.start.y) for e in lines]
    assert max(lengths) > 900
    imgs = [e for e in msp if e.dxftype() == "IMAGE"]
    assert len(imgs) == 1 and imgs[0].dxf.layer == sv.LAYER_UNDERLAY
    assert (tmp_path / "手画图" / "草图_自动描线.jpg").is_file()      # 底图跟 DXF 放一起


def test_underlay_can_be_turned_off(tmp_path):
    pytest.importorskip("cv2")
    import ezdxf

    src = tmp_path / "草图.jpg"
    _draw_sketch(src)
    path, _said, _ = sv.sketch_to_dxf(src, tmp_path / "out.dxf", params={"with_underlay": False})
    assert path
    assert not [e for e in ezdxf.readfile(path).modelspace() if e.dxftype() == "IMAGE"]


def test_blank_page_and_missing_file_say_so(tmp_path):
    pytest.importorskip("cv2")
    src = tmp_path / "白纸.jpg"
    _draw_sketch(src, blank=True)
    path, said, stats = sv.sketch_to_dxf(src, tmp_path / "out.dxf")
    assert path == "" and "没抽出" in said and stats.get("segments", 0) == 0
    path, said, _ = sv.sketch_to_dxf(tmp_path / "没有.jpg", tmp_path / "out.dxf")
    assert path == "" and "找不到原图" in said


def test_missing_opencv_is_reported_not_raised(monkeypatch, tmp_path):
    """没装 OpenCV：如实说、不崩（铁律 6）；2026-09-28 铁律 12 起不再指向打底出口。"""
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name in ("cv2",):
            raise ImportError("no cv2")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    src = tmp_path / "草图.jpg"
    src.write_bytes(b"\xff\xd8\xff")
    path, said, _ = sv.sketch_to_dxf(src, tmp_path / "out.dxf")
    assert path == "" and "OpenCV" in said and "自动描线用不了" in said
    assert "原图转描图底" not in said and "可以" not in said


# ---------------------------------------------------------------- 底图尺寸不许编（2026-09-13 审计）

def test_underlay_refuses_when_image_size_is_unreadable(tmp_path) -> None:
    """读不出图片尺寸就如实失败，**绝不拿 2000×1500 占位**。

    原先写的是 `except Exception: w_px, h_px = 2000, 1500`（注释「给个占位画幅」）。
    那是编数（铁律 3），而且同一个函数上面三行刚写着「这里不猜比例」。
    后果不是报错而是**假成功**：IMAGEDEF 与 IMAGE 都按假画幅写进 DXF，
    CAD 里底图与「自动描线」层对不上，返回的说明却还是「已生成」。
    pillow 不在 requirements.txt 里，所以这条路在真实部署里是可达的。
    """
    from bll.dwg.raster_underlay import write_underlay_dxf

    fake = tmp_path / "其实是文本.png"          # 后缀像图片，内容不是
    fake.write_text("这不是图片", encoding="utf-8")
    out = tmp_path / "底图.dxf"

    path, said = write_underlay_dxf(fake, out)
    assert path == "", "读不出尺寸时必须失败，不许生成一份画幅是编的 DXF"
    assert "读不出" in said and fake.name in said
    assert not out.exists(), "失败就不该留下半成品 DXF"
    assert "2000" not in said and "1500" not in said
