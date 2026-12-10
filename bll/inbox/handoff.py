"""AI 收件箱读到的资料 → 整理页「临时信息」那个小文本框（2026-10-20）。

用户原话：「现在ai收件箱读出来的资料没有自动带入到整理界面，需要带。」

查下来：整理页转合同 / 订单只认「要转的文件」框里那几份与框底下的「临时信息」（2026-10-05）。收件箱知道的东西
——别的几份文件上读到的（聊天截图里的电话、另一份单子上的送货地址）、人在收件箱页签上补答 / 确认的——一样都没带过去，
人得在临时信息里再敲一遍。现在这一单在整理页成了当前单（资源页开着它的文件夹、首页「导出合同」挑了它、资源页
「导出订单/合同」跳过来），整理页就在后台零模型算一遍这一单的收件结论（`service.evaluate`，同资源页那一份），
把这里拼好的一段放进临时信息框（`activity/format_activity._carry_inbox`）。**放进去的就是临时信息**：看得见、能改能删，
转换时与人自己写的一样当最后一份来源、与原件说的不一样时以它为准（2026-10-05 拍板）。

带哪几项（全部是读，零模型；铁律 3：没有就不写，一个值都不补）
------------------------------------------------------------
- 只带**有着落的**（`checklist.SETTLED`：已收到 / 人工填写 / 已确认）。可推断（按规则推的、没人确认）、没收齐、有冲突、
  没收到、不用问、待定一律不带——冲突的两个值哪个对要人定，推断的值不该以「临时信息为准」的分量压过原件。
- 「产品明细」「尺寸」与附件类（`kind: file`）不带：那几项的值是「料单 75 行」这种计数，逐片明细由整理页自己读框里的文件。
- 「是否有返利」不带：返利是商务价格条款，不印在发给客户签章的合同上（2026-09-14）。
- 已收到的那几项只带**从文件里读到的**与客户资料里的：订单信息那几格（建单时人敲的客户简称、项目名）不带——
  客户简称以「临时信息为准」压过合同上的需方全称，正式合同上需方就成了简称。
- **按玻璃配置推出来的不带**（出处是「料单 · 玻璃配置」「《…》· 玻璃配置 / 产品配置」）：「6钢+12A+6钢」→ 钢化「全钢」、
  加工「中空」，那是配置本身的另一种说法，转换照旧读文件里的配置；几十种配置的单子摆出来是一长串，还会被当成以它为准的
  「钢化：全钢」写进加工要求（2026-10-20 在真库几单上看过）。
- 值的写法：单选题写问卷上的选项名（问卷上的「（附图纸）」「（附位置）」这类括号去掉，「其他」这种说不出是什么的选项不带），
  文字项写原文；同一项几个说法
  用「；」接起来，带配置的在括号里写是哪一种配置；「（N 行）」这种计数去掉（那是给人看收件箱用的，不是这一单的资料）。
- 开头一行是名字「AI收件箱：」（铁律 12：名字），**不写订单号、不写任何号**——临时信息里出现的号会被当成原文里写着的号
  （当时 `form_check` 合同号只认原文逐字有的；2026-10-23 起那道核对随合同号一起删了），原先 LS 临时号就是这么印到正式合同上的。2026-10-23 起合同上「合同号」那一格
  由程序填这一单的订单号（用户「合同号和任务单号都弃用，只用订单号」），更不该从这里再带一个号过去。

纯 bll、零 Qt。
"""

from __future__ import annotations

import re

from bll.inbox import checklist
from bll.inbox.checklist import CONFIRMED, MANUAL, RECEIVED, SETTLED

#: 临时信息里这一段的第一行（名字）
HEAD = "AI收件箱："
#: 不带过去的项：产品明细 / 尺寸（计数，逐片由整理页自己读）、返利（商务价格条款）、价格（只记了「有」）、
#: 夹层 / 中空（就是玻璃配置的另一种说法，转换照旧读文件里的配置，2026-10-21）
NOT_CARRIED = ("product_detail", "sizes", "rebate", "price", "laminated", "insulated")
#: 出处以这几个开头的证据不带（订单信息那几格是人建单时敲的，不是从资料里读到的）
_OWN_SOURCES = ("订单信息",)
#: 出处以这几个结尾的证据不带：按玻璃配置推出来的（见文件头）
_CONFIG_SOURCES = ("玻璃配置", "产品配置")
#: 问卷选项名后面那半句「（附图纸）」「（附位置）」「（提供价格）」：是问卷上的问法，不是资料
_OPTION_NOTE_RE = re.compile(r"（(?:附|提供)[^）]*）$")
#: 单选题里说不出是什么的选项（「其他」）：带过去只是一句空话
_VAGUE_OPTIONS = ("其他",)
#: 选了这几个、又写了具体的（2026-10-21「其他：倒棱」「是：信义原片」「特殊包装：铁箱」）：只带具体那一句
_SAY_DETAIL_ONLY = ("其他", "是", "特殊包装")


def _with_detail(option_text: str, detail: str) -> str:
    """选项后面接着具体的那一句：「其他 / 是 / 特殊包装」只写具体的，别的写「选项：具体」。"""
    detail = _clean(detail)
    if not detail:
        return option_text
    if option_text in _SAY_DETAIL_ONLY:
        return detail
    return f"{option_text}：{detail}"
_COUNT_RE = re.compile(r"（\d+\s*行）")
_SPACE_RE = re.compile(r"[ \t　]+")


def _clean(text) -> str:
    s = str(text or "").replace("\r", "\n")
    s = "；".join(x.strip() for x in s.split("\n") if x.strip())
    s = _COUNT_RE.sub("", s)
    return _SPACE_RE.sub(" ", s).strip(" ；")


def _carried(ev) -> bool:
    source = str(ev.source or "").strip()
    return (ev.kind == RECEIVED and not ev.partial and bool(str(ev.value or "").strip())
            and not source.startswith(_OWN_SOURCES) and not source.endswith(_CONFIG_SOURCES))


def item_value(res, settings: dict | None = None) -> str:
    """这一项带过去写什么；不带返回空串。`res` = `checklist.ItemResult`。"""
    spec = res.spec
    if res.status not in SETTLED or spec.kind == "file" or spec.key in NOT_CARRIED:
        return ""
    if getattr(spec, "no_option", "") in ("否", "无") and tuple(res.values or ()) == (spec.no_option,):
        # 「否 / 是」题答的是「否」（彩釉：否、粘附框：否……）：不带过去——合同的加工要求只写底单真有的，
        # 临时信息里写着「彩釉：否」，模型就会照着印一行「彩釉：无」（2026-10-21）
        return ""
    if res.status in (MANUAL, CONFIRMED):
        # 人填的、人确认的：照页签上摆的那一句（`_resolve_one` 已经只拿人工那几条拼过）
        value = _clean(res.value)
        if spec.kind == "choice" and value in spec.options:
            value = _OPTION_NOTE_RE.sub("", value).strip() or value
        elif spec.kind == "choice":
            # 「其他：倒棱」这种：人选了选项又写了具体的（2026-10-21），照 `_with_detail` 写
            manual = next((e for e in res.evidences if e.kind == MANUAL and str(e.detail or "").strip()), None)
            if manual is not None:
                option = _OPTION_NOTE_RE.sub("", str(manual.value)).strip() or str(manual.value)
                value = _with_detail(option, manual.detail)
        return "" if value in _VAGUE_OPTIONS else value
    kept = [e for e in res.evidences if _carried(e)]
    if not kept:
        return ""
    settings = settings or {}
    synonyms = settings.get("synonyms") or {}
    negations = settings.get("negations") or {}
    order: list[str] = []
    shown: dict[str, list] = {}               # 键 → [写法, 归一值, 侧面, [配置…]]
    for e in kept:
        norm = checklist.evidence_norm(spec, e, synonyms, negations)
        if spec.kind == "choice" and len(checklist.option_parts(spec, norm)) > 1:
            text = norm                     # 一种玻璃几片钢化不一样：「全钢+半钢」（2026-12-07）
        elif spec.kind == "choice" and norm in spec.options:
            text = _OPTION_NOTE_RE.sub("", norm).strip() or norm
        else:
            text = _clean(e.value)
        detail = str(getattr(e, "detail", "") or "").strip()
        if detail:
            text = _with_detail(text, detail)          # 「原片要求：是：信义原片」→「信义原片」（2026-10-21）
        if not text or (spec.kind == "choice" and text in _VAGUE_OPTIONS):
            continue
        key = f"{e.aspect}|{norm}|{detail}"
        if key not in shown:
            order.append(key)
            shown[key] = [text, norm, e.aspect, []]
        scope = str(e.scope or "").strip()
        if scope and scope not in shown[key][3]:
            shown[key][3].append(scope)
    if spec.kind != "choice":
        # 文字项一边包含另一边算同一个意思（同 `checklist._display`），只留长的那个
        order = [k for k in order if not any(
            o != k and shown[o][2] == shown[k][2] and shown[k][1] and shown[k][1] in shown[o][1]
            and len(shown[o][1]) > len(shown[k][1]) for o in order)]
    if not order:
        return ""
    if len(order) == 1:
        return shown[order[0]][0]
    out = []
    for k in order:
        text, _norm, _aspect, scopes = shown[k]
        out.append(f"{text}（{'、'.join(scopes)}）" if scopes else text)
    return "；".join(out)


def notes_block(result, settings: dict | None = None) -> str:
    """这一单的收件结论（`service.InboxResult`）→ 放进临时信息的那一段。一项都不带返回空串。"""
    if result is None:
        return ""
    lines: list[str] = []
    # 审单里逐片、逐层选过钢化的（2026-12-07，`temper_pick.notes_lines`）：写那一段（每一种配置每一片、单独改过的每一行），
    # 笼统的「钢化：…」那一行不写——整理与合同预览填表时程序照那一段改产品名称（`temper_said.apply_picks`）
    from bll.inbox import temper_pick

    temper_lines = temper_pick.notes_lines(getattr(result, "temper", None))
    for res in getattr(result, "items", None) or []:
        if temper_lines and res.spec.key == temper_pick.ITEM_KEY:
            continue
        value = item_value(res, settings)
        if value:
            lines.append(f"{res.spec.label}：{value}")
    lines.extend(temper_lines)
    # 客户加工要求与内控标准不同的那几条（2026-11-08，`internal_std.handoff_lines`）：用户「标注出与内控标准不同处」
    from bll.inbox import internal_std, standards

    ics = internal_std.handoff_lines(getattr(result, "internal", None) or [])
    if ics:
        lines.append("客户要求与内控标准不同：")
        lines.extend(ics)
    # 客户加工标准与国标不同的那几条（2026-10-25，`standards.handoff_lines`）：转合同时模型看得见，能写进加工要求
    std = standards.handoff_lines(getattr(result, "standards", None) or [])
    if std:
        lines.append("客户标准与国标不同：")
        lines.extend(std)
    return "\n".join([HEAD] + lines) if lines else ""


def review_line(result) -> str:
    """工艺审核那一句（整理页「当前单」那一行后面摆的，数据）：没有逐片结论回空串。"""
    rv = getattr(result, "review", None) if result is not None else None
    summary = str(getattr(rv, "summary", "") or "") if rv is not None else ""
    return f"工艺审核：{summary}" if summary else ""


def for_order(conn, order_id: int) -> tuple[str, str]:
    """零模型算这一单的收件结论（同资源页那一份：收件规则、收件检查项一起套），回 (临时信息那一段, 工艺审核那一句)。
    库里没有这一单回 ("", "")。连不上库 / 读坏了照抛（调用方在后台线程上，没成就什么都不换）。"""
    from bll.inbox import policy, service
    from bll.inbox.config import inbox_settings

    rules = policy.load(conn)
    settings = rules.settings or inbox_settings()
    res = service.evaluate(conn, int(order_id), settings=settings, rules=rules)
    if res is None:
        return "", ""
    return notes_block(res, settings), review_line(res)


__all__ = ["HEAD", "NOT_CARRIED", "item_value", "notes_block", "review_line", "for_order"]
