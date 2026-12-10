"""测试用：把老写法的成本表格子（2026-12-04 之前的原片 / PVB / SGP / 暖边 / 进口结构胶、利润系数表）换成流动价格表那种行。

2026-12-04 起原片、PVB、SGP、间隔条、结构胶的价取自流动价格表（`bll/quote_core/brands.py`），利润系数是报价框里那一个数。
老用例的数是照老格子写的：这里把同一个价摆成流动价格表的一类一个品牌，**价格行的编号照旧**（`cell:{编号}` 那几个节点键不变），
利润系数表取第一档的数当缺省；薄玻璃按 8mm 那道阀门缺省关掉（老用例里 6mm 的片照 6mm 的价算），要它的用例自己开。

只给测试用，不随包。
"""

from __future__ import annotations

from collections import OrderedDict


def cat_row(cat: str, kind: str, name: str, rid: int, **kw) -> dict:
    d = {"charge": "mat_cat", "cat": cat, "kind": kind, "name": name, "rule_id": rid, "source": "seed"}
    d.update(kw)
    return d


def price_row(cat: str, brand: str, amount, rid: int, **kw) -> dict:
    d = {"charge": "mat_price", "cat": cat, "brand": brand, "amount": amount, "rule_id": rid, "source": "seed"}
    d.update(kw)
    return d


def convert(cells: list[dict] | None) -> list[dict] | None:
    """老格子 → 新行（别的格子原样留着）。"""
    if cells is None:
        return None
    out: list[dict] = []
    raw: "OrderedDict[tuple, list]" = OrderedDict()
    pvb, sgp, warm, seal = [], [], [], []
    for c in cells:
        ch = c.get("charge")
        if ch == "raw_glass":
            raw.setdefault((c.get("glass") or "白玻", float(c.get("thickness_mm"))), []).append(c)
        elif ch == "pvb":
            pvb.append(c)
        elif ch == "sgp":
            sgp.append(c)
        elif ch == "insulate_warm":
            warm.append(c)
        elif ch == "sealant_import":
            seal.append(c)
        else:
            out.append(c)
    n = 0
    for (glass, t), group in raw.items():
        n += 1
        cid = f"g{n}"
        tt = int(t) if t == int(t) else t
        out.append(cat_row(cid, "raw_glass", f"{tt}{glass}", 900000 + n, glass=glass, thickness_min=tt,
                           thickness_max=tt, default=str(group[0].get("supplier") or "某厂")))
        for c in group:
            extra = {k: c[k] for k in ("valid_from",) if c.get(k)}
            out.append(price_row(cid, str(c.get("supplier") or "某厂"), c.get("amount"), c.get("rule_id"), **extra))
    if pvb:
        out.append(cat_row("p1", "pvb", "胶片PVB", 900100, default="国产"))
        out.append(price_row("p1", "国产", pvb[0].get("amount"), pvb[0].get("rule_id")))
    if sgp:
        out.append(cat_row("s1", "sgp", "胶片SGP", 900200, default="国产"))
        seen = set()
        for c in sgp:
            o = str(c.get("origin") or "国产")
            if o not in seen:
                seen.add(o)
                out.append(price_row("s1", o, c.get("amount"), c.get("rule_id")))
    if warm:
        out.append(cat_row("w1", "spacer_warm", "暖边条", 900300, default="国产"))
        for c in warm:
            out.append(price_row("w1", str(c.get("origin") or "国产"), c.get("amount"), c.get("rule_id")))
    if seal:
        out.append(cat_row("se1", "sealant", "结构胶", 900400, default="国产"))
        out.append(price_row("se1", "国产", 0, 900401))
        out.append(price_row("se1", "进口", seal[0].get("amount"), seal[0].get("rule_id")))
    return out


def params(cp: dict | None, **over) -> dict | None:
    """老的成本模型系数 → 新的：利润系数表取第一档当缺省；薄玻璃那道阀门关掉（`thin_as_mm` 0）。"""
    if cp is None:
        return None
    cp = dict(cp)
    prof = cp.pop("profit", None)
    if "profit_default" not in cp:
        cp["profit_default"] = prof[0]["factor"] if prof else 0.7
    cp.setdefault("thin_as_mm", 0)
    cp.update(over)
    return cp


def insert_into_db(conn, cells: list[dict]) -> None:
    """把老写法的格子换成流动价格表的行、写进库里成本模型那一本（没有就建一本）。只写原片 / PVB / SGP / 暖边 / 结构胶那几类。"""
    import json

    from bll.pricing.company_params import ensure_cost_book

    book = ensure_cost_book(conn)
    mat = [c for c in convert([dict(c, rule_id=c.get("rule_id") or 800000 + i) for i, c in enumerate(cells, 1)]) or []
           if c.get("charge") in ("mat_cat", "mat_price")]
    for n, c in enumerate(mat, 1):
        c.setdefault("seq", n)              # 同界面加的行一样带先后
    for c in mat:
        cond = {k: v for k, v in c.items() if k not in ("amount", "rule_id", "unit")}
        kind = "mat_cat" if c["charge"] == "mat_cat" else "per_ton"
        conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq, note)"
                     " VALUES(?,?,?,?,?,1,0,'测试')",
                     (book, c.get("name") or c.get("brand") or "", kind, c.get("amount"),
                      json.dumps(cond, ensure_ascii=False)))
    conn.commit()
