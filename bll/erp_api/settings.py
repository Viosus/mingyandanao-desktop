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
      catalog_recheck_minutes: 10     #   这一单有对不上的客户 / 产品、清单又取回来超过这么久：开窗时重取一次（ERP 里今天才建的）
      gone_check_minutes: 10          # 进订单文件夹时在后台核这一单录进 ERP 的那几张单还在不在（gone.py；ERP 里删了的，文件夹上的号与
                                      #   录入状态清掉），同一单隔这么久才再核一次；0 = 进文件夹时不核（点「录进 ERP」时照样先核）
      contract_prefix: "S"            # 销售合同（sales_contract.py）：新单号前缀；空着 = 不新建（只挂已有的）
      contract_menu_code: "2500"      #   LKD 里「加工销售合同」的菜单编号
      contract_required: true         #   订单都要挂销售合同（不写 = 只有合同户要挂，ERP 自己也这么拦）
      contract_days: 365              #   挑已有合同时看多少天内的；contract_scan：看最新的几张的明细
      contract_defaults:              #   新合同表头的缺省值（DJType 合同类型 / OursNo / OursName / IsQrcode …）
        DJType: "内销"
      contract_approve_item: ""       #   审核销售合同按哪一项（空着 = 只有一项时就是它）
      customer_menu_code: "2008"      # 新建客户（masterdata.py）：LKD 里「客户管理」的菜单编号（取客户编号要它）
      customer_defaults:              #   新客户档案的缺省值（FCtry 国家 / Curcy 币种 / FSaved 开票 / IsCountAR / IsQrcode /
        FCtry: "中国"                 #   MinMJ / JSType 结算方式 …），值原样交给 ERP；没配 = 不新建客户、说一句
      line_fees:                      # 附加计费（fees.py）：合同上按个收、每片写在编号里的那几样 → ERP 明细加工费
        打孔: {code: "M01", mark: "孔", wip: "打孔", after: "磨边"}  #   键是合同附加计费名字里的字，code 是 ERP 明细加工费的
        开夹: {code: "M12", mark: "夹"}  #   编码（ddFeeType），mark 是编号里跟在个数后面的字（「3孔2夹」）；wip / after（可不写）：
                                        #   这几行的工艺流程里加哪道工序、排在哪道后面（审核时工艺确认之前改上）
      fee_names:                      #   合同附加计费的名字 → ERP 手填附加费的名称（sdOtherFee）；不写就按名字互相包含认
        副框: "粘附框"
      approve_item: "按流程审批"       # 审核订单按哪一项（approve.py）：缺省「按流程审批」，写「免批」才跳过流程
      approve_until: "2"              # 缺省审到哪一级（F 不审 / 1 / 2 / 3 / T 生效）；录单窗里可以改
      processes:                      # 加工要求里写了这几样，那几片的工艺流程要有这一道（processes.py；键是给人看的名字）
        彩釉: {wip: "彩釉", words: ["彩釉", "烤漆"], panes: "faces", name: "彩釉", at: "before_temper"}
        均质: {wip: "均质", words: ["均质"], panes: "tempered", name: "均质", at: "after_temper"}
                                      #   wip：ERP 工序名；words：加工要求里认它的字；panes：做在哪几片（faces 按写的第几面 /
                                      #   tempered 钢化的那几片 / coated 镀膜的那几片 / all 每一片）；name + at（可不写）：ERP 产品层名里
                                      #   这道工序怎么写、写在钢化前还是后（挑 ERP 现成的带这道工序的产品）；after（可不写）：排在哪道后面，
                                      #   不写按 ERP 工序字典的先后
      process_not_words: ["不", "无"] # 认工序时这几个字紧挨在前面的算「不做」（不写用代码缺省）
      floor_split_seps: ["-", "_", ".", "—", "#", "·", " "]   # 录单窗「按楼层编号分」：编号去掉末尾那一段号之后，末尾的这几个
                                      #   字也去掉，剩下的一样就是同一单（「BL-01」→「BL」，「1F-A-01」→「1F-A」；order_push.floor_prefix）
      timeout_s: 300                  # 连上 ERP 之后每一次请求等多少秒（session.py；不写 = 300，同 ERP 自己的网页；30～1800）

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
    "catalog_recheck_minutes": 10,
    # 进订单文件夹时后台核 ERP 里那几张单还在不在，同一单隔多少分钟才再核（2026-12-13，gone.py；0 = 进文件夹时不核）
    "gone_check_minutes": 10,
    # 销售合同（2026-11-18，sales_contract.py）
    "contract_menu_code": "2500",
    "contract_prefix": "",
    "contract_required": False,
    "contract_days": 365,
    "contract_scan": 10,
    "contract_defaults": {},
    "contract_approve_item": "",
    # 新建客户（2026-11-18，masterdata.py）
    "customer_menu_code": "2008",
    "customer_defaults": {},
    # 附加计费（2026-11-18，fees.py）
    "line_fees": {},
    "fee_names": {},
    # 审核（approve.py）
    "approve_item": "按流程审批",
    "approve_until": "T",
    # 工艺流程（2026-11-18，processes.py）
    "processes": {},
    "process_not_words": ["不做", "不要", "不需", "无需", "不用", "免", "不", "无", "未", "没有"],
    # 录单窗「按楼层编号分」去掉末尾那一段号之后再去掉的分隔符（2026-12-12 第 6 条，order_push.floor_prefix）
    "floor_split_seps": ["-", "_", ".", "—", "#", "·", " "],
    # 每一次请求等多少秒（2026-11-23，session.py「等多久」）
    "timeout_s": 300.0,
}

#: 「做在哪几片」认得的写法（processes.py）
PANE_MODES = ("faces", "tempered", "coated", "all")
#: ERP 产品层名里工序字样写在哪儿（processes.py）
NAME_AT = ("before_temper", "after_temper")

#: 「审核到」那一格能填的：不审 F、第几级、生效 T
APPROVE_LEVELS = ("F", "1", "2", "3", "T")

NO_DEFAULTS = "本厂资料里没有配 ERP 新单的缺省值（erp.order_defaults），没有录。"


def order_settings(prof: dict | None = None) -> dict:
    """`erp:` 段与代码缺省合起来（没写的格用缺省，写错类型的那一格也用缺省）。"""
    if prof is None:
        from bll.company import profile

        prof = profile()
    section = (prof or {}).get("erp")
    section = section if isinstance(section, dict) else {}
    out = dict(DEFAULTS)
    for key in ("menu_code", "order_prefix", "requirements_join", "pack_type_other", "contract_menu_code",
                "contract_prefix", "contract_approve_item", "approve_item", "approve_until", "customer_menu_code"):
        value = section.get(key)
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            out[key] = str(value).strip() if key != "requirements_join" else str(value)
    for key in ("order_defaults", "delivery_fh", "pack_types", "contract_defaults", "customer_defaults", "fee_names"):
        value = section.get(key)
        if isinstance(value, dict):
            out[key] = {str(k): v for k, v in value.items() if not isinstance(v, (dict, list))}
    line_fees = section.get("line_fees")
    if isinstance(line_fees, dict):
        out["line_fees"] = {str(k): {key: str(v.get(key) or "").strip() for key in ("code", "mark", "wip", "after")}
                            for k, v in line_fees.items() if isinstance(v, dict)}
    processes = section.get("processes")
    if isinstance(processes, dict):
        out["processes"] = {}
        for k, v in processes.items():
            if not isinstance(v, dict) or not str(v.get("wip") or "").strip():
                continue
            words = [str(w).strip() for w in (v.get("words") or []) if isinstance(w, (str, int)) and str(w).strip()]                 if isinstance(v.get("words"), list) else []
            panes = str(v.get("panes") or "").strip()
            at = str(v.get("at") or "").strip()
            if not words or panes not in PANE_MODES:
                continue
            out["processes"][str(k)] = {"wip": str(v["wip"]).strip(), "words": words, "panes": panes,
                                        "name": str(v.get("name") or "").strip() if at in NAME_AT else "",
                                        "at": at if at in NAME_AT else "", "after": str(v.get("after") or "").strip()}
    not_words = section.get("process_not_words")
    if isinstance(not_words, list) and all(isinstance(w, str) for w in not_words):
        out["process_not_words"] = [w.strip() for w in not_words if w.strip()]
    seps = section.get("floor_split_seps")
    if isinstance(seps, list) and all(isinstance(w, str) for w in seps):
        out["floor_split_seps"] = [w for w in seps if w]     # 空格也是分隔符，不 strip
    by_cat = section.get("by_category")
    if isinstance(by_cat, dict):
        out["by_category"] = {str(cat): {str(k): v for k, v in fields.items() if not isinstance(v, (dict, list))}
                              for cat, fields in by_cat.items() if isinstance(fields, dict)}
    if out["approve_until"] not in APPROVE_LEVELS:
        out["approve_until"] = DEFAULTS["approve_until"]
    if isinstance(section.get("contract_required"), bool):
        out["contract_required"] = section["contract_required"]
    for key, top in (("contract_days", 3650), ("contract_scan", 50)):
        value = section.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= top:
            out[key] = value
    from bll.erp_api.session import read_timeout

    out["timeout_s"] = read_timeout(section.get("timeout_s"))
    hours = section.get("catalog_hours")
    if isinstance(hours, (int, float)) and not isinstance(hours, bool) and 0 < hours <= 24 * 30:
        out["catalog_hours"] = float(hours)
    recheck = section.get("catalog_recheck_minutes")
    if isinstance(recheck, (int, float)) and not isinstance(recheck, bool) and 0 <= recheck <= 24 * 60:
        out["catalog_recheck_minutes"] = float(recheck)
    gone_every = section.get("gone_check_minutes")
    if isinstance(gone_every, (int, float)) and not isinstance(gone_every, bool) and 0 <= gone_every <= 24 * 60:
        out["gone_check_minutes"] = float(gone_every)
    return out
