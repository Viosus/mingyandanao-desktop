"""跑两遍比一比：同一份原件让模型填两遍，两遍不一样的那几格交给缺漏确认窗问人（2026-10-23）。

用户先问「我现在的架构其实不是转合同功能最好的架构，其中克服不了很多 ai 的物理限制，是否要改成新架构」，
答复是不重写、建议加这一步；用户拍板「现在做」：「同一份原件让模型填两遍，两遍不一样的那几格交给缺漏确认窗问人；
做完用比对组十组真跑一遍看能拦下几处」。

为什么管用：真跑同一份原件三遍三个样（2026-10-19 组6、10-23 那一轮十组各两遍），错的那几格往往就是两遍不一样的那几格
（宽高写反、单价漏抄、需方填成聊天里的人、旧单据上的定金）；两遍都一样的错这一步拦不住，那一类照旧靠规则与程序闸门。

分工（铁律 1）：模型只是多填一遍；比哪几格、算不算不一样、问不问，全由这里的确定性判据定，不让模型自评。
**不一样的那一格清空、不挑一个印上去**（铁律 3：预填一个猜的值，人一路回车就把它印进要签章的单据）；
两遍各自给的值摆成确认窗那一格的下拉选项（数据），人挑一个、自己写、或者留空（留空就空着）。
比之前两遍各自先悄悄过一遍落地前核对（`form_check`，`ai_form._gate_quietly`），比的是核对之后还留着的：
一遍写的被核对清掉、另一遍留下的那个直接用（被清掉的本来就印不上去，问人只是多一问）；两遍都被清掉不算不一样；
两遍都留下了、不一样的数字格只有一个在原文里找得到就用它。

比的是什么：
- 抬头那几格 = 空白原版上的空（`template_blanks`，加工要求那一整段除外：两遍措辞必然不同，写法另有整理那一步）
  + 提货方式、项目名称、预付定金；
- 逐片明细：宽×高（并成一问，写反了就是这一问）、数量、单价、编号、产品名称（只比数字骨架与几个改了就是另一种玻璃的字，
  `config_words`，写法上的出入不算）。行按编号配对，两遍行数一样、编号大多对得上时按行号配；
  只在一遍里有的行（漏了一行或多了一行）不问——确认窗只能问一格一值——只记进回执。
- 逐片明细由程序直接从 Excel 读的那一支（`sheet_facts`）不比明细（两遍都是空的）。

清空之后程序那几道确定性的补法照常跑（开单当天、工期推交期、原件里唯一的定金、一口价补单价、图纸尺寸）：
最后单据上这一格有了值的就不问。人答完之后 `ai_form.rebuild` 拿填表那一份重跑一遍 `_build`
（面积、金额、合计、定金余款跟着重算）。

不上屏、不说 AI 怎么干的活（2026-10-15）：只在确认窗里多几问；做了什么只进回执（`转格式记录.log` 的「跑两遍」）。
**合议**（2026-10-24 用户：「为什么kimi和千问不是合作关系？两次跑完应该两者需要统一意见」，`twice_vote.py`）：
比完、清空之前，不一样又没直接定掉的那几格交给两个模型各看一次对方的答案再挑一次、逐字抄一段原文当依据；
两边挑的一样、依据程序核得上才用（或两边都说原文没有、空着），别的照旧问人。

**第二遍换一个模型**（2026-10-24 用户「正式换成kimi吧」，`second_model`，缺省 kimi-k3；备选 `second_model_fallback` 缺省空。
10-24 晚曾改成 kimi/kimi-k3.1-pro-highspeed，10-25 对比之后用户「回退到 k3，先不用 k3.1」）：第二遍填表、第二遍看图抄字、
合议的第二边都用它，只换模型名（百炼上调，数据口径同 `config/llm.example.yaml` 头部那一块）。为什么：千问填两遍常犯一模一样的错
（组1 宽高全反、组3「肖文」当需方），两遍比不出来；比对组九组各三遍，千问 + kimi 印错 6 → 2、问人 25 → 6。
按先后试（`second_models`）：第一个没开通（百炼回 400「product is not activated」——2026-10-24 探过这个 key 调 `kimi/` 那一族
一律这样，要在百炼控制台开通；`mark_unavailable` 记下本次运行里不再撞）、没有、或这一次没成就试备选；三处退回第一遍的模型：
那一段不是百炼；整份 PDF 直发（kimi 不收 file 段，实测 400）；备选也没成（报错、截断、没按格式回答），
照第一遍的模型重跑那一遍，回执记「第二个模型没成」——没得比比慢一点糟。

规则学习的试转（`drafts.in_trial`）不跑：那条比的是规则的效果，清掉的格子会被当成规则缺了什么。
参数在 `formats.yaml` 的 `twice` 段，代码层同缺省（升级机器读不到新增配置段那个坑）。
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field

#: 确认窗里「两遍不一样、又不是空白原版上那一格」的键前缀（模板上的键都是英文小写，撞不上；
#: 同 `ai_form.PROGRAM_ASK`）。后面接 `deposit` / `delivery_mode` / `project_name` / `items.<行>.<格>`
TWICE_ASK = "twice:"

DEFAULTS = {
    "enabled": True,
    # 2026-11-13 用户「让其他转 excel 功能与转 excel-合同的工作流一致」：订货明细（detail）与「其他」（other）也跑两遍。
    # 「其他」那张空白表真用哪个版式的规矩由人放表后的小窗定（`custom_form.fill_blank_form(kind=)`），这里认的是它报的版式
    # （没报 = "other"）。
    "layouts": ["contract", "contract_flat", "order", "statement", "statement_plain", "big_contract",
                "detail", "other"],
    "compare_items": True,
    "compare_configs": True,
    # 产品名称里改了就是另一种玻璃的几个字：每一项里用「/」分开的算同一个（写成哪一个都一样）
    "config_words": ["超白", "半钢", "均质", "夹胶/夹层/PVB/SGP", "Low-E/LowE/LOW-E/镀膜", "单银", "双银", "三银",
                     "弯", "Ar/氩"],
    # 编号按行号配对的门槛：两遍行数一样、而且这么多行编号一样
    "index_pair_ratio": 0.8,
    # 合议（`twice_vote`，2026-10-24）：两遍不一样的格，两个模型各看一次对方的答案再定；一次最多合议几格
    "vote": True,
    "vote_max_cells": 40,
    # 第二遍（填表、看图抄字、合议的第二边）用哪个模型（2026-10-24 用户「正式换成kimi吧」）：百炼上的 kimi-k3，只换模型名、
    # base_url 与 key 照 llm.yaml；那一段不是百炼（DeepSeek 直连）就照第一遍的模型。留空 = 两遍同一个模型。
    # 10-24 晚曾按用户「全换成 kimi/kimi-k3.1-pro-highspeed」改成 k3.1，10-25 对比之后用户「回退到 k3，先不用 k3.1」：
    # k3.1 准确度与 qwen 持平、单次调用中位 97.6 秒对 kimi-k3 的十几秒，第二遍要等它、每份合同拖到一两百秒（代码地图 02 末节）
    "second_model": "kimi-k3",
    # 上面那个没开通（百炼回「product is not activated」）、没有、或这一次没成时退到它；它再没成照第一遍的模型。
    # 留空 = 不退、直接照第一遍的
    "second_model_fallback": "",
}

#: 本次运行里探出来「用不了」的模型名（模型服务说没开通、没有这个模型）：`second_models` 跳过它们，别每次转换都白撞一下。
#: 只记在内存里——管理员开通了，重开程序就用上
_UNAVAILABLE: set[str] = set()

#: 第二个模型只在百炼上有（判主机，同 `bll/ai/web_tools.SEARCH_HOST`）
SECOND_MODEL_HOST = "dashscope.aliyuncs.com"

#: 抬头之外要比的几格（模板上不是空、渲染那边要用的）
EXTRA_KEYS = {"delivery_mode": "提货方式", "project_name": "项目名称", "deposit": "预付定金"}
#: 逐片明细比的几格 → 确认窗里的叫法
ITEM_FIELDS = {"size": "高×宽（mm）", "qty": "数量", "unit_price": "单价", "glass_no": "编号",
               "product_config": "产品名称"}
_NUMBER_KEYS = {"deposit"}
#: 提货方式翻成的词 → 合同上印的那几个字
_MODE_SHOWN = {"乙方送货": "代办运输", "甲方自提": "自提"}


def settings(cfg: dict | None = None) -> dict:
    """`formats.yaml` 的 `twice` 段逐项覆盖缺省（铁律 4）。"""
    if cfg is None or "twice" not in (cfg or {}):
        try:
            from bll.config import load_formats_config

            cfg = load_formats_config() or {}
        except Exception:  # noqa: BLE001
            cfg = {}
    got = (cfg or {}).get("twice") if isinstance(cfg, dict) else None
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    if isinstance(got, dict):
        for key, value in got.items():
            if key in out and value is not None:
                out[key] = value
    return out


def second_models(llm_cfg: dict | None = None, *, vision: bool = False, cfg: dict | None = None) -> list[str]:
    """第二遍按先后试的模型名：`second_model`，它没开通 / 没成再 `second_model_fallback`（缺省 kimi-k3、备选空）；
    本次运行里已经探出来用不了的（`mark_unavailable`）不列。空列表 = 照第一遍的模型。

    只在要用的那一段（看图抄字是 vision 段、别的是 text 段）的 base_url 是百炼时才给：模型名只能在同一家里换
    （`llm_client.chat` 的 `model` 只覆盖模型名），DeepSeek 直连没有 kimi。整份 PDF 直发那一支调用方不用它：
    kimi 不收 file 段（2026-10-24 实测百炼回 400「Supported values are: 'text','image_url','video_url' and 'video'」）。"""
    conf = settings(cfg)
    names: list[str] = []
    for key in ("second_model", "second_model_fallback"):
        name = str(conf.get(key) or "").strip()
        if name and name not in names and name not in _UNAVAILABLE:
            names.append(name)
    if not names:
        return []
    try:
        if llm_cfg is None:
            from bll.ai.llm_client import load_llm_config

            llm_cfg = load_llm_config()
        seg = (llm_cfg or {}).get("vision" if vision else "text") or {}   # 同 `llm_client._pick_backend`
        from urllib.parse import urlparse

        host = (urlparse(str(seg.get("base_url") or "")).hostname or "").lower()
    except Exception:  # noqa: BLE001 - 读不出配置就照第一遍的模型
        return []
    if host == SECOND_MODEL_HOST or host.endswith("." + SECOND_MODEL_HOST):
        return names
    return []


def second_model(llm_cfg: dict | None = None, *, vision: bool = False, cfg: dict | None = None) -> str:
    """第二遍先试的那个模型名（`second_models` 的第一个）；空串 = 照第一遍的模型。"""
    names = second_models(llm_cfg, vision=vision, cfg=cfg)
    return names[0] if names else ""


def mark_unavailable(model: str, why: str) -> bool:
    """模型服务说这个模型没开通 / 没有（`llm_client.MODEL_NOT_ACTIVATED` / `MODEL_NOT_FOUND` 那两句）就记下来，
    本次运行里 `second_models` 不再列它；回记没记。别的失败（限流、超时、截断、没按格式回答）不记——那是一时的。"""
    from bll.ai.llm_client import MODEL_NOT_ACTIVATED, MODEL_NOT_FOUND

    model = str(model or "").strip()
    text = str(why or "")
    if model and (MODEL_NOT_ACTIVATED in text or MODEL_NOT_FOUND in text):
        _UNAVAILABLE.add(model)
        return True
    return False


def reset_unavailable() -> None:
    """清掉本次运行里记的「用不了」（测试用；管理员开通了也可以重开程序）。"""
    _UNAVAILABLE.clear()


def enabled_for(layout_key: str, cfg: dict | None = None) -> bool:
    """这一种单据跑不跑两遍。试转不跑（见文件头）。"""
    try:
        from bll.rules.drafts import in_trial

        if in_trial():
            return False
    except Exception:  # noqa: BLE001
        pass
    conf = settings(cfg)
    from bll.knowledge.model import layout_listed

    return conf.get("enabled") is True and layout_listed(layout_key, conf.get("layouts") or [])


# ---------------------------------------------------------------- 结果


@dataclass
class Cell:
    """两遍不一样的一格。`path`：顶层键名，或 `items.<行>.<格>`（行 = 第一遍的行号）。"""

    path: str
    label: str
    choices: list = field(default_factory=list)
    #: 两遍里只有这一个值在原文里找得到：直接用它，不问
    take: object = None
    row: int = -1
    no: str = ""        # 这一行的编号（第一遍的，归一过）
    occ: int = 0        # 同一个编号的第几行
    item_field: str = ""
    #: 合议两边都说原文没有（`twice_vote`）：空白原版上的那一格照问、不摆下拉；别的格照旧问、照旧摆
    #: （不问就是悄悄丢掉一遍写了、核对也留下了的值——电动门的提货方式就这么丢过）
    agreed_blank: bool = False

    @property
    def is_item(self) -> bool:
        return self.row >= 0


@dataclass
class Result:
    ran: bool = False
    why: str = ""
    compared: int = 0
    cells: list = field(default_factory=list)
    rows_a: int = 0
    rows_b: int = 0
    unmatched: int = 0
    #: 最后还要问人的几格（键, 表上的叫法）与每一格的选项；`ai_form._build` 之后由 `asks_after_build` 填
    asks: list = field(default_factory=list)
    choices: dict = field(default_factory=dict)
    #: 合议的回执（`twice_vote.Report.receipt`）；没合议是 None
    vote: dict | None = None
    #: 第二遍实际用的模型（空串 = 与第一遍同一个）；第二个模型没成、照第一遍的模型重跑了的记 `model_b_fallback`
    model_b: str = ""
    model_b_fallback: str = ""
    #: 两遍里只在一遍有的行（2026-12-04 用户「所有对不上的不确定的都要问人」——原先只记个数进回执，第一遍多读的照印、
    #: 第二遍多读的丢掉，人看不到）：`only_a` = 只在第一遍（印出去的那一份）有的 [(第一遍的行号, 编号, 同编号第几行, 叫法)]，
    #: `add_rows` = 只在第二遍有的那几行（过了落地前核对的那一份）。`asks_after_build` 摆成「列上 / 不列」两项问人，
    #: 人留空照原样（第一遍有的照印、第二遍有的不加）；答了由 `ai_form.rebuild` 去掉 / 加上那一行
    only_a: list = field(default_factory=list)
    add_rows: list = field(default_factory=list)
    add_labels: list = field(default_factory=list)

    def taken(self) -> int:
        return sum(1 for c in self.cells if c.take is not None)

    def protected(self) -> set[str]:
        """清掉的那几格：复查那一步改不回（同 `ctx.notes_cells` 的写法）。按记号重新分组那一步不受它挡
        （2026-10-24）：那一步是程序按原文的记号与报价定的，填上了的格就不再问。"""
        out: set[str] = set()
        for c in self.cells:
            if c.take is not None:
                continue
            if not c.is_item:
                out.add(c.path)
            elif c.item_field == "size":
                out.update({f"items[{c.row}].height_mm", f"items[{c.row}].width_mm"})
            else:
                out.add(f"items[{c.row}].{c.item_field}")
        return out

    def receipt(self) -> dict:
        """回执那一段（只记格名与个数，不记值——原件是客户的单据）。"""
        return {
            "跑了吗": self.ran,
            "没跑的原因": self.why,
            "比了几格": self.compared,
            "不一样的格": [c.path for c in self.cells],
            "按原文直接用的": self.taken(),
            "问人的格": [k for k, _label in self.asks],
            "两遍行数": [self.rows_a, self.rows_b],
            "没配上的行": self.unmatched,
            "合议": self.vote,
            "第二遍的模型": self.model_b,
            "第二个模型没成": self.model_b_fallback,
            "只在一遍有的行": [len(self.only_a), len(self.add_rows)],
        }


# ---------------------------------------------------------------- 比


def _plain(value) -> str:
    from bll.formats.ai_form import _s

    return _s(value)


#: 比抬头那几格时不算数的字：空白与标点（电话「0532-1234567」与「05321234567」是同一个号）
_NOISE = re.compile(r"[\s\-—–_.,，。、:：;；()（）【】\[\]「」\"'“”]+")


def _key(text: str) -> str:
    return _NOISE.sub("", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def _number(value):
    from bll.formats.ai_form import _num

    return _num(value)


def _fmt(value) -> str:
    from bll.formats.ai_form import _fmt as fmt

    return fmt(value)


def _same_number(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=0.005)


def _in_source(value, source_text: str) -> bool:
    from bll.formats.ai_convert import num_in_text

    return num_in_text(_fmt(value), source_text)


def config_skeleton(text: str, words) -> tuple:
    """产品名称的骨架：里面的数字（按出现的先后）+ 改了就是另一种玻璃的那几个字（一组只记一个）。

    先过 `glass_name.layer_text`：层与层之间写「-」还是「+」、「low-e」抄成「low*e」不算两遍不一样（2026-10-24 订单组1：
    同一张图两次抄成「8low*e+8夹胶-12Ar-12…」「8low-e-8夹胶-12Ar+12…」，原先因为少认出一个「Low-E」被当成两种玻璃去问人）。
    """
    from bll.quote_core.glass_name import layer_text

    plain = unicodedata.normalize("NFKC", layer_text(str(text or ""))).casefold()
    nums = tuple(float(n) for n in re.findall(r"\d+(?:\.\d+)?", plain))
    marks = set()
    for entry in words or ():
        names = [w.strip() for w in str(entry).split("/") if w.strip()]
        if any(unicodedata.normalize("NFKC", w).casefold() in plain for w in names):
            marks.add(names[0])
    return nums, frozenset(marks)


def _scalar(key: str, value):
    """一格抬头的值 → (比的键, 摆给人看的写法)。空的回 ("", "")。"""
    from bll.formats.ai_form import _date, _delivery_mode

    if key in _NUMBER_KEYS:
        n = _number(value)
        return ("", "") if n is None else (f"{float(n):.2f}", _fmt(n))
    text = _plain(value)
    if key == "delivery_mode":
        mode = _delivery_mode(text)
        # 比的是翻成的那个词；摆给人看的是合同上印的那两个字（人挑了之后 `_delivery_mode` 照样认得）
        return ("", "") if not mode else (mode, _MODE_SHOWN.get(mode, mode))
    if key.endswith("_date"):
        text = _date(value)
    return ("", "") if not text else (_key(text), text)


def _norm_no(no) -> str:
    """按编号对行用的那一截：去掉编号后面的记号（「/异形/3孔」「；飞边」，`glass_no_marks.base_of`，编号本身带的斜杠照留）、
    第二行起（弯钢半径）不算。"""
    from bll.dwg.features import norm_no
    from bll.formats.glass_no_marks import base_of

    text = _plain(no)
    return norm_no(base_of(text)) if text else ""


def _rows(obj) -> list[tuple[int, dict]]:
    return [(i, r) for i, r in enumerate((obj or {}).get("items") or []) if isinstance(r, dict)]


def _pair_rows(rows_a, rows_b, ratio: float) -> tuple[list, int]:
    """两遍的行怎么配对。回 ([(第一遍的 (行号, 行), 第二遍的 (行号, 行), 同编号的第几行)], 没配上的行数)。"""
    if rows_a and len(rows_a) == len(rows_b):
        same = sum(1 for (_i, a), (_j, b) in zip(rows_a, rows_b) if _norm_no(a.get("glass_no")) == _norm_no(b.get("glass_no")))
        if same >= ratio * len(rows_a):
            seen: dict = {}
            pairs = []
            for ra, rb in zip(rows_a, rows_b):
                no = _norm_no(ra[1].get("glass_no"))
                occ = seen.get(no, 0)
                seen[no] = occ + 1
                pairs.append((ra, rb, occ))
            return pairs, 0
    groups_a: dict = {}
    groups_b: dict = {}
    for i, a in rows_a:
        groups_a.setdefault(_norm_no(a.get("glass_no")), []).append((i, a))
    for j, b in rows_b:
        groups_b.setdefault(_norm_no(b.get("glass_no")), []).append((j, b))
    pairs = []
    unmatched = 0
    for no, got in groups_a.items():
        other = groups_b.get(no, [])
        if no and len(got) == len(other):
            pairs.extend((ra, rb, occ) for occ, (ra, rb) in enumerate(zip(got, other)))
        else:
            unmatched += len(got)
    for no, other in groups_b.items():
        if not no or len(groups_a.get(no, [])) != len(other):
            unmatched += len(other)
    return pairs, unmatched


#: 两遍里只在一遍有的那一行，确认窗里那一问的两项（`asks_after_build` 摆、`ai_form.rebuild` 认开头那个字）
ROW_KEEP = "列上（只有一遍读出了这一行）"
ROW_SKIP = "不列"


def row_label(row: dict, where: str) -> str:
    """「BL-01（1500×2000，2 片）这一行」：只有一遍读出的那一行在确认窗里的叫法。"""
    h, w, q = _number(row.get("height_mm")), _number(row.get("width_mm")), _number(row.get("qty"))
    size = f"{_fmt(h)}×{_fmt(w)}" if h is not None and w is not None else ""
    bits = "，".join(x for x in (size, f"{_fmt(q)} 片" if q is not None else "") if x)
    return f"{where}（{bits}）这一行" if bits else f"{where} 这一行"


def _leftovers(rows_a, rows_b, pairs) -> tuple[list, list]:
    """配不上的那几行里，真是只在一遍有的：编号、高、宽、数量都一样的先配掉（同编号的行数不一样、整组没配上的，
    其实大半是同一片）。回 (只在第一遍的 [(行号, 行)], 只在第二遍的 [(行号, 行)])。"""
    used_a = {ra[0] for ra, _rb, _occ in pairs}
    used_b = {rb[0] for _ra, rb, _occ in pairs}

    def sig(row):
        nums = [_number(row.get(k)) for k in ("height_mm", "width_mm", "qty")]
        return (_norm_no(row.get("glass_no")),) + tuple(None if n is None else round(float(n), 2) for n in nums)

    left_b = [(j, rb) for j, rb in rows_b if j not in used_b]
    only_a = []
    for i, ra in rows_a:
        if i in used_a:
            continue
        hit = next((k for k, (_j, rb) in enumerate(left_b) if sig(rb) == sig(ra)), None)
        if hit is None:
            only_a.append((i, ra))
        else:
            left_b.pop(hit)
    return only_a, left_b


def _decide(raw_a, raw_b, kept_a, kept_b, *, same, shown, backed=None):
    """一格两遍怎么办。`raw_*`：两遍各自交回的值（None = 没写）；`kept_*`：过了落地前核对之后还在的（None = 被清掉或本来没写）；
    `same(x, y)`：两个值算不算一样；`shown(x)`：摆给人看的写法；`backed(x)`：这个值在原文里找得到吗（数字格才给）。

    回 None = 不算不一样（两遍留下的一样，包括都被核对清掉）；否则回 (下拉选项, 直接用的值或 None)：
    - 只有一遍留下了值、另一遍写了却被核对清掉 → 直接用留下的（被清掉的那个本来就印不上去）；
    - 只有一遍留下了值、另一遍本来就没写 → 问人，选项就那一个；
    - 两遍都留下了、不一样 → 数字格只有一个在原文里找得到就用它，不然两个都摆、问人。"""
    if kept_a is None and kept_b is None:
        return None
    if kept_a is not None and kept_b is not None and same(kept_a, kept_b):
        return None
    if kept_a is None or kept_b is None:
        lone = kept_a if kept_a is not None else kept_b
        dropped_raw = raw_b if kept_a is not None else raw_a
        return [shown(lone)], (shown(lone) if dropped_raw is not None else None)
    choices = [shown(kept_a), shown(kept_b)]
    if backed is not None:
        hit = [v for v in (kept_a, kept_b) if backed(v)]
        if len(hit) == 1:
            return [shown(hit[0])], shown(hit[0])
        if hit:
            choices = [shown(v) for v in hit]
    return choices, None


def compare(a: dict, b: dict, *, header: dict, source_text: str = "", items: bool = True,
            cfg: dict | None = None, a_kept: dict | None = None, b_kept: dict | None = None) -> Result:
    """两遍各自交回的 JSON（都已去掉格子里的手写记号）比一遍。`header`：要比的抬头格 → 表上的叫法。
    `a_kept` / `b_kept`：两遍各自过了落地前核对之后的那一份（行的先后不变）；不给就当没被清掉什么。

    纯函数，不改传进来的任何一份。"""
    conf = settings(cfg)
    res = Result(ran=True)
    if not isinstance(a, dict) or not isinstance(b, dict):
        res.ran, res.why = False, "有一遍没交回 JSON"
        return res
    ga = a_kept if isinstance(a_kept, dict) else a
    gb = b_kept if isinstance(b_kept, dict) else b
    src = str(source_text or "")
    in_src = (lambda v: _in_source(v, src)) if src.strip() else None
    for key, label in header.items():
        res.compared += 1

        def val(d, key=key):
            k, shown_value = _scalar(key, d.get(key))
            return (k, shown_value) if k else None

        number = key in _NUMBER_KEYS
        got = _decide(val(a), val(b), val(ga), val(gb), same=lambda x, y: x[0] == y[0], shown=lambda x: x[1],
                      backed=(lambda x: in_src(x[1])) if number and in_src is not None else None)
        if got is not None:
            res.cells.append(Cell(path=key, label=label, choices=_dedupe(got[0]), take=got[1]))
    if not items or conf.get("compare_items") is False:
        return res
    rows_a, rows_b = _rows(a), _rows(b)
    kept_rows_a = (ga.get("items") or []) if isinstance(ga.get("items"), list) else []
    kept_rows_b = (gb.get("items") or []) if isinstance(gb.get("items"), list) else []
    res.rows_a, res.rows_b = len(rows_a), len(rows_b)
    pairs, res.unmatched = _pair_rows(rows_a, rows_b, float(conf.get("index_pair_ratio") or 0.8))
    words = conf.get("config_words") or ()

    def kept_row(rows, idx):
        row = rows[idx] if 0 <= idx < len(rows) else None
        return row if isinstance(row, dict) else {}

    if res.unmatched:
        # 只在一遍有的行（2026-12-04）：记下来，`asks_after_build` 问人（原先只记个数）
        only_a, only_b = _leftovers(rows_a, rows_b, pairs)
        for i, ra in only_a:
            no = _norm_no(ra.get("glass_no"))
            occ = sum(1 for k, r in rows_a if k < i and _norm_no(r.get("glass_no")) == no)
            res.only_a.append((i, no, occ, row_label(ra, _plain(ra.get("glass_no")) or f"第 {i + 1} 行")))
        for j, rb in only_b:
            row = dict(kept_row(kept_rows_b, j) or rb)
            row.pop("_cleared", None)
            res.add_rows.append(row)
            res.add_labels.append(row_label(rb, _plain(rb.get("glass_no")) or f"第二遍第 {j + 1} 行"))

    for (i, ra), (j, rb), occ in pairs:
        ka, kb = kept_row(kept_rows_a, i), kept_row(kept_rows_b, j)
        no = _norm_no(ra.get("glass_no"))
        shown_no = _plain(ra.get("glass_no")) or _plain(rb.get("glass_no"))
        where = shown_no if shown_no else f"第 {i + 1} 行"

        def put(item_field, got, *, i=i, no=no, occ=occ, where=where):
            if got is None:
                return
            res.cells.append(Cell(path=f"items.{i}.{item_field}", label=f"{where} {ITEM_FIELDS[item_field]}",
                                  choices=_dedupe(got[0]), take=got[1], row=i, no=no, occ=occ,
                                  item_field=item_field))

        def size(row):
            h, w = _number(row.get("height_mm")), _number(row.get("width_mm"))
            return (h, w) if h is not None and w is not None else None

        # 宽×高并成一问：写反了就是这一问
        res.compared += 1
        put("size", _decide(size(ra), size(rb), size(ka), size(kb),
                            same=lambda x, y: _same_number(x[0], y[0]) and _same_number(x[1], y[1]),
                            shown=lambda x: f"{_fmt(x[0])}×{_fmt(x[1])}",
                            backed=(lambda x: in_src(x[0]) and in_src(x[1])) if in_src is not None else None))
        for item_field in ("qty", "unit_price"):
            res.compared += 1
            put(item_field, _decide(_number(ra.get(item_field)), _number(rb.get(item_field)),
                                    _number(ka.get(item_field)), _number(kb.get(item_field)),
                                    same=_same_number, shown=_fmt, backed=in_src))

        def text(row, item_field):
            value = _plain(row.get(item_field))
            return value or None

        res.compared += 1
        put("glass_no", _decide(text(ra, "glass_no"), text(rb, "glass_no"), text(ka, "glass_no"), text(kb, "glass_no"),
                                same=lambda x, y: _norm_no(x) == _norm_no(y), shown=str))
        if conf.get("compare_configs") is not False:
            res.compared += 1
            put("product_config", _decide(text(ra, "product_config"), text(rb, "product_config"),
                                          text(ka, "product_config"), text(kb, "product_config"),
                                          same=lambda x, y: config_skeleton(x, words) == config_skeleton(y, words),
                                          shown=str))
    return res


def _dedupe(values) -> list:
    out: list = []
    for v in values:
        if v and v not in out:
            out.append(v)
    return out


# ---------------------------------------------------------------- 清空 / 直接用


def _parse_size(text: str):
    nums = re.findall(r"\d+(?:\.\d+)?", unicodedata.normalize("NFKC", str(text or "")))
    if len(nums) != 2:
        return None
    return float(nums[0]), float(nums[1])


def set_cell(obj: dict, path: str, value) -> bool:
    """把一格写进填表那一份 JSON（`value` 为 None = 清空）。行号是那一份里的行号。写成了回 True。"""
    if not isinstance(obj, dict):
        return False
    if not path.startswith("items."):
        obj[path] = value
        return True
    try:
        _items, row, item_field = path.split(".", 2)
        r = int(row)
    except ValueError:
        return False
    rows = obj.get("items")
    if not isinstance(rows, list) or not (0 <= r < len(rows)) or not isinstance(rows[r], dict):
        return False
    target = rows[r]
    if item_field == "size":
        got = _parse_size(value) if value is not None else None
        if value is not None and got is None:
            return False
        target["height_mm"], target["width_mm"] = got if got else (None, None)
        target["area_m2"] = target["amount"] = None
        return True
    if item_field in ("qty", "unit_price"):
        target["amount"] = None
        if item_field == "qty":
            target["area_m2"] = None
    target[item_field] = value
    return True


def settle(obj: dict, res: Result) -> None:
    """不一样的那几格在填表那一份里清空；两遍里只有一个值在原文里的数字格直接用它。"""
    for cell in res.cells:
        set_cell(obj, cell.path, cell.take)


# ---------------------------------------------------------------- 落到确认窗


def _final_row(data_items: list, cell: Cell, rows_a: int) -> int:
    """这一格在最后那份明细里是第几行：按编号（同编号的第几行）认，编号认不出、行数又没变时按行号。"""
    if cell.no and cell.item_field != "glass_no":
        seen = 0
        for idx, row in enumerate(data_items):
            if _norm_no(row.get("glass_no")) == cell.no:
                if seen == cell.occ:
                    return idx
                seen += 1
    if len(data_items) == rows_a and 0 <= cell.row < len(data_items):
        return cell.row
    return -1


def _empty_item(row: dict, item_field: str) -> bool:
    if item_field == "size":
        return row.get("height_mm") is None or row.get("width_mm") is None
    value = row.get(item_field)
    return value is None or (isinstance(value, str) and not value.strip())


def asks_after_build(res: Result, data: dict, values: dict, blank_keys) -> None:
    """`_build` 之后：清掉的格子里最后还空着的，交给确认窗。空白原版上的那几格本来就会出现在确认窗里
    （`any_export._plan_asks` 问空着的空），这里只给它们配选项；别的几格另起 `TWICE_ASK` 键。"""
    blanks = set(blank_keys or ())
    items = [r for r in (data.get("items") or []) if isinstance(r, dict)]
    res.asks, res.choices = [], {}
    for cell in res.cells:
        if cell.take is not None:
            continue
        if not cell.is_item:
            if cell.path in blanks:
                # 合议两边都说原文没有：本来就会问的这一格照问，只是不摆那个两边都说撑不住的值
                if not cell.agreed_blank and not str(values.get(cell.path) or "").strip():
                    res.choices[cell.path] = list(cell.choices)
                continue
            final = data.get(cell.path) if cell.path in data else values.get(cell.path)
            if cell.path == "delivery_mode":
                final = values.get("delivery_mode")
            if final is not None and str(final).strip():
                continue
            key = TWICE_ASK + cell.path
        else:
            idx = _final_row(items, cell, res.rows_a)
            if idx < 0 or not _empty_item(items[idx], cell.item_field):
                continue
            key = f"{TWICE_ASK}items.{idx}.{cell.item_field}"
        res.asks.append((key, cell.label))
        res.choices[key] = list(cell.choices)
    # 两遍里只在一遍有的行（2026-12-04）：「列上 / 不列」两项、一个都不预选；人留空照原样
    for i, no, occ, label in res.only_a:
        if no:
            # 按编号（同编号的第几行）认；认不到就不问——按行号猜会问到别的行上去
            hits = [k for k, row in enumerate(items) if _norm_no(row.get("glass_no")) == no]
            idx = hits[occ] if occ < len(hits) else -1
        else:
            idx = i if len(items) == res.rows_a and 0 <= i < len(items) else -1
        if idx < 0:
            continue
        key = f"{TWICE_ASK}rows.drop.{idx}"
        res.asks.append((key, label))
        res.choices[key] = [ROW_KEEP, ROW_SKIP]
    for n, label in enumerate(res.add_labels):
        key = f"{TWICE_ASK}rows.add.{n}"
        res.asks.append((key, label))
        res.choices[key] = [ROW_KEEP, ROW_SKIP]
