# -*- coding: utf-8 -*-
"""锦绣前程公司库：规则 73（jx-product-config-style「玻璃配置（产品名称）的本厂写法」）里「黑色铝条」那半句改清楚写在哪儿。

**2026-12-17 已写**：用户看过计划点头（「写」），借 `D:/明之言ERPF系统_data` 的登录 `--apply`：规则 73 生效的 ver:188 出新一版、当场确认，
核对新半句 1 处、旧半句 0 处。

原因（2026-12-17 比对组组5 真跑）：规则里原来的半句是「「黑色铝条」写「黑铝」」，模型把只在备注 / 说明里写着的黑色铝条
照字面写进了几种中空配置的产品名称（员工那份写在加工要求里），配置名那道闸把整个名字退回原件写法、「弯」跟着丢了。
沙箱里照这样改过快照真跑组5（`build/compare_runs/20261217_232530-once`），GS-03 那批全对，只剩标准里早记着的门1～门4 层序不稳。
用户 2026-12-17 定「两处都改」（拍板记在 `docs/claude/拍板/阶段-02-格式.md` 末尾；程序那一处另改）。

改法：只换那半句，正文其余一字不动——

    旧：「黑色铝条」写「黑铝」（程序也照「产品名称的本厂写法」那一条改）。
    新：原件那一种配置里写了「黑色铝条」的，产品名称里写「黑铝」（程序也照「产品名称的本厂写法」那一条改）；
        只在备注、图上、说明里写了黑色铝条的，写进加工要求的中空那一行，产品名称不写。

**缺省只读**：连公司库、核规则 73 现在生效的那一版正文里恰好有一处旧半句（没有、有两处、规则已停用都停下说清，不写），
打印要做的事；`--apply` 才写成这条规则的新一版并当场确认。

`patch_snapshot(pages)`：同一处改动套在规则快照页上（`run_compare_groups --snapshot-patch rules_black_spacer_20261217`），不碰公司库。

用法：
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_black_spacer_20261217.py            # 只读
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_black_spacer_20261217.py --apply    # 写
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RULE_ID = 73
SLUG = "jx-product-config-style"
OLD = "「黑色铝条」写「黑铝」（程序也照「产品名称的本厂写法」那一条改）。"
NEW = ("原件那一种配置里写了「黑色铝条」的，产品名称里写「黑铝」（程序也照「产品名称的本厂写法」那一条改）；"
       "只在备注、图上、说明里写了黑色铝条的，写进加工要求的中空那一行，产品名称不写。")
SOURCE_TEXT = "两处都改。（2026-12-17 用户对组5 黑铝两处的拍板）"


def _by() -> str:
    from bll.auth import service

    who = service.shown_name() or "未登录"
    return f"开发机（{who}账号）：规则 73 黑色铝条写在哪儿改清楚（2026-12-17）"


def plan(conn) -> tuple[bool, str]:
    """(能不能做, 说明)。"""
    from bll.rules import store

    rule = store.get_rule(conn, RULE_ID)
    if rule is None:
        return False, f"公司库里没有规则 {RULE_ID}。"
    if rule.closed:
        return False, f"规则 {RULE_ID} 已停用。"
    if rule.live is None:
        return False, f"规则 {RULE_ID} 现在没有生效的一版。"
    n = (rule.live.body or "").count(OLD)
    if n != 1:
        return False, f"规则 {RULE_ID} 生效的 ver:{rule.live_version_id} 正文里旧半句出现 {n} 次，要恰好 1 次。"
    return True, (f"规则 {RULE_ID}「{rule.live.title}」（ver:{rule.live_version_id}）：\n"
                  f"  旧：{OLD}\n  新：{NEW}")


def apply(conn) -> list[str]:
    from bll.knowledge.model import Page
    from bll.rules import store

    by = _by()
    rule = store.get_rule(conn, RULE_ID)
    live = rule.live
    body = live.body.replace(OLD, NEW)
    page = Page(slug=rule.slug, title=live.title, body=body, kind="rule", feature=live.feature, layout=live.layout,
                stage=live.stage, priority=int(live.priority or 2), owner=rule.owner)
    said: list[str] = []
    ok, s, ref = store.propose(conn, page, base=f"rule:{RULE_ID}", updated_by=by, source_text=SOURCE_TEXT)
    said.append(s)
    if ok and str(ref or "").startswith("ver:"):
        said.append(store.confirm_now(conn, ref, updated_by=by)[1])
    after = store.get_rule(conn, RULE_ID)
    live_body = (after.live.body if after is not None and after.live is not None else "") or ""
    said.append("核对：新半句 %d 处、旧半句 %d 处（要 1 / 0）。" % (live_body.count(NEW), live_body.count(OLD)))
    return said


def patch_snapshot(pages: list[dict]) -> list[dict]:
    """同一处改动套在规则快照页上（沙箱真跑用）；找不到恰好一处就抛 AssertionError。"""
    out = [copy.deepcopy(p) for p in pages]
    hit = 0
    for p in out:
        if p.get("slug") == SLUG and OLD in (p.get("body") or ""):
            assert p["body"].count(OLD) == 1, p["body"].count(OLD)
            p["body"] = p["body"].replace(OLD, NEW)
            hit += 1
    assert hit == 1, hit
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="真写（缺省只读）")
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
        ok, why = plan(conn)
        print(("[做] " if ok else "[停] ") + why)
        if not ok:
            return 1
        if not args.apply:
            print("只读：一个字没写。加 --apply 才写。")
            return 0
        for s in apply(conn):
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
