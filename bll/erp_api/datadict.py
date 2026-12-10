"""录进 ERP 时在 ERP 数据字典里加一条（或启用一条）：中空胶深、包装方式、运输方式、其他费用（附加费名称）（2026-12-04）。零 Qt。

用户 2026-12-04：「胶深也需要能新建啊，所有在erp里可以新建的都需要能新建」，问过之后勾了「胶深档」「包装方式、运输方式」「附加费名称」。
这四样在 ERP 里都是数据字典里的一条。加一条走哪个接口、交哪几格，2026-12-04 用一位营运的 ERP 账号只读探过
（`tools/erp_dict_probe.py` 与读回来的前端脚本，全是 GET，探的结果在开发机 `build/erp_probe/`、不进 git）：

- 胶深在「生产字典」窗（菜单 2006、控制器 ProduceDicts、前端模型 `XZ.model.ProduceDict`）；包装方式、运输方式、其他费用在
  「销售字典」窗（菜单 2007、SaleDicts、`XZ.model.SaleDict`）。两个模型的 proxy 一样：create `/DataDict/Add`、update `/DataDict/Edit`、
  read `/DataDict/List1?ext=dd|sd`（带 dicttype 与 Placed：T 启用 / F 停用 / 空 = 全部）、destroy `/DataDict/Delete`。
- ERP 窗里点「新建」（`Framework.base.BaseController.doCreate → maxCode`）：POST `/CodeFormat/MaxCode` {code: 菜单, parentcode: 字典类别,
  FPrefix: ""} 拿编码 maxcode 与 Id（Id 填进 FID）、sortNo（大于 0 才填排序号）、versionno（填 add_VersionNo）；人填名称点保存
  （`doExist`）：POST `/CodeFormat/ExistCode` {id, code, parentcode: 字典类别, menucode: 菜单}，result 为真 = 编码已经有了；
  再 `record.save()`：整条记录（writeAllFields）JSON 交给 `/DataDict/Add`。新的一条模型缺省 Placed = F（停用）；窗里点「启用」
  （`doUse`）= 那一行 Placed 改 T、Status 改 1，整条交给 `/DataDict/Edit`。
- **胶深的编码就是那个数**：生产字典窗保存时，胶深 / 中空厚度 / 玻璃厚度这几本要求编码是数字、且等于名称去掉 mm（「16mm」编码 16），
  不等就问人要不要改成那个数。所以胶深只收「数字 + mm」，编码照名称来，不用 MaxCode 给的那个。
- 下拉读的是 `/DataDict/List` / `/DataDict/DefinePro`，**只交启用着的**；锦绣前程的字典里停用着不少（运输方式里的「代办货运」「快递」、
  其他费用里的「打孔费」…），所以先按名字在全部里找：启用着的直接用、停用着的启用它（同 ERP 窗里点「启用」），都没有才新加一条，
  不在 ERP 里多出同名的两条。

**录的时候才写**（同新建客户、产品：`order_push.execute` 最前面、建客户之前），窗里只记人挑了「新建」；写完回读，读不到不算成。
名字比较用 `match.norm`（全半角、大小写、空白不分）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bll.erp_api import catalog, match
from bll.erp_api.session import ErpError


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


@dataclass(frozen=True)
class Kind:
    key: str            # 我们这边的叫法：glue / pack / tran / fee
    dicttype: str       # ERP 字典类别
    ext: str            # List1 的 ext：dd 生产字典 / sd 销售字典
    menu: str           # 菜单编码（MaxCode / ExistCode 用）
    label: str          # ERP 里这本字典的名字（DictName）
    model: str          # 前端模型脚本（读字段表）


KINDS = {
    "glue": Kind("glue", "ddItemHJPly", "dd", "2006", "中空胶深", "/app/model/ProduceDict.js"),
    "pack": Kind("pack", "sdPackType", "sd", "2007", "包装方式", "/app/model/SaleDict.js"),
    "tran": Kind("tran", "sdTranType", "sd", "2007", "运输方式", "/app/model/SaleDict.js"),
    "fee": Kind("fee", "sdOtherFee", "sd", "2007", "其他费用", "/app/model/SaleDict.js"),
}
#: 名称最长几个字（ERP 那一格多长没探到；照现有最长的「单面贴膜+标准木箱（室外面）」留余量）
MAX_NAME = 40
_GLUE = re.compile(r"^(\d+(?:\.\d+)?)\s*mm$", re.I)
#: 生产字典窗那两格的缺省（人工系数、电费系数，表单里藏着、值 1）
_DD_DEFAULTS = {"LaborRatio": 1.0, "ElectricRatio": 1.0}


def kind(key: str) -> Kind:
    try:
        return KINDS[key]
    except KeyError:
        raise ErpError(f"认不出要加的是哪一本字典（{key}）。", code="plan") from None


def glue_name(text) -> str:
    """胶深写成 ERP 那样（「18mm」）；不是「数字 + mm」（光写个数也认）回空串。"""
    raw = _s(text).replace("ＭＭ", "mm").replace("ｍｍ", "mm")
    m = _GLUE.match(raw) or re.match(r"^(\d+(?:\.\d+)?)$", raw)
    if not m:
        return ""
    num = m.group(1)
    if "." in num:
        num = num.rstrip("0").rstrip(".")
    return f"{num}mm"


def clean(key: str, name) -> str:
    """人填的名字整理一下：胶深写成「18mm」，别的去掉首尾空白。"""
    return glue_name(name) if key == "glue" else _s(name)


def name_problem(key: str, name) -> str:
    """这个名字能不能加（纯函数；不看 ERP 里有没有）：空串 = 能。"""
    k = kind(key)
    text = _s(name)
    if not text:
        return f"{k.label}没写名字"
    if key == "glue" and not glue_name(text):
        return f"胶深要写成「数字+mm」（例如 16mm），「{text}」不是"
    if len(text) > MAX_NAME:
        return f"{k.label}的名字超过 {MAX_NAME} 个字"
    return ""


def entries(session, key: str) -> list[dict]:
    """这本字典的全部条目（启用的、停用的都在）。"""
    k = kind(key)
    return catalog.records(session.get_json("/DataDict/List1", {"ext": k.ext, "dicttype": k.dicttype, "Placed": ""}))


def find(rows: list[dict], name) -> dict | None:
    """同名的那一条（`match.norm` 比）；启用着的排前面。"""
    want = match.norm(name)
    hits = [r for r in rows if want and match.norm(r.get("Name")) == want]
    hits.sort(key=lambda r: 0 if _s(r.get("Placed")) == "T" else 1)
    return hits[0] if hits else None


def glue_conflict(rows: list[dict], name: str) -> str:
    """胶深「name」和 ERP 胶深字典里已有的对不对得上（编码要等于那个数）：对不上回原因，空串 = 没冲突。
    真 ERP 里有一档「7mm」编码是 14：照层上的「7mm」拼的产品编号接 -7、ERP 自己拼接 -14，对不上（同 `new_product.hj_options`）。"""
    code = _s(name)[:-2]
    same = find(rows, name)
    if same is not None and _s(same.get("Code")) != code:
        return f"ERP 胶深里「{_s(same.get('Name'))}」的编码是 {_s(same.get('Code'))}，不是 {code}"
    other = next((r for r in rows if _s(r.get("Code")) == code and match.norm(r.get("Name")) != match.norm(name)), None)
    if other is not None:
        return f"ERP 胶深里编码 {code} 已经是「{_s(other.get('Name'))}」"
    return ""


def _enable(session, k: Kind, row: dict) -> dict:
    """同 ERP 窗里点「启用」：那一行 Placed 改 T、Status 改 1，整条交给 `/DataDict/Edit`；回读启用着的那一条。"""
    session.post_json("/DataDict/Edit", dict(row, Placed="T", Status="1"))
    back = find(entries(session, k.key), row.get("Name"))
    if back is None or _s(back.get("Placed")) != "T":
        raise ErpError(f"ERP {k.label}里的「{_s(row.get('Name'))}」没有启用成。", code="verify")
    return back


def _body(session, k: Kind, name: str, code: str, issued: dict) -> dict:
    from bll.erp_api.order_push import model_fields

    fields = model_fields(session.get_text(k.model))
    if not all(f in fields for f in ("Code", "Name", "DictType")):
        raise ErpError(f"读不出 ERP {k.label}字典的字段表，没有加。", code="data")
    body = dict(fields)
    if k.ext == "dd":
        body.update({f: v for f, v in _DD_DEFAULTS.items() if f in fields})
    body.update({
        "FID": int(issued.get("Id") or 0), "Code": code, "Name": name, "DictType": k.dicttype, "DictName": k.label,
        "Sys": "F", "Placed": "F", "SeqNo": 0, "Memo": "", "add_VersionNo": issued.get("versionno") or 0})
    try:
        sort_no = float(issued.get("sortNo") or 0)
    except (TypeError, ValueError):
        sort_no = 0.0
    if sort_no > 0 and "SortNo" in fields:
        body["SortNo"] = sort_no
    return body


def ensure(session, key: str, name) -> tuple[dict, str]:
    """在 ERP 这本字典里备好这个名字：回 (那一条, 怎么来的)，怎么来的 = had（本来就启用着）/ enabled（停用着、启用了）/
    created（新加的）。加不成、启用不成抛 ErpError（ERP 自己说的原因照抄）。"""
    k = kind(key)
    why = name_problem(key, name)
    if why:
        raise ErpError(f"没有加：{why}。", code="plan")
    name = clean(key, name)
    rows = entries(session, key)
    if key == "glue":
        conflict = glue_conflict(rows, name)
        if conflict:
            raise ErpError(f"「{name}」没有加：{conflict}。", code="refused")
    hit = find(rows, name)
    if hit is not None:
        if _s(hit.get("Placed")) == "T":
            return hit, "had"
        return _enable(session, k, hit), "enabled"
    issued = session.post_form("/CodeFormat/MaxCode", {"code": k.menu, "parentcode": k.dicttype, "FPrefix": ""}) or {}
    code = name[:-2] if key == "glue" else _s(issued.get("maxcode"))
    if not code:
        raise ErpError(f"ERP 没给{k.label}的新编码，「{name}」没有加。", code="data")
    taken = session.post_form("/CodeFormat/ExistCode", {"id": int(issued.get("Id") or 0), "code": code,
                                                        "parentcode": k.dicttype, "menucode": k.menu})
    if isinstance(taken, dict) and taken.get("result"):
        raise ErpError(f"ERP 说{k.label}的编码 {code} 已经有了，「{name}」没有加。", code="refused")
    session.post_json("/DataDict/Add", _body(session, k, name, code, issued))
    back = find(entries(session, key), name)
    if back is None:
        raise ErpError(f"ERP 说{k.label}「{name}」加好了，但查不到。", code="verify")
    if _s(back.get("Placed")) != "T":
        back = _enable(session, k, back)
    return back, "created"


def said(key: str, name: str, how: str) -> str:
    """结果那句话里的一截（had 不说）。"""
    label = kind(key).label
    if how == "created":
        return f"在 ERP {label}里加了「{name}」"
    if how == "enabled":
        return f"启用了 ERP {label}里的「{name}」"
    return ""
