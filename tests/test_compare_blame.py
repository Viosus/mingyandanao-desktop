# -*- coding: utf-8 -*-
"""比对组每一处「错」断在哪一步（`tools/compare_blame.py`，2026-12-14 用户拍板「做归因工具，接进周跑报告」）。

零模型：回放、硬数据、标准全是这里现编的，样子照真存档（`回放/tape.json` 的「问模型」、填表那一问的【原文开始】…【原文结束】、
`summary.json` 的 plans）。判对错借真的 `compare_facts.check`，这样「哪儿」那一句的写法变了，这里会先红。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import compare_blame as cb  # noqa: E402
import compare_facts  # noqa: E402

VISION = "ai_convert._ask_vision_x<ai_convert._vision_text<ai_convert.extract_text"
FILL = "ai_form._ask<ai_form._ask_both<ai_form.fill_doc_form"
WORDING = "ai_form._ask<wording_pass.run<ai_form.fill_doc_form"


def _call(chain: str, prompt: str = "", answer: str | None = None, err: str = "") -> dict:
    c = {"谁问的": chain, "最近": chain.split("<")[0], "模型": "qwen4-max", "看图": chain == VISION, "prompt": prompt}
    if err:
        c["错"] = {"话": err, "状态码": 0, "再试有用": True}
    else:
        c["回答"] = answer
    return c


def _fill(source: str, items: list[dict], **head) -> dict:
    # 规则那一段里故意放一个原文里也会出现的数：只认【原文开始】…【原文结束】里的
    prompt = "规则1：例如 3880 这种写法……\n【原文开始】\n" + source + "\n【原文结束】\n再说一遍……"
    return _call(FILL, prompt, json.dumps({"items": items, **head}, ensure_ascii=False))


def _item(h, w, qty=3, price=180, product="19mm超白钢化", no=None) -> dict:
    return {"product_config": product, "glass_no": no, "height_mm": h, "width_mm": w, "qty": qty, "unit_price": price}


def _row(h, w, qty=3, price=180, product="19mm超白钢化", no="") -> dict:
    return {"编号": no, "编号下一行": "", "产品": product, "高": h, "宽": w, "数量": qty, "单价": price}


def _facts(rows: list[dict], **head) -> dict:
    return {"逐片": rows, "附加计费": [], "片数": sum(r["数量"] for r in rows), "合计金额": None, "预付定金": None,
            "抬头": head}


def _one(expect: dict, facts: dict | None, calls: list[dict] | None, plan: dict | None = None) -> list[tuple]:
    tape = cb.Tape(None if calls is None else {"问模型": calls, "文档解析": []})
    wrong = [p for p in compare_facts.check(expect, facts) if p["级"] == compare_facts.WRONG]
    rows = any(str(p["哪儿"]).startswith("逐片") for p in wrong)
    return [cb.classify(p, tape, plan or {}, has_rows=rows) for p in wrong]


WANT = {"逐片": [_row(1620, 6810, 7), _row(1855, 3880)]}


def test_a_step_that_never_ran_is_the_service() -> None:
    calls = [_fill("1620×6810=7块\n1855×3880=3块", [_item(1620, 6810, 7), _item(1855, 3880)]),
             _call(WORDING, "把下面几种玻璃配置改写成本厂的写法", err="连不上模型服务"),
             _call(WORDING, "把下面几种玻璃配置改写成本厂的写法", err="连不上模型服务")]
    got = _one(WANT, _facts([_row(1620, 6810, 7, product="19超白钢化"), _row(1855, 3880, product="19超白钢化")]), calls)
    assert {g[0] for g in got} == {cb.SERVICE}
    assert got[0][1] == "改写成本厂写法" and "「改写成本厂写法」没跑成（连不上模型服务）×2" in got[0][2]


def test_model_had_it_right_and_the_sheet_did_not_is_ours() -> None:
    calls = [_fill("1620×6810=7块\n1855×3880=3块", [_item(1620, 6810, 7), _item(1855, 3880, price=180)])]
    got = _one(WANT, _facts([_row(1620, 6810, 7), _row(1855, 3880, price=130)]), calls)
    assert got == [(cb.OURS, cb.PROGRAM, "填表交的是 180（对的），成品上是 130")]


def test_in_the_source_but_not_handed_in_is_the_model() -> None:
    # 组1 2026-12-07 那一遍：看图把改过的 3880 抄成单独一行，填表交的这一行宽空着，判分认不出这一行
    calls = [_call(VISION, "请把图上能看到的全部文字逐字抄录下来", json.dumps({"text": "3880\n1855×（涂黑）=3块"})),
             _fill("【以下是图片 / 扫描页上的字】\n1620×6810=7块\n3880\n1855×（涂黑）=3块",
                   [_item(1620, 6810, 7), _item(1855, None)])]
    got = _one(WANT, _facts([_row(1620, 6810, 7)]), calls)
    assert got == [(cb.MODEL, cb.FILL, "原文里有 3880，填表交的这一行是 1855×空")]


def test_nowhere_in_the_source_is_the_picture_or_our_reading() -> None:
    items = [_item(1620, 6810, 7), _item(1855, None)]
    facts = _facts([_row(1620, 6810, 7)])
    with_picture = [_call(VISION, "请把图上能看到的全部文字逐字抄录下来", json.dumps({"text": "1855×=3块"})),
                    _fill("1620×6810=7块\n1855×=3块", items)]
    side, step, why = _one(WANT, facts, with_picture)[0]
    assert (side, step) == (cb.MODEL, cb.VISION) and "看图没抄出来" in why and "看不清" in why
    # 规则那一段里的 3880 不算原文里有
    side, step, why = _one(WANT, facts, [_fill("1620×6810=7块\n1855×=3块", items)])[0]
    assert (side, step) == (cb.OURS, cb.READ_SOURCE) and "程序读原件没读出来" in why and "标准该改" in why


def test_an_answer_that_is_not_json_is_the_model() -> None:
    calls = [_call(FILL, "【原文开始】1855×3880【原文结束】", "Let me work through this carefully. Key facts: ...")]
    got = _one(WANT, None, calls, plan={"没出来": "没读出来"})
    assert got == [(cb.MODEL, cb.FILL, "「填表」交回的不是 JSON（模型没守格式）")]


def test_wording_the_model_handed_in_as_printed_needs_a_look() -> None:
    # 组8 2026-12-09：文件名里打头的客户简称进了项目名称；规则里没写到，还是模型没照规则写，程序分不出
    want = {"抬头": {"项目名称": "大辛山水"}}
    calls = [_fill("【第 1 份 / 共 1 份：261027友玻-大辛山水-加工图1.dwg】", [], project_name="友玻-大辛山水")]
    side, step, why = _one(want, _facts([], 项目名称="友玻-大辛山水"), calls)[0]
    assert (side, step) == (cb.LOOK, cb.FILL)
    assert "交的就是「友玻-大辛山水」" in why and "原文里有原样出现" in why and "规则没写到" in why
    # 模型交对了、成品上不是它 = 程序
    calls = [_fill("261027友玻-大辛山水", [], project_name="大辛山水")]
    assert _one(want, _facts([], 项目名称="友玻-大辛山水"), calls)[0][:2] == (cb.OURS, cb.PROGRAM)


def test_the_product_name_looks_at_the_rewrite_first() -> None:
    want = {"逐片": [_row(1855, 3880, product="12mm超白钢化+12Ar(结)+12mm超白钢化")]}
    rewrite = json.dumps({"configs": [{"原文": "12钢化+12Ar+12钢化（全超白）", "写成": "12mm超白钢化+12Ar(结)+12mm超白钢化"}]},
                         ensure_ascii=False)
    calls = [_fill("1855×3880=3块 12钢化+12Ar+12钢化（全超白）", [_item(1855, 3880, product="12钢化+12Ar+12钢化（全超白）")]),
             _call(WORDING, "把下面几种玻璃配置改写成本厂的写法", rewrite)]
    got = _one(want, _facts([_row(1855, 3880, product="12mm超白钢化+12Ar+12mm超白钢化")]), calls)
    assert got[0][:2] == (cb.OURS, cb.PROGRAM) and "「改写成本厂写法」交的是" in got[0][2]


def test_a_cell_that_should_stay_blank() -> None:
    want = {"逐片": [_row(1855, 3880, price=compare_facts.BLANK)]}
    facts = _facts([_row(1855, 3880, price=130)])
    side, step, why = _one(want, facts, [_fill("1855×3880=3块", [_item(1855, 3880, price=130)])])[0]
    assert (side, step) == (cb.LOOK, cb.FILL) and "该空着等人填" in why and "闸门该拦" in why
    assert _one(want, facts, [_fill("1855×3880=3块", [_item(1855, 3880, price=None)])])[0][:2] == (cb.OURS, cb.PROGRAM)


def test_no_tape_says_so() -> None:
    assert _one(WANT, _facts([_row(1620, 6810, 7)]), None) == [(cb.LOOK, "", "这一遍没录回放，查不了")]


def _pass(pdir: Path, key: str, facts: dict, calls: list[dict]) -> None:
    g = pdir / key
    (g / "回放").mkdir(parents=True)
    (g / "summary.json").write_text(json.dumps({"plans": [{"n": 0, "facts": facts}]}, ensure_ascii=False), encoding="utf-8")
    (g / "回放" / "tape.json").write_text(json.dumps({"问模型": calls, "文档解析": []}, ensure_ascii=False),
                                         encoding="utf-8")


def test_a_round_folds_one_cause_into_one_line_and_counts_the_passes(tmp_path) -> None:
    want = {"逐片": [_row(1, 1000 + i, product="12mm超白钢化") for i in range(3)], "片数": 9}
    good = [_fill("\n".join(f"1×{1000 + i}=3块" for i in range(3)), [_item(1, 1000 + i) for i in range(3)])]
    broken = good + [_call(WORDING, "改写", err="连不上模型服务")]
    wrong = _facts([_row(1, 1000 + i, product="12超白钢化") for i in range(3)])
    wrong["片数"] = 8
    _pass(tmp_path / "第1遍", "g9", wrong, broken)
    _pass(tmp_path / "第2遍", "g9", _facts([_row(1, 1000 + i, product="12mm超白钢化") for i in range(3)]), good)
    result = cb.blame_round(tmp_path, groups={"g9": {"name": "组9", "expect": [want]}})
    assert result["处"] == 4 and result["遍"] == 2
    assert result["数"] == {cb.SERVICE: 2, cb.MODEL: 0, cb.OURS: 0, cb.LOOK: 0}
    line = next(m for m in result["条"] if m["项"] == "产品")
    assert line["处"] == 3 and line["几遍有"] == 1 and line["组名"] == "组9"
    text = "\n".join(cb.report_lines(result))
    assert "4 处错，归成 2 条" in text and "产品 3 处" in text and "2 遍里 1 遍有" in text
    jf, md = cb.write(tmp_path, result)
    assert json.loads(jf.read_text(encoding="utf-8"))["处"] == 4 and md.read_text(encoding="utf-8").startswith("## 归因")


def test_totals_that_only_follow_the_rows_are_not_counted_again() -> None:
    want = {"逐片": [_row(1620, 6810, 7), _row(1855, 3880)], "片数": 10}
    calls = [_fill("1620×6810=7块\n1855×3880=3块", [_item(1620, 6810, 7), _item(1855, 3880)])]
    facts = _facts([_row(1620, 6810, 7)])
    got = _one(want, facts, calls)
    assert (cb.FOLLOW, "", "跟着上面逐片那几处") in got
    rows = [{"遍": "这一遍", "组": "g1", "组名": "组1", "产物": 0, "哪儿": "合计", "项": "片数", "应为": 10, "实际": 7,
             "归": cb.FOLLOW, "断在": "", "因": "跟着上面逐片那几处"}]
    folded = cb._fold_rows(rows, 1)  # noqa: SLF001
    assert folded["跟着逐片"] == 1 and sum(folded["数"].values()) == 0
    assert not any(ln.startswith("- ") for ln in cb.report_lines(folded))


def test_an_empty_round_has_nothing_to_blame(tmp_path) -> None:
    result = cb.blame_round(tmp_path / "没有")
    assert result["处"] == 0 and cb.report_lines(result) == ["## 归因：这一轮没有「错」"]
