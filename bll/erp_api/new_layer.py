"""新建一层（半成品）：合同上某一层 ERP 里哪个产品都没有时，照 ERP「产品定义」窗的拼法新拼一层（2026-12-04）。零 Qt。

用户 2026-12-04：「胶深也需要能新建啊，所有在erp里可以新建的都需要能新建」，问过之后勾了「半成品（某一层）」——取代 2026-11-24
「不替 ERP 建半成品」。ERP 里的半成品**不是一张单独的档案**：它就是产品的一层（`/BaseItem/Line` 那一行），在「产品定义」窗里
挑厚度、颜色、强化、膜面（玻璃）/ 厚度、气体、间隔条、封胶（中空）/ 厚度、胶膜颜色、胶膜类别（夹层），窗按这几格拼出这一层的
编号（CItemNo）与名字（CItemName），存产品时连层一起交。所以新建一层 = 照这几格拼一行、跟着新产品一起 `/BaseItem/Add`。

**拼法照抄 ERP 前端**（`/app/controller/BaseItems.js` 切换层那一段与 `/app/view/baseitem/Edit.js`，2026-12-04 不登录读的）：
- 两个小函数：`vesplit`（括号里那一截，「无处理」与没括号的回空）、`vssplit`（括号前那一截，「无处理」回空）。
- 玻璃：厚度下拉显示字典 `ddItemGPly` 的 Name（「12mm(12)」）→ Ply1 = 括号前（12mm）、Ply = 括号里（12）；颜色下拉显示 `ddItemGColor`
  的 NameMemo（「超白(SC)」，带「[…]」的去掉那一截）、值是 FName（超白）→ Color = FName；强化是 `/BaseItem/ProDict` 的 SType
  单选（显示 Name「钢化(T)」）→ ItemGSType = 括号前；膜面两面是 SurDeal 复选（值 FName、显示 Name「磨砂(M)」）→ Sur1 / Sur2 = 勾的
  FName 用逗号接、SurV1 / SurV2 = 「-」+ 括号里那几截；其他 = OthInfo。
  编号 = 强化括号里 + Ply + (颜色显示去掉 FName 的那一截) + SurV1 + SurV2 + 其他；
  名字按 ERP 系统参数 `bsItemCItemName`（'0'～'5'）六种拼法之一，再去掉第一个「无处理」。
- 中空：厚度 `ddItemHPly`、气体 `ddItemHGas`、间隔条 `ddItemHFType`、封胶 `ddItemHJType` 都显示 Name、存显示的那几个字
  （ItemHGas / ItemJType / ItemHJType）；编号 = 厚度括号里 + 气体括号里 + 间隔条括号里 + 「(」封胶括号里「)」（参数 `bsItemZKJGW`
  为 '1' 时间隔条与气体换个先后；`bsItemCItemName` 为 '5' 时不要封胶那一截），名字同编号去掉「无处理」。胶深（ItemHJPly）是产品的事，
  跟样板走（`new_product.plan_product`）。
- 夹层：厚度 `ddItemIPly`、胶膜颜色 `ddItemJColor`、胶膜类别 `ddItemJType` 都显示 Name、存显示的那几个字（Color / ItemJType）；
  编号 = 厚度括号里 + 类别括号里 + 「(」颜色括号里「)」，名字 = 厚度括号里 + 类别括号里 + 「(」颜色括号前「)」（参数 '5' 时不要括号那一截）。

**那两个系统参数我们读不到**（在 ERP 的 `MyApp.userSyscfg` 里，登录后才有、没有接口），所以**先拿这家 ERP 里现成的层核一遍**：样板产品
各层与读过的几个产品的层，照它们存的几格按每一种参数重拼，**编号与名字都拼得一模一样**的参数才算这家的（`rules`）；照还剩的几种参数
拼新的这一层，**拼出来都一样**才用，不一样就不建、说清认不出拼法（`resolve`）——绝不猜一种参数（铁律 3）。

**工序**（Wip）：照样板产品同一位置那一层的工序（ERP 的工序跟着位置走，同 `new_product` 文件头），再照 ERP 窗里改强化 / 膜面时
那两段改法改（`adjust_wip`：强化换了，去掉旧的那一道、新的带「钢」就加「钢化」、新的本身是工序就加上；膜面勾上的那一道是工序就加上、
去掉的拿掉），新加的照 ERP 工序字典的先后插（`processes.insert_wip`），存产品之前 `/BaseItem/VerifyWipSort` 照旧核一遍。

字典读不出（这家 ERP 没有这一份、没登录）就不摆那一格、不建（`problems` 说清哪一份读不出）。数一个都不编：每一格只能从字典里挑。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from bll.erp_api import catalog
from bll.erp_api.session import ErpError

GLASS, HOLLOW, FILM = "玻璃", "中空", "夹层"
#: 每一种层要挑的几格（先后 = 窗里摆的先后）
FIELDS = {
    GLASS: ("ply", "color", "temper", "sur1", "sur2", "other"),
    HOLLOW: ("ply", "gas", "spacer", "seal"),
    FILM: ("ply", "color", "type"),
}
#: 这几格来自哪一份数据字典（`/DataDict/DefinePro?dicttype=`；照 ERP 产品定义窗那几个下拉）
DICT_OF = {
    (GLASS, "ply"): "ddItemGPly", (GLASS, "color"): "ddItemGColor",
    (HOLLOW, "ply"): "ddItemHPly", (HOLLOW, "gas"): "ddItemHGas", (HOLLOW, "spacer"): "ddItemHFType",
    (HOLLOW, "seal"): "ddItemHJType",
    (FILM, "ply"): "ddItemIPly", (FILM, "color"): "ddItemJColor", (FILM, "type"): "ddItemJType",
}
#: 强化、膜面来自 `/BaseItem/ProDict`（SType / SurDeal）
PRODICT_OF = {(GLASS, "temper"): "SType", (GLASS, "sur1"): "SurDeal", (GLASS, "sur2"): "SurDeal"}
#: 能空着的几格（强化可以不挑 = 无处理；膜面、其他可以没有；中空的间隔条可以没有）
OPTIONAL = {(GLASS, "temper"), (GLASS, "sur1"), (GLASS, "sur2"), (GLASS, "other"), (HOLLOW, "spacer")}
#: 多选的几格
MULTI = {(GLASS, "sur1"), (GLASS, "sur2")}
#: ERP 系统参数 `bsItemCItemName` 的六种、`bsItemZKJGW` 的两种
NAME_RULES = ("0", "1", "2", "3", "4", "5")
ZK_RULES = ("0", "1")
_BRACKET = re.compile(r"\[.*?\]")


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def vesplit(v) -> str:
    """ERP 的 vesplit：括号里那一截（「钢化(T)」→「T」）；「无处理」、没括号的回空。"""
    v = _s(v)
    if v == "无处理" or "(" not in v:
        return ""
    return v[v.index("(") + 1:].replace(")", "", 1)


def vssplit(v) -> str:
    """ERP 的 vssplit：括号前那一截（「钢化(T)」→「钢化」）；「无处理」回空，没括号的原样。"""
    v = _s(v)
    if v == "无处理":
        return ""
    return v[:v.index("(")] if v.find("(") > 0 else v


def _num(value) -> str:
    """数写成比得上的字（「1.520」「1.52」都是 1.52、「12.0」是 12）；不是数的原样（去首尾空白）。"""
    from bll.numfmt import fmt_num

    return _s(fmt_num(_s(value)))


@dataclass
class Dicts:
    """这家 ERP 的几份字典：{dicttype: [行…]}、ProDict 的 SType / SurDeal、工序先后 {工序名: FLine}。读不出的那一份不在 `rows` 里。"""
    rows: dict = field(default_factory=dict)
    stype: list = field(default_factory=list)
    surdeal: list = field(default_factory=list)
    wips: dict = field(default_factory=dict)
    failed: list = field(default_factory=list)
    kind_no: str = ""


def load(session, kind_no: str = "") -> Dicts:
    """读几份字典与 ProDict（只读）。某一份读不出记进 `failed`、照样往下读；按了停止照抛。"""
    out = Dicts(kind_no=_s(kind_no))
    for name in sorted(set(DICT_OF.values())):
        try:
            got = catalog.records(session.get_json("/DataDict/DefinePro", {"dicttype": name, "p": "p"}))
        except ErpError as exc:
            if exc.code == "stopped":
                raise
            out.failed.append(name)
            continue
        out.rows[name] = [r for r in got if isinstance(r, dict) and _s(r.get("FName") or r.get("Name"))]
    try:
        pro = session.post_form("/BaseItem/ProDict", {"KindNo": _s(kind_no)}) or {}
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        out.failed.append("ProDict")
        pro = {}
    out.stype = [r for r in (pro.get("SType") or []) if isinstance(r, dict) and _s(r.get("Name"))]
    out.surdeal = [r for r in (pro.get("SurDeal") or []) if isinstance(r, dict) and _s(r.get("FName"))]
    for w in pro.get("BaseWip") or []:
        try:
            line = float(w.get("FLine"))
        except (TypeError, ValueError):
            continue
        if _s(w.get("WipName")) and line > 0:
            out.wips[_s(w.get("WipName"))] = line
    return out


def _source(dicts: Dicts, kind: str, fieldname: str) -> list | None:
    if (kind, fieldname) in DICT_OF:
        return dicts.rows.get(DICT_OF[(kind, fieldname)])
    if (kind, fieldname) in PRODICT_OF:
        return dicts.stype if PRODICT_OF[(kind, fieldname)] == "SType" else dicts.surdeal
    return None


def _label(kind: str, fieldname: str, row: dict) -> str:
    if (kind, fieldname) == (GLASS, "color"):
        return _BRACKET.sub("", _s(row.get("NameMemo") or row.get("FName")))
    return _s(row.get("Name") or row.get("FName"))


def _value(row: dict) -> str:
    return _s(row.get("FName") or row.get("Name"))


def options(dicts: Dicts, kind: str, fieldname: str) -> list[tuple[str, str]]:
    """窗里那一格能挑的 [(值, 摆出来的字)]；字典读不出回 []（「其他」是手填的，回 []）。"""
    rows = _source(dicts, kind, fieldname) or []
    seen, out = set(), []
    for row in rows:
        value = _value(row)
        if value and value not in seen:
            seen.add(value)
            out.append((value, _label(kind, fieldname, row)))
    return out


def missing_dicts(dicts: Dicts, kind: str) -> list[str]:
    """这一种层要用、却读不出的字典名（交给 `problems` 说）。"""
    out = []
    for f in FIELDS.get(kind, ()):
        if f == "other":
            continue
        if (kind, f) in DICT_OF and DICT_OF[(kind, f)] not in dicts.rows:
            out.append(DICT_OF[(kind, f)])
        elif (kind, f) in PRODICT_OF and "ProDict" in dicts.failed and "ProDict" not in out:
            out.append("ProDict")
    return out


def _find(dicts: Dicts, kind: str, fieldname: str, value: str) -> dict | None:
    for row in _source(dicts, kind, fieldname) or []:
        if _value(row) == value:
            return row
    return None


def problems(dicts: Dicts, kind: str, spec: dict) -> list[str]:
    """这一份挑法交不交得出一层：缺了必挑的、挑的不在字典里，一条一句、不带句号。"""
    if kind not in FIELDS:
        return [f"「{kind}」这种层不会新建"]
    out = [f"ERP 字典「{d}」读不出来" for d in missing_dicts(dicts, kind)]
    if out:
        return out
    for f in FIELDS[kind]:
        if f == "other":
            continue
        got = spec.get(f)
        values = [v for v in (got if isinstance(got, (list, tuple)) else [got]) if _s(v)]
        if not values:
            if (kind, f) not in OPTIONAL:
                out.append(f"{LABELS[f]}没挑")
            continue
        for v in values:
            if _find(dicts, kind, f, _s(v)) is None:
                out.append(f"{LABELS[f]}「{v}」ERP 字典里没有")
    return out


#: 每一格叫什么（窗里那一列的名字也用它）
LABELS = {"ply": "厚度", "color": "颜色", "temper": "强化", "sur1": "第一面", "sur2": "第二面", "other": "其他",
          "gas": "气体", "spacer": "间隔条", "seal": "封胶", "type": "胶膜类别"}


def kind_label(kind: str, fieldname: str) -> str:
    if (kind, fieldname) == (FILM, "color"):
        return "胶膜颜色"
    return LABELS.get(fieldname, fieldname)


# ---------------------------------------------------------------- 拼

def _glass_parts(spec: dict, dicts: Dicts) -> dict | None:
    ply = _find(dicts, GLASS, "ply", _s(spec.get("ply")))
    color = _find(dicts, GLASS, "color", _s(spec.get("color")))
    if ply is None or color is None:
        return None
    temper = _find(dicts, GLASS, "temper", _s(spec.get("temper"))) if _s(spec.get("temper")) else None
    if _s(spec.get("temper")) and temper is None:
        return None
    surs = {}
    for side in ("sur1", "sur2"):
        rows = []
        for v in spec.get(side) or []:
            row = _find(dicts, GLASS, side, _s(v))
            if row is None:
                return None
            rows.append(row)
        surs[side] = rows
    ply_label = _s(ply.get("Name") or ply.get("FName"))
    vqhcl = _s(temper.get("Name")) if temper else ""
    color_raw = _label(GLASS, "color", color)
    fname = _value(color)
    sur1 = ",".join(_value(r) for r in surs["sur1"])
    sur2 = ",".join(_value(r) for r in surs["sur2"])
    v1 = [vesplit(r.get("Name")) for r in surs["sur1"]]
    v2 = [vesplit(r.get("Name")) for r in surs["sur2"]]
    return {"ply_s": vssplit(ply_label), "ply_e": vesplit(ply_label), "fname": fname, "color_raw": color_raw,
            "vqhcl": vqhcl, "temper_fname": _value(temper) if temper else "", "sur1": sur1, "sur2": sur2,
            "surv1": ("-" + ",".join(v1)) if v1 else "", "surv2": ("-" + ",".join(v2)) if v2 else "",
            "other": _s(spec.get("other"))}


def _glass_name(p: dict, rule: str) -> str:
    ply_s, fname, sur1, sur2, other = p["ply_s"], p["fname"], p["sur1"], p["sur2"], p["other"]
    vs, ve = vssplit(p["vqhcl"]), vesplit(p["vqhcl"])
    if rule == "0":
        name = ply_s + fname + sur1 + sur2 + vs + other
    elif rule == "1":
        name = ply_s + fname + ve + sur1 + sur2 + other
    elif rule == "2":
        name = ply_s + " " + fname + sur1 + sur2 + vs + other
    elif rule == "3":
        name = ply_s + " " + fname + ve + sur1 + sur2 + other
    elif rule == "4":
        name = ply_s + " " + fname + (" " + sur1 if sur1 else "") + (" " + sur2 if sur2 else "") \
            + (" " + vs if vs else "") + (" " + other if other else "")
    else:
        name = ply_s + fname + sur1 + sur2 + other
    return name.replace("无处理", "", 1)


def names(kind: str, spec: dict, dicts: Dicts, rule: str, zk: str) -> tuple[str, str] | None:
    """照 ERP 的拼法交回 (编号, 名字)；挑的哪一格不在字典里回 None。"""
    if kind == GLASS:
        p = _glass_parts(spec, dicts)
        if p is None:
            return None
        color = p["color_raw"].replace(p["fname"], "", 1)
        no = vesplit(p["vqhcl"]) + p["ply_e"] + color + p["surv1"] + p["surv2"] + p["other"]
        return no, _glass_name(p, rule)
    if kind == HOLLOW:
        rows = {f: _find(dicts, HOLLOW, f, _s(spec.get(f))) if _s(spec.get(f)) else None for f in FIELDS[HOLLOW]}
        if rows["ply"] is None or rows["gas"] is None or rows["seal"] is None \
                or (_s(spec.get("spacer")) and rows["spacer"] is None):
            return None
        ply_e, gas_e = vesplit(rows["ply"].get("Name")), vesplit(rows["gas"].get("Name"))
        jgt_e = vesplit(rows["spacer"].get("Name")) if rows["spacer"] else ""
        hj_e = vesplit(rows["seal"].get("Name"))
        temp = ply_e + gas_e + jgt_e + "(" + hj_e + ")"
        if zk == "1":
            temp = ply_e + jgt_e + gas_e + "(" + hj_e + ")"
        if rule == "5":
            temp = ply_e + gas_e + jgt_e
        return temp, temp.replace("无处理", "", 1)
    if kind == FILM:
        rows = {f: _find(dicts, FILM, f, _s(spec.get(f))) for f in FIELDS[FILM]}
        if any(r is None for r in rows.values()):
            return None
        temp = vesplit(rows["ply"].get("Name")) + vesplit(rows["type"].get("Name"))
        no = temp + "(" + vesplit(rows["color"].get("Name")) + ")"
        name = temp if rule == "5" else temp + "(" + vssplit(rows["color"].get("Name")) + ")"
        return no, name.replace("无处理", "", 1)
    return None


# ---------------------------------------------------------------- 照合同上的写法预填

_LEAD_NUM = re.compile(r"^\s*(\d+(?:\.\d+)?)")


def _ply_num(row: dict) -> str:
    raw = vesplit(row.get("Name")) or vssplit(row.get("Name") or row.get("FName")).replace("mm", "")
    return _num(raw)


def _fold(text) -> str:
    """比字用的写法：全半角、大小写、空白、L0W 都不分（`match.norm`；合同上写「Low-E」、ERP 字典里是「Low-e」，2026-12-04 第二回）。"""
    from bll.erp_api.match import norm

    return norm(text)


def _longest(rows: list, text: str, keys) -> str | None:
    """字典里逐字出现在这一层写法里的那一项（几项都出现取最长的；最长的不止一项回 None）。两个字以上的比的时候全半角、大小写、
    空白不分（`_fold`）；一个字的（间隔条、气体的代号「A」这种）照旧逐字比，不然会认进别的词里的小写字母。"""
    hits = {}
    folded = _fold(text)
    for row in rows or []:
        for word in keys(row):
            raw = _s(word)
            if not raw:
                continue
            word = _fold(raw) if len(raw) >= 2 else raw
            if word and word in (folded if len(raw) >= 2 else text):
                hits[_value(row)] = max(hits.get(_value(row), 0), len(word))
    if not hits:
        return None
    best = max(hits.values())
    top = [v for v, n in hits.items() if n == best]
    return top[0] if len(top) == 1 else None


def from_text(kind: str, text: str, dicts: Dicts, base: dict | None = None) -> dict:
    """「新建这一层」那一窗的预填：照合同上这一层的写法，**只认字典里逐字出现在写法里的**那几项（厚度认开头那个数）；认不出的那一格
    照样板那一层倒回来的（`base`，`decode`）。只是预填，人在窗里看着改、点了才算（铁律 3：不替人定）。"""
    spec = dict(base or {})
    spec["kind"] = kind
    text = _s(text)
    lead = _LEAD_NUM.match(text)
    if lead:
        hit = [r for r in _source(dicts, kind, "ply") or [] if _ply_num(r) == _num(lead.group(1))]
        if len(hit) == 1:
            spec["ply"] = _value(hit[0])
    rest = text[lead.end():] if lead else text
    if kind == GLASS:
        color = _longest(_source(dicts, GLASS, "color"), rest, lambda r: [_value(r)])
        if color:
            spec["color"] = color
        temper = _longest([r for r in dicts.stype if vssplit(r.get("Name"))], rest, lambda r: [_value(r)])
        if temper:
            spec["temper"] = temper
        for side in ("sur1", "sur2"):                # 样板那一层的膜面合同上没写的不带过来
            spec[side] = [v for v in spec.get(side) or [] if _s(v) and _fold(v) in _fold(rest)]
    elif kind == HOLLOW:
        def leads(code: str) -> bool:               # 写法以气体代号开头；两个字以上的大小写不分（「12AR」是氩气，不是「A」空气）
            return bool(code) and (_fold(rest).startswith(_fold(code)) if len(code) >= 2 else rest.startswith(code))

        gas = _longest(_source(dicts, HOLLOW, "gas"), rest,
                       lambda r: [_value(r)] + ([vesplit(r.get("Name"))] if leads(vesplit(r.get("Name"))) else []))
        if gas:
            spec["gas"] = gas
        spacer = _longest(_source(dicts, HOLLOW, "spacer"), rest, lambda r: [_value(r), vesplit(r.get("Name"))])
        if spacer:
            spec["spacer"] = spacer
        seal = re.search(r"[(（]([^()（）]+)[)）]\s*$", rest)
        if seal:
            hit = [r for r in _source(dicts, HOLLOW, "seal") or []
                   if seal.group(1) in (vesplit(r.get("Name")), _value(r))]
            if len(hit) == 1:
                spec["seal"] = _value(hit[0])
    elif kind == FILM:
        jtype = _longest(_source(dicts, FILM, "type"), rest, lambda r: [_value(r), vesplit(r.get("Name"))])
        if jtype:
            spec["type"] = jtype
        color = _longest(_source(dicts, FILM, "color"), rest,
                         lambda r: [vssplit(r.get("Name")), f"({vesplit(r.get('Name'))})" if vesplit(r.get("Name")) else ""])
        if color:
            spec["color"] = color
    return spec


# ---------------------------------------------------------------- 从现成的层倒回挑法

def decode(row: dict, dicts: Dicts) -> dict | None:
    """一个现成的层（`/BaseItem/Line` 那一行）是照哪几格挑出来的：交回 {"kind": …, 各格…}；有一格在字典里对不上回 None。
    用来：①核这家 ERP 的拼法参数（`rules`）；②「新建这一层」窗照样板那一层预填。"""
    kind = _s(row.get("LayType"))
    if kind == GLASS:
        ply = next((r for r in dicts.rows.get(DICT_OF[(GLASS, "ply")]) or []
                    if vssplit(r.get("Name")) == _s(row.get("Ply1"))), None)
        color = _find(dicts, GLASS, "color", _s(row.get("Color")))
        if ply is None or color is None:
            return None
        gs = _s(row.get("ItemGSType"))
        temper = ""
        if gs:
            hit = [r for r in dicts.stype if vssplit(r.get("Name")) == gs]
            if len(hit) != 1:
                return None
            temper = _value(hit[0])
        spec = {"kind": GLASS, "ply": _value(ply), "color": _value(color), "temper": temper,
                "other": _s(row.get("OthInfo"))}
        for side, key in (("sur1", "Sur1"), ("sur2", "Sur2")):
            values = []
            for part in [x for x in _s(row.get(key)).split(",") if x.strip()]:
                if "(" in part:                          # 窗里每一面后面能填一截「(…)」，倒不回来
                    return None
                if _find(dicts, GLASS, side, part.strip()) is None:
                    return None
                values.append(part.strip())
            spec[side] = values
        return spec
    if kind == HOLLOW:
        ply = next((r for r in dicts.rows.get(DICT_OF[(HOLLOW, "ply")]) or []
                    if vssplit(r.get("Name")) == _s(row.get("Ply1"))), None)

        def by_name(fieldname, raw):
            if not _s(raw):
                return ""
            hit = [r for r in dicts.rows.get(DICT_OF[(HOLLOW, fieldname)]) or [] if _s(r.get("Name")) == _s(raw)]
            return _value(hit[0]) if len(hit) == 1 else None

        gas, spacer, seal = by_name("gas", row.get("ItemHGas")), by_name("spacer", row.get("ItemJType")), \
            by_name("seal", row.get("ItemHJType"))
        if ply is None or not gas or spacer is None or not seal:
            return None
        return {"kind": HOLLOW, "ply": _value(ply), "gas": gas, "spacer": spacer, "seal": seal}
    if kind == FILM:
        ply = next((r for r in dicts.rows.get(DICT_OF[(FILM, "ply")]) or []
                    if vssplit(r.get("Name")) == _s(row.get("Ply1"))), None)
        color = [r for r in dicts.rows.get(DICT_OF[(FILM, "color")]) or [] if _s(r.get("Name")) == _s(row.get("Color"))]
        jtype = [r for r in dicts.rows.get(DICT_OF[(FILM, "type")]) or [] if _s(r.get("Name")) == _s(row.get("ItemJType"))]
        if ply is None or len(color) != 1 or len(jtype) != 1:
            return None
        return {"kind": FILM, "ply": _value(ply), "color": _value(color[0]), "type": _value(jtype[0])}
    return None


def rules(rows: list[dict], dicts: Dicts) -> list[tuple[str, str]]:
    """这家 ERP 的拼法参数 (bsItemCItemName, bsItemZKJGW) 里，照这几行现成的层倒回去重拼、编号名字都一模一样的那几种。
    一行都倒不回来的种类不约束参数（交回的就多几种，`resolve` 再看拼出来一不一样）。
    **2026-12-04 第二回**：每一行都拼得回的那几种一种都不剩时（ERP 里有人手改过名字的层、按老拼法建的老层，一行就把交集清空了、
    「新建这一层」整个建不了），退一步取拼得回**过半、至少两行**的那几种；不到这个数照旧交回空的（认不出就不建，铁律 3）。"""
    combos = [(r, z) for r in NAME_RULES for z in ZK_RULES]
    decoded = [(row, spec) for row, spec in ((row, decode(row, dicts)) for row in rows) if spec is not None]

    def fits(combo, row, spec) -> bool:
        got = names(spec["kind"], spec, dicts, combo[0], combo[1])
        return got is not None and got[0] == _s(row.get("CItemNo")) and got[1] == _s(row.get("CItemName"))

    strict = list(combos)
    for row, spec in decoded:
        strict = [c for c in strict if fits(c, row, spec)]
        if not strict:
            break
    if strict or not decoded:
        return strict
    counts = {c: sum(1 for row, spec in decoded if fits(c, row, spec)) for c in combos}
    best = max(counts.values())
    if best < 2 or best * 2 <= len(decoded):
        return []
    return [c for c in combos if counts[c] == best]


#: 名字旁证至少几条才拿来收窄（一条可能是碰巧）
MIN_VOTES = 2


def name_votes(layer_names, dicts: Dicts) -> tuple[dict, dict]:
    """零请求的旁证：产品清单里各层的名字（[(种类, 名字)…]，`new_product.catalog_layer_names`）照哪几种拼法拼得出来。
    交回 ({bsItemCItemName: 票数}, {bsItemZKJGW: 票数})；一个名字照几种拼法都拼得出（分不出）就不投。
    样板那几层倒回去分不出参数时才用（比如样板的间隔条没有括号、看不出气体与间隔条谁在前）。"""
    rule_votes: dict = {}
    zk_votes: dict = {}
    g_plies = dicts.rows.get(DICT_OF[(GLASS, "ply")]) or []
    g_colors = dicts.rows.get(DICT_OF[(GLASS, "color")]) or []
    tempers = [None] + list(dicts.stype)
    h_plies = dicts.rows.get(DICT_OF[(HOLLOW, "ply")]) or []
    gases = [vesplit(r.get("Name")) for r in dicts.rows.get(DICT_OF[(HOLLOW, "gas")]) or []]
    spacers = [vesplit(r.get("Name")) for r in dicts.rows.get(DICT_OF[(HOLLOW, "spacer")]) or []]
    seen = set()
    for kind, name in layer_names or ():
        name = _s(name)
        if not name or (kind, name) in seen:
            continue
        seen.add((kind, name))
        if kind == GLASS:
            hits = set()
            for ply in g_plies:
                ply_s = vssplit(ply.get("Name") or ply.get("FName"))
                if not ply_s or not name.startswith(ply_s):
                    continue
                for color in g_colors:
                    if _value(color) not in name:
                        continue
                    for temper in tempers:
                        p = _glass_parts({"ply": _value(ply), "color": _value(color),
                                          "temper": _value(temper) if temper else ""}, dicts)
                        if p is None:
                            continue
                        # 产品清单里的层名是从产品名拆的，「无处理」全去掉了（层名只去掉第一个，见 `new_product` 文件头）
                        hits.update(rule for rule in NAME_RULES if _glass_name(p, rule).replace("无处理", "") == name)
            if hits and len(hits) < len(NAME_RULES):
                for rule in hits:
                    rule_votes[rule] = rule_votes.get(rule, 0) + 1
        elif kind == HOLLOW:
            hits = set()
            for ply in h_plies:
                ply_e = vesplit(ply.get("Name"))
                if not ply_e or not name.startswith(ply_e):
                    continue
                rest = name[len(ply_e):]
                for gas in gases:
                    for jgt in spacers:
                        if not gas or not jgt:
                            continue
                        if rest.startswith(gas + jgt + "(") or rest == gas + jgt:
                            hits.add("0")
                        if rest.startswith(jgt + gas + "(") or rest == jgt + gas:
                            hits.add("1")
            if len(hits) == 1:
                zk = hits.pop()
                zk_votes[zk] = zk_votes.get(zk, 0) + 1
    return rule_votes, zk_votes


def _narrow(combos: list, votes: tuple[dict, dict]) -> list:
    """按名字旁证收窄参数：票数最多的那几种（并列的都留）；票不够 `MIN_VOTES` 的那一维不收；收完一种都不剩就原样交回。"""
    rule_votes, zk_votes = votes

    def top(counts: dict, present: set) -> set | None:
        counts = {k: v for k, v in counts.items() if k in present}
        if not counts or max(counts.values()) < MIN_VOTES:
            return None
        best = max(counts.values())
        return {k for k, v in counts.items() if v == best}

    rules_ok = top(rule_votes, {r for r, _z in combos})
    zks_ok = top(zk_votes, {z for _r, z in combos})
    kept = [(r, z) for r, z in combos if (rules_ok is None or r in rules_ok) and (zks_ok is None or z in zks_ok)]
    return kept or list(combos)


def resolve(kind: str, spec: dict, dicts: Dicts, combos: list, layer_names=()) -> tuple[str, str] | str:
    """照还剩的几种参数拼这一层：都一样回 (编号, 名字)；不一样时拿产品清单里各层的名字当旁证再收窄一次（`name_votes`），
    还不一样或一种都没剩回一句原因（不带句号）。"""
    bad = problems(dicts, kind, spec)
    if bad:
        return bad[0]
    if not combos:
        return "这家 ERP 现成的层照哪一种拼法都拼不回原样，认不出半成品名字的拼法"
    got = {names(kind, spec, dicts, rule, zk) for rule, zk in combos}
    got.discard(None)
    if len(got) > 1 and layer_names:
        got = {names(kind, spec, dicts, rule, zk) for rule, zk in _narrow(combos, name_votes(layer_names, dicts))}
        got.discard(None)
    if len(got) != 1:
        return "这家 ERP 现成的层分不出用的是哪一种拼法，新的这一层照几种拼法拼出来不一样"
    return got.pop()


def adjust_wip(base_row: dict, base_spec: dict | None, spec: dict, dicts: Dicts) -> str:
    """新的这一层的工序：照样板那一层的工序，按 ERP 窗里改强化 / 膜面那两段改法改（文件头）。玻璃以外原样。"""
    from bll.erp_api.processes import insert_wip

    start = [w.strip() for w in _s(base_row.get("Wip")).split(",") if w.strip()]
    if spec.get("kind") != GLASS:
        return ",".join(start)
    # 先照 ERP 窗里那两段改法算出「该有哪几道」（先后不管），再把多出来的照工序字典的先后插进原来的工序里
    have = list(start)
    old, new = _s((base_spec or {}).get("temper")), _s(spec.get("temper"))
    if old != new:
        # 改强化（Edit.js 强化单选的 change）：去掉旧的、新的带「钢」就要有「钢化」、新的本身是工序就加。ERP 那一段是先加「钢化」
        # 再去掉旧的——旧的正是「钢化」时（钢化 改 半钢化）刚加的也一起去掉、这一层就没了钢化工序；照它的意思排成先去后加
        have = [w for w in have if w != old]
        if "钢" in new and "钢化" not in have:
            have.append("钢化")
        if new and new in dicts.wips and new not in have:
            have.append(new)
    for side in ("sur1", "sur2"):                    # 改膜面（BaseItems.js 的 changeWip）：勾上的是工序就加、去掉的拿掉
        before, after = list((base_spec or {}).get(side) or []), list(spec.get(side) or [])
        for gone in before:
            if gone not in after:
                have = [w for w in have if w != gone]
        for got in after:
            if got not in before and got in dicts.wips and got not in have:
                have.append(got)
    wips = [w for w in start if w in have]
    for wip in have:
        if wip in wips:
            continue
        placed = insert_wip(wips, wip, "", dicts.wips)
        wips = placed if placed is not None else wips + [wip]
    return ",".join(wips)


def build(base_row: dict, spec: dict, dicts: Dicts, combos: list, layer_names=()) -> dict | str:
    """新的这一层：照样板同一位置那一层的整行（字段、层的种类、胶深、工序都跟它），换上挑的几格、拼好的编号名字、改好的工序。
    拼不成回一句原因（不带句号）。`layer_names`：产品清单里各层的名字（拼法分不出时的旁证，`resolve`）。"""
    kind = _s(spec.get("kind"))
    if kind != _s(base_row.get("LayType")):
        return f"样板这一层是「{_s(base_row.get('LayType'))}」，不是「{kind}」"
    got = resolve(kind, spec, dicts, combos, layer_names)
    if isinstance(got, str):
        return got
    no, name = got
    row = dict(base_row)
    row.update({"CItemNo": no, "CItemName": name, "PlySelect": True, "ColorSelect": True})
    ply = _find(dicts, kind, "ply", _s(spec.get("ply")))
    label = _s(ply.get("Name") or ply.get("FName"))
    row["Ply1"], row["Ply"] = vssplit(label), float(_num(vesplit(label)) or 0)
    if kind == GLASS:
        temper = _find(dicts, GLASS, "temper", _s(spec.get("temper"))) if _s(spec.get("temper")) else None
        surs = {side: [_find(dicts, GLASS, side, v) for v in spec.get(side) or []] for side in ("sur1", "sur2")}
        row.update({"Color": _s(spec.get("color")), "ColorName": _s(spec.get("color")),
                    "ItemGSType": vssplit(temper.get("Name")) if temper else "",
                    "OthInfo": _s(spec.get("other")),
                    "Sur1": ",".join(_value(r) for r in surs["sur1"]), "Sur2": ",".join(_value(r) for r in surs["sur2"]),
                    "SurV1": ("-" + ",".join(vesplit(r.get("Name")) for r in surs["sur1"])) if surs["sur1"] else "",
                    "SurV2": ("-" + ",".join(vesplit(r.get("Name")) for r in surs["sur2"])) if surs["sur2"] else ""})
        row["GPly"] = row["Ply"]
    elif kind == HOLLOW:
        def raw(fieldname):
            hit = _find(dicts, HOLLOW, fieldname, _s(spec.get(fieldname))) if _s(spec.get(fieldname)) else None
            return _s(hit.get("Name")) if hit else ""
        row.update({"ItemHGas": raw("gas"), "ItemJType": raw("spacer"), "ItemHJType": raw("seal")})
        row["GPly"] = row["Ply"]
    else:
        color = _find(dicts, FILM, "color", _s(spec.get("color")))
        jtype = _find(dicts, FILM, "type", _s(spec.get("type")))
        row.update({"Color": _s(color.get("Name")), "ItemJType": _s(jtype.get("Name"))})
        row["GPly"] = row["Ply"]
    row["Wip"] = adjust_wip(base_row, decode(base_row, dicts), spec, dicts)
    return row
