"""锦绣前程的合同文件名：交一条「文件起名」规则进公司库、当场确认（2026-11-14，用户：「现在合同的输出名字需要跟着锦绣前程的标准走，
关于各种文件起名的规则可以单开一类」；拍板「两位年月日 + 需方全称」「写进公司库、当场生效」）。

这一条是程序执行的规则（`bll/rules/program.py` 的 `file_name`，`bll/naming.py` 照它起名）：
- 样子 `〈两位年月日〉〈客户〉`（比对组组 1、7、8、9、10 员工改过名的合同都是这样：「261031河北佰卓宏飞建筑材料有限公司」）；
- 版式 = 加工承揽合同（大合同、不附明细的合同也是合同）；订单、订货明细、对账单不归它管，照缺省的样子；
- 公司共享，提议人写「开发机（<登录的账号>）」，有「审核确认」就当场确认，没有就停在待确认并说出来。

**要先在这台机器上用有「审核确认」的公司账号登录**（2026-11-14 当天这台开发机的登录已经过期，`--apply` 会停下说原因）。
1.14.0 及以前的电脑认不出这一类型：「AI 规矩」页签上写「认不出这一种程序规则」，起名照老样子，升级就好。
同一个位置（公司共享、slug `file-name-contract`）已经有一条就不再交。

用法（先看再写）：
    .venv\\Scripts\\python.exe tools\\rules_naming_20261114.py
    .venv\\Scripts\\python.exe tools\\rules_naming_20261114.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SLUG = "file-name-contract"
PATTERN = "〈两位年月日〉〈客户〉"
LAYOUT = "contract"
SOURCE_TEXT = "现在合同的输出名字需要跟着锦绣前程的标准走，关于各种文件起名的规则可以单开一类"


def page():
    from bll.knowledge.model import Page
    from bll.rules import program

    params = {"pattern": PATTERN}
    bad = program.validate("file_name", params)
    if bad:
        raise SystemExit("参数不对：" + "；".join(bad))
    title, body = program.render("file_name", params)
    return Page(slug=SLUG, title=title, body=body, kind="rule", feature="format", layout=LAYOUT, stage="global",
                priority=2, owner="", status="pending", source="db",
                extra={"enforce": "program", "type_code": "file_name", "params": params})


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
    by = f"开发机（{label}账号）：锦绣前程合同文件名（2026-11-14）"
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

            # 带上登录的人：不带的话快照里没有这个人自己的规则（规则中心 25 号文档四之十五那一句）
            print(refresh_snapshot(conn, owner=name)[1])
        except Exception as exc:  # noqa: BLE001 - 快照下一次启动照样刷
            print(f"本机快照没刷上：{exc!r}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
