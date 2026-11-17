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
