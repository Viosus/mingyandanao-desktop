"""锦绣前程：规则 26（编号一栏写形状与记号）改成用「/」的写法（2026-12-07）。

用户原话：「有一条规则在整理功能里面失守了：编号中要加异形、打孔等信息，用/放在编号后面」；同日问过之后拍板**全部改成「/」**：
`BL-01/异形/3孔2夹/图4/飞边/粘附框`，弯钢半径照旧在编号下一行（规则 33「弯钢玻璃的半径写在编号下面」）。

程序那一半已经写死（`bll/formats/glass_no_marks.py`）：模型交回来的编号不管写「；」还是「/」，程序一律照「形状、孔夹、图号、飞边、
粘附框」重拼成「/」；程序自己读的 Excel 料单从备注列认异形、几个孔、几个门夹、飞边。这一条规则只管告诉模型「哪几样要写」，
写法由程序收口——所以规则里原先「接「；飞边」」「接「；粘附框」」那几句改成「/」，免得规则与产物说的不一样。

改了的只有分隔与例子：
- 「；」→「/」，先后照「形状、孔与门夹、图号、飞边、粘附框」；
- 原来那句「圆形玻璃写「飞边；圆D=3250」」里没有编号（看着是把例子写串了），改成「〈编号〉/圆D=3250」——**要用户看过再写**；
- 加一句孔与门夹、图号的写法（原先只在程序里，规则里没写）；例子里的编号换成〈编号〉，不写某一单的真编号。

**缺省只读**：连公司库、核「眼前生效的还是不是 ver:144（2026-11-05 那一版）、有没有等审的一版」、打印新正文，一个字不写。
`--apply` 才写，要这台电脑登录着有「审核确认」的公司账号（`store.confirm_now` 的闸门；没有就只交成待确认，照实说）。

`patch_snapshot(pages)`：同一份改动套在本机快照的页上（沙箱真跑、回放对比用，不碰公司库）。

用法（先看再写）：
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_glass_no_marks_20261207.py
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_glass_no_marks_20261207.py --apply
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RULE_ID = 26
#: 照着写的那一版（2026-11-05 `rules_widen_20261105` 交的、2026-11-06 生效的）
BASE_VERSION = 144

TITLE = "编号一栏写形状与记号，接在编号后面用「/」隔开"
BODY = """把玻璃的形状和这一片的几样记号写在编号一栏（glass_no），接在编号后面、一律用「/」隔开，照「形状、孔与门夹、图号、飞边、粘附框」的先后排，例「〈编号〉/异形/3孔2夹/图4/飞边/粘附框」：
- 形状：异形、矩形；圆形玻璃写「〈编号〉/圆D=3250」（D=3250 是圆的直径，每块玻璃不同）。
- 孔与门夹：图纸或底单上数得出个数的写「3孔2夹」「3孔」「2夹」，图纸上的图号写「图4」。
- 下料单、图纸上写了这一片有飞边的（「单边飞边」「飞边加涂黑」这类，常写在那一行的备注里），编号后面接「/飞边」，例「〈编号〉/飞边」；没写飞边的那几片编号照写。
- 带副框（粘附框）的那几片——料单「加工图」那一列写着「副框粘接加工图…」、或底单说这几片粘附框 / 粘副框的——编号后面接「/粘附框」，有飞边的排在飞边后面，例「〈编号〉/飞边/粘附框」；不写在编号前面。
- 弯钢半径不接在这一行，照「弯钢玻璃的半径写在编号下面」写在下一行。
依据：原有那一条（圆形玻璃）；2026-10-23 比对组组7（下料单备注写单边飞边的两片，员工合同编号后面写了飞边）；2026-10-27 比对组组8（料单「加工图」那一列每一片都是副框粘接加工图，员工合同编号后面写了粘附框，用户拍板接在后面）；2026-12-07 用户拍板编号后面的记号一律用「/」（原先形状、飞边、粘附框接「；」，孔夹图号接「/」，两套混着用）。"""

SOURCE_TEXT = "有一条规则在整理功能里面失守了：编号中要加异形、打孔等信息，用/放在编号后面（2026-12-07，问过之后拍板全部用「/」）"


def _by() -> str:
    from bll.auth import service

    who = service.shown_name() or "未登录"
    return f"开发机（{who}账号）：编号后面的记号一律用「/」（2026-12-07）"


def plan(conn) -> tuple[bool, str]:
    """(能不能改, 说明)：眼前生效的那一版正是 `BASE_VERSION`、没有等审的一版、没关。"""
    from bll.rules import store

    rule = store.get_rule(conn, RULE_ID)
    if rule is None:
        return False, f"公司库里没有 rule:{RULE_ID}。"
    if rule.closed:
        return False, f"rule:{RULE_ID} 已经关了。"
    if rule.pending is not None:
        return False, f"rule:{RULE_ID} 有一份等审的改法（ver:{rule.pending_version_id}），不盖人家的。"
    if rule.live_version_id != BASE_VERSION:
        return False, f"rule:{RULE_ID} 眼前生效的是 ver:{rule.live_version_id}，照着写的是 ver:{BASE_VERSION}：有人改过，先看过再说。"
    old = len(rule.live.body) if rule.live is not None else 0
    return True, f"rule:{RULE_ID}「{rule.live.title if rule.live else ''}」正文 {old} 字改成 {len(BODY)} 字。"


def apply(conn) -> list[str]:
    from bll.knowledge.model import Page
    from bll.rules import store

    by = _by()
    rule = store.get_rule(conn, RULE_ID)
    live = rule.live
    page = Page(slug=rule.slug, title=TITLE, body=BODY, kind="rule", feature=live.feature, layout=live.layout,
                stage=live.stage, priority=int(live.priority or 2), owner=rule.owner)
    ok, said, ref = store.propose(conn, page, base=f"rule:{RULE_ID}", updated_by=by, source_text=SOURCE_TEXT)
    out = [said]
    if ok and str(ref or "").startswith("ver:"):
        out.append(store.confirm_now(conn, ref, updated_by=by)[1])
    return out


def patch_snapshot(pages: list[dict]) -> list[dict]:
    """同一份改动套在本机快照的页上（沙箱真跑、回放对比用）：rule:26 换标题与正文。不碰公司库。"""
    out = [copy.deepcopy(p) for p in pages]
    for p in out:
        if p.get("id") == f"rule:{RULE_ID}":
            p["title"], p["body"] = TITLE, BODY
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="真写（缺省只读）")
    args = ap.parse_args()
    from bll.store import db

    st = db.connection_status()
    print(f"库：{st.get('database') or st.get('path')}（{'公司云库' if st.get('cloud') else '不是公司云库：' + str(st.get('reason') or '')}）")
    conn = db.connect()
    try:
        ok, said = plan(conn)
        print(("  " if ok else "× ") + said)
        print(f"新标题：{TITLE}")
        print("新正文：")
        print(BODY)
        if not args.apply:
            print("只读：一个字没写。真写带 --apply。")
            return 0
        if not ok:
            print("没写。")
            return 1
        for line in apply(conn):
            print(line)
        from bll.knowledge.sources import refresh_snapshot
        from bll.rules.store import _me

        print(refresh_snapshot(conn, owner=_me())[1])
    finally:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
