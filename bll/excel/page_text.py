"""Excel 编辑页上的字与几条小判据（2026-10-26 网页版第 2 期从 `activity/excel_activity.py` 挪来）。

为什么挪：网页版的 Excel 编辑页要说**同一句话**——「已打开 X 的「甲」。」「已保存 N 处改动。」「不保存这 N 处改动就换走？」
「这份表里的…存不进去，照样保存？」「已粘贴 R 行 C 列。」——而网页版服务端在 Linux 上没有 Qt，import 不了那个页面。
两边各抄一份，迟早一边改了另一边没改（本仓反复吃过的亏），所以收进这里，电脑版转调，字一个没改。
浏览器上要填空的那几句交「样子」（`{n}` / `{name}` 这类空位，常量名带 `_SHAPE`），电脑版走同一个样子 `.format`。

纯 Python、零 Qt、零 IO。只有名字、数据与结果（铁律 12；2026-10-15 起确认框只留问题）；缺值写「未提供」（铁律 3）；纯文字（铁律 5）。

最后那一段（「别处改过」那几句）只有网页版用：电脑版每台机器各一份缓存，改完就回传，没有「你打开之后别人存过」
这一问；服务器上几个人可能同时开着同一份表，所以网页版保存前比一下库里那一行变没变（`web/server/excel_work.py`）。
"""

from __future__ import annotations

# ---------------------------------------------------------------- 名字

PAGE_TITLE = "Excel 编辑"
OPEN_NAME = "打开表格文件"
EXTERNAL_NAME = "用电脑程序打开"
SAVE_NAME = "保存"
ASK_AI_NAME = "问 AI 改这份表"
CONVERT_NAME = "转成 xlsx"
#: 选文件那扇窗的过滤
PICK_FILTER = "Excel 表格 (*.xlsx *.xls);;所有文件 (*)"
#: 「保存」键上带着改了几处
SAVE_LABEL_SHAPE = "保存（{n} 处改动）"

#: 有图的行至少撑这么高（像素），不然缩略只剩一道线
IMAGE_ROW_MIN_PX = 72


def save_label(n: int) -> str:
    return SAVE_LABEL_SHAPE.format(n=n) if n else SAVE_NAME


# ---------------------------------------------------------------- 格子

def col_letter(index: int) -> str:
    """1 → A, 27 → AA（Excel 习惯的列标）。"""
    out = ""
    while index > 0:
        index, rem = divmod(index - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


def cell_ref(row: int, col: int) -> str:
    """(行, 列)（都是 1 起）→ "D5"。"""
    return f"{col_letter(col)}{row}"


def shown_value(value, is_image: bool = False) -> str:
    """格子里摆的字：空格摆空、嵌入格的图那一格摆空（格子里写的 =DISPIMG() 不是给人看的），其余照 `str()`。"""
    return "" if (value is None or is_image) else str(value)


def column_px(width: float) -> int:
    """Excel 的列宽单位是「字符数」，约 7 像素一个。"""
    return max(24, int(width * 7 + 5))


def row_px(height: float) -> int:
    """行高是磅，96/72 换成像素。"""
    return max(16, int(height * 96 / 72))


FORMULA_SHAPE = "算出来的值：{value}"


def formula_said(cached) -> str:
    """公式格悬停：Excel 存过的缓存值（数据，不是说明）。"""
    return FORMULA_SHAPE.format(value=cached)


# ---------------------------------------------------------------- 打开

NOT_OPEN = "还没打开表格。"
NOTHING_OPEN = "还没打开任何表格文件。"
NO_XLS_OPEN = "还没打开 .xls。"
#: 网页伪装的假 xls：只说是什么；怎么办由露出来的那颗「转成 xlsx」自己说（2026-09-28 铁律 12）
HTML_XLS = "这份文件名字叫 .xls，内容其实是网页表格。"
NO_LIBRARY_ID = "交过来的文件没有库里的编号，没有打开。"
IMAGE_UNREADABLE = "这张图读不出来。"
MISSING_SHEET_SHAPE = "这份文件里没有叫「{want}」的分表，打开的是「{picked}」。"


def missing_sheet(want: str, picked: str) -> str:
    return MISSING_SHEET_SHAPE.format(want=want, picked=picked)


def opened(name: str, sheet: str, note: str = "", image_count: int = 0) -> str:
    """摆好一张分表之后那一句。`note` 是 `read_sheet` 的截断说明（「这张表共 N 行…」）。"""
    said = f"已打开 {name} 的「{sheet}」。{note}".strip()
    if image_count:
        said = f"{said}　表里有 {int(image_count)} 张图片。"
    return said


def focus_target(focus, n_rows: int, n_cols: int):
    """核对页双击一条发现要停在 (行, 列)（都是 1 起）。回 (行0, 列0, 一句话)；跳不过去时行0 为 None。

    超出内置表格显示上限的行**不假装跳到了**，如实说跳不过去（铁律 3；2026-09-28 起不再劝点哪颗键）。
    """
    row_no = int(focus[0] or 0)
    col_no = int(focus[1] or 1) if len(focus) > 1 and focus[1] else 1
    if row_no <= 0:
        return None, 0, ""
    if row_no > n_rows:
        return None, 0, f"这一处在第 {row_no} 行，而这里只显示了前 {n_rows} 行，跳不过去。"
    col_no = max(1, min(col_no, n_cols))
    return row_no - 1, col_no - 1, f"已停在第 {row_no} 行。"


def only_first(rest: int) -> str:
    """几份一起交过来只开第一份（这一页一次只编辑一份表），其余说一句。"""
    return f"　一次只开一份，其余 {rest} 份没有开。" if rest > 0 else ""


def import_db_failed(why: str) -> str:
    return f"打不开数据库，这份表没法登记：{why}"


def imported(message: str, cloud: str, opened_said: str) -> str:
    """本机选的 / 拖进来的表登记进库之后再打开：登记那一句 + 没上云的原因 + 打开那一句。"""
    return f"{message}{'　' + cloud if cloud else ''}　{opened_said}".strip()


PREVIEW_TITLE_SHAPE = "预览：{name} {sheet} {cell}"


def preview_title(name: str, sheet: str, cell: str) -> str:
    return PREVIEW_TITLE_SHAPE.format(name=name, sheet=sheet, cell=cell)


def ask_ai_text(file_id, name: str) -> str:
    # AI 工具只认 file_id（2026-09-15「所有链接本地盘的接口全都弃用」）：带编号的话模型才找得到这份表
    if file_id is not None:
        return f"帮我改这份表（文件编号 {file_id}，{name}）："
    return f"帮我改这份表（{name}，还没登记进库）："


# ---------------------------------------------------------------- 转成 xlsx

def converted(old_name: str, out_name: str, conv_said: str = "", note: str = "") -> str:
    """转成 xlsx 之后那一句。网页表格式的假 xls 照 `convert_xls_to_xlsx` 自己那一句（电脑版）；
    `conv_said` 给空串就一律说短的那一句（网页版：那一句里带着服务器上的目录，对人没用）。"""
    if conv_said and "网页表格" in conv_said:
        said = conv_said
    else:
        said = f"已把 {old_name} 转成 {out_name}（原件没有动）。"
    return f"{said}　{note}".strip() if note else said


NOT_REGISTERED = "没有登记进库。"


def not_registered(why: str) -> str:
    return f"没有登记进库：{why}"


def registered_copy(cloud: str = "") -> str:
    return "登记成库里新的一份。" + (f"　{cloud}" if cloud else "")


# ---------------------------------------------------------------- 编辑与保存

SAVED_SHAPE = "已保存 {n} 处改动。"


def saved(total: int) -> str:
    # 2026-10-15：原先接「原件改动前的备份在同目录的 .bak 文件里」，是提醒，删了（备份照做）
    return SAVED_SHAPE.format(n=total)


RESYNC_FAILED = "　没能回传云端。"


def resync_db_failed(why: str) -> str:
    return f"　没能回传云端：{why}"


def resync_said(changed: bool, note: str) -> str:
    """保存之后回传云端那半句。回传失败只是多一句话，绝不把「已保存」说成失败（文件确实已经存下了，铁律 3）。"""
    return f"　{note}" if changed else f"　没有回传云端：{note}"


DISCARD_TITLE = "有未保存的改动"
DISCARD_BODY_SHAPE = "不保存这 {n} 处改动就换走？"
DISCARD_OK = "不保存，继续"
CANCEL = "取消"


def discard_body(n: int) -> str:
    """有未保存改动时换表 / 换文件那一问（2026-09-28 铁律 12；2026-10-15 起不可逆那半句也删了）。"""
    return DISCARD_BODY_SHAPE.format(n=n)


LOSSY_TITLE = "保存"
LOSSY_OK = "照样保存"


def lossy_body(lossy) -> str:
    """保存会把表里的东西丢掉（WPS / 365 嵌入格的图、图形、WMF / EMF、表单控件）：先问一句（2026-10-12）。"""
    return f"这份表里的{'、'.join(lossy)}存不进去，照样保存？"


def lossy_refused(lossy) -> str:
    """没问过人就要存一份会丢东西的表：一格不写（网页版服务端那道闸，界面先问过才会带上「照样保存」）。"""
    return f"这份表里的{'、'.join(lossy)}存不进去，没有保存。"


PASTE_READONLY = "这份表只能看，没有粘贴。"
PASTE_EMPTY = "剪贴板里没有文字，没有粘贴。"
PASTED_SHAPE = "已粘贴 {rows} 行 {cols} 列。"


def pasted(rows: int, cols: int) -> str:
    return PASTED_SHAPE.format(rows=rows, cols=cols)


def paste_rows(text: str) -> list:
    """一段制表符 / 换行分隔的文字拆成一行行格子（末尾的空行不算）。越不越界由调用方按表格大小截。"""
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    return [line.split("\t") for line in lines]


def page_said(name: str) -> str:
    """有人点名打开这一页、没说打开哪份表时回的那句（电脑版 `apply_params`）。"""
    if name:
        return f"已打开 Excel 编辑页，当前文件:{name}。"
    return "已打开 Excel 编辑页，还没打开表格。"


# ---------------------------------------------------------------- 只有网页版用（见文件头最后一段）

CONFLICT_TITLE = "这份表在别处改过"
CONFLICT_BODY_SHAPE = "把你这 {n} 处改动写进别处改过的那一份？"
CONFLICT_OK = "仍然保存"
RELOAD_NAME = "重新载入"
CONFLICT_SAID = "还没存：这份表在你打开之后别处保存过。"
COPY_GONE = "这份表在服务器上的工作副本已经不在了。"
NOT_UPLOADED = "这份文件还没上云，网页上取不到。"


def conflict_body(n: int) -> str:
    return CONFLICT_BODY_SHAPE.format(n=n)
