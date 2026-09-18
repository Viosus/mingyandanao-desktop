"""核对报告 · 简单版——把一次核对写成一段能直接发出去的话（2026-09-15 用户拍板）。

用户给了一份手写范本（山东冠鲁那一单，料单对合同），要求「**比这个范本更简洁**」。
范本的骨架是三节：**对得上的 / 需要确认的 / 没核成的**。
本模块就出这三节，纯函数、零 Qt、只读（铁律 9）——核对页与将来的导出共用一份。

为什么非得有第一节「对得上的」
------------------------------
2026-09-15 用真文件取证（`samples/` 里 26 打头的那两份山东冠鲁 Excel，正是用户报
「核对两个 excel 竟然有 9 处没核对上」的那两份）：系统其实把范本第（一）节整节都
对出来了，一个数不差——8 个价档逐档对上、料单 75 行 0 行跳过、合计 622384.45 元
与合同写的一致、定金 19000 ＋ 余款 603384.45 也自洽。**而界面上它一个字都没说**，
只列了 9 条「任务单未提供」「没有图纸」之类的说明。于是干成的活看不见、
没得干的活列了 9 遍，看上去就像「这系统啥也没核出来，不如直接上 AI」。

所以这一节不是装点门面，它是**这次核对到底干了什么**的正面回答。
用户那句「需要考虑直接走 ai 核对了」的成因在呈现，不在规则——真换成 AI 去做
这 8 个价档的对账，反而丢掉了确定性（铁律 1）。

三条不许退的口径
----------------
1. **零条发现 ≠ 对上了**。「比了 75 行行行都对」和「那几列压根没值、一项都没比」
   在发现列表里长得一模一样。所以第一节只把**报过计数**（`CheckTally`）的规则写成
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

from bll.check.present import bucket_of, clip, split_where

#: 排版用的缩进（UI 纯文字，不用符号图标——铁律 5）
_BULLET = "　· "
_INDENT = "　　"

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
    （`where_text`）。两边都要认——口径同 `engine.highlights`。"""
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


def build(findings, *, checked_rules=(), tallies=(), scope: str = "",
          heading: str = "", when: str = "", cfg: dict | None = None) -> str:
    """出一份简单版核对报告（纯文本，可直接复制发走）。

    - `findings`：这一次的发现，`CheckFinding` 或库里取出来的字典都认。
    - `checked_rules`：这一次跑了哪几条规则（`CheckReport.checked_rules`）。
    - `tallies`：`CheckReport.tallies`，规则自报的「真比了多少项」。没有就传空。
    - `scope`：一句话说明这次拿什么对什么（`from_files.describe_boxes` 的产物）。
    - `heading` / `when`：抬头与时间。`when` 留空自动取厂里的此刻（北京时间）。
    """
    from bll.check.rules import rule_title
    from bll.clock import now_str

    lim = _limits(cfg)
    rows = list(findings or [])
    checked = [str(r) for r in (checked_rules or [])]
    tally_of = {str(getattr(t, "rule_id", "") or ""): t for t in (tallies or [])}

    todo = [f for f in rows if bucket_of(_get(f, "severity"), cfg=cfg) == "todo"]
    cannot = [f for f in rows if bucket_of(_get(f, "severity"), cfg=cfg) == "cannot_check"]
    dirty = {_get(f, "rule_id") for f in rows}

    out: list[str] = [heading or "核对报告"]
    out.append(f"时间：{when or now_str()}")
    if scope:
        out.append(f"比的是：{scope}")
    out.append("")

    # ── 一、对得上的 ────────────────────────────────────────────────
    out.append("一、对得上的")
    # **第一节由「计数」说了算，不由「有没有发现」说了算。**
    # 一条规则完全可以一半对得上、一半没核成——`contract-vs-material` 就是：
    # 8 个价档逐档对上（该进这一节），同时合同上那两行粘附框/切边料单里没有对应量
    # （该进第三节）。原先按「这条规则报过东西就整条不提」写，结果这一单最实打实的
    # 一条对账从报告里整条消失了。范本那份手写报告正是把同一件事拆在两节里说的。
    n_bad_of: dict[str, int] = {}
    for f in todo:
        rid = _get(f, "rule_id")
        n_bad_of[rid] = n_bad_of.get(rid, 0) + 1
    counted, plain = [], []
    for rid in checked:
        t = tally_of.get(rid)
        if t is not None and (int(getattr(t, "compared", 0)) > 0 or getattr(t, "note", "")):
            counted.append((rid, t))
        elif t is None and rid not in dirty:
            plain.append(rid)             # 没给计数又什么都没报：只敢说「跑完没报问题」
        # 其余两种都不在这一节露面：
        # · 有计数但自报「一项都没比」——它没对上任何东西，第三节已写明为什么；
        # · 没计数却报过东西——它要说的话在第二、三节，这里替它说「对上了」就是编。
    for rid, t in counted:
        n, unit = int(getattr(t, "compared", 0)), str(getattr(t, "unit", "") or "项")
        bad = n_bad_of.get(rid, 0)
        if not n:
            head = f"{rule_title(rid)}：核过"
        elif bad:
            head = f"{rule_title(rid)}：比了 {n} {unit}，其中 {bad} 处对不上（见下）"
        else:
            head = f"{rule_title(rid)}：比了 {n} {unit}，都对"
        skipped = int(getattr(t, "skipped", 0) or 0)
        if skipped:
            # 跳过的不许闷着——那几项是**没比**，不是「比过且没问题」
            head += f"（另有 {skipped} {unit}缺值没比）"
        note = str(getattr(t, "note", "") or "")
        out.append(_BULLET + head + (f"　{note}" if note else ""))
    if plain:
        names = "、".join(rule_title(r) for r in plain)
        out.append(_BULLET + f"另有 {len(plain)} 条规则跑完没报问题：{names}"
                             "（这几条没给出比了多少项）")
    if not counted and not plain:
        out.append(_BULLET + "这一次没有哪一条规则是跑完又没报问题的。")
    out.append("")

    # ── 二、要处理的 ────────────────────────────────────────────────
    out.append(f"二、要处理的（{len(todo)} 处）" if todo else "二、要处理的：没有")
    # 按规则归组：同一条规则报了 5 处，规则名与「共比了多少项」只印一遍
    # ——范本那种手写报告就是这么排的，逐条重复印是最容易把人劝退的地方。
    by_rule: dict[str, list] = {}
    for f in todo:
        by_rule.setdefault(_get(f, "rule_id"), []).append(f)
    shown = 0
    for rid, fs in by_rule.items():
        worst = "错误" if any(_get(f, "severity") == "error" for f in fs) else "提醒"
        t = tally_of.get(rid)
        extra = ""
        if t is not None and int(getattr(t, "compared", 0)) > 0:
            extra = f"，这条共比了 {int(t.compared)} {t.unit}"
        # 文件名放哪儿（2026-09-16）：这一组全来自同一份单据时写进抬头，逐条就不必重复；
        # 来自好几份时逐条写在前面——不然读报告的人不知道该去翻哪一份。
        # 报告里文件名**不收字**：它是拿去发给人的，读者没有「点开看全文」那一步。
        places = [split_where(_get(f, "where", "where_text"),
                              source_file=_get(f, "source_file", "source_ref")) for f in fs]
        files = []
        for name, _at in places:
            if name and name not in files:
                files.append(name)
        # **抬头点名一份单据，必须组里每一条都确实来自它**（2026-09-16 复核捞出来的）。
        # 原先只判 `len(files) == 1`，而 `files` 只收「拆得出文件名」的那几条——
        # 拆不出的（`核对框 2 × 核对框 1` 这种收成一条的形态）既不计入也不排除，
        # 于是「组里只有一条带文件名」和「组里每条都是这份文件」完全等价。
        # 实跑复现：box-piece-diff 一组两条，一条是尺寸差（有文件名）、
        # 一条是「核对框 2 有 708 个编号核对框 1 里没有」（任务单那一侧的事，没有文件名），
        # 报告出的却是「两框逐片对账（甲料单.xls） 2 处」——**点名让人去翻一份不相干的单据**。
        # 报告是拿去发给人的，读者没有第二处可核对（2026-09-15 那条口径）。
        head_file = (f"（{files[0]}）"
                     if len(files) == 1 and all(name for name, _ in places) else "")
        out.append(f"{_BULLET}[{worst}] {rule_title(rid)}{head_file} {len(fs)} 处{extra}")
        for f, (name, at) in zip(fs, places):
            if shown >= lim["max_todo"]:
                break
            shown += 1
            lead = name if not head_file and name else ""
            body = "　".join(x for x in (lead, at, _get(f, "message")) if x)
            out.append(_INDENT + body)
    if len(todo) > lim["max_todo"]:
        out.append(_BULLET + f"另有 {len(todo) - lim['max_todo']} 处没逐条列出，见发现表。")
    out.append("")

    # ── 三、没核成的 ────────────────────────────────────────────────
    out.append(f"三、没核成的（{len(cannot)} 项）" if cannot else "三、没核成的：没有")
    groups: dict[str, list] = {}
    for f in cannot:
        groups.setdefault(_reason_key(_get(f, "message")), []).append(f)
    for key, fs in list(groups.items())[:lim["max_cannot"]]:
        if len(fs) == 1:
            out.append(_BULLET + clip(_get(fs[0], "message"), lim["example_chars"]))
            continue
        names: list[str] = []
        for f in fs:
            name = rule_title(_get(f, "rule_id"))
            if name not in names:
                names.append(name)          # 同一条规则报了两次，名字只印一遍
        out.append(_BULLET + f"{key}——这 {len(fs)} 条没跑：{'、'.join(names)}")
    if len(groups) > lim["max_cannot"]:
        out.append(_BULLET + f"另有 {len(groups) - lim['max_cannot']} 类没列出来，见发现表。")

    while out and not out[-1]:
        out.pop()
    return "\n".join(out)
