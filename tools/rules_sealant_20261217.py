# -*- coding: utf-8 -*-
"""锦绣前程公司库：规则 76（jx-req-insulating「加工要求：中空（本厂）」）补一句「安装用的耐候密封胶不是中空的结构胶」。

**2026-12-17 已写**：沙箱里照这样改过快照真跑（`build/ab_1217/new/build/compare_runs/sealant_wqd`、`sealant_others`，中融测试 key）：
武清加工图 3/3 全对、中空那一行三遍都是「折弯铝条，黑色结构胶，充氩气」，组7、组8 对、组5 照旧只剩已知的不稳。用户看过计划点头（「写」），
借 `D:/明之言ERPF系统_data` 的登录 `--apply`：规则 76 生效的 ver:164 出新一版 ver:200、当场确认，核对新半句 1 处、旧半句 0 处。

原因（2026-12-17 写法整理改成整份原件交模型之后的 A/B 真跑，`build/ab_1217`）：武清加工图的图纸上有两句安装说明
「硅酮耐候密封胶涂黑，余同」「玻璃与双面贴接触面涂黑，余同」，原先按关键词挑行恰好没挑给写法整理那一步；整份给了以后，
模型 4 遍里有 2 遍把耐候密封胶当成结构胶写进中空那一行（「中空：折弯铝条，硅酮耐候密封胶涂黑，充氩气；」），胶那一格被占了，
程序既不补本厂缺省的黑色结构胶，产品名称也不补「(结)」，1 遍硬数据判错。用户 2026-12-17 定「收下，改中空那条规则」
（拍板记在 `docs/claude/拍板/阶段-02-格式.md` 末尾）。按「整理这条路不许越补越胖」第④条，写法进规则，不进代码。

改法：规则正文换两处，其余一字不动——

    旧：丁基胶、打胶要求、品牌不写。
    新：丁基胶、打胶要求、品牌不写；安装用的耐候密封胶（图纸上常写「硅酮耐候密封胶涂黑」）不是中空的结构胶，不写进这一行。
    依据那一行末尾接一句这一次的来由。

**缺省只读**：连公司库、核规则 76 现在生效的那一版正文里两处旧文字各恰好一处（没有、有两处、规则已停用都停下说清，不写），
打印要做的事；`--apply` 才写成这条规则的新一版并当场确认。

`patch_snapshot(pages)`：同样的改动套在规则快照页上（`run_compare_groups --snapshot-patch rules_sealant_20261217`），不碰公司库。

用法：
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_sealant_20261217.py            # 只读
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_sealant_20261217.py --apply    # 写
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RULE_ID = 76
SLUG = "jx-req-insulating"
OLD = "丁基胶、打胶要求、品牌不写。"
NEW = "丁基胶、打胶要求、品牌不写；安装用的耐候密封胶（图纸上常写「硅酮耐候密封胶涂黑」）不是中空的结构胶，不写进这一行。"
OLD_BASIS = "2026-11-14 从「加工要求规则按此顺序」拆出来。"
NEW_BASIS = (OLD_BASIS + "2026-12-17 比对组武清加工图（图纸上「硅酮耐候密封胶涂黑，余同」被当成结构胶写进中空那一行，"
             "挤掉了黑色结构胶）。")
PAIRS = ((OLD, NEW), (OLD_BASIS, NEW_BASIS))
SOURCE_TEXT = "收下，改中空那条规则。（2026-12-17 用户对写法整理整份原件交模型之后武清加工图那处混淆的拍板）"


def _by() -> str:
    from bll.auth import service

    who = service.shown_name() or "未登录"
    return f"开发机（{who}账号）：规则 76 补一句耐候密封胶不是结构胶（2026-12-17）"


def _patched(body: str) -> str:
    """两处各恰好一处才换；否则抛 AssertionError（说出是哪一处、出现几次）。"""
    for old, new in PAIRS:
        n = body.count(old)
        assert n == 1, f"「{old[:12]}…」出现 {n} 次，要恰好 1 次"
        body = body.replace(old, new)
    return body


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
    try:
        _patched(rule.live.body or "")
    except AssertionError as e:
        return False, f"规则 {RULE_ID} 生效的 ver:{rule.live_version_id} 正文：{e}。"
    return True, (f"规则 {RULE_ID}「{rule.live.title}」（ver:{rule.live_version_id}）：\n"
                  + "\n".join(f"  旧：{old}\n  新：{new}" for old, new in PAIRS))


def apply(conn) -> list[str]:
    from bll.knowledge.model import Page
    from bll.rules import store

    by = _by()
    rule = store.get_rule(conn, RULE_ID)
    live = rule.live
    page = Page(slug=rule.slug, title=live.title, body=_patched(live.body), kind="rule", feature=live.feature,
                layout=live.layout, stage=live.stage, priority=int(live.priority or 2), owner=rule.owner)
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
    """同样的改动套在规则快照页上（沙箱真跑用）；找不到恰好一处就抛 AssertionError。"""
    out = [copy.deepcopy(p) for p in pages]
    hit = 0
    for p in out:
        if p.get("slug") == SLUG:
            p["body"] = _patched(p.get("body") or "")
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
