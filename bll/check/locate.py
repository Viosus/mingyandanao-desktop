"""从一条核对发现回到原始文档里出问题的那一处（2026-09-14 用户第 2 条）。

用户原话：「包括可以在文档中找到对应的没过核对的地方」。

在此之前这条路最多走到「用系统默认程序把整份文件打开」——位置只是一句文字
（`料单「…xls」/1-玻璃单/玻璃编号 BL-101`），要人自己去表里翻。
本模块负责把那句文字 + 库里已有的几个字段，算成一个**能照着跳**的计划。

定位信息存在哪（这是本模块存在的全部理由）
------------------------------------------
**哪儿都不存，现场算。** 两条硬约束逼出来的：

1. `check_findings.where_text` 是「忽略」功能的持久化签名（`bll/check/dismiss.py:36-39`），
   往里塞结构化定位串 = 现场已忽略的发现全部复活。所以 `where_text` 一个字符不能动。
2. 共库 RDS 上 `erpf_app` **没有 ALTER 权限**，给 `check_findings` 加列会让所有客户端
   在管理员补列前直接连不上库（`bll/store/db.verify_schema` 缺列即抛 DbUnavailable）。

于是改成「点的时候才算」，反而白捡两个好处：**对既有数据同样生效**（不用重跑核对、
不用重导文件），以及渲染表格时零磁盘零查库。

素材都是早就有的，只是从来没人用：
- **页码**：`task_sheets.page_no` 解析时就存了（`bll/parsers/pdf_task_sheet.py:228`），
  而 `rules._ts_where` 手里拿着 `ts` 却只写单号不写页码——一步之遥。
  （2026-10-23 起出处写「生产任务单 <订单号>（第 N 页）」，页码直接从出处读，见 `task_sheet_of`；
  老出处照旧按任务单号查 `task_sheets.page_no`。）
- **行号**：`material_lines.sheet_name` 已入库，`where_text` 里有玻璃编号，
  两者够重扫那张 xls 把行号找回来。
  ⚠️ **别拿 `material_lines.seq` 当行号**——它是单据上印的「序号」列，
  逐片明细版式里常常整列为空（`bll/parsers/piece_table.py:32`）。

口径
----
- **每一步都能降级，降到哪就如实说到哪**（铁律 3/6）。算不出行号就只到分表，
  算不出分表就只到文件，连文件都没有就说「没记下是哪份文件」——绝不编一个行号。
- 不猜：`where_text` 由各条规则手拼、没有统一语法，这里只认已知的几种形态。
- 纯 bll 零 Qt（铁律 9）。会连库、会读磁盘，所以**不许被 `bll/check/from_files.py`
  import**——那一头有「按框核对一个字节都不写」的源码扫描测试
  （`tests/test_check_boxes.py:test_box_check_never_touches_the_database`）。
  本模块只由界面在**用户点击时**调用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

#: 认得出的几种出处形态。`where_text` 没有统一语法，只认这几种，其余一律降级
_SHEET_RE = re.compile(r"[料表]单?「[^」]*」/([^/（(]+)")
#: 通用表格比对（`bll/check/generic_diff`）写的出处里直接带物理行号：
#: `表「路径」/工作表/第 12 行（编号=A-1）`。**有它就不必回头重扫**——
#: 通用读取器读表时行号就在手里，比玻璃那条路拿编号去找更准。
_ROW_RE = re.compile(r"第\s*(\d+)\s*行")
_GLASS_RE = re.compile(r"玻璃编号\s*(\S+)")
#: 2026-10-23 之前的任务单出处「任务单 <任务单号>/…」（库里老的核对结果还是这个样子）
_OLD_TASK_RE = re.compile(r"(?<!生产)任务单\s+(\S+?)(?:/|$)")
#: 2026-10-23 起的任务单出处「生产任务单 <订单号>（第 N 页）/…」或「生产任务单「文件名」（第 N 页）/…」
#: （`rules.task_sheet_label`）：页码就写在出处里，双击直接停到那一页，按框核对不连库也停得到
_TASK_RE = re.compile(r"生产任务单\s*(?:(?P<no>[A-Za-z0-9]+)|「[^」]*」)?\s*(?:（第\s*(?P<page>\d+)\s*页）)?")
_DRAWING_RE = re.compile(r"图号[「\s]*([A-Za-z0-9\-]+)")

#: 按载体分类用的后缀
_EXCEL_SUFFIXES = (".xls", ".xlsx", ".xlsm")
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".webp")


@dataclass
class LocatePlan:
    """「点这一条要打开什么、停在哪」的计划。`said` 是给人看的那句话。"""

    kind: str = "none"          # excel / pdf / dxf / dwg / image / other / none
    path: str = ""              # 本机能打开的路径（已过云端取件）
    file_id: int | None = None
    page: int | None = None     # PDF 页码，1 起
    sheet_name: str = ""        # Excel 分表名
    row_no: int | None = None   # 1 起
    drawing_no: str = ""
    #: 要在页上点亮的那串字（玻璃编号 / 单号这类）。**只给 PDF 那一路用**，
    #: 而且**只是看的时候亮着**——`ui/widgets/pdf_viewer` 走 Qt 自带的搜索高亮，
    #: 画在视图上，这份 PDF 一个字节都不动（2026-09-20 用户点名：「高亮不能修改 pdf」）。
    #: 算不出就空着：找不到时预览会如实说「只停到了页」，绝不假装点亮过。
    highlight: str = ""
    #: 要在 `page`（图片就是那一张）上点亮的几块 [(x, y, 宽, 高)]，图片按像素、PDF 按点（两框图纸逐处比对那一条带的
    #: `CheckFinding.area`，2026-12-14）。同 `highlight` 只画在视图上，文件一个字节都不动
    rects: list = field(default_factory=list)
    depth: str = "none"         # row / sheet / page / file / none（drawing_no 那一档 2026-09-28 随读图纠错删掉）
    said: str = ""              # 中文人话：定位到了哪一层、为什么只到这一层
    ok: bool = False            # 有没有东西可打开


def sheet_of(where: str) -> str:
    """出处里的工作表名（料单那一路）。取不到返回空串。"""
    m = _SHEET_RE.search(where or "")
    return m.group(1).strip() if m else ""


def glass_no_of(where: str) -> str:
    """出处里的玻璃编号。取不到返回空串。"""
    m = _GLASS_RE.search(where or "")
    return m.group(1).strip() if m else ""


def task_no_of(where: str) -> str:
    """**老出处**（2026-10-23 之前「任务单 <任务单号>/…」）里的任务单号——只拿来查页码与认老签名，不上屏。
    取不到返回空串。"""
    m = _OLD_TASK_RE.search(where or "")
    return m.group(1).strip() if m else ""


def task_sheet_of(where: str) -> tuple[str, int | None]:
    """出处里那张生产任务单的 (订单号, 页码)。新出处直接读；老出处的任务单号去掉分单序当订单号
    （认不出订单号形态的回空串），页码那时不在出处里（None）。都没有回 ("", None)。"""
    from bll.store.order_ops import is_order_no, normalize_order_no

    text = where or ""
    m = _TASK_RE.search(text)
    if m:
        no = (m.group("no") or "").strip()
        no = normalize_order_no(no) if no and is_order_no(no) else ""
        page = int(m.group("page")) if m.group("page") else None
        return no, page
    old = task_no_of(text)
    if old and is_order_no(old):
        return normalize_order_no(old), None
    return "", None


def drawing_no_of(text: str) -> str:
    """出处或说明里点名的图号。取不到返回空串。"""
    m = _DRAWING_RE.search(text or "")
    return m.group(1).strip() if m else ""


def first_page_of_order(conn, order_no: str, file_id=None) -> int | None:
    """这份 PDF 里订单号是 `order_no` 的那几张生产任务单从第几页开始（几张分单取最前那一页）。
    新出处没写页码时用（`TaskSheet.page_no` 为空的老数据）。查不到返回 None（**不编**）。"""
    order_no = (order_no or "").strip()
    if not conn or not order_no or file_id is None:
        return None
    from bll.store.order_ops import normalize_order_no

    try:
        rows = conn.execute(
            "SELECT task_no, page_no FROM task_sheets WHERE file_id = ? AND page_no IS NOT NULL",
            (int(file_id),)).fetchall()
    except Exception:       # noqa: BLE001 - 查不到就查不到，不许把点击变成崩溃
        return None
    pages = [int(r["page_no"]) for r in rows if normalize_order_no(r["task_no"]) == order_no]
    return min(pages) if pages else None


def page_of_task_sheet(conn, task_no: str, file_id=None) -> int | None:
    """这张任务单在它那份 PDF 的第几页。查不到返回 None（**不编**）。

    `task_sheets.page_no` 是解析时就存下的真页码（1 起），全库唯一一个
    货真价实的「原文档坐标」。老数据一样有，所以这条对历史发现也生效。
    """
    task_no = (task_no or "").strip()
    if not conn or not task_no:
        return None
    try:
        if file_id is not None:
            row = conn.execute(
                "SELECT page_no FROM task_sheets WHERE task_no = ? AND file_id = ?",
                (task_no, int(file_id))).fetchone()
            if row is not None and row["page_no"] is not None:
                return int(row["page_no"])
        row = conn.execute(
            "SELECT page_no FROM task_sheets WHERE task_no = ? AND page_no IS NOT NULL"
            " ORDER BY id LIMIT 1", (task_no,)).fetchone()
    except Exception:       # noqa: BLE001 - 查不到就查不到，不许把点击变成崩溃
        return None
    return int(row["page_no"]) if row is not None and row["page_no"] is not None else None


def find_row_in_xls(path: str | Path, sheet_name: str, glass_no: str, *,
                    max_rows: int = 5000, max_cols: int = 60) -> tuple[int | None, str]:
    """在那张 xls 里把玻璃编号所在的行号找回来。返回 (行号 1 起 | None, 中文原因)。

    **为什么是重扫而不是查库**：`material_lines` 里没有行号列，共库又不让加列；
    而重扫的输入（工作表名 + 玻璃编号）全都现成，**对既有数据也管用**。
    只在用户点击时跑一次，命中即停。

    ⚠️ 绝不拿 `material_lines.seq` 顶替——它是单据上印的序号列，常常整列为空。

    ⚠️ **工作表名给空一律拒答**（2026-09-16 实测补的）：原先空表名会退到
    `sheet_by_index(0)`，于是给出「第一张表里的第几行」——而真实料单里
    **同一个玻璃编号在多张分表上都存在**（冠鲁那单 BL-503 在「1-玻璃单」第 28 行、
    在「4-南立面玻璃」第 5 行，正是 material-dup 报的那个重号）。
    实测 `find_row_in_xls(冠鲁料单, "", "BL-503")` 静默返回 28，两个行号都真实存在、
    界面上看不出哪个是对的。**给一个看着对的错行号，比不给行号糟得多**（铁律 3）：
    人照着去翻单据，翻到的是另一张表上另一片玻璃。
    跨框图号那一族的出处正好抽不出表名（`」` 后面没有 `/`），直通这个洞。
    """
    p = Path(path)
    glass_no = (glass_no or "").strip()
    if not glass_no:
        return None, "这一条没有点名是哪一片玻璃，只能定位到工作表。"
    if not str(sheet_name or "").strip():
        # 同一个编号常常在几张分表上都有，猜一个就可能翻错地方——所以只定位到整份文件。
        # 2026-10-15：这句上屏只说结果与原因，中间那段解释挪进这条注释（不留提醒）
        return None, "这一条没有点名是哪一张分表，只能定位到整份文件。"
    if not p.is_file():
        return None, "这份文件在本机找不到了。"
    suffix = p.suffix.lower()
    try:
        if suffix == ".xls":
            import xlrd

            book = xlrd.open_workbook(str(p))
            names = book.sheet_names()
            if sheet_name and sheet_name not in names:
                return None, f"这份表里没有叫「{sheet_name}」的工作表。"
            sheet = book.sheet_by_name(sheet_name) if sheet_name else book.sheet_by_index(0)
            for r in range(min(sheet.nrows, max_rows)):
                for c in range(min(sheet.ncols, max_cols)):
                    if str(sheet.cell_value(r, c)).strip() == glass_no:
                        return r + 1, ""
            if sheet.nrows > max_rows:
                return None, f"这张表有 {sheet.nrows} 行，只找了前 {max_rows} 行，没找到这个编号。"
        else:
            from openpyxl import load_workbook

            book = load_workbook(str(p), read_only=True, data_only=True)
            names = book.sheetnames
            if sheet_name and sheet_name not in names:
                return None, f"这份表里没有叫「{sheet_name}」的工作表。"
            sheet = book[sheet_name] if sheet_name else book[names[0]]
            for r, line in enumerate(sheet.iter_rows(max_row=max_rows, max_col=max_cols,
                                                     values_only=True), start=1):
                if any(str(v).strip() == glass_no for v in line if v is not None):
                    return r, ""
    except Exception as exc:        # noqa: BLE001 - 细节进日志，界面给人话（铁律 6）
        import sys

        print(f"[locate] 重扫 {p.name} 失败: {exc!r}", file=sys.stderr, flush=True)
        return None, "读这份表格时出错了，只能把整份打开。"
    return None, f"在「{sheet_name or '第一张表'}」里没找到编号 {glass_no}。"


def _area_of(row: dict):
    """发现上带的「点亮哪一块」（`CheckFinding.area` = [页, x, y, 宽, 高]）→ (页, (x, y, 宽, 高))；没有、坏了回 None。"""
    got = row.get("area") if isinstance(row, dict) else None
    if not isinstance(got, (list, tuple)) or len(got) != 5:
        return None
    try:
        page, x, y, w, h = int(got[0]), float(got[1]), float(got[2]), float(got[3]), float(got[4])
    except (TypeError, ValueError):
        return None
    if page < 0 or w <= 0 or h <= 0:
        return None
    return page, (x, y, w, h)


def _kind_of(path: str) -> str:
    suffix = Path(path).suffix.lower()
    if suffix in _EXCEL_SUFFIXES:
        return "excel"
    if suffix == ".pdf":
        return "pdf"
    if suffix == ".dxf":
        return "dxf"
    if suffix == ".dwg":
        return "dwg"
    if suffix in _IMAGE_SUFFIXES:
        return "image"
    return "other"


def _accepts_progress(fn) -> bool:
    """`fn` 收不收 `progress=` 关键字（用例换进来的假 materialize 常常不收）。看不出签名按收算。"""
    import inspect

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True
    if "progress" in params:
        return True
    return any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def _resolve_path(row: dict, conn=None, progress=None) -> tuple[str, int | None, str, str]:
    """(本机路径, file_id, 说不通时的中文原因, 给人看的文件名)。

    行里带库主键就走正路 `blobs.materialize`（云端为真，需要时取回本机）；
    **按框核对的发现没有主键**，但它的 `source_file` 就是磁盘上的实路径——
    在此之前这种行右键恒置灰、理由还是「这一行没有带出主键，没法回查数据库」
    （内部术语甩给用户，铁律 6），其实根本不用查库。

    2026-10-04 卡顿与瘦身 W11：取件**用调用方手上这条连接**直接调 `blobs.materialize(conn, 行)`，
    不再经 `files_open.local_path_for`——那个函数自己再 `db.connect()` 一次，一次双击就是两条
    新连接（RDS 上每条 0.6～0.75 秒）。`local_path_for` 本身不动：别处不带连接调它时照旧自己开库。
    `progress(已传, 总)` 只在给了、而且 materialize 收它时才往下传（同 `upload_tasks.progress_kwargs`）。
    第四格是库里登记的原名：云端取回的那份落在缓存里、按内容哈希命名，照它说「已打开 e91aa…xlsx」
    人认不出是哪份（同 W11 实测）；没有原名时空着，由 `plan_for` 退回路径上的名字。
    """
    if row.get("id") is not None and conn is not None:
        from bll.store import blobs, links

        ref = links.resolve_file(conn, "check_finding", row)
        if getattr(ref, "ok", False) and getattr(ref, "file_id", None) is not None:
            fn = blobs.materialize              # 调用那一刻才取，用例 monkeypatch 得进来
            kwargs = {"progress": progress} if progress is not None and _accepts_progress(fn) else {}
            path, note = fn(conn, {"id": int(ref.file_id)}, **kwargs)
            shown = ""
            for raw_name in (getattr(ref, "src_path", ""), getattr(ref, "archive_path", "")):
                raw_name = str(raw_name or "").strip()
                if raw_name and not raw_name.lower().startswith(("http://", "https://")):
                    shown = Path(raw_name.replace("\\", "/")).name
                    break
            if path:
                return path, int(ref.file_id), "", shown
            return "", int(ref.file_id), note or "这份文件取不回来。", shown
    raw = str(row.get("source_ref") or row.get("source_file") or "").strip()
    if raw and Path(raw).is_file():
        return raw, None, "", ""
    if raw:
        return "", None, f"这一条来自「{Path(raw).name}」，但它已经不在本机了。", ""
    return "", None, "这一条没有记下它来自哪份文件。", ""


def plan_for(row: dict, conn=None, *, cfg: dict | None = None, progress=None) -> LocatePlan:
    """一条发现 → 打开什么、停在哪。**每一步降级都如实写进 `said`。**

    会连库（页码）、会取件、会重扫表格，所以核对页把它放在后台线程上调（2026-10-04 W11）；
    `progress` 交给取件那一步画底栏那枚环。"""
    opts = ((cfg or {}).get("locate") or {})
    xls_opts = opts.get("excel") or {}
    # **跨框发现优先用 `at_where`（被查那一侧的半截）**，2026-09-16。
    # 整条 `where` 是「A　对　B」，而下面 `sheet_of` / `glass_no_of` 用的是
    # `re.search` 取**第一个**匹配——拿范本框的分表名去被查框的文件里找行，
    # 会给出一个**看着对的错行号**（实测 BL-503：算出「1-玻璃单第 28 行」，
    # 真值是「4-南立面玻璃第 5 行」，两行都真实存在）。`where` 本身一个字符不动。
    where = (str(row.get("at_where") or "")
             or str(row.get("where_text") or row.get("where") or ""))
    path, file_id, why, shown = _resolve_path(row, conn, progress)
    if not path:
        return LocatePlan(said=why or "这一条没法定位到文件。", file_id=file_id)

    kind = _kind_of(path)
    name = shown or Path(path).name
    plan = LocatePlan(kind=kind, path=path, file_id=file_id, ok=True, depth="file",
                      said=f"已打开 {name}。")

    area = _area_of(row)
    if area is not None and kind in ("image", "pdf"):
        # 两框图纸逐处比对（2026-12-14）：那一处在被查那张图上的位置是比的时候算好的，直接点亮；
        # 核对员指出来的那一块（`bll/check/agent`，同日）也走这里
        page, rect = area
        plan.rects, plan.depth = [rect], "area"
        if kind == "pdf":
            plan.page = page + 1
            plan.said = f"已打开 {name}，停在第 {page + 1} 页，点亮了这一条说的那一块。"
        else:
            plan.said = f"已打开 {name}，点亮了这一条说的那一块。"
        return plan

    if kind == "pdf":
        # 2026-10-23：新出处里写着订单号与页码（`rules.task_sheet_label`），有页码直接用；
        # 老出处（「任务单 <任务单号>」）照旧拿任务单号查 `task_sheets.page_no`；
        # 新出处没写页码时按订单号在这份文件里找这一单最前那一页。
        order_no, page = task_sheet_of(where)
        old_no = task_no_of(where)
        if page is None and old_no:
            page = page_of_task_sheet(conn, old_no, file_id)
        if page is None and order_no and not old_no:
            page = first_page_of_order(conn, order_no, file_id)
        named = bool(order_no or old_no or _TASK_RE.search(where))
        # 页上点亮哪一串：优先玻璃编号（它在页面上是逐片印着的、最好找），
        # 没有就退回订单号（页上印的任务单号以它开头，找得到）。**两样都取自出处原文，不拼不猜**（铁律 3）——
        # 找不到时预览会如实说「只停到了页」，所以这里宁可给空。
        plan.highlight = glass_no_of(where) or order_no
        if page:
            plan.page, plan.depth = page, "page"
            which = f"（生产任务单 {order_no} 在这一页）" if order_no else ""
            plan.said = f"已打开 {name} 并停在第 {page} 页{which}。页内是哪一行还标不出来。"
        else:
            # 2026-09-28 铁律 12：只说定位到哪一步、为什么停在这儿；「请自己翻一下」删
            plan.said = (f"已打开 {name}。这份 PDF 里具体在第几页定位不到"
                         f"{'（库里没记下这张生产任务单的页码）' if named else ''}。")
        return plan

    if kind == "excel":
        sheet = sheet_of(where)
        plan.sheet_name = sheet
        # 出处里直接写了行号（通用表格比对那条路）就用它，不必回头重扫
        direct = _ROW_RE.search(where)
        if direct:
            row_no, reason = int(direct.group(1)), ""
            glass_no = ""
        else:
            glass_no = glass_no_of(where)
            row_no, reason = find_row_in_xls(
                path, sheet, glass_no,
                max_rows=int(xls_opts.get("rescan_max_rows") or 5000),
                max_cols=int(xls_opts.get("rescan_max_cols") or 60))
        preview_max = int(xls_opts.get("preview_max_rows") or 500)
        if row_no and row_no > preview_max:
            plan.depth = "sheet"
            plan.said = (f"这一处在「{sheet}」的第 {row_no} 行，而内置表格只显示前 "
                         f"{preview_max} 行，跳不过去。")
            return plan
        if row_no:
            plan.row_no, plan.depth = row_no, "row"
            which = f"（编号 {glass_no}）" if glass_no else ""
            plan.said = f"已打开 {name}，停在「{sheet}」第 {row_no} 行{which}。"
        elif sheet:
            plan.depth = "sheet"
            plan.said = f"已打开 {name} 的「{sheet}」。{reason}"
        else:
            plan.said = f"已打开 {name}。{reason}"
        return plan

    if kind == "dxf":
        # 2026-09-28 起 DXF 与 DWG 一样交给电脑上的 CAD 打开（`files_open.open_in_cad`）：
        # 原先交给整理页「读图纠错」那张图把视野挪到图号上，那一页整个删了。
        # CAD 里停不到具体位置，所以只说交出去了、并把图号写出来（数据），
        # 不说「已打开」——打没打开要等 open_in_cad 回话，打不开的原因由调用方接在后面。
        no = drawing_no_of(where) or drawing_no_of(str(row.get("message") or ""))
        plan.drawing_no = no
        plan.depth = "file"
        plan.said = (f"图纸 {name} 交给 CAD 打开，这一条说的是图号 {no}。"
                     if no else f"图纸 {name} 交给 CAD 打开。")
        return plan

    if kind == "dwg":
        plan.said = f"{name} 是 DWG，只能用电脑上的 CAD 打开，定位不到具体位置。"
        return plan

    if kind == "image":
        plan.said = f"{name} 是图片或扫描件，标不出具体位置。"
        return plan

    return plan
