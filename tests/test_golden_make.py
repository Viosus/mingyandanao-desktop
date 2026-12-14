"""`tools/golden_make.py`：黄金集仿制（全是现造的假文件，不碰比对组的真单据）。

- 换字：长的先认、换上去的假字不会再被换；同一个真名写了两个假名就停。
- 临时信息里的价：单独出现的才换，19mm 的 19、6810 里的 68 不动。
- Excel：价列里的价换掉、受它影响的公式存着的值重算（存的值别丢——程序读的是它）、别的格子一个不动；字、表名换掉；
  作者清空；价不在换价表里、公式和存着的值对不上、表里嵌着图，都停下不出。
- 图：EXIF 去掉、图本身一个字节不动；框里涂掉；框出了图就停。
- 标准、本厂资料：价照表换、换过价的合计与定金不核；只管某家客户的规则页整页去掉、谁改的从哪来清空。
- 整套：清单的形状 `run_compare_groups` 认（输入跟着清单、本厂资料用仿制那一套）；核过的那一组重出一模一样才留着 true。
"""
from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import claude_backend as cb  # noqa: E402
import golden_make as gm  # noqa: E402
import measure_doc_fill as mdf  # noqa: E402
import run_compare_groups as rcg  # noqa: E402

REAL = "天津市真名玻璃有限公司"
FAKE = "天津市假名玻璃有限公司"


def test_swap_longest_first_and_no_chain():
    swap = gm.Swap([["真名", "甲"], [REAL, FAKE], ["甲", "乙"]])
    assert swap.text(f"{REAL}、真名、甲") == f"{FAKE}、甲、乙"         # 「真名」换成的「甲」没再变成「乙」
    assert swap.leaks(f"x{REAL}") == [REAL] and swap.leaks(FAKE) == []
    with pytest.raises(gm.Refused):
        gm.Swap([["真名", "甲"], ["真名", "丙"]])


def test_prices_in_a_sentence():
    prices = gm.price_map({"180": 195, "45.5": 50})
    assert gm.swap_prices_in_text("19mm超白钢化，180/平方米，副框45.5元/米，6810×1800", prices) == \
        "19mm超白钢化，195/平方米，副框50.0元/米，6810×1800"
    with pytest.raises(gm.Refused):
        gm.price_map({"180": 195, "195": 200})                         # 195 既是真价又是假价


def _xlsx(path: Path, *, cached: dict[str, float], creator: str = "某人 13900000000") -> Path:
    """现造一份带公式与存着的值的 Excel（openpyxl 写不了存着的值，写完往 XML 里补）。"""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "真名的表"
    ws.append(["部位", "宽", "高", "单价", "面积", "金额"])
    ws.append([f"{REAL}一层", 1000, 2000, 430, "=B2*C2/1000000", "=D2*E2"])
    ws.append(["二层", 1500, 2000, 560, "=B3*C3/1000000", "=D3*E3"])
    ws.append(["合计", None, None, None, "=SUM(E2:E3)", "=SUM(F2:F3)"])
    wb.properties.creator = creator
    wb.save(path)
    with zipfile.ZipFile(path) as zin:
        parts = {n: zin.read(n) for n in zin.namelist()}
    xml = parts["xl/worksheets/sheet1.xml"].decode("utf-8")
    for coord, value in cached.items():
        xml, n = re.subn(rf'(<c r="{coord}"[^>]*>)(<f>[^<]*</f>)(<v\s*/>|<v></v>)?', rf"\1\2<v>{value}</v>", xml)
        assert n == 1, coord
    parts["xl/worksheets/sheet1.xml"] = xml.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in parts.items():
            zout.writestr(name, data)
    return path


GOOD_CACHE = {"E2": 2, "F2": 860, "E3": 3, "F3": 1680, "E4": 5, "F4": 2540}


def test_xlsx_swaps_prices_recomputes_cached_values_and_leaves_the_rest(tmp_path):
    from openpyxl import load_workbook

    src = _xlsx(tmp_path / "源.xlsx", cached=GOOD_CACHE)
    dst = tmp_path / "出" / "假.xlsx"
    said = gm.fake_xlsx(src, dst, gm.Swap([[REAL, FAKE], ["真名", "假名"]]), {"真名的表": ["D"]},
                        gm.price_map({"430": 455, "560": 590}))
    assert said and "2 格价" in said[0]
    got = load_workbook(dst, data_only=True)["假名的表"]
    assert [got[c].value for c in ("D2", "D3", "F2", "F3", "F4")] == [455, 590, 910, 1770, 2680]
    assert [got[c].value for c in ("B2", "C2", "E2", "E4")] == [1000, 2000, 2, 5]     # 尺寸、面积一个不动
    assert got["A2"].value == f"{FAKE}一层"
    formulas = load_workbook(dst)["假名的表"]
    assert formulas["F2"].value == "=D2*E2"                                        # 公式照留
    with zipfile.ZipFile(dst) as zf:
        everything = "".join(zf.read(n).decode("utf-8", "replace") for n in zf.namelist())
    assert "13900000000" not in everything and REAL not in everything and "真名" not in everything
    assert gm.leak_lines([dst], gm.Swap([[REAL, FAKE], ["真名", "假名"]])) == []


def test_xlsx_refuses_what_it_cannot_fake(tmp_path):
    swap = gm.Swap([[REAL, FAKE]])
    src = _xlsx(tmp_path / "源.xlsx", cached=GOOD_CACHE)
    with pytest.raises(gm.Refused, match="560"):                                 # 价不在换价表里
        gm.fake_xlsx(src, tmp_path / "a.xlsx", swap, {"真名的表": ["D"]}, gm.price_map({"430": 455}))
    off = _xlsx(tmp_path / "错.xlsx", cached={**GOOD_CACHE, "F2": 999})
    with pytest.raises(gm.Refused, match="对不上"):                               # 算法和 Excel 存的对不上
        gm.fake_xlsx(off, tmp_path / "b.xlsx", swap, {"真名的表": ["D"]}, gm.price_map({"430": 455, "560": 590}))
    with zipfile.ZipFile(src, "a") as zf:
        zf.writestr("xl/media/image1.png", b"\x89PNG")
    with pytest.raises(gm.Refused, match="xl/media"):                            # 嵌着图：宁可不出
        gm.fake_xlsx(src, tmp_path / "c.xlsx", swap, {}, {})


def _jpeg_with_exif(secret: str) -> bytes:
    from PIL import Image

    img = Image.new("RGB", (40, 30), (120, 160, 200))
    exif = Image.Exif()
    exif[0x010E] = secret
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def test_image_metadata_goes_pixels_stay(tmp_path):
    import numpy as np
    from PIL import Image

    raw = _jpeg_with_exif("GPS-SECRET-123")
    assert b"GPS-SECRET-123" in raw
    clean = gm.strip_image_meta(raw)
    assert b"GPS-SECRET-123" not in clean
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(raw))), np.asarray(Image.open(io.BytesIO(clean))))
    with pytest.raises(gm.Refused):
        gm.strip_image_meta(b"GIF89a")


def test_image_box_is_painted_and_bounds_are_checked(tmp_path):
    from PIL import Image

    src = tmp_path / "图.jpg"
    src.write_bytes(_jpeg_with_exif("GPS-SECRET-123"))
    dst = tmp_path / "出.jpg"
    gm.fake_image(src, dst, [{"框": [0, 0, 20, 30], "底": "#000000"}])
    out = Image.open(dst).convert("RGB")
    assert out.size == (40, 30) and max(out.getpixel((5, 5))) < 30 and min(out.getpixel((35, 5))) > 100
    assert b"GPS-SECRET-123" not in dst.read_bytes()
    with pytest.raises(gm.Refused, match="出了图"):
        gm.fake_image(src, dst, [{"框": [0, 0, 50, 30]}])


def test_standard_prices_and_totals():
    expect = {"产物": [{"逐片": [{"编号": f"{REAL}-1", "高": 1, "宽": 2, "数量": 1, "单价": 430},
                                {"编号": "2", "高": 1, "宽": 2, "数量": 1, "单价": "空着"}],
                       "附加计费": [], "片数": 2, "合计金额": 860.0, "预付定金": 1000,
                       "抬头": {"需方": REAL, "项目名称": "空着"}}]}
    got = gm.fake_standard(expect, gm.Swap([[REAL, FAKE]]), gm.price_map({"430": 455}), "gx")["产物"][0]
    assert [r["单价"] for r in got["逐片"]] == [455, "空着"] and got["逐片"][0]["编号"] == f"{FAKE}-1"
    assert got["合计金额"] is None and got["预付定金"] is None and got["抬头"]["需方"] == FAKE
    assert got["片数"] == 2
    with pytest.raises(gm.Refused, match="430"):
        gm.fake_standard(expect, gm.Swap([[REAL, FAKE]]), {}, "gx")


def _profile(folder: Path) -> Path:
    import yaml

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "company.yaml").write_text(yaml.safe_dump({"server_id": "jxqc", "name": "真厂有限公司", "logo": "abc",
                                                         "erp": {"url": "https://erp.example"}},
                                                        allow_unicode=True), encoding="utf-8")
    pages = [{"id": "r1", "title": f"{REAL}的规矩", "body": "真厂有限公司 写法", "customer": "", "updated_by": "某员工（acc1）"},
             {"id": "r2", "title": "只管别家", "body": "报价 739 元", "customer": "别家有限公司", "updated_by": ""}]
    (folder / "pages.json").write_text(json.dumps({"taken_at": "x", "pages": pages}, ensure_ascii=False),
                                       encoding="utf-8")
    return folder


def test_materials_drop_keys_customers_and_who_changed_it(tmp_path):
    import yaml

    shared = {"去掉的键": ["logo", "erp"], "去掉的客户": ["别家有限公司"]}
    swap = gm.Swap([[REAL, FAKE], ["真厂有限公司", "假厂有限公司"]])
    gm.fake_materials(_profile(tmp_path / "源"), tmp_path / "出", swap, shared)
    company = yaml.safe_load((tmp_path / "出" / "company.yaml").read_text(encoding="utf-8"))
    assert company == {"server_id": "jxqc", "name": "假厂有限公司"}
    pages = json.loads((tmp_path / "出" / "pages.json").read_text(encoding="utf-8"))["pages"]
    assert [p["id"] for p in pages] == ["r1"] and pages[0]["updated_by"] == ""
    assert pages[0]["title"] == f"{FAKE}的规矩" and "真厂" not in pages[0]["body"]


def test_whole_set_round_trip(monkeypatch, tmp_path):
    """整套：比对组（现造）出一套黄金集 → run_compare_groups 认得、闸门在核过之后才放行、重出一模一样核过照留。"""
    from PIL import Image

    groups_dir = tmp_path / "比对组"
    (groups_dir / "组x").mkdir(parents=True)
    _xlsx(groups_dir / "组x" / f"{REAL}下单.xlsx", cached=GOOD_CACHE)
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(buf, format="PNG")
    (groups_dir / "组x" / "抬头.png").write_bytes(buf.getvalue())
    (groups_dir / "标准").mkdir()
    (groups_dir / "标准" / "gx.json").write_text(json.dumps({"产物": [{"逐片": [
        {"编号": f"{REAL}一层", "高": 2000, "宽": 1000, "数量": 1, "单价": 430}], "合计金额": 860.0,
        "抬头": {"需方": REAL}}]}, ensure_ascii=False), encoding="utf-8")
    spec = {"name": "组x", "layout": "contract", "inputs": [f"组x/{REAL}下单.xlsx", "组x/抬头.png"],
            "notes": "单价430", "human": ["组x/员工.xlsx"]}
    golden = tmp_path / "黄金集"
    (golden / "仿制表").mkdir(parents=True)
    (golden / "仿制表" / "共用.json").write_text(json.dumps(
        {"换字": [[REAL, FAKE], ["真名", "假名"], ["真厂有限公司", "假厂有限公司"]], "去掉的键": ["logo", "erp"],
         "去掉的客户": ["别家有限公司"]}, ensure_ascii=False), encoding="utf-8")
    table = {"键": "gold_gx", "名字": "黄金·x", "类别": ["Excel"], "换价": {"430": 455, "560": 590},
             "价列": {f"组x/{REAL}下单.xlsx": {"真名的表": ["D"]}}, "图": {"组x/抬头.png": [{"框": [0, 0, 20, 10]}]}}
    (golden / "仿制表" / "gx.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(rcg, "GROUP_DIR", groups_dir)
    monkeypatch.setattr(rcg, "load_groups", lambda *a, **k: {"gx": dict(spec)})
    monkeypatch.setattr(mdf, "TEST_PROFILE_DIR", _profile(tmp_path / "测试用本厂资料"))

    assert gm.build(golden=golden) == 0
    manifest = golden / "清单.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    item = data["groups"]["gold_gx"]
    assert item["inputs"] == [f"gold_gx/{FAKE}下单.xlsx", "gold_gx/抬头.png"] and item["human"] == []
    assert item["notes"] == "单价455" and item["仿制核过"] is False and data["本厂资料核过"] is False
    assert (golden / "标准" / "gold_gx.json").is_file() and (golden / "待核.md").is_file()

    monkeypatch.undo()                                     # 下面照真的 load_groups 读黄金集那份清单
    loaded = rcg.load_groups(manifest)["gold_gx"]
    assert rcg.input_dir(loaded) == golden and loaded["expect"][0]["逐片"][0]["单价"] == 455
    assert rcg.golden_materials(loaded)[0] == golden / "本厂资料" / "company.yaml"
    assert "核过" in cb.golden_only(manifest, golden, rcg.load_groups(manifest))

    data["groups"]["gold_gx"]["仿制核过"] = True
    data["本厂资料核过"] = True
    manifest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert cb.golden_only(manifest, golden, rcg.load_groups(manifest)) == ""

    monkeypatch.setattr(rcg, "GROUP_DIR", groups_dir)
    monkeypatch.setattr(rcg, "load_groups", lambda *a, **k: {"gx": dict(spec)})
    monkeypatch.setattr(mdf, "TEST_PROFILE_DIR", tmp_path / "测试用本厂资料")
    assert gm.build(golden=golden) == 0                                       # 一模一样重出：核过照留
    again = json.loads(manifest.read_text(encoding="utf-8"))
    assert again["groups"]["gold_gx"]["仿制核过"] is True and again["本厂资料核过"] is True
    table["图"]["组x/抬头.png"] = [{"框": [0, 0, 20, 12], "底": "#000000"}]
    (golden / "仿制表" / "gx.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    assert gm.build(golden=golden) == 0                                       # 出来的变了：退回没核过
    assert json.loads(manifest.read_text(encoding="utf-8"))["groups"]["gold_gx"]["仿制核过"] is False


def test_a_real_name_left_anywhere_stops_the_whole_set(monkeypatch, tmp_path, capsys):
    groups_dir = tmp_path / "比对组"
    (groups_dir / "组x").mkdir(parents=True)
    _xlsx(groups_dir / "组x" / "下单.xlsx", cached=GOOD_CACHE)
    golden = tmp_path / "黄金集"
    (golden / "仿制表").mkdir(parents=True)
    (golden / "仿制表" / "共用.json").write_text(json.dumps({"换字": [["真厂有限公司", "假厂有限公司"]]},
                                                         ensure_ascii=False), encoding="utf-8")
    # 这一组另加的换字里有「真名」（表名带着它）；假装 Excel 那一步漏换了，漏网检查要拦下整套
    (golden / "仿制表" / "gx.json").write_text(json.dumps({"键": "gold_gx", "换字": [["真名", "假名"]]},
                                                       ensure_ascii=False), encoding="utf-8")
    spec = {"inputs": ["组x/下单.xlsx"], "notes": ""}
    monkeypatch.setattr(rcg, "GROUP_DIR", groups_dir)
    monkeypatch.setattr(rcg, "load_groups", lambda *a, **k: {"gx": dict(spec)})
    monkeypatch.setattr(mdf, "TEST_PROFILE_DIR", _profile(tmp_path / "测试用本厂资料"))
    monkeypatch.setattr(gm.Swap, "xml", lambda self, s: s)                       # 假装 Excel 那一步漏换了
    assert gm.build(golden=golden) == 1
    assert "还有真名" in capsys.readouterr().out and not (golden / "清单.json").exists()
