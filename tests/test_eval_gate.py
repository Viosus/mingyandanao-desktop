# -*- coding: utf-8 -*-
"""发版前的评测闸门（`tools/eval_gate.py` + `publish_release` 的接线，2026-11-08）。

要钉住的：没记录拦、太旧拦、三份真值有一份错拦、评测之后转格式那一层改过拦、只改界面不拦；`--allow-stale-eval` 放得过但留痕；
`main` 在构建闸门之后、签名之前问它。纯函数、不碰 git（`changed` 换成假的）。"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import eval_gate  # noqa: E402

NOW = datetime(2026, 11, 8, 12, 0, 0)


def _row(name, *, when="2026-11-08 10:00:00", wrong=0, filled=(), head="abc1234", **extra):
    return {"时间": when, "git_head": head, "样本": name, "对": 12, "错": wrong, "本该空着却填了": list(filled), **extra}


def _good_run(**kw):
    return [_row(n, **kw) for n in eval_gate.REQUIRED]


def test_a_fresh_clean_run_with_nothing_changed_since_passes():
    assert eval_gate.problems(_good_run(), now=NOW, changed=lambda head: []) == []


def test_no_record_is_a_reason():
    reasons = eval_gate.problems([], now=NOW, changed=lambda head: [])
    assert len(reasons) == 1 and "没有评测记录" in reasons[0] and "measure_doc_fill" in reasons[0]


def test_an_old_run_is_a_reason():
    rows = _good_run(when="2026-09-28 10:00:00")
    reasons = eval_gate.problems(rows, now=NOW, changed=lambda head: [])
    assert any("超过 30 天" in r for r in reasons)


def test_a_wrong_cell_or_a_filled_blank_in_any_truth_case_is_a_reason():
    rows = _good_run()
    rows[1]["错"] = 1
    rows[2]["本该空着却填了"] = ["deposit"]
    reasons = eval_gate.problems(rows, now=NOW, changed=lambda head: [])
    assert any("「金昌达」" in r and "错了 1 格" in r for r in reasons)
    assert any("「冠鲁两份」" in r and "本该空着却填了" in r for r in reasons)


def test_a_missing_or_crashed_truth_case_is_a_reason():
    rows = _good_run()[:2] + [_row("冠鲁两份", **{"崩了": "RuntimeError"})]
    reasons = eval_gate.problems(rows, now=NOW, changed=lambda head: [])
    assert any("「冠鲁两份」那一份没跑成" in r for r in reasons)
    rows = _good_run()[:2]
    reasons = eval_gate.problems(rows, now=NOW, changed=lambda head: [])
    assert any("没有「冠鲁两份」" in r for r in reasons)


def test_a_run_on_another_companys_profile_and_rules_does_not_count():
    """2026-11-17 用户：「所有的测试以锦绣前程这边的结果为准」——照别家的本厂资料与规则跑出来的那一轮不算数；
    老记录没有「本厂资料」这一格的照旧认。"""
    rows = _good_run(**{"本厂资料": eval_gate.TEST_COMPANY})
    assert eval_gate.problems(rows, now=NOW, changed=lambda head: []) == []
    assert eval_gate.problems(_good_run(), now=NOW, changed=lambda head: []) == []      # 老记录
    rows = _good_run(**{"本厂资料": eval_gate.TEST_COMPANY})
    rows[0]["本厂资料"] = "other"
    reasons = eval_gate.problems(rows, now=NOW, changed=lambda head: [])
    assert len(reasons) == 1
    assert "「青岛沐鑫」" in reasons[0] and "「other」" in reasons[0] and eval_gate.TEST_COMPANY in reasons[0]


def test_changes_to_the_watched_layer_after_the_run_are_a_reason_but_ui_changes_are_not():
    rows = _good_run()
    reasons = eval_gate.problems(rows, now=NOW, changed=lambda head: ["bll/formats/ai_form.py"])
    assert len(reasons) == 1 and "abc1234" in reasons[0] and "bll/formats/ai_form.py" in reasons[0]
    assert eval_gate.problems(rows, now=NOW, changed=lambda head: []) == []
    # 那个提交查不到也是理由（不是放行）
    assert any("查不到" in r for r in eval_gate.problems(rows, now=NOW, changed=lambda head: None))


def test_only_the_latest_run_counts():
    old_bad = [_row(n, when="2026-11-01 09:00:00", wrong=3) for n in eval_gate.REQUIRED]
    assert eval_gate.problems(old_bad + _good_run(), now=NOW, changed=lambda head: []) == []
    new_bad = [_row("金昌达", when="2026-11-08 11:00:00", wrong=1)]
    reasons = eval_gate.problems(_good_run() + new_bad, now=NOW, changed=lambda head: [])
    assert reasons and all("金昌达" in r or "没有「" in r for r in reasons)


def test_rows_are_read_from_jsonl_with_bom_and_junk_lines(tmp_path):
    p = tmp_path / "基准.jsonl"
    p.write_text("﻿" + json.dumps(_row("金昌达"), ensure_ascii=False) + "\nnot json\n\n", encoding="utf-8")
    rows = eval_gate.read_rows(p)
    assert len(rows) == 1 and rows[0]["样本"] == "金昌达"
    assert eval_gate.read_rows(tmp_path / "没有.jsonl") == []


def test_watched_paths_cover_the_conversion_layer():
    assert "bll/formats" in eval_gate.WATCHED and "config/prompt_knowledge_rules.md" in eval_gate.WATCHED
    assert set(eval_gate.REQUIRED) == {"青岛沐鑫", "金昌达", "冠鲁两份"}


def test_publish_main_asks_the_eval_gate_after_the_build_gate(monkeypatch, tmp_path, capsys):
    import bll.config
    from tools import publish_release as pr

    from bll.version import VERSION

    setup = tmp_path / "dist_installer" / f"ERPF-Setup-{VERSION}.exe"
    setup.parent.mkdir()
    setup.write_bytes(b"x")
    monkeypatch.setattr(pr, "ROOT", tmp_path)
    monkeypatch.setattr(bll.config, "load_paths_config",
                        lambda: {"web_release": {"ssh_target": "root@example", "remote_dir": "/srv/erpf"}})
    monkeypatch.setattr(pr, "_passes_publish_gate", lambda *a, **k: True)
    # 更新公告那一道（2026-12-07）排在前面，这条用例验的是评测闸门：放行它
    monkeypatch.setattr(pr, "_passes_notes_gate", lambda *a, **k: (True, ""))
    monkeypatch.setattr(eval_gate, "check", lambda *a, **k: (False, ["没有评测记录"]))
    uploaded: list = []
    monkeypatch.setattr(pr, "load_signing_key", lambda cfg: (uploaded.append("key"), (b"k", ""))[1])
    assert pr.main([]) == 1, "评测闸门不过就停"
    out = capsys.readouterr().out
    assert "评测闸门不通过" in out and "没有评测记录" in out and "allow-stale-eval" in out
    assert not uploaded, "停在签名之前，连私钥都没去读"
    # 逃生口：放行、留痕
    monkeypatch.setattr(pr, "load_signing_key", lambda cfg: (None, "停在这里（用例）"))
    assert pr.main(["--allow-stale-eval"]) == 1          # 到了签名那一步才因为没私钥停下
    out = capsys.readouterr().out
    assert "已用 --allow-stale-eval 跳过评测闸门" in out and "停在这里（用例）" in out
    log = (tmp_path / "dist_installer" / "publish.log").read_text(encoding="utf-8")
    assert "--allow-stale-eval" in log and "没有评测记录" in log


def test_dry_run_reports_the_eval_gate_without_blocking(monkeypatch, tmp_path, capsys):
    import bll.config
    from bll.version import VERSION
    from tools import publish_release as pr

    setup = tmp_path / "dist_installer" / f"ERPF-Setup-{VERSION}.exe"
    setup.parent.mkdir()
    setup.write_bytes(b"x")
    monkeypatch.setattr(pr, "ROOT", tmp_path)
    monkeypatch.setattr(bll.config, "load_paths_config",
                        lambda: {"web_release": {"ssh_target": "root@example", "remote_dir": "/srv/erpf"}})
    monkeypatch.setattr(pr, "check_build_is_publishable", lambda *a, **k: (True, []))
    monkeypatch.setattr(pr, "load_signing_key", lambda cfg: (None, "没有私钥（用例）"))
    monkeypatch.setattr(eval_gate, "check", lambda *a, **k: (False, ["评测太旧"]))
    assert pr.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "评测闸门：不通过" in out and "评测太旧" in out


# ---------------------------------------------------------------- 比对组那一半（2026-11-24）

WANTED = {"g3": "组3", "g9": "组9"}


def _group_rows(key="g3", *, when="2026-11-08 10:00:00", verdicts=(("对",), ("对",)), head="abc1234", **extra):
    return [{"时间": when, "git_head": head, "组": key, "遍": i, "共几遍": len(verdicts), "判": list(v), "不对的": [],
             "本厂资料": eval_gate.TEST_COMPANY, "另说": "", **extra} for i, v in enumerate(verdicts, 1)]


def _all_good():
    return _group_rows("g3") + _group_rows("g9")


def test_every_blessed_group_run_twice_and_right_passes():
    assert eval_gate.group_problems(_all_good(), WANTED, now=NOW, changed=lambda head: []) == []


def test_a_group_without_a_run_or_run_only_once_is_a_reason():
    reasons = eval_gate.group_problems(_group_rows("g3"), WANTED, now=NOW, changed=lambda head: [])
    assert len(reasons) == 1 and "「组9」没有真跑记录" in reasons[0] and "run_compare_groups" in reasons[0]
    rows = _group_rows("g3") + _group_rows("g9", verdicts=(("对",),))
    reasons = eval_gate.group_problems(rows, WANTED, now=NOW, changed=lambda head: [])
    assert len(reasons) == 1 and "只跑了 1 遍" in reasons[0]


def test_a_wrong_document_in_any_round_is_a_reason_but_asking_is_let_through(capsys):
    rows = _group_rows("g3", verdicts=(("对",), ("错",))) + _group_rows("g9", verdicts=(("问人",), ("对",)))
    rows[1]["不对的"] = ["逐片「A-1」的单价不对：应为 370，转出来是 570"]
    reasons = eval_gate.group_problems(rows, WANTED, now=NOW, changed=lambda head: [])
    assert len(reasons) == 1 and "「组3」第 2 遍" in reasons[0] and "单价不对" in reasons[0]
    assert eval_gate.group_problems(_group_rows("g3") + _group_rows("g9", verdicts=(("问人",), ("对",))), WANTED,
                                    now=NOW, changed=lambda head: []) == []
    assert "1 份产物是「问人」" in capsys.readouterr().out
    crashed = _group_rows("g3") + _group_rows("g9", verdicts=(("没跑成",), ("对",)))
    assert any("「组9」第 1 遍没跑成" in r for r in eval_gate.group_problems(crashed, WANTED, now=NOW,
                                                                        changed=lambda head: []))


def test_only_each_groups_latest_run_counts_and_special_runs_do_not():
    old_bad = _group_rows("g3", when="2026-11-01 09:00:00", verdicts=(("错",), ("错",)))
    assert eval_gate.group_problems(old_bad + _all_good(), WANTED, now=NOW, changed=lambda head: []) == []
    patched = _group_rows("g9", when="2026-11-08 11:00:00", 另说="规则快照照 rules_x 改过")
    reasons = eval_gate.group_problems(_all_good() + patched, WANTED, now=NOW, changed=lambda head: [])
    assert len(reasons) == 1 and "不是照平常的样子跑的" in reasons[0]
    other = _group_rows("g9", when="2026-11-08 11:00:00", 本厂资料="other")
    assert any("「other」" in r for r in eval_gate.group_problems(_all_good() + other, WANTED, now=NOW,
                                                              changed=lambda head: []))
    stale = _group_rows("g9", when="2026-09-01 11:00:00")
    assert any("超过 30 天" in r for r in eval_gate.group_problems(_group_rows("g3") + stale, WANTED, now=NOW,
                                                                changed=lambda head: []))


def test_changes_after_the_group_runs_are_one_reason_naming_the_groups():
    reasons = eval_gate.group_problems(_all_good(), WANTED, now=NOW, changed=lambda head: ["bll/formats/ai_form.py"])
    assert len(reasons) == 1 and "组3、组9" in reasons[0] and "bll/formats/ai_form.py" in reasons[0]
    assert any("查不到" in r for r in eval_gate.group_problems(_all_good(), WANTED, now=NOW, changed=lambda head: None))


def test_check_reads_both_halves_and_skips_the_groups_where_there_are_none(tmp_path, monkeypatch, capsys):
    base = tmp_path / "基准.jsonl"
    base.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in _good_run()), encoding="utf-8")
    groups = tmp_path / "比对组基准.jsonl"
    groups.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in _group_rows("g3", verdicts=(("错",), ("对",)))),
                      encoding="utf-8")
    monkeypatch.setattr(eval_gate, "changed_since", lambda head, *a, **k: [])
    monkeypatch.setattr(eval_gate, "problems", lambda rows, now, changed=None: [])
    ok, reasons = eval_gate.check(now=NOW, path=base, group_path=groups, wanted={"g3": "组3"})
    assert not ok and len(reasons) == 1 and "「组3」第 1 遍" in reasons[0]
    monkeypatch.setattr(eval_gate, "wanted_groups", lambda: None)
    ok, reasons = eval_gate.check(now=NOW, path=base, group_path=groups)
    assert ok and reasons == []
    assert "没有比对组" in capsys.readouterr().out


def test_the_group_baseline_is_the_file_the_runner_appends_to():
    sys.path.insert(0, str(ROOT / "tools"))
    import run_compare_groups as rcg

    assert rcg.BASELINE == eval_gate.GROUP_BASELINE
    assert "run_compare_groups" in eval_gate.HOW_TO_RUN_GROUPS and f"--repeat {eval_gate.MIN_REPEAT}" in eval_gate.HOW_TO_RUN_GROUPS


def test_a_document_wrong_only_in_known_unstable_cells_is_let_through_and_said(capsys):
    """2026-11-24：标准里写明「已知不稳」的那几样（量过、记在案、还没由程序兜住）不拦发版，放行时说一句有几份。"""
    rows = _group_rows("g3", verdicts=(("已知",), ("对",))) + _group_rows("g9")
    assert eval_gate.group_problems(rows, WANTED, now=NOW, changed=lambda head: []) == []
    assert "记在案的不稳" in capsys.readouterr().out
    rows = _group_rows("g3", verdicts=(("已知", "错"), ("对", "对"))) + _group_rows("g9")
    assert any("硬数据有错" in r for r in eval_gate.group_problems(rows, WANTED, now=NOW, changed=lambda head: []))
