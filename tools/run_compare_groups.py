"""比对组真跑：每一组在沙箱里照整理页那条路转一份单据，逐格对员工开的那一份，带上这一次调模型花了多少。
**打真模型、要钱、不进 pytest**（同 `tools/measure_doc_fill.py`）。

由来（2026-11-15）：拆长规则那一轮（2026-11-14）我拿临时目录里的脚本跑了 13 组比对组的拆前拆后，第二遍撞上测试那把
key 的百炼账户欠费。用户问「欠费都是在哪里花的 token？」——查下来**一次转合同大约 1.2 元，三分之二花在跑两遍的第二遍
（kimi-k3）上**，而那几天每一组都跑了好几遍、每一遍都跑两遍。用户「可以做这两件事」：
① 每次调模型的 token 数记进回执（沙箱里的 `模型调用记录.log`，`measure_doc_fill.UsageTape`），每一组的结果里带一段用量；
② 加一个开关只跑一遍（`--once`：不跑第二遍、不合议，花费约三分之一；要量「跑两遍拦下了什么」时别加它）。
临时目录里那份跑法随之搬进仓库，就是这一份。

硬数据、连跑几遍、录回答（2026-11-24）
------------------------------------
用户：「整理功能里面有很多当下改了的错误，当下没出错，过一阵子又出错……能否系统性排除问题。」翻存档查实：这些错各有一两成的
概率、从来没稳过，当时验证只跑一两遍、看的是「差异 N 条」这个总数（`tools/compare_facts.py` 文件头）。所以这一份多了四样：
- **每一份产物判一次硬数据**（逐片编号 / 高 / 宽 / 数量 / 单价、产品名称、附加计费、片数、合计金额）：对着这一组认定过的标准
  （`docs/比对组/标准/<组>.json`）判 `对` / `问人` / `错`，哪一格不对逐条说；有一处「错」退出码是 3。
- `--repeat N`：每一组连跑 N 遍（落 `第1遍`…`第N遍`），末尾一张稳定性表：每一遍判成什么、硬数据一共几种样子、
  哪一处不对出现了几遍。**修一处要看的是 N 遍里几遍对，不是这一遍对不对。**
- **模型的回答录成一盘**（缺省就录，`<组>/回放/`：`tape.json` 是每一次问模型拿到的回答，`company.yaml` / `pages.json` 是那一遍
  用的本厂资料与规则快照，`meta.json` 记输入文件的指纹、几个开关、当时判成什么）。挑哪几盘收进回放库、进全套测试，见
  `tools/compare_replay.py`。`--no-record` 不录。
- `--bless 目录`：把人核过的那一遍认定成标准（写 `docs/比对组/标准/<组>.json`，不调模型）；`--check 目录 [目录…]`：
  拿现在的标准把存档里的几遍重判一次、出同一张稳定性表（不调模型；硬数据用存档里记着的那一份，老存档没记的才从转出来的单据里
  不问模型地读）。
- **主进程不问模型**（2026-12-16）：主进程没进沙箱、模型配置是这台数据盘上下发的那一份。第三笔起读 Excel 单据认表认行要问模型
  （`bll/formats/column_map`），那天主进程汇总时把每一遍转出来的单据重读了一次，拿下发的那把 key 真问了 42 次——判分跟着变、
  也违反「真跑只用测试 key」。现在硬数据只在子进程（沙箱、测试 key）里读一次、记进 `summary.json`，主进程只用记下的那份；
  主进程一启动就把 `llm_client.chat` / `embed` / `_send` 换成直接抛的（`_parent_never_asks`），哪一处漏了也打不出去。
每一遍每一组的判法另追加一行进 `dist_installer/比对组基准.jsonl`（发版闸门 `tools/eval_gate.py` 读它）。

用法
----
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py                  # 全部组，跑两遍（与生产一样）
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --once           # 只跑一遍
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --once --repeat 3   # 每组连跑 3 遍，看稳不稳
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --group g1,g7 --once
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --once --against build\\compare_runs\\<上一次>
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --snapshot-patch rules_split_20261114
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --check build\\compare_runs\\<某一次> [再一次 …]
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --bless build\\compare_runs\\<核过的那一遍> --group g3
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --groups-file docs\\黄金集\\清单.json --once
    .venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --groups-file docs\\黄金集\\清单.json --once --claude

黄金集与最强模型对照（2026-12-14）
--------------------------------
用户分不清「读取不全、理解不全」是 qwen / kimi 不够强还是工作流的问题，拍板建明之言维护的黄金集、和最强模型对照。
- `--groups-file` 指向别处的清单（黄金集 `docs/黄金集/清单.json`，`tools/golden_make.py` 出）：输入、员工那份、标准都跟着那份清单
  （`input_dir`）；不往发版闸门的账里记（那本账只认比对组）。
- `--claude`：每一次问模型都换成 Claude 最强那一档（`tools/claude_backend.py`），整理那条路一字不改。**只许跑黄金集里写着
  `"仿制核过": true` 的组**，父进程、子进程各拦一道（比对组的真单据只许发百炼与 DeepSeek）。结果目录带 `-claude`。
  同一份清单不带 `--claude` 跑一遍就是 qwen 那一边；两边都用 `tools/compare_blame.py` 归因，对着看。

- 组从哪来：`docs/比对组/比对组清单.json`（那个文件夹 gitignore，清单跟着单据走；加一组在那里加一项）。
- 每一组一个子进程（`_sandbox` 换的是整个进程的数据盘根与模型配置，几组放在一个进程里会互相串），`--jobs` 几组并着跑。
- 结果落 `build/compare_runs/<北京时间>[-once]/<组>/`：`summary.json`（每一份产物对员工那一份的差异、硬数据与判法、用量）、
  `run.txt`、转出来的单据、沙箱（里面有 `转格式记录.log` 与逐次的 `模型调用记录.log`）；跑完打一张汇总、写 `汇总.json`。
- `--against 目录`：和上一次比（同样的 `<组>/summary.json` 形状，2026-11-14 那几轮 `build/split_runs/<tag>` 也认），
  每一份产物列出新冒出来的差异与修好的差异。
- `--snapshot-patch 名字`：沙箱里那份规则快照先照 `tools/<名字>.py` 的 `patch_snapshot(pages)` 改过再跑——还没写进公司库的
  规则改动先在沙箱里量。
- 模型配置只认 `<data_root>/config/llm.test.yaml`（测试那把 key，2026-10-24 拍板）；真数据盘一个字节不写。
  `--llm 路径` 明给一份（2026-12-14 用户：「用中融的 api 跑」，同 `run_chat_eval --llm`）：只读进内存，各组 `summary.json` 记着用的哪份；
  那份的模型名与测试那份不一样时记进基准的「另说」（发版闸门不认），只换 key 不算另说。
- 本厂资料与规则快照一律是测试那一家的（`measure_doc_fill.TEST_COMPANY`，2026-11-17 用户：「所有的测试以锦绣前程这边的
  结果为准」）：这台电脑登录着哪一家都一样，登录着别家时用留底 `docs/比对组/测试用本厂资料/`（`measure_doc_fill._test_materials`）。
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

GROUP_DIR = ROOT / "docs" / "比对组"
GROUP_FILE = GROUP_DIR / "比对组清单.json"
#: 黄金集（明之言维护的仿制单据，`tools/golden_make.py` 出；不进 git）：`--claude` 只许跑这里面人核过的
GOLDEN_DIR = ROOT / "docs" / "黄金集"
GOLDEN_FILE = GOLDEN_DIR / "清单.json"
#: 每一组认定过的硬数据标准（`<组>.json`，`--bless` 写；跟着单据走、不进 git）
EXPECT_DIR_NAME = "标准"
OUT_ROOT = ROOT / "build" / "compare_runs"
#: 一组那一遍录下来的回答放在它结果目录下的这个文件夹里
TAPE_DIR = "回放"
#: 每一遍每一组的判法追加在这里（发版闸门读；dist_installer/ 不进 git）
BASELINE = ROOT / "dist_installer" / "比对组基准.jsonl"
#: 有一处硬数据「错」时的退出码（没跑成是 1）
EXIT_WRONG = 3


def load_groups(path: Path = GROUP_FILE) -> dict[str, dict]:
    """组清单；每一组认定过的标准（清单旁边 `标准/<组>.json` 的「产物」）挂在它的 `expect` 上，没有就没有。"""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, dict) or not groups:
        raise SystemExit(f"{path} 里没有 groups")
    materials = str(data.get("本厂资料") or "").strip()
    for key, spec in groups.items():
        if materials:
            # 黄金集：本厂资料与规则快照用清单旁边仿制过的那一套（`golden_materials`），核过没有记在清单顶上
            spec["_本厂资料"] = str(path.parent / materials)
            spec["_本厂资料核过"] = data.get("本厂资料核过") is True
        f = path.parent / EXPECT_DIR_NAME / f"{key}.json"
        try:
            got = json.loads(f.read_text(encoding="utf-8-sig")) if f.is_file() else None
        except (OSError, ValueError) as exc:
            raise SystemExit(f"{f} 读不出来：{exc}") from exc
        if isinstance(got, dict) and isinstance(got.get("产物"), list):
            spec["expect"] = got["产物"]
        if path.parent.resolve() != GROUP_DIR.resolve():
            spec["_dir"] = str(path.parent)      # 黄金集那样另放的清单：输入与员工那份跟着清单走
    return groups


def input_dir(spec: dict) -> Path:
    """这一组的输入与员工那份放在哪：清单另放的跟着清单，缺省是比对组目录（现读，测试换得掉）。"""
    return Path(spec["_dir"]) if spec.get("_dir") else GROUP_DIR


def golden_materials(spec: dict) -> tuple[Path, Path, str] | None:
    """清单顶上写了「本厂资料」的（黄金集）：沙箱用那个目录里的 company.yaml 与 pages.json；没写回 None（照测试那一家的）。
    写了却缺一样就停下说清——不许悄悄退回真的那一套。"""
    folder = spec.get("_本厂资料")
    if not folder:
        return None
    company, pages = Path(folder) / "company.yaml", Path(folder) / "pages.json"
    lacking = [p.name for p in (company, pages) if not p.is_file()]
    if lacking:
        raise SystemExit(f"黄金集的本厂资料 {folder} 里没有 {'、'.join(lacking)}（tools/golden_make.py 出）")
    return company, pages, "黄金集仿制"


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


# ---------------------------------------------------------------- 转一组、判硬数据

def judge(expect: dict | None, facts: dict | None) -> dict:
    """一份产物的硬数据对着标准判一次 → {判, 不对的, 指纹}。"""
    import compare_facts

    problems = compare_facts.check(expect, facts)
    verdict = compare_facts.verdict(problems)
    return {"判": verdict, "不对的": [] if verdict == compare_facts.NO_EXPECT else compare_facts.lines(problems),
            "指纹": compare_facts.signature(facts)}


def convert(spec: dict, out_dir: Path, say=print, into: list | None = None) -> list[dict]:
    """照整理页那条路把这一组转成单据、落到 `out_dir`，回每一份产物的记录（对员工那份的差异、硬数据、判成什么）。
    沙箱（真跑）或回放由调用方先搭好——这里只管转、渲染、读、判，真跑与回放（`tools/compare_replay.py`）共用。
    `into`：记录边出边放进这个列表（中途崩了，前面几份还在）。"""
    import compare_facts
    from bll.formats import any_export

    recs = into if into is not None else []
    t0 = time.time()
    paths = [str(input_dir(spec) / p) for p in spec.get("inputs") or []]
    missing = [p for p in paths if not Path(p).is_file()]
    if missing:
        raise SystemExit("输入文件不在：" + "、".join(missing))
    layout = spec.get("layout") or "contract"
    plans = any_export.plan_docs_with_layout(paths, layout_key=layout, notes=spec.get("notes") or None,
                                             progress=lambda s: say("  ..", s))
    say(f"plans={len(plans)} {time.time() - t0:.1f}s")
    ext = "docx" if layout == "big_contract" else "xlsx"
    humans = list(spec.get("human") or [])
    expects = list(spec.get("expect") or [])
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
        facts = None
        if not out.is_file():
            # 什么都没转出来（模型被拒、没读出字……）：**不对照**——拿一份不存在的产物去比，差异是 0 条，
            # 汇总就会说上一次的差异全「修好了」（2026-11-15 冒烟时真撞上）
            rec["没出来"] = str(plan.note or "没出产物")
        elif ext == "xlsx":
            facts = compare_facts.facts_of_file(out)
            if humans:
                from bll.rules import contract_diff

                human = input_dir(spec) / humans[min(n, len(humans) - 1)]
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
        else:
            # Word 大合同读不回成品：拿真印出去的那一份数（`render_plan` 挂回 plan 的）
            facts = compare_facts.facts_of_data(getattr(plan, "final_data", None), getattr(plan, "final_values", None))
        rec["facts"] = facts
        rec.update(judge(expects[n] if n < len(expects) else None, facts))
        say("硬数据：", rec["判"])
        for ln in rec["不对的"]:
            say("   !", ln)
        recs.append(rec)
    return recs


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _without_keys(cfg):
    """模型配置里的密钥换掉（一盘里只留地址与模型名：回放照它搭配置，一个字节都不发）。"""
    if isinstance(cfg, dict):
        return {k: ("（回放不用）" if any(w in str(k).lower() for w in ("key", "secret", "token", "password"))
                    else _without_keys(v)) for k, v in cfg.items()}
    if isinstance(cfg, list):
        return [_without_keys(x) for x in cfg]
    return cfg


def save_tape(folder: Path, key: str, spec: dict, tape: dict, summary: dict, *, snapshot_patch: str = "") -> None:
    """这一遍录下来的一盘落到 `folder`：回答、当时的本厂资料与规则快照、输入文件的指纹与几个开关。要在沙箱还搭着时调。"""
    import shutil

    import bll.ai.llm_client as client
    import bll.config as cfg_mod
    import eval_gate
    import measure_doc_fill as mdf
    from bll import clock

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "tape.json").write_text(json.dumps(tape, ensure_ascii=False, indent=1), encoding="utf-8")
    company = cfg_mod.data_root() / "config" / "company.yaml"
    if company.is_file():
        shutil.copy2(company, folder / "company.yaml")
    try:
        snap = mdf.sandbox_snapshot_path()
    except SystemExit:
        snap = None
    if snap is not None and snap.is_file():
        shutil.copy2(snap, folder / "pages.json")
    inputs = list(spec.get("inputs") or [])
    plans = summary.get("plans") or []
    meta = {"版本": 1, "组": key, "时间": clock.now_str(), "git": eval_gate.git_head(),
            "spec": {"name": spec.get("name") or key, "layout": spec.get("layout") or "contract", "inputs": inputs,
                     "notes": spec.get("notes") or ""},
            "输入指纹": {rel: _file_sha(input_dir(spec) / rel) for rel in inputs if (input_dir(spec) / rel).is_file()},
            "开关": dict(mdf.SWITCHES), "模型配置": _without_keys(client.load_llm_config()),
            "本厂资料": mdf.MATERIALS, "改过规则快照": snapshot_patch, "对照模型": summary.get("对照模型") or "",
            "判": [p.get("判") for p in plans], "指纹": [p.get("指纹") for p in plans],
            "问模型几次": len(tape.get("问模型") or [])}
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- 一组（子进程里跑）

def run_child(key: str, spec: dict, out_dir: Path, *, once: bool, snapshot_patch: str,
              models: dict | None = None, record: bool = True, claude: bool = False, llm_path: str = "") -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    log = open(out_dir / "run.txt", "w", encoding="utf-8")

    def say(*a) -> None:
        print(*a, file=log, flush=True)

    import tempfile

    scratch = out_dir / "临时"
    scratch.mkdir(exist_ok=True)
    tempfile.tempdir = str(scratch)        # 沙箱与读文件时的临时文件都落在这一组自己的目录里

    import measure_doc_fill as mdf

    summary: dict = {"group": key, "name": spec.get("name") or key, "跑两遍": "关" if once else "开", "plans": []}
    recorder = None
    t0 = time.time()
    try:
        models = {k: v for k, v in (models or {}).items() if v}
        client = None
        if claude:
            import claude_backend

            client = claude_backend.make_client()       # 沙箱会换掉数据盘根：凭据在这之前读
            # 每一段都写成 Claude 的名字：回执估钱、录回放、报告里认得出是谁答的（真发出去的请求由 claude_backend 翻）
            models = dict.fromkeys(("llm_text_model", "vision_model", "text_model", "second_model"), claude_backend.MODEL)
        sandbox = mdf._sandbox(source_first=False, twice_on=not once, materials=golden_materials(spec),  # noqa: SLF001
                               llm_path=llm_path or None, **models)
        if llm_path:
            summary["模型配置"] = str(llm_path)
        if client is not None:
            claude_backend.install(client)              # 录回放的 Recorder 在它之后装，才录得到 Claude 的回答
            summary["对照模型"] = f"{claude_backend.MODEL}（effort {claude_backend.EFFORT}）"
        elif models:
            summary["模型"] = models
        summary["沙箱"] = str(sandbox)
        summary["本厂资料"] = mdf.MATERIALS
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
        if record:
            import llm_cassette

            recorder = llm_cassette.Recorder()
            recorder.install()
        convert(spec, out_dir, say, into=summary["plans"])
    except BaseException as exc:  # noqa: BLE001 - 一组崩了把原因写进结果，别让汇总读不到
        summary["崩了"] = repr(exc)
        say(traceback.format_exc())
    finally:
        if recorder is not None and summary["plans"]:
            try:
                save_tape(out_dir / TAPE_DIR, key, spec, recorder.dump(), summary, snapshot_patch=snapshot_patch)
            except Exception:  # noqa: BLE001 - 录不下来不该让这一遍的结果也没了
                say("回放没存成:", traceback.format_exc())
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


def plan_facts(run_dir: Path, key: str) -> list[tuple[int, dict | None, dict]] | None:
    """存档里这一组那一遍的每一份产物 → [(产物号, 硬数据, summary 里那一份的记录)]；这一组没跑成回 None。
    硬数据用 summary 里记着的那一份（子进程在沙箱里、拿测试 key 读的）；2026-11-24 之前的老存档没记，转出来的 Excel 还在就
    **不问模型地**现读（`column_map.without_model()`，只照单据格式与记下的表头读）。原先是 Excel 在就一律现读（读法改过、老存档
    也照现在的读法判），第三笔起读 Excel 要问模型、主进程又没进沙箱，2026-12-16 改成这样（见文件头「主进程不问模型」）。
    判分（`judged`）与归因（`tools/compare_blame.py`）共用这一份读法。"""
    import compare_facts
    from bll.formats import column_map

    summary = _load_summary(run_dir, key)
    plans = (summary or {}).get("plans") or []
    if summary is None or not plans:
        return None
    out = []
    for i, plan in enumerate(plans):
        n = int(plan.get("n", i))
        facts = plan.get("facts")
        f = run_dir / key / f"ours_{n}.xlsx"
        if facts is None and f.is_file() and not plan.get("没出来"):
            with column_map.without_model():
                facts = compare_facts.facts_of_file(f)
        out.append((n, facts, plan))
    return out


def judged(run_dir: Path, key: str, spec: dict) -> list[dict] | None:
    """存档里这一组那一遍的每一份产物，拿**现在的标准**判一次（[{n, 判, 不对的, 指纹}]）；这一组没跑成回 None。"""
    got = plan_facts(run_dir, key)
    if got is None:
        return None
    expects = list(spec.get("expect") or [])
    return [{"n": n, **judge(expects[n] if n < len(expects) else None, facts)} for n, facts, _plan in got]


def report(keys: list[str], groups: dict[str, dict], out: Path, against: Path | None) -> dict:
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
        verdicts = {v["n"]: v for v in (judged(out, key, groups.get(key, {})) or [])}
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
            v = verdicts.get(r["n"]) or {}
            line = f"   产物 {r['n']}：硬数据 {v.get('判') or '—'}；{said}"
            if "上一次" in r:
                line += "，上一次 " + ("—" if r["上一次"] is None else f"{r['上一次']} 条")
            print(line)
            for ln in v.get("不对的") or []:
                print("      !", ln)
            for ln in r.get("新冒出来") or []:
                print("      + 新冒出来", ln)
            for ln in r.get("修好") or []:
                print("      - 修好", ln)
            r.update({k: v[k] for k in ("判", "不对的", "指纹") if k in v})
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


def stability(keys: list[str], groups: dict[str, dict], run_dirs: list[Path]) -> dict:
    """几遍放在一起看：每一组每一份产物各遍判成什么、硬数据一共几种样子、哪一处不对出现了几遍。
    回 {组: {产物号: {判: [...], 几种样子, 不对的: {那一句: 几遍}}}}；没跑成的那一遍记「没跑成」。"""
    table: dict = {}
    for key in keys:
        rows: dict[int, dict] = {}
        for i, rdir in enumerate(run_dirs):
            got = judged(rdir, key, groups.get(key, {}))
            for n in ([v["n"] for v in got] if got else list(rows) or [0]):
                rows.setdefault(n, {"判": ["—"] * i, "指纹": [], "不对的": {}})
            for n, row in rows.items():
                v = next((x for x in (got or []) if x["n"] == n), None)
                row["判"] += ["—"] * (i - len(row["判"]))
                row["判"].append(v["判"] if v else "没跑成")
                if v:
                    if v["指纹"]:
                        row["指纹"].append(v["指纹"])
                    for ln in v["不对的"]:
                        row["不对的"][ln] = row["不对的"].get(ln, 0) + 1
        table[key] = {n: {"判": r["判"], "几种样子": len(set(r["指纹"])), "不对的": r["不对的"]}
                      for n, r in sorted(rows.items())}
    return table


def print_stability(table: dict, groups: dict[str, dict], rounds: int) -> bool:
    """打稳定性表；有一处「错」回 True。"""
    import compare_facts

    print(f"\n## 稳定性（{rounds} 遍；判：对 / 问人 = 该有数的格子空着 / 已知 = 不对的只有记在案的不稳 / 错 = 印出来的不对）")
    any_wrong = False
    for key, plans in table.items():
        name = groups.get(key, {}).get("name") or key
        for n, row in plans.items():
            verdicts = row["判"]
            good = sum(1 for v in verdicts if v == compare_facts.OK)
            any_wrong = any_wrong or compare_facts.WRONG in verdicts
            shapes = f"，硬数据 {row['几种样子']} 种样子" if row["几种样子"] > 1 else ""
            print(f"  {key} {name} 产物{n}：{' '.join(verdicts)}　（{good}/{len(verdicts)} 遍全对{shapes}）")
            for ln, count in sorted(row["不对的"].items(), key=lambda kv: -kv[1]):
                print(f"       {count}/{len(verdicts)} 遍：{ln}")
    return any_wrong


def append_baseline(keys: list[str], groups: dict[str, dict], run_dirs: list[Path], *, once: bool,
                    note: str = "", path: Path | None = None) -> None:
    """每一遍每一组的判法追加一行（发版闸门读）。写不进只说一句。"""
    import eval_gate
    from bll import clock

    rows = []
    when, head = clock.now_str(), eval_gate.git_head()      # 这一回的每一行同一个时间：闸门按它认「同一轮」
    for i, rdir in enumerate(run_dirs, 1):
        for key in keys:
            summary = _load_summary(rdir, key) or {}
            got = judged(rdir, key, groups.get(key, {}))
            rows.append({"时间": when, "git_head": head, "组": key,
                         "名字": groups.get(key, {}).get("name") or key, "遍": i, "共几遍": len(run_dirs),
                         "跑两遍": "关" if once else "开", "本厂资料": summary.get("本厂资料") or "",
                         "判": [v["判"] for v in got] if got else ["没跑成"],
                         "不对的": [ln for v in (got or []) for ln in v["不对的"]],
                         "目录": str(rdir), "另说": note})
    target = path or BASELINE
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"比对组基准没记上（{target}）：{exc}")


# ---------------------------------------------------------------- 认定标准

def _dump_expect(data: dict) -> str:
    """标准写成人改得动的样子：逐片、附加计费一行一条。"""
    j = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    out = ["{", f' "说明": {j(data.get("说明", ""))},', f' "认定自": {j(data.get("认定自", ""))},', ' "产物": [']
    products = data.get("产物") or []
    for pi, prod in enumerate(products):
        out.append("  {")
        parts = []
        for key, value in prod.items():
            if key in ("逐片", "附加计费") and isinstance(value, list):
                rows = ",\n".join(f"    {j(r)}" for r in value)
                parts.append(f'   {j(key)}: [\n{rows}\n   ]' if value else f'   {j(key)}: []')
            else:
                parts.append(f"   {j(key)}: {j(value)}")
        out.append(",\n".join(parts))
        out.append("  }" + ("," if pi < len(products) - 1 else ""))
    out += [" ]", "}"]
    return "\n".join(out) + "\n"


def bless(run_dir: Path, keys: list[str], groups: dict[str, dict], expect_dir: Path) -> int:
    """把人核过的那一遍认定成标准（每组一份 `<组>.json`）。产物没出全、读不出硬数据的那一组不认定。
    硬数据同 `plan_facts`：记着的那一份为准，没记的不问模型地读。"""
    import compare_facts
    from bll import clock
    from bll.formats import column_map

    done = 0
    for key in keys:
        summary = _load_summary(run_dir, key)
        plans = (summary or {}).get("plans") or []
        facts = []
        for i, plan in enumerate(plans):
            got = plan.get("facts")
            f = run_dir / key / f"ours_{int(plan.get('n', i))}.xlsx"
            if got is None and f.is_file():
                with column_map.without_model():
                    got = compare_facts.facts_of_file(f)
            facts.append(got)
        name = groups.get(key, {}).get("name") or key
        if not facts or any(not x or not x.get("逐片") for x in facts):
            print(f"  {key} {name}：那一遍没出全（或读不出逐片），没认定")
            continue
        data = {"说明": "这一组转出来的单据里必须对的硬数据（tools/compare_facts.py）。哪一格不该核就把它改成 null；"
                        "该空着等人填的写「空着」；整段不核就把那一段删掉。",
                "认定自": f"{run_dir}（{clock.now_str()} 认定）",
                "产物": [compare_facts.bless(x) for x in facts]}
        expect_dir.mkdir(parents=True, exist_ok=True)
        (expect_dir / f"{key}.json").write_text(_dump_expect(data), encoding="utf-8")
        rows = sum(len(x.get("逐片") or []) for x in facts)
        print(f"  {key} {name}：认定了 {len(facts)} 份产物、{rows} 行逐片 → {expect_dir / (key + '.json')}")
        done += 1
    return done


# ---------------------------------------------------------------- 入口

def _not_golden(groups_file: str, specs: dict[str, dict]) -> bool:
    """`--claude` 的那道闸：清单不在黄金集里、或有一组仿制没人核过，说清原因、回 True（不发）。"""
    import claude_backend

    why = claude_backend.golden_only(Path(groups_file), GOLDEN_DIR, specs)
    if why:
        print(why, flush=True)
    return bool(why)


def _other_models(picked: Path, test_key: Path) -> str:
    """`--llm` 给的那份与测试那份的模型名（text / vision 两段）不一样时，回一句记进基准的「另说」（发版闸门不认）；
    只换了 key 回空串。只读模型名，key 一个字都不碰。读不出照「不一样」说。"""
    import yaml

    def models(path: Path) -> tuple:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
        except (OSError, yaml.YAMLError):
            return ("?",)
        return tuple(str((data.get(seg) or {}).get("model") or "") for seg in ("text", "vision"))

    want, got = models(test_key), models(picked)
    if test_key.is_file() and want == got and "?" not in got:
        return ""
    return f"模型配置用 {picked.name}（模型 {' / '.join(got)}，与测试那份不同）"


def run_round(keys: list[str], out: Path, groups_file: str, flags: list[str], jobs: int) -> list[str]:
    """一遍：每一组一个子进程、`jobs` 组并着跑。回没跑成的那几组。"""
    queue, running, failed = list(keys), [], []
    while queue or running:
        while queue and len(running) < max(1, jobs):
            key = queue.pop(0)
            gdir = out / key
            gdir.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, TMP=str(gdir / "临时"), TEMP=str(gdir / "临时"), PYTHONIOENCODING="utf-8")
            (gdir / "临时").mkdir(exist_ok=True)
            err = open(gdir / "stderr.txt", "w", encoding="utf-8")
            proc = subprocess.Popen([sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--child", key,
                                     "--out", str(gdir), "--groups-file", groups_file, *flags],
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
    return failed


@contextlib.contextmanager
def _parent_never_asks():
    """这一段里（主进程：没进沙箱，模型配置是这台数据盘上下发的那一份）问模型一律直接抛（见文件头「主进程不问模型」）；
    出来时换回去（测试在同一个进程里调 `main`）。子进程不进这一段：子进程在 `run_child` 里换成测试 key 的沙箱。"""
    from bll.ai import llm_client

    def refuse(*_a, **_k):
        raise RuntimeError("比对组的主进程不问模型（只有沙箱里的子进程问）")

    # `_send`：早先 `from llm_client import chat` 绑住了原函数的，到发请求那一步也拦下
    names = ("chat", "embed", "_send")
    before = {n: getattr(llm_client, n) for n in names}
    for n in names:
        setattr(llm_client, n, refuse)
    try:
        yield
    finally:
        for n, fn in before.items():
            setattr(llm_client, n, fn)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="比对组真跑（沙箱、测试 key、打真模型）")
    ap.add_argument("--group", default="", help="只跑这几组（键或名字，逗号隔开），缺省全部")
    ap.add_argument("--once", action="store_true", help="只跑一遍：不跑第二遍、不合议，花费约三分之一")
    ap.add_argument("--repeat", type=int, default=1, help="每一组连跑几遍（看稳不稳，缺省 1）")
    ap.add_argument("--jobs", type=int, default=3, help="几组并着跑（缺省 3）")
    ap.add_argument("--out", default="", help="结果放哪（缺省 build/compare_runs/<北京时间>）")
    ap.add_argument("--against", default="", help="和上一次比：上一次的结果目录")
    ap.add_argument("--snapshot-patch", default="", help="沙箱里的规则快照先照 tools/<名字>.py 的 patch_snapshot 改过")
    ap.add_argument("--groups-file", default=str(GROUP_FILE), help="组清单（缺省 docs/比对组/比对组清单.json）")
    ap.add_argument("--llm-text-model", default="", help="文本那一段换哪个模型（填表、复查、写法整理都用它）")
    ap.add_argument("--vision-model", default="", help="看图那一段换哪个模型")
    ap.add_argument("--text-model", default="", help="formats.yaml 的 model.text（整理成文 / 订货明细 / 图纸第一层）换哪个模型")
    ap.add_argument("--no-record", action="store_true", help="不录模型的回答（缺省每一遍都录一盘在 <组>/回放/）")
    ap.add_argument("--llm", default="", help="模型配置 yaml（缺省 <data_root>/config/llm.test.yaml）；只读进内存")
    ap.add_argument("--claude", action="store_true",
                    help="每一次问模型都换成 Claude 最强那一档（tools/claude_backend.py）；只许跑黄金集里仿制核过的组")
    ap.add_argument("--check", nargs="*", default=None, metavar="目录",
                    help="不调模型：拿现在的标准把存档里的这几遍重判一次，出稳定性表")
    ap.add_argument("--bless", default="", metavar="目录", help="不调模型：把人核过的那一遍认定成标准（写 标准/<组>.json）")
    ap.add_argument("--child", default="", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    groups = load_groups(Path(args.groups_file))
    if args.child:
        if args.claude and _not_golden(args.groups_file, {args.child: groups[args.child]}):
            return 2                                    # 子进程自己再拦一道：别人单独起子进程也发不出去
        return run_child(args.child, groups[args.child], Path(args.out), once=args.once,
                         snapshot_patch=args.snapshot_patch, record=not args.no_record, claude=args.claude,
                         models={"llm_text_model": args.llm_text_model, "vision_model": args.vision_model,
                                 "text_model": args.text_model or None}, llm_path=args.llm)

    with _parent_never_asks():
        return _parent_main(args, groups)


def _parent_main(args, groups: dict[str, dict]) -> int:
    """主进程：认定、重判、或起子进程一组一组跑再汇总（在 `_parent_never_asks` 里跑）。"""
    keys = pick_groups(groups, args.group)
    if args.bless:
        run_dir = Path(args.bless)
        if not run_dir.is_dir():
            print(f"--bless 的目录不在：{run_dir}")
            return 2
        return 0 if bless(run_dir, keys, groups, Path(args.groups_file).parent / EXPECT_DIR_NAME) else 2
    if args.check is not None:
        dirs = [Path(d) for d in args.check]
        gone = [str(d) for d in dirs if not d.is_dir()]
        if gone or not dirs:
            print("--check 要给存档目录" + ("；不在的：" + "、".join(gone) if gone else ""))
            return 2
        return EXIT_WRONG if print_stability(stability(keys, groups, dirs), groups, len(dirs)) else 0

    if args.claude:
        if _not_golden(args.groups_file, {k: groups[k] for k in keys}):
            return 2
        if args.llm_text_model or args.vision_model or args.text_model:
            print("--claude 每一段都换成 Claude，不和换模型的那几个开关一起用。")
            return 2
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
    if args.llm:
        if not Path(args.llm).is_file():
            print(f"--llm 给的模型配置不在：{args.llm}")
            return 2
    elif not test_key.is_file():
        print(f"真跑一律走测试那把 key（{test_key}），这台机器上没有这份文件。")
        return 2
    other_models = _other_models(Path(args.llm), test_key) if args.llm else ""
    repeat = max(1, int(args.repeat))
    out = Path(args.out) if args.out else OUT_ROOT / (clock.stamp() + ("-once" if args.once else "")
                                                      + ("-claude" if args.claude else ""))
    out.mkdir(parents=True, exist_ok=True)
    print(f"结果放在 {out}；{len(keys)} 组，" + ("只跑一遍" if args.once else "跑两遍")
          + (f"，每组连跑 {repeat} 遍" if repeat > 1 else "") + f"，{max(1, args.jobs)} 组并着跑", flush=True)

    flags = (["--once"] if args.once else []) + (["--snapshot-patch", args.snapshot_patch] if args.snapshot_patch else [])
    flags += ["--no-record"] if args.no_record else []
    flags += ["--claude"] if args.claude else []
    flags += ["--llm", args.llm] if args.llm else []
    for opt, value in (("--llm-text-model", args.llm_text_model), ("--vision-model", args.vision_model),
                       ("--text-model", args.text_model)):
        if value:
            flags += [opt, value]
    failed: list[str] = []
    round_dirs: list[Path] = []
    for i in range(1, repeat + 1):
        rdir = out if repeat == 1 else out / f"第{i}遍"
        rdir.mkdir(parents=True, exist_ok=True)
        if repeat > 1:
            print(f"\n=== 第 {i} 遍 / 共 {repeat} 遍", flush=True)
        failed += [k for k in run_round(keys, rdir, args.groups_file, flags, args.jobs) if k not in failed]
        report(keys, groups, rdir, against)
        round_dirs.append(rdir)

    table = stability(keys, groups, round_dirs)
    wrong = print_stability(table, groups, len(round_dirs))
    (out / "稳定性.json").write_text(json.dumps({k: {str(n): r for n, r in v.items()} for k, v in table.items()},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
    note = "；".join(x for x in (f"规则快照照 {args.snapshot_patch} 改过" if args.snapshot_patch else "",
                                "换过模型" if (args.llm_text_model or args.vision_model or args.text_model) else "",
                                other_models) if x)
    if Path(args.groups_file).resolve() == GROUP_FILE.resolve():
        append_baseline(keys, groups, round_dirs, once=args.once, note=note)   # 发版闸门只认比对组那份清单
    if failed:
        print("没跑成的：" + "、".join(failed))
    return 1 if failed else (EXIT_WRONG if wrong else 0)


if __name__ == "__main__":
    raise SystemExit(main())
