"""核对结果怎么摆给人看——**纯显示层，一个字符都不回写**（2026-09-14）。

管三件事：出处怎么拆（`split_where`）、结论那句话怎么说（`verdict_line`）、
一条发现该进哪个分区（`bucket_of`）。都是纯函数、零 Qt（铁律 9），
核对页与将来别的消费方共用一份。**跳转定位在隔壁 `bll/check/locate.py`**，
那一头要连库、要读磁盘，和这里的纯字符串加工分开放。

为什么要单独一个模块
--------------------
用户报「核对功能晦涩难懂」。实跑取证，位置列长这样：

    料单「E:\\GlassAgents出差包\\明之言ERPF系统\\samples\\26.8.13山东冠鲁歇甲城料单带单价.xls」/1-玻璃单/表尾备注

60 个字符的绝对路径打头，而列宽被 `ui/styles/loader.mark_table` 全局钉死在 320px、
表格又是 `setWordWrap(False)` ——真正有用的「/1-玻璃单/表尾备注」正好被截在看不见的地方。
5 条复尺发现里 5 条都以同一串路径开头，看上去一模一样。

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
  `_ts_where` 压根不把路径写进 `where`（只写单号），这时「在哪份」只能靠 `source_file`。
- 跨框发现的出处是「A　对　B」（`cross_box.py:265` 用全角空格拼的），两边各自再拆一次。
"""

from __future__ import annotations

from pathlib import Path

#: 跨框比对把两边的出处拼成一条时用的分隔（全角空格夹「对」，见 cross_box.py:265/276/365）
_PAIR_SEP = "　对　"

#: `where` 里的分段符。拼的时候是「/」，显示成「 · 」读起来松快些
_PART_SEP = "/"
_SHOW_SEP = " · "

#: 认得出的几种前缀：前缀 → 这一段是不是「文件」
_KIND_PREFIXES = ("料单", "任务单", "合同", "图纸")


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
    """拆一条（不含「　对　」）出处 → (在哪份, 在哪处)。认不出就 ("", 原串)。"""
    where = (where or "").strip()
    if not where:
        return "", ""

    # 料单「<路径>」/<表>/<行>，以及通用表格比对的 表「<路径>」/<工作表>/第 N 行（键=值）
    for prefix in ("料单「", "表「"):
        if where.startswith(prefix) and "」" in where:
            head, _, tail = where[len(prefix):].partition("」")
            parts = [p for p in tail.split(_PART_SEP) if p]
            return _basename(head), _SHOW_SEP.join(parts)

    # 任务单 <单号>/<楼层编号 X | 订序 N>
    if where.startswith("任务单 "):
        parts = [p for p in where[len("任务单 "):].split(_PART_SEP) if p]
        if not parts:
            return "", where
        # 单号本身当「在哪处」的第一段；路径要靠 source_file 补（_ts_where 不写路径）
        return "", _SHOW_SEP.join(["任务单 " + parts[0], *parts[1:]])

    # 合同 <合同号 或 路径 或 （无合同号）>
    if where.startswith("合同 "):
        rest = where[len("合同 "):].strip()
        if "\\" in rest or "/" in rest:
            return _basename(rest), "合同"
        return "", where

    # 图纸 <文件名>
    if where.startswith("图纸 "):
        return _basename(where[len("图纸 "):]), "图纸"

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
    """这一格的 tooltip：原原本本的出处 + 完整路径。

    列宽有 320px 上限（全局的，`ui/styles/loader.py:288`），缩写过的东西
    必须有一个地方能看到全貌——否则就是把信息藏了（铁律 3）。
    """
    bits = []
    if where:
        bits.append(f"出处：{where}")
    if source_file and source_file not in where:
        bits.append(f"文件：{source_file}")
    return "\n".join(bits)


def clip(text: str, limit: int) -> str:
    """截断给总结区举例用。**按字符数截**（中文一个字算一个），末尾加省略号。

    `limit <= 0` 视为不截。截断只发生在总结区那种「给个印象」的地方，
    发现表与详情条永远给全文——半句话比啰嗦严重得多。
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

#: 出现这些级别就说「先别下单」。真值以 `presentation.verdict.block_on` 为准
_DEFAULT_BLOCK_ON = ("error",)


def _triage(cfg: dict | None) -> dict:
    tri = ((cfg or {}).get("presentation") or {}).get("triage") or {}
    out = {}
    for key, fallback in _DEFAULT_TRIAGE.items():
        got = tri.get(key)
        out[key] = tuple(str(x) for x in got) if isinstance(got, list) and got else fallback
    return out


def bucket_of(severity: str, *, cfg: dict | None = None) -> str:
    """一条发现该进哪个分区：`"todo"`（要处理的）/ `"cannot_check"`（没核成）。

    认不出的级别一律归 `"todo"`——**宁可多摆在人眼前，也不要悄悄收进折叠区**（铁律 3）。
    """
    sev = str(severity or "").strip()
    tri = _triage(cfg)
    if sev in tri["cannot_check"]:
        return "cannot_check"
    return "todo"


def count_buckets(rows, *, cfg: dict | None = None) -> dict:
    """数一遍：几条要处理的（分错误/提醒）、几项没核成。"""
    n = {"error": 0, "warning": 0, "todo": 0, "cannot_check": 0}
    for r in rows:
        sev = str((r.get("severity") if isinstance(r, dict) else getattr(r, "severity", "")) or "")
        n[bucket_of(sev, cfg=cfg)] += 1
        if sev in ("error", "warning"):
            n[sev] += 1
    return n


def verdict_line(counts: dict, *, cfg: dict | None = None) -> str:
    """结论那一句。**「通过」这个词本轮从核对页退休了。**

    它原本只表示「没有 error」（`engine.summarize` 的 `passed = n_err == 0`），
    而界面上一个字没解释，于是右上角写着「通过」、正下方写着「6 处提醒」，
    运营只会问「到底过没过」。现在改成一句能照着做的话。

    四档，**不重算对错、不改判严重度**，数字全用传进来的（铁律 3）。
    """
    block_on = tuple(((cfg or {}).get("presentation") or {}).get("verdict", {}).get("block_on")
                     or _DEFAULT_BLOCK_ON)
    n_err = int(counts.get("error") or 0)
    n_warn = int(counts.get("warning") or 0)
    n_skip = int(counts.get("cannot_check") or 0)
    blocked = n_err if "error" in block_on else 0

    if blocked:
        return f"结论：先别下单——有 {blocked} 处对不上，改完再核一遍。"
    if n_warn:
        return f"结论：没有必须改的地方，但有 {n_warn} 处要先看一眼。"
    if n_skip:
        return (f"结论：没查出对不上的地方。但有 {n_skip} 项根本没核成"
                "（缺东西或没得比），这不等于全对。")
    return "结论：这一次没有发现问题。"
