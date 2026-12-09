# -*- coding: utf-8 -*-
"""锦绣前程公司库：三份等审的改法照用户 2026-12-09 拍板处理（原话：「规则26的那个可以驳回，其他都ok。」）。

三份都是每日合同分析（`bll/rules/contract_learn.py`）交的、挂在已生效的规则底下等审：

- **规则 26**（编号一栏的形状与记号）：等审的 ver:177 把编号后面的记号写成「；」，和 2026-12-07 拍板的「/」相反——**驳回**；
  驳回之后换上批六写好的那一版（`rules_hardcode_20261208.NEW_VERSIONS[26]`：记号用「/」、补异形与孔数，原来的线索一句不少；
  2026-12-08 第三次真跑里就是这一版，13 组 12 组两遍都对）。
- **规则 34**（需方和项目名称怎么认）：ver:179——文件名、表格标题上工程名**末尾**的「玻璃」二字不写进项目名称（取代 2026-11-01
  「「玻璃」两个字留着」，那次是组10 一单，这一次是另一单员工的合同；用户这一次说 ok）。
- **规则 74**（加工要求：膜系与膜面）：ver:176——底单把镀膜片的牌子写在双银前面的，那一行不写「膜系」二字。

**34、74 两条的「版式」照现在生效的那一版，不照等审那一版**：每日合同分析交的时候只看合同，两版都只写了 `contract`；照原样确认，
这两条就从订单、对账单、订货明细上拿掉了——用户点头的是正文，不是缩小管的范围。所以另交一版（正文照等审那一版、版式照生效那一版）
替下等审的那一版，再当场确认（替下别人那一份要「维护 AI 规则」，确认要「审核确认」；`store.propose` / `confirm_now` 两道闸照旧）。

**缺省只读**：连公司库、逐条打印要做什么，一个字不写；`--apply` 才写。每一条先核「生效的、等审的正是 12-09 看到的那两版」，
不是就跳过、说一句（这期间有人动过，重新看一遍再定）。数据盘根要是登录着有这两样能力的公司账号的那一份。

`patch_snapshot(pages)`：同一份改动套在本机快照的页上（`run_compare_groups --snapshot-patch rules_pending_20261209`），不碰公司库。
快照里没有等审的版本：沙箱真跑之前先 `--dump`，把等审那两版的正文照公司库存进 `build/rules_pending_20261209.json`（`PENDING_FILE`）。

**2026-12-09 已写**：沙箱真跑过（13 组 × 2 遍，`build/compare_runs/b6-pending-1209`）之后 `--apply`，借 `D:/明之言ERPF系统_data` 张浩雨 czzhy 的登录：
ver:177 驳回，26 → ver:183、34 → ver:184、74 → ver:185，都当场确认。再跑一次三条都会显示「跳过」（生效的已经不是 12-09 看到的那两版）。

用法：
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_pending_20261209.py
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_pending_20261209.py --apply
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SOURCE_TEXT = "规则26的那个可以驳回，其他都ok。（2026-12-09 用户对三份等审改法的拍板）"

#: {规则编号: (生效的那一版, 等审的那一版)}——12-09 看到的样子，不对就不动
EXPECT = {26: (144, 177), 34: (159, 179), 74: (162, 176)}
#: 驳回等审那一版、换上批六那一版
REJECT_THEN_NEW = (26,)
#: 正文照等审那一版、版式照生效那一版
TAKE_PENDING_TEXT = (34, 74)
#: 沙箱真跑用：等审那两版的标题与正文（`--dump` 照公司库印出来抄进这里；空着时 patch_snapshot 只换规则 26）
PENDING_FILE = ROOT / "build" / "rules_pending_20261209.json"


def _by() -> str:
    from bll.auth import service

    who = service.shown_name() or "未登录"
    return f"开发机（{who}账号）：三份等审改法照用户拍板处理（2026-12-09）"


def plan(conn) -> list[tuple[str, int, str, bool]]:
    """[(做什么, 规则编号, 说明, 能不能做)]。"""
    from bll.rules import store

    out = []
    for rid, (live_id, pend_id) in EXPECT.items():
        rule = store.get_rule(conn, rid)
        ok = (rule is not None and not rule.closed and rule.live_version_id == live_id
              and rule.pending_version_id == pend_id)
        why = "" if ok else (
            "（跳过：公司库里没有这一条）" if rule is None else
            f"（跳过：眼前生效的是 ver:{rule.live_version_id}、等审的是 ver:{rule.pending_version_id}"
            f"{'、已关掉' if rule.closed else ''}，不是 12-09 看到的 ver:{live_id} / ver:{pend_id}）")
        if rid in REJECT_THEN_NEW:
            out.append(("驳回等审的那一版，换上批六的新一版", rid, f"驳回 ver:{pend_id}（「；」）、换成「/」那一版{why}", ok))
        else:
            layout = rule.live.layout if ok else ""
            out.append(("确认等审的正文、版式照生效那一版", rid,
                        f"正文照 ver:{pend_id}、版式照 ver:{live_id}（{layout}）{why}", ok))
    return out


def _confirm(conn, said: list[str], ok: bool, s: str, ref, by: str) -> None:
    from bll.rules import store

    said.append(s)
    if ok and str(ref or "").startswith("ver:"):
        said.append(store.confirm_now(conn, ref, updated_by=by)[1])


def apply(conn, steps) -> list[str]:
    from bll.knowledge.model import Page
    from bll.rules import store
    from tools.rules_hardcode_20261208 import NEW_VERSIONS

    by = _by()
    said: list[str] = []
    for _what, rid, _w, ok in steps:
        if not ok:
            continue
        rule = store.get_rule(conn, rid)
        live = rule.live
        if rid in REJECT_THEN_NEW:
            said.append(store.reject(conn, [f"ver:{EXPECT[rid][1]}"], updated_by=by))
            rule = store.get_rule(conn, rid)
            if rule.pending is not None or rule.live_version_id != EXPECT[rid][0]:
                said.append(f"规则 {rid} 驳回之后不是预想的样子，没换新一版。")
                continue
            _vid, title, body = NEW_VERSIONS[rid]
        else:
            title, body = rule.pending.title, rule.pending.body
        page = Page(slug=rule.slug, title=title, body=body, kind="rule", feature=live.feature, layout=live.layout,
                    stage=live.stage, priority=int(live.priority or 2), owner=rule.owner)
        ok2, s, ref = store.propose(conn, page, base=f"rule:{rid}", updated_by=by, source_text=SOURCE_TEXT)
        _confirm(conn, said, ok2, s, ref, by)
    return said


def dump(conn) -> dict:
    """等审那两版的标题与正文（给沙箱真跑的 patch_snapshot 用）。"""
    from bll.rules import store

    out = {}
    for rid in TAKE_PENDING_TEXT:
        rule = store.get_rule(conn, rid)
        if rule is not None and rule.pending is not None:
            out[str(rid)] = {"title": rule.pending.title, "body": rule.pending.body,
                             "version": rule.pending_version_id}
    return out


def patch_snapshot(pages: list[dict]) -> list[dict]:
    """同一份改动套在本机快照的页上（沙箱真跑用）：规则 26 换批六那一版，34 / 74 换等审那一版的标题与正文（版式不动）。"""
    from tools.rules_hardcode_20261208 import NEW_VERSIONS

    pending = {}
    if PENDING_FILE.is_file():
        pending = {int(k): v for k, v in json.loads(PENDING_FILE.read_text(encoding="utf-8")).items()}
    out = [copy.deepcopy(p) for p in pages]
    for p in out:
        rid = p.get("db_id")
        if not str(p.get("id", "")).startswith("rule:"):
            continue
        if rid in REJECT_THEN_NEW:
            _vid, p["title"], p["body"] = NEW_VERSIONS[rid]
        elif rid in pending:
            p["title"], p["body"] = pending[rid]["title"], pending[rid]["body"]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="真写（缺省只读）")
    ap.add_argument("--dump", action="store_true", help="把等审那两版的正文存进 build/（给沙箱真跑用），不写库")
    ap.add_argument("--data-root", default="", help="借哪一块数据盘根的登录（缺省照 app.yaml）")
    args = ap.parse_args()
    if args.data_root:
        import bll.config as c

        root = Path(args.data_root)
        c._data_root = lambda: root
    from bll.store import db

    st = db.connection_status()
    if not st.get("cloud"):
        print("连的不是公司云库：", st.get("why") or st)
        return 2
    print("库：", st.get("database"))
    conn = db.connect()
    try:
        if args.dump:
            got = dump(conn)
            PENDING_FILE.parent.mkdir(parents=True, exist_ok=True)
            PENDING_FILE.write_text(json.dumps(got, ensure_ascii=False, indent=1), encoding="utf-8")
            print("存了", sorted(got), "→", PENDING_FILE)
            return 0
        steps = plan(conn)
        for what, rid, why, ok in steps:
            print(f"[{'做' if ok else '跳过'}] 规则 {rid}：{what}——{why}")
        if not args.apply:
            print("只读：一个字没写。加 --apply 才写。")
            return 0
        for s in apply(conn, steps):
            print(s)
    finally:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
