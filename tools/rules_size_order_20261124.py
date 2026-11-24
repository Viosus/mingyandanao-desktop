"""锦绣前程：交一条「没标宽高的尺寸照书写先后」的程序规则进公司库、当场确认（2026-11-24 用户拍板「程序规则：前高后宽」）。

起因：比对组组1 的手写清单「1620×6810=7块」没标哪个是高。「按书写先后前高后宽」原先只是发给模型的一条规则
（公司库「宽和高没标明的怎么填（本厂）」），11 遍真跑里 2 遍模型写反。拍板做成「AI 规矩」里一条程序执行的规则：
程序照书写先后摆高宽、这一格不再看模型；每家厂可以在规则里改成前宽后高，或者关掉。

这一条是程序执行的规则（`bll/rules/program_more.py` 的 `size_order`，`size_orient.orient_by_writing` 照它摆）：
- 参数 `first = height`（前一个数是高，后一个是宽）——锦绣前程的规矩；
- 版式 = 合同、订单、对账单（程序在填这几种单据时摆；订货明细那条路照旧由模型照文字规则填）；
- 公司共享，提议人写「开发机（<登录的账号>）」，有「审核确认」就当场确认，没有就停下说原因。
发给模型的那一条文字规则不动：还没升级的电脑靠它，升级了的电脑上模型照它填、程序再照这一条核一遍。

**1.21.0 及以前的电脑认不出这一类型**：「AI 规矩」页签上那一行写「认不出这一种程序规则」，转出来照老样子（模型填），升级就好。
同一个位置（公司共享、slug `jx-size-order-height-first`）已经有一条就不再交。

用法（先看再写）：
    .venv\\Scripts\\python.exe tools\\rules_size_order_20261124.py
    .venv\\Scripts\\python.exe tools\\rules_size_order_20261124.py --apply

沙箱真跑先试这一条（不碰公司库）：`tools/run_compare_groups.py --snapshot-patch rules_size_order_20261124`（那一轮不算发版闸门的基准）。
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SLUG = "jx-size-order-height-first"
PARAMS = {"first": "height"}
LAYOUT = "contract,order,statement"
SOURCE_TEXT = "程序规则：前高后宽（手写清单「1620×6810=7块」这类没标宽高的两个数，前一个是高、后一个是宽）"


def page():
    from bll.knowledge.model import Page
    from bll.rules import program

    bad = program.validate("size_order", PARAMS)
    if bad:
        raise SystemExit("参数不对：" + "；".join(bad))
    title, body = program.render("size_order", PARAMS)
    return Page(slug=SLUG, title=title, body=body, kind="rule", feature="format", layout=LAYOUT, stage="global",
                priority=2, owner="", status="pending", source="db",
                extra={"enforce": "program", "type_code": "size_order", "params": dict(PARAMS)})


def patch_snapshot(pages: list[dict]) -> list[dict]:
    """同一条规则接在本机快照的页后面（沙箱真跑用，不碰公司库）；已经有了就不再加。"""
    out = [copy.deepcopy(p) for p in pages]
    if any(p.get("slug") == SLUG for p in out):
        return out
    p = page()
    out.append({"slug": SLUG, "title": p.title, "body": p.body, "id": "rule:9101", "feature": "format", "layout": LAYOUT,
                "stage": "global", "doc_kind": "", "customer": "", "match_terms": [], "kind": "rule", "priority": 2,
                "owner": "", "status": "confirmed", "source": "db", "source_ref": "", "heading_path": "", "file_id": None,
                "updated_at": "2026-11-24 00:00:00", "updated_by": "沙箱：rules_size_order_20261124", "db_id": 9101,
                "extra": {"enforce": "program", "type_code": "size_order", "params": dict(PARAMS), "rule_id": 9101,
                          "version_id": 9101, "fingerprint": ""}})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="真写（缺省只读）")
    args = ap.parse_args()
    from bll.auth import caps
    from bll.auth.service import current_identity, display_name
    from bll.rules import store
    from bll.store import db

    st = db.connection_status()
    who = current_identity()
    name = getattr(who, "username", "") or ""
    print(f"库：{st.get('database') or st.get('path')}（{'公司云库' if st.get('cloud') else '不是公司云库：' + str(st.get('reason') or '')}）")
    print(f"登录：{name or '没有'}{'' if getattr(who, 'authenticated', False) else '（' + str(getattr(who, 'why_not', '') or '') + '）'}")
    p = page()
    print(f"要交的：{p.title}｜版式 {LAYOUT}｜{p.body}")
    if not args.apply:
        print("只读：一个字没写。真写带 --apply。")
        return 0
    if not st.get("cloud") or not getattr(who, "authenticated", False):
        print("没写：这台机器没连上公司云库或没登录公司账号。先在应用里登录（有「审核确认」的账号）再跑。")
        return 1
    if not caps.has("kb.review"):
        print("没写：这个账号没有「审核确认」，交上去也只会停在待确认。")
        return 1
    try:
        label = display_name() or name
    except Exception:  # noqa: BLE001
        label = name
    by = f"开发机（{label}账号）：没标宽高的尺寸照书写先后（2026-11-24）"
    conn = db.connect()
    try:
        if store.find_slot(conn, "", SLUG) is not None:
            print(f"没写：公司共享的「{SLUG}」那个位置已经有一条了。")
            return 0
        ok, said, ref = store.propose(conn, p, updated_by=by, source_text=SOURCE_TEXT)
        print(said)
        if ok and str(ref).startswith("ver:"):
            live, confirmed = store.confirm_now(conn, ref, updated_by=by)
            print(confirmed if not live else f"已生效（{ref}）。")
        try:
            from bll.knowledge.sources import refresh_snapshot

            # 带上登录的人：不带的话快照里没有这个人自己的规则
            print(refresh_snapshot(conn, owner=name)[1])
        except Exception as exc:  # noqa: BLE001 - 快照下一次启动照样刷
            print(f"本机快照没刷上：{exc!r}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
