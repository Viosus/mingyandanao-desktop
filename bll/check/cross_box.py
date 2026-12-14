"""框与框之间的逐项比对：同一批玻璃在两份单据里对不对得上（2026-09-11）。

为什么现有十一条规则不够
------------------------
`bll/check/rules.py` 的规则是**按角色**对的：合同对料单、任务单对料单。
可用户拖进核对框的那两份东西，角色常常是一样的——客户发来的料单 × 厂里重打的料单、
旧版合同 × 改过的新版、微信发来的明细 × ERP 导出的明细。这种「A 对 B」按角色一条都
匹配不上，全靠这个模块。

口径
----
1. **对的是逐片明细，键是玻璃编号**（=任务单「楼层编号」，归一口径复用
   `rules.norm_glass_no`，剥掉「·1孔」这类修饰后缀）。两边都有的编号比尺寸、比数量；
   只有一边有的如实报「这边有、那边没有」。
2. **原值回显**，一个数都不换算、不四舍五入；差多少让人自己看（铁律 3）。
   写成字走 `numfmt.fmt_num(x, 3)`（核对报告的 3 位口径；2026-10-04 第五波 W21 之前是 `%g`，
   只留 6 位有效数字，12345.67 印成 12345.7——那正是在替人四舍五入）。
3. **容差、开关、上限全在 `config/check_rules.yaml`**（铁律 4），缺参数就产出
   info 级「参数未配置」并跳过该项，**不猜默认值**——判据同 rules.py。
4. **刷屏要有闸门**。真实任务单一份 380 页，编号对不上时能刷出上千条；
   每条规则按 `max_report` 截断，并**如实说还剩多少条没列**，绝不静默截断。
5. 框里有文件却一份都读不出来（全是扫描件/图片）时，如实说这一框没参与比对——
   不说的话，用户会把「没发现问题」当成「对上了」。

2026-11-09 复核（武清「图纸放框 1、员工尺寸表放框 2」那一组，五条别退回去）：
6. **「逐片尺寸数量 N 个」只数两边都写了宽高、真比过尺寸的编号**（sheets-2 / checkui-2）。一边有宽高、另一边那一行宽高空着
   （员工漏填）报一条提醒「…没写宽高」；图纸那一边没读出宽高的收成一句进「没核」；两边都没写的（S 弧）不报，记进计数的
   `skipped` 与说明——原先这几种都算进「对上了」，那一片的尺寸其实一项都没比（2026-09-15「零条发现不等于对上了」那一族）。
7. **弯钢半径一边写了、另一边那一张分表别的行都写了半径、这一行却空着**，报「没写弯钢半径」（checkui-4）；整张表都没有半径的照旧不比。
8. **异形片另几条竖边只认和主高差得不多的**（`max(size_tol_mm, alt_height_ratio × 高)`，checkui-1）：员工把高写成短的那条边、
   从上一格抄下来的 1315 都照报，报的时候把图上几条竖边都摆出来。
9. **图纸一片都没参与逐片比对要说出来**（critic-1；2026-11-09 第二轮按主会话口径 5 定成三种，`_drawings_left_out`）：
   (a) 没读出来（没有 CAD 通道、超过自动读的上限、打不开）——不论同框、别的框有什么都报提醒；
   (b) 读出来了，但既没给出带编号的玻璃、也没参加图号核对，而别的框有逐片明细——报提醒。只读出图号、图上一片玻璃轮廓都没有的
       （加工图、节点图）不算：它们本来就只对图号，图号对不成由 `drawing-crossref` 那一条在「没核」里说（老用法不多出提醒）；
   (c) 图纸给出了带编号的玻璃、却因为和料单放在同一个框里没参与，而另一个框里有逐片明细——报提醒；别的框没有逐片明细
       （只用了一个框）时只是一句没核成。
   点名是哪几份、为什么（原因取那份文件说明的最后一句）；不是 CAD 图纸的（判成文字版的 PDF）照它是什么说，不叫「图纸」。
10. **一边多出来的编号整张分表 / 整份图纸都对不上另一边**（一张图纸对整本员工表，critic-6；第二轮按口径 6 收窄）：
    **只在多出来的编号都在被查那一侧（编号大的那一框）、范本那一侧的编号被查里全都有时**，被查那几张整张对不上的分表 / 图纸
    收成一句「另有 N 个编号在分表「…」上，「…」里一个都没有」（没核成），合计只算两边都有编号的那几张；
    多出来的编号落在两边都有编号的那张分表上的照旧逐个报（同一张表里多一行是真问题）。**其余情况照改动之前逐个报**
    （范本那一侧整张分表在被查里缺了、两边各有一组对不上——员工漏勾了一张表、整张换了编号写法——都是真问题），合计不缩小范围。
11. **只有一边写了宽或只写了高**（第二轮口径 7）：报「没写高」「没写宽」，不笼统说没写宽高。
    **写了的那一格照比**（2026-11-09 第三轮，`_written_off`）：容差同尺寸那一档，对不上就把写着的数说出来
    （「核对框 2 没写高、宽是 1210，核对框 1 是 1200×2400」，级别跟这条规则走），对得上照旧是那一句提醒；
    两边都没写全、两边都写了同一格的，那一格也比（`_partial_pair_off`）。
12. **一片尺寸都没比成、只比了数量**（两边都是 S 弧那种）：计数改记「逐片数量 N 个」（`QTY_ONLY_UNIT`），
    不算进「逐片尺寸数量」，也不说成「这一次什么都没核成」。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from bll.check.rules import drawing_refs_in, norm_glass_no, task_sheet_label
from bll.numfmt import fmt_num
from schemas.order import CheckFinding

#: 本模块的规则 id（与 rules.RULES 分开注册：那些按角色对，这些按框对）。
#: **这是「本模块一共有哪几条」**，给三处用：中文名与说明的名册检查、出厂 YAML 的
#: 声明检查、`from_files` 收 tally。**不是「compare_boxes 这一趟跑了哪几条」**——
#: 那是下面那一份。
RULE_IDS = ("box-piece-diff", "box-config-diff", "box-glass-diff", "box-total-diff",
            "box-drawing-diff", "box-head-diff", "box-text-diff", "box-money-diff", "box-picture-diff")

#: `compare_boxes` **自己**跑的那几条（两两比逐片 / 配置 / 合计 / 图号 / 抬头）。
#:
#: 为什么要跟 `RULE_IDS` 分开（2026-09-23 放行前审第二条 blocker）：`box-text-diff`
#: 不在 `compare_boxes` 里跑，它在 `compare_documents` 里（`from_files.run_box_check`
#: 另外调一次）。而 `compare_boxes` 的 `checked` 是照「名册里有、YAML 里开着」算的，
#: 于是**一条它从没执行过的规则被它报成了「跑过」**：厂里最常见的「合同 + 料单」组合
#: 里一份纯文本都没有，报告照样印「另有 1 条规则跑完没报问题：两框文本逐行对账」——
#: 确凿的假话；框 1 有文本框 2 没有时更难看，同一份报告里一行说「跑完没报问题」、
#: 另一行说「逐行对账这一项没得比」，自己跟自己打架。
#:
#: **这正是 CLAUDE.md 2026-09-17 记的那条**（「`checked` 照 YAML 里开着的算，与跑没跑无关」）
#: 从另一头漏回来：当时按「只有一个框有内容」那条早退路修的，没动规则清单这一头。
#: 升级机器更跑不掉——`check_rules.yaml` 里没有 box-text-diff 这一段，
#: `.get("enabled", True)` 照样判成开着。
#:
#: 往本模块加规则时想清楚它归哪一边：`compare_boxes` 跑的才进这一份。
#: `box-money-diff`（2026-11-24，两框金额对账）同 `box-text-diff`：在 `bll/check/box_money.compare_money` 里跑，不进这一份。
#: `box-picture-diff`（2026-12-14，两框图纸逐处比对）也一样：在 `bll/check/picture_diff.compare_pictures` 里跑。
_PAIR_RULE_IDS = ("box-piece-diff", "box-config-diff", "box-glass-diff", "box-total-diff",
                  "box-drawing-diff", "box-head-diff")

#: 各条跨框规则 `enabled` 那一格**没写时**算开还是关。只此一份：`compare_boxes` 报 `checked`、各条规则自己判开关都读它。
#: 2026-10-14（1.0 前查缺补漏）：`box-drawing-diff` 模板里写着「默认关」（实测 45 条噪声），代码却按缺省开读；
#: `checked` 又一律按开算——升级机器的 check_rules.yaml 没这一段时，配置关着的两条要么真跑出一堆噪声、
#: 要么没跑却被报成「跑过」。跟模板对齐：这两条没写就是关。
_DEFAULT_ENABLED = {"box-config-diff": False, "box-drawing-diff": False}


def _enabled(rules_section: dict, rule_id: str) -> bool:
    params = rules_section.get(rule_id) or {}
    return bool(params.get("enabled", _DEFAULT_ENABLED.get(rule_id, True)))

#: `box-text-diff` 读不到配置时的缺省。**别指望 YAML 里有这一段**——厂里机器上的
#: `config/check_rules.yaml` 是装机那天铺出来的，之后覆盖安装原样保留，而 `bll/config`
#: 命中第一份就整份返回、不与模板合并（`material-dup` 缺省严重度那个坑，这是第 N 次）。
_TEXT_DEFAULTS = {"enabled": True, "severity": "warning", "max_examples": 5,
                  "max_lines": 20000}

#: 「这一项根本没得比」的结果标签（2026-09-14）。
#:
#: 为什么不复用各自的 rule_id：界面查中文名查的是 `RULE_TITLES`，于是
#: 「两框逐片对不上」这个名字会顶在一条内容是「…逐片比对这一项没得比」的说明上
#: ——**规则名替结论说了话，而且说反了**；总结区还会把它当成「最集中的几类」列出来。
#: 规则名是「在查什么」，判词该由级别列承担。
#:
#: 为什么**故意不进 `RULE_IDS`**：它不是一条可独立开关的规则，是「某条规则这次没核成」
#: 的结果标签。进了 `RULE_IDS` 就得在出厂 YAML 里给它配 enabled/severity
#: （`tests/test_check_boxes.py` 有两处遍历 `RULE_IDS` 的断言），那是名不副实。
#:
#: 改 rule_id **对忽略签名零影响**：跨框发现只在按框核对里产生，而按框核对不落库
#: （`from_files` 有源码扫描测试锁着），这些 id 从来没进过 `check_findings`。
NOCOMPARE_ID = "box-nothing-to-compare"

_EPS = 1e-9

#: `box-piece-diff` 里新加的那一格读不到时用的缺省（升级机器上装机那天铺出来的 check_rules.yaml 没有它；
#: 模板 `config/check_rules.example.yaml` 里同值，用例钉着）。2026-11-09 复核 checkui-1：加工详图上异形片的另几条竖边
#: 只认和主高相差不超过 max(size_tol_mm, 这个比例 × 高) 的（平行四边形的栏板 1141.2 / 1142.9 差 1.7 mm 照认，
#: 2893 那片员工写成短的那条边 2451、栏杆-19 抄成旁边一整排的 1315 都照报）
PIECE_DEFAULTS = {"alt_height_ratio": 0.005}

#: 跨框逐片那一条的计数单位。真比过尺寸的记 `PIECE_UNIT`（报告叫「逐片尺寸数量 N 个」）；一片尺寸都没比成、只比了数量的
#: （两边都没写宽高的 S 弧、核对要求只核数量）记 `QTY_ONLY_UNIT`，报告叫「逐片数量 N 个」（`report_text._UNIT_NOUN`，
#: 2026-11-09 第二轮：原先一律叫「逐片尺寸数量」，只比了数量的几片也算进去，或者干脆一个字不记、开头写「这一次什么都没核成」）
PIECE_UNIT = "个玻璃编号"
QTY_ONLY_UNIT = "个玻璃编号的数量"
#: 核对要求只核「编号有没有、写没写重」时（`focus` 按样子只留「编号」）比的只是这几片两边都有没有：报告叫「两边都有的编号 N 个」
PRESENT_UNIT = "个玻璃编号（两边都有）"


def _path_key(path) -> str:
    """路径比对用的键（同 `from_files._norm_path` 的口径：大小写、正反斜杠、相对路径都归一）。"""
    text = str(path or "").strip()
    return os.path.normcase(os.path.abspath(text)) if text else ""


def unread_reason(note: str) -> str:
    """一份读不出的文件为什么读不出：它那一行说明的最后一句（2026-11-09 复核 critic-1 / critic-8）。

    图纸的说明是「这是 DWG，转成 DXF 那一步没成，图内文字读不出来，只有缩略图与版本号。本机还没有可用的 CAD 通道。」这种，
    原因在最后一句；超过自动读取上限的是一整句「这份 DWG 转成 DXF 后有 159 MB，超过自动读取的上限 80 MB，这一次没有读。」。
    取不出就空串（不编原因）。"""
    parts = [p.strip(" 　，,；;") for p in re.split(r"[。！!]", str(note or ""))]
    parts = [p for p in parts if p]
    return parts[-1] if parts else ""


# ---------------------------------------------------------------- 归一后的明细

@dataclass
class Piece:
    """一个框里读出来的一条逐片明细（料单行 / 任务单行 / 合同里的逐片行）。

    `src_path` / `src_kind` / `at_where` 是 2026-09-16 加的**定位三件套**
    （用户「点击只会弹出其中一个文件，另一个文件上对应的错误并不知道在哪里，
    可以设计成核对框1为范本，检查核对框2的错误」）：

    - `where` 是**给人看的那句话**，跨框时会拼成「A　对　B」——它落库成
      `where_text` 是忽略签名，一个字符不能动；
    - `at_where` 是**这一侧自己那半截**，给 `bll/check/locate` 用。
      不拆半截的话，`locate.sheet_of()` 用的是 `re.search` 取**第一个**匹配，
      拿框 1 的分表名去框 2 的文件里找行 —— 实测 BL-503 会定位到
      「1-玻璃单第 28 行」，而真值是「4-南立面玻璃第 5 行」，**两行都真实存在**，
      界面上看不出错。给一个看着对的错行号比不给糟得多（铁律 3）。
    - `src_path` 是**绝对路径**。`where` 里印的是 `Path(...).name`（给人看，不摆 60 字
      的路径），而定位要的是真路径——`cross_box._finding` 原先连 `src` 参数都没有，
      于是跨框发现的 `source_file` 恒空，实测双击一个文件都打不开。
    """

    glass_no: str = ""
    width_mm: float | None = None
    height_mm: float | None = None
    qty: int | None = None
    area_m2: float | None = None          # 行总面积（原值优先，算不出就留空）
    config: str = ""
    where: str = ""                       # 给人看的一句话（会被拼成「A　对　B」）
    at_where: str = ""                    # 只属于这一侧的半截，给定位用
    src_path: str = ""                    # 绝对路径（`where` 里只印文件名）
    src_kind: str = ""                    # material_list / task_sheet / contract
    #: 弯钢半径（2026-11-09 武清）：料单「弯钢半径」列写的、加工详图上读的。没有是 None（平的，或没写）
    radius_mm: float | None = None
    #: 这一片另几种也算对的尺寸：加工详图上的异形片几条竖边长短不一（平行四边形的栏板 1141.2 / 1142.9），
    #: 员工取哪条的都有——比尺寸时只认和主高差得不多的那几条（`BoxIndex.size_options`，2026-11-09 复核 checkui-1）
    alt_sizes: list[tuple[float, float]] = field(default_factory=list)
    #: 这一片所在那张分表上别的行写了弯钢半径（这张表有半径列）：这一行空着就是漏填（2026-11-09 复核 checkui-4）
    radius_listed: bool = False
    #: 这一片出自哪一张分表 / 哪一份任务单 / 哪一份图纸：(键, 名字, 种类「分表 / 任务单 / 图纸」)。
    #: 一边多出来的编号整张都对不上另一边时归拢成一句（2026-11-09 复核 critic-6：一张图纸对整本员工表）
    group: str = ""
    group_name: str = ""
    group_kind: str = ""
    #: 这一片出自视觉模型抄出来的那几份（扫描件、照片，`BoxFile.by_model`）：宽高空着多半是没读出来，不是单据上没写
    read_by_model: bool = False


@dataclass
class BoxIndex:
    """一个框的比对索引。"""

    label: str = ""
    pieces: dict[str, list[Piece]] = field(default_factory=dict)
    drawing_nos: dict[str, str] = field(default_factory=dict)   # 图号 → 出处
    heads: dict[str, list[str]] = field(default_factory=dict)   # 抬头字段 → 值们
    #: 图号 / 抬头字段各自的定位落点（2026-09-16）。与上面两张表分开放，
    #: 是为了**不动它们的形状**——测试与调用方都按 `dict[str, str]` / `dict[str, list]` 写着。
    drawing_spot: dict[str, tuple] = field(default_factory=dict)   # 图号 → (路径, 类型, 半截出处)
    head_spot: dict[str, tuple] = field(default_factory=dict)      # 抬头字段 → (路径, 类型)
    #: 单据上那几块**大段文字**：合同右栏「加工要求」、料单表尾备注、任务单「加工要求/备注」。
    #: 2026-09-16 用户「有些额外项，比如加工要求…要么识别不到要么没识别」——
    #: 查实**读出来了，但一条规则都没看过它**（全仓 `bll/check/` 里 `requirements_text`
    #: 零命中）。这一轮先**如实说一句读到了什么、还没有规则在判**，不硬上一条会刷屏的规则：
    #: 语义判定要走人确认过的词表（铁律 1），而真云库的 `normalize_dict` 现在是空的，
    #: 逐条比会把「精磨四边」对「磨边」一路判成对不上。
    #: 形态：[(这一块叫什么, 正文, 来源路径, 来源类型)]
    text_blocks: list[tuple] = field(default_factory=list)
    #: 这一框的逐片明细来自料单 / 任务单 / 合同（图纸上读出的就不收了，见 `index_box`）
    from_table: bool = False
    #: 图纸（`_path_key`）→ 图上读出了几片（收没收都记） / 收进这一框几片（2026-11-09 复核 critic-1：
    #: 图纸一片都没参与逐片比对时要说出来，判据只看这两张表）
    drawing_found: dict[str, int] = field(default_factory=dict)
    drawing_used: dict[str, int] = field(default_factory=dict)
    #: 图纸 → 图上读出几片玻璃（带不带编号都算：按轮廓读出的、编号图的块，加工图图框里的占位矩形不算）。
    #: 一片都没有、只读出图号的是加工图 / 节点图，本来就只对图号（2026-11-09 第二轮口径 5 (b)）
    drawing_shapes: dict[str, int] = field(default_factory=dict)
    #: 这一框自己的文字（文件名、抬头、读出来的文字，2026-12-05）：术语库认「这是哪家的写法」用
    #: （`bll/terms/library.Library.active`），只给 `_glass_diff` 展开代号时当上下文
    probe: str = ""

    def qty_of(self, no: str) -> int | None:
        """这个编号在本框里合计多少片。一行都没写数量时返回 None（≠ 0 片）。"""
        vals = [p.qty for p in self.pieces.get(no, []) if p.qty is not None]
        return sum(vals) if vals else None

    def sizes_of(self, no: str) -> list[tuple[float, float]]:
        return sorted({(p.width_mm, p.height_mm) for p in self.pieces.get(no, [])
                       if p.width_mm is not None and p.height_mm is not None})

    def size_options(self, no: str, *, tol: float | None = None,
                     ratio: float = 0.0) -> list[list[tuple[float, float]]]:
        """每一条明细「哪几种尺寸都算对」：自己那一种 + `alt_sizes`。没有另几种时与 `sizes_of` 一样一条一种。

        给了 `tol`（2026-11-09 复核 checkui-1）：另几种只认宽高都和自己那一种相差不超过 max(tol, ratio × 高) 的。
        原先几条竖边哪条都认，栏杆-23 图上 2892.76 / 2450.69，员工写成短的那条 2451 也报「没发现问题」。"""
        out: list[list[tuple[float, float]]] = []
        for p in self.pieces.get(no, []):
            if p.width_mm is None or p.height_mm is None:
                continue
            alts = list(p.alt_sizes)
            if tol is not None:
                reach = max(float(tol), float(ratio or 0.0) * abs(p.height_mm))
                alts = [s for s in alts
                        if abs(s[0] - p.width_mm) <= reach + _EPS and abs(s[1] - p.height_mm) <= reach + _EPS]
            opts = [(p.width_mm, p.height_mm)] + [s for s in alts if s != (p.width_mm, p.height_mm)]
            if opts not in out:
                out.append(opts)
        return out

    def edges_of(self, no: str) -> list[float]:
        """这一片图上几条竖边各多长（加工详图的异形片：主高 + 另几条，从长到短）；没有另几条的回空。数据，报差异时摆出来。"""
        got: set[float] = set()
        for p in self.pieces.get(no, []):
            if p.alt_sizes and p.height_mm is not None:
                got.add(p.height_mm)
                got.update(s[1] for s in p.alt_sizes)
        return sorted(got, reverse=True)

    def radii_of(self, no: str) -> list[float]:
        return sorted({p.radius_mm for p in self.pieces.get(no, []) if p.radius_mm})

    def radius_left_blank(self, no: str) -> bool:
        """这一片一行都没写弯钢半径，而它所在那张分表上别的行写了（这张表有半径列）——就是漏填（2026-11-09 复核 checkui-4）。"""
        rows = self.pieces.get(no) or []
        return bool(rows) and not any(p.radius_mm for p in rows) and any(p.radius_listed for p in rows)

    def from_drawing(self, no: str) -> bool:
        """这个编号在本框里只来自图纸（图上读出的，不是人写的单据）。"""
        rows = self.pieces.get(no) or []
        return bool(rows) and all(p.src_kind == "drawing" for p in rows)

    def read_not_written(self, no: str) -> bool:
        """这个编号在本框里只来自图纸、或视觉模型抄出来的扫描件 / 照片：宽高空着是**没读出来**，不是单据上没写
        （2026-11-09：这种收成一句没核成，不当成员工漏填报提醒）。"""
        rows = self.pieces.get(no) or []
        return bool(rows) and all(p.src_kind == "drawing" or p.read_by_model for p in rows)

    def groups_of(self, no: str) -> set[str]:
        return {p.group for p in self.pieces.get(no, []) if p.group}

    def group_labels(self, groups) -> list[tuple[str, str]]:
        """这几张分表 / 几份图纸的 (种类, 名字)，按出现先后。"""
        want = set(groups)
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for rows in self.pieces.values():
            for p in rows:
                if p.group in want and p.group not in seen:
                    seen.add(p.group)
                    out.append((p.group_kind or "分表", p.group_name or p.group))
        return out

    def configs_of(self, no: str) -> list[str]:
        return sorted({_norm_text(p.config) for p in self.pieces.get(no, [])
                       if _norm_text(p.config)})

    def where_of(self, no: str) -> str:
        rows = self.pieces.get(no) or []
        return rows[0].where if rows else self.label

    def spot_of(self, no: str) -> tuple[str, str, str]:
        """这个编号在本框里的 (绝对路径, 来源类型, 本侧半截出处)。没有就三个空串。

        「核对框 1 当范本、错误记在核对框 2 上」靠的就是它：一条跨框发现
        **只取被查那一侧**的这三样，双击就能直接开到那一份文件的那一行。
        """
        rows = self.pieces.get(no) or []
        if not rows:
            return "", "", ""
        r = rows[0]
        return r.src_path, r.src_kind, r.at_where

    def only_file(self) -> tuple[str, str]:
        """本框恰好只有一份可读单据时返回它的 (路径, 类型)，否则两个空串。

        给「两边各一个数」那几条用（合计、抬头）——它们在文件里没有对应的某一格，
        只能给个**整份**落点；本框有两份以上时连整份都说不准，那就不给（铁律 3）。
        """
        seen = {(p.src_path, p.src_kind) for rows in self.pieces.values() for p in rows
                if p.src_path}
        return seen.pop() if len(seen) == 1 else ("", "")

    def total_qty(self, groups=None) -> int | None:
        """合计片数。给了 `groups` 只算落在这几张分表 / 几份图纸上的（2026-11-09 复核 critic-6）。"""
        vals = [p.qty for rows in self.pieces.values() for p in rows
                if p.qty is not None and (groups is None or p.group in groups)]
        return sum(vals) if vals else None

    def qty_gaps(self, groups=None) -> set[str]:
        """哪几个编号有行没写数量（编号表上数量那一格空着、员工表合计下面那几片，2026-11-09 第三轮）。同面积那一条：
        两边缺的不是同一批编号时合计片数不比——把缺的那行当 0 加起来就是替原件编一个数（铁律 3）。"""
        return {no for no, rows in self.pieces.items() for p in rows
                if p.qty is None and (groups is None or p.group in groups)}

    def qty_without(self, skip, groups=None) -> int | None:
        """合计片数，`skip` 那几个编号不算（两边都没写数量的那几片）。"""
        vals = [p.qty for no, rows in self.pieces.items() if no not in skip for p in rows
                if p.qty is not None and (groups is None or p.group in groups)]
        return sum(vals) if vals else None

    def total_area(self, groups=None) -> float | None:
        vals = [p.area_m2 for rows in self.pieces.values() for p in rows
                if p.area_m2 is not None and (groups is None or p.group in groups)]
        return sum(vals) if vals else None

    def area_gaps(self, groups=None) -> set[str]:
        """哪几个编号有行没写面积（宽高空着的那几行，2026-11-09 核对框起收进来了）。两边缺的不是同一批编号时合计面积不比：
        加起来等于把缺的那行当 0（同出表那条「SUM 会把缺的那行当没有，悄悄少算一笔」）。"""
        return {no for no, rows in self.pieces.items() for p in rows
                if p.area_m2 is None and (groups is None or p.group in groups)}

    def area_without(self, skip, groups=None) -> float | None:
        """合计面积，`skip` 那几个编号不算（两边都缺面积的那几片）。"""
        vals = [p.area_m2 for no, rows in self.pieces.items() if no not in skip for p in rows
                if p.area_m2 is not None and (groups is None or p.group in groups)]
        return sum(vals) if vals else None


def index_box(box) -> BoxIndex:
    """把一个 `from_files.Box` 收成比对索引。**只归一，不补值**。"""
    idx = BoxIndex(label=box.label or "核对框")
    # 视觉模型抄出来的那几份（扫描件、照片）：宽高空着的行是没读出来，不是没写（见 `Piece.read_by_model`）
    by_model = {_path_key(getattr(f, "path", "")) for f in getattr(box, "files", None) or []
                if getattr(f, "by_model", False)}

    for ml in box.material_lists:
        path = str(ml.source_file or "")
        src = Path(path).name or ml.project_name or "料单"
        read_by_model = _path_key(path) in by_model
        _add_head(idx, "项目", ml.project_name)
        for sheet in ml.sheets:
            _add_head(idx, "项目", sheet.project_name)
            for note in sheet.notes or []:
                if str(note or "").strip():
                    idx.text_blocks.append((f"表尾备注（{sheet.sheet_name}）",
                                            str(note).strip(), path, "material_list"))
            # 这张表上别的行写没写弯钢半径（这张表有没有半径列）：这一行空着算不算漏填看它（2026-11-09 复核 checkui-4）
            listed_r = any(getattr(ln, "radius_mm", None) for ln in sheet.lines)
            group = f"ml|{_path_key(path)}|{sheet.sheet_name}"
            for ln in sheet.lines:
                no = norm_glass_no(ln.glass_no)
                if not no:
                    continue
                area = ln.total_area_m2
                if area is None and ln.piece_area_m2 is not None and ln.qty is not None:
                    area = ln.piece_area_m2 * ln.qty
                # `where` 印文件名（给人看），`at_where` 带绝对路径（给定位用）。
                # 两条都必须有分表名——`locate.find_row_in_xls` 空表名一律拒答，
                # 因为同一个编号常常在几张分表上都有（BL-503 就是）。
                _add_piece(idx, Piece(
                    glass_no=no, width_mm=ln.width_mm, height_mm=ln.height_mm,
                    qty=ln.qty, area_m2=area, config=ln.product_config,
                    where=f"{idx.label} / 料单「{src}」/{sheet.sheet_name}/玻璃编号 {no}",
                    at_where=f"{idx.label} / 料单「{path}」/{sheet.sheet_name}/玻璃编号 {no}",
                    src_path=path, src_kind="material_list",
                    radius_mm=getattr(ln, "radius_mm", None), radius_listed=listed_r,
                    group=group, group_name=str(sheet.sheet_name or src), group_kind="分表",
                    read_by_model=read_by_model))
                for v in (ln.drawing_no, ln.frame_drawing_no):
                    _add_drawing_no(idx, v, f"料单「{src}」玻璃编号 {no}",
                                    path=path, kind="material_list",
                                    at_where=f"{idx.label} / 料单「{path}」/{sheet.sheet_name}/玻璃编号 {no}")

    for ts in box.task_sheets:
        path = str(ts.source_file or "")
        # 2026-10-23：任务单号不再当号上屏，叫法是「生产任务单 <订单号>（第 N 页）」（`rules.task_sheet_label`）
        src = task_sheet_label(ts)
        _add_head(idx, "客户", ts.customer, path=path, kind="task_sheet")
        _add_head(idx, "项目", ts.project_name, path=path, kind="task_sheet")
        if str(ts.remark_raw or "").strip():
            idx.text_blocks.append((f"{src} 的加工要求/备注",
                                    str(ts.remark_raw).strip(), path, "task_sheet"))
        for ln in ts.lines:
            no = norm_glass_no(ln.glass_no)
            if not no:
                continue
            area = None
            if ln.area_m2 is not None and ln.qty is not None:
                area = ln.area_m2 * ln.qty
            # 任务单那半截 `where` 里没有路径（`rules._ts_where` 也是这样），定位靠 `src_path`；
            # 2026-10-23 起页码写在出处里（「（第 N 页）」），按框核对不连库也停得到那一页。
            _add_piece(idx, Piece(
                glass_no=no, width_mm=ln.width_mm, height_mm=ln.height_mm,
                qty=ln.qty, area_m2=area, config=ts.product_name,
                where=f"{idx.label} / {src}/楼层编号 {no}",
                at_where=f"{idx.label} / {src}/楼层编号 {no}",
                src_path=path, src_kind="task_sheet",
                group=f"ts|{_path_key(path)}|{src}", group_name=src, group_kind="任务单"))
            for v in drawing_refs_in(ln.process_req):
                _add_drawing_no(idx, v, f"{src} 楼层编号 {no}",
                                path=path, kind="task_sheet",
                                at_where=f"{idx.label} / {src}/楼层编号 {no}")

    for c in box.contracts:
        # 合同的逐片明细在 `from_files._attach_contract_pieces` 里已经收成料单了，
        # 这里只取抬头——价档是按尺寸档汇总的，没有玻璃编号，逐片比对用不上。
        cpath = str(c.source_file or "")
        if str(c.requirements_text or "").strip():
            idx.text_blocks.append(("加工要求", str(c.requirements_text).strip(),
                                    cpath, "contract"))
        _add_head(idx, "客户", c.customer, path=cpath, kind="contract")
        _add_head(idx, "项目", c.project_name, path=cpath, kind="contract")
        _add_head(idx, "供方", c.supplier, path=cpath, kind="contract")

    for d in box.drawings:
        dpath = str(getattr(d, "path", "") or "")
        name = Path(dpath).name or "图纸"
        for v in getattr(d, "drawing_nos", []) or []:
            _add_drawing_no(idx, v, f"图纸「{name}」", path=dpath, kind="drawing")

    idx.from_table = bool(idx.pieces)
    # 图纸上程序读出的玻璃也参与逐片比对（2026-11-04，核对借整理页的读法）：「料单 × 图纸」是核对框最常见的一对，
    # 原先图纸只出图号，两框一片都比不了。**只在这一框没有别的逐片单据时才用**——同一框里料单与图纸并着放，
    # 两份都收进来片数就翻倍；宽高、片数是程序从图上读的（编号图的块属性与轮廓、矢量图纸 PDF 的标注），
    # 落在加工图图框里的不拿（`box_content.drawing_pieces`）。
    # 每份图纸读出几片、收进来几片都记下（2026-11-09 复核 critic-1）：一片都没参与时 `compare_boxes` 要说出来
    from bll.check.box_content import drawing_pieces

    for d in box.drawings:
        dpath = str(getattr(d, "path", "") or "")
        name = Path(dpath).name or "图纸"
        key = _path_key(dpath)
        found = [p for p in drawing_pieces(d) if norm_glass_no(p["no"])]
        idx.drawing_found[key] = idx.drawing_found.get(key, 0) + len(found)
        idx.drawing_shapes[key] = idx.drawing_shapes.get(key, 0) + _glass_shapes(d)
        if idx.from_table:
            continue
        for p in found:
            no = norm_glass_no(p["no"])
            _add_piece(idx, Piece(
                glass_no=no, width_mm=p["width"], height_mm=p["height"], qty=p["qty"],
                config=p["config"],
                where=f"{idx.label} / 图纸「{name}」/玻璃编号 {no}",
                at_where=f"{idx.label} / 图纸「{dpath}」/玻璃编号 {no}",
                src_path=dpath, src_kind="drawing",
                radius_mm=p.get("radius"), alt_sizes=list(p.get("alt_sizes") or []),
                group=f"dw|{key}", group_name=name, group_kind="图纸"))
            idx.drawing_used[key] = idx.drawing_used.get(key, 0) + 1

    if box.texts:
        from bll.dwg.dxf_reader import extract_drawing_nos

        for v in extract_drawing_nos(box.texts):
            _add_drawing_no(idx, v, "文字稿")
    idx.probe = _probe_of(box, idx)
    return idx


#: 认「这是哪家的写法」时最多看这一框多少字（文件名与抬头在最前面；整份文字只取开头这么多）
_PROBE_CHARS = 20000


def _probe_of(box, idx: BoxIndex) -> str:
    """这一框自己的文字：文件名、抬头、读出来的文字、说明文字。只用来认是哪家的写法，不参与比对。"""
    bits = [Path(str(getattr(f, "path", "") or "")).name for f in getattr(box, "files", None) or []]
    bits += [v for vals in idx.heads.values() for v in vals]
    bits += [str(t) for t in getattr(box, "texts", None) or []]
    bits += [text for _name, text, _p, _k in idx.text_blocks]
    return "\n".join(b for b in bits if b)[:_PROBE_CHARS]


def _add_piece(idx: BoxIndex, piece: Piece) -> None:
    idx.pieces.setdefault(piece.glass_no, []).append(piece)


def _glass_shapes(drawing) -> int:
    """图上读出了几片玻璃，带不带编号都算（`features.figures` 按轮廓读的每一片 + 编号图上算玻璃的块）。
    加工图图框里的占位矩形不算（`box_content.drawing_pieces` 也不拿它们）。数据，只给 `_drawings_left_out` 判 (b) 用。"""
    from bll.check import box_content

    hint = getattr(box_content, "_FRAME_HINT", "")
    fx = getattr(drawing, "features", None)
    px = getattr(drawing, "pieces", None)
    blocks = [p for p in (getattr(px, "pieces", None) or []) if getattr(p, "is_glass", True)
              and not (hint and any(hint in str(f) for f in (getattr(p, "flags", None) or [])))]
    return len(getattr(fx, "figures", None) or []) + len(blocks)


def _add_drawing_no(idx: BoxIndex, value, where: str, *, path: str = "",
                    kind: str = "", at_where: str = "") -> None:
    text = str(value or "").strip()
    if text and text != "-":
        if text not in idx.drawing_nos:
            idx.drawing_nos[text] = where
            idx.drawing_spot[text] = (path, kind, at_where)


def _add_head(idx: BoxIndex, key: str, value, *, path: str = "", kind: str = "") -> None:
    text = _norm_text(value)
    if text and text not in idx.heads.setdefault(key, []):
        idx.heads[key].append(text)
        idx.head_spot.setdefault(key, (path, kind))


def _norm_text(value) -> str:
    """比字之前只做最轻的归一：去首尾空白、把全角空格与连续空白压成一个。
    **不做同义词替换、不猜简称**——认不出就如实报差异，由人判断。"""
    text = str(value or "").replace("　", " ").strip()
    return " ".join(text.split())


# ---------------------------------------------------------------- 入口

def compare_boxes(boxes, cfg: dict | None = None, *,
                  tally: dict | None = None) -> tuple[list[CheckFinding], list[str]]:
    """两两比对所有框。返回 (发现, 这一次跑了哪几条跨框规则)。

    `tally` 是调用方给的口袋（就是 `CheckContext.tally` 那一个），跨框规则往里记
    「这一次真比了多少个编号」。**不传就不记**，老调用方一个字不用改。
    没有它，核对报告没法把「逐片比了 73 个编号都对」与「逐片比对压根没得比」
    分开说——两种情形都是零条发现（2026-09-15）。
    """
    rules_section = ((cfg or {}).get("rules") or {})
    pocket = tally if isinstance(tally, dict) else None
    findings: list[CheckFinding] = []

    filled = [b for b in boxes if b.files]
    usable = [b for b in filled if b.has_content()]
    left_out = _enabled(rules_section, "box-piece-diff")
    for b in filled:
        if b.has_content():
            continue
        if left_out and all(_is_unread_drawing(bf) for bf in b.files):
            # 这一框只有读不出的图纸：下面 `_drawings_left_out` 那一条提醒已经点名是哪几张、为什么，
            # 再说一句「N 份文件都没读出来」是同一件事说两遍（2026-11-09 第二轮复核：「没核」那一行原先两句都有）
            continue
        findings.append(_info(
            NOCOMPARE_ID,
            f"「{b.label}」里的 {len(b.files)} 份文件都没读出可核对的内容"
            "（扫描件、图片、认不出的格式都读不出），这一框没参与比对。",
            where=b.label))
    # 每个有文件的框都收一遍索引（读不出的那一框也收：图纸没读出来要说出来，2026-11-09 复核 critic-1）
    idx_of = {id(b): index_box(b) for b in filled}
    if left_out:
        findings.extend(_drawings_left_out(filled, idx_of, boxes=boxes, rules_section=rules_section))

    # 只报**本函数自己**跑的那几条（见 `_PAIR_RULE_IDS` 的留档）。
    checked = [rid for rid in _PAIR_RULE_IDS if _enabled(rules_section, rid)]
    if len(usable) < 2:
        who = f"只有「{usable[0].label}」一个框读出了内容" if usable else "一个框都没读出内容"
        findings.append(_info(
            NOCOMPARE_ID,
            # 2026-09-28 铁律 12：「至少要两个框里都有…」是教人怎么做，删；
            # 「单份单据自己能查的已经查过了」是这一趟的结果，留
            f"{who}，框与框之间没得比。"
            "（单份单据自己能查的规则已经查过了。）",
            where="按框核对"))
        # **一条都没跑过就不许报进 checked**（2026-09-16）。原先这里照样把 5 条
        # 跨框规则的名字交出去，于是只在一个框里放了东西时，核对报告第一节写着
        # 「另有 3 条规则跑完没报问题：两框逐片对账、两框合计对账、两框抬头对不对得上」
        # ——而同一份报告第三节正写着「框与框之间没得比」，**两节自相矛盾，
        # 且第一节那句是假话**：这几条压根没有比过任何东西。
        # 判据同 `generic_diff.compare_tables`（2026-09-15 发版前审第 ③ 条修的
        # 「回报这一趟真正评过的规则 id」），当时只修了那一个模块，这里漏了。
        return findings, []

    indexes = [idx_of[id(b)] for b in usable]
    for i in range(len(indexes)):
        for j in range(i + 1, len(indexes)):
            findings.extend(_compare_pair(indexes[i], indexes[j], rules_section, pocket))
    return findings, checked


#: 一句里最多点几份图纸的名字（话术参数，同 `_SAMPLE_N`）
_NAMES_N = 6


def _real_drawings(box) -> list[tuple[object, object]]:
    """框里**按图纸读的**那几份：(图纸对象或 None, 那一份的 BoxFile)。判据同 `from_files.Box.summary_text`：
    `doc_kind == "drawing"`、不是扫描件 / 照片（那两种挂在 `drawings` 上的只是预览）。"""
    by_path = {_path_key(getattr(d, "path", "")): d for d in getattr(box, "drawings", None) or []}
    out = []
    for bf in getattr(box, "files", None) or []:
        if getattr(bf, "doc_kind", "") != "drawing" or getattr(bf, "fmt", "") in ("pdf_scan", "image"):
            continue
        out.append((by_path.get(_path_key(getattr(bf, "path", ""))), bf))
    return out


def _no_pieces_reason(drawing) -> str:
    """图纸读出来了、却一片带编号的玻璃都没有：编号表那一层有话要说就是它（`AnyDrawing.details.notes`），没有就不编。"""
    details = getattr(drawing, "details", None)
    if details is None:
        details = getattr(getattr(drawing, "features", None), "details", None)
    notes = [str(n).strip().rstrip("。") for n in (getattr(details, "notes", None) or []) if str(n).strip()]
    return notes[0] if notes else ""


def _table_word(box) -> str:
    if getattr(box, "material_lists", None):
        return "料单"
    if getattr(box, "task_sheets", None):
        return "生产任务单"
    return "逐片明细"


def _is_unread_drawing(bf) -> bool:
    """这一份是按图纸读的、却没读出来（`_drawings_left_out` 的 (a) 恒报它，判据同那里）。"""
    return (getattr(bf, "doc_kind", "") == "drawing" and getattr(bf, "fmt", "") not in ("pdf_scan", "image")
            and not getattr(bf, "read", False))


#: 一份「按图纸读的」文件该叫什么（2026-11-09 第二轮：判成文字版的 PDF——员工尺寸表打印成的那种——原先也叫「图纸」）。
#: (名词, 量词)，按读它时判出来的格式说（`BoxFile.fmt`）；认不出的叫「文件」
_KIND_NOUNS = {"dwg": ("图纸", "张"), "dxf": ("图纸", "张"), "pdf_vector": ("图纸", "张"), "pdf_text": ("PDF", "份")}


def _kind_noun(bf) -> tuple[str, str]:
    return _KIND_NOUNS.get(str(getattr(bf, "fmt", "") or ""), ("文件", "份"))


def _listed_drawing_nos(boxes) -> set[str]:
    """各框料单上读出的加工图编号（`rules.check_drawing_crossref` 那一份 `listed` 的口径：`drawing_no` / `frame_drawing_no`，「-」不算）。"""
    out: set[str] = set()
    for box in boxes or []:
        for ml in getattr(box, "material_lists", None) or []:
            for sheet in ml.sheets:
                for ln in sheet.lines:
                    for v in (getattr(ln, "drawing_no", ""), getattr(ln, "frame_drawing_no", "")):
                        v = str(v or "").strip()
                        if v and v != "-":
                            out.add(v)
    return out


def _drawings_left_out(filled, idx_of, *, boxes=None, rules_section: dict | None = None) -> list[CheckFinding]:
    """图纸一片都没参与逐片比对时说出来（2026-11-09 复核 critic-1；第二轮按主会话口径 5 定成下面三种）。

    用户那种放法（图纸放框 1、员工尺寸表放框 2）下，没装 CAD 转换器的电脑上四份 DWG 一张都读不出、图纸上的编号表认不出、
    图纸和表一起拖进了同一个框——报告开头一律写「没发现问题。」，那一行「对上了：编号不重复 166 个」还是员工表自己框里的规则算的，
    跟图纸毫无关系。三种原因各说各的，同一个原因的几份并成一条，点名是哪几份：

    - **(a) 没读出来**（`BoxFile.read` 为假：没有 CAD 通道、超过自动读取的上限、打不开）：不论同框、别的框有什么都报提醒，
      原因取那份说明的最后一句；
    - **(b) 读出来了、既没给出带编号的玻璃、也没参加图号核对**（这一趟料单上读出的加工图编号与它的图号一个都没对上，
      或者料单根本没读出加工图编号），而别的框有逐片明细：报提醒。**只读出图号、图上一片玻璃都没有的不算**（加工图、节点图：
      本来就只对图号，图号对不成时 `drawing-crossref` 在「没核」里说「料单里没读出加工图编号…没得比」——老用法「料单 × 加工图 /
      节点图 对图号」不许多出这条提醒）；图上读出了玻璃轮廓却没认出编号（编号表改了表头）、什么都没读出（员工尺寸表打印成的
      PDF）的照报；
    - **(c) 和料单放在同一个框里**（`index_box` 有别的逐片单据就不收图纸）：图上给出了带编号的玻璃，另一个框里有逐片明细时报提醒；
      别的框没有逐片明细（只用了一个框，「单框放料单加编号图」那种老用法）只是一句没核成，进「没核」那一行。
    """
    out: list[CheckFinding] = []
    section = rules_section if isinstance(rules_section, dict) else {}
    crossref_on = bool((section.get("drawing-crossref") or {}).get("enabled", True))
    listed = _listed_drawing_nos(boxes if boxes is not None else filled) if crossref_on else set()
    for box in filled:
        idx = idx_of[id(box)]
        others = [o for o in filled if o is not box]
        others_pieces = any(idx_of[id(o)].pieces for o in others)
        groups: dict[tuple, list[tuple[str, str]]] = {}
        for drawing, bf in _real_drawings(box):
            key = _path_key(getattr(bf, "path", ""))
            if idx.drawing_used.get(key):
                continue
            noun, measure = _kind_noun(bf)
            name = getattr(bf, "name", "") or Path(str(getattr(bf, "path", ""))).name or noun
            if not getattr(bf, "read", False):
                cat, reason, sev = "unread", unread_reason(getattr(bf, "note", "")), "warning"
            elif not idx.drawing_found.get(key):
                nos = {str(n).strip() for n in (getattr(drawing, "drawing_nos", None) or []) if str(n).strip()}
                took_part = bool(nos & listed)
                only_numbers = bool(nos) and not idx.drawing_shapes.get(key)
                if not others_pieces or took_part or only_numbers:
                    continue
                cat, reason, sev = "nopieces", _no_pieces_reason(drawing), "warning"
            elif idx.from_table:
                cat, reason = "sharing", _table_word(box)
                sev = "warning" if others_pieces else "info"
            else:
                continue
            groups.setdefault((cat, reason, sev, noun, measure), []).append((name, str(getattr(bf, "path", ""))))
        for (cat, reason, sev, noun, measure), items in groups.items():
            out.append(_left_out_finding(box.label, cat, reason, sev, items, noun=noun, measure=measure))
    return out


def _left_out_finding(label: str, cat: str, reason: str, sev: str, items, *, noun: str = "图纸",
                      measure: str = "张") -> CheckFinding:
    names = [n for n, _p in items]
    shown = "、".join(names[:_NAMES_N]) + (f" 等 {len(names)} {measure}" if len(names) > _NAMES_N else "")
    one = len(items) == 1
    sep = " " if noun[:1].isascii() else ""          # 「里的 PDF「…」」：西文名词两边留空格，同「这份 PDF 有文字层」
    who = (f"「{label}」里的{sep}{noun}「{names[0]}」" if one
           else f"「{label}」里 {len(items)} {measure}{sep}{noun}（{shown}）")
    if cat == "unread":
        msg = f"{who}没读出来" + (f"：{reason}" if reason else "")
    elif cat == "nopieces":
        msg = f"{who}上没读出带编号的玻璃" + (f"：{reason}" if reason else "")
    else:
        msg = f"{who}和{reason}放在同一个框里，没参与逐片比对。"
    spot = (items[0][1], "drawing", "") if one else ()
    return CheckFinding(rule_id=NOCOMPARE_ID, severity=sev, message=msg, expected="", actual="未提供", where=label,
                        source_file=str(spot[0]) if spot else "", source_kind=str(spot[1]) if spot else "",
                        aspects=["pieces", "size", "qty"])


def _note(pocket, rule_id: str, *, compared: int, unit: str, skipped: int = 0,
          note: str = "") -> None:
    """跨框规则记账。口径与 `rules._tally` 一致：只记**真比过的**项数。

    `skipped` 是「有这一格、但缺值比不了」的项数（2026-09-16 补）。
    `CheckTally.skipped` 与核对报告里「另有 N 项缺值没比」那句早就写好了，
    只有跨框这一族一直没往里写数——于是报告上「比了 1 个抬头字段，都对」
    底下藏着三格根本没比。
    """
    if pocket is None:
        return
    cur = pocket.setdefault(rule_id, {"compared": 0, "skipped": 0, "unit": unit, "note": ""})
    cur["compared"] += int(compared)
    cur["skipped"] += int(skipped)
    cur["unit"] = unit
    if note:
        cur["note"] = (cur["note"] + "；" + note) if cur["note"] else note


@dataclass
class _PairScope:
    """一对框里哪些编号两边都有、一边多出来的落在哪几张分表 / 几份图纸上（2026-11-09 复核 critic-6；第二轮按口径 6 收窄）。

    `far`：多出来的里面，所在那张分表 / 那份图纸上**一个编号都没对上另一边**的那几个——一张图纸对整本员工表时，
    表上另外三张分表的编号就是这种，它们不是这张图要核的东西。`near`：落在两边都有编号的那张表上的（同一张表里多一行，真问题）。

    **只有被查那一侧（`_compare_pair` 的 b，编号大的那一框）才分 far，而且要范本那一侧（a）的编号被查里全都有**（a 是 b 的子集）。
    别的情况 far 一律是空的、照改动之前逐个报：范本有整张分表 / 整份图纸在被查里缺了（员工漏勾了一张表、删了一张，
    料单两张分表对只下了一张的任务单），两边各有一组对不上（员工把一整张图的编号换了写法）——那正是要报出来的真问题，
    第一轮两边一律收成一句没核成、合计也跟着只算对得上的那几张，报告写「没发现问题」（复核 blocker）。
    两边一个共同编号都没有时也不分（那是「可能根本不是同一批玻璃」，照原样报）。"""

    both: list[str]
    only: dict[int, list[str]]
    far: dict[int, list[str]]
    shared_groups: dict[int, set[str]]

    @property
    def restricted(self) -> bool:
        return any(self.far.values())


def _pair_scope(a: BoxIndex, b: BoxIndex) -> _PairScope:
    both = sorted(set(a.pieces) & set(b.pieces))
    scope = _PairScope(both=both, only={}, far={}, shared_groups={})
    for side, other in ((a, b), (b, a)):
        scope.only[id(side)] = sorted(set(side.pieces) - set(other.pieces))
        scope.far[id(side)] = []
        scope.shared_groups[id(side)] = {g for no in both for g in side.groups_of(no)}
    if both and not scope.only[id(a)]:
        shared = scope.shared_groups[id(b)]
        scope.far[id(b)] = [no for no in scope.only[id(b)] if b.groups_of(no) and not (b.groups_of(no) & shared)]
    return scope


def _places_text(idx: BoxIndex, groups) -> str:
    """「分表「1104-…」「1105-…」、图纸「X.dxf」」这样一截（数据，按出现先后，每种最多点 4 个名字）。"""
    by_kind: dict[str, list[str]] = {}
    for kind, name in idx.group_labels(groups):
        by_kind.setdefault(kind, []).append(name)
    bits = []
    for kind, names in by_kind.items():
        shown = "".join(f"「{n}」" for n in names[:4])
        bits.append(f"{kind}{shown}" + (f" 等 {len(names)} {'份' if kind != '分表' else '张'}" if len(names) > 4 else ""))
    return "、".join(bits)


def _compare_pair(a: BoxIndex, b: BoxIndex, rules_section: dict,
                  pocket: dict | None = None) -> list[CheckFinding]:
    out: list[CheckFinding] = []
    scope = _pair_scope(a, b)
    out.extend(_piece_diff(a, b, rules_section, pocket, scope=scope))
    out.extend(_config_diff(a, b, rules_section))
    out.extend(_glass_diff(a, b, rules_section, pocket))
    out.extend(_total_diff(a, b, rules_section, pocket, scope=scope))
    out.extend(_drawing_diff(a, b, rules_section))
    out.extend(_head_diff(a, b, rules_section, pocket))
    out.extend(_text_blocks(a, b))
    return out


def _text_blocks(a: BoxIndex, b: BoxIndex) -> list[CheckFinding]:
    """把两边的大段文字（加工要求、表尾备注）**如实列出来，并说明还没有规则在判**。

    2026-09-16 用户：「现在的核对功能可能过于专注数字和表格中的项目，有些额外项，
    比如加工要求、甲方乙方公司名字等这些要么识别不到要么没识别。」

    查实：**加工要求读出来了**（合同 `requirements_text`，冠鲁那份 374 字、金昌达 189 字，
    内容是「精磨四边 / 钢化打CCC标 / 双银膜系为XDTN0080」这些真加工口径），
    只是全仓 `bll/check/` 里一条规则都没碰过它——**读到了却装作不存在，
    比读不出来更容易让人以为系统看过了**（铁律 3）。

    **这一轮为什么只列不判**：语义判定必须走人确认过的词表（铁律 1，核对是拦截性的），
    而真云库的 `normalize_dict` 现在是空的——现在就逐条比，「精磨四边」对「磨边」
    会一路判成对不上，刷屏且全是误报，比不判糟得多。所以先把这一块摆到人眼前、
    说清楚「读到了 N 条、还没有规则在判」，判不判留给词表攒起来之后。

    级别固定 info：它不是发现，是「这一项还没核」。
    """
    out: list[CheckFinding] = []
    for idx in (a, b):
        if not idx.text_blocks:
            continue
        names: list[str] = []
        for name, _text, _p, _k in idx.text_blocks:
            if name not in names:       # 同一张分表两条备注，名字只印一遍
                names.append(name)
        chars = sum(len(text) for _n, text, _p, _k in idx.text_blocks)
        path, kind = idx.only_file()
        shown = "、".join(names[:_SAMPLE_N])
        if len(names) > _SAMPLE_N:
            shown += f" 等 {len(names)} 处"
        # 文案里**不用 `**` 这类记号**（铁律 5：UI 纯文字，禁 Markdown 与象形字符）
        out.append(_info(
            NOCOMPARE_ID,
            f"「{idx.label}」读到了 {len(idx.text_blocks)} 段文字说明"
            f"（{shown}，共 {chars} 字），但还没有规则在核对这些文字。",
            # 2026-09-28 铁律 12：原先还接「请人工过一遍」与一整段为什么要先攒词典、
            # 去知识库「归一词典」里确认的说明——那是下一步与功能说明，删；只说没核这件事
            where=idx.label, spot=(path, kind, "") if path else (), aspects=("text",)))
    return out


# ---------------------------------------------------------------- 1 逐片明细

def _alt_ratio(params: dict) -> float:
    """异形片另几条竖边认到多远（`alt_height_ratio`，见 `PIECE_DEFAULTS`）：没写、写坏了、写成负数用缺省。"""
    v = _num(params, "alt_height_ratio")
    return float(PIECE_DEFAULTS["alt_height_ratio"]) if v is None or v < 0 else v


def _piece_diff(a: BoxIndex, b: BoxIndex, rules_section: dict,
                pocket: dict | None = None, *, scope: _PairScope | None = None) -> list[CheckFinding]:
    """两个框的逐片明细：缺行/多行、尺寸、数量、弯钢半径。"""
    rule_id = "box-piece-diff"
    params = rules_section.get(rule_id) or {}
    if not params.get("enabled", True):
        return []
    tol = _num(params, "size_tol_mm")
    cap = _int(params, "max_report")
    missing = [k for k, v in (("size_tol_mm", tol), ("max_report", cap)) if v is None]
    if missing:
        return [_missing_param(rule_id, k) for k in missing]
    ratio = _alt_ratio(params)

    pair = f"{a.label} × {b.label}"
    # 「没得比」这两条也要记一笔 compared=0。否则本条规则既没有发现、又没有计数，
    # 核对报告会把它算进「跑完没报问题」——而同一份报告的「没核成」那一节
    # 正写着「逐片比对这一项没得比」，两节自相矛盾（2026-09-15 实跑照出来的）。
    if not a.pieces and not b.pieces:
        _note(pocket, rule_id, compared=0, unit=PIECE_UNIT)
        return [_info(NOCOMPARE_ID, f"{pair}：两边都没有带玻璃编号的明细"
                               "（合同只有价档、图纸只有图号都属这种），逐片比对这一项没得比。",
                      where=pair, aspects=("pieces", "size", "qty"))]
    if not a.pieces or not b.pieces:
        _note(pocket, rule_id, compared=0, unit=PIECE_UNIT)
        empty, full = (a, b) if not a.pieces else (b, a)
        return [_info(NOCOMPARE_ID, f"{pair}：「{empty.label}」里没有带玻璃编号的明细，"
                               f"「{full.label}」有 {len(full.pieces)} 个编号，逐片比对这一项没得比。",
                      where=pair, aspects=("pieces", "size", "qty"))]

    out: list[CheckFinding] = []
    omitted = 0
    scope = scope or _pair_scope(a, b)
    for side, other in ((a, b), (b, a)):
        far = scope.far[id(side)]
        near = [no for no in scope.only[id(side)] if no not in set(far)]
        # 另一边的编号这一边全都有（一张图纸对整本员工表）：多出来的不是「可能根本不是同一批玻璃」，说清哪边都有（2026-11-09 复核 critic-6）
        subset = not scope.only[id(other)]
        out.extend(_one_sided(
            rule_id, params, "玻璃编号", side.label, other.label,
            near, cap, side.where_of,
            # 2026-12-02 收短：不再猜「两边可能根本不是同一批玻璃」
            many_note=(f"；「{other.label}」的 {len(other.pieces)} 个编号在「{side.label}」里都有" if subset
                       else ""),
            spot_of=side.spot_of, only_file=side.only_file()))
        if far:
            out.append(_far_info(side, other, far, subset=subset and not near))

    both = scope.both
    sized = 0                               # 两边都写了宽高、真比过尺寸的编号（「逐片尺寸数量 N 个」只数它们）
    blank_both: list[str] = []              # 两边都没写宽高（S 弧这类）：尺寸没比、只比了数量
    partial_both: list[str] = []            # 两边都没写全（一边只写了宽、一边只写了高这类）：尺寸同样没比
    unread_on_drawing: dict[int, list[str]] = {}   # 图纸 / 扫描件那一边没读出宽高的（id(那一框) → 编号）
    blank_one = 0                           # 一边有宽高、另一边那一行空着（报了提醒的）
    partial_off = 0                         # 两边都没写全、两边都写了的那一格却对不上（报了的）
    qty_cmp = 0                             # 两边都写了数量、比过数量的编号
    for no in both:
        sa, sb = a.sizes_of(no), b.sizes_of(no)
        if sa and sb:
            sized += 1
            if _sizes_differ_opts(a.size_options(no, tol=tol, ratio=ratio),
                                  b.size_options(no, tol=tol, ratio=ratio), tol):
                if len(out) < cap:
                    out.append(_finding(
                        rule_id, params,
                        f"玻璃编号「{no}」尺寸对不上：{a.label} 是 {_sizes_text(sa)}，"
                        f"{b.label} 是 {_sizes_text(sb)}" + _edges_said(a, b, no),
                        expected=f"{a.label}：{_sizes_text(sa)}",
                        actual=f"{b.label}：{_sizes_text(sb)}",
                        where=f"{a.where_of(no)}　对　{b.where_of(no)}",
                        spot=b.spot_of(no), item=no, aspects=("size",)))
                else:
                    omitted += 1
        elif sa or sb:
            # 一边写了宽高、另一边那一行宽高空着（2026-11-09 复核 sheets-2 / checkui-2）：原先跳过不比、照样算进「对上了」
            have, lack, have_sizes = (a, b, sa) if sa else (b, a, sb)
            if lack.read_not_written(no):
                unread_on_drawing.setdefault(id(lack), []).append(no)
            elif len(out) < cap:
                blank_one += 1
                # 只写了宽的说「没写高」、只写了高的说「没写宽」（第二轮口径 7：料单组这一轮起只空一格的行也收进来）
                said = _blank_said(lack.pieces.get(no, []))
                # 写了的那一格拿去比（2026-11-09 第三轮）：宽写成 1210、高空着，原先只说「没写高」，和宽写对时一字不差。
                # 对不上就把写着的数说出来，级别跟这条规则走（那一格是写错了，不只是漏填）；对得上照旧是「没写高」那一句提醒
                off = _written_off(lack.pieces.get(no, []), have.size_options(no, tol=tol, ratio=ratio), tol)
                lead = said + (f"、{off}" if off else "")
                out.append(_finding(
                    rule_id, params,
                    f"玻璃编号「{no}」：{lack.label} {lead}，{have.label} 是 {_sizes_text(have_sizes)}"
                    + (_edges_said(a, b, no) if off else ""),
                    expected=f"{have.label}：{_sizes_text(have_sizes)}", actual=f"{lack.label}：{lead}",
                    where=f"{a.where_of(no)}　对　{b.where_of(no)}",
                    spot=lack.spot_of(no), item=no, aspects=("size",), severity="" if off else "warning"))
            else:
                blank_one += 1
                omitted += 1
        elif _any_size_written(a, no) or _any_size_written(b, no):
            # 两边都没写全，可两边都写了的那一格照比（2026-11-09 第三轮：两边都只写了宽、宽差 10 mm，原先只记一句「没写全宽高」）
            off = "" if a.read_not_written(no) or b.read_not_written(no) else _partial_pair_off(a, b, no, tol)
            if off and len(out) < cap:
                partial_off += 1
                out.append(_finding(
                    rule_id, params, f"玻璃编号「{no}」{off}",
                    expected=f"{a.label}：{_blank_said(a.pieces.get(no, []))}",
                    actual=f"{b.label}：{_blank_said(b.pieces.get(no, []))}",
                    where=f"{a.where_of(no)}　对　{b.where_of(no)}",
                    spot=b.spot_of(no), item=no, aspects=("size",)))
            elif off:
                partial_off += 1
                omitted += 1
            else:
                partial_both.append(no)
        else:
            blank_both.append(no)
        ra, rb = a.radii_of(no), b.radii_of(no)
        if ra and rb and _radii_differ(ra, rb, tol):
            # 弯钢半径（2026-11-09 武清）：两边都写了才比。料单常把 4596.65 写成 R4597，容差同尺寸那一档
            if len(out) < cap:
                out.append(_finding(
                    rule_id, params,
                    f"玻璃编号「{no}」弯钢半径对不上：{a.label} 是 {_radii_text(ra)}，"
                    f"{b.label} 是 {_radii_text(rb)}",
                    expected=f"{a.label}：{_radii_text(ra)}", actual=f"{b.label}：{_radii_text(rb)}",
                    where=f"{a.where_of(no)}　对　{b.where_of(no)}",
                    spot=b.spot_of(no), item=no, aspects=("size",)))
            else:
                omitted += 1
        elif bool(ra) != bool(rb):
            # 一边写了半径、另一边那一张分表别的行都写了半径、这一行却空着：漏填，下车间没法弯（2026-11-09 复核 checkui-4）。
            # 整张表都没有半径的（没有半径列）照旧不比，不刷屏
            have, lack, have_r = (a, b, ra) if ra else (b, a, rb)
            if lack.radius_left_blank(no):
                if len(out) < cap:
                    out.append(_finding(
                        rule_id, params,
                        f"玻璃编号「{no}」：{lack.label} 没写弯钢半径，{have.label} 是 {_radii_text(have_r)}",
                        expected=f"{have.label}：{_radii_text(have_r)}", actual=f"{lack.label}：没写弯钢半径",
                        where=f"{a.where_of(no)}　对　{b.where_of(no)}",
                        spot=lack.spot_of(no), item=no, aspects=("size",), severity="warning"))
                else:
                    omitted += 1
        qa, qb = a.qty_of(no), b.qty_of(no)
        qty_cmp += int(qa is not None and qb is not None)
        if qa is not None and qb is not None and qa != qb:
            if len(out) < cap:
                out.append(_finding(
                    rule_id, params,
                    f"玻璃编号「{no}」数量对不上：{a.label} 是 {qa} 片，"
                    f"{b.label} 是 {qb} 片",
                    expected=f"{a.label}：{qa}", actual=f"{b.label}：{qb}",
                    where=f"{a.where_of(no)}　对　{b.where_of(no)}",
                    spot=b.spot_of(no), item=no, aspects=("qty",)))
            else:
                omitted += 1

    # 记账：「逐片尺寸数量 N 个」只数真比过尺寸的（2026-11-09 复核 sheets-2）。两边都没写宽高的（S 弧）、图纸那一边没读出宽高的、
    # 一边空着报了提醒的都不算，记进 skipped（报告悬停里「另有 N 个玻璃编号缺值没比」），两边都没写的另在说明里点名。
    # 一片尺寸都没比成、只比了数量的记成「逐片数量 N 个」（第二轮：原先一个字不记，报告开头写「这一次什么都没核成」）
    unread_n = sum(len(v) for v in unread_on_drawing.values())
    bits = [f"{pair}：两边都有的编号 {len(both)} 个，比过宽高的 {sized} 个"]
    if blank_both:
        bits.append(f"两边都没写宽高、只比了数量的：{_sample(blank_both)}")
    if partial_both:
        bits.append(f"两边都没写全宽高、只比了数量的：{_sample(partial_both)}")
    if unread_n:
        bits.append(f"没读出宽高的：{_sample([n for v in unread_on_drawing.values() for n in v])}")
    _note_pieces(pocket, rule_id, sized=sized, qty_cmp=qty_cmp, both_n=len(both),
                 skipped=len(blank_both) + len(partial_both) + unread_n + blank_one + partial_off,
                 note="；".join(bits))
    for side in (a, b):
        nos = unread_on_drawing.get(id(side)) or []
        if nos:
            other = b if side is a else a
            where_said = "图上" if all(side.from_drawing(no) for no in nos) else ""
            out.append(_info(
                NOCOMPARE_ID,
                f"{pair}：「{side.label}」{where_said}有 {len(nos)} 个编号没读出宽高（{_sample(nos)}），"
                f"「{other.label}」写了宽高，这几片尺寸没比。",
                where=pair, aspects=("size",)))
    for nos, said in ((blank_both, "两边都没写宽高"), (partial_both, "两边都没写全宽高")):
        if nos and not sized:
            # 一片都没比过尺寸：不说一句的话，这条规则既没有发现、「对上了」里又不出现，报告上一个字都没有
            out.append(_info(
                NOCOMPARE_ID,
                f"{pair}：两边都有的 {len(nos)} 个编号{said}（{_sample(nos)}），逐片尺寸没比"
                + ("，只比了数量。" if qty_cmp else "。"),
                where=pair, aspects=("size",)))

    if omitted:
        out.append(_info(
            rule_id,
            # 2026-09-28 铁律 12：「上限在 config/… 的 max_report」是指路，删；条数照说
            f"{pair}：尺寸与片数的差异还有 {omitted} 条没有列出。",
            where=pair, aspects=("size", "qty")))
    return out


def _sample(nos: list[str]) -> str:
    return "、".join(nos[:_SAMPLE_N]) + (" 等" if len(nos) > _SAMPLE_N else "")


def _any_size_written(idx: BoxIndex, no: str) -> bool:
    return any(p.width_mm is not None or p.height_mm is not None for p in idx.pieces.get(no, []))


def _blank_said(rows) -> str:
    """这一片宽高缺了哪一样（数据，2026-11-09 第二轮口径 7）：只写了宽的「没写高」、只写了高的「没写宽」、
    几行各缺各的「没写全宽高」、一样都没写的「没写宽高」。"""
    has_w = any(p.width_mm is not None for p in rows)
    has_h = any(p.height_mm is not None for p in rows)
    if not has_w and not has_h:
        return "没写宽高"
    if has_w and not any(p.height_mm is not None for p in rows):
        return "没写高"
    if has_h and not any(p.width_mm is not None for p in rows):
        return "没写宽"
    return "没写全宽高"


#: 宽、高各是 `(宽, 高)` 二元组里的第几格，给人看叫什么（`_written_off` / `_partial_pair_off` 用）
_DIMS = ((0, "宽"), (1, "高"))


def _written_vals(rows, k: int) -> list[float]:
    """这几行写了的宽（k=0）或高（k=1），去重排好（数据）。"""
    return sorted({v for v in ((p.width_mm if k == 0 else p.height_mm) for p in rows) if v is not None})


def _off_from(vals, refs, tol: float) -> bool:
    """`vals` 里有没有一个数在 `refs` 里找不到容差内的（`refs` 空着不算对不上：没得比）。"""
    return bool(refs) and any(not any(abs(v - r) <= tol + _EPS for r in refs) for v in vals)


def _written_off(rows, options, tol: float) -> str:
    """只写了一格的那几行（宽高没写全），写了的那一格和另一边对应那一格对不对得上（2026-11-09 第三轮）。

    `options` 是另一边每一条明细几种都算对的尺寸（`BoxIndex.size_options`，异形片另几条竖边照认）。对不上的那一格回
    「宽是 1210」这样一截（这几行写了的宽全摆出来），几格都对不上用「、」接；都对得上（或一格都没写）回空串。数据，不判语义。"""
    bits = []
    for k, name in _DIMS:
        vals = _written_vals(rows, k)
        if vals and _off_from(vals, [s[k] for opts in options for s in opts], tol):
            bits.append(f"{name}是 {'、'.join(fmt_num(v, 3) for v in vals)}")
    return "、".join(bits)


def _partial_pair_off(a: BoxIndex, b: BoxIndex, no: str, tol: float) -> str:
    """两边都没写全宽高，两边都写了的那一格对不对得上（2026-11-09 第三轮）。对不上回「两边宽对不上：…」那一截，否则空串。"""
    rows_a, rows_b = a.pieces.get(no, []), b.pieces.get(no, [])
    bits = []
    for k, name in _DIMS:
        va, vb = _written_vals(rows_a, k), _written_vals(rows_b, k)
        if va and vb and (_off_from(va, vb, tol) or _off_from(vb, va, tol)):
            bits.append(f"{name}对不上：{a.label} 是 {'、'.join(fmt_num(v, 3) for v in va)}，"
                        f"{b.label} 是 {'、'.join(fmt_num(v, 3) for v in vb)}")
    if not bits:
        return ""
    return "；".join(bits) + f"（{a.label} {_blank_said(rows_a)}，{b.label} {_blank_said(rows_b)}）"


def _note_pieces(pocket, rule_id: str, *, sized: int, qty_cmp: int, both_n: int, skipped: int, note: str) -> None:
    """跨框逐片那一条记账（口径同 `_note`）：比过尺寸的记 `PIECE_UNIT`；一片尺寸都没比成、只比了数量的记 `QTY_ONLY_UNIT`。
    三个框以上两两比时几对的记法不一样：有一对比过尺寸就整条按「逐片尺寸数量」记，只比了数量的那几对算进没比（skipped）。"""
    if pocket is None:
        return
    cur = pocket.get(rule_id)
    qty_mode = cur is not None and cur.get("unit") == QTY_ONLY_UNIT
    if sized:
        if qty_mode:
            cur["skipped"] += cur["compared"]
            cur["compared"] = 0
        _note(pocket, rule_id, compared=sized, skipped=skipped, unit=PIECE_UNIT, note=note)
    elif qty_cmp and (cur is None or qty_mode or not cur.get("compared")):
        _note(pocket, rule_id, compared=qty_cmp, skipped=max(0, both_n - qty_cmp), unit=QTY_ONLY_UNIT, note=note)
    else:
        _note(pocket, rule_id, compared=0, skipped=skipped,
              unit=(cur or {}).get("unit") or PIECE_UNIT, note=note)


@dataclass
class ItemCounts:
    """几个点名的编号在各框之间比了哪几样（给「核对要求」点名几片时用，口径同 `_piece_diff`，2026-11-09 复核 critic-4）。"""

    boxes: list[str] = field(default_factory=list)     # 有逐片明细的那几个框
    in_all: list[str] = field(default_factory=list)    # 每个框里都有的编号（框里的写法）
    sized: list[str] = field(default_factory=list)     # 其中每个框都写了宽高、比过尺寸的
    #: 没写全宽高、可每个框都写了宽或都写了高的：只比了写着的那一格（`_written_off`，2026-11-09 第三轮）
    half: list[str] = field(default_factory=list)
    qty: list[str] = field(default_factory=list)       # 每个框都写了数量、比过数量的
    radius: list[str] = field(default_factory=list)    # 每个框都写了弯钢半径、比过半径的


def item_counts(indexes, wanted, fold) -> ItemCounts:
    """`wanted`（折叠过的编号，`fold` 是核对要求那一份折叠法）在这几个框（`index_box` 收的索引）之间比了哪几样。
    只看有逐片明细的框；某个框里没有、或几个框的写法折叠后才一样（比对时算两个编号）的不算「都有」。"""
    idxs = [i for i in indexes or [] if i.pieces]
    out = ItemCounts(boxes=[i.label for i in idxs])
    if len(idxs) < 2:
        return out
    maps = [{fold(k): k for k in i.pieces} for i in idxs]
    for w in wanted:
        keys = [m.get(w) for m in maps]
        if any(k is None for k in keys) or len(set(keys)) != 1:
            continue
        no = keys[0]
        if no in out.in_all:
            continue
        out.in_all.append(no)
        if all(i.sizes_of(no) for i in idxs):
            out.sized.append(no)
        elif (any(all(_written_vals(i.pieces.get(no, []), k) for i in idxs) for k, _name in _DIMS)
              and not any(i.read_not_written(no) for i in idxs if not i.sizes_of(no))):
            # 图纸 / 扫描件那一边没读全的不比（同 `_piece_diff`：那是没读出来，写着的那一格也不拿去比）
            out.half.append(no)
        if all(i.qty_of(no) is not None for i in idxs):
            out.qty.append(no)
        if all(i.radii_of(no) for i in idxs):
            out.radius.append(no)
    return out


def _edges_said(a: BoxIndex, b: BoxIndex, no: str) -> str:
    """尺寸对不上时把图上几条竖边都摆出来（数据，2026-11-09 复核 checkui-1：异形片员工取的是哪条边一眼看得出）。"""
    bits = []
    for idx in (a, b):
        edges = idx.edges_of(no)
        if len(edges) > 1:
            bits.append(f"{idx.label} 图上几条竖边 {' / '.join(fmt_num(v, 3) for v in edges)}")
    return f"（{'；'.join(bits)}）" if bits else ""


def _far_info(side: BoxIndex, other: BoxIndex, far: list[str], *, subset: bool) -> CheckFinding:
    """一边多出来的编号整张分表 / 整份图纸都对不上另一边：收成一句没核成（2026-11-09 复核 critic-6）。

    一张图纸对整本员工表（用户「任何一张图纸和其中 excel 的尺寸表进行核对」）：表上另外几张分表的编号原先
    逐个报、或收成一句「两边可能根本不是同一批玻璃」，这张图上那几十片明明都对上了，报告一个字不提。"""
    groups = set().union(*(side.groups_of(no) for no in far))
    head = f"「{other.label}」的 {len(other.pieces)} 个编号在「{side.label}」里都有；" if subset else ""
    path, kind = side.only_file()
    return _info(
        NOCOMPARE_ID,
        f"{head}「{side.label}」另有 {len(far)} 个编号在{_places_text(side, groups)}上，"
        f"「{other.label}」里一个都没有，没参与比对（例如 {_sample(far)}）。",
        where=f"{side.label} × {other.label}", spot=(path, kind, "") if path else (),
        aspects=("pieces",))


#: 收成一条时举几个例子。**话术参数，不是业务限值**——同 _EPS 的性质，不进 YAML。
_SAMPLE_N = 5


def _one_sided(rule_id: str, params: dict, kind_zh: str, side: str, other: str,
               names: list[str], cap: int, where_of, *,
               many_note: str = "", spot_of=None, only_file=()) -> list[CheckFinding]:
    """「这边有、那边没有」的那些号。

    **少就逐条列，多就收成一条**（2026-09-11 拿真实样例实测出来的）：
    料单（194 片）对全厂导出的 ReportServer.pdf（2880 片）时，逐条列会刷出 700 多条，
    把真正有用的「尺寸对不上」埋得一条都看不见——同 rules.py 里记着的那次 471 条误报。
    收成一条也**如实给总数与例子**，绝不静默丢掉（铁律 3）。

    **定位指向「有这一号的那一侧」（2026-09-16）**：这一条说的是
    「`side` 有、`other` 没有」，`other` 那份文件里**根本没有可停的行**——
    指过去等于打开一份文件却指不出任何位置。用户要的「只弹一个文件、
    还看得见哪里有问题」，在这一类上只有指 `side` 才成立。
    收成一条的那种没有具体某一行，只能给整份落点（`only_file`），
    给不出就不给——不编（铁律 3）。
    """
    if not names:
        return []
    if len(names) > cap:
        sample = "、".join(names[:_SAMPLE_N])
        return [_finding(
            rule_id, params,
            f"「{side}」有 {len(names)} 个{kind_zh}在「{other}」里找不到"
            f"：{sample} 等{many_note}",
            expected=f"{other} 也有这些{kind_zh}",
            actual=f"{other} 里一个都没有（共 {len(names)} 个）",
            where=f"{side} × {other}",
            spot=tuple(only_file) if only_file else (),
            aspects=("drawing",) if kind_zh == "图号" else ("pieces",))]
    asp = ("drawing",) if kind_zh == "图号" else ("pieces",)
    return [_finding(
        rule_id, params,
        f"{kind_zh}「{no}」只在「{side}」里有",
        expected=f"{other} 也有 {no}", actual=f"{other} 里没有",
        where=where_of(no),
        spot=spot_of(no) if spot_of else (), item=no if kind_zh != "图号" else "", aspects=asp)
        for no in names]


def _sizes_differ_opts(oa, ob, tol: float) -> bool:
    """两组尺寸算不算对不上。每一条明细可以有几种都算对的尺寸（`BoxIndex.size_options`）：
    A 里每一条要有一种在 B 的某一条的某一种里找得到（容差内），反之亦然。"""
    def close(x, y) -> bool:
        return abs(x[0] - y[0]) <= tol + _EPS and abs(x[1] - y[1]) <= tol + _EPS

    def covered(opts, many) -> bool:
        return any(close(o, s) for o in opts for other in many for s in other)

    return not (all(covered(o, ob) for o in oa) and all(covered(o, oa) for o in ob))


def _radii_differ(ra, rb, tol: float) -> bool:
    def covered(r, many) -> bool:
        return any(abs(r - o) <= tol + _EPS for o in many)

    return not (all(covered(r, rb) for r in ra) and all(covered(r, ra) for r in rb))


def _radii_text(radii) -> str:
    return "、".join(f"R{fmt_num(r, 3)}" for r in radii)


def _sizes_text(sizes) -> str:
    return "、".join(f"{fmt_num(w, 3)}×{fmt_num(h, 3)}" for w, h in sizes)


# ---------------------------------------------------------------- 2 配置写法

def _config_diff(a: BoxIndex, b: BoxIndex, rules_section: dict) -> list[CheckFinding]:
    """同一个编号两边的玻璃配置写法不同。

    **默认关**：料单写的是客户写法、任务单写的是厂内规范式（CONVENTIONS 的
    product_config ↔ 产品名称），同一片玻璃两边本来就不是同一串字，全开会刷屏。
    要拿两份同类单据对配置（旧版料单 × 新版料单）时，在 YAML 里打开。
    """
    rule_id = "box-config-diff"
    params = rules_section.get(rule_id) or {}
    if not _enabled(rules_section, rule_id):
        return []
    cap = _int(params, "max_report")
    if cap is None:
        return [_missing_param(rule_id, "max_report")]

    out: list[CheckFinding] = []
    omitted = 0
    for no in sorted(set(a.pieces) & set(b.pieces)):
        ca, cb = a.configs_of(no), b.configs_of(no)
        if not ca or not cb or set(ca) == set(cb):
            continue
        if len(out) >= cap:
            omitted += 1
            continue
        out.append(_finding(
            rule_id, params,
            f"玻璃编号「{no}」两边配置写法不同：{a.label} 写「{'；'.join(ca)}」，"
            f"{b.label} 写「{'；'.join(cb)}」",
            expected=f"{a.label}：{'；'.join(ca)}", actual=f"{b.label}：{'；'.join(cb)}",
            where=f"{a.where_of(no)}　对　{b.where_of(no)}",
            spot=b.spot_of(no), item=no, aspects=("config",)))
    if omitted:
        out.append(_info(rule_id, f"{a.label} × {b.label}：配置写法差异还有 {omitted} 条没列出。",
                         where=f"{a.label} × {b.label}"))
    return out


def _glass_diff(a: BoxIndex, b: BoxIndex, rules_section: dict,
                pocket: dict | None = None) -> list[CheckFinding]:
    """同一个编号两边是不是同一种玻璃（2026-12-05，判法与留档在 `bll/check/glass_diff.py`）。

    和上面那条逐字比的不一样：两边的配置先照术语库把代号写成标准写法，再读成几片玻璃 / 胶片 / 中空层来比，
    写法不同、读出来一样的不报。一个编号在一边写着几种配置的、有一边读不出的不比，记进「没比成」。"""
    from bll.check import glass_diff

    rule_id = glass_diff.RULE_ID
    params = {**glass_diff.DEFAULTS, **(rules_section.get(rule_id) or {})}
    if not params.get("enabled", True):
        return []
    cap = _int(params, "max_report") or glass_diff.DEFAULTS["max_report"]
    out: list[CheckFinding] = []
    compared = skipped = omitted = 0
    cache: dict[tuple[int, str], object] = {}

    def spec_of(idx: BoxIndex, config: str):
        key = (id(idx), config)
        if key not in cache:
            cache[key] = glass_diff.read(config, idx.probe)
        return cache[key]

    for no in sorted(set(a.pieces) & set(b.pieces)):
        ca, cb = a.configs_of(no), b.configs_of(no)
        if not ca or not cb:
            continue                         # 有一边这个编号没写配置：没有可比的，不算没比成
        if len(ca) != 1 or len(cb) != 1:
            skipped += 1
            continue
        diffs = glass_diff.differences(spec_of(a, ca[0]), spec_of(b, cb[0]))
        if diffs is None:
            skipped += 1
            continue
        compared += 1
        if not diffs:
            continue
        if len(out) >= cap:
            omitted += 1
            continue
        out.append(_finding(
            rule_id, params,
            f"玻璃编号「{no}」两边不是同一种玻璃：{'；'.join(diffs)}",
            expected=f"{a.label}：{ca[0]}", actual=f"{b.label}：{cb[0]}",
            where=f"{a.where_of(no)}　对　{b.where_of(no)}",
            spot=b.spot_of(no), item=no, aspects=("config",)))
    if omitted:
        out.append(_info(rule_id, f"{a.label} × {b.label}：玻璃不一样的还有 {omitted} 个编号没列出。",
                         where=f"{a.label} × {b.label}", aspects=("config",)))
    if compared or skipped:
        _note(pocket, rule_id, compared=compared, unit=glass_diff.UNIT, skipped=skipped,
              note=f"{skipped} 个编号的配置读不出或一个编号写着几种，没比" if skipped else "")
    return out


def _whole_file(idx: BoxIndex) -> tuple:
    """「两边各一个数」那几条（合计、抬头）的落点：**只能到整份文件**。

    这类发现在文件里没有对应的某一格——合计是算出来的、抬头是一行字。
    被查那一框恰好只有一份可读单据时给它一个整份落点（双击至少能把那份打开）；
    有两份以上就连整份都说不准，那就不给（铁律 3：宁可点了没反应也不指错地方）。
    """
    path, kind = idx.only_file()
    return (path, kind, "") if path else ()


# ---------------------------------------------------------------- 3 合计

def _total_diff(a: BoxIndex, b: BoxIndex, rules_section: dict,
                pocket: dict | None = None, *, scope: _PairScope | None = None) -> list[CheckFinding]:
    """两个框的合计片数与合计面积。分批下单时两边本来就不等，故默认只提醒。

    被查那一侧多出来的编号整张分表 / 整份图纸都对不上范本时（`_PairScope.far`，一张图纸对整本员工表），被查那一侧的合计
    只算两边都有编号的那几张分表 / 几份图纸，并说明只算了哪几张（2026-11-09 复核 critic-6：原先报「合计片数对不上：39 对 166」，
    那 127 片根本不是这张图要核的东西）。别的情况（范本整张缺了、两边各有一组对不上）合计照算全部（第二轮口径 6）。"""
    rule_id = "box-total-diff"
    params = rules_section.get(rule_id) or {}
    if not params.get("enabled", True):
        return []
    tol = _num(params, "area_tol_m2")
    if tol is None:
        return [_missing_param(rule_id, "area_tol_m2")]

    pair = f"{a.label} × {b.label}"
    scope = scope or _pair_scope(a, b)
    ga = gb = None
    only_said = ""
    if scope.restricted:
        # 只缩小有 far 的那一侧（口径 6：只会是被查那一侧）；另一侧照算全部
        ga = scope.shared_groups[id(a)] if scope.far[id(a)] else None
        gb = scope.shared_groups[id(b)] if scope.far[id(b)] else None
        only_said = "（只算" + "；".join(
            f"「{idx.label}」的{_places_text(idx, idx_groups)}"
            for idx, idx_groups in ((a, ga), (b, gb)) if idx_groups is not None) + "）"
    out: list[CheckFinding] = []
    qa, qb = a.total_qty(ga), b.total_qty(gb)
    # 有几行没写数量（2026-11-09 第三轮）：同面积那一条——两边缺的是同一批编号就不算那几片接着比；缺的不一样合计片数不比、说一句
    qgap_a, qgap_b = a.qty_gaps(ga), b.qty_gaps(gb)
    qty_partial: list[tuple[str, int]] = []
    if qa is not None and qb is not None and (qgap_a or qgap_b):
        if qgap_a == qgap_b:
            qa, qb = a.qty_without(qgap_a, ga), b.qty_without(qgap_b, gb)
        else:
            qty_partial = [(idx.label, len(mine - theirs)) for idx, mine, theirs in ((a, qgap_a, qgap_b), (b, qgap_b, qgap_a))
                           if mine - theirs]
    qty_ok = qa is not None and qb is not None and not qty_partial
    # 两侧都拿得到才算「比过」；有一侧是 None 就是没得比，一项都不记（铁律 3）
    n_cmp = int(qty_ok)
    if qty_ok and qa != qb:
        out.append(_finding(
            rule_id, params,
            f"合计片数对不上：{a.label} 共 {qa} 片，{b.label} 共 {qb} 片"
            # 2026-12-02 收短：差几片、「分批下单时两边不等属正常」都删了（两边各多少摆着）
            + only_said,
            expected=f"{a.label}：{qa}", actual=f"{b.label}：{qb}", where=pair,
            spot=_whole_file(b), aspects=("total", "qty")))
    ra, rb = a.total_area(ga), b.total_area(gb)
    # 有几行没写面积（宽高空着的行，2026-11-09 起核对框收进来了）：两边缺的是同一批编号（同一份表的 S 弧）就不算那几片接着比；
    # 缺的不一样（一边漏填了一行）合计面积不比、说一句——加起来等于把缺的那行当 0（铁律 3）
    gap_a, gap_b = a.area_gaps(ga), b.area_gaps(gb)
    partial: list[tuple[str, int]] = []
    if ra is not None and rb is not None and (gap_a or gap_b):
        if gap_a == gap_b:
            ra, rb = a.area_without(gap_a, ga), b.area_without(gap_b, gb)
        else:
            partial = [(idx.label, len(mine - theirs)) for idx, mine, theirs in ((a, gap_a, gap_b), (b, gap_b, gap_a))
                       if mine - theirs]
    areas_ok = ra is not None and rb is not None and not partial
    if areas_ok and abs(ra - rb) > tol + _EPS:
        out.append(_finding(
            rule_id, params,
            f"合计面积对不上：{a.label} 共 {ra:.3f}㎡，{b.label} 共 {rb:.3f}㎡"
            + only_said,
            expected=f"{a.label}：{ra:.3f}", actual=f"{b.label}：{rb:.3f}", where=pair,
            spot=_whole_file(b), aspects=("total", "area")))
    n_cmp += int(areas_ok)
    bits = []
    if qty_ok:
        bits.append(f"合计片数 {qa} 对 {qb}"
                    + (f"（两边都没写数量的 {len(qgap_a)} 个编号不算）" if qgap_a and qgap_a == qgap_b else ""))
    elif qty_partial:
        bits.append("合计片数没比（" + "；".join(f"{lbl} 另有 {n} 个编号没写数量" for lbl, n in qty_partial) + "）")
    if areas_ok:
        bits.append(f"合计面积 {ra:.3f}㎡ 对 {rb:.3f}㎡"
                    + (f"（两边都没写面积的 {len(gap_a)} 个编号不算）" if gap_a and gap_a == gap_b else ""))
    elif partial:
        bits.append("合计面积没比（" + "；".join(f"{lbl} 另有 {n} 个编号没写面积" for lbl, n in partial) + "）")
    _note(pocket, rule_id, compared=n_cmp, unit="项合计", skipped=int(bool(partial)) + int(bool(qty_partial)),
          note=f"{pair}：{'、'.join(bits)}{only_said}" if bits else "")
    return out


# ---------------------------------------------------------------- 4 图号

def _drawing_diff(a: BoxIndex, b: BoxIndex, rules_section: dict) -> list[CheckFinding]:
    """两个框里出现的图号集合。图纸、料单的加工图编号、任务单加工要求里的「图号：X」都算。"""
    rule_id = "box-drawing-diff"
    params = rules_section.get(rule_id) or {}
    if not _enabled(rules_section, rule_id):
        return []
    cap = _int(params, "max_report")
    if cap is None:
        return [_missing_param(rule_id, "max_report")]

    pair = f"{a.label} × {b.label}"
    if not a.drawing_nos and not b.drawing_nos:
        return []                       # 两边都没有图号 = 这一项没得比，不值得刷一条说明
    if not a.drawing_nos or not b.drawing_nos:
        empty, full = (a, b) if not a.drawing_nos else (b, a)
        return [_info(NOCOMPARE_ID, f"{pair}：「{empty.label}」里一个图号都没有，"
                               f"「{full.label}」有 {len(full.drawing_nos)} 个，图号这一项没得比。",
                      where=pair, aspects=("drawing",))]

    out: list[CheckFinding] = []
    for side, other in ((a, b), (b, a)):
        out.extend(_one_sided(
            rule_id, params, "图号", side.label, other.label,
            sorted(set(side.drawing_nos) - set(other.drawing_nos)), cap,
            lambda no, s=side: f"{s.label} / {s.drawing_nos[no]}",
            spot_of=lambda no, s=side: s.drawing_spot.get(no, ()),
            only_file=side.only_file()))
    return out


# ---------------------------------------------------------------- 5 抬头

def _head_diff(a: BoxIndex, b: BoxIndex, rules_section: dict,
               pocket: dict | None = None) -> list[CheckFinding]:
    """客户、项目、供方对不对得上——拿错单子是最贵的错，先在这里拦一道。

    客户名与项目名允许**一边是另一边的开头**（ERP 的项目名字段过短会截断，
    见 schemas/order.py 的 TaskSheet.project_name 注），这种不报差异；
    供方按原字比，不做任何宽容。
    2026-10-23 起不比合同号：用户拍板纸面合同上的合同号不读（`Contract` 没有这一格了），
    一单只认订单号。
    """
    rule_id = "box-head-diff"
    params = rules_section.get(rule_id) or {}
    if not params.get("enabled", True):
        return []

    pair = f"{a.label} × {b.label}"
    out: list[CheckFinding] = []
    done: list[str] = []
    #: 「一边有一边没有」的那几格。**2026-09-16 之前这里是一句 `continue`，
    #: 界面上一个字都没有**——用户报「甲方乙方公司名字等这些要么识别不到要么没识别」，
    #: 最大的一块就是它：实测合同 × 料单只比了「项目」一格，合同号 / 客户 / 供方
    #: 三格悄悄跳过，而报告第一节还写着「比了 1 个抬头字段，都对」。
    #: 「比过了都对」与「压根没得比」必须分得出来（铁律 3，同 2026-09-15
    #: 「零条发现不等于对上了」那条）。
    lonely: list[str] = []
    for key in ("客户", "项目", "供方"):
        va, vb = a.heads.get(key) or [], b.heads.get(key) or []
        if not va and not vb:
            continue                    # 两边都没有：这一格两份单据上都不印，不值得说
        if not va or not vb:
            have, miss = (a, b) if va else (b, a)
            vals = va or vb
            lonely.append(f"{key}（只有「{have.label}」写了：{'、'.join(vals)[:40]}）")
            continue
        done.append(key)
        prefix_ok = key in ("客户", "项目")
        if _values_agree(va, vb, prefix_ok=prefix_ok):
            continue
        out.append(_finding(
            rule_id, params,
            f"{key}对不上：{a.label}「{'、'.join(va)}」，"
            # 2026-09-28 铁律 12：只说两边各写了什么；「请先确认…是不是同一单」是下一步，删
            f"{b.label}「{'、'.join(vb)}」",
            expected=f"{a.label}：{'、'.join(va)}", actual=f"{b.label}：{'、'.join(vb)}",
            where=pair, spot=_whole_file(b)))
    if lonely:
        out.append(_info(
            NOCOMPARE_ID,
            # 2026-09-28 铁律 12：只说哪几格核不了；后面那段「两份单据的版式本来就不一样…」
            # 是泛泛的功能说明（不是这一趟的原因），删
            f"{pair}：这几格只有一边写了，核不了——{'；'.join(lonely)}。",
            where=pair, aspects=("head",)))
    _note(pocket, rule_id, compared=len(done), unit="个抬头字段",
          skipped=len(lonely),
          note=f"{pair}：核过 {'、'.join(done)}" if done else "")
    return out


def _values_agree(va: list[str], vb: list[str], *, prefix_ok: bool) -> bool:
    """两边这一格算不算「对得上」。

    `prefix_ok`（客户 / 项目）这两格另外做一次 **NFKC 归一 + 去空白**（2026-09-15 修）。
    真事：山东冠鲁那一单的合同与料单，项目名只差**全角括号与半角括号**——
    「…歇甲庄村(A地块)…」对「…歇甲庄村（A地块）…」，逐字比就报「项目对不上，
    请先确认这两份单子是不是同一单」。两份单据是人分别在两个输入法状态下敲的，
    这是同一个项目；而它当时是这次核对**唯一一条「要处理的」**，
    一份报告里唯一那条待办是假的，比没有报告还糟。

    NFKC 是 Unicode 自己的兼容等价（全角↔半角、①→1 之类），不是我们手写的词表
    （铁律 4 说的是限值与词表，这里没有可调的东西——「全角括号和半角括号是同一个
    字符」不是本厂口径，是文字本身的事实）。
    **供方仍然逐字比**：那一格是身份，宽容一格就可能把两家的单子对在一起（合同号 2026-10-23 起不读、不比）。
    """
    def norm(text: str) -> str:
        import unicodedata
        return "".join(unicodedata.normalize("NFKC", text or "").split())

    for x in va:
        for y in vb:
            if x == y:
                return True
            if not prefix_ok:
                continue
            nx, ny = norm(x), norm(y)
            if nx and ny and (nx == ny or nx.startswith(ny) or ny.startswith(nx)):
                return True
    return False


# ---------------------------------------------------------------- 小工具（口径同 rules.py）

# ---------------------------------------------------------------- 6 整份文本逐行对账

def _text_params(cfg: dict | None) -> dict:
    """`box-text-diff` 的参数：配置里写了的逐项覆盖代码层缺省（铁律 4 + 升级机器那个坑）。"""
    section = ((cfg or {}).get("rules") or {}).get("box-text-diff") or {}
    out = dict(_TEXT_DEFAULTS)
    for key in out:
        if isinstance(section, dict) and section.get(key) is not None:
            out[key] = section[key]
    out["enabled"] = bool(out["enabled"])
    for key in ("max_examples", "max_lines"):
        try:
            out[key] = max(1, int(out[key]))
        except (TypeError, ValueError):
            out[key] = _TEXT_DEFAULTS[key]
    return out


def _norm_line(line: str) -> str:
    """比对用的行：去两端空白、内部连续空白收成一个、全角半角归一。

    **归一到此为止**：不去标点、不改大小写、不动数字——那几样一动，「1200」与「1200.0」、
    「甲方」与「甲 方」之外的真差异就会被抹掉，而这条规则的全部价值就是把真差异端出来。
    NFKC 与 `_values_agree` 那处同一个理由（全角括号不该算成另一个项目）。
    """
    import unicodedata

    return " ".join(unicodedata.normalize("NFKC", str(line or "")).split())


def _doc_lines(doc, cap: int) -> tuple[list[str], int, dict[str, str]]:
    """一份文本摊成归一后的行（空行不算）。
    返回 (拿去比的那些行, 这份一共有多少非空行, 归一后的行 → 原文那一行)。

    **两个数都要回**（2026-09-23 放行前审逮到的 blocker）：原先只回截断后的那一截，
    而 docstring 写着「超过 cap 行就截断——调用方负责说出来」，**调用方一个字都没说**。
    实跑复现过：两份各 20001 行、只有最后一行不同（合计 622384.45 对 999999.99），
    出来 0 条发现，报告写「比了 20000 行文字，都对」——差的那一行从头到尾没进过比对，
    而它是钱。这正是本仓反复记的那一族「没跑过的活被说成跑完没问题」，
    且比之前两次更糟：那两次是「没得比却说跑完没问题」，这次是**「比了一半说全对」**。
    光回一个「截没截」的布尔也不够——人要看到「一共多少行、比了多少行」两个数才知道漏了多少。

    超过 cap 之后**只数不归一**：`_norm_line` 的 NFKC 是这里最贵的一步，而那条上限
    本来就是为了「别让一份几十万行的日志把核对拖垮」。`strip()` 便宜，数得起。
    """
    out: list[str] = []
    seen: dict[str, str] = {}
    total = 0
    for raw in (getattr(doc, "text", "") or "").splitlines():
        if len(out) >= cap:
            if raw.strip():
                total += 1
            continue
        line = _norm_line(raw)
        if line:
            out.append(line)
            seen.setdefault(line, raw.strip())   # 举例要印原文，**第一次出现的那一行**
            total += 1
    return out, total, seen


def _box_lines(docs, cap: int) -> tuple[list[str], list[tuple[str, int, int]], dict[str, str]]:
    """一个框里几份文本并起来的行、「哪几份被截了」(文件名, 一共几行, 比了几行)，
    以及「归一后的行 → 原文那一行」（举例要印原文，见 `_examples`）。

    上限是**按份**算的（`max_lines` 的注释写的就是「一份文本最多读多少行」），
    所以两份各自最多 cap 行；截断情况逐份记，报出来时才点得出是哪一份。
    """
    lines: list[str] = []
    cut: list[tuple[str, int, int]] = []
    originals: dict[str, str] = {}
    for d in docs:
        got, total, seen = _doc_lines(d, cap)
        lines.extend(got)
        for norm, raw in seen.items():
            originals.setdefault(norm, raw)
        if total > len(got):
            cut.append((getattr(d, "name", "") or "这份文本", total, len(got)))
    return lines, cut, originals


def _cut_note(cut: list[tuple[str, int, int]]) -> str:
    """把截断说成一句人话。没截返回空串。"""
    bits = [f"「{name}」一共 {total} 行，只比了前 {used} 行" for name, total, used in cut]
    return "；".join(bits)


def compare_documents(boxes, cfg: dict | None = None, *,
                      tally: dict | None = None) -> tuple[list[CheckFinding], list[str]]:
    """两两比各框里**整份就是文字**的那些文件，逐行对账。返回 (发现, 这一趟真评过的规则 id)。

    2026-09-23 用户：「现在需要能核对所有格式的文件，以及所有的文件类型（不管是图纸、
    聊天记录还是一个 json 文件等等等等）都要能核对。」图纸早就能对，**文本一直不能**：
    `_read_text` 把行摊进 `box.texts`，而 `texts` 只喂给图号比对——两份聊天记录放进两个框，
    跑完一条发现都没有。

    **四条别退回去的**：
    ① **只比整份文本文件**（`Box.documents`），不碰从合同 / Word / 料单表尾抽出来的说明文字
    （`box.texts`）。后者 2026-09-16 用户拍板**只列不判**：「精磨四边」对「磨边」逐字比
    会刷屏误报，要判得先攒词典（铁律 1）。整份文本没有这个歧义——人放两份进来就是要看
    哪几行不一样。
    ② **JSON 跳过**（`TextDoc.structured`）：它另走「字段 | 值」那张表按字段比。逐行比对
    JSON 是下策——格式化换一下、键序动一动就满篇飘红，而真正变了的那两个键淹在里面。
    ③ **差异收成一条，不逐行刷屏**：聊天记录每行都带时间戳，两份之间动辄几百行不同，
    逐条列出来等于把报告冲垮（同 `_one_sided` 那条 2026-09-11 拿真实样例实测出来的口径）。
    给总数 + 几个例子，例子取**原样那一行**。
    ④ **只有一边有文本时如实说「没得比」**，不静默跳过——静默跳过就是「跑完没报问题」，
    而它其实一项都没比。
    """
    params = _text_params(cfg)
    if not params["enabled"]:
        return [], []
    withs = [b for b in boxes if getattr(b, "documents", None)]
    if not withs:
        return [], []
    if len(withs) < 2:
        return [_info(NOCOMPARE_ID,
                      f"只有「{withs[0].label}」里有纯文本文件（txt / json / 聊天记录这类），"
                      "另一个框里没有，逐行对账这一项没得比。",
                      where=withs[0].label, aspects=("text",))], []

    out: list[CheckFinding] = []
    ran: list[str] = []
    for i in range(len(withs)):
        for j in range(i + 1, len(withs)):
            found, did = _compare_doc_pair(withs[i], withs[j], params, tally)
            out.extend(found)
            if did and "box-text-diff" not in ran:
                ran.append("box-text-diff")
    return out, ran


def _compare_doc_pair(a, b, params: dict, tally: dict | None) -> tuple[list[CheckFinding], bool]:
    """一对框之间逐行比。**编号小的那框当范本**（与逐片、合计那几条同一个口径）。"""
    out: list[CheckFinding] = []
    left = [d for d in a.documents if not getattr(d, "structured", False)]
    right = [d for d in b.documents if not getattr(d, "structured", False)]
    pair = f"{a.label} × {b.label}"
    if not left or not right:
        skipped = [d.name for d in (a.documents + b.documents)
                   if getattr(d, "structured", False)]
        # 2026-09-28 铁律 12：「（见上面按字段对账那几条）」是指路，删
        why = ("两边的文本文件都是 JSON，已经按字段逐项比过了，"
               "这里不再逐行比一遍。" if skipped and not (left or right)
               else f"{pair}：有一边没有可逐行比的纯文本文件，这一项没得比。")
        return [_info(NOCOMPARE_ID, why, where=pair, aspects=("text",))], False

    cap = int(params["max_lines"])
    # 一个框里几份文本**并起来当一份比**：人往框里放两份聊天记录、对面放一份合并版，
    # 逐份配对要先解决「哪份对哪份」，而那件事图省事就会猜错（同「绝不就近归属」）。
    a_lines, a_cut, a_raw = _box_lines(left, cap)
    b_lines, b_cut, b_raw = _box_lines(right, cap)
    a_names = "、".join(d.name for d in left)
    b_names = "、".join(d.name for d in right)

    from collections import Counter

    ca, cb = Counter(a_lines), Counter(b_lines)
    same = sum((ca & cb).values())
    only_a = ca - cb
    only_b = cb - ca
    n_a, n_b = sum(only_a.values()), sum(only_b.values())
    cut_said = _cut_note(a_cut + b_cut)
    _note(tally, "box-text-diff", compared=len(a_lines), unit="行文字",
          note=f"{pair}：{a_names} {len(a_lines)} 行对 {b_names} {len(b_lines)} 行，"
               f"对得上 {same} 行" + (f"；{cut_said}" if cut_said else ""))
    if cut_said:
        # **一条独立的发现**，不只是计数里那半句：计数那一行写的是「比了 N 行，都对」，
        # 而「都对」只对比过的那 N 行成立。这一条进报告里「没核成的」那一节，
        # 人一眼看得见后面还有多少行根本没参与（铁律 3）。
        out.append(_info(
            NOCOMPARE_ID,
            # 2026-09-28 铁律 12：只说后面那些行没比（「只比了前 N 行」已在 cut_said 里）；
            # 「上面那句都对…」「上限在 config/…，要全比就把它调大」是指路与下一步，删
            f"{pair}：{cut_said}——后面那些行没有参与比对。",
            where=pair, aspects=("text",)))

    cap_eg = int(params["max_examples"])
    if n_a:
        out.append(_finding(
            "box-text-diff", params,
            f"{a_names} 里有 {n_a} 行在 {b_names} 里找不到" + _examples(only_a, cap_eg, a_raw),
            expected=f"{a.label}：{len(a_lines)} 行", actual=f"{b.label}：{len(b_lines)} 行",
            where=pair, spot=_doc_spot(right)))
    if n_b:
        out.append(_finding(
            "box-text-diff", params,
            f"{b_names} 里有 {n_b} 行是 {a_names} 里没有的" + _examples(only_b, cap_eg, b_raw),
            expected=f"{a.label}：{len(a_lines)} 行", actual=f"{b.label}：{len(b_lines)} 行",
            where=pair, spot=_doc_spot(right)))
    if not n_a and not n_b:
        # 一条发现都不出，但**计数已经记上了**——报告第一节据此写「比了 N 行，都对」，
        # 而不是那句什么都没证明的「跑完没报问题」（2026-09-15 那条口径）。
        return out, True
    return out, True


def _examples(counter, cap: int, originals: dict[str, str] | None = None) -> str:
    """举几个例子，印的是**原文那一行**，长了就截。

    2026-09-23 放行前审逮到的：这句 docstring 原先写着「原样那一行（归一只用于比，
    不用于展示）」，**而代码印的正是归一之后的字**——`Counter` 里装的就是归一结果。
    真实差异「合计面积：1283.86㎡（A地块）」在报告上印成「合计面积:1283.86m2(A地块)」：
    ㎡ 变 m2、全角冒号括号变半角。**人拿这句话去原文里搜是搜不到的**，
    而报告的第一用途就是「照着去原件里找那一行」。
    与 `_doc_lines` 那条同一族毛病：docstring 写了义务，代码没做到（同一天第三次）。
    """
    originals = originals or {}
    names = [originals.get(n, n) for n in list(counter.elements())[:cap]]
    if not names:
        return "。"
    shown = "；".join(f"「{clip_line(n)}」" for n in names)
    more = f"　等 {sum(counter.values())} 行" if sum(counter.values()) > len(names) else ""
    return f"，例如：{shown}{more}。"


def clip_line(text: str, limit: int = 60) -> str:
    """一行太长就收一收（报告里一行占几屏比啰嗦严重）。"""
    line = str(text or "")
    return line if len(line) <= limit else line[:limit] + "…"


def _doc_spot(docs) -> tuple:
    """双击跳转落到**被查那一侧**的文件上（只有一份时才给得准，几份就不猜）。

    第三格（`at_where`）**留空**：它是「本侧自己那半截出处」，报告的出处那一栏会把它
    印在文件名旁边——而对一份纯文本来说这一栏只能再写一遍文件名，印出来就是
    「聊天记录.txt、聊天记录.txt」。逐行比对没有「第几行」这种锚（同一行文字可能出现多次），
    宁可不给（铁律 3），双击照样按路径打开。
    """
    if len(docs) == 1:
        return (docs[0].path, "text", "")
    return ()


def _finding(rule_id: str, params: dict, message: str, *, expected: str = "",
             actual: str = "", where: str = "", spot: tuple = (), item: str = "",
             aspects: tuple = (), severity: str = "") -> CheckFinding:
    """`spot` = (绝对路径, 来源类型, 本侧半截出处)——**指向被查的那一框**。

    2026-09-16 用户：「点击只会弹出其中一个文件，另一个文件上对应的错误并不知道在哪里，
    可以设计成核对框1为范本，检查核对框2的错误。」在此之前这两个工厂函数的签名里
    **压根没有来源参数**，所以每一条跨框发现的 `source_file` 都是空串，
    `locate._resolve_path` 一律返回「这一条没有记下它来自哪份文件」——
    实测 10 种去重后的出处形态**双击全部打不开任何文件**。
    （`rules._finding(src=)` 与 `generic_diff._finding(src=)` 早就这么写了，只有这里没写。）

    `severity` 给了就用它（2026-11-09：「没写宽高」「没写弯钢半径」恒是提醒，不跟这条规则配的级别走）。
    """
    return CheckFinding(rule_id=rule_id, severity=str(severity or params.get("severity") or "error"),
                        message=message, expected=expected, actual=actual, where=where,
                        source_file=str(spot[0]) if len(spot) > 0 else "",
                        source_kind=str(spot[1]) if len(spot) > 1 else "",
                        at_where=str(spot[2]) if len(spot) > 2 else "",
                        item=item, aspects=list(aspects))


def _info(rule_id: str, message: str, *, where: str = "", spot: tuple = (),
          aspects: tuple = ()) -> CheckFinding:
    """`aspects`：这一条「没得比」说的是哪几样（核对要求按样子筛时用，`bll/check/focus`）。"""
    return CheckFinding(rule_id=rule_id, severity="info", message=message,
                        expected="", actual="未提供", where=where,
                        source_file=str(spot[0]) if len(spot) > 0 else "",
                        source_kind=str(spot[1]) if len(spot) > 1 else "",
                        at_where=str(spot[2]) if len(spot) > 2 else "",
                        aspects=list(aspects))


def _missing_param(rule_id: str, key: str) -> CheckFinding:
    # 2026-09-28 铁律 12：只说哪个参数没配、核不了；「请补全…」删（出处那一格仍写着 yaml）
    return _info(rule_id, f"规则参数「{key}」未配置，此项无法核对。",
                 where="config/check_rules.yaml")


def _num(params: dict, key: str) -> float | None:
    v = params.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def _int(params: dict, key: str) -> int | None:
    v = params.get(key)
    if isinstance(v, bool) or not isinstance(v, int):
        return None
    return int(v)
