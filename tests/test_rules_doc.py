"""旧格式「转换规则」的解析器（`bll/formats/rules_doc.py`）。

2026-09-30 起转换规则并进了 AI 规则库，规则窗撤掉，这个解析器只剩一个用处：
**迁移**——把各台机器上那份旧的 `prompt_doc_format.md` 拆成一条条交成提议
（`bll/knowledge/migrate_rules.py`）。拆错一条，迁过去的就是半条规则，所以「往返无损」与
「按人看到的样子切条」这两条照旧钉着。仓库里的那份模板已经删了，用下面这份照原样抄的样本。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

#: 旧模板的样子（2026-09-28 那一版的 common 与 order 两节，照原样抄的片段）
SAMPLE = """# 单据格式细节（喂给 qwen 的知识库）

写法约定（改这份文件的人看）。

---

## common 每种单据都适用

一、需方和项目名称是两样东西，别混。

- `customer`（需方）= 下这一单的**那家公司的全称**。
- 两者分不清就把它填进 `project_name`、`customer` 填 null。

一之二、需方常常只写在**红色印章**上。

- 章糊了、认不出是哪家，`customer` 仍然填 null。

二、日期一律写成「2026 年 09月 18日」这个样子。

- 年份四位；月和日不足两位的前面补 0。

三、玻璃配置（`product_config`）写全称，不照抄简写。

四、`requirements`（加工要求）怎么排。

- **编号那几条只给玻璃工艺**。

五、`delivery_mode`（提货方式）只在原文明确说了才回答。

六、`delivery_date`（交货时间）原件没写就填 null，**不要自己往后数日子**。

## order 订单

- 这张表的最右栏标题写的是「备注」不是「加工要求」，
  照 common 第四条排。
- 表尾的「业务经理」「制单人」原件上有就抄，没有填 null。
"""


# ---------------------------------------------------------------- 往返

def test_the_sample_survives_a_round_trip_byte_for_byte() -> None:
    """**最要紧的一条**：拆开再拼回去，与原文逐字相同。"""
    from bll.formats import rules_doc

    assert rules_doc.build(rules_doc.parse(SAMPLE)) == SAMPLE


@pytest.mark.parametrize("text", [
    "",
    "只有开头，没有任何一节\n",
    "# 抬头\n\n## common 通用\n\n一、第一条。\n- 细则\n\n二、第二条。\n",
    "## order 订单\n\n- 一条\n- 又一条\n  续行\n",
    "## a 甲\n## b 乙\n",                      # 空节紧挨着
    "## common 通用\n\n没有序号也没有条目符号的一段话\n",
    "## a 甲\r\n\r\n- 一条\r\n",               # CRLF：行尾会归一，内容一个字不许少
    "## a 甲\n\n- 一条",                       # 末尾没换行
    "## a 甲\n\n\n\n- 一条\n\n\n",             # 末尾一堆空行
    "﻿# 抬头\n\n## a 甲\n\n- 一条\n",      # BOM
    "  - 缩进的不算顶格条目\n",
    "## a 甲\n\n十一、第十一条。\n十二、第十二条。\n",
])
def test_odd_shapes_keep_every_line_of_content(text) -> None:
    """**准确的不变量**：每一行的内容逐字保留、顺序不变。

    行尾风格（CRLF → LF）与文件末尾的空白会归一——那是 `splitlines` / `join` 的性质，
    只动空白、不动内容。**别把这条说成「逐字相同」**：说了没做到的话比没说更糟。
    """
    from bll.formats import rules_doc

    got = rules_doc.build(rules_doc.parse(text))
    assert got.replace("\r\n", "\n").rstrip("\n") == text.replace("\r\n", "\n").rstrip("\n"), \
        (repr(text), repr(got))


def test_a_second_pass_changes_nothing_more() -> None:
    """归一只发生一次——跑第二遍必须一个字符都不再动，否则反复开关会把文件磨没。"""
    from bll.formats import rules_doc

    for text in ("## a 甲\r\n\r\n- 一条\r\n", "## a 甲\n\n- 一条", "## a 甲\n\n- 一条\n\n\n"):
        once = rules_doc.build(rules_doc.parse(text))
        assert rules_doc.build(rules_doc.parse(once)) == once, repr(once)


def test_entries_are_split_the_way_a_person_reads_them() -> None:
    """一节里有中文序号就**只按序号切**——序号下面那几个 `- ` 是这一条的细则，
    不该各自成条（人在文件里看到的就是「一、二、三」）。"""
    from bll.formats import rules_doc

    doc = rules_doc.parse(SAMPLE)
    common = doc.section("common")
    assert common is not None
    assert len(common.entries) == 7, [e.label for e in common.entries]
    assert common.entries[0].label.startswith("一、")
    assert "- `customer`" in common.entries[0].text, "序号下面的细则要跟着这一条走"

    order = doc.section("order")          # 这一节没有中文序号，按顶格的 `- ` 切
    assert order is not None and len(order.entries) == 2


def test_the_ordinals_in_the_text_are_never_renumbered() -> None:
    """**不替人重排序号**：正文里有「按上面第四条排好」「照 common 第四条排」这种
    互相指路的说法，删一条就把序号顺下来，会把那些指路悄悄指到别的条上。"""
    from bll.formats import rules_doc

    doc = rules_doc.parse(SAMPLE)
    common = doc.section("common")
    del common.entries[2]                                  # 删掉「二、日期…」
    out = rules_doc.build(doc)
    assert "三、玻璃配置" in out, "后面那几条的序号一个字都不该动"
    assert "四、`requirements`" in out
    assert "二、日期一律写成" not in out
