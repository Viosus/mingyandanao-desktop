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

2026-12-12 审单里人定的那几项另起一段（用户第 2 条：「审单发现冲突的值，人在审单界面上挑对的那一个，整理功能转换时
要照人挑的那一个，不能把两份打架的文件一起交进去转错」）
--------------------------------------------------------------------------------------------------------
- **人定的** = 页签上人工填写的这一项（`MANUAL`），而文件 / 订单资料上至少另写着一种和他定的对不上的说法（判据照
  `checklist` 比冲突那一份：同一个侧面、`_disagree`）——人是看着几份资料的不同说法定下的。人填的和文件上写的一样、
  没有别的说法的照旧是普通的人工填写，摆在上面那一段里。
- 摆成另一段 `DECIDED_HEAD`「审单详情里人定的：」，一项一行「磨边：精磨四边（文件上另写着：粗磨四边）」。**「否」「无」
  照写**（上面那一段不带「否」，免得合同上多印一行「彩釉：无」；这一段要说清文件上写着的那一句不算数）。
  这几项不再出现在上面那一段里（同一项不写两遍）。
- 整理页：上面那一段照旧放进能改的临时信息框；这一段**不放进框**，转换时程序接在临时信息最后（`parts_for_order`，
  `activity/format_activity._notes_for_run`、网页版 `routers/format.convert` 在服务端现算一遍）。提示词只在临时信息里
  有这一段时多一条规矩（`ai_form._DECIDED_RULE`），没有这一段时逐字节不变。
- 合同预览（`doc_preview._inbox_values`）：这几项压过整理功能填的值（人在预览上改的字照旧压过它）。
- `notes_block` 照旧回一整段（上面那一段 + 这一段），合同草稿、手机桥接拿去当临时信息用的照旧一份。
- 2026-12-12 复核补的四样：
  · 有冲突、而人在这一行上填过的（没记 `seen` 的老答案，或填了之后又来了新说法）也算人定的：页签下拉上摆着他填的那一个
    （`view.choice_values`），转换就照它写——摆出来的和转出来的是同一个；那一行照旧标红。
  · 定了「钢化」、而没有逐片选的（只用了一起选，全钢 / 半钢 / 弯钢 / 不钢化之一）：这一段后面接「钢化逐片选：」每一种配置
    每一片（`temper_pick.notes_lines(whole=True)`）——产品名称里的钢化程度由程序写（配置名那道闸不让模型改钢化程度），
    光一句「钢化：半钢」改不动它；程序照那几行改（`temper_said.apply_picks`）。
  · 程序那几步照原文补的（包装那一行、编号上的「/粘附框」「/飞边」、副框计费、中空那一行的「粘附框由客户提供」
    「装U槽见图纸」）也认这一段（`parse_decided`）：包装照定下的写，定成「否」的那几样不补；交给程序扫词的那一份原文
    去掉括号里被否掉的说法（`strip_overridden`），只让模型看到它。
  · 这一段不是人写的临时信息：「这几格按临时信息填的」「来源：…另有临时信息」不算它（`without_decided`）。

纯 bll、零 Qt。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bll.inbox import checklist
from bll.inbox.checklist import CONFIRMED, MANUAL, RECEIVED, SETTLED

#: 临时信息里这一段的第一行（名字）
HEAD = "AI收件箱："
#: 审单里人定的那几项另起的一段的第一行（名字，2026-12-12）：只在转换时由程序接在临时信息最后，不放进能改的框
DECIDED_HEAD = "审单详情里人定的："
#: 人定的那一行后面的括号：文件 / 订单资料上另写着的说法（数据）
_OTHERS_SHAPE = "（文件上另写着：{others}）"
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


def _human_text(res) -> str:
    """人填的、人确认的这一项写成什么：照页签上摆的那一句（`_resolve_one` 已经只拿人工那几条拼过）。说不出是什么的（「其他」）回空串。"""
    spec = res.spec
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
        return _human_text(res)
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


# ---------------------------------------------------------------- 审单里人定的（2026-12-12）

@dataclass(frozen=True)
class Decided:
    """人看过几份资料的不同说法之后在审单详情里定下的一项（见文件头 2026-12-12）。

    `value` 是人定的那一句（同页签上摆的；「否」「无」照写），`others` 是几份资料上另写着、和他定的对不上的说法
    （摆出来的字，按先后、去重），`no` = 定的正是这一题的「否 / 无」。"""

    key: str
    label: str
    value: str
    others: tuple = ()
    no: bool = False

    def line(self) -> str:
        tail = _OTHERS_SHAPE.format(others="、".join(self.others)) if self.others else ""
        return f"{self.label}：{self.value}{tail}"


def _manual_text(spec, ev) -> str:
    """人工那一条写成什么（有冲突那一行用：页签上摆的 `res.value` 是几份资料并起来的，不是他填的那一个）。
    写法同 `_human_text`：单选题去掉「（附图纸）」这类半句，「其他」后面写了具体的写「其他：倒棱」。"""
    value = _clean(ev.value)
    if spec.kind == "choice":
        option = _OPTION_NOTE_RE.sub("", value).strip() or value
        detail = str(getattr(ev, "detail", "") or "").strip()
        value = _with_detail(option, detail) if detail else option
    return "" if value in _VAGUE_OPTIONS else value


def _said_text(spec, ev, norm: str) -> str:
    """一份资料上那一种说法摆成什么字（同 `item_value` 的写法：单选题写选项名，几片不一样的写「全钢+半钢」，填空题写原文）。"""
    if spec.kind == "choice" and (norm in spec.options or len(checklist.option_parts(spec, norm)) > 1):
        return _OPTION_NOTE_RE.sub("", norm).strip() or norm
    return _clean(ev.value)


def decided_one(res, settings: dict | None = None, cell: dict | None = None) -> Decided | None:
    """这一项是不是人定的（人工填写，文件 / 订单资料上至少另写着一种和他定的对不上的说法）；不是回 None。

    对不对得上照 `checklist` 比冲突那一份（同一个侧面、配置分组有交集、`_disagree`；开票信息先比税号账号）：
    原先在页签上会判成有冲突的那几种说法才算「另写着」。附件类、合起来的项（`merge`，几份各写一部分不算两种说法）、
    不带过去的那几项（`NOT_CARRIED`）不算。

    `cell` = 人答的那一格（`answers.load` 的一格）：单选题另看它记着的 `seen`（人填的那一刻那一行摆着的几种说法，
    `answers.fill`）。按原文提到推断出来的那种（「粘附框见图」→ 是）在人填了之后不再留在这一行的证据里，人选「否」
    也是看着它定的——不看 `seen` 就说不出文件上另写着什么，转换时那句「粘附框见图」照旧被照抄。"""
    spec = res.spec
    if (res.status not in (MANUAL, checklist.CONFLICT) or spec.kind == "file" or spec.key in NOT_CARRIED
            or getattr(spec, "merge", False)):
        return None
    mine_ev = next((e for e in res.evidences if e.kind == MANUAL and str(e.value or "").strip()), None)
    if mine_ev is None:
        return None
    # 有冲突的那一行（2026-12-12 复核）：页签上摆的是几份资料并起来的一句，人填的那一个照人工那一条写
    value = _human_text(res) if res.status == MANUAL else _manual_text(spec, mine_ev)
    if not value:
        return None
    settings = settings or {}
    synonyms = settings.get("synonyms") or {}
    negations = settings.get("negations") or {}
    mine = checklist.evidence_norm(spec, mine_ev, synonyms, negations)
    if not mine:
        return None
    others: list[str] = []
    for e in res.evidences:
        if e.kind == MANUAL or getattr(e, "blank", False) or not str(e.value or "").strip():
            continue
        if e.aspect != mine_ev.aspect or (spec.multi and not checklist._overlap(mine_ev, e)):  # noqa: SLF001
            continue
        norm = checklist.evidence_norm(spec, e, synonyms, negations)
        if not norm:
            continue
        differ = None
        if spec.key == checklist._INVOICE_KEY:                                               # noqa: SLF001
            same = checklist._same_invoice(str(mine_ev.value or ""), str(e.value or ""))      # noqa: SLF001
            differ = None if same is None else not same
        if differ is None:
            differ = checklist._disagree(spec, mine, norm, loose=bool(e.partial))             # noqa: SLF001
        if not differ:
            continue
        text = _said_text(spec, e, norm)
        if text and text not in others:
            others.append(text)
    if spec.kind == "choice" and isinstance(cell, dict):
        for seen in cell.get("seen") or ():
            seen = str(seen or "")
            if not seen or not (seen in spec.options or len(checklist.option_parts(spec, seen)) > 1):
                continue
            if not checklist._disagree(spec, mine, seen):                                    # noqa: SLF001
                continue
            text = _OPTION_NOTE_RE.sub("", seen).strip() or seen
            if text not in others:
                others.append(text)
    if not others:
        return None
    no = bool(getattr(spec, "no_option", "")) and mine == spec.no_option
    return Decided(key=spec.key, label=spec.label, value=value, others=tuple(others), no=no)


def _temper_lines(result) -> list[str]:
    from bll.inbox import temper_pick

    return temper_pick.notes_lines(getattr(result, "temper", None))


def decided_items(result, settings: dict | None = None, cells: dict | None = None) -> list[Decided]:
    """这一单审单详情里人定的那几项，照清单先后。逐片选过钢化的（`temper_pick`）那一项不在这里（那一段自己写着每一片）。
    `cells` = 这一单人答的那几格（`answers.load`；不给就只看证据）。"""
    if result is None:
        return []
    from bll.inbox import temper_pick

    temper_lines = _temper_lines(result)
    cells = cells if isinstance(cells, dict) else {}
    out: list[Decided] = []
    for res in getattr(result, "items", None) or []:
        if temper_lines and res.spec.key == temper_pick.ITEM_KEY:
            continue
        got = decided_one(res, settings, cells.get(res.spec.key))
        if got is not None:
            out.append(got)
    return out


def _decided_text(result, items: list) -> str:
    """「审单详情里人定的：」那一段的字：一项一行；定了「钢化」而没有逐片选的，后面接「钢化逐片选：」每一种配置每一片
    （见文件头 2026-12-12 复核）。一项都没有回空串。"""
    if not items:
        return ""
    lines = [DECIDED_HEAD] + [d.line() for d in items]
    from bll.inbox import temper_pick

    if any(d.key == temper_pick.ITEM_KEY for d in items):
        lines += temper_pick.notes_lines(getattr(result, "temper", None), whole=True)
    return "\n".join(lines)


def decided_block(result, settings: dict | None = None, cells: dict | None = None) -> str:
    """「审单详情里人定的：」那一段；一项都没有回空串。"""
    return _decided_text(result, decided_items(result, settings, cells))


def blocks(result, settings: dict | None = None, cells: dict | None = None) -> tuple[str, str]:
    """(放进临时信息框的那一段, 「审单详情里人定的」那一段)。人定的那几项只在后一段里。`cells` 见 `decided_items`。"""
    if result is None:
        return "", ""
    decided = decided_items(result, settings, cells)
    return _main_block(result, settings, skip={d.key for d in decided}), _decided_text(result, decided)


def notes_block(result, settings: dict | None = None, cells: dict | None = None) -> str:
    """这一单的收件结论（`service.InboxResult`）→ 当临时信息用的一整段（`blocks` 那两段接起来）。一项都不带返回空串。"""
    main, decided = blocks(result, settings, cells)
    return "\n".join(x for x in (main, decided) if x)


def _main_block(result, settings: dict | None = None, *, skip=frozenset()) -> str:
    """放进临时信息框的那一段（`skip`：人定的那几项，另起一段写）。一项都不带返回空串。"""
    lines: list[str] = []
    # 审单里逐片、逐层选过钢化的（2026-12-07，`temper_pick.notes_lines`）：写那一段（每一种配置每一片、单独改过的每一行），
    # 笼统的「钢化：…」那一行不写——整理与合同预览填表时程序照那一段改产品名称（`temper_said.apply_picks`）
    from bll.inbox import temper_pick

    temper_lines = _temper_lines(result)
    for res in getattr(result, "items", None) or []:
        if (temper_lines and res.spec.key == temper_pick.ITEM_KEY) or res.spec.key in skip:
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
    res, settings = _evaluate(conn, order_id)
    if res is None:
        return "", ""
    return notes_block(res, settings, _cells(conn, order_id)), review_line(res)


def _cells(conn, order_id: int) -> dict:
    """这一单人答的那几格（读不出当没人答过——只是少认几项「人定的」）。"""
    from bll.inbox import answers

    return answers.load(conn, int(order_id))


def _evaluate(conn, order_id: int):
    """零模型算这一单的收件结论（同 `for_order`）。回 (结论, 设置)；库里没有这一单回 (None, 设置)。"""
    from bll.inbox import policy, service
    from bll.inbox.config import inbox_settings

    rules = policy.load(conn)
    settings = rules.settings or inbox_settings()
    return service.evaluate(conn, int(order_id), settings=settings, rules=rules), settings


def parts_for_order(conn, order_id: int) -> tuple[str, str, str, tuple]:
    """整理页要的几样（2026-12-12）：(放进临时信息框的那一段, 「审单详情里人定的」那一段, 工艺审核那一句, 人定的那几项的名字)。
    库里没有这一单回 ("", "", "", ())。连不上库 / 读坏了照抛（调用方在后台线程上）。"""
    res, settings = _evaluate(conn, order_id)
    if res is None:
        return "", "", "", ()
    decided = decided_items(res, settings, _cells(conn, order_id))
    main = _main_block(res, settings, skip={d.key for d in decided})
    return main, _decided_text(res, decided), review_line(res), tuple(d.label for d in decided)


def decided_for_order(conn, order_id: int) -> str:
    """只要「审单详情里人定的」那一段（网页版转换时在服务端现算，接在临时信息最后）。没有回空串；读坏了照抛。"""
    res, settings = _evaluate(conn, order_id)
    return decided_block(res, settings, _cells(conn, order_id)) if res is not None else ""


# ---------------------------------------------------------------- 转换时程序那几步认这一段（2026-12-12 复核）

def _block_span(lines: list[str]) -> tuple[int, int] | None:
    """这几行里「审单详情里人定的：」那一段从哪一行到哪一行（含标题行、含后面接着的「钢化逐片选：」那几行）：
    到空行或下一段的标题（「【」开头）为止。没有回 None。"""
    for i, line in enumerate(lines):
        if line.strip() != DECIDED_HEAD:
            continue
        end = i + 1
        while end < len(lines) and lines[end].strip() and not lines[end].strip().startswith("【"):
            end += 1
        return i, end
    return None


def block_lines(text: str) -> list[str]:
    """文字里「审单详情里人定的：」那一段的那几项（一项一行，不含标题行、不含后面接着的「钢化逐片选：」那几行）。没有回 []。"""
    from bll.inbox import temper_pick

    lines = str(text or "").replace("\r", "\n").split("\n")
    span = _block_span(lines)
    if span is None:
        return []
    out = []
    for line in lines[span[0] + 1:span[1]]:
        line = line.strip()
        if line == temper_pick.NOTES_HEAD:
            break
        out.append(line)
    return out


def _split_line(line: str) -> tuple[str, str, tuple]:
    """「磨边：精磨四边（文件上另写着：粗磨四边、细磨）」→ (名字, 定下的, 另写着的那几种)；照 `Decided.line` 倒过来。"""
    label, sep, rest = str(line or "").partition("：")
    if not sep:
        return "", "", ()
    head = _OTHERS_SHAPE.split("{others}")[0]
    others: tuple = ()
    at = rest.rfind(head)
    if at >= 0 and rest.endswith("）"):
        others = tuple(x for x in rest[at + len(head):-1].split("、") if x)
        rest = rest[:at]
    return label.strip(), rest.strip(), others


def parse_decided(text: str) -> dict:
    """文字里「审单详情里人定的：」那一段 → {项的键: Decided}（转换时程序那几步照它办：包装照定下的写，定成「否」的
    粘附框、飞边、装U槽不再照文件补）。名字按这台电脑的收件清单认（认不出的那一行不认）；读不出清单回 {}。"""
    lines = block_lines(text)
    if not lines:
        return {}
    try:
        from bll.inbox.config import inbox_settings

        specs = {s.label: s for s in checklist.load_specs(inbox_settings())}
    except Exception:  # noqa: BLE001 - 读不出清单：程序那几步照原样，只是认不出人定的
        return {}
    out: dict = {}
    for line in lines:
        label, value, others = _split_line(line)
        spec = specs.get(label)
        if spec is None or not value:
            continue
        no_opt = str(getattr(spec, "no_option", "") or "")
        no = bool(no_opt) and value in (no_opt, _OPTION_NOTE_RE.sub("", no_opt).strip())
        out[spec.key] = Decided(key=spec.key, label=spec.label, value=value, others=others, no=no)
    return out


def strip_overridden(text: str) -> str:
    """交给程序扫词的那一份原文：「审单详情里人定的」那一段里括号中被否掉的说法（「（文件上另写着：…）」）去掉，
    定下的照留。模型那一份不动（它要看括号里的才知道哪一句不照抄）。没有那一段原样回。"""
    text = str(text or "")
    if DECIDED_HEAD not in text:
        return text
    lines = text.split("\n")
    span = _block_span([ln.rstrip("\r") for ln in lines])
    if span is None:
        return text
    head = _OTHERS_SHAPE.split("{others}")[0]
    for i in range(span[0] + 1, span[1]):
        line = lines[i].rstrip("\r")
        at = line.rfind(head)
        if at >= 0 and line.endswith("）"):
            lines[i] = line[:at]
    return "\n".join(lines)


def without_decided(text: str) -> str:
    """临时信息里人自己写的那部分：「审单详情里人定的」那一段（含后面接着的「钢化逐片选：」）去掉。只有那一段时回空串
    ——那一段是程序照审单详情接上的，不是人写的临时信息（「这几格按临时信息填的」「另有临时信息」不算它）。"""
    text = str(text or "")
    if DECIDED_HEAD not in text:
        return text
    lines = text.split("\n")
    span = _block_span([ln.rstrip("\r") for ln in lines])
    if span is None:
        return text
    return "\n".join(lines[:span[0]] + lines[span[1]:]).strip()


__all__ = ["HEAD", "DECIDED_HEAD", "NOT_CARRIED", "Decided", "item_value", "decided_one", "decided_items",
           "decided_block", "blocks", "notes_block", "review_line", "for_order", "parts_for_order",
           "decided_for_order", "block_lines", "parse_decided", "strip_overridden", "without_decided"]
