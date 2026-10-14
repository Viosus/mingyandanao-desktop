"""输出净化测试：剥 emoji 与 Markdown，但一个字的内容都不许丢。

用例取自 2026-08-27 真实模型（qwen-plus）冒烟时的实际输出。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai.sanitize import sanitize_reply, strip_emoji, strip_markdown


def test_strip_emoji_real_case() -> None:
    """真实冒烟里模型输出的 emoji。"""
    text = "⚠️ JX260801004.1：客户不一致；✅ 其余字段匹配。"
    out = strip_emoji(text)
    assert "⚠" not in out and "✅" not in out
    assert "JX260801004.1" in out and "客户不一致" in out and "其余字段匹配" in out


def test_strip_emoji_variety() -> None:
    for ch in "✅❌⚠️🔴📋🎉👍★●■↑":
        assert strip_emoji(f"前{ch}后") == "前后", ch


def test_an_arrow_between_two_numbers_becomes_a_word_not_a_glued_number() -> None:
    """2026-10-14 真 qwen 改完 80 格回「D5 1001→1011」，原先箭头整个删掉，屏上成了「10011011」。"""
    from bll.ai.sanitize import sanitize_reply

    assert sanitize_reply("D5 1001→1011") == "D5 1001 到 1011"
    assert sanitize_reply("宽 1001 → 1011，高 2000⇒2010") == "宽 1001 到 1011，高 2000 到 2010"
    assert sanitize_reply("合同↔料单") == "合同 对 料单"
    assert sanitize_reply("1011←1001") == "1011 从 1001"
    # 别的箭头照删，但两个数不许焊在一起
    assert strip_emoji("12↑34") == "12 34"
    # 行首当列表符号用的、行尾的照删
    assert sanitize_reply("→ 先核对\n然后报价 →") == "先核对\n然后报价"
    # 数字一个字不改
    out = sanitize_reply("D5–D84 共 80 行（1001→1011 … 1080→1090）")
    for n in ("1001", "1011", "1080", "1090"):
        assert n in out
    assert "10011011" not in out


def test_strip_bold_keeps_content() -> None:
    out = strip_markdown("最近一次核对共发现 **3 个问题**，重点如下：")
    assert out == "最近一次核对共发现 3 个问题，重点如下："


def test_strip_inline_code_keeps_content() -> None:
    out = strip_markdown("图号均为 `BLJG-201`，流程卡号 `001`")
    assert out == "图号均为 BLJG-201，流程卡号 001"


def test_strip_heading_and_bullets() -> None:
    out = strip_markdown("# 核对结果\n- 第一条\n- 第二条")
    assert "#" not in out
    assert "核对结果" in out
    assert "· 第一条" in out and "· 第二条" in out


def test_heading_removal_keeps_the_blank_line_before_it() -> None:
    """2026-09-25 复核 C7：`^\\s{0,3}` 在空行开头把那个空行的换行也吃掉，
    「正文\\n\\n## 纪要」剥完成了「正文\\n纪要」，节与节贴在一起分不出段。"""
    assert strip_markdown("第一节正文\n\n## 纪要\n第二节") == "第一节正文\n\n纪要\n第二节"
    assert sanitize_reply("甲\n\n\n### 乙\n丙") == "甲\n\n乙\n丙"            # 三连空行仍收成一个
    assert strip_markdown("  ## 缩进的标题\n正文") == "缩进的标题\n正文"      # 同一行的缩进照旧剥
    assert strip_markdown("甲\n## 乙") == "甲\n乙"                            # 本来就没空行的不多出一个


def test_strip_code_fence_keeps_code_text() -> None:
    out = strip_markdown("示例：\n```json\n{\"a\": 1}\n```\n完")
    assert "```" not in out
    assert '{"a": 1}' in out


def test_single_line_code_fence_keeps_its_content() -> None:
    """单行的 ```370``` 只剥三个反引号，370 留着（2026-09-25 复核 R3#10：原先当语言标记整段删了）。"""
    assert strip_markdown("单价 ```370``` 元/㎡") == "单价 370 元/㎡"
    assert sanitize_reply("```JX260801004.1```") == "JX260801004.1"
    assert strip_markdown("```python```") == "python"                 # 单行的字母也是正文
    assert strip_markdown("```370\n```") == "370\n"                    # 数字开头不算语言标记
    assert strip_markdown("```python\nx = 1\n```") == "x = 1\n"        # 真语言标记照旧去掉


def test_strip_table_keeps_data() -> None:
    text = "| 单号 | 数量 |\n|---|---|\n| JX260801004.1 | 2 |"
    out = strip_markdown(text)
    assert "---" not in out
    assert "JX260801004.1" in out and "2" in out
    assert "单号" in out and "数量" in out


def test_link_becomes_text_with_url() -> None:
    out = strip_markdown("详见[装机指引](docs/装机与部署.md)")
    assert out == "详见装机指引（docs/装机与部署.md）"


def test_numbers_and_ids_never_altered() -> None:
    """核心保障：净化只动格式记号，数字与单号一个字符都不能变。"""
    raw = ("**JX260801004.1** 共 `2` 片，面积 6.44㎡，周长 17.00m，"
           "单价 570 元/㎡，图号 BLJG-101、FKJG-108J")
    out = sanitize_reply(raw)
    for token in ("JX260801004.1", "2", "6.44", "17.00", "570", "BLJG-101", "FKJG-108J"):
        assert token in out, token
    assert "**" not in out and "`" not in out


def test_chinese_asterisk_not_over_stripped() -> None:
    """正文里的乘号星号/尺寸写法不该被当成 Markdown 误删。"""
    out = sanitize_reply("标位尺寸 50*50，孔径 φ=16")
    assert "50*50" in out
    assert "φ=16" in out


def test_underscore_in_identifier_kept() -> None:
    out = sanitize_reply("字段名 total_area_m2 与 piece_area_m2")
    assert "total_area_m2" in out and "piece_area_m2" in out


def test_sanitize_collapses_blank_lines() -> None:
    out = sanitize_reply("第一段\n\n\n\n第二段")
    assert out == "第一段\n\n第二段"


def test_empty_input() -> None:
    assert sanitize_reply("") == ""
    assert sanitize_reply(None) is None


def test_full_real_reply() -> None:
    """真实冒烟输出整段过一遍：格式全清，内容全留。"""
    raw = (
        "最近一次信息核对（2026-08-27）共发现 **8 个错误**，重点如下：\n\n"
        "- ⚠️ **JX260802009.1**：产品名称含「钢化」，但工艺流程缺少对应工序\n"
        "- ✅ 其余字段（尺寸、数量）均匹配\n\n"
        "如需导出完整报告，我可立即协助。"
    )
    out = sanitize_reply(raw)
    assert "⚠" not in out and "✅" not in out and "**" not in out
    assert "2026-08-27" in out and "8 个错误" in out
    assert "JX260802009.1" in out and "工艺流程缺少对应工序" in out
    assert "· " in out   # 列表符号换成中文间隔号
