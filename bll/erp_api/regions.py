"""ERP 的地区表：国家 → 省 → 市 → 区县（2026-12-07 第 3 条，用户：「项目地区要照 ERP 完整的地区表挑」）。零 Qt。

接口（只读）：`/Province/ListByParent?parent=<上一级的名字>`，`parent=0` 是国家那一层。2026-12-08 读真 ERP：中国下面 34 个省级，
河北省 11 个市，沧州市 16 个区县；每条 {Code, Names, ParentCode, PType, Pinyin, Status}。ERP 订单窗口「项目地区」挑完写的是
名字连起来（「河北省沧州市青县」，`ProjectArea`）；客户档案省 / 市 / 区县分三格（FProvince / FCITY / FREGION）。
同一个进程里一份上一级只读一次（地区表几乎不变）；读不出照抛 ErpError（调用方说人话）。
"""

from __future__ import annotations

from bll.erp_api import catalog

COUNTRY = "中国"
_MEM: dict = {}


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def children(session, parent: str) -> list[str]:
    """上一级（名字）下面的那几个名字，照 ERP 交回的先后；没有下一级回 []。"""
    key = (getattr(session, "host", ""), _s(parent))
    if key not in _MEM:
        rows = catalog.records(session.get_json("/Province/ListByParent", {"parent": _s(parent) or "0"}))
        _MEM[key] = list(dict.fromkeys(_s(r.get("Names")) for r in rows if _s(r.get("Names"))))
    return list(_MEM[key])


def provinces(session) -> list[str]:
    return children(session, COUNTRY)


def compose(province: str, city: str = "", district: str = "") -> str:
    """项目地区那一格写的样子：名字连起来（市级与省同名的直辖市照 ERP 那样照写两遍）。"""
    return _s(province) + _s(city) + _s(district)


def split(area: str, session) -> tuple[str, str, str]:
    """「河北省沧州市青县」拆回 (省, 市, 区县)：照地区表一级一级认开头（认不出的那一级起都空着；只读需要的那几级）。"""
    rest = _s(area)
    out = []
    parent = COUNTRY
    for _level in range(3):
        if not rest:
            break
        names = sorted(children(session, parent), key=len, reverse=True)
        hit = next((n for n in names if rest.startswith(n)), "")
        if not hit:
            break
        out.append(hit)
        rest = rest[len(hit):]
        parent = hit
    out += [""] * (3 - len(out))
    return out[0], out[1], out[2]


__all__ = ["COUNTRY", "children", "compose", "provinces", "split"]
