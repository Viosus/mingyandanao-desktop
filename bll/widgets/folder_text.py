"""资源页上那几张表的列名与那几句字：订单概况、更改记录、文件那一句、「XX 名下」（2026-10-26 网页版第 1 期从
`activity/orders_activity.py` 挪来）。

为什么挪：网页版的资源页要说**同一句话**——订单概况那九行、范围那四行、更改记录那五格与底下那一句、「共 N 份」
「XX 名下没有文件」——而网页版服务端在 Linux 上没有 Qt，import 不了那个页面。两边各抄一份，迟早一边改了另一边没改
（本仓反复吃过的亏），所以收进这里，电脑版资源页转调，字一个没改。

纯 Python、零 Qt、零 IO：要用的数（订单行、各类单据的数、统计）由调用方交进来，这里只拼字。
缺值一律写「未提供」（铁律 3）；纯文字（铁律 5）；只有名字、数据与结果（铁律 12）。
"""

from __future__ import annotations

from bll.widgets import card_text

#: 订单表的列（= `card_text.order_values` 的七格；2026-10-23 只用订单号：原先合同号、单据号两格换成「订单号」一格）
ORDER_COLUMNS = ("订单号", "客户名称", "项目名称", "状态", "来源", "下单日期", "交货日期")
#: 更改记录的列
LOG_COLUMNS = ("时间", "谁", "动作", "对象", "内容")
#: 文件表的列（= `card_text.file_values` 的七格；最后一列「最后修改」是文件卡片页脚写的那个时间）
FILE_COLUMNS = ("文件名", "单据类型", "查看方式", "大小", "所属订单", "登记时间", "最后修改")
#: 「已制合同」页签那张表的列（文件名 / 大小 / 登记时间 / 最后修改 = `card_text.file_values` 的第 0 / 3 / 5 / 6 格）
FINAL_COLUMNS = ("文件名", "大小", "登记时间", "最后修改")
FINAL_VALUE_INDEXES = (0, 3, 5, 6)
#: 排序方式与说法（缺省按下单日期，同 `card_text.DEFAULT_SORT`）
SORT_CHOICES = (("order_date", "按下单日期（新的在前）"),
                ("updated", "按最近改动（新的在前）"),
                ("order_no", "按订单号"),
                ("inbox", "按收件状态"))
#: 两种看法
VIEW_LABELS = {"cards": "大图标", "rows": "详细信息"}
#: 文件右键的两个子菜单（2026-12-07 用户第 9 条：「复制功能以及预览不重要，重要的是能在应用里来回转、随意存」）。
#: 「发送到」把这几份交给别的功能（键 → 名字；check1 / check2 = 核对框 1 / 2），「移到」挪到别的地方。电脑版资源页与网页版同一份名字
SEND_TO = "发送到"
SEND_TARGETS = (("format", "整理"), ("check1", "核对框 1"), ("check2", "核对框 2"), ("chat", "明言AI"))
MOVE_TO = "移到"
#: 「移到」里的几处：另一个文件夹（挑一单）、已制合同、文件（= 移出已制合同，改回未分类）
MOVE_OTHER_FOLDER = "另一个文件夹…"
MOVE_FINAL = "已制合同"
MOVE_FILES = "文件"
#: 订单文件夹「不公开」（2026-12-08，`bll/store/order_private.py`）：新建那一扇里的勾选框、文件夹那一行改它的两颗键的名字、
#: 卡片与表格上那个标记。电脑版、网页版同一份（手机照抄这几个字）
PRIVATE_CHECK = "不公开"
SET_PRIVATE = "改成不公开"
SET_PUBLIC = "改成公开"
PRIVATE_MARK = "不公开"
#: 「移到」里的「外协」（2026-12-07 第 8 条）：挪进这一单的「外协」页签、挑给哪几位外协看
MOVE_OUTSOURCE = "外协"
MOVE_TITLE = "移到哪一个文件夹"
MOVE_CONFIRM = "移到这一单"
MOVED_NOWHERE = "就在这个文件夹里，没有移。"
#: 文件夹里五个页签的 key，顺序 = 页签顺序（inbox = AI 收件箱；final = 已制合同；这两个只按一单看）
FOLDER_TABS = ("files", "summary", "log", "inbox", "final", "outsource", "rebate")
#: 六个区块的名字（列表层叫「订单文件夹」）
SECTION_TITLES = {"orders": "订单文件夹", "files": "文件", "summary": "订单概况", "log": "更改记录",
                  "inbox": "审单详情", "final": "已制合同",
                  # 2026-12-07 用户第 8、6 条：已制合同旁边两个页签（`bll/store/outsource_tab.py` / `bll/rebate_form.py`）
                  "outsource": "外协", "rebate": "返利明细"}


#: 资源页「更多」的项（键, 名字）；None = 分隔线。报价与交付 2026-09-24 收进资源页，入口在这里；
#: 价目表 2026-12-04 挪回报价页「价目表」那一段（原先 2026-10-22 搬进设置页）。电脑版 `_more_menu_actions` 与网页版资源页同一份名字
MORE_MENU = (
    ("pricing", "报价"),
    ("prices", "价目表"),
    ("excel", "Excel 编辑"),
    None,
    ("deliver", "交付导出"),
    ("ledger", "导出台账"),
    None,
    ("scope", "当前范围的全部文件、概况与更改记录"),
    None,
    ("customer_profile", "客户资料…"),
)
#: 「导入资料」的两条来路（键, 名字）
IMPORT_MENU = (("disk", "从电脑上选文件"), ("customer_list", "导入客户资料表"))

#: 资源页「导入资料」与核对页「从电脑上选」那两扇选文件窗的过滤（2026-11-24：原先两处各抄一份、不列压缩包，
#: 压缩包要切到「所有文件」才看得见——明明 1.17.0 起拖进来、放文件夹都会解开）
IMPORT_SUFFIXES = ("xls", "xlsx", "pdf", "doc", "docx", "wps", "csv", "txt", "dwg", "dxf", "png", "jpg", "jpeg", "bmp")


def pick_filter(name: str, suffixes) -> str:
    """选文件窗的过滤：「名字 (*.a *.b …)」，后面接压缩包几种与「所有文件」。"""
    from bll import archive

    shown = list(dict.fromkeys([*suffixes, *archive.SUFFIXES]))
    return f"{name} (" + " ".join(f"*.{s}" for s in shown) + ");;所有文件 (*.*)"


IMPORT_FILTER = pick_filter("单据与图纸", IMPORT_SUFFIXES)


def where_text(*, order_no: str = "", in_folder: bool = False, customer: str = "", describe: str = "") -> str:
    """**列出来的这些东西**是谁名下的：锁着的那一单有订单号就点名、在文件夹里没号写「这一单名下」，
    检索栏认出了客户就点名客户，否则说筛选条件，再否则说「库里」。"""
    if order_no:
        return f"订单号「{order_no}」名下"
    if in_folder:
        return "这一单名下"
    if customer:
        return f"「{customer}」名下"
    return f"按 {describe}检索的范围里" if describe else "库里"


def order_summary_title(order: dict) -> str:
    """某一单的概况那一行标题：有号写号；没号用客户与项目认（2026-10-23 放行审）。"""
    no = str(order.get("order_no") or "").strip()
    who = " · ".join(x for x in (str(order.get("customer") or "").strip(),
                                 str(order.get("project_name") or "").strip()) if x)
    return f"当前单「{no}」的概况" if no else f"当前单「{who or '这一单'}」（订单号未提供）的概况"


def order_summary_lines(order: dict, counts: dict) -> list[str]:
    """某一单的概况：九行订单本身 + 空一行 + 两行各类单据的数（`customer_overview.order_summary`）。"""
    status = str(order.get("status") or "")
    source = str(order.get("source") or "")
    return [
        f"订单号：{card_text.order_no_text(order, '未提供')}",
        f"客户：{order.get('customer') or '未提供'}",
        f"项目：{order.get('project_name') or '未提供'}",
        f"状态：{card_text.status_zh(status) or '未提供'}",
        f"来源：{card_text.SOURCE_ZH.get(source, source) or '未提供'}",
        f"下单日期：{order.get('order_date') or '未提供'}",
        f"交货日期：{order.get('delivery_date') or '未提供'}",
        f"进入本系统：{order.get('created_at') or '未提供'}",
        f"最近改动：{order.get('updated_at') or '未提供'}",
        "",
        f"任务单：{counts.get('task_sheets', 0)} 张　料单：{counts.get('material_lists', 0)} 份　"
        f"合同：{counts.get('contracts', 0)} 份　报价：{counts.get('quotes', 0)} 份",
        f"客户资料文件：{counts.get('files', 0)} 份　导出的订单文书：{counts.get('exports', 0)} 份",
    ]


def scope_summary_title(customer_name: str) -> str:
    """范围的概况那一行标题：认出了一个客户就点名，否则「当前范围的概况」。"""
    name = str(customer_name or "")
    return f"「{name}」的概况" if name and name != "全部客户" else "当前范围的概况"


def scope_summary_lines(where: str, order_rows, sheet_counts: dict, stats: dict) -> list[str]:
    """范围的概况：范围、订单数（其中几个已有任务单）、任务单与文件数、最近制单日期。"""
    rows = list(order_rows or ())
    counts = dict(sheet_counts or {})
    with_sheets = sum(1 for o in rows if o.get("id") is not None and counts.get(int(o["id"]), 0))
    stats = stats or {}
    return [
        f"范围：{where}",
        f"订单：{len(rows)} 个（其中 {with_sheets} 个已有任务单）",
        f"任务单：{stats.get('sheet_count', 0)} 张　文件：{stats.get('file_count', 0)} 份",
        f"最近制单日期：{stats.get('last_order_date') or '未提供'}",
    ]


def log_values(row: dict) -> tuple:
    """更改记录一行的五格（时间 / 谁 / 动作 / 对象 / 内容）；对象带上编号「订单 #12」。"""
    target = row.get("entity_zh") or ""
    if row.get("entity_id") is not None:
        target = f"{target} #{row.get('entity_id')}"
    return tuple(str(v) for v in (row.get("at") or "", row.get("actor") or "", row.get("action_zh") or "",
                                  target, row.get("text") or ""))


def log_note(where: str, n: int) -> str:
    return f"{where}最近 {n} 条变动" if n else f"{where}没有变动记录"


def files_note(where: str, n: int) -> str:
    return f"共 {n} 份" if n else f"{where}没有文件"


def shown_file(f: dict, folder_row: dict | None = None) -> dict:
    """摆出来之前的两处口径（只改显示用的那一份，不动库）：

    - 在某一单的文件夹里（`folder_row` 是那一单的订单行），文件是经五路并集之一挂到这一单的：有的只是「由它解析出的
      任务单 / 料单 / 合同」挂在这一单，`files.order_id` 自己是空的——「所属订单」那格写「未归属」就是当着这一单的面
      说它不属于这一单。写这一单的名字；
    - 单据类型码翻不出中文（插件直写进共库的码）：数据层已写成「未知类型」；这里只兜一道底——万一交来的还是英文码，
      照同一个说法写，**不把英文码摆给人看**（铁律 6）。
    """
    row = dict(f)
    if folder_row is not None and not str(row.get("order_label") or "").strip():
        row["order_label"] = " · ".join(
            str(x) for x in (folder_row.get("order_no"), folder_row.get("project_name")) if x) or "这一单"
    code = str(row.get("doc_kind") or "").strip()
    zh = str(row.get("doc_kind_zh") or "").strip()
    if zh and zh == code and zh.isascii():
        row["doc_kind_zh"] = "未知类型"
    return row


#: 「所有文件」视图（当前范围的全部文件、概况与更改记录）面包屑上那几个字
SCOPE_TITLE = "当前范围的全部文件"


def scope_meta(where: str) -> str:
    return f"当前范围：{where}"


def folder_meta(row: dict) -> str:
    """文件夹那一行：客户 · 订单号 · 状态（缺了写「客户：未提供」「订单号：未提供」）。"""
    bits = [str(row.get("customer") or "").strip() or "客户：未提供",
            card_text.order_no_text(row, "订单号：未提供")]
    status = card_text.status_zh(str(row.get("status") or ""))
    if status:
        bits.append(status)
    if str(row.get("private_owner") or "").strip():        # 不公开的文件夹（2026-12-08）
        bits.append(PRIVATE_MARK)
    return " · ".join(bits)


def current_name(row: dict) -> str:
    """「当前单：X」那几处的 X：有号写号；没号写「客户 · 项目（订单号未提供）」（2026-10-23 放行审）。"""
    no = str(row.get("order_no") or "").strip()
    if no:
        return no
    who = " · ".join(x for x in (str(row.get("customer") or "").strip(),
                                 str(row.get("project_name") or "").strip()) if x)
    return f"{who}（订单号未提供）" if who else "订单号未提供的那一单"


def final_note(n: int) -> str:
    """「已制合同」页签旁边那句数：「共 N 份」/「没有已制合同」。"""
    return f"共 {int(n)} 份" if n else "没有已制合同"


def folder_opened(order_no: str, who: str, n: int) -> str:
    """「已打开订单号「X」的文件夹，N 份文件」；没号时说是哪一单（`order_said_of`）。只在这一单的文件真摆上了才这么说。"""
    no = str(order_no or "").strip()
    if no:
        return f"已打开订单号「{no}」的文件夹，{int(n)} 份文件"
    return f"已打开{who}的文件夹，{int(n)} 份文件"


#: 出了文件夹那一句（面包屑上的「资源」、退格、Alt+上；2026-11-05 网页版对齐从 `orders_activity.leave_folder` 挪来）
BACK_TO_LIST = "已回到资源列表"


def view_switched(mode: str) -> str:
    """换了看法那一句：「已切换成大图标」/「已切换成详细信息」（订单文件夹与文件两对开关同一句）。"""
    return f"已切换成{VIEW_LABELS.get(str(mode or ''), VIEW_LABELS['cards'])}"


def sort_changed(key: str) -> str:
    """换了排法那一句：「已改成按下单日期（新的在前）」。认不得的排法回空串（调用方自己说不认识）。"""
    label = dict(SORT_CHOICES).get(str(key or ""), "")
    return f"已改成{label}" if label else ""


def orders_unavailable(why: str) -> str:
    """列不出订单文件夹那一句（连不上库）：原因照原样接在后面。列不出不等于没有，不写「0 个」。"""
    return f"列不出订单：打不开数据库——{why}"


def grid_empty_text(filter_note: str = "", db_why: str = "") -> str:
    """一张卡片都没有时网格正中那句话：列不出要说原因；筛空了要说是筛的；
    库本来就空着就**一个字不说**（2026-09-08：「导入资料」是常驻按钮，不必每次再劝一遍）。
    `filter_note` 是列表头下面那一句「按 X 筛选」（`filter_note()`）。"""
    if db_why:
        return orders_unavailable(db_why)
    note = str(filter_note or "").strip()
    if note:
        return filtered_none(note)
    return ""


def stats_line(base: str, current: str = "") -> str:
    """页眉那行：库里统计 + 当前单是谁（点进去的文件夹，或检索栏锁着的那一单）。"""
    return f"{base}　｜　当前单：{current}" if current else base


def narrow_plan(row: dict, *, by_customer: bool) -> tuple:
    """右键「只看这一单 / 只看这个客户」：(客户框填什么, 订单号框填什么, 那一句结果)。
    None = 那一格不动；空串 = 清掉。两格都是 None = 没法收窄、什么都不动。"""
    customer = str(row.get("customer") or "").strip()
    no = str(row.get("order_no") or "").strip()
    if by_customer:
        if not customer:
            return None, None, "这一单没有客户名，没法按客户筛选。"
        return customer, "", f"已只看客户「{customer}」的内容。"
    if no:
        return None, no, f"已只看订单号「{no}」的内容。"
    if customer:
        return customer, "", f"这一单的订单号未提供，填不进订单号框，已改为只看客户「{customer}」的内容。"
    return None, "", "这一单既没有订单号也没有客户名，没法收窄视野。"


def selection_text(customer: str = "", order_no: str | None = None) -> str:
    """列表头的小字：检索栏锁定了谁（认出的客户、锁定的那一单的订单号）；没有就什么都不说（2026-09-08）。
    `order_no` 为 None = 没锁定一单；锁定了而那一单没号传空串（写「未提供」）。"""
    bits = []
    if customer:
        bits.append(f"当前客户「{customer}」")
    if order_no is not None:
        bits.append(f"当前订单号「{order_no or '未提供'}」")
    return "，".join(bits)


#: 检索栏「收件状态」那一格什么都不筛时叫什么（2026-10-21；网页版第 7 期挪来，电脑版那个下拉同一份）
ALL_INBOX = "全部收件状态"


def inbox_group_choices() -> list:
    """检索栏「收件状态」那一格的选项：[(组键, 组名)]，第一项是「全部收件状态」（组键空串）。组与先后是 `card_text.INBOX_GROUPS`。"""
    return [("", ALL_INBOX)] + [(key, name) for key, name, _levels in card_text.INBOX_GROUPS]


def filter_note(describe: str, inbox_group: str = "") -> str:
    """列表头下面那一句「按 X 筛选」（2026-09-08 用户第 2 条：没筛就一个字不说；筛过的表和「订单丢了」长得一样，必须说）。
    收件状态那一格也是筛选，照样说出来（2026-10-21）。"""
    active = str(describe or "")
    if inbox_group:
        bit = f"收件状态「{card_text.inbox_group_name(inbox_group)}」"
        active = f"{active}、{bit}" if active else bit
    return f"按 {active} 筛选" if active else ""


def filtered_none(note: str) -> str:
    """筛过之后一个订单文件夹都没列出来时，网格正中那句话（首页、资源页同一句；2026-11-05 从两个页面挪来，
    网页版首页同一份）。`note` 是 `filter_note` 那一句（「按 … 筛选」）；没筛的时候不该调它。"""
    return f"按现在的筛选列出来 0 个订单文件夹（{note}）。"
