"""整理页上的字（2026-10-27 网页版第 5 期）：电脑版 `activity/format_activity.py` 与几扇小窗、网页版整理页同一份。

只放名字、数据的样子与结果那几句（铁律 12）；判据在 `bll/formats/planner.py`，这里只管怎么说。
改整理页上的字改这一份，两边一起变。零 Qt、只用标准库。
"""
from __future__ import annotations

# ---------------------------------------------------------------- 名字

PAGE_TITLE = "整理"
SOURCE_BOX = "要转的文件"
TEMPLATE_BOX = "当版式的空白表"
FORMAT_CAPTION = "转成什么格式"
CONFIRM = "确认转换"
STOP = "停止"
STOPPING_BUTTON = "正在停…"
SAVE_MATERIAL = "存为本单料单"
RULES = "转换规则"
PRODUCTS = "转出来的文件"
PRODUCT_COLUMNS = ("时间", "格式", "文件名")
SAVE_TO_ORDER = "存进本单（云文件夹）"

#: 「要转的文件」那个框点一下弹的菜单
SOURCE_MENU = (
    ("order", "从这一单的文件里选（含云端）"),
    ("local", "从电脑上选"),
    ("paste", "粘贴"),
    ("clear", "清空这个框"),
)
#: 「从这一单的文件里选」那扇窗
ORDER_FILES_TITLE = "从云库/本单里选文件"
ORDER_FILES_OK = "用这份"
CANCEL = "取消"

#: 转换队列那一行右键
QUEUE_MENU = (("compare", "对照"), ("stop", "停止"), ("drop", "拿掉"))
#: 「转出来的文件」那一行右键多的两项
PRODUCT_MENU = (("compare", "对照"), ("erp", "录入 ERP…"))
ERP_TITLE = "录入 ERP"
ERP_CONFIRM = "存为待录入单"

#: 对照窗两边的名字
COMPARE_ORIGINAL = "原件"
COMPARE_PRODUCT = "产物"

#: 几份图纸转 PDF：分开转还是并成一份
DRAWINGS_PDF_TITLE = "转成 PDF"
SPLIT, MERGE = "split", "merge"
DRAWINGS_PDF_CHOICES = ((SPLIT, "分开转"), (MERGE, "并成一份"))


def drawings_pdf_question(count: int) -> str:
    return f"把这 {int(count)} 份图纸转成 PDF：分开转，还是并成一份？"


#: 逐格核对窗
REVIEW_TITLE = "逐格核对识别结果"
REVIEW_OK = "用勾上的行转"
REVIEW_CHECK_COLUMN = "入库"

# ---------------------------------------------------------------- 缺漏确认窗

MISSING_TITLE = "有几格没读出来"
#: 一次最多摆多少格。再多就不是「确认缺漏」而是让人重录一遍单据了，超出的部分如实说一句，不静默截断
MISSING_MAX_ASKS = 20
#: 按「我的记忆」预填的那一行，名字后面接这几个字（2026-10-06）——说的是值从哪儿来的（数据）
FROM_MEMORY = "（按你记下的）"
#: 按程序规则预填本厂写法的那一行（2026-10-09 规则中心）：厂里定下的写法，不是猜的
FROM_FACTORY = "（本厂缺省）"
REMEMBER_TEXT = "以后都这样"
MISSING_OK = "就这样出"
MISSING_CANCEL = "先不出"


def missing_question(title: str, n: int) -> str:
    """问题 + 对象名（铁律 12）。"""
    return f"《{title}》有 {int(n)} 格没读出来，就这样出吗？" if n else f"《{title}》就这样出吗？"


def missing_more(cut: int) -> str:
    return f"另有 {int(cut)} 格没列出来。"


def missing_payload(title: str, asks, *, remembered=None, rememberable=(), factory=None, choices=None,
                    looks_like_date=None) -> dict:
    """缺漏确认窗要摆的东西（网页版照它摆；电脑版那扇窗照同一套规矩建控件）：问题、每一格（键、名字、预填的值、
    值从哪儿来、下拉候选、能不能勾「以后都这样」、是不是日期）、还有几格没列出来。

    **空着开**：只有这个人自己记下的常用值、程序规则的本厂写法会预填（铁律 3）；两遍不一样的那几格下拉里是两遍各自的值，
    编辑框照旧空着、一个都不替人选。"""
    asks = list(asks or [])
    shown = asks[:MISSING_MAX_ASKS]
    cut = max(0, len(asks) - MISSING_MAX_ASKS)
    remembered = dict(remembered or {})
    factory = dict(factory or {})
    keepable = set(rememberable or ())
    picks = {k: [str(x) for x in v if str(x or "").strip()] for k, v in (choices or {}).items()}
    rows = []
    for key, label, value in shown:
        value = str(value or "")
        mem = bool(value) and remembered.get(key) == value
        fac = bool(value) and not mem and factory.get(key) == value
        name = str(label or key)
        rows.append({
            "key": str(key),
            "label": name + (FROM_MEMORY if mem else FROM_FACTORY if fac else ""),
            "name": name,
            "value": value,
            "choices": picks.get(key) or [],
            "rememberable": key in keepable,
            "remembered": mem,
            "date": bool(looks_like_date(key, label)) if looks_like_date else False,
        })
    return {
        "window": MISSING_TITLE,
        "question": missing_question(title, len(shown) + cut),
        "rows": rows,
        "more": missing_more(cut) if cut else "",
        "ok": MISSING_OK,
        "cancel": MISSING_CANCEL,
        "remember": REMEMBER_TEXT,
    }


def to_remember(filled: dict, keep: dict, remembered: dict) -> dict:
    """勾了「以后都这样」、又有值的那几格（格 → 值）。值没变的（本来就是按记忆预填的）不返回：不用再记一遍。"""
    remembered = dict(remembered or {})
    return {k: filled[k] for k, on in (keep or {}).items()
            if on and k in filled and remembered.get(k) != filled[k]}


# ---------------------------------------------------------------- 当前单那一行

def context_line(ctx: dict | None, review: str = "") -> str:
    """右上角「当前单：客户 / 项目 / 订单号」（数据）；没有就「当前单：没有锁定」。"""
    ctx = ctx or {}
    if ctx.get("order_id") is None:
        return "当前单：没有锁定"
    bits = [ctx.get("customer") or "客户未提供", ctx.get("project") or "未命名项目",
            ctx.get("order_no") or "订单号未提供"]
    text = "当前单：" + " / ".join(bits)
    if review:
        text += f"　{review}"
    return text


# ---------------------------------------------------------------- 结果那几句

NO_CURRENT = "没有当前单。"
NOTES_UNUSED = "临时信息这一次没用上。"
CANCELLED = "取消了，没有转。"
ROTATION_CANCELLED = "这一次没转——你在方向确认那一步点了取消。"
NO_TABLE = "还没有料单表。"
FINDING_SCALE = "正在找图上的比例……"
SCALE_FAILED = "找图上的比例时出错了。"
READING = "正在读文件内容……"
CONVERTING_DXF = "正在转 DXF……"
STOPPING = "正在停……这一次不会出文件。"
STOPPING_KEEP = "正在停……"
CONVERT_FAILED = "转换时出错了。"
FILL_FAILED = "填这份单据的时候出错了。"
WRITE_FAILED = "写这份单据的时候出错了。"
NO_TEMPLATE = "「当版式的空白表」里还没有表，没有转。"
TEMPLATE_GONE = "空白表已从框里拿掉。"
NO_PRODUCT_PICKED = "「转出来的文件」里没有选中的文件。"
ERP_NOT_LAYOUT = "这一份不是按合同 / 订单版式填出来的，没有存待录入单。"
ERP_NO_ORDER = "没有当前单，没有存待录入单。"
ERP_SKIPPED = "没有存待录入单。"
QUEUED = "已排进队。"
STARTED = "已经开始转。"


def scale_said(note: str) -> str:
    return f"比例 {note}"


def scale_button(note: str) -> str:
    """「按图上的比例」回显过一次、下一次点就按它转时确认键上的字（铁律 12 特例一：机制写在键名上）。"""
    return f"按 {note} 转换"


def no_order_saved() -> str:
    return f"{NO_CURRENT.rstrip('。')}，没有存。"


def accepted(name: str, zh: str) -> str:
    """放进框那一下的结果。"""
    return f"{name} 是{zh}，已收进「{SOURCE_BOX}」那个框。"


def unreadable(name: str, why: str) -> str:
    return f"{name}：{why or '这种文件这一页还不会读'}。"


def notes_unused_said(path: str, said: str, unused: bool) -> str:
    """出了文件、而框里的临时信息这一条用不上：结果那句后面接一次。"""
    if unused and path and said:
        return f"{said}　{NOTES_UNUSED}"
    return said


def no_dxf_way(name: str) -> str:
    return f"「{name or '这份文件'}」没有可用的转 DXF 做法。"


def review_head(name: str, note: str, issues: int) -> str:
    """逐格核对窗的抬头（数据：哪份文件、读出了什么、自检查出几行）。"""
    return f"{name}：{note or ''}　自检发现 {int(issues)} 行有问题。"


def row_has_issue(issues) -> str:
    return "这一行还有问题没解决：" + "；".join(issues)


def nothing_ticked(doing: str = "转") -> str:
    return f"一行都没勾上，没有可{doing}的内容。"


def review_cancelled(doing: str = "转") -> str:
    return f"取消了，没有{doing}。"


def saved_to_order(ok: int, where: str, failed) -> str:
    said = f"{int(ok)} 份已存进{where}名下并上云。"
    if failed:
        said += "没存进去的：" + "、".join(failed) + "。"
    return said


def saving_started(n: int, where: str) -> str:
    return f"已开始把 {int(n)} 份文件存进{where}名下。"


def template_read(nrows: int, ncols: int, printed: int, truncated: str = "") -> str:
    said = f"这张表读出来 {int(nrows)} 行 × {int(ncols)} 列，印着字的格子有 {int(printed)} 个。"
    return said + ("　" + truncated if truncated else "")


def issues_line(bits: list) -> str:
    return "；".join(bits[:8]) + ("…" if len(bits) > 8 else "")


def outsource_said(no: str, said: str) -> str:
    return f"委外单 {no}：{said}" if no else said


def missing_skipped(n: int) -> str:
    return f"这一次没有出文件：有 {int(n)} 格没读出来。"


def remembered_said(done: int, failed) -> str:
    bits = []
    if done:
        bits.append(f"已记进用户记忆 {int(done)} 格。")
    if failed:
        bits.append("没记下：" + "；".join(dict.fromkeys(failed)))
    return "".join(bits)


REMEMBER_NO_DB = "勾了「以后都这样」的没记下：连不上公司库。"


def not_registered(why: str) -> str:
    return f"（这份产物没登记进档案：{why}）"


# ---------------------------------------------------------------- 方向确认窗（电脑版 `ui/widgets/pdf_rotate_dialog.py` 同一套字）

ROTATE_TITLE = "确认方向"
ROTATE_OK = "按这个方向转"
#: 那一页的预览渲不出来时预览区那一句（结果）
ROTATE_NO_RENDER = "这一页渲染不出来。"
#: 「这一页…」三颗、「全部…」四颗：(键, 名字, 顺时针加多少度；None = 全部不转)
ROTATE_ONE = (("left", "这一页逆时针转", -90), ("right", "这一页顺时针转", 90), ("flip", "这一页转 180 度", 180))
ROTATE_ALL = (("all_left", "全部逆时针转", -90), ("all_right", "全部顺时针转", 90),
              ("all_flip", "全部转 180 度", 180), ("all_reset", "全部不转", None))


def rotate_title(index: int = 1, total: int = 1) -> str:
    return ROTATE_TITLE + (f"（第 {int(index)} 份 / 共 {int(total)} 份）" if int(total) > 1 else "")


def rotate_question(name: str) -> str:
    return f"{name}：方向对吗？"


def rotate_page_label(i: int, turn_text: str = "") -> str:
    """缩略图下面那一行：「第 N 页」，转过的再接一行转了多少（数据）。"""
    return f"第 {int(i) + 1} 页" + (f"\n{turn_text}" if turn_text else "")


ROTATE_COUNT = "一共转了 {n} 页"
ROTATE_SUGGESTED = "第 {pages} 页按字的方向转好了"


def rotate_note(turn_text: str, turned: int, suggested_pages: list) -> str:
    """预览下面那一行：这一页转了多少 / 一共转了几页 / 哪几页按字的方向先替人转好了（数据）。"""
    bits = [f"这一页{turn_text}" if turn_text else "这一页没转"]
    if turned:
        bits.append(ROTATE_COUNT.replace("{n}", str(int(turned))))
    if suggested_pages:
        bits.append(ROTATE_SUGGESTED.replace("{pages}", "、".join(str(int(i) + 1) for i in sorted(suggested_pages))))
    return "　".join(b for b in bits if b)


# ---------------------------------------------------------------- 首页「导出合同」「图纸信息提取」：先挑云文件夹

FOLDER_CONFIRM = "打开这个文件夹"
FOLDER_SKIP = "不选文件夹"
FOLDER_EMPTY = "库里没有订单"


def folder_pick_title(what: str) -> str:
    return f"{what} · 选云文件夹"


def folder_no_match(key: str) -> str:
    return f"没有和「{key}」对得上的单。"


def folder_cancelled(what: str) -> str:
    return f"没有选文件夹，{what}没有做。"


def folder_list_failed(what: str, why: str) -> str:
    return f"列不出订单文件夹，{what}没有做：{why}"


def folder_label(order: dict) -> str:
    """挑云文件夹那一扇里一行怎么写（`order_label` + 有订单号时接客户名；同电脑版 OrderPickerDialog）。"""
    from bll.store.order_ops import order_label

    customer = str(order.get("customer") or "").strip()
    tail = f"　{customer}" if customer and str(order.get("order_no") or "").strip() else ""
    return order_label(order) + tail
