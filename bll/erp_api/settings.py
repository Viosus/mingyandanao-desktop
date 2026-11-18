"""本厂资料 `company.yaml` 的 `erp:` 段：录进 ERP 时按厂配的那几格（2026-11-17，铁律 4）。

这个软件不只给一家厂用：订单类型、公司编号、包装方式、统计分类这些是各家 ERP 里自己的码，**代码里一个厂的值都不写**；
没配 `order_defaults` 就不录、说一句。按公司下发（服务器各家目录里那份本厂资料），校验在 `bll/auth/company_provision.py`。

    erp:
      url: "https://…"                # 已有：侧栏「ERP」打开它；直连也只认它
      menu_code: "2502"               # LKD 里「加工销售订单」的菜单编号（取单号要它），各家 LKD 一样，写了以写的为准
      order_prefix: "JX"              # 新单号前缀（ERP 菜单上配的那个）；空着交给 ERP 用它自己的缺省
      requirements_join: "&"          # 加工要求几行怎么连成 ERP 的「加工要求」一格（LKD 打印模板按 & 分行）
      order_defaults:                 # 新单表头的缺省值，键是 ERP 表头的字段名（SoType / SoType2 / OursNo / OursName /
        SoType: "001"                 #   PackType / StatisticsType / Needinv / MinMJ / Country …），值原样交给 ERP
      delivery_fh:                    # 提货方式 → ERP 的「运输方式」（FHType）：先认合同上勾的那一格（乙方送货 / 甲方自提），
        乙方送货: "送货"               #   没勾就认加工要求里包装那一行逗号后面的说法（送至… / 送货 / 自提 / 工厂装柜），
        甲方自提: "自提"               #   键是那一行里出现的字；都认不出这一格空着（不替人选）
        送至: "送货"
      pack_types:                     # 加工要求里包装那一行逗号前面那一截（程序定型：「双面贴膜+木箱包装」「铁架+裸片」）
        木箱包装: "标准木箱"           #   → ERP 的「包装方式」（PackType），整截逐字比（去空白、全半角一样）
      pack_type_other: "特殊包装（见任务单）"   # 有包装那一行、对照表里没有它时用这一种（ERP 自己的「见任务单」那一项）；空着 = 不录、说一句
      by_category:                    # 按 ERP 客户档案的分类（FCat：玻璃公司 / 幕墙公司 / 散户）改的那几格，压过 order_defaults
        散户: {Needinv: 0}
      catalog_hours: 24               # ERP 产品 / 客户清单在本机缓存几个小时

表头里几格不由配置给（2026-11-18 拿锦绣前程 35 张真单对过）：**统计分类**（StatisticsType）取 ERP 客户档案上的分类
（33 / 35 一样）；**业务员**（BizOpName）先取单据上的「业务经理」，没写取 ERP 客户档案上记的业务员，都没有就不录——
ERP 单上的业务员是销售，不是录单的人（35 张里 0 张一样）；**送货地址**（DlyAddr）取包装那一行「送至…」的地点。
"""

from __future__ import annotations

DEFAULTS: dict = {
    "menu_code": "2502",
    "order_prefix": "",
    "requirements_join": "&",
    "order_defaults": {},
    "delivery_fh": {},
    "pack_types": {},
    "pack_type_other": "",
    "by_category": {},
    "catalog_hours": 24,
}

NO_DEFAULTS = "本厂资料里没有配 ERP 新单的缺省值（erp.order_defaults），没有录。"


def order_settings(prof: dict | None = None) -> dict:
    """`erp:` 段与代码缺省合起来（没写的格用缺省，写错类型的那一格也用缺省）。"""
    if prof is None:
        from bll.company import profile

        prof = profile()
    section = (prof or {}).get("erp")
    section = section if isinstance(section, dict) else {}
    out = dict(DEFAULTS)
    for key in ("menu_code", "order_prefix", "requirements_join", "pack_type_other"):
        value = section.get(key)
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            out[key] = str(value).strip() if key != "requirements_join" else str(value)
    for key in ("order_defaults", "delivery_fh", "pack_types"):
        value = section.get(key)
        if isinstance(value, dict):
            out[key] = {str(k): v for k, v in value.items() if not isinstance(v, (dict, list))}
    by_cat = section.get("by_category")
    if isinstance(by_cat, dict):
        out["by_category"] = {str(cat): {str(k): v for k, v in fields.items() if not isinstance(v, (dict, list))}
                              for cat, fields in by_cat.items() if isinstance(fields, dict)}
    hours = section.get("catalog_hours")
    if isinstance(hours, (int, float)) and not isinstance(hours, bool) and 0 < hours <= 24 * 30:
        out["catalog_hours"] = float(hours)
    return out
