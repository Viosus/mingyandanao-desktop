"""ERP 里的产品、客户、项目清单（2026-11-17）。

接口（都是员工自己的会话，只读）：
- 产品：`/BaseItemKind/List?Placed=T` 拿分类树，再按每个**顶层**分类 `/BaseItem/List?kind=<KindNo>&often=-1&ctNo=&Placed=T`
  （不带分类回空；顶层分类回它下面全部）。2026-11-18 锦绣前程启用的 3371 个。明细要的是产品的 **`ItemID`**，不是 `FID`。
- 客户：`/Customer/List`——按编号 `CTNo` 查得到一家；**按名称查不到**（`CTName` 回空，不带条件回全部，约 3.4 MB），
  所以整份取回、本机对名字。
- 项目：`/Project/List?ctno=<客户编号>`（按客户的项目档案，回一串）。

产品、客户整份缓存在 `<data_root>/cache/erp/<ERP 主机>/`，`catalog_hours`（本厂资料，缺省 24）小时内不再取；
人点「刷新」或这一单里有对不上的时候可以 `refresh=True` 重取。缓存只是加速，取不到就报，不拿过期的当真。
"""

from __future__ import annotations

import json
import re
import time

_SAFE = re.compile(r"[^\w.\-]")
#: 后几格（产品类别、计价面积系数、加工天数、中空类型、打印名称）给新建产品照着样板填（new_product.plan_product）
PRODUCT_KEYS = ("ItemID", "ItemNo", "ItemName", "KindName", "FKind", "PMJRate", "JGDays", "ZKType", "ItemFName")
#: 统计分类（FCat）、档案上的业务员（BPName）、是不是合同户（IsHT）表头要用（order_push._derive）；
#: 省、市、地区（FProvince / FCITY / FSort）给新建客户时猜省市、照同省的客户填地区（masterdata.guess_place）；
#: 联系人、电话、手机、地址、区县、税号、开户行与账号、客户等级、邮箱、销售区域、备注（2026-12-07 第 1 条）：录单窗合同上没写联系人时
#: 照 ERP 订单窗口自己带的那样带（`order_push.contact_options`），挑中的客户顺手补进本机客户资料（`customer_sync`）。
#: 2026-12-08 读真 ERP：`/Customer/List` 113 格，联系人 Linkman 1822 家有、FTel 1832、Fax（手机）139、Addr 13、FREGION 35
CUSTOMER_KEYS = ("CTNo", "CTName", "CTFName", "FCat", "BPName", "IsHT", "FProvince", "FCITY", "FSort", "IsCountAR", "Placed",
                 "Linkman", "FTel", "Fax", "Addr", "DetailedAddr", "FREGION", "TaxRegNo", "Bank", "BankAccNo", "FKind",
                 "EMail", "SalesArea", "FMemo")
#: 项目里联系人、电话（ERP 订单窗口挑了项目就照项目的带，`/Project/List` 2026-12-08 读真 ERP：1216 个项目 562 个写了联系人）
PROJECT_KEYS = ("ProjectCode", "ProjectName", "LinkMan", "LinkTel")


def _cache_path(host: str, name: str):
    from bll.config import data_path

    return data_path("cache", "erp", _SAFE.sub("_", host or "erp"), name)


def _load_cache(host: str, name: str, max_hours: float):
    try:
        data = json.loads(_cache_path(host, name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None
    if time.time() - float(data.get("at") or 0) > max_hours * 3600:
        return None
    return data["items"]


def cache_age(host: str, name: str) -> float | None:
    """本机那份清单取回来多久了（秒）；没有缓存回 None。"""
    try:
        data = json.loads(_cache_path(host, name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return max(0.0, time.time() - float(data.get("at") or 0))


def _save_cache(host: str, name: str, items: list) -> None:
    path = _cache_path(host, name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_text(json.dumps({"at": time.time(), "items": items}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass                                    # 缓存写不进去只是下次多取一次


def records(data) -> list:
    if isinstance(data, dict):
        data = data.get("records") or data.get("data") or []
    return [r for r in (data or []) if isinstance(r, dict)]


def _top_kinds(tree) -> list[str]:
    return [str(n.get("KindNo")) for n in (tree or []) if isinstance(n, dict) and n.get("KindNo")]


def products(session, *, refresh: bool = False, max_hours: float = 24) -> list[dict]:
    """启用的产品（`PRODUCT_KEYS` 那几格），按 ItemID 去重。"""
    if not refresh:
        cached = _load_cache(session.host, "products.json", max_hours)
        if cached is not None and all(k in (cached[0] if cached else {}) for k in PRODUCT_KEYS):
            return cached                       # 老缓存少那几格的整份重取
    seen: dict = {}
    for kind in _top_kinds(session.get_json("/BaseItemKind/List", {"Placed": "T"})):
        rows = session.get_json("/BaseItem/List", {"kind": kind, "often": -1, "ctNo": "", "Placed": "T"})
        for row in records(rows):
            item_id = row.get("ItemID")
            if isinstance(item_id, int) and item_id > 0 and str(row.get("Placed") or "T") == "T":
                seen.setdefault(item_id, {k: row.get(k) for k in PRODUCT_KEYS})
    items = list(seen.values())
    _save_cache(session.host, "products.json", items)
    return items


def customers(session, *, refresh: bool = False, max_hours: float = 24) -> list[dict]:
    """ERP 客户档案（`CUSTOMER_KEYS` 那几格，整份）。"""
    if not refresh:
        cached = _load_cache(session.host, "customers.json", max_hours)
        if cached is not None and all(k in (cached[0] if cached else {}) for k in CUSTOMER_KEYS):
            return cached                       # 老缓存少那几格（IsCountAR：账款按项目分）的整份重取
    items = []
    for row in records(session.get_json("/Customer/List", {"page": 1, "start": 0, "limit": -1})):
        if str(row.get("CTNo") or "").strip():
            items.append({k: str(row.get(k) or "").strip() for k in CUSTOMER_KEYS})
    _save_cache(session.host, "customers.json", items)
    return items


def remember_customer(host: str, customer: dict) -> None:
    """刚在 ERP 里建的客户补进本机缓存（不然缓存过期之前同一个名字还对不上它）。缓存取回的时刻不变（不替旧清单续命）。"""
    path = _cache_path(host, "customers.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return
    row = {k: str(customer.get(k) or "").strip() for k in CUSTOMER_KEYS}
    data["items"] = [c for c in data["items"] if isinstance(c, dict) and c.get("CTNo") != row["CTNo"]] + [row]
    try:
        tmp = path.with_name(path.name + ".part")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def remember_product(host: str, item: dict) -> None:
    """刚在 ERP 里建的产品补进本机缓存（同 remember_customer：取回的时刻不变）。"""
    path = _cache_path(host, "products.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return
    row = {k: item.get(k) for k in PRODUCT_KEYS}
    data["items"] = [i for i in data["items"] if isinstance(i, dict) and i.get("ItemID") != row["ItemID"]] + [row]
    try:
        tmp = path.with_name(path.name + ".part")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def customer_by_no(session, ct_no: str) -> dict | None:
    """按 ERP 客户编号查这一家（逐字相等才算）；查不到回 None。"""
    no = str(ct_no or "").strip()
    if not no:
        return None
    for row in records(session.get_json("/Customer/List", {"CTNo": no, "page": 1, "start": 0, "limit": 20})):
        if str(row.get("CTNo") or "").strip() == no:
            return {k: str(row.get(k) or "").strip() for k in CUSTOMER_KEYS}
    return None


def projects(session, ct_no: str) -> list[dict]:
    """这个客户名下的项目 [{ProjectCode, ProjectName, LinkMan, LinkTel}]（启用的）。"""
    out = []
    rows = session.get_json("/Project/List", {"ctno": str(ct_no or "").strip(), "page": 1, "start": 0, "limit": 500})
    for row in records(rows):
        if str(row.get("Placed") or "T") != "T":
            continue
        code = str(row.get("ProjectCode") or "").strip()
        if code:
            out.append({k: str(row.get(k) or "").strip() for k in PROJECT_KEYS})
    return out
