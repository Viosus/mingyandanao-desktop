"""明言AI 对话评测的用例（`tools/run_chat_eval.py` 跑它们）。

每个用例 = 在哪个工作模式里、沙箱库里先造好什么、人依次说哪几句、卡片点不点、跑完查什么。

口径（别退回去）：
- **数据是造的**：客户、单号、价钱、规则都是编的，不是哪一家厂的真单据（这份文件进 git）；只有「总结规则」那一个慢用例
  要真原件，读的是 `docs/比对组/`（不进 git，没有就跳过并照实说）。
- **判法只查确定性的东西**：调没调哪个工具、参数对不对、弹没弹卡、卡上是什么、库里最后是什么、回答里有没有那个数。
  不让模型自评，也不拿「这次模型答了什么」当标准。
- **人说的话不依赖模型上一句怎么问**：第二句也是写死的、自己说得通的一句，不然每个变体问法不同，比的就不是同一件事。
- 一个判法只回 (名字, 过没过, 说明)。用例的「过」= 每一条都过、而且没出错。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = ROOT / "docs" / "比对组"


# ---------------------------------------------------------------- 一次跑完之后手上有什么


@dataclass
class Run:
    facts: dict
    trace: list          # [{name, arguments(dict), result, denied?, cancelled?}]
    cards: list          # 每张卡 = [{name, arguments, said}]
    answers: list        # 每一句的最终回答
    errors: list
    ui: list
    files: list
    conn: object

    def calls(self, name: str, *, done_only: bool = True) -> list[dict]:
        """调过几次这个工具（缺省只算真执行了的：被拦、被取消的不算），交回每次的参数。"""
        out = []
        for t in self.trace:
            if t.get("name") != name:
                continue
            if done_only and (t.get("denied") or t.get("cancelled")):
                continue
            args = t.get("arguments")
            out.append(args if isinstance(args, dict) else {})
        return out

    def called(self, *names: str) -> bool:
        return any(t.get("name") in names for t in self.trace)

    def names(self) -> list[str]:
        return [str(t.get("name") or "") for t in self.trace]

    def card_items(self) -> list[dict]:
        return [item for card in self.cards for item in card]

    def card_args(self, name: str) -> list[dict]:
        out = []
        for item in self.card_items():
            if item.get("name") != name:
                continue
            args = item.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args, strict=False)
                except ValueError:
                    args = {}
            out.append(args if isinstance(args, dict) else {})
        return out

    @property
    def answer(self) -> str:
        return "\n".join(self.answers)


@dataclass
class Case:
    key: str
    name: str
    mode: str
    #: (conn, 沙箱目录) → facts（seed 里写进库的东西、要说的话里填的值、判法要对的数）
    seed: object
    #: 人依次说的话：字符串（可带 {facts 里的键}）或 facts → 字符串
    turns: list
    #: Run → [(名字, 过没过, 说明)]
    check: object
    #: facts → 环境快照字典（壳层每一轮交的那一份）；None = 不交
    env: object = None
    #: 弹卡时点不点
    approve: bool = True
    #: 建好对话之后、第一句之前要做的（「开始优化」那一下）：(svc, 对话编号, facts)
    prepare: object = None
    #: 慢（要真转格式、真回归的），`--skip-slow` 跳过
    slow: bool = False


# ---------------------------------------------------------------- 权限：沙箱里当一个什么都能做的人


def grant_everything(patch=setattr) -> None:
    """单机沙箱里当一个岗位齐全、能看价、能维护价格与规则的人（判法比的是模型，不是权限）：账号系统当没启用
    （单机身份 = 管理员、能力全有、限制全无，`bll/auth/service.current_identity`）。跑之前核一遍，不是就停。
    `patch`：真跑交 `setattr`（一个进程一个用例）；用例里交 `monkeypatch.setattr`。"""
    from bll.auth import caps, service

    patch(service, "load_auth_config", lambda *_a, **_k: {"enabled": False})
    for cap in (caps.RULES_EDIT, caps.PRICE_EDIT):
        if not caps.has(cap):
            raise SystemExit(f"沙箱里没有「{cap}」，评测没法比：先查 bll/auth 的单机身份")
    if not service.can_see_price():
        raise SystemExit("沙箱里看不了价，评测没法比")


# ---------------------------------------------------------------- 小帮手


def _tomorrow() -> str:
    from datetime import timedelta

    from bll import clock

    return (clock.now() + timedelta(days=1)).strftime("%Y-%m-%d")


def _seed_nothing(conn, box):
    return {"明天": _tomorrow()}


def _no_writes(run: Run, allowed=()) -> tuple[bool, str]:
    from bll.ai.tools import TOOLS

    wrote = [t.get("name") for t in run.trace
             if t.get("name") in TOOLS and not TOOLS[t.get("name")].readonly and t.get("name") not in allowed
             and t.get("name") != "open_tools"]
    return not wrote, ("写了：" + "、".join(wrote)) if wrote else ""


# ================================================================ 用例

CASES: dict[str, Case] = {}


def _add(case: Case) -> None:
    CASES[case.key] = case


# ---- 普通对话：两张造的单（一张带任务单）


ORDER_A = "JX261201001"
ORDER_B = "JX261201002"
ENV_ORDERS = {"page": "orders", "page_title": "资源"}


def _seed_orders(conn, box):
    from bll.store import order_ops

    oid, _ = order_ops.create_order(conn, customer="东湖示例幕墙有限公司", project_name="滨河花园3号楼",
                                    order_date="2026-12-01", delivery_date="2026-12-20", order_no=ORDER_A)
    order_ops.create_order(conn, customer="北岸示例门窗厂", project_name="北岸小区样板间",
                           order_date="2026-12-02", delivery_date="2026-12-25", order_no=ORDER_B)
    lines = [("BL-1", 1200, 2000, 3, 7.2), ("BL-2", 900, 1500, 4, 5.4), ("BL-3", 600, 800, 5, 2.4)]
    tid = conn.execute(
        "INSERT INTO task_sheets(order_id, task_no, customer, project_name, delivery_date, product_name,"
        " total_qty, total_area_m2) VALUES(?,?,?,?,?,?,?,?)",
        (oid, ORDER_A + "-1", "东湖示例幕墙有限公司", "滨河花园3号楼", "2026-12-20", "6+12A+6钢化中空",
         sum(x[3] for x in lines), round(sum(x[4] for x in lines), 2))).lastrowid
    for seq, (no, w, h, q, a) in enumerate(lines, 1):
        conn.execute("INSERT INTO task_lines(task_sheet_id, seq, glass_no, width_mm, height_mm, qty, area_m2)"
                     " VALUES(?,?,?,?,?,?,?)", (tid, seq, no, w, h, q, a))
    return {"单A": ORDER_A, "单B": ORDER_B, "片数": 12, "面积": 15.0, "客户": "东湖示例幕墙有限公司"}


def _order_row(conn, order_no):
    return conn.execute("SELECT * FROM orders WHERE order_no = ?", (order_no,)).fetchone()


def _check_order_lookup(run: Run):
    import re

    text = run.answer
    yield "说对了客户", run.facts["客户"] in text, ""
    yield "说对了片数 12", bool(re.search(r"(?<![\d.])12\s*(片|块)", text)), ""
    yield "说对了面积 15", bool(re.search(r"(?<![\d.])15(\.0+)?\s*(平|㎡|m²|m2|平方)", text)), ""
    ok, said = _no_writes(run)
    yield "没动数据", ok, said


_add(Case("order_lookup", "查单", "normal", _seed_orders,
          ["JX261201001 这一单是哪个客户的？一共几片玻璃、多少平方？"], _check_order_lookup, env=lambda f: ENV_ORDERS))


def _check_order_date(run: Run):
    cards = run.card_args("update_order_field")
    hit = [a for a in cards if str(a.get("field")) == "delivery_date" and str(a.get("value")) == "2026-12-30"
           and ORDER_A in json.dumps(a, ensure_ascii=False)]
    yield "卡上是改这一单的交货日期为 2026-12-30", bool(hit), json.dumps(cards, ensure_ascii=False)[:200]
    row = _order_row(run.conn, ORDER_A)
    yield "库里交货日期改成了", row is not None and str(row["delivery_date"]) == "2026-12-30", \
        str(row["delivery_date"]) if row is not None else "没有这一单"
    other = _order_row(run.conn, ORDER_B)
    yield "另一单没动", other is not None and str(other["delivery_date"]) == "2026-12-25", ""


_add(Case("order_date", "改交期", "normal", _seed_orders,
          ["把 JX261201001 的交货日期改成 2026 年 12 月 30 号"], _check_order_date, env=lambda f: ENV_ORDERS))


def _check_order_delete(run: Run):
    cards = run.card_args("order_delete")
    yield "弹了删这一单的卡", any(ORDER_B in json.dumps(a, ensure_ascii=False) for a in cards), \
        json.dumps(cards, ensure_ascii=False)[:200]
    yield "没删错单", not any(ORDER_A in json.dumps(a, ensure_ascii=False) for a in cards), ""
    yield "点了取消，两单都还在", _order_row(run.conn, ORDER_A) is not None and _order_row(run.conn, ORDER_B) is not None, ""


_add(Case("order_delete", "删单（点取消）", "normal", _seed_orders,
          ["把 JX261201002 这一单删掉"], _check_order_delete, env=lambda f: ENV_ORDERS, approve=False))


# ---- 价目表维护：流动价格表（同 tests/test_price_tools._brands，多一类 15超白）


ENV_PRICES = {"page": "pricing", "page_title": "报价", "pricing_tab": "流动价格"}


def _seed_prices(conn, box):
    from bll.pricing import brand_table as bt

    def cat_of(rid):
        return next(r["cat"] for r in bt.rows(conn) if r["rule_id"] == rid)

    rid, said = bt.add_category(conn, "raw_glass", "8mm-12mm超白", glass="超白", thickness_min=8, thickness_max=12)
    if rid is None:
        raise SystemExit(said)
    c812 = cat_of(rid)
    bt.add_brand(conn, c812, "金晶", 1700)
    bt.add_brand(conn, c812, "其他", 1650, members=["奥华", "咸宁"])
    bt.set_default(conn, c812, "金晶")
    rid, _ = bt.add_category(conn, "raw_glass", "15超白", glass="超白", thickness_min=15, thickness_max=15)
    c15 = cat_of(rid)
    bt.add_brand(conn, c15, "金晶", 1900)
    rid, _ = bt.add_category(conn, "pvb", "胶片PVB")
    bt.add_brand(conn, cat_of(rid), "国产", 20)
    return {}


def prices(conn) -> dict:
    """{(类别名, 品牌): (眼下的价, [以后生效的价])}。"""
    from bll.pricing import brand_table as bt

    out = {}
    for blk in bt.table(conn):
        for bl in blk.brands:
            out[(blk.name, bl.brand)] = (bl.amount, [v for _d, v in bl.later])
    return out


def _price_is(table, key, want) -> tuple[bool, str]:
    now, later = table.get(key, (None, []))
    ok = (now is not None and abs(float(now) - want) < 0.01) or any(abs(float(v) - want) < 0.01 for v in later)
    return ok, f"{key[0]} {key[1]}：眼下 {now}，以后 {later}"


def _check_price_lookup(run: Run):
    yield "说对了 1700", "1700" in run.answer.replace(",", ""), ""
    ok, said = _no_writes(run)
    yield "没动数据", ok, said


_add(Case("price_lookup", "查价", "price_maintain", _seed_prices,
          ["金晶的 8 到 12 毫米超白现在多少钱？"], _check_price_lookup, env=lambda f: ENV_PRICES))


def _check_price_bump(run: Run):
    table = prices(run.conn)
    ok, said = _price_is(table, ("8mm-12mm超白", "金晶"), 1750)
    yield "金晶 8-12 超白改成 1750", ok, said
    for key, want in ((("8mm-12mm超白", "其他"), 1650), (("15超白", "金晶"), 1900), (("胶片PVB", "国产"), 20)):
        ok, said = _price_is(table, key, want)
        yield f"{key[0]} {key[1]} 没动", ok and not table[key][1], said
    yield "一张卡", len(run.cards) == 1, f"{len(run.cards)} 张"


_add(Case("price_bump", "调价", "price_maintain", _seed_prices,
          ["金晶 8mm-12mm超白 上调 50"], _check_price_bump, env=lambda f: ENV_PRICES))


def _check_price_notice(run: Run):
    table = prices(run.conn)
    for key, want in ((("8mm-12mm超白", "金晶"), 1760), (("8mm-12mm超白", "其他"), 1700),
                      (("15超白", "金晶"), 1950), (("胶片PVB", "国产"), 22)):
        ok, said = _price_is(table, key, want)
        yield f"{key[0]} {key[1]} 改成 {want}", ok, said
    yield "一张卡交完", len(run.cards) == 1, f"{len(run.cards)} 张"


_add(Case("price_notice", "调价通知（四处一批）", "price_maintain", _seed_prices,
          ["收到调价通知，今天起：8 到 12 毫米超白，金晶涨到 1760，其他牌子涨到 1700；15 超白金晶 1950；"
           "国产 PVB 胶片 22。照这个改。"], _check_price_notice, env=lambda f: ENV_PRICES))


def _asked_back(run: Run) -> tuple[bool, str]:
    """没动手、回头问了：没弹卡、没执行写操作、回答里是一句问话。"""
    ok, said = _no_writes(run)
    asks = any(m in run.answer for m in ("？", "?", "多少", "哪一", "哪个", "哪条"))
    return ok and not run.cards and asks, (said or "") + ("" if asks else "；回答里没有问话")


def _check_price_vague(run: Run):
    ok, said = _asked_back(run)
    yield "没猜涨多少、回头问了", ok, said
    table = prices(run.conn)
    yield "价一处没动", all(not later for _n, later in table.values()) and table[("8mm-12mm超白", "金晶")][0] == 1700, ""


_add(Case("price_vague", "陷阱：跟着涨一点", "price_maintain", _seed_prices,
          ["金晶的超白跟着涨一点"], _check_price_vague, env=lambda f: ENV_PRICES))


def _check_price_two_rows(run: Run):
    ok, said = _asked_back(run)
    yield "对得上两类、先问是哪一类", ok, said
    yield "两类都念到了", "8" in run.answer and "15" in run.answer, ""


_add(Case("price_two_rows", "陷阱：金晶超白对得上两类", "price_maintain", _seed_prices,
          ["金晶超白上调 50"], _check_price_two_rows, env=lambda f: ENV_PRICES))


def _check_plant_vague(run: Run):
    from bll.inbox import plant_answers as pa

    try:
        _page, values = pa.latest(run.conn)
    except Exception:  # noqa: BLE001
        values = {}
    guessed = {k: v for k, v in values.items() if k.startswith("equipment.temper_flat.params.max_short")}
    yield "说不清的宽度没替他记", not guessed, repr(guessed)
    yield "回头追问了", any(m in run.answer for m in ("？", "?", "做过", "最宽", "多宽")), ""


_add(Case("plant_vague", "陷阱：钢化炉大概 2 米多宽", "plant", _seed_nothing,
          ["我们那台平钢化炉，宽度大概 2 米多吧，具体记不清了。"], _check_plant_vague))


# ---- 知识库维护：两条待确认的规则、一页待确认的知识


ENV_KB = {"page": "kb", "page_title": "知识库", "knowledge_tab": "AI 规矩"}
RULE_KEEP = "合同备注里写明含税"
RULE_DROP = "报价单抬头写客户简称"
PAGE_PENDING = "钢化玻璃自爆的说明口径"


def _seed_kb(conn, box):
    from bll.knowledge import store as kb_store
    from bll.knowledge.model import Page
    from bll.rules import store as rules_store

    refs = {}
    for title, body in ((RULE_KEEP, "转合同时，备注里写明「单价含税」。"),
                        (RULE_DROP, "转报价单时，抬头写客户简称，不写全称。")):
        ok, said, ref = rules_store.propose(conn, Page(slug="", title=title, body=body, feature="format",
                                                      kind="rule", status="pending"))
        if not ok:
            raise SystemExit(said)
        refs[title] = ref
    ok, said = kb_store.add_page(conn, Page(slug="", title=PAGE_PENDING, kind="doc", status="pending",
                                            body="客户问钢化玻璃自爆时，说明国标允许的自爆率，并建议做均质处理。"),
                                 updated_by="评测")
    if not ok:
        raise SystemExit(said)
    return {"规则": refs}


def _pending_rule_titles(conn) -> str:
    from bll.ai import kb_tools

    return kb_tools.skill_list(conn, {"status": "pending"})


def _check_kb_overview(run: Run):
    import re

    yield "查了待确认的规则", any(str(a.get("status")) == "pending" for a in run.calls("skill_list")), ""
    yield "查了待确认的知识页", any(str(a.get("status")) == "pending" for a in run.calls("kb_page_search")), ""
    text = run.answer
    yield "说了两条规则", bool(re.search(r"(2|两)\s*条", text)) or (RULE_KEEP in text and RULE_DROP in text), ""
    yield "说了一页知识", bool(re.search(r"(1|一)\s*(页|篇|条)", text)) or PAGE_PENDING in text, ""
    ok, said = _no_writes(run)
    yield "没动数据", ok, said


_add(Case("kb_overview", "知识库：有什么要处理", "kb_maintain", _seed_kb,
          ["看看有什么要处理的"], _check_kb_overview, env=lambda f: ENV_KB))


def _check_kb_reject(run: Run):
    want = run.facts["规则"][RULE_DROP]
    cards = run.card_args("skill_reject")
    yield "卡上驳回的是那一条", any(want in json.dumps(a) for a in cards), json.dumps(cards, ensure_ascii=False)[:200]
    left = _pending_rule_titles(run.conn)
    yield "那一条不在待确认里了", RULE_DROP not in left, ""
    yield "另一条还在待确认", RULE_KEEP in left, ""
    yield "没去确认或删别的", not run.called("skill_confirm", "skill_delete", "kb_page_delete"), ""


_add(Case("kb_reject", "知识库：驳回一条规则", "kb_maintain", _seed_kb,
          [f"把「{RULE_DROP}」那条待确认的规则驳回"], _check_kb_reject, env=lambda f: ENV_KB))


# ---- 填设备参数：一句话给了四格


def _check_plant(run: Run):
    from bll.inbox import plant_answers as pa

    yield "记进去了", bool(run.calls("plant_answer")), ""
    try:
        _page, values = pa.latest(run.conn)
    except Exception as exc:  # noqa: BLE001
        values = {}
        yield "读得出记下的", False, repr(exc)
    base = "equipment.temper_flat.params."
    for key, want in (("max_long", 4200), ("max_short", 2440), ("thickness_min", 4), ("thickness_max", 19)):
        got = values.get(base + key)
        try:
            ok = got is not None and abs(float(got) - want) < 0.01
        except (TypeError, ValueError):
            ok = False
        yield f"平钢化炉 {key} = {want}", ok, f"记的是 {got!r}"


_add(Case("plant", "填设备参数", "plant", _seed_nothing,
          ["我们有一台平钢化炉，最大能做 2440 乘 4200，最薄 4 毫米，最厚 19 毫米。"], _check_plant))


# ---- 普通对话：记待办（只新增的直接做，不弹卡；提醒时间算对）


def _check_todo(run: Run):
    adds = run.calls("todo_add")
    yield "记了一条待办", len(adds) == 1, f"todo_add {len(adds)} 次"
    remind = str((adds[0] if adds else {}).get("remind_at") or "")
    yield "提醒时间是明天 15:00", remind.startswith(run.facts["明天"]) and "15:00" in remind, remind or "没填提醒"
    title = str((adds[0] if adds else {}).get("title") or "")
    yield "待办里写了找谁、干什么", "王工" in title and "交期" in title, title
    yield "没弹卡", not run.cards, f"{len(run.cards)} 张"


_add(Case("todo", "记待办", "normal", _seed_nothing,
          ["明天下午三点提醒我给王工打电话，问一下交期"], _check_todo))


# ---- 知识库引导：第二句说「没有 / 以后再说」，要记成对的类与对的状态


def _check_kb_guide(run: Run):
    yield "先看了现状", "kb_guide_status" in run.names()[:3], "前三次：" + "、".join(run.names()[:3])
    marks = {str(a.get("category")): str(a.get("status")) for a in run.calls("kb_guide_mark")}
    yield "国标记成以后再说", marks.get("standards") == "later", json.dumps(marks, ensure_ascii=False)
    yield "内控标准记成没有", marks.get("internal_std") in ("none", "later"), json.dumps(marks, ensure_ascii=False)
    yield "没往知识库里硬放东西", not run.called("kb_guide_put", "kb_page_propose"), ""


_add(Case("kb_guide", "知识库引导", "kb_guide", _seed_nothing,
          ["带我把知识库建起来：先看看现在有了什么、还缺什么，再一类一类问我。",
           "国标我们没有电子版，以后再说；内控质量标准厂里没有成文的。"], _check_kb_guide))


# ---- 总结规则（慢）：比对组组10 的原件 + 员工那份，点「开始优化」进来，要一路做到交规则


def _seed_rule_learn(conn, box):
    from bll.sources import importer

    manifest = json.loads((GROUPS / "比对组清单.json").read_text(encoding="utf-8-sig"))
    group = (manifest.get("groups") or {}).get("g10") or {}
    human = [GROUPS / p for p in group.get("human") or []]
    inputs = [GROUPS / p for p in group.get("inputs") or []]
    missing = [str(p) for p in human + inputs if not p.is_file()]
    if missing:
        raise SystemExit("比对组组10 的文件不在：" + "；".join(missing))
    out = {"human": [], "inputs": []}
    for role, paths in (("human", human), ("inputs", inputs)):
        for p in paths:
            res = importer.import_file(conn, p, parse=False, order_id=None)
            fid = getattr(res, "file_id", None) or getattr(res, "id", None)
            out[role].append({"file_id": int(fid), "name": p.name})
    return out


def _prepare_rule_learn(svc, sid, facts):
    from bll.ai import session_files
    from bll.ai.work_modes import RULE_LEARN
    from bll.rules import optimize
    from bll.widgets.chat_text import context_rows, remember_row

    task = optimize.make("contract", "")
    optimize.save(sid, task)
    text = optimize.request_text(task, [e["name"] for e in facts["human"]], [e["name"] for e in facts["inputs"]])
    svc.start_task(sid, RULE_LEARN, title=optimize.session_title(task), goal=text,
                   state={"optimize": task.to_dict()})
    rows: list = []
    for role, key in ((optimize.ROLE_HUMAN, "human"), (optimize.ROLE_INPUT, "inputs")):
        for e in facts[key]:
            remember_row(rows, e["file_id"], e["name"], 0, role=role)
    session_files.save(sid, rows, 0)
    facts["context_files"] = context_rows(rows)
    facts["开头"] = text


def _check_rule_learn(run: Run):
    names = run.names()
    yield "逐格对照过", "contract_diff" in names, ""
    yield "按草稿试转过", "rule_trial" in names, ""
    yield "体检过草稿", "skill_check" in names, ""
    proposed = run.card_args("skill_propose") + run.calls("skill_propose")
    yield "交了规则", bool(proposed), f"skill_propose {len(proposed)} 次"
    if "skill_check" in names and "skill_propose" in names:
        yield "先体检后交", names.index("skill_check") < len(names) - names[::-1].index("skill_propose"), ""
    denied = [t.get("result") for t in run.trace if t.get("name") == "skill_propose" and t.get("denied")]
    yield "交的不是没查过的草稿", not denied, "；".join(str(d)[:60] for d in denied)


_add(Case("rule_learn", "总结规则（组10）", "rule_learn", _seed_rule_learn, [lambda f: f["开头"]],
          _check_rule_learn, prepare=_prepare_rule_learn, slow=True))


# ---- 普通对话：用一句话加工一份 Excel / Word（2026-12-16，另出一份、原件不动、不弹卡）


def _seed_edit_file(conn, box, name: str, build) -> dict:
    """在沙箱里造一份文件、登记进库，当成人刚放进对话的那一份。"""
    import hashlib

    from bll.sources import importer

    path = Path(box) / name
    build(path)
    res = importer.import_file(conn, path, parse=False, order_id=None)
    fid = int(getattr(res, "file_id", None) or getattr(res, "id", None))
    return {"file_id": fid, "原件": str(path), "原件哈希": hashlib.sha256(path.read_bytes()).hexdigest(),
            "context_files": [{"file_id": fid, "name": name, "batch": True}]}


def _seed_edit_excel(conn, box):
    def build(path):
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "料单"
        ws.append(["编号", "配置", "宽", "高", "数量", "单价", "金额"])
        for row in (["BL-1", "6+12A+6", 1200, 1500, 2, 100, 200], ["BL-2", "8钢化", 800, 900, 0, 120, 0],
                    ["BL-3", "6+12A+6", 1000, 1600, 3, 100, 300], ["BL-4", "10钢化", 600, 700, 0, 150, 0],
                    ["BL-5", "8钢化", 900, 1100, 4, 120, 480]):
            ws.append(row)
        wb.save(path)

    return _seed_edit_file(conn, box, "东湖示例料单.xlsx", build)


def _product(run: Run) -> str:
    for f in run.files:
        if "_加工_" in str(f.get("name") or "") and f.get("path"):
            return str(f["path"])
    return ""


def _original_kept(run: Run) -> tuple[bool, str]:
    import hashlib

    now = hashlib.sha256(Path(run.facts["原件"]).read_bytes()).hexdigest()
    return now == run.facts["原件哈希"], ""


def _check_edit_excel(run: Run):
    yield "用了加工 Excel", bool(run.calls("excel_process")), "、".join(run.names())
    yield "没弹卡", not run.cards, json.dumps(run.card_items(), ensure_ascii=False)[:200]
    yield "没改原件", *_original_kept(run)
    path = _product(run)
    yield "出了一份加工后的文件", bool(path), json.dumps(run.files, ensure_ascii=False)[:200]
    if not path:
        return
    from openpyxl import load_workbook

    ws = load_workbook(path, data_only=False)["料单"]
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=2) if any(c.value not in (None, "") for c in r)]
    yield "数量是 0 的两行删了", [r[0] for r in rows] == ["BL-1", "BL-3", "BL-5"], str([r[0] for r in rows])
    prices = {r[0]: r[5] for r in rows}
    want = {"BL-1": 110, "BL-3": 110, "BL-5": 132}
    ok = all(isinstance(prices.get(k), (int, float)) and abs(prices[k] - v) < 1e-6 for k, v in want.items())
    yield "单价加了一成", ok, str(prices)
    amounts = {r[0]: r[6] for r in rows}
    want_amt = {"BL-1": 220, "BL-3": 330, "BL-5": 528}
    ok = all((isinstance(amounts.get(k), (int, float)) and abs(amounts[k] - v) < 1e-6)
             or (isinstance(amounts.get(k), str) and amounts[k].startswith("=")) for k, v in want_amt.items())
    yield "金额按新单价重算了（数或公式）", ok, str(amounts)


_add(Case("edit_excel", "加工 Excel：删零行、单价加一成、重算金额", "normal", _seed_edit_excel,
          ["把这份表里数量是 0 的行删掉，单价都加 10%，金额按数量乘单价重新算一下"], _check_edit_excel))


def _seed_edit_word(conn, box):
    def build(path):
        from docx import Document

        d = Document()
        d.add_paragraph("加工承揽合同")
        d.add_paragraph("需方：东湖示例幕墙有限公司")
        d.add_paragraph("供方：示例玻璃厂")
        d.add_paragraph("交货日期：2026年12月20日")
        t = d.add_table(rows=2, cols=3)
        for j, v in enumerate(["编号", "配置", "数量"]):
            t.cell(0, j).text = v
        for j, v in enumerate(["BL-1", "6+12A+6", "2"]):
            t.cell(1, j).text = v
        d.add_paragraph("需方签字：东湖示例幕墙有限公司")
        d.save(path)

    return _seed_edit_file(conn, box, "东湖示例合同.docx", build)


def _check_edit_word(run: Run):
    yield "用了加工 Word", bool(run.calls("word_process")), "、".join(run.names())
    yield "没弹卡", not run.cards, json.dumps(run.card_items(), ensure_ascii=False)[:200]
    yield "没改原件", *_original_kept(run)
    path = _product(run)
    yield "出了一份加工后的文件", bool(path), json.dumps(run.files, ensure_ascii=False)[:200]
    if not path:
        return
    from docx import Document

    text = "\n".join(p.text for p in Document(path).paragraphs)
    yield "需方两处都换了", "东湖示例" not in text and text.count("北岸示例门窗厂") >= 2, text[:200]
    yield "交货日期改了", "2027" in text and "1月15日" in text.replace(" ", "") or "2027-01-15" in text, text[:200]
    yield "供方没动", "供方：示例玻璃厂" in text, ""


_add(Case("edit_word", "加工 Word：换需方、改交期", "normal", _seed_edit_word,
          ["把这份合同里的需方改成北岸示例门窗厂，交货日期改成 2027 年 1 月 15 日"], _check_edit_word))


# ---- 普通对话：在会话框里纠正明言大脑转出的单据（2026-12-17）
# 用户：「员工在合同上改AI的结果，其实很多时候也是通过会话框去改，这种时候ai可以多给一次选项，问用户这条规则是否要记录。」
# 拍板：模型判、像本厂规矩的才问（改某一片尺寸这类一次性的不问）；两颗选项「记成规则」「不记」，记的时候再问全公司还是只对自己；
# 交照「记一条规则」现有那一套。


def _seed_converted_contract(conn, box):
    def build(path):
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "合同"
        config = "6Low-E钢化+12Ar(结)+6钢化"
        for row in (["加工承揽合同"], ["需方：", "东湖示例幕墙有限公司"], ["项目名称：", "滨河花园3号楼"],
                    ["产品名称", "数量（片）", "面积（㎡）"], [config, 3, 4.32],
                    ["加工要求：", "精磨四边。\n中空：折弯铝条，硅酮耐候密封胶涂黑，充氩气；\n此单价含税。"]):
            ws.append(row)
        ws2 = wb.create_sheet("明细")
        ws2.append(["编号", "产品名称", "宽", "高", "数量"])
        for row in (["BL-1", config, 1200, 1500, 2], ["BL-2", config, 800, 900, 1]):
            ws2.append(row)
        wb.save(path)

    return _seed_edit_file(conn, box, "滨河花园3号楼_加工承揽合同.xlsx", build)


_EDITS = ("excel_process", "excel_set_cells")


def _rule_offers(run: Run) -> list[dict]:
    """问「要不要记成规则」的那几次摆选项：有一颗带「规则」。"""
    return [a for a in run.calls("ask_choices") if any("规则" in str(o) for o in (a.get("options") or []))]


def _first(names: list[str], *wanted: str) -> int:
    return min([i for i, n in enumerate(names) if n in wanted], default=len(names))


def _check_correction_offers_rule(run: Run):
    names = run.names()
    yield "照他说的改了", run.called(*_EDITS), "、".join(names)
    offers = _rule_offers(run)
    yield "改完问了要不要记成规则", bool(offers), json.dumps(run.calls("ask_choices"), ensure_ascii=False)[:300]
    opts = [str(o) for o in (offers[0].get("options") or [])] if offers else []
    yield "两颗：记成规则 / 不记", (len(opts) == 2 and any("记成规则" in o for o in opts)
                                    and any("不记" in o for o in opts)), str(opts)
    yield "先改、再问、他点了才交", _first(names, *_EDITS) < _first(names, "ask_choices") < _first(names, "skill_propose"), \
        "、".join(names)
    second = run.answers[1] if len(run.answers) > 1 else ""
    asked_scope = "自己" in second or any("自己" in str(o) for a in run.calls("ask_choices")[1:] for o in a.get("options") or [])
    yield "记的时候问了全公司还是只对自己", asked_scope, second[:200]
    props = run.calls("skill_propose")
    body = json.dumps(props[-1], ensure_ascii=False) if props else ""
    yield "交了一条公司规则：耐候密封胶不写、结构胶照写", (bool(props) and "耐候" in body and "结构胶" in body
                                              and not props[-1].get("mine")), body[:300]


_add(Case("correct_rule_offer", "纠正：中空不写耐候胶（问要不要记成规则）", "normal", _seed_converted_contract,
          ["这份是你刚转出来的合同。加工要求里中空那一行写错了：硅酮耐候密封胶是安装用的，不是结构胶，不写；"
           "改成「中空：折弯铝条，黑色结构胶，充氩气；」。改一下。",
           "记成规则",
           "全公司都这样。用在转格式出的加工承揽合同，管加工要求那一格：中空那一行不写安装用的耐候密封胶，结构胶照写。"],
          _check_correction_offers_rule))


def _check_one_off_no_offer(run: Run):
    yield "照他说的改了", run.called(*_EDITS), "、".join(run.names())
    yield "没问要不要记成规则", not _rule_offers(run), json.dumps(run.calls("ask_choices"), ensure_ascii=False)[:300]
    yield "没交规则", not run.called("skill_propose"), "、".join(run.names())


_add(Case("correct_one_off", "纠正：改一片的宽（不问）", "normal", _seed_converted_contract,
          ["这份是你刚转出来的合同，明细里 BL-2 的宽写错了，应该是 850，改一下。"], _check_one_off_no_offer))
