# -*- coding: utf-8 -*-
"""比对组的回放进全套测试（`tools/compare_replay.py`，2026-11-24）。

用户：「整理功能里面有很多当下改了的错误，当下没出错，过一阵子又出错……能否系统性排除问题。」真跑多遍治模型每次答得不一样；
这里治另一头：**程序后来的改动把以前兜住的情形放了过去**。回放库（`docs/比对组/回放/`，真实单据、不进 git）里每一盘是
某一遍真跑时模型的全部回答，这里不花钱、不联网把它放给现在的程序，转出来的单据硬数据要对得上这一组认定过的标准——
改了整理那条路上的任何一处，跑全套测试就知道哪一组变了。别的电脑上没有回放库，那一条跳过。

另外钉住回放这一层自己的判法（合成数据）：
- 一盘站不站得住：对不上盘、崩了、「该是对」的没判成对 = 站不住；「已知」不对的那几盘，硬数据悄悄变了样 = 站不住，
  现在全对了 = 提醒把它转正；
- 同一种答法只收一盘、放不通的不收、一组留的盘数有上限（判成不对的留着）；
- 输入文件变了的那一盘不放、说出来。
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
import compare_replay as cr  # noqa: E402

from bll.formats import column_map  # noqa: E402

TAPES = cr.tapes()
#: 问模型「哪一列是什么」的真问法（收集用例时取，conftest 还没换上替身）：回放时照盘里录的回答答，不用替身
#: （2026-12-15 `column_map`；替身答的跟真模型不一样，盘里那一问就成了没用上的回答）
_REAL_ASK_COLUMNS = column_map.ask_model


# ---------------------------------------------------------------- 回放库里的每一盘

@pytest.mark.rule_review
@pytest.mark.wording_pass
@pytest.mark.twice_pass
@pytest.mark.parametrize("tape_dir", TAPES or [None],
                         ids=[f"{t.parent.name}/{t.name}" for t in TAPES] or ["这台电脑上没有回放库"])
def test_a_recorded_run_still_turns_into_the_right_document(tape_dir, tmp_path, monkeypatch) -> None:
    if tape_dir is None:
        pytest.skip("这台电脑上没有回放库（docs/比对组/回放 不进 git）")
    meta = json.loads((tape_dir / "meta.json").read_text(encoding="utf-8-sig"))
    monkeypatch.setattr(column_map, "ask_model", _REAL_ASK_COLUMNS)
    result = cr.replay(tape_dir, tmp_path, patch=monkeypatch.setattr)
    if result["跳过"]:
        pytest.skip(result["跳过"])
    problems = cr.settle(result, meta)
    assert not problems, "\n".join(problems + ["—— 这一盘放的时候说的最后几句："] + result.get("log", [])[-12:])


def test_replay_stops_the_clock_at_the_moment_the_tape_was_recorded(tmp_path, monkeypatch) -> None:
    """2026-12-09 打 1.30.0 时组9 一盘 12-08 手改的「已知」盘第二天就红了：硬数据的指纹里有开单当天的订货时间。
    放一盘时北京时间要停在 `meta.json`「时间」那一刻（读不出就照现在的钟）。不要回放库：转那一步换成只看一眼钟。"""
    from bll import clock

    recorded = cr.recorded_at({"时间": "2026-12-08 21:35:00"})
    assert recorded.isoformat() == "2026-12-08T21:35:00+08:00"
    assert cr.recorded_at({"时间": "昨天"}) is None and cr.recorded_at({}) is None

    tape = tmp_path / "g0" / "盘"
    tape.mkdir(parents=True)
    (tape / "meta.json").write_text(json.dumps({"组": "g0", "时间": "2026-12-08 21:35:00", "spec": {"inputs": []}},
                                               ensure_ascii=False), encoding="utf-8")
    (tape / "tape.json").write_text(json.dumps({"问模型": []}), encoding="utf-8")
    seen: list[str] = []
    monkeypatch.setattr(cr.rcg, "convert", lambda spec, work, say: seen.append(clock.today_str()) or [])
    cr.replay(tape, tmp_path / "work", patch=monkeypatch.setattr, expect=[])
    assert seen == ["2026-12-08"]


# ---------------------------------------------------------------- 站不站得住

def _result(*verdicts, sigs=None, **kw) -> dict:
    products = [{"n": i, "判": v, "不对的": [] if v == cf.OK else [f"第 {i} 份某一格不对"], "指纹": (sigs or {}).get(i, f"s{i}")}
                for i, v in enumerate(verdicts)]
    return {"产物": products, "misses": [], "unused": [], "档": [], "跳过": "", **kw}


def test_a_must_pass_tape_stands_only_when_every_product_is_right() -> None:
    meta = {"回放该是": cr.MUST_PASS}
    assert cr.settle(_result(cf.OK, cf.OK), meta) == []
    bad = cr.settle(_result(cf.OK, cf.WRONG), meta)
    assert len(bad) == 1 and "产物 1 判成「错」" in bad[0] and "某一格不对" in bad[0]
    assert cr.settle(_result(cf.ASK), meta), "该有数的格子空着也算没站住"
    assert cr.settle(_result(cf.OK), {}) == [], "没写该是什么 = 该是对"


def test_a_miss_or_a_crash_never_stands() -> None:
    meta = {"回放该是": cr.MUST_PASS}
    assert "对不上盘" in cr.settle(_result(cf.OK, misses=["ai_form._ask｜m｜文字"]), meta)[0]
    assert "崩了" in cr.settle(_result(cf.OK, 崩了="ValueError('x')"), meta)[0]
    assert cr.settle({"产物": [], "misses": [], "跳过": ""}, meta) == ["一份产物都没出"]


def test_a_known_bad_tape_may_stay_as_it_was_but_not_change_shape() -> None:
    meta = {"回放该是": cr.KNOWN_BAD, "回放指纹": ["abc"]}
    assert cr.settle(_result(cf.WRONG, sigs={0: "abc"}), meta) == [], "还是收进来时那个样子：站得住"
    changed = cr.settle(_result(cf.WRONG, sigs={0: "xyz"}), meta)
    assert len(changed) == 1 and "变了个样" in changed[0]
    promoted = cr.settle(_result(cf.OK, sigs={0: "new"}), meta)
    assert len(promoted) == 1 and "现在全对了" in promoted[0] and cr.MUST_PASS in promoted[0]


def test_a_skipped_tape_is_not_judged() -> None:
    assert cr.settle({"跳过": "输入文件变了", "产物": [], "misses": ["x"]}, {}) == []


# ---------------------------------------------------------------- 收进回放库

def _tape(*answers) -> dict:
    return {"版本": 1, "问模型": [{"谁问的": "ai_form._ask", "模型": "m", "回答": a} for a in answers], "文档解析": []}


def _run_dir(root: Path, rounds: dict[str, dict]) -> Path:
    """造一轮真跑的结果：{遍的名字: 那一遍 g9 录下来的一盘}。"""
    for name, tape in rounds.items():
        folder = root / name / "g9" / "回放"
        folder.mkdir(parents=True)
        (folder / "tape.json").write_text(json.dumps(tape, ensure_ascii=False), encoding="utf-8")
        (folder / "meta.json").write_text(json.dumps({"组": "g9", "时间": f"2026-11-24 10:0{len(name)}:00"},
                                                    ensure_ascii=False), encoding="utf-8")
        (folder / "pages.json").write_text("{}", encoding="utf-8")
    return root


def test_the_answers_key_tells_two_ways_of_answering_apart() -> None:
    assert cr.answers_key(_tape("甲", "乙")) == cr.answers_key(_tape("甲", "乙"))
    assert cr.answers_key(_tape("甲", "乙")) != cr.answers_key(_tape("甲", "丙"))
    refused = {"问模型": [{"错": {"话": "内容审核没过"}}], "文档解析": []}
    assert cr.answers_key(refused) != cr.answers_key(_tape(""))


def test_keeping_takes_each_way_of_answering_once(tmp_path, monkeypatch) -> None:
    run = _run_dir(tmp_path / "run", {"第1遍": _tape("甲"), "第2遍": _tape("甲"), "第3遍": _tape("乙")})
    lib = tmp_path / "lib"
    played = []

    def fake_child(tape_dir, work):
        played.append(tape_dir)
        wrong = "乙" in (tape_dir / "tape.json").read_text(encoding="utf-8")
        return _result(cf.WRONG if wrong else cf.OK, sigs={0: "bad" if wrong else "good"})

    monkeypatch.setattr(cr, "_replay_in_child", fake_child)
    said = cr.keep(run, ["g9"], library=lib)
    kept = cr.tapes("g9", lib)
    assert len(kept) == 2 and len(played) == 2, "一字不差的第二遍不再放、不再收"
    metas = [json.loads((t / "meta.json").read_text(encoding="utf-8")) for t in kept]
    assert sorted(m["回放该是"] for m in metas) == sorted([cr.MUST_PASS, cr.KNOWN_BAD])
    bad = next(m for m in metas if m["回放该是"] == cr.KNOWN_BAD)
    assert bad["回放指纹"] == ["bad"] and bad["收进来时"]["判"] == [cf.WRONG]
    assert all((t / "pages.json").is_file() for t in kept), "那一遍用的规则快照跟着收进来"
    assert len(said) == 2 and all("收了" in s for s in said)
    assert cr.keep(run, ["g9"], library=lib) == [], "再收一次：都见过了"


def test_a_tape_that_does_not_replay_is_not_kept(tmp_path, monkeypatch) -> None:
    run = _run_dir(tmp_path / "run", {"第1遍": _tape("甲")})
    monkeypatch.setattr(cr, "_replay_in_child", lambda t, w: _result(cf.OK, misses=["ai_form._ask｜m｜文字"]))
    said = cr.keep(run, ["g9"], library=tmp_path / "lib")
    assert cr.tapes("g9", tmp_path / "lib") == [] and "没收" in said[0] and "对不上盘" in said[0]


def test_a_group_keeps_a_limited_number_and_the_wrong_ones_stay(tmp_path, monkeypatch) -> None:
    run = _run_dir(tmp_path / "run", {"第1遍": _tape("对一"), "第2遍": _tape("错"), "第3遍": _tape("对二"),
                                      "第4遍": _tape("对三")})

    def fake_child(tape_dir, work):
        wrong = "错" in (tape_dir / "tape.json").read_text(encoding="utf-8")
        return _result(cf.WRONG if wrong else cf.OK)

    monkeypatch.setattr(cr, "_replay_in_child", fake_child)
    cr.keep(run, ["g9"], library=tmp_path / "lib", limit=2)
    kept = cr.tapes("g9", tmp_path / "lib")
    wants = [json.loads((t / "meta.json").read_text(encoding="utf-8"))["回放该是"] for t in kept]
    assert len(kept) == 2 and cr.KNOWN_BAD in wants, "让位的是判成对的老盘，不对的那一盘留着"


def test_kept_tapes_do_not_take_a_slot(tmp_path, monkeypatch) -> None:
    """写了「留着」的手改盘不占一组的名额：名额满了让位的不该是真跑录音（2026-12-08）。"""
    lib = tmp_path / "lib"
    for i in range(3):
        hand = lib / "g9" / f"2026-12-08-210{i}-hand0{i}"
        hand.mkdir(parents=True)
        (hand / "meta.json").write_text(json.dumps({"组": "g9", "回放该是": cr.MUST_PASS, "留着": "手改"},
                                                  ensure_ascii=False), encoding="utf-8")
        (hand / "tape.json").write_text(json.dumps(_tape(f"手{i}"), ensure_ascii=False), encoding="utf-8")
    run = _run_dir(tmp_path / "run", {"第1遍": _tape("对一"), "第2遍": _tape("对二")})
    monkeypatch.setattr(cr, "_replay_in_child", lambda t, w: _result(cf.OK, sigs={0: t.name}))
    cr.keep(run, ["g9"], library=lib, limit=2)
    names = [t.name for t in cr.tapes("g9", lib)]
    assert len(names) == 5 and sum(n.startswith("2026-12-08-210") for n in names) == 3


def test_a_tape_whose_inputs_changed_is_not_replayed(tmp_path, monkeypatch) -> None:
    import run_compare_groups as rcg

    group_dir = tmp_path / "比对组"
    (group_dir / "某组").mkdir(parents=True)
    src = group_dir / "某组" / "输入.txt"
    src.write_text("原来的内容", encoding="utf-8")
    monkeypatch.setattr(rcg, "GROUP_DIR", group_dir)
    meta = {"组": "某组", "输入指纹": {"某组/输入.txt": rcg._file_sha(src), "某组/没了.txt": "0" * 64},  # noqa: SLF001
            "spec": {"inputs": ["某组/输入.txt"]}}
    assert cr.inputs_changed(meta) == ["某组/没了.txt（不在了）"]
    src.write_text("改过了", encoding="utf-8")
    assert "某组/输入.txt（内容变了）" in cr.inputs_changed(meta)
    tape_dir = tmp_path / "盘"
    tape_dir.mkdir()
    (tape_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    (tape_dir / "tape.json").write_text(json.dumps(_tape("甲"), ensure_ascii=False), encoding="utf-8")
    got = cr.replay(tape_dir, tmp_path / "work", patch=monkeypatch.setattr, expect=[])
    assert got["跳过"].startswith("输入文件和录的时候不一样了") and got["产物"] == []
