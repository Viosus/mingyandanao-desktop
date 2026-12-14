"""核对报告——把一次核对写成一段能直接发出去的话（2026-09-15 立，2026-09-20 换形状，2026-11-04 改成只突出问题）。

2026-11-04 用户：「核对的结果呈现过于复杂，语言太过机械，需要做简单化处理，强调核对出来的错误即可。」
在此之前报告是两节——「一、要核实的（N 处）」逐条带「[必改] 规则名（出处）」+「应为 / 实际」两行，「二、其他可关注的」
把每条规则的计数（「面积算得平不平：比了 75 行，都对」）、每一类没核成的（「任务单未提供——这 6 条没跑：周长算得平不平、
工序与备注对不对得上、…」）逐行列出来。读的人要的只是「哪里不对」，却得在规则名、对照表、十来行说明里自己挑。现在：

    核对报告 · 按框核对
    2026-11-04 10:49 · 核对框 1：合同 1 份；核对框 2：料单 1 份（75 行）。
    这一次只核尺寸、数量。                          ← 有核对要求时（`bll/check/focus`）
    发现 2 处问题：                                  ← 没有就「没发现问题。」
    1. 玻璃编号「BL-503」……（发现本身那一句，一个字不改）
       26.8.13…料单带单价.xls · 1-玻璃单 · 玻璃编号 BL-503 · 第 28 行
    2. ……
    其余
    · 对上了：面积 75 行、合同价档 8 个、抬头 1 个。
    · 要留意：……（AI 看出来的那几条，一条一行）
    · 没核：没有生产任务单、没有图纸、有一边没有逐片明细。

- **问题一条两行**：第一行就是发现那一句（规则写的原话，一个字不改、一个数不算），第二行是在哪儿（`location_cells`
  那一份判据——跨框只写被查那一侧）。**规则名、「必改 / 要核实」、「应为 / 实际」两行都不再摆**：发现那一句里本来就写着
  两边各是什么（跨框：「A 是 X，B 是 Y」；面积：「应为 X，表中写的是 Y」），对照表只是同一件事说第二遍；规则名、应该是、
  实际是照旧在那一行的悬停里（`orchestrate.finding_tip`，数据）。
- **「其余」最多三行**：「对上了」只写报过计数又没报问题的规则（2026-09-15 那条口径不变：零条发现 ≠ 对上了），名字是
  一个短词（`_NOUN`），计数说明（「合计 622384.45 元与各行相加核过」这类）进那一行的悬停；「没核」把这一次没核成的按原因
  收成几个短语（`_cannot_phrase`，认不出的退回原文第一个逗号之前那一截），每一条的原话进悬停——**一条都不藏**，只是不刷屏。
- 只有报过的规则什么都没给计数（按库里那一单核对就是这样）时写「没报问题的：…」，不说成「对上了」。
- 「没核」里图纸读不出写成「N 张图纸没读出来（原因）」，同一个原因并成一条；认不出的短语不在括号里截（2026-11-09 复核 critic-8）。
- 符号守铁律 5（不用 ⚠️ ✓ →），纯文字。上限在 `config/check_rules.yaml` 的 `presentation.report`。

纯函数、零 Qt、只读（铁律 9）——核对页、网页版与明言AI 的 `check_files` 共用这一份。
`build_lines` 给的每一行带着自己是从第几条发现来的（`finding`，-1 = 抬头、小标题、合成的那几行），界面照它决定哪几行能双击跳原件；
`build()` 只是把这些行拼起来（「复制核对报告」）。

**按库里那一单核对（`from_db`）没有计数**：`CheckTally` 不落库（共库上 `erpf_app` 没有 ALTER），那条路的报告不会说「对上了」，
如实，不许反推。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bll.check.present import bucket_of, clip

#: 排版用的缩进（UI 纯文字，不用符号图标——铁律 5）
_BULLET = "· "
_INDENT = "　　"


@dataclass
class ReportLine:
    """报告的一行，**带着它是从哪条发现来的**（`finding`，-1 = 不对应某一条）。

    `tip`：这一行的悬停全文（数据）——合成的那几行（「对上了」「没核」）把每一条的原话放在这里，
    对应某一条发现的行由界面照 `orchestrate.finding_tip` 拼，这一格空着。
    """

    text: str
    kind: str = "text"      # title / meta / head / item / detail
    finding: int = -1
    tip: str = ""


#: 缺省上限。真值取 `config/check_rules.yaml` 的 `presentation.report`（铁律 4）。
#: `max_todo`：问题最多逐条列几条（另有的写明条数）；`max_cannot`：「没核」最多几个短语；
#: `example_chars` 缺省 0 = 一句话不截（报告是拿去发给人的，半句话比啰嗦严重得多）。
_DEFAULTS = {"max_todo": 12, "max_cannot": 8, "example_chars": 0}


def _limits(cfg: dict | None) -> dict:
    got = ((cfg or {}).get("presentation") or {}).get("report") or {}
    out = dict(_DEFAULTS)
    for key in out:
        v = got.get(key)
        if isinstance(v, int) and v >= 0 and not isinstance(v, bool):
            out[key] = v
    return out


def _get(f, *names: str) -> str:
    """发现有两种形态：引擎里是 CheckFinding（`where`），库里取出来是字典（`where_text`）。两边都认。"""
    for name in names:
        value = f.get(name) if isinstance(f, dict) else getattr(f, name, None)
        if value:
            return str(value).strip()
    return ""


#: 括号与书名号：`_reason_key` 不在它们里面截（2026-11-09 复核 critic-8：原先截在「读不出文字内容（这是 DWG，」那个逗号上，
#: 「没核」那一行只剩「…（这是 DWG」，括号没合上、原因一个字没进去）
_OPENERS = "（(「【《"
_CLOSERS = "）)」】》"


def _reason_key(message: str) -> str:
    """一条「没核成」的说明切出**原因**那一截（括号外第一个「，」或「：」之前），认不出短语时用它。不认词、不判语义。"""
    text = (message or "").strip()
    depth = 0
    for i, ch in enumerate(text):
        if ch in _OPENERS:
            depth += 1
        elif ch in _CLOSERS:
            depth = max(0, depth - 1)
        elif depth == 0 and ch in "，：" and i > 0:
            return text[:i]
    return text


def _one_line(text) -> str:
    """一条发现里的换行并成「 / 」（AI 摘的多行原文），字一个不改。"""
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    return " / ".join(lines)


def _add(out: list, text: str, kind: str = "text", finding: int = -1, tip: str = "") -> None:
    out.append(ReportLine(text=text, kind=kind, finding=finding, tip=tip))


def _place_of(f, cfg: dict | None) -> str:
    """一条发现的出处。**走 `location_cells` 那一份判据，不自己拆 `where`**：跨框发现的 `where` 是两边拼起来的一句话，
    被查的那一侧存在 `at_where` 里；自己拆会把范本那侧的文件名摆出来，双击打开的却是另一份（2026-09-20 实测踩到）。"""
    from bll.check.present import location_cells

    name, at = location_cells(
        _get(f, "where", "where_text"),
        source_file=_get(f, "source_file", "source_ref"),
        severity=_get(f, "severity"),
        at_hint=_get(f, "at_hint"),
        at_where=_get(f, "at_where"),
        cfg=cfg)
    if name == "本次没有":
        return ""
    return " · ".join(x for x in (name, at) if x and x != "这一条没有记下出处")


#: 跨框发现正文开头的「核对框 1 × 核对框 2：」——出处那一行已经写着是哪份文件，开头这一截是同一件事说两遍
_PAIR_HEAD = re.compile(r"^核对框\s*\d+\s*×\s*核对框\s*\d+[：:]")


def _sentence(f, lim: dict) -> str:
    text = _PAIR_HEAD.sub("", _one_line(_get(f, "message"))).strip()
    return clip(text, lim["example_chars"])


#: 「另有 N 条差异没列出来」这一类：级别是 info，可它说的是问题还没列全——接在问题后面，不进「没核」
_OMITTED = re.compile(r"(还有\s*\d+\s*条没(?:有)?列出|只列了前\s*\d+\s*条)")

#: 「对上了」那一行里每条规则叫什么（一个短词）。没在表里的用规则的中文名
_NOUN = {
    "area-formula": "面积", "material-dup": "编号不重复", "perimeter-formula": "周长",
    "contract-vs-material": "合同价档", "flow-remark-consistency": "工序与备注",
    "config-flow-consistency": "配置与工序", "packaging-consistency": "包装", "incoming-material": "来料",
    "drawing-ref": "图号引用", "drawing-crossref": "图纸图号", "qty-reconcile": "片数",
    "box-piece-diff": "逐片尺寸数量", "box-config-diff": "配置", "box-glass-diff": "玻璃配置",
    "box-total-diff": "合计",
    "box-drawing-diff": "图号", "box-head-diff": "抬头", "box-text-diff": "文字", "box-money-diff": "金额",
    "box-picture-diff": "图纸逐处",
    "table-row-missing": "表格逐行", "table-value-diff": "表格逐格", "table-column-diff": "表格的列",
    "table-key-dup": "对齐的那一列", "ai-semantic": "文字的意思",
}
#: 同一条规则按什么单位记的数，在「对上了」里另叫一个名字（2026-11-09 第二轮）：跨框逐片那一条一片尺寸都没比成、
#: 只比了数量时（两边都没写宽高的 S 弧、核对要求只核数量）记的是「逐片数量」，不许说成「逐片尺寸数量」
#: （单位只此一份：`cross_box.QTY_ONLY_UNIT` / `PRESENT_UNIT`，这里按它现取）。核对要求只核「编号」时比的只是两边都有没有
_UNIT_NOUN = {"box-piece-diff": {"qty": "逐片数量", "present": "两边都有的编号"}}
#: 计数单位里取量词（「个价档」→「个」，「行」→「行」）
_MEASURES = "个片行项处份张段格条块"


def _noun(rule_id: str, unit: str = "") -> str:
    from bll.check.cross_box import PRESENT_UNIT, QTY_ONLY_UNIT
    from bll.check.rules import rule_title

    kind = {QTY_ONLY_UNIT: "qty", PRESENT_UNIT: "present"}.get(unit or "", "")
    if kind and kind in (_UNIT_NOUN.get(rule_id) or {}):
        return _UNIT_NOUN[rule_id][kind]
    return _NOUN.get(rule_id) or rule_title(rule_id)


def _count_said(rule_id: str, t) -> str:
    n = int(getattr(t, "compared", 0) or 0)
    unit = str(getattr(t, "unit", "") or "项")
    measure = unit[0] if unit and unit[0] in _MEASURES else unit
    noun = _noun(rule_id, unit)
    return f"{noun} {n} {measure}" if n else noun


#: 「没核」那一行的短语：(认它的样子, 写成的短语)。短语里的 {0} {1} 填正则抓到的那几截（2026-11-09 起真的填，原先只是注释这么写）。
#: 认不出的退回原文的原因那一截。**短语只是把原话说短，不加判断**——每一条的原话在那一行的悬停里。
_CANNOT_PHRASES: tuple[tuple[re.Pattern, str], ...] = tuple((re.compile(p), s) for p, s in (
    # 2026-11-09 复核（critic-1 / critic-6 / sheets-2）：图纸没参与逐片比对、一边另有整张分表对不上、宽高没比的那几句。
    # 第二轮起不是 CAD 图纸的照它是什么说（「PDF」「文件」，`cross_box._kind_noun`），短语里跟着说
    # （文件名里自己带括号，「1104-下沉庭院加工图2P（玻璃）.dxf」那种，所以名词只认开头那一截「「框」里的 X」「「框」里 N 张 X」）
    (r"^「[^」]+」里(?:的 ?|\s*\d+\s*[张份]\s?)(图纸|PDF|文件).*上没读出带编号的玻璃", "有{0}上没读出带编号的玻璃"),
    (r"^「[^」]+」里(?:的 ?|\s*\d+\s*[张份]\s?)(图纸|PDF|文件).*和(料单|生产任务单|逐片明细)放在同一个框里，没参与逐片比对",
     "{0}和{1}放在同一个框里"),
    (r"上没读出带编号的玻璃", "有图纸上没读出带编号的玻璃"),
    (r"和(料单|生产任务单|逐片明细)放在同一个框里，没参与逐片比对", "图纸和{0}放在同一个框里"),
    (r"「([^」]+)」另有 (\d+) 个编号在(分表|图纸|任务单)", "「{0}」另有 {1} 个编号在别的{2}上"),
    (r"」图上有 (\d+) 个编号没读出宽高", "图上 {0} 个编号没读出宽高"),
    (r"」有 (\d+) 个编号没读出宽高", "{0} 个编号没读出宽高"),
    (r"(\d+) 个编号两边都没写全宽高", "{0} 个编号两边都没写全宽高，尺寸没比"),
    (r"(\d+) 个编号两边都没写宽高", "{0} 个编号两边都没写宽高，尺寸没比"),
    (r"「([^」]+)」里的 (\d+) 份文件都没读出可核对的内容", "「{0}」里 {1} 份文件都没读出来"),
    (r"^带价料单未提供", "没有带价料单"),
    (r"^料单与任务单均未提供", "没有料单和生产任务单"),
    (r"^料单与任务单未同时提供", "料单和生产任务单没有同时放进来"),     # = _BOTH_MISSING
    (r"^任务单未提供", "没有生产任务单"),
    (r"^料单未提供", "没有料单"),
    (r"^合同未提供", "没有合同"),
    (r"^没有图纸参与", "没有图纸"),
    (r"规则参数「", "有规则缺参数没跑"),
    (r"附加计费行核不了", "附加计费行没核数量"),
    # 2026-11-24 金额：看不到价的人、附加计费没写金额、一框几份带金额的单据、两边没有都写着的金额
    (r"^看不到单价与金额", "看不到价，金额没核"),
    (r"^附加计费「[^」]*」没写金额", "附加计费没写金额，合计没核"),
    (r"^合同里没读出价档", "合同里没读出价档，合计没核"),
    (r"份带金额的单据", "一个框里几份带金额的单据，金额没核"),
    (r"两边没有都写着的金额", "两边没有都写着的金额"),
    (r"没有带玻璃编号的明细", "有一边没有逐片明细"),
    (r"还没有规则在核对这些文字", "加工要求、备注这些文字没有逐条比"),
    (r"一个图号都没有", "有一边没有图号"),
    (r"没有可逐行比的纯文本文件|里有纯文本文件.*另一个框里没有", "只有一边有文字文件"),
    (r"框与框之间没得比", "只有一个框里有能核的东西"),
    (r"关联不上", "料单与生产任务单对不上号"),
    (r"没读出可比对的表", "有一边没读出表格"),
    (r"后面那些行没有参与比对", "文字只比了前面一部分"),
    (r"一次只比每个框里的第一张表", "每个框只比了第一张表"),
    (r"一次只对一份", "几份合同只对了第一份"),
    (r"不是本系统认识的单据", "不是料单、合同这类单据，只按普通表格比"),
    (r"已经按字段逐项比过", ""),                 # 不是没核：JSON 已按字段比过了，不进「没核」
))


_BOTH_MISSING = "料单和生产任务单没有同时放进来"

#: 图纸读不出（`rules.check_drawing_crossref` 那一句）：写成「N 张图纸没读出来（原因）」，同一个原因并成一条（2026-11-09 复核 critic-8）
_DRAWING_UNREAD = re.compile(r"^图纸「.*?」读不出文字内容（(.*)），本次没参与图号核对$")
#: 短语开头带它 = 条数写进短语里（「4 张图纸没读出来（…）」），不接「（N 项）」
_COUNTED = "\x00"


def _cannot_phrase(f) -> str:
    msg = _one_line(_get(f, "message"))
    if "只有一边写了" in msg:
        names = []
        for name in re.findall(r"(客户|项目|供方)（只有", msg):
            if name not in names:
                names.append(name)
        return ("、".join(names) or "抬头有几格") + "只有一边写了"
    m = _DRAWING_UNREAD.match(msg)
    if m:
        from bll.check.cross_box import unread_reason

        reason = unread_reason(m.group(1)) or m.group(1).strip()
        return f"{_COUNTED}张图纸没读出来" + (f"（{reason}）" if reason else "")
    for rx, phrase in _CANNOT_PHRASES:
        hit = rx.search(msg)
        if hit:
            return phrase.format(*(g or "" for g in hit.groups())) if hit.groups() else phrase
    return _reason_key(_PAIR_HEAD.sub("", msg).strip())


def _phrase_said(phrase: str, n: int) -> str:
    """「没核」那一行里一个短语怎么写：条数写进短语里的（图纸没读出来）写成「4 张…」，别的同一个原因几项接「（N 项）」。"""
    if phrase.startswith(_COUNTED):
        return f"{max(n, 1)} {phrase[len(_COUNTED):]}"
    return phrase + (f"（{n} 项）" if n > 1 else "")


def build_lines(findings, *, checked_rules=(), tallies=(), scope: str = "",
                heading: str = "", when: str = "", cfg: dict | None = None, focus_lines=()) -> list:
    """出报告的那几行，**每行带着它对应的发现下标**（见 `ReportLine`）。

    `focus_lines`：这一次的核对要求读成了什么（`focus.apply` 的 `lines`），摆在抬头下面。
    数全部原样来自发现与计数，本函数只排版（铁律 1）。
    """
    from bll.clock import now_str

    lim = _limits(cfg)
    rows = list(findings or [])
    checked = [str(r) for r in (checked_rules or [])]
    tally_of = {str(getattr(t, "rule_id", "") or ""): t for t in (tallies or [])}

    tagged = [(i, f, bucket_of(_get(f, "severity"), cfg=cfg, rule_id=_get(f, "rule_id"))) for i, f in enumerate(rows)]
    todo = [(i, f) for i, f, b in tagged if b == "todo"]
    cannot = [(i, f) for i, f, b in tagged if b == "cannot_check"]
    main = [(i, f) for i, f in todo if _get(f, "severity") != "info"]
    soft = [(i, f) for i, f in todo if _get(f, "severity") == "info"]
    # 「还有 N 条没列出」那几条说的是问题没列全，接在问题后面
    omitted = [(i, f) for i, f in cannot if _OMITTED.search(_get(f, "message"))]
    cannot = [(i, f) for i, f in cannot if (i, f) not in omitted]
    dirty = {_get(f, "rule_id") for f in rows}
    bad_rules = {_get(f, "rule_id") for _i, f in main}

    out: list = []
    _add(out, heading or "核对报告", "title")
    stamp = when or now_str()
    _add(out, f"{stamp} · {scope}" if scope else stamp, "meta")
    for line in focus_lines or ():
        if str(line or "").strip():
            _add(out, str(line).strip(), "meta")
    _add(out, "")

    # ── 问题 ────────────────────────────────────────────────────────
    head_at = len(out)
    _add(out, "", "head")               # 开场那一句等「其余」算完再定（见下面）
    for n, (idx, f) in enumerate(main[: lim["max_todo"]], start=1):
        _add(out, f"{n}. {_sentence(f, lim)}", "item", idx)
        place = _place_of(f, cfg)
        if place:
            _add(out, _INDENT + place, "detail", idx)
    if len(main) > lim["max_todo"]:
        _add(out, f"另有 {len(main) - lim['max_todo']} 处没逐条列出来。", "detail")
    for idx, f in omitted:
        _add(out, _sentence(f, lim), "detail", idx)

    # ── 其余（最多三行） ────────────────────────────────────────────
    tail: list = []
    ok_bits, ok_tips = [], []
    for rid in checked:
        t = tally_of.get(rid)
        if t is None or rid in bad_rules or int(getattr(t, "compared", 0) or 0) <= 0:
            continue
        ok_bits.append(_count_said(rid, t))
        note = str(getattr(t, "note", "") or "")
        skipped = int(getattr(t, "skipped", 0) or 0)
        unit = str(getattr(t, "unit", "") or "项")
        extra = (f"另有 {skipped} {unit.split('（')[0]}缺值没比" if skipped else "")
        tip = "；".join(x for x in (note, extra) if x)
        if tip:
            ok_tips.append(f"{_noun(rid, unit)}：{tip}")
    if ok_bits:
        tail.append(ReportLine(text=_BULLET + "对上了：" + "、".join(ok_bits) + "。", kind="detail",
                               tip="\n".join(ok_tips)))
    plain = [rid for rid in checked if tally_of.get(rid) is None and rid not in dirty]
    if plain and not ok_bits:
        # 没给计数又什么都没报：只敢说「没报问题」，不说成「对上了」（零条发现 ≠ 对上了）
        names = []
        for rid in plain:
            if _noun(rid) not in names:
                names.append(_noun(rid))
        tail.append(ReportLine(text=_BULLET + "没报问题的：" + "、".join(names) + "。", kind="detail"))
    for idx, f in soft[: lim["max_todo"]]:
        # 2026-12-02 用户「越简洁越好」：出处不再括在句尾（AI 的那几条括出来的是「（AI 核对）」，10-15 起不说 AI 怎么干的活）；
        # 出处在这一行的悬停里，双击照旧跳过去
        tail.append(ReportLine(text=_BULLET + "要留意：" + _sentence(f, lim), kind="item", finding=idx,
                               tip=_place_of(f, cfg)))
    if len(soft) > lim["max_todo"]:
        tail.append(ReportLine(text=_BULLET + f"另有 {len(soft) - lim['max_todo']} 条要留意的没逐条列出来。",
                               kind="detail"))
    phrases: list[str] = []
    n_of: dict[str, int] = {}
    tips: list[str] = []
    for _idx, f in cannot:
        phrase = _cannot_phrase(f)
        msg = _one_line(_get(f, "message"))
        if msg and msg not in tips:
            tips.append(msg)
        if phrase:
            if phrase not in phrases:
                phrases.append(phrase)
            n_of[phrase] = n_of.get(phrase, 0) + 1
    if ("没有生产任务单" in phrases or "没有料单" in phrases) and _BOTH_MISSING in phrases:
        phrases.remove(_BOTH_MISSING)       # 「没有生产任务单」已经说了它
    if phrases:
        shown = phrases[: lim["max_cannot"]] if lim["max_cannot"] else phrases
        more = f"等 {len(phrases)} 类" if len(shown) < len(phrases) else ""
        # 同一个原因让几项没核成时把项数带上（条数一个不藏，只是不刷屏）；
        # 短语之间用「；」隔开：短语自己里面有「、」（「客户、供方只有一边写了」）
        said = [_phrase_said(p, n_of.get(p, 0)) for p in shown]
        tail.append(ReportLine(text=_BULLET + "没核：" + "；".join(said) + more + "。", kind="detail",
                               tip="\n".join(tips)))
    # 开场那一句：有问题说几处；没问题、又有对上了 / 没报问题 / 要留意的，说「没发现问题」；
    # **一样都没核成**（只有「没核」那一行）不许说成「没发现问题」——零条发现 ≠ 对上了（2026-09-15 那条）
    if main:
        opening = f"发现 {len(main)} 处问题："
    elif phrases and not (ok_bits or (plain and not ok_bits) or soft):
        opening = "这一次什么都没核成。"
    else:
        opening = "没发现问题。"
    out[head_at] = ReportLine(text=opening, kind="head")
    if tail:
        _add(out, "")
        _add(out, "其余", "head")
        out.extend(tail)

    while out and not out[-1].text:
        out.pop()
    return out


def build(findings, *, checked_rules=(), tallies=(), scope: str = "",
          heading: str = "", when: str = "", cfg: dict | None = None, focus_lines=()) -> str:
    """出一份核对报告（纯文本，可直接复制发走）。就是 `build_lines` 拼起来的，两处不会出现不一样的报告。

    - `findings`：这一次的发现（`CheckFinding` 或库里取出来的字典都认）；`checked_rules`：跑了哪几条规则；
    - `tallies`：规则自报的「真比了多少项」，没有就传空；`scope`：这次拿什么对什么（`describe_boxes`）；
    - `heading` / `when`：抬头与时间（`when` 留空取北京时间此刻）；`focus_lines`：核对要求读成了什么。
    """
    return "\n".join(line.text for line in build_lines(
        findings, checked_rules=checked_rules, tallies=tallies, scope=scope,
        heading=heading, when=when, cfg=cfg, focus_lines=focus_lines))
