"""读图认知词典（用户反馈第 16 条）：pending/confirmed 闭环 + survey 不猜。

一条历史包袱必须锁死：**read_hints.status 的建表默认值是 'confirmed'**
（真库的表已按此建出，改不了默认值）。写入口必须显式传 status——省了参数的话
AI 提议的条目会静默变已确认、直接进读图提示词，等于没人把关。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.readhints import library  # noqa: E402
from bll.readhints.survey import SurveyResult, record_survey, survey_dxf  # noqa: E402
from bll.store import db  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


# ---------------------------------------------------------------- 闭环

def test_add_defaults_to_pending_not_the_table_default(conn) -> None:
    """写入口不传 status 时必须落 pending——建表默认值是 confirmed，这是陷阱。"""
    library.add_hint(conn, "layer", "!ZN3-玻璃幕墙-4", "玻璃轮廓层")
    assert conn.execute("SELECT status FROM read_hints").fetchone()[0] == "pending"


def test_meaningless_entry_is_always_pending(conn) -> None:
    """没有含义的条目就算传 confirmed 也不许直接生效。"""
    library.add_hint(conn, "layer", "PUB_DIM", "", status="confirmed")
    assert conn.execute("SELECT status FROM read_hints").fetchone()[0] == "pending"


def test_duplicate_counts(conn) -> None:
    library.add_hint(conn, "layer", "PUB_DIM", "标注层")
    created, said = library.add_hint(conn, "layer", "PUB_DIM", "别的")
    assert not created and "记过了" in said
    assert conn.execute("SELECT COUNT(*) FROM read_hints").fetchone()[0] == 1
    assert conn.execute("SELECT seen_count FROM read_hints").fetchone()[0] == 2


def test_cannot_confirm_without_meaning(conn) -> None:
    """确认一条「不知道是什么」毫无意义——闸门拦下并点名编号。"""
    library.add_hint(conn, "layer", "神秘层", "")
    hid = conn.execute("SELECT id FROM read_hints").fetchone()[0]
    said = library.confirm_hints(conn, [hid])
    assert "先写清" in said
    assert conn.execute("SELECT status FROM read_hints").fetchone()[0] == "pending"


def test_confirm_and_prompt_block(conn) -> None:
    library.add_hint(conn, "layer", "!ZN3-玻璃幕墙-4", "玻璃轮廓层")
    library.add_hint(conn, "prefix", "外视面", "看图方向:从室外往里看")
    ids = [r[0] for r in conn.execute("SELECT id FROM read_hints")]
    said = library.confirm_hints(conn, ids)
    assert "已确认 2 条" in said

    block = library.hints_prompt_block(conn)
    assert "玻璃轮廓层" in block and "外视面" in block
    assert "本厂图纸的私有约定" in block


def test_pending_never_reaches_the_prompt(conn) -> None:
    library.add_hint(conn, "layer", "未确认层", "某种含义")
    assert library.hints_prompt_block(conn) == ""


def test_update_falls_back_to_pending(conn) -> None:
    library.add_hint(conn, "layer", "X", "旧含义")
    hid = conn.execute("SELECT id FROM read_hints").fetchone()[0]
    library.confirm_hints(conn, [hid])
    library.update_hint(conn, hid, meaning="新含义")
    assert conn.execute("SELECT status FROM read_hints").fetchone()[0] == "pending"


def test_unknown_hint_type_is_rejected(conn) -> None:
    created, said = library.add_hint(conn, "shape", "圆圈", "孔位")
    assert not created and "不是有效的类型" in said


# ---------------------------------------------------------------- survey

def test_survey_refuses_non_dxf(conn, tmp_path) -> None:
    p = tmp_path / "图.dwg"
    p.write_bytes(b"AC1032xxxx")
    r = survey_dxf(conn, p)
    assert not r.items and "另存为 DXF" in r.note      # 图纸页已裁（2026-09-05），指路改成用 CAD 转


def test_survey_reports_missing_file(conn, tmp_path) -> None:
    r = survey_dxf(conn, tmp_path / "没有.dxf")
    assert "找不到文件" in r.note


def test_survey_lists_unknown_layers_without_guessing(conn, tmp_path) -> None:
    """survey 只说「没见过」，**绝不给未知层编含义**（铁律 3）。"""
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new("R2010")
    doc.layers.add("!ZN3-玻璃幕墙-4")
    doc.layers.add("PUB_DIM")
    msp = doc.modelspace()
    msp.add_line((0, 0), (10, 0), dxfattribs={"layer": "!ZN3-玻璃幕墙-4"})
    p = tmp_path / "客户图.dxf"
    doc.saveas(str(p))

    library.add_hint(conn, "layer", "PUB_DIM", "标注层", status="confirmed")
    library.confirm_hints(conn, [conn.execute(
        "SELECT id FROM read_hints").fetchone()[0]])

    r = survey_dxf(conn, p)
    by_name = {i.pattern: i for i in r.items}
    assert by_name["PUB_DIM"].known and by_name["PUB_DIM"].meaning == "标注层"
    unknown = by_name["!ZN3-玻璃幕墙-4"]
    assert not unknown.known and unknown.meaning == "", "给未知层编了含义"
    assert unknown.count == 1          # 挂了 1 条线
    assert "还没教过系统" in r.note


def test_record_survey_lands_pending(conn, tmp_path) -> None:
    r = SurveyResult(source_file="D:/图/x.dxf")
    from bll.readhints.survey import SurveyItem

    r.items = [SurveyItem(hint_type="layer", pattern="神秘层", known=False)]
    said = record_survey(conn, r)
    assert "1 个未知项" in said
    row = conn.execute("SELECT status, source_ref FROM read_hints").fetchone()
    assert row["status"] == "pending"
    assert "survey" in row["source_ref"]


def test_negative_color_layer_gets_the_off_note(conn, tmp_path) -> None:
    """负色号 = 图层被关闭（DXF 规范），note 要说清——这不是猜测。"""
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new("R2010")
    layer = doc.layers.add("关掉的层")
    layer.off()          # ezdxf 用负色号表示 off
    p = tmp_path / "带关闭层.dxf"
    doc.saveas(str(p))
    r = survey_dxf(conn, p)
    target = next(i for i in r.items if i.pattern == "关掉的层")
    assert "关闭" in target.note


# ---------------------------------------------------------------- AI 提议路径

def test_ai_tool_is_registered_as_write_operation() -> None:
    from bll.ai.tools import TOOLS

    spec = TOOLS["read_hint_propose"]
    assert spec.readonly is False, "读图提议是写操作，必须过确认卡片"
    assert spec.needs_ctx is True


def test_scan_prompt_carries_confirmed_hints(conn) -> None:
    """确认过的读图认知要拼进识别提示词——教过一次下次就认识。"""
    from bll.parsers.scan_material import _prompt

    library.add_hint(conn, "prefix", "高度（H）", "这一列是高度尺寸",
                     status="confirmed")
    library.confirm_hints(conn, [conn.execute(
        "SELECT id FROM read_hints").fetchone()[0]])
    prompt = _prompt(conn)
    assert "高度（H）" in prompt and "这一列是高度尺寸" in prompt
