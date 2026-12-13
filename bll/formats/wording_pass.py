"""写法整理：填表之后单拎一步，只拿「怎么写」那几条规则改玻璃配置与加工要求（2026-10-19，用户拍板 14A）。

由来：2026-10-19 拿组 5 加三份有真值的单据量过——「填什么」的规则（需方、项目名称、日期、合同号、提货方式、钱、
逐片）27 次没错一次；「怎么写」的规则（玻璃配置写全称、加工要求规则按此顺序）在同一份一万字的提示词里每次都只守一半，
三遍结果一字不差：模型取了模板的结构，却在原件自己有写法的地方照抄原件（膜系那一行抄原句、均质行只写「均质处理」、
中空行连着「粘附框」、膜系号没进括号）。复查看得出来，改法却一律被程序拒收——写法改写出来的字天然不在原件里。
照 10-17 记号重分组那一步的做法：**填表那一次只带「填什么」的规则、逐字照抄**；这一步只给配置原文加规则 8、
加工要求原句加规则 9，让模型改写；程序逐句核，核不过的那一截拿掉（不是整份作废）。

分工（铁律 1）：
- **模型**只做两件改写：几种玻璃配置各写成本厂全称（`configs`）、加工要求按本厂的顺序与句式整理成一行一样（`requirements`）；
- **程序**定哪些规则归这一步（`split_rules`：标题带「配置」的归配置，带「加工要求」的归加工要求，别的留给填表）、
  摘原件里相关的几行给它看（`_excerpt`，按关键词挑、不整份发）、逐句核：
  · 配置改写过 `sheet_facts.apply_config_names` 那道闸（数字、层数、每片是哪种玻璃不许变；半径列有数的许写「弯」）；
  · 加工要求每一行：数字要在原文里、膜面「第几面」要是原文写过的面、膜系号要在原文里、「胶深 N」要原文写了、
    钢化行的「正弯 / 反弯」「打客户自带标」「CCC」要原文有依据，没依据的那一截拿掉（拿掉之后程序规则照旧问人）；
  · 固定话术、项目名称那几行不收（程序自己贴）；
  · 磨边：原件没提异形的，按本厂补磨边的那条程序规则写（用户拍板 10：矩形默认精磨四边）；提到异形的，
    磨边那一行交给缺漏确认窗问人、预填模型整理的那一句（「如出现异形才提示」）。
- 跑在落地前逐格核对之前：改过的配置照样过 `apply_config_names`，加工要求那一栏落地前核对本来不查数。

代价：每份多一到两次模型调用（配置、加工要求各一次；没有配置或没有加工要求的那一次不调）。
这一步跑成了就不再跑复查改错那一轮（`replace_review`，缺省开）——复查 18 次只收下过 1 处改动，
那一轮的钱换到这里。`review` 段关着时本来就不复查。

参数在 `config/formats.yaml` 的 `wording` 段，代码层 `DEFAULTS` 同值（升级机器读不到新增段那个坑）。
纯 bll、零 Qt、不落库。
"""

from __future__ import annotations

import re
import sys
import time
from dataclasses import dataclass, field

DEFAULTS = {
    "enabled": True,
    #: 哪几种版式走这一步（有加工要求那一栏的那几种；对账单没有那一栏，订货明细走 `ai_convert.to_table`）
    "layouts": ["contract", "contract_flat", "order", "big_contract"],
    #: 跑成了就不再跑复查改错那一轮
    "replace_review": True,
    #: 摘给模型看的原件行数、字数上限
    "source_lines": 60,
    "source_chars": 4000,
    #: 送货地点里出现这几个词就不是地点（2026-10-23 比对组组2 派雅：委外单写「交货地点 够一车送货」，第一遍把「够一车送货」
    #: 当成送货地点，合同上印成「送至够一车送货」；员工写的是「送至佛山市」，地点是员工自己知道的）。只拿来认「不是地点」，
    #: 认中了这一行写「送货」（原件说了送货时），不编一个地点
    "not_place_words": ["够一车", "一车", "整车", "凑车", "拼车", "待定", "另行通知", "另通知", "电话", "联系",
                        "送货", "发货", "到货"],
    #: 用箱子包的那几种（2026-10-26 用户：「如果提到了用箱体包装，要在加工要求里面写到，如是木箱，就是“木箱包装”」）：
    #: 键是写进包装那一行的叫法（后面接「包装」），值是原件里认它的几种写法。「珍珠棉全密封箱」员工写的是木箱（规则 38），
    #: 所以「密封箱」算木箱。「装箱」「箱卡」「分几箱」不是说用什么包，不认
    "box_words": {"木箱": ["木箱", "密封箱"], "纸箱": ["纸箱"], "铁箱": ["铁箱"]},
    #: 只说了用箱子（「箱子」「装箱」「箱卡」「分 3 箱」）、没说什么材质的按这一种写（2026-10-27 用户：「箱子默认木箱，除非另说材质」）。
    #: 「箱」字出现在下面这几个词里不算说了箱子：邮箱、集装箱（装柜）、装箱单（单据）这类
    "box_default": "木箱",
    "not_box_words": ["邮箱", "信箱", "集装箱", "装箱单", "冰箱", "水箱", "电箱", "配电箱", "试验箱", "烘箱", "恒温箱"],
}

#: 配置、加工要求两步各挑原件里哪些行（按关键词，确定性）
_CONFIG_WORDS = ("膜", "LOW-E", "LOWE", "Low-E", "low-e", "节能", "镀", "铝条", "暖边", "间隔条", "胶片", "PVB", "SGP",
                 "配置", "规格", "透明", "颜色", "弯", "半径", "超白", "白玻", "钢化", "中空", "夹胶", "夹层")
_REQ_WORDS = ("磨", "钢化", "均质", "中空", "夹胶", "夹层", "胶", "铝", "膜", "釉", "烤", "包装", "木箱", "铁架", "裸片",
              "珍珠棉", "箱", "自提", "送", "运", "标", "质量", "含税", "定金", "余款", "工期", "交期", "附框", "U槽", "切割",
              "原片", "打孔", "验货", "试验", "要求", "注",
              # 「白色的3C加代码就行」这种钢化标的说法（2026-10-21 比对组订单组1：没摘进去，钢化那一行只写成「打CCC标」）
              "3C", "3c", "CCC", "代码",
              # 飞边、涂黑（2026-10-23 比对组组7：下料单备注「右侧竖向单边飞 / 边加涂黑（精磨 / 边）」抄出来折成三行，
              # 「单边飞」那一行原先一个关键词都没有、没摘进去）
              "飞", "涂黑",
              # 膜系与副框（2026-10-27 比对组组8：料单表尾「双层超白LOWE，用南玻SUOWE-1,高透80」、聊天里「这副框到时候
              # 我给你快递过去」「超白片是室内片」一个关键词都没有，膜系那一行写成光秃秃的号、粘附框由客户提供那半句没写）
              "LOWE", "LOW-E", "Low-E", "low-e", "LowE", "L0W", "单银", "双银", "副框", "室内", "室外")

#: 原件提到异形的说法（用户拍板 10：出现异形才提示磨边）
#: 「三角」不单独算——组4 聊天里「画三角的是 15 厘」说的是手写记号，不是三角形玻璃
ODD_SHAPE_RE = re.compile(r"异形|异型|缺口|弧形|圆弧|三角形|梯形|斜边|切角|非矩形")
_CN_NUM = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}
_FACE_RE = re.compile(r"第\s*([一二三四五六七八九十\d]+)\s*面")
_FILM_CODE_RE = re.compile(r"[A-Z]{2,}\d{2,}(?:-\d+)?")
_DEPTH_RE = re.compile(r"胶深\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:mm|MM|毫米)?")
_BEND_WORDS = ("正弯", "反弯")
_OWN_MARK_RE = re.compile(r"自带标|客户标|商标|LOGO|logo|Logo|印.{0,4}标|油印|正标|反标|标的样子|EN\s*标|客户的标")
_CCC_RE = re.compile(r"CCC|3C|3c|ccc")
#: 没说打谁的标、就是打本厂的 CCC 标（2026-10-25 用户：「正常打标就是钢化打CCC标+代码」）：「正常打标」「打标」「打钢化标」
#: 「钢化标」「钢标」。原件说的是客户的标（`_OWN_SPAN_RE`）、或带否定词（「不打标」「不打任何钢化标」）的不算；「打标签」「3C 标识」不是打标
_PLAIN_MARK_RE = re.compile(r"(?:正常)?打(?:钢化)?标(?!签|识)|钢化标|钢标")
#: 模型照抄进钢化那一行的「正常打标」「打钢化标」（只认带「打」的写法；光一个「钢化标」可能是「不打任何钢化标」「钢化标见图纸」的一截）
_PLAIN_MARK_WRITTEN_RE = re.compile(r"(?:正常)?打(?:钢化)?标(?!签|识)")
_NEG_MARK_RE = re.compile(r"(?:不|非|无需|无须|不用|不做|不要|不需要|不必|免)\s*打?[^，,。；;\n]{0,6}?标(?!签|识)")
_OWN_SPAN_RE = re.compile(r"客户[^，,。；;\n]{0,4}标|自带标|(?:蒙砂)?(?:油)?印[^，,。；;\n]{0,4}标|商标|正标|反标|LOGO|logo|Logo")
CCC_MARK = "打CCC标+代码"
#: 光秃秃的「打CCC标」（后面没接「+代码」）
_BARE_CCC_RE = re.compile(r"打\s*(?:CCC|3C|ccc|3c)\s*标(?!\s*\+?\s*代码)")


def plain_mark_said(source: str) -> bool:
    """原件只说了「打标」（正常打标、打钢化标、钢化标）、没说打谁的标：按本厂的 CCC 标写「打CCC标+代码」。
    带否定词的（「不打任何钢化标」）、说的是客户的标的（「印客户商标」「打客户自带标」）不算。"""
    src = _NEG_MARK_RE.sub("", str(source or ""))
    src = _OWN_SPAN_RE.sub("", src)
    return bool(_PLAIN_MARK_RE.search(src))
#: 行里的数按**整个数**认（「1.52PVB」里的 52 不是一个数、「XDTN0080」里的 0080 是一截字母后面的号），一位数不查（第几面另有判据）
_NUM_FULL_RE = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])")
#: 包装 / 提货那一行里要有原件撑着的几个说法（2026-10-19 组5 真跑：底单写「含运费到货价格」，模型写成「裸片，自提。」）
_PICKUP_SELF_RE = re.compile(r"自提|出厂价|自行提货|客户提货|自己来拉|来厂提")
#: 中空那一行里照抄的中空层（「16Ar」「12A」）：Ar 写「充氩气」，A（空气）不写
_SPACER_AR_RE = re.compile(r"(?<=[：:，,、])\s*\d+(?:\.\d+)?\s*(?:Ar|AR|ar)(?:\s*[(（]结[)）])?(?=\s*(?:[，,、；;。]|$))")
_SPACER_AIR_RE = re.compile(r"(?<=[：:，,、])\s*\d+(?:\.\d+)?\s*A(?:\s*[(（]结[)）])?\s*(?:[，,、]|(?=[；;。]|$))")
#: 中空那一行里写着暖边的那一项（「暖边条」「黑色暖边条」「暖边铝条」，连同后面的逗号）
_WARM_ITEM_RE = re.compile(r"(?<=[：:，,、])\s*[^，,、；;：:]*暖边[^，,、；;]*\s*[，,、]?")
#: 原件说了彩釉没有（规则 38：彩釉、烤漆、烤黑油都写成「彩釉：」那一行）
_GLAZE_SAID_RE = re.compile(r"釉|烤漆|烤黑|丝印|丝网")


def _self_pickup_in(src: str) -> bool:
    """原件说了自提没有：自提那几个词，或出厂价——含「350元一平方出厂」这种跟在价钱后面的「出厂」
    （`form_check.says_exworks`，与落地前核对那道闸同一份判据；2026-10-19 比对组组7）。"""
    from bll.formats.form_check import says_exworks

    return bool(_PICKUP_SELF_RE.search(str(src or ""))) or says_exworks(src)
_SHIP_TO_RE = re.compile(r"送至([^，,。；;]+)")
#: 原件说这一单和之前下的订单一起送（「与已下单 2 套玻璃一起送货某某工厂」「跟上次的订单一起发」），认的是去掉空白之后的原件
_TOGETHER_RE = re.compile(r"(?:与|和|跟|同)[^，,。；;]{0,12}?(?:订单|下单|单子|玻璃)[^，,。；;]{0,6}?一起(?:送|发|运|配送)")


def _together_to(src: str, spot: str) -> bool:
    """原件说「和之前的订单一起送到〈spot〉」：「一起送」那半句（到下一个标点为止）里正好写着这个送货地点。
    原件另一句写的交货地点不算（2026-10-19 比对组组6：「交货地点 送三水」「与已下单2套玻璃一起送货新华强工厂」，
    送三水的那一份不是和前面的单一起送）。"""
    for m in _TOGETHER_RE.finditer(str(src or "")):
        clause = re.split(r"[，,。；;]", src[m.start():], maxsplit=1)[0]
        if spot and spot in clause:
            return True
    return False
#: 包装与提货那一行（2026-10-19 比对组组6：模型三遍写了三个样——「木箱，直发。」「珍珠棉+木箱，送货。」
#: 「珍珠棉全密封箱，我司验货合格后装箱。」，规则 38 写得清清楚楚却守不住）：**由程序定型**——
#: 包装只认原件里提到的那几样（规则 38：贴膜、珍珠棉、铁架、裸片、箱子，几样用「+」连，都没提写「裸片」），
#: 提货只认核得上的几种说法（送至〈地点〉要地点在原件里、自提要原件写了自提或出厂价、工厂装柜要原件写了装柜）。
#: 箱子另认（`box_kinds_of`，写成「木箱包装」），不在这一组里
_PACK_WORDS = ("珍珠棉", "铁架", "裸片")
_PACK_LINE_RE = re.compile(r"珍珠棉|木箱|纸箱|铁箱|密封箱|铁架|裸片|包装|装柜|自提|送至|送货"
                           r"|^(?:双面|单面|室内面|室外面)?(?:整版)?(?:贴|覆)?(?:贴膜|保护膜)")
_NOT_PACK_PREFIXES = ("膜", "镀", "钢化", "中空", "均质", "彩釉", "夹层", "夹胶", "原片", "项目名称", "彩")
_NEGATE_BEFORE = "不无免非没"
#: 原件里像地址、像送货说法的行也要摘给模型（2026-10-19 组5：聊天里那一行「山东省烟台市某区某某路8号」
#: 一个关键词都没有，没摘进去，送货地点就没写）
_ADDRESS_RE = re.compile(r"[省市区县镇乡].{0,14}(?:路|街|道|巷|号|园|开发区|工厂|厂)|送(?:货|到|至)|运(?:至|到|送)|交货地点|收货")
#: 加工要求那一步摘句时先收的几种行（`_excerpt` 的 `extra_re`）：地址与送货说法、膜面在第几面、副框 / 附框、哪一片在室内。
#: 它们常在原文末尾（聊天截图抄出来的字接在图纸几百行文字后面），按关键词挑的行一多就在封顶之前被挤掉；
#: 聊天里一句话还常被折成两行（「肯定是第2面 / 和第4面从外边查」），后一行只有面号——2026-10-27 比对组组8
_REQ_EXTRA_RE = re.compile(rf"(?:{_ADDRESS_RE.pattern})|第\s*[一二三四五六七八九十\d]+\s*面|副框|附框|室内片|室外片")


def _delivery_checks():
    """提货那半句认得的几种说法：(正则, 怎么核)。按先后找，第一种核得上的算数。
    送至的地点要在原件里、而且不是本厂自己的地址（2026-10-19 组6：模型写了「送至河北省沧州市青县开发区」，那是委外单抬头
    「委外单位：本厂」下面本厂的地址）。"""
    from bll.formats.form_check import own_address, same_place

    own = own_address()

    def place_ok(m, src, raw=None):
        place = m.group(1).strip()
        return bool(place) and place in src and not same_place(place, own) and not not_a_place(place)

    # 每一条收 (匹配, 去掉空白的原件, 原样的原件)；送货那一条按原样的原件认（「送货地址：」空着没有要看换行）
    return (
        (re.compile(r"与前面订单一起送至([^，,。；;]+)"), lambda m, src, raw=None: place_ok(m, src) and "一起" in src),
        (re.compile(r"送至客户工厂"), lambda m, src, raw=None: "回厂" in src or "客户工厂" in src),
        (re.compile(r"送至([^，,。；;]+)"), place_ok),
        (re.compile(r"工厂装柜"), lambda m, src, raw=None: "装柜" in src),
        (re.compile(r"自提"), lambda m, src, raw=None: _self_pickup_in(src)),
        (re.compile(r"送货"), lambda m, src, raw=None: _ships_in(src if raw is None else raw)),
    )


def not_a_place(text: str) -> bool:
    """送货地点里带着 `not_place_words` 那几个词（「够一车送货」「待定」）就不是地点。"""
    words = [str(w) for w in (settings().get("not_place_words") or []) if str(w).strip()]
    return any(w in str(text or "") for w in words)


def _ships_in(src: str) -> bool:
    """原件说了送货没有：去掉空标签「送货地址：」与「不含运费」之后，还有「送」或「运」才算。
    原先只要原件里哪儿有「送」「运」就放行——单子上印着一格空的「送货地址：」、报价写「不含运费」，模型写的「送货」都被收下了，
    而员工那份写的是「自提」（2026-10-21 比对组订单组1，7 遍里 7 遍）。
    **要交原样的原件**（2026-10-23 查实：`pack_line` 原先先去掉空白再交过来，「送货地址：」接上了下一行的字、认不出空着，
    订单组1 真跑两遍照旧写「送货」——那次修补从没生效过）。认法与落地前核对那道闸同一份 `form_check.NOT_SHIPPING_RE`。"""
    from bll.formats.form_check import NOT_SHIPPING_RE

    text = NOT_SHIPPING_RE.sub("", str(src or ""))
    return "送" in text or "运" in text


#: 贴膜（2026-10-23 比对组组7：手写「双面贴膜 结构胶」，员工合同写「双面贴膜，送至…」，用户：「包装方式双面贴膜」）。
#: **2026-10-26 用户：「所有贴膜的信息归到包装的加工要求」**——原先只在别的包装一样都没提时才写（比对组组2 委外单
#: 「珍珠棉全密封箱」「双面整版贴客供保护膜」，员工写「珍珠棉+标准木箱」、贴膜没写），从此跟木箱这些一起写、排在最前，
#: 别的行（中空、钢化、膜系…）里的贴膜拿掉（`_FILM_SPAN_RE`）。「保护膜面」「保护膜层」说的是护着镀膜那一面，不是贴膜
_FILM_SIDES = r"双面|单面|室内面|室外面"
_FILM_WORD = r"(?:贴膜|保护膜(?![面层]))"
_FILM_WRAP_RE = re.compile(rf"({_FILM_SIDES})?[^，,。；;\n]{{0,6}}?{_FILM_WORD}")
_FILM_WRAP_SIDE_RE = re.compile(rf"({_FILM_SIDES})[^，,。；;\n]{{0,6}}?{_FILM_WORD}")
_FILM_WRAP_NEG_RE = re.compile(r"(?:不|免|无需|不用|不要|不需要)\s*(?:贴|覆)(?:保护)?膜")
#: 一行里说贴膜的那一截（拿掉用）：「双面整版贴客供保护膜」「室外面贴保护膜」「双面贴膜」
_FILM_SPAN_RE = re.compile(rf"(?:{_FILM_SIDES})?(?:整版)?(?:贴|覆)?(?:客供|客户提供的?)?{_FILM_WORD}[，,、]?")


def film_wrap_of(source: str) -> str:
    """原件里说的贴膜（「双面贴膜」「单面贴膜」「室内面贴膜」「贴膜」）；没提、或说了不贴的回空串。"""
    src = re.sub(r"\s+", "", str(source or ""))
    if _FILM_WRAP_NEG_RE.search(src):
        return ""
    side = _FILM_WRAP_SIDE_RE.search(src)       # 先认写了哪一面的（只认后一个，「含运费双面贴膜」会从「含」配起）
    if side:
        return f"{side.group(1)}贴膜"
    return "贴膜" if _FILM_WRAP_RE.search(src) else ""


def box_words(cfg: dict | None = None) -> dict[str, list[str]]:
    """`wording.box_words`：{写进包装那一行的叫法: [原件里认它的几种写法]}；配坏了的那一项不用。"""
    got = settings(cfg).get("box_words")
    out: dict[str, list[str]] = {}
    if isinstance(got, dict):
        for kind, words in got.items():
            kind = str(kind or "").strip()
            said = [str(w).strip() for w in (words if isinstance(words, list) else [words]) if str(w or "").strip()]
            if kind and said:
                out[kind] = said
    return out


def _mentioned(src: str, word: str) -> bool:
    """去掉空白的原件里提到了 `word`、而且至少有一处前面不带否定（「不用木箱」「免木箱」不算）。"""
    return any(not set(src[max(0, m.start() - 2):m.start()]) & set(_NEGATE_BEFORE)
               for m in re.finditer(re.escape(word), src))


_NEGATE_STOP = "，,。；;、+：:（）()"


def _negated_near(src: str, start: int) -> bool:
    """`start` 前面三个字以内（不跨标点）带否定：「不用木箱」「不装箱」「免箱子」。"""
    before = src[max(0, start - 3):start]
    for stop in _NEGATE_STOP:
        before = before.rsplit(stop, 1)[-1]
    return bool(set(before) & set(_NEGATE_BEFORE))


def box_kinds_of(source: str) -> list[str]:
    """原件里说了用哪几种箱子包（按 `box_words` 的先后）。一种材质都没说、只说了用箱子的（「箱子」「装箱」「箱卡」），
    按 `box_default`（缺省木箱，2026-10-27 用户：「箱子默认木箱，除非另说材质」）；箱子也没提回空。"""
    src = re.sub(r"\s+", "", str(source or ""))
    found = [kind for kind, words in box_words().items() if any(_mentioned(src, w) for w in words)]
    if found:
        return found
    conf = settings()
    default = str(conf.get("box_default") or "").strip()
    if not default:
        return []
    skip = [str(w) for w in (conf.get("not_box_words") or []) if str(w).strip()]
    for m in re.finditer("箱", src):
        i = m.start()
        if any(src.find(w, max(0, i - len(w) + 1), i + len(w)) != -1 for w in skip):
            continue
        if not _negated_near(src, i):
            return [default]
    return []


def decided_packaging(source: str) -> str:
    """原文里「审单详情里人定的」那一段定了包装（2026-12-12 复核，`handoff.parse_decided`）：照定下的那一个写，写法同
    `packaging_of`（「标准木箱」写「木箱包装」、「双面贴膜+标准木箱」写「双面贴膜+木箱包装」）；「特殊包装：…」写人写的那一句；
    认不出包装字样的选项（「斜架」「垫瓦楞纸」）照原样写。文件里别的包装说法一个都不算。没定回空串。"""
    from bll.inbox.handoff import DECIDED_HEAD, parse_decided

    hit = parse_decided(source).get("packaging") if DECIDED_HEAD in str(source or "") else None
    if hit is None:
        return ""
    value = " ".join(str(hit.value or "").split())
    _head, sep, detail = value.partition("：")
    if sep and detail.strip():
        return detail.strip()
    got = packaging_of(value)
    return value if (got == "裸片" and "裸片" not in value) else got


def packaging_of(source: str) -> str:
    """原件里提到的包装，几样用「+」连：贴膜在前（`film_wrap_of`），再珍珠棉、铁架、裸片，箱子在最后、
    写成「〈几种箱子〉包装」（「双面贴膜+珍珠棉+木箱包装」，2026-10-26 用户：「如是木箱，就是“木箱包装”」）；
    一样都没提写「裸片」。「不用木箱」「免木箱」这种前面带否定的不算。"""
    src = re.sub(r"\s+", "", str(source or ""))
    parts = [film_wrap_of(source)] + [w for w in _PACK_WORDS if _mentioned(src, w)]
    boxes = box_kinds_of(source)
    if boxes:
        parts.append("+".join(boxes) + "包装")
    return "+".join(p for p in parts if p) or "裸片"


def _is_pack_line(line: str) -> bool:
    """模型写的这一行是不是包装与提货那一行（收着交给 `pack_line` 合成）：带包装、提货的说法，或者整行就是说贴膜的；
    膜系、钢化、中空这些行里顺带提到的不算（那一截在 `_vet_line` 里拿掉）。"""
    if line.startswith(_NOT_PACK_PREFIXES):
        return False
    return bool(_PACK_LINE_RE.search(line)) or any(w in line for words in box_words().values() for w in words)


_PLACE_LEAD_RE = re.compile(r"^(?:送货至|送货到|送至|送到|运至|运到|送货|发往|送)")


def pack_line(lines, source: str, place: str = "", mode: str = "") -> tuple[str, str]:
    """包装与提货那一行按本厂写法定型（模型写了几行的合成一行：包装只认原件提到的那几样，提货取第一条核得上的说法）。
    **送到哪儿以第一遍交回的送货地点（`place`）为准**（要在原件里、不是本厂地址、不是自提）：第一遍看的是整份原件、
    按规则「几份文件说法不一样时以聊天里最后说的为准」挑的；写法整理那一步只看摘出来的几行，会把开票资料上需方的注册地址
    当成送货地点（2026-10-19 组5 第三次真跑）。模型写的「与前面订单一起送至…」留着前半句、地点换成它；「自提」「工厂装柜」
    核得上的照旧。回 (定型之后的行, 说给人听的那句；空 = 和模型写的一个意思)。
    **模型那几行里一条提货说法都没核上、也没有送货地点时，按第一遍交回的提货方式（`mode`）补**（2026-10-23 用户拍板
    「送货地点与补『送货』」）：勾的送货、原件说了送货 → 「送货」；勾的自提、原件说了自提 → 「自提」（只说了装柜写「工厂装柜」）。
    原件认法与落地前核对那道闸同一份（`form_check.ships_said` / `pickup_said`）；没勾、或原件没说那一边就不补。"""
    from bll.formats.ai_form import _wording_core
    from bll.formats.form_check import (_mode_side, own_address, pickup_said, same_place, says_back_to_factory,
                                        ships_said)

    given = [lines] if isinstance(lines, str) else [str(x) for x in lines if str(x).strip()]
    src = re.sub(r"\s+", "", str(source or ""))
    spot = _PLACE_LEAD_RE.sub("", re.sub(r"\s+", "", str(place or ""))).strip("，,。；; ")
    if not (spot and spot in src and not same_place(spot, own_address()) and not _PICKUP_SELF_RE.search(spot)
            and not not_a_place(spot)):
        spot = ""
    delivery = ""
    for line in given:
        for rx, ok in _delivery_checks():
            m = rx.search(line)
            if m and ok(m, src, source):
                delivery = m.group(0)
                break
        if delivery:
            break
    if not delivery and not spot:
        side = _mode_side(str(mode or ""))
        if side != "pickup" and says_back_to_factory(source) and not pickup_said(source):
            # 原件写「回厂」= 送回下单那一家的工厂（2026-12-08 写死，原是规则 38 / 77 那一句）
            delivery = "送至客户工厂"
        elif side == "ship" and ships_said(source):
            delivery = "送货"
        elif side == "pickup" and pickup_said(source):
            delivery = "工厂装柜" if "装柜" in src and not _self_pickup_in(src) else "自提"
    if spot:
        if delivery.startswith("与前面订单一起送至") or _together_to(src, spot):
            # 原件说和之前下的订单一起送（「与已下单 2 套玻璃一起送货某某工厂」）：写「与前面订单一起送至〈地点〉」
            # （2026-12-08 规则 38 删成一句时写死，原是那一条提货半句里的话；2026-10-19 比对组组6）
            delivery = f"与前面订单一起送至{spot}"
        elif not delivery or delivery.startswith("送"):
            delivery = f"送至{spot}"
    # 审单里人定了包装（2026-12-12 复核）：照定下的写，文件里别的包装说法不算
    packing = decided_packaging(source) or packaging_of(source)
    new = f"{packing}，{delivery}。" if delivery else f"{packing}。"
    if len(given) == 1 and _wording_core(new) == _wording_core(given[0]):
        return new, ""
    if not given:
        return new, f"包装那一行没写，按原件补了「{new}」"
    shown = "".join(f"「{x}」" for x in given)
    return new, f"包装那{'几' if len(given) > 1 else '一'}行{shown}按本厂写法{'合成' if len(given) > 1 else '改成'}「{new}」"


def packaging_in(lines, source: str) -> str:
    """几行包装话里说的包装（贴膜、珍珠棉、铁架、箱子），只认原件也提到了的（同 `packaging_of` 的认法）；一样都没有写「裸片」。
    给「几种玻璃包得不一样」那一种用（`pack_line_by_product`）。"""
    text = "，".join(str(x) for x in ([lines] if isinstance(lines, str) else lines or []))
    src = re.sub(r"\s+", "", str(source or ""))
    mine = re.sub(r"\s+", "", text)
    film = film_wrap_of(text) if film_wrap_of(source) else ""
    parts = [film] + [w for w in _PACK_WORDS if w != "裸片" and _mentioned(mine, w) and _mentioned(src, w)]
    said_boxes = set(box_kinds_of(source))
    boxes = [b for b in box_kinds_of(text) if b in said_boxes]
    if boxes:
        parts.append("+".join(boxes) + "包装")
    return "+".join(p for p in parts if p) or "裸片"


def pack_line_by_product(common: list[str], groups: list[tuple[str, list[str]]], source: str,
                         place: str = "", mode: str = "") -> tuple[str, str]:
    """几种玻璃包得不一样时的包装与提货那一行（2026-11-05 比对组组11：两种夹胶玻璃「木箱包装300元/个」、夹胶中空那一种
    「无需木箱包装」，员工写「单夹胶玻璃木箱包装，中空夹层玻璃裸片，自提。」；原先几行并成一句「木箱包装，自提。」）。
    `groups`：[(叫法, 这一种写的包装那几行)]；没写的那一种照都一样的那几行、再没有写「裸片」。提货那半句照 `pack_line` 的认法。
    几种包得一样（或者分不出来）照旧交给 `pack_line`。回 (那一行, 说给人听的那句)。"""
    every = list(common or []) + [x for _lab, lines in groups for x in lines]
    base, why = pack_line(every, source, place, mode)
    if not groups or not any(lines for _lab, lines in groups) or decided_packaging(source):
        # 审单里人定了包装（2026-12-12 复核）：整单一个说法，不再按几种玻璃各写各的
        return base, why
    shared = packaging_in(common, source) if common else ""
    packs = [(lab, packaging_in(lines, source) if lines else (shared or "裸片")) for lab, lines in groups]
    if len({p for _lab, p in packs}) <= 1:
        return base, why
    m = re.match(r"^(.*?)，(.+?)。?$", base)
    delivery = m.group(2) if m else ""
    line = "，".join(f"{lab}{pack}" for lab, pack in packs) + (f"，{delivery}。" if delivery else "。")
    shown = "".join(f"「{x}」" for x in every)
    return line, f"包装那几行{shown}按每一种玻璃分开写成「{line}」"


@dataclass
class Result:
    ran: bool = False
    calls: int = 0
    seconds: float = 0.0
    error: str = ""
    config_changed: int = 0
    config_notes: list[str] = field(default_factory=list)
    requirements_changed: bool = False
    dropped: list[str] = field(default_factory=list)       # 程序拿掉的那几截与为什么
    asks: list = field(default_factory=list)               # `program.Ask`：磨边（原件提到异形时）
    rules: list[str] = field(default_factory=list)         # 这一步带了哪几条规则（标题）
    flags: list[str] = field(default_factory=list)         # 要说给人听的
    blind: bool = False                                    # 原文是空的（扫描件整份直发）：按第一遍抄回的内容摘句、核对

    def receipt(self) -> dict:
        return {"跑了": self.ran, "调用": self.calls, "秒": self.seconds, "改了几种配置": self.config_changed,
                "加工要求改了": self.requirements_changed, "拿掉的": list(self.dropped)[:12],
                "带了哪几条规则": list(self.rules), "没成的原因": self.error, "按第一遍抄回的核": self.blind}


# ---------------------------------------------------------------- 配置

def settings(cfg: dict | None = None) -> dict:
    """`formats.yaml` 的 `wording` 段逐项覆盖缺省（铁律 4）。"""
    if cfg is None:
        try:
            from bll.config import load_formats_config

            cfg = load_formats_config() or {}
        except Exception:  # noqa: BLE001
            cfg = {}
    got = (cfg or {}).get("wording") if isinstance(cfg, dict) else None
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    if isinstance(got, dict):
        for key, value in got.items():
            if key in out and value is not None:
                out[key] = value
    return out


def enabled_for(layout_key: str, cfg: dict | None = None) -> bool:
    conf = settings(cfg)
    from bll.knowledge.model import layout_listed

    return bool(conf.get("enabled")) and layout_listed(layout_key, conf.get("layouts") or [])


# ---------------------------------------------------------------- 规则怎么分

#: 按标题分步的两个判据只在 `knowledge.model`（装配判「订货明细上有没有那一步」也用它们，2026-11-05）
from bll.knowledge.model import is_config_rule, is_requirements_rule  # noqa: E402,F401


def split_rules(rule_pages) -> tuple[list, list, list]:
    """(填表那一次带的, 配置那一步带的, 加工要求那一步带的)。标题带「配置」的归配置，带「加工要求」的归加工要求，
    别的（需方、项目名称、日期、提货方式、合同抬头、编号、改过的单子……）留给填表那一次。"""
    fill, configs, reqs = [], [], []
    for page in rule_pages or []:
        if is_config_rule(page):
            configs.append(page)
        elif is_requirements_rule(page):
            reqs.append(page)
        else:
            fill.append(page)
    return fill, configs, reqs


def _render(pages) -> str:
    from bll.knowledge.assemble import render_rules

    return render_rules(list(pages))


# ---------------------------------------------------------------- 摘原件

def _excerpt(source: str, words: tuple[str, ...], conf: dict, extra_re=None) -> str:
    """原件里带这几个关键词的行（去重、保序、封顶；`extra_re` 对得上的行也算）。整份不发：这一步要的就是小上下文。"""
    try:
        max_lines, max_chars = int(conf.get("source_lines") or 60), int(conf.get("source_chars") or 4000)
    except (TypeError, ValueError):
        max_lines, max_chars = 60, 4000
    seen: set[str] = set()
    out: list[str] = []
    size = 0
    picked = []
    for line in str(source or "").splitlines():
        s = " ".join(line.split())
        if not s or s in seen:
            continue
        extra = extra_re is not None and bool(extra_re.search(s))
        if not (extra or any(w in s for w in words)):
            continue
        seen.add(s)
        picked.append((extra, s[:300] if len(s) > 300 else s))
    # `extra_re` 对得上的那几行（地址、送货说法）先收：它们常在原文末尾（聊天截图抄出来的字接在正文后面），
    # 按关键词挑的行一多就在封顶之前把它们挤掉（2026-10-19 组5：聊天里的地址行没摘进去，送货地点就没写）
    for extra, s in sorted(picked, key=lambda x: not x[0]):
        if len(out) >= max_lines or size + len(s) > max_chars:
            if extra:
                continue
            break
        out.append(s)
        size += len(s)
    return "\n".join(out)


def first_pass_text(obj: dict, *, requirements: bool = True) -> str:
    """扫描件整份直发时原文是空的：这一步摘句、核对都按**第一遍抄回的内容**——加工要求原句、说明段（`texts`）、
    附加计费项、逐片的配置与编号、抬头那几格（2026-10-19 比对组组6：原先原文为空就一句都不核，
    配置那一步也看不到委外说明里的「3.04透明PVB」）。同抄图那条路的口径：核的是抄出来的那份字，不是原件。"""
    if not isinstance(obj, dict):
        return ""
    parts: list[str] = []
    if requirements:
        parts.append(str(obj.get("requirements") or ""))
    for t in obj.get("texts") or []:
        if isinstance(t, dict):
            parts.append(" ".join(str(t.get(k) or "") for k in ("title", "body")))
        elif isinstance(t, str):
            parts.append(t)
    for e in obj.get("extras") or []:
        if isinstance(e, dict):
            parts.append(" ".join(str(e.get(k) or "") for k in ("name", "unit")))
    for row in obj.get("items") or []:
        if isinstance(row, dict):
            parts.append(" ".join(str(row.get(k) or "") for k in ("product_config", "glass_no")))
    for key in _FIRST_PASS_KEYS:
        value = obj.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
    return "\n".join(p for p in parts if p and p.strip())


#: 第一遍抄回的内容里，抬头那几格只带这几样：需方名、项目名、提货方式、送货地点、那一句说明。
#: **不带需方地址、电话、开户行、日期、合同号**——2026-10-19 组6 第二次真跑模型把委外单位（本厂）的地址填进了需方地址，
#: 写法整理顺着它写成「送至河北省沧州市青县开发区」（本厂自己的地址）
_FIRST_PASS_KEYS = ("customer", "project_name", "delivery_mode", "delivery_place", "note")


# ---------------------------------------------------------------- 配置那一步

def _config_keys(obj: dict, facts) -> list[str]:
    """要改写的几种配置（带 `CURVED_MARK` 的是弯玻璃）。程序读了逐片的用 `facts.configs`；模型读的按编号下面有没有半径认。"""
    from bll.formats.sheet_facts import CURVED_MARK

    if facts is not None and getattr(facts, "has_rows", False):
        return list(facts.configs)
    keys: list[str] = []
    for row in obj.get("items") or []:
        if not isinstance(row, dict):
            continue
        config = str(row.get("product_config") or "").strip()
        if not config:
            continue
        key = config + (CURVED_MARK if _row_curved(row) else "")
        if key not in keys:
            keys.append(key)
    return keys


_R_IN_NO_RE = re.compile(r"(?:^|[\s;；,，\n])R\s*=?\s*\d+(?:\.\d+)?\s*$")


def _row_curved(row: dict) -> bool:
    if row.get("curved") is True:
        return True
    no = str(row.get("glass_no") or "")
    return bool(_R_IN_NO_RE.search(no))


def _config_prompt(keys: list[str], rules_text: str, excerpt: str, *, blind: bool = False) -> str:
    from bll.formats.sheet_facts import CURVED_MARK

    listed = "\n".join(f"{i + 1}. {k}" for i, k in enumerate(keys))
    label = "第一遍抄回的说明里和配置有关的几行" if blind else "原件里和配置有关的几行"
    return (
        "把下面几种玻璃配置改写成本厂的写法。只输出一个 JSON 对象：\n"
        '{"configs": [{"原文": "照抄下面给你的那一行（连记号一起）", "写成": "改写之后的全称；不用改就原样写"}]}\n'
        "每一种写一条，一种都不要漏。改写只管写法：数字、几层几片、每一片是哪种玻璃一个都不许动。\n"
        # 2026-10-24 用户：「所有产品名的格式都是...+...+...，一定是单数个项的相加，所有单数项都要加mm，比如第一项第三项第五项」
        "产品名称一律写成用「+」连起来的单数个项：第 1、3、5…项是一片玻璃，厚度后面写 mm；第 2、4…项是夹层胶片或中空层，"
        "不写 mm。原件层与层之间写「-」的换成「+」。原件把两片夹胶玻璃挨着写、中间没写胶片的（「〈厚〉low-e+〈厚〉夹胶」），"
        "两片中间补上那一层胶片，厚度照原件说明里写的（说明写「夹胶用〈厚〉胶片」就补「〈厚〉PVB」）——只许补这一种层、"
        "只许用原件写了的厚度，原件没写胶片厚度就不补。配置末尾的「钢化夹胶中空」「夹胶中空」「钢化中空」说的是整块玻璃"
        "是什么品种，不是又一片玻璃，不另写；前面的「钢化」「半钢化」是每一片的钢化程度。\n"
        f"后面带着「{CURVED_MARK}」的那一种是弯玻璃（半径列有数），每一片写上「弯」（「半钢化」写「弯半钢化」），"
        "记号本身不写进去。\n"
        f"{rules_text}\n"
        + (f"\n【{label}】\n{excerpt}\n" if excerpt else "")
        + f"\n【要改写的配置】\n{listed}\n"
    )


def _apply_configs(obj: dict, facts, answer, context: str, res: Result, program_rules=None) -> None:
    from bll.formats.sheet_facts import _defaults, apply_config_names

    defaults = _defaults(program_rules, context)
    if facts is not None and getattr(facts, "has_rows", False):
        # 程序读的逐片：改写交给 `_use_program_rows` 那一处用（同一道闸），这里只记一句
        obj["configs"] = answer
        rows = [dict(r) for r in facts.rows]
        changed, rejected = apply_config_names(rows, answer, context=context, defaults=defaults)
    else:
        items = [r for r in obj.get("items") or [] if isinstance(r, dict)]
        for row in items:
            if _row_curved(row):
                row["curved"] = True
        changed, rejected = apply_config_names(items, answer, context=context, defaults=defaults)
    res.config_changed = changed
    res.config_notes = list(rejected)


# ---------------------------------------------------------------- 加工要求那一步

def decided_lines(text: str) -> str:
    """原文里「审单详情里人定的：」那一段的几行（2026-12-12，`bll/inbox/handoff.DECIDED_HEAD`，由整理页接在临时信息最后）；
    没有回空串。认法只在 `handoff.block_lines`（从那一行往下，到空行、下一段的标题「【」或「钢化逐片选：」为止）。"""
    from bll.inbox.handoff import block_lines

    return "\n".join(block_lines(text))


#: 整理加工要求那一次（`_req_prompt`）在原文里另有人定的那几项时多给的一段（2026-12-12，同 `ai_form._DECIDED_RULE` 一个意思）：
#: 不给的话「原件里有的一样都不许漏」会把文件上被人否掉的那一种说法照样整理进去。没有那一段时提示词逐字节不变
_DECIDED_PART = ("\n【审单详情里人定的（以它为准）】\n{lines}\n"
                 "这几项照定下的写：原件里写着括号里那种说法的不照抄；定的是「否」「无」的那一项不写，也不写「无」。\n")


def _req_prompt(current: str, rules_text: str, excerpt: str, configs: list[str], fixed: list[str],
                *, blind: bool = False, decided: str = "") -> str:
    cfg_lines = "\n".join(f"- {c}" for c in configs) if configs else "（没有）"
    fixed_lines = "、".join(f"「{x}」" for x in fixed) if fixed else ""
    # 扫描件整份直发那条路原文是空的：不挂 PDF（挂上一次十几分钟），只按第一遍抄回的改写法、一个字不添
    blind_note = ("原件是扫描件，你看不到原件：只按第一遍抄回的内容改写法与顺序，原件没有的一个字都不添。\n"
                  if blind else "")
    label = "第一遍抄回的说明与备注里有关的几行" if blind else "原件里和加工要求有关的原句"
    multi = len(configs or []) >= 2
    shape = MULTI_SHAPE if multi else '{"requirements": ["一行一样", "一行一样"]}\n'
    return (
        "把这份单据的加工要求整理成本厂的写法。只输出一个 JSON 对象：\n"
        + blind_note + shape +
        "只整理写法与顺序：原件里有的一样都不许漏、原件里没有的一样都不许添（没写就不写，不写「无」）；"
        "规则里写明「照配置写」的那一行按下面【这份单据的玻璃配置】写，配置里有的就算原件有的；"
        "每一行里的数字、面数、膜系号都要是原件写着的。\n"
        f"{rules_text}\n"
        f"\n【这份单据的玻璃配置（已按本厂写法）】\n{cfg_lines}\n"
        f"\n【第一遍逐字抄回的加工要求】\n{current or '（空）'}\n"
        + (f"\n【{label}】\n{excerpt}\n" if excerpt else "")
        + (_DECIDED_PART.format(lines=decided) if decided else "")
        + "\n【程序会自己贴、不用你写的几行】\n"
        + (f"{fixed_lines}；" if fixed_lines else "")
        + "「项目名称：…」那一行；原件没写的磨边、钢化标、铝条、结构胶由程序按本厂缺省补或问人，你不用补。\n"
    )


#: 一单有几种玻璃时整理加工要求要的样子（2026-11-05 比对组组11：模型照原件一行一行写，同一句写三遍、哪一种不打钢化标分不出来）。
#: 模型只说每一种要什么；写上是哪一种、同一样并成一行、不写两遍由程序做（`req_assemble`，写死）
MULTI_SHAPE = (
    '{"requirements": ["几种玻璃都一样的那几行，一行一样"], '
    '"by_product": [{"product": "照【这份单据的玻璃配置】里那一行原样抄", '
    '"requirements": ["只有这一种才有、或者这一种和别的写法不一样的那几行"]}]}\n'
    "这一单有几种玻璃：几种都一样的写进 requirements，同一样只写一次，别照原件一行一行重复写；"
    "只有某一种才有、或者某一种和别的不一样的（这一种不打钢化标、那一种打 CCC 标；只有这一种要封边；这一种木箱包装、"
    "那一种裸片），写进 by_product 里那一种下面，那一行照常写「钢化：…；」，不用写是哪一种玻璃（程序会写上）。"
    "包装与提货那一行：几种包得一样就写一行在 requirements，不一样就每一种各写一行在它自己下面。\n"
)


def _groups_of(answer, configs: list[str]) -> list[tuple[str, list[str]]]:
    """`by_product` 那几组：[(对上的配置, 这一种的几行)]。对不上配置清单的那一组回 ("", 几行)——调用方当都一样的那几行用。"""
    from bll.formats.req_assemble import match_config

    got = answer.get("by_product") if isinstance(answer, dict) else None
    out: list[tuple[str, list[str]]] = []
    for g in got if isinstance(got, list) else []:
        if not isinstance(g, dict):
            continue
        lines = _lines_of(g)
        if not lines:
            continue
        out.append((match_config(str(g.get("product") or ""), configs), lines))
    return out


def _lines_of(answer) -> list[str]:
    got = answer.get("requirements") if isinstance(answer, dict) else None
    if isinstance(got, str):
        got = got.splitlines()
    if not isinstance(got, list):
        return []
    out: list[str] = []
    for item in got:
        s = str(item or "").strip()
        if s:
            out.extend(x.strip() for x in s.splitlines() if x.strip())
    return out


def _faces_in(text: str) -> set[str]:
    out: set[str] = set()
    for m in _FACE_RE.finditer(text or ""):
        raw = m.group(1)
        out.add(raw if raw.isdigit() else "".join(_CN_NUM.get(ch, ch) for ch in raw))
    return out


def _fixed_cores() -> list[str]:
    """本厂资料里程序会贴的那几句（去掉标点）。"""
    try:
        from bll.formats.ai_form import _wording, _wording_core

        w = _wording()
        said = [str(w.get("price_note") or "")] + list(w.get("before_price") or []) + list(w.get("tail") or [])
        return [_wording_core(s) for s in said if str(s).strip()]
    except Exception:  # noqa: BLE001
        return []


def _fill_default(program_rules, name: str) -> tuple[str, bool] | None:
    """本厂「原件没写 X 就补」那条程序规则的写法（值, 整行照写）。"""
    for _ref, type_code, params in program_rules or []:
        if type_code != "when_missing" or not isinstance(params, dict):
            continue
        if str(params.get("name") or "").strip() == name and str(params.get("mode") or "") == "fill" \
                and str(params.get("when") or "always") == "always":
            return str(params.get("value") or "").strip(), params.get("bare") is True
    return None


def _ensure_grind(out: list[str], source: str, program_rules, res: Result, state: dict) -> list[str]:
    """矩形玻璃磨边那一行每一份都要有（2026-11-14 用户拍板写死：拆规则 38 时那一句改成「程序照本厂写法写」，
    真跑一遍模型就整行没写——原件里写了「精磨双长直边」，「原件没写磨边才补」那条程序规则认成写了、不补）。
    模型那几行里一行磨边都没有、原件没提异形、本厂有「磨边」补一行的程序规则：照那一条的写法补，排在钢化前面。
    原件提到异形的不补（交给确认窗那一问）；没有原文可核的（整份扫描件直发）不补。"""
    from bll.rules import program

    if state.get("grind_done") or not str(source or "").strip() or ODD_SHAPE_RE.search(source or ""):
        return out
    grind = _fill_default(program_rules, "磨边")
    if grind is None:
        return out
    if any("磨" in ln and not ln.startswith(("膜", "镀")) for ln in out):
        return out
    want = program.line_text("磨边", grind[0], grind[1])
    rank = program._ORDER.index("磨边")
    at = next((i for i, ln in enumerate(out) if (r := program._line_rank(ln)) is None or r > rank), len(out))
    res.dropped.append(f"磨边那一行没写，按本厂写法补了「{want}」")
    state["grind_done"] = True
    return [*out[:at], want, *out[at:]]


def _vet_lines(lines: list[str], source: str, program_rules, res: Result, place: str = "",
               mode: str = "") -> list[str]:
    """逐句核（原文为空时只去固定行与项目名称行）。核不过的那一截拿掉、记进 `res.dropped`。
    `place` / `mode`：第一遍交回的送货地点与提货方式，包装那一行的提货半句核不上时用它们（`pack_line`）。"""
    state: dict = {}
    out, packs = _vet_each(lines, source, program_rules, res, state)
    out = _ensure_grind(out, source, program_rules, res, state) if lines else out
    return _finish(out, packs, bool(lines), source, res, place, mode)


def _finish(out: list[str], packs: list[str], had_lines: bool, source: str, res: Result,
            place: str = "", mode: str = "", pack: str | None = None) -> list[str]:
    """逐句核完之后的两步：原件写「正常打标」的补 CCC，包装与提货那一行定型接在末尾（`pack` 给了就用它）。"""
    has_source = bool(str(source or "").strip())
    if had_lines and has_source and plain_mark_said(source):
        # 原件写「正常打标」= 钢化：打CCC标+代码（2026-10-25）。程序规则 29 见到「打标」就当原件写了、不问；模型漏写时这一行就没了——
        # 由程序补上（钢化那一行有就接在后面，没有就补一行；原件说了客户的标或不打标的不补）
        out, why = _ensure_ccc_mark(out)
        if why:
            res.dropped.append(why)
    if had_lines:
        # 规则 38：包装与提货那一行每一份都写、排在最后；模型写了几行的合成一行，漏了的按原件里提到的包装补上
        if pack is None:
            pack, why = pack_line(packs, source, place, mode)
            if why:
                res.dropped.append(why)
        out = [*out, pack]
    return out


def _vet_each(lines: list[str], source: str, program_rules, res: Result, state: dict) -> tuple[list[str], list[str]]:
    """一组行逐句核：回 (核过的行, 包装与提货那几行——收着交给 `pack_line` 合成)。`state` 在几组之间共用（磨边只问一次）。"""
    from bll.formats.ai_convert import num_in_text
    from bll.formats.ai_form import _wording_core
    from bll.rules import program

    fixed = set(_fixed_cores())
    has_source = bool(str(source or "").strip())
    faces = _faces_in(source) if has_source else set()
    odd_shape = bool(ODD_SHAPE_RE.search(source or "")) if has_source else False
    grind = _fill_default(program_rules, "磨边")
    out: list[str] = []
    grind_done = bool(state.get("grind_done"))
    packs: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        core = _wording_core(line)
        if core in fixed or core.startswith("项目名称") or line.startswith("项目名称"):
            continue
        if "磨" in line and not line.startswith(("膜", "镀")):
            if not odd_shape and grind is not None:
                # 矩形默认精磨四边（用户拍板 10）：原件写粗磨也写本厂的写法；行首真写了的原片品牌（规则 38「〈品牌〉原片；精磨四边。」）
                # 留着——原件写了这个牌子、而且它不是胶片的牌子
                want = program.line_text("磨边", grind[0], grind[1])
                brand = _raw_glass_brand(line, source) if has_source else ""
                if brand:
                    want = f"{brand}原片；{want}"
                if core != _wording_core(want):
                    res.dropped.append(f"磨边那一行「{line}」按本厂写法改成「{want}」")
                line = want
            elif odd_shape:
                # 出现异形才提示：这一行交给确认窗问人，预填模型整理的那一句
                if not grind_done:
                    res.asks.append(program.Ask(name="磨边", prefill=core, rule_ref="", bare=True))
                    res.dropped.append(f"原件提到异形，磨边那一行「{line}」改成在确认窗里问")
                grind_done = True
                continue
            if grind_done:
                continue
            grind_done = True
            out.append(line)
            continue
        if _is_pack_line(line):
            # 包装与提货那一行由程序定型（见 `pack_line`）：先收着，循环完合成一行接在末尾（规则 38 的先后）
            packs.append(line)
            continue
        if has_source:
            line, why = _vet_line(line, source, faces)
            if why:
                res.dropped.append(why)
            if not line:
                continue
            bad = [n for n in _NUM_FULL_RE.findall(line)
                   if len(n.replace(".", "")) >= 2 and not num_in_text(n, source)]
            if bad:
                res.dropped.append(f"「{line}」里的数 {'、'.join(bad)} 原件里没有，这一行拿掉了")
                continue
        out.append(line)
    state["grind_done"] = grind_done
    return out, packs


_TEMPER_LINE_RE = re.compile(r"^钢化\s*[：:]\s*(.*?)\s*[。；;，,.]*$")


def _ensure_ccc_mark(lines: list[str]) -> tuple[list[str], str]:
    """钢化那一行里补「打CCC标+代码」（原件写了「正常打标」）。回 (行, 说给人听的那句；空 = 本来就有、不用补)。"""
    for i, line in enumerate(lines):
        if not line.startswith("钢化"):
            continue
        if _CCC_RE.search(line) or _OWN_SPAN_RE.search(line) or _NEG_MARK_RE.search(line):
            return lines, ""
        m = _TEMPER_LINE_RE.match(line)
        rest = m.group(1).strip("，, ") if m else ""
        new = f"钢化：{rest}，{CCC_MARK}；" if rest else f"钢化：{CCC_MARK}；"
        lines = list(lines)
        lines[i] = new
        return lines, f"原件写「正常打标」，钢化那一行补上「{CCC_MARK}」"
    return [*lines, f"钢化：{CCC_MARK}；"], f"原件写「正常打标」，补了一行「钢化：{CCC_MARK}；」"


_BRAND_RE = re.compile(r"([A-Za-z一-鿿]{2,8}?)原片")


def _film_brands(source: str) -> set[str]:
    """原件里写在胶片（PVB / SGP / EVA）后面的牌子（「3.04透明PVB丽盛」→ 丽盛）：那是胶片的牌子，不是原片。"""
    src = re.sub(r"\s+", "", str(source or ""))
    out: set[str] = set()
    for m in re.finditer(r"(?:PVB|SGP|EVA)([一-鿿]{2,4})", src):
        run = m.group(1)
        out.update(run[:n] for n in range(2, len(run) + 1))   # 「PVB丽盛精磨」后面连着别的字：丽盛、丽盛精、丽盛精磨都算
    return out


def _coating_brands(source: str) -> set[str]:
    """原件里写在单银、双银、Low-E、高透这些字前面的牌子（「膜系信义单银80」→ 信义）：那是 Low-E 镀膜片的牌子，
    写在膜系那一行，不是原片（2026-11-14 订单组1 真跑：拆规则 38 之后模型写了「信义原片；精磨四边。」）。
    原件自己写着「〈牌子〉原片」「〈牌子〉玻璃」的不算（那就是原片的牌子）。"""
    src = re.sub(r"\s+", "", str(source or ""))
    out: set[str] = set()
    for m in re.finditer(r"([一-鿿]{2,4})(?=单银|双银|三银|无银|高透|镀膜|[Ll][Oo0][Ww]-?[Ee])", src):
        run = m.group(1)
        for n in range(2, len(run) + 1):
            tail = run[-n:]                          # 「膜系信义」里的「信义」：取紧挨着单银的那几个字
            if f"{tail}原片" not in src and f"{tail}玻璃" not in src:
                out.add(tail)
    return out


def _raw_glass_brand(line: str, source: str) -> str:
    """磨边那一行开头「〈品牌〉原片」里的品牌：原件写了它、且它不是胶片的牌子、不是镀膜片的牌子才算。"""
    m = _BRAND_RE.search(line)
    if not m:
        return ""
    brand = m.group(1)
    src = re.sub(r"\s+", "", str(source or ""))
    if brand in _film_brands(source) or brand in _coating_brands(source) \
            or f"{brand}原片" not in src and brand not in src:
        return ""
    return brand


def _dedupe_items(line: str) -> str:
    """「中空：充氩气，黑色结构胶，充氩气；…」→ 同一项只留一个（只看冒号之后、第一个分号之前那一截）。"""
    m = re.match(r"^([^：:；;。]*[：:])([^；;。]*)(.*)$", line, re.S)
    if not m:
        return line
    items = [x.strip() for x in re.split(r"[，,、]", m.group(2)) if x.strip()]
    kept = list(dict.fromkeys(items))
    if len(kept) == len(items):
        return line
    return m.group(1) + "，".join(kept) + m.group(3)


#: 膜系那一行的「膜玻客户提供」这一截，与原件里说了膜玻（镀膜玻璃）谁提供的样子
_SUPPLIED_FILM_GLASS_RE = re.compile(r"膜玻[^；;，,。\n]{0,6}?提供[；;。]?")
#: 光提到「膜玻」不算说了谁提供（2026-10-28 比对组组9 聊天「膜玻用安彩双银80」说的是用哪种膜玻，模型照样写了「膜玻客户提供」）：
#: 要紧挨着「提供 / 自带 / 客供 / 我司 / 甲供」这类说谁出的字
_FILM_GLASS_SAID_RE = re.compile(
    r"(?:膜玻|镀膜(?:玻璃|片|原片))[^，,。；;\n]{0,8}?(?:提供|自带|客供|甲供|我司|我方|我们)"
    r"|(?:提供|自带|客供|甲供)[^，,。；;\n]{0,6}?(?:膜玻|镀膜(?:玻璃|片))")


#: 中空那一行的「粘附框由客户提供」这一截（规则 38），与原件里说了副框 / 附框谁出的样子（2026-10-27 比对组组8 聊天
#: 「这副框到时候我给你快递过去」，员工写「粘附框，附框由客户提供」）。2026-11-01 比对组组10：下单汇总第二张表只列了副框
#: 编号、长度、数量，一个字没说谁提供，员工没写这半句，真跑三遍里一遍写了
_FRAME_SUPPLIED_RE = re.compile(r"[，,、；;]?\s*(?:粘?[附副]框[，,、]?\s*)+由?客户(?:提供|自带)")
_FRAME_SAID_RE = re.compile(
    r"[副附]框[^，,。；;\n]{0,12}?(?:提供|自带|客供|甲供|快递|寄过|寄来|发过来|给你)"
    r"|(?:提供|自带|客供|甲供)[^，,。；;\n]{0,6}?[副附]框")


def _vet_line(line: str, source: str, faces: set[str]) -> tuple[str, str]:
    """一行里没依据的那几截拿掉。回 (改完的行, 说给人听的那句；空 = 没动)。"""
    notes: list[str] = []
    text = line
    for m in list(_BRAND_RE.finditer(text)):
        brand = m.group(1)
        if brand in _film_brands(source):
            text = re.sub(re.escape(m.group(0)) + r"\s*[；;，,]?\s*", "", text)
            notes.append(f"「{brand}」是胶片的牌子，不是原片")
        elif brand in _coating_brands(source):
            text = re.sub(re.escape(m.group(0)) + r"\s*[；;，,]?\s*", "", text)
            notes.append(f"「{brand}」是镀膜片的牌子，不是原片")
    for code in set(_FILM_CODE_RE.findall(text)):
        if code not in source:
            text = text.replace(code, "")
            notes.append(f"膜系号「{code}」原件里没有")
    if faces:
        # 原件写了在第几面：行里写的面要是原件写过的那一面。原件一个面都没写时**不动**——那是规则里写好的本厂默认
        # （单层「在室外看第二面」、多层「每个单片的外视第2面」，2026-10-15 护栏：规则写明「原文没写就按某某」的照它填）
        for m in list(_FACE_RE.finditer(text)):
            raw = m.group(1)
            n = raw if raw.isdigit() else "".join(_CN_NUM.get(ch, ch) for ch in raw)
            if n not in faces:
                text = text.replace(m.group(0), "")
                notes.append(f"「{m.group(0)}」原件写的不是这一面")
    if _SUPPLIED_FILM_GLASS_RE.search(text) and not _FILM_GLASS_SAID_RE.search(source):
        # 规则 38「底单写了「膜玻我司提供」这类的写「膜玻客户提供」」：原件一个字没提膜玻谁提供的不写（2026-10-27 比对组组8：
        # 聊天里客户说「这副框到时候我给你快递过去」，模型写成了「膜玻客户提供」）
        text = _SUPPLIED_FILM_GLASS_RE.sub("", text)
        notes.append("「膜玻谁提供」原件里没写")
    if _FRAME_SUPPLIED_RE.search(text) and not _FRAME_SAID_RE.search(source):
        text = _FRAME_SUPPLIED_RE.sub("", text)
        notes.append("「粘附框由客户提供」原件里没写谁提供")
    for m in list(_DEPTH_RE.finditer(text)):
        if not re.search(r"胶深\s*[:：]?\s*" + re.escape(m.group(1)), source):
            text = text.replace(m.group(0), "")
            notes.append(f"「{m.group(0)}」原件没写")
    if text.startswith("钢化") or "钢化：" in text or "钢化标" in text:
        for w in _BEND_WORDS:
            if w in text and w not in source:
                text = text.replace(w, "")
                notes.append(f"「{w}」原件没写")
        if ("自带标" in text or "客户标" in text) and not _OWN_MARK_RE.search(source):
            text = re.sub(r"[，,、]?\s*打?客户?自带标|[，,、]?\s*打?客户标", "", text)
            notes.append("「打客户自带标」原件里没有依据")
        # 原件只写「正常打标」「打钢化标」= 打本厂的 CCC 标（2026-10-25）：模型写的「打CCC标+代码」有依据、不拿掉；
        # 模型照抄成「正常打标」的改写成本厂的说法
        plain = plain_mark_said(source)
        if _CCC_RE.search(text) and not _CCC_RE.search(source) and not plain:
            text = re.sub(r"[，,、]?\s*打?\s*(?:CCC|3C)\s*标?(?:\+代码)?", "", text, flags=re.I)
            notes.append("「CCC 标」原件里没写")
        elif plain and _PLAIN_MARK_WRITTEN_RE.search(text) and not _CCC_RE.search(text) \
                and not _OWN_SPAN_RE.search(text) and not _NEG_MARK_RE.search(text):
            text = _PLAIN_MARK_WRITTEN_RE.sub(CCC_MARK, text)
            text = _dedupe_items(text)
            notes.append(f"「正常打标」是打本厂的 CCC 标，写成「{CCC_MARK}」")
        elif plain and not _CCC_RE.search(source) and _BARE_CCC_RE.search(text):
            # 原件只说「正常打标」、一个字没提 CCC：模型写成光秃秃的「打CCC标」（2026-11-05 比对组组11 真跑），
            # 写成本厂那一句「打CCC标+代码」——「只打 CCC」那种写法要原件明说了才有
            text = _BARE_CCC_RE.sub(CCC_MARK, text)
            notes.append(f"「正常打标」是打本厂的 CCC 标，「打CCC标」写成「{CCC_MARK}」")
    if _FILM_SPAN_RE.search(text):
        # 贴膜是包装（2026-10-23 比对组组7：手写「双面贴膜结构胶」抄成一串，模型写成「中空：充氩气，双面贴膜结构胶；」；
        # 2026-10-26 用户：「所有贴膜的信息归到包装的加工要求」）。哪一行里都拿掉，包装那一行由 `pack_line` 按原件写
        text = _FILM_SPAN_RE.sub("", text)
        notes.append("贴膜写在包装那一行，不写在这一行")
    if text.startswith("中空"):
        # 中空层的厚度不写在这一行（产品名称里有）：「16Ar」写「充氩气」、「12A」不写（规则「加工要求规则按此顺序」
        # 中空那一项；2026-10-23 比对组组7 真跑一遍写成了「中空：折弯铝条，黑色结构胶，16Ar；」）
        fixed = _SPACER_AR_RE.sub("充氩气", text)
        fixed = _SPACER_AIR_RE.sub("", fixed)
        if fixed != text:
            # 模型写成「中空：16Ar，黑色结构胶，充氩气；」时换完会有两个「充氩气」（真跑三遍里一遍）：同一项只留一个
            fixed = _dedupe_items(fixed)
            notes.append("中空层的厚度写在产品名称里，这一行只写充不充氩气")
            text = fixed
        if "暖边" in text and "暖边" not in source:
            # 原件一个「暖边」字都没有、模型写了「暖边条」（2026-11-14 武清：加工图与单价图都没提间隔条，一遍写成「中空：暖边条，…」，
            # 别的几遍是本厂缺省的「折弯铝条」）：暖边条与铝条是两种间隔条、价钱不一样，拿掉这一项，间隔条交给本厂缺省那条程序规则补
            text = _WARM_ITEM_RE.sub("", text)
            notes.append("「暖边条」原件里没写")
    if text.startswith("彩釉") and not _GLAZE_SAID_RE.search(source):
        # 规则 38：只有底单写了彩釉、烤漆、烤黑油才写彩釉那一行（2026-10-23 比对组组7：飞边「涂黑」被写成
        # 「彩釉：低温边部彩釉见图纸；」，员工写的是中空那一行末尾「飞边见图纸，飞边涂黑」）
        return "", f"「{line}」原件没写彩釉、烤漆、烤黑油（「涂黑」不是彩釉），这一行拿掉了"
    if "自提" in text and not _self_pickup_in(source):
        text = re.sub(r"[，,、]?\s*自提", "", text)
        notes.append("「自提」原件里没有依据")
    if "工厂装柜" in text and "装柜" not in source:
        text = re.sub(r"[，,、]?\s*工厂装柜", "", text)
        notes.append("「工厂装柜」原件里没有")
    for m in list(_SHIP_TO_RE.finditer(text)):
        place = m.group(1).strip()
        if place and place not in re.sub(r"\s+", "", source):
            text = text.replace(m.group(0), "")
            notes.append(f"「送至{place}」原件里没有这个地点")
    text = re.sub(r"[，,、]{2,}", "，", text)
    text = re.sub(r"[，,、]\s*(?=[；;。])", "", text).strip(" ，,、")
    core = re.sub(r"^[^：:]{1,6}[：:]", "", text).strip(" ；;。，,")
    if not core:
        return "", "；".join(notes) + f"——「{line}」整行拿掉了" if notes else f"「{line}」拿掉了"
    if notes:
        return text, "；".join(notes) + f"——「{line}」改成「{text}」"
    return text, ""


def _assemble_answer(answer, configs: list[str], source: str, program_rules, res: Result, *,
                     place: str = "", mode: str = "") -> list[str]:
    """模型交回的加工要求 → 逐句核过、拼好的几行（包装与提货那一行在末尾）。
    几种玻璃（`by_product`，2026-11-05 比对组组11）：都一样的与每一种自己的分开核，再交给 `req_assemble.assemble` 写上
    是哪一种、同一样并成一行；包装按每一种各写各的（`pack_line_by_product`）。对不上配置的那一组当都一样的那几行。
    一种玻璃的照旧，最后都过一遍 `req_assemble.merge_lines`（同一样不写两遍，写死）。"""
    from bll.formats.req_assemble import assemble, attribute, labels_for, merge_lines

    common = _lines_of(answer)
    groups = _groups_of(answer, configs) if len(configs or []) >= 2 else []
    for cfg, lines in groups:
        if not cfg:
            common.extend(lines)
    groups = [(cfg, lines) for cfg, lines in groups if cfg]
    if len(configs or []) < 2:
        return merge_lines(_vet_lines(common, source, program_rules, res, place, mode))
    labels = labels_for(configs)
    state: dict = {}
    kept, packs = _vet_each(common, source, program_rules, res, state)
    vetted: list[tuple[str, str, list[str]]] = []
    group_packs: list[tuple[str, list[str]]] = []
    merged: dict[str, tuple[list[str], list[str]]] = {}
    for cfg, lines in groups:
        got, gp = _vet_each(lines, source, program_rules, res, state)
        prev = merged.get(cfg, ([], []))
        merged[cfg] = (prev[0] + got, prev[1] + gp)
    for cfg in configs:
        if cfg in merged:
            vetted.append((cfg, labels.get(cfg, cfg), merged[cfg][0]))
            group_packs.append((labels.get(cfg, cfg), merged[cfg][1]))
        else:
            vetted.append((cfg, labels.get(cfg, cfg), []))
            group_packs.append((labels.get(cfg, cfg), []))
    # 都一样那一份里、原件里只写在某几种那几行的项，挪到那几种下面（`attribute`，只看原件）
    kept, vetted = attribute(kept, vetted, source)
    out = assemble(kept, vetted)
    out = _ensure_grind(out, source, program_rules, res, state)
    pack, why = pack_line_by_product(packs, group_packs, source, place, mode)
    if why:
        res.dropped.append(why)
    return merge_lines(_finish(out, [], True, source, res, place, mode, pack=pack))


# ---------------------------------------------------------------- 入口

def run(obj: dict, *, source_text: str, pdf=None, rule_pages, facts, program_rules, layout_key: str,
        llm_cfg: dict | None = None, should_stop=None, progress=None, cfg: dict | None = None) -> Result:
    """跑这一步（**就地改** `obj`）。永不抛：没成就在 `error` 里说清，`obj` 原样。"""
    from bll.formats.ai_form import _ask
    from bll.formats.sheet_facts import CURVED_MARK
    from bll.rules import program

    res = Result()
    if not isinstance(obj, dict):
        return res
    conf = settings(cfg)
    fill, config_rules, req_rules = split_rules(rule_pages)
    res.rules = [p.title for p in config_rules + req_rules]
    started = time.perf_counter()
    source = str(source_text or "")
    # 扫描件整份直发那条路原文是空的：这一步不挂 PDF，摘句与逐句核都按第一遍抄回的内容（`first_pass_text`）
    blind = not source.strip()
    res.blind = blind
    basis = first_pass_text(obj) if blind else source
    keys = _config_keys(obj, facts)
    if keys and config_rules:
        prompt = _config_prompt(keys, _render(config_rules), _excerpt(basis, _CONFIG_WORDS, conf), blind=blind)
        answer, err = _ask(prompt, cfg=llm_cfg, progress=progress, should_stop=should_stop)
        res.calls += 1
        if err:
            res.error = f"配置那一步没成：{err}"
        else:
            res.ran = True
            _apply_configs(obj, facts, answer.get("configs"), basis, res, program_rules)
    current = str(obj.get("requirements") or "")
    if req_rules and (current.strip() or basis.strip()):
        configs = []
        if facts is not None and getattr(facts, "has_rows", False):
            rows = [dict(r) for r in facts.rows]
            if isinstance(obj.get("configs"), list):
                from bll.formats.sheet_facts import _defaults, apply_config_names

                apply_config_names(rows, obj.get("configs"), context=basis, defaults=_defaults(program_rules, basis))
            configs = list(dict.fromkeys(str(r.get("product_config") or "") for r in rows if r.get("product_config")))
        else:
            configs = list(dict.fromkeys(str(r.get("product_config") or "").replace(CURVED_MARK, "")
                                         for r in obj.get("items") or [] if isinstance(r, dict) and r.get("product_config")))
        # 扫描件：摘给模型的是第一遍抄回的说明段（加工要求原句本来就整段摆在上面，不再摘一遍）
        beside = first_pass_text(obj, requirements=False) if blind else source
        prompt = _req_prompt(current, _render(req_rules), _excerpt(beside, _REQ_WORDS, conf, _REQ_EXTRA_RE),
                             configs, [c for c in _fixed_cores() if c], blind=blind, decided=decided_lines(source))
        answer, err = _ask(prompt, cfg=llm_cfg, progress=progress, should_stop=should_stop)
        res.calls += 1
        if err:
            res.error = " ".join(s for s in (res.error, f"加工要求那一步没成：{err}") if s)
        else:
            # 逐句核、包装那一行认的是去掉了「审单详情里人定的」那一段括号里被否掉的说法的原文（2026-12-12 复核，
            # `handoff.strip_overridden`）：括号里那一句是给模型看哪一句不照抄的，不能反过来给程序当原件写了它的凭据
            from bll.inbox.handoff import strip_overridden

            lines = _assemble_answer(answer, configs, strip_overridden(basis), program_rules, res,
                                     place=str(obj.get("delivery_place") or ""),
                                     mode=str(obj.get("delivery_mode") or ""))
            lines = program.sort_by_process(lines)      # 磨边 → 钢化 → … → 夹层 → 中空，认不出的照旧排后面
            if lines or not current.strip():
                new = "\n".join(lines)
                res.requirements_changed = new.strip() != current.strip()
                obj["requirements"] = new
                res.ran = True
            else:
                res.dropped.append("加工要求整理之后一行都没剩，照第一遍抄回的")
    res.seconds = round(time.perf_counter() - started, 1)
    if res.error:
        print(f"[wording_pass] {res.error}", file=sys.stderr, flush=True)
    return res
