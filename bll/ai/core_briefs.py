"""登记在 `bll/ai/tools.py`、handler 也写在那一份里的九个写工具的「要做的事」那一句（`ToolSpec.brief`，2026-12-06）。

用户 2026-12-06：确认卡上「每次都不用自然语言告诉用户执行的指令和代码是什么意思」。拍板：程序写人话——
每个写工具对「这一次调用」交一句话（编号换成名字、码换成中文）、逐项「中文名：值」、逐件那几行。

为什么不写在 tools.py 里：那一份有几百句写给模型的工具描述，会上屏的句子放进去，护栏
（`tests/test_no_hints_ui.py` 的 `BLL_MESSAGE_MODULES`）没法只扫这几句。契约在 `bll/ai/tool_brief.py` 文件头：
只读不写、看得见才点名、句子与 handler 同一套读法（`find_order_arg`、`_customer_fields`、`_library_file`）、
只说事实（做什么、动的是谁、从什么改成什么），不带下一步、不说后果。

tools.py 在登记表那里 import 这一份；这里要用 tools 里的东西一律在函数里现取（两份不在模块级互相 import）。
九个工具：新建订单、改订单字段、归到某一单、记一条沟通记录、改客户资料、改 Excel 单元格、重新核对、
导出任务单、导出料单。
"""

from __future__ import annotations

from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, Row, changed, file_said, listed, order_arg

#: 归到某一单：归的是什么 → (量词, 叫法)
_ASSIGN_WHAT = {"file": ("份", "文件"), "task_sheet": ("张", "任务单"), "chat_message": ("条", "沟通记录")}
#: 订单上值是名字的那两格（句子里加引号；日期、状态不加）
_NAMED_ORDER_FIELDS = ("project_name", "customer")


def _args(args) -> dict:
    return args if isinstance(args, dict) else {}


def _text(value) -> str:
    return str(value if value is not None else "").strip()


def _shown(value) -> str:
    """一个值在句子与行里的写法：空的写「（空）」。"""
    return _text(value) or "（空）"


# ---------------------------------------------------------------- 订单

def brief_create_order(conn, args, ctx=None) -> Brief:
    """新建一单：客户、项目、订单号（没给写「订单号未提供」）。不读库。"""
    from bll.ai import arg_labels
    from bll.store.order_ops import NO_ORDER_NO, normalize_order_no

    args = _args(args)
    customer, project = _text(args.get("customer")), _text(args.get("project_name"))
    no = normalize_order_no(args.get("order_no")) if _text(args.get("order_no")) else ""
    parts = [f"客户「{customer}」" if customer else "客户（没给）"]
    if project:
        parts.append(f"项目「{project}」")
    parts.append(f"订单号 {no}" if no else f"订单号{NO_ORDER_NO}")
    rows = [Row(arg_labels.label("create_order", key), _text(args.get(key)))
            for key in ("customer", "project_name", "order_date", "delivery_date")]
    rows.append(Row(arg_labels.label("create_order", "order_no"), no))
    return Brief("新建一单：" + "，".join(parts) + "。", rows=tuple(rows))


def brief_update_order_field(conn, args, ctx=None) -> Brief:
    """改订单主档的一格：哪一单、哪一格、从什么改成什么（现值取自 handler 找单的同一个 `find_order_arg`）。"""
    from bll.ai import arg_labels, tools

    args = _args(args)
    order, who = order_arg(conn, args)
    who = who or "一单（没给是哪一单）"
    fld = _text(args.get("field"))
    name = arg_labels.say("update_order_field", "field", fld, None, args)[0] if fld else "一格（没给改哪一格）"

    def said_of(value) -> str:
        text = _text(value)
        if not text:
            return ""
        shown = arg_labels.say("update_order_field", "value", text, None, args)[0]
        return f"「{shown}」" if fld in _NAMED_ORDER_FIELDS else shown

    new = said_of(args.get("value")) or "（空）"
    # 现值只读能改的那几格（`tools._ORDER_FIELDS`）：模型交来别的列名不许把那一列的值摆上屏
    old = said_of(order.get(fld)) if order is not None and fld in tools._ORDER_FIELDS else ""   # noqa: SLF001
    change = f"从 {changed(old, new)}" if old else f"改成 {new}"
    rows = (Row("哪一单", who), Row("改哪一格", name), Row("现在的值", old), Row("改成", new))
    return Brief(f"把{who}的{name}{change}。", rows=rows)


def brief_assign_to_order(conn, args, ctx=None) -> Brief:
    """把文件 / 任务单 / 沟通记录归到一单名下，或取消归属。文件点名（看得见的才摆名字），任务单与沟通记录只写编号。"""
    args = _args(args)
    unit, what = _ASSIGN_WHAT.get(_text(args.get("kind")), ("条", "记录"))
    raw = args.get("ids")
    ids = [i for i in raw if isinstance(i, int) and not isinstance(i, bool)] if isinstance(raw, list) else []
    if _text(args.get("kind")) == "file":
        names = [file_said(conn, i) for i in ids]
    else:
        names = [f"编号 {i}" for i in ids]
    _order, who = order_arg(conn, args)
    count = f" {len(ids)} {unit}{what}" if ids else f"{what}（没给是哪几{unit}）"
    if not who and bool(args.get("unbind")):
        said, title = f"取消{count}的订单归属", "取消归属"
    else:
        said, title = f"把{count}归到{who or '一单（没给是哪一单）'}名下", "归到某一单"
    if names:
        said += "：" + listed(names, unit)
    rows = (Row("归的是什么", what), Row("归到哪一单", who))
    return Brief(said + "。", rows=rows, lines=tuple(names) if len(names) > SHOWN_IN_SAID else (),
                 unit=unit, title=title)


def brief_add_chat_note(conn, args, ctx=None) -> Brief:
    """给一家客户记一条沟通记录（可以归到一单）。发送人没给时 handler 写的是「运营」，照写出来。"""
    from bll.store.chat_records import normalize_stamp

    args = _args(args)
    customer = _text(args.get("customer"))
    _order, who = order_arg(conn, args)
    said = "给客户" + (f"「{customer}」" if customer else "（没给是哪家）") + "记一条沟通记录"
    if who:
        said += f"，归到{who}"
    sent_at = _text(args.get("sent_at"))
    rows = (Row("内容", _text(args.get("content"))), Row("发送人", _text(args.get("sender")) or "运营"),
            Row("时间", (normalize_stamp(sent_at) or sent_at) if sent_at else ""), Row("哪一单", who))
    return Brief(said + "。", rows=rows)


# ---------------------------------------------------------------- 客户资料（本机那一份）

def brief_update_customer_info(conn, args, ctx=None) -> Brief:
    """本机「客户资料」：这家还没有 = 新建（标题跟着换）；已有 = 改，每一格摆「原来的 改成 新的」。
    键照 handler 那一份归一（`tools._customer_fields`：列名、中文名、常说的几种叫法都认）。"""
    from bll.ai import arg_labels, tools
    from bll.store.customers import EDITABLE_FIELDS, get_customer

    args = _args(args)
    name = _text(args.get("customer"))
    if not name:
        return Brief("改客户资料（没给是哪家客户）。")
    fields = tools._customer_fields(args.get("fields"))                      # noqa: SLF001 - 与 handler 同一份归一
    known = dict(EDITABLE_FIELDS)

    def zh(key) -> str:
        return known.get(key) or arg_labels.label("update_customer_info", str(key), parent="fields")

    names = [zh(key) for key in fields]
    row = get_customer(conn, name)
    if row is None:
        said = f"新建客户资料「{name}」"
        if names:
            said += f"，填 {len(names)} 格：{listed(names, '格')}"
        rows = tuple(Row(zh(key), _shown(value)) for key, value in fields.items())
        return Brief(said + "。", rows=rows, title="新建客户资料")
    old = dict(row)
    rows = tuple(Row(zh(key), changed(_text(old.get(key)), _shown(value))) for key, value in fields.items())
    if not fields:
        said = f"改客户资料里「{name}」（没给要改哪几格）。"
    elif len(fields) == 1:
        key, value = next(iter(fields.items()))
        was = _text(old.get(key))
        change = f"从 {changed(was, _shown(value))}" if was else f"改成 {_shown(value)}"
        said = f"把客户资料里「{name}」的{zh(key)}{change}。"
    else:
        said = f"改客户资料里「{name}」的 {len(fields)} 格：{listed(names, '格')}。"
    return Brief(said, rows=rows, title="改客户资料")


# ---------------------------------------------------------------- 表格

def _cell_said(value) -> str:
    return "（空）" if value is None or value == "" else f"「{value}」"


def brief_excel_set_cells(conn, args, ctx=None) -> Brief:
    """改一份表的几格：哪份表、哪张工作表、一共几格；逐格「地址：原值改成新值」**全量**摆出来（界面分页摆）。
    原值要先把文件取回本机读（`tools._library_file`，看不见的那一份不取）；取不回、读不出就只摆新值。"""
    from bll.ai import tools
    from bll.excel.session import peek_cells

    args = _args(args)
    raw = args.get("cells")
    cells = [c for c in raw if isinstance(c, dict)] if isinstance(raw, list) else []
    given = args.get("file_id") not in (None, "")
    what = file_said(conn, args.get("file_id")) if given else "一份表（没给是哪一份）"
    addrs = [_text(c.get("cell")).upper() for c in cells]
    sheet, old = "", {}
    if cells and given and conn is not None:
        try:
            path, _note, _fid = tools._library_file(conn, args)                # noqa: SLF001 - 与 handler 同一条取件
            if path:
                sheet, old = peek_cells(path, _text(args.get("sheet")), addrs)
        except Exception:  # noqa: BLE001 - 原值读不出只是少摆半句，新值照摆
            sheet, old = "", {}
    sheet = sheet or _text(args.get("sheet"))
    where = what + (f"工作表「{sheet}」" if sheet else "")
    rows = (Row("哪份表", what), Row("工作表", sheet), Row("几格", f"{len(cells)} 格" if cells else ""))
    if not cells:
        return Brief(f"改{where}（没给要改哪几格）。", rows=rows, unit="格")
    lines = []
    for cell, addr in zip(cells, addrs):
        new = _cell_said(cell.get("value"))
        change = f"{_cell_said(old[addr])}改成{new}" if addr in old else f"改成{new}"
        lines.append(f"{addr or '（没给是哪一格）'}：{change}")
    return Brief(f"改{where}的 {len(cells)} 格。", rows=rows, lines=tuple(lines), unit="格")


# ---------------------------------------------------------------- 核对与导出

def brief_run_check(conn, args, ctx=None) -> Brief:
    """重新核对：给了哪一单就说哪一单，没给是最新的那一单（`run_check_from_db` 自己挑）。"""
    oid = _args(args).get("order_id")
    if isinstance(oid, int) and not isinstance(oid, bool):
        _order, who = order_arg(conn, {"order_id": oid})
        return Brief(f"把{who}重新核对一遍。", rows=(Row("哪一单", who),))
    return Brief("把最新的那一单重新核对一遍。")


def brief_export_task_sheets_csv(conn, args, ctx=None) -> Brief:
    """导出任务单：带关键词只导对得上的，不带导全部。不读库。"""
    keyword = _text(_args(args).get("keyword"))
    if keyword:
        return Brief(f"把含「{keyword}」的任务单导出成 Excel。", rows=(Row("关键词", keyword),))
    return Brief("把全部任务单导出成 Excel。")


def brief_export_material_list(conn, args, ctx=None) -> Brief:
    """导出料单：含不含单价。不读库（有没有看价权限由 handler 判，这里一个价都不摆）。"""
    with_price = bool(_args(args).get("with_price", False))
    return Brief(f"导出料单 Excel，{'含' if with_price else '不含'}单价。",
                 rows=(Row("含单价", "是" if with_price else "否"),))
