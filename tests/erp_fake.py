"""测试用的假 LKD ERP（2026-11-17，`bll/erp_api`）。

接口的形状照 2026-11-18 在真 ERP 上看到的：登录成功回主界面（200）、没登录的请求 302；取号回 maxcode / Id / shortdate…；
表头 `/SellOrder/Edit` 收整条 JSON；`/SellOrder/RapidInput` 收 lines JSON、明细 FLine 是字串；`/SellOrder/QuickEditLine`
按 column 改一格、改宽高数量单价时重算面积金额（面积不足 MinMJ 按 MinMJ）。前端模型脚本是照真 ERP 的写法造的一小份，
**不是 LKD 的源码**。
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx

ORIGIN = "https://erp.example.com"
URL = ORIGIN + "/"

LOGIN_PAGE = """<html><form action="/Index/doLogin" method="post">
<input name="LoginName" /><input name="PassWord" type="password" />
<input type='hidden' name='login2krnd' id='login2krnd' value='abc123' />
<div id="l-l-msg">{msg}</div></form></html>"""
APP_PAGE = "<html><title>加工系统</title><script src='/App/app.js'></script></html>"

MODEL_JS = """Ext.define('XZ.model.SellOrder', {
    extend: 'Framework.base.DirectModel',
    idProperty: 'DJID',
    fields: [{
        name: 'DJID',
        type: 'int'
    }, {
        name: 'DJNo',
        type: 'string'
    }, {
        name: 'DJDate',
        type: 'string'
    }, {
        name: 'JHDate',
        type: 'string',
        defaultValue: () => '2099-01-01'
    }, {
        name: 'SoType',
        type: 'string'
    }, {
        name: 'CTNo',
        type: 'string'
    }, {
        name: 'CTName',
        type: 'string'
    }, {
        name: 'ExRate',
        type: 'float'
    }, {
        name: 'Country',
        type: 'string',
        defaultValue: '中国'
    }, {
        name: 'Placed',
        type: 'string',
        defaultValue: 'F'
    }, {
        name: 'MinMJ',
        type: 'float'
    }, {
        name: 'Tax',
        type: 'float',
        defaultValue: 0
    }, {
        name: 'IsSize',
        type: 'boolean',
        calculate: data => data && data.SizeQR === 'T'
    }, {
        name: 'QltyMem',
        type: 'string'
    }],
    identityField: 'DJID',
    proxy: {
        type: 'ajax',
        api: { create: '/SellOrder/Edit' }
    }
})"""

PRODUCTS = [
    {"FID": 196, "ItemID": 186, "ItemNo": "6(C)", "ItemName": "6mm白玻", "KindName": "白玻", "Placed": "T"},
    {"FID": 2018, "ItemID": 2001, "ItemNo": "T12(SY)+12Ar(结)+T12(SC)",
     "ItemName": "12mm超白双银Low-e钢化+12Ar(结)+12mm超白钢化", "KindName": "镀膜中空", "Placed": "T"},
    {"FID": 300, "ItemID": 310, "ItemNo": "T8(SC)", "ItemName": "8mm超白钢化", "KindName": "钢化", "Placed": "T"},
    {"FID": 301, "ItemID": 311, "ItemNo": "T8(SC)-X", "ItemName": "8mm超白钢化（旧）", "KindName": "钢化", "Placed": "F"},
]
CUSTOMERS = [
    {"CTNo": "00031", "CTName": "样品", "CTFName": "样品", "FCat": "散户", "BPName": "", "IsHT": "F"},
    {"CTNo": "01169", "CTName": "嘉林建设集团有限公司", "CTFName": "嘉林", "FCat": "幕墙公司", "BPName": "翟某",
     "IsHT": "F"},
    {"CTNo": "00300", "CTName": "沧州耀达玻璃制品有限公司", "CTFName": "耀达", "FCat": "玻璃公司", "BPName": "邱某",
     "IsHT": "F"},
    {"CTNo": "01909", "CTName": "天津盛某建筑工程有限公司", "CTFName": "天津盛某建筑工程有限公司", "FCat": "幕墙公司",
     "BPName": "邱某", "IsHT": "T"},
]
PROJECTS = {"01169": [{"ProjectCode": "002620", "ProjectName": "尊御府", "Placed": "T"},
                      {"ProjectCode": "002794", "ProjectName": "烟台富饶中心", "Placed": "T"}]}


class FakeErp:
    """`FakeErp().transport()` 交给 `ErpSession(transport=…)`。"""

    def __init__(self, *, password: str = "pw", min_mj: float = 0.5):
        self.password = password
        self.min_mj = min_mj
        self.sessions: set = set()
        self.orders: dict = {}
        self.lines: dict = {}
        self.next_no = 100
        self.next_line_id = 9000
        self.calls: list = []
        self.logins = 0
        self.headers_posted: list = []
        self.existing_code = False
        self.wrong_length_on_line: int | None = None
        self.expire_once_at: str = ""

    # ---- 工具 ----
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def paths(self) -> list[str]:
        return [p for _m, p in self.calls]

    @staticmethod
    def _json(data, status: int = 200) -> httpx.Response:
        return httpx.Response(status, json=data)

    def _form(self, request: httpx.Request) -> dict:
        return {k: v[0] for k, v in parse_qs(request.content.decode("utf-8"), keep_blank_values=True).items()}

    def _recalc(self, row: dict) -> None:
        area = round(row["Length"] * row["Width"] / 1e6, 4)
        row["PMJ"] = area
        row["ZMJ"] = round(area * row["Num"], 4)
        row["ZJSMJ"] = round(max(area, self.min_mj) * row["Num"], 4)
        row["ZTaxAmt"] = round(row["ZJSMJ"] * row["Price"], 2)

    def _sum(self, djno: str) -> None:
        head = self.orders.get(djno)
        if head is None:
            return
        rows = self.lines.get(djno, [])
        head["SumNum"] = sum(r["Num"] for r in rows)
        head["SumMJ"] = round(sum(r["ZMJ"] for r in rows), 4)
        head["ZJSMJ"] = round(sum(r["ZJSMJ"] for r in rows), 4)
        head["ZTaxAmt"] = round(sum(r["ZTaxAmt"] for r in rows), 2)

    # ---- 分发 ----
    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        cookie = request.headers.get("cookie", "")
        sid = cookie.split("ASP.NET_SessionId=")[-1].split(";")[0] if "ASP.NET_SessionId=" in cookie else ""
        logged = sid in self.sessions
        if path == "/" and request.method == "GET":
            return httpx.Response(200, text=APP_PAGE if logged else LOGIN_PAGE.format(msg=""),
                                  headers={"content-type": "text/html; charset=utf-8"})
        if path == "/Index/doLogin":
            form = self._form(request)
            if form.get("PassWord") != self.password or form.get("isclient") != "0":
                return httpx.Response(200, text=LOGIN_PAGE.format(msg="密码错误！"),
                                      headers={"content-type": "text/html; charset=utf-8"})
            self.logins += 1
            new = f"s{self.logins}"
            self.sessions.add(new)
            return httpx.Response(200, text=APP_PAGE, headers={"content-type": "text/html; charset=utf-8",
                                                               "set-cookie": f"ASP.NET_SessionId={new}; path=/"})
        if self.expire_once_at and path == self.expire_once_at:
            self.expire_once_at = ""
            self.sessions.clear()
            logged = False
        if not logged:
            return httpx.Response(302, headers={"location": "/Index/Login"})
        params = dict(request.url.params)
        if path == "/app/model/SellOrder.js":
            return httpx.Response(200, text=MODEL_JS, headers={"content-type": "application/javascript"})
        if path == "/BaseItemKind/List":
            return self._json([{"KindNo": "01", "KindName": "玻璃", "children": []}])
        if path == "/BaseItem/List":
            return self._json(PRODUCTS if params.get("kind") == "01" else [])
        if path == "/Customer/List":
            rows = [c for c in CUSTOMERS if not params.get("CTNo") or c["CTNo"] == params["CTNo"]]
            return self._json({"success": True, "records": rows})
        if path == "/Project/List":
            return self._json(PROJECTS.get(params.get("ctno", ""), []))
        if path == "/CodeFormat/MaxCode":
            self.next_no += 1
            return self._json({"usercode": "2026017", "username": "张三", "shortdate": "2026-11-18",
                               "maxcode": f"JX261118{self.next_no:03d}", "Id": str(14000 + self.next_no),
                               "attachcode": "A-1", "Currency": "人民币", "ExRate": 1.0, "versionno": 0})
        if path == "/CodeFormat/ExistCode":
            return self._json({"result": self.existing_code, "mcode": ""})
        if path == "/SellOrder/Edit":
            body = json.loads(request.content.decode("utf-8"))
            self.headers_posted.append(body)
            head = dict(body)
            head.update({"SumNum": 0, "SumMJ": 0, "ZJSMJ": 0, "ZTaxAmt": 0})
            self.orders[body["DJNo"]] = head
            return self._json({"success": True})
        if path == "/SellOrder/List":
            if params.get("DJNo"):
                head = self.orders.get(params["DJNo"])
                return self._json({"success": True, "records": [head] if head else []})
            return self._json({"success": True, "records": [{"DJNo": "JX261118001", "DJID": 1, "FHType": "自提",
                                                             "ProjectName": "旧项目", "Needinv": 1}]})
        if path == "/SellOrder/Line":
            return self._json(self.lines.get(params.get("djno", ""), []))
        if path == "/SellOrder/RapidInput":
            form = self._form(request)
            rows = self.lines.setdefault(form["DJNo"], [])
            for spec in json.loads(form["lines"]):
                self.next_line_id += 1
                length = spec["Length"] + (1 if self.wrong_length_on_line == spec["FLine"] else 0)
                row = {"ID": self.next_line_id, "DJNo": form["DJNo"], "FLine": str(spec["FLine"]),
                       "ItemID": spec["ItemID"], "ItemName": spec["ItemName"], "Item": "", "Length": float(length),
                       "Width": float(spec["Width"]), "Num": spec["Num"], "Price": 0.0}
                self._recalc(row)
                rows.append(row)
            self._sum(form["DJNo"])
            return self._json({"success": True})
        if path == "/SellOrder/QuickEditLine":
            form = self._form(request)
            for row in self.lines.get(form["djno"], []):
                if str(row["ID"]) == form["fid"]:
                    col = form["column"]
                    row[col] = float(form["val"]) if col in ("Price", "Length", "Width") else form["val"]
                    self._recalc(row)
                    if form.get("preventDJCalc") == "0":
                        self._sum(form["djno"])
                    return self._json({"success": True, "info": row})
            return self._json({"success": False, "error": "找不到明细"})
        if path == "/SellOrder/DelLine":
            form = self._form(request)
            ids = set(form["ids"].split(","))
            self.lines[form["djno"]] = [r for r in self.lines.get(form["djno"], []) if str(r["ID"]) not in ids]
            self._sum(form["djno"])
            return self._json({"success": True})
        return httpx.Response(404, text="not found")
