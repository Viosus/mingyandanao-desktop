"""比对组的回放：把真跑时录下来的模型回答（`tools/llm_cassette.py` 的一盘）放给**现在的程序**，不花钱、不联网，
看同样的回答转出来的单据硬数据还对不对。给全套测试（`tests/test_compare_replay.py`）与手工排查用。

由来（2026-11-24）：用户「当下改了的错误，当下没出错，过一阵子又出错……能否系统性排除问题」。真跑多遍治「模型每次答得不一样」；
回放治另一头——程序后来的改动把以前兜住的情形放了过去（组3：11-03 加的「照原件补行」只按编号补，把客户说不做的两块补了回来；
那一回要是有一盘「模型把 FX-40 两种尺寸一起丢了」的回放在全套测试里，当天就红了）。

回放库
------
`docs/比对组/回放/<组>/<名字>/`（跟着单据走、不进 git）：一盘 = `tape.json`（回答）+ `meta.json`（输入文件的指纹、几个开关、
模型配置（没有密钥）、收进来时判成什么）+ `company.yaml` / `pages.json`（那一遍用的本厂资料与规则快照——回放用它们，
公司库里的规则后来怎么改都不影响这一盘）。

- 收（`keep`）：从一轮真跑的结果里把每一组**没见过的答法**收进来（同一组里回答一字不差的只留一盘），连答得不对、
  程序没兜住的那几盘也收——那正是以后要修的；每组最多留 `KEEP_PER_GROUP` 盘真跑录音（判成不对的优先留；写了「留着」的手改盘不占名额）。
- 放（`replay`）：照那一盘的开关搭沙箱、装上回答、照整理页那条路转一遍、读硬数据、对着这一组**现在的标准**判。
  **北京时间停在这一盘录的那一刻**（`meta.json` 的「时间」；2026-12-09 加）：订货时间填开单当天、交货时间照工期往后数，
  硬数据的指纹里有它们——不冻住，「已知」那几盘录完第二天就「变了个样」（打 1.30.0 时组9 一盘手改盘就这么红的）。
  对不上盘（程序多问了一次模型、问的地方改了名）不拿别的回答顶，记在 `misses` 里——那一盘要重录（真跑一遍）。
- 每一盘该是什么结果记在它的 `meta.json`「回放该是」里：`对` = 必须对着标准全对；`已知` = 这一盘的答法程序兜不住
  （模型把数抄错了这类），回放出来的硬数据要么和收进来时一样、要么已经全对（那就改成 `对`）——悄悄变成第三种样子就是红。

用法
----
    .venv\\Scripts\\python.exe -X utf8 tools\\compare_replay.py keep build\\compare_runs\\<某一轮> [--group g3]
    .venv\\Scripts\\python.exe -X utf8 tools\\compare_replay.py run [--group g3]        # 把回放库放一遍、打一张表
    .venv\\Scripts\\python.exe -X utf8 tools\\compare_replay.py list
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import run_compare_groups as rcg  # noqa: E402

#: 回放库（`docs/比对组/` 整个不进 git）
LIBRARY = rcg.GROUP_DIR / "回放"
#: 一组最多留几盘
KEEP_PER_GROUP = 6
#: 一盘回放出来该是什么
MUST_PASS, KNOWN_BAD = "对", "已知"


def tapes(group: str = "", library: Path | None = None) -> list[Path]:
    """回放库里的每一盘（那一盘的文件夹），按组、按名字排。"""
    lib = library or LIBRARY
    if not lib.is_dir():
        return []
    out = []
    for gdir in sorted(p for p in lib.iterdir() if p.is_dir()):
        if group and gdir.name != group:
            continue
        out += sorted(p for p in gdir.iterdir() if (p / "tape.json").is_file() and (p / "meta.json").is_file())
    return out


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def answers_key(tape: dict) -> str:
    """一盘的答法指纹：每一次的回答（或那句错）连起来。同一组里指纹一样的是同一种答法，只留一盘。"""
    parts = [str(c.get("回答") if "回答" in c else (c.get("错") or {}).get("话")) for c in tape.get("问模型") or []]
    parts += [json.dumps(p.get("结果"), ensure_ascii=False, sort_keys=True) for p in tape.get("文档解析") or []]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8", "replace")).hexdigest()[:16]


def inputs_changed(meta: dict) -> list[str]:
    """这一盘录的时候的输入文件，现在不在了或内容变了的那几份（变了这一盘就不作数）。"""
    out = []
    for rel, sha in (meta.get("输入指纹") or {}).items():
        f = rcg.GROUP_DIR / rel
        if not f.is_file():
            out.append(f"{rel}（不在了）")
        elif rcg._file_sha(f) != sha:  # noqa: SLF001
            out.append(f"{rel}（内容变了）")
    return out


def recorded_at(meta: dict):
    """这一盘录的时刻（北京时间，带时区）；`meta.json` 的「时间」是 `clock.now_str()` 写的，读不出交回 None（照现在的钟放）。"""
    from datetime import datetime

    from bll import clock

    text = str(meta.get("时间") or "").strip()
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=clock.FACTORY_TZ)
    except ValueError:
        return None


def replay(tape_dir: Path, work: Path, *, patch=setattr, expect: list | None = None) -> dict:
    """把一盘放一遍。`work`：一个空目录（沙箱与转出来的单据都落这里）。`patch(对象, 名字, 值)`：测试交 `monkeypatch.setattr`。
    `expect`：这一组现在的标准（不给就照组清单旁边那一份）。回
    {组, 名字, 产物: [{n, 判, 不对的, 指纹, facts}], misses, unused, 档, 跳过, 秒}；输入文件变了回 `跳过` 的原因、不放。"""
    import llm_cassette
    import measure_doc_fill as mdf

    meta, tape = _read(tape_dir / "meta.json"), _read(tape_dir / "tape.json")
    key = str(meta.get("组") or tape_dir.parent.name)
    out: dict = {"组": key, "名字": tape_dir.name, "产物": [], "misses": [], "unused": [], "档": [], "跳过": "", "秒": 0.0}
    changed = inputs_changed(meta)
    if changed:
        out["跳过"] = "输入文件和录的时候不一样了：" + "、".join(changed)
        return out
    spec = dict(meta.get("spec") or {})
    if expect is None:
        expect = (rcg.load_groups().get(key) or {}).get("expect") if rcg.GROUP_FILE.is_file() else None
    spec["expect"] = list(expect or [])
    spec["human"] = []                      # 回放只判硬数据，不对员工那份（省时间）
    sandbox = work / "沙箱"
    sandbox.mkdir(parents=True, exist_ok=True)
    switches = {k: v for k, v in (meta.get("开关") or {}).items()
                if k in ("source_first", "form_model", "second_model", "twice_on", "direct_pdf", "text_model")}
    company, snap = tape_dir / "company.yaml", tape_dir / "pages.json"
    mdf.set_up_sandbox(sandbox, company=company if company.is_file() else None, snapshot=snap if snap.is_file() else None,
                       llm=dict(meta.get("模型配置") or {}), formats=mdf.formats_for(**switches), patch=patch)
    patch(tempfile, "tempdir", str(work))        # 读文件时的临时文件也落在这一盘自己的目录里
    recorded = recorded_at(meta)
    if recorded is not None:                     # 钟停在录的那一刻（见文件头「放」那一条）
        from bll import clock

        patch(clock, "now", lambda: recorded)
    # 进程里记着的几样先清掉（上一盘留下的「这个模型没开通」「这份文件解析过了」不许带到这一盘）
    from bll.ai import llm_client
    from bll.formats import column_map, parsex, twice

    twice.reset_unavailable()
    llm_client.reset_param_memo()
    parsex.forget()
    # 认表认行「同一份提示词这个进程里只问一次」：同一组几盘的输入一样、问话一样，不清的话后一盘拿的是前一盘的回答
    # （全套里一个进程连放好几盘，2026-12-16 第三笔收进同一组两遍答得不一样的盘才撞出来）
    patch(column_map, "_ASKED", {})
    # 文档解析服务：这一盘录过它的结果才放行（放的是录下来的那一份，`Player` 换掉了真交出去的那一步）；没录过就照「用不了」走
    patch(parsex, "_BLOCKED", "" if tape.get("文档解析") else "回放的这一盘里没有文档解析的结果。")
    player = llm_cassette.Player(tape)
    player.install(patch)
    t0 = time.time()
    log: list[str] = []
    try:
        recs = rcg.convert(spec, work, say=lambda *a: log.append(" ".join(str(x) for x in a)))
        out["产物"] = [{"n": r["n"], "判": r["判"], "不对的": r["不对的"], "指纹": r["指纹"], "facts": r.get("facts")}
                       for r in recs]
    except BaseException as exc:  # noqa: BLE001 - 放不动也要把原因交回去
        out["崩了"] = repr(exc)
        log.append(traceback.format_exc())
    out.update({"misses": list(player.misses), "unused": player.unused(), "档": list(player.tiers),
                "秒": round(time.time() - t0, 1), "log": log})
    return out


def settle(result: dict, meta: dict) -> list[str]:
    """这一盘放出来的结果站不站得住（空 = 站得住）：
    - 对不上盘（`misses`）、崩了：站不住；
    - 「回放该是：对」的每一份产物都要判成对；
    - 「已知」的：每一份要么判成对（那就该改成「对」了，也算一条——提醒把它转正），要么硬数据和收进来时一模一样。"""
    import compare_facts

    problems = []
    if result.get("跳过"):
        return problems
    if result.get("崩了"):
        problems.append(f"放的时候崩了：{result['崩了']}")
    if result.get("misses"):
        problems.append("对不上盘（程序多问了模型，或问的地方改了名；这一盘要重录）：" + "；".join(result["misses"][:4]))
    want = str(meta.get("回放该是") or MUST_PASS)
    kept = list(meta.get("回放指纹") or [])
    for p in result.get("产物") or []:
        n = int(p.get("n", 0))
        if want == MUST_PASS:
            if p["判"] != compare_facts.OK:
                problems.append(f"产物 {n} 判成「{p['判']}」：" + "；".join(p["不对的"][:6]))
        elif p["判"] == compare_facts.OK:
            problems.append(f"产物 {n} 现在全对了：把这一盘 meta.json 的「回放该是」改成「{MUST_PASS}」")
        elif n < len(kept) and kept[n] and p["指纹"] != kept[n]:
            problems.append(f"产物 {n} 的硬数据和收进来时不一样了（还是不对，但变了个样）：" + "；".join(p["不对的"][:6]))
    if not result.get("产物") and not problems:
        problems.append("一份产物都没出")
    return problems


# ---------------------------------------------------------------- 收进回放库

def keep(run_dir: Path, keys: list[str], *, library: Path | None = None, limit: int = KEEP_PER_GROUP) -> list[str]:
    """从一轮真跑的结果（`run_dir/<组>/回放/`，连跑几遍时是 `run_dir/第N遍/<组>/回放/`）里把没见过的答法收进回放库。
    收之前先放一遍：放得通（对得上盘）才收，放出来的判法与硬数据指纹记进它的 meta。回说了什么。"""
    import compare_facts

    lib = library or LIBRARY
    said: list[str] = []
    for key in keys:
        have = {answers_key(_read(t / "tape.json")): t for t in tapes(key, lib)}
        # 连跑几遍时每一遍一个子目录（「第N遍」；手改出来的几盘也是一盘一个子目录）；只跑一遍时盘就在这一层
        rounds = sorted(p for p in run_dir.iterdir()
                        if p.is_dir() and (p / key / rcg.TAPE_DIR / "tape.json").is_file()) or [run_dir]
        for rdir in rounds:
            src = rdir / key / rcg.TAPE_DIR
            if not (src / "tape.json").is_file():
                continue
            tape, meta = _read(src / "tape.json"), _read(src / "meta.json")
            sig = answers_key(tape)
            if sig in have:
                continue
            work = _work_dir("keep")
            result = _replay_in_child(src, work)
            shutil.rmtree(work, ignore_errors=True)
            if result.get("跳过") or result.get("崩了") or result.get("misses") or not result.get("产物"):
                said.append(f"{key}：{rdir.name} 那一遍没收（" + (result.get("跳过") or result.get("崩了")
                            or ("对不上盘：" + "；".join(result.get("misses") or [])) or "一份产物都没出") + "）")
                continue
            verdicts = [p["判"] for p in result["产物"]]
            good = all(v == compare_facts.OK for v in verdicts)
            meta["回放该是"] = MUST_PASS if good else KNOWN_BAD
            meta["回放指纹"] = [p["指纹"] for p in result["产物"]]
            meta["收进来时"] = {"判": verdicts, "不对的": [ln for p in result["产物"] for ln in p["不对的"]],
                               "来自": str(rdir / key)}
            name = f"{str(meta.get('时间') or '')[:16].replace(':', '').replace(' ', '-')}-{sig[:6]}"
            dst = lib / key / name
            dst.mkdir(parents=True, exist_ok=True)
            for f in src.iterdir():
                if f.is_file() and f.name != "meta.json":
                    shutil.copy2(f, dst / f.name)
            (dst / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
            have[sig] = dst
            said.append(f"{key}：收了 {name}（{'、'.join(verdicts)}）")
        # 太多了：判成对的、老的先让位（不对的那几盘是要修的，留着；meta 里写了「留着」的——照一次真出过的毛病手改出来的那几盘——不让位）。
        # 写了「留着」的也不占名额（2026-12-08 铁律 14 第 5 条每道闸补一盘之后，几组的手改盘就超过了名额，收新的真跑录音时让位的
        # 会是真跑盘——真跑盘才是「模型这一回真这么答」的证据）
        mine = [t for t in tapes(key, lib) if not _read(t / "meta.json").get("留着")]
        extra = len(mine) - max(1, limit)
        if extra > 0:
            passing = [t for t in mine if str(_read(t / "meta.json").get("回放该是")) == MUST_PASS
                       and not _read(t / "meta.json").get("留着")]
            for t in passing[:extra]:
                shutil.rmtree(t, ignore_errors=True)
                said.append(f"{key}：{t.name} 让位（这一组留 {limit} 盘）")
    return said


def _work_dir(tag: str) -> Path:
    """放一盘用的工作目录：放在仓库的 build 下面（不进 git）。不用系统临时目录——这台开发机上从仓库里起的 Python
    写不进系统临时目录，`tempfile` 会退到当前目录、在仓库根上留下一个个文件夹。"""
    import uuid

    work = ROOT / "build" / "_replay" / f"{tag}-{uuid.uuid4().hex[:10]}"
    work.mkdir(parents=True, exist_ok=True)
    return work


def _replay_in_child(tape_dir: Path, work: Path) -> dict:
    """另起一个进程放一盘（搭沙箱换的是整个进程的数据盘根；命令行里一盘一个进程，互不相干）。"""
    import subprocess

    out_file = work / "result.json"
    cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "one", str(tape_dir), "--work", str(work)]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return _read(out_file)
    except (OSError, ValueError):
        return {"崩了": f"放的那个进程没交回结果（退出码 {proc.returncode}）：{(proc.stderr or '')[-400:]}", "产物": [],
                "misses": [], "unused": [], "档": [], "跳过": ""}


# ---------------------------------------------------------------- 入口

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="比对组的回放（不调模型、不联网）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keep", help="从一轮真跑的结果里把没见过的答法收进回放库")
    k.add_argument("run_dir")
    k.add_argument("--group", default="")
    r = sub.add_parser("run", help="把回放库放一遍、打一张表")
    r.add_argument("--group", default="")
    sub.add_parser("list", help="回放库里有哪几盘")
    o = sub.add_parser("one", help=argparse.SUPPRESS)
    o.add_argument("tape_dir")
    o.add_argument("--work", required=True)
    args = ap.parse_args(argv)

    if args.cmd == "one":
        import measure_doc_fill as mdf

        mdf.TAPE = None
        work = Path(args.work)
        work.mkdir(parents=True, exist_ok=True)
        result = replay(Path(args.tape_dir), work)
        result.pop("log", None)
        (work / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        return 0
    if args.cmd == "list":
        for t in tapes():
            meta = _read(t / "meta.json")
            print(f"{t.parent.name}/{t.name}：{meta.get('回放该是')}　跑两遍 {'开' if (meta.get('开关') or {}).get('twice_on') else '关'}"
                  f"　问模型 {meta.get('问模型几次')} 次　录于 {meta.get('时间')}（{meta.get('git')}）")
        return 0
    groups = rcg.load_groups()
    if args.cmd == "keep":
        run_dir = Path(args.run_dir)
        if not run_dir.is_dir():
            print(f"目录不在：{run_dir}")
            return 2
        for line in keep(run_dir, rcg.pick_groups(groups, args.group)) or ["没有新的答法可收"]:
            print(" ", line)
        return 0
    bad = 0
    for t in tapes():
        key = t.parent.name
        if args.group and key not in rcg.pick_groups(groups, args.group):
            continue
        work = _work_dir("run")
        result = _replay_in_child(t, work)
        problems = settle(result, _read(t / "meta.json"))
        verdicts = "、".join(p["判"] for p in result.get("产物") or []) or "—"
        state = "跳过：" + result["跳过"] if result.get("跳过") else ("站不住" if problems else "站得住")
        print(f"{key}/{t.name}：{verdicts}　{state}　{result.get('秒', 0)} 秒")
        for line in problems:
            print("    !", line)
        bad += bool(problems)
        shutil.rmtree(work, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
