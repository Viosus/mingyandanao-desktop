# -*- coding: utf-8 -*-
"""比对组真跑那一层新加的几样（`tools/run_compare_groups.py`，2026-11-24）：认定标准、拿标准重判存档、连跑几遍的稳定性表、
给发版闸门记的那一份账。

用户：「当下改了的错误，当下没出错，过一阵子又出错……能否系统性排除问题。」查下来以前验证的毛病是「只跑一两遍、看差异条数」。
这里钉的是替它的那一套判法（合成的存档，不调模型）：
- 认定（`bless`）把人核过的那一遍的硬数据写成一份人改得动的标准（逐片一行一条），组清单读回来挂在那一组上；
  没出全的那一组不认定；
- 重判（`judged`）用**现在的标准**判存档里的每一份产物；老存档没记硬数据的现从转出来的 Excel 里读；
- 稳定性表（`stability`）：每一遍判成什么、硬数据几种样子、哪一处不对出现了几遍；有一遍没跑成照实记；
- 账（`append_baseline`）：每一遍每一组一行，同一回的行同一个时间（闸门按它认同一轮）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import compare_facts as cf  # noqa: E402
import run_compare_groups as rcg  # noqa: E402


def _facts(price=370, rows=2) -> dict:
    items = [{"编号": "A-1", "编号下一行": "", "产品": "15mm超白钢化", "高": 3334, "宽": 2447, "数量": 1, "单价": price},
             {"编号": "A-2", "编号下一行": "", "产品": "15mm超白钢化", "高": 3334, "宽": 439, "数量": 2, "单价": price}]
    items = items[:rows]
    return {"逐片": items, "附加计费": [], "片数": sum(r["数量"] for r in items), "合计金额": 100.5, "预付定金": None,
            "抬头": {"需方": "", "项目名称": "某某项目", "提货方式": "自提", "交货时间": ""}}


def _run(root: Path, name: str, facts_by_group: dict) -> Path:
    """造一遍的存档：{组: [每份产物的硬数据 或 None（没出来）]}；值是 "崩" 时那一组没跑成。"""
    rdir = root / name
    for key, products in facts_by_group.items():
        gdir = rdir / key
        gdir.mkdir(parents=True)
        if products == "崩":
            summary = {"group": key, "plans": [], "崩了": "RuntimeError('x')"}
        else:
            summary = {"group": key, "本厂资料": "jxqc",
                       "plans": [{"n": i, "facts": f, **({} if f else {"没出来": "模型没回来"})}
                                 for i, f in enumerate(products)]}
        (gdir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    return rdir


@pytest.fixture
def groups_file(tmp_path) -> Path:
    f = tmp_path / "比对组" / "清单.json"
    f.parent.mkdir()
    f.write_text(json.dumps({"groups": {"ga": {"name": "甲组"}, "gb": {"name": "乙组"}}}, ensure_ascii=False),
                 encoding="utf-8")
    return f


def test_blessing_writes_a_standard_people_can_edit_and_the_list_reads_it_back(tmp_path, groups_file, capsys) -> None:
    run = _run(tmp_path, "核过的那一遍", {"ga": [_facts()], "gb": [None]})
    expect_dir = groups_file.parent / rcg.EXPECT_DIR_NAME
    done = rcg.bless(run, ["ga", "gb"], rcg.load_groups(groups_file), expect_dir)
    assert done == 1 and not (expect_dir / "gb.json").exists(), "没出全的那一组不认定"
    assert "乙组：那一遍没出全" in capsys.readouterr().out
    text = (expect_dir / "ga.json").read_text(encoding="utf-8")
    assert text.count("\n") < 30 and '{"编号": "A-1"' in text, "逐片一行一条，人改得动"
    groups = rcg.load_groups(groups_file)
    assert groups["ga"]["expect"] == [cf.bless(_facts())] and "expect" not in groups["gb"]
    assert json.loads(text)["认定自"].startswith(str(run))


def test_an_archived_run_is_judged_against_the_current_standard(tmp_path, groups_file) -> None:
    run = _run(tmp_path, "r1", {"ga": [_facts(price=570)]})
    spec = {"expect": [cf.bless(_facts())]}
    got = rcg.judged(run, "ga", spec)
    assert [(g["n"], g["判"]) for g in got] == [(0, cf.WRONG)] and len(got[0]["不对的"]) == 2
    assert rcg.judged(run, "ga", {})[0]["判"] == cf.NO_EXPECT and rcg.judged(run, "ga", {})[0]["不对的"] == []
    assert rcg.judged(run, "没有这一组", spec) is None
    crashed = _run(tmp_path, "r2", {"ga": "崩"})
    assert rcg.judged(crashed, "ga", spec) is None


def test_an_old_archive_without_recorded_facts_is_not_judged_right_without_the_model(tmp_path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    gdir = tmp_path / "老存档" / "ga"
    gdir.mkdir(parents=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in (["某某玻璃有限责任公司加工承揽合同"], ["供方：某某玻璃有限责任公司"], ["需方：某某建材有限公司"],
                ["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡", "单价 元/㎡", "金  额/元", "加工要求："],
                ["产品名称：15mm超白钢化"], ["A-1", 2000, 1000, 2, 4.0, 300, 1200.0], ["合    计", "", "", 2, 4.0, "", 1200.0]):
        ws.append(row)
    wb.save(gdir / "ours_0.xlsx")
    (gdir / "summary.json").write_text(json.dumps({"plans": [{"n": 0, "diff": []}]}), encoding="utf-8")
    # 2026-12-16 第四笔 B3 起：不问模型、又没记过这种表头，读不出逐片（原先靠 `contract_diff` 按位置读六个数那一道，量过对真文件
    # 一次没出力、删了）——2026-11-24 之前没记硬数据的老存档判不了「对」，照实不给对
    expect = [{"逐片": [{"编号": "A-1", "高": 2000, "宽": 1000, "数量": 2, "单价": 300}]}]
    got = rcg.plan_facts(tmp_path / "老存档", "ga")
    assert got and not ((got[0][1] or {}).get("逐片"))
    assert rcg.judged(tmp_path / "老存档", "ga", {"expect": expect})[0]["判"] != cf.OK


def test_the_parent_judges_by_the_recorded_facts_and_never_asks_the_model(tmp_path, monkeypatch) -> None:
    """2026-12-16：第三笔起读 Excel 单据要问模型，主进程汇总时重读转出来的单据，拿这台数据盘上下发的 key 真问了 42 次。
    记着硬数据的就用记着的（子进程在沙箱里拿测试 key 读的）；没记的老存档也不问模型地读；主进程里问模型直接抛。"""
    from bll.ai import llm_client
    from bll.formats import column_map

    openpyxl = pytest.importorskip("openpyxl")
    asked = []
    monkeypatch.setattr(column_map, "ask_model", lambda prompt: asked.append(prompt) or {})
    wb = openpyxl.Workbook()
    for row in (["客户随手写的表"], ["编号", "宽", "高", "数量", "单价"], ["A-1", 1000, 2000, 2, 300]):
        wb.active.append(row)
    run = _run(tmp_path, "r1", {"ga": [_facts(price=570)]})
    wb.save(run / "ga" / "ours_0.xlsx")
    got = rcg.plan_facts(run, "ga")
    assert got[0][1]["逐片"][0]["单价"] == 570, "记着的那一份为准，转出来的单据不重读"
    gdir = tmp_path / "老存档" / "ga"
    gdir.mkdir(parents=True)
    wb.save(gdir / "ours_0.xlsx")
    (gdir / "summary.json").write_text(json.dumps({"plans": [{"n": 0, "diff": []}]}), encoding="utf-8")
    rcg.plan_facts(tmp_path / "老存档", "ga")
    assert asked == [], "没记硬数据的老存档也不问模型"

    before = llm_client.chat
    with rcg._parent_never_asks():  # noqa: SLF001
        with pytest.raises(RuntimeError, match="主进程不问模型"):
            llm_client.chat([{"role": "user", "content": "x"}])
        with pytest.raises(RuntimeError):
            llm_client._send(None, None, stream=False, watch=None, should_stop=None)  # noqa: SLF001
    assert llm_client.chat is before, "出来时换回去（测试在同一个进程里调 main）"


def test_the_stability_table_counts_rounds_shapes_and_each_problem(tmp_path, capsys) -> None:
    groups = {"ga": {"name": "甲组", "expect": [cf.bless(_facts())]}, "gb": {"name": "乙组", "expect": [cf.bless(_facts())]}}
    runs = [_run(tmp_path, "第1遍", {"ga": [_facts()], "gb": [_facts()]}),
            _run(tmp_path, "第2遍", {"ga": [_facts(price=570)], "gb": "崩"}),
            _run(tmp_path, "第3遍", {"ga": [_facts()], "gb": [_facts(rows=1)]})]
    table = rcg.stability(["ga", "gb"], groups, runs)
    a, b = table["ga"][0], table["gb"][0]
    assert a["判"] == [cf.OK, cf.WRONG, cf.OK] and a["几种样子"] == 2
    assert sorted(a["不对的"].values()) == [1, 1], "两行的单价各不对一遍"
    assert b["判"] == [cf.OK, "没跑成", cf.WRONG] and b["几种样子"] == 2
    assert any("这一行" in ln for ln in b["不对的"])
    wrong = rcg.print_stability(table, groups, 3)
    out = capsys.readouterr().out
    assert wrong is True and "ga 甲组 产物0：对 错 对" in out and "2/3 遍全对" in out and "1/3 遍：" in out
    assert "没跑成" in out
    assert rcg.print_stability(rcg.stability(["ga"], groups, runs[:1]), groups, 1) is False


def test_the_baseline_gets_one_row_per_round_per_group_with_one_timestamp(tmp_path) -> None:
    groups = {"ga": {"name": "甲组", "expect": [cf.bless(_facts())]}}
    runs = [_run(tmp_path, "第1遍", {"ga": [_facts()]}), _run(tmp_path, "第2遍", {"ga": [_facts(price=1)]})]
    target = tmp_path / "账" / "比对组基准.jsonl"
    rcg.append_baseline(["ga"], groups, runs, once=True, note="", path=target)
    rows = [json.loads(x) for x in target.read_text(encoding="utf-8").splitlines()]
    assert [(r["组"], r["遍"], r["共几遍"], r["判"], r["跑两遍"], r["本厂资料"]) for r in rows] == [
        ("ga", 1, 2, [cf.OK], "关", "jxqc"), ("ga", 2, 2, [cf.WRONG], "关", "jxqc")]
    assert len({r["时间"] for r in rows}) == 1 and rows[1]["不对的"]
    rcg.append_baseline(["ga"], groups, [_run(tmp_path, "崩的", {"ga": "崩"})], once=False, note="换过模型", path=target)
    last = json.loads(target.read_text(encoding="utf-8").splitlines()[-1])
    assert last["判"] == ["没跑成"] and last["另说"] == "换过模型" and last["跑两遍"] == "开"


def test_keys_are_scrubbed_from_the_model_config_kept_with_a_tape() -> None:
    cfg = {"mock": False, "text": {"base_url": "https://x", "model": "m", "api_key": "sk-secret"},
           "extra": [{"access_token": "t", "name": "n"}]}
    got = rcg._without_keys(cfg)  # noqa: SLF001
    assert "sk-secret" not in json.dumps(got, ensure_ascii=False) and got["text"]["model"] == "m"
    assert got["extra"][0]["name"] == "n" and got["extra"][0]["access_token"] != "t"


def test_a_given_model_config_with_the_same_models_is_not_a_different_run(tmp_path) -> None:
    """`--llm` 换一份模型配置（2026-12-14 用户：「用中融的 api 跑」）：只换 key 不算「另说」，模型名不一样才记（发版闸门不认）。"""
    test_key = tmp_path / "llm.test.yaml"
    test_key.write_text("text: {model: qwen4-max, api_key: sk-a}\nvision: {model: qwen4-max, api_key: sk-a}\n", encoding="utf-8")
    same = tmp_path / "llm.yaml"
    same.write_text("text: {model: qwen4-max, api_key: sk-b}\nvision: {model: qwen4-max, api_key: sk-b}\n", encoding="utf-8")
    other = tmp_path / "other.yaml"
    other.write_text("text: {model: qwen-x, api_key: sk-c}\nvision: {model: qwen4-max, api_key: sk-c}\n", encoding="utf-8")
    assert rcg._other_models(same, test_key) == ""  # noqa: SLF001
    said = rcg._other_models(other, test_key)  # noqa: SLF001
    assert "other.yaml" in said and "qwen-x" in said and "sk-" not in said
    groups = tmp_path / "清单.json"
    groups.write_text(json.dumps({"groups": {"g1": {"name": "组1"}}}, ensure_ascii=False), encoding="utf-8")
    assert rcg.main(["--llm", str(tmp_path / "gone.yaml"), "--groups-file", str(groups), "--once"]) == 2
