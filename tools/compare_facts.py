"""比对组的硬数据：一份转出来的单据里**不该随模型运气变**的那几样，怎么读、怎么和这一组的标准比。纯函数，零模型、不连库。

由来（2026-11-24）
------------------
用户：「整理功能里面有很多当下改了的错误，当下没出错，过一阵子又出错的情况。就比如对比组3，当时的识别是正常的，现在又不正常。
能否系统性排除问题。」翻 11-14 起存档的 150 份真跑产物（`build/compare_runs`）：13 组里 6 组的逐片数据不同遍之间会变——
组1 / 订单组1 宽高对调、组3 片数、组4 / 组9 单价落错档或空着、组7 编号少「；飞边」——各有一两成的概率。**不是「后来坏了」，
是从来没稳过**：当时验证只跑了一两遍正好是对的，看的又是「和员工那份差异 N 条」这个总数（组3 对的时候 8 条、错的时候 16 条，
没有哪一处会自己变红），逐片的数对不对没有人逐格核；之后每改一次规则、代码、模型，别的组也没有全量重跑。

这里把「对不对」落成机器判得了的东西：
- **硬数据**（`facts_of_file` / `facts_of_data`）：逐片的编号（连后面的「；异形」「；飞边」这些记号）、产品名称、高、宽、数量、单价，
  附加计费的名目 / 数量 / 单价 / 金额，片数，合计金额，抬头里点了名的几格。加工要求的写法、日期这类会随模型措辞与当天日期变的不在里面。
- **标准**（每组一份 `docs/比对组/标准/<组>.json`，跟着单据走、不进 git；`产物` 里一份产物一项，样子和硬数据一样）：
  哪一格写着值就核哪一格，没写（或写 null、空串）的不核；写「空着」= 这一格就该空着（等人在确认窗里填，程序不许替人猜）。
  逐字比的那几格（产品名称）里写「*」= 那一截写什么都行、只管一层之内（不跨「+」），给写法不重要的那一截用（2026-12-03 组9 镀膜那一片）。
  标准照**员工开的那一份与用户拍过的板**定：`run_compare_groups.py --bless <那一遍的目录>` 只是把一遍真跑的硬数据抄成底稿，
  抄完要逐格对着员工那份核——照机器的输出认标准，等于把今天的毛病认成对的（2026-11-24 组3 的项目名称就是这么差点认错的）。
- **判**（`check` → `verdict`）：`对` / `问人`（该有数的格子空着，程序没乱填、在确认窗里问）/ `错`（印出来的数不对、多一行、少一行）。
  「错」才是要命的：印到单据上、人不一定发现。另有一档 `已知`：不对的只有标准里写明「已知不稳」的那几样（量过、记在案、
  还没由程序兜住的），照样印出来，只是不拦发版——标准只该替「程序保证得了的」作保，保证不了的要写在明处，不能悄悄不核。

用它的地方：`tools/run_compare_groups.py`（真跑：每一遍每一份产物判一次，`--repeat N` 看 N 遍稳不稳）、
`tools/compare_replay.py`（不花钱的回放）、`tools/eval_gate.py`（发版闸门只认硬数据全对的那一轮）。
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

#: 标准里写它 = 这一格就该空着
BLANK = "空着"
#: 标准里逐字比的那几格（产品名称这类）写「*」= 这一截写什么都行、只管一层之内（2026-12-03，`_same`）
WILD = "*"
#: 判出来的结果
OK, ASK, WRONG = "对", "问人", "错"
#: 印出来的不对，但这一格是**记在案的不稳**（标准里那份产物写着 `KNOWN_KEY`）：量过它几遍里会错一遍、还没由程序兜住
#: （等拍板，或者等一道程序规则）。照样一条条印出来、回放里照样锁着样子，只是不拦发版——拦的是没记在案的「错」
KNOWN = "已知"
#: 标准里一份产物的这一项：哪几样（`check` 交回的「项」：高宽、需方、产品、单价…）是记在案的不稳
KNOWN_KEY = "已知不稳"
#: 没有标准可比
NO_EXPECT = "没有标准"

#: 逐片一行里核的几格（标准里的键）与各自的容差（数才有；None = 逐字比）
ROW_CELLS: tuple[tuple[str, float | None], ...] = (("产品", None), ("高", 1.0), ("宽", 1.0), ("数量", 0.0),
                                                   ("单价", 0.005))
EXTRA_CELLS: tuple[tuple[str, float | None], ...] = (("数量", 0.005), ("单价", 0.005), ("金额", 0.05))
TOTAL_CELLS: tuple[tuple[str, float | None], ...] = (("片数", 0.0), ("合计金额", 0.05), ("预付定金", 0.05))
#: 抬头里能点名核的几格：标准里的叫法 → `contract_diff.ContractDoc.head` / 填表那一份里的键
HEAD_KEYS: dict[str, str] = {"需方": "customer", "项目名称": "project_name", "提货方式": "pickup_method",
                             "交货时间": "delivery_date"}

_MARK_SPLIT = re.compile(r"[；;]")


def _fold(text) -> str:
    """比字用：全角半角归一、去掉所有空白、不分大小写（「Low-E」「Low-e」是同一个词，同一份原件两遍会各写一种）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def _num(value):
    """一个数：整数就是整数，别的留四位；不是数回 None。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if f != f:
        return None
    return int(round(f)) if abs(f - round(f)) < 1e-9 else round(f, 4)


def _no_parts(no) -> tuple[str, frozenset]:
    """编号那一格第一行 → (编号本身, 后面那几个记号)：「B-1；异形；飞边」→ (B-1, {异形, 飞边})。"""
    first = str(no or "").splitlines()[0] if str(no or "").strip() else ""
    bits = [_fold(x) for x in _MARK_SPLIT.split(first)]
    return (bits[0] if bits else ""), frozenset(b for b in bits[1:] if b)


def _row(no, product, height, width, qty, price) -> dict:
    lines = [x.strip() for x in str(no or "").splitlines() if x.strip()]
    return {"编号": lines[0] if lines else "", "编号下一行": " ".join(lines[1:]), "产品": str(product or "").strip(),
            "高": _num(height), "宽": _num(width), "数量": _num(qty), "单价": _num(price)}


def _finish(rows: list[dict], extras: list[dict], totals: dict, head: dict) -> dict:
    qty = [r["数量"] for r in rows]
    out = {"逐片": rows, "附加计费": extras,
           "片数": _num(sum(qty)) if qty and all(q is not None for q in qty) else None}
    for key, _tol in TOTAL_CELLS:
        if key != "片数":
            out[key] = _num(totals.get(key))
    out["抬头"] = {zh: str(head.get(key) or "").strip() for zh, key in HEAD_KEYS.items()}
    return out


def facts_of_file(path: str | Path) -> dict | None:
    """一份转出来的 Excel 单据（合同 / 订单 / 对账单）印着的硬数据；读不出回 None。读法就是对照员工那份时用的那一个
    （`bll.rules.contract_diff.read_contract`），印在纸上的是什么就是什么。"""
    from bll.rules.contract_diff import read_contract

    doc = read_contract(str(path))
    if not doc.ok:
        return None
    rows = [_row(p.glass_no, p.product, p.height, p.width, p.qty, p.unit_price) for p in doc.pieces]
    extras = [{"名目": str(e.get("name") or "").strip(), "数量": _num(e.get("qty")), "单价": _num(e.get("unit_price")),
               "金额": _num(e.get("amount"))} for e in (doc.extras or [])]
    return _finish(rows, _with_all_fees(path, extras), doc.totals or {}, doc.head or {})


def _with_all_fees(path, extras: list[dict]) -> list[dict]:
    """附加计费补全：`read_contract` 只认「××共计N个 | 300元/个」那一种（ERP 录入要它窄），而程序印出来的还有
    「木箱 | 900元/个」（没写几个、金额空着，等人在确认窗里填）与整笔的「运费 | 1000」。这两种不读进来，
    「该问人的那一行模型替人填了个数」就看不出来（2026-11-24 基准那一轮：组2 同一份原件，一遍木箱金额空着、一遍印了 900）。
    读法是核对那一份（`find_piece_table(all_fees=True)`）；只认 Excel，读不出照原样交回。"""
    if str(path).lower().endswith(".pdf"):
        return extras
    try:
        import xlrd

        from bll.parsers.extra_rows import fee_key
        from bll.parsers.piece_table import find_piece_table

        book = xlrd.open_workbook(str(path))
    except Exception:  # noqa: BLE001 - 补不全就照原来那几行
        return extras
    seen = {fee_key(e.get("名目")) for e in extras}
    out = list(extras)
    for i in range(book.nsheets):
        try:
            table = find_piece_table(book.sheet_by_index(i), all_fees=True)
        except Exception:  # noqa: BLE001 - 一张表读不出就看下一张
            continue
        if table is None:
            continue
        for e in list(table.more_extras) + list(table.unpriced_extras):
            key = fee_key(e.name)
            if not str(e.name or "").strip() or key in seen:
                continue
            seen.add(key)
            out.append({"名目": str(e.name).strip(), "数量": _num(e.qty), "单价": _num(e.unit_price),
                        "金额": _num(e.amount)})
    return out


def facts_of_data(data: dict | None, values: dict | None = None) -> dict | None:
    """读不了成品文件的那几种版式（大合同是 Word）：拿真印出去的那一份数（`DocPlan.final_data`）。合计、定金在渲染那一步才算，这里没有。"""
    if not isinstance(data, dict):
        return None
    rows = [_row(it.get("glass_no"), it.get("product_config"), it.get("height_mm"), it.get("width_mm"), it.get("qty"),
                 it.get("unit_price")) for it in (data.get("items") or []) if isinstance(it, dict)]
    extras = [{"名目": str(e.get("name") or "").strip(), "数量": _num(e.get("qty")), "单价": _num(e.get("unit_price")),
               "金额": _num(e.get("amount"))} for e in (data.get("contract_extras") or []) if isinstance(e, dict)]
    head = {**(values or {}), **{k: v for k, v in data.items() if isinstance(v, str)}}
    return _finish(rows, extras, {}, head)


def signature(facts: dict | None) -> str:
    """硬数据的指纹（两遍转出来的是不是一个样）。逐片不看先后。"""
    if not facts:
        return ""
    plain = lambda d: {k: (_fold(v) if isinstance(v, str) else v) for k, v in d.items()}  # noqa: E731
    rows = sorted(json.dumps(plain(r), ensure_ascii=False, sort_keys=True) for r in facts.get("逐片") or [])
    extras = sorted(json.dumps(plain(e), ensure_ascii=False, sort_keys=True) for e in facts.get("附加计费") or [])
    rest = {k: facts.get(k) for k, _t in TOTAL_CELLS}
    blob = json.dumps([rows, extras, rest, plain(facts.get("抬头") or {})], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- 比

def _same(want, got, tol: float | None) -> bool:
    if tol is None:
        if WILD in str(want or ""):
            # 「*」= 这一截写什么都行，只管一层之内（不跨「+」）：写法不重要的那一截（2026-12-03 用户：「组9的写法不重要，
            # 因为组9是锦绣前程的写法」——镀膜那一片员工、图纸、模型各写一种，核的是几层、每层钢化程度）
            pattern = "".join("[^+]*" if part == WILD else re.escape(part)
                              for part in re.split(r"(\*)", _fold(want)))
            return re.fullmatch(pattern, _fold(got)) is not None
        return _fold(want) == _fold(got)
    a, b = _num(want), _num(got)
    return a is not None and b is not None and abs(a - b) <= tol + 1e-9


def _cell(problems: list, where: str, name: str, want, got, tol: float | None) -> None:
    """核一格：标准没写不核；写「空着」要它空着；写了值要对得上（空着算「问人」，不一样算「错」）。
    标准写成一串 = 这几种都算对（还没拍板的格子：员工写一种、程序照原件写另一种——两种之外的第三种才是变了样；
    串里有「空着」时空着也算对）。"""
    if want is None or (isinstance(want, str) and not want.strip() and tol is not None):
        return
    empty = got is None or (isinstance(got, str) and not got.strip())
    if isinstance(want, (list, tuple)):
        wants = [w for w in want if w is not None and str(w).strip()]
        if not wants:
            return
        if any((w == BLANK and empty) or (w != BLANK and not empty and _same(w, got, tol)) for w in wants):
            return
        said = " 或 ".join(str(w) for w in wants)
        problems.append({"级": ASK if empty else WRONG, "哪儿": where, "项": name, "应为": said,
                         "实际": None if empty else got})
        return
    if want == BLANK:
        if not empty:
            problems.append({"级": WRONG, "哪儿": where, "项": name, "应为": BLANK, "实际": got})
        return
    if tol is None and not str(want).strip():
        return
    if empty:
        problems.append({"级": ASK, "哪儿": where, "项": name, "应为": want, "实际": None})
    elif not _same(want, got, tol):
        problems.append({"级": WRONG, "哪儿": where, "项": name, "应为": want, "实际": got})


def _dims(row: dict) -> tuple:
    return (_num(row.get("高")), _num(row.get("宽")))


def _dim_score(want: dict, got: dict) -> int:
    """两行的尺寸像不像：4 = 高宽都对，3 = 正好对调，2 = 对上一边，1 = 都对不上，0 = 这一行没尺寸。"""
    (wh, ww), (gh, gw) = _dims(want), _dims(got)
    tol = 1.0
    eq = lambda a, b: a is not None and b is not None and abs(a - b) <= tol  # noqa: E731
    if eq(wh, gh) and eq(ww, gw):
        return 4
    if eq(wh, gw) and eq(ww, gh):
        return 3
    if eq(wh, gh) or eq(ww, gw) or eq(wh, gw) or eq(ww, gh):
        return 2
    return 0 if (gh is None and gw is None) else 1


def _pair_rows(want_rows: list[dict], got_rows: list[dict]) -> tuple[list[tuple[dict, dict, int]], list[dict], list[dict]]:
    """标准的每一行找转出来的哪一行：先按编号（同编号里挑尺寸最像的），编号对不上的再按尺寸一模一样的认。
    回 (配上的 [(标准行, 转出来的行, 尺寸像不像)], 标准里没配上的, 转出来多出来的)。"""
    left = list(got_rows)
    pairs: list[tuple[dict, dict, int]] = []
    waiting: list[dict] = []
    # 第一趟只认「编号一样、尺寸也一样」的，免得同编号两种尺寸（FX-40 439 与 926）互相抢
    for strict in (True, False):
        still: list[dict] = []
        for want in (want_rows if strict else waiting):
            head = _no_parts(want.get("编号"))[0]
            if not head:                              # 标准里这一行没写编号：留给下面按尺寸认
                still.append(want)
                continue
            cands = [g for g in left if _no_parts(g.get("编号"))[0] == head]
            best = max(cands, key=lambda g: (_dim_score(want, g), _num(g.get("数量")) == _num(want.get("数量"))),
                       default=None)
            if best is None or (strict and _dim_score(want, best) < 4):
                still.append(want)
                continue
            pairs.append((want, best, _dim_score(want, best)))
            left.remove(best)
        waiting = still
    missing: list[dict] = []
    for want in waiting:
        # 编号对不上（转出来的没写编号、写成了别的）：尺寸一模一样（或正好对调）的那一行算它
        cands = [g for g in left if _dim_score(want, g) >= 3]
        best = max(cands, key=lambda g: (_dim_score(want, g), _num(g.get("数量")) == _num(want.get("数量")),
                                         _num(g.get("单价")) == _num(want.get("单价"))), default=None)
        if best is None:
            missing.append(want)
            continue
        pairs.append((want, best, _dim_score(want, best)))
        left.remove(best)
    return pairs, missing, left


def _row_said(row: dict) -> str:
    no = row.get("编号") or "（没写编号）"
    h, w = _dims(row)
    size = f"{'' if h is None else h}×{'' if w is None else w}"
    return f"逐片「{no}」（高×宽 {size}）"


def check(expect: dict | None, facts: dict | None) -> list[dict]:
    """转出来的硬数据对着标准核一遍，回不对的每一处（空 = 全对）。标准没有、产物读不出各回一条说明。"""
    if not expect:
        return [{"级": NO_EXPECT, "哪儿": "这一份", "项": "标准", "应为": None, "实际": None}]
    if not facts:
        return [{"级": WRONG, "哪儿": "这一份", "项": "产物", "应为": "读得出逐片的单据", "实际": "没转出来或读不出"}]
    problems: list[dict] = []
    want_rows = [r for r in (expect.get("逐片") or []) if isinstance(r, dict)]
    if "逐片" in expect:
        pairs, missing, extra = _pair_rows(want_rows, list(facts.get("逐片") or []))
        for want, got, score in pairs:
            where = _row_said(want)
            w_head, w_marks = _no_parts(want.get("编号"))
            g_head, g_marks = _no_parts(got.get("编号"))
            if not w_head:
                pass                                  # 标准没写编号 = 这一格不核
            elif w_head != g_head:
                problems.append({"级": ASK if not g_head else WRONG, "哪儿": where, "项": "编号",
                                 "应为": want.get("编号"), "实际": got.get("编号") or None})
            elif w_marks != g_marks:
                problems.append({"级": WRONG, "哪儿": where, "项": "编号后面的记号",
                                 "应为": "；".join(sorted(w_marks)) or "（没有）",
                                 "实际": "；".join(sorted(g_marks)) or "（没有）"})
            if want.get("编号下一行") and _fold(want.get("编号下一行")) != _fold(got.get("编号下一行")):
                problems.append({"级": WRONG if got.get("编号下一行") else ASK, "哪儿": where, "项": "编号下一行",
                                 "应为": want.get("编号下一行"), "实际": got.get("编号下一行") or None})
            if score == 3:
                problems.append({"级": WRONG, "哪儿": where, "项": "高宽", "应为": "高 {} × 宽 {}".format(*_dims(want)),
                                 "实际": "对调了：高 {} × 宽 {}".format(*_dims(got))})
            for name, tol in ROW_CELLS:
                if score == 3 and name in ("高", "宽"):
                    continue
                _cell(problems, where, name, want.get(name), got.get(name), tol)
        for want in missing:
            problems.append({"级": WRONG, "哪儿": _row_said(want), "项": "这一行", "应为": "有这一行", "实际": "没有"})
        for got in extra:
            problems.append({"级": WRONG, "哪儿": _row_said(got), "项": "这一行", "应为": "没有这一行",
                             "实际": "多出来 {} 片".format(got.get("数量") if got.get("数量") is not None else "？")})
    if "附加计费" in expect:
        from bll.check.box_money import MONEY_DEFAULTS
        from bll.parsers.extra_rows import fee_key

        key = lambda e: fee_key(e.get("名目"), MONEY_DEFAULTS.get("synonyms"))  # noqa: E731
        got_by: dict[str, list[dict]] = {}
        for e in facts.get("附加计费") or []:
            got_by.setdefault(key(e), []).append(e)
        for want in expect.get("附加计费") or []:
            where = f"附加计费「{want.get('名目')}」"
            hit = got_by.get(key(want)) or []
            if not hit:
                problems.append({"级": WRONG, "哪儿": where, "项": "这一行", "应为": "有这一行", "实际": "没有"})
                continue
            got = hit.pop(0)
            for name, tol in EXTRA_CELLS:
                _cell(problems, where, name, want.get(name), got.get(name), tol)
        for rest in got_by.values():
            for got in rest:
                problems.append({"级": WRONG, "哪儿": f"附加计费「{got.get('名目')}」", "项": "这一行",
                                 "应为": "没有这一行", "实际": "多出来"})
    for name, tol in TOTAL_CELLS:
        _cell(problems, "合计", name, expect.get(name), facts.get(name), tol)
    for zh, want in (expect.get("抬头") or {}).items():
        _cell(problems, "抬头", zh, want, (facts.get("抬头") or {}).get(zh), None)
    known = {str(x) for x in (expect.get(KNOWN_KEY) or [])}
    for p in problems:
        if p["级"] == WRONG and p["项"] in known:
            p["级"] = KNOWN
    return problems


def verdict(problems: list[dict]) -> str:
    """`对` / `问人`（该有数的格子空着）/ `已知`（不对的只有记在案的那几样）/ `错`（印出来的不对）/ `没有标准`。"""
    levels = {p.get("级") for p in problems}
    if not levels:
        return OK
    if NO_EXPECT in levels:
        return NO_EXPECT
    if WRONG in levels:
        return WRONG
    return ASK if ASK in levels else KNOWN


def lines(problems: list[dict]) -> list[str]:
    """每一处不对说成一句人话。"""
    out = []
    for p in problems:
        if p.get("级") == NO_EXPECT:
            out.append("这一份还没有认定过的标准，没法判对错。")
        elif p.get("级") == ASK:
            out.append(f"{p['哪儿']}的{p['项']}空着（应为 {p['应为']}）")
        else:
            got = "空着" if p.get("实际") is None else p["实际"]
            tail = "（记在案的不稳，还没治）" if p.get("级") == KNOWN else ""
            out.append(f"{p['哪儿']}的{p['项']}不对：应为 {p['应为']}，转出来是 {got}{tail}")
    return out


def bless(facts: dict | None) -> dict:
    """把人核过的那一遍的硬数据收成标准（一格不少；哪一格不该核，人再把它改成 null）。抬头里空着的不进标准。"""
    if not facts:
        return {}
    out = {"逐片": [dict(r) for r in facts.get("逐片") or []], "附加计费": [dict(e) for e in facts.get("附加计费") or []]}
    for key, _tol in TOTAL_CELLS:
        if facts.get(key) is not None:
            out[key] = facts[key]
    head = {k: v for k, v in (facts.get("抬头") or {}).items() if str(v or "").strip() and k != "交货时间"}
    if head:
        out["抬头"] = head
    return out
