"""AI 核对（bll/check/ai_review.py）：AI 先看、模块算——不联网，模型是假的。

2026-09-16 用户：「ai 先看文件、理解语义，遇到数字内容分配给模块去做。」锁住：
- AI 认出模块没认出的表 → 模块照它的列映射读表 → **规则**算数（面积错的是规则报的）；
- 映射指向文字列 → 拒绝并说为什么，一行都不读；
- AI 不能推翻模块自己读出的东西，只能说一句「认法不一致」；
- AI 意见里出现原文没有的数字 → 整条丢掉并说明（它不许算数）；
- mock / 没东西可看 → 如实说，规则照跑；
- 语义比对 → 发现的 rule_id 是 `ai-semantic`，级别按配置；正文不带署名（2026-10-15 起「AI 看出来的，
  需人工核实：」那个开头删了，界面上不说 AI 怎么干的活）；
- 给模型看的东西有上限、扫描件不给看；拖进框自动跑的那条路仍然零 AI。
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.check import ai_review as ar                          # noqa: E402
from bll.check.from_files import Box, BoxFile, read_box        # noqa: E402
from schemas.order import MaterialLine, MaterialList, MaterialSheet   # noqa: E402


def _cfg() -> dict:
    with open(ROOT / "config" / "check_rules.example.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


CFG = _cfg()
LLM = {"text": {"model": "fake-model"}}
HEADERS = ["玻璃号", "玻璃宽", "玻璃高", "片数", "单片平米", "说明"]
ROWS = [("A-1", 1000, 2000, 2, 2.0, "阳台"), ("A-2", 1500, 2000, 1, 9.99, "客厅")]


def _fake(payload: dict):
    """假模型：把 payload 当成模型回的 JSON（带代码围栏，验 extract_json_object 剥得掉）。"""
    def chat(messages, **kw):
        from bll.ai.llm_client import ChatResult

        chat.calls.append(messages)
        body = json.dumps(payload, ensure_ascii=False)
        return ChatResult(content="```json\n" + body + "\n```", finish_reason="stop")
    chat.calls = []
    return chat


def _csv(tmp_path: Path, rows, *, name: str = "odd.csv", headers=HEADERS,
         title: str = "某某项目玻璃清单") -> Path:
    p = tmp_path / name
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        if title:
            w.writerow([title])
        w.writerow(headers)
        for r in rows:
            w.writerow(list(r))
        w.writerow(["合计", "", "", sum(int(r[3]) for r in rows), "", ""])
    return p


def _mapping(file: int = 1, sheet: str = "", **over) -> dict:
    cols = {"glass_no": "玻璃号", "width_mm": "玻璃宽", "height_mm": "玻璃高", "qty": "片数",
            "piece_area_m2": "单片平米", "remark": "说明"}
    cols.update(over)
    return {"files": [{"file": file, "doc_kind": "material_list", "why": "表体是编号、尺寸、数量",
                       "tables": [{"sheet": sheet, "role": "piece_list", "header_row": 2,
                                   "columns": cols}]}],
            "pairs": [], "tasks": [], "notes": []}


# ---------------------------------------------------------------- AI 认表、模块算数

def test_ai_maps_an_unrecognized_table_and_the_rules_do_the_arithmetic(tmp_path) -> None:
    p = _csv(tmp_path, ROWS)
    box = read_box([str(p)], label="核对框 1")
    assert not box.material_lists and box.tables, "前提：模块自己认不出这张表（列名是生造的）"

    res = ar.run_ai_check([box], rules_cfg=CFG, llm_cfg=LLM, chat_fn=_fake(_mapping()))
    assert res.ok, res.error
    assert len(box.material_lists) == 1 and box.files[0].doc_kind == "material_list"
    assert not box.tables, "读成料单的那张表要从通用表格里摘掉，免得两条路各比一遍"
    lines = box.material_lists[0].sheets[0].lines
    assert [ln.glass_no for ln in lines] == ["A-1", "A-2"], "合计行不算明细"
    assert lines[1].width_mm == 1500 and lines[1].piece_area_m2 == 9.99

    area = [f for f in res.report.findings if f.rule_id == "area-formula"]
    assert len(area) == 1 and area[0].severity == "error"
    assert "9.99" in area[0].message, "面积不平是**规则**算出来的，数字是表里的原值"
    assert any("读出 2 行" in n for n in res.notes)
    assert "ai-semantic" in res.report.checked_rules


def test_a_mapping_that_points_width_at_a_text_column_is_refused(tmp_path) -> None:
    p = _csv(tmp_path, ROWS)
    box = read_box([str(p)], label="核对框 1")
    res = ar.run_ai_check([box], rules_cfg=CFG, llm_cfg=LLM,
                          chat_fn=_fake(_mapping(width_mm="说明")))
    assert res.ok
    assert not box.material_lists and box.tables, "没过校验就一行都不读，通用表格原样留着"
    # 「宽」指到写字的那一列：数字列六成是数那一道（`column_map._numeric`）不过，一行明细都不读（2026-12-16 第四笔 B1 补起照
    # `column_map.read_grids(maps=…)` 读，说法跟着它）
    assert any("没过校验" in n and "一行明细都读不出来" in n for n in res.notes), res.notes


def test_a_mapping_whose_column_names_are_not_in_the_header_is_refused(tmp_path) -> None:
    p = _csv(tmp_path, ROWS)
    box = read_box([str(p)], label="核对框 1")
    res = ar.run_ai_check([box], rules_cfg=CFG, llm_cfg=LLM,
                          chat_fn=_fake(_mapping(glass_no="编号")))
    assert res.ok and not box.material_lists
    assert any("没过校验" in n and "找不到说的那几个列名" in n for n in res.notes), res.notes


def test_ai_cannot_override_what_the_module_already_read(tmp_path) -> None:
    p = _csv(tmp_path, ROWS)
    ml = MaterialList(source_file=str(p), has_price=True, sheets=[MaterialSheet(
        sheet_name="1-玻璃单", lines=[MaterialLine(seq=1, glass_no="BL-1", width_mm=1000,
                                                 height_mm=2000, qty=1, piece_area_m2=2.0,
                                                 total_area_m2=2.0, unit_price=100.0)])])
    box = Box(label="核对框 1", material_lists=[ml],
              files=[BoxFile(path=str(p), fmt="csv", doc_kind="material_list", read=True,
                             note="料单")])
    payload = _mapping()
    payload["files"][0]["doc_kind"] = "drawing"
    payload["files"][0]["why"] = "像一张图纸"
    res = ar.run_ai_check([box], rules_cfg=CFG, llm_cfg=LLM, chat_fn=_fake(payload))
    assert res.ok
    assert box.material_lists == [ml] and box.files[0].doc_kind == "material_list"
    assert any("以模块读出的为准" in n for n in res.notes)
    mapped = [f for f in res.report.findings if f.rule_id == "ai-mapping"]
    assert len(mapped) == 1
    # 发现正文只说数据（这份像什么、按什么读的），署名「AI 看出来的」「AI 认为」与「以…为准」2026-10-15 删了
    assert mapped[0].message.endswith("是图纸，按料单读的") and "文件 1" not in mapped[0].message, mapped[0].message
    for gone in ("AI 看出来的", "需人工核实", "AI 认为", "以模块读出的为准"):
        assert gone not in mapped[0].message, gone
    assert not hasattr(ar, "AI_PREFIX")


# ---------------------------------------------------------------- 数字闸门与语义发现

def test_numbers_the_ai_did_not_read_from_the_files_are_dropped(tmp_path) -> None:
    p = _csv(tmp_path, ROWS)
    box = read_box([str(p)], label="核对框 1")
    payload = {"files": [], "tasks": [],
               "pairs": [{"a": {"file": 1, "field": "说明"}, "b": {"file": 1, "field": "说明"},
                          "a_text": "阳台", "b_text": "客厅", "verdict": "differ",
                          "why": "面积应为 123.45"}],
               "notes": ["合计片数应是 77", "两行的说明写的不是同一个房间"]}
    res = ar.run_ai_check([box], rules_cfg=CFG, llm_cfg=LLM, chat_fn=_fake(payload))
    sem = [f for f in res.report.findings if f.rule_id == "ai-semantic"]
    assert len(sem) == 1 and "同一个房间" in sem[0].message, "只剩没带生造数字的那一条"
    assert any("2 条意见里写了原文里没有、也不是它算式算出来的数字" in n for n in res.notes), res.notes


def test_a_number_the_ai_worked_out_stays_when_its_sum_checks_out(tmp_path) -> None:
    """2026-12-14 起它可以算（用户「核对ai如果算数的准确率高，那就可以算」）：带算式的那一条，程序重算对得上、
    算式里的数是原文里有的，就留下（结果不在原文里也留）；算错的、拿原文里没有的数算的，整条丢掉。"""
    p = _csv(tmp_path, ROWS)
    box = read_box([str(p)], label="核对框 1")
    corpus = "\n".join(v.all_text() for v in ar.render_boxes([box], CFG))
    nums = sorted({float(x) for x in ar._NUM_RE.findall(corpus) if 10 < float(x) < 100000})
    a, b = (f"{nums[0]:g}", f"{nums[1]:g}")
    good = f"{float(a) + float(b):g}"
    payload = {"files": [], "tasks": [], "pairs": [],
               "notes": [{"text": f"两个数加起来是 {good}", "calc": [f"{a} + {b} = {good}"]},
                         {"text": "算错了的一条 99999", "calc": [f"{a} + {b} = 99999"]},
                         {"text": "拿原文没有的数算的一条 4321", "calc": ["4000 + 321 = 4321"]}]}
    res = ar.run_ai_check([box], rules_cfg=CFG, llm_cfg=LLM, chat_fn=_fake(payload))
    sem = [f.message for f in res.report.findings if f.rule_id == "ai-semantic"]
    assert sem == [f"两个数加起来是 {good}"], sem
    assert any("2 条意见里的算式重算对不上" in n for n in res.notes), res.notes


def test_the_calc_checker() -> None:
    corpus = "总宽 754±0.5，孔到右边 377，471、841、1334"
    ok = lambda *cs: ar._check_calcs(list(cs), corpus)[1] == ""   # noqa: E731
    assert ok("754 / 2 = 377") and ok("754 ÷ 2 ＝ 377") and ok("（471 + 841） ≠ 1334")
    assert ok("1334 / 3 ≈ 444.7") and ok("377 / 754 = 50%") and ok("754 × 1334 ÷ 1000000 = 1.006")
    assert ok("754 / 2 = 377", "377 - 1 = 376"), "前一个算式的结果可以接着用"
    assert not ok("754 / 2 = 376") and not ok("471 + 841 = 1334") and not ok("471 + 841 ≠ 1312")
    assert not ok("4000 + 321 = 4321"), "算式里的数要是原文里有的"
    assert not ok("754 ** 2 = 568516") and not ok("__import__('os') = 1") and not ok("754 / 0 = 1")
    assert not ok("就是一半"), "认不出的写法不算过"


def test_the_ai_reply_keeps_notes_with_sums_and_the_copied_revision() -> None:
    views = [ar.FileView(index=1, box="核对框 2", path="b.jpg", name="b.jpg", text="版本： A")]
    raw = {"files": [{"file": 1, "doc_kind": "drawing", "revision": "版本： A"}],
           "notes": ["一句", {"text": "带算式", "calc": ["1 + 1 = 2", ""]}, {"text": "", "calc": ["1 = 1"]}, {"calc": []}]}
    u, _dropped = ar.validate_understanding(raw, views)
    assert u["files"][0]["revision"] == "版本： A"
    assert u["notes"] == ["一句", {"text": "带算式", "calc": ["1 + 1 = 2"]}]


def test_semantic_pairs_become_marked_findings_with_configured_severity(tmp_path) -> None:
    a = _csv(tmp_path, ROWS, name="a.csv")
    b = _csv(tmp_path, ROWS, name="b.csv")
    boxes = [read_box([str(a)], label="核对框 1"), read_box([str(b)], label="核对框 2")]
    payload = {"files": [], "tasks": [], "notes": [],
               "pairs": [
                   {"a": {"file": 1, "field": "加工要求"}, "b": {"file": 2, "field": "配置"},
                    "a_text": "精磨四边", "b_text": "粗磨四边", "verdict": "differ",
                    "why": "磨边工艺不同"},
                   {"a": {"file": 1, "field": "配置"}, "b": {"file": 2, "field": "配置"},
                    "a_text": "镀膜", "b_text": "Low-E", "verdict": "broader",
                    "why": "Low-E 是镀膜的一种"},
                   {"a": {"file": 1, "field": "客户"}, "b": {"file": 2, "field": "客户"},
                    "a_text": "山东冠鲁", "b_text": "山东冠鲁建设", "verdict": "same",
                    "why": "同一家的全称与简称"}]}
    res = ar.run_ai_check(boxes, rules_cfg=CFG, llm_cfg=LLM, chat_fn=_fake(payload))
    sem = [f for f in res.report.findings if f.rule_id == "ai-semantic"]
    assert len(sem) == 2, "same 的不出发现，只计数"
    assert all("看出来的" not in f.message and "需人工核实" not in f.message for f in sem)
    assert all("AI 的理由" not in f.message and "理由" not in f.message for f in sem), "两边原文都摆了就不接理由"
    by_sev = {f.severity: f for f in sem}
    assert set(by_sev) == {"warning", "info"}
    assert by_sev["warning"].message == "核对框 1「加工要求」写「精磨四边」，核对框 2「配置」写「粗磨四边」：不是一回事"
    assert by_sev["info"].message == "核对框 1「配置」写「镀膜」，核对框 2「配置」写「Low-E」：前一个更笼统"
    tally = {t.rule_id: t for t in res.report.tallies}["ai-semantic"]
    assert tally.compared == 3 and tally.unit == "处文字" and not tally.note   # 「AI 的判断，需人工核实」2026-10-15 删了
    # differ 与 broader 分开数：一个笼统一个具体不是「不是一个意思」（复核指出，2026-09-28）
    assert any("比了 3 处文字，1 处认为是一个意思，1 处认为不是一回事，1 处认为一个笼统一个具体"
               in n for n in res.notes), res.notes
    assert not any("不是一个意思" in n for n in res.notes)
    assert not any("下面" in n for n in res.notes), "铁律 12：说数就停，不指路"
    assert not any("需人工核实" in n for n in res.notes), "2026-10-15：免责那半句删了"


def test_ai_can_name_the_key_columns_for_two_plain_tables(tmp_path) -> None:
    """两张普通表对齐列叫法不同（编号 / 玻璃编号）：AI 说按哪两列对，模块拿 generic_diff 比。"""
    a = _csv(tmp_path, [("A-1", 1000, 2000, 2, 2.0, "x")], name="a.csv",
             headers=["编号", "宽", "高", "片数", "面积", "说明"], title="")
    b = _csv(tmp_path, [("A-1", 1000, 2100, 2, 2.1, "x")], name="b.csv",
             headers=["玻璃编号", "宽", "高", "片数", "面积", "说明"], title="")
    boxes = [read_box([str(a)], label="核对框 1"), read_box([str(b)], label="核对框 2")]
    payload = {"files": [], "pairs": [], "notes": [],
               "tasks": [{"task": "compare_tables",
                          "a": {"file": 1, "sheet": "", "key": "编号"},
                          "b": {"file": 2, "sheet": "", "key": "玻璃编号"}}]}
    res = ar.run_ai_check(boxes, rules_cfg=CFG, llm_cfg=LLM, chat_fn=_fake(payload))
    assert res.ok
    assert any("对齐列「编号」对「玻璃编号」" in n for n in res.notes), res.notes


# ---------------------------------------------------------------- 没成也要说清

def test_mock_mode_says_the_ai_did_not_look_and_the_rules_still_run(tmp_path) -> None:
    p = _csv(tmp_path, ROWS)
    box = read_box([str(p)], label="核对框 1")
    res = ar.run_ai_check([box], rules_cfg=CFG, llm_cfg={"mock": True})
    assert not res.ok and "mock" in res.error
    assert res.report is not None, "AI 没成，模块那份报告照样有"
    # 核对页那块「AI 这一步没成：…」（`describe_lines`）2026-10-15 撤了；原因只留在 error 里（对话那条路回给模型）
    assert not hasattr(res, "describe_lines")
    assert "AI 这一步" not in res.error


def test_a_model_that_returns_prose_instead_of_json_is_reported(tmp_path) -> None:
    p = _csv(tmp_path, ROWS)
    box = read_box([str(p)], label="核对框 1")

    def prose(messages, **kw):
        from bll.ai.llm_client import ChatResult

        return ChatResult(content="这份表看着像料单。", finish_reason="stop")

    res = ar.run_ai_check([box], rules_cfg=CFG, llm_cfg=LLM, chat_fn=prose)
    assert not res.ok and "不是可解析的结构" in res.error


def test_scans_are_not_shown_to_the_model(tmp_path) -> None:
    box = Box(label="核对框 1", files=[BoxFile(path=str(tmp_path / "x.png"), fmt="image",
                                              read=False, note="扫描件读不出")])
    views = ar.render_boxes([box], CFG)
    assert views[0].text == "" and not views[0].tables and "AI 也没看" in views[0].note
    res = ar.run_ai_check([box], rules_cfg=CFG, llm_cfg=LLM, chat_fn=_fake({}))
    assert not res.ok and "没有东西可看" in res.error


# ---------------------------------------------------------------- 给模型看什么

def test_the_model_sees_a_bounded_slice_and_is_told_so(tmp_path) -> None:
    rows = [(f"A-{i}", 1000, 2000, 1, 2.0, "x") for i in range(200)]
    p = _csv(tmp_path, rows)
    box = read_box([str(p)], label="核对框 1")
    views = ar.render_boxes([box], {"ai_review": {"max_rows_per_table": 50}})
    t = views[0].tables[0]
    assert len(t.grid) == 50 and t.total_rows == 203
    assert "只给模型看了前 50 行" in t.note
    text = ar.render_prompt_text(views)
    assert "【文件 1】核对框 1 / odd.csv" in text
    assert "r2: 玻璃号\t玻璃宽\t玻璃高\t片数\t单片平米\t说明" in text
    assert "r53:" not in text
    assert "模块判成：普通表格" in text


def test_the_full_table_is_read_by_the_module_even_though_the_model_saw_a_slice(tmp_path) -> None:
    rows = [(f"A-{i}", 1000, 2000, 1, 2.0, "x") for i in range(200)]
    p = _csv(tmp_path, rows)
    box = read_box([str(p)], label="核对框 1")
    cfg = dict(CFG)
    cfg["ai_review"] = {"max_rows_per_table": 50}
    res = ar.run_ai_check([box], rules_cfg=cfg, llm_cfg=LLM, chat_fn=_fake(_mapping()))
    assert res.ok
    assert sum(len(s.lines) for s in box.material_lists[0].sheets) == 200


def test_validation_drops_what_it_does_not_recognise() -> None:
    views = [ar.FileView(index=1, box="核对框 1", path="a.csv", name="a.csv")]
    raw = {"files": [{"file": 9, "doc_kind": "material_list"}],
           "pairs": [{"a": {"file": 1, "field": "x"}, "b": {"file": 1, "field": "y"},
                      "a_text": "精磨", "b_text": "磨边", "verdict": "maybe", "why": "说不清"}],
           "tasks": [{"task": "sum_column"}],
           "notes": ["ok", ""]}
    u, dropped = ar.validate_understanding(raw, views)
    assert u["files"] == [] and u["tasks"] == [] and u["notes"] == ["ok"]
    assert u["pairs"][0]["verdict"] == "differ"
    assert len(dropped) == 3, dropped


def test_a_pair_with_text_on_one_side_only_is_not_compared() -> None:
    """模型照样交「只有一边写了」的比对（2026-10-14 真 qwen 两轮都交了 2 条，why 里自己写着「只有一边写了不比」），
    不丢就成了第一节里两条假的「要核实」。"""
    views = [ar.FileView(index=1, box="核对框 1", path="a.csv", name="a.csv"),
             ar.FileView(index=2, box="核对框 2", path="b.csv", name="b.csv")]
    raw = {"files": [], "tasks": [], "notes": [],
           "pairs": [{"a": {"file": 1, "field": "客户"}, "b": {"file": 2, "field": "客户"},
                      "a_text": "山东冠鲁", "b_text": "", "verdict": "differ", "why": "只有一边写了不比"},
                     {"a": {"file": 1, "field": "提货"}, "b": {"file": 2, "field": "提货"},
                      "a_text": "自提", "b_text": "送货", "verdict": "differ", "why": "不一样"}]}
    u, dropped = ar.validate_understanding(raw, views)
    assert [p["a_text"] for p in u["pairs"]] == ["自提"]
    assert any("只有一边" in d for d in dropped), dropped


def test_a_two_row_header_is_read_with_the_ais_column_names() -> None:
    """「规格尺寸（mm）」下面再分「宽度 W / 高度 H」——真料单最常见的表头，原先 AI 给的列名一律对不上（2026-10-14）。"""
    grid = [["某某项目玻璃料单", "", "", "", ""],
            ["编号", "规格尺寸（mm）", "", "数量", "备注"],
            ["", "宽度W", "高度H", "", ""],
            ["BL-1", "1000", "2000", "2", ""],
            ["BL-2", "1500", "2000", "1", "客厅"]]
    mapping = {"header_row": 2, "columns": {"glass_no": "编号", "width_mm": "宽度W", "height_mm": "高度H",
                                            "qty": "数量"}}
    ml, why = ar.build_material_list(grid, mapping, sheet="1")
    assert ml is not None, why
    lines = ml.sheets[0].lines
    assert [(ln.glass_no, ln.width_mm, ln.height_mm, ln.qty) for ln in lines] == [
        ("BL-1", 1000, 2000, 2), ("BL-2", 1500, 2000, 1)]
    bad, why = ar.build_material_list(grid, dict(mapping, columns=dict(mapping["columns"], width_mm="备注")), sheet="1")
    assert bad is None and why, "宽那一列不是数字照样拦"


def test_prompt_wants_sums_written_out_and_demands_json() -> None:
    """2026-12-14 起许它算：自己算的数带算式（系统重算）；面积、金额这些照旧不让它核（厂里的口径）。"""
    text = (ROOT / "config" / "prompt_check_ai.md").read_text(encoding="utf-8")
    assert '"calc"' in text and "系统会把每个算式重算一遍" in text and "面积、金额、单价、价档、片数你不核" in text
    assert "JSON" in text and "认不出就写认不出" in text


def test_the_automatic_box_check_stays_free_of_ai() -> None:
    """模块层对**电子文字**仍然零 AI：from_files / cross_box 不许 import 本模块，
    规则与跨框比对不许碰 `bll.ai`（2026-09-27 起页面按 `llm_available` 选路走 AI，选路不在这两份模块里）。

    2026-09-23 起唯一的例外是扫描件与图片（用户「什么格式都要读内容，至于是图还是文字，
    都要读」）：`from_files._transcribe` / `_recognize_table` 借格式页那条路让视觉模型抄字，
    产物恒标「模型认的」。那两处的 import 只许写在函数体里（缩进的），模块顶层仍然干净——
    `tests/test_check_boxes.py::test_box_check_never_calls_a_model` 钉着这一半。
    """
    import re

    # `box_content.py`（2026-11-04，借整理页读法的那一层）不碰 bll.ai：抄字、问方向、认图上的尺寸都在 from_files 的函数体里；
    # 表上哪一列、哪一行是什么只经 `column_map`（2026-12-16 第四笔 B1），也只在函数体里 import
    # `box_money.py`（2026-11-24 两框金额对账）、`picture_diff.py`（2026-12-14 两框图纸逐处比对）同样零模型
    for name in ("from_files.py", "cross_box.py", "generic_diff.py", "rules.py", "engine.py", "box_content.py",
                 "box_money.py", "picture_diff.py"):
        src = (ROOT / "bll" / "check" / name).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+.*ai_review", src, re.M), name
        assert not re.search(r"^\s*(from|import)\s+bll\.ai\b", src, re.M), name
    src = (ROOT / "bll" / "check" / "box_content.py").read_text(encoding="utf-8")
    for banned in ("ai_convert", "scan_material", "llm_client", "extract_text", "read_dims=True"):
        assert banned not in src, f"box_content.py 里出现了模型调用：{banned}"
    assert not re.search(r"^(from|import)\s+.*column_map", src, re.M), "column_map 只许在函数体里 import"


def test_a_short_number_is_only_found_as_a_whole_number() -> None:
    """数字闸门按「一个数」找，不按子串（2026-10-14 复核：「第 9 行」的 9 在 93395.15 里「找得到」，短数等于不查）。"""
    corpus = "合计 93395.15 元，第 12 行，单价 700"
    assert ar._foreign_numbers("第 9 行", corpus) == ["9"]
    assert ar._foreign_numbers("第 12 行、93395.15、700.00", corpus) == []
