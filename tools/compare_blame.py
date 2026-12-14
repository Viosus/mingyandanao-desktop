# -*- coding: utf-8 -*-
"""比对组真跑里每一处「错」断在哪一步：服务、模型、我们，还是要人看（2026-12-14 用户拍板「做归因工具，接进周跑报告」）。

由来：用户「出了读取不全或者理解不全的问题时，我不明白到底是 qwen 和 kimi 的模型不够强力，还是我们的工作流和 agent 搭建有问题」。
2026-12-13 手查 `build/compare_runs` 里正式流程的几处错：三处是连不上模型服务，两处是模型（看手写涂改的字、交回的不是 JSON），
两处是我们（规则没写到、程序那一步没加上）。每一次真跑都录了回放（`<组>/回放/tape.json`：每一次问模型的原文与回答），
问三句就分得开，这里把它做成程序：
1. 那一步跑成了吗？回放里记着「错」= 服务（连不上、超时；5xx 会自动再试，不记）。
2. 模型拿到的原文里有没有答案？原文 = 填表那一问里【原文开始】到【原文结束】那一段：程序读出来的原件，加上看图抄出来的字。
3. 模型交的对不对？交对了、成品不对 = 程序弄的（我们）；原文里有、交错了 = 模型；原文里没有 = 看图没抄出来（模型，
   也可能原件上就看不清），或者没有图、程序读原件没读出来（我们，也可能原件本来就没有，那是标准该改）。
写法、口径那几格（产品名称、编号与记号、需方、项目名称）：模型交的就是成品上那样时，分不出是「规则没写到」还是
「模型没照规则写」，归「要人看」，把模型交的、标准要的那几个字原文里有没有，一并摆出来。

归的是「断在哪一步」，不是「谁的错」；零模型、不连库、只读存档。判对错用的标准与读法和 `run_compare_groups.py` 是同一份
（`plan_facts` + `compare_facts.check`），只看「错」，不看「问人」「已知」。

用法：
  .venv/Scripts/python.exe -X utf8 tools/compare_blame.py build/compare_runs/weekly/<时间>     # 一轮（含第N遍）或其中一遍
  每周真跑（`tools/weekly_compare.py`）跑完自动归一次：写进那一轮的 `归因.json` / `归因.md`、日志末尾、`weekly-last.json` 的「归因」。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import compare_facts  # noqa: E402

#: 归到哪一边（报告里照这个先后数）
SERVICE, MODEL, OURS, LOOK = "服务", "模型", "我们", "要人看"
BUCKETS = (SERVICE, MODEL, OURS, LOOK)
#: 片数、合计金额这类跟着逐片那几处一起错的：不另算一处
FOLLOW = "跟着逐片"

#: 回放里「谁问的」（调用栈上最近三层）里认得出的那一层 = 哪一步
STEPS: tuple[tuple[str, str], ...] = (
    ("_vision_text", "看图抄字"), ("_ask_both", "填表"), ("wording_pass", "改写成本厂写法"),
    ("drawing_brief", "读图纸"), ("pdf_figures", "读 PDF 上的图"), ("mark_regroup", "整理编号记号"),
    ("rule_review", "复查"), ("twice", "第二遍"))
VISION, FILL, WORDING = "看图抄字", "填表", "改写成本厂写法"
#: 交回来该是 JSON 的几步（交回的不是 JSON = 模型没守格式）
JSON_STEPS = (FILL, WORDING, "读图纸")
PROGRAM, READ_SOURCE = "程序", "读原件"

#: 逐片一格（`compare_facts` 的叫法）在填表交回的 items 里叫什么
ITEM_KEYS = {"高": "height_mm", "宽": "width_mm", "数量": "qty", "单价": "unit_price", "产品": "product_config"}
#: 抬头、合计在填表交回的那一份里叫什么
FORM_KEYS = {"需方": "customer", "项目名称": "project_name", "提货方式": "delivery_mode", "交货时间": "delivery_date",
             "片数": "total_qty", "合计金额": "total_amount", "预付定金": "deposit"}
MARK_CELLS = ("编号", "编号后面的记号", "编号下一行")

_WHERE_ROW = re.compile(r"^逐片「(.*)」（高×宽 ([\d.]*)×([\d.]*)）$")
_SOURCE = re.compile(r"【原文开始】(.*?)【原文结束】", re.S)
_NO_NUMBER = "（没写编号）"
_MAYBE_BLURRY = "也可能原件上就看不清"
_MAYBE_ABSENT = "也可能原件本来就没有，那就是标准该改"


def _json(text) -> dict | None:
    from bll.ai.llm_client import extract_json_object

    return extract_json_object(str(text)) if text else None


def step_of(call: dict) -> str:
    """回放里的一次问模型是哪一步（认不出就用调用栈上最近那一层的函数名）。"""
    chain = str(call.get("谁问的") or "")
    for needle, name in STEPS:
        if needle in chain:
            return name
    return str(call.get("最近") or "不知道哪一步")


def _num_re(value) -> re.Pattern | None:
    n = compare_facts._num(value)  # noqa: SLF001 - 同一张网的数字读法
    if n is None:
        return None
    body = re.escape(str(n)) + (r"(?:\.0+)?" if isinstance(n, int) else "0*")
    return re.compile(r"(?<![\d.])" + body + r"(?![\d])")


def _has_number(text: str, value) -> bool:
    pat = _num_re(value)
    return bool(pat and pat.search(text or ""))


def _fold(text) -> str:
    return compare_facts._fold(text)  # noqa: SLF001 - 比字和判分同一份归一


def _same_num(a, b) -> bool:
    x, y = compare_facts._num(a), compare_facts._num(b)  # noqa: SLF001
    return x is not None and y is not None and abs(x - y) <= 1.0


def _wants(said) -> list[str]:
    """`check` 交回的「应为」：标准写成一串时是「A 或 B」。"""
    return [w for w in str(said or "").split(" 或 ") if w.strip()]


class Tape:
    """一盘回放里归因要用的几样：哪几步没跑成、原文、看图抄出来的字、填表交回的那几份、改写交回的「原文 / 写成」。"""

    def __init__(self, tape: dict | None) -> None:
        self.recorded = tape is not None
        calls = [(step_of(c), c) for c in (tape or {}).get("问模型") or []]
        self.calls = calls
        self.failed = [(s, c) for s, c in calls if c.get("错")]
        fills = [c for s, c in calls if s == FILL and not c.get("错")]
        parts = [m.group(1) for c in fills for m in [_SOURCE.search(str(c.get("prompt") or ""))] if m]
        self.source = "\n".join(parts) if parts else "\n".join(str(c.get("prompt") or "") for c in fills)
        self.has_vision = any(s == VISION and not c.get("错") for s, c in calls)
        self.forms = [f for c in fills for f in [_json(c.get("回答"))] if isinstance(f, dict)]
        self.not_json = [s for s, c in calls if s in JSON_STEPS and not c.get("错") and c.get("回答")
                         and _json(c.get("回答")) is None]
        self.rewrites: list[tuple[str, str]] = []
        for s, c in calls:
            got = _json(c.get("回答")) if s == WORDING and not c.get("错") else None
            for x in (got or {}).get("configs") or []:
                if isinstance(x, dict) and x.get("原文") and x.get("写成"):
                    self.rewrites.append((_fold(x["原文"]), str(x["写成"])))

    def failed_said(self) -> str:
        """「改写成本厂写法」没跑成（连不上模型服务）×3；…"""
        counts = Counter((s, str((c.get("错") or {}).get("话") or "没跑成")) for s, c in self.failed)
        return "；".join(f"「{s}」没跑成（{why}）" + (f"×{n}" if n > 1 else "") for (s, why), n in counts.items())

    def item_for(self, no: str, h, w) -> tuple[dict, int] | None:
        """填表交回的逐片里，标准这一行对的是哪一项 → (那一项, 尺寸像不像：4 对、3 对调、2 对上一边)；配不上回 None。
        编号一样的先认，再按尺寸认（和判分配行同一个打分）。"""
        want = {"高": compare_facts._num(h), "宽": compare_facts._num(w)}  # noqa: SLF001
        head = compare_facts._no_parts(no)[0] if no else ""  # noqa: SLF001
        best: tuple[int, int, dict] | None = None
        for form in self.forms:
            for it in form.get("items") or []:
                if not isinstance(it, dict):
                    continue
                got = {"高": compare_facts._num(it.get("height_mm")), "宽": compare_facts._num(it.get("width_mm"))}  # noqa: SLF001
                score = compare_facts._dim_score(want, got)  # noqa: SLF001
                same_no = bool(head) and compare_facts._no_parts(it.get("glass_no"))[0] == head  # noqa: SLF001
                if score < 2 and not same_no:
                    continue
                rank = (int(same_no), score)
                if best is None or rank > best[:2]:
                    best = (rank[0], rank[1], it)
        return (best[2], best[1]) if best else None

    def rewritten(self, product) -> str | None:
        """改写那一步把这个产品名称写成了什么（原文对得上、或者原文是它后面多挂了一截的）。"""
        key = _fold(product)
        if not key:
            return None
        for raw, out in self.rewrites:
            if raw == key or raw.startswith(key):
                return out
        return None

    def row_lines(self, h, w) -> list[str]:
        """原文里同时写着这一行高、宽的那几行（数量要在这一行里找，单独一个「3」满篇都是）。"""
        return [ln for ln in self.source.splitlines() if _has_number(ln, h) and _has_number(ln, w)]


def _absent(what: str, tape: Tape) -> tuple[str, str, str]:
    """标准要的东西原文里没有：有图就是看图没抄出来，没图就是程序读原件没读出来。"""
    if tape.has_vision:
        return MODEL, VISION, f"原文里没有 {what}：看图没抄出来（{_MAYBE_BLURRY}）"
    return OURS, READ_SOURCE, f"原文里没有 {what}：程序读原件没读出来（{_MAYBE_ABSENT}）"


def _row_cell(p: dict, item: tuple[dict, int] | None, tape: Tape, h, w) -> tuple[str, str, str]:
    name, want, got = p["项"], p["应为"], p["实际"]
    if name == "这一行":
        if want != "有这一行":
            if item and item[1] >= 3:
                return MODEL, FILL, "填表交了这一行，标准里没有"
            return OURS, PROGRAM, "填表没交这一行，成品上多出来"
        if item is None:
            dims = f"{h}×{w}"
            if _has_number(tape.source, h) and _has_number(tape.source, w):
                return MODEL, FILL, f"原文里有 {dims}，填表没交这一行"
            return _absent(dims, tape)
        it, score = item
        ih, iw = it.get("height_mm"), it.get("width_mm")
        if score >= 3:
            return OURS, PROGRAM, f"填表交了这一行（{ih}×{iw}），成品上没有"
        lacking = [d for d in (h, w) if d is not None and not (_same_num(d, ih) or _same_num(d, iw))]
        said = "、".join(str(d) for d in lacking)
        if lacking and all(_has_number(tape.source, d) for d in lacking):
            return MODEL, FILL, f"原文里有 {said}，填表交的这一行是 {ih or '空'}×{iw or '空'}"
        return _absent(said or f"{h}×{w}", tape)
    if name == "高宽":
        if item and item[1] == 4:
            return OURS, PROGRAM, "填表交的高宽是对的，成品上对调了"
        if item and item[1] == 3:
            return MODEL, FILL, "填表交的高宽就是反的"
        return LOOK, "", "填表交的这一行配不上，看不出高宽是在哪一步对调的"
    key = ITEM_KEYS.get(name)
    if key in ("height_mm", "width_mm", "qty", "unit_price"):
        val = item[0].get(key) if item else None
        if item and _same_num(want, val):
            return OURS, PROGRAM, f"填表交的是 {val}（对的），成品上是 {got if got is not None else '空'}"
        where = tape.source if name != "数量" else "\n".join(tape.row_lines(h, w))
        if name == "数量" and not where:
            return LOOK, "", "原文里认不出这一行在哪，数量查不了"
        if _has_number(where, want):
            return MODEL, FILL, f"原文里有 {want}，填表交的是 {val if val not in (None, '') else '空'}"
        return _absent(str(want), tape)
    return _text_cell(p, item, tape)


def _marks(text) -> frozenset:
    return compare_facts._no_parts(text)[1]  # noqa: SLF001


def _text_ok(name: str, want: str, val) -> bool:
    """模型交的这一格算不算标准要的那样（编号看第一行，记号看那几个记号，产品名称照判分那一份比）。"""
    if val in (None, ""):
        return False
    if name == "编号后面的记号":
        wanted = frozenset(_fold(x) for x in re.split(r"[；;]", want) if x.strip() and x != "（没有）")
        return _marks(val) == wanted
    if name == "编号":
        return compare_facts._no_parts(val)[0] == compare_facts._no_parts(want)[0]  # noqa: SLF001
    if name == "编号下一行":
        rest = [x.strip() for x in str(val).splitlines()[1:] if x.strip()]
        return _fold(" ".join(rest)) == _fold(want)
    return compare_facts._same(want, val, None)  # noqa: SLF001


def _model_values(p: dict, item: tuple[dict, int] | None, tape: Tape) -> list[tuple[str, str]]:
    """模型给这一格交了什么 → [(哪一步交的, 交的什么)]，后一步在前（产品名称：改写那一步、再填表那一步）；没交的不列。"""
    name = p["项"]
    shown: list[tuple[str, str]] = []
    if item:
        raw = item[0].get("glass_no" if name in MARK_CELLS else ITEM_KEYS.get(name, ""))
        if name == "产品":
            again = tape.rewritten(raw)
            if again:
                shown.append((WORDING, again))
        if raw not in (None, ""):
            shown.append((FILL, str(raw)))
    elif p["哪儿"] in ("抬头", "合计"):
        shown += [(FILL, str(f.get(FORM_KEYS.get(name, "")))) for f in tape.forms
                  if f.get(FORM_KEYS.get(name, "")) not in (None, "")]
    return shown


def _blank(p: dict, item: tuple[dict, int] | None, tape: Tape) -> tuple[str, str, str]:
    """标准要这一格空着（等人在确认窗里填，程序不许替人猜），成品上却印了数。"""
    got = p["实际"]
    shown = _model_values(p, item, tape)
    if not shown:
        return OURS, PROGRAM, f"该空着等人填；填表交的是空，成品上的「{got}」是程序补的"
    step, val = shown[0]
    return LOOK, step, f"该空着等人填；「{step}」交了「{val}」，成品照印——看是规则该让它空着，还是闸门该拦"


def _text_cell(p: dict, item: tuple[dict, int] | None, tape: Tape) -> tuple[str, str, str]:
    """写法那几格：模型交对了成品不对 = 程序；交的就是成品上那样 = 要人看（规则没写到，或模型没照规则写）。"""
    name, want, got = p["项"], str(p["应为"] or ""), p["实际"]
    shown = _model_values(p, item, tape)
    for step, val in shown:
        if any(_text_ok(name, w, val) for w in _wants(want)):
            return OURS, PROGRAM, f"「{step}」交的是「{val}」（对的），成品上是「{got}」"
    if not shown:
        if not tape.forms:
            return LOOK, "", "填表那一步没有交回能读的一份"
        if item is None and str(p["哪儿"]).startswith("逐片"):
            return LOOK, "", "填表交的逐片里配不上这一行"
        return LOOK, PROGRAM, f"填表这一格交的是空，成品上的「{got}」是程序补的"
    step, val = shown[0]
    if (got is not None and _text_ok(name, str(got), val)) or _fold(val) == _fold(got):
        seen = "有" if any(_fold(w) and _fold(w) in _fold(tape.source) for w in _wants(want)) else "没有"
        return LOOK, step, (f"「{step}」交的就是「{val}」；标准要的「{want}」原文里{seen}原样出现"
                            "——规则没写到，或模型没照规则写")
    return LOOK, "", f"「{step}」交的是「{val}」，成品上是「{got}」，标准要「{want}」"


def _total(p: dict, tape: Tape, has_rows: bool) -> tuple[str, str, str]:
    name, want, got = p["项"], p["应为"], p["实际"]
    if has_rows and name in ("片数", "合计金额"):
        return FOLLOW, "", "跟着上面逐片那几处"
    vals = [f.get(FORM_KEYS.get(name, "")) for f in tape.forms]
    if any(_same_num(want, v) for v in vals):
        return OURS, PROGRAM, f"填表交的是 {want}（对的），成品上是 {got if got is not None else '空'}"
    if _has_number(tape.source, want):
        shown = next((v for v in vals if v not in (None, "")), "空")
        return MODEL, FILL, f"原文里有 {want}，填表交的是 {shown}"
    return _absent(str(want), tape)


def classify(p: dict, tape: Tape, plan: dict, *, has_rows: bool, stderr: str = "") -> tuple[str, str, str]:
    """一处「错」→ (归哪一边, 断在哪一步, 一句因)。"""
    if not tape.recorded:
        return LOOK, "", "这一遍没录回放，查不了"
    if tape.failed:
        return SERVICE, "、".join(dict.fromkeys(s for s, _c in tape.failed)), tape.failed_said()
    if p["项"] == "产物":
        if tape.not_json:
            step = tape.not_json[0]
            return MODEL, step, f"「{step}」交回的不是 JSON（模型没守格式）"
        if "模型输出不是 JSON" in (stderr or ""):
            return MODEL, "", "有一步交回的不是 JSON（模型没守格式）"
        return LOOK, "", f"没出产物（{plan.get('没出来') or '看那一组的 run.txt'}）"
    row = _WHERE_ROW.match(str(p["哪儿"]))
    if row:
        no, h, w = row.group(1), row.group(2) or None, row.group(3) or None
        item = tape.item_for("" if no == _NO_NUMBER else no, h, w)
        if p["应为"] == compare_facts.BLANK:
            return _blank(p, item, tape)
        return _row_cell(p, item, tape, h, w)
    if p["应为"] == compare_facts.BLANK:
        return _blank(p, None, tape)
    if p["哪儿"] == "合计":
        return _total(p, tape, has_rows)
    if p["哪儿"] == "抬头":
        return _text_cell(p, None, tape)
    want = str(p["应为"] or "")
    seen = "有" if _fold(want) and _fold(want) in _fold(tape.source) else "没有"
    return LOOK, "", f"原文里{seen}「{want}」，这一类还没有自动归法"


# ---------------------------------------------------------------- 一轮

def passes_of(round_dir: Path) -> list[tuple[str, Path]]:
    """一轮里的几遍：有「第N遍」就是那几遍（照 N 排），没有就是它自己这一遍。"""
    subs = [p for p in round_dir.iterdir() if p.is_dir() and re.fullmatch(r"第\d+遍", p.name)] if round_dir.is_dir() else []
    if subs:
        return [(p.name, p) for p in sorted(subs, key=lambda p: int(re.sub(r"\D", "", p.name)))]
    return [("这一遍", round_dir)]


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    except OSError:
        return ""


def blame_round(round_dir: Path, groups: dict[str, dict] | None = None) -> dict:
    """一轮（或一遍）里每一处「错」归一次 → {条: [归好、并好的每一条], 数: {服务: n, …}, 处: 一共几处, 遍: n}。
    同一遍同一组同一份产物里，同一格、归到同一处、同一句因的并成一条（一处服务没跑成会让四十行产品名称一起错）。"""
    import run_compare_groups as rcg

    passes = passes_of(Path(round_dir))
    found = [(label, pdir, gdir.name) for label, pdir in passes
             for gdir in sorted(p for p in pdir.iterdir() if p.is_dir()) if (gdir / "summary.json").is_file()] \
        if any(pdir.is_dir() for _l, pdir in passes) else []
    if found and groups is None:
        groups = rcg.load_groups()
    rows: list[dict] = []
    for label, pdir, key in found:
        spec = (groups or {}).get(key) or {}
        got = rcg.plan_facts(pdir, key)
        if not got:
            continue
        tape = Tape(_read_json(pdir / key / rcg.TAPE_DIR / "tape.json"))
        stderr = _read_text(pdir / key / "stderr.txt")
        expects = list(spec.get("expect") or [])
        for n, facts, plan in got:
            expect = expects[n] if n < len(expects) else None
            if not expect:
                continue
            wrong = [p for p in compare_facts.check(expect, facts) if p.get("级") == compare_facts.WRONG]
            has_rows = any(str(p["哪儿"]).startswith("逐片") for p in wrong)
            for p in wrong:
                side, step, why = classify(p, tape, plan, has_rows=has_rows, stderr=stderr)
                rows.append({"遍": label, "组": key, "组名": spec.get("name") or key, "产物": n, "哪儿": p["哪儿"],
                             "项": p["项"], "应为": p["应为"], "实际": p["实际"], "归": side, "断在": step, "因": why})
    return _fold_rows(rows, len(passes))


def _fold_rows(rows: list[dict], n_passes: int) -> dict:
    seen_in: dict[tuple, set] = {}
    for r in rows:
        seen_in.setdefault((r["组"], r["产物"], r["哪儿"], r["项"]), set()).add(r["遍"])
    merged: dict[tuple, dict] = {}
    for r in rows:
        k = (r["遍"], r["组"], r["产物"], r["项"], r["归"], r["断在"], r["因"])
        if k not in merged:
            merged[k] = {**{x: r[x] for x in ("遍", "组", "组名", "产物", "项", "归", "断在", "因")},
                         "处": 0, "例": r, "几遍有": 0}
        m = merged[k]
        m["处"] += 1
        m["几遍有"] = max(m["几遍有"], len(seen_in[(r["组"], r["产物"], r["哪儿"], r["项"])]))
    lines = sorted(merged.values(), key=lambda m: (BUCKETS.index(m["归"]) if m["归"] in BUCKETS else len(BUCKETS),
                                                   m["组"], m["遍"], m["产物"], m["项"]))
    counts = {b: sum(1 for m in lines if m["归"] == b) for b in BUCKETS}
    return {"条": lines, "数": counts, "处": len(rows), "跟着逐片": sum(m["处"] for m in lines if m["归"] == FOLLOW),
            "遍": n_passes}


def line_of(m: dict, n_passes: int) -> str:
    """一条归因说成一句：【模型】g1 组1 第1遍 产物0：这一行 1 处，断在「填表」：原文里有 3880……；2 遍里 1 遍有。例：……"""
    ex = m["例"]
    got = "空着" if ex.get("实际") is None else ex["实际"]
    where = f"「{m['断在']}」" if m["断在"] else ""
    steady = f"；{n_passes} 遍里 {m['几遍有']} 遍有" if n_passes > 1 else ""
    return (f"【{m['归']}】{m['组']} {m['组名']} {m['遍']} 产物{m['产物']}：{m['项']} {m['处']} 处，断在{where or '哪一步没认出'}："
            f"{m['因']}{steady}。例：{ex['哪儿']}，应为 {ex['应为']}，转出来是 {got}")


def report_lines(result: dict) -> list[str]:
    counts = result.get("数") or {}
    if not result.get("处"):
        return ["## 归因：这一轮没有「错」"]
    head = (f"## 归因：{result['处']} 处错，归成 {sum(counts.values())} 条（"
            + "、".join(f"{b} {counts.get(b, 0)}" for b in BUCKETS) + "）")
    out = [head]
    if result.get("跟着逐片"):
        out.append(f"另有 {result['跟着逐片']} 处片数 / 合计金额跟着逐片那几处一起错，不另算")
    out += ["- " + line_of(m, int(result.get("遍") or 1)) for m in result["条"] if m["归"] != FOLLOW]
    out.append("服务 = 那一步没跑成；模型 = 原文里有、交错了，或看图没抄出来；我们 = 模型交对了成品不对，"
               "或程序读原件没读出来；要人看 = 写法口径，分不出规则没写到还是模型没照规则写")
    return out


def write(round_dir: Path, result: dict) -> tuple[Path, Path]:
    """归因写进那一轮：`归因.json`（每一条连例子）与 `归因.md`（和日志里那几行一样）。"""
    jf, mf = Path(round_dir) / "归因.json", Path(round_dir) / "归因.md"
    jf.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    mf.write_text("\n".join(report_lines(result)) + "\n", encoding="utf-8")
    return jf, mf


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="比对组真跑里每一处「错」断在哪一步（零模型，只读存档）")
    ap.add_argument("round", help="一轮的目录（含第N遍）或其中一遍")
    ap.add_argument("--no-write", action="store_true", help="只印，不写 归因.json / 归因.md")
    ap.add_argument("--groups-file", default="", help="组清单（黄金集那一轮给 docs/黄金集/清单.json；缺省比对组那份）")
    args = ap.parse_args(argv)
    round_dir = Path(args.round)
    if not round_dir.is_dir():
        print(f"目录不在：{round_dir}")
        return 2
    import run_compare_groups as rcg

    result = blame_round(round_dir, rcg.load_groups(Path(args.groups_file)) if args.groups_file else None)
    print("\n".join(report_lines(result)))
    if not args.no_write:
        print("写在", *write(round_dir, result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
