# -*- coding: utf-8 -*-
"""每周自动真跑比对组，把稳定性表存下来（2026-11-24 用户拍板「每周自动跑」）。

为什么要定期跑：整理页转单据「当下改了、过一阵子又出错」查下来不是后来坏了，是同一份原件几遍转出来本来就不一样，
而平时只在改了代码之后才真跑——模型服务那一头变了（换了模型的小版本、抄字抄出另一种样子），没人改代码就没人发现。
回放（`tests/test_compare_replay.py`）钉的是「模型答成这样时程序怎么办」，模型自己的答法变没变只有真跑看得出。

开发机上的 Windows 计划任务每周叫一次 `tools/weekly_compare.bat`（它只起这一份）。这一份做的事：
- `run_compare_groups.py --once --repeat 2`（沙箱、测试那把 key、锦绣前程的本厂资料与规则；约 10 元、20 分钟）；
- 每一行输出存进 `build/compare_runs/weekly/<北京时间>.log`，这一轮的产物在同名文件夹里（一轮几十 MB，只留最近 `KEEP` 轮）；
- 结果摘要写 `build/compare_runs/weekly-last.json`：{时间, 目录, 日志, 退出码, 有错的, 问人的, 没跑成的, 归因, 归因说明, 归因文件}；
- 跑完把每一处「错」归一次（`tools/compare_blame.py`，2026-12-14 用户拍板「做归因工具，接进周跑报告」）：断在哪一步、归服务 / 模型 /
  我们 / 要人看；写进那一轮的 `归因.json` / `归因.md`、日志末尾（`exit=` 那一行之前）、摘要的「归因」（每一边几条）与「归因说明」。
  归因没做成不影响这一轮的退出码，摘要里记「归因没做成」。

**新会话动整理那条路之前先看 `weekly-last.json`**：退出码 3 = 有一组判成「错」（印出来的不对），先告诉用户、再照回归网那一套修
（先有一盘红的回放）；退出码 1 = 有一组没跑成（多半是测试那把 key 欠费 / 网不通）；2 = 没跑起来（没有测试 key、没有组清单）。
这一轮新出的答法要收进回放库时：`tools/compare_replay.py keep <那一轮的目录>`。

只在命令行里用，不随安装包发。验证动作不碰真数据盘：真跑全在沙箱里（`measure_doc_fill._sandbox`）。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEEKLY = ROOT / "build" / "compare_runs" / "weekly"
LAST = ROOT / "build" / "compare_runs" / "weekly-last.json"
#: 留最近几轮的产物（日志都留着，产物一轮几十 MB）
KEEP = 6
#: 交给 `run_compare_groups.py` 的参数：只跑一遍那种、每组连跑两遍（发版闸门要的就是「最近一轮连跑 ≥2 遍」）
RUN_ARGS = ["--once", "--repeat", "2"]
#: 摘要里「归因说明」最多列几条（全的在那一轮的 `归因.md`）
BLAME_LINES = 20


def summary_of(run_dir: Path, code: int, stamp: str, log: Path) -> dict:
    """这一轮的摘要：哪几组有「错」、哪几组在问人、哪几组没跑成（照那一轮存下的 `稳定性.json` 数）。"""
    wrong: list[str] = []
    asking: list[str] = []
    failed: list[str] = []
    table = {}
    try:
        table = json.loads((run_dir / "稳定性.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    for key, plans in (table or {}).items():
        verdicts = [v for row in (plans or {}).values() for v in (row.get("判") or [])]
        if "错" in verdicts:
            wrong.append(key)
        if "问人" in verdicts:
            asking.append(key)
        if "没跑成" in verdicts or not verdicts:
            failed.append(key)
    return {"时间": stamp, "目录": str(run_dir), "日志": str(log), "退出码": code, "有错的": wrong, "问人的": asking,
            "没跑成的": failed}


def blame(run_dir: Path) -> tuple[dict, list[str]]:
    """这一轮的每一处「错」归一次（写 `归因.json` / `归因.md`）→ (摘要里那几项, 印进日志的几行)。
    归因是看报告用的，它自己出了岔子不许拖垮这一轮：如实记一句，照样交摘要。"""
    if str(ROOT / "tools") not in sys.path:
        sys.path.insert(0, str(ROOT / "tools"))
    try:
        import compare_blame

        result = compare_blame.blame_round(run_dir)
        _json_file, md = compare_blame.write(run_dir, result) if run_dir.is_dir() else (None, None)
        lines = compare_blame.report_lines(result)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - 归因只是报告，不能让周跑没了摘要
        said = f"归因没做成：{type(exc).__name__}: {exc}"
        return {"归因没做成": said}, [said]
    said = [ln[2:] for ln in lines if ln.startswith("- ")]
    return {"归因": result.get("数") or {}, "归因说明": said[:BLAME_LINES] + ([f"另有 {len(said) - BLAME_LINES} 条见归因文件"]
                                                                      if len(said) > BLAME_LINES else []),
            "归因文件": str(md) if md else ""}, lines


def prune(keep: int = KEEP) -> list[str]:
    """只留最近 `keep` 轮的产物文件夹（名字就是北京时间，照名字排）；日志不删。回删了哪几轮。"""
    if not WEEKLY.is_dir():
        return []
    runs = sorted(p for p in WEEKLY.iterdir() if p.is_dir())
    gone = runs[:-keep] if keep > 0 and len(runs) > keep else []
    for p in gone:
        shutil.rmtree(p, ignore_errors=True)
    return [p.name for p in gone]


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    sys.path.insert(0, str(ROOT))
    from bll import clock

    stamp = clock.stamp()
    WEEKLY.mkdir(parents=True, exist_ok=True)
    run_dir = WEEKLY / stamp
    log = WEEKLY / f"{stamp}.log"
    cmd = [sys.executable, "-X", "utf8", str(ROOT / "tools" / "run_compare_groups.py"), *RUN_ARGS, "--out", str(run_dir),
           *args]
    with log.open("w", encoding="utf-8") as fh:
        fh.write("每周自动真跑：" + " ".join(cmd[3:]) + "\n")
        fh.flush()
        code = subprocess.run(cmd, cwd=str(ROOT), stdout=fh, stderr=subprocess.STDOUT).returncode
        blamed, lines = blame(run_dir)
        fh.write("\n" + "\n".join(lines) + "\n")
        fh.write(f"\nexit={code}\n")
    last = summary_of(run_dir, code, stamp, log)
    last.update(blamed)
    last["删了的旧轮"] = prune()
    LAST.write_text(json.dumps(last, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(last, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
