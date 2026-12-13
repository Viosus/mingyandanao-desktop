"""已制合同上的产品名称写成 ERP 产品名的写法再去对（2026-12-13）。

由来
----
用户 2026-12-13：「在已制合同录入erp的时候系统并没有把产品名称自动翻译成正确录入格式」。查下来 `order_push.make_plan`
除了旗滨的产品结构代号（`terms.erp_name`，2026-12-08）之外，已制合同上怎么写就拿什么去对 ERP 产品清单——员工照客户的写法
开的合同（「12+12Ar+12超白钢化中空」「8钢」「12双银LOW-E钢化+12Ar+12钢化（全超白）」）一个都对不上，窗里产品那一格空着，
「新建产品」也拿这一串原样去拼。

ERP 产品名的写法就是转合同时产品名称那一套（`match.py` 文件头：「ERP 产品名的写法与我们转出的产品名称同一套」）：
「厚度mm + 颜色 + 镀膜 + 弯 + 钢化程度 + 均质」一片一片用「+」连、中空层「12Ar暖边(结)」、胶片「1.52PVB(透明)」。
所以这里**不另写一份改写规则**（铁律 14 ①②）：就是整理页转合同那一份 `sheet_facts.canonical_config` + `source_marks`，
本厂缺省（钢化程度、胶片颜色、玻璃颜色）与「产品名称的本厂写法」（厚度后面的「C」写「超白」、「黑色铝条」写「黑铝」）
都照这家厂「AI 规矩」里那几条程序规则（`program.config_defaults`），术语库认得出的代号与膜系号照 `terms` 写。

口径
----
- **原写法对得上就用原写法**：ERP 产品清单里有一字对得上的（归一之后），或人挑过、记住了的，照旧用原写法——改写只给对不上的。
- **改写只是换写法，数字、层数、片的先后一个不动**；有一层认不出（「6C…」这类各家记法、「125R」、别家的产品代号）就整串不改写，
  除非改出来那一串 ERP 里一字有。
- 照合同加工要求**添了字**的那一份（`source_marks`：原件写了结构胶、透明 PVB、暖边，中空层 / 胶片后面补「(结)」「(透明)」「暖边」）
  只在 ERP 里一字有这个产品时才用；对不上时用只换写法的那一份（员工在产品名称里没写的，没有 ERP 里的产品撑着就不替他添）。
  改出来对上了就用对上的那一个；对不上照旧摆候选、「新建产品」拿只换写法的那一串去拼。
- 原写法留在待录入单那一行的 `code`（录单窗「合同上的产品」那一列摆它、返利照它记），改写过的在 `product`。
- 规则只读本机快照（`sources.load_pages(None)`，同报价的 `size_order`），不连库；取不到就只照通用的那几样写（补 mm、「钢」写「钢化」…）。
- 纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

_log = logging.getLogger(__name__)


def program_rules() -> list:
    """这家厂「AI 规矩」里转合同用的程序规则（`[(编号, 类型, 参数)]`，`assemble.program_rules_for`）；取不到回 []。不抛。"""
    try:
        from bll.knowledge.assemble import Context, program_rules_for
        from bll.knowledge.sources import current_owner_name, load_pages

        owner = current_owner_name()
        pages, _status = load_pages(None, owner=owner)
        return program_rules_for(pages, Context(feature="format", layout="contract", owner=owner), owner)
    except Exception:  # noqa: BLE001 - 取不到规则就只照通用的那几样写，不拦录 ERP
        _log.warning("录 ERP 改写产品名称：本厂规则取不到", exc_info=True)
        return []


@dataclass
class Spelled:
    """`spelled` 交回的：`plain` 只换写法（补 mm、颜色、钢化程度、本厂写法）；`marked` 再照合同上的加工要求添了「(结)」「(透明)」
    「暖边」的那一份（和 `plain` 一样就是没添）；`notes` 按本厂缺省补了什么；`readable` 每一层都认得出。"""
    plain: str
    marked: str
    notes: list = field(default_factory=list)
    readable: bool = True


def spelled(raw: str, context: str = "", rules=None) -> Spelled:
    """`raw` 写成 ERP 产品名的写法（见 `Spelled`）。`context`：这一单合同上的加工要求（原件说了「结构胶」「透明 PVB」「不钢化」
    「普白」这类，补不补照它）；`rules`：`program_rules()` 交回的那一份（几行共用，不给就现取）。

    用哪一份由调用方定（`order_push._Namer`）：`marked` 添的是合同加工要求里的东西、员工在产品名称里没写的，只在 ERP 里一字有这个
    产品时才用；对不上时用只换写法的 `plain`——添字的那一份没有 ERP 里的产品撑着，就是替员工改了配置。"""
    text = str(raw or "").strip()
    if not text:
        return Spelled(text, text, [], False)
    from bll.formats.sheet_facts import (_defaults, _words_for, canonical_config, category_note, letters_known,
                                         source_marks)

    defaults = _defaults(program_rules() if rules is None else rules, context)
    unread: list = []
    got, notes = canonical_config(text, context, temper=defaults.get("temper", ""),
                                  film_color=defaults.get("film_color", ""),
                                  glass_color=defaults.get("glass_color", ""),
                                  words=_words_for(defaults, text), spell=defaults.get("spell"), unread=unread)
    plain = str(got or "").strip() or text
    # 「…+6中空钢化玻璃（色号：灰）」后面括着的那句说的是整块玻璃（2026-12-13 统一拆层器认了倒序的品种字样）：
    # 整理照留在产品名称末尾，ERP 的产品名里没有这句，对产品之前拿掉
    note = category_note(text)
    if note and plain.endswith(note):
        plain = plain[:-len(note)].rstrip()
    marked = str(source_marks(plain, context)[0] or "").strip() or plain
    return Spelled(plain, marked, list(notes), not unread and letters_known(plain))
