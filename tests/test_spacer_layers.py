"""「9mm铝条氩气」不是玻璃：中空层的判据只此一份（2026-12-07）。

用户原话：「9mm的铝条氩气被识别成了单片玻璃，要知道不是所有带mm的都是玻璃」。原先几处各写一份：
报价拆层（`quote_core.layers.parse_layers`）、加工要求的叫法（`req_assemble.kind_label`）、数几片几腔与膜面
（`sheet_facts.structure_label` / `lowe_face` / `has_gap_layer`）、录 ERP 认层（`erp_api.match`）只认「数字 + A / Ar」，
带铝条、暖边、氩气字样的都当成一片玻璃。现在都调 `quote_core.glass_name.is_spacer_segment`（2026-12-08 起切层、认层只经统一拆层器，见 tests/test_glass_name.py）。
"""

from __future__ import annotations

import pytest

from bll.erp_api import match as erp_match
from bll.erp_api.new_product import kind_of
from bll.formats import req_assemble
from bll.formats import sheet_facts as sf
from bll.quote_core.glass_name import is_spacer_segment
from bll.quote_core.layers import parse_layers
from tests.every_row import every_row

SPACERS = ["9mm铝条氩气", "9A", "9Ar", "9ar", "12mm暖边", "12Ar暖边(结)", "16A黑铝(结)", "9mm中空", "12mm铝隔条",
           "12空气", "12 mm A"]
GLASS = ["6mm超白钢化", "8mm超白双银Low-E钢化", "10mm白玻", "6超白钢化(充氩气)", "15mm超白钢化均质"]
FILMS = ["1.52PVB", "2.28SGP(透明)", "0.76胶片"]


@every_row("seg", SPACERS)
def test_spacer_segments_are_spacers(seg) -> None:
    assert is_spacer_segment(seg), seg
    assert erp_match.is_gas(seg), seg
    assert kind_of(seg) == "中空", seg


@every_row("seg", GLASS + FILMS)
def test_glass_and_films_are_not_spacers(seg) -> None:
    assert not is_spacer_segment(seg), seg
    assert not erp_match.is_gas(seg), seg


def test_the_insulating_word_on_a_whole_name_is_not_a_layer() -> None:
    assert not is_spacer_segment("6mm中空玻璃")


def test_the_user_case_reads_as_insulated_glass_everywhere() -> None:
    cfg = "6mm超白钢化+9mm铝条氩气+6mm超白钢化"
    layers = parse_layers(cfg)
    assert len(layers.panes) == 2 and len(layers.spacers) == 1, layers
    assert layers.spacers[0].mm == 9 and layers.spacers[0].gas == "Ar"
    assert req_assemble.kind_label(cfg) == "中空玻璃"
    assert sf.has_gap_layer(cfg)
    panes = sf.glass_layers(cfg)
    assert panes is not None and len(panes) == 2


def test_three_panes_two_cavities_written_in_words() -> None:
    cfg = "6mm超白钢化+9mm铝条氩气+6mm超白钢化+12mm暖边+6mm超白钢化"
    assert sf.structure_label(cfg) == "三玻两腔"
    assert req_assemble.kind_label(cfg) == "三玻两腔中空玻璃"


def test_low_e_face_counts_the_word_spacer_as_a_cavity() -> None:
    # 外片镀膜朝中空层：第二面；原先「9mm铝条氩气」被当成一片玻璃，算不出
    assert sf.lowe_face("6mm超白双银Low-E钢化+9mm铝条氩气+6mm超白钢化") == 2


def test_erp_glue_depth_applies_to_a_word_spacer() -> None:
    assert erp_match.glue_applies("6mm超白钢化+9mm铝条氩气+6mm超白钢化", "12")
    assert not erp_match.glue_applies("6mm超白钢化", "12")
