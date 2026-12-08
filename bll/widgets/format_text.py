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

# ---------------------------------------------------------------- 「转出来的文件」那一栏怎么摆（2026-11-14）
# 用户：「现在整理功能的输出一多，用户就不知道哪个文件是最新的，而输出的时候文件名字往往显示不全，文件的前几个字又同质化严重」。
# 三件，两边（电脑版 `format_activity._add_product`、网页版 `format_work.products_payload`）同一份：
# - 最新的排最上面（一次转换落出来的几份——单据 + 编号对照图——挨在一起、照落出来的先后），最新那一批加粗（界面元素，不写字）；
# - 「时间」那一格只写时分秒（原先「2026-11-14 10:23:45」十九个字把文件名挤得只剩几个字），不是今天的写「月-日 时:分」，全文在悬停；
# - 几份的开头一模一样（日期 + 同一家客户）时「文件名」那一格把共同的开头折成「…」、摆不一样的那一截（`product_shown_names`），
#   全名在悬停（数据）；拖出去、打开、复制、存进本单照旧是真文件名。

#: 折掉共同的开头时这一份至少还留几个字（不然只剩「_2.xlsx」，看不出是什么）
SHOWN_KEEP = 8
#: 共同的开头至少这么长才折（短的折了反倒看不懂）
SHOWN_MIN_FOLD = 6
FOLD_MARK = "…"
#: 名字里当分隔的字（折到它们的边上）
_SEPS = set(" _-.、，,·（）()[]【】")


def product_time(when, today: str = "") -> str:
    """「时间」那一格：`when` 是「YYYY-MM-DD HH:MM:SS」（`clock.now_str()`）；今天（`today`，「YYYY-MM-DD」）的只写
    「时:分:秒」，别的写「月-日 时:分」；认不出照原样。"""
    text = str(when or "").strip()
    day, _sep, hms = text.partition(" ")
    if len(day) != 10 or len(hms) < 5:
        return text
    if today and day == today:
        return hms
    return f"{day[5:]} {hms[:5]}"


def _char_kind(ch: str) -> str:
    if ch in _SEPS:
        return "s"
    if ch.isascii() and ch.isalnum():
        return "a"
    return "c"


def _boundaries(stem: str) -> list[int]:
    """能折到的位置：开头、字的种类换了的地方（数字字母 / 汉字 / 分隔）。"""
    out = [0]
    for i in range(1, len(stem)):
        if _char_kind(stem[i - 1]) != _char_kind(stem[i]):
            out.append(i)
    return out


def _split_ext(name: str) -> tuple[str, str]:
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem or len(ext) > 5 or not ext.isalnum():
        return name, ""
    return stem, f".{ext}"


def product_shown_names(names) -> list[str]:
    """「文件名」那一格摆什么：几份文件名开头一模一样时（「261114某某玻璃有限公司…」「20261114…」），共同的开头折成「…」，
    折到一个词的边上，这一份至少还留 `SHOWN_KEEP` 个字；只有一份、开头不一样、能折掉的不到 `SHOWN_MIN_FOLD` 个字时照原名。
    交回的与交进来的一一对应。只管摆，真文件名一个字不改（悬停照旧是全名）。"""
    import os

    names = [str(n or "") for n in names or []]
    if len(names) < 2:
        return list(names)
    common = os.path.commonprefix(names)
    if len(common) < SHOWN_MIN_FOLD:
        return list(names)
    out: list[str] = []
    for name in names:
        stem, ext = _split_ext(name)
        limit = min(len(common), len(stem))
        cuts = [b for b in _boundaries(stem) if b <= limit and len(stem) - b >= SHOWN_KEEP]
        cut = max(cuts) if cuts else 0
        out.append(name if cut < SHOWN_MIN_FOLD else f"{FOLD_MARK}{stem[cut:]}{ext}")
    return out


def product_order(batches) -> list[int]:
    """几份转出来的文件怎么排：`batches` 是照落出来的先后、每一份是哪一批（一次转换落出来的几份同一批）；
    交回下标的顺序——最新那一批在最上面，同一批里照落出来的先后。"""
    batches = list(batches or [])
    order: list[int] = []
    seen: list = []
    for b in reversed(batches):
        if b not in seen:
            seen.append(b)
    for b in seen:
        order += [i for i, x in enumerate(batches) if x == b]
    return order


#: 「要转的文件」那个框点一下弹的菜单
SOURCE_MENU = (
    ("order", "从这一单的文件里选（含云端）"),
    ("local", "从电脑上选"),
    ("paste", "粘贴"),
    ("clear", "清空这个框"),
)
#: 「从这一单的文件里选」那扇窗。能多选（2026-11-28 用户：「整理功能的从云库/本单里选功能需要能多选文件」），
#: 键因此不再叫「用这份」
ORDER_FILES_TITLE = "从云库/本单里选文件"
ORDER_FILES_OK = "用选中的"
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
    return f"{name}：{(why or '这种文件这一页还不会读').rstrip('。')}。"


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


# ---------------------------------------------------------------- 「放进云文件夹」（2026-11-02）
#
# 用户：「给整理功能增加一个功能：把所有放进文件框的文件都打包放进一个云文件夹或者创建一个新云文件夹再把东西放进去」。
# 判据在 `bll/formats/to_folder.py`；这里只是名字与结果那几句（铁律 12：没有说明、不接下一步）。

TO_FOLDER_TITLE = "放进哪个云文件夹"
TO_FOLDER_CONFIRM = "放进这个文件夹"
TO_FOLDER_NEW = "新建文件夹"
NEW_FOLDER_TITLE = "新建订单文件夹"
NEW_FOLDER_CREATE = "新建并放进去"
#: 新建那一扇的几格（键同 `order_ops.create_order` 的形参；同资源页「新建订单」、眼睛「新建订单文件夹」那几格）
NEW_FOLDER_FIELDS = (("customer", "客户"), ("order_no", "订单号"), ("project_name", "项目"),
                     ("order_date", "下单日期"), ("delivery_date", "交货日期"))
#: 底栏进度圈旁边那个动词
TO_FOLDER_VERB = "正在放进云文件夹"
TO_FOLDER_NOTHING = "框里没有文件，没有放进云文件夹。"
TO_FOLDER_CANCELLED = "没有放进云文件夹。"
TO_FOLDER_NO_TARGET = "没有选文件夹，没有放进去。"
TO_FOLDER_GONE = "库里没有这一单，没有放进去。"
TO_FOLDER_BUSY = "上一趟还在放。"
#: 「转出来的文件」那一栏：选中的几份存进当前单 / 挑的那一单 / 新建的一单（同日第二件）。
#: 2026-11-17 用户：「目前只能把文件放到已有文件夹里，且有两个键，需要把目前的两个放文件夹的键和创建文件夹的功能放进一个按键里面，
#: 按了以后出现三个选项」——原先「存进本单（云文件夹）」「存进指定云文件夹」两颗（新建藏在挑文件夹那一扇的第三颗键里）
#: 并成这一颗，点了弹 `PRODUCTS_FOLDER_MENU` 那三项（摆哪几项只在 `products_folder_menu`，电脑版、网页版同一份）
PRODUCTS_INTO_ORDER = "存进本单"
PRODUCTS_INTO_EXISTING = "存进已有文件夹"
PRODUCTS_FOLDER_MENU = (("order", PRODUCTS_INTO_ORDER), ("existing", PRODUCTS_INTO_EXISTING), ("new", TO_FOLDER_NEW))


def products_folder_menu(*, can_save: bool, can_new: bool) -> tuple[tuple[str, str], ...]:
    """「存进云文件夹」点了弹的几项（键, 名字）：岗位用不了「存为本单料单 / 存进本单」（`format.save_material`）的没有「存进本单」，
    不能新建文件夹的（`to_folder.can_new_folder`）没有「新建文件夹」；「存进已有文件夹」恒在。"""
    return tuple((k, label) for k, label in PRODUCTS_FOLDER_MENU
                 if (k != "order" or can_save) and (k != "new" or can_new))


#: 「转出来的文件」下面那颗「录入 ERP」（2026-11-19 用户：「依然没有一个显目的按钮让使用者把合同录入erp」——原先只在右键里）：
#: 存为待录入单、交给 ERP 助手扩展。**本厂资料有 ERP 地址（程序直连 ERP 录）的厂不摆这颗键、右键也没有**：2026-11-20 起
#: 只录这一单「已制合同」里的合同（用户：「改成已制合同里面放了最终合同以后才能录入erp就行了」，资源页那边录），
#: 整理页转出来的那一份不是定稿，不录
ERP_ENTRY_BUTTON = "录入 ERP"
#: 「转出来的文件」里一份能存的都没有（不是按合同 / 订单版式填出来的）
ERP_NOTHING = "「转出来的文件」里没有按合同 / 订单版式填出来的文件，没有存待录入单。"
#: 几份都能存、一份都没选中时挑哪一份那一扇；那一扇取消了
ERP_PICK_TITLE = "存哪一份"
ERP_NOT_PICKED = "没有存待录入单。"
#: 首页会话框「收入文件夹」（2026-11-04 用户：「在首页上在ai对话框里面多加一个按键“收入文件夹”……点击后会有
#: “追加进已有”和“新建文件夹”两个功能选项」）：键名与菜单第一项（第二项就是上面的 `TO_FOLDER_NEW`）；
#: 判据同整理页这一套（`bll/formats/to_folder.put_into_folder`），附件放进去之后照留在框里
INTO_FOLDER = "收入文件夹"
INTO_EXISTING = "追加进已有"


def to_folder_list_failed(why: str) -> str:
    return f"列不出订单文件夹，没有放进去：{why}"


def to_folder_not_created(why: str) -> str:
    return f"没有新建，文件没有放进去：{why}"


def folder_created(order_no: str) -> str:
    no = str(order_no or "").strip()
    return f"已新建一单（订单号「{no}」）。" if no else "已新建一单（订单号未提供）。"


def to_folder_started(count: int) -> str:
    return f"正在把 {int(count)} 份文件放进云文件夹……"


def to_folder_already(count: int) -> str:
    return f"{int(count)} 份本来就在这个文件夹里。"


def to_folder_elsewhere(names) -> str:
    names = [str(n) for n in names]
    return f"{len(names)} 份在别的订单文件夹里，没有挪：{'、'.join(names)}。"


def to_folder_missing(names) -> str:
    names = [str(n) for n in names]
    return f"{len(names)} 份库里已经没有了，没有放进去：{'、'.join(names)}。"


# ---------------------------------------------------------------- 一颗「存进文件夹」；「转出来的文件」能修改、改名（2026-11-23）
#
# 用户：「整理功能里面只显示一个“存进文件夹”按钮，默认存储所有页面上的文件（如果已经转出来了文件就一起存储，没转出来就只存储
# 放进去的文件），现在是页面中间下方有一个，输出文件的框里面也有一个。」「在整理界面可以直接修改输出的文件，包括文件名，然后在保存的
# 时候可以直接把修改好的文件存进云文件夹」。电脑版两颗并成这一颗（点了弹的三项就是上面 `products_folder_menu` 那一份），
# 判据 `to_folder.put_all_into_folder`；网页版那两颗还没并（29 号文档账本）。名字与结果那几句都在这里（铁律 12）。

SAVE_TO_FOLDER = "存进文件夹"
SAVE_VERB = "正在存进文件夹"
SAVE_NOTHING = "页面上没有文件，没有存进文件夹。"
SAVE_BUSY = "上一趟还在存。"
SAVE_CANCELLED = "没有存进文件夹。"
#: 「转出来的文件」下面那两颗与右键那几项的名字
PRODUCT_EDIT = "修改"
PRODUCT_RENAME = "改名"
PRODUCT_DROP = "从列表里拿掉"
RENAME_TITLE = "改名"
RENAME_FIELD = "文件名"
#: 「修改」「改名」打在哪一份上：选中的那一份；一份都没选中、右栏里又不止一份
PICK_ONE_PRODUCT = "「转出来的文件」里没有选中哪一份。"
#: 网页版「修改」做不成的两句（电脑版别的格式交给电脑上的程序，没有这两句）
EDIT_NOT_EXCEL = "这一份不是 Excel（.xlsx），网页上改不了。"
EDIT_NOT_REGISTERED = "这一份没登记进库，没有打开。"
RENAME_EMPTY = "名字是空的，没有改名。"
RENAME_SAME = "名字没变。"
RENAME_EXISTS = "已经有一份同名的文件，没有改名。"
RENAME_TOO_LONG = "名字太长，没有改名。"
#: Windows 文件名里不许有的字
RENAME_BAD_CHARS = '\\/:*?"<>|'


def save_started(count: int) -> str:
    return f"正在把 {int(count)} 份文件存进文件夹……"


# ---------------------------------------------------------------- 框里的文件、转出来的文件：预览、发送到（2026-12-07 第 9 条）
#
# 用户：「重要的是能在应用里面来回转、自由存储，这一点在整理里更要清楚；整理需要有文件预览」。右键一行多「预览」与
# 「发送到 ▸ 核对框 1 / 核对框 2 / 明言AI / 云文件夹…」；框里的一行双击就是预览（转出来的那一行双击照旧是「修改」）。
# 核对框、明言AI 的名字同资源页那一份（`folder_text.SEND_TARGETS`）。

#: 「发送到」里那一项：挑一个云文件夹，只把这几份存进去（不带页面上别的文件）
SEND_FOLDER = "云文件夹…"
#: 「转出来的文件」右键那一项（框里那一行的「预览」名字在 `ui/widgets/check_drop_box.PREVIEW`，同一个字）
PRODUCT_PREVIEW = "预览"


def sent_to(what: str, count: int) -> str:
    return f"已把 {int(count)} 份文件交给{what}。"


def products_put(*, stored: int, updated: int, already: int, where: str, failed, elsewhere) -> str:
    """「存进文件夹」里转出来的那一半：新存进去几份、改过的换成新的几份、本来就在的几份、没存进去的、早先存进了别的单的。"""
    parts = []
    if stored:
        parts.append(f"转出来的 {int(stored)} 份已存进{where}名下并上云。")
    if updated:
        parts.append(f"{int(updated)} 份改过的已换成新的。")
    if already:
        parts.append(f"转出来的 {int(already)} 份本来就在这个文件夹里。")
    failed = [str(n) for n in failed or ()]
    if failed:
        parts.append("没存进去的：" + "、".join(failed) + "。")
    elsewhere = [str(n) for n in elsewhere or ()]
    if elsewhere:
        parts.append(to_folder_elsewhere(elsewhere))
    return "".join(parts)


def rename_bad_chars(found: str) -> str:
    return f"名字里不能有 {found}，没有改名。"


def renamed(name: str) -> str:
    return f"已改名：{name}。"


def rename_failed(why: str) -> str:
    return f"没改成名：{why}"


def product_gone(name: str) -> str:
    return f"「{name}」已经不在了。"


def product_dropped(names) -> str:
    names = [str(n) for n in names]
    return f"已从列表里拿掉：{'、'.join(names)}。"


def to_folder_done(ctx: dict | None) -> str:
    """放完了却一句别的都没有时（不会出现：框里至少一份，总有一句）那一句兜底。"""
    from bll.store.order_ops import order_said

    ctx = ctx or {}
    who = order_said({"order_no": ctx.get("order_no"), "customer": ctx.get("customer"),
                      "project_name": ctx.get("project")})
    return f"已放进{who}。"
