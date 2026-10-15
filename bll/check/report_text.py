"""核对报告——把一次核对写成一段能直接发出去的话（2026-09-15 立，2026-09-20 换形状）。

2026-09-20 用户给了新范本并拍板「核对完只给用户看报告，现在的错误表可以弃用」。
报告因此成为**唯一的展示面**，形状改成两节：

    一、要核实的      —— 逐条编号，带「应为 / 实际」两行
    二、其他可关注的  —— 对上了什么 + 软提醒 + 这一次没核成的

范本里还有一节「必改项（你已确认）」，**核对页不出**：那一节装的是用户在对话里
给的那句指令（「粗磨边改为精磨边」），核对页没有对话、没有那句指令，
硬填一个「你已确认」是假话。要出三节，由手里有指令的那条路自己在前面加。

另一处与范本不同的是**符号**：范本用 ⚠️ ✓ → ～，那几个撞铁律 5，而且
`bll/ai/sanitize.py` 会剥、`tests/test_plain_text_ui.py` 会扫——照抄出来的报告走
对话那条路会被剥成半残。当天用户拍板守铁律 5，落成 `_MARKS` 里那几个纯文字词。

纯函数、零 Qt、只读（铁律 9）——核对页与对话那条路共用这一份。
要让报告里的行**能点着跳回出错的地方**（同日用户第 2 条）用 `build_lines`，
它给的每一行都带着自己是从哪条发现来的。

为什么非得有「对上了什么」那一段
--------------------------------
2026-09-15 用真文件取证（`samples/` 里 26 打头的那两份山东冠鲁 Excel，正是用户报
「核对两个 excel 竟然有 9 处没核对上」的那两份）：系统其实把范本第（一）节整节都
对出来了，一个数不差——8 个价档逐档对上、料单 75 行 0 行跳过、合计 622384.45 元
与合同写的一致、定金 19000 ＋ 余款 603384.45 也自洽。**而界面上它一个字都没说**，
只列了 9 条「任务单未提供」「没有图纸」之类的说明。于是干成的活看不见、
没得干的活列了 9 遍，看上去就像「这系统啥也没核出来，不如直接上 AI」。

所以这一段不是装点门面，它是**这次核对到底干了什么**的正面回答。
用户那句「需要考虑直接走 ai 核对了」的成因在呈现，不在规则——真换成 AI 去做
这 8 个价档的对账，反而丢掉了确定性（铁律 1）。
（2026-09-20 起它并进第二节，判据一个字没动——范本就是这么排的。）

三条不许退的口径
----------------
1. **零条发现 ≠ 对上了**。「比了 75 行行行都对」和「那几列压根没值、一项都没比」
   在发现列表里长得一模一样。所以那一段只把**报过计数**（`CheckTally`）的规则写成
   「比了 N 行，都对」；没报计数的只说「跑完没报问题」，绝不替它吹成「都对」
   （同 data_root 那条「全程没有一句话说过这不是云库」的教训）。
2. **一个数都不重算**。面积、金额、条数全部原样取自发现与计数，本模块只做排版。
3. **「没核成」按原因归拢，但不合并语义**。7 条「任务单未提供，无法核对 X」收成
   一行，靠的是**原文第一个逗号之前那一截逐字相同**——不是我们判断它们是一回事。
   原因文字逐字取自发现本身。

**按库里那一单核对（`from_db`）没有计数**：`CheckTally` 不落库（共库上 `erpf_app`
没有 ALTER 权限，给 check_runs 加列会让所有客户端连不上库）。那条路出的报告
第一节只会说「跑完没报问题」，这是如实的，不要为了好看去反推。
"""

from __future__ import annotations

from dataclasses import dataclass

from bll.check.present import bucket_of, clip

#: 排版用的缩进（UI 纯文字，不用符号图标——铁律 5）
_BULLET = "　· "
_INDENT = "　　"

#: 标记词。**要换符号只改这一处。**
#:
#: 2026-09-20 用户给了一份范本，里面用的是 ⚠️ ✓ → ～。那几个撞铁律 5（禁 emoji、
#: 禁象形字符，箭头是被点名的那一类），而且不只是规矩写着：`bll/ai/sanitize.py`
#: 在交付前会把它们剥掉、`tests/test_plain_text_ui.py` 会扫界面文案——照抄那套符号，
#: **走对话那条路出来的报告会被自动剥成半残**。当天用户拍板「纯文字，守铁律 5」，
#: 于是落成下面这几个词。真要放行符号，改这一处**并且**同时松开那两道闸门。
_MARKS = {
    "error": "必改",
    "warn": "要核实",
    "expect": "应为",
    "actual": "实际",
}


@dataclass
class ReportLine:
    """报告的一行，**带着它是从哪条发现来的**。

    为什么报告不能再是一整段字符串（2026-09-20 用户第 1、2 条）：错误表要弃用、
    报告成为唯一的展示面，而用户同时要「点一下就跳到出错的位置」——
    一段纯文本点不了。所以每一行记住自己对应 `findings` 里第几条，
    界面照着 `finding >= 0` 决定哪几行可点（`bll/check/locate.plan_for` 接着算去哪）。

    `text` 仍是纯文本，`build()` 把它们拼起来就是原来那份可直接复制发走的报告。
    """

    text: str
    kind: str = "text"      # title / meta / head / item / detail / table / tail
    finding: int = -1       # 对应 findings 里第几条；-1 = 不对应任何一条


#: 缺省上限。真值取 `config/check_rules.yaml` 的 `presentation.report`（铁律 4）
#: `example_chars` 缺省 0 = **不截**。报告是拿去发给人的东西，读者没有「点开看全文」
#: 那一步，半句话比啰嗦严重得多（同 CLAUDE.md 回答长度那条的口径）。留这个旋钮
#: 只为现场真遇到超长说明时能收一收。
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
    """发现有两种形态：引擎里是 CheckFinding（`where`），库里取出来是字典
    （`where_text`）。两边都要认（原先 `engine.highlights` 也这么认，那个函数 2026-10-04 删了）。"""
    for name in names:
        value = f.get(name) if isinstance(f, dict) else getattr(f, name, None)
        if value:
            return str(value).strip()
    return ""


def _reason_key(message: str) -> str:
    """把一条「没核成」的说明切出**原因**那一截，用来归拢同因的几条。

    切法是结构性的：取第一个「，」或「：」之前的部分。不认词、不判语义
    ——「任务单未提供」这几个字是发现自己写的，不是我们贴上去的标签。
    切不出来（整句没有分隔）就用整句，那样它自成一组、原样端出来。
    """
    text = (message or "").strip()
    for sep in ("，", "："):
        head = text.split(sep, 1)[0]
        if head and head != text:
            text = head
    return text


def _one_line(text) -> str:
    """一条发现里的换行并成「 / 」：报告一条一行，原文里带换行（AI 摘的多行原文）时后面几行会顶格、把缩进打乱
    （2026-10-14 真跑）。字一个不改，只换换行。"""
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    return " / ".join(lines)


def _add(out: list, text: str, kind: str = "text", finding: int = -1) -> None:
    out.append(ReportLine(text=text, kind=kind, finding=finding))


def _place_of(f, cfg: dict | None) -> str:
    """一条发现的出处，写进报告那一行的括号里。

    **走 `location_cells` 那一份判据，不自己拆 `where`**（2026-09-20 实测踩到）：
    跨框发现的 `where` 是「核对框 1 · A　对　核对框 2 · B」两边拼起来的一句话，
    而 2026-09-16 用户拍板「核对框 1 为范本，检查核对框 2 的错误，这样依旧只用弹出
    一个文件」——被查的是哪一侧存在 `at_where` 里。自己 `split_where` 会把**范本那侧**
    的文件名与位置摆出来，于是报告点名让人去翻一份不相干的单据，
    双击打开的却是另一份。行号（`at_hint`）也在这一份判据里。
    """
    from bll.check.present import location_cells

    name, at = location_cells(
        _get(f, "where", "where_text"),
        source_file=_get(f, "source_file", "source_ref"),
        severity=_get(f, "severity"),
        at_hint=_get(f, "at_hint"),
        at_where=_get(f, "at_where"),
        cfg=cfg)
    return "　".join(x for x in (name, at) if x)


def _opening(n_main: int, n_cannot: int, n_ok: int) -> str:
    """开场那一句。**数全部来自分桶，一个不重算**（铁律 1）。

    范本开头是「核完啦，问题不少，先给你摆一下差异」——一句话交代这一趟的结果。
    在此之前报告直接从抬头进第一节，读的人得自己数有几条才知道严不严重。
    """
    if not n_main and not n_cannot:
        return "核完了：这一次没有要核实的，也没有没核成的。"
    bits = []
    if n_main:
        bits.append(f"要核实的 {n_main} 处")
    if n_ok:
        bits.append(f"对上了 {n_ok} 项")
    if n_cannot:
        bits.append(f"没核成的 {n_cannot} 类")
    # 2026-09-28 铁律 12：「下面逐条摆出来」是指路的尾巴，删；一句话交代结果就停
    return "核完了：" + "，".join(bits) + "。"


def build_lines(findings, *, checked_rules=(), tallies=(), scope: str = "",
                heading: str = "", when: str = "", cfg: dict | None = None) -> list:
    """出报告的那几行，**每行带着它对应的发现下标**（见 `ReportLine`）。

    2026-09-20 用户给了新格式，报告改成**两节**：

        一、要核实的      —— 逐条编号，带「应为 / 实际」两行
        二、其他可关注的  —— 对上了什么 + 软提醒 + 这一次没核成的

    **「必改项（你已确认）」那一节核对页不出**（当天用户拍板）：范本里它装的是
    「粗磨边改为精磨边」——那来自用户在对话里给的那句指令，不是规则查出来的。
    核对页没有对话、没有那句指令，硬填一个「你已确认」是假话（铁律 6 那一族）。
    对话那条路手里有指令，要出三节由它自己在前面加一节，这里不留空壳参数
    ——没人填的旋钮比没有旋钮糟。

    原先的「一、对得上的」整节并进了第二节：范本就是这么排的（✓ 一致的那几项
    摆在第三节「其他可关注点」里），而且它本来就不是这一趟的重点。
    **那一节的判据一个字没动**——仍由计数（`CheckTally`）说了算、不由「有没有发现」
    说了算，2026-09-15 立的那三条口径原样在下面。
    """
    from bll.check.rules import rule_title
    from bll.clock import now_str

    lim = _limits(cfg)
    rows = list(findings or [])
    checked = [str(r) for r in (checked_rules or [])]
    tally_of = {str(getattr(t, "rule_id", "") or ""): t for t in (tallies or [])}

    # 分桶。**带着下标一起走**——报告要能点回原来那一条（用户第 2 条）
    tagged = [(i, f, bucket_of(_get(f, "severity"), cfg=cfg, rule_id=_get(f, "rule_id"))) for i, f in enumerate(rows)]
    todo = [(i, f) for i, f, b in tagged if b == "todo"]
    cannot = [(i, f) for i, f, b in tagged if b == "cannot_check"]
    # info 那几条是「可关注」不是「要核实」：范本把结构胶颜色、尺寸方向这类摆在第三节，
    # 不与 Z101/Z106 那种真对不上的混在一起。分开只看 severity，不认词。
    main = [(i, f) for i, f in todo if _get(f, "severity") != "info"]
    soft = [(i, f) for i, f in todo if _get(f, "severity") == "info"]
    dirty = {_get(f, "rule_id") for f in rows}
    n_bad_of: dict[str, int] = {}
    for _i, f in main:
        rid = _get(f, "rule_id")
        n_bad_of[rid] = n_bad_of.get(rid, 0) + 1

    # ── 第二节要用的「对上了」先算出来（开场那句要报它的条数） ──────────
    counted, plain = [], []
    for rid in checked:
        t = tally_of.get(rid)
        if t is not None and (int(getattr(t, "compared", 0)) > 0 or getattr(t, "note", "")):
            counted.append((rid, t))
        elif t is None and rid not in dirty:
            plain.append(rid)             # 没给计数又什么都没报：只敢说「跑完没报问题」
        # 其余两种都不在这一节露面：
        # · 有计数但自报「一项都没比」——它没对上任何东西，没核成那一段已写明为什么；
        # · 没计数却报过东西——它要说的话在第一节，这里替它说「对上了」就是编。

    out: list = []
    _add(out, heading or "核对报告", "title")
    _add(out, f"时间：{when or now_str()}", "meta")
    if scope:
        _add(out, f"比的是：{scope}", "meta")
    # 开场那句的数（2026-10-14 真跑查出两处不准）：「对上了」只数这一趟真对上、没报过问题的规则
    # （报过问题的那几条在第二节写「其中 N 处对不上」，不算对上了）；「没核成的 N 类」数的是归拢后的类，不是条数
    n_ok = sum(1 for rid, _t in counted if not n_bad_of.get(rid))
    n_kinds = len({_reason_key(_get(f, "message")) for _i, f in cannot})
    _add(out, _opening(len(main), n_kinds, n_ok), "meta")
    _add(out, "")

    # ── 一、要核实的 ────────────────────────────────────────────────
    _add(out, f"一、要核实的（{len(main)} 处）" if main else "一、要核实的：没有", "head")
    shown = 0
    for n, (idx, f) in enumerate(main, start=1):
        if shown >= lim["max_todo"]:
            _add(out, _BULLET + f"另有 {len(main) - shown} 处没逐条列出来。", "detail")
            break
        shown += 1
        mark = _MARKS["error"] if _get(f, "severity") == "error" else _MARKS["warn"]
        place = _place_of(f, cfg)
        head = f"{n}. [{mark}] {rule_title(_get(f, 'rule_id'))}"
        _add(out, head + (f"（{place}）" if place else ""), "item", idx)
        body = clip(_one_line(_get(f, "message")), lim["example_chars"])
        if body:
            _add(out, _INDENT + body, "detail", idx)
        # 「应为 / 实际」= 范本那张对照表落得了地的那一半。**两边都原样取自发现**，
        # 一个字不算、一个数不凑（铁律 1）。发现没带这两格就不摆——
        # 编一张看着很像真的对照表，比没有表严重得多。
        expect, actual = _one_line(_get(f, "expected")), _one_line(_get(f, "actual"))
        if expect and actual and expect in body and actual in body:
            expect = actual = ""        # 两边的原话这一句里都已经摆着了（AI 的比对就是这样）：不再印一遍
        if expect:
            _add(out, _INDENT + f"{_MARKS['expect']}：{expect}", "table", idx)
        if actual:
            _add(out, _INDENT + f"{_MARKS['actual']}：{actual}", "table", idx)
    _add(out, "")

    # ── 二、其他可关注的 ────────────────────────────────────────────
    _add(out, "二、其他可关注的", "head")
    wrote = False
    for rid, t in counted:
        n, unit = int(getattr(t, "compared", 0)), str(getattr(t, "unit", "") or "项")
        bad = n_bad_of.get(rid, 0)
        if not n:
            said = f"{rule_title(rid)}：核过"
        elif bad:
            # 2026-09-28 铁律 12：「（见上）」是指路，删（与抬头那句「下面逐条摆出来」同一刀）
            said = f"{rule_title(rid)}：比了 {n} {unit}，其中 {bad} 处对不上"
        else:
            said = f"{rule_title(rid)}：比了 {n} {unit}，都对"
        skipped = int(getattr(t, "skipped", 0) or 0)
        if skipped:
            # 跳过的不许闷着——那几项是**没比**，不是「比过且没问题」
            said += f"（另有 {skipped} {unit}缺值没比）"
        note = str(getattr(t, "note", "") or "")
        _add(out, _BULLET + said + (f"　{note}" if note else ""), "detail")
        wrote = True
    if plain:
        names = "、".join(rule_title(r) for r in plain)
        _add(out, _BULLET + f"另有 {len(plain)} 条规则跑完没报问题：{names}"
                            "（这几条没给出比了多少项）", "detail")
        wrote = True
    for idx, f in soft[: lim["max_todo"]]:
        place = _place_of(f, cfg)       # 同上：出处的判据只此一份
        said = clip(_one_line(_get(f, "message")), lim["example_chars"])
        _add(out, _BULLET + (f"{said}（{place}）" if place else said), "item", idx)
        wrote = True
    if len(soft) > lim["max_todo"]:
        # 超出上限的也要说一句（2026-09-25 P9 验收查出）：原先这里只切片、一个字不提，
        # 与模板那句「一条都不会悄悄消失」、与第一节 / 没核成那两处的写法都对不上
        _add(out, _BULLET + f"另有 {len(soft) - lim['max_todo']} 条可关注的没逐条列出来。", "detail")
    # 没核成的：按原因归拢（靠原文第一个逗号之前那一截逐字相同，不认词、不判语义）
    groups: dict[str, list] = {}
    for idx, f in cannot:
        groups.setdefault(_reason_key(_get(f, "message")), []).append((idx, f))
    for key, fs in list(groups.items())[: lim["max_cannot"]]:
        if len(fs) == 1:
            idx, f = fs[0]
            _add(out, _BULLET + clip(_one_line(_get(f, "message")), lim["example_chars"]), "detail", idx)
        else:
            names: list[str] = []
            for _i, f in fs:
                name = rule_title(_get(f, "rule_id"))
                if name not in names:
                    names.append(name)          # 同一条规则报了两次，名字只印一遍
            # 归拢成一行的也要**挂着其中一条**：不挂的话这一行既点不动、也不算数
            # （界面按 `finding >= 0` 判可点、按它换算分区可见性）。挂第一条，
            # 它们本来就是同因同类的几条。
            _add(out, _BULLET + f"{key}——这 {len(fs)} 条没跑：{'、'.join(names)}",
                 "detail", fs[0][0])
        wrote = True
    if len(groups) > lim["max_cannot"]:
        _add(out, _BULLET + f"另有 {len(groups) - lim['max_cannot']} 类没列出来。", "detail")
    if not wrote:
        _add(out, _BULLET + "没有别的要说的。", "detail")

    # ── 结尾 ────────────────────────────────────────────────────────
    # 范本末尾问「要不要我直接按这套改动生成新版合同」。**那个能力现在没有**
    # ——按核对发现改出一版合同，系统做不到，写出来就是空头支票（铁律 3 那一族：
    # 不承诺做不到的事）。所以结尾只说「哪几条得人来定」。
    # 2026-09-28 铁律 12：原先还接一句「双击一条可以跳到原件里…」教人怎么操作，
    # 那是用法说明，删；「规则只能指出…得人拍板」是解释，也删。只留这一趟的结论。
    if main:
        _add(out, "")
        n = min(len(main), lim["max_todo"])
        which = "、".join(str(i) for i in range(1, n + 1))
        _add(out, f"上面第 {which} 条要你来定。", "tail")

    while out and not out[-1].text:
        out.pop()
    return out


def build(findings, *, checked_rules=(), tallies=(), scope: str = "",
          heading: str = "", when: str = "", cfg: dict | None = None) -> str:
    """出一份核对报告（纯文本，可直接复制发走）。

    - `findings`：这一次的发现，`CheckFinding` 或库里取出来的字典都认。
    - `checked_rules`：这一次跑了哪几条规则（`CheckReport.checked_rules`）。
    - `tallies`：`CheckReport.tallies`，规则自报的「真比了多少项」。没有就传空。
    - `scope`：一句话说明这次拿什么对什么（`from_files.describe_boxes` 的产物）。
    - `heading` / `when`：抬头与时间。`when` 留空自动取厂里的此刻（北京时间）。

    **这一份就是 `build_lines` 拼起来的**，两处不会出现不一样的报告。
    要让报告里的行能点，用 `build_lines`。
    """
    return "\n".join(line.text for line in build_lines(
        findings, checked_rules=checked_rules, tallies=tallies, scope=scope,
        heading=heading, when=when, cfg=cfg))
