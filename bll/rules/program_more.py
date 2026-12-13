"""程序执行的规则：2026-11-14 加的两种（`program.TYPES` 照这里登记，校验、写正文、执行都在这一份）。

用户 2026-11-14：「把建议的事情做了。定期和我确认哪些东西应该写死。长规则拆小这个事情是一个大工程，现在该做了。」
拆长规则时问过要写死的那几样里，两样是**一家厂自己的写法**，放进「AI 规矩」里的程序规则（每家厂看得见、能改、能关），
不写死在程序里、也不放本厂资料（2026-10-23 用户：放本厂资料「换了一个厂规则换了但这个没法换了」）：

- `config_word`「产品名称的本厂写法」：产品名称里某一种写法，程序照这一条换成本厂的写法。参数
  `find`（原件里的写法）、`replace`（写成）、`where`（`after_thickness` 厚度后面紧跟着的 / `anywhere` 哪里都算）。
  锦绣前程那两条：厚度后面的「C」写「超白」（「6C」写「6mm超白」），「黑色铝条」写「黑铝」。
  只换字、不碰数字（两边都不许带数字，校验拦着），换完照常补 mm、过 `_config_safe` 那道闸。
  执行在 `sheet_facts.canonical_config(words=)`，`program.config_defaults` 把这几条交过去。
- `req_numbering`「加工要求编不编号」：参数 `how`（`none` 不编号 / `number` 按「1、2、3」编号），管哪几种单据看这一条的「版式」。
  锦绣前程：合同不编号（2026-10-16、10-19 用户拍板）。执行在 `ai_form._build` 最后（`numbering`）。订单的编号照旧还有本厂资料
  `contract_wording.order_numbered` 那一处（出表那一步编，2026-10-20）；两处都开着时编号只编一次（已经编着号的不再编）。

1.14.0 及以前的程序不认这两种：「AI 规矩」页签上写「认不出这一种程序规则」，`apply` 照旧跳过，转出来照老样子（模型照规则写）。

2026-11-24 加的第三种（用户拍板「程序规则：前高后宽」——比对组组1 手写清单「1620×6810=7块」没标哪个是高，
「按书写先后前高后宽」原先是发给模型的一条规则，11 遍里 2 遍模型写反）：

- `size_order`「没标宽高的尺寸照书写先后」：参数 `first`（`height` 前一个数是高、后一个是宽 / `width` 前宽后高）。
  原件里只写了两个数、旁边没标宽高的尺寸（手写清单、聊天记录、临时信息里的「〈A〉×〈B〉=〈N〉块」），程序照书写先后摆高宽，
  这一格不再看模型；每家厂自己定先后，关掉这一条就照旧由模型填。表头标明了宽高的（`size_orient.orient`）、
  带着第三个数（厚度）的、图纸那几份里的（图纸文件自己的字、程序从图上整理的清单、「图纸信息」）、
  同一对数原件别处的表上标明了宽高的（`size_orient.labelled_pairs`）不归它。执行在 `size_orient.orient_by_writing`
  （`ai_form.fill_doc_form` 里，两遍各自摆）。1.21.0 及以前的程序不认这一种，照旧由模型填。

2026-11-28 加的第四种（读图回归网第四步「认不出时让模型读这张图的约定、程序照约定读并按公司记住」）：

- `drawing_convention`「图纸的读法」：程序什么都没读出来的图纸，照这家绘图室的写法读（块属性哪个是编号宽高、编号长什么样、
  一条字怎么写着一片）。参数、校验、正文、执行都在 `bll/dwg/conventions.py`，这里只转过去；交规则的是读图那一路
  （`bll/dwg/convention_learn`），不在对话的规则助手的类型目录里（`assistant.catalog` 不摆它）。「AI 规矩」页签里单列一类「读图纸」。
  1.22.0 及以前的程序不认这一种：页签上写「认不出这一种程序规则」，读图照旧。

2026-12-02 加的第五种（手画图转绘 CAD，用户：「以后会有公司需要以其他标准绘制，所以要留一个口子给公司管理」）：

- `drawing_standard`「绘图标准」：一家公司画玻璃加工图的那一份标准（线、字、标注、固定说明、五金预设…），一家一条，
  参数就是整份标准。校验、正文、读取、交一版都在 `bll/dwg/draw/company.py`，这里只转过去；看与改在设置页「绘图标准」，
  不在对话规则助手的类型目录里。「AI 规矩」页签里单列一类「绘图标准」。1.24.0 及以前的程序不认这一种。

2026-12-03 加的第六种（单据格式自助管理，中融上线计划「中融人员可以在软件里随时更换任一种单据的格式文件，也可以新建一种格式」）：

- `doc_template`「出单格式」：一家公司自己的一份单据格式（换掉的原有格式、本厂新建的格式），一个格式一条。参数、校验、正文、
  读取、交一版都在 `bll/formats/company_templates.py`，这里只转过去；看与改在设置页「出单格式」，不在对话规则助手的类型目录里，
  不进体检、不抄给别家。「AI 规矩」页签里单列一类「出单格式」。1.26.0 及以前的程序不认这一种（照旧用随程序发的格式）。
"""

from __future__ import annotations

import re

TYPES = {"config_word": "产品名称的本厂写法", "req_numbering": "加工要求编不编号",
         "size_order": "没标宽高的尺寸照书写先后", "drawing_convention": "图纸的读法",
         "drawing_standard": "绘图标准", "doc_template": "出单格式"}

WHERES = {"after_thickness": "厚度后面", "anywhere": "哪里都算"}
NUMBERINGS = {"none": "不编号", "number": "按「1、2、3」编号"}
SIZE_ORDERS = {"height": "前一个数是高，后一个是宽", "width": "前一个数是宽，后一个是高"}

_DIGIT_RE = re.compile(r"\d")
_BAD_CHARS = set("+＋/／()（）\n")


def validate(type_code: str, params: dict) -> list[str]:
    p = params if isinstance(params, dict) else {}
    if type_code == "config_word":
        find = str(p.get("find") or "").strip()
        replace = str(p.get("replace") or "").strip()
        bad: list[str] = []
        if not find or len(find) > 8:
            bad.append("原件里的写法要有，最多 8 个字")
        if not replace or len(replace) > 8:
            bad.append("本厂的写法要有，最多 8 个字")
        if _DIGIT_RE.search(find) or _DIGIT_RE.search(replace):
            bad.append("这一类只换字，不许带数字（厚度、胶片厚度、中空层的数改不得）")
        if any(ch in _BAD_CHARS for ch in find + replace):
            bad.append("不许带「+」「/」和括号（那是层与层之间的写法）")
        if find and find == replace:
            bad.append("原件里的写法和本厂的写法一样，用不着这一条")
        if str(p.get("where") or "") not in WHERES:
            bad.append("在哪儿只能是：" + "、".join(WHERES.values()))
        return bad
    if type_code == "req_numbering":
        if str(p.get("how") or "") not in NUMBERINGS:
            return ["只能是：" + "、".join(NUMBERINGS.values())]
        return []
    if type_code == "size_order":
        if str(p.get("first") or "") not in SIZE_ORDERS:
            return ["只能是：" + "；".join(SIZE_ORDERS.values())]
        return []
    if type_code == "drawing_convention":
        from bll.dwg import conventions

        return conventions.validate_params(p)
    if type_code == "drawing_standard":
        from bll.dwg.draw import company

        return company.validate_params(p)
    if type_code == "doc_template":
        from bll.formats import company_templates

        return company_templates.validate_params(p)
    return [f"认不出这一种程序规则（{type_code}）"]


def render(type_code: str, params: dict, slug: str = "") -> tuple[str, str]:
    """按参数写出（标题, 正文）——人看到的就是这一句，存进那一版的正文。

    `slug`（2026-12-10 对内 / 对外两份绘图标准）：同一类程序规则按它落的那一条分写法（`drawing_standard` 用）。"""
    p = params or {}
    if type_code == "config_word":
        find = str(p.get("find") or "").strip()
        replace = str(p.get("replace") or "").strip()
        if str(p.get("where") or "") == "after_thickness":
            return (f"产品名称里厚度后面的「{find}」写「{replace}」",
                    f"产品名称里厚度后面紧跟着的「{find}」，程序写成「{replace}」（如「6{find}」写「6mm{replace}」）。")
        return (f"产品名称里的「{find}」写「{replace}」", f"产品名称里的「{find}」，程序写成「{replace}」。")
    if type_code == "req_numbering":
        if str(p.get("how") or "") == "number":
            return ("加工要求按「1、2、3」编号",
                    "加工要求一样一行，程序按「1、2、3」编号；开头的项目名称、膜系、膜面几行不编。管哪几种单据看这一条的「版式」。")
        return ("加工要求不编号", "加工要求一样一行，不编号；模型编了号的，程序把号去掉。管哪几种单据看这一条的「版式」。")
    if type_code == "size_order":
        a, b = ("高度", "宽度") if str(p.get("first") or "") == "height" else ("宽度", "高度")
        return (f"没标宽高的尺寸：前一个数是{a[0]}，后一个是{b[0]}",
                "原件里一个尺寸只写了两个数、旁边没标哪个是宽哪个是高的（手写清单、聊天记录、临时信息里的"
                f"「〈A〉×〈B〉=〈N〉块」这类），程序照书写的先后填：前一个数填{a}，后一个填{b}。"
                "表头或旁边的字标明了宽高的、同一对数原件别处的表上标明了宽高的、带着第三个数（厚度）的、"
                "图纸上的不归这一条。")
    if type_code == "drawing_convention":
        from bll.dwg import conventions

        return conventions.render(p)
    if type_code == "drawing_standard":
        from bll.dwg.draw import company

        return company.render(p, which="out" if slug == company.SLUG_OUT else "in")
    if type_code == "doc_template":
        from bll.formats import company_templates

        return company_templates.render(p)
    return ("", "")


def summary(type_code: str, params: dict) -> str:
    p = params or {}
    if type_code == "config_word":
        where = WHERES.get(str(p.get("where") or ""), str(p.get("where") or ""))
        return f"产品名称 {where}「{str(p.get('find') or '').strip()}」写「{str(p.get('replace') or '').strip()}」"
    if type_code == "req_numbering":
        return "加工要求 " + NUMBERINGS.get(str(p.get("how") or ""), str(p.get("how") or ""))
    if type_code == "size_order":
        return "没标宽高的尺寸 " + SIZE_ORDERS.get(str(p.get("first") or ""), str(p.get("first") or ""))
    if type_code == "drawing_convention":
        from bll.dwg import conventions

        return conventions.summary(p)
    if type_code == "drawing_standard":
        from bll.dwg.draw import company

        return company.summary(p)
    if type_code == "doc_template":
        from bll.formats import company_templates

        return company_templates.summary(p)
    return ""


# ---------------------------------------------------------------- 执行

def config_words(rules) -> list[dict]:
    """这一次挑上的「产品名称的本厂写法」→ `sheet_facts.canonical_config(words=)` 要的 [{find, replace, where}]。
    参数不对的那一条不用（同 `program.apply` 的口径）。"""
    out: list[dict] = []
    for _ref, type_code, params in rules or []:
        if type_code != "config_word" or not isinstance(params, dict) or validate(type_code, params):
            continue
        out.append({"find": str(params["find"]).strip(), "replace": str(params["replace"]).strip(),
                    "where": str(params["where"])})
    return out


def numbering(rules) -> str:
    """这一次挑上的「加工要求编不编号」：`none` / `number`，没有就是空串（照模型写的）。几条打架时以「不编号」为准
    （编错的号比没编号难看）。"""
    hows = {str((params or {}).get("how") or "") for _ref, type_code, params in rules or []
            if type_code == "req_numbering" and isinstance(params, dict) and not validate(type_code, params)}
    if "none" in hows:
        return "none"
    return "number" if "number" in hows else ""


def size_order(rules) -> str:
    """这一次挑上的「没标宽高的尺寸照书写先后」：`height`（前高后宽）/ `width`（前宽后高），没有就是空串（照模型填的）。
    几条说法相反时回空串——程序不在两条规则里替人挑一条。"""
    firsts = {str((params or {}).get("first") or "") for _ref, type_code, params in rules or []
              if type_code == "size_order" and isinstance(params, dict) and not validate(type_code, params)}
    return next(iter(firsts)) if len(firsts) == 1 else ""


#: 加工要求一行开头的编号（「1、」「1.」「（1）」「1)」）；「1.52PVB…」这种小数不是编号
_LEAD_NO_RE = re.compile(r"^(\s*)(?:\d{1,2}\s*(?:[、,，]|[.．](?!\d))|[（(]\d{1,2}[)）]|\d{1,2}[)）])\s*")


def apply_numbering(requirements: str, how: str) -> str:
    """照 `how` 去掉或加上加工要求每一行开头的编号。`none`：去掉（「下单信息」那一块、空行不动）；`number`：
    照 `exports_piece_sheet.number_requirement_lines`（已经编着号的不再编）。别的一个字不动。"""
    text = str(requirements or "")
    if how == "none":
        return "\n".join(_LEAD_NO_RE.sub(r"\1", ln) for ln in text.splitlines())
    if how == "number":
        from bll.exports_piece_sheet import number_requirement_lines

        return number_requirement_lines(text)
    return text


def _word_re(word: dict) -> re.Pattern:
    find = re.escape(word["find"])
    flags = re.I if word["find"].isascii() else 0
    if word["where"] == "after_thickness":
        tail = r"(?![A-Za-z])" if word["find"].isascii() else ""
        return re.compile(r"(?<![\d.A-Za-z])(\d+(?:\.\d+)?\s*(?:mm|MM|㎜|毫米|厘)?)\s*" + find + tail, flags)
    return re.compile(find, flags)


def apply_words(text: str, words) -> str:
    """产品名称照本厂写法换字（`config_words` 给的那几条）。只换字，数字一个不动。"""
    out = str(text or "")
    for w in words or []:
        if not isinstance(w, dict) or not w.get("find") or not w.get("replace"):
            continue
        rx = _word_re(w)
        if w.get("where") == "after_thickness":
            out = rx.sub(lambda m: m.group(1) + w["replace"], out)
        else:
            out = rx.sub(w["replace"], out)
    return out
