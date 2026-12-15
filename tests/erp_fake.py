"""测试用的假 LKD ERP（2026-11-17，`bll/erp_api`）。

接口的形状照 2026-11-18 在真 ERP 上看到的：登录成功回主界面（200）、没登录的请求 302；取号回 maxcode / Id / shortdate…；
表头 `/SellOrder/Edit` 收整条 JSON；`/SellOrder/RapidInput` 收 lines JSON、明细 FLine 是字串；`/SellOrder/QuickEditLine`
按 column 改一格、改宽高数量单价时重算面积金额（面积不足 MinMJ 按 MinMJ）。前端模型脚本是照真 ERP 的写法造的一小份，
**不是 LKD 的源码**。

2026-11-18 补上销售合同（`/SaleSoCtrl/*`、转合同 `/SellOrder/SaleSoTurn*`）与审核（尺寸确认、工艺确认、账款检查、
`/BillOperate/SHItem` + `BillPass`）：形状照那天在真 ERP 上建测试合同、挂测试单、审核再反审时看到的——合同审核要每行
填了核定提成点与返利；订单审核「按流程审批」一级一级走（`order_flow`），`max_level` 是这个账号最多能审到哪一级。

2026-12-02 补上生产任务单那一半（`bll/erp_api/tasks.py`，车间草稿本的 ERP 来源），同日照真 ERP 探到的样子改过：
任务单行 `Id`（内码）、`Wip` / `SumWips`、`ZNum`、`WGNum` / `WWGNum`（完工 / 未完工片数）、`CardNum`，`IsFinished` 恒是 F
（真 ERP 上它不是「走完了流程」，读的那边不许用它）；任务单明细 `/SellOrder/TaskLine?djno=订单号`（行上 `DJNo` 是任务单号、
`SoLineId` 订单明细第几行、`WorkCnt` 这一行的加工要求）；流程卡 `/StepCard/List?sodjno=`（一片一张，几层玻璃的产品每片
另有子卡 P01；`Wiping` 逐道状态；照真 ERP 卡号倒着排、第一张出两行）与 `/StepCard/Line?djno=卡号`（这张卡在哪一行）。
开关：`add_order`（直接摆一张订单进来；行上 `LCKNo` 给这一行的卡号，不给照片数顺着编）、`finish_task`、`drop_tasks`（反审）、
`reissue`（号被发给另一张订单）、`fail_tasks_once`，外加几个属性（`hide_task_state`、`no_cards`、`task_ref_on_lines`、翻页那三个）。

2026-12-14 补上明言AI 读 ERP 那一半（`bll/erp_api/orders_read.py`）：订单清单认检索栏那几格（`CTName` / `ctname` 按名字包含、
`CTNo` 逐字、`dstart` / `dend` 按 `datetype` 那一种日期，带了就一次全交回、不翻页，同真 ERP）；`add_order` 的明细能带
`FLPrice`（返利平方单价）/ `PFPrice`（销售合同价）/ `TransNo` / `TransID`（挂的销售合同与合同那一行的 LID）；`loose_filter`
开着时清单不筛、全交回（测本地再核一遍）。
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
    }, {
        name: 'LinkMan',
        type: 'string'
    }, {
        name: 'Linktel',
        type: 'string'
    }, {
        name: 'ProjectArea',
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
#: kind 01 那几个产品的层（`/BaseItem/Line`；工艺流程按片改的时候认第几片用），只有玻璃与中空层的几格
PRODUCT_LAYERS = {
    310: [{"ItemTag": "A", "FLine": 1, "LayType": "玻璃", "CItemName": "8mm超白钢化"}],
    2001: [{"ItemTag": "A", "FLine": 1, "LayType": "玻璃", "CItemName": "12mm超白双银Low-e钢化"},
           {"ItemTag": "1", "FLine": 2, "LayType": "中空", "CItemName": "12Ar(结)"},
           {"ItemTag": "B", "FLine": 3, "LayType": "玻璃", "CItemName": "12mm超白钢化"}],
    2002: [{"ItemTag": "A", "FLine": 1, "LayType": "玻璃", "CItemName": "12mm超白双银Low-e钢化"},
           {"ItemTag": "1", "FLine": 2, "LayType": "中空", "CItemName": "12Ar(结)"},
           {"ItemTag": "B", "FLine": 3, "LayType": "玻璃", "CItemName": "12mm超白彩釉钢化"}],
}
#: 带彩釉的那一个（`FakeErp.extra_products` 里放它才有）：「挑 ERP 现成的带这道工序的产品」用
GLAZED_PRODUCT = {"FID": 2019, "ItemID": 2002, "ItemNo": "T12(SY)+12Ar(结)+T12(CY)",
                  "ItemName": "12mm超白双银Low-e钢化+12Ar(结)+12mm超白彩釉钢化", "KindName": "镀膜中空", "Placed": "T"}
#: 工序字典（`/BaseItem/ProDict` 的 BaseWip）：照 2026-11-18 真 ERP 那一份的几道
BASE_WIP = [("防火", 0), ("外协钢化单片", 0), ("切割", 10), ("磨边", 28), ("切边", 70), ("打孔", 80), ("彩釉", 100),
            ("钢化", 160), ("外协钢化", 161), ("均质", 170), ("外协镀膜", 175), ("夹层合片", 201), ("夹层下架", 202),
            ("中空", 300), ("粘副框", 350), ("包装", 400)]
#: 产品的层（`/BaseItem/Line`）：照 2026-11-18 在真 ERP 上读的那几格造的一小份
LAYER_MODEL_JS = """Ext.define('XZ.model.BaseItemDtl', {
    extend: 'Framework.base.DirectModel',
    fields: [{ name: 'FID', type: 'int' }, { name: 'ItemID', type: 'int' }, { name: 'ItemTag', type: 'string' },
        { name: 'PreID', type: 'int' }, { name: 'LvlID', type: 'int' }, { name: 'CItemNo', type: 'string' },
        { name: 'CItemName', type: 'string' }, { name: 'LayType', type: 'string' }, { name: 'LayCptn', type: 'string' },
        { name: 'FLine', type: 'int' }, { name: 'Ply', type: 'float' }, { name: 'UseNum', type: 'int' },
        { name: 'PieceNum', type: 'int' }, { name: 'Color', type: 'string' }, { name: 'Wip', type: 'string' },
        { name: 'Ply1', type: 'string' }, { name: 'ItemGSType', type: 'string' }, { name: 'ItemJType', type: 'string' },
        { name: 'ItemHGas', type: 'string' }, { name: 'ItemHJType', type: 'string' }, { name: 'ItemHJPly', type: 'string' },
        { name: 'EndTag', type: 'string' }, { name: 'GPly', type: 'float' }, { name: 'PlySelect', type: 'boolean' },
        { name: 'ColorSelect', type: 'boolean', defaultValue: true }, { name: 'StructureType', type: 'string' }
    ],
    identityField: 'FID',
    keyFields: ['FID']
})"""
_INT_LAYER_KEYS = ("FID", "ItemID", "PreID", "LvlID", "FLine", "UseNum", "PieceNum")
HJ_DICT = [{"FName": "8mm", "Code": "8", "Name": "8mm(8)"}, {"FName": "10mm", "Code": "10", "Name": "10mm(10)"},
           {"FName": "12mm", "Code": "12", "Name": "12mm(12)"}, {"FName": "7mm", "Code": "14", "Name": "7mm(14)"}]
KIND_NAMES = {"0403": "双钢中空", "0419": "双银中空", "0309": "白玻夹层", "0404": "夹层中空"}
#: 产品定义窗那几个下拉的数据字典（`/DataDict/DefinePro?dicttype=`）与 ProDict 的强化 / 膜面：照 2026-12-04 读的 ERP 前端的形状造，
#: 和下面 COMPOSITES 那几层照 ERP 的拼法逐一拼得回去（`new_layer` 核拼法参数用）
LAYER_DICTS = {
    "ddItemGPly": [{"FName": f"{n}mm", "Code": str(n), "Name": f"{n}mm({n})"} for n in (5, 6, 8, 10, 12, 15)],
    "ddItemGColor": [{"FName": "超白", "Code": "SC", "Name": "超白", "NameMemo": "超白(SC)"},
                     {"FName": "白玻", "Code": "C", "Name": "白玻", "NameMemo": "白玻(C)"},
                     {"FName": "超白双银Low-e", "Code": "SY", "Name": "超白双银Low-e", "NameMemo": "超白双银Low-e(SY)"},
                     {"FName": "超白三银Low-e", "Code": "SS", "Name": "超白三银Low-e", "NameMemo": "超白三银Low-e(SS)[新]"}],
    "ddItemHPly": [{"FName": f"{n}mm", "Code": str(n), "Name": f"{n}mm({n})"} for n in (9, 12, 15, 16)],
    "ddItemHGas": [{"FName": "空气", "Code": "A", "Name": "空气(A)"}, {"FName": "氩气", "Code": "Ar", "Name": "氩气(Ar)"}],
    "ddItemHFType": [{"FName": "铝条", "Code": "", "Name": "铝条"}, {"FName": "暖边", "Code": "暖边", "Name": "暖边(暖边)"}],
    "ddItemHJType": [{"FName": "结", "Code": "结", "Name": "结(结)"}, {"FName": "丁", "Code": "丁", "Name": "丁(丁)"}],
    "ddItemIPly": [{"FName": f"{n}mm", "Code": str(n), "Name": f"{n}mm({n})"} for n in ("0.76", "1.14", "1.52", "2.28")],
    "ddItemJColor": [{"FName": "透明", "Code": "C", "Name": "透明(C)"}, {"FName": "灰", "Code": "H", "Name": "灰(H)"}],
    "ddItemJType": [{"FName": "PVB", "Code": "PVB", "Name": "PVB(PVB)"}, {"FName": "SGP", "Code": "SGP", "Name": "SGP(SGP)"}],
}
STYPE = [{"FName": "钢化", "Name": "钢化(T)"}, {"FName": "半钢化", "Name": "半钢化(B)"}, {"FName": "无处理", "Name": "无处理"}]
SURDEAL = [{"FName": "磨砂", "Code": "01", "Name": "磨砂(M)"}, {"FName": "彩釉", "Code": "02", "Name": "彩釉(CY)"}]


def _glass(no, name, ply, color, wip, gs="钢化"):
    return {"LayType": "玻璃", "LayCptn": "玻璃", "CItemNo": no, "CItemName": name, "Ply": float(ply), "UseNum": 1.0,
            "PieceNum": 1.0, "Color": color, "Wip": wip, "Ply1": f"{ply}mm", "ItemGSType": gs, "ItemJType": "",
            "ItemHGas": "", "ItemHJType": "", "ItemHJPly": "", "GPly": float(ply), "PreID": 0, "LvlID": 1}


def _film(no, name, ply):
    return {"LayType": "夹层", "LayCptn": "夹层", "CItemNo": no, "CItemName": name, "Ply": float(ply), "UseNum": 1.0,
            "PieceNum": 0.0, "Color": "透明(C)", "Wip": "", "Ply1": f"{ply}mm", "ItemGSType": "", "ItemJType": "PVB(PVB)",
            "ItemHGas": "", "ItemHJType": "", "ItemHJPly": "", "GPly": float(ply), "PreID": 0, "LvlID": 1}


def _gap(no, ply, gas, hj):
    return {"LayType": "中空", "LayCptn": "中空间隔物", "CItemNo": no, "CItemName": no, "Ply": float(ply), "UseNum": 1.0,
            "PieceNum": 0.0, "Color": "", "Wip": "", "Ply1": f"{ply}mm", "ItemGSType": "", "ItemJType": "",
            "ItemHGas": gas, "ItemHJType": "结(结)", "ItemHJPly": hj, "GPly": float(ply), "PreID": 0, "LvlID": 1}


_HOLLOW_WIP = "切割,磨边,钢化,中空,包装"
_LAM_HOLLOW_WIP = "切割,磨边,钢化,夹层合片,夹层下架,中空,包装"
#: 中空产品（`FakeErp(composites=True)` 才有，免得改了别的用例对产品的候选）：编号、名字照 ERP 的拼法
COMPOSITES = [
    ({"ItemID": 3001, "ItemNo": "T8(SY)+12A(结)+T8(SC)-10", "ItemName": "8mm超白双银Low-e钢化+12A(结)+8mm超白钢化",
      "FKind": "0403", "PMJRate": 0.0, "JGDays": 0, "ZKType": "", "ItemFName": "8mm超白双银Low-e钢化+12A(结)+8mm超白钢化"},
     [_glass("T8(SY)", "8mm超白双银Low-e钢化", 8, "超白双银Low-e", _HOLLOW_WIP), _gap("12A(结)", 12, "空气(A)", "10mm"),
      _glass("T8(SC)", "8mm超白钢化", 8, "超白", _HOLLOW_WIP)]),
    ({"ItemID": 3002, "ItemNo": "T12(SC)+12Ar(结)+T12(SC)-10", "ItemName": "12mm超白钢化+12Ar(结)+12mm超白钢化",
      "FKind": "0403", "PMJRate": 0.0, "JGDays": 0, "ZKType": "单腔", "ItemFName": "12mm超白钢化+12Ar(结)+12mm超白钢化"},
     [_glass("T12(SC)", "12mm超白钢化", 12, "超白", _HOLLOW_WIP), _gap("12Ar(结)", 12, "氩气(Ar)", "10mm"),
      _glass("T12(SC)", "12mm超白钢化", 12, "超白", _HOLLOW_WIP)]),
    # 夹层中空：ERP 存成虚拟层 A（LvlID 1）挂着 AA / A1 / AB（LvlID 2），名字里常见只剩半边的分组括号（真库 3392 就这样）
    ({"ItemID": 3003, "ItemNo": "(T8(SC)+1.52PVB(C)+T8(SC))+16A(结)+T12(SC)-9",
      "ItemName": "8mm超白钢化+1.52PVB(透明)+8mm超白钢化)+16A(结)+12mm超白钢化", "FKind": "0404", "PMJRate": 0.0,
      "JGDays": 0, "ZKType": "", "ItemFName": "8mm超白钢化+1.52PVB(透明)+8mm超白钢化)+16A(结)+12mm超白钢化"},
     [dict(_glass("T8(SC)+1.52PVB(C)+T8(SC)", "8mm超白钢化+1.52PVB(透明)+8mm超白钢化", 17.52, "", ""),
           LayType="虚拟", LayCptn="夹层", PieceNum=2.0, Ply1="", ItemGSType="", GPly=16.0),
      dict(_glass("T8(SC)", "8mm超白钢化", 8, "超白", _LAM_HOLLOW_WIP), LvlID=2),
      dict(_film("1.52PVB(C)", "1.52PVB(透明)", 1.52), LvlID=2),
      dict(_glass("T8(SC)", "8mm超白钢化", 8, "超白", _LAM_HOLLOW_WIP), LvlID=2),
      _gap("16A(结)", 16, "空气(A)", "9mm"), _glass("T12(SC)", "12mm超白钢化", 12, "超白", _HOLLOW_WIP)]),
    ({"ItemID": 3004, "ItemNo": "(T8(SC)+1.52PVB(C)+T8(SY))+16A(结)+T10(SC)-9",
      "ItemName": "8mm超白钢化+1.52PVB(透明)+8mm超白双银Low-e钢化+16A(结)+10mm超白钢化", "FKind": "0404", "PMJRate": 0.0,
      "JGDays": 0, "ZKType": "", "ItemFName": "8mm超白钢化+1.52PVB(透明)+8mm超白双银Low-e钢化+16A(结)+10mm超白钢化"},
     [dict(_glass("T8(SC)+1.52PVB(C)+T8(SY)", "8mm超白钢化+1.52PVB(透明)+8mm超白双银Low-e钢化", 17.52, "", ""),
           LayType="虚拟", LayCptn="夹层", PieceNum=2.0, Ply1="", ItemGSType="", GPly=16.0),
      dict(_glass("T8(SC)", "8mm超白钢化", 8, "超白", _LAM_HOLLOW_WIP), LvlID=2),
      dict(_film("1.52PVB(C)", "1.52PVB(透明)", 1.52), LvlID=2),
      dict(_glass("T8(SY)", "8mm超白双银Low-e钢化", 8, "超白双银Low-e", _LAM_HOLLOW_WIP), LvlID=2),
      _gap("16A(结)", 16, "空气(A)", "9mm"), _glass("T10(SC)", "10mm超白钢化", 10, "超白", _HOLLOW_WIP)]),
]
_NESTED_TAGS = ("A", "AA", "A1", "AB", "1", "B")

CUSTOMERS = [
    {"CTNo": "00031", "CTName": "样品", "CTFName": "样品", "FCat": "散户", "BPName": "", "IsHT": "F"},
    {"CTNo": "01169", "CTName": "嘉林建设集团有限公司", "CTFName": "嘉林", "FCat": "幕墙公司", "BPName": "翟某",
     "IsHT": "F", "FProvince": "山东省", "FCITY": "烟台市", "FSort": "华东地区"},
    {"CTNo": "00300", "CTName": "沧州耀达玻璃制品有限公司", "CTFName": "耀达", "FCat": "玻璃公司", "BPName": "邱某",
     "IsHT": "F", "FProvince": "河北省", "FCITY": "沧州市", "FSort": "京津冀地区"},
    {"CTNo": "01909", "CTName": "天津盛某建筑工程有限公司", "CTFName": "天津盛某建筑工程有限公司", "FCat": "幕墙公司",
     "BPName": "邱某", "IsHT": "T", "FProvince": "天津市", "FCITY": "天津市", "FSort": "京津冀地区"},
]
CUSTOMER_MODEL_JS = """Ext.define('XZ.model.Customer', {
    extend: 'Framework.base.DirectModel',
    fields: [{ name: 'Id', type: 'int', defaultValue: '0' }, { name: 'CTNo', type: 'string' },
        { name: 'CTName', type: 'string' }, { name: 'CTFName', type: 'string' }, { name: 'FCtry', type: 'string' },
        { name: 'FProvince', type: 'string' }, { name: 'FCITY', type: 'string' }, { name: 'FSort', type: 'string' },
        { name: 'FCat', type: 'string' }, { name: 'BPID', type: 'string' }, { name: 'BPName', type: 'string' },
        { name: 'Linkman', type: 'string' }, { name: 'FTel', type: 'string' }, { name: 'Placed', type: 'string' },
        { name: 'IsHT', type: 'string', defaultValue: 'F' }, { name: 'Curcy', type: 'string' },
        { name: 'MinMJ', type: 'float' }, { name: 'IsQrcode', type: 'int', defaultValue:1 }],
    keyFields: ['CTNo'],
    maxCode: 'CTNo',
    proxy: { type: 'ajax', api: { create: '/Customer/Add', update: '/Customer/Edit' } }
})"""
#: 附加费两本字典（照锦绣前程那套 ERP 的名字取几个）
LINE_FEE_TYPES = [("M01", "打孔"), ("M04", "挖缺"), ("M05", "普通粘附框"), ("M12", "开夹")]
OTHER_FEES = ["运费", "其他费用", "粘附框", "调弧费", "木箱费用", "切边费"]
CUSTOMER_CATEGORIES = ["幕墙公司", "玻璃公司", "散户"]
REGIONS = ["华东地区", "京津冀地区", "西南地区"]
CN_PROVINCES = ["北京市", "天津市", "河北省", "山东省", "湖北省"]
PROJECTS = {"01169": [{"ProjectCode": "002620", "ProjectName": "尊御府", "Placed": "T"},
                      {"ProjectCode": "002794", "ProjectName": "烟台富饶中心", "Placed": "T"}],
            "01909": [{"ProjectCode": "003100", "ProjectName": "盛某项目", "Placed": "T"}]}

CONTRACT_MODEL_JS = """Ext.define('XZ.model.SaleSoCtrl', {
    extend: 'Framework.base.DirectModel',
    idProperty: 'DJNo',
    fields: [{
        name: 'ID',
        type: 'int'
    }, {
        name: 'DJNo',
        type: 'string'
    }, {
        name: 'DJDate',
        type: 'date',
        defaultValue:() => '2099-01-01'
    }, {
        name: 'CTNo',
        type: 'string'
    }, {
        name: 'CTName',
        type: 'string'
    }, {
        name: 'DJType',
        type: 'string'
    }, {
        name: 'BizOpId',
        type: 'string'
    }, {
        name: 'BizOpName',
        type: 'string'
    }, {
        name: 'ZAmt',
        type: 'float'
    }, {
        name: 'Placed',
        type: 'string'
    }, {
        name: 'Needinv',
        type: 'string'
    }],
    identityField: 'ID',
    keyFields: ['DJNo'],
    proxy: {
        type: 'ajax',
        api: { create: '/SaleSoCtrl/Edit' }
    }
})"""

SALESPEOPLE = [{"OpName": "邱某", "OpID": "2021003"}, {"OpName": "翟某", "OpID": "2021007"}]

#: `tools/erp_task_probe.py` 会去读的前端脚本（照 ExtJS 的写法造的两小份，不是 LKD 的源码）
FRONT_SCRIPTS = {
    "/App/app.js": "Ext.application({ name: 'XZ', controllers: ['SellOrder', 'XZ.controller.ProduceTask'] });",
    "/app/store/ProduceTask.js": ("Ext.define('XZ.store.ProduceTask', {\n"
                                  "    proxy: { type: 'ajax', url: '/ProduceTask/List' },\n"
                                  "    lineUrl: '/SellOrder/TaskLine'\n})"),
    # `tools/erp_dict_probe.py` 读的维护字典那个窗（同样是照 ExtJS 写法造的，接口名与字段名是编的，只为验探查工具读得出它们）
    "/app/controller/FakeDicts.js": ("Ext.define('XZ.controller.FakeDicts', {\n"
                                     "    models: ['FakeDict'], stores: ['FakeDicts'], views: ['fakedict.List', 'fakedict.Edit'],\n"
                                     "    doPlaced: function () { Ext.Ajax.request({ url: '/FakeDict/Placed' }); }\n})"),
    "/app/model/FakeDict.js": ("Ext.define('XZ.model.FakeDict', {\n"
                               "    fields: [{ name: 'FID', type: 'int' }, { name: 'DictType', type: 'string' },\n"
                               "        { name: 'Name', type: 'string' }],\n"
                               "    proxy: { type: 'ajax', api: { read: '/FakeDict/List', create: '/FakeDict/Add' } }\n})"),
    "/app/view/fakedict/Edit.js": "Ext.define('XZ.view.fakedict.Edit', { title: '字典' });",
}
#: `/SysMenu/UserAllMenuTree` 的样子（顶层一项一组、children 是一段 JSON 字串，照 ERP 主界面读它的那一段）
MENU_TREE = [{"MenuName": "基础设置", "MenuCode": "20", "children": json.dumps([
    {"MenuName": "数据字典", "MenuCode": "2002", "MenuCtrl": "FakeDicts", "MenuUrl": "fakedictlist"},
    {"MenuName": "客户资料", "MenuCode": "2003", "MenuCtrl": "Customers", "MenuUrl": "customerlist"}], ensure_ascii=False)},
    {"MenuName": "销售管理", "MenuCode": "30", "children": json.dumps([
        {"MenuName": "附加费用", "MenuCode": "3009", "MenuCtrl": "../evil", "MenuUrl": "x"}], ensure_ascii=False)}]
BASEINFO_SORTS = [{"SortType": "20107", "SortName": "币种定义"}, {"SortType": "20211", "SortName": "包装方式"}]
#: 数据字典（2026-12-04，`bll/erp_api/datadict`）：{类别: [(名称, 启用 T / 停用 F, 编码)]}；照锦绣前程那套 ERP 的样子，
#: 停用着的也有几条（真 ERP 的运输方式里「快递」停用着、其他费用里「打孔费」停用着）
DICT_LABELS = {"sdPackType": "包装方式", "sdTranType": "运输方式", "sdOtherFee": "其他费用", "sdCTFL": "客户分类",
               "sdCTWL": "物流区域", "ddItemHJPly": "中空胶深"}
DICT_SEED = {
    "sdPackType": [(n, "T", f"{i + 1:03d}") for i, n in enumerate(
        ["不需包装", "标准木箱", "双面贴膜", "垫珍珠棉", "特殊包装（见任务单）"])] + [("铁架裸片", "F", "006")],
    "sdTranType": [("送货", "T", "01"), ("自提", "T", "02"), ("工厂装柜", "T", "09"), ("快递", "F", "04")],
    "sdOtherFee": [(n, "T", f"{i + 1:03d}") for i, n in enumerate(OTHER_FEES)] + [("打孔费", "F", "010")],
    "sdCTFL": [(n, "T", f"{i + 1:02d}") for i, n in enumerate(CUSTOMER_CATEGORIES)],
    "sdCTWL": [(n, "T", f"{i + 1:02d}") for i, n in enumerate(REGIONS)],
    "ddItemHJPly": [(r["FName"], "T", r["Code"]) for r in HJ_DICT],
}
#: 销售字典 / 生产字典的前端模型（照 ExtJS 写法造的，字段名照 2026-12-04 读到的真 ERP 那两份取一部分）
SALE_DICT_MODEL_JS = """Ext.define('XZ.model.SaleDict', {
    extend: 'Framework.base.DirectModel',
    idProperty: 'FID',
    fields: [{ name: 'FID', type: 'int' }, { name: 'SeqNo', type: 'int' }, { name: 'Code', type: 'string' },
        { name: 'Name', type: 'string' }, { name: 'Memo', type: 'string' }, { name: 'DictType', type: 'string' },
        { name: 'DictName', type: 'string' }, { name: 'Sys', type: 'string', defaultValue: 'F' },
        { name: 'Placed', type: 'string', defaultValue: 'F' }, { name: 'SortNo', type: 'float' }],
    identityField: 'FID',
    keyFields: ['Code'],
    maxCode: 'Code',
    parentCode: 'DictType',
    proxy: { type: 'ajax', api: { read: '/DataDict/List1?ext=sd', create: '/DataDict/Add', update: '/DataDict/Edit' } }
})"""
PRODUCE_DICT_MODEL_JS = SALE_DICT_MODEL_JS.replace("SaleDict", "ProduceDict").replace("ext=sd", "ext=dd").replace(
    "{ name: 'SortNo', type: 'float' }", "{ name: 'SortNo', type: 'float' }, { name: 'LaborRatio', type: 'float' }, "
    "{ name: 'ElectricRatio', type: 'float' }")
DICT_MENUS = {"2006": "dd", "2007": "sd"}


def contract_line(lid: int, djno: str, item_id: int, name: str, price: float, mj: float = 10.0) -> dict:
    return {"LID": lid, "DJNo": djno, "ItemID": item_id, "ItemNo": "", "ItemName": name, "Price": price, "MJ": mj,
            "ZAmt": round(price * mj, 2), "Commission1": "2", "FLPrice": "0", "SoNum": 0}


class FakeErp:
    """`FakeErp().transport()` 交给 `ErpSession(transport=…)`。"""

    def __init__(self, *, password: str = "pw", min_mj: float = 0.5, composites: bool = False):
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
        # 销售合同：{S 号: 表头}、{S 号: [明细]}
        self.contracts: dict = {}
        self.contract_lines: dict = {}
        self.next_lid = 15000
        self.next_s = 0
        self.contract_edit_field_only = False     # 真 ERP 若只认 EditField 那一格（测「没跟上的再各改一次」）
        # 审核：订单「按流程审批」走的几级、这个账号最多审到哪一级、账款检查的提醒
        self.order_flow = ["1", "2", "T"]
        self.max_level = "T"
        self.accounts_warning = ""
        self.judge_error = ""
        self.bill_passes: list = []
        # 项目：每个假 ERP 一份（新建的项目不漏到别的用例里），编号照真 ERP 6 位流水
        self.projects = {k: [dict(p) for p in v] for k, v in PROJECTS.items()}
        self.projects_added: list = []
        self.next_project = 4300
        self.fail_project_add_once = False        # 建项目那一下 ERP 回失败一次（测断了再录）
        # 客户：每个假 ERP 一份；新建的照真 ERP 先存成未启用，名下没有项目时不许启用
        self.customers = [dict(c, Placed="T") for c in CUSTOMERS]
        self.customers_added: list = []
        self.next_customer = 1915
        # 附加费：{单号: [附加费行]}、{单号: {明细 ID: {SzMxx: 每片几个}}}
        self.fees: dict = {}
        self.next_fee = 7000
        self.dtl_fee: dict = {}
        # 工艺流程：{(单号, 明细 ID, 片): 工序}；产品缺省那一串；ERP 说先后不对的那道工序（测拦下）
        self.wips: dict = {}
        self.base_wip = "切割,磨边,钢化,中空,包装"
        self.bad_wip_sort = ""
        self.wip_edits: list = []
        # ERP 不让从工艺流程里去掉工序时回的那句（测「不让去就停下说原因」，2026-12-07 第 7 条）；空 = 让
        self.wip_drop_error = ""
        self.extra_products: list = []           # kind 01 里多摆的产品（例：GLAZED_PRODUCT）
        # 产品：中空那几个（composites 开着才有）、各层；新建的照真 ERP 建出来就启用；
        # 层里 int 格交成 1.0 时照真 ERP 回错，而产品那一行照样存下（11-18 真 ERP 上见过建到一半）
        self.composites = composites
        self.items = [dict(p, KindName=KIND_NAMES.get(p["FKind"], ""), Placed="T", FMemo="") for p, _ in COMPOSITES] \
            if composites else []
        self.item_lines = {p["ItemID"]: [dict(r, ItemID=p["ItemID"], ItemTag=t, FLine=i + 1, FID=p["ItemID"] * 10 + i)
                                         for i, (r, t) in enumerate(zip(rows, _NESTED_TAGS if len(rows) == 6
                                                                         else ("A", "1", "B")))]
                           for p, rows in COMPOSITES} if composites else {}
        self.items_added: list = []
        self.next_item = 3433
        # 产品定义窗那几份字典（每个假 ERP 一份，用例能删一份测「读不出」）
        self.layer_dicts = {k: [dict(r) for r in v] for k, v in LAYER_DICTS.items()}
        # 数据字典（每个假 ERP 一份）：新加的照真 ERP 先存成停用、点「启用」（`/DataDict/Edit` Placed T）才启用
        self.next_dict_fid = 5000
        self.data_dicts = {}
        for kind, rows in DICT_SEED.items():
            self.data_dicts[kind] = []
            for name, placed, code in rows:
                self.next_dict_fid += 1
                self.data_dicts[kind].append({"FID": self.next_dict_fid, "Code": code, "Name": name, "DictType": kind,
                                              "DictName": DICT_LABELS[kind], "Placed": placed, "Sys": "F"})
        self.dicts_added: list = []
        self.dicts_edited: list = []
        self.dict_add_error = ""                  # `/DataDict/Add` 回 ERP 自己说的失败（测拦下）
        self.dict_add_lands_placed = ""           # 加进去的那一条直接存成这个状态（"T" = 真 ERP 若不用再启用）
        self.fail_item_lines_once = False
        # 生产任务单（2026-12-02）：走完流程的任务单号、各道工序的进度 {任务单号: {工序: (前几片做完了, 总数)}}
        self.finished_tasks: set = set()
        self.task_progress: dict = {}
        self.hide_task_state = False              # 任务单行里不带完工 / 未完工片数（读不出；照流程卡判）
        self.no_cards = False                     # 还没开流程卡（`/StepCard/List` 交回空）
        self.card_tails: dict = {}                # {(单号, 明细 ID): [这一行的卡号三位序…]}
        self.fail_cards_once = False              # 下一次读流程卡回 500
        self.task_ref_on_lines = True             # 明细行上带不带任务单号 / 任务单内码（不带时 DJNo 是订单号）
        self.fail_task_lines_once = False         # 下一次读任务单明细回 500
        self._fail_tasks = False                  # 下一次读任务单回 500（`fail_tasks_once`）
        self.task_paging = True                   # 任务单清单认不认 start / limit（不认 = 每次交回全部）
        self.task_page_cap = 0                    # 服务器自己一页最多给几条（0 = 照要的给）
        self.task_list_total = True               # 清单回不回 total
        self.next_djid = 20000
        self.loose_filter = False                 # 订单清单按客户 / 日期筛时不筛、全交回（测读 ERP 那边本地再核一遍）

    # ---- 生产任务单（2026-12-02）的开关 ----
    def add_order(self, djno: str, lines: list, *, djid: int | None = None, ctno: str = "00031", ctname: str = "样品",
                  project: str = "", placed: str = "T", day: str = "2026-12-01", **head) -> dict:
        """直接摆一张订单进来（不走录单那一串）。`lines` 每行：Item（楼层编号）、ItemID、ItemName、Length（宽）、
        Width（高）、Num，可带 FMemo（这一行的加工要求）、LCKNo（流程卡，不给就按片数顺着编）、ZMJ（不给照宽高数量算）、
        Wip（这一行每一片的工艺流程）、FLine（订序，不给就 1、2、3…）、Price。`head` 是表头别的格（JHDate、PackType、
        QltyMem、QltyLevel…）。回表头那一行。"""
        self.next_djid += 1
        done = "T" if placed == "T" else "F"
        row = {"DJID": int(djid or self.next_djid), "DJNo": djno, "DJDate": day, "CTNo": ctno, "CTName": ctname,
               "ProjectCode": "", "ProjectName": project, "Placed": placed, "SizeQR": done, "GyQR": done,
               "JHDate": "", "PackType": "", "QltyMem": "", "TransNo": ""}
        row.update(head)
        self.orders[djno] = row
        rows = self.lines[djno] = []
        from bll.shop.model import parse_cards

        card = 0
        for index, spec in enumerate(lines, 1):
            self.next_line_id += 1
            num = spec.get("Num", 1)
            line = {"ID": self.next_line_id, "DJNo": djno, "FLine": str(spec.get("FLine", index)),
                    "ItemID": spec.get("ItemID", 186), "ItemName": spec.get("ItemName", "6mm白玻"),
                    "Item": spec.get("Item", ""), "Length": float(spec.get("Length", 0)),
                    "Width": float(spec.get("Width", 0)), "Num": num, "Price": float(spec.get("Price", 0.0)),
                    "PFPrice": float(spec.get("PFPrice", 0.0)), "FLPrice": spec.get("FLPrice", 0.0),
                    "TransNo": spec.get("TransNo", ""), "TransID": spec.get("TransID", ""),
                    "FMemo": spec.get("FMemo", "")}
            self._recalc(line)
            if "ZMJ" in spec:
                line["ZMJ"] = spec["ZMJ"]
            pieces = int(num or 0)
            first, last = card + 1, card + pieces
            card = last
            given = spec.get("LCKNo")
            self.card_tails[(djno, line["ID"])] = (parse_cards(given) if given is not None
                                                   else [f"{n:03d}" for n in range(first, last + 1)])
            line["WorkCnt"] = spec.get("WorkCnt", "")
            if spec.get("Wip"):
                for tag in self._glass_tags(line["ItemID"]):
                    self.wips[(djno, line["ID"], tag)] = spec["Wip"]
            rows.append(line)
        self._sum(djno)
        return row

    def finish_task(self, task_no: str) -> None:
        """这张任务单在 ERP 里走完了流程。"""
        self.finished_tasks.add(task_no)

    def drop_tasks(self, djno: str) -> None:
        """反审到制单：订单还在，任务单没了（照真 ERP：尺寸确认、工艺确认也退回）。"""
        head = self.orders[djno]
        head.update(Placed="F", SizeQR="F", GyQR="F")

    def reissue(self, djno: str) -> int:
        """原来那张被删了，ERP 把这个号发给了另一张新单：号一样、内码变了、内容是别人的。回新内码。"""
        old = self.orders.pop(djno, None) or {}
        self.lines.pop(djno, None)
        for key in [k for k in self.wips if k[0] == djno]:
            del self.wips[key]
        self.card_tails = {k: v for k, v in self.card_tails.items() if k[0] != djno}
        self.finished_tasks = {t for t in self.finished_tasks if not t.startswith(djno + ".")}
        self.task_progress = {t: v for t, v in self.task_progress.items() if not t.startswith(djno + ".")}
        new_id = int(old.get("DJID") or 0) + 1
        self.add_order(djno, [{"Item": "别人的-1", "ItemID": 186, "ItemName": "6mm白玻", "Length": 500, "Width": 600,
                               "Num": 1}], djid=new_id, ctname="另一家客户")
        return new_id

    def fail_tasks_once(self) -> None:
        """下一次读任务单清单出错（回 500）。"""
        self._fail_tasks = True

    def add_contract(self, djno: str, ctno: str, ctname: str, lines: list, *, placed: str = "T", project=("", ""),
                     salesman: str = "邱某", day: str = "2026-11-01") -> None:
        self.contracts[djno] = {"ID": len(self.contracts) + 1, "DJNo": djno, "DJDate": day, "DJType": "内销",
                                "CTNo": ctno, "CTName": ctname, "ProjectCode": project[0], "ProjectName": project[1],
                                "InsNo": "", "BizOpId": "", "BizOpName": salesman, "DQDate": day, "Placed": placed,
                                "Needinv": "1", "FMemo": ""}
        self.contract_lines[djno] = list(lines)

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
        if path == "/app/model/SaleSoCtrl.js":
            return httpx.Response(200, text=CONTRACT_MODEL_JS, headers={"content-type": "application/javascript"})
        if path == "/app/model/Customer.js":
            return httpx.Response(200, text=CUSTOMER_MODEL_JS, headers={"content-type": "application/javascript"})
        if path in FRONT_SCRIPTS:                # 探查工具读的两份前端脚本（造的，不是 LKD 的源码）
            return httpx.Response(200, text=FRONT_SCRIPTS[path], headers={"content-type": "application/javascript"})
        handled = self._dict_routes(request, path, params)
        if handled is not None:
            return handled
        handled = self._customers(request, path, params)
        if handled is not None:
            return handled
        handled = self._fee_routes(request, path, params)
        if handled is not None:
            return handled
        handled = self._item_routes(request, path, params)
        if handled is not None:
            return handled
        handled = self._contract_and_approval(request, path, params)
        if handled is not None:
            return handled
        if path == "/BaseItemKind/List":
            kinds = [{"KindNo": "01", "KindName": "玻璃", "children": []}]
            return self._json(kinds + ([{"KindNo": "04", "KindName": "中空", "children": []}] if self.composites else []))
        if path == "/BaseItem/List":
            kind = params.get("kind", "")
            if kind == "01":
                return self._json(PRODUCTS + list(self.extra_products))
            rows = [r for r in self.items if kind and r["FKind"].startswith(kind)]
            if params.get("Placed") != "All":
                rows = [r for r in rows if r["Placed"] == "T"]
            return self._json(rows)
        if path == "/Customer/List":
            rows = [c for c in self.customers if not params.get("CTNo") or c["CTNo"] == params["CTNo"]]
            return self._json({"success": True, "records": rows})
        if path == "/Project/List":
            return self._json(self.projects.get(params.get("ctno", ""), []))
        if path == "/Project/Add":
            body = json.loads(request.content.decode("utf-8"))
            if self.fail_project_add_once:
                self.fail_project_add_once = False
                return self._json({"success": False, "error": "保存失败：测试"})
            self.next_project += 1
            row = {"ProjectCode": f"{self.next_project:06d}", "ProjectName": body["ProjectName"], "Placed": "T",
                   "CTNo": body["CTNo"], "BPID": body.get("BPID", "")}
            self.projects.setdefault(body["CTNo"], []).append(row)
            self.projects_added.append(body)
            return self._json({"success": True})
        if path == "/CodeFormat/MaxCode" and self._form(request).get("code") == "2500":
            self.next_s += 1
            prefix = self._form(request).get("FPrefix", "")
            return self._json({"usercode": "2026017", "username": "张三", "shortdate": "2026-11-18",
                               "maxcode": f"{prefix}261118{self.next_s:04d}", "Id": str(9000 + self.next_s),
                               "attachcode": "C-1", "Currency": "人民币", "ExRate": 1.0, "versionno": 0})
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
            head.update({"SumNum": 0, "SumMJ": 0, "ZJSMJ": 0, "ZTaxAmt": 0, "SizeQR": "F", "GyQR": " "})
            self.orders[body["DJNo"]] = head
            return self._json({"success": True})
        if path == "/SellOrder/List":
            if params.get("DJNo"):
                head = self.orders.get(params["DJNo"])
                return self._json({"success": True, "records": [head] if head else []})
            if any(params.get(k) for k in ("CTName", "ctname", "CTNo", "dstart", "dend")):
                return self._json({"success": True, "records": self._filtered_orders(params)})
            # 不带单号：第一条照旧是那张样例单（录单时拿它的键补表头），后面是这个假 ERP 里的订单，新的在前
            rows = [{"DJNo": "JX261118001", "DJID": 1, "FHType": "自提", "ProjectName": "旧项目", "Needinv": 1}]
            rows += sorted(self.orders.values(), key=lambda h: str(h.get("DJDate") or ""), reverse=True)
            return self._json({"success": True, "records": self._paged(rows, params), "total": len(rows)})
        if path == "/SellOrder/Line":
            return self._json(self.lines.get(params.get("djno", ""), []))
        if path == "/ProduceTask/List":
            if self._fail_tasks:
                self._fail_tasks = False
                return httpx.Response(500, text="error")
            djno = params.get("sodjno", "")
            rows = self.tasks_of(djno) if djno else [t for no in self.orders for t in self.tasks_of(no)]
            page = self._paged(rows, params, cap=self.task_page_cap) if self.task_paging else rows
            body = {"success": True, "records": page}
            if self.task_list_total:
                body["total"] = len(rows)
            return self._json(body)
        if path == "/SellOrder/TaskLine":
            if self.fail_task_lines_once:
                self.fail_task_lines_once = False
                return httpx.Response(500, text="error")
            return self._json(self.task_lines_of(params.get("djno", "")))
        if path == "/StepCard/List":
            if self.fail_cards_once:
                self.fail_cards_once = False
                return httpx.Response(500, text="error")
            return self._json({"success": True, "records": self.card_list_of(params.get("sodjno", ""))})
        if path == "/StepCard/Line":
            card = next((c for no in self.orders for c in self.cards_of(no) if c["DJNo"] == params.get("djno")), None)
            rows = [{"Id": card["Id"], "DJNo": card["DJNo"], "PtDJNo": card["PtDJNo"], "SoLineId": card["SoLineId"],
                     "Item": card["Item"], "Length": card["Length"], "Width": card["Width"], "Num": 1}] if card else []
            return self._json({"success": True, "records": rows})
        if path == "/SellOrder/RapidInput":
            form = self._form(request)
            rows = self.lines.setdefault(form["DJNo"], [])
            for spec in json.loads(form["lines"]):
                self.next_line_id += 1
                length = spec["Length"] + (1 if self.wrong_length_on_line == spec["FLine"] else 0)
                row = {"ID": self.next_line_id, "DJNo": form["DJNo"], "FLine": str(spec["FLine"]),
                       "ItemID": spec["ItemID"], "ItemName": spec["ItemName"], "Item": "", "Length": float(length),
                       "Width": float(spec["Width"]), "Num": spec["Num"], "Price": 0.0, "PFPrice": 0.0,
                       "TransNo": "", "TransID": ""}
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

    # ---- 数据字典（2026-12-04） ----
    def dict_names(self, kind: str, placed: str = "T") -> list:
        return [r["Name"] for r in self.data_dicts.get(kind, []) if not placed or r["Placed"] == placed]

    def _dict_routes(self, request: httpx.Request, path: str, params: dict):
        if path == "/app/model/SaleDict.js":
            return httpx.Response(200, text=SALE_DICT_MODEL_JS, headers={"content-type": "application/javascript"})
        if path == "/app/model/ProduceDict.js":
            return httpx.Response(200, text=PRODUCE_DICT_MODEL_JS, headers={"content-type": "application/javascript"})
        if path == "/DataDict/List" and params.get("dicttype") in self.data_dicts:
            return self._json([{"Name": r["Name"], "Placed": "T"} for r in self.data_dicts[params["dicttype"]]
                               if r["Placed"] == "T"])
        if path == "/DataDict/List1":
            kind, placed = params.get("dicttype", ""), params.get("Placed", "")
            return self._json([dict(r) for r in self.data_dicts.get(kind, []) if not placed or r["Placed"] == placed])
        if path == "/DataDict/DefinePro" and params.get("dicttype") == "ddItemHJPly":
            return self._json([{"FName": r["Name"], "Code": r["Code"], "Name": f"{r['Name']}({r['Code']})"}
                               for r in self.data_dicts["ddItemHJPly"] if r["Placed"] == "T"])
        form = self._form(request) if request.method == "POST" and path.startswith("/CodeFormat/") else {}
        if path == "/CodeFormat/MaxCode" and form.get("code") in DICT_MENUS:
            rows = self.data_dicts.get(form.get("parentcode", ""), [])
            nums = [int(r["Code"]) for r in rows if str(r["Code"]).isdigit()]
            width = max((len(r["Code"]) for r in rows), default=3)
            return self._json({"usercode": "2026017", "username": "张三", "shortdate": "2026-12-04",
                               "maxcode": f"{(max(nums) if nums else 0) + 1:0{width}d}", "Id": "0", "sortNo": 0,
                               "versionno": 0})
        if path == "/CodeFormat/ExistCode" and form.get("parentcode") in self.data_dicts:
            taken = any(r["Code"] == form.get("code") for r in self.data_dicts[form["parentcode"]])
            return self._json({"result": taken, "mcode": ""})
        if path in ("/DataDict/Add", "/DataDict/Edit"):
            body = json.loads(request.content.decode("utf-8"))
            kind = body.get("DictType", "")
            if kind not in self.data_dicts:
                return self._json({"success": False, "error": "没有这个字典类别"})
            rows = self.data_dicts[kind]
            if path == "/DataDict/Add":
                if self.dict_add_error:
                    return self._json({"success": False, "error": self.dict_add_error})
                if not body.get("Code") or not body.get("Name"):
                    return self._json({"success": False, "error": "编码和名称不能为空"})
                if any(r["Code"] == body["Code"] for r in rows):
                    return self._json({"success": False, "error": "编码已存在"})
                self.dicts_added.append(body)
                self.next_dict_fid += 1
                rows.append({"FID": self.next_dict_fid, "Code": body["Code"], "Name": body["Name"], "DictType": kind,
                             "DictName": body.get("DictName", ""), "Sys": body.get("Sys", "F"),
                             "Placed": self.dict_add_lands_placed or body.get("Placed", "F")})
                return self._json({"success": True})
            row = next((r for r in rows if r["FID"] == body.get("FID")), None)
            if row is None:
                return self._json({"success": False, "error": "编辑失败：没有这一条"})
            self.dicts_edited.append(body)
            row.update({k: body[k] for k in ("Code", "Name", "Placed", "Sys") if k in body})
            return self._json({"success": True})
        return None

    # ---- 新建客户 ----
    def _customers(self, request: httpx.Request, path: str, params: dict):
        if path == "/CodeFormat/MaxCode" and self._form(request).get("code") == "2008":
            self.next_customer += 1
            return self._json({"usercode": "2026017", "username": "张三", "shortdate": "2026-11-18",
                               "maxcode": f"0{self.next_customer}", "Id": "0", "attachcode": "B-1"})
        if path == "/Customer/Add":
            body = json.loads(request.content.decode("utf-8"))
            self.customers_added.append(body)
            self.customers.append(dict(body, Placed="F"))
            return self._json({"success": True, "data": {"Field": "Id", "CrID": 1900 + len(self.customers)}})
        if path == "/Customer/Edit":
            body = json.loads(request.content.decode("utf-8"))
            row = next((c for c in self.customers if c["CTNo"] == body.get("CTNo")), None)
            if row is None:
                return self._json({"success": False, "error": "编辑失败：没有这个客户"})
            if body.get("Placed") == "T" and not self.projects.get(body["CTNo"]):
                return self._json({"success": False, "error": "编辑失败：项目名称不能为空!!"})
            row.update(body)
            return self._json({"success": True})
        if path == "/DataDict/List":
            kind = params.get("dicttype", "")
            if kind == "ddFeeType":
                return self._json([{"Code": c, "Name": n, "Placed": "T"} for c, n in LINE_FEE_TYPES])
            names = {"sdCTFL": CUSTOMER_CATEGORIES, "sdCTWL": REGIONS, "sdOtherFee": OTHER_FEES,
                     # 订单窗口包装方式、运输方式那两格的下拉（2026-12-02，录单窗照 ERP 窗口摆）
                     "sdPackType": ["不需包装", "标准木箱", "双面贴膜", "垫珍珠棉", "特殊包装（见任务单）"],
                     "sdTranType": ["送货", "自提", "工厂装柜"]}.get(kind, [])
            return self._json([{"Name": n, "Placed": "T"} for n in names])
        if path == "/SysMenu/UserAllMenuTree":
            return self._json(MENU_TREE)
        if path == "/BaseInfo/Parent":
            return self._json(BASEINFO_SORTS)
        if path == "/Province/ListByParent":
            # 上一级按编号或名字都认（2026-12-08 读真 ERP：parent=中国 交回 34 个省级）；市、区县只造河北一支
            parent = params.get("parent")
            if parent == "0":
                return self._json([{"Code": "01", "Names": "中国"}, {"Code": "02", "Names": "英国"}])
            if parent in ("01", "中国"):
                return self._json([{"Code": f"01{i:02d}", "Names": n} for i, n in enumerate(CN_PROVINCES)])
            kids = {"河北省": ["沧州市", "石家庄市"], "沧州市": ["新华区", "青县", "沧县"], "石家庄市": ["长安区"]}.get(parent, [])
            return self._json([{"Code": f"{i:02d}", "Names": n} for i, n in enumerate(kids)])
        return None

    # ---- 产品 ----
    def _item_routes(self, request: httpx.Request, path: str, params: dict):
        if path == "/app/model/BaseItemDtl.js":
            return httpx.Response(200, text=LAYER_MODEL_JS, headers={"content-type": "application/javascript"})
        if path == "/DataDict/DefinePro" and params.get("dicttype") == "ddItemHJPly":
            return self._json(HJ_DICT)
        if path == "/DataDict/DefinePro" and params.get("dicttype") in self.layer_dicts:
            return self._json(self.layer_dicts[params["dicttype"]])
        if path == "/BaseItem/Line":
            iid = int(params.get("itemid") or 0)
            return self._json(self.item_lines.get(iid) or [dict(r, ItemID=iid) for r in PRODUCT_LAYERS.get(iid, [])])
        if path == "/BaseItem/ProDict":
            return self._json({"BaseWip": [{"WipName": n, "FLine": f} for n, f in BASE_WIP], "SType": list(STYPE),
                               "SurDeal": list(SURDEAL)})
        if path == "/BaseItem/Add":
            form = self._form(request)
            self.items_added.append(form)
            self.next_item += 1
            iid = self.next_item
            row = {"ItemID": iid, "ItemNo": form["itemno"], "ItemName": form["itemname"], "ItemFName": form["itemfname"],
                   "CompileItemName": form["CompileItemName"], "FKind": form["fkind"],
                   "KindName": KIND_NAMES.get(form["fkind"], ""), "PMJRate": float(form["pmjrate"] or 0),
                   "JGDays": float(form["jgdays"] or 0), "ZKType": form["ZKType"], "Placed": "T", "FMemo": form["fmemo"],
                   "QuickQy": form["kscx"]}
            self.items.append(row)
            layers = json.loads(form["line"])
            bad = next((k for r in layers for k in _INT_LAYER_KEYS if isinstance(r.get(k), float)), "")
            if bad or self.fail_item_lines_once:
                self.fail_item_lines_once = False
                return self._json({"success": False,
                                   "error": f"Input string '1.0' is not a valid integer. Path '[0].{bad or 'UseNum'}'"})
            self.item_lines[iid] = [dict(r, ItemID=iid, FID=iid * 10 + i) for i, r in enumerate(layers)]
            return self._json({"success": True, "ItemId": iid, "error": ""})
        if path == "/BaseItem/Placed":
            form = self._form(request)
            row = next((r for r in self.items if r["ItemID"] == int(form["itemid"])), None)
            if row is None:
                return self._json({"success": False, "error": "没有这个产品"})
            row["Placed"] = form["placed"]
            return self._json({"success": True, "error": ""})
        if path == "/BaseItem/Delete":
            body = json.loads(request.content.decode("utf-8"))
            row = next((r for r in self.items if r["ItemID"] == body.get("ItemID")), None)
            if row is None or row["Placed"] == "T":
                return self._json({"success": False, "error": "启用的产品不能删除"})
            self.items.remove(row)
            self.item_lines.pop(row["ItemID"], None)
            return self._json({"success": True})
        return None

    # ---- 附加费 ----
    def _fee_rows(self, djno: str) -> list:
        return self.fees.setdefault(djno, [])

    def _redo_line_fees(self, djno: str) -> None:
        names = dict(LINE_FEE_TYPES)
        totals: dict = {}
        for row in self.lines.get(djno, []):
            sz = self.dtl_fee.get(djno, {}).get(row["ID"], {})
            for code in names:
                value = float(sz.get(f"Sz{code}") or 0) * row["Num"]
                row[code] = value
                if value:
                    totals[code] = totals.get(code, 0) + value
        rows = self._fee_rows(djno)
        kept = {r["FeeNo"]: r for r in rows if r.get("IsFT") == 1}
        rows[:] = [r for r in rows if r.get("IsFT") != 1]
        for code, total in totals.items():
            old = kept.get(code)
            if old is None:
                self.next_fee += 1
                old = {"FID": self.next_fee, "DJNo": djno, "FeeNo": code, "FeeName": names[code], "Price": 0.0,
                       "IsFT": 1, "FMemo": "", "CTFKind": "", "Tax": 0.0}
            old["Num"] = total
            old["Amt"] = round(total * float(old["Price"]), 2)
            rows.append(old)

    def _fee_routes(self, request: httpx.Request, path: str, params: dict):
        if path == "/SellOrder/FJFee":
            return self._json(list(self.fees.get(params.get("djno", ""), [])))
        form = self._form(request) if request.method == "POST" else {}
        if path == "/SellOrder/AddFJFee":
            self.next_fee += 1
            self._fee_rows(form["djno"]).append({"FID": self.next_fee, "DJNo": form["djno"], "FeeNo": "", "FeeName": "",
                                                 "Num": 0.0, "Price": 0.0, "Amt": 0.0, "IsFT": 0, "FMemo": "",
                                                 "CTFKind": "", "Tax": 0.0})
            return self._json({"success": True})
        if path == "/SellOrder/EditFJFee":
            row = next((r for r in self._fee_rows(form["djno"]) if str(r["FID"]) == form.get("fid")), None)
            if row is None:
                return self._json({"success": False, "error": "没有这一行"})
            if form.get("field") == "FeeName":
                if form.get("feename") not in self.dict_names("sdOtherFee"):
                    return self._json({"success": False, "error": "费用名称不对"})
                row["FeeName"] = form["feename"]
            row["Num"] = float(form.get("Num") or 0) if row.get("IsFT") != 1 else row["Num"]
            row["Price"] = float(form.get("price") or 0)
            row["Amt"] = round(row["Num"] * row["Price"], 2)
            return self._json({"success": True, "datas": [row]})
        if path == "/SellOrder/DelFJFee":
            gone = {x for x in form.get("fids", "").split(",") if x}
            self.fees[form["djno"]] = [r for r in self._fee_rows(form["djno"]) if str(r["FID"]) not in gone]
            return self._json({"success": True})
        if path == "/SellOrder/DtlFeeCfg" and form.get("qtype") == "load":
            djno = form["djno"]
            recs = []
            for row in self.lines.get(djno, []):
                sz = self.dtl_fee.setdefault(djno, {}).setdefault(row["ID"], {})
                rec = {"DJNo": djno, "SoDtlID": row["ID"], "CalcType": "num", "CalcName": "成品数"}
                for code, _n in LINE_FEE_TYPES:
                    rec[f"Sz{code}"] = float(sz.get(f"Sz{code}") or 0)
                    rec[code] = float(row.get(code) or 0)
                recs.append(rec)
            return self._json({"fees": [{"FeeCode": c, "FeeName": n} for c, n in LINE_FEE_TYPES], "records": recs})
        if path == "/SellOrder/DtlFeeCtrlV":
            djno = form["djno"]
            known = {r["ID"] for r in self.lines.get(djno, [])}
            for row in json.loads(form.get("lines") or "[]"):
                if row["SoDtlID"] not in known:
                    return self._json({"success": False, "error": "没有这一行明细"})
                self.dtl_fee.setdefault(djno, {})[row["SoDtlID"]] = {k: v for k, v in row.items() if k.startswith("Sz")}
            self._redo_line_fees(djno)
            return self._json({"success": True})
        return None

    # ---- 销售合同与审核 ----
    def _contract_and_approval(self, request: httpx.Request, path: str, params: dict):
        if path == "/ReportForm/CombData":
            return self._json(SALESPEOPLE if params.get("code") == "88" else [])
        if path == "/SellOrder/SaleSoTurn":
            if params.get("xtype") == "1":
                name = params.get("CTName", "")
                rows = [h for h in self.contracts.values() if h["Placed"] == "T" and name in h["CTName"]]
                return self._json({"success": True, "records": rows})
            return self._json({"success": True, "records": list(self.contract_lines.get(params.get("djno", ""), []))})
        if path == "/SaleSoCtrl/List":
            if params.get("DJNo"):
                head = self.contracts.get(params["DJNo"])
                return self._json({"success": True, "records": [head] if head else []})
            return self._json({"success": True, "records": [{"DJNo": "S2601010001", "ID": 1, "FCat": "玻璃公司",
                                                             "IsQrcode": 1, "LinkMan": ""}]})
        if path == "/SaleSoCtrl/Line":
            return self._json(list(self.contract_lines.get(params.get("djno", ""), [])))
        if path == "/SaleSoCtrl/Edit":
            body = json.loads(request.content.decode("utf-8"))
            self.contracts[body["DJNo"]] = dict(body)
            self.contract_lines.setdefault(body["DJNo"], [])
            return self._json({"success": True})
        if path == "/SaleSoCtrl/AddDtl":
            form = self._form(request)
            self.next_lid += 1
            self.contract_lines.setdefault(form["djno"], []).append(
                {"LID": self.next_lid, "DJNo": form["djno"], "ItemID": 0, "ItemNo": "", "ItemName": "", "Price": 0.0,
                 "MJ": 0.0, "ZAmt": 0.0, "Commission1": "", "FLPrice": "", "SoNum": 0})
            return self._json({"success": True})
        if path == "/SaleSoCtrl/EditDtl":
            body = json.loads(request.content.decode("utf-8"))
            for row in self.contract_lines.get(body.get("DJNo", ""), []):
                if row["LID"] == body.get("LID"):
                    keys = ("ItemID", "ItemNo", "ItemName", "Price", "MJ", "ZAmt", "Commission1", "FLPrice")
                    if self.contract_edit_field_only:
                        field = body.get("EditField")
                        keys = ("ItemID", "ItemNo", "ItemName") if field == "ItemID" else (field,)
                        if field == "Price":
                            keys = ("Price", "ZAmt")
                    for key in keys:
                        if key in body:
                            row[key] = body[key]
                    return self._json({"success": True, "records": [dict(row)]})
            return self._json({"success": False, "error": "找不到明细"})
        if path == "/SaleSoCtrl/DeleteDtl":
            form = self._form(request)
            ids = set(form["ids"].split(","))
            self.contract_lines[form["djno"]] = [r for r in self.contract_lines.get(form["djno"], [])
                                                 if str(r["LID"]) not in ids]
            return self._json({"success": True})
        if path == "/SaleSoCtrl/Delete":
            body = json.loads(request.content.decode("utf-8"))
            self.contracts.pop(body.get("DJNo"), None)
            return self._json({"success": True})
        if path == "/SellOrder/SaleSoTurnAdd":
            form = self._form(request)
            cline = next((c for c in self.contract_lines.get(form["DJNo"], []) if str(c["LID"]) == form["Lids"]), None)
            if cline is None or form.get("xtype") != "loadsale":
                return self._json({"success": False, "error": "找不到合同明细"})
            ids = set(form.get("Ids", "").split(","))
            for row in self.lines.get(form["SoNo"], []):
                if str(row["ID"]) in ids:
                    row.update({"TransNo": form["DJNo"], "TransID": str(cline["LID"]), "PFPrice": cline["Price"]})
            if form["SoNo"] in self.orders:
                self.orders[form["SoNo"]]["TransNo"] = form["DJNo"]
            return self._json({"success": True})
        if path == "/SellOrder/JudgeSoRepeat":
            return self._json({"success": False, "error": self.judge_error} if self.judge_error else {"success": True})
        if path == "/SellOrder/SizeQR":
            form = self._form(request)
            head = self.orders[form["djno"]]
            if head.get("GyQR") == "T" and form["placed"] == "T":
                return self._json({"success": False, "error": "工序已确认，不允许该操作！"})
            head["SizeQR"] = form["placed"]
            return self._json({"success": True})
        if path == "/BaseItem/VerifyWipSort":
            wips = self._form(request).get("Wips", "")
            if self.bad_wip_sort and self.bad_wip_sort in wips:
                return self._json({"success": False, "error": f"工序{self.bad_wip_sort}顺序不对"})
            return self._json({"success": True})
        if path == "/SellOrder/SOWip":
            form = self._form(request)
            head = self.orders.get(form["djno"]) or {}
            if head.get("SizeQR") != "T":
                return self._json({"success": True, "records": []})
            out = []
            for row in self.lines.get(form["djno"], []):
                for tag in self._glass_tags(row.get("ItemID")):
                    key = (form["djno"], row["ID"], tag)
                    self.wips.setdefault(key, self.base_wip)
                    out.append({"FID": f"{row['ID']}{tag}", "DJNo": form["djno"], "SoID": str(row["ID"]),
                                "SoLine": str(row["FLine"]), "ItemTag": tag, "Wip": self.wips[key]})
            return self._json({"success": True, "records": out})
        if path == "/SellOrder/SopWipsEdit":
            form = self._form(request)
            if self.wip_drop_error:
                wanted = set(form.get("wip", "").split(","))
                for fid in form.get("fids", "").split(","):
                    for key, old in self.wips.items():
                        if f"{key[1]}{key[2]}" == fid and key[0] == form["djno"] and set(old.split(",")) - wanted:
                            return self._json({"success": False, "error": self.wip_drop_error})
            self.wip_edits.append(dict(form))
            for fid in form.get("fids", "").split(","):
                for key in list(self.wips):
                    if f"{key[1]}{key[2]}" == fid and key[0] == form["djno"]:
                        self.wips[key] = form["wip"]
            return self._json({"success": True})
        if path == "/SellOrder/SopWipPass":
            form = self._form(request)
            self.orders[form["djno"]]["GyQR"] = "T" if form["type"] == "pass" else "F"
            return self._json({"success": True})
        if path == "/SellOrder/AccountsCheck":
            if self.accounts_warning:
                return self._json({"success": False, "error": self.accounts_warning})
            return self._json({"success": True})
        if path == "/BillOperate/SHItem":
            form = self._form(request)
            return self._json({"items": self._sh_items(form["menucode"], form["djno"]), "LockInfo": {}})
        if path == "/BillOperate/BillPass":
            return self._json(self._bill_pass(self._form(request)))
        return None

    def _glass_tags(self, item_id) -> tuple:
        """这个产品玻璃那几层的层号（工艺确认表里一片一行）；不知道层的产品当两片 A、B。"""
        rows = self.item_lines.get(item_id) or PRODUCT_LAYERS.get(item_id) or []
        tags = tuple(r["ItemTag"] for r in sorted(rows, key=lambda r: r["FLine"]) if r.get("LayType") == "玻璃")
        return tags or ("A", "B")

    def _filtered_orders(self, params: dict) -> list:
        """订单清单按检索栏筛（2026-12-14 照真 ERP 探到的）：`CTName` / `ctname` 按名字**包含**、`CTNo` 逐字；`dstart` / `dend`
        按 `datetype`（'' 单据日期、'jh' 交货日期、'tg' 审核日期）那一格；带日期时一次全交回、不翻页（limit 不认）；新的在前。
        `loose_filter` 开着时照真 ERP 也许会的样子多交几张别家 / 范围外的（测本地再核一遍）。"""
        key = {"": "DJDate", "jh": "JHDate", "tg": "TGDate"}.get(params.get("datetype", ""), "DJDate")
        name = params.get("CTName") or params.get("ctname") or ""
        rows = []
        for head in self.orders.values():
            if not self.loose_filter:
                if name and name not in str(head.get("CTName") or ""):
                    continue
                if params.get("CTNo") and head.get("CTNo") != params["CTNo"]:
                    continue
                day = str(head.get(key) or "")[:10]
                if params.get("dstart") and (not day or day < params["dstart"]):
                    continue
                if params.get("dend") and (not day or day > params["dend"]):
                    continue
            rows.append(head)
        rows.sort(key=lambda h: str(h.get("DJDate") or ""), reverse=True)
        return rows

    @staticmethod
    def _paged(rows: list, params: dict, cap: int = 0) -> list:
        """照 start / limit 切一页（limit 不是正数 = 从 start 起全给）；`cap` 是服务器自己一页最多给几条。"""
        try:
            start, limit = max(0, int(params.get("start") or 0)), int(params.get("limit") or 0)
        except ValueError:
            return list(rows)
        if cap:
            limit = min(limit, cap) if limit > 0 else cap
        return list(rows[start:start + limit]) if limit > 0 else list(rows[start:])

    def _task_groups(self, djno: str) -> list:
        """[(第几张, (产品, 每片的工艺流程), [订单明细行…])]：订单生效之后才有。"""
        head = self.orders.get(djno) or {}
        if head.get("Placed") != "T":
            return []
        groups: dict = {}
        for row in sorted(self.lines.get(djno, []), key=lambda r: int(r["FLine"])):
            route = tuple(self.wips.get((djno, row["ID"], t), self.base_wip) for t in self._glass_tags(row.get("ItemID")))
            groups.setdefault((row.get("ItemID"), route), []).append(row)
        return [(n, key, rows) for n, (key, rows) in enumerate(groups.items(), 1)]

    def _task_uid(self, djno: str, n: int) -> int:
        return int((self.orders.get(djno) or {}).get("DJID") or 0) * 100 + n

    def cards_of(self, djno: str) -> list:
        """这张订单的流程卡（生效之后才有）：一片一张，卡号照 `card_tails`；几层玻璃的产品每片另有一张子卡 P01（同一行）。
        每道工序的状态照 `finished_tasks` / `task_progress`（前几片做完了）。照卡号顺着排。"""
        if self.no_cards:
            return []
        out = []
        for n, key, rows in self._task_groups(djno):
            task_no = f"{djno}.{n}"
            steps = [s for s in (key[1][0] if key[1] else self.base_wip).split(",") if s]
            progress = self.task_progress.get(task_no, {})
            piece = 0
            for row in rows:
                for tail in self.card_tails.get((djno, row["ID"]), []):
                    states = [(step, "T" if task_no in self.finished_tasks or piece < progress.get(step, (0, 0))[0]
                               else "F") for step in steps]
                    piece += 1
                    done = [state == "T" for _step, state in states]
                    flag = "T" if done and all(done) else "B" if any(done) else "F"
                    subs = [tail] + ([tail + "P01"] if len(set(self._glass_tags(row.get("ItemID")))) > 1 else [])
                    for number in subs:
                        out.append({"Id": len(out) + 1, "DJNo": f"{djno}.{number}", "PtDJNo": task_no, "SoDJNo": djno,
                                    "SoLineId": str(row["FLine"]), "Item": row.get("Item", ""),
                                    "Length": row["Length"], "Width": row["Width"], "IsFinish": flag,
                                    "Wiping": ",".join(f"{step}|{state}|||" for step, state in states), "steps": states})
        return sorted(out, key=lambda c: c["DJNo"])

    def card_list_of(self, djno: str) -> list:
        """`/StepCard/List` 的样子：卡号倒着排、`SoLineId` 不带（真 ERP 的清单上是空的）、第一张卡多出一行（只差备注）。"""
        rows = []
        for card in reversed(self.cards_of(djno)):
            rows.append({"DJNo": card["DJNo"], "PtDJNo": card["PtDJNo"], "SoDJNo": card["SoDJNo"], "SoLineId": None,
                         "IsFinish": card["IsFinish"], "Wiping": card["Wiping"], "ZNum": 1, "ItemName": "",
                         "CTName": (self.orders.get(djno) or {}).get("CTName", "")})
        if rows:
            twin = dict(rows[-1])
            twin["Wiping"] = twin["Wiping"].replace("|||", "|||12.01-兰迪雷霆", 1)
            rows.append(twin)
        return rows

    def tasks_of(self, djno: str) -> list:
        """照真 ERP：订单生效之后才有生产任务单，按「产品 + 每片的工艺流程」分组，一组一张，号是订单号接 .1、.2。
        行上的键照 2026-12-02 在真 ERP 上看到的：`Id` 内码、`Wip` / `SumWips`、`ZNum`、`WGNum` / `WWGNum`、`CardNum`；
        没有所属订单内码；`IsFinished` 恒是 F。客户、交期这些任务单行上不带，读的那边回订单表头取。"""
        head = self.orders.get(djno) or {}
        cards = self.cards_of(djno) if not self.no_cards else []
        out = []
        for n, key, rows in self._task_groups(djno):
            no = f"{djno}.{n}"
            pieces = sum(r["Num"] for r in rows)
            done = sum(1 for c in cards if c["PtDJNo"] == no and "P" not in c["DJNo"].rpartition(".")[2]
                       and c["IsFinish"] == "T")
            if no in self.finished_tasks:
                done = pieces
            task = {"Id": self._task_uid(djno, n), "DJNo": no, "SoDJNo": djno, "DJDate": head.get("DJDate", ""),
                    "ItemName": rows[0].get("ItemName", ""), "ItemId": key[0],
                    "Wip": key[1][0] if key[1] else "", "SumWips": "|".join(key[1]), "ZNum": pieces,
                    "CardNum": pieces, "Placed": "T", "IsFinished": "F"}
            if not self.hide_task_state:
                task["WGNum"], task["WWGNum"] = done, pieces - done
            out.append(task)
        return out

    def task_lines_of(self, djno: str) -> list:
        """这张订单全部任务单的明细行（照订单明细存着的先后）：行上 `DJNo` 任务单号、`ID` 行内码、`SoLineId` 订单明细第几行、
        `FLine` 这张任务单里第几行、`Item`、宽（Length）高（Width）数量、面积合计、`WorkCnt` 这一行的加工要求、`FMemo`（空）
        ——外加单价金额两格（读的那边要丢掉）。`task_ref_on_lines` 关着时 `DJNo` 是订单号。"""
        owner = {row["ID"]: n for n, _key, rows in self._task_groups(djno) for row in rows}
        out = []
        seen: dict = {}
        for row in self.lines.get(djno, []):
            n = owner.get(row["ID"])
            if n is None:
                continue
            seen[n] = seen.get(n, 0) + 1
            out.append({"ID": 800000 + row["ID"], "DJNo": f"{djno}.{n}" if self.task_ref_on_lines else djno,
                        "SoLineId": str(row["FLine"]), "FLine": seen[n], "Item": row.get("Item", ""),
                        "ItemName": row.get("ItemName", ""), "Length": row["Length"], "Width": row["Width"],
                        "Num": row["Num"], "ZMJ": row.get("ZMJ"), "WorkCnt": row.get("WorkCnt", ""), "FMemo": "",
                        "Wip": "", "Price": row.get("Price"), "ZTaxAmt": row.get("ZTaxAmt")})
        return out

    def _level_rank(self, placed: str) -> int:
        return 0 if placed in ("", "F") else (len(self.order_flow) if placed == "T" else self.order_flow.index(placed) + 1)

    def _sh_items(self, menucode: str, djno: str) -> list:
        if menucode == "2500":
            head = self.contracts.get(djno) or {}
            if head.get("Placed") == "T":
                return [{"moduleid": 2500, "shline": 5, "shbtn": 1, "shtype1": 2, "shtitle": "反审", "placed": "T"}]
            return [{"moduleid": 2500, "shline": 5, "shbtn": 0, "shtype1": 1, "shtitle": "免批", "placed": "F"}]
        head = self.orders.get(djno) or {}
        placed = head.get("Placed") or "F"
        out = []
        if placed != "F":
            out.append({"moduleid": 2502, "shline": 4, "shbtn": 1, "shtype1": 2, "shtitle": "反审", "placed": placed})
        if placed != "T" and self._level_rank(placed) < self._level_rank(self.max_level):
            out += [{"moduleid": 2502, "shline": 4, "shbtn": 0, "shtype1": 1, "shtitle": "按流程审批", "placed": placed},
                    {"moduleid": 2502, "shline": 5, "shbtn": 0, "shtype1": 1, "shtitle": "免批", "placed": placed}]
        return out

    def _bill_pass(self, form: dict) -> dict:
        self.bill_passes.append(dict(form))
        djno, back = form["djno"], form.get("shbtn") not in ("0", 0, None)
        if form.get("moduleid") == "2500":
            head = self.contracts[djno]
            if back:
                head["Placed"] = "F"
                return {"success": True, "result": []}
            bad = [r["ItemName"] for r in self.contract_lines.get(djno, [])
                   if str(r.get("Commission1") or "") == "" or str(r.get("FLPrice") or "") == ""]
            if bad:
                return {"success": False, "error": "<br/>" + "".join(f"产品：{n} 核定提成点和返利平方单价不能为空；"
                                                                      for n in bad)}
            head["Placed"] = "T"
            return {"success": True, "result": []}
        head = self.orders[djno]
        placed = head.get("Placed") or "F"
        if back:
            rank = self._level_rank(placed)
            head["Placed"] = "F" if rank <= 1 else self.order_flow[rank - 2]
            head["SizeQR"], head["GyQR"] = "F", "F"
            return {"success": True, "result": []}
        if head.get("GyQR") != "T":
            return {"success": True, "result": [{"errmsg": "工艺未确认，不允许审核！"}]}
        head["Placed"] = "T" if form.get("shtitle") == "免批" else self.order_flow[self._level_rank(placed)]
        return {"success": True, "result": []}
