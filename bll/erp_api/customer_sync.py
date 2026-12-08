"""ERP 客户资料补进本机客户资料（2026-12-07 第 1 条，用户：「录入 ERP 时需要读全 ERP 里的客户信息，联系人、电话这些自动填，
员工不用手打」）。零 Qt。

口径照 ERP 插件 `lib/erp_customers.js`（2026-10-26）与资源页「导入客户资料表」（`bll/sources/customers_xlsx.py`）——三条路写的是
同一张 `customers` 表，**判据要一致**：
- 先按 ERP 客户编号对，再按名称对（NFKC + 小写 + 收空白，同插件的 `nameKey`，尽量对齐共库 utf8mb4_0900_ai_ci），再按简称 / 别名
  逐字对（只对上一家才算）；都没有就新建（来源 `lkd_xlsx`，显示「ERP 客户资料」）。
- **只填空着的格**：本机里有值的一格不动；电话 / 手机是 0、1、-、无 这种占位的不当真。
- 同名档案已经记着**另一个** ERP 编号的不动（那是另一家 ERP 客户），数进 `other_no`。
- 「客户简称」与名称不同时进别名。
- ERP 的字段照「客户资料表」的中文表头存 `profile_json`（同插件、同导表），只补有值的那几格，双端同步记的 `brain_*` / `sync_*` 照留。
- **只改了 `profile_json` 的不动 `updated_at`**（明言大脑双端同步按 `updated_at` 认「这一行有没有人改过」）。
- 一家都不删；本机有、ERP 没有的不碰。
缩写、别称「可能是同一家」那一步插件里交给人认，这里不认（对不上的照新建——同插件「都没对上就新建」）；
要认缩写的整批同步照旧走插件侧栏。

两处调：设置页「账号」那组「从 ERP 同步客户资料」（`fetch_all` 整份取回再 `sync`，后台跑）；录单窗读 ERP 时挑中的那一家
（`order_push.make_plan` 顺手 `sync(conn, [客户])`，只补空格）。

2026-12-08 读真 ERP（只读）：`/Customer/List` 一次交回全部 1890 家、113 格；联系人子表 `/Customer/Line?type=3` 锦绣前程不用（最近下单的
40 家一条都没有），联系人就是档案上的 Linkman / FTel / Fax。
"""

from __future__ import annotations

import json
import unicodedata

from bll import clock
from bll.erp_api import catalog

SOURCE = "lkd_xlsx"
NAME_MAX = 200
NO_MAX = 32
BATCH = 200
PLACEHOLDERS = frozenset(("0", "1", "-", "无"))
_SYNC_PREFIXES = ("brain_", "sync_")

#: ERP `/Customer/List` 的字段 → 客户资料表的中文表头（同插件 `FIELDS`，客户资料表就是它导出来的）
FIELDS = (
    ("状态", "Placed", "status"), ("客户编号", "CTNo", "text"), ("客户名称", "CTName", "text"), ("客户简称", "CTFName", "text"),
    ("英文名称", "CTEName", "text"), ("主账户", "PrimaryName", "text"), ("币种", "Curcy", "text"), ("客户分类", "FCat", "text"),
    ("客户等级", "FKind", "text"), ("客户类型", "CTType", "text"), ("客户来源", "CTSource", "text"), ("主营产品", "CTMProd", "text"),
    ("销售区域", "SalesArea", "text"), ("物流区域", "FSort", "text"), ("国家", "FCtry", "text"), ("省", "FProvince", "text"),
    ("市", "FCITY", "text"), ("地区", "FREGION", "text"), ("地址", "Addr", "text"), ("详细地址", "DetailedAddr", "text"),
    ("联系人", "Linkman", "text"), ("联系电话", "FTel", "text"), ("手机", "Fax", "text"), ("电子邮箱", "EMail", "text"),
    ("网站", "Website", "text"), ("邮政编码", "PostCode", "text"), ("税号", "TaxRegNo", "text"), ("开户行", "Bank", "text"),
    ("银行账号", "BankAccNo", "text"), ("销售员", "BPName", "text"), ("跟单员", "GDYName", "text"), ("允许开票", "FSaved", "bool"),
    ("统计应收", "IsCountAR", "bool"), ("停止下单", "StopOrder", "bool"), ("停止销售", "StopSales", "bool"),
    ("供应链状态", "Isgyl", "supply"), ("是否合同客户", "IsHT", "bool"), ("结账方式", "JSType", "text"),
    ("单据结算方式", "DJJSType", "text"), ("单据付款方式", "DJFKType", "text"), ("信用额度", "XYNum", "number"),
    ("GP授信额度", "GPCreditAmt", "number"), ("折扣率", "DiscdRate", "number"), ("税率", "Tax", "number"),
    ("最低面积", "MinMJ", "number"), ("付款条件", "PaymentTerm", "number"), ("建档人", "OPName", "text"),
    ("建档日期", "CrtDate", "date"), ("修改日期", "EditDate", "date"), ("最新下单日期", "LastOrderDate", "date"),
    ("备注", "FMemo", "text"), ("业务范围", "BusinessScope", "text"), ("公司简介", "CorpBrief", "text"),
    ("信用信息", "CreditInfo", "text"), ("其他信息", "OtherInfo", "text"),
)
#: 中文表头 → customers 列（同 `customers_xlsx._COLUMN_MAP` 与插件 `COLUMN_MAP`；名称另外处理）
COLUMN_MAP = (
    ("客户编号", "customer_no"), ("客户简称", "short_name"), ("客户分类", "category"), ("客户等级", "grade"),
    ("物流区域", "region"), ("省", "province"), ("市", "city"), ("地址", "address"), ("联系人", "contact"),
    ("联系电话", "phone"), ("手机", "mobile"), ("电子邮箱", "email"), ("税号", "tax_no"), ("开户行", "bank"),
    ("银行账号", "bank_account"), ("销售员", "salesman"), ("备注", "note"),
)


def _collapse(value) -> str:
    return " ".join(str(value if value is not None else "").split())


def name_key(value) -> str:
    """名称比较键：NFKC + 小写 + 收空白（同插件 `nameKey`）。"""
    return _collapse(unicodedata.normalize("NFKC", str(value if value is not None else ""))).lower()


def _clean(record: dict, key: str, kind: str) -> str:
    text = _collapse(record.get(key))
    if not text:
        return ""
    if kind == "status":
        return {"T": "已复核", "F": "未复核"}.get(text, text)
    if kind == "bool":
        return {"T": "是", "F": "否"}.get(text, text)
    if kind == "supply":
        return {"T": "已生成", "F": "未生成"}.get(text, text)
    if kind == "date":
        out = text.replace("T", " ")
        return out.split(".")[0].rstrip("Z")
    if kind == "number":
        try:
            num = float(text)
        except ValueError:
            return text
        return str(int(num)) if num.is_integer() else str(num)
    return text


def map_record(record: dict) -> dict | None:
    """ERP 的一条客户 → {name, customer_no, fields: {列: 值}, profile: {中文表头: 值（只有有值的）}}；没有名称回 None。"""
    if not isinstance(record, dict):
        return None
    profile = {label: _clean(record, key, kind) for label, key, kind in FIELDS if key in record}
    name = profile.get("客户名称", "")
    if not name:
        return None
    fields = {}
    for label, col in COLUMN_MAP:
        text = profile.get(label, "")
        if col == "address" and not text:
            text = profile.get("详细地址", "")
        if col in ("phone", "mobile") and text in PLACEHOLDERS:
            text = ""
        fields[col] = text
    if len(fields["customer_no"]) > NO_MAX:
        fields["customer_no"] = ""
    return {"name": name[:NAME_MAX], "customer_no": fields["customer_no"], "fields": fields,
            "profile": {k: v for k, v in profile.items() if v}}


def fetch_all(session) -> list[dict]:
    """ERP 客户档案整份（每家全部字段；只读，约 3 MB）。"""
    return [r for r in catalog.records(session.get_json("/Customer/List", {"page": 1, "start": 0, "limit": -1}))
            if _collapse(r.get("CTNo"))]


def _aliases(text) -> list:
    try:
        got = json.loads(text or "[]")
    except (TypeError, ValueError):
        return []
    return got if isinstance(got, list) else []


def _profile(old_json, values: dict) -> str:
    try:
        old = json.loads(old_json or "{}") if isinstance(old_json, str) else {}
    except (TypeError, ValueError):
        old = {}
    merged = dict(old) if isinstance(old, dict) else {}
    merged.update(values)                       # 只补 ERP 上有值的那几格；双端同步记的 brain_* / sync_* 照留
    return json.dumps(merged, ensure_ascii=False)


def sync(conn, records, *, said_name: str = "") -> dict:
    """把这几条 ERP 客户补进本机客户资料（见文件头）。返回
    {"total", "created", "linked", "filled", "other_no", "said"}；库写不进去照抛（调用方说人话）。"""
    mapped = [m for m in (map_record(r) for r in records or []) if m is not None]
    rows = [dict(r) for r in conn.execute("SELECT * FROM customers").fetchall()]
    by_no = {_collapse(r.get("customer_no")): r for r in rows if _collapse(r.get("customer_no"))}
    by_name = {name_key(r.get("name")): r for r in rows if name_key(r.get("name"))}
    by_alias: dict = {}
    for r in rows:
        for alias in [r.get("short_name"), *_aliases(r.get("aliases_json"))]:
            key = name_key(alias)
            if key:
                by_alias.setdefault(key, [])
                if r not in by_alias[key]:
                    by_alias[key].append(r)
    stamp = clock.now_str()
    created = linked = filled = other_no = done = 0
    for m in mapped:
        no, name = m["customer_no"], m["name"]
        row = by_no.get(no) if no else None
        if row is None:
            row = by_name.get(name_key(name))
            if row is None:
                short = m["fields"].get("short_name", "")
                hits = by_alias.get(name_key(name)) or (by_alias.get(name_key(short)) if short else None) or []
                row = hits[0] if len(hits) == 1 else None
            if row is not None and no and _collapse(row.get("customer_no")) and _collapse(row.get("customer_no")) != no:
                other_no += 1                    # 那是另一家 ERP 客户：不动
                continue
        if row is None:
            short = m["fields"].get("short_name", "")
            aliases = [short] if short and short != name else []
            cols = ["name", "aliases_json", "source", "profile_json", "updated_at", *m["fields"].keys()]
            vals = [name, json.dumps(aliases, ensure_ascii=False), SOURCE, json.dumps(m["profile"], ensure_ascii=False),
                    stamp, *m["fields"].values()]
            try:
                conn.execute(f"INSERT INTO customers({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", vals)
            except Exception as exc:  # noqa: BLE001 - 共库名称唯一索引不分大小写全半角：撞上就是已经有了
                if "unique" not in str(exc).lower() and "duplicate" not in str(exc).lower():
                    raise
                other_no += 1
                continue
            created += 1
            new_row = {"name": name, "customer_no": no, "short_name": short, "aliases_json": json.dumps(aliases)}
            by_name[name_key(name)] = new_row
            if no:
                by_no[no] = new_row
        else:
            sets: dict = {}
            for col, text in m["fields"].items():
                if text and not _collapse(row.get(col)):
                    sets[col] = text
            short = m["fields"].get("short_name", "")
            old_aliases = _aliases(row.get("aliases_json"))
            if short and short != _collapse(row.get("name")) and short != _collapse(row.get("short_name")) \
                    and short not in old_aliases:
                sets["aliases_json"] = json.dumps([*old_aliases, short], ensure_ascii=False)
            if not _collapse(row.get("source")):
                sets["source"] = SOURCE
            if "customer_no" in sets:
                linked += 1
            elif sets:
                filled += 1
            profile = _profile(row.get("profile_json"), m["profile"])
            if sets:
                sets["updated_at"] = stamp
            if profile != (row.get("profile_json") or ""):
                sets["profile_json"] = profile
            if sets and row.get("id") is not None:
                assign = ", ".join(f"{k} = ?" for k in sets)
                conn.execute(f"UPDATE customers SET {assign} WHERE id = ?", [*sets.values(), int(row["id"])])
                row.update(sets)
        done += 1
        if done % BATCH == 0:
            conn.commit()
    conn.commit()
    total = len(mapped)
    if said_name:
        said = (f"已把 ERP 里「{said_name}」的客户资料补进本机客户资料。" if created or linked or filled
                else "")
    else:
        said = f"ERP 客户资料：共 {total} 家，新建档 {created} 家，补上 ERP 编号 {linked} 家，补齐空项 {filled} 家"
        if other_no:
            said += f"，{other_no} 家同名的档案记着别的 ERP 编号、没动"
        said += "。本机里已经填了的一格没动。"
    return {"total": total, "created": created, "linked": linked, "filled": filled, "other_no": other_no, "said": said}


__all__ = ["COLUMN_MAP", "FIELDS", "fetch_all", "map_record", "name_key", "sync"]
