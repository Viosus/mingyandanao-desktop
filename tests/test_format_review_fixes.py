"""2026-09-16 对抗式复核（20 个 agent，五维度实跑 + 逐条怀疑者驳斥）查出来的那几条。

复核跑的是格式页那四笔（386b58e / 55aa8d6 / 136c3ea / f7ea661）。七条 blocker 里
六条在这份用例里逐条锁着（第七条「第二个框选了就被弹回不指定」锁在
`test_format_convert_boxes_offscreen.py`）。

**它们的共同点：全套测试是绿的、离屏自检是过的，而功能在真实输入上是坏的。**
所以这份用例一条都别删——每一条都对应一次「按钮亮着点下去没反应」或「界面上挂着假话」。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SAMPLES = ROOT / "samples"


def _sample(name: str) -> Path:
    p = SAMPLES / name
    if not p.is_file():
        pytest.skip("samples/ 不在（真实客户数据，不进 git）")
    return p


# ------------------------------------------------ ① 中文文本超过 8KB 被判成「认不出」

def test_long_chinese_text_is_still_text(tmp_path) -> None:
    """判档只看开头 8192 字节，切点落在汉字中间时整份解码失败 → kind='unknown'。

    实测：同一份中文说明造 24 份（前面垫 0~23 个空格），UTF-8 有 16 份、GBK 有 12 份
    会被说成「认不出这是什么文件……也不是能读的文本」——对一份普普通通的 txt 说假话，
    而且格式页五条转换全部拦住（铁律 3/6）。
    """
    from bll.formats.sniff import sniff

    line = "加工要求：客户提供已切磨打孔好的原片和胶片，破损自负；钢化打客户自带标；均质处理。\n"
    body = line * 400
    for enc in ("utf-8", "gbk"):
        for pad in range(24):
            p = tmp_path / f"说明_{enc}_{pad}.txt"
            p.write_bytes((" " * pad + body).encode(enc))
            assert sniff(p).kind == "text", f"{enc} 垫 {pad} 个空格时判成了 {sniff(p).kind}"


def test_a_short_binary_scrap_is_still_not_text(tmp_path) -> None:
    """**别把闸门放太松**：只有真的切过（文件大于 8192 字节）才容忍末尾残字。
    没切过还解不出，那就真不是文本——4 字节的 OLE2 残片一容忍就会被当成文本。"""
    from bll.formats.sniff import sniff

    p = tmp_path / "残片.bin"
    p.write_bytes(b"\xd0\xcf\x11\xe0")
    assert sniff(p).kind != "text"


# ------------------------------------------------ ② 判得出是 Excel、读那一步还按后缀

def test_a_renamed_spreadsheet_is_actually_read(tmp_path) -> None:
    """用户原话「不要让后缀影响功能」。判档 2026-09-16 改成看内容了，**读的那一侧没跟着改**：
    `read_grids` 仍然 `p.suffix.lower()`，于是改名 / 没有后缀的 xls 判得出、读出来是 0 张表，
    note 还说它「是不是网页伪装的假 Excel」——对一份完好的 BIFF8 说假话。
    云端取回的文件按 oss_key 命名，天然没有原后缀，不是只有手工改名才撞得上。
    """
    import shutil

    from bll.formats.content import read_content

    src = _sample("26.8.13山东冠鲁歇甲城料单带单价.xls")
    base = read_content(src)
    assert base.ok and base.grids
    for name in ("料单.txt", "料单", "料单.dat"):
        p = tmp_path / name
        shutil.copyfile(src, p)
        got = read_content(p)
        assert got.ok, f"{name}: {got.note}"
        assert len(got.grids) == len(base.grids)
        assert len(got.text) == len(base.text)


def test_a_renamed_xlsx_is_read_too(tmp_path) -> None:
    """xlsx 那一支还多一道闸门：**openpyxl 自己也按后缀拦**
    （InvalidFileException: does not support .dat）。交给它一个文件对象就不拦了。"""
    from openpyxl import Workbook

    from bll.formats.content import read_content

    wb = Workbook()
    wb.active.append(["编号", "宽"])
    wb.active.append(["A1", 1000])
    src = tmp_path / "真的是.xlsx"
    wb.save(src)
    (tmp_path / "东西.dat").write_bytes(src.read_bytes())
    got = read_content(tmp_path / "东西.dat")
    assert got.ok and got.grids, got.note


def test_the_drop_path_does_not_refuse_on_suffix(tmp_path) -> None:
    """落框那条路（格式页 → sheet_scan）也有一道后缀闸门，说的是
    「.txt 不是 Excel 表格，这条路只认 .xls / .xlsx」——与同一页刚做完的内容判档自相矛盾。"""
    import shutil

    from bll.parsers.sheet_scan import read_sheet_table

    src = _sample("26.8.13山东冠鲁歇甲城料单带单价.xls")
    p = tmp_path / "料单.txt"
    shutil.copyfile(src, p)
    table = read_sheet_table(p)
    assert table.rows, table.note


# ------------------------------------------------ ③ 定金 / 余款没和合计对账

def _form(payload: dict):
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content

    real = client.chat
    client.chat = lambda messages, **kw: ChatResult(
        content=json.dumps(payload, ensure_ascii=False), finish_reason="stop")
    try:
        return fill_doc_form(Content(ok=True, text="合计 93395.15", note="假原文",
                                     kind="pdf_text"), "contract")
    finally:
        client.chat = real


_ITEM = {"product_config": "A", "glass_no": "1", "height_mm": 100, "width_mm": 100,
         "qty": 1, "area_m2": 1.0, "unit_price": 610, "amount": 93395.15}


def test_balance_is_computed_not_taken_from_the_model() -> None:
    """真实合同上「预付定金: 0.00  提(送)货前应结算货款： 93395.15」并排写在一行，
    串格是最常见的一种读错。串了之后合同纸面上「合计 93395.15 / 定金 19000 /
    应结算 93395.15」当着客户的面加不平，而在此之前 flags 一个字都不说（铁律 2）。"""
    r = _form({"customer": "金昌达", "items": [_ITEM], "total_qty": 1, "total_area": 1.0,
               "total_amount": 93395.15, "deposit": 19000, "balance": 93395.15})
    assert r.data["balance"] == pytest.approx(74395.15)
    assert any("应结算货款对不上" in f for f in r.flags)


def test_money_is_left_blank_when_the_total_is_unknown() -> None:
    """合计算不出时两个钱一并留空——合计空着而余款印着，比两格都空更容易被当成真数（铁律 3）。"""
    bad = dict(_ITEM)
    bad["amount"] = None
    r = _form({"customer": "金昌达", "items": [bad], "total_qty": 1, "total_area": 1.0,
               "total_amount": 93395.15, "deposit": 19000, "balance": 74395.15})
    assert r.data["total_amount"] is None
    assert r.data["deposit"] is None and r.data["balance"] is None


# ------------------------------------------------ ④ 新增配置段在升级机器上读不到

def test_layouts_and_thinking_have_code_level_defaults(monkeypatch) -> None:
    """厂里机器的 `config/formats.yaml` 是**装机那天**铺出来的，之后覆盖安装原样保留，
    而 `bll/config` 命中第一份就整份返回、不与模板合并。于是新版新增的段在升级机器上
    一行都读不到：「导出 Excel 的格式」整个消失（只剩不指定）、思考链照旧开着（211 秒回来了），
    **而且一句话都不说**。同 CLAUDE.md 记的 material-dup 缺省严重度，是同一个坑第二次。
    """
    import bll.config as cfg_mod
    import bll.formats.ai_convert as conv
    import bll.formats.ai_form as form
    from bll.formats import excel_layouts

    old = {"model": {"text": "qwen3.8-flash"}}          # 0.6.12 那版的 formats.yaml
    # `excel_layouts._declared` 每次现取 `bll.config.load_formats_config`（函数里 import），换就换那一份。
    # 原先换的是 `excel_layouts.load_formats_config`——模块里根本没有这个名字，`raising=False` 让它
    # 静默没生效，`_declared` 读到的一直是新模板，这条用例对「版式」那一半从没验过（2026-10-04 查出，
    # 同 `test_drawings_any` 换 `_cache_dir` 那一回）。三处都不再写 `raising=False`：名字再换错当场红
    monkeypatch.setattr(cfg_mod, "load_formats_config", lambda: old)
    monkeypatch.setattr(conv, "load_formats_config", lambda: old)
    monkeypatch.setattr(form, "load_formats_config", lambda: old)
    assert "excel_layouts" not in cfg_mod.load_formats_config(), "前提：升级机器上那一段读不到"
    keys = [row["key"] for row in excel_layouts._declared()]      # noqa: SLF001
    assert {"order", "contract", "detail"} <= set(keys)
    assert conv._thinking() is False                              # noqa: SLF001
    assert form._thinking() is False                              # noqa: SLF001


# ------------------------------------------------ ⑤ 整份直发却说「后面几页没进来」

def test_direct_pdf_does_not_claim_pages_are_missing(tmp_path) -> None:
    """整份 70 页都挂给模型了，产物上一行刚说完「整份交给 qwen 自己认」，
    下一行却说「第 61 页往后没有进来」——两行自相矛盾，后一句是假话，
    人会照着去拆 PDF 重跑，或者手工补录已经在里面的那几页。"""
    from PIL import Image

    from bll.formats.content import read_content

    pages = [Image.new("RGB", (240, 340), "white") for _ in range(70)]
    p = tmp_path / "扫描件70页.pdf"
    pages[0].save(p, save_all=True, append_images=pages[1:])
    got = read_content(p)
    assert got.raw_pdf is not None, "70 页在直发上限内，应该整份直发"
    assert not got.truncated
    assert not any("没有进来" in f for f in got.flags), got.flags


# ------------------------------------------------ ⑥ 钱的提示（2026-10-15 起不再接在结果后面）

def test_flags_stay_in_the_plan_and_out_of_the_result_line(tmp_path) -> None:
    """原先这里锁「钱的提示排最前、不许被省略号吃掉」（`_money_first`）。2026-10-15 用户：界面上不留提醒
    ——结果只说一句，flags 一条都不拼上去（`_money_first` 随之删了）；flags 本身照旧生成在 plan 里。"""
    from bll.formats import any_export
    from bll.formats.ai_form import FormResult
    from bll.formats.any_export import DocPlan, render_plan

    assert not hasattr(any_export, "_money_first")
    flags = ["这份 PDF 上划出了 1 张表", "有行没读出数量", "提货方式认不出来",
             "合计金额对不上：原文写的是 93395.15，逐行加出来是 85657.18"]
    form = FormResult(ok=True, data={"customer": "甲", "items": []}, values={"customer": "甲"})
    plan = DocPlan(layout_key="statement", title="对账单（带序号）", form=form, ok=True, flags=list(flags))
    path, said = render_plan(plan, out_path=tmp_path / "对账单.xlsx")
    assert path, said
    assert said.startswith("已按《对账单（带序号）》的版式出好：")
    assert "合计金额对不上" not in said and "要注意的" not in said, said
    assert plan.flags == flags, "flags 照旧生成，一条都不少"
