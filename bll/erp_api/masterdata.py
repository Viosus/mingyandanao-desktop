"""在 ERP 里新建资料：项目、客户（2026-11-18 起）。

定位：「录进 ERP」那一窗里候选都不对时，人点了「新建…」才走到这里（用户 2026-11-17 拍板「有的时候确实要新建啊」，
程序自己不新建）。零 Qt；网络与 ERP 的错照 `session.py` 抛 `ErpError`。

**项目**：ERP 项目管理（菜单 2014）的编辑窗把「项目名称」那一格（字段名是 ProjectCode）写的字同时交成 ProjectCode 与
ProjectName，`/Project/Add` 收 JSON（`XZ.model.Project` 全字段），编号（6 位流水，如 004245）由 ERP 自己出。
北京时间 2026-11-18 19:53 用 2026017 在测试客户「样品」（00031）名下建过一个测试项目、回读到编号、再
`/Project/Delete`（交那一行的 JSON）删掉，回读已无。

**客户**：客户管理（菜单 2008）。`/CodeFormat/MaxCode` {code: 2008} 取客户编号（如 01916）→ `/CodeFormat/ExistCode` →
`/Customer/Add` 收 JSON（`XZ.model.Customer` 全字段 + 编辑窗里另交的 PrimaryNo / PrimaryName）。ERP 把新客户存成**未启用**
（交 Placed=T 也回 F）；启用 = 那一行 Placed 改 T 再 `/Customer/Edit`，而**启用之前这个客户名下至少要有一个项目**
（ERP 回「编辑失败：项目名称不能为空!!」——锦绣前程开着「区分项目账款」）。所以新客户的顺序是：建客户 → 建第一个项目
（照厂里的做法：名字是这一单的项目名，没有就用客户名；近两周新建的客户都是同一分钟建了第一个项目）→ 启用。
2026-11-18 20:09 用 2026017 真跑过整条（建「明言测试客户…」→ 建项目 → 启用、回读是启用的），收尾停用 → 删项目 → 删客户，回读都没了。

**一个名字只建一个**：建项目之前按名字逐字查这个客户名下有没有；建客户之前整份重取客户清单、名称或简称归一后相等就用它
（ERP 按名称查不到，只能整份取，约 3 MB）——中途断了再录、两个人前后点，都不会在 ERP 里多出同名的；建完回读查得到才算建成。

**新客户那几格**（`NewCustomer`）：名称、统计分类（FCat）、省份、城市、地区（FSort）、业务员、合同户、联系人、电话。
统计分类、地区、省份、业务员必填（锦绣前程近两周新建的客户每家都有这几格）；值由人在窗里挑，程序只预填：
省市从名字开头的城市 / 省份照 ERP 已有客户档案里写过的猜（`guess_place`），地区照同省客户最多的那个（`region_of`）——
都是这家 ERP 自己的数据，代码里不写地区表。档案其余几格（国家、币种、开票、结算方式、最小面积…）取本厂资料
`erp.customer_defaults`，没配就不新建客户。
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from bll.erp_api import catalog
from bll.erp_api.session import ErpError

CUSTOMER_MODEL_PATH = "/app/model/Customer.js"
_PROVINCE_SUFFIX = ("特别行政区", "维吾尔自治区", "壮族自治区", "回族自治区", "自治区", "省", "市")


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


# ---------------------------------------------------------------- 项目

def project_named(session, ct_no: str, name: str) -> dict | None:
    """这个客户名下名字逐字相同的项目（几个同名取编号最大的那个 = 最新建的）。"""
    name = _s(name)
    same = [p for p in catalog.projects(session, ct_no) if _s(p.get("ProjectName")) == name]
    return max(same, key=lambda p: _s(p.get("ProjectCode"))) if same else None


def create_project(session, name: str, customer: dict, *, salesman_id: str = "") -> tuple[dict, bool]:
    """在 ERP 里给这个客户建一个项目。返回 ({ProjectCode, ProjectName}, 这一次是不是新建的)。"""
    name, ct_no = _s(name), _s((customer or {}).get("CTNo"))
    if not name:
        raise ErpError("没有项目名称，项目没有建。", code="plan")
    if not ct_no:
        raise ErpError("客户在 ERP 里还没对上，项目没有建。", code="plan")
    found = project_named(session, ct_no, name)
    if found is not None:
        return found, False
    session.post_json("/Project/Add", {
        "Id": 0, "ProjectCode": name, "ProjectName": name, "EndDate": "", "CTNo": ct_no,
        "CTName": _s(customer.get("CTName")), "FMemo": "", "Placed": "T", "BPID": _s(salesman_id), "DiscdRate": 0})
    found = project_named(session, ct_no, name)
    if found is None:
        raise ErpError(f"ERP 说项目「{name}」建好了，但查不到。", code="verify")
    return found, True


# ---------------------------------------------------------------- 客户

@dataclass
class NewCustomer:
    """人在窗里填的新客户（值原样交给 ERP）。`project` = 第一个项目的名字（空着用客户名）。"""
    name: str
    fcat: str = ""
    province: str = ""
    city: str = ""
    region: str = ""
    salesman: str = ""
    salesman_id: str = ""
    contract: bool = False
    linkman: str = ""
    tel: str = ""
    project: str = ""

    def first_project(self) -> str:
        return _s(self.project) or _s(self.name)

    def problems(self) -> list[str]:
        """不建的理由（一条一句，不带句号）。"""
        missing = [label for label, value in (("名称", self.name), ("统计分类", self.fcat), ("省份", self.province),
                                              ("地区", self.region), ("业务员", self.salesman)) if not _s(value)]
        return [f"新建客户没填{'、'.join(missing)}"] if missing else []


def customer_options(session) -> dict:
    """新客户那几格能挑的：{"fcats": […], "regions": […], "provinces": […], "salesmen": [(名字, 编号)…]}。
    统计分类、地区是 ERP 数据字典里的（客户分类 sdCTFL、客户区域 sdCTWL），省份是 ERP 地区表里「中国」下面的。"""
    def names(dicttype: str) -> list[str]:
        rows = catalog.records(session.get_json("/DataDict/List", {"dicttype": dicttype}))
        return [_s(r.get("Name")) for r in rows if _s(r.get("Name")) and _s(r.get("Placed") or "T") == "T"]

    countries = catalog.records(session.get_json("/Province/ListByParent", {"parent": "0"}))
    china = next((_s(r.get("Code")) for r in countries if _s(r.get("Names")) == "中国"), "")
    provinces = ([_s(r.get("Names")) for r in catalog.records(session.get_json("/Province/ListByParent", {"parent": china}))
                  if _s(r.get("Names"))] if china else [])
    return {"fcats": names("sdCTFL"), "regions": names("sdCTWL"), "provinces": provinces, "salesmen": salesmen(session)}


def salesmen(session) -> list[tuple[str, str]]:
    """ERP 业务员名单 [(名字, 编号)…]（`/ReportForm/CombData?code=88`，同 `sales_contract.salesman_id` 认的那一份）。
    录单窗业务员那一格的下拉、录之前核对业务员都用它（2026-12-02）。"""
    return [(_s(r.get("OpName")), _s(r.get("OpID"))) for r in
            catalog.records(session.get_json("/ReportForm/CombData", {"code": 88})) if _s(r.get("OpName"))]


def _short(place: str) -> str:
    place = _s(place)
    for suffix in _PROVINCE_SUFFIX:
        if place.endswith(suffix) and len(place) > len(suffix) + 1:
            return place[: -len(suffix)]
    return place


def guess_place(name: str, customers: list[dict]) -> tuple[str, str]:
    """(省份, 城市)：名字开头是 ERP 已有客户档案里写过的城市（去掉「市」）就取那个城市和它的省；
    是省份就只取省。认不出回 ("", "")。"""
    name = _s(name)
    cities: dict = {}
    provinces: dict = {}
    for c in customers:
        prov, city = _s(c.get("FProvince")), _s(c.get("FCITY"))
        if city and prov:
            cities.setdefault(city, Counter())[prov] += 1
        if prov:
            provinces[_short(prov)] = prov
    for city in sorted(cities, key=lambda x: -len(_short(x))):
        short = _short(city)
        if len(short) >= 2 and name.startswith(short):
            return cities[city].most_common(1)[0][0], city
    for short in sorted(provinces, key=len, reverse=True):
        if len(short) >= 2 and name.startswith(short):
            return provinces[short], ""
    return "", ""


def region_of(province: str, customers: list[dict]) -> str:
    """同省的客户最多写的地区（FSort）；没有回空。"""
    votes = Counter(_s(c.get("FSort")) for c in customers
                    if _s(c.get("FProvince")) == _s(province) and _s(c.get("FSort")))
    return votes.most_common(1)[0][0] if votes else ""


def customer_named(customers: list[dict], name: str) -> dict | None:
    """客户清单里名称或简称（归一之后）就是这个名字的那一家；几家都是回 None（不替人挑）。"""
    from bll.erp_api import match

    want = match.norm(name)
    same = [c for c in customers if want and want in (match.norm(c.get("CTName")), match.norm(c.get("CTFName")))]
    return same[0] if len(same) == 1 else None


def _full_record(session, ct_no: str) -> dict | None:
    for row in catalog.records(session.get_json("/Customer/List", {"CTNo": ct_no, "page": 1, "start": 0, "limit": 20})):
        if _s(row.get("CTNo")) == ct_no:
            return row
    return None


def create_customer(session, new: NewCustomer, settings: dict) -> tuple[dict, bool]:
    """在 ERP 里建这个客户（未启用）。返回 (客户 {CTNo, CTName, …}, 这一次是不是新建的)；同名的已经有了就用它。"""
    problems = new.problems()
    if problems:
        raise ErpError("客户没有建：" + "；".join(problems) + "。", code="plan")
    defaults = settings.get("customer_defaults") or {}
    if not defaults:
        raise ErpError("本厂资料里没配 ERP 新客户的缺省值（erp.customer_defaults），客户没有建。", code="plan")
    name = _s(new.name)
    existing = customer_named(catalog.customers(session, refresh=True), name)
    if existing is not None:
        return existing, False
    code = _s(settings.get("customer_menu_code")) or "2008"
    issued = session.post_form("/CodeFormat/MaxCode", {"code": code, "parentcode": "", "FPrefix": ""}) or {}
    ct_no = _s(issued.get("maxcode"))
    if not ct_no:
        raise ErpError("ERP 没给新客户编号，客户没有建。", code="data")
    taken = session.post_form("/CodeFormat/ExistCode", {"id": int(issued.get("Id") or 0), "code": ct_no,
                                                        "parentcode": "", "menucode": code})
    if isinstance(taken, dict) and taken.get("result"):
        raise ErpError(f"ERP 说新客户编号 {ct_no} 已经有了，客户没有建。", code="refused")
    from bll.erp_api.order_push import model_fields

    fields = model_fields(session.get_text(CUSTOMER_MODEL_PATH))
    if "CTNo" not in fields or "CTName" not in fields:
        raise ErpError("读不出 ERP 客户档案的字段表，客户没有建。", code="data")
    body = dict(fields)
    body.update(defaults)
    body.update({
        "Id": 0, "CTNo": ct_no, "CTName": name, "CTFName": name, "PrimaryNo": ct_no, "PrimaryName": name,
        "FCat": _s(new.fcat), "FProvince": _s(new.province), "FCITY": _s(new.city), "FREGION": "",
        "FSort": _s(new.region), "BPID": _s(new.salesman_id), "BPName": _s(new.salesman),
        "IsHT": "T" if new.contract else "F", "Linkman": _s(new.linkman), "FTel": _s(new.tel), "Placed": "F",
        "OPID": _s(issued.get("usercode")), "OPName": _s(issued.get("username")),
        "CrtDate": _s(issued.get("shortdate")), "AttachCode": _s(issued.get("attachcode"))})
    session.post_json("/Customer/Add", body)
    row = _full_record(session, ct_no)
    if row is None:
        raise ErpError(f"ERP 说客户「{name}」建好了，但查不到 {ct_no}。", code="verify")
    return {k: _s(row.get(k)) for k in catalog.CUSTOMER_KEYS}, True


def enable_customer(session, ct_no: str) -> None:
    """启用（同客户管理里点「启用」：那一行 Placed 改 T 再存）。已经启用了不再动；启用不了照 ERP 原话抛。"""
    row = _full_record(session, _s(ct_no))
    if row is None:
        raise ErpError(f"ERP 里查不到客户 {ct_no}，没有启用。", code="verify")
    if _s(row.get("Placed")) == "T":
        return
    session.post_json("/Customer/Edit", dict(row, Placed="T"))
    row = _full_record(session, _s(ct_no))
    if row is None or _s(row.get("Placed")) != "T":
        raise ErpError(f"ERP 里的客户 {ct_no} 没有启用成。", code="verify")


def set_up_customer(session, new: NewCustomer, settings: dict, *, known: str = "",
                    on_created=None) -> tuple[dict, dict | None, bool]:
    """新客户的整套：建客户 → 建第一个项目 → 启用（顺序是 ERP 定的，见文件头）。返回 (客户, 第一个项目, 是不是这一次建的)。

    `known`：上一次已经建好的客户编号（断了再录）——不再建客户，接着建项目、启用。`on_created(客户编号)`：客户一建好就交给
    调用方记账。同名的客户 ERP 里早就有了：用它，**不替它建项目、不替它启用**（那是别人的档案，停用也许是有意的），项目回 None。"""
    if _s(known):
        row = _full_record(session, _s(known))
        if row is None:
            raise ErpError(f"上一次建的客户 {known} 在 ERP 里查不到了，没有录。", code="verify")
        from bll.erp_api.match import norm

        if norm(row.get("CTName")) != norm(new.name):     # 号会被重新发出去：这个编号现在是别家的档案，不碰它
            raise ErpError(f"上一次建的客户 {known} 在 ERP 里现在是「{_s(row.get('CTName'))}」，不是「{new.name}」，没有录。",
                           code="verify")
        customer, created = {k: _s(row.get(k)) for k in catalog.CUSTOMER_KEYS}, True
    else:
        customer, created = create_customer(session, new, settings)
        if not created:
            return customer, None, False
        if on_created is not None:
            on_created(customer["CTNo"])
    project, _ = create_project(session, new.first_project(), customer, salesman_id=new.salesman_id)
    enable_customer(session, customer["CTNo"])
    catalog.remember_customer(session.host, customer)
    return customer, project, created
