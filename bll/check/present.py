"""核对结果怎么摆给人看——**纯显示层，一个字符都不回写**（2026-09-14）。

管两件事：出处怎么拆（`split_where`）、一条发现该进哪个分区（`bucket_of`）。
（结论那一句 `verdict_line` 2026-09-17 起没人上屏，2026-10-04 删。）都是纯函数、零 Qt（铁律 9），
核对页与将来别的消费方共用一份。**跳转定位在隔壁 `bll/check/locate.py`**，
那一头要连库、要读磁盘，和这里的纯字符串加工分开放。

为什么要单独一个模块
--------------------
用户报「核对功能晦涩难懂」。实跑取证，位置列长这样：

    料单「E:\\GlassAgents出差包\\明之言ERPF系统\\samples\\26.8.13山东冠鲁歇甲城料单带单价.xls」/1-玻璃单/表尾备注

60 个字符的绝对路径打头，而列宽被 `ui/styles/loader.mark_table` 全局钉死在 320px、
表格又是 `setWordWrap(False)` ——真正有用的「/1-玻璃单/表尾备注」正好被截在看不见的地方。
5 条复尺发现里 5 条都以同一串路径开头，看上去一模一样。

**2026-09-16 补**：同一个函数还漏掉了跨框与 AI 那一族出处（前面多一段
「核对框 N / 」），整条落进兜底分支——「哪份文件」恒空、九十几个字顶满
「哪一处」。用户报的「没有指出问题的位置」就是它，见 `_BOX_RE` 的留档。

**为什么不直接改 `bll/check/rules._ml_where` 把路径缩掉**
--------------------------------------------------------
因为 `where` 落库成 `check_findings.where_text` 之后，**它是「忽略」功能的持久化签名**：
`check_dismissals` 存的就是 `(rule_id, where_text)` 两列，`bll/check/dismiss.py:36-39` 写、
`:66-71` 套。改 `where` 的文案格式 = 现场已经忽略过的发现**全部复活**。

所以这次改造的第一原则是：**库里存的 `where_text` 一个字符不动，可读化全部放在显示层。**
本模块就是那个显示层，只读不写、纯函数、零 Qt（铁律 9），核对页与将来别的消费方共用一份。

口径
----
- **拆成两段**：「在哪份」（文件名，去掉目录）与「在哪处」（表 / 行 / 编号 / 页）。
  文件名口径与 `bll/check/cross_box.py:95` 已有的 `Path(...).name` 一致——在此之前
  `_ml_where` 用完整路径、`cross_box` 用文件名，同一个界面上两种写法。
- **认不出就原样端出来**，绝不丢信息（铁律 3）。`where` 的形态有十来种（见 `_split_one`），
  规则各自手拼，没有统一语法；这里只认已知的几种，其余整串塞进「在哪处」。
- `source_file` 优先：它是结构化字段，比从 `where` 里抠路径可靠。任务单那一路
  `_ts_where` 压根不把路径写进 `where`（只写单号；2026-10-23 起写订单号与页码），这时「在哪份」只能靠 `source_file`。
- 跨框发现的出处是「A　对　B」（`cross_box.py:265` 用全角空格拼的），两边各自再拆一次。
"""

from __future__ import annotations

import re
from pathlib import Path

#: 跨框比对把两边的出处拼成一条时用的分隔（全角空格夹「对」，见 cross_box.py:265/276/365）
_PAIR_SEP = "　对　"

#: `where` 里的分段符。拼的时候是「/」，显示成「 · 」读起来松快些
_PART_SEP = "/"
_SHOW_SEP = " · "

#: 「核对框 N」这一段（2026-09-16）。**这是这次修的主症**：
#: `cross_box.index_box` 把框号拼在出处最前面（`f"{idx.label} / 料单「…」/…"`，
#: cross_box.py:137/141），`ai_review` 也是（`f"{va.box} / {va.name} / …"`，
#: ai_review.py:725/753）。而 `_split_one` 只判「料单「/表「/任务单 /合同 /图纸 」
#: 五种**开头**，多了这一段就全部落进兜底 `return ("", where)`——于是
#: **凡是框对框比出来的发现（也就是核对页的主路），「哪份文件」恒空、
#: 九十几个字的整串顶满「哪一处」那一格**，再被列宽截成开头二十来个字。
#: 用户 2026-09-16 报的「没有指出问题的位置」就是它。
#: 框号不丢——剥下来接在「哪一处」最前面，读者仍看得出是哪个框。
_BOX_RE = re.compile(r"核对框\s*\d+")

#: 兜底时用来认「这一段像不像个文件名」（AI 那一族出处是「核对框1 / 文件名 / 字段」，
#: 没有「料单「」这种前缀）。只认后缀，认不出就不当文件——不猜（铁律 3）。
_FILE_SUFFIXES = (".xls", ".xlsx", ".xlsm", ".csv", ".pdf", ".docx", ".doc",
                  ".dwg", ".dxf", ".png", ".jpg", ".jpeg", ".bmp")


def _basename(text: str) -> str:
    """路径取文件名；不是路径就原样返回。"""
    text = (text or "").strip()
    if not text:
        return ""
    if "\\" in text or "/" in text:
        name = Path(text).name
        # 「料单 × 关联任务单 汇总」这种带斜杠的普通话不该被切
        return name or text
    return text


def _split_one(where: str) -> tuple[str, str]:
    """拆一条（不含「　对　」）出处 → (在哪份, 在哪处)。认不出就 ("", 原串)。

    先把「核对框 N / 」这一段剥掉再交给 `_split_plain`，剥下来的框号接回
    「在哪处」的最前面（见 `_BOX_RE` 的留档）。`where` 原串一个字符不动——
    它是 `check_dismissals` 的忽略签名（`bll/check/dismiss.py:36-39`），
    这里只是显示层的加工。
    """
    where = (where or "").strip()
    if not where:
        return "", ""

    head, sep, rest = where.partition(" / ")
    if sep and rest and _BOX_RE.fullmatch(head.strip()):
        at_file, at = _split_plain(rest.strip())
        box = head.strip()
        return at_file, _SHOW_SEP.join([box, at]) if at else box

    return _split_plain(where)


def _split_plain(where: str) -> tuple[str, str]:
    """拆一条**已经剥掉框号**的出处。认不出就 ("", 原串)。"""
    where = (where or "").strip()
    if not where:
        return "", ""

    # 料单「<路径>」/<表>/<行>，以及通用表格比对的 表「<路径>」/<工作表>/第 N 行（键=值）；
    # 图纸「<路径>」/玻璃编号 X（2026-11-04 起图纸上读出的玻璃也参与跨框逐片比对，`cross_box.index_box`）
    for prefix in ("料单「", "表「", "图纸「"):
        if where.startswith(prefix) and "」" in where:
            head, _, tail = where[len(prefix):].partition("」")
            parts = [p for p in tail.split(_PART_SEP) if p]
            return _basename(head), _SHOW_SEP.join(parts)

    # 生产任务单 <订单号>（第 N 页）/<楼层编号 X | 订序 N>（2026-10-23 起，`rules.task_sheet_label`）
    if where.startswith("生产任务单"):
        parts = [p for p in where.split(_PART_SEP) if p]
        # 叫法本身当「在哪处」的第一段；路径要靠 source_file 补（_ts_where 不写路径）
        return "", _SHOW_SEP.join(parts)

    # 2026-10-23 之前的老出处：任务单 <任务单号>/<楼层编号 X | 订序 N>（库里老的核对结果）。
    # 任务单号不再当号上屏（用户「合同号和任务单号都弃用，只用订单号」）：显示成「生产任务单 <订单号>」，
    # 认不出订单号的只写「生产任务单」；原串照旧在悬停的「出处」里（`where_tooltip`），一个字不丢。
    if where.startswith("任务单 "):
        parts = [p for p in where[len("任务单 "):].split(_PART_SEP) if p]
        if not parts:
            return "", where
        head = parts[0].strip()
        if "\\" in head:                       # 老规则在没有单号时写的是路径
            return _basename(head), _SHOW_SEP.join(["生产任务单", *parts[1:]])
        from bll.store.order_ops import is_order_no, normalize_order_no

        label = f"生产任务单 {normalize_order_no(head)}" if is_order_no(head) else "生产任务单"
        return "", _SHOW_SEP.join([label, *parts[1:]])

    # 合同 <路径>（2026-10-23 之前还有「合同 <纸面合同号>」「合同 （无合同号）」：合同号不再读，
    # 库里老的核对结果显示成「合同」，原串照旧在悬停的「出处」里）
    if where == "合同":
        return "", "合同"
    if where.startswith("合同 "):
        rest = where[len("合同 "):].strip()
        if "\\" in rest or "/" in rest:
            return _basename(rest), "合同"
        if rest.lower().endswith(_FILE_SUFFIXES):
            return rest, "合同"
        return "", "合同"

    # 图纸 <文件名>
    if where.startswith("图纸 "):
        return _basename(where[len("图纸 "):]), "图纸"

    # AI 核对那一族：<文件名> / <字段>——没有「料单「」这种前缀，只能按后缀认
    parts = [p.strip() for p in where.split(" / ") if p.strip()]
    if len(parts) >= 2 and parts[0].lower().endswith(_FILE_SUFFIXES):
        return _basename(parts[0]), _SHOW_SEP.join(parts[1:])

    return "", where


def split_where(where: str, *, source_file: str = "") -> tuple[str, str]:
    """一条发现的出处 → (在哪份, 在哪处)，给界面两列用。

    `source_file` 是 `CheckFinding.source_file`（落库后是 `check_findings.source_ref`）。
    它比从 `where` 里抠路径可靠，所以只要有就用它当「在哪份」。

    认不出的形态（`料单 × 关联任务单 汇总`、`config/check_rules.yaml`、
    `核对框 1 × 核对框 2`、空串…）一律「在哪份」留空、整串进「在哪处」——不丢字。
    """
    where = (where or "").strip()
    if _PAIR_SEP in where:
        left, right = where.split(_PAIR_SEP, 1)
        l_file, l_at = _split_one(left)
        r_file, r_at = _split_one(right)
        files = " 对 ".join(x for x in (l_file, r_file) if x)
        ats = " 对 ".join(x for x in (l_at, r_at) if x)
        return files, ats

    at_file, at = _split_one(where)
    if not at_file and source_file:
        at_file = _basename(source_file)
    return at_file, at


def where_tooltip(where: str, *, source_file: str = "") -> str:
    """这一条的出处全貌（悬停里的数据）：原原本本的出处 + 完整路径。

    报告里「在哪儿」那一行是缩写过的（剥了目录、剥了框号），
    缩写过的东西必须有一个地方能看到全貌——否则就是把信息藏了（铁律 3）。
    **两样都空就回空串**（2026-10-04）：原先回一句带猜测的解释（「多半是『这一项没核成』…」），
    那是说明不是数据（铁律 12）；核对页原先在两样都空时绕开它不摆，第五波合并那一笔起直接摆它的结果
    （`check_activity` 报告那一格的悬停），「没有出处」由同一格里「在哪儿」那一行说（`location_cells`）。
    """
    bits = []
    if where:
        bits.append(f"出处：{where}")
    if source_file and source_file not in where:
        bits.append(f"文件：{source_file}")
    return "\n".join(bits)


def clip(text: str, limit: int) -> str:
    """核对报告里一条说明截到几个字（`report_text`，上限是 `presentation.report.example_chars`）。
    **按字符数截**（中文一个字算一个），末尾加省略号。

    `limit <= 0` 视为不截，**缺省就是不截**：报告是拿去发给人的，读者没有「点开看全文」那一步，
    半句话比啰嗦严重得多。（原先写的「总结区举例用」——总结区 2026-09-17 砍掉、发现表 2026-09-20
    换成报告之后，调它的只剩报告这一处。）
    """
    text = (text or "").strip()
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


# ───────────────────────────────── 分区与结论 ─────────────────────────────────
#
# 实跑取证：一次典型的按框核对 15 行里有 9 行长这样——
#     说明 | 周长算得平不平 | （空） | 任务单未提供，无法核对周长公式 | （空） | 未提供
# 这些**不是发现，是这次没核成**。混在同一张表里，真问题（5 条复尺、1 条抬头）被埋掉。
#
# 判据用 severity：`bll/check/rules._info` 与 `cross_box._info` 两个工厂都写死
# `severity="info"`，而出厂配置 `config/check_rules.example.yaml` 里 16 条 severity
# 全是 error/warning、**没有一条 info**，所以在出厂口径下「info」与「没核成」完全等价。
# severity 现场可改（铁律 4），所以 example 的文件头写明了：severity 只用 error/warning。

#: 默认分区口径。真值以 `config/check_rules.yaml` 的 `presentation.triage` 为准
_DEFAULT_TRIAGE = {"todo": ("error", "warning"), "cannot_check": ("info",)}

#: 同一个分区里再按这个排（`sort_findings`）。认不出的级别当提醒——
#: 与 `bucket_of` 的「认不出归 todo」一个口径，宁可排前面也不埋掉
_SEV_RANK = {"error": 0, "warning": 1, "info": 2}


def _triage(cfg: dict | None) -> dict:
    tri = ((cfg or {}).get("presentation") or {}).get("triage") or {}
    out = {}
    for key, fallback in _DEFAULT_TRIAGE.items():
        got = tri.get(key)
        out[key] = tuple(str(x) for x in got) if isinstance(got, list) and got else fallback
    return out


def bucket_of(severity: str, *, cfg: dict | None = None, rule_id: str = "") -> str:
    """一条发现该进哪个分区：`"todo"`（要处理的）/ `"cannot_check"`（没核成）。

    认不出的级别一律归 `"todo"`——**宁可多摆在人眼前，也不要悄悄收进折叠区**（铁律 3）。
    **AI 看出来的（`ai-` 开头的规则）一律算要处理的**（2026-10-14 真 qwen 实跑）：它们是 info，原先照级别进了
    「没核成」、在报告里被归拢成一行「AI 看出来的——这 N 条没跑」，AI 说的「两份不是同一笔业务」一个字都没摆出来。
    AI 的意见是看出来的事，不是「这一项没核成」；info 的那几条在报告里落「其他可关注的」。
    """
    if str(rule_id or "").startswith("ai-"):
        return "todo"
    sev = str(severity or "").strip()
    tri = _triage(cfg)
    if sev in tri["cannot_check"]:
        return "cannot_check"
    return "todo"


def location_cells(where: str, *, source_file: str = "", severity: str = "",
                   at_hint: str = "", at_where: str = "",
                   cfg: dict | None = None) -> tuple[str, str]:
    """发现表「哪份文件」「哪一处」两格该写什么——**空格子也要说人话**（2026-09-16）。

    用户原话：「首先没有指出问题的位置」。实跑取证（samples 冠鲁那两份进两个框）
    12 条发现里 8 条这两格全空，而那 8 条**本来就没有位置**——它们是
    「任务单没给、图纸没给，这一项压根没核成」。空白格摆在表里，看着像
    「系统查不出位置」，实际是「这一项根本没查」。**两件事在界面上必须分得出来**，
    这与 data_root 那条「全程没有一句话说过这不是云库」、2026-09-15 那条
    「零条发现不等于对上了」是同一族教训。

    三种情形，措辞各不相同：
    - 有出处 → 原样给（`at_hint` 有值就接在后面，见 `bll/check/rowhint.py`）；
    - 没出处、而且这条本来就是「没核成」→ 说明白它不指向任何一处。**措辞要短**：
      「要紧程度」那一列已经写着「没核成」，这里再说一遍「这一项没核成」，
      八行叠在一起自己就成了噪音（用户这次报的正是「紊乱」）。这两格回答的是
      **为什么没有位置**——本次没有这份单据、所以不指向某一处；
    - 没出处、却是要处理的 → **不许用上一句糊过去**。那是规则漏写了出处，
      如实说「这一条没有记下出处」，让人看得出是系统的欠缺（铁律 3）。
    """
    # **跨框发现只显示被查的那一侧**（2026-09-16 用户「核对框1为范本，检查核对框2的
    # 错误，这样依旧只用弹出一个文件，也好看见哪里有问题」）。整条 `where` 是
    # 「A　对　B」，两边的文件名和位置都摆进两个窄格子，谁也看不清，而双击本来就只
    # 打开一份。完整的「A 对 B」没有丢——它在 tooltip（`where_tooltip` 拿的是原串）
    # 与「怎么回事」那句话里（message 本来就写着两边各是什么）。
    at_file, at = split_where(at_where or where, source_file=source_file)
    if at_hint and at:
        at = at + _SHOW_SEP + at_hint
    elif at_hint:
        at = at_hint
    if at_file or at:
        return at_file, at
    if bucket_of(severity, cfg=cfg) == "cannot_check":
        return "本次没有", "不指向某一处"
    return "", "这一条没有记下出处"


def sort_findings(rows, *, cfg: dict | None = None) -> list:
    """按要紧程度排：要处理的在前（错误→提醒），没核成的殿后。**稳定排序**。

    为什么要排（2026-09-16）：两条核对路径的行序本来就不是一回事——按框那条走
    `engine.run_checks` 的 `for rule_id, fn in RULES.items()`，是**规则注册表顺序**，
    于是一条 error 能排在九条「任务单未提供」下面；按库那条是 SQL 的 ORDER BY severity。
    同一张表两副面孔，这本身就是用户说的「紊乱」的一部分。

    同级保持原序——规则注册表顺序是有意义的（面积→重号→对账→…），不打乱它。
    """
    def key(r):
        sev = str((r.get("severity") if isinstance(r, dict) else getattr(r, "severity", "")) or "")
        rid = str((r.get("rule_id") if isinstance(r, dict) else getattr(r, "rule_id", "")) or "")
        return (bucket_of(sev, cfg=cfg, rule_id=rid) != "todo", _SEV_RANK.get(sev, 1))

    return sorted(rows, key=key)


def count_buckets(rows, *, cfg: dict | None = None) -> dict:
    """数一遍：几条要处理的（分错误/提醒）、几项没核成。"""
    n = {"error": 0, "warning": 0, "todo": 0, "cannot_check": 0}
    for r in rows:
        sev = str((r.get("severity") if isinstance(r, dict) else getattr(r, "severity", "")) or "")
        rid = str((r.get("rule_id") if isinstance(r, dict) else getattr(r, "rule_id", "")) or "")
        n[bucket_of(sev, cfg=cfg, rule_id=rid)] += 1
        if sev in ("error", "warning"):
            n[sev] += 1
    return n
