"""比对组真跑：每一组在沙箱里照整理页那条路转一份单据，逐格对员工开的那一份，带上这一次调模型花了多少。
**打真模型、要钱、不进 pytest**（同 `tools/measure_doc_fill.py`）。

由来（2026-11-15）：拆长规则那一轮（2026-11-14）我拿临时目录里的脚本跑了 13 组比对组的拆前拆后，第二遍撞上测试那把
key 的百炼账户欠费。用户问「欠费都是在哪里花的 token？」——查下来**一次转合同大约 1.2 元，三分之二花在跑两遍的第二遍
（kimi-k3）上**，而那几天每一组都跑了好几遍、每一遍都跑两遍。用户「可以做这两件事」：
① 每次调模型的 token 数记进回执（沙箱里的 `模型调用记录.log`，`measure_doc_fill.UsageTape`），每一组的结果里带一段用量；
② 加一个开关只跑一遍（`--once`：不跑第二遍、不合议，花费约三分之一；要量「跑两遍拦下了什么」时别加它）。
临时目录里那份跑法随之搬进仓库，就是这一份。

用法
----
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py                  # 全部组，跑两遍（与生产一样）
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --once           # 只跑一遍
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --group g1,g7 --once
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --once --against build\\compare_runs\\<上一次>
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --snapshot-patch rules_split_20261114

- 组从哪来：`docs/比对组/比对组清单.json`（那个文件夹 gitignore，清单跟着单据走；加一组在那里加一项）。
- 每一组一个子进程（`_sandbox` 换的是整个进程的数据盘根与模型配置，几组放在一个进程里会互相串），`--jobs` 几组并着跑。
- 结果落 `build/compare_runs/<北京时间>[-once]/<组>/`：`summary.json`（每一份产物对员工那一份的差异、用量）、`run.txt`、
  转出来的单据、沙箱（里面有 `转格式记录.log` 与逐次的 `模型调用记录.log`）；跑完打一张汇总、写 `汇总.json`。
- `--against 目录`：和上一次比（同样的 `<组>/summary.json` 形状，2026-11-14 那几轮 `build/split_runs/<tag>` 也认），
  每一份产物列出新冒出来的差异与修好的差异。
- `--snapshot-patch 名字`：沙箱里那份规则快照先照 `tools/<名字>.py` 的 `patch_snapshot(pages)` 改过再跑——还没写进公司库的
  规则改动先在沙箱里量。
- 模型配置只认 `<data_root>/config/llm.test.yaml`（测试那把 key，2026-10-24 拍板）；真数据盘一个字节不写。
- 本厂资料与规则快照一律是测试那一家的（`measure_doc_fill.TEST_COMPANY`，2026-11-17 用户：「所有的测试以锦绣前程这边的
  结果为准」）：这台电脑登录着哪一家都一样，登录着别家时用留底 `docs/比对组/测试用本厂资料/`（`measure_doc_fill._test_materials`）。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GROUP_DIR = ROOT / "docs" / "比对组"
GROUP_FILE = GROUP_DIR / "比对组清单.json"
OUT_ROOT = ROOT / "build" / "compare_runs"


def load_groups(path: Path = GROUP_FILE) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, dict) or not groups:
        raise SystemExit(f"{path} 里没有 groups")
    return groups


def pick_groups(groups: dict[str, dict], wanted: str) -> list[str]:
    """`--group` 写的几组（键或名字，逗号隔开）→ 键；空 = 全部。认不出的停下说清。"""
    if not wanted.strip():
        return list(groups)
    out, bad = [], []
    for word in [w.strip() for w in wanted.replace("，", ",").split(",") if w.strip()]:
        hit = [k for k, g in groups.items() if word == k or word == str(g.get("name") or "")]
        if not hit:
            bad.append(word)
        out.extend(k for k in hit if k not in out)
    if bad:
        raise SystemExit("认不出这几组：" + "、".join(bad) + "；有的是："
                         + "、".join(f"{k}（{g.get('name') or k}）" for k, g in groups.items()))
    return out


# ---------------------------------------------------------------- 一组（子进程里跑）

def run_child(key: str, spec: dict, out_dir: Path, *, once: bool, snapshot_patch: str,
              models: dict | None = None) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    log = open(out_dir / "run.txt", "w", encoding="utf-8")

    def say(*a) -> None:
        print(*a, file=log, flush=True)

    import tempfile

    scratch = out_dir / "临时"
    scratch.mkdir(exist_ok=True)
    tempfile.tempdir = str(scratch)        # 沙箱与读文件时的临时文件都落在这一组自己的目录里

    sys.path.insert(0, str(ROOT / "tools"))
    import measure_doc_fill as mdf

    summary: dict = {"group": key, "name": spec.get("name") or key, "跑两遍": "关" if once else "开", "plans": []}
    t0 = time.time()
    try:
        models = {k: v for k, v in (models or {}).items() if v}
        sandbox = mdf._sandbox(source_first=False, twice_on=not once, **models)  # noqa: SLF001
        if models:
            summary["模型"] = models
        summary["沙箱"] = str(sandbox)
        say("沙箱", sandbox, "跑两遍", "关" if once else "开")
        if snapshot_patch:
            import importlib

            patcher = importlib.import_module(snapshot_patch)
            snap = mdf.sandbox_snapshot_path()     # 按库分开存之后的那一处（2026-11-15）
            data = json.loads(snap.read_text(encoding="utf-8"))
            before = len(data["pages"])
            data["pages"] = patcher.patch_snapshot(data["pages"])
            snap.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            summary["规则快照"] = f"照 {snapshot_patch}.patch_snapshot 改过（{before} 页 → {len(data['pages'])} 页）"
            say(summary["规则快照"])

        from bll.formats import any_export

        paths = [str(GROUP_DIR / p) for p in spec.get("inputs") or []]
        missing = [p for p in paths if not Path(p).is_file()]
        if missing:
            raise SystemExit("输入文件不在：" + "、".join(missing))
        layout = spec.get("layout") or "contract"
        plans = any_export.plan_docs_with_layout(paths, layout_key=layout, notes=spec.get("notes") or None,
                                                 progress=lambda s: say("  ..", s))
        say(f"plans={len(plans)} {time.time() - t0:.1f}s")
        ext = "docx" if layout == "big_contract" else "xlsx"
        humans = list(spec.get("human") or [])
        for n, plan in enumerate(plans):
            data = getattr(plan.form, "data", None) or {}
            say("=== 产物", n, "note:", plan.note)
            for f in plan.flags:
                say("   flag -", f)
            for a in plan.asks:
                say("   ask -", a)
            say("requirements:\n" + str(data.get("requirements") or ""))
            out = out_dir / f"ours_{n}.{ext}"
            say("rendered:", any_export.render_plan(plan, out_path=out, filled=any_export._auto_filled(plan)))  # noqa: SLF001
            rec = {"n": n, "out": str(out), "requirements": str(data.get("requirements") or ""),
                   "configs": sorted({str(it.get("product_config") or "") for it in data.get("items") or []}),
                   "items": len(data.get("items") or []),
                   "asks": [str(a[0]) if isinstance(a, (list, tuple)) else str(a) for a in plan.asks]}
            if not out.is_file():
                # 什么都没转出来（模型被拒、没读出字……）：**不对照**——拿一份不存在的产物去比，差异是 0 条，
                # 汇总就会说上一次的差异全「修好了」（2026-11-15 冒烟时真撞上）
                rec["没出来"] = str(plan.note or "没出产物")
            elif humans and ext == "xlsx":
                from bll.rules import contract_diff

                human = GROUP_DIR / humans[min(n, len(humans) - 1)]
                try:
                    res_d = contract_diff.diff_files(human, out)
                    if "抬头不一样的" not in res_d:
                        # 有一份没读出来、`diff` 当场交回了（只带两边名字与「说明」）：没法比，不当 0 条差异
                        rec["对照说明"] = list(res_d.get("说明") or ["有一份没读出来，没法比。"])
                    else:
                        rec["diff"] = contract_diff.difference_lines(res_d)
                    say("diff vs human:")
                    for ln in rec.get("diff") or rec.get("对照说明") or []:
                        say("   ", ln)
                except Exception:  # noqa: BLE001 - 对照不成不影响别的产物
                    say("diff failed:", traceback.format_exc())
            summary["plans"].append(rec)
    except BaseException as exc:  # noqa: BLE001 - 一组崩了把原因写进结果，别让汇总读不到
        summary["崩了"] = repr(exc)
        say(traceback.format_exc())
    finally:
        if mdf.TAPE is not None:
            summary["用量"] = mdf.tally(mdf.TAPE.since(0))
            for line in mdf.tally_lines(summary["用量"]):
                say("用量", line)
        summary["secs"] = round(time.time() - t0, 1)
        (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        say("done", summary["secs"])
        log.close()
    return 1 if "崩了" in summary else 0


# ---------------------------------------------------------------- 汇总

def merge_tallies(tallies: list[dict]) -> dict:
    """几组的 `measure_doc_fill.tally` 结果按模型加起来（形状不变）。"""
    models: dict[str, dict] = {}
    for t in tallies:
        for name, m in ((t or {}).get("按模型") or {}).items():
            acc = models.setdefault(name, {"调用": 0, "没成": 0, "看图": 0, "输入token": 0, "输出token": 0,
                                           "没报用量": 0, "估算元": 0.0 if m.get("估算元") is not None else None})
            for k in ("调用", "没成", "看图", "输入token", "输出token", "没报用量"):
                acc[k] += int(m.get(k) or 0)
            if "页数" in m:
                acc["页数"] = acc.get("页数", 0) + int(m["页数"] or 0)
            for why, count in (m.get("没成原因") or {}).items():
                reasons = acc.setdefault("没成原因", {})
                reasons[why] = reasons.get(why, 0) + int(count)
            if acc["估算元"] is not None and m.get("估算元") is not None:
                acc["估算元"] = round(acc["估算元"] + float(m["估算元"]), 2)
            elif m.get("估算元") is None:
                acc["估算元"] = None
    total = {k: sum(int(m[k]) for m in models.values())
             for k in ("调用", "没成", "看图", "输入token", "输出token", "没报用量")}
    total["估算元"] = round(sum(m["估算元"] for m in models.values() if m["估算元"] is not None), 2)
    total["有模型没单价"] = any(m["估算元"] is None for m in models.values())
    return {"合计": total, "按模型": models}


def _load_summary(root: Path | None, key: str) -> dict | None:
    if root is None:
        return None
    f = root / key / "summary.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
    except (OSError, ValueError):
        return None


def compare_plans(now: dict | None, before: dict | None) -> list[dict]:
    """这一次每一份产物的差异 vs 上一次：条数、新冒出来的、修好的（逐字比差异那一行）。"""
    rows = []
    plans = (now or {}).get("plans") or []
    old = (before or {}).get("plans") or []
    for n, plan in enumerate(plans):
        diff = plan.get("diff")
        row = {"n": n, "差异": None if diff is None else len(diff)}
        for why in ("没出来", "对照说明"):
            if plan.get(why):
                row[why] = plan[why]
        if before is not None:
            prev = old[n].get("diff") if n < len(old) else None
            row["上一次"] = None if prev is None else len(prev)
            if diff is not None and prev is not None:
                row["新冒出来"] = sorted(set(diff) - set(prev))
                row["修好"] = sorted(set(prev) - set(diff))
        rows.append(row)
    return rows


def report(keys: list[str], groups: dict[str, dict], out: Path, against: Path | None) -> dict:
    sys.path.insert(0, str(ROOT / "tools"))
    import measure_doc_fill as mdf

    result: dict = {"目录": str(out), "对照的上一次": str(against) if against else "", "组": {}}
    tallies = []
    for key in keys:
        now = _load_summary(out, key)
        name = groups.get(key, {}).get("name") or key
        if now is None:
            print(f"\n## {key} {name}：没出结果（看 {out / key / 'stderr.txt'}）")
            result["组"][key] = {"没出结果": True}
            continue
        cmp_rows = compare_plans(now, _load_summary(against, key))
        cost = ((now.get("用量") or {}).get("合计") or {})
        tallies.append(now.get("用量") or {})
        head = f"\n## {key} {name}：{now.get('secs')} 秒，约 {cost.get('估算元', 0)} 元（{cost.get('调用', 0)} 次调用）"
        if now.get("崩了"):
            head += f"；崩了：{now['崩了']}"
        print(head)
        for r in cmp_rows:
            if r.get("没出来"):
                said = f"没出产物（{r['没出来']}）"
            elif r.get("对照说明"):
                said = "没法对照（" + "；".join(r["对照说明"]) + "）"
            else:
                said = "差异 " + ("—（没有员工那份可对照）" if r["差异"] is None else f"{r['差异']} 条")
            line = f"   产物 {r['n']}：{said}"
            if "上一次" in r:
                line += "，上一次 " + ("—" if r["上一次"] is None else f"{r['上一次']} 条")
            print(line)
            for ln in r.get("新冒出来") or []:
                print("      + 新冒出来", ln)
            for ln in r.get("修好") or []:
                print("      - 修好", ln)
        result["组"][key] = {"秒": now.get("secs"), "崩了": now.get("崩了", ""), "产物": cmp_rows,
                            "用量": now.get("用量") or {}}
    merged = merge_tallies(tallies)
    result["用量合计"] = merged
    print("\n这一轮调模型花了多少：")
    for line in mdf.tally_lines(merged) or ["一次都没调到模型"]:
        print("  " + line)
    (out / "汇总.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n汇总写在 {out / '汇总.json'}")
    return result


# ---------------------------------------------------------------- 入口

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="比对组真跑（沙箱、测试 key、打真模型）")
    ap.add_argument("--group", default="", help="只跑这几组（键或名字，逗号隔开），缺省全部")
    ap.add_argument("--once", action="store_true", help="只跑一遍：不跑第二遍、不合议，花费约三分之一")
    ap.add_argument("--jobs", type=int, default=3, help="几组并着跑（缺省 3）")
    ap.add_argument("--out", default="", help="结果放哪（缺省 build/compare_runs/<北京时间>）")
    ap.add_argument("--against", default="", help="和上一次比：上一次的结果目录")
    ap.add_argument("--snapshot-patch", default="", help="沙箱里的规则快照先照 tools/<名字>.py 的 patch_snapshot 改过")
    ap.add_argument("--groups-file", default=str(GROUP_FILE), help="组清单（缺省 docs/比对组/比对组清单.json）")
    ap.add_argument("--llm-text-model", default="", help="文本那一段换哪个模型（填表、复查、写法整理都用它）")
    ap.add_argument("--vision-model", default="", help="看图那一段换哪个模型")
    ap.add_argument("--text-model", default="", help="formats.yaml 的 model.text（整理成文 / 订货明细 / 图纸第一层）换哪个模型")
    ap.add_argument("--child", default="", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    groups = load_groups(Path(args.groups_file))
    if args.child:
        return run_child(args.child, groups[args.child], Path(args.out), once=args.once,
                         snapshot_patch=args.snapshot_patch,
                         models={"llm_text_model": args.llm_text_model, "vision_model": args.vision_model,
                                 "text_model": args.text_model or None})

    keys = pick_groups(groups, args.group)
    against = Path(args.against) if args.against else None
    if against is not None and not against.is_dir():
        print(f"--against 的目录不在：{against}")
        return 2
    if args.snapshot_patch and not (ROOT / "tools" / f"{args.snapshot_patch}.py").is_file():
        print(f"tools 下没有 {args.snapshot_patch}.py")
        return 2
    from bll import clock
    from bll.config import data_root

    test_key = data_root() / "config" / "llm.test.yaml"
    if not test_key.is_file():
        print(f"真跑一律走测试那把 key（{test_key}），这台机器上没有这份文件。")
        return 2
    out = Path(args.out) if args.out else OUT_ROOT / (clock.stamp() + ("-once" if args.once else ""))
    out.mkdir(parents=True, exist_ok=True)
    print(f"结果放在 {out}；{len(keys)} 组，" + ("只跑一遍" if args.once else "跑两遍") + f"，{max(1, args.jobs)} 组并着跑", flush=True)

    flags = (["--once"] if args.once else []) + (["--snapshot-patch", args.snapshot_patch] if args.snapshot_patch else [])
    for opt, value in (("--llm-text-model", args.llm_text_model), ("--vision-model", args.vision_model),
                       ("--text-model", args.text_model)):
        if value:
            flags += [opt, value]
    queue, running, failed = list(keys), [], []
    while queue or running:
        while queue and len(running) < max(1, args.jobs):
            key = queue.pop(0)
            gdir = out / key
            gdir.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, TMP=str(gdir / "临时"), TEMP=str(gdir / "临时"), PYTHONIOENCODING="utf-8")
            (gdir / "临时").mkdir(exist_ok=True)
            err = open(gdir / "stderr.txt", "w", encoding="utf-8")
            proc = subprocess.Popen([sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--child", key,
                                     "--out", str(gdir), "--groups-file", args.groups_file, *flags],
                                    cwd=str(ROOT), env=env, stdout=err, stderr=subprocess.STDOUT)
            running.append((key, proc, err))
            print(f"  开跑 {key}", flush=True)
        time.sleep(2)
        for item in list(running):
            key, proc, err = item
            if proc.poll() is None:
                continue
            err.close()
            running.remove(item)
            if proc.returncode:
                failed.append(key)
            print(f"  跑完 {key}" + (f"（退出码 {proc.returncode}）" if proc.returncode else ""), flush=True)

    report(keys, groups, out, against)
    if failed:
        print("没跑成的：" + "、".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
