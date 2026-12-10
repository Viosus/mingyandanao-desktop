"""锦绣前程：交一条「报价有效期没写时预填 7 天」的程序规则进公司库、当场确认（2026-11-28 用户：「可以预留有效期，然后提交发版吧。」）。

起因：整理页「报价单」（`bll/formats/quote_sheet.py`）的「有效期为 N 天！」原件里多半没有，每次出单前都要在小窗里问；锦绣前程
原版报价单写的是 7 天。做成「AI 规矩」里一条程序执行的规则（类型「合同上的格子没写时」，`program.FIELD_DEFAULTS["valid_days"]`）：
出报价单时那一格预填 7、标「本厂缺省」，人改了照人填的。各家厂在「AI 规矩」里能改天数、能关掉。

- 参数 `field = valid_days`、`value = 7`；
- 版式 = 加工承揽合同（报价单照加工承揽合同那一条填，挑的就是这一类的规则，`any_export._plan_quote`）；
- 公司共享，提议人写「开发机（<登录的账号>）」，有「审核确认」就当场确认，没有就停下说原因。

**1.22.0 及以前的电脑不认 `valid_days` 这一格**：那几台的 `field_defaults` 把它当参数不对、一声不响跳过（它们也没有报价单），升级就好。
同一个位置（公司共享、slug `jx-quote-valid-days`）已经有一条就不再交。

用法（先看再写）：
    .venv\\Scripts\\python.exe tools\\rules_quote_valid_days_20261128.py
    .venv\\Scripts\\python.exe tools\\rules_quote_valid_days_20261128.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SLUG = "jx-quote-valid-days"
PARAMS = {"field": "valid_days", "value": "7"}
LAYOUT = "contract"
SOURCE_TEXT = "程序规则：报价单原件没写有效期，预填 7 天（锦绣前程原版报价单「有效期为7天！」）"


def page():
    from bll.knowledge.model import Page
    from bll.rules import program

    bad = program.validate("field_default", PARAMS)
    if bad:
        raise SystemExit("参数不对：" + "；".join(bad))
    title, body = program.render("field_default", PARAMS)
    return Page(slug=SLUG, title=title, body=body, kind="rule", feature="format", layout=LAYOUT, stage="global",
                priority=2, owner="", status="pending", source="db",
                extra={"enforce": "program", "type_code": "field_default", "params": dict(PARAMS)})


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
    print(f"公司：{getattr(who, 'server_id', '') or '未提供'}")
    p = page()
    print(f"要交的：{p.title}｜版式 {LAYOUT}｜{p.body}")
    if not args.apply:
        print("只读：一个字没写。真写带 --apply。")
        return 0
    if not st.get("cloud") or not getattr(who, "authenticated", False):
        print("没写：这台机器没连上公司云库或没登录公司账号。先在应用里登录（有「审核确认」的账号）再跑。")
        return 1
    if str(getattr(who, "server_id", "") or "") != "jxqc":
        print("没写：这台机器现在登录的不是锦绣前程（jxqc）。")
        return 1
    if not caps.has("kb.review"):
        print("没写：这个账号没有「审核确认」，交上去也只会停在待确认。")
        return 1
    try:
        label = display_name() or name
    except Exception:  # noqa: BLE001
        label = name
    by = f"开发机（{label}账号）：报价单有效期预填 7 天（2026-11-28）"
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

            print(refresh_snapshot(conn, owner=name)[1])
        except Exception as exc:  # noqa: BLE001 - 快照下一次启动照样刷
            print(f"本机快照没刷上：{exc!r}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
