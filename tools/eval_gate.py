"""发版前的评测闸门：转格式那一层改了，就得拿有人工真值的几份单据真跑过一遍才许发（2026-11-08，agent 层第 5 步）。

由来：用户问「我们现在的项目可以定义为 agent 嘛？」，答复里第 5 条是「评测当闸门：比对组加 measure_doc_fill 已经是回归集，
定成发版前必过的一关。agent 没有评测循环就是在凭感觉改」，用户拍板「你直接做吧」。

怎么判（`problems`，纯函数、不碰网络）
------------------------------------
读 `dist_installer/转格式基准.jsonl`（`tools/measure_doc_fill.py` 每跑一次追加几行，`--sandbox` 也追加到这里——它是量法的账，
不是业务数据，所以落在发版目录旁边、不落数据盘），取**最近一轮**（最后一行往前 `RUN_WINDOW_S` 秒内的那几行），要：
1. 有记录；
2. 不超过 `MAX_AGE_DAYS` 天；
3. 三份有人工真值的样本（`REQUIRED`）都在、每份 `错` 为零、「本该空着却填了」为空；
   那一轮得是照测试那一家（`TEST_COMPANY`）的本厂资料与规则跑的（2026-11-17 用户：「所有的测试以锦绣前程这边的结果为准」；
   行里的「本厂资料」记着是哪一家，老记录没有这一格的照旧认——那时这台电脑只登录过这一家）；
4. 那一轮记着的 `git_head` 之后，`WATCHED` 里那几处（转格式与规则那一层、随包规则、模板）**一处都没改过**
   （`git diff --name-only <head> HEAD -- …` 为空）；老记录没有 `git_head` 的按第 2 条管。
不过就把理由逐条交回；`publish_release.py` 在闸门之后、签名之前问它，`--allow-stale-eval` 是逃生口（用过记进 publish.log）。

只改界面、不碰 `WATCHED` 的发版，拿上一次的基准照样过——这道闸只在转格式那一层动过之后要人重跑一遍。
跑法：`.venv\\Scripts\\python.exe tools\\measure_doc_fill.py --sandbox`（测试那把 key，几份单据各一遍，几分钟）。

比对组那一半（2026-11-24，`group_problems`）
------------------------------------------
用户：「整理功能里面有很多当下改了的错误，当下没出错，过一阵子又出错……能否系统性排除问题。」那三份真值样本只管得住三种单据；
十几组比对组以前每修一组只重跑那一组、看「差异 N 条」，别的组变没变没人知道。现在每一组有认定过的硬数据标准
（`docs/比对组/标准/<组>.json`，`tools/compare_facts.py`），`tools/run_compare_groups.py` 每一遍每一组往
`dist_installer/比对组基准.jsonl` 追加一行判法。这一半要：认定过标准的**每一组**，它最近那一轮真跑
5. 有记录、不超过 `MAX_AGE_DAYS` 天、至少连跑 `MIN_REPEAT` 遍（一遍对了不算稳）；
6. 每一遍的硬数据都没有「错」、没有没跑成的（「问人」——该有数的格子空着等人填——放行，只在打出来的话里数一句）；
7. 是照测试那一家的本厂资料与规则跑的，没改过规则快照、没换过模型（`另说` 为空）；
8. 那一轮记着的提交之后 `WATCHED` 一处没改过。
这台电脑上没有比对组（`docs/比对组/` 不进 git）时这一半不查、说一句。跑法：`HOW_TO_RUN_GROUPS`。
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:          # `python tools\eval_gate.py` 单独跑时也找得到 bll
    sys.path.insert(0, str(ROOT))
#: 量法的账落在这里（`tools/measure_doc_fill.py` 追加；gitignore 的 dist_installer/ 下）
BASELINE = ROOT / "dist_installer" / "转格式基准.jsonl"
#: 这几处改过就得重跑
WATCHED: tuple[str, ...] = ("bll/formats", "bll/rules", "bll/knowledge/assemble.py", "bll/knowledge/sources.py",
                            "config/prompt_knowledge_rules.md", "config/formats.example.yaml", "templates")
#: 三份有人工真值的样本（`measure_doc_fill.CASES` 里的 name）
REQUIRED: tuple[str, ...] = ("青岛沐鑫", "金昌达", "冠鲁两份")
#: 评测只认照这一家的本厂资料与规则跑的那几行（样本与真值全是它的单据；`measure_doc_fill.TEST_COMPANY` 同一个值，用例钉着）
TEST_COMPANY = "jxqc"
MAX_AGE_DAYS = 30
#: 最后一行往前这么多秒内的几行算同一轮
RUN_WINDOW_S = 600
HOW_TO_RUN = ".venv\\Scripts\\python.exe tools\\measure_doc_fill.py --sandbox"
#: 比对组那一份账（`tools/run_compare_groups.py` 每一遍每一组追加一行；`run_compare_groups.BASELINE` 同一处，用例钉着）
GROUP_BASELINE = ROOT / "dist_installer" / "比对组基准.jsonl"
#: 每一组最近那一轮至少连跑几遍
MIN_REPEAT = 2
HOW_TO_RUN_GROUPS = ".venv\\Scripts\\python.exe -X utf8 tools\\run_compare_groups.py --once --repeat 2"


def read_rows(path: Path | None = None) -> list[dict]:
    p = path or BASELINE
    try:
        text = p.read_text(encoding="utf-8-sig")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _when(row: dict) -> datetime | None:
    raw = str(row.get("时间") or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def latest_run(rows: list[dict]) -> list[dict]:
    """最近一轮：最后一行（按时间）往前 `RUN_WINDOW_S` 秒内的几行。没时间的行不算。"""
    timed = [(w, r) for r in rows if (w := _when(r)) is not None]
    if not timed:
        return []
    last = max(w for w, _r in timed)
    return [r for w, r in timed if (last - w).total_seconds() <= RUN_WINDOW_S]


def changed_since(head: str, watched=WATCHED, cwd: Path | None = None) -> list[str] | None:
    """`head` 之后 `watched` 里改过的文件；查不出（不是仓库、那个提交不在了）回 None。"""
    try:
        out = subprocess.run(["git", "diff", "--name-only", head, "HEAD", "--", *watched], cwd=str(cwd or ROOT),
                             capture_output=True, text=True, timeout=20, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]


def problems(rows: list[dict], *, now: datetime, changed=changed_since) -> list[str]:
    """不能放行的理由（空 = 放行）。`changed(head)` 查那一轮之后 WATCHED 改没改（回 None = 查不出，也算理由）。"""
    run = latest_run(rows)
    if not run:
        return [f"没有评测记录（{BASELINE.name}）：先跑一遍 {HOW_TO_RUN}"]
    reasons: list[str] = []
    when = max(w for w in (_when(r) for r in run) if w is not None)
    if now - when > timedelta(days=MAX_AGE_DAYS):
        reasons.append(f"最近一轮评测是 {when:%Y-%m-%d} 跑的，超过 {MAX_AGE_DAYS} 天了：重跑一遍 {HOW_TO_RUN}")
    by_name: dict[str, dict] = {}
    for r in run:
        by_name.setdefault(str(r.get("样本") or ""), r)
    for name in REQUIRED:
        r = by_name.get(name)
        if r is None:
            reasons.append(f"最近一轮评测里没有「{name}」这一份（三份有人工真值的样本都要跑）")
            continue
        if r.get("跳过") or r.get("崩了") or r.get("没出来"):
            reasons.append(f"「{name}」那一份没跑成：{r.get('跳过') or r.get('崩了') or r.get('没出来')}")
            continue
        whose = str(r.get("本厂资料") or "").strip()
        if whose and whose != TEST_COMPANY:
            reasons.append(f"「{name}」那一份是照「{whose}」的本厂资料与规则跑的，评测一律以 {TEST_COMPANY} 的为准："
                           f"重跑一遍 {HOW_TO_RUN}")
            continue
        wrong = int(r.get("错") or 0)
        filled = list(r.get("本该空着却填了") or [])
        if wrong:
            reasons.append(f"「{name}」真值 {int(r.get('对') or 0) + wrong} 格里错了 {wrong} 格")
        if filled:
            reasons.append(f"「{name}」有 {len(filled)} 格本该空着却填了：{'、'.join(str(x) for x in filled[:5])}")
    head = str(run[-1].get("git_head") or "").strip()
    if head:
        files = changed(head)
        if files is None:
            reasons.append(f"评测那一轮记的提交 {head} 现在查不到（不在这个仓库里 / git 不在）：重跑一遍 {HOW_TO_RUN}")
        elif files:
            shown = "、".join(files[:8]) + (f" 等 {len(files)} 处" if len(files) > 8 else "")
            reasons.append(f"评测那一轮（提交 {head}）之后转格式那一层改过：{shown}。改完要重跑一遍 {HOW_TO_RUN}")
    return reasons


def group_problems(rows: list[dict], wanted: dict[str, str], *, now: datetime, changed=changed_since) -> list[str]:
    """比对组那一半不能放行的理由（空 = 放行）。`wanted`：认定过标准的那几组 {键: 名字}；`rows`：`GROUP_BASELINE` 的行。"""
    reasons: list[str] = []
    stale: dict[str, list[str]] = {}
    asking = known = 0
    for key, name in wanted.items():
        mine = [(w, r) for r in rows if r.get("组") == key and (w := _when(r)) is not None]
        if not mine:
            reasons.append(f"比对组「{name}」没有真跑记录：跑一遍 {HOW_TO_RUN_GROUPS}")
            continue
        last = max(w for w, _r in mine)
        run = [r for w, r in mine if w == last]
        if str(run[0].get("另说") or "").strip():
            reasons.append(f"比对组「{name}」最近那一轮不是照平常的样子跑的（{run[0]['另说']}）：重跑一遍 {HOW_TO_RUN_GROUPS}")
            continue
        if now - last > timedelta(days=MAX_AGE_DAYS):
            reasons.append(f"比对组「{name}」最近一轮是 {last:%Y-%m-%d} 跑的，超过 {MAX_AGE_DAYS} 天了：重跑一遍 {HOW_TO_RUN_GROUPS}")
            continue
        whose = {str(r.get("本厂资料") or "").strip() for r in run} - {"", TEST_COMPANY}
        if whose:
            reasons.append(f"比对组「{name}」最近那一轮是照「{'、'.join(sorted(whose))}」的本厂资料与规则跑的，"
                           f"一律以 {TEST_COMPANY} 的为准：重跑一遍 {HOW_TO_RUN_GROUPS}")
            continue
        if len(run) < MIN_REPEAT:
            reasons.append(f"比对组「{name}」最近那一轮只跑了 {len(run)} 遍，至少连跑 {MIN_REPEAT} 遍（一遍对了不算稳）："
                           f"{HOW_TO_RUN_GROUPS}")
        for r in sorted(run, key=lambda x: int(x.get("遍") or 0)):
            verdicts = [str(v) for v in (r.get("判") or [])]
            if "没跑成" in verdicts or not verdicts:
                reasons.append(f"比对组「{name}」第 {r.get('遍')} 遍没跑成")
            elif "错" in verdicts:
                shown = "；".join(str(x) for x in (r.get("不对的") or [])[:3])
                reasons.append(f"比对组「{name}」第 {r.get('遍')} 遍转出来的硬数据有错：{shown}")
            asking += verdicts.count("问人")
            known += verdicts.count("已知")
        head = str(run[0].get("git_head") or "").strip()
        if head:
            stale.setdefault(head, []).append(name)
    for head, names in stale.items():
        files = changed(head)
        who = "、".join(names[:6]) + (f" 等 {len(names)} 组" if len(names) > 6 else "")
        if files is None:
            reasons.append(f"比对组（{who}）那一轮记的提交 {head} 现在查不到：重跑一遍 {HOW_TO_RUN_GROUPS}")
        elif files:
            shown = "、".join(files[:8]) + (f" 等 {len(files)} 处" if len(files) > 8 else "")
            reasons.append(f"比对组（{who}）那一轮（提交 {head}）之后转格式那一层改过：{shown}。改完要重跑一遍 {HOW_TO_RUN_GROUPS}")
    if asking and not reasons:
        print(f"[评测闸门] 比对组里有 {asking} 份产物是「问人」（该有数的格子空着、等人在确认窗里填），放行。")
    if known and not reasons:
        print(f"[评测闸门] 比对组里有 {known} 份产物不对的只是记在案的不稳（标准里写着「已知不稳」的那几样），放行；"
              "哪几样看那一组的标准与真跑的稳定性表。")
    return reasons


def wanted_groups() -> dict[str, str] | None:
    """认定过硬数据标准的那几组 {键: 名字}；这台电脑上没有比对组（那个文件夹不进 git）回 None。"""
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    try:
        import run_compare_groups as rcg

        if not rcg.GROUP_FILE.is_file():
            return None
        return {k: str(g.get("name") or k) for k, g in rcg.load_groups().items() if g.get("expect")}
    except (SystemExit, OSError, ValueError):
        return None


def check(now: datetime | None = None, path: Path | None = None, group_path: Path | None = None,
          wanted: dict[str, str] | None = None) -> tuple[bool, list[str]]:
    """(放行, 理由)。给 `publish_release` 用；理由是给人看的中文。两半都查：三份真值样本、比对组的硬数据。"""
    from bll import clock

    when = now or clock.now()
    reasons = problems(read_rows(path), now=when)
    wanted = wanted if wanted is not None else wanted_groups()
    if wanted is None:
        print("[评测闸门] 这台电脑上没有比对组（docs/比对组），硬数据那一半没查。")
    else:
        reasons += group_problems(read_rows(group_path or GROUP_BASELINE), wanted, now=when,
                                  changed=lambda head: changed_since(head))
    return (not reasons), reasons


def git_head(cwd: Path | None = None) -> str:
    """现在的提交（短哈希）；查不出回空串。量法写进每一行。"""
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(cwd or ROOT), capture_output=True,
                             text=True, timeout=10, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def main() -> int:
    ok, reasons = check()
    if ok:
        print("[评测闸门] 通过：最近一轮评测三份真值都对、比对组的硬数据都没有错，之后转格式那一层没改过。")
        return 0
    print("[评测闸门] 不通过：")
    for line in reasons:
        print(f"[评测闸门]   - {line}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
