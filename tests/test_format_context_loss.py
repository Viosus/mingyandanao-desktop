"""整理链路「上下文遗忘」整改（2026-10-06，计划 wobbly-popping-storm）。

用户：「担心整理功能由于是程序，会存在架构不足，以至于经常性发生上下文遗忘的问题」。
逐段查出来的丢失点，这一份锁第 1 段那几处本地 bug：

1. 图纸 + 照片一起转：抄出来的字只进了 `text`、没进 `parts`，图纸先整理之后按 parts 重拼，照片的内容整段不见；
3. 复查只看前 3 万字（填表看 6 万），临时信息排最后、正好被截；核改法也只拿截过的那一份；
4. 交给「改」那一步的问题说明截到 60 字、引文 40 字；
7. 多份截断不说截到了哪一份；抄录与图纸拼接之后不再控字数。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import content as content_mod
from bll.formats.content import NOTES_METHOD, NOTES_NAME, Content, read_contents


def _txt(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------- 1. 抄出来的字进 parts

def test_transcript_lands_on_the_photo_part_itself() -> None:
    from bll.formats.ai_convert import _parts_with_transcript

    drawing = Content(path="图.dxf", kind="drawing", fmt="drawing", text="图上的字", ok=True)
    photo = Content(path="料单.jpg", kind="image", fmt="image", images=[b"x"], ok=True)
    notes = Content(path="", kind="text", text="交期改 10 月 8 日", ok=True, method=NOTES_METHOD)
    got = _parts_with_transcript(Content(parts=[drawing, photo, notes]), "ZZ-901 1200 800 2")
    assert [p.path for p in got] == ["图.dxf", "料单.jpg", ""]
    assert got[1].text == "ZZ-901 1200 800 2" and photo.text == "", "原来那一份不许被就地改"


def test_several_photos_get_one_transcript_part_before_the_notes() -> None:
    from bll.formats.ai_convert import _parts_with_transcript

    a = Content(path="a.jpg", kind="image", images=[b"1"], ok=True)
    b = Content(path="b.jpg", kind="image", images=[b"2"], ok=True)
    notes = Content(kind="text", text="备注", ok=True, method=NOTES_METHOD)
    got = _parts_with_transcript(Content(parts=[a, b, notes]), "两张图上的字")
    assert [p.path for p in got] == ["a.jpg", "b.jpg", "视觉抄录", ""]
    assert got[2].text == "两张图上的字"


def test_mixed_drawing_pass_keeps_the_photo_text_and_puts_notes_last(monkeypatch) -> None:
    from bll.formats import drawing_brief

    drawing = Content(path="图.dxf", kind="drawing", fmt="drawing", text="图上的字", ok=True)
    photo = Content(path="料单.jpg", kind="image", fmt="image", text="ZZ-901 1200 800 2", ok=True)
    empty = Content(path="空.jpg", kind="image", fmt="image", ok=True)
    notes = Content(kind="text", text="交期改 10 月 8 日", ok=True, method=NOTES_METHOD)
    whole = Content(kind="multi", fmt="multi", text="（重拼之前的正文）", ok=True,
                    parts=[drawing, photo, empty, notes])
    monkeypatch.setattr(drawing_brief, "two_pass_enabled", lambda: True)
    monkeypatch.setattr(drawing_brief, "brief_drawings",
                        lambda parts, **kw: drawing_brief.DrawingBrief(ok=True, note="图纸整理好了",
                                                                       files=["图.dxf"]))
    out, brief, _said = drawing_brief.prepare_mixed(whole)
    assert brief is not None and brief.ok
    assert "ZZ-901" in out.text, "照片上抄出来的字要走到第二层"
    assert "空.jpg" not in out.text, "一个字都没有的那一份不摆空标题"
    assert out.text.rstrip().endswith("交期改 10 月 8 日"), "临时信息恒是最后一段"
    assert f"：{NOTES_NAME}】\n交期改 10 月 8 日" in out.text
    files, said_notes = content_mod.split_notes(out)
    assert said_notes == "交期改 10 月 8 日" and "图纸整理好了" not in said_notes


# ---------------------------------------------------------------- 3 / 4. 复查

def test_review_defaults_to_the_same_limit_as_filling() -> None:
    from bll.formats import rule_review

    assert rule_review.DEFAULTS["source_chars"] == 60000


def test_an_old_30000_in_an_upgraded_yaml_is_lifted_to_the_fill_limit(monkeypatch) -> None:
    """装机那天铺的 formats.yaml 还写着 30000：复查照样看得到填表看到的那么多。"""
    from bll.ai.llm_client import ChatResult
    from bll.formats import rule_review
    from bll.knowledge.model import Page

    monkeypatch.setattr(rule_review, "settings",
                        lambda cfg=None: {**rule_review.DEFAULTS, "source_chars": 30000, "fix": False})
    monkeypatch.setattr(rule_review, "_fill_limit", lambda: 60000)
    seen = []

    def fake(messages, **kw):
        seen.append(messages[-1]["content"])
        return ChatResult(content='{"checks": [{"rule": "R1", "verdict": "守住了"}]}')

    source = "甲" * 40000 + "末尾这一句"
    rule_review.run({}, [Page(slug="r", title="t", body="b", kind="rule")], kind_zh="合同",
                    source_text=source, chat_fn=fake)
    assert "末尾这一句" in seen[0]


def test_clipping_for_review_keeps_the_notes_tail() -> None:
    from bll.formats.rule_review import clip_keep_notes

    text = "【第 1 份 / 共 2 份：甲.txt】\n" + "甲" * 500 + f"\n\n【第 2 份 / 共 2 份：{NOTES_NAME}】\n交期改 10 月 8 日"
    got = clip_keep_notes(text, 120)
    assert len(got) <= 120 and got.endswith("交期改 10 月 8 日")
    assert got.startswith("【第 1 份")
    assert clip_keep_notes("没有临时信息" * 50, 30) == ("没有临时信息" * 50)[:30]
    assert clip_keep_notes("短", 30) == "短"


def test_the_fix_step_gets_the_whole_explanation_and_checks_against_the_uncut_source(monkeypatch) -> None:
    from bll.ai.llm_client import ChatResult
    from bll.formats import rule_review
    from bll.knowledge.model import Page

    long_why = "加工要求漏了原件第三段的整句免责条款，" * 5          # 远超 60 字
    tail = "客户提供已切磨打孔好的原片和胶片；破损自负。"
    source = "前面的原文" * 20 + tail                                 # 引文在上限之外
    seen: list[list[dict]] = []
    replies = [
        '{"checks": [{"rule": "R1", "verdict": "没守住", "field": "requirements", '
        f'"evidence": "{tail}", "why": "{long_why}"}}]}}',
        '{"requirements": "' + tail + '"}',
        '{"checks": [{"rule": "R1", "verdict": "守住了"}]}',
    ]

    def fake(messages, **kw):
        seen.append(messages)
        return ChatResult(content=replies.pop(0))

    monkeypatch.setattr(rule_review, "settings",
                        lambda cfg=None: {**rule_review.DEFAULTS, "source_chars": 60})
    monkeypatch.setattr(rule_review, "_fill_limit", lambda: 0)
    rule = Page(slug="r", title="免责条款照抄", body="原件里的免责条款一字不落抄进加工要求", kind="rule")
    obj, res = rule_review.run({"requirements": ""}, [rule], kind_zh="合同", source_text=source,
                               fill_messages=[{"role": "user", "content": "填表"}],
                               chat_fn=fake)
    fix_prompt = seen[1][-1]["content"]
    assert long_why in fix_prompt, "交给改那一步的问题说明不许截"
    assert res.found[0].grounded, "引文在上限之外也要回全文认得出来"
    assert obj["requirements"] == tail and [c.split("（")[0] for c in res.changed] == ["requirements"], \
        "补回上限之外那句的改法要收（原先拿截过的原文核，判成「原件里找不到」）"


# ---------------------------------------------------------------- 7. 截断点名 / 再控一次

def test_truncation_names_the_file_that_lost_its_tail(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(content_mod, "_cfg", lambda: {"text": {"max_chars": 120}})
    a = _txt(tmp_path / "甲.txt", "甲" * 60)
    b = _txt(tmp_path / "乙.txt", "乙" * 60)
    c = _txt(tmp_path / "丙.txt", "丙" * 60)
    got = read_contents([a, b, c])
    said = [f for f in got.flags if "超出上限" in f][0]
    assert "第 2 份 乙.txt 从第" in said and "第 3 份 丙.txt 整份没进来" in said
    assert "甲.txt" not in said


def test_truncation_with_notes_names_the_file_too(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(content_mod, "_cfg", lambda: {"text": {"max_chars": 140}})
    a = _txt(tmp_path / "甲.txt", "甲" * 200)
    got = read_contents([a], notes="交期改 10 月 8 日")
    said = [f for f in got.flags if "超出上限" in f][0]
    assert "第 1 份 甲.txt 从第" in said
    assert got.text.rstrip().endswith("交期改 10 月 8 日")


def test_recap_cuts_after_splices_and_keeps_the_notes(monkeypatch) -> None:
    head = f"【第 2 份 / 共 2 份：{NOTES_NAME}】\n"
    notes = Content(kind="text", text="交期改 10 月 8 日", ok=True, method=NOTES_METHOD)
    big = Content(kind="multi", ok=True, parts=[Content(path="甲.txt", ok=True), notes],
                  text="【第 1 份 / 共 2 份：甲.txt】\n" + "甲" * 300 + "\n\n" + head + "交期改 10 月 8 日")
    out = content_mod.recap(big, {"text": {"max_chars": 100}})
    assert len(out.text) <= 100 and out.text.endswith("交期改 10 月 8 日")
    assert out.truncated and any("超过上限" in f for f in out.flags)
    small = Content(kind="text", text="短", ok=True)
    assert content_mod.recap(small, {"text": {"max_chars": 100}}) is small


# ================================================================ 第 2 段：一份「这次转换的上下文」

_ORIG = "交货时间：2026 年 09月 30日\n需方电话：0531-11112222\n编号 BL-01 高 1200 宽 800 数量 4"
_NOTE = "交货时间：2026 年 10月 08日\n需方电话：0531-88886666"


def _with_notes(tmp_path):
    return read_contents([_txt(tmp_path / "甲合同.txt", _ORIG)], notes=_NOTE)


def test_precedence_is_empty_without_notes_drawing_or_mix(tmp_path) -> None:
    from bll.formats.conversion_context import ConversionContext

    plain = ConversionContext(read_contents([_txt(tmp_path / "a.txt", _ORIG)]))
    assert plain.precedence_lines() == ""
    ctx = ConversionContext(_with_notes(tmp_path), beside_notes=True)
    said = ctx.precedence_lines()
    assert "以临时信息为准" in said and said.startswith("原文里标着")


def test_notes_cells_are_proven_from_the_notes_only(tmp_path) -> None:
    from bll.formats.conversion_context import ConversionContext

    ctx = ConversionContext(_with_notes(tmp_path), beside_notes=True)
    obj = {"delivery_date": "2026 年 10月 08日", "customer_tel": "0531-88886666",
           "contract_no": "HT-01", "items": [{"glass_no": "BL-01", "qty": 4}]}
    assert ctx.notes_cells(obj) == {"delivery_date", "customer_tel"}
    assert ConversionContext(ctx.content, beside_notes=False).notes_cells(obj) == set()


def test_review_prompt_is_byte_identical_without_precedence() -> None:
    from bll.formats.rule_review import PRECEDENCE_HEAD, build_review_prompt
    from bll.knowledge.model import Page

    rules = [Page(slug="r", title="日期写法", body="日期写成 2026 年 09月 18日", kind="rule")]
    base = build_review_prompt("合同", rules, source_text="原文", obj={"a": 1})
    assert build_review_prompt("合同", rules, source_text="原文", obj={"a": 1}, precedence="") == base
    got = build_review_prompt("合同", rules, source_text="原文", obj={"a": 1},
                              precedence="1. 以临时信息为准")
    assert PRECEDENCE_HEAD in got and "以临时信息为准" in got and PRECEDENCE_HEAD not in base


def test_review_cannot_revert_a_cell_filled_from_the_notes() -> None:
    from bll.ai.llm_client import ChatResult
    from bll.formats import rule_review
    from bll.knowledge.model import Page

    source = "交货时间：2026 年 09月 30日\n\n【第 2 份 / 共 2 份：临时信息】\n交货时间：2026 年 10月 08日"
    replies = [
        '{"checks": [{"rule": "R1", "verdict": "没守住", "field": "delivery_date", '
        '"evidence": "2026 年 09月 30日", "why": "交货时间应照原件"}]}',
        '{"delivery_date": "2026 年 09月 30日"}',
    ]
    prompts = []

    def fake(messages, **kw):
        prompts.append(messages[-1]["content"])
        return ChatResult(content=replies.pop(0))

    rule = Page(slug="r", title="照抄原件", body="一格一值照抄原件", kind="rule")
    obj, res = rule_review.run({"delivery_date": "2026 年 10月 08日"}, [rule], kind_zh="合同",
                               source_text=source, fill_messages=[{"role": "user", "content": "填"}],
                               chat_fn=fake, precedence="1. 以临时信息为准",
                               protected={"delivery_date"})
    assert obj["delivery_date"] == "2026 年 10月 08日", "人这一次写的更正被复查改回去了"
    assert any(rule_review.PROTECTED_SAID in r for r in res.refused)
    assert rule_review.PRECEDENCE_HEAD in prompts[0]


def test_probe_puts_notes_and_every_file_head_first(tmp_path) -> None:
    from bll.formats.conversion_context import probe_text

    single = read_contents([_txt(tmp_path / "a.txt", "甲" * 50)])
    assert probe_text(single) == single.text, "单份没有临时信息时逐字等于原文"
    a = _txt(tmp_path / "长.txt", "甲" * 30000)
    b = _txt(tmp_path / "乙.txt", "乙公司抬头")
    both = read_contents([a, b], notes="需方：测试客户甲有限公司")
    probe = probe_text(both)
    assert probe.startswith("需方：测试客户甲有限公司")
    assert "乙公司抬头" in probe[:20000], "第 2 份文件的抬头要落在前 2 万字里"


def test_restate_tail_repeats_the_notes_rule_only_with_notes() -> None:
    from bll.formats.ai_form import _TAIL_NOTES, restate_tail

    base = restate_tail({})
    assert restate_tail({}, notes=False) == base and _TAIL_NOTES not in base
    assert _TAIL_NOTES in restate_tail({}, notes=True)


def test_answers_get_the_same_date_and_lead_day_treatment(monkeypatch) -> None:
    from bll.formats import ai_form

    monkeypatch.setattr(ai_form, "_wording", lambda: {**ai_form._WORDING_DEFAULTS,
                                                      "insulated_lead_days": 12,
                                                      "insulated_marks": ["Ar"]})
    data = {"items": [{"product_config": "6+12Ar+6"}]}
    values, data, said = ai_form.apply_answers({}, data, {"order_date": "26.9.18", "customer": " 甲 "})
    assert values["order_date"] == "2026 年 09月 18日" == data["order_date"]
    assert values["delivery_date"] == "2026 年 09月 30日" and said
    assert values["customer"] == "甲"
    values, _data, said = ai_form.apply_answers({"delivery_date": "2026 年 10月 01日"},
                                                {"items": []}, {"order_date": "2026-09-18"})
    assert values["delivery_date"] == "2026 年 10月 01日" and not said, "已有交期不覆盖"


def test_reviewed_scan_rows_become_the_items_and_unticked_rows_stay_out() -> None:
    from bll.formats.sheet_facts import from_scan_table
    from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable

    def row(i, no, sel):
        cells = {k: ScanCell(key=k, raw=v) for k, v in (("glass_no", no), ("width_mm", "1200"),
                                                   ("height_mm", "800"), ("qty", "2"))}
        return ScanRow(index=i, cells=cells, selected=sel)

    facts = from_scan_table(ScanTable(rows=[row(0, "ZZ-901", True), row(1, "ZZ-902", False)]))
    assert [r["glass_no"] for r in facts.rows] == ["ZZ-901"]
    assert facts.rows[0]["width_mm"] == 1200 and facts.rows[0]["unit_price"] is None
    assert facts.notes and from_scan_table(None).rows == []


def test_chat_convert_passes_what_the_user_said_as_notes(monkeypatch) -> None:
    from types import SimpleNamespace

    from bll.ai import file_tools
    from bll.ai.tools import TOOLS
    from bll.formats import any_export

    assert "notes" in TOOLS["convert_file"].parameters["properties"]
    seen = {}
    monkeypatch.setattr(file_tools, "_fetch",
                        lambda conn, ids, **kw: (SimpleNamespace(paths=["甲.pdf"], notes=[]), ""))
    monkeypatch.setattr(file_tools, "_product_path", lambda got, target, layout: None)
    monkeypatch.setattr(file_tools, "_registered_id", lambda conn, path: 7)
    monkeypatch.setattr(file_tools, "_offer", lambda ctx, **kw: None)

    def fake_export(paths, **kw):
        seen.update(kw)
        return [("D:/x.xlsx", "好了")]

    # 2026-10-16 起对话走 `export_docs_with_layout`（几份委外单一起放进来时一份委外单出一份）
    monkeypatch.setattr(any_export, "export_docs_with_layout", fake_export)
    ctx = SimpleNamespace(should_stop=None, context_files=[], outputs=[])
    file_tools.convert_file(None, {"file_ids": [3], "target": "excel", "layout": "contract",
                                   "notes": "交期改 10 月 8 日"}, ctx)
    assert seen["notes"] == "交期改 10 月 8 日"


def test_fill_hands_precedence_and_protected_cells_to_the_review(tmp_path, monkeypatch) -> None:
    import pytest

    from bll.formats import ai_form, rule_review

    content = _with_notes(tmp_path)
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **kw: (
        {"delivery_date": "2026 年 10月 08日", "customer_tel": "0531-88886666", "items": []}, ""))
    monkeypatch.setattr(rule_review, "enabled_for", lambda *a, **k: True)
    seen = {}

    def spy(obj, rules, **kw):
        seen.update(kw)
        return obj, rule_review.ReviewResult()

    monkeypatch.setattr(rule_review, "run", spy)
    form = ai_form.fill_doc_form(content, "contract")
    if not seen:
        pytest.skip("这台机器上没有适用于合同的规则，复查没跑")
    assert "以临时信息为准" in seen["precedence"]
    assert {"delivery_date", "customer_tel"} <= set(seen["protected"])
    assert form.context is not None and form.context.beside_notes
