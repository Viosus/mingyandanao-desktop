"""明言AI 维护价目表的那几个工具（2026-12-06「价目表维护」模式，`bll/ai/work_modes.PRICE_MAINTAIN`）。

用户 2026-12-06 要明言AI 能在报价页「价目表」那一段帮人找条目、改价钱、整理四块表（流动价格、加工费、约定价、本厂参数）。
原先 AI 只能看（`price_books` / `brand_prices` / `cost_cells`）、照调价通知改价（`cost_price_update`）、删（`price_rows_delete`）；
流动价格表加一类 / 加品牌 / 单列 / 并回 / 设缺省、加工费加一格、约定价加改、本厂参数都只能人在页面上点。这里补上六个：

| 工具 | 干什么 | 谁能用 |
|---|---|---|
| `price_search` | 一个词搜四块里的三块（流动价格、加工费、约定价），每条读成一句、说在不在用 | 流动价格与加工费要「维护价格」，约定价要看价权限 |
| `brand_table_edit` | 流动价格表改价以外的改动，按「类别名 + 品牌名」指，一次几处 | 「维护价格」 |
| `cost_cell_add` | 加工费加一格 | 「维护价格」 |
| `agreed_price_save` | 约定价加 / 改单价与另加的费用，可先新建一张价目表 | 加：能看价的；改：「维护价格」 |
| `cost_params` | 看本厂参数 | 「维护价格」 |
| `cost_params_update` | 改本厂参数，只交要改的几项 | 「维护价格」 |

几条别退回去的：

- **判据都在 bll 那几个模块里**（`brand_ops` / `brand_table` / `price_updates` / `agreed` / `books` / `company_params` / `find`），
  这里只对名字、排计划、转调——界面、网页版、AI 同一道闸、同一份校验。
- **四个写工具恒弹确认卡**（新增也弹：价钱是全厂报价的底）。卡上那一句（`brief_*`）与执行（handler）共用同一个计划函数
  （`brand_ops.plan` / `_cell_plan` / `_agreed_plan` / `_params_plan`）；确认了也一定做不成的在弹卡之前拦下（`precheck_*`）。
- **成本价 fail closed**：流动价格、加工费、本厂参数只给 `books.can_edit_prices` 的人；判不出按没有。句子里的数过同一道闸，
  过不了只说改几处。
- **数只照模型交的**：这里不算、不补、不换算（模型那一侧的规矩在提示词里：数只照用户说的或通知上写的填）。
- 改本厂参数**不带利润系数老表**：`company_params.save` 见到参数里没有它才把库里存着的原样带过去；带上就是拿这台电脑的
  老表盖掉公司库的（还没升级的电脑照它算）。

会上屏的话只说结果与原因（铁律 12）；只读工具的结果是给模型看的。顶层不 import `tools.py`（它在顶层 import 这里）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from bll.ai.biz_tools import _admin_ok, _charge_code, _dump, _flag, _n, _price_allowed, _price_ok, _today

#: 会改价目表的那几个工具（对话页 / 网页版见到其中一个做成了，就让报价页那几张表重读）
PRICE_WRITE_TOOLS = ("cost_price_update", "price_rows_delete", "brand_table_edit", "cost_cell_add",
                     "agreed_price_save", "cost_params_update")

_FEATURE = "pricing.prices"


def _role(tail: str = "") -> str:
    """岗位硬闸：这个岗位用不了报价页「价目表」那一段就回那一句。"""
    from bll.ai.role_gate import deny

    return deny(_FEATURE, tail)


def _args(args) -> dict:
    return args if isinstance(args, dict) else {}


def _list(raw) -> list:
    return list(raw) if isinstance(raw, (list, tuple)) else []


def _str(value) -> str:
    if value is None or isinstance(value, (bool, list, dict)):
        return ""
    return str(value).strip()


# ================================================================ 搜价目表

#: 搜哪几处：键 → 叫什么
WHERES = {"brands": "流动价格", "fees": "加工费", "books": "约定价"}
_SEARCH_DEFAULT, _SEARCH_MAX = 30, 100


def _where_of(text):
    """搜哪一处：认键或中文名；空 = 都搜；认不出回 None。"""
    text = _str(text)
    if not text:
        return ""
    if text in WHERES:
        return text
    for key, name in WHERES.items():
        if text in (name, name + "表"):
            return key
    return None


def _brand_state(line, today) -> str:
    if line.amount is None:
        return "还没填价"
    if line.valid_from and line.valid_from > today.isoformat():
        return f"{line.valid_from} 起生效"
    return "在用"


def _brand_hits(conn, keyword: str) -> list:
    """流动价格表里搜到的行（判据 `brand_table.flat_rows(query=)`：类别名、品牌名、「其他」的成员名）。"""
    from bll.pricing import brand_table as bt

    today = _today()
    blocks = bt.table(conn, today)
    by_cat = {b.cat: b for b in blocks}
    flat = bt.flat_rows(blocks, query=keyword)
    out = []
    for i, r in enumerate(flat):
        blk = by_cat.get(r.get("cat"))
        if blk is None:
            continue
        if r.get("kind") == "cat":
            out.append({"在哪": WHERES["brands"], "类别": blk.name,
                        "读作": f"「{blk.name}」这一类（{blk.kind_zh}），还没有品牌", "在用": "空的"})
            continue
        line = next((bl for bl in blk.brands if bl.rule_id == r.get("rule_id")), None)
        if line is None:
            continue
        price = f"{_n(line.amount)} {blk.unit}" if line.amount is not None else "还没填价"
        if r.get("kind") == "member":
            out.append({"在哪": WHERES["brands"], "类别": blk.name, "品牌": r.get("brand"),
                        "读作": f"「{blk.name}」的「{line.brand}」里包含「{r.get('brand')}」，价同「{line.brand}」：{price}",
                        "在用": _brand_state(line, today)})
            continue
        nxt = flat[i + 1] if i + 1 < len(flat) else {}
        if nxt.get("kind") == "member" and nxt.get("hit") and nxt.get("rule_id") == r.get("rule_id"):
            continue                         # 这一行自己没对上，是它包含的品牌被搜到了：下面那几条成员行说
        said = f"「{blk.name}」{line.brand}：{price}"
        if line.is_default:
            said += "，这一类的缺省品牌"
        if line.members:
            said += f"，包含：{'、'.join(line.members)}"
        if line.later:
            said += "；" + "、".join(f"{d} 起 {_n(v)}" for d, v in line.later)
        out.append({"在哪": WHERES["brands"], "编号": line.rule_id, "类别": blk.name, "品牌": line.brand,
                    "读作": said, "在用": _brand_state(line, today)})
    return out


def _fee_hits(conn, keyword: str) -> list:
    """加工费里搜到的格子（判据 `books.COST_FIND_COLS`：哪一格、厂家）。"""
    from bll.pricing import books, find
    from bll.pricing import price_updates as pu

    book = pu.cost_book_id(conn)
    if book is None:
        return []
    rows = find.keep(books.cost_rows(conn, book, today=_today()), keyword,
                     lambda r: [r["cells"][i] for i in books.COST_FIND_COLS])
    out = []
    for r in rows:
        c = r["cells"]
        said = f"{c[1]}：{c[2]} {c[3]}".strip()
        if c[4] != books.NAMES["supplier_none"]:
            said += f"（{c[4]}）"
        if c[5] != "一直有效":
            said += f"，{c[5]} 起"
        out.append({"在哪": WHERES["fees"], "编号": r["id"], "读作": said,
                    "在用": "在用" if c[6] == "是" else "现在不作数"})
    return out


def _book_label(book: dict) -> str:
    from bll.pricing import agreed

    return f"{book.get('name') or ''}（{agreed.book_who(book)}）"


def _agreed_hits(conn, keyword: str) -> list:
    """约定价里搜到的（判据 `agreed.page(query=)` / `agreed.hit_row`：价目表名、给谁用、每一条读成的那一句）。
    一张价目表是靠名字对上、里面没有哪一条对得上的，只交这张表自己一条，不把整张倒出来。"""
    from bll.pricing import agreed, find

    snap = agreed.snapshot(conn)
    names = {int(b["id"]): str(b.get("name") or "") for b in snap.books}
    by_id = {int(b["id"]): b for b in snap.books}
    want = find.terms(keyword)
    out = []
    for shown in agreed.page(snap, None, keyword)["books"]:
        bid = int(shown["id"])
        book = by_id[bid]
        label, state = _book_label(book), agreed.state_text(book, names)
        got = agreed.page(snap, bid, keyword)
        items = [r for r in got["items"] if agreed.hit_row(book, [r["text"]], want)]
        rules = [r for r in got["rules"] if agreed.hit_row(book, [r["name"], r["text"]], want)]
        if not items and not rules:
            out.append({"在哪": "约定价 · 价目表", "编号": bid, "价目表": label,
                        "读作": f"价目表「{book.get('name') or ''}」，给{agreed.book_who(book)}用，"
                                f"单价 {len(snap.items.get(bid, []))} 条、另加的费用 {len(snap.rules.get(bid, []))} 条",
                        "在用": state})
            continue
        for r in items:
            out.append({"在哪": "约定价 · 单价", "编号": r["id"], "价目表": label, "读作": r["text"], "在用": state})
        for r in rules:
            out.append({"在哪": "约定价 · 另加的费用", "编号": r["id"], "价目表": label,
                        "读作": f"「{r['name'] or '未提供'}」{r['text']}", "在用": state})
    return out


def price_search(conn, args: dict) -> str:
    """搜价目表（只读）。args：keyword（要找的词，空格隔开表示都要有）、where（brands 流动价格 / fees 加工费 /
    books 约定价，不写都搜）、limit（最多列几条，缺省 30，最多 100）。

    每条：在哪、编号（改价、改、删的时候用）、读作（一句话，带数与单位）、在用。流动价格与加工费是内部成本价，
    只给有「维护价格」的人搜；约定价过看价闸门。搜不了的那几处在「没搜的」里说原因。"""
    from bll.pricing import books

    args = _args(args)
    held = _role("。")
    if held:
        return held
    keyword = _str(args.get("keyword"))
    if not keyword:
        return "没给要找的词。"
    where = _where_of(args.get("where"))
    if where is None:
        return f"认不出要搜哪一处「{_str(args.get('where'))}」（有：{'、'.join(WHERES.values())}；不写就都搜）。"
    try:
        limit = int(args.get("limit") or _SEARCH_DEFAULT)
    except (TypeError, ValueError):
        limit = _SEARCH_DEFAULT
    limit = max(1, min(limit, _SEARCH_MAX))
    want = [where] if where else list(WHERES)
    editor = _admin_ok()
    see = _price_allowed()
    skipped = []
    if not editor and ("brands" in want or "fees" in want):
        skipped.append("流动价格与加工费是内部成本价，这个账号没有「维护价格」权限，没有搜")
    if see and "books" in want:
        skipped.append("约定价没有搜：" + see.rstrip("。"))
    can = [w for w in want if (editor if w in ("brands", "fees") else not see)]
    if not can:
        return books.NO_PRICE_EDIT if where in ("brands", "fees") else "；".join(skipped) + "。"
    hits = []
    if "brands" in can:
        hits += _brand_hits(conn, keyword)
    if "fees" in can:
        hits += _fee_hits(conn, keyword)
    if "books" in can:
        hits += _agreed_hits(conn, keyword)
    if not hits:
        said = f"{'、'.join(WHERES[w] for w in can)}里没有含「{keyword}」的条目。"
        return said + ("（" + "；".join(skipped) + "）" if skipped else "")
    out: dict = {"找到": len(hits), "条目": hits[:limit]}
    if len(hits) > limit:
        out["没列出的"] = f"还有 {len(hits) - limit} 条没列出来"
    if skipped:
        out["没搜的"] = "；".join(skipped)
    return _dump(out)


# ================================================================ 改流动价格表（改价以外的）

def _ops(args: dict):
    ops = args.get("ops")
    return ops if isinstance(ops, list) and ops else None


def _brand_gate(args: dict) -> str:
    """改流动价格表之前那几道闸（handler 与弹卡之前同一份）：空串 = 过了。"""
    from bll.pricing import brand_table as bt

    held = _role("，没有改。")
    if held:
        return held
    if not _admin_ok():
        return bt.NOT_ALLOWED
    if _ops(args) is None:
        return "没给要改哪几处，没有改。"
    return ""


def brand_table_edit(conn, args: dict) -> str:
    """改流动价格表（写，有「维护价格」的人）：改价以外的改动。args：ops（一串，照先后做），每一处：
    op（add_category 加一类 / edit_category 改一类 / delete_category 删一类 / add_brand 加一个品牌 /
    set_members 改「其他」包含谁 / split_out 单列出来 / merge_back 并回其他 / set_default 设缺省品牌 /
    rename_brand 品牌改名 / delete_brand 删一个品牌 / move 上移下移）、category（类别名）、brand（品牌名）、
    new_name、amount、members、kind / glass / thickness_min / thickness_max、brands、delta。
    类别与品牌按表上的名字指（`bll/pricing/brand_ops.py`），对不上、重名不猜；各处各自提交、各报各的结果。"""
    from bll.pricing import brand_ops

    args = _args(args)
    why = _brand_gate(args)
    if why:
        return why
    results = brand_ops.run(conn, _ops(args), today=_today())
    lines = [said for _ok, said in results]
    if len(results) == 1:
        return lines[0]
    done = len([1 for ok, _said in results if ok])
    head = f"流动价格表改了 {done} 处" + (f"，{len(results) - done} 处没有做" if done < len(results) else "") + "。"
    return "\n".join([head] + lines)


def precheck_brand_table_edit(conn, args: dict) -> str:
    """弹卡之前：过不了闸、或每一处都做不了，就不弹卡，把原因交回去。"""
    from bll.pricing import brand_ops

    args = _args(args)
    why = _brand_gate(args)
    if why:
        return why
    steps = brand_ops.plan(conn, _ops(args), today=_today())
    if any(not s.why for s in steps):
        return ""
    return "；".join(f"{s.said}：{s.why}" for s in steps) + "。没有改。"


def brief_brand_table_edit(conn, args: dict, ctx=None):
    """「改流动价格表」那一句（`ToolSpec.brief`）：照 `brand_ops.plan`（执行时同一份对法）说。
    一处：那一句 + 逐项要点；几处：改几处 + 逐处一行（做不了的照摆原因）。过不了闸只说改几处。"""
    from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, Row
    from bll.pricing import brand_ops

    args = _args(args)
    ops = _ops(args)
    title = "改流动价格表"
    if ops is None:
        return Brief(said="改流动价格表（没给要改哪几处）。", title=title, unit="处")
    if _role() or not _admin_ok():
        return Brief(said=f"改流动价格表 {len(ops)} 处。", title=title, unit="处")
    steps = brand_ops.plan(conn, ops, today=_today())
    if len(steps) == 1:
        s = steps[0]
        rows = tuple(Row(str(name), str(value)) for name, value in s.facts)
        if s.why:
            return Brief(said=f"{s.title or title}做不了：{s.why}。", rows=rows, title=s.title or title, unit="处")
        return Brief(said=s.said + "。", rows=rows, title=s.title or title, unit="处")
    doable = [s for s in steps if not s.why]
    lines = tuple(s.said if not s.why else f"{s.said}（做不了：{s.why}）" for s in steps)
    undone = len(steps) - len(doable)
    if not doable:
        return Brief(said=f"流动价格表这 {len(steps)} 处都做不了。", lines=lines, title=title, unit="处")
    said = f"改流动价格表 {len(doable)} 处"
    spelled = len(steps) <= SHOWN_IN_SAID and not undone and sum(len(s.said) for s in doable) <= 140
    if spelled:
        said += "：" + "；".join(s.said for s in doable)
    said += f"；另有 {undone} 处做不了。" if undone else "。"
    return Brief(said=said, lines=() if spelled else lines, title=title, unit="处")


# ================================================================ 加工费加一格

@dataclass
class _CellPlan:
    charge: str = ""
    zh: str = ""
    values: dict = field(default_factory=dict)     # 交给 `price_updates.add_cell` 的那几格
    amount: object = None
    unit: str = ""
    label: str = ""
    facts: list = field(default_factory=list)
    why: str = ""


def _cell_plan(conn, args: dict) -> _CellPlan:
    """加工费加一格：认哪一类、哪几格、多少钱，核一遍（`price_updates.cell_problem`），看有没有一样的一格。不写库。"""
    from bll.pricing import books, cost_schema, find
    from bll.pricing import price_updates as pu
    from bll.quote_core.prices import date_of, identity

    plan = _CellPlan()
    book = pu.cost_book_id(conn)
    cells = ([c for c in pu.book_cells(conn, book) if cost_schema.shown_in_fees(str(c.get("charge") or ""))]
             if book is not None else [])
    like = None
    raw_like = args.get("like_rule_id")
    if raw_like not in (None, "") and not isinstance(raw_like, bool):
        try:
            like_id = int(raw_like)
        except (TypeError, ValueError):
            plan.why = "照哪一格填的那个编号不是整数"
            return plan
        like = next((c for c in cells if c.get("rule_id") == like_id), None)
        if like is None:
            plan.why = f"加工费里没有编号 {like_id} 那一格"
            return plan
    text = _str(args.get("charge"))
    if text:
        plan.charge, why = _charge_code(text)
        if why:
            plan.why = why
            return plan
    elif like is not None:
        plan.charge = str(like.get("charge") or "")
    else:
        plan.why = "没说加在哪一类"
        return plan
    plan.zh = cost_schema.charge_zh(plan.charge)
    if not cost_schema.shown_in_fees(plan.charge):
        plan.why = f"「{plan.zh}」的价在流动价格表里，加工费里不加"
        return plan
    if like is not None and str(like.get("charge") or "") != plan.charge:
        other = cost_schema.charge_zh(str(like.get("charge") or ""))
        plan.why = f"编号 {like.get('rule_id')} 那一格是「{other}」的，不是「{plan.zh}」的"
        return plan
    keys = cost_schema.keys_of(plan.charge)
    values = {k: like.get(k) for k in keys if like is not None and like.get(k) not in (None, "")}
    given = args.get("values")
    by_name = {find.fold(cost_schema.KEY_ZH.get(k, k)): k for k in keys}
    for raw_key, value in (given.items() if isinstance(given, dict) else ()):
        key = str(raw_key or "").strip()
        key = key if key in keys else by_name.get(find.fold(key), "")
        if not key:
            have = "、".join(cost_schema.KEY_ZH.get(k, k) for k in keys)
            plan.why = (f"「{plan.zh}」这一类没有「{raw_key}」这一格（只有：{have}）" if keys
                        else f"「{plan.zh}」这一类不分档，没有可填的格")
            return plan
        if value is None or (isinstance(value, str) and not value.strip()):
            values.pop(key, None)
        elif isinstance(value, (list, dict, bool)):
            plan.why = f"「{cost_schema.KEY_ZH.get(key, key)}」认不出填的是什么"
            return plan
        else:
            values[key] = value
    amount = args.get("amount")
    if amount is None or isinstance(amount, (bool, list, dict)) or (isinstance(amount, str) and not amount.strip()):
        plan.why = "没给价格"
        return plan
    cond, why = pu.cell_problem(plan.charge, values, amount)
    if why:
        plan.why = why.rstrip("。")
        return plan
    plan.values = {k: v for k, v in cond.items() if k != "charge"}
    plan.amount = float(str(amount).replace(",", "").replace("，", "").strip())
    plan.unit = books.UNIT_ZH.get(cost_schema.unit_of(plan.charge), "")
    plan.label = pu.label_of(cond)
    plan.facts = ([("哪一类", plan.zh)]
                  + [(cost_schema.KEY_ZH.get(k, k), _n(cond[k]) if k in cost_schema.NUMERIC else str(cond[k]))
                     for k in keys if k in cond]
                  + [("价格", f"{_n(plan.amount)} {plan.unit}".strip())])
    same = next((c for c in cells if identity(c) == identity(cond) and not date_of(c)), None)
    if same is not None:
        now = f"{_n(same.get('amount'))} {plan.unit}".strip()
        plan.why = f"加工费里已经有「{plan.label}」这一格了（现在 {now}）"
    return plan


def _cell_gate() -> str:
    from bll.pricing import price_updates as pu

    held = _role("，没有加。")
    if held:
        return held
    if not _admin_ok():
        return pu.NOT_ADMIN
    return ""


def cost_cell_add(conn, args: dict) -> str:
    """加工费加一格（写，有「维护价格」的人）。args：charge（哪一类，名字或码，照 cost_cells）、values（{格名: 值}，
    这一类可填的格照 cost_cells 给的）、amount（价）、like_rule_id（照这一格先填好，只写不一样的）、note（来由）。
    已经有一样的一格不加。原片、胶片、间隔条、结构胶的价在流动价格表里，不在这里加。"""
    from bll.pricing import price_updates as pu

    args = _args(args)
    why = _cell_gate()
    if why:
        return why
    plan = _cell_plan(conn, args)
    if plan.why:
        return f"{plan.why}，没有加。"
    _rid, said = pu.add_cell(conn, plan.charge, plan.values, plan.amount, note=_str(args.get("note")))
    return said


def precheck_cost_cell_add(conn, args: dict) -> str:
    """弹卡之前：过不了闸、认不出哪一类哪一格、已经有一样的一格，就不弹卡。"""
    args = _args(args)
    why = _cell_gate()
    if why:
        return why
    plan = _cell_plan(conn, args)
    return f"{plan.why}，没有加。" if plan.why else ""


def brief_cost_cell_add(conn, args: dict, ctx=None):
    """「加工费加一格」那一句：照 `_cell_plan`（执行时同一份）说哪一类、哪几格、多少钱。"""
    from bll.ai.tool_brief import Brief, Row

    args = _args(args)
    if _role() or not _admin_ok():
        return Brief(said="给加工费加一格。", unit="格")
    plan = _cell_plan(conn, args)
    rows = [Row(str(name), str(value)) for name, value in plan.facts]
    note = _str(args.get("note"))
    if note:
        rows.append(Row("备注", note))
    if plan.why:
        return Brief(said=f"加工费加一格做不了：{plan.why}。", rows=tuple(rows), unit="格")
    return Brief(said=f"给加工费加一格「{plan.label}」，价 {_n(plan.amount)} {plan.unit}".strip() + "。",
                 rows=tuple(rows), unit="格")


# ================================================================ 存约定价（单价、另加的费用）

_MATCH = {"exact": "exact", "一模一样": "exact", "contains": "contains", "配置里包含": "contains", "包含": "contains"}
_WHEN = {"every": "every", "每一行": "every", "once": "once", "整单一次": "once", "cond": "cond",
         "符合条件的行": "cond", "符合条件": "cond"}
_ITEM_NUMS = (("thickness_mm", "厚度mm"), ("area_min_m2", "单片面积下限㎡"), ("area_max_m2", "单片面积上限㎡"),
              ("unit_price", "单价"), ("min_charge_m2", "最小计费面积㎡"))
_FEE_NUMS = (("area_min_m2", "单片面积下限㎡"), ("area_max_m2", "单片面积上限㎡"), ("length_min_m", "长边超过m"),
             ("length_max_m", "长边不超过m"), ("width_min_m", "短边超过m"), ("width_max_m", "短边不超过m"))


@dataclass
class _Entry:
    kind: str                                      # item 单价 / fee 另加的费用
    row_id: object = None                          # 改哪一条；None = 新增
    book_id: object = None                         # 这一条在哪一张价目表（新增时 None = 这一批那一张）
    where: str = ""                                # 「价目表「X（给谁用）」」/「新建的价目表」
    values: dict = field(default_factory=dict)     # 交给 `agreed.save_item` / `save_rule` 的那一份
    name: str = ""                                 # 另加的费用的名字
    said: str = ""                                 # 这一步读成的一句（不带句号）
    new: str = ""                                  # 存成之后这一条读成什么
    short: str = ""                                # 那一句里「加一条单价」「改成」后面接的那一截
    old: str = ""                                  # 改之前读成什么
    title: str = ""
    why: str = ""


@dataclass
class _AgreedPlan:
    book: object = None
    new_book: bool = False
    label: str = ""
    state: str = ""
    entries: list = field(default_factory=list)
    why: str = ""


def _number(raw, name: str):
    """一格数：(值, 原因)。空着 = 0（不限）。同 `agreed` 小窗里那几格的读法。"""
    if raw is None or isinstance(raw, bool):
        return 0.0, ""
    if isinstance(raw, (int, float)):
        value = float(raw)
    else:
        text = str(raw).strip().replace(",", "").replace("，", "")
        if not text:
            return 0.0, ""
        try:
            value = float(text)
        except ValueError:
            return 0.0, f"「{name}」要是数"
    if value != value:
        return 0.0, f"「{name}」要是数"
    if value < 0:
        return 0.0, f"「{name}」不能是负数"
    return value, ""


def _item_row(values: dict):
    """小窗那几格 → (库里那一行的样子, 原因)。拼法同 `agreed.save_item`。"""
    from bll.pricing import agreed, books

    config = _str(values.get("config"))
    mode = str(values.get("mode") or agreed.MODE_EXACT)
    if not config:
        return {}, "配置没填"
    if mode == agreed.MODE_REGEX:
        exact, pattern = "", config
    elif mode == agreed.MODE_CONTAINS:
        exact, pattern = "", re.escape(config)
    else:
        exact, pattern = config, ""
    nums = {}
    for key, name in _ITEM_NUMS:
        nums[key], why = _number(values.get(key), name)
        if why:
            return {}, why
    why = books.item_problem(exact, pattern, nums["unit_price"], nums["area_min_m2"], nums["area_max_m2"])
    row = {"product_config": exact, "config_pattern": pattern}
    row.update({k: (v if v else None) for k, v in nums.items()})
    return row, why.rstrip("。")


def _fee_row(values: dict, enabled=1):
    """小窗那几格 → (库里那一行的样子, 原因)。拼法同 `agreed.save_rule`。"""
    from bll.pricing import agreed, books

    when = str(values.get("when") or agreed.WHEN_EVERY)
    kind = str(values.get("kind") or "")
    if when == agreed.WHEN_ONCE and kind != "fixed":
        return {}, "整单一次只能选一口价"
    if when == agreed.WHEN_EVERY and kind == "fixed":
        return {}, "一口价不带条件就是整单一次"
    amount, why = _number(values.get("amount"), "金额")
    if why:
        return {}, why
    cond: dict = {}
    if when == agreed.WHEN_COND:
        raw = values.get("words") or []
        if isinstance(raw, str):
            raw = raw.replace("，", "、").replace(",", "、").split("、")
        words = [str(w).strip() for w in _list(raw) if _str(w)]
        if words:
            cond["remark_contains"] = words
        regex, has = _str(values.get("config_regex")), _str(values.get("config_has"))
        if regex:
            cond["config_pattern"] = regex
        elif has:
            cond["config_pattern"] = re.escape(has)
        for key, name in _FEE_NUMS:
            value, why = _number(values.get(key), name)
            if why:
                return {}, why
            if value > 0:
                cond[key] = value
        if not cond:
            return {}, "条件一格都没填"
    name = _str(values.get("name"))
    why = books.rule_problem(name, kind, amount, cond)
    row = {"name": name, "kind": kind, "amount": amount if amount else None,
           "condition_json": json.dumps(cond, ensure_ascii=False), "enabled": enabled}
    return row, why.rstrip("。")


def _fee_detail(row: dict) -> str:
    """一条另加的费用在句子里的写法（名字另写）：「备注或配置里有「孔」，每孔加 5 元」「整单加 200 元（只收一次）」。
    就是 `agreed.rule_sentence`，只把「什么时候：怎么算」中间那个冒号换成逗号（句子前面已经有一个冒号了）。"""
    from bll.pricing import agreed

    said = agreed.rule_sentence(row)
    head = f"{agreed.rule_when(row)}："
    return f"{head[:-1]}，{said[len(head):]}" if said.startswith(head) else said


def _rule_kind(text):
    """怎么算：认码或中文名。(码, 原因)。"""
    from bll.pricing.engine import RULE_KINDS, rule_kind_zh

    text = _str(text)
    if text in RULE_KINDS:
        return text, ""
    hits = [k for k in RULE_KINDS if rule_kind_zh(k) == text]
    if text and hits:
        return hits[0], ""
    have = "、".join(rule_kind_zh(k) for k in RULE_KINDS)
    return "", (f"没有「{text}」这种算法（有：{have}）" if text else f"没说怎么算（有：{have}）")


def _find_book(snap, text: str):
    """按名字或编号找一张价目表：(价目表 | None, 原因)。对不上、重名不猜。"""
    from bll.pricing import agreed, find
    from bll.pricing.cost_model import COST_BOOK_NAME

    names = {int(b["id"]): str(b.get("name") or "") for b in snap.books}
    if text.isdigit():
        hits = [b for b in snap.books if int(b["id"]) == int(text)]
    else:
        want = find.fold(text)
        hits = [b for b in snap.books if want in (find.fold(b.get("name")), find.fold(_book_label(b)))]
    if len(hits) == 1:
        return hits[0], ""
    if hits:
        each = "、".join(f"{_book_label(b)}，{agreed.state_text(b, names)}" for b in hits)
        return None, f"有 {len(hits)} 张价目表都叫「{text}」（{each}），分不清是哪一张"
    if text == COST_BOOK_NAME:
        return None, "成本模型价表里的条目不在这里改"
    have = "、".join(_book_label(b) for b in snap.books) or "一张都还没有"
    return None, f"没有叫「{text}」的价目表（有：{have}）"


def _settle(e: _Entry, plan: _AgreedPlan, old, why: str, editor: bool, same: bool) -> None:
    """这一条做不做得了（单价、另加的费用同一份）：校验没过 / 不在点名的那一张里 / 没有「维护价格」/ 和原来一样 / 没说哪一张。"""
    from bll.pricing import books

    if why:
        e.why = why
    elif old is not None and plan.book and int(plan.book["id"]) != e.book_id:
        e.why = f"这一条不在「{plan.label}」里"
    elif old is not None and plan.new_book:
        e.why = "新建的价目表里还没有这一条"
    elif old is not None and not editor:
        e.why = books.NO_PRICE_EDIT.rstrip("。")
    elif old is not None and same:
        e.why = "和原来一样"
    elif old is None and not plan.book and not plan.new_book:
        e.why = "没说存进哪一张价目表"


def _old_row(e: _Entry, one: dict, rows: dict, books_by_id: dict, word: str):
    """带 id 的那一条在库里的样子（没带 id 回 None）；找不到时把原因写进 `e`、回 False。"""
    rid = one.get("id")
    if rid in (None, "") or isinstance(rid, bool):
        e.title = f"加一条{word}"
        return None
    e.title = f"改一条{word}"
    try:
        e.row_id = int(rid)
    except (TypeError, ValueError):
        e.said, e.why = e.title, "编号不是整数"
        return False
    old = rows.get(e.row_id)
    if old is None:
        e.said, e.why = f"{e.title}（编号 {e.row_id}，没查到）", f"约定价里没有这一条{word}"
        return False
    e.book_id = int(old["price_book_id"])
    e.where = f"价目表「{_book_label(books_by_id[e.book_id])}」"
    return old


def _item_entry(plan: _AgreedPlan, one, rows: dict, books_by_id: dict, editor: bool) -> _Entry:
    from bll.pricing import agreed

    e = _Entry(kind="item", where=f"价目表「{plan.label}」" if plan.book else "新建的价目表")
    if not isinstance(one, dict):
        e.said, e.why = "一条单价（认不出来）", "不是一条单价"
        return e
    old = _old_row(e, one, rows, books_by_id, "单价")
    if old is False:
        return e
    values: dict = {}
    if old is not None:
        e.old = agreed.item_sentence(old)
        values = {f["key"]: f["value"] for f in agreed.item_form(old)["fields"]}
    config, match = _str(one.get("config")), _str(one.get("match"))
    if config:
        values["config"] = config
        if not match and values.get("mode") == agreed.MODE_REGEX:
            values["mode"] = agreed.MODE_EXACT
    if match:
        if match not in _MATCH:
            e.said, e.why = e.title, "配置怎么对只有两种：一模一样、配置里包含"
            return e
        values["mode"] = _MATCH[match]
    for key, _name in _ITEM_NUMS:
        if one.get(key) is not None:
            values[key] = one.get(key)
    e.values = values
    row, why = _item_row(values)
    e.new = agreed.item_sentence(row) if row else ""
    e.short = f"「{agreed.item_what(row)}」：{agreed.item_price(row)}" if row else ""
    if old is None:
        e.said = f"给{e.where}加一条单价{e.short or '「' + (config or '（没给配置）') + '」'}"
    elif row and agreed.item_what(row) == agreed.item_what(old):
        e.said = (f"把{e.where}里「{agreed.item_what(old)}」的单价从 {agreed.item_price(old)} "
                  f"改成 {agreed.item_price(row)}")
    else:
        e.said = f"把{e.where}里的单价「{e.old}」改成「{e.new or '（认不出来）'}」"
    _settle(e, plan, old, why, editor, e.new == e.old)
    return e


def _fee_entry(plan: _AgreedPlan, one, rows: dict, books_by_id: dict, editor: bool) -> _Entry:
    from bll.pricing import agreed

    e = _Entry(kind="fee", where=f"价目表「{plan.label}」" if plan.book else "新建的价目表")
    if not isinstance(one, dict):
        e.said, e.why = "一条另加的费用（认不出来）", "不是一条另加的费用"
        return e
    old = _old_row(e, one, rows, books_by_id, "另加的费用")
    if old is False:
        return e
    values: dict = {}
    if old is not None:
        e.old = agreed.rule_sentence(old)
        values = {f["key"]: f["value"] for f in agreed.rule_form(old)["fields"]}
    if _str(one.get("name")):
        values["name"] = _str(one.get("name"))
    e.name = _str(values.get("name"))
    shown = e.name or "（没给名字）"
    if _str(one.get("kind")) or old is None:
        values["kind"], why = _rule_kind(one.get("kind"))
        if why:
            e.said, e.why = f"{e.title}「{shown}」", why
            return e
    if one.get("amount") is not None:
        values["amount"] = one.get("amount")
    conds = [k for k in ("words", "config_has") if one.get(k) not in (None, "", [])]
    conds += [k for k, _name in _FEE_NUMS if one.get(k) is not None]
    for key in conds:
        values[key] = one.get(key)
    if "config_has" in conds:
        values.pop("config_regex", None)
    when = _str(one.get("when"))
    if when:
        if when not in _WHEN:
            e.said, e.why = f"{e.title}「{shown}」", "什么时候加只有三种：每一行、整单一次、符合条件的行"
            return e
        values["when"] = _WHEN[when]
    elif conds:
        values["when"] = agreed.WHEN_COND
    elif old is None:
        values["when"] = agreed.WHEN_ONCE if values.get("kind") == "fixed" else agreed.WHEN_EVERY
    e.values = values
    row, why = _fee_row(values, enabled=1 if old is None else old.get("enabled"))
    e.new = agreed.rule_sentence(row) if row else ""
    e.short = _fee_detail(row) if row else ""
    if old is None:
        e.said = f"给{e.where}加一条另加的费用「{shown}」：{e.short or '（认不出来）'}"
    elif row and e.name == str(old.get("name") or "") and agreed.rule_when(row) == agreed.rule_when(old):
        e.said = f"把{e.where}里另加的费用「{shown}」从「{agreed.rule_how(old)}」改成「{agreed.rule_how(row)}」"
    else:
        e.said = (f"把{e.where}里另加的费用「{old.get('name') or '未提供'}」（{_fee_detail(old)}）"
                  f"改成「{shown}」：{e.short or '（认不出来）'}")
    _settle(e, plan, old, why, editor, old is not None and e.new == e.old and e.name == str(old.get("name") or ""))
    return e


def _agreed_plan(conn, args: dict) -> _AgreedPlan:
    """存约定价：定是哪一张价目表、每一条是加还是改、读成什么、做不做得了。不写库。"""
    from bll.pricing import agreed

    snap = agreed.snapshot(conn)
    names = {int(b["id"]): str(b.get("name") or "") for b in snap.books}
    by_id = {int(b["id"]): b for b in snap.books}
    raw_new = args.get("new_book")
    plan = _AgreedPlan(new_book=raw_new is True or (isinstance(raw_new, str) and _flag(raw_new) is True))
    raw_book = args.get("book")
    text = "" if raw_book is None or isinstance(raw_book, (bool, list, dict)) else str(raw_book).strip()
    items, fees = _list(args.get("items")), _list(args.get("fees"))
    if plan.new_book and text:
        plan.why = f"又要新建一张价目表、又点名了「{text}」，分不清存进哪一张"
        return plan
    if text:
        plan.book, plan.why = _find_book(snap, text)
        if plan.book is None:
            return plan
        plan.label, plan.state = _book_label(plan.book), agreed.state_text(plan.book, names)
    if not items and not fees and not plan.new_book:
        plan.why = "没给要存的单价或另加的费用"
        return plan
    editor = _admin_ok()
    item_rows = {int(r["id"]): r for rows in snap.items.values() for r in rows}
    fee_rows = {int(r["id"]): r for rows in snap.rules.values() for r in rows}
    plan.entries = ([_item_entry(plan, one, item_rows, by_id, editor) for one in items]
                    + [_fee_entry(plan, one, fee_rows, by_id, editor) for one in fees])
    return plan


def _agreed_gate() -> str:
    held = _role("，没有存。")
    if held:
        return held
    deny = _price_allowed()
    if deny:
        return f"{deny}没有存。"
    return ""


def _undone(e: _Entry) -> str:
    return f"{e.said}：没有存，{e.why}。"


def agreed_price_save(conn, args: dict) -> str:
    """存约定价（写）：给一张价目表加 / 改单价与另加的费用。args：book（价目表的名字或编号）、new_book（先新建一张
    通用价目表）、items（单价，每条：id、config 配置、match 一模一样 / 配置里包含、thickness_mm、unit_price、
    area_min_m2、area_max_m2、min_charge_m2）、fees（另加的费用，每条：id、name、kind 怎么算、amount、when 每一行 /
    整单一次 / 符合条件的行、words 备注或配置里有、config_has、面积与长短边的上下限）。
    带 id 是改那一条（只写要改的格，要「维护价格」）；不带是新增（能看价的都能加）。校验与界面上那两扇小窗同一份
    （`bll/pricing/agreed.save_item / save_rule`）。"""
    from bll.pricing import agreed, books

    args = _args(args)
    why = _agreed_gate()
    if why:
        return why
    plan = _agreed_plan(conn, args)
    if plan.why:
        return f"{plan.why}，没有存。"
    if plan.entries and all(e.why for e in plan.entries):
        return "\n".join(_undone(e) for e in plan.entries)
    out = []
    book_id = int(plan.book["id"]) if plan.book else None
    new_where = ""
    if plan.new_book:
        book_id, said = books.new_book(conn)
        out.append(said)
        made = next((b for b in agreed.snapshot(conn).books if int(b["id"]) == int(book_id)), None)
        new_where = f"价目表「{_book_label(made)}」" if made else "新建的价目表"
    for e in plan.entries:
        if e.why:
            out.append(_undone(e))
            continue
        bid = e.book_id if e.book_id is not None else book_id
        where = new_where if (e.book_id is None and plan.new_book) else e.where
        save = agreed.save_item if e.kind == "item" else agreed.save_rule
        ok, said = save(conn, bid, e.values, e.row_id)
        if not ok:
            out.append(f"{e.said}：没有存，{str(said or '').rstrip('。')}。")
        elif e.kind == "item":
            out.append(f"已在{where}里加一条单价{e.short}。" if e.row_id is None
                       else f"已改{where}里的单价，现在是{e.short}。")
        else:
            out.append(f"已在{where}里加一条另加的费用「{e.name}」：{e.short}。" if e.row_id is None
                       else f"已把{where}里另加的费用「{e.name}」改成：{e.short}。")
    return "\n".join(out)


def precheck_agreed_price_save(conn, args: dict) -> str:
    """弹卡之前：过不了闸、认不出是哪一张价目表、或每一条都做不了（含「和原来一样」），就不弹卡。"""
    args = _args(args)
    why = _agreed_gate()
    if why:
        return why
    plan = _agreed_plan(conn, args)
    if plan.why:
        return f"{plan.why}，没有存。"
    if plan.entries and all(e.why for e in plan.entries):
        return "\n".join(_undone(e) for e in plan.entries)
    return ""


def brief_agreed_price_save(conn, args: dict, ctx=None):
    """「存约定价」那一句：照 `_agreed_plan`（执行时同一份）说给哪一张价目表加 / 改哪几条、各读成什么。
    名字与价过 handler 那两道闸（岗位、看价），过不了只说存几条。"""
    from bll.ai.tool_brief import Brief, Row

    args = _args(args)
    title = "存约定价"
    count = len(_list(args.get("items"))) + len(_list(args.get("fees")))
    if _role() or not _price_ok():
        return Brief(said=f"存约定价 {count} 条。" if count else "存约定价。", title=title, unit="条")
    plan = _agreed_plan(conn, args)
    if plan.why:
        return Brief(said=f"存约定价做不了：{plan.why}。", title=title, unit="条")
    rows = []
    if plan.book:
        rows.append(Row("价目表", plan.label))
        if plan.state and plan.state != "在用":
            rows.append(Row("这张价目表", plan.state))
    if len(plan.entries) == 1 and not plan.new_book:
        e = plan.entries[0]
        head = "价目表「"
        if not plan.book and e.where.startswith(head):
            rows.append(Row("价目表", e.where[len(head):-1]))
        if e.old:
            rows.append(Row("现在", e.old))
        if e.new:
            rows.append(Row("改成" if e.old else "内容", e.new))
        if e.why:
            return Brief(said=f"{e.title or title}做不了：{e.why}。", rows=tuple(rows), title=e.title or title, unit="条")
        return Brief(said=e.said + "。", rows=tuple(rows), title=e.title or title, unit="条")
    head = "新建一张通用价目表" if plan.new_book else (f"给价目表「{plan.label}」" if plan.book else "")
    if not plan.entries:
        return Brief(said=head + "。", rows=tuple(rows), title="新建价目表", unit="条")
    doable = [e for e in plan.entries if not e.why]
    counts = []
    for kind, word in (("item", "单价"), ("fee", "另加的费用")):
        add = len([e for e in doable if e.kind == kind and e.row_id is None])
        edit = len([e for e in doable if e.kind == kind and e.row_id is not None])
        counts += [f"加 {add} 条{word}" if add else "", f"改 {edit} 条{word}" if edit else ""]
    counts = [c for c in counts if c]
    undone = len(plan.entries) - len(doable)
    lines = tuple(e.said if not e.why else f"{e.said}（做不了：{e.why}）" for e in plan.entries)
    if not doable:
        return Brief(said=f"存约定价：这 {len(plan.entries)} 条都做不了。", rows=tuple(rows), lines=lines,
                     title=title, unit="条")
    said = (head + ("，" if plan.new_book else "") + "、".join(counts)) if head else "存约定价：" + "、".join(counts)
    said += f"；另有 {undone} 条做不了。" if undone else "。"
    return Brief(said=said, rows=tuple(rows), lines=lines, title=title, unit="条")


# ================================================================ 本厂参数

def _param_text(sec: str, key: str, kind: str, value) -> str:
    """一项参数在句子里的写法：开关「开 / 关」、下拉摆名字、数照数；缺值「未提供」。"""
    from bll.pricing import company_params as cp

    if value is None or value == "":
        return "未提供"
    if kind == "bool":
        return "开" if value else "关"
    if kind == "choice":
        return next((name for code, name in cp.CHOICES.get((sec, key), ()) if code == str(value)), str(value))
    return _n(value)


def cost_params(conn, args: dict) -> str:
    """看本厂参数（只读，有「维护价格」的人）：报价用的那一份（缺省利润系数、取材率、薄于多少按多少、厚于多少交给人、
    超过多长拼接胶片、没写颜色按什么、面积怎么算、起算面积、起步价、让价上限…），每项现在的值、下拉与开关可选什么，
    这一份存在哪、最近几笔改动。args：keyword（按名字筛，可空）。"""
    from bll.pricing import books, find
    from bll.pricing import company_params as cp

    args = _args(args)
    held = _role("。")
    if held:
        return held
    if not _admin_ok():
        return books.NO_PRICE_EDIT
    eff = cp.form_values(conn)
    want = find.terms(_str(args.get("keyword")))
    rows = []
    for sec, key, name, kind in cp.FIELDS:
        if not find.hit([name], want):
            continue
        row = {"名字": name, "现在": _param_text(sec, key, kind, (eff.get(sec) or {}).get(key))}
        if kind == "choice":
            row["可选"] = [zh for _code, zh in cp.CHOICES[(sec, key)]]
        elif kind == "bool":
            row["可选"] = ["开", "关"]
        rows.append(row)
    if not rows:
        return f"本厂参数里没有名字含「{_str(args.get('keyword'))}」的项。"
    return _dump({"本厂参数": rows,
                  "存在哪": "公司库" if eff.get("_stored") else "这台电脑的配置（还没存进过公司库）",
                  "最近改动": cp.history_lines(conn)[:3] or "没改过"})


@dataclass
class _ParamsPlan:
    merged: dict = field(default_factory=dict)     # 交给 `company_params.save` 的整份（不带利润系数老表）
    changes: list = field(default_factory=list)    # [(名字, 现在, 改成)]
    stored: bool = True
    why: str = ""


def _param_field(text: str):
    """按名字找一项参数：(（段, 键, 名字, 种类）| None, 原因)。认名字、「段.键」、只此一处的键、去掉括号里单位的名字。"""
    from bll.pricing import company_params as cp
    from bll.pricing import find

    fields = list(cp.FIELDS)
    want = find.fold(text)
    if not want:
        return None, "有一项没说是哪一项参数"
    hits = [f for f in fields if find.fold(f[2]) == want]
    if not hits:
        hits = [f for f in fields if text.strip() in (f"{f[0]}.{f[1]}", f[1])]
    if not hits:
        hits = [f for f in fields if find.fold(f[2].split("（")[0]) == want]
    if len(hits) == 1:
        return hits[0], ""
    have = "、".join(f[2] for f in fields)
    return None, f"本厂参数里没有「{text}」这一项（有：{have}）"


def _params_plan(conn, args: dict) -> _ParamsPlan:
    """改本厂参数：只换交来的几项，核一遍（`company_params.problems`）。不写库。

    存的那一份（`merged`）：公司库里已经存着的就在**库里那一份**上换（库里没有的项照旧没有——各台电脑接着用自己配置里的，
    不拿这台电脑的值填进公司库）；还没存过的，同界面那张表单：现在用着的整份存进去。两种都只留 `FIELDS` 里的键，
    **不带利润系数老表**。「现在多少」与交叉核对（取材率下限不大于上限）看的是现在用着的那一份。"""
    from bll.pricing import company_params as cp

    plan = _ParamsPlan()
    given = args.get("changes")
    if not isinstance(given, dict) or not given:
        plan.why = "没给要改哪几项"
        return plan
    eff = cp.form_values(conn)
    plan.stored = bool(eff.get("_stored"))
    known = {(sec, key) for sec, key, _name, _kind in cp.FIELDS}

    def only_known(src: dict) -> dict:
        return {sec: {key: value for key, value in (src.get(sec) or {}).items() if (sec, key) in known}
                for sec in cp.SECTIONS}

    view = only_known(eff)
    plan.merged = only_known(cp.stored(conn)) if plan.stored else only_known(eff)
    for raw, value in given.items():
        got, why = _param_field(str(raw or ""))
        if got is None:
            plan.why = why
            return plan
        sec, key, name, kind = got
        if value is None or isinstance(value, (list, dict)) or (isinstance(value, str) and not value.strip()):
            plan.why = f"「{name}」没给新值"
            return plan
        old = view[sec].get(key)
        if kind == "bool":
            text = str(value).strip()
            new = True if text == "开" else False if text == "关" else _flag(value)
            if new is None:
                plan.why = f"「{name}」只能是开或关"
                return plan
            new_text = _param_text(sec, key, kind, new)
        elif kind == "choice":
            text = str(value).strip()
            options = cp.CHOICES[(sec, key)]
            new = next((code for code, zh in options if text in (code, zh)), None)
            if new is None:
                plan.why = f"「{name}」不认得「{text}」（可选：{'、'.join(zh for _c, zh in options)}）"
                return plan
            new_text = _param_text(sec, key, kind, new)
        else:
            new = value
            try:
                if isinstance(value, bool):
                    raise ValueError
                new_text = _n(float(str(value).replace(",", "").replace("，", "").strip()))
            except (TypeError, ValueError):
                plan.why = f"「{name}」要是数"
                return plan
        plan.merged[sec][key] = new
        view[sec][key] = new
        old_text = _param_text(sec, key, kind, old)
        if old is None or old_text != new_text:
            plan.changes.append((name, old_text, new_text))
    bad = cp.problems(view)
    if bad:
        plan.why = bad[0].rstrip("。")
    elif not plan.changes:
        plan.why = "和原来一样"
    return plan


def _params_gate() -> str:
    from bll.pricing import books

    held = _role("，没有改。")
    if held:
        return held
    if not _admin_ok():
        return books.NO_PRICE_EDIT
    return ""


def cost_params_update(conn, args: dict) -> str:
    """改本厂参数（写，有「维护价格」的人）。args：changes（{参数名: 新值}，名字照 cost_params；只交要改的几项，
    别的照旧）、note（来由）。下拉项写名字，开关写开 / 关。存进公司库，全公司下一次报价起按新的算。"""
    from bll.pricing import company_params as cp

    args = _args(args)
    why = _params_gate()
    if why:
        return why
    plan = _params_plan(conn, args)
    if plan.why:
        return f"{plan.why}，没有改。"
    _ok, said = cp.save(conn, plan.merged, note=_str(args.get("note")))
    return said


def precheck_cost_params_update(conn, args: dict) -> str:
    """弹卡之前：过不了闸、认不出哪一项、值不对、和现在一样，就不弹卡。"""
    args = _args(args)
    why = _params_gate()
    if why:
        return why
    plan = _params_plan(conn, args)
    return f"{plan.why}，没有改。" if plan.why else ""


def brief_cost_params_update(conn, args: dict, ctx=None):
    """「改本厂参数」那一句：照 `_params_plan`（执行时同一份）说哪一项从多少改成多少（现值读库）。"""
    from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, Row

    args = _args(args)
    given = args.get("changes")
    count = len(given) if isinstance(given, dict) else 0
    if _role() or not _admin_ok():
        return Brief(said=f"改本厂参数 {count} 项。" if count else "改本厂参数。", unit="项")
    plan = _params_plan(conn, args)
    rows = []
    note = _str(args.get("note"))
    if note:
        rows.append(Row("备注", note))
    if not plan.stored:
        rows.append(Row("公司库里", "还没存过，这一次连同现在用着的其余各项一起存，数不变"))
    each = [f"「{name}」从 {old} 改成 {new}" if old != "未提供" else f"「{name}」填成 {new}"
            for name, old, new in plan.changes]
    if plan.why:
        return Brief(said=f"改本厂参数做不了：{plan.why}。", rows=tuple(rows), lines=tuple(each), unit="项")
    if len(each) == 1:
        name, old, new = plan.changes[0]
        rows = [Row("哪一项", name), Row("现在", old), Row("改成", new)] + rows
        return Brief(said=f"把本厂参数{each[0]}。", rows=tuple(rows), unit="项")
    said = f"改本厂参数 {len(each)} 项"
    if len(each) <= SHOWN_IN_SAID:
        said += "：" + "；".join(each)
    return Brief(said=said + "。", rows=tuple(rows), lines=tuple(each) if len(each) > SHOWN_IN_SAID else (), unit="项")
