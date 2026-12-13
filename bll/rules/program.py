"""程序执行的规则（2026-10-09 规则中心第 ⑦ 件；用户拍板「缺省值这类由程序执行」）。

由来：公司库里有一条规则写着「磨边，底单中如无特殊要求则默认精磨四边……钢化，若无则默认写打CCC+代码……」，
而程序护栏写着「原文里没有的一律填 null」——模型同时收到这两句，做与不做都会原样印到要签章的合同上，
体检也照出来是「与护栏相反」。这类话交给模型是在赌它听哪一句；**由程序照着做，结果才确定**，而且能当场点名
「这几格是按本厂缺省填的」，同「中空默认 12 天」那一条的做法一样。规则里「先提示是否……」那种要向人提问的话
也是同一类：转格式那条路上模型没有向人提问的口子，程序有（缺漏确认窗）。

口径（别改松）：
- **类型目录由开发者写**（`TYPES`），模型与员工都只填参数；参数过程序校验（`validate`），过不了不收。
  评审时否掉的 DeepSeek 那一条（「LLM 从员工的话里生成 DSL 硬规则」）就是在这里守住的。
- **人看到的那句话由程序按参数写**（`render`），存进那一版的正文；程序执行的规则**不进提示词**。
- 第一种类型「原件没写时」（`when_missing`）：加工要求里的某一项工序原件没写——认的是这一项的几个字在不在——
  就照做法办：**补本厂的写法并点名**（`fill`）、**在缺漏确认窗里问、预填本厂的写法**（`ask_prefilled`）、
  **问、空着**（`ask_empty`）。
- **补的那一行接在加工要求编号条目的末尾、往下接着编号，原有的行一个字不动**；原件没编号就接在开头那几行
  （「项目名称」「膜系」之类）后面、不编号。
- 认「在不在」看两处：模型抄回来的加工要求、原文。**两处都没有才算原件没写**——模型漏抄了而原件写着别的写法时，
  补一个缺省值就是编数。原文看不到（整份扫描件直接交给模型）时只看抄回来的，并说一句。

纯 bll、零 Qt。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: 类型目录（只此一份）。加一种类型 = 在这里写参数、校验、执行，三样一起。
#: `config_default`（2026-10-23 比对组组7）：产品名称里原件没写的钢化程度、胶片颜色按本厂的写法补。执行在
#: `sheet_facts.canonical_config`（`config_defaults` 把参数交过去）；`apply` 只执行 `when_missing`，
#: **老版本的程序遇到这一类型直接跳过**（1.5.0 及以前的 `apply` 第一句就是「不是 when_missing 就跳过」），
#: 只是「AI 规矩」页签上那一条显示成认不出。
#: 第三样「玻璃颜色」（2026-10-25 用户：「当产品名称里面没有提到普白和超白的时候，行业默认是超白，“超白”写在mm后面，
#: 这条规则优先级很高，不算瞎编而是查缺补漏」）：玻璃那一片原件没写颜色时写在「mm」后面；1.6.0 及以前的程序不认这一个
#: `part`（`validate` 回「只管这几样」、这一条当参数不对跳过），所以要等各台机器升级它才真用上
#: `field_default`（2026-11-01 大合同）：合同上一格原件没写时，缺漏确认窗里预填本厂的写法（「定金几天内付」写 3、
#: 「付款方式」写「发货前付清全款」——用户拍板「当本厂缺省预填」，人改了照人填的；不弹窗的那条路照它填）。
#: 管哪几格由开发者写死（`FIELD_DEFAULTS`）；执行在 `any_export._plan_asks`（`field_defaults` 把参数交过去）。
#: 1.9.0 及以前的程序不认这一类型：`apply` 只执行 when_missing、`config_defaults` 只认 config_default，照旧跳过
#: `file_name`（2026-11-14 用户：「现在合同的输出名字需要跟着锦绣前程的标准走，关于各种文件起名的规则可以单开一类」）：
#: 转出来的单据起什么文件名（参数 `pattern`，几块与校验只在 `bll/naming.py`）；管哪几种单据看这一条的「版式」，执行在
#: `naming.rule_pattern`（`exports.doc_file_name` 那几个出口都问它）。「AI 规矩」页签「用在哪」写「文件起名」、单列一类
#: （`listing.feature_hit`）。1.14.0 及以前的程序不认这一类型：页签上写「认不出这一种程序规则」，`apply` 照旧跳过，起名照老样子
TYPES = {"when_missing": "原件没写时", "config_default": "产品名称没写时", "field_default": "合同上的格子没写时",
         "file_name": "输出文件的名字"}

#: 「合同上的格子没写时」管哪几格：模板上的键 → (名字, 值的样子：days = 一到三位的天数，text = 三十个字以内的一句)
FIELD_DEFAULTS = {
    "deposit_days": ("定金几天内付", "days"),
    "payment_terms": ("付款方式", "text"),
    "lead_days": ("生产工期（天）", "days"),
    # 报价单（2026-11-28，整理页「报价单」）：「有效期为 N 天！」那一格；锦绣前程原版写的是 7 天，各家厂在「AI 规矩」里自己写一条
    "valid_days": ("报价有效期（天）", "days"),
}

#: 「产品名称没写时」管哪几样、各自能写什么（`None` = 一到四个汉字）
CONFIG_PARTS = {"钢化程度": ("钢化", "半钢化"), "胶片颜色": None, "玻璃颜色": ("超白", "白玻")}
_CONFIG_PART_KEYS = {"钢化程度": "temper", "胶片颜色": "film_color", "玻璃颜色": "glass_color"}
_SHORT_WORD = re.compile(r"^[一-鿿]{1,4}$")

#: 2026-11-14 加的两种（产品名称的本厂写法、加工要求编不编号）：校验、写正文、执行都在 `program_more`，这里只登记
from bll.rules import program_more as _more  # noqa: E402

TYPES.update(_more.TYPES)

#: 条件（固定词表）。`small_piece` 另要一个 n（毫米）。
WHENS = {
    "always": "总是",
    "insulated": "配置里有中空",
    "laminated": "配置里有夹层",
    "lowe": "配置里有 Low-E",
    # 膜面的缺省按单层 / 多层 Low-E 分两种（2026-10-14 锦绣前程那条规则：单层「在室外看第二面」、
    # 多层「每个单片的外视第2面」）。一片配置里 Low-E（或镀膜）出现两次以上算多层
    "lowe_one": "配置里只有单层 Low-E",
    "lowe_many": "有一片配置里有两层以上 Low-E",
    "small_piece": "有一片的宽或高小于 N 毫米",
    # 原件或模型抄回来的加工要求里提到某几个字时（另要一个 about：那几个字）。2026-10-16 比对组组3：彩釉没写哪一面，
    # 用户拍板「确认窗里问、不预填」——只在这一单有彩釉时问，别的单不问。
    # **1.0.0 及以前的程序不认这一个条件**（`validate` 回「条件只能是…」、转合同时提示条冒一句参数不对），
    # 用它的规则要等各台机器升到带它的版本再交进公司库
    "mentions": "原件或加工要求里提到某几个字",
}
#: 做法
MODES = {
    "fill": "补本厂的写法并点名",
    "ask_prefilled": "在缺漏确认窗里问，预填本厂的写法",
    "ask_empty": "在缺漏确认窗里问，空着",
}
#: 只有这几种版式有加工要求那一栏（合同、不附明细的合同、订单；大合同的加工要求写在产品表的「备注」那一格）
LAYOUTS_WITH_REQUIREMENTS = ("contract", "contract_flat", "order", "big_contract")


def has_requirements(layout_key: str) -> bool:
    """这一种版式有没有加工要求那一栏（程序规则补 / 问的地方）：`LAYOUTS_WITH_REQUIREMENTS` 那几种，外加本厂新建、照合同或订单
    填的出单格式（2026-12-03，`knowledge.model.family`）。"""
    if layout_key in LAYOUTS_WITH_REQUIREMENTS:
        return True
    from bll.knowledge.model import family

    return family(layout_key) in LAYOUTS_WITH_REQUIREMENTS

#: 「原件没写时」只往加工要求那一栏补一行或问一句：这些是单据上别的格子，不是加工要求里的工序，名字里带它们的不收
#: （2026-10-10 真 qwen 实测：用户要「原件没写金额就算出来填」，模型退而交了一条工序名叫「金额」的，
#: 照它执行就是往加工要求里补一行「金额：」——参数校验原先放行了）。这是这一种类型能管什么的定义，同 `TYPES` 一起由开发者写。
NOT_PROCESSES = ("金额", "单价", "价格", "价钱", "合计", "总价", "面积", "数量", "片数", "定金", "订金", "余款", "货款",
                 "合同号", "订单号", "单号", "需方", "供方", "客户", "日期", "时间", "交期", "地址", "电话", "账号", "开户", "税号",
                 "联系人", "项目名称", "提货", "送货")

_LAMINATED = ("PVB", "SGP", "胶片", "夹层", "夹胶")
_LOWE = ("LOW-E", "LOWE", "镀膜")
_NUMBERED = re.compile(r"^\s*(\d+)\s*[、.．]")


@dataclass
class Ask:
    """缺漏确认窗里多一问：标签就是工序名（铁律 12：只摆名字），预填本厂的写法或空着。"""

    name: str
    prefill: str = ""
    rule_ref: str = ""
    #: 人答了之后那一行照原样写、不接「工序名：」（参数 `bare`，见 `line_text`）
    bare: bool = False


@dataclass
class Applied:
    requirements: str = ""
    added: list[str] = field(default_factory=list)      # 补上的那几项（「磨边（精磨四边）」）
    asks: list[Ask] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 参数：校验与写成人话

def validate(type_code: str, params: dict) -> list[str]:
    """参数合不合规矩。回「哪里不对」的几句；空 = 收。"""
    if type_code not in TYPES:
        return [f"认不出这一种程序规则（{type_code}）"]
    p = params if isinstance(params, dict) else {}
    if type_code in _more.TYPES:
        return _more.validate(type_code, p)
    if type_code == "config_default":
        return _validate_config_default(p)
    if type_code == "field_default":
        return _validate_field_default(p)
    if type_code == "file_name":
        from bll import naming

        return naming.problems(p.get("pattern"))
    bad: list[str] = []
    name = str(p.get("name") or "").strip()
    if not name or len(name) > 12:
        bad.append("工序名要有，最多 12 个字")
    elif any(w in name for w in NOT_PROCESSES):
        bad.append(f"「{name}」不是加工要求里的一项工序：这一类只往加工要求那一栏补一行或问一句，"
                   "钱、数量、日期、抬头、提货方式这些格子它管不了")
    words = p.get("detect")
    if not isinstance(words, list) or not [w for w in words if str(w).strip()]:
        bad.append("要写认这一项在不在的字（至少一个）")
    elif any(len(str(w).strip()) > 10 for w in words):
        bad.append("认这一项的字每个最多 10 个字")
    mode = str(p.get("mode") or "")
    if mode not in MODES:
        bad.append("做法只能是：" + "、".join(MODES.values()))
    value = str(p.get("value") or "").strip()
    if mode in ("fill", "ask_prefilled") and not value:
        bad.append("要补或要预填，就得写本厂的写法")
    if len(value) > 40:
        bad.append("本厂的写法最多 40 个字")
    when = str(p.get("when") or "always")
    if when not in WHENS:
        bad.append("条件只能是：" + "、".join(WHENS.values()))
    if "bare" in p and not isinstance(p.get("bare"), bool):
        bad.append("「整行照写」只能是 true 或 false")
    if "even_if_present" in p and not isinstance(p.get("even_if_present"), bool):
        bad.append("「原件写了也问」只能是 true 或 false")
    if p.get("even_if_present") is True and mode == "fill":
        bad.append("「原件写了也问」只能配问人的做法，补一行的那种原件写了就不该再补")
    if when == "mentions":
        about = p.get("about")
        if not isinstance(about, list) or not [w for w in about if str(w).strip()]:
            bad.append("「提到某几个字时」要写是哪几个字（至少一个）")
        elif any(len(str(w).strip()) > 10 for w in about):
            bad.append("「提到某几个字时」每个字最多 10 个字")
    if when == "small_piece":
        try:
            n = int(p.get("n"))
        except (TypeError, ValueError):
            n = 0
        if not 1 <= n <= 10000:
            bad.append("「有一片小于 N 毫米」要写 N（1 到 10000）")
    return bad


def _validate_config_default(p: dict) -> list[str]:
    """「产品名称没写时」的参数：`part` 是钢化程度、胶片颜色或玻璃颜色，`value` 是本厂的写法。"""
    part = str(p.get("part") or "").strip()
    value = str(p.get("value") or "").strip()
    if part not in CONFIG_PARTS:
        return ["产品名称里只管「" + "」「".join(CONFIG_PARTS) + "」这几样"]
    allowed = CONFIG_PARTS[part]
    if allowed is not None and value not in allowed:
        return [f"{part}只能写「" + "」或「".join(allowed) + "」"]
    if allowed is None and not _SHORT_WORD.match(value):
        return [f"{part}要写一到四个汉字（如 透明）"]
    return []


def _validate_field_default(p: dict) -> list[str]:
    """「合同上的格子没写时」的参数：`field` 是 `FIELD_DEFAULTS` 里的一格，`value` 是本厂的写法。"""
    field_key = str(p.get("field") or "").strip()
    value = str(p.get("value") or "").strip()
    if field_key not in FIELD_DEFAULTS:
        return ["合同上的格子只管「" + "」「".join(zh for zh, _kind in FIELD_DEFAULTS.values()) + "」这几格"]
    zh, kind = FIELD_DEFAULTS[field_key]
    if kind == "days" and not re.fullmatch(r"[1-9]\d{0,2}", value):
        return [f"{zh}要写一个天数（1 到 999）"]
    if kind == "text" and (not value or len(value) > 30 or "\n" in value):
        return [f"{zh}要写一句话，最多 30 个字"]
    return []


def field_defaults(rules) -> dict[str, str]:
    """这一次挑上的「合同上的格子没写时」那几条 → {模板上的键: 本厂的写法}。参数不对的那一条不用（同 `apply` 的口径）。"""
    out: dict[str, str] = {}
    for _ref, type_code, params in rules or []:
        if type_code != "field_default" or not isinstance(params, dict) or validate(type_code, params):
            continue
        out[str(params["field"]).strip()] = str(params["value"]).strip()
    return out


def _when_zh(p: dict) -> str:
    when = str(p.get("when") or "always")
    if when == "mentions":
        about = "、".join(f"「{str(w).strip()}」" for w in p.get("about") or [] if str(w).strip())
        return f"原件或加工要求里提到{about}"
    if when == "small_piece":
        return f"有一片的宽或高小于 {int(p.get('n') or 0)} 毫米"
    return WHENS.get(when, when)


def render(type_code: str, params: dict, slug: str = "") -> tuple[str, str]:
    """按参数写出（标题, 正文）——人看到的就是这一句，存进那一版的正文。

    `slug`（2026-12-10 对内 / 对外两份绘图标准）：同一类程序规则按它落的那一条分写法（`drawing_standard` 用）。"""
    p = params or {}
    if type_code in _more.TYPES:
        return _more.render(type_code, p, slug=slug)
    if type_code == "file_name":
        from bll import naming

        pattern = str(p.get("pattern") or "").strip()
        return (f"文件名照「{pattern}」起",
                f"转出来的单据，程序照「{pattern}」起文件名（例：{naming.example(pattern)}.xlsx）；"
                "认不出的那一截不写，同名的已经有了就接「_2」。管哪几种单据看这一条的「版式」。")
    if type_code == "field_default":
        zh = FIELD_DEFAULTS.get(str(p.get("field") or "").strip(), (str(p.get("field") or ""), ""))[0]
        value = str(p.get("value") or "").strip()
        return (f"原件没写{zh}，预填「{value}」",
                f"合同上「{zh}」那一格原件没写时，程序在缺漏确认窗里预填「{value}」，人改了照人填的；不弹窗的那条路照它填。")
    if type_code == "config_default":
        part, value = str(p.get("part") or "").strip(), str(p.get("value") or "").strip()
        if part == "钢化程度":
            return (f"产品名称没写钢化程度，每片写「{value}」",
                    f"夹胶或中空玻璃原件一片都没写钢化程度、也没说不钢化时，程序在产品名称的每一片写「{value}」。")
        if part == "玻璃颜色":
            return (f"产品名称没写玻璃颜色，每片写「{value}」",
                    f"玻璃那几片原件一片都没写超白、白玻或别的颜色、原件说明里也没说是普白时，"
                    f"程序在产品名称里每一片的「mm」后面写「{value}」（行业缺省，查缺补漏）。")
        return (f"产品名称没写胶片颜色，写「{value}」",
                f"胶片（PVB、SGP、EVA）原件和说明里都没写颜色时，程序在产品名称里那一层胶片后面写「({value})」。")
    name = str(p.get("name") or "").strip()
    words = "、".join(f"「{str(w).strip()}」" for w in p.get("detect") or [] if str(w).strip())
    value = str(p.get("value") or "").strip()
    mode = str(p.get("mode") or "")
    when = _when_zh(p)
    cond = "" if str(p.get("when") or "always") == "always" else f"（{when}时）"
    if mode == "fill":
        title = f"原件没写{name}，补「{value}」"
        did = f"程序在加工要求里补一行「{line_text(name, value, bool(p.get('bare')))}」"
    elif mode == "ask_prefilled":
        title = f"原件没写{name}，问一句（预填「{value}」）"
        did = f"程序在缺漏确认窗里问「{name}」，预填「{value}」，人改了照人填的"
    else:
        title = f"原件没写{name}，问一句"
        did = f"程序在缺漏确认窗里问「{name}」，空着让人填"
    # 2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——正文原先还带「（模型抄回来的与原文里都没有）」
    # 「并在提示条上点名是按本厂缺省填的」「这一条由程序执行，不发给 AI。」，删了；判法（两处都没写才算没写）一点没变。
    # 库里已经存着的老正文不迁移
    if p.get("even_if_present") is True and mode != "fill":
        # 原件写了也问（2026-10-19，`even_if_present`）：标题与正文都照实说，别让人以为它只在没写时才问
        title = title.replace("原件没写", "原件写没写", 1) + "，原件写了也问"
        body = f"{cond}不管原件的加工要求里有没有{words}这几个字，{did}。"
        return title, body
    body = f"{cond}原件的加工要求里没有{words}这几个字时，{did}。"
    return title, body


def summary(type_code: str, params: dict) -> str:
    """一条程序规则的参数写成一行（「AI 规矩」编辑区正文下面那一行，数据）：「工序 磨边｜认 磨｜补「精磨四边」｜总是」。"""
    p = params if isinstance(params, dict) else {}
    if type_code not in TYPES:
        return f"认不出这一种程序规则（{type_code}）"
    if type_code in _more.TYPES:
        return _more.summary(type_code, p)
    if type_code == "config_default":
        return f"产品名称 {str(p.get('part') or '').strip()}｜原件没写时写「{str(p.get('value') or '').strip()}」"
    if type_code == "field_default":
        zh = FIELD_DEFAULTS.get(str(p.get("field") or "").strip(), (str(p.get("field") or ""), ""))[0]
        return f"合同上的格子 {zh}｜原件没写时预填「{str(p.get('value') or '').strip()}」"
    if type_code == "file_name":
        return f"文件名 {str(p.get('pattern') or '').strip()}"
    words = "、".join(str(w).strip() for w in p.get("detect") or [] if str(w).strip())
    value = str(p.get("value") or "").strip()
    mode = str(p.get("mode") or "")
    did = {"fill": f"补「{value}」", "ask_prefilled": f"问，预填「{value}」", "ask_empty": "问，空着"}.get(mode, mode)
    bits = [f"工序 {str(p.get('name') or '').strip()}", f"认 {words}", did, _when_zh(p)]
    if p.get("bare") is True:
        bits.append("整行照写")
    if p.get("even_if_present") is True:
        bits.append("原件写了也问")
    return "｜".join(bits)


# ---------------------------------------------------------------- 执行

def config_defaults(rules) -> dict:
    """这一次挑上的「产品名称没写时」那几条 → `sheet_facts.canonical_config` 要的 {"temper", "film_color", "glass_color"}
    （没有就是空串）。参数不对的那一条不用（同 `apply` 的口径）。"""
    out = {"temper": "", "film_color": "", "glass_color": ""}
    for _ref, type_code, params in rules or []:
        if type_code != "config_default" or not isinstance(params, dict) or validate(type_code, params):
            continue
        out[_CONFIG_PART_KEYS[str(params["part"]).strip()]] = str(params["value"]).strip()
    # 「产品名称的本厂写法」那几条（2026-11-14，`program_more.config_words`）：没有就是空列表
    out["words"] = _more.config_words(rules)
    return out


def _configs(items) -> str:
    return " ".join(str(it.get("product_config") or "") for it in items or [] if isinstance(it, dict)).upper()


def _lowe_layers(item: dict) -> int:
    """一片配置里写了几层 Low-E（「Low-E」「LOWE」「镀膜」各算一次，同一处只算一次）。"""
    text = str(item.get("product_config") or "").upper().replace(" ", "")
    text = text.replace("LOW-E", "\x00").replace("LOWE", "\x00").replace("镀膜", "\x00")
    return text.count("\x00")


def _faces_agree(items) -> bool:
    """镀了膜的几种产品按产品名称算出来的膜面（`sheet_facts.lowe_face`）只有一种（或一种都算不出）。不止一种时「只有单层 / 多层
    Low-E」这两个条件不算成立：膜面的本厂缺省那一句（「在室外看第二面」）对其中一种是错的，不补（2026-12-08 批六；12-09 用户拍板
    从 `ai_form._build` 里单占的一步挪进这两个条件，膜面那两条程序规则 87 / 88 用的就是它们）。"""
    try:
        from bll.formats.sheet_facts import _COATING_TOKEN_RE, lowe_face  # noqa: PLC0415, PLC2701 - 同仓，判据只此一份
    except Exception:  # noqa: BLE001
        return True
    faces = {lowe_face(c) for c in (str(it.get("product_config") or "") for it in items or [] if isinstance(it, dict))
             if _COATING_TOKEN_RE.search(c)}
    faces.discard(None)
    return len(faces) <= 1


def condition_met(params: dict, items, *texts) -> bool:
    """条件成不成立（只看程序读得出的东西：玻璃配置、每片的宽高；`mentions` 看 `texts`——加工要求与原文）。"""
    when = str(params.get("when") or "always")
    if when == "always":
        return True
    if when == "mentions":
        words = [str(w).strip().upper() for w in params.get("about") or [] if str(w).strip()]
        joined = "\n".join(str(t or "") for t in texts).upper()
        return any(w in joined for w in words)
    configs = _configs(items)
    if when == "insulated":
        try:
            from bll.formats.ai_form import _is_insulated  # noqa: PLC0415 - 同「中空默认交期」一份判据

            return bool(_is_insulated(list(items or [])))
        except Exception:  # noqa: BLE001
            return False
    if when == "laminated":
        return any(k in configs for k in _LAMINATED)
    if when == "lowe":
        return any(k in configs.replace(" ", "") for k in _LOWE)
    if when in ("lowe_one", "lowe_many"):
        layers = [_lowe_layers(it) for it in items or [] if isinstance(it, dict)]
        many = any(n >= 2 for n in layers)
        hit = many if when == "lowe_many" else (not many and any(n == 1 for n in layers))
        return hit and _faces_agree(items)
    if when == "small_piece":
        n = int(params.get("n") or 0)
        for it in items or []:
            for key in ("width_mm", "height_mm"):
                try:
                    v = float(it.get(key))
                except (TypeError, ValueError, AttributeError):
                    continue
                if 0 < v < n:
                    return True
    return False


def _present(params: dict, *texts) -> bool:
    words = [str(w).strip() for w in params.get("detect") or [] if str(w).strip()]
    joined = "\n".join(str(t or "") for t in texts).upper()
    return any(w.upper() in joined for w in words)


#: 原件明说不做这一道工序（「不钢化」「不用结构胶」「无需磨边」）也算写了——程序不补、不问（2026-10-19 比对组组7：
#: 聊天记录写「精磨四边不钢化」，钢化标那条程序规则原先照问、试转里照预填成「打CCC标+代码」）
_NEG_PREFIX = r"(?:不|非|无需|无须|不用|不做|不要|不需要|不必|免)\s*"


def _negated(name: str, *texts) -> bool:
    name = str(name or "").strip()
    if not name:
        return False
    pat = re.compile(_NEG_PREFIX + re.escape(name))
    return any(pat.search(str(t or "")) for t in texts)


#: 写在加工要求开头、不编号的那几项（厂里单据上项目名称、膜系、膜面写在编号工艺前面）
HEAD_NAMES = ("项目名称", "膜系", "膜面")


def is_coating_line(line: str) -> bool:
    """加工要求里这一行是不是膜系（膜面）那一行。**判据只此一处**：补膜面、补开头几行、按工序排、几种玻璃各写各的都问它。
    「膜系…」「膜面…」开头的算；另外底单把镀膜片的牌子写在双银前面时那一行不写「膜系」二字（2026-12-09 用户确认规则 74 的那一版：
    「〈品牌〉双银〈数〉，膜面在室外看第四面；」）——开头那一截（第一个逗号、分号之前）写着镀膜种类、不是别的工序开头、不说原片的也算。"""
    s = _NUMBERED.sub("", str(line or "").strip())
    if s.startswith(("膜系", "膜面")):
        return True
    if _rank(s) is not None:
        return False                    # 「钢化：…Low-E…」「中空：…」这种是别的工序那一行
    first = re.split(r"[，,；;。]", s, maxsplit=1)[0]
    if len(first) > 30 or "原片" in first:
        return False
    # 镀膜种类照统一拆层器读（铁律 14 第 2 条：读产品名称只经 `glass_name`）
    from bll.quote_core.glass_name import read_pane

    return bool(read_pane(first).coat)


def merge_face(line: str, said: str) -> str:
    """「膜系…」那一行接上膜面那半句（`said` = 「膜面在室外看第二面」）：员工写「膜系安彩单银80，膜面在室外看第二面；」，
    这一行后面已经接着「；膜玻客户提供；」的，膜面插在膜系那半句后面（2026-10-13 ALA 员工合同
    「膜系QDE11-58(T)，膜面在室外看第四面；膜玻客户提供；」）。"""
    body = str(line or "").rstrip()
    cut = re.search(r"[；;]", body)
    if cut and body[cut.end():].strip():
        return body[:cut.start()].rstrip("，, ") + f"，{said}" + body[cut.start():]
    return body.rstrip(_ENDS) + f"，{said}；"


def face_line(requirements: str, value: str) -> str:
    """膜面的本厂缺省照员工的写法补（2026-12-08 规则 74 写死：程序规则「原件没写膜面」，值如「在室外看第二面」）：
    有「膜系…」那一行就接在它后面（`merge_face`），没有就另起一行「膜面在室外看第二面；」排在开头（项目名称后面）、不编号。
    原有的行一个字不动。"""
    said = str(value or "").strip().rstrip(_ENDS)
    said = said if said.startswith("膜面") else f"膜面{said}"
    lines = str(requirements or "").splitlines()
    for k, line in enumerate(lines):
        if is_coating_line(line) and not line.strip().startswith("膜面"):
            lines[k] = merge_face(line, said)
            return "\n".join(lines)
    head = 0
    while head < len(lines) and lines[head].strip().startswith("项目名称"):
        head += 1
    lines.insert(head, f"{said}；")
    return "\n".join(lines)


_ENDS = "。；;.，, "


def line_text(name: str, value: str, bare: bool = False) -> str:
    """补进加工要求的那一行长什么样：缺省「工序名：写法；」；参数 `bare`（整行照写）是 true 的照写法原样、句号收尾
    （2026-10-16 比对组：四份人工合同的磨边都写「精磨四边。」，程序补的却是「磨边：精磨四边；」）。
    `bare` 是**另加的参数**：1.0.0 及以前的程序不认它、照旧写「磨边：精磨四边；」——改写法本身（比如写成「精磨四边。」）
    会让老程序印出「磨边：精磨四边。；」，所以不拿写法的标点当开关。"""
    name, value = str(name or "").strip(), str(value or "").strip().rstrip(_ENDS)
    if bare:
        return f"{value}。"
    return f"{name}：{value}；"


def insert_line(requirements: str, name: str, value: str, *, bare: bool = False) -> str:
    """补一行：接在编号条目末尾、往下接着编号；原件没编号、或补的是开头那几项（项目名称 / 膜系 / 膜面）时
    接在开头那几行后面、不编号（2026-10-14：膜面原先会被补成编号工艺的最后一条）。**原有的行一个字不动。**
    那一行长什么样见 `line_text`。"""
    lines = str(requirements or "").splitlines()
    numbered = [(i, int(m.group(1))) for i, line in enumerate(lines) if (m := _NUMBERED.match(line))]
    if numbered and str(name).strip() not in HEAD_NAMES:
        last_i = numbered[-1][0]
        no = max(n for _i, n in numbered) + 1
        lines.insert(last_i + 1, f"{no}、{line_text(name, value, bare)}")
        return "\n".join(lines)
    head = 0
    while head < len(lines) and (lines[head].strip().startswith("项目名称") or is_coating_line(lines[head])):
        head += 1
    at = head
    rank = _rank(str(name).strip())
    if rank is not None and str(name).strip() not in HEAD_NAMES:
        # 不编号的加工要求按工序的先后找位置（2026-10-16 比对组：人工合同是 磨边 → 钢化 → 彩釉 → 均质 → 中空，
        # 原先程序补的 / 确认窗里答的一律插在项目名称后面，钢化排到了「精磨四边。」前头）：
        # 接在最后一行排在它前面（或同一道）的工序后面；一行都没有就照旧接在开头那几行后面
        for i, line in enumerate(lines):
            got = _line_rank(line)
            if got is not None and got <= rank:
                at = max(at, i + 1)
    lines.insert(at, line_text(name, value, bare))
    return "\n".join(lines)


#: 加工要求里各道工序的先后（厂里合同的排法，行业通用）。不在这里的行（成品质量、价格、包装）都排在它们后面
_ORDER = ("项目名称", "膜系", "膜面", "原片", "磨边", "钢化", "彩釉", "均质", "夹层", "中空", "铝条", "结构胶", "充气")


def _rank(name: str) -> int | None:
    for i, word in enumerate(_ORDER):
        if name.startswith(word):
            return i
    return None


def _line_rank(line: str) -> int | None:
    """加工要求里已有的一行是哪一道工序：看行首的「工序名：」；不带名字的「精磨四边。」「某某原片；精磨四边。」按字认。"""
    s = _NUMBERED.sub("", str(line or "").strip())
    got = _rank(s)
    if got is not None:
        return got
    if is_coating_line(s):
        return _ORDER.index("膜系")      # 不带「膜系」二字的膜系行（`is_coating_line`）
    if "磨" in s and len(s) <= 20:
        return _ORDER.index("磨边")
    if "原片" in s and len(s) <= 20:
        return _ORDER.index("原片")
    if _FILM_LINE_RE.search(s) and not s.startswith(("膜", "镀")) and len(s) <= 60:
        return _ORDER.index("夹层")      # 「PVB瓷白胶片，PVB透明胶片，胶片厚度无要求」（订单上的胶片行，2026-10-19 组7）
    return None


#: 胶片那一行长什么样（夹层那一道工序）
_FILM_LINE_RE = re.compile(r"PVB|SGP|EVA|胶片", re.I)


def sort_by_process(lines: list[str]) -> list[str]:
    """把加工要求的几行按工序先后排（`_ORDER`）：认得出工序的行按它排、同一道工序的先后不变；认不出的行
    （成品质量、价格、包装与提货这类）照原来的先后接在后面。2026-10-19 比对组组7：模型两遍都把胶片那一行摆在
    磨边前面，员工的订单是磨边 → 胶片；排法是程序的事，不靠模型记得规则里那半句。"""
    ranked = [(r if (r := _line_rank(ln)) is not None else len(_ORDER), i, ln) for i, ln in enumerate(lines)]
    return [ln for _r, _i, ln in sorted(ranked, key=lambda x: (x[0], x[1]))]


#: 中空那一行里各样的先后（规则「加工要求规则按此顺序」：〈铝条〉，〈结构胶〉，〈胶深〉，〈充氩气〉，〈粘附框〉，〈U槽〉），
#: 程序往这一行里补东西时照它排；认不出的照原来的先后接在后面
_INSULATING_ORDER = (r"铝条|暖边|间隔条|铝框|黑铝", r"结构胶|硅酮|密封胶", r"胶深", r"氩|充气|Ar", r"粘附框|附框", r"U槽|U型槽")
_INSULATING_LINE = re.compile(r"^(\s*(?:\d+\s*[、.．]\s*)?中空\s*[：:])(.*)$")


def _insulating_at(lines: list[str]) -> int:
    for i, line in enumerate(lines):
        if _INSULATING_LINE.match(line):
            return i
    return -1


def _split_insulating(line: str) -> tuple[str, list[str], str]:
    """「中空：甲，乙，丙；飞边见图纸，飞边涂黑；」→ (「中空：」, [甲, 乙, 丙], 「飞边见图纸，飞边涂黑；」)。"""
    m = _INSULATING_LINE.match(line)
    head, body = m.group(1), m.group(2).strip()
    cut = re.search(r"[；;]", body)
    first, rest = (body[:cut.start()], body[cut.end():]) if cut else (body, "")
    items = [x.strip() for x in re.split(r"[，,、]", first.rstrip("。. ")) if x.strip()]
    return head, items, rest.strip()


def _join_insulating(head: str, items: list[str], rest: str) -> str:
    def key(item: str) -> int:
        for i, pat in enumerate(_INSULATING_ORDER):
            if re.search(pat, item):
                return i
        return len(_INSULATING_ORDER)

    ordered = [x for _k, _i, x in sorted((key(x), i, x) for i, x in enumerate(items))]
    return f"{head}{'，'.join(ordered)}；{rest}"


def _merge_insulating(requirements: str, name: str, value: str) -> str | None:
    """中空玻璃的缺省（铝条、结构胶）补进已有的「中空：」那一行，不另起一行（2026-10-23 比对组组7：员工写
    「中空：折弯铝条，黑色结构胶，充氩气；」，程序原先另补一行「铝条：折弯铝条；」）。没有「中空：」那一行回 None
    （照旧另起一行）。那一行里只写了名字本身的一格（「中空：铝条，…」——规则里〈铝条〉那个空没换成字）换成本厂的写法。"""
    lines = str(requirements or "").splitlines()
    at = _insulating_at(lines)
    if at < 0:
        return None
    head, items, rest = _split_insulating(lines[at])
    value = str(value or "").strip().rstrip("。；;，, ")
    if not value:
        return None
    items = [x for x in items if x != name] + [value]
    lines[at] = _join_insulating(head, items, rest)
    return "\n".join(lines)


#: 中空那一行的缺省里，原件「提到了却没说写法」也照没写补的那几样：名字 → 原件说了写法的样子（2026-10-27 比对组组8）。
#: 结构胶：图纸技术要求「附框与玻璃间…外侧注双组分硅酮结构胶」是粘附框用的、没说颜色，中空那一行模型没写；程序原先看见
#: 原件里有「结构胶」三个字就当写了、不补，员工写的是「黑色结构胶」——规则 38 本来就说「结构胶只写了牌号、没写颜色的写
#: 「黑色结构胶」」。原件写了颜色的（「灰色结构胶」）照旧算写了、不补（模型漏抄了也不拿本厂缺省顶上）。
#: 铝条不在这里：原件提到的「暖边」本身就是写法
_SAID_HOW = {"结构胶": re.compile(r"(?:(?:黑|灰|白|银灰)色|透明)[^，,。；;\n]{0,6}?(?:结构胶|硅酮|密封胶)"
                                 r"|(?:结构胶|硅酮|密封胶)[^，,。；;\n]{0,3}?(?:(?:黑|灰|白)色|透明)")}


_LABELED_LINE_RE = re.compile(r"\s*([^：:，,。；;\n]{1,12})[：:](.*)")


def _insulating_written(params: dict, requirements: str) -> bool:
    """中空那几样（铝条、结构胶）加工要求里写没写，只认写在该写的地方：「中空：」那一行里的一格、开头名字就是它的一行
    （「结构胶：灰色结构胶；」「结构胶灰色」），或者一行里说了这一样是哪一种（`_SAID_HOW`：「用灰色结构胶」）。
    写在别的行的整句里不算——那多半是图纸技术要求原样抄进来的（「硅酮耐候密封胶涂黑，余同」说的是外面打的耐候胶，
    「外侧注双组分硅酮结构胶」说的是粘附框用的胶）。2026-12-09 武清加工图一遍：模型把前一句抄进了加工要求，程序规则当成写了
    结构胶、没补「黑色结构胶」，中空层少了「(结)」，员工那份写着；另一遍没抄那一句就补上了（同一份原件两遍两个样）。
    判「写没写」只在这一处，不在下游再补一道。"""
    words = [str(w).strip().upper() for w in params.get("detect") or [] if str(w).strip()]
    name = str(params.get("name") or "").strip()
    how = _SAID_HOW.get(name)
    for line in str(requirements or "").splitlines():
        text = line.strip().upper()
        if (name and text.startswith(name.upper())) or (how is not None and how.search(line)):
            return True
        m = _LABELED_LINE_RE.match(text)
        if not m:
            continue
        head, rest = m.group(1).strip(), m.group(2)
        if head == "中空":
            if any(w in rest for w in words):
                return True
        elif any(w in head for w in words):
            return True
    return False


def _bare_in_source(name: str, params: dict, requirements: str, source_text: str) -> bool:
    """这一样加工要求里没写、原件提到了却没说写法（`_SAID_HOW`）：照没写处理、按本厂写法补。"""
    how = _SAID_HOW.get(str(name or "").strip())
    if how is None or _insulating_written(params, requirements):
        return False
    return not how.search(str(source_text or ""))


def _slot_written(requirements: str, name: str) -> bool:
    """「中空：」那一行里同一样（`_INSULATING_ORDER` 的同一格：铝条那一格认「铝条 / 暖边 / 间隔条 / 铝框 / 黑铝」）已经写着
    带说法的一格（不是只写了名字本身）：等于写了，本厂缺省不再补（2026-12-03 比对组组12：原件抬头「结构胶，银铝条」，
    那一行写着「银铝条」，程序规则的认法里没有「银」字，又补了一格「折弯铝条」，印成「中空：银铝条，折弯铝条」）。
    同一样不写两遍是程序的事（同 2026-11-05 `req_assemble.merge_lines`），所以判在这里、不靠各厂规则里的认法词。"""
    slot = next((pat for pat in _INSULATING_ORDER if re.search(pat, str(name or ""))), None)
    if slot is None:
        return False
    lines = str(requirements or "").splitlines()
    at = _insulating_at(lines)
    if at < 0:
        return False
    return any(item != name and re.search(slot, item) for item in _split_insulating(lines[at])[1])


def _bare_placeholder(requirements: str, name: str) -> bool:
    """「中空：」那一行里有一格只写了工序名本身（「铝条」「结构胶」）：规则里那个空没换成字，等于没写写法。"""
    lines = str(requirements or "").splitlines()
    at = _insulating_at(lines)
    return at >= 0 and name in _split_insulating(lines[at])[1]


def apply(rules, requirements: str, source_text: str, items, layout_key: str) -> Applied:
    """把程序执行的规则用到这一份单据上。`rules`：[(规则编号, type_code, params)]。
    不是有加工要求那一栏的版式、条件不成立、原件写了的，都不动。永不抛（参数坏了的那一条跳过并说一句）。"""
    out = Applied(requirements=str(requirements or ""))
    if not has_requirements(layout_key):
        return out
    # **同一道工序先问后补**（2026-10-14）：「有小于 300 毫米的就问磨边、别的补精磨四边」是两条——一条问、一条补。
    # 照规则的先后跑，补的那一条先跑就补上了一行、问的那一条再看「原件写了」就不问；问的先跑、补的照样补，
    # 人在确认窗里答了又补一行，就成两行磨边。所以问的那几条先跑，问过的工序不再补
    ordered = sorted(rules or [], key=lambda r: str((r[2] or {}).get("mode") or "") == "fill")
    asked: set[str] = set()
    for ref, type_code, params in ordered:
        if type_code != "when_missing":
            continue
        if validate(type_code, params):
            out.flags.append(f"程序规则「{(params or {}).get('name') or ref}」参数不对，这一次没用上。")
            continue
        if not condition_met(params, items, out.requirements, source_text):
            continue
        name = str(params["name"]).strip()
        insulating = (params.get("mode") == "fill" and str(params.get("when") or "") == "insulated"
                      and name != "中空" and name not in asked)
        if insulating and _slot_written(out.requirements, name):
            continue                    # 中空那一行这一样已经写着带说法的一格（「银铝条」「暖边条」）
        if insulating and _bare_placeholder(out.requirements, name):
            # 「中空：铝条，…」「中空：…，结构胶」：只写了名字、没写是哪一种——照本厂的写法换上（同原件没写时补的那一句）
            merged = _merge_insulating(out.requirements, name, str(params.get("value") or ""))
            if merged is not None:
                out.requirements = merged
                out.added.append(f"{name}（{str(params.get('value') or '').strip()}）")
                continue
        # `even_if_present`（2026-10-19 比对组组5，用户拍板「出现异形才提示」）：问人的那一种原件写了磨边也照问——
        # 条件（提到「异形」）成立时这一道工序的写法要人定，原件那一句只当预填的参考。1.0.0 不认这个参数，照旧只在没写时问
        written = (_insulating_written(params, out.requirements) or _present(params, source_text)) if insulating \
            else _present(params, out.requirements, source_text)
        if (written and params.get("even_if_present") is not True
                and not (insulating and _bare_in_source(name, params, out.requirements, source_text))):
            continue
        if _negated(params.get("name"), out.requirements, source_text):
            continue                    # 原件明说不做这一道，等于写了
        name, value, mode = str(params["name"]).strip(), str(params.get("value") or "").strip(), params["mode"]
        if name in asked:
            continue                    # 这一道工序已经在确认窗里问了
        bare = params.get("bare") is True
        if mode == "fill":
            merged = _merge_insulating(out.requirements, name, value) if insulating else None
            if merged is None and insulating:
                # 还没有「中空：」那一行：起一行「中空：折弯铝条；」，下一条（结构胶）接着补进这一行
                merged = insert_line(out.requirements, "中空", value)
            if merged is None and name == "膜面":
                merged = face_line(out.requirements, value)
            out.requirements = merged if merged is not None else insert_line(out.requirements, name, value, bare=bare)
            out.added.append(f"{name}（{value}）")
        else:
            asked.add(name)
            out.asks.append(Ask(name=name, prefill=value if mode == "ask_prefilled" else "", rule_ref=str(ref),
                                bare=bare))
    if out.added:
        out.flags.append("这几项按本厂缺省补的：" + "、".join(out.added) + "。")
        # 原先原文是空的（整份交给模型读）时另接一句「原件是整份交给模型读的……只按模型抄回来的判断」——讲 AI 怎么
        # 干的活，2026-10-15 删了
    return out
