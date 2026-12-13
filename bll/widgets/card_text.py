"""资源卡片上写什么：一张卡片的数据与文字，一处算好，界面只管画（2026-09-24 明言大脑电脑版改版）。

用户原话：文件夹要摆成「大的圆角卡片，一行最多五六个（右半边开着明言AI 时两三个）」，
**每张卡片三样最要紧的是项目名称（最大、加粗）、客户、订单号**（2026-10-23 起一单只有订单号——ERP 的 JX 号，
没有就写「订单号：未提供」；合同号、单据号不再摆）；像 Windows 资源管理器那样
能在「卡片」与「一行一条」之间切换；点进文件夹，文件也是卡片（加粗的文件名、文件类型、最后修改日期）。

为什么单拎一个纯 Python 模块（不 import Qt、不 import ui）：
- 卡片视图与表格视图（「详细信息」）要摆**同一份**数：表格那一行复制出来是什么，卡片「复制全部信息」
  就是什么——所以表格的格子也从这里取（`order_values` / `file_values`），两边不会各写一份判据；
- 文字要能不开窗口就测（月份标题、页脚、缺值的写法），`bll` 层也不许 import `ui`（铁律 9）。

**几条口径，别退回去：**
1. **缺值如实说**（铁律 3）：项目名空着写「项目名：未提供」，**绝不拿订单号顶上**——卡片上
   最大的那行字写着一个订单号，人会以为那就是项目名；缺日期写「日期未提供」，不编一个今天。
2. **时间一律按厂里的北京时间**（`bll.clock`）：库里的时间戳本来就是北京时间的文本，照原样认；
   文件的 `mtime` 是 epoch 秒，换墙上时间时用 `clock.FACTORY_TZ`，**不跟机器时区走**
   （开发机在美东，按本机时区换会差 12 小时，2026-09-11 那条）。0、负数、乱值一律当没量到。
3. **分组看的时间就是页脚写的那个时间**：按下单日期排时组头与页脚都用「下单日期，没有就录入时间」，
   按最近改动排时都用「改动时间，没有就录入时间」——组头说「9月」而卡片页脚写着 8 月，是自己打自己的脸。
4. **表格与卡片同一个顺序**：`sort_orders` 是唯一的排序判据，`folder_cards` 里也调它
   （稳定排序、判据全序，调两遍结果一样），资源页的表格与卡片、首页的卡片不会各排各的。
5. **界面文字纯文字**（铁律 5）：没有图形记号、没有 Markdown。文件类型那枚角标只写 ASCII 字母
   （PDF / XLS / DWG / DOC / IMG），图形由界面层用 QPainter 画。
6. **单据类型的中文只有一个出处**（2026-09-24）：`bll/store/customer_overview.doc_kind_zh`。表格那一格、
   卡片上那行、复制出来的字都走 `doc_kind_text`，翻不出的码三处都写「未知类型」——以前这里另写了
   一道「英文码改写成其他」的判断，表格与复制出来的却原样是英文码，同一份文件说两样话。
7. **按收件状态排 / 筛**（2026-10-21，借鉴黑湖科技调研那一批：它的工人一进首页就是自己当天的任务、管理者先看临期超期）：
   AI 收件箱那枚状态片的级别按「谁来补」归成几组（`INBOX_GROUPS`，判据只此一处——颜色那一层 `card_grid._STATUS_COLORS`
   与这里分的是同一套级别，`tests/test_card_text.py` 拿 `bll/inbox/service` 的 LEVEL_* 逐个比着钉住）：要向客户要的（红）
   → 要自己补的（黄）→ 只缺可不填的（绿）→ 还没核对（还没算出来 / 正在读）→ 齐了 → 完单。按收件状态排时组头写组名、
   同一组里照下单日期新的在前；筛只认组，不认单个级别。**状态是后台一单一单算出来的**，排序与筛选都只用调用方交来的
   `level_of(订单 id)`，这里不连库、不算。
8. **文件夹卡片右上角挂角标**（2026-11-08 用户「AI审单功能的『缺？项』没有实装到云文件夹的图标上」）：状态片不再摆在页脚，
   整句缩成几个字（`inbox_badge`：「缺 3 项」→「缺3」）挂在文件夹右上角，颜色照级别（`INBOX_COLORS`），整句留在悬停与读屏里。
   **三端同一张表**：电脑版画、网页版卡片 JSON 带 `corner`、手机服务端快照照用（手机 App 只画服务端给的字）。
9. **项目卡片**（2026-12-13 用户「同项目的多阶段……卡片显示蓝边框，且有卡片虚影堆叠的效果，指针放上去以后会横向展开成一条时间线」）：
   一份框架合同一张（`kind="project"`，键 `project:<项目键>`），资源页列表那一层检索栏空着时排在最前、前面一行组头「项目文件夹」，
   后面那一截第一项不是组头时补一行「订单文件夹」（`with_projects`）。卡片上写项目名、需方、合同号、「N 批 · 最近 X」（N 只数看得见的那几批）；
   **原始行 `row` 是 None**——订单的右键菜单、删除、出单据按 `row` 取订单那一行，项目卡片因此一样都不沾。首页那一网格不摆项目卡片
   （`without_projects`，首页双击只认文件夹）。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import PurePath

from bll import clock
from bll.store.customer_overview import doc_kind_zh

# ---------------------------------------------------------------- 码到中文

#: 订单状态码 → 中文（2026-10-24 用户：状态按阶段划分，旧的草稿 / 已确认 / 已报价 / 已交付 / 已关闭「直接删了替换掉」）。
#: 三个固定的码在这里；第四种 `supplemented:N`（信息N次补充完成）带着次数，码不固定，中文由 `status_zh` 拼。
#: 名册只此一处：资源页 `_STATUS_ZH` 转引它（`tests/test_card_text.py` 拿两份比着钉住），`order_ops.status_code` 按它认码与中文。
#: 怎么来：`collecting` 新建缺省、`topping_up` 与 `supplemented:N` 由收件箱按结果自动写（`bll/inbox/status_sync`），
#: `complete` 只由人标（文件夹里那颗「信息收集完全」键、右键「改状态」、AI `update_order_field`）。
STATUS_ZH = {"collecting": "信息收集中", "topping_up": "信息补充中", "complete": "信息收集完全"}
#: 「信息N次补充完成」的码前缀：`supplemented:3` = 标过「信息收集完全」之后又补过三批
SUPPLEMENTED = "supplemented"
#: 人与 AI 能手改的只有这两种：另两种由程序按收件箱的结果标，手改了下一轮就被翻回去
MANUAL_STATUSES = ("collecting", "complete")
#: 旧码（2026-10-24 之前库里写的）→ 新码：草稿是「还在收」，已确认 / 已报价 / 已交付 / 已关闭都是「确认过才走到的」。
#: 库里的旧码由收件箱第一次核对到那一单时改写成新码（`status_sync.sync`）；改写完之前读到旧码照这张表翻
LEGACY_STATUS = {"draft": "collecting", "confirmed": "complete", "quoted": "complete",
                 "delivered": "complete", "closed": "complete"}


def supplemented_n(code) -> int:
    """`supplemented:N` 里的 N；不是这种码回 0。"""
    text = str(code or "").strip().lower()
    if not text.startswith(SUPPLEMENTED + ":"):
        return 0
    tail = text[len(SUPPLEMENTED) + 1:]
    return int(tail) if tail.isdigit() and int(tail) > 0 else 0


def canonical_status(code) -> str:
    """状态码的规范写法：旧码翻成新码，`supplemented:N` 原样，其余原样（认不出的也原样回，不替它改）。"""
    text = str(code or "").strip()
    low = text.lower()
    if low in LEGACY_STATUS:
        return LEGACY_STATUS[low]
    if low in STATUS_ZH or supplemented_n(low):
        return low
    return text


def is_marked_complete(code) -> bool:
    """这一单标过「信息收集完全」没有（含之后变成「信息N次补充完成」的、以及旧码里确认过的那几种）。
    `bll/auth/limits.order_visible` 按它判制图看不看得见。"""
    canon = canonical_status(code)
    return canon == "complete" or supplemented_n(canon) > 0


def status_zh(code) -> str:
    """状态码 → 中文。`supplemented:N` 写「信息N次补充完成」；旧码按 `LEGACY_STATUS` 翻；认不出的原样回
    （同 `doc_kind_zh` 之前「翻不出就摆原码」的老口径——这里只给表格 / 悬停用，`tests/test_card_text.py` 的 odd_code 钉着）。"""
    canon = canonical_status(code)
    n = supplemented_n(canon)
    if n:
        return f"信息{n}次补充完成"
    return STATUS_ZH.get(canon, str(code or ""))
#: 订单来源码 → 中文（同上，来自 `_SOURCE_ZH`）
#: `lkd` = 用的是 ERP 出的 JX 号（任务单按号采用、或换成 JX 号的单）。原先写「ERP 补片表」——那是若依那张补片表来的老单的叫法，
#: 2026-10-14 若依整套删了之后新单只会从任务单采用，叫法跟着改；`pdteam` 是若依班组订单表镜像来的老单，库里还有，照旧显示
SOURCE_ZH = {"erpf": "本系统", "lkd": "ERP 单号", "pdteam": "班组订单"}

#: 排序方式。`order_date` 是缺省（2026-09-24 改版：原先按最近改动，改成按下单日期、按月分组）；
#: `inbox` = 按 AI 收件箱状态分组（2026-10-21，见文件头第 7 条）
SORT_KEYS = ("order_date", "updated", "order_no", "inbox")
#: 老的排序键（ui.yaml 里可能存着）→ 现在的：2026-10-23 起「按合同号」改成「按订单号」
_OLD_SORT_KEYS = {"contract_no": "order_no"}
DEFAULT_SORT = "order_date"

#: AI 收件箱状态片的级别按「谁来补」归组（文件头第 7 条）：(组键, 组名, 归进来的级别)。先后就是排出来的先后。
#: 级别就是 `bll/inbox/service` 的 LEVEL_*（这里写字面量：本模块不 import 收件箱那一层，用例逐个比着钉住）；
#: 空串 = 这一单还没算出来。
INBOX_GROUPS = (
    ("ask", "要向客户要的", ("alarm", "error")),
    ("fill", "要自己补的", ("warn", "wait", "out")),
    ("minor", "只缺可不填的", ("minor",)),
    ("pending", "还没核对", ("", "busy")),
    ("ok", "齐了", ("ok",)),
    ("done", "完单", ("done",)),
)
#: AI 收件箱状态片的级别 → (字的颜色, 底色, 底色透明度)。级别名见 `bll/inbox/service` 的 LEVEL_*。
#: 2026-10-27 从 `ui/widgets/card_grid.CardDelegate._STATUS_COLORS` 挪过来（网页版同一份：浏览器按这几个色名
#: 取 `var(--…)`，透明度 255 = 实底，小于 255 = 字色自己按这个透明度铺一层淡底）。认不得的级别按 `ok` 画
#: 字色按「谁来补」分四种（2026-10-19 用户定）：红 = 要向客户要的、黄 = 销售 / 营运自己填或自己定的、
#: 绿 = 只缺不关键的、蓝 = 完单；正在读 / 齐了是灰。底是字色自己的淡底：有实色淡底 token 的用它（红 state.errorSoft），
#: 黄与绿是字色压 40/255 的透明度；字压淡底两套主题都 ≥ 4.2:1、压卡片 ≥ 5:1
INBOX_COLORS = {
    "alarm": ("state.error", "state.errorSoft", 255),   # 红：缺的里有重要的项（2026-10-14 起是实心红底白字，10-19 改成红字）
    "error": ("state.error", "state.errorSoft", 255),   # 红：有冲突
    "warn": ("state.warn", "state.warn", 40),           # 黄：缺必答的项 / 未上传文件
    "wait": ("state.warn", "state.warn", 40),           # 黄：待确认 / 没问到（原先是蓝，蓝让给「完单」）
    "out": ("state.warn", "state.warn", 40),            # 黄：外协（原先是主色压淡蓝底，同上）
    "minor": ("state.minor", "state.minor", 40),        # 绿：只缺可不填的项
    "busy": ("text.secondary", "bg.hover", 255),
    "ok": ("text.hint", "bg.hover", 255),
    # 完单（2026-10-19 用户：「ai收件箱的提示自动显示完单（蓝字）」）：主色的字、不铺底——与「外协」那种蓝字淡蓝底分得开
    "done": ("accent.primary", "accent.soft", 0),
}

_INBOX_RANK = {key: i for i, (key, _name, _levels) in enumerate(INBOX_GROUPS)}
_INBOX_NAME = {key: name for key, name, _levels in INBOX_GROUPS}


def inbox_group(level) -> str:
    """一枚状态片的级别归哪一组（认不得的级别归「还没核对」，不让一张卡片因为一个新级别消失）。"""
    level = str(level or "")
    for key, _name, levels in INBOX_GROUPS:
        if level in levels:
            return key
    return "pending"


def inbox_group_name(key: str) -> str:
    """组名（检索栏下拉、组头、「按…筛选」那一句共用）；认不得的组回空串。"""
    return _INBOX_NAME.get(str(key or ""), "")


#: 每一组拿哪个级别的颜色画（「AI审单」页上那几颗组的按钮、手机上那几块，2026-11-08）：
#: 一组里的几个级别字色相同（`INBOX_COLORS`），挑一个代表
INBOX_GROUP_LEVEL = {"ask": "alarm", "fill": "warn", "minor": "minor", "pending": "busy", "ok": "ok", "done": "done"}


def inbox_group_counts(levels) -> list:
    """一串状态片的级别（每单一个；空串 = 还没核对）→ 各组几单：[(组键, 组名, 代表级别, 单数)]，照 `INBOX_GROUPS` 的先后，
    零单的组也在（按钮照样摆，写「（0）」）。"""
    counts = {key: 0 for key, _name, _levels in INBOX_GROUPS}
    for level in levels or ():
        counts[inbox_group(level)] += 1
    return [(key, name, INBOX_GROUP_LEVEL.get(key, "ok"), counts[key]) for key, name, _levels in INBOX_GROUPS]


#: 文件夹右上角那枚角标（见文件头第 8 条）：「缺 / 有冲突 / 待确认 / 外协」带个数的那几种
_BADGE_COUNT = re.compile(r"^(缺|有冲突|待确认|外协)\s*(\d+)\s*(项|片|种|行)?$")
_BADGE_WORD = {"缺": "缺", "有冲突": "冲突", "待确认": "待确认", "外协": "外协"}
#: 角标上的数最多两位，再大写「99+」（卡片窄，一枚角标最多占卡片宽的不到一半）
BADGE_MAX = 99


def inbox_badge(chip, level: str = "") -> str:
    """状态片整句 → 挂在文件夹右上角的几个字（`level` 留着给以后按级别换写法，现在只看字）：
    「缺 3 项」→「缺3」（大于 99 写「缺99+」）、「有冲突 2 项」→「冲突2」、「外协 4 片 / 种 / 行」→「外协4」、「需外协」照写、
    「待确认 1 项」→「待确认1」、「异形 / 钻铣没问到」→「没问到」、「未上传文件」→「未上传」、「完单」照写、
    「齐了」「齐了（2 项不算缺）」→「齐了」、「正在读」照写；空串 → 空串（不挂）；认不得的照原样（宁可长一点也不丢字）。"""
    text = str(chip or "").strip()
    if not text:
        return ""
    got = _BADGE_COUNT.match(text)
    if got:
        n = int(got.group(2))
        return f"{_BADGE_WORD[got.group(1)]}{n if n <= BADGE_MAX else f'{BADGE_MAX}+'}"
    if text.endswith("没问到"):
        return "没问到"
    if text == "未上传文件":
        return "未上传"
    if text.startswith("齐了"):
        return "齐了"
    return text

#: 文件类型角标：扩展名 → 几个 ASCII 字母。认不得的扩展名取前四个字母；没有扩展名写 FILE
_BADGES = {
    "pdf": "PDF",
    "xls": "XLS", "xlsx": "XLS", "xlsm": "XLS", "csv": "CSV",
    "dwg": "DWG", "dxf": "DXF",
    "doc": "DOC", "docx": "DOC",
    "png": "IMG", "jpg": "IMG", "jpeg": "IMG", "bmp": "IMG", "gif": "IMG",
    "tif": "IMG", "tiff": "IMG", "webp": "IMG",
    "txt": "TXT", "md": "TXT", "log": "TXT",
}

@dataclass(frozen=True)
class CardItem:
    """一张卡片（或一行月份组头）。

    - `kind`：`"folder"` 一单的文件夹 / `"file"` 一份文件 / `"header"` 月份组头；
    - `key`：文件夹是订单 id（int），文件是文件 id（int），组头是 `"header:<月份>"`；
    - `title` / `title_missing`：最大那行字；缺了为真，界面用浅灰、不加粗画，免得像真名字；
    - `lines`：标题下面那一两行（客户；订单号 / 文件类型）；
    - `footer`：左下角那行时间（「9月23日 下单」）；
    - `badge`：文件类型角标的字母（只有文件卡片有）；
    - `tooltip`：悬停时的全文；
    - `status` / `status_level`：文件夹卡片页脚右侧那枚 AI 收件箱状态片（2026-09-28：「缺 3 项」「有冲突 1 项」
      「外协 2 行」「正在读」「齐了」）与它的级别（`bll/inbox/service` 的 LEVEL_*，界面按它挑颜色）；
      还没核对过就是空串，不画。**不进 `copy_values`**——那几格与表格逐格相同，测试钉着；
    - `copy_values`：「复制全部信息」复制的那几格，**与表格那一行逐格相同**；
    - `row`：原始数据行，**不参与比较**（`compare=False`）——界面判「这回的卡片与上回一样」
      时只看画出来的东西，行里别的字段（如 sha256）变了不该让整张网格重置、丢了选中。
    """

    kind: str
    key: object
    title: str
    title_missing: bool = False
    lines: tuple = ()
    footer: str = ""
    badge: str = ""
    tooltip: str = ""
    copy_values: tuple = ()
    row: object = field(default=None, compare=False)
    status: str = ""
    status_level: str = ""
    #: 文件卡片右上角那颗能点的键的名字（2026-12-09「自动制图」：文件夹里认出的手画图，`bll/formats/redraw_detect`）；
    #: 空 = 不摆。参与比较：键冒出来 / 收回去，那一张卡片要重画
    action: str = ""

    @property
    def is_card(self) -> bool:
        """组头不是卡片：不能选中、键盘跳过它。"""
        return self.kind != "header"

    @property
    def corner(self) -> str:
        """右上角那一块的字：文件夹是 AI 收件箱角标（文件头第 8 条，由 `status` 现算，不另存一格：卡片相等与否照旧只看
        状态片那一句）；文件是那颗能点的键（`action`）。"""
        if self.kind == "folder":
            return inbox_badge(self.status, self.status_level)
        return self.action if self.kind == "file" else ""


# ---------------------------------------------------------------- 表格格子（与卡片共用）

def order_no_text(o: dict, missing: str = "") -> str:
    """一单的订单号那一格：订单号，一份合同分几单录进 ERP 的接上这个文件夹多记的几个号（`order_nos_extra`，
    `customer_overview._orders` 带上；2026-12-07 第 2 条）。一个号都没有回 `missing`。"""
    nos = [str(o.get("order_no") or "").strip(), *(str(n).strip() for n in o.get("order_nos_extra") or [])]
    return "、".join(n for n in dict.fromkeys(nos) if n) or missing


def order_values(o: dict) -> tuple:
    """订单表一行的七格（订单号 / 客户名称 / 项目名称 / 状态 / 来源 / 下单日期 / 交货日期）。
    **与资源页 `_fill_orders` 写进表格的逐格相同**，测试钉着。

    缺值写法照表格原样（订单号、客户、下单日期缺了写「未提供」，其余留空），不在这里改口径——
    改了表格与卡片复制出来的就不是一回事了。2026-10-23 起一单只有订单号：原先的「合同号」「单据号」两格
    换成「订单号」一格（用户「只用订单号」）。
    原来的第九格「任务单数」2026-09-25 去掉了（改版）：有没有任务单看「订单概况」页签，
    表格、卡片 tooltip、复制出来的字都不再带这个数。
    """
    status = str(o.get("status") or "")
    source = str(o.get("source") or "")
    values = (
        order_no_text(o, "未提供"),
        o.get("customer") or "未提供",
        o.get("project_name") or "",
        status_zh(status),
        SOURCE_ZH.get(source, source),
        o.get("order_date") or "未提供",
        o.get("delivery_date") or "",
    )
    return tuple(str(v) for v in values)


def file_values(f: dict) -> tuple:
    """文件表一行的七格。前六格（文件名 / 单据类型 / 查看方式 / 大小 / 所属订单 / 登记时间）
    **与资源页 `_fill_files` 今天写进表格的逐格相同**；第七格是改版新加的「最后修改」
    （`mtime` 按北京时间写成 `YYYY-MM-DD HH:MM:SS`，没量到写「未提供」）。
    """
    stamp = epoch_local(f.get("mtime"))
    values = (
        f.get("file_name") or "未提供",
        doc_kind_text(f),
        f.get("preview_zh") or "",
        f.get("size_text") or "未提供",
        f.get("order_label") or "未归属",
        f.get("created_at") or "",
        stamp.strftime("%Y-%m-%d %H:%M:%S") if stamp is not None else "未提供",
    )
    return tuple(str(v) for v in values)


# ---------------------------------------------------------------- 时间

#: 日与时刻之间的空白只许由「时刻」那一段吃：日那一段若把空格吞了，可选的时刻段匹配不上
#: 也不会回退，`2026-09-16 10:36:02` 就被读成没有时刻（写测试时当场撞到）
_DATE_RE = re.compile(
    r"^\s*(\d{4})\s*[-/.年]\s*(\d{1,2})"
    r"(?:\s*[-/.月]\s*(\d{1,2})(?:\s*日)?)?"
    r"(?:[\sT]+(\d{1,2})\s*[:：]\s*(\d{1,2})(?:\s*[:：]\s*(\d{1,2}))?)?")
_COMPACT_RE = re.compile(r"^\s*(\d{4})(\d{2})(\d{2})(?!\d)")


@dataclass(frozen=True)
class _Stamp:
    at: datetime
    has_day: bool
    has_time: bool


def _parse(value) -> _Stamp | None:
    """认一个时间：库里的文本（`2026-09-23 10:36:02`、`2026-09-23`、`2026.9.23`、`2026年9月`、
    `20260923`）或 datetime / date 对象。认不得返回 None——**不猜**。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return _Stamp(value.replace(tzinfo=None), True, True)
    if isinstance(value, date):
        return _Stamp(datetime(value.year, value.month, value.day), True, False)
    text = str(value).strip()
    if not text:
        return None
    m = _DATE_RE.match(text)
    groups = m.groups() if m else None
    if groups is None:
        c = _COMPACT_RE.match(text)
        if not c:
            return None
        groups = (c.group(1), c.group(2), c.group(3), None, None, None)
    y, mo, d, hh, mm, ss = groups
    try:
        at = datetime(int(y), int(mo), int(d) if d else 1,
                      int(hh) if hh else 0, int(mm) if mm else 0, int(ss) if ss else 0)
    except ValueError:
        return None
    return _Stamp(at, d is not None, hh is not None)


def _year_of(today) -> int:
    if today is None:
        today = clock.now()
    return int(today.year)


def epoch_local(mtime) -> datetime | None:
    """文件的 `mtime`（epoch 秒）→ 厂里的墙上时间（北京时间，朴素 datetime）。

    0、负数、认不成数、NaN / 无穷、超出范围一律返回 None（= 没量到）：
    `files.mtime` 大量是 None（取件网址来的文件本机没有实体，写一个 mtime 就是编一个事实，
    2026-09-12 那条），0 则是 1970 年——两样都不是「这份文件最后改在哪天」。
    """
    if mtime is None or isinstance(mtime, bool):
        return None
    try:
        value = float(mtime)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, clock.FACTORY_TZ).replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        return None


def month_key(value) -> str:
    """`YYYY-MM`；认不出日期返回空串（= 日期未提供）。"""
    st = _parse(value)
    return f"{st.at.year:04d}-{st.at.month:02d}" if st is not None else ""


def month_header(key: str, today=None) -> str:
    """月份组头：今年写「9月」，别的年写「2025年12月」，空 key 写「日期未提供」。"""
    m = re.match(r"^(\d{4})-(\d{2})$", str(key or ""))
    if not m:
        return "日期未提供"
    y, mo = int(m.group(1)), int(m.group(2))
    return f"{mo}月" if y == _year_of(today) else f"{y}年{mo}月"


def short_date(value, today=None) -> str:
    """「9月23日」；不是今年写「2025年12月23日」；只有年月写「9月」；认不出返回空串。"""
    st = _parse(value)
    if st is None:
        return ""
    at = st.at
    head = f"{at.month}月" if at.year == _year_of(today) else f"{at.year}年{at.month}月"
    return f"{head}{at.day}日" if st.has_day else head


def short_datetime(value, today=None) -> str:
    """「9月23日 10:36」；原文没有时刻就只写日期；认不出返回空串。"""
    st = _parse(value)
    if st is None:
        return ""
    text = short_date(value, today)
    return f"{text} {st.at.hour:02d}:{st.at.minute:02d}" if st.has_time else text


def _norm_sort(sort_key: str) -> str:
    sort_key = _OLD_SORT_KEYS.get(sort_key, sort_key)
    return sort_key if sort_key in SORT_KEYS else DEFAULT_SORT


def _date_chain(sort_key: str) -> tuple:
    """这种排法下，这一单看哪几个时间（按先后退）。"""
    if _norm_sort(sort_key) == "updated":
        return (("updated_at", "改动"), ("created_at", "录入"))
    return (("order_date", "下单"), ("created_at", "录入"))


def effective_date(o: dict, sort_key: str = DEFAULT_SORT) -> str:
    """这一单拿来排序、分组的那个时间的原文：按下单日期排时是下单日期、没有（或认不出）就退录入时间；
    按最近改动排时是改动时间、没有就退录入时间。都没有返回空串。"""
    for col, _verb in _date_chain(sort_key):
        value = o.get(col)
        if _parse(value) is not None:
            return str(value)
    return ""


def _order_id(o: dict) -> int:
    try:
        return int(o.get("id"))
    except (TypeError, ValueError):
        return -1


def sort_orders(orders, sort_key: str = DEFAULT_SORT, level_of=None) -> list:
    """资源页表格、资源页卡片、首页卡片共用的那一个顺序（见文件头第 4 条）。

    - `order_date`（缺省）/ `updated`：按 `effective_date` 新的在前，同一天再按录入时间、id 新的在前；
      一个日期都认不出的排最后；
    - `order_no`：按订单号，没有订单号的排最后（老设置里的 `contract_no` 当它认）；
    - `inbox`：按 AI 收件箱状态那几组（`INBOX_GROUPS` 的先后），同一组里照 `order_date` 那样排；
      `level_of(订单 id)` 给这一单状态片的级别，不给就全当「还没核对」。
    """
    rows = list(orders or [])
    key = _norm_sort(sort_key)
    if key == "inbox":
        by_date = sort_orders(rows, "order_date")
        place = {id(o): i for i, o in enumerate(by_date)}

        def rank(o):
            level = level_of(_order_id(o)) if callable(level_of) else ""
            return (_INBOX_RANK[inbox_group(level)], place[id(o)])
        return sorted(rows, key=rank)
    if key == "order_no":
        def by_no(o):
            no = str(o.get("order_no") or "").strip()
            return (no == "", no.casefold(), -_order_id(o))
        return sorted(rows, key=by_no)

    dated, undated = [], []
    for o in rows:
        st = _parse(effective_date(o, key))
        (dated if st is not None else undated).append((st, o))
    floor = datetime(1, 1, 1)

    def by_time(pair):
        st, o = pair
        created = _parse(o.get("created_at"))
        return (st.at, created.at if created is not None else floor, _order_id(o))

    dated.sort(key=by_time, reverse=True)
    undated.sort(key=lambda pair: _order_id(pair[1]), reverse=True)
    return [o for _st, o in dated] + [o for _st, o in undated]


# ---------------------------------------------------------------- 文件夹卡片

def folder_title(o: dict) -> tuple:
    """`(项目名称, False)`；项目名空着返回 `("项目名：未提供", True)`。**不拿订单号顶上**（见文件头）。"""
    name = str(o.get("project_name") or "").strip()
    if name:
        return name, False
    return "项目名：未提供", True


def folder_footer(o: dict, sort_key: str = DEFAULT_SORT, today=None) -> str:
    """左下角那行时间：「9月23日 下单」/「9月23日 10:36 录入」/ 按最近改动排时「… 改动」；
    一个都认不出写「日期未提供」。"""
    for col, verb in _date_chain(sort_key):
        value = o.get(col)
        st = _parse(value)
        if st is None:
            continue
        text = short_date(value, today) if col == "order_date" else short_datetime(value, today)
        return f"{text} {verb}{_private_tail(o)}"
    return f"日期未提供{_private_tail(o)}"


#: 不公开的文件夹（2026-12-08，`bll/store/order_private.py`）在卡片页脚、悬停、文件夹那一行上的那个标记
PRIVATE_MARK = "不公开"


def _private_tail(o: dict) -> str:
    return f" · {PRIVATE_MARK}" if str(o.get("private_owner") or "").strip() else ""


def _folder_lines(o: dict) -> tuple:
    customer = str(o.get("customer") or "").strip()
    second = customer or "客户：未提供"
    third = order_no_text(o, "订单号：未提供")
    return (second, third)


def _folder_tooltip(o: dict) -> str:
    """卡片 tooltip：与 `order_values` 同一批字段（2026-09-25 起不再带「任务单：N 张」那一行，
    同去掉的「任务单数」列）。"""
    status = str(o.get("status") or "")
    parts = [
        f"项目名称：{str(o.get('project_name') or '').strip() or '未提供'}",
        f"客户：{str(o.get('customer') or '').strip() or '未提供'}",
        f"订单号：{order_no_text(o, '未提供')}",
        f"状态：{status_zh(status) or '未提供'}",
        f"下单日期：{str(o.get('order_date') or '').strip() or '未提供'}",
        f"交货日期：{str(o.get('delivery_date') or '').strip() or '未提供'}",
    ]
    if str(o.get("private_owner") or "").strip():
        parts.append(f"可见：{PRIVATE_MARK}")
    return "\n".join(parts)


def folder_card(o: dict, *, sort_key: str = DEFAULT_SORT, today=None, inbox=None) -> CardItem:
    """`inbox` = AI 收件箱给这一单的 `(状态片的字, 级别, 悬停那一行)`（`InboxBoard.chip`）；
    没给或还没核对过就不画状态片，悬停也不多那一行。"""
    title, missing = folder_title(o)
    oid = _order_id(o)
    chip, level, line = (tuple(inbox) + ("", "", ""))[:3] if inbox else ("", "", "")
    tooltip = _folder_tooltip(o)
    if line:
        tooltip = f"{tooltip}\n{line}"
    return CardItem(
        kind="folder",
        key=oid if oid >= 0 else None,
        title=title,
        title_missing=missing,
        lines=_folder_lines(o),
        footer=folder_footer(o, sort_key, today),
        tooltip=tooltip,
        copy_values=order_values(o),
        row=o,
        status=str(chip or ""),
        status_level=str(level or "") if chip else "",
    )


def header_card(key: str, today=None) -> CardItem:
    return CardItem(kind="header", key=f"header:{key or '-'}", title=month_header(key, today))


def inbox_header_card(group: str) -> CardItem:
    """按收件状态排时的组头：写组名（「要向客户要的」）。键与月份组头分开，不会撞。"""
    return CardItem(kind="header", key=f"header:inbox:{group}", title=inbox_group_name(group))


def folder_cards(orders, *, sort_key: str = DEFAULT_SORT, today=None, inbox=None) -> list:
    """资源页 / 首页那一网格的全部卡片：按 `sort_orders` 的顺序，每换一个月插一行组头；
    按订单号排时**不分组**（订单号的先后与月份无关，插组头会把同一个月拆成好几段）。

    没有「未归属的文件」那张伪卡片（2026-09-24 计划的「不做」清单：「当前范围的全部文件」
    视图已经覆盖它）。`inbox(订单 id)` 给这一单的 AI 收件箱状态（见 `folder_card`）；不给就不画。
    """
    key = _norm_sort(sort_key)
    out: list = []
    last = None

    def level_of(oid):
        if inbox is None or oid < 0:
            return ""
        got = tuple(inbox(oid) or ()) + ("", "")
        return str(got[1] or "")

    for o in sort_orders(orders, key, level_of=level_of):
        if key == "inbox":
            group = inbox_group(level_of(_order_id(o)))
            if group != last:
                out.append(inbox_header_card(group))
                last = group
        elif key != "order_no":
            month = month_key(effective_date(o, key))
            if month != last:
                out.append(header_card(month, today))
                last = month
        chip = inbox(_order_id(o)) if inbox is not None and _order_id(o) >= 0 else None
        # 按收件状态排时，页脚的时间照下单日期那一条认（组内就是这么排的）
        out.append(folder_card(o, sort_key="order_date" if key == "inbox" else key, today=today, inbox=chip))
    return out


# ---------------------------------------------------------------- 项目卡片（文件头第 9 条）

PROJECT_KEY_HEAD = "project:"
PROJECTS_HEADER = "项目文件夹"
FOLDERS_HEADER = "订单文件夹"


def project_card_key(key: str) -> str:
    return f"{PROJECT_KEY_HEAD}{key}"


def project_key_of(card_key) -> str:
    """卡片的键是项目卡片的就交回项目键，别的交空串。"""
    text = card_key if isinstance(card_key, str) else ""
    return text[len(PROJECT_KEY_HEAD):] if text.startswith(PROJECT_KEY_HEAD) else ""


def project_card(p: dict, steps=(), today=None) -> CardItem:
    """一个项目的卡片。`p` 是 `bll/projects/store.strip_rows` 交的那一行；`steps` 是看得见的那几批
    （`bll/projects/timeline.steps`，先后已排好）。"""
    name = str(p.get("name") or "").strip()
    customer = str(p.get("customer") or "").strip()
    contract = str(p.get("contract_no") or "").strip()
    steps = list(steps or ())
    last = next((s for s in reversed(steps) if getattr(s, "when", None)), None)
    first = next((s for s in steps if getattr(s, "when", None)), None)
    footer = f"{len(steps)} 批"
    if last is not None:
        footer += f" · 最近 {short_date(last.when.isoformat(), today)}"
    lines = (customer or "需方：未提供",) + ((f"合同号 {contract}",) if contract else ())
    tip = [name or "项目名：未提供", f"需方 {customer or '未提供'}", f"合同号 {contract or '未提供'}",
           f"{len(steps)} 批"]
    if first is not None and last is not None:
        tip.append(f"{first.when.isoformat()} 至 {last.when.isoformat()}")
    return CardItem(kind="project", key=project_card_key(str(p.get("key") or "")),
                    title=name or "项目名：未提供", title_missing=not name, lines=lines, footer=footer,
                    tooltip="\n".join(tip), copy_values=(name, customer, contract), row=None)


def with_projects(cards: list, projects: list) -> list:
    """项目卡片摆在最前：组头「项目文件夹」+ 项目卡片；后面那一截第一项不是组头时补一行「订单文件夹」组头
    （按订单号排时没有月份组头，不补的话订单文件夹接在项目卡片同一行后面）。没有项目原样交回。"""
    projects = [c for c in projects or () if isinstance(c, CardItem) and c.kind == "project"]
    if not projects:
        return list(cards or ())
    rest = list(cards or ())
    out = [CardItem(kind="header", key="header:projects", title=PROJECTS_HEADER), *projects]
    if rest and rest[0].kind != "header":
        out.append(CardItem(kind="header", key="header:folders", title=FOLDERS_HEADER))
    return out + rest


def without_projects(cards: list) -> list:
    """把 `with_projects` 加上的那几项拿掉（首页那一网格用）。"""
    return [c for c in cards or () if c.kind != "project"
            and c.key not in ("header:projects", "header:folders")]


# ---------------------------------------------------------------- 文件卡片

def _ext(f: dict) -> str:
    name = str(f.get("file_name") or "").strip()
    if not name or name == "未提供":
        return ""
    return PurePath(name).suffix.lstrip(".").lower()


def file_badge(f: dict) -> str:
    """文件类型角标上的字母（纯 ASCII）。"""
    ext = _ext(f)
    if not ext:
        return "FILE"
    if ext in _BADGES:
        return _BADGES[ext]
    return ext[:4].upper() if ext.isascii() and ext.isalnum() else "FILE"


def doc_kind_text(f: dict) -> str:
    """这份文件的单据类型（中文）。表格那一格、卡片上那行、复制出来的字都用它（见文件头第 6 条）。

    取数据层已经翻好的 `doc_kind_zh`；那一格空着（行不是从 `customer_overview` 来的）就按码现翻。
    两条路都落在 `customer_overview.doc_kind_zh` 上：翻不出的码写「未知类型」，**不把英文码摆给人看**
    （铁律 6，CLAUDE.md「共库」那条：真库里有什么不由我们的代码决定）。

    那一格里交来的若是码本身（纯 ASCII——登记过的中文说法没有一个是 ASCII），同样按码现翻
    （2026-09-24）：别的地方拼行时照老写法 `DOC_KIND_ZH.get(码, 码)` 填过这一格，表格、卡片、
    复制出来的字就会原样露出 `customer_source` 这类码；判据放在这一处，三处自然说同一句话，
    不必每个页面各兜一道底。
    """
    zh = str(f.get("doc_kind_zh") or "").strip()
    if zh and not zh.isascii():
        return zh
    code = str(f.get("doc_kind") or "").strip()
    return doc_kind_zh(code or zh)


def file_type_label(f: dict) -> str:
    """「合同 · PDF」；没有扩展名写「合同 · 无扩展名」。单据类型与表格那一格是同一句（`doc_kind_text`）。"""
    ext = _ext(f)
    return f"{doc_kind_text(f)} · {ext.upper() if ext else '无扩展名'}"


def _file_stamp(f: dict):
    """(时间, 说法)：先看文件自己的修改时间，再看登记进系统的时间。"""
    at = epoch_local(f.get("mtime"))
    if at is not None:
        return at, "修改"
    st = _parse(f.get("created_at"))
    if st is not None:
        return st.at, "登记"
    return None, ""


def file_footer(f: dict, today=None) -> str:
    """「9月23日 10:36 修改」/「… 登记」/「日期未提供」。"""
    at = epoch_local(f.get("mtime"))
    if at is not None:
        return f"{short_datetime(at, today)} 修改"
    created = f.get("created_at")
    if _parse(created) is not None:
        return f"{short_datetime(created, today)} 登记"
    return "日期未提供"


def _file_tooltip(f: dict) -> str:
    cells = file_values(f)
    key = str(f.get("oss_key") or "").strip()
    parts = [
        f"文件名：{cells[0]}",
        f"单据类型：{cells[1]}",
        f"所属订单：{cells[4]}",
        f"大小：{cells[3]}",
        f"最后修改：{cells[6]}",
        f"登记时间：{cells[5] or '未提供'}",
        # 同文件表那一格的悬停说明：说这份文件在云端的状态，不露本机路径（2026-09-15）
        f"云端：{key}" if key else "还没上云（等补传）",
    ]
    return "\n".join(parts)


def _file_id(f: dict):
    try:
        return int(f.get("id"))
    except (TypeError, ValueError):
        return None


def file_card(f: dict, *, today=None, action: str = "") -> CardItem:
    name = str(f.get("file_name") or "").strip()
    missing = not name or name == "未提供"
    return CardItem(
        kind="file",
        key=_file_id(f),
        title="文件名：未提供" if missing else name,
        title_missing=missing,
        lines=(file_type_label(f),),
        footer=file_footer(f, today),
        badge=file_badge(f),
        tooltip=_file_tooltip(f),
        copy_values=file_values(f),
        row=f,
        action=action,
    )


def file_cards(files, *, today=None, actions: dict | None = None) -> list:
    """文件夹里的文件卡片：按页脚写的那个时间新的在前，每换一个月插一行组头；
    一个时间都认不出的排最后，归在「日期未提供」下面。`actions`：{文件编号: 右上角那颗键的名字}（2026-12-09 「自动制图」）。"""
    actions = actions or {}
    dated, undated = [], []
    for f in files or []:
        at, _verb = _file_stamp(f)
        (dated if at is not None else undated).append((at, f))

    def fid(f):
        value = _file_id(f)
        return value if value is not None else -1

    dated.sort(key=lambda pair: (pair[0], fid(pair[1])), reverse=True)
    undated.sort(key=lambda pair: fid(pair[1]), reverse=True)
    out: list = []
    last = None
    for at, f in dated + undated:
        month = f"{at.year:04d}-{at.month:02d}" if at is not None else ""
        if month != last:
            out.append(header_card(month, today))
            last = month
        out.append(file_card(f, today=today, action=str(actions.get(_file_id(f)) or "")))
    return out
