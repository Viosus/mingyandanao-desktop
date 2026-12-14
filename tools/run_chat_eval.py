"""明言AI 对话评测：同一批任务，带着「教法」和拿掉「教法」各跑一遍真模型，看那几样补丁还值不值（2026-12-13）。

由来：用户「我需要评估现在的 agent 搭建的必要性，我一直怀疑这个模式会因为模型的进化而落伍」。答复里把 agent 那一层分成四类
（补模型能力的、补模型拿不到的信息的、业务规矩、产品流程），只有第一类会随模型变强而过时；可对话这一侧没有评测，
「什么时候该拆」只能猜。这个脚本把它变成能数的：每换一次模型跑一遍，带补丁与不带补丁过的题一样多，那几样补丁就可以删。

**真跑，打真模型，不进 pytest**（同 `tools/measure_doc_fill.py`）。每个用例在自己的沙箱里、单独一个进程跑：
数据盘根、库、模型配置全指到 `build/chat_eval/<时刻>/沙箱/<用例>-<变体>-<第几遍>/`，真数据盘、公司库、云存储一个字节不碰
（`main._isolate_db_for_selftest` + `measure_doc_fill.set_up_sandbox`）。本厂资料与规则快照照测试那一家（`measure_doc_fill._test_materials`）。

三个变体（`VARIANTS`）——拿掉的只是「补模型能力」那一类，信息与规矩一样不动：
- **现状**：程序现在的样子。
- **去教法**：工作模式的指令（`work_modes.prompt_block`）、任务进度那一段（`bll/agent/tasks.note`）、工作模式一开始开着的组三样拿掉；
  环境快照、三条硬规矩、确认卡、权限照旧。普通对话本来就没有这三样，它的用例不跑这一档。
- **全摊开**：去教法之上，所有工具组一开始全开（不分组，模型一次看见全部工具与各组用法）。

用例在 `tools/chat_eval_cases.py`：数据是造的（客户、单号、价钱都是编的，不是哪一家的真单据），判法只查确定性的东西
（调没调哪个工具、参数对不对、弹没弹卡、库里改成了什么、回答里有没有那个数），不让模型自评。

模型配置：缺省读 `<data_root>/config/llm.test.yaml`（测试那把 key，同 measure_doc_fill）；`--llm 路径` 换一份（2026-12-13 用户：
「用明之言或者中融的 api 跑吧」）。只读进内存、不落盘。

用法：
    .venv\\Scripts\\python.exe -X utf8 tools\\run_chat_eval.py --list
    .venv\\Scripts\\python.exe -X utf8 tools\\run_chat_eval.py --llm D:\\某数据盘\\config\\llm.yaml
    .venv\\Scripts\\python.exe -X utf8 tools\\run_chat_eval.py --case 调价 --variant 现状 --repeat 2
    .venv\\Scripts\\python.exe -X utf8 tools\\run_chat_eval.py --skip-slow --jobs 3

结果：`build/chat_eval/<时刻>/报告.md`、`结果.json`，每次一行追加进 `build/chat_eval/历次.jsonl`（不进 git）。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

OUT_ROOT = ROOT / "build" / "chat_eval"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"

#: 变体：名字 → 一句话说拿掉了什么
VARIANTS = {
    "现状": "程序现在的样子",
    "去教法": "拿掉工作模式的指令、任务进度那一段、一开始开着的组",
    "全摊开": "去教法之上，所有工具组一开始全开",
}
#: 一句话里最多等几次卡片 / 界面动作（防模型兜圈；ChatService 自己另有 20 次模型调用的上限）
MAX_SUSPENDS = 30


# ---------------------------------------------------------------- 子进程：跑一个用例


def _isolate() -> None:
    import main

    main._isolate_db_for_selftest()


def _apply_variant(name: str, patch=setattr) -> None:
    """在这个进程里把补丁拿掉（只改内存里的函数，跑完进程就没了）。`patch`：用例里交 `monkeypatch.setattr`。"""
    if name not in VARIANTS:
        raise SystemExit(f"没有叫「{name}」的变体：{'、'.join(VARIANTS)}")
    if name == "现状":
        return
    from bll.agent import tasks as agent_tasks
    from bll.ai import chat_service as cs
    from bll.ai import tools as tools_mod
    from bll.ai import work_modes

    patch(work_modes, "prompt_block", lambda mode, guides=None: "")
    patch(agent_tasks, "note", lambda task: "")
    orig = cs.ChatService._groups_to_carry
    opened = () if name == "去教法" else tuple(tools_mod.TOOL_GROUPS)
    patch(cs.ChatService, "_groups_to_carry", lambda self, sid, mode, extra=(): orig(self, sid, mode, opened))


class _Recorder:
    """ChatService 的 on_event：记下弹过的卡、界面动作、出错、回答。"""

    def __init__(self) -> None:
        self.cards: list[list[dict]] = []
        self.ui: list[dict] = []
        self.errors: list[str] = []
        self.done: list[str] = []
        self.files: list[dict] = []

    def __call__(self, kind, payload=None) -> None:
        if kind == "confirm_required":
            items = (payload or {}).get("items") or [payload or {}]
            self.cards.append([{"name": i.get("name"), "arguments": i.get("arguments"),
                                "said": ((i.get("brief") or {}).get("said") if isinstance(i.get("brief"), dict) else "")}
                               for i in items])
        elif kind == "ui_action":
            self.ui.append(dict(payload or {}))
        elif kind == "error":
            self.errors.append(str(payload))
        elif kind == "done":
            self.done.append(str(payload))
        elif kind == "file_ready":
            self.files.append(dict(payload or {}) if isinstance(payload, dict) else {"said": str(payload)})


def _trace(conn, session_id: int) -> list[dict]:
    """这个对话里每一次工具调用（存档那一份，`chat_turns.tool_calls_json`），按先后。"""
    out = []
    rows = conn.execute("SELECT tool_calls_json FROM chat_turns WHERE session_id = ? AND role = 'assistant' ORDER BY id",
                        (int(session_id),)).fetchall()
    for row in rows:
        try:
            items = json.loads(row["tool_calls_json"] or "[]")
        except ValueError:
            continue
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                args = item.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args, strict=False)
                    except ValueError:
                        pass
                out.append({**item, "arguments": args})
    return out


def run_one(case_key: str, variant: str, box: Path, llm_path: Path, *, dry: bool = False) -> dict:
    _isolate()
    import yaml

    import bll.ai.llm_client as client
    import bll.config as cfg_mod
    import chat_eval_cases as cases
    import measure_doc_fill as mdf

    case = cases.CASES[case_key]
    real_root = cfg_mod.data_root()
    company, snap, materials = mdf._test_materials(real_root)
    llm = yaml.safe_load(llm_path.read_text(encoding="utf-8-sig")) or {}
    llm["mock"] = False
    box.mkdir(parents=True, exist_ok=True)
    mdf.set_up_sandbox(box, company=company, snapshot=snap, llm=llm, formats=mdf.formats_for())
    # 沙箱之外的几条路一律切断：明言大脑服务器（待办、客户、会话记录）、云存储（登记文件时的上传），
    # 本机待办那份文件落进这个沙箱（`_isolate` 把它指到了自己那个临时目录）
    from bll.brain import client as brain_client
    from bll.store import oss
    from bll.todos import local_store

    brain_client.block_network("评测沙箱不连明言大脑服务器")
    oss.load_client = lambda *_a, **_k: None
    local_store.path = lambda: box / "todos.json"
    tape = mdf.UsageTape(box / "调用回执.jsonl")
    client.add_usage_listener(tape)
    cases.grant_everything()
    _apply_variant(variant)

    from bll.ai.chat_service import ChatService
    from bll.store import db

    conn = db.connect()
    try:
        facts = case.seed(conn, box) or {}
        conn.commit()
    finally:
        conn.close()
    svc = ChatService()
    sid = svc.create_session(mode=case.mode)
    svc.rename_session(sid, case.name)
    if case.prepare is not None:
        case.prepare(svc, sid, facts)
    rec = _Recorder()
    turns = []
    started = time.time()
    for turn in ([] if dry else case.turns):
        text = turn.format(**facts) if isinstance(turn, str) else turn(facts)
        t0 = time.time()
        state = svc.run_turn(sid, text, rec, context_files=facts.get("context_files") or None,
                             env=case.env(facts) if case.env else None)
        hops = 0
        while state is not None and hops < MAX_SUSPENDS:
            hops += 1
            if state.awaiting_kind == "ui_action":
                state = svc.resume(state, True, rec, result="已在界面上打开。")
            else:
                state = svc.resume(state, case.approve, rec)
        turns.append({"说": text, "秒": round(time.time() - t0, 1), "挂起": hops})
    seconds = round(time.time() - started, 1)
    conn = db.connect()
    try:
        trace = _trace(conn, sid)
        run = cases.Run(facts=facts, trace=trace, cards=rec.cards, answers=rec.done, errors=rec.errors,
                        ui=rec.ui, files=rec.files, conn=conn)
        checks = [{"查": name, "过": bool(ok), "说明": str(said or "")} for name, ok, said in case.check(run)]
    finally:
        conn.close()
    usage = mdf.tally(tape.rows)
    calls = [r for r in tape.rows if r.get("种类") == "文字"]
    return {"用例": case_key, "变体": variant, "过": all(c["过"] for c in checks) and not rec.errors,
            "判法": checks, "出错": rec.errors, "秒": seconds, "轮": turns,
            "模型调用": len(calls), "工具调用": len(trace), "工具": [t.get("name") for t in trace],
            "卡片": len(rec.cards), "输入token": sum(int(r.get("输入token") or 0) for r in calls),
            "命中缓存token": sum(int(r.get("命中缓存token") or 0) for r in calls),
            "输出token": sum(int(r.get("输出token") or 0) for r in calls),
            "估算元": round(sum(float(r.get("估算元") or 0) for r in tape.rows), 3),
            "回答": rec.done[-1] if rec.done else "", "本厂资料": materials, "用量": usage.get("合计") or {}}


# ---------------------------------------------------------------- 父进程：排、跑、汇总


def _plan(args) -> list[tuple[str, str, int]]:
    import chat_eval_cases as cases

    wanted = [v.strip() for v in (args.variant or "").split(",") if v.strip()] or list(VARIANTS)
    bad = [v for v in wanted if v not in VARIANTS]
    if bad:
        raise SystemExit(f"没有这几个变体：{'、'.join(bad)}；有 {'、'.join(VARIANTS)}")
    plan = []
    for key, case in cases.CASES.items():
        if args.case and not any(w in key or w in case.name for w in args.case.split(",")):
            continue
        if args.skip_slow and case.slow:
            continue
        for v in wanted:
            if case.mode == "normal" and v == "去教法":
                continue                       # 普通对话本来就没有这三样，去教法 = 现状
            for n in range(1, args.repeat + 1):
                plan.append((key, v, n))
    return plan


def _child(stamp_dir: Path, key: str, variant: str, n: int, llm: Path, dry: bool = False) -> dict:
    box = stamp_dir / "沙箱" / f"{key}-{variant}-{n}"
    out = box.parent / f"{box.name}.json"
    log = box.parent / f"{box.name}.log"
    box.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(PYTHON), "-X", "utf8", str(Path(__file__)), "--one", key, "--variant", variant,
           "--box", str(box), "--out", str(out), "--llm", str(llm)] + (["--dry"] if dry else [])
    t0 = time.time()
    # 临时目录指进这个沙箱：从仓库起的程序写不了系统的 %TEMP%，tempfile 会退回当前目录（仓库根）
    tmp = box.parent / f"{box.name}.tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp))
    with open(log, "w", encoding="utf-8") as f:
        proc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=str(ROOT), env=env)
    if proc.returncode != 0 or not out.is_file():
        return {"用例": key, "变体": variant, "遍": n, "过": False, "跑崩了": True,
                "判法": [{"查": "跑完", "过": False, "说明": f"子进程退出码 {proc.returncode}，见 {log.name}"}],
                "秒": round(time.time() - t0, 1), "模型调用": 0, "工具调用": 0, "卡片": 0, "估算元": 0.0}
    res = json.loads(out.read_text(encoding="utf-8"))
    res["遍"] = n
    return res


def _report(stamp_dir: Path, results: list[dict], llm: Path) -> str:
    import chat_eval_cases as cases

    order = list(VARIANTS)
    by = {}
    for r in results:
        by.setdefault(r["用例"], {}).setdefault(r["变体"], []).append(r)
    lines = [f"# 明言AI 对话评测 {stamp_dir.name}", "", f"模型配置：{llm}", ""]
    lines.append("| 用例 | 模式 | " + " | ".join(order) + " |")
    lines.append("|---|---|" + "---|" * len(order))
    for key, per in by.items():
        case = cases.CASES[key]
        cells = []
        for v in order:
            rs = per.get(v) or []
            if not rs:
                cells.append("—")
                continue
            ok = sum(1 for r in rs if r.get("过"))
            calls = sum(r.get("模型调用", 0) for r in rs) / len(rs)
            secs = sum(r.get("秒", 0) for r in rs) / len(rs)
            cells.append(f"{ok}/{len(rs)} 过 · {calls:.1f} 次 · {secs:.0f} 秒")
        lines.append(f"| {case.name} | {case.mode} | " + " | ".join(cells) + " |")
    lines += ["", "## 各变体合计", ""]
    for v in order:
        rs = [r for r in results if r["变体"] == v]
        if not rs:
            continue
        ok = sum(1 for r in rs if r.get("过"))
        lines.append(f"- {v}：{ok}/{len(rs)} 过，模型调用 {sum(r.get('模型调用', 0) for r in rs)} 次，"
                     f"约 {sum(r.get('估算元', 0) for r in rs):.2f} 元，{sum(r.get('秒', 0) for r in rs):.0f} 秒")
    total = sum(r.get("估算元", 0) for r in results)
    lines += ["", f"合计约 {total:.2f} 元（按 measure_doc_fill.PRICES 估，没算缓存折扣；准的看百炼控制台）", "", "## 没过的", ""]
    for r in results:
        if r.get("过"):
            continue
        bad = [c for c in r.get("判法") or [] if not c.get("过")]
        lines.append(f"- {cases.CASES[r['用例']].name} / {r['变体']} / 第 {r.get('遍', 1)} 遍："
                     + "；".join(f"{c['查']}（{c['说明']}）" for c in bad)
                     + (f"；出错：{'；'.join(r.get('出错') or [])}" if r.get("出错") else "")
                     + f"；工具：{'、'.join(t for t in (r.get('工具') or []) if t)}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="明言AI 对话评测（真模型，沙箱）")
    ap.add_argument("--list", action="store_true", help="列出用例")
    ap.add_argument("--case", default="", help="只跑名字里带这几个字的（逗号分开）")
    ap.add_argument("--variant", default="", help="只跑这几个变体（逗号分开）：" + "、".join(VARIANTS))
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=3, help="同时跑几个用例")
    ap.add_argument("--skip-slow", action="store_true", help="跳过慢的（总结规则那种要真转格式的）")
    ap.add_argument("--llm", default="", help="模型配置 yaml（缺省 <data_root>/config/llm.test.yaml）")
    ap.add_argument("--dry", action="store_true", help="只造数据、跑判法，不问模型（查用例本身写对没有）")
    ap.add_argument("--one", default="", help=argparse.SUPPRESS)
    ap.add_argument("--box", default="", help=argparse.SUPPRESS)
    ap.add_argument("--out", default="", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.one:
        res = run_one(args.one, args.variant, Path(args.box), Path(args.llm), dry=args.dry)
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({k: res[k] for k in ("用例", "变体", "过", "模型调用", "秒")}, ensure_ascii=False))
        return 0

    import chat_eval_cases as cases

    if args.list:
        for key, case in cases.CASES.items():
            print(f"{key}\t{case.name}\t{case.mode}{'（慢）' if case.slow else ''}")
        return 0
    if args.llm:
        llm = Path(args.llm)
    else:
        import bll.config as cfg_mod

        llm = cfg_mod.data_root() / "config" / "llm.test.yaml"
    if not llm.is_file():
        raise SystemExit(f"没有模型配置：{llm}")
    plan = _plan(args)
    if args.dry:
        plan = [x for x in plan if x[1] == "现状" and x[2] == 1]
    if not plan:
        raise SystemExit("一个用例都没挑中。")
    stamp_dir = OUT_ROOT / time.strftime("%Y%m%d-%H%M%S")
    stamp_dir.mkdir(parents=True, exist_ok=True)
    print(f"{len(plan)} 个跑法，同时 {args.jobs} 个；落在 {stamp_dir}", flush=True)
    results = []

    def job(item):
        key, v, n = item
        r = _child(stamp_dir, key, v, n, llm, args.dry)
        mark = "过" if r.get("过") else "不过"
        print(f"  {cases.CASES[key].name} / {v} / {n}：{mark}，{r.get('模型调用', 0)} 次，{r.get('秒', 0)} 秒，"
              f"约 {r.get('估算元', 0)} 元", flush=True)
        return r

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        results = list(pool.map(job, plan))
    (stamp_dir / "结果.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    text = _report(stamp_dir, results, llm)
    (stamp_dir / "报告.md").write_text(text, encoding="utf-8")
    with open(OUT_ROOT / "历次.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"时刻": stamp_dir.name, "模型配置": str(llm), "跑法": len(plan),
                            "过": sum(1 for r in results if r.get("过")),
                            "估算元": round(sum(r.get("估算元", 0) for r in results), 2),
                            "分变体": {v: [sum(1 for r in results if r["变体"] == v and r.get("过")),
                                          sum(1 for r in results if r["变体"] == v)] for v in VARIANTS}},
                           ensure_ascii=False) + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
