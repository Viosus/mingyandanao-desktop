# -*- coding: utf-8 -*-
"""每周自动真跑比对组（`tools/weekly_compare.py`，2026-11-24 用户拍板「每周自动跑」）。

这里不真跑（那要模型与钱）：钉的是那一份脚本自己——叫的是哪条命令、日志与摘要落在哪、摘要怎么数、旧的几轮怎么删。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import weekly_compare  # noqa: E402


def _table(run_dir: Path, table: dict) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "稳定性.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")


def test_the_summary_names_the_groups_that_went_wrong(tmp_path) -> None:
    run = tmp_path / "20261130_073000"
    _table(run, {"g1": {"0": {"判": ["对", "对"]}}, "g3": {"0": {"判": ["对", "错"]}},
                 "g2": {"0": {"判": ["问人", "问人"]}, "1": {"判": ["对", "对"]}}, "g9": {"0": {"判": ["没跑成", "对"]}}})
    got = weekly_compare.summary_of(run, 3, "20261130_073000", tmp_path / "x.log")
    assert got["有错的"] == ["g3"] and got["问人的"] == ["g2"] and got["没跑成的"] == ["g9"]
    assert got["退出码"] == 3 and got["目录"] == str(run)
    # 那一轮连稳定性表都没写出来（没跑起来）：摘要照样交，三样都是空的
    empty = weekly_compare.summary_of(tmp_path / "没有", 2, "x", tmp_path / "x.log")
    assert empty["有错的"] == [] and empty["没跑成的"] == [] and empty["退出码"] == 2


def test_only_the_latest_runs_keep_their_products(tmp_path, monkeypatch) -> None:
    weekly = tmp_path / "weekly"          # tmp_path 里另有 conftest 放的沙箱目录，另起一层
    weekly.mkdir()
    monkeypatch.setattr(weekly_compare, "WEEKLY", weekly)
    for i in range(1, 10):
        (weekly / f"2026110{i}_073000").mkdir()
        (weekly / f"2026110{i}_073000.log").write_text("x", encoding="utf-8")
    gone = weekly_compare.prune(keep=6)
    assert gone == ["20261101_073000", "20261102_073000", "20261103_073000"]
    assert sorted(p.name for p in weekly.iterdir() if p.is_dir())[0] == "20261104_073000"
    assert len(list(weekly.glob("*.log"))) == 9, "日志都留着"
    assert weekly_compare.prune(keep=6) == []


def test_one_run_writes_the_log_and_the_summary(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(weekly_compare, "WEEKLY", tmp_path / "weekly")
    monkeypatch.setattr(weekly_compare, "LAST", tmp_path / "weekly-last.json")
    seen = {}

    class Done:
        returncode = 3

    def fake_run(cmd, cwd=None, stdout=None, stderr=None):
        seen["cmd"] = [str(c) for c in cmd]
        out = Path(seen["cmd"][seen["cmd"].index("--out") + 1])
        _table(out, {"g3": {"0": {"判": ["错", "对"]}}})
        stdout.write("## 稳定性\n")
        return Done()

    monkeypatch.setattr(weekly_compare.subprocess, "run", fake_run)
    assert weekly_compare.main([]) == 3
    cmd = seen["cmd"]
    assert cmd[3].endswith("run_compare_groups.py") and cmd[4:7] == ["--once", "--repeat", "2"]
    last = json.loads((tmp_path / "weekly-last.json").read_text(encoding="utf-8"))
    assert last["有错的"] == ["g3"] and last["退出码"] == 3
    log = Path(last["日志"]).read_text(encoding="utf-8")
    assert "## 稳定性" in log and log.rstrip().endswith("exit=3")
    assert Path(last["目录"]).parent == tmp_path / "weekly"
    # 跑完归一次因：日志里在 exit= 那一行之前，摘要里有每一边几条，那一轮里落了归因文件
    assert log.index("## 归因") < log.index("exit=3")
    assert set(last["归因"]) == {"服务", "模型", "我们", "要人看"} and last["归因说明"] == []
    assert Path(last["归因文件"]).is_file()


def test_a_failed_blame_still_leaves_the_summary(tmp_path, monkeypatch) -> None:
    import compare_blame

    monkeypatch.setattr(weekly_compare, "WEEKLY", tmp_path / "weekly")
    monkeypatch.setattr(weekly_compare, "LAST", tmp_path / "weekly-last.json")

    class Done:
        returncode = 0

    def boom(_run_dir, groups=None):
        raise ValueError("标准读不出")

    monkeypatch.setattr(weekly_compare.subprocess, "run", lambda *a, **k: Done())
    monkeypatch.setattr(compare_blame, "blame_round", boom)
    assert weekly_compare.main([]) == 0
    last = json.loads((tmp_path / "weekly-last.json").read_text(encoding="utf-8"))
    assert last["归因没做成"].startswith("归因没做成：ValueError")
    assert Path(last["日志"]).read_text(encoding="utf-8").rstrip().endswith("exit=0")


def test_the_batch_wrapper_only_starts_the_script() -> None:
    raw = (ROOT / "tools" / "weekly_compare.bat").read_bytes()
    assert all(b < 128 for b in raw), "批处理里只许 ASCII（计划任务起的 cmd 不设代码页）"
    text = raw.decode("ascii")
    assert "tools\\weekly_compare.py" in text and 'cd /d "%~dp0.."' in text
    assert "publish" not in text.lower()
