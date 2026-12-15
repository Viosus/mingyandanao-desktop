"""订单助手：拼成一张卡（2026-12-09）。电脑版卡片（`ui/widgets/order_assist_card.py`）与环境快照（`bll/agent/env.py`）都读它。

卡 = 头一行（客户 · 项目 · 订单号）+ 阶段条亮第几格 + 这一单此刻的样子那一行（数据）+ 开场一句（模型的，核过）
+ 各组几项（每项几个能点的值，推荐那个标出来）+ 世上没有的玻璃 + 要核一下的 + 底下几颗动作键。零 Qt、不连库。

2026-12-14 挂在项目里的一批另拼一张（`project_flow.build`）：`project` 是项目编号、`steps` 是那五格的名字
（阶段条照它画；空 = 原先那六格 `text.STEPS`）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.order_assist import items as items_mod
from bll.order_assist import stage as st
from bll.order_assist import text as T


@dataclass
class Card:
    order_id: int
    head: str = ""
    stage: str = st.READING
    step: int = 0
    state_line: str = ""
    opening: str = ""
    items: list = field(default_factory=list)       # list[items.Item]
    glass: list = field(default_factory=list)       # 世上没有的玻璃（只看）
    checks: list = field(default_factory=list)      # 要核一下的（只看）
    actions: tuple = ()
    attention: bool = False                         # 有事要办（自动打开 / 挂红点按它）
    steps: tuple = ()                               # 阶段条那几格的名字；空 = `text.STEPS`
    project: str = ""                               # 挂在项目里的一批：项目编号（`project_flow`）

    def groups(self) -> list[tuple[str, list]]:
        """[(组名, 这一组的几项)]，空组不交；世上没有的玻璃算在「要向客户要的」里（卡片自己摆那几行）。"""
        out = []
        for g in T.GROUPS:
            got = [it for it in self.items if it.group == g]
            if got or (g == T.GROUP_ASK and self.glass):
                out.append((g, got))
        return out


def head_of(res) -> str:
    from bll.store.order_ops import order_no_text

    o = (res.order or {}) if res is not None else {}
    bits = [b for b in (str(o.get("customer") or "").strip(), str(o.get("project_name") or "").strip()) if b]
    no = order_no_text(o) if o else ""
    if no and no != T.NOT_PROVIDED:
        bits.append(no)
    return " · ".join(bits) or T.NOT_PROVIDED


def _state_line(stage: str, res, facts: st.FolderFacts) -> str:
    if stage == st.GAPS:
        try:
            return res.headline()
        except Exception:  # noqa: BLE001
            return ""
    if stage == st.SETTLED:
        return T.SETTLED
    if stage == st.NEED_CONTRACT:
        if facts.draft in (st.DRAFT_QUEUED, st.DRAFT_RUNNING):
            return T.FILLING
        if facts.draft == st.DRAFT_FAILED:
            return T.FILL_FAILED.format(why=facts.draft_why or T.NOT_PROVIDED)
        return T.SETTLED
    if stage == st.NEED_FINAL:
        return T.blanks_line(facts.preview_blanks)
    if stage == st.READY_ERP:
        return T.FINAL_HERE.format(n=len(res.final_files))
    if stage == st.DONE and res is not None:
        if facts.erp_status == "done":
            return T.PUSHED.format(no=facts.erp_order_no or facts.order_no or T.NOT_PROVIDED)
        if facts.order_no:
            return T.HAS_ORDER_NO.format(no=facts.order_no)
        if res.final_files:
            return T.FINAL_HERE.format(n=len(res.final_files))
    return ""


def build(res, facts: st.FolderFacts, *, history: dict | None = None, advice=None) -> Card:
    """一份审单详情的结论 + 文件夹的几样事实 → 一张卡。推荐（`advise.Advice`）给了就标上。"""
    from bll.order_assist import advise as adv

    stage = st.compute(res, facts)
    card = Card(order_id=int(facts.order_id), head=head_of(res), stage=stage, step=st.step_index(stage, res, facts))
    if stage == st.READING:
        return card
    card.state_line = _state_line(stage, res, facts)
    if stage == st.GAPS:
        card.items = adv.apply(items_mod.collect(res, history=history), advice)
        card.glass = items_mod.glass_lines(res)
        if advice is not None:
            card.opening = advice.opening
    if stage not in (st.NO_FILES, st.DONE):
        card.checks = items_mod.check_lines(res)
    ask_customer = any(it.group == T.GROUP_ASK for it in card.items) or bool(card.glass)
    card.actions = st.actions(stage, facts, ask_customer=ask_customer)
    card.attention = st.wants_attention(stage, facts)
    if not card.attention:
        # 「录进 ERP」读完 ERP、等着一项一项问（2026-12-13，`erp_ask`）：录过的单又点了「录进 ERP」也算有事要办——
        # 不然卡片藏着、那几题摆不出来
        from bll.order_assist import erp_ask

        card.attention = erp_ask.active(card.order_id) is not None or erp_ask.reading(card.order_id)
    return card


#: 合同预览表体一格是哪一列（`doc_preview._ITEM_ROLES`）→ 名字
_ROLE_ZH = {"glass_no": "编号", "height": "高", "width": "宽", "qty": "数量", "unit_price": "单价", "amount": "金额"}


def _left_label(sheet, r: int, c: int) -> str:
    """这一格左边同一行最近那一格印着的字（模板上的标签，「交货时间：」去掉冒号）。"""
    for cc in range(c - 1, -1, -1):
        cell = sheet.cells.get((r, cc))
        text = str(getattr(cell, "text", "") or "").strip() if cell is not None else ""
        if text and not getattr(cell, "kind", ""):
            return text.rstrip("：: ").strip()
    return ""


def blank_names(preview) -> list[str]:
    """合同预览上空着、人能填的那几格叫什么（数据）：表体的写「编号 列名」，别的写左边印着的标签。没有回空表。"""
    if preview is None or not getattr(preview, "ok", False):
        return []
    out: list[str] = []
    for sheet in getattr(preview, "sheets", None) or ():
        for (r, c), cell in sorted((getattr(sheet, "cells", None) or {}).items()):
            if not getattr(cell, "blank", False):
                continue
            if cell.kind == "item":
                ref = str(cell.ref or "").split(":", 1)[-1].split("#", 1)[0].strip()
                name = f"{ref} {_ROLE_ZH.get(cell.role, cell.role)}".strip()
            else:
                name = _left_label(sheet, r, c) or str(cell.key or "")
            if name and name not in out:
                out.append(name)
    return out


def env_payload(card: Card | None, batch=None) -> dict:
    """给环境快照的那一份（只交名字、状态、推荐的值与理由，不交证据原句）。没有卡回 {}。
    挂在项目里的一批（`card.project`）交项目那一份（`project_flow.env_part(batch)`）。"""
    if card is None or card.stage in (st.READING,):
        return {}
    if card.project:
        from bll.order_assist import project_flow

        return {"order_id": card.order_id, "stage": card.stage, "state": card.state_line,
                "project": project_flow.env_part(batch), "checks": list(card.checks)}
    rows = []
    for it in card.items:
        rec = it.recommended
        rows.append({"key": it.key, "label": it.label, "group": it.group, "status": it.status,
                     "value": it.value, "recommended": rec.value if rec else "", "why": rec.why if rec else ""})
    return {"order_id": card.order_id, "stage": card.stage, "state": card.state_line, "items": rows,
            "glass": list(card.glass), "checks": list(card.checks),
            "next": [T.ACTION_NAMES.get(a, a) for a in card.actions if a != "copy_ask"]}
