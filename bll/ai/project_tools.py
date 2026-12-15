"""明言AI 的「项目文件夹」工具组（2026-12-13，`bll/projects`）：一份框架合同下面挂几批订单文件夹，项目这一层
串起来算——每批算价、合同累计、对账结算、改价影响、新规格、补单查原单。

用户原话：「所有的功能都要能在明言AI的窗口里被调用，并且让客户能按照每一次的情况通过交互进行微调。」

- **数字全由程序算**（铁律 1/2）：单价照联动调价台账按下单日期取版，面积照提料单；模型只把人说的「这一批补单不收钱」
  「这几行按某某规格算」「十二月对账单」翻成参数。工具交回的数都是 `bll/projects` 算出来的；
- **看价**：带钱的工具都过 `tools.price_allowed`（同报价、联动调价那几个），看不到价的人只看得到批次、面积与待定事项；
- **看得见**：批次照 `limits` 筛（`ledger.build` 里），看不见的只数个数；
- **确认卡**：只读与只产文件的直接做；新挂一个文件夹直接做；改项目、改批次、改行、移出、从别的项目挪过来、建项目
  （合同额与附加计费单价是钱）都弹卡（`asks`），卡上那一句由 `brief` 拼、与执行同一份参数整理（`_changes_of` 这类）；
- 结果句只说结果与原因（铁律 12），给模型看的指引写在工具描述与 `config/prompt_chat.md`「## 工具组：project」里。

描述与结果句不写哪一家、哪份合同、哪个项目（随包发给每一家；一家厂的项目数据在它自己的公司库里）。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from bll.numfmt import fmt_num

#: 项目这一组工具的岗位门（`features.GROUP_FEATURES["project"]` 同值）
FEATURE = "orders.projects"
#: 一次最多列几条（批次、行、待定事项），多了说还有几条
LIST_MAX = 60
#: 项目记录里每一格的中文名（改项目时卡上「X 改成 Y」那几行）
FIELD_ZH = {"customer": "需方", "project_name": "工程名称", "agreement_no": "合同号", "ledger": "联动调价台账",
            "contract_amount": "合同额", "tax_rate": "税率", "supplements": "补充协议", "extras": "附加计费",
            "takeoff_prefixes": "提料单编号前缀", "project_names": "项目名称的写法", "lead_days": "下单后几天到货",
            "pay_months": "账期几个月", "guarantee_pct": "保函百分比", "bill_spare": "备料算不算钱"}


#: 工具参数里「哪个项目」那一格（tools.py 登记时用）
PROJECT_PROP = {"type": "string", "description": "项目编号或项目名；公司库里只有一个项目时不填"}
#: 建 / 改项目那几格（tools.py 登记时用；键与 FIELD_ZH 一一对应，外加项目名 name）
FIELD_PROPS = {
    "name": {"type": "string", "description": "项目名"},
    "customer": {"type": "string", "description": "需方"},
    "project_name": {"type": "string", "description": "工程名称（照合同）"},
    # 框架合同上印的合同编号（不叫 contract_no：2026-10-23 起工具参数里那个名字只当订单号的老叫法）
    "agreement_no": {"type": "string", "description": "框架合同上的合同编号"},
    "contract_amount": {"type": "number", "description": "合同额（元）"},
    "supplements": {"type": "array", "description": "补充协议", "items": {"type": "object", "properties": {
        "name": {"type": "string", "description": "补充协议名"}, "amount": {"type": "number", "description": "金额（元）"}}}},
    "tax_rate": {"type": "number", "description": "税率（%，13 就是 13%）"},
    "ledger": {"type": "string", "description": "联动调价台账编号"},
    "quantities": {"type": "object", "description": "各规格暂估量 {台账规格键: 数量}"},
    "extras": {"type": "array", "description": "附加计费", "items": {"type": "object", "properties": {
        "name": {"type": "string", "description": "名字"}, "unit": {"type": "string", "description": "单位"},
        "price": {"type": "number", "description": "单价"},
        "qty": {"type": "string", "description": "数量从哪来：u_total / area / area_mm / pieces"},
        "when": {"type": "string", "description": "备注或配置里有这个词的行才算，空 = 每一行"}}}},
    "takeoff_prefixes": {"type": "array", "items": {"type": "string"}, "description": "提料单编号前缀"},
    "project_names": {"type": "array", "items": {"type": "string"}, "description": "表头上项目名称的写法"},
    "lead_days": {"type": "integer", "description": "下单后几天到货"},
    "pay_months": {"type": "integer", "description": "账期几个月"},
    "guarantee_pct": {"type": "number", "description": "保函百分比"},
    "bill_spare": {"type": "boolean", "description": "备料算不算钱；合同没写不填"},
}


# ---------------------------------------------------------------- 小件


def _n(value, dec: int = 2) -> str:
    return fmt_num(value, dec) or "未提供"


def _money(value) -> str:
    from bll.projects.pricing import money

    return "未提供" if value is None else f"{fmt_num(money(value), 2)} 元"


def _s(value) -> str:
    return str(value or "").strip()


def _ids(raw) -> list[int]:
    raw = raw if isinstance(raw, (list, tuple)) else [raw]
    out = []
    for x in raw:
        try:
            v = int(str(x).strip())
        except (TypeError, ValueError):
            continue
        if v > 0 and v not in out:
            out.append(v)
    return out


def _texts(raw) -> list[str]:
    raw = raw if isinstance(raw, (list, tuple)) else ([raw] if raw not in (None, "") else [])
    return [str(x).strip() for x in raw if str(x).strip()]


def _dec(raw) -> Decimal | None:
    if raw is None or isinstance(raw, bool) or str(raw).strip() == "":
        return None
    try:
        return Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None


def _day(raw) -> date | None:
    from bll.projects.model import iso_date

    return iso_date(raw) if raw not in (None, "") else None


def _gate(money: bool = False, tail: str = "") -> str:
    """岗位门 + （带钱的）看价门：空串放行。"""
    from bll.ai.role_gate import deny
    from bll.auth import limits

    if limits.read_only():                    # 外协人员：只看发给自己的文件，项目这一层（合同额、各批的钱）不给
        return limits.READ_ONLY_SAID + (tail or "。")
    held = deny(FEATURE, tail)
    if held:
        return held
    if money:
        from bll.ai.tools import price_allowed

        why = price_allowed()
        if why:
            return f"{why}{tail}"
    return ""


def _view(conn, args: dict):
    """(项目汇总, 读不成的原因)。`project` = 项目编号或项目名；只有一个项目时可以不给。"""
    from bll.projects import ledger as lg

    return lg.build(conn, _s((args or {}).get("project")))


def _batch(view, args: dict):
    """按 order_id（文件夹编号）或 batch（提料单编号、文件夹名的一截）找这个项目里的一批：(批次, 原因)。"""
    from bll.projects.batches import norm_no

    oid = _ids((args or {}).get("order_id"))
    if oid:
        bp = view.batch_of(oid[0])
        return (bp, "") if bp else (None, f"项目「{view.project.name}」里没有编号 {oid[0]} 那个文件夹。")
    word = norm_no((args or {}).get("batch"))
    if not word:
        return None, "参数缺失：order_id（文件夹编号）或 batch（提料单编号）"
    hits = [b for b in view.batches
            if word in norm_no(b.batch.label) or word in norm_no(b.batch.title) or word == norm_no(b.batch.order_no)]
    if len(hits) == 1:
        return hits[0], ""
    if not hits:
        return None, f"项目「{view.project.name}」里没有对得上「{args.get('batch')}」的批次。"
    named = "；".join(f"{b.batch.order_id}：{b.batch.label}" for b in hits[:8])
    return None, f"对得上「{args.get('batch')}」的有 {len(hits)} 批（{named}），给 order_id。"


def _date_said(bp) -> str:
    from bll.projects import batches as bt

    b = bp.batch
    if not b.order_date:
        return "下单日期未提供"
    where = {bt.FROM_PERSON: "人填的", bt.FROM_NAME: "包名", bt.FROM_IMPORT: "导入那天"}.get(b.date_from, "")
    return f"{b.order_date.isoformat()}（{where}）" if where else b.order_date.isoformat()


def _versions(bp) -> str:
    return "、".join(sorted({ln.version for ln in bp.counted_lines() if ln.version})) or "未提供"


def _amount_said(bp, show_money: bool) -> str:
    if bp.charge == "待定":
        return "金额待定（收不收还没定）"
    if bp.charge == "不收":
        return "不收钱"
    if not show_money:
        return ""
    if bp.amount is None:
        return f"金额算不全（算得出的 {_money(bp.partial_amount)}）"
    return f"金额 {_money(bp.amount)}"


def _more(total: int, shown: int) -> str:
    return f"……还有 {total - shown} 条。" if total > shown else ""


# ---------------------------------------------------------------- 只读


def project_list(conn, args: dict) -> str:
    """列项目：编号、名字、需方、合同号、挂了几批。"""
    from bll.projects import store

    held = _gate()
    if held:
        return held
    rows = store.list_projects(conn)
    if not rows:
        return "公司库里还没有项目。"
    counts: dict[str, int] = {}
    for st in store.all_members(conn).values():
        counts[st.project] = counts.get(st.project, 0) + 1
    out = [f"项目 {len(rows)} 个："]
    for key, p, why in rows:
        if p is None:
            out.append(f"- {key}：读不出（{why}）")
            continue
        out.append(f"- {key}「{p.name}」需方 {p.customer or '未提供'}，合同号 {p.contract_no or '未提供'}，"
                   f"挂了 {counts.get(key, 0)} 批")
    return "\n".join(out)


def project_overview(conn, args: dict) -> str:
    """一个项目的总览：批次、累计面积与金额、合同额与超没超、各规格对暂估量、待定事项。"""
    from bll.ai.tools import price_allowed

    held = _gate()
    if held:
        return held
    view, why = _view(conn, args)
    if view is None:
        return why
    p = view.project
    money = not price_allowed()
    area = sum((b.area for b in view.batches), Decimal(0))
    out = [f"项目「{p.name}」（编号 {p.key}）需方 {p.customer or '未提供'}，合同号 {p.contract_no or '未提供'}。",
           f"批次 {len(view.batches)} 个" + (f"（另有 {view.hidden} 个看不到）" if view.hidden else "") +
           f"，累计面积 {_n(area)}㎡。"]
    if view.ledger is None:
        out.append(f"联动调价台账：{view.ledger_why}")
    if money:
        total, over, guarantee = view.over_contract()
        line = f"算进金额的累计 {_money(view.counted)}"
        if total is not None:
            line += f"，合同额（含补充协议）{_money(total)}"
            if over is not None:
                line += f"，超出 {_money(over)}" + (f"，保函要加 {_money(guarantee)}" if guarantee is not None else "")
        if view.unpriced:
            line += f"；{len(view.unpriced)} 批有行算不出单价"
        if view.undecided:
            line += f"；{len(view.undecided)} 批收不收还没定、没算进去"
        out.append(line + "。")
    specs = view.spec_totals()
    if specs:
        out.append("各规格累计（常规批次）：" + "；".join(
            f"{s.spec} {_n(s.area)}㎡" + (f"（暂估 {_n(s.estimate)}）" if s.estimate is not None else "")
            for s in specs))
    news = view.new_specs()
    if news:
        out.append("台账里没有的规格：" + "；".join(f"{ns.said} {_n(ns.area)}㎡（{len(ns.batches)} 批）" for ns in news))
    pending = view.pending()
    if pending:
        out.append(f"待定事项 {len(pending)} 条：")
        for oid, label, text in pending[:LIST_MAX]:
            out.append(f"- {label}（{oid or '项目'}）：{text}")
        out.append(_more(len(pending), LIST_MAX))
    else:
        out.append("没有待定事项。")
    return "\n".join(x for x in out if x)


def project_batches(conn, args: dict) -> str:
    """批次表：一批一行。"""
    from bll.ai.tools import price_allowed

    held = _gate()
    if held:
        return held
    view, why = _view(conn, args)
    if view is None:
        return why
    money = not price_allowed()
    out = [f"项目「{view.project.name}」{len(view.batches)} 批（按下单日期）："]
    for bp in view.batches[:LIST_MAX]:
        b = bp.batch
        arrive = b.arrival_date.isoformat() if b.arrival_date else "未提供"
        bits = [f"{b.order_id}：{b.label}", f"下单 {_date_said(bp)}", f"计划到货 {arrive}",
                f"{bp.category}", f"{len(bp.counted_lines())} 行 {_n(bp.area)}㎡"]
        if money:
            bits.append(f"版次 {_versions(bp)}")
        said = _amount_said(bp, money)
        if said:
            bits.append(said)
        if bp.pending or b.problems:
            bits.append(f"待定 {len(bp.pending) + len(b.problems)} 条")
        out.append("- " + "，".join(bits))
        out.extend(f"  {n}" for n in b.notes)
    out.append(_more(len(view.batches), LIST_MAX))
    return "\n".join(x for x in out if x)


def project_batch_detail(conn, args: dict) -> str:
    """一批逐行：对到哪个规格、单价、版次、面积、金额、附加计费、缺什么。"""
    from bll.ai.tools import price_allowed

    held = _gate()
    if held:
        return held
    view, why = _view(conn, args)
    if view is None:
        return why
    bp, why = _batch(view, args)
    if bp is None:
        return why
    money = not price_allowed()
    b = bp.batch
    out = [f"{b.label}（文件夹 {b.order_id}）：下单 {_date_said(bp)}，{bp.category}"
           + (f"（{bp.category_from}）" if bp.category_from else "") + f"，{_amount_said(bp, money) or ''}"]
    for t in b.takeoffs:
        out.extend(f"  {s}" for s in t.revisions_said)
    out.extend(f"  {n}" for n in b.notes)
    out.extend(f"  {p}" for p in b.problems)
    for ln in bp.lines[:LIST_MAX * 2]:
        bits = [f"{ln.glass_no or ln.seq}", ln.config.replace("\n", " ")[:40],
                f"{ln.pieces if ln.pieces is not None else '片数未提供'} 片", f"{_n(ln.area)}㎡"]
        if ln.spec:
            bits.append(f"按 {ln.spec}（{ln.spec_from}）")
        elif ln.candidates:
            bits.append("可能是 " + "、".join(ln.candidates))
        if money and ln.unit_price is not None:
            bits.append(f"{_n(ln.unit_price)} 元/㎡ {ln.version}")
        if money:
            bits.append(f"金额 {_money(ln.amount)}")
            for x in ln.extras:
                bits.append(f"{x.name} {_n(x.qty)}{x.unit} {_money(x.amount)}")
        if ln.skipped:
            bits.append("不算")
        if ln.pending:
            bits.append("缺：" + "、".join(ln.pending))
        out.append(f"- [{ln.key}] " + "，".join(bits))
    out.append(_more(len(bp.lines), LIST_MAX * 2))
    return "\n".join(x for x in out if x)


def project_new_specs(conn, args: dict) -> str:
    """台账里没有的规格与要人挑规格的行。"""
    from bll.projects import match as mt

    held = _gate()
    if held:
        return held
    view, why = _view(conn, args)
    if view is None:
        return why
    news = view.new_specs()
    many = [(bp, ln) for bp in view.batches for ln in bp.counted_lines() if ln.match_status == mt.MANY and not ln.spec]
    if not news and not many:
        return f"项目「{view.project.name}」的每一行都对上了台账里的规格。"
    out = []
    for ns in news:
        out.append(f"新规格 {ns.said}：原样写法「{ns.config.replace(chr(10), ' ')[:60]}」，{ns.lines} 行 {ns.pieces} 片 "
                   f"{_n(ns.area)}㎡，在 {'、'.join(ns.batches[:6])}")
    for bp, ln in many[:LIST_MAX]:
        out.append(f"要挑规格：{bp.batch.label} [{ln.key}] 可能是 {'、'.join(ln.candidates)}")
    return "\n".join(out)


def project_supplement_lookup(conn, args: dict) -> str:
    """补单反查：这几块玻璃在全项目哪几批里出现过。"""
    from bll.ai.tools import price_allowed
    from bll.projects import ledger as lg

    held = _gate()
    if held:
        return held
    nos = _texts((args or {}).get("glass_nos"))
    if not nos:
        return "参数缺失：glass_nos（玻璃编号）"
    view, why = _view(conn, args)
    if view is None:
        return why
    hits = lg.find_glass(view, nos)
    if not hits:
        return f"项目「{view.project.name}」的提料单里没有 {'、'.join(nos)}。"
    money = not price_allowed()
    out = []
    for h in hits[:LIST_MAX]:
        ln, b = h.line, h.batch.batch
        bits = [f"{ln.glass_no} 在 {b.label}（文件夹 {b.order_id}，{h.batch.category}，下单 {_date_said(h.batch)}）",
                ln.config.replace("\n", " ")[:40], f"{ln.pieces if ln.pieces is not None else '未提供'} 片"]
        if money and ln.unit_price is not None:
            bits.append(f"{_n(ln.unit_price)} 元/㎡（{ln.version}）")
        out.append("- " + "，".join(bits))
    found = {h.line.glass_no for h in hits}
    missing = [n for n in nos if n not in found]
    if missing:
        out.append("没找到：" + "、".join(missing))
    return "\n".join(out)


def _hypothetical(args: dict, ledger) -> tuple[dict | None, str]:
    """改价影响要试的那一版：给了 version（一整版）照它；给了原片价 B + 生效日期拼一版按公式调的。"""
    raw = (args or {}).get("version")
    if isinstance(raw, dict) and raw:
        v = dict(raw)
        # 写法同 price_adjust_add_version：按公式调 = 台账里的 formula 照台账参数；印着的核对价这里不核（试算）
        if v.pop("by_formula", None) and not v.get("formula"):
            v["formula"] = True
        v.pop("examples", None)
        return v, ""
    b = _dec((args or {}).get("b_per_crate"))
    day = _day((args or {}).get("effective_date"))
    if b is None or b <= 0 or day is None:
        return None, "参数缺失：给 version（一整版），或 b_per_crate（原片价 B，元/重箱）+ effective_date（生效日期）"
    return {"confirm_date": day.isoformat(), "effective_date": day.isoformat(), "b_per_crate": float(b),
            "formula": True, "note": "试算"}, ""


def project_price_impact(conn, args: dict) -> str:
    """改价影响：台账多一版（或假设的原片价）之后，哪几批的金额变、差多少、哪几个月的对账单出过要重出。只读、不改台账。"""
    from bll.projects import ledger as lg

    held = _gate(money=True)
    if held:
        return held
    view, why = _view(conn, args)
    if view is None:
        return why
    if view.ledger is None:
        return f"项目「{view.project.name}」没有联动调价台账：{view.ledger_why}"
    version, why = _hypothetical(args, view.ledger)
    if version is None:
        return why
    try:
        after = lg.ledger_with(view.ledger, version)
    except ValueError as exc:
        return f"这一版加不上：{exc}"
    rows, months = lg.impact(conn, view, after)
    if not rows:
        return "加了这一版之后，项目里每一批的单价都不变。"
    out = [f"有 {len(rows)} 批的单价变了："]
    total = Decimal(0)
    for r in rows[:LIST_MAX]:
        out.append(f"- {r.batch.batch.label}（下单 {_date_said(r.batch)}）：{_money(r.before)} 改成 {_money(r.after)}"
                   + (f"，差 {_money(r.diff)}" if r.diff is not None else ""))
        total += r.diff or Decimal(0)
    out.append(f"合计差 {_money(total)}。")
    if months:
        out.append("出过对账单、要重出的月份：" + "、".join(months))
    return "\n".join(out)


# ---------------------------------------------------------------- 只产文件


def _offer(ctx, path, note: str) -> bool:
    """出好的表交进对话（不登记进库：上面全是单价）。"""
    from pathlib import Path

    outputs = getattr(ctx, "outputs", None)
    if outputs is None:
        return False
    outputs.append({"file_id": None, "name": Path(path).name, "path": str(path), "note": note})
    return True


def _file_result(ctx, path, said: str) -> str:
    return said + ("表已经放进对话里了。" if _offer(ctx, path, said) else "表已经出好了。")


def statement_file(conn, args: dict) -> tuple:
    """某个月的对账单出成一份表：(表的路径或 None, 那一句结果)。明言AI 的 `project_statement` 与订单助手「对账」那一步
    （`bll/order_assist/project_flow.py`）同用这一份。出了就记一笔更改记录（改价时据此说哪几个月要重出）。"""
    from bll import errtext
    from bll.projects import exports as px
    from bll.projects import store

    held = _gate(money=True, tail="，没有出对账单。")
    if held:
        return None, held
    month = _s((args or {}).get("month"))
    if len(month) != 7 or month[4] != "-":
        return None, "参数缺失：month（月份 YYYY-MM）"
    view, why = _view(conn, args)
    if view is None:
        return None, why
    try:
        path, st = px.statement_xlsx(view, month)
    except OSError as exc:
        return None, f"对账单存不下：{errtext.said(exc)}"
    if not st.rows:
        return None, (f"{month} 没有记过发货、收钱的批次，对账单是空的。"
                      + ("" if not st.skipped else "；".join(st.skipped)))
    store.note_statement(conn, view.project.key, month, st.amount)
    said = (f"{month} 对账单：{len(st.rows)} 行 {_n(st.area)}㎡，合计 {_money(st.amount)}"
            + ("（有行算不出，合计没写）" if st.amount is None else "") + "。")
    if st.skipped:
        said += "没算进来的：" + "；".join(st.skipped) + "。"
    return path, said


def project_statement(conn, args: dict, ctx=None) -> str:
    """某个月的对账单（这个月发货的、收钱那几批的每一行），交进对话。"""
    path, said = statement_file(conn, args)
    return _file_result(ctx, path, said) if path else said


def project_supply_detail(conn, args: dict, ctx=None) -> str:
    """供货明细表（结算要附的那一份）：给了月份只出那几个月。"""
    from bll import errtext
    from bll.projects import exports as px

    held = _gate(money=True, tail="，没有出供货明细表。")
    if held:
        return held
    view, why = _view(conn, args)
    if view is None:
        return why
    months = [m for m in _texts((args or {}).get("months")) if len(m) == 7] or None
    try:
        path, n = px.supply_detail_xlsx(view, months)
    except OSError as exc:
        return f"供货明细表存不下：{errtext.said(exc)}"
    return _file_result(ctx, path, f"供货明细表 {n} 行。")


def project_settlement_draft(conn, args: dict, ctx=None) -> str:
    """结算审定单草稿：截到 until（含）发出去的、收钱那几批，按规格、单价、版次归，含税 / 不含税 / 税金。"""
    from bll import errtext
    from bll.projects import exports as px

    held = _gate(money=True, tail="，没有出结算审定单。")
    if held:
        return held
    view, why = _view(conn, args)
    if view is None:
        return why
    until = _day((args or {}).get("until"))
    try:
        path, rows, notes = px.settlement_xlsx(view, until)
    except OSError as exc:
        return f"结算审定单存不下：{errtext.said(exc)}"
    amounts = [r.amount for r in rows]
    total = None if any(a is None for a in amounts) else sum(amounts, Decimal(0))
    said = f"结算审定单草稿 {len(rows)} 行，合计 {_money(total)}。"
    if notes:
        said += "没算进来的：" + "；".join(notes[:10]) + "。"
    return _file_result(ctx, path, said)


def project_new_spec_draft(conn, args: dict, ctx=None) -> str:
    """新增规格价格确认书草案：台账里没有的规格每个一行，单价只填用户给的。"""
    from bll import errtext
    from bll.projects import exports as px

    held = _gate(money=True, tail="，没有出草案。")
    if held:
        return held
    view, why = _view(conn, args)
    if view is None:
        return why
    news = view.new_specs()
    if not news:
        return f"项目「{view.project.name}」没有台账里没有的规格。"
    prices = {}
    for it in (args or {}).get("prices") or []:
        if isinstance(it, dict) and _s(it.get("spec")) and _dec(it.get("price")) is not None:
            prices[_s(it.get("spec"))] = _dec(it.get("price"))
    try:
        path = px.new_spec_draft_xlsx(view, news, prices)
    except OSError as exc:
        return f"草案存不下：{errtext.said(exc)}"
    priced = sum(1 for ns in news if ns.said in prices or ns.config in prices)
    return _file_result(ctx, path, f"新增规格价格确认书草案 {len(news)} 个规格，填了单价的 {priced} 个。")


# ---------------------------------------------------------------- 写：项目



def _merged_raw(base: dict, args: dict) -> tuple[dict, str, list[tuple[str, str, str]]]:
    """项目记录 + 这一次给的几格 → (新记录, 名字, [(中文名, 原来, 改成)])。暂估量与设置逐项并，几条一串的整串换。"""
    import copy

    raw = copy.deepcopy(base)
    title = _s(args.get("name"))
    changes: list[tuple[str, str, str]] = []
    zh = FIELD_ZH

    def put(path: tuple, value, label: str):
        node = raw
        for k in path[:-1]:
            node = node.setdefault(k, {})
        before = node.get(path[-1])
        node[path[-1]] = value
        if before != value:
            changes.append((label, _shown(before), _shown(value)))

    for key, field in (("customer", "customer"), ("project_name", "project_name"), ("agreement_no", "contract_no"),
                       ("ledger", "ledger")):
        if key in args and args[key] is not None:
            put((field,), _s(args[key]), zh.get(key, key))
    for key in ("contract_amount", "tax_rate"):
        if key in args and args[key] not in (None, ""):
            put((key,), args[key], zh.get(key, key))
    for key in ("supplements", "extras"):
        if isinstance(args.get(key), list):
            put((key,), args[key], zh.get(key, key))
    if isinstance(args.get("quantities"), dict):
        for spec, qty in args["quantities"].items():
            put(("quantities", str(spec)), qty, f"暂估量「{spec}」")
    for key, sub in (("takeoff_prefixes", "match"), ("project_names", "match")):
        if isinstance(args.get(key), list):
            put((sub, key), _texts(args[key]), zh.get(key, key))
    for key in ("lead_days", "pay_months", "guarantee_pct", "bill_spare"):
        if key in args:
            put(("settings", key), args[key], zh.get(key, key))
    return raw, title, changes


def _shown(value) -> str:
    if value is None or value == "" or value == [] or value == {}:
        return "未提供"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "；".join(_shown(x) for x in value)
    if isinstance(value, dict):
        return "，".join(f"{k} {_shown(v)}" for k, v in value.items())
    return str(value)


def _plan_project(conn, args: dict, create: bool):
    """(项目编号, 新记录, 名字, 读到的那一份, 改动, 原因)。原因非空 = 做不了。"""
    import json

    from bll.projects import store
    from bll.projects.model import KEY_RE, parse_project

    args = args if isinstance(args, dict) else {}
    if create:
        key = _s(args.get("key"))
        if not KEY_RE.fullmatch(key):
            return None, None, "", None, [], "项目编号（key）只许小写字母、数字、_ . -，最多 64 个字。"
        if store.project_row(conn, key) is not None:
            return None, None, "", None, [], f"项目编号「{key}」已经有了。"
        base, old, title = {}, None, ""
    else:
        project, why = store.load_project(conn, _s(args.get("project")))
        if project is None:
            return None, None, "", None, [], why
        key = project.key
        row = store.project_row(conn, key)
        old = row["values_json"] if row else None
        base = json.loads(old or "{}")
        title = project.name
    raw, new_title, changes = _merged_raw(base, args)
    title = new_title or title
    if create and not title:
        return None, None, "", None, [], "参数缺失：name（项目名）"
    try:
        parse_project(key, raw, title=title)
    except ValueError as exc:
        return None, None, "", None, [], str(exc)
    if not create and not changes and not new_title:
        return None, None, "", None, [], "没有要改的。"
    return key, raw, title, old, changes, ""


def precheck_project_create(conn, args: dict) -> str:
    return _gate(money=True) or _plan_project(conn, args, True)[5]


def precheck_project_set(conn, args: dict) -> str:
    return _gate(money=True) or _plan_project(conn, args, False)[5]


def project_create(conn, args: dict) -> str:
    from bll.projects import store

    held = _gate(money=True, tail="，没有建。")
    if held:
        return held
    key, raw, title, _old, _changes, why = _plan_project(conn, args, True)
    if why:
        return f"{why}没有建。"
    try:
        p = store.save_project(conn, key, raw, title=title)
    except ValueError as exc:
        return f"{exc}没有建。"
    return f"项目「{p.name}」建好了（编号 {p.key}）。"


def project_set(conn, args: dict) -> str:
    from bll.projects import store

    held = _gate(money=True, tail="，没有改。")
    if held:
        return held
    key, raw, title, old, changes, why = _plan_project(conn, args, False)
    if why:
        return f"{why}没有改。"
    try:
        p = store.save_project(conn, key, raw, title=title, old=old,
                               field="、".join(c[0] for c in changes[:6]) or "项目名")
    except ValueError as exc:
        return f"{exc}没有改。"
    return f"项目「{p.name}」改好了：" + "；".join(f"{a} {b} 改成 {c}" for a, b, c in changes[:12]) + "。"


def brief_project_create(conn, args: dict, ctx=None):
    from bll.ai.tool_brief import Brief, Row

    args = args if isinstance(args, dict) else {}
    name = _s(args.get("name")) or "未提供"
    money = not _gate(money=True)
    rows = [Row("项目名", name), Row("需方", _s(args.get("customer"))), Row("合同号", _s(args.get("agreement_no")))]
    if money:
        rows.append(Row("合同额", _shown(args.get("contract_amount"))))
    return Brief(f"新建项目「{name}」。", rows=tuple(r for r in rows if r.value), unit="个")


def brief_project_set(conn, args: dict, ctx=None):
    from bll.ai.tool_brief import Brief

    args = args if isinstance(args, dict) else {}
    if conn is None or _gate(money=True):
        return Brief("改项目。", unit="个")
    _key, _raw, title, _old, changes, why = _plan_project(conn, args, False)
    if why:
        return Brief("改项目。", unit="个")
    lines = tuple(f"{a}：{b} 改成 {c}" for a, b, c in changes[:20])
    return Brief(f"改项目「{title}」的 {len(changes)} 项。", lines=lines, unit="个")


# ---------------------------------------------------------------- 写：挂文件夹


def _link_moves(conn, args: dict) -> list[int]:
    """这一次要挂的文件夹里，已经挂在别的项目里的那几个（挪过来 = 改已有的，要弹卡）。"""
    from bll.projects import store

    project, _why = store.load_project(conn, _s((args or {}).get("project")))
    out = []
    for oid in _ids((args or {}).get("order_ids")):
        state, _old = store.batch_of(conn, oid)
        if state is not None and (project is None or state.project != project.key):
            out.append(oid)
    return out


def project_link_asks(conn, args: dict) -> bool:
    """新挂直接做；从别的项目挪过来的弹卡。"""
    return bool(_link_moves(conn, args))


def project_link(conn, args: dict) -> str:
    from bll.projects import link, store

    held = _gate(tail="，没有挂。")
    if held:
        return held
    ids = _ids((args or {}).get("order_ids"))
    if not ids:
        return "参数缺失：order_ids（文件夹编号）"
    project, why = store.load_project(conn, _s((args or {}).get("project")))
    if project is None:
        return why
    out = []
    for oid in ids:
        out.append(link.move(conn, project.key, oid))
    return "\n".join(out)


def precheck_project_link(conn, args: dict) -> str:
    from bll.projects import store

    held = _gate()
    if held:
        return held
    if not _ids((args or {}).get("order_ids")):
        return "参数缺失：order_ids（文件夹编号）"
    return store.load_project(conn, _s((args or {}).get("project")))[1]


def brief_project_link(conn, args: dict, ctx=None):
    from bll.ai.tool_brief import Brief
    from bll.projects import store

    args = args if isinstance(args, dict) else {}
    ids = _ids(args.get("order_ids"))
    project = store.load_project(conn, _s(args.get("project")))[0] if conn is not None else None
    name = project.name if project else (_s(args.get("project")) or "未提供")
    moves = _link_moves(conn, args) if conn is not None else []
    head = f"把 {len(ids)} 个文件夹挂进项目「{name}」" + (f"（其中 {len(moves)} 个从别的项目挪过来）" if moves else "") + "。"
    return Brief(head, lines=tuple(_folder_line(conn, oid) for oid in ids[:20]), unit="个")


def _folder_line(conn, oid: int) -> str:
    from bll.projects import link as lk

    row = lk.order_row(conn, oid) if conn is not None else None
    return lk.folder_said(row) if row is not None else f"文件夹 {oid}（已经不在了）"


def project_unlink(conn, args: dict) -> str:
    from bll.projects import link

    held = _gate(tail="，没有移。")
    if held:
        return held
    ids = _ids((args or {}).get("order_ids"))
    if not ids:
        return "参数缺失：order_ids（文件夹编号）"
    return "\n".join(link.unlink(conn, oid) for oid in ids)


def brief_project_unlink(conn, args: dict, ctx=None):
    from bll.ai.tool_brief import Brief

    ids = _ids((args or {}).get("order_ids") if isinstance(args, dict) else None)
    return Brief(f"把 {len(ids)} 个文件夹移出项目。", lines=tuple(_folder_line(conn, oid) for oid in ids[:20]), unit="个")


# ---------------------------------------------------------------- 写：项目里新建一批（2026-12-14）
#
# 用户 2026-12-14：「助手需要能帮助用户在项目的时间线里新加子项目并且进行文件加工。」时间线最后那张「+」（资源页
# `add_project_batch`）在对话里的那一条：新建一个文件夹（需方照项目、名字照人说的或包名）、挂进这个项目。只新增、
# 只挂新建的那一个，直接做（铁律 2）；文件放进去用 assign_to_order，加工用 convert_file / 订单助手卡。


def _plan_new_batch(conn, args: dict):
    """(项目, 文件夹名, 原因)。"""
    from bll.projects import store, timeline

    if not timeline.can_add():
        return None, "", timeline.CANNOT_ADD_SAID
    project, why = store.load_project(conn, _s((args or {}).get("project")))
    if project is None:
        return None, "", why
    title = _s((args or {}).get("title")) or project.name
    return project, title[:200], ""


def precheck_project_batch_new(conn, args: dict) -> str:
    return _gate() or _plan_new_batch(conn, args)[2]


def project_batch_new(conn, args: dict) -> str:
    from bll.projects import link, store
    from bll.store.order_ops import create_order

    held = _gate(tail="，没有新建。")
    if held:
        return held
    args = args if isinstance(args, dict) else {}
    project, title, why = _plan_new_batch(conn, args)
    if project is None:
        return f"{why}没有新建。"
    try:
        oid, _no = create_order(conn, customer=project.customer, project_name=title,
                                order_date=_s(args.get("order_date")), order_no=_s(args.get("order_no")))
    except ValueError as exc:
        return f"{exc}没有新建。"
    linked = link.link(conn, project.key, oid)
    if store.batch_of(conn, oid)[0] is None:
        return f"已新建一单（文件夹 {oid}），没挂进项目：{linked}"
    return f"已在项目「{project.name}」里新建一批：文件夹 {oid}（{title}）。"


def brief_project_batch_new(conn, args: dict, ctx=None):
    from bll.ai.tool_brief import Brief

    args = args if isinstance(args, dict) else {}
    project = None
    if conn is not None:
        from bll.projects import store

        project = store.load_project(conn, _s(args.get("project")))[0]
    name = project.name if project else (_s(args.get("project")) or "未提供")
    title = _s(args.get("title")) or (project.name if project else "未提供")
    bits = [f"文件夹名「{title}」"]
    if _s(args.get("order_no")):
        bits.append(f"订单号 {_s(args.get('order_no'))}")
    if _s(args.get("order_date")):
        bits.append(f"下单日期 {_s(args.get('order_date'))}")
    return Brief(f"在项目「{name}」里新建一批：" + "，".join(bits) + "。", unit="批")


# ---------------------------------------------------------------- 写：批次与行


def _plan_batch(conn, args: dict):
    """(批次记录, 读到的那一份, [(中文名, 原来, 改成)], 原因)。"""
    from bll.projects import store
    from bll.projects.model import CATEGORIES, CHARGES, Delivery

    args = args if isinstance(args, dict) else {}
    oid = _ids(args.get("order_id"))
    if not oid:
        return None, None, [], "参数缺失：order_id（文件夹编号）"
    state, old = store.batch_of(conn, oid[0])
    if state is None:
        return None, None, [], f"文件夹 {oid[0]} 不在任何项目里。"
    changes = []
    if "order_date" in args:
        raw = args.get("order_date")
        day = _day(raw) if raw not in (None, "") else None
        if raw not in (None, "") and day is None:
            return None, None, [], f"下单日期要写 YYYY-MM-DD，写的是「{raw}」。"
        changes.append(("下单日期", _shown(state.order_date and state.order_date.isoformat()),
                        _shown(day and day.isoformat()) if day else "照包名认"))
        state.order_date = day
    if "category" in args:
        cat = _s(args.get("category"))
        if cat and cat not in CATEGORIES:
            return None, None, [], f"类别只认：{'、'.join(CATEGORIES)}。"
        changes.append(("类别", _shown(state.category) if state.category else "照订单包规则", cat or "照订单包规则"))
        state.category = cat
    if "charge" in args:
        charge = _s(args.get("charge"))
        if charge and charge not in CHARGES:
            return None, None, [], f"收不收钱只认：{'、'.join(CHARGES)}。"
        changes.append(("收不收钱", _shown(state.charge), charge or "待定"))
        state.charge = charge
    if "bill_spare" in args:
        val = args.get("bill_spare")
        val = val if isinstance(val, bool) or val is None else None
        changes.append(("备料算不算钱", "照项目" if state.bill_spare is None else _shown(state.bill_spare),
                        "照项目" if val is None else _shown(val)))
        state.bill_spare = val
    if args.get("delivered_on"):
        day = _day(args.get("delivered_on"))
        if day is None:
            return None, None, [], f"发货日期要写 YYYY-MM-DD，写的是「{args.get('delivered_on')}」。"
        nos = tuple(_texts(args.get("glass_nos")))
        state.deliveries = list(state.deliveries) + [Delivery(day, nos, _s(args.get("note"))[:200])]
        changes.append(("发货", "", f"{day.isoformat()} " + ("、".join(nos) if nos else "剩下的全部")))
    if "separate" in args:
        sep = _texts(args.get("separate"))
        changes.append(("单算的提料单", _shown(state.separate), _shown(sep)))
        state.separate = sep
    if not changes:
        return None, None, [], "没有要改的。"
    return state, old, changes, ""


def precheck_project_batch_set(conn, args: dict) -> str:
    return _gate() or _plan_batch(conn, args)[3]


def apply_batch(conn, args: dict) -> tuple[bool, str]:
    """按这一次的情况改一批（`_plan_batch` 那几格）：(改成没有, 那一句结果)。明言AI 的 `project_batch_set` 与
    订单助手卡上「定待定事项 / 记发货」那几题（人点的那一下就是确认）同用这一份。"""
    from bll.projects import store

    held = _gate(tail="，没有改。")
    if held:
        return False, held
    state, old, changes, why = _plan_batch(conn, args)
    if why:
        return False, f"{why}没有改。"
    try:
        store.save_batch(conn, state, old=old, field="、".join(c[0] for c in changes),
                         old_value="；".join(c[1] for c in changes), new_value="；".join(c[2] for c in changes))
    except ValueError as exc:
        return False, f"{exc}没有改。"
    return True, f"{_folder_line(conn, state.order_id)}：" + "；".join(
        (f"{a} 记上 {c}" if not b else f"{a} {b} 改成 {c}") for a, b, c in changes) + "。"


def project_batch_set(conn, args: dict) -> str:
    return apply_batch(conn, args)[1]


def brief_project_batch_set(conn, args: dict, ctx=None):
    from bll.ai.tool_brief import Brief

    if conn is None:
        return Brief("改一批的记录。", unit="批")
    state, _old, changes, why = _plan_batch(conn, args)
    if why:
        return Brief("改一批的记录。", unit="批")
    return Brief(f"改{_folder_line(conn, state.order_id)}的 {len(changes)} 项。",
                 lines=tuple((f"{a}：记上 {c}" if not b else f"{a}：{b} 改成 {c}") for a, b, c in changes), unit="批")


def _plan_lines(conn, args: dict):
    """(批次记录, 读到的那一份, 这一批, 挑中的行键, 新的人定, 原因)。"""
    from bll.projects import store
    from bll.projects.batches import norm_no
    from bll.projects.model import clean_override

    args = args if isinstance(args, dict) else {}
    oid = _ids(args.get("order_id"))
    if not oid:
        return None, None, None, [], {}, "参数缺失：order_id（文件夹编号）"
    state, old = store.batch_of(conn, oid[0])
    if state is None:
        return None, None, None, [], {}, f"文件夹 {oid[0]} 不在任何项目里。"
    view, why = _view(conn, {"project": state.project})
    if view is None:
        return None, None, None, [], {}, why
    bp = view.batch_of(oid[0])
    if bp is None:
        return None, None, None, [], {}, f"文件夹 {oid[0]} 看不到。"
    wanted = {norm_no(x) for x in _texts(args.get("glass_nos"))}
    # 行键也按归一后的比（订单助手卡上那几题交的是行键，玻璃编号里有小写、全角时原样比对不上）
    keys = [ln.key for ln in bp.lines
            if wanted and (norm_no(ln.glass_no) in wanted or norm_no(ln.key) in wanted)]
    if args.get("all_lines"):
        keys = [ln.key for ln in bp.lines]
    if not keys:
        return None, None, None, [], {}, "参数缺失：glass_nos（这一批里的玻璃编号），或 all_lines。"
    new = {}
    if "spec" in args:
        spec = _s(args.get("spec"))
        if spec and spec not in {s.key for s in view.specs}:
            return None, None, None, [], {}, (f"台账里没有规格「{spec}」，有的是："
                                              + "、".join(s.key for s in view.specs[:30]) + "。")
        new["spec"] = spec
    if "skip" in args:
        new["skip"] = bool(args.get("skip"))
    if isinstance(args.get("extras"), dict):
        names = {x.name for x in view.project.extras}
        bad = [k for k in args["extras"] if k not in names]
        if bad:
            return None, None, None, [], {}, f"项目里没有附加计费「{'、'.join(bad)}」。"
        new["extras"] = {k: bool(v) for k, v in args["extras"].items()}
    if not new:
        return None, None, None, [], {}, "没有要改的：spec（按哪个规格算）、skip（不算）、extras（附加计费开关）给一样。"
    for k in keys:
        merged = dict(state.overrides.get(k, {}))
        for f, v in new.items():
            if f == "extras":
                merged["extras"] = {**merged.get("extras", {}), **v}
            elif v in ("", False):
                merged.pop(f, None)
            else:
                merged[f] = v
        try:
            cleaned = clean_override(merged)
        except ValueError as exc:
            return None, None, None, [], {}, str(exc)
        if cleaned:
            state.overrides[k] = cleaned
        else:
            state.overrides.pop(k, None)
    return state, old, bp, keys, new, ""


def _line_change_said(new: dict) -> str:
    bits = []
    if "spec" in new:
        bits.append(f"按「{new['spec']}」算" if new["spec"] else "规格照程序对")
    if "skip" in new:
        bits.append("不算" if new["skip"] else "照算")
    for k, v in (new.get("extras") or {}).items():
        bits.append(f"{k}{'算' if v else '不算'}")
    return "，".join(bits)


def precheck_project_line_set(conn, args: dict) -> str:
    return _gate() or _plan_lines(conn, args)[5]


def apply_lines(conn, args: dict) -> tuple[bool, str]:
    """按这一次的情况改一批里几行的算法：(改成没有, 那一句结果)。明言AI 的 `project_line_set` 与订单助手卡上
    「按哪个规格算」那一题同用这一份。"""
    from bll.projects import store

    held = _gate(tail="，没有改。")
    if held:
        return False, held
    state, old, bp, keys, new, why = _plan_lines(conn, args)
    if why:
        return False, f"{why}没有改。"
    said = _line_change_said(new)
    try:
        store.save_batch(conn, state, old=old, action="project_line_set", field="、".join(keys[:20]), new_value=said)
    except ValueError as exc:
        return False, f"{exc}没有改。"
    return True, f"{bp.batch.label} 的 {len(keys)} 行改好了：{said}。"


def project_line_set(conn, args: dict) -> str:
    return apply_lines(conn, args)[1]


def brief_project_line_set(conn, args: dict, ctx=None):
    from bll.ai.tool_brief import Brief

    if conn is None:
        return Brief("改一批里几行的算法。", unit="行")
    _state, _old, bp, keys, new, why = _plan_lines(conn, args)
    if why:
        return Brief("改一批里几行的算法。", unit="行")
    lines = []
    for ln in bp.lines:
        if ln.key in keys:
            lines.append(f"{ln.glass_no or ln.seq}：现在{('按「' + ln.spec + '」算') if ln.spec else '没对上规格'}")
    return Brief(f"{bp.batch.label} 的 {len(keys)} 行：{_line_change_said(new)}。", lines=tuple(lines[:30]), unit="行")


# ---------------------------------------------------------------- 只产文件的那一句


def brief_project_file(conn, args: dict, ctx=None):
    """出对账单 / 供货明细表 / 结算审定单 / 新规格草案那一句：哪个项目、哪个月（截到哪天）。"""
    from bll.ai.tool_brief import Brief, Row

    args = args if isinstance(args, dict) else {}
    raw = args.get("project")
    name = _s(raw) if isinstance(raw, str) else ""
    if conn is not None:
        from bll.projects import store

        project = store.load_project(conn, name)[0]
        name = project.name if project else name
    name = name or "这个项目"
    month = _s(args.get("month")) if isinstance(args.get("month"), str) else ""
    until = _s(args.get("until")) if isinstance(args.get("until"), str) else ""
    when = month or (f"截到 {until}" if until else "")
    return Brief(f"出项目「{name}」的表格" + (f"（{when}）" if when else "") + "。",
                 rows=(Row("项目", name), Row("月份", month), Row("截到", until)), unit="份")
