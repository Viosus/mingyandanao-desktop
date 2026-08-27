"""备注拆行与前缀归一的单元测试（口径见 bll/remarks/split.py 文件头）。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.remarks.split import merge_wrapped_lines, parse_process_flow, split_remark_block


def test_split_basic_prefixes() -> None:
    text = "切割：使用同厂家同批次原片；\n磨边：精磨四边；\n包装：铁架、裸片"
    entries = split_remark_block(text)
    assert [e.process for e in entries] == ["切割", "磨边", "包装"]
    assert entries[0].text == "使用同厂家同批次原片；"


def test_alias_normalization() -> None:
    text = "夹胶：2.28PVB透明胶片；\n镀膜：膜系XDTN0080\n成品标签：贴在室外面；\n注意：出口订单注意质量"
    entries = split_remark_block(text)
    assert [e.process for e in entries] == ["夹层", "膜系", "标签", "注"]
    assert entries[0].process_raw == "夹胶"


def test_global_line_without_prefix() -> None:
    text = "双银膜系为XDTN0080，单银膜系为XETN0080；\n钢化：打\"CCC\"标+代码；"
    entries = split_remark_block(text)
    assert entries[0].process == ""
    assert "双银膜系" in entries[0].text
    assert entries[1].process == "钢化"


def test_pause_mark_prefix() -> None:
    """「打孔、挖缺见图纸」：顿号写法也开新条，正文保留全句。"""
    entries = split_remark_block("打孔、挖缺见图纸，从室外往室内孔直径依次为54mm、50mm")
    assert entries[0].process == "打孔"
    assert entries[0].text.startswith("打孔、挖缺见图纸")


def test_merge_wrapped_lines_continuation() -> None:
    """硬换行续行拼回上一条：不以已知前缀开头的行是续行。"""
    lines = [
        "钢化：打\"CCC\"标+代码；镀膜玻璃\"CCC\"标面为镀膜面，下片及其他操作中必须戴手套，标",
        "签贴在非镀膜面，镀膜玻璃禁止使用软木垫。",
        "包装：木箱包装",
    ]
    merged = merge_wrapped_lines(lines)
    assert merged.count("\n") == 1
    first, second = merged.splitlines()
    assert first.endswith("标签贴在非镀膜面，镀膜玻璃禁止使用软木垫。")
    assert second == "包装：木箱包装"


def test_parse_process_flow() -> None:
    assert parse_process_flow("切割,磨边,打孔,钢化,包装") == ["切割", "磨边", "打孔", "钢化", "包装"]
    assert parse_process_flow("") == []
