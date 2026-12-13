"""把一家厂的订单包资料——联动调价台账与订单包规则——写进它的公司库（2026-12-12；缺省只列计划，一个字不写）。

    python tools/seed_order_package.py --db <那一家的 db.yaml>             # 只列计划
    python tools/seed_order_package.py --db <那一家的 db.yaml> --apply     # 真写，写完从库里读回来对一遍

--db 收一份 db.yaml（公司云库，同 `tools/copy_knowledge_pages.py`：engine 要是 mysql），也收一个已有的 SQLite 库文件（试跑用）。
两份种子缺省是 `docs/案例1-五局-正奇未来城/中融知识库种子/` 里的 调价台账.yaml 与 订单包规则.yaml（跟着那一家的资料走，
不随包发）；别的厂另写自己的两份，用 --ledger-file / --rules-file 指过去，台账编号用 --ledger-key（缺省 wl）。

用户 2026-12-12 拍板（细化中融驻场时那一笔）：台账与规则挪进那一家自己的公司库；**写进真库之前先把这里列出来的清单
给用户看**，所以缺省只列计划。读写一律经程序自己的那几个函数（`bll/pricing/price_adjust.py` 的
`list_ledgers` / `load_ledger` / `save_ledger`，`bll/parsers/wl_settle.py` 的 `load_rules` / `save_rules`），不另写 SQL。

口径：
- 先照程序的读法把两份种子校一遍（`price_adjust.parse_adjust_config` / `wl_settle.parse_rules`），说不通当场停、一个字不写；
- 计划逐样列：目标库里现在有什么、种子里是什么（台账每一版、原合同单价表每一个规格，给人对着盖章件核）、
  要不要写；连的是哪台主机哪个库照写，**口令一个字不印**；
- 台账：库里没有这一份（编号相同）才写；一样的不写；**不一样的不动、只列出来**——库里那一份可能已经在明言AI 里加过
  新的版本（`price_adjust_add_version`），整份换掉就丢了（`save_ledger` 文件头那一条）；库里那一行读不出也不动；
- 订单包规则：没有就写、一样不写、不一样整份换掉（规则只有种子这一条路写，换掉的就是上一次的种子）；
  规则怎么摆成几行字在 `describe_rules`（只写规则的 `tools/seed_order_package_rules.py` 借这里的连法、计划与说法，同一份）；
- `--apply` 写完从库里读回来、和种子对一遍；对不上照实说，返回 1。种子说不通返回 2。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: 缺省读的两份种子：中融那一个项目的（不随包发）
SEED_DIR = ROOT / "docs" / "案例1-五局-正奇未来城" / "中融知识库种子"
DEFAULT_LEDGER_FILE = SEED_DIR / "调价台账.yaml"
DEFAULT_RULES_FILE = SEED_DIR / "订单包规则.yaml"
#: 种子台账在库里的编号（种子文件头写着「写的时候编号用 wl」）
DEFAULT_LEDGER_KEY = "wl"


def _load_yaml(path) -> dict:
    import yaml

    p = Path(path)
    if not p.is_file():
        raise SystemExit(f"文件不在：{p}")
    data = yaml.safe_load(p.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise SystemExit(f"{p} 不是「项: 值」的样子")
    return data


def _connect(target: str):
    """`--db` → (连接, 连的是哪儿)。db.yaml 要是公司云库（mysql）；不是 yaml 的当一个已有的 SQLite 库文件。口令不印。"""
    from bll.store import db

    p = Path(target)
    if p.suffix.lower() in (".yaml", ".yml"):
        cfg = _load_yaml(p)
        if str(cfg.get("engine") or "").lower() != "mysql":
            raise SystemExit(f"{p} 不是公司云库的 db.yaml（engine 要是 mysql）")
        return db._open_mysql(cfg), f"{cfg.get('host')} / {cfg.get('database')}"   # noqa: SLF001 - 同 copy_knowledge_pages
    if not p.is_file():
        raise SystemExit(f"库文件不在：{p}")
    return db.connect(p), str(p)


def _n(value) -> str:
    from bll.numfmt import fmt_num

    return fmt_num(value, 4) or "未提供"


def describe_ledger(ledger) -> list:
    """一份台账摆成几行字（给人对着盖章件核）：合同、联动的价、公式参数、草案抬头、原合同单价表、每一版。"""
    from bll.pricing.price_adjust import draft_header

    f = ledger.defaults
    out = [f"  合同：{ledger.contract or '未提供'}",
           f"  联动的价：{ledger.index_name or '未提供'}",
           f"  公式参数：基准 A {_n(f.a_price_per_ton)} 元/吨，涨跌不超过 {_n(f.threshold_pct)}% 不调价，"
           f"折算系数 {_n(f.kg_per_m2_per_ton)} kg/㎡，取材率 {_n(f.cut_rate)}"]
    head = draft_header(ledger)
    out.append("  草案抬头：" + "；".join(f"{zh} {head[key] or '未提供'}" for key, zh in (
        ("party_a", "甲方"), ("party_b", "乙方"), ("contract_no", "合同编号"), ("project", "项目"),
        ("rep_a", "甲方代表"), ("rep_b", "乙方代表"))))
    out.append(f"  原合同单价表 {len(ledger.base_specs)} 个规格：")
    for s in ledger.base_specs:
        out.append(f"    {s.key}：{_n(s.price)} 元/㎡，厚度 {_n(s.thickness_mm)} mm")
    out.append(f"  {len(ledger.versions)} 版：")
    for v in ledger.versions:
        bits = [f"确认 {v.confirmed.isoformat()}", f"生效 {v.effective.isoformat()}"]
        if v.b_per_crate is not None:
            bits.append(f"原片价 B {_n(v.b_per_crate)} 元/重箱（{_n(v.b_per_ton)} 元/吨）")
        if v.formula is not None:
            bits.append("按公式调价")
        if v.items:
            bits.append("单独定价 " + "、".join(f"{it.spec} {_n(it.price)} 元/㎡" for it in v.items))
        out.append(f"    第 {v.no} 版：" + "，".join(bits))
    return out


def ledger_diff(stored, seed) -> list:
    """库里那一份与种子哪儿不一样（几行字；一样回空列表）。"""
    out = []
    if stored.contract != seed.contract:
        out.append(f"  合同名：库里「{stored.contract}」，种子「{seed.contract}」")
    if stored.defaults != seed.defaults or stored.index_name != seed.index_name:
        out.append("  公式参数或联动的价的叫法不一样")
    if stored.draft_head != seed.draft_head:
        out.append("  草案抬头不一样")
    if stored.base_specs != seed.base_specs:
        out.append("  原合同单价表不一样")
    mine = {v.no: v for v in stored.versions}
    theirs = {v.no: v for v in seed.versions}
    only_db = sorted(set(mine) - set(theirs))
    only_seed = sorted(set(theirs) - set(mine))
    changed = sorted(n for n in set(mine) & set(theirs) if mine[n] != theirs[n])
    if only_db:
        out.append("  库里有、种子没有的版：" + "、".join(f"第 {n} 版" for n in only_db))
    if only_seed:
        out.append("  种子有、库里没有的版：" + "、".join(f"第 {n} 版" for n in only_seed))
    if changed:
        out.append("  两边写的不一样的版：" + "、".join(f"第 {n} 版" for n in changed))
    return out


def plan_ledger(conn, key: str, seed) -> tuple:
    """(要不要写, 几行说明)。只读。"""
    from bll.pricing import price_adjust as pa

    lines = []
    have = pa.list_ledgers(conn)
    if have:
        lines.append("库里现在的调价台账：" + "；".join(
            f"{k}（{led.contract or '合同名未提供'}，{len(led.versions)} 版）" if led is not None else f"{k}（读不出：{why}）"
            for k, led, why in have))
    else:
        lines.append("库里现在没有调价台账。")
    lines.append(f"种子里这一份（编号 {key}）：")
    lines.extend(describe_ledger(seed))
    found = [(led, why) for k, led, why in have if k == key]
    if not found:
        lines.append("计划：新建这一份。")
        return True, lines
    stored, why = found[0]
    if stored is None:
        lines.append(f"计划：不动——库里编号 {key} 那一份读不出（{why}），先弄清楚再说。")
        return False, lines
    diff = ledger_diff(stored, seed)
    if not diff:
        lines.append("计划：和库里那一份一样，不用写。")
        return False, lines
    lines.append("计划：不动——库里已经有这一份，和种子不一样（库里那一份可能在明言AI 里加过新的版本，整份换掉就丢了）：")
    lines.extend(diff)
    return False, lines


def describe_rules(rules) -> list:
    """一份订单包规则摆成几行字（给人看要写的是什么）。"""
    from bll.parsers.wl_settle import _LABELS  # noqa: PLC2701 - 规则每一项的叫法只此一份

    out = []
    data = rules.to_dict()
    for key, label in _LABELS.items():
        value = data.get(key)
        if key == "settlement_items":
            text = "；".join(f"{it['name']}（认「{'、'.join(it['keys'])}」" + (f"，要{it['need']}" if it["need"] else "")
                            + "）" for it in value) or "没写"
        elif isinstance(value, list):
            text = "、".join(value) or "没写"
        else:
            text = str(value or "") or "没写"
        out.append(f"  {label}：{text}")
    return out


def plan_rules(conn, seed) -> tuple:
    """(要不要写, 几行说明)。只读。"""
    from bll.parsers import wl_settle

    current = wl_settle.load_rules(conn)
    lines = []
    if current is None:
        lines.append("现在：库里没有订单包规则（或那一行读不出）")
    else:
        lines.append("现在：")
        lines.extend(describe_rules(current))
    lines.append("要写：")
    lines.extend(describe_rules(seed))
    if current == seed:
        lines.append("计划：和库里那一份一样，不用写。")
        return False, lines
    lines.append("计划：新建。" if current is None else "计划：整份换掉。")
    return True, lines


def main(argv: list) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 老环境、测试里接管的输出没有 reconfigure，照原样
        pass
    ap = argparse.ArgumentParser(description="把一家厂的联动调价台账与订单包规则写进它的公司库（缺省只列计划）")
    ap.add_argument("--db", required=True, help="目标公司库的 db.yaml（或一个已有的 SQLite 库文件）")
    ap.add_argument("--ledger-file", default=str(DEFAULT_LEDGER_FILE), help="调价台账种子 YAML")
    ap.add_argument("--rules-file", default=str(DEFAULT_RULES_FILE), help="订单包规则种子 YAML")
    ap.add_argument("--ledger-key", default=DEFAULT_LEDGER_KEY, help="台账在库里的编号（缺省 wl）")
    ap.add_argument("--apply", action="store_true", help="真写（不带只列计划）")
    args = ap.parse_args(argv)

    from bll.parsers import wl_settle
    from bll.pricing import price_adjust as pa

    ledger_cfg = _load_yaml(args.ledger_file)
    try:
        seed_ledger = pa.parse_adjust_config(ledger_cfg)
        seed_rules = wl_settle.parse_rules(_load_yaml(args.rules_file))
    except ValueError as exc:
        print(f"种子说不通，一个字没写：{exc}")
        return 2
    key = str(args.ledger_key or "").strip().lower()
    conn, where = _connect(args.db)
    try:
        print(f"目标库：{where}")
        print()
        print(f"【联动调价台账】（种子：{args.ledger_file}）")
        write_ledger, lines = plan_ledger(conn, key, seed_ledger)
        print("\n".join(lines))
        print()
        print(f"【订单包规则】（种子：{args.rules_file}）")
        write_rules, lines = plan_rules(conn, seed_rules)
        print("\n".join(lines))
        print()
        if not args.apply:
            print("（只列了计划，没有写；真写加 --apply）")
            return 0
        if write_ledger:
            pa.save_ledger(conn, key, ledger_cfg)
        if write_rules:
            wl_settle.save_rules(conn, seed_rules.to_dict())
        bad = []
        if write_ledger:
            back, why = pa.load_ledger(conn, key)
            if back != seed_ledger:
                bad.append(f"调价台账读回来和种子对不上（{why or '内容不一样'}）")
        if write_rules and wl_settle.load_rules(conn) != seed_rules:
            bad.append("订单包规则读回来和种子对不上")
        if bad:
            print("写了，但" + "；".join(bad) + "。")
            return 1
        done = [x for x, on in (("调价台账", write_ledger), ("订单包规则", write_rules)) if on]
        print(("已写进目标库：" + "、".join(done) + "，读回来对过了。") if done else "没有要写的。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
