"""中融订单处理 · 履约与结算层：分类、结算清单、补单追踪（2026-12-10）。

案例1-五局-正奇未来城（中融 zr）人工核对真值：
- 破损补单提料单编号系列：2A=BLT221/222、2B=BLT321~326、2C=BLT421/422、1A=BLT551；
  另有 BLT423 应用部位写「2C#破损玻璃」（编号不在系列、靠应用部位认）、BLT424 是工厂窗玻璃（不是补单）。
- 送检：BLT003（样片 100×100/610×610/510×360，「送检」写在备注列、发运地格空着）。
- 结算（合同 6.2 条）：办《材料结算审定单》须附：材料合同（复印件）、其他增补协议（复印件）、
  送货单（原件）、供货明细表（原件）。

口径：
- 全部纯函数、确定性：不查库、不联网、不写文件；读不出就留空，不编数（铁律 3）。
- 补单与原单的「补片」关联**没进** bll/store/links.py：links.py 的关联类型全是「一行 → 它所属的文件」，
  走库里现成的外键列（零 DDL 就能解析）；「补单提料单 → 原单提料单」库里没有表可挂，要落库必须开
  DDL 窗口（见模块底部「补片关联留待 DDL 窗口」注释）。
- 分类只认三样真值（编号系列 / 「破损」应用部位 / 「送检」标记），其余一律「常规」，不瞎判。
- 53 份真提料单冒烟（2026-12-10）发现的原件矛盾，如实记录、不动规则：
  1. BLT324 破损补单文件的提料单编号格写的是「ZQWL-BLT902」（原件抄错编号），靠应用部位「2B#破损玻璃」归入补单；
  2. BLT424（文件名「工厂窗玻璃」）的应用部位格写「破损玻璃」、发运地是 GC、玻璃编号是 CBL 窗玻璃——
     按本规则归入补单；若工厂窗玻璃要按发运地 / 编号排除，那是规则补充，待中融确认。
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - 只是类型标注，运行时鸭子类型即可
    from bll.parsers.glass_takeoff import GlassTakeoff

#: 破损补单编号系列（编号去掉 ZQWL / BLT 前缀与分隔符之后的样子；BLT423 不在此列，靠应用部位认）
_SUPPLEMENT_NOS = frozenset(
    {"221", "222", "321", "322", "323", "324", "325", "326", "421", "422", "551"}
)
#: 送检样片提料单编号（BLT003）
_SAMPLE_NO = "003"
_SAMPLE_MARK = "送检"
_BREAK_MARK = "破损"


def _norm_takeoff_no(takeoff_no: str) -> str:
    """提料单编号归一：去分隔符、大写、去 ZQWL 与 BLT 前缀。

    「ZQWL-BLT-101」/「BLT221」/「551」→「101」/「221」/「551」；
    「ZQWL-BLT-YT-003」→「BITYT003」（阳台栏杆，不会撞上送检的「003」）。
    """
    s = re.sub(r"[^0-9A-Za-z]", "", str(takeoff_no or "")).upper()
    if s.startswith("ZQWL"):
        s = s[4:]
    if s.startswith("BLT"):
        s = s[3:]
    return s


def _join(value) -> str:
    """str / list[str] / None → 一段文字（提料单各行的发运地、备注拼起来判）。"""
    if isinstance(value, (list, tuple)):
        return " ".join(str(v) for v in value)
    return str(value or "")


def classify_takeoff(takeoff_no: str, application: str, dispatch="", remarks="") -> str:
    """提料单分三类：补单 / 送检 / 常规。

    判据（顺序即优先级，2026-12-10 口径）：
    1. 补单：编号落在破损补单系列，或应用部位含「破损」（BLT423 编号不在系列、靠应用部位认；
       工厂窗玻璃一单（BLT424 那种）应用部位不含破损才落常规，见文件头「53 份真提料单冒烟」第 2 条）；
    2. 送检：编号是 BLT003，或应用部位 / 发运地 / 备注含「送检」（BLT003 的「送检」写在备注列、
       发运地格空着；发运地代码写「送检」按收货人页口径，真实提料单里出现与否未验证）；
    3. 其余：常规。

    dispatch / remarks 可传多行拼成的列表（冒烟统计时逐行收集后整单判）。
    """
    no = _norm_takeoff_no(takeoff_no)
    app = str(application or "")
    if no in _SUPPLEMENT_NOS or _BREAK_MARK in app:
        return "补单"
    if (no == _SAMPLE_NO or _SAMPLE_MARK in app
            or _SAMPLE_MARK in _join(dispatch) or _SAMPLE_MARK in _join(remarks)):
        return "送检"
    return "常规"


#: 结算四样（合同 6.2 条）→ 认文件名的关键词（一项里先后顺序即试的顺序）
_CHECKLIST_ITEMS = (
    ("材料合同", ("合同",)),
    ("增补协议", ("补充协议", "增补协议")),
    ("送货单", ("送货单",)),
    ("供货明细表", ("供货明细表", "供货明细")),
)


def settlement_checklist(file_names: list[str]) -> dict:
    """按文件名判断《材料结算审定单》的结算四样缺哪些（合同 6.2 条）。

    只判断文件在不在（按关键词），不判断「原件 / 复印件」：文件名看不出来。
    送货单与供货明细表要求原件、材料合同与增补协议要求复印件，原件与否需人工核实物。
    返回：
    - present：四样各自的在/不在；
    - matched：每样命中的文件名（命中多个时全列）；
    - missing：缺的几样（按结算四样的固定顺序）；
    - note：说明原件与否无法从文件名判断。
    """
    names = [str(n) for n in (file_names or [])]
    present: dict = {}
    matched: dict = {}
    for item, keys in _CHECKLIST_ITEMS:
        hit = [n for n in names if any(k in n for k in keys)]
        present[item] = bool(hit)
        matched[item] = hit
    return {
        "present": present,
        "matched": matched,
        "missing": [item for item, _ in _CHECKLIST_ITEMS if not present[item]],
        "note": ("文件名判断不了是否原件：送货单、供货明细表要求原件，材料合同、增补协议要求复印件"
                 "（合同 6.2 条）；这里只检查文件在不在，原件与否需人工核实物或文件内容。"),
    }


def replace_tracking(takeoff: "GlassTakeoff") -> dict:
    """从补单提料单提取补单追踪键：玻璃编号列表 + 按玻璃编号反查原单的建议。

    玻璃编号前缀与原单提料单编号之间没有直接映射（例如 BL05-1 属于哪张原单，程序推不出），
    所以**不返回「原单编号集合」、不瞎连**：`original_takeoff_nos` 恒为空列表，靠玻璃编号在
    原单提料单里反查；原单查不到报缺（铁律 3）。
    """
    glass_nos = [
        str(ln.glass_no or "").strip()
        for ln in (takeoff.lines if takeoff is not None else [])
        if str(ln.glass_no or "").strip()
    ]
    return {
        "takeoff_no": str(getattr(takeoff, "takeoff_no", "") or ""),
        "glass_nos": glass_nos,
        #: 玻璃编号前缀与原单编号无直接映射，无法直接推出；留待按玻璃编号反查（原单查不到报缺）
        "original_takeoff_nos": [],
        "note": ("补单按玻璃编号与原单关联；玻璃编号前缀与原单编号无直接映射，"
                 "建议按玻璃编号在原单提料单里反查，原单查不到报缺、不瞎连。"),
    }


# ---------------------------------------------------------------- 补片关联留待 DDL 窗口
# 「补片」关联（补单提料单 → 原单提料单）2026-12-10 拍板不进 bll/store/links.py：
# links.py 的关联类型全是「一行 → 它所属的文件」（_FINDERS 走库里现成的外键列，零 DDL 就能解析），
# 而补片关联是「提料单 → 提料单」。库里没有提料单表，也没有通用关联表（bll/store/db.py 的表单里
# 没有能挂这类关联的表），要落库必须新增表 / 列，属于 DDL 窗口的事。等中融订单包入库
# （提料单进库）那一期一起做；这之前补单与原单的关联只靠 replace_tracking 的玻璃编号反查。
