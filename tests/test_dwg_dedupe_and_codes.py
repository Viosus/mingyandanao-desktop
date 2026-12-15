"""单行文字的 AutoCAD 格式码（B8）。

用户还没报，是 2026-08-29 查第 19 条时顺带查出来的：

- **TEXT 的格式码没剥**：MTEXT 走 `plain_text()` 剥了，单行 TEXT 没有那个方法。
  真实客户图纸 1936 条文字里 132 条带 `%%u`，会混进配置文字污染厚度指纹匹配。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.dwg.dxf_reader import strip_text_codes  # noqa: E402
from tests.every_row import every_row


# ---------------------------------------------------------------- B8 格式码

@every_row(("raw", "want"), [
    ("%%u外视面%%u", "外视面"),          # 下划线开关：排版记号，去掉
    ("%%o上划线%%o", "上划线"),
    ("%%k删除线%%k", "删除线"),
    ("宽度 1200%%p2", "宽度 1200±2"),    # ± 是替换不是删除
    ("角度 45%%d", "角度 45°"),
    ("孔径 %%c12", "孔径 Ø12"),
    ("进度 80%%%", "进度 80%"),          # `%%%` 是转义出来的百分号
    ("%%%c", "%c"),                      # 转义百分号后面正好跟 c，不许当成 %%c
    ("%%U大写也认", "大写也认"),
    ("纯文字没有码", "纯文字没有码"),
    ("%%z 认不出的码", "%%z 认不出的码"),   # 留着让人看见，不悄悄吞
])
def test_strip_text_codes(raw: str, want: str) -> None:
    assert strip_text_codes(raw) == want


def test_symbol_table_comes_from_ezdxf() -> None:
    """符号表取 ezdxf 自己那份，别抄——抄了就有第二个真值源。

    MTEXT 走 `plain_text()` 用的就是这张表，两条链路必须给出同一个字。
    """
    from ezdxf.lldxf.const import SPECIAL_CHAR_ENCODING

    for code, letter in SPECIAL_CHAR_ENCODING.items():
        assert strip_text_codes(f"X%%{code}Y") == f"X{letter}Y"


def test_dxf_reader_strips_codes_end_to_end(tmp_path) -> None:
    """真写一个 DXF 再读回来——TEXT 与 ATTRIB 两条路都要剥干净。"""
    ezdxf = pytest.importorskip("ezdxf")
    from bll.dwg.dxf_reader import read_dxf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_text("%%u外视面%%u").set_placement((0, 0))
    msp.add_mtext("对照用的 MTEXT").set_location((0, 10))
    path = tmp_path / "带格式码.dxf"
    doc.saveas(str(path))

    out = read_dxf(path)
    texts = [t.text for t in out.texts]
    assert "外视面" in texts
    assert not any("%%" in t for t in texts), f"还有没剥干净的：{texts}"
