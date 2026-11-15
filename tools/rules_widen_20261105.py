"""管合同的规则也管订单、订货明细——公司库里那一半（2026-11-05，用户：「把所有适用于合同的规则都适用于大合同、订单、订货明细」
「能用脚本写公司库。（结）的规则和员工一样。张浩雨的72号规则……如果是张浩雨本人，则留下写入……重复的规则就删掉。」）。

和 `rules_restructure_20261105.py`（要等每一台电脑都升上来才能跑；2026-11-14 没跑过就并进了 `rules_split_20261114.py`）不一样，**这一份今天就能跑**，老版本照旧好用：
- 换版式：勾了几种版式时那一列（`layout`）写的是老版本认得的那一个（各种单据 → 照旧 forms、只管合同 → 照旧 contract），
  整串另存在那一版的参数里（`bll/rules/store._layouts_param`）——老版本照那一列挑，和今天一样；
- 规则 8 那一句 (结)：改成照员工（中空那一行写了结构胶就写，含本厂缺省补的）——程序（`ai_form._struct_mark_items`）也补，
  老版本的程序不补、模型照这句写；
- 规则 30（原件没写铝条，补「折弯铝条」）只换认「写了铝条」的那几个词，参数的键一个不变；
- 删掉张浩雨个人的「加工要求按此顺序」（rule:70）：说的事公司那一条与程序规则（磨边、钢化标、铝条、结构胶的缺省）都管着。

**大合同**本来就照合同的口径挑规则（`bll/knowledge/model.LAYOUT_ALIAS`），不用另写。
等审的那一条（rule:40「编号怎么认（本厂）」，有一份每日合同分析交的改法挂着）**不动**——交一版就把别人那一份顶掉了。

写之前逐条核「眼前生效的那一版还是我照着写的那一版」（版本号对得上、没有等审的），对不上就跳过那一条、说出来。

用法（先看再写）：
    .venv\\Scripts\\python.exe tools\\rules_widen_20261105.py
    .venv\\Scripts\\python.exe tools\\rules_widen_20261105.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BY = "开发机（张浩雨账号）：管合同的规则也管订单、订货明细（2026-11-05）"

#: 换版式的那几条：{编号: 生效的那一版应是第几版}。各种单据 → 合同、订单、对账单、订货明细；合同（+订单）→ 加订单、订货明细
WIDEN = {8: 10, 21: 1, 22: 6, 25: 4, 26: 4, 27: 2, 28: 2, 29: 3, 30: 1, 31: 1, 33: 2, 34: 6, 38: 11, 41: 1,
         66: 1, 67: 1, 69: 1,
         72: 1}   # 72 是张浩雨个人的「输出文件命名规则」：留着（用户：本人写的就留下），文件名由程序照它起（`exports.doc_file_name`）
#: 规则 8 里 (结) 那一句（2026-11-05 用户「(结)的规则和员工一样」，取代 2026-11-01「原件提到结构胶或胶深才写」）
RULE8_OLD = ("中空层原件没写「(结)」、而底单写了用结构胶（「结构胶」「胶深」「结构胶深8mm」这类）的，中空层写成「12Ar(结)」；"
             "底单一个字没提结构胶的不加。")
RULE8_NEW = ("中空层原件没写「(结)」的，加工要求「中空：」那一行写了结构胶（底单写的，或者照本厂缺省补的「黑色结构胶」）就写成"
             "「12Ar(结)」——程序也会补；那一行说了不用结构胶的不加。")
#: 规则 30 认「写了铝条」只认种类（折弯、暖边、间隔条…）：「黑铝」「黑铝条」只是颜色（比对组组11「16A黑铝」，
#: 员工写「中空：黑铝，折弯铝条，黑色结构胶；」）
RULE30_PARAMS = {"detect": ["暖边", "间隔条", "铝框", "折弯", "插角", "连续弯"], "mode": "fill", "name": "铝条",
                 "value": "折弯铝条", "when": "insulated"}
#: 删掉：{编号: (生效的那一版应是第几版, 为什么)}（用户：「重复的规则就删掉」）
DELETE = {70: (10, "张浩雨个人的「加工要求按此顺序」：说的事公司那一条「加工要求规则按此顺序」与程序规则"
                   "（磨边、钢化标、铝条、结构胶的缺省）都管着")}


def _live_no(rule) -> int | None:
    return getattr(rule.live, "no", None) if rule is not None and rule.live is not None else None


def widened(layout: str) -> str:
    """管着合同的那一串，加上订单、订货明细（大合同照合同）。"""
    from bll.knowledge.model import layout_set, norm_layout

    got = layout_set(layout)
    if got is None or "contract" not in got:
        return norm_layout(layout)
    return norm_layout(sorted(got | {"order", "detail"}))


def plan(conn) -> list[tuple[str, int, str, bool]]:
    """[(做什么, 规则编号, 说明, 能不能做)]——能不能做 = 眼前生效的那一版正是照着写的那一版、没有等审的。"""
    from bll.knowledge.model import layout_zh
    from bll.rules import store

    out = []
    for rid, no in WIDEN.items():
        rule = store.get_rule(conn, rid)
        if rule is None or rule.live is None:
            out.append(("换版式", rid, "（跳过：没有这一条 / 没有生效的那一版）", False))
            continue
        old, new = rule.live.layout, widened(rule.live.layout)
        why = []
        if rule.closed:
            why.append("已关")
        if _live_no(rule) != no:
            why.append(f"眼前是第 {_live_no(rule)} 版，照着写的是第 {no} 版")
        if rule.pending is not None:
            why.append("有等审的一版")
        if rid == 8 and RULE8_OLD not in (rule.live.body or ""):
            why.append("(结) 那一句不是照着写的那一句")
        if old == new and rid not in (8, 30):
            why.append("已经管着订单、订货明细")
        also = {8: "；(结) 那一句照员工", 30: "；认「写了铝条」只认种类"}.get(rid, "")
        tail = f"（跳过：{'、'.join(why)}）" if why else ""
        out.append(("换版式", rid, f"「{rule.live.title}」{layout_zh(old)} → {layout_zh(new)}{also}{tail}", not why))
    for rid, (no, why) in DELETE.items():
        rule = store.get_rule(conn, rid)
        ok = rule is not None and _live_no(rule) == no
        out.append(("删掉", rid, why + ("" if ok else f"（跳过：眼前是第 {_live_no(rule)} 版，照着写的是第 {no} 版）"),
                    ok))
    return out


def apply(conn, steps) -> list[str]:
    from bll.knowledge.model import Page
    from bll.rules import store

    said = []
    for what, rid, _why, ok in steps:
        if not ok or what != "换版式":
            continue
        rule = store.get_rule(conn, rid)
        live = rule.live
        extra = {}
        if live.enforce == "program":
            params = dict(RULE30_PARAMS) if rid == 30 else dict(live.params or {})
            extra = {"enforce": "program", "type_code": live.type_code, "params": params}
        body = live.body.replace(RULE8_OLD, RULE8_NEW) if rid == 8 else live.body
        page = Page(slug=rule.slug, title=live.title, body=body, kind="rule", feature=live.feature,
                    layout=widened(live.layout), stage=live.stage, priority=int(live.priority or 2),
                    owner=rule.owner, extra=extra)
        ok2, s, ref = store.propose(conn, page, base=f"rule:{rid}", updated_by=BY)
        said.append(s)
        if ok2 and ref.startswith("ver:"):
            said.append(store.confirm_now(conn, ref, updated_by=BY)[1])
    gone = [f"rule:{rid}" for what, rid, _w, ok in steps if ok and what == "删掉"]
    if gone:
        said.append(store.delete(conn, gone, updated_by=BY))
    return said


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="真写（缺省只读）")
    args = ap.parse_args()
    from bll.store import db

    conn = db.connect()
    try:
        steps = plan(conn)
        for what, rid, why, ok in steps:
            print(f"{'  ' if ok else '× '}{what} rule:{rid} {why}")
        if not args.apply:
            print("只读：一个字没写。真写带 --apply。")
            return 0
        for s in apply(conn, steps):
            print(s)
        from bll.knowledge.sources import refresh_snapshot
        from bll.rules.store import _me

        print(refresh_snapshot(conn, owner=_me())[1])     # 带上登录的这个人自己的规则（不带的话快照里就没有它们）
    finally:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
