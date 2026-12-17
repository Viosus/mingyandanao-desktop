"""导入一份文件：识别格式 → 选解析器 → 入库 → 上云。

三个入口共用这一条路（别再各写一遍）：
- 用户把文件拖进对话（`FileDropCard`）
- （原「用户从已链接的客户文件夹里挑」那条入口 2026-09-15 删了：系统翻本机 / 共享盘目录树
  是「链接本地盘的接口」，用户拍板全部弃用；当场从电脑上选文件那条留着，走的还是本函数）
- AI 调 `import_file` 工具

`tools/import_samples.py` **保持原样不动**——`test_gold_shandong` 那套金标准
对账依赖它现在的行为，动它就是拿金标准冒险。

四条口径：

1. **认不出格式就不解析**，只登记档案并如实说（铁律 3）。
2. **扫描件与图片永远不自动解析入库**——2026-08-27 实测 qwen-vl 会把供需方认反、
   编造不存在的公司名，6 个字段最好只对 1 个（CLAUDE.md）。它们只能登记档案，
   识别结果另走「人工逐项核对」那条路。
   2026-11-21 用户拍板「导入时能读，识别后逐格核对再入库」：照旧不入库，但登记档案之后
   后台把第 1 页识别成料单表存成草稿（`bll/formats/scan_draft`），整理页打开这份文件时
   摆进逐格核对表、勾选后才入库——「识别直接入库」的路径照样一条没有。
3. **不再在本机留备份**（2026-09-15 用户「本机备份目录去掉」）：原先采纳入库的文件会复制
   一份到 `<data_root>/archive/<客户>/<项目>/<单号>/` 并回写 `archive_path`，现在只上云。
   `archive_path` 列留着不再写入；老机器上已有的 `archive/` 一份不删（老记录还指着它）。
   原文件仍然一个字节不动、绝不删。上云失败**不拦入库、但必须说出来**（导入汇总点名 + 原因，
   并叮嘱原件别删别搬）——单机没配云存储的厂照样要能导，云存储通了 `blobs.materialize`
   的补传与补传队列会把它接上。
4. **重复导入不产生重复数据**：register_file 按 (sha256, 路径) 幂等，
   save_* 按 (order_id, file_id) 覆盖重写。
5. **`customer` 参数只是「归到谁名下」的标签**（2026-09-04 接单页客户工作台）：
   选着某客户点「导入资料」时传进来，写到 files.customer。
   它**不覆盖单据里读出来的客户名**——合同里写谁就是谁（铁律 3）。
6. **知识库原件一个字都不写**（2026-11-08，`customer_overview.KB_ORIGINAL_KIND`）：导入登记的那一行一律来自
   `register_file`，它的去重本来就不认原件；这里写单据类型 / 客户 / 订单号的那几句 UPDATE 再各带一道
   「不是原件」，防的是哪天有一条路绕开 register_file 把原件那一行的编号交进来——原件被改了类型、挂了单，
   就跑到业务那一边去了。
7. **压缩包导成里面的一份份文件**（2026-11-18 用户「现在需要可以在所有功能里面读压缩包」）：`import_paths` 先把压缩包
   换成里面的文件（`bll.archive.expand_paths`，解到 `<data_root>/cache/archives/`），每一份照常判档、解析、上云、挂单；
   压缩包本身不登记（不然收件箱、核对会把同一批东西读两遍）。`import_file(parse=True)` 碰到压缩包同样拆开导
   （`_import_archive`，交回一份合起来的结果，`file_ids` 是里面每一份的编号）；`parse=False`（只登记档案：对话「让 AI 读」、
   放入已制合同、AI审单页的散件）照旧整包登记成一份——读它的时候 `content.read_content` 会拆开读。
   解不开的压缩包照旧只登记档案，原因写进那一句。
"""

from __future__ import annotations

import contextlib
import re
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from bll import errtext
from bll import readout
from bll.config import load_app_config
from bll.parsers.registry import detect_format
from bll.sources.scanner import can_auto_parse, classify_doc_kind
from bll.store import stores
from bll.store.customer_overview import KB_ORIGINAL_KIND as _KB_KIND


@dataclass
class ImportResult:
    """一次导入的结果。`ok` 只表示流程走通，不表示数据没问题。"""

    ok: bool
    file_id: int | None
    #: 给用户看的中文人话（也会回灌给 AI）
    message: str
    fmt: str = ""
    doc_kind: str = ""
    order_id: int | None = None
    parsed: bool = False
    #: 2026-09-15 起恒为空串（本机备份目录去掉，导入不再复制到 archive/）；字段留着只为兼容老调用方
    archived_to: str = ""
    #: 没上成云时的中文原因（上成了是空串）。**上云失败不拦入库，但必须说出来**
    cloud_note: str = ""
    #: 拆开导入的压缩包（2026-11-18，`_import_archive`）：里面每一份登记出来的编号（`file_id` 是第一份）与文件名
    file_ids: list | None = None
    file_names: list | None = None


def _archive_root() -> Path:
    """老备份目录 `<data_root>/archive/` 的位置。**2026-09-15 起不再往里写**（用户「本机备份目录去掉」），
    只给两处老数据维护用：改订单号时搬旧目录（`order_ops.set_order_no`）、删文件时清旧副本（`deletes`）。

    **这是唯一的一份**（2026-10-04 起 `deletes._archive_root` 转调这里），数据盘只认
    `bll.config.data_root()`；名字留着是因为十几条用例按名字换它。"""
    from bll.config import data_path

    return data_path("archive")


def _safe_dir_name(text: str) -> str:
    """把客户名/订单号变成能当目录名的字符串（中文保留，非法字符换成下划线）。"""
    bad = '<>:"/\\|?*'
    out = "".join("_" if ch in bad else ch for ch in (text or "").strip())
    out = out.strip(". ")
    return out[:80] or "未分类"


#: 客户/单号 中间缺项目名时的占位（保持三层结构一致，2026-09-06）
_NO_PROJECT = "未命名项目"


def archive_dir_for(customer: str = "", project: str = "", order_no: str = "") -> Path:
    """某一单**老备份目录**的位置 `<data_root>/archive/<客户>/<项目>/<单号>/`（不建目录、不再写入）。
    2026-09-15 起只用于按老记录搬目录 / 清副本；新导入的文件不落这里（`archive_file` 已删）。"""
    return (_archive_root() / _safe_dir_name(customer)
            / _safe_dir_name(project or _NO_PROJECT) / _safe_dir_name(order_no))


def import_paths(
    conn: sqlite3.Connection,
    paths: list[str],
    *,
    customer: str = "",
    order_id: int | None = None,
    progress=None,
) -> tuple[list[ImportResult], str, bool]:
    """导入若干文件到某一单名下。返回 (逐份结果, 中文汇总, 有没有真解析出东西)。

    `progress(已传字节, 总字节, 正在传的文件名)`（2026-09-27 用户「上传的文件如果在上传中，给一个小的
    环形的进度条说明进度」）：总字节 = 这批文件在磁盘上的大小之和，先算好；每份文件上云时把它自己的
    (已发, 总) 平移成整批的位置报出去，**每份处理完（不管传没传、成没成）再报一次「这份算完了」**——
    云上已有同键、云存储没配、文件太小一口气发完这几条路都不会逐块回调，不补这一下圈就走不到头。
    于是回调单调递增、最后一次恰是 (总, 总)。回调在**跑导入的线程上**被调，别在里面碰控件。

    2026-09-08 从 `activity/orders_activity.import_paths` 抽出来：用户要求核对页也要有
    「订单云文件夹」的导入口，两页要走**同一条路、说同一套话**——一份文件在哪个页面导入，
    落库、上云都该一模一样，界面只管拿路径和显示结果。
    单份文件的异常在这里兜住并如实转述，不让一份坏文件把整批拖黄。

    **汇总话术按文件真正落到哪一单来说**（2026-09-08 审出来的）：一份文件之前挂过别的单时照旧挂在那一单
    （`contract_order_id` 先认文件）；没给 order_id 时生产任务单按任务单号里的订单号挂单 / 建单。
    原先这里不看结果、一律说「已归到 X 名下」，等于报了个假位置。现在如实点名说清楚。
    （2026-10-23 起合同上的合同号彻底不读，合同不再按它另落一单。）
    """
    from bll.auth import limits
    from bll import archive

    limits.ensure_can_write()          # 外协人员动不了（2026-11-02）
    # 压缩包换成里面的文件（2026-11-18，文件头第 7 条）。解不开的照原样留着：下面 `import_file` 只登记它
    exp = archive.expand_paths(list(paths))
    lead = ""
    if exp.any_archive:
        paths = exp.files
        lead = exp.said
    with _archives_done():
        return _import_each(conn, paths, customer=customer, order_id=order_id, progress=progress, lead=lead)


def _import_each(conn, paths, *, customer, order_id, progress, lead: str = "") -> tuple[list[ImportResult], str, bool]:
    """`import_paths` 拆完压缩包之后的本体。`lead`：「压缩包「x」解开了 N 份」那一句，接在汇总后面。"""
    lines: list[str] = []
    results: list[ImportResult] = []
    parsed_any = False
    failed = 0
    sizes = [_size_of(p) for p in paths]
    total = sum(sizes)
    done_before = 0
    reported = [0]

    def emit(done: int, name: str) -> None:
        # 整批的进度**只往前走**：上传时真发出去的字节数可能比开头 stat 到的大（文件在这几秒里长了、
        # 或磁盘上的字节与 upload_file 读到的不一样），那时按份平移会先冒过头、这份完了又退回来
        reported[0] = max(reported[0], min(total, max(0, int(done))))
        progress(reported[0], total, name)

    for p, size in zip(paths, sizes):
        name = Path(p).name
        per_file = None
        if progress is not None:
            def per_file(sent, _file_total, _base=done_before, _name=name):
                # 一份文件自己的 (已发, 总) 平移到整批里；只往前走，不因某一块回调晚到而倒退
                emit(_base + max(0, int(sent)), _name)
        try:
            res = import_file(conn, p, parse=True, customer=customer, order_id=order_id,
                              progress=per_file)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[import] 导入异常 {p}: {exc!r}", file=sys.stderr, flush=True)
            # 2026-09-28 铁律 12：只说出错了；「请重试；若反复出现请联系管理员」是下一步，删
            lines.append(f"{name}：导入时出错了")
            failed += 1
            res = None
        done_before += size
        if progress is not None:
            emit(done_before, name)                 # 这份算完了（传没传都一样，见文件头）
        if res is None:
            continue
        results.append(res)
        lines.append(res.message)
        if not res.ok:
            failed += 1
        parsed_any = parsed_any or bool(getattr(res, "parsed", False))

    if order_id is not None:
        from bll.store.order_ops import order_said_of

        who = f"，已归到{order_said_of(conn, order_id)}名下"
    elif customer:
        who = f"，已归到「{customer}」名下"
    else:
        # 2026-09-28 铁律 12：只说原因。**不说「只登记了档案」**——上面恒按 parse=True 导入，
        # 料单照样解析入库（只是没挂单）；那半句在这里是假话
        who = "（还没打开哪一单）"
    head = f"已处理 {len(paths)} 份文件{who}"
    if failed:
        head += f"，其中 {failed} 份没成功"
    # **没上成云的要点名说**（2026-09-12）：入库成功但只存在本机，是「换台机器就看不见」的
    # 隐性失败——不说的话人以为一切正常（铁律 3）。同一个原因合并计数。
    why_counts: dict[str, int] = {}
    for r in results:
        note = str(getattr(r, "cloud_note", "") or "")
        if note:
            why_counts[note] = why_counts.get(note, 0) + 1
    if why_counts:
        n = sum(why_counts.values())
        # 2026-09-15 起本机不再留备份：记录里只有原件那一条路径，原件一动这份文件就补传不上了。
        # 2026-09-28 铁律 12：只说状态与原因（记录入库了、本机没备份、为什么没上云），
        # 「原件先别删别搬，云存储通了会自动补传」那条嘱咐删了
        head += (f"；其中 {n} 份还没上云（记录已入库，本机没留备份）："
                 + "；".join(f"{why}（{k} 份）" for why, k in
                             sorted(why_counts.items(), key=lambda kv: -kv[1])))
    said = head + "。" + (lead + " " if lead else "") + " ".join(lines)
    return results, said + elsewhere_note(conn, results, order_id) + _project_note(conn, results, order_id), parsed_any


def _project_note(conn, results, order_id) -> str:
    """导进来的那几单对得上恰好一个项目文件夹就挂上（2026-12-13，`bll/projects/link.after_import`：新挂直接做、
    对上几个不猜照实说、没有项目一条语句都不多发）；回挂上 / 没挂上的那几句（空串 = 没有要说的）。永不抛。"""
    try:
        from bll.projects.link import after_import

        oids = landed_orders(results) or ([int(order_id)] if order_id is not None else [])
        said = [s for s in (after_import(conn, oid) for oid in oids) if s]
    except Exception as exc:  # noqa: BLE001 - 挂不上项目不拦导入，原因进日志
        import sys

        print(f"[import] 认项目出错: {exc!r}", file=sys.stderr, flush=True)
        return ""
    return (" " + " ".join(said)) if said else ""


def _size_of(path) -> int:
    """文件在磁盘上多大；不存在 / 读不了按 0 算（导入那一步会自己说「找不到文件」）。"""
    try:
        return max(0, int(Path(path).stat().st_size))
    except OSError:
        return 0


def landed_orders(results: list[ImportResult]) -> list[int]:
    """这批文件真正落到了哪几单（去重、保序）。见 import_paths。"""
    out: list[int] = []
    for r in results:
        oid = getattr(r, "order_id", None)
        if oid is not None and int(oid) not in out:
            out.append(int(oid))
    return out


def elsewhere_note(conn, results: list[ImportResult], order_id: int | None) -> str:
    """有文件没落在调用方指定的那一单时的说明。都落对了返回空串。"""
    if order_id is None:
        return ""
    others = [oid for oid in landed_orders(results) if oid != int(order_id)]
    if not others:
        return ""
    from bll.store.order_ops import order_said_of

    bits = [order_said_of(conn, oid) for oid in others]
    # 2026-10-15 用户：界面上不留提醒（铁律 12 延伸）——落到了哪一单是结果，照说
    return "　其中有单据落到了另外的单上：" + "、".join(bits) + "。"


def import_file(
    conn: sqlite3.Connection,
    path: str | Path,
    *,
    parse: bool = True,
    order_id: int | None = None,
    customer: str = "",
    progress=None,
) -> ImportResult:
    """导入一份文件。`parse=False` 即「只登记档案」。

    `customer`：归到哪个客户名下（接单页选着客户导入时传；见文件头口径 5）。
    `progress(已发字节, 总字节)`：只交给上云那一步（`blobs.upload_file`），解析不报进度。
    """
    from bll.auth import limits

    limits.ensure_can_write()          # 外协人员动不了（2026-11-02）
    src = Path(path)
    if not src.is_file():
        return ImportResult(False, None, f"找不到文件：{src}")
    customer = (customer or "").strip()
    if parse:
        from bll import archive

        if archive.kind_of(src):
            # 压缩包拆开导（文件头第 7 条）。`import_paths` 已经拆过的这一趟里，还剩下的压缩包是解不开的、
            # 或包里套得太深的：只登记，不再拆（不然包里套包的那种一层层解下去没个头）
            if _archives_already_done():
                res = _register_only(conn, src, "archive", classify_doc_kind(src.name), order_id, None,
                                     asked_to_parse=False, customer=customer, progress=progress)
                res.message = f"{src.name}：压缩包解不开，已只登记档案。"
                return res
            return _import_archive(conn, src, order_id=order_id, customer=customer, progress=progress)
    # 资料源链接 2026-09-15 撤掉之后，`import_file` 的 `source_id` 形参一处都没人传过，
    # 2026-10-04 随 D6 删了。下面那几个内部函数仍收这个位置参数（测试按位置调它们），
    # 一律交 None——与删之前每一次真实导入写进 `files.source_id` 的值相同。
    source_id = None

    # 按内容判（`registry.detect_format` 2026-10-04 起是 sniff 上面的换名适配：PDF 交给 pdfium，
    # 几毫秒到几十毫秒；DXF 认组码结构，不再靠 `.dxf` 后缀补丁）
    fmt = detect_format(src)
    if fmt in ("text", "csv"):
        # 老判据对纯文本与 CSV 一律判 unknown，库里 files.kind 与导入回执一直按 unknown 写着；
        # 判据换了，导入这一侧的口径不变（核对框与对话卡片那边才用得上这两个名字）
        fmt = "unknown"
    doc_kind = classify_doc_kind(src.name)

    # 总包订单包的《玻璃提料单》也印成 PDF（2026-12）：文字版、画满表格线判成矢量图纸的那种都有。这一轮只认类型、
    # 只登记档案，不读明细——PDF 版的格子切法还没在真文件上实测，不硬造（铁律 3）。判据看第 1 页的字
    # （`_pdf_is_wl_takeoff`），不看文件名：2026-12-12 拿 49 份真提料单 PDF 量过，31 份文件名写的是「…玻璃提料.pdf」
    # （没有「单」字），原先要文件名带「提料单」才认，这 31 份按老词表登记成了料单。说辞与「从文件读出来的信息」
    # 面板共用一份（`readout.skip_reason`）。
    if fmt in ("pdf_text", "pdf_vector") and _pdf_is_wl_takeoff(src):
        res = _register_only(conn, src, fmt, "glass_takeoff", order_id, source_id,
                             asked_to_parse=False, customer=customer, progress=progress)
        if parse:
            res.message = f"{src.name}：{readout.skip_reason(fmt, doc_kind='glass_takeoff')}"
        if res.file_id is not None:
            # 同一份文件从前（认得它之前）照文件名记成料单、读进过库的：那几行与读数快照拿掉、状态记成只登记（2026-12-12 复核，
            # 同重解析 `reparse.retag_pdf_takeoff`；新登记的一行什么都拿不到，照样无害）
            from bll.sources.reparse import retag_pdf_takeoff

            dropped = retag_pdf_takeoff(conn, res.file_id, fmt)
            conn.commit()
            if dropped:
                res.message += f"　这份文件从前当成别的单据读进库的 {dropped} 份内容已经拿掉。"
        return res

    if not parse and fmt in ("xls", "xlsx"):
        # 只登记档案也按内容认总包订单包的表头 / 提料单（2026-12-12 复核）：原先只有 PDF 版在上面按内容认，同一份单据的 Excel 版
        # 照文件名记成料单（名字带「提料」），审单只跟着这两种单据问的几项（`only_with_docs`）在 Excel 版上就问不到。
        # 散件审单、对话里「让 AI 读」、「放进云文件夹」都走这条路（不解析）。这两种单据没有业务表，读它只写这一行的快照
        # （收件箱取证、补单反查都读它），所以照样读成快照（`_import_wl_quietly`），与「解析入库」那条路出来的一样
        wl_kind = _wl_kind_of(src, _wl_name_hint(src.name), fmt)
        if wl_kind:
            return _import_wl_quietly(conn, src, fmt, order_id, source_id, kind=wl_kind,
                                      customer=customer, progress=progress)

    if not parse or not can_auto_parse(fmt):
        res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                             asked_to_parse=parse, customer=customer, progress=progress)
        if parse and fmt in _SCAN_FMTS and res.file_id is not None:
            res = _with_scan_draft(conn, src, fmt, res)
        return res

    try:
        if fmt == "xlsx":
            # ERP 导出的客户资料表（2026-09-05 用户第 4 条）：按表头认，不按文件名
            from bll.sources.customers_xlsx import sniff_customer_workbook

            if sniff_customer_workbook(src):
                return _import_customers(conn, src, fmt, source_id, progress=progress)
        if fmt in ("xls", "xlsx"):
            # 总包订单包的表头 / 提料单（2026-12）：内容表头判据在 `_wl_kind_of`，
            # 必须先于合同 / 料单判——提料单文件名按老词表会分到 material_list（「提料」），
            # 拿它当料单解就产出一堆假数据（铁律 3）。按内容开表（`fmt`，云端取回的文件可能没有后缀）。
            wl_kind = _wl_kind_of(src, _wl_name_hint(src.name), fmt)
            if wl_kind:
                doc_kind = wl_kind     # 解析器读不成时，下面只登记的那几条照内容认出的类型记（不照文件名记成料单）
                return _import_wl_doc(conn, src, fmt, order_id, source_id, kind=wl_kind,
                                      customer=customer, progress=progress)
            unread: list[str] = []
            sniffed, parsed = _sniff_xls(src, doc_kind, all_fees=True, conn=conn, fmt=fmt, said=unread)
            if sniffed == "contract":
                return _import_contract(conn, src, fmt, source_id, contract=parsed,
                                        order_id=order_id, progress=progress)
            if sniffed == "material_list":
                return _import_material(conn, src, fmt, order_id, source_id, ml=parsed,
                                        customer=customer, progress=progress)
            # 两个解析器都读不出东西 → 如实说读不出，绝不硬塞给某个解析器
            res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                                 asked_to_parse=False, customer=customer, progress=progress)
            reason = f"（{unread[0].rstrip('。')}）" if unread else ""
            res.message = (f"{src.name}：这份表格里既没读出合同价档、也没读出料单明细{reason}，"
                           f"已只登记档案。")
            return res
        if fmt == "pdf_text":
            # **只有文字版 PDF 交给合同 / 任务单解析器**（2026-10-04 W09）。原先这里还收
            # 「文件名像任务单」的别的格式；矢量图纸 PDF、扫描件上描过线的 PDF（pdf_vector /
            # pdf_scan_marked）在 auto_parse 里没有，走不到这里，只登记档案（说辞见 readout.skip_reason）。
            # 画满表格线、首页却是任务单 / 合同抬头的 PDF，判档时已改判成 pdf_text（registry.legacy_kind）。
            # 合同也会打印成 PDF（`26.8.17金昌达合同带料钢均质夹胶.pdf`）。原先这里
            # 不分青红皂白全丢给生产任务单解析器，结果合同被存成**一张 0 明细行的空壳
            # 任务单**——库里凭空多一张不存在的任务单，合同一个字段都没进去，
            # 比读不出更糟（2026-09-07 用户报「合同和料单的功能没有正常的运作」时查到）。
            # 判据看单据自己的抬头，不看文件名（文件名不可靠，见 _sniff_xls 文件头）。
            from bll.parsers.pdf_contract import is_contract_pdf, is_task_sheet_pdf, parse_contract_pdf, read_other

            if fmt == "pdf_text" and is_contract_pdf(src):
                return _import_contract(conn, src, fmt, source_id,
                                        contract=parse_contract_pdf(src, all_fees=True),
                                        order_id=order_id, progress=progress)
            # 自家版式认不出、又不是生产任务单的（别家的合同模板、Word 大合同打的）：照原样摆格子交模型认（用户 2026-12-17
            # 「自家格式照版式读，别家的交模型」；原先一律当任务单）。认出是合同才照合同入库，不然照旧往下
            if not is_task_sheet_pdf(src):
                other, _ml = read_other(src, all_fees=True)
                if other is not None:
                    return _import_contract(conn, src, fmt, source_id, contract=other,
                                            order_id=order_id, progress=progress)
            # 玻璃提料单的 PDF 版在上面已经认过（`_pdf_is_wl_takeoff`），走不到这里
            return _import_task_sheets(conn, src, fmt, doc_kind, order_id, source_id,
                                       customer=customer, progress=progress)
        if fmt in ("docx", "doc"):
            # docx 此前是死胡同：配置说 auto_parse.docx=true、按文件名判成料单，
            # 却没有任何分支处理它，最后吐一句没头没尾的「已登记档案（没有解析内容）」
            # （2026-08-30 实测）。现在如实分两种：读得出文字就登记全文供检索，
            # 但**明说表格结构读不出来**；这不是解析失败，是能力边界。
            # 老版 .doc 2026-10-25 起同一条路（`auto_parse.doc` 开着才走到这里，老机器那份 yaml 没有这一格）。
            return _import_docx(conn, src, doc_kind, order_id, source_id,
                                customer=customer, progress=progress, fmt=fmt)
    except ValueError as exc:
        # 解析器说不认识这份文件：如实转述，仍把档案登记上
        res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                             asked_to_parse=False, customer=customer, progress=progress)
        res.message = f"解析不了这份文件（{errtext.said(exc)}），已只登记档案。"
        return res
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[import] {src.name} 解析异常: {exc!r}", file=sys.stderr, flush=True)
        res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                             asked_to_parse=False, customer=customer, progress=progress)
        res.message = "解析这份文件时出错了，已只登记档案。"
        return res

    return _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                          asked_to_parse=parse, customer=customer, progress=progress)


# ---------------------------------------------------------------- 压缩包（2026-11-18，文件头第 7 条）

#: 这条线程上正在一趟「已经拆过压缩包」的导入里（`import_paths` / `_import_archive`）：剩下的压缩包只登记
_ARCHIVES = threading.local()


@contextmanager
def _archives_done():
    depth = int(getattr(_ARCHIVES, "depth", 0) or 0)
    _ARCHIVES.depth = depth + 1
    try:
        yield
    finally:
        _ARCHIVES.depth = depth


def _archives_already_done() -> bool:
    return int(getattr(_ARCHIVES, "depth", 0) or 0) > 0


def _import_archive(conn, src: Path, *, order_id, customer: str, progress=None) -> ImportResult:
    """一个压缩包拆开、里面每一份照常导入（解析、上云、挂单），交回一份合起来的结果。

    `progress(已发, 总)` 的「总」是里面那几份加起来多大（不是压缩包本身多大），只往前走。
    解不开的整包只登记档案，原因写进那一句。"""
    from bll import archive

    exp = archive.expand_paths([src])
    if not exp.unpacked:
        res = _register_only(conn, src, "archive", classify_doc_kind(src.name), order_id, None,
                             asked_to_parse=False, customer=customer, progress=progress)
        res.message = f"{exp.said.rstrip('。') or src.name + '：压缩包解不开'}，已只登记档案。"
        return res
    sizes = [_size_of(p) for p in exp.files]
    total = max(1, sum(sizes))
    results: list[ImportResult] = []
    names: list[str] = []
    lines: list[str] = []
    done = 0
    with _archives_done():
        for member, size in zip(exp.files, sizes):
            per = None
            if progress is not None:
                def per(sent, _member_total, _base=done):
                    progress(min(total, _base + max(0, int(sent))), total)
            try:
                res = import_file(conn, member, parse=True, order_id=order_id, customer=customer, progress=per)
            except Exception as exc:  # noqa: BLE001 - 一份坏文件不拖黄整包；细节进日志
                import sys

                print(f"[import] 压缩包里的 {member} 导入异常: {exc!r}", file=sys.stderr, flush=True)
                lines.append(f"{Path(member).name}：导入时出错了")
                res = None
            done += size
            if progress is not None:
                progress(min(total, done), total)
            if res is not None:
                results.append(res)
                names.append(Path(member).name)
                lines.append(res.message)
    ok = [r for r in results if r.ok]
    first = ok[0] if ok else (results[0] if results else None)
    return ImportResult(
        bool(ok), first.file_id if first else None, (exp.said + " " + " ".join(lines)).strip(),
        fmt="archive", doc_kind=first.doc_kind if first else "",
        order_id=first.order_id if first else order_id,
        parsed=any(r.parsed for r in results),
        cloud_note=next((r.cloud_note for r in results if r.cloud_note), ""),
        file_ids=[r.file_id for r in results if r.ok and r.file_id is not None],
        file_names=[n for r, n in zip(results, names) if r.ok and r.file_id is not None])


# ---------------------------------------------------------------- 判这是什么单据

def _sniff_xls(src: Path, name_hint: str, *, all_fees: bool = False, with_unsized: bool = False, model: bool = True,
               conn=None, fmt: str = "", said: list | None = None) -> tuple[str, object]:
    """看**内容**判一份 xls 是合同还是料单。返回 (类型, 已解析对象)。

    为什么不能只看文件名（2026-08-28 踩过）：真实样例里那份加工承揽合同叫
    `26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls`——**名字里一个「合同」都没有**，
    按名字分类会判成 unknown，再被兜底路由当成料单解析。把合同当料单解，产出的
    就是一堆假数据，正是铁律 3 要挡的事。

    现在的口径：文件名只决定**先试哪个解析器**（省一次解析），**结论一律由内容定**。
    两个都读不出实质内容就返回 ("", None)，由调用方如实说读不出，绝不硬塞。

    `all_fees`（2026-11-24）：附加计费照新认法读（`bll/parsers/extra_rows`：不带「共计」的整笔运费、木箱…），
    导入、重解析与核对框读文件这么传；判合同还是料单看的价档、供方、逐片行两种读法一样。

    料单一律经 `bll/formats/column_map`（2026-12-15，导入、重解析、核对框三处同一份）：固定版式照列位读，客户的表头照记下的读、
    没记过的问一次模型（`model=False` 时不问：`tools/reparse_files.py`）；同一种表头记在 `conn` 那个库里、随调用方那一笔落库
    （不给 `conn` 它自己开一条、自己提交）。读出来了没过自检的照样交回，没过的那一句进 `warnings`；想问模型没问成又没读出的，
    原因（`Reading.told`：没问成模型的原因、宽高全是没算好值的公式格……）放进 `said`。
    `with_unsized`：核对框连宽高空着的行也收（`column_map.read_material` 同名参数）。
    `fmt`：调用方按内容判出来的 xls / xlsx（云端取回的文件可能没有后缀）。
    """
    from bll.formats import column_map
    from bll.parsers.xls_contract import parse_contract

    order = ["contract", "material_list"]
    if name_hint == "material_list":
        order.reverse()

    for kind in order:
        try:
            if kind == "contract":
                # `model=False`（批量重解析）合同那一读也不问模型（认表、认行都在 `column_map` 里）
                with contextlib.nullcontext() if model else column_map.without_model():
                    c = parse_contract(src, all_fees=all_fees, conn=conn)
                # 合同号 2026-10-23 起不读：认合同靠价档或「供方」那一格
                if c.price_rows or (c.supplier or "").strip():
                    return "contract", c
            else:
                got = column_map.read_material(src, conn=conn, fmt=fmt, all_fees=all_fees, with_unsized=with_unsized,
                                               model=model)
                if got.ml is not None and any(s.lines for s in got.ml.sheets):
                    if got.problem and not got.fixed:
                        got.ml.warnings.append(got.problem if got.problem.endswith("。") else got.problem + "。")
                    return "material_list", got.ml
                if got.told and said is not None:
                    said.append(got.told)
        except ValueError:
            continue        # 这个解析器不认，换下一个
    return "", None


# ---------------------------------------------------------------- 总包订单包（2026-12）

#: 文件名关键词 → 先试哪个解析器（只省一次解析；结论一律由内容定，见 `_wl_kind_of`）。
#: 词表与 config/sources.yaml 的 doc_kinds 同一族（铁律 4）：这两条是总包订单包专属，
#: 「表头」这种词并进全局词表会让别家文件名带这两字的文件也被标上，先只放代码
#: （同 `scanner._FALLBACK` 那份兜底的口径；哪一轮并进 sources 那份再删这里）。
_WL_NAME_HINTS = (("procure_plan", ("表头", "批次采购计划")),
                  ("glass_takeoff", ("提料单",)))


def _wl_name_hint(name: str) -> str:
    """文件名带不带总包订单包的关键词。只决定先试哪个解析器，不决定结论（铁律 3）。"""
    for kind, words in _WL_NAME_HINTS:
        for word in words:
            if word in name:
                return kind
    return ""


def _wl_kind_of(src: Path, name_hint: str = "", fmt: str = "") -> str:
    """看**内容**判一份表格是不是总包订单包的《批次材料采购计划表》（表头）/《玻璃提料单》。

    判据就是两个解析器自己认表头的那一份：`procure_plan._find_header`（材料名称+规格型号+使用位置）、
    `glass_takeoff._find_header`（玻璃编号+发运地）——这里只借表头判据定「是哪一种」，值照旧由解析器读；
    `name_hint` 只决定先看哪种表头（同 `_sniff_xls` 的口径：文件名只省一次解析，结论由内容定）。
    认不出、打不开都回空串，交给下面原有的合同 / 料单判据，不猜（铁律 3）。
    `fmt` = 调用方按内容判过的 xls / xlsx（不给就由 `procure_plan._open` 自己看魔数）：2026-12-12 之前按后缀挑读法，
    云端取回的没有后缀的 xls 交给 openpyxl 当场打不开，判成「不是」，落到料单那条路上。
    """
    from bll.parsers.glass_takeoff import _find_header as _takeoff_header  # noqa: PLC2701 - 判据只此一份
    from bll.parsers.procure_plan import _find_header as _plan_header, _open  # noqa: PLC2701

    order = ["procure_plan", "glass_takeoff"]
    if name_hint == "glass_takeoff":
        order.reverse()
    try:
        sheets, close = _open(str(src), fmt)
    except Exception:  # noqa: BLE001 - 打不开照旧走合同 / 料单判据，别让识别层抛
        return ""
    try:
        for _name, sheet in sheets:
            for kind in order:
                if kind == "procure_plan":
                    if _plan_header(sheet) is not None:
                        return "procure_plan"
                elif _takeoff_header(sheet) is not None:
                    return "glass_takeoff"
    except Exception:  # noqa: BLE001 - 认不出照不是
        return ""
    finally:
        close()
    return ""


def _pdf_is_wl_takeoff(src: Path) -> bool:
    """PDF 第 1 页是不是《玻璃提料单》（2026-12，总包订单包）：抬头写着「玻璃提料单」，表头写着「玻璃编号」「发运地」
    （同 `glass_takeoff._find_header` 认表头的那两个词；2026-12-12 起不再要文件名带「提料单」，见 `import_file`）。

    只抽第 1 页文字（pdfium，几毫秒到几十毫秒；取字与 registry 同一份 `_pdf_text_pages`）；
    读不出回 False（保守：照旧走任务单那条路）。写成「玻 璃 提 料 单」带空格的也认。
    """
    try:
        from bll.formats.content import _pdf_text_pages  # noqa: PLC2701 - 同 registry 用同一份取字

        pages, _total, _why = _pdf_text_pages(src, 1)
        head = re.sub(r"\s+", "", pages[0][1] if pages else "")
        return all(word in head for word in ("玻璃提料单", "玻璃编号", "发运地"))
    except Exception:  # noqa: BLE001 - 读不出照不是
        return False


def _wl_what(kind: str, parsed) -> str:
    """入库成功时给人看的那半句（导入与重解析共用）。"""
    if kind == "procure_plan":
        return (f"《批次材料采购计划表》，表格编号 {parsed.form_no or '未提供'}"
                f"，计划到货时间 {parsed.arrival_date or '未提供'}")
    counts: dict[str, int] = {}
    for ln in getattr(parsed, "lines", []) or []:
        if getattr(ln, "dispatch", ""):
            counts[ln.dispatch] = counts.get(ln.dispatch, 0) + 1
    bits = f"玻璃提料单 {len(parsed.lines)} 行明细"
    if counts:
        bits += "，发运地 " + "、".join(f"{k} {v}" for k, v in counts.items())   # 照单子上先出现的先后
    return bits


def _wl_snapshot(kind: str, parsed) -> dict:
    """表头 / 提料单的 `files.parsed_json` 快照（形状同 readout 那三份：{"kind", "fields"}）。

    bll/readout.py 还没有这两种单据的快照函数（那里只收合同 / 料单 / 任务单），先在这里拼：
    fields 的键与解析器字段同名，readout._LABELS 没登记的键在面板上先原样摆（中文名册待补）。
    提料单的逐行明细放在 fields 外面（面板与收件箱只读 fields，同 readout.contract_snapshot 的 fees 一段）。

    与收件箱检查项（config/inbox.example.yaml）的对应：arrival_date 喂 "plan_arrival_date"
    （计划到货时间）、各行的 dispatch（没有逐行时取 fields 里那一串）喂 "dispatch_site"（发运地）——零模型取证在
    bll/inbox/evidence.py collect()；lines 里的 product_config 喂 "config_in_contract"（玻璃配置在合同范围）
    只有 AI 读文件那一半照 hints 答，零模型不替它判。这三项只在这一单有对应单据时才问（`only_with_docs`）。
    fields 里的 dispatch 照单子上先出现的先后排（2026-12-12 前按字母排，收件箱摆出来的先后跟单子对不上）。
    """
    if kind == "procure_plan":
        fields = {
            "form_no": parsed.form_no or None,
            "project_name": parsed.project_name or None,
            "delivery_address": parsed.delivery_address or None,
            "receiver": parsed.receiver or None,
            "receiver_phone": parsed.receiver_phone or None,
            "supplier": parsed.supplier or None,
            "supplier_contact": parsed.supplier_contact or None,
            "supplier_phone": parsed.supplier_phone or None,
            "material_name": parsed.material_name or None,
            "spec_text": parsed.spec_text or None,
            "total_demand": parsed.total_demand,
            "cum_supplied": parsed.cum_supplied,
            "plan_qty": parsed.plan_qty,
            "unit_price": parsed.unit_price,
            "amount": parsed.amount,
            "requirements": parsed.requirements or None,
            "arrival_date": parsed.arrival_date or None,
            "note": parsed.note or None,
            "usage_position": parsed.usage_position or None,
            "warnings": list(parsed.warnings) or None,
        }
        return {"kind": kind, "fields": fields}
    lines = [{key: getattr(ln, key) for key in (
        "seq", "glass_no", "drawing_no", "width_mm", "height_mm", "qty_theory",
        "qty_spare", "qty_total", "product_config", "u_qty_per", "u_total",
        "u_len_mm", "piece_area_m2", "total_area_m2", "dispatch", "remark")}
        for ln in parsed.lines]
    fields = {
        "project_name": parsed.project_name or None,
        "takeoff_no": parsed.takeoff_no or None,
        "application": parsed.application or None,
        "page_info": parsed.page_info or None,
        "line_count": len(lines),
        "total_qty": parsed.total_qty,
        "total_area_m2": parsed.total_area_m2,
        "dispatch": list(dict.fromkeys(ln.dispatch for ln in parsed.lines if ln.dispatch)) or None,
        "warnings": list(parsed.warnings) or None,
    }
    # 技术要求逐条（2026-12-13 项目文件夹：「所有钢化玻璃需均质处理」这种整批的话只写在这里，算附加计费要看）。
    # 同 lines 放在 fields 外面：面板只摆 fields，没登记中文名的键会原样摆出来
    return {"kind": kind, "fields": fields, "lines": lines, "tech_notes": list(parsed.tech_notes or [])}


#: 导入时只登记档案、但后台识别成料单草稿的那几档（2026-11-21，见 `_with_scan_draft`）
_SCAN_FMTS = ("pdf_scan", "pdf_scan_marked", "image")


def _with_scan_draft(conn, src: Path, fmt: str, res: ImportResult) -> ImportResult:
    """扫描件 / 图片照旧只登记档案，但后台把第 1 页识别成料单表存成草稿（`bll/formats/scan_draft`，
    2026-11-21 用户拍板「导入时能读，识别后逐格核对再入库」）。识别不出、模型用不了：照原话，不改。"""
    if conn is None:            # 草稿要写库，没有连接就当这条没开（老测试按 None 调 import_paths）
        return res
    try:
        from bll.formats import scan_draft

        table, _said = scan_draft.recognize(src, conn=conn, fmt=fmt)
    except Exception as exc:  # noqa: BLE001 - 识别失败不拦登记；细节进日志
        import sys

        print(f"[import] {src.name} 识别扫描件失败: {exc!r}", file=sys.stderr, flush=True)
        return res
    if table is None or not table.detail_rows:
        return res
    try:
        scan_draft.save(conn, res.file_id, table, order_id=res.order_id)
    except Exception as exc:  # noqa: BLE001 - 草稿存不下照旧只登记
        import sys

        print(f"[import] {src.name} 存识别草稿失败: {exc!r}", file=sys.stderr, flush=True)
        return res
    n = len(table.detail_rows)
    bad = len(table.problem_rows)
    res.message = (f"{src.name}：已登记档案，读出 {n} 行料单存进草稿"
                   + (f"，其中 {bad} 行自检有疑问" if bad else "") + "。")
    return res


# ---------------------------------------------------------------- 各类型

def _register_only(conn, src: Path, fmt: str, doc_kind: str,
                   order_id, source_id, *, asked_to_parse: bool,
                   customer: str = "", progress=None) -> ImportResult:
    fid = stores.register_file(
        conn, src_path=src, kind=fmt, order_id=order_id,
        parse_status="registered")
    _tag_file(conn, fid, doc_kind=doc_kind, source_id=source_id, src=src,
              customer=customer)
    cloud_note = _upload_and_log(conn, fid, src, _customer_of(conn, order_id) or customer,
                                 progress=progress)
    conn.commit()

    if asked_to_parse and not can_auto_parse(fmt):
        # 说辞与「从文件读出来的信息」面板共用一份（bll/readout.skip_reason），
        # 免得同一件事导入时一个说法、核对时另一个说法
        why = readout.skip_reason(fmt)
    else:
        why = "已登记档案（没有解析内容）。"

    return ImportResult(True, fid, f"{src.name}：{why}", fmt=fmt, doc_kind=doc_kind,
                        order_id=order_id, parsed=False, cloud_note=cloud_note)


def _import_customers(conn, src: Path, fmt: str, source_id, *, progress=None) -> ImportResult:
    """入库一份 ERP 客户资料表：客户档案逐条 upsert，文件本身登记为 customer_list（不归档到某客户）。"""
    from bll.sources.customers_xlsx import import_customer_workbook

    fid = stores.register_file(conn, src_path=src, kind="customer_xlsx", parse_status="parsed")
    _tag_file(conn, fid, doc_kind="customer_list", source_id=source_id, src=src)
    result = import_customer_workbook(conn, src)
    # 客户清单也要上云（2026-09-12 补）：它不归档到某个客户目录，于是一直没走 `_archive`，
    # 也就从来没上过云——别的机器和 AI 只能看见一条指向本机路径的记录。
    cloud_note = _upload_to_cloud(conn, fid, progress=progress)
    conn.commit()
    return ImportResult(True, fid, f"{src.name}：{result['message']}", fmt=fmt,
                        doc_kind="customer_list", order_id=None, parsed=True,
                        cloud_note=cloud_note)


def contract_order_id(conn, src: Path, contract, order_id: int | None) -> tuple[int, str]:
    """这份合同该挂哪一单。返回 (order_id, 给用户的中文说明；没什么可说的就是空串)。

    **认文件 → 认眼前那一单 → 才另立一单**（2026-09-08 用户拍板，2026-10-23 起是唯一的路）：
    这份文件（按内容 sha256）之前挂过哪一单就还挂那一单（重导幂等）；没挂过就用调用方给的那一单
    （资源页打开的文件夹、对话里选的那一单）；都没有才另立一单——**订单号空着**（没有 JX 号就是没有，
    不再补 LS 临时号），并如实说已另立一单。

    2026-10-23 之前**有合同号时按合同号找单 / 建单**（口径 5，挡「甲客户的单上挂着乙客户的合同」）；
    用户「只用订单号」之后合同上的号彻底不读，那一支删了。
    """
    reuse = stores.order_of_file(conn, src)      # 这份文件之前就挂在这一单：重导幂等
    if reuse is None and order_id is not None:
        reuse = int(order_id)                    # 用界面锁定的那一单
    if reuse is not None:
        # 复用已有单时也要把合同上的日期补进去（只补空格）——合同表单的「签订日期 / 交期」取的是 order.*
        stores.backfill_order(conn, reuse, customer=contract.customer,
                              project_name=contract.project_name,
                              order_date=contract.order_date,
                              delivery_date=contract.delivery_date)
        return reuse, ""
    oid = stores.insert_order(
        conn, customer=contract.customer,
        project_name=contract.project_name, order_date=contract.order_date,
        delivery_date=contract.delivery_date)
    # 单是程序自己另立的，不说清楚人就找不到它落在哪
    return oid, "　这份合同没有挂到哪一单，已另立一单（订单号未提供）。"


def _import_contract(conn, src: Path, fmt: str, source_id, *, contract,
                     order_id: int | None = None, progress=None) -> ImportResult:
    """入库一份合同。`contract` 是分流时已经解析好的对象（不重复解析）。挂哪一单见 `contract_order_id`。"""
    # 订货/交货时间也要回填到 orders：合同表单的「签订日期 / 交期」取的是 order.*，
    # 只存进 contracts 那两格就永远是「未提供」（2026-09-08 用户报的第一个根因）。已有值不覆盖。
    order_id, no_no_note = contract_order_id(conn, src, contract, order_id)
    kind = "contract_pdf" if fmt.startswith("pdf") else "contract_xls"
    fid = stores.register_file(conn, src_path=src, kind=kind, order_id=order_id)
    # 合同里写谁就归谁名下——不用调用方传的 customer（口径 5）
    _tag_file(conn, fid, doc_kind="contract", source_id=source_id, src=src,
              customer=contract.customer)
    stores.save_contract(conn, contract, order_id=order_id, file_id=fid)
    _link_customer(conn, contract.customer)
    lines = save_contract_pieces(conn, src, fmt, order_id, fid)
    # 读出来的原值留一份快照：contracts 表没有列的字段（提货方式、条款原文）靠它才不丢，
    # 「从文件读出来的信息」面板也读它（bll/readout.py 文件头）
    readout.save_readout(conn, fid, readout.contract_snapshot(contract, piece_lines=lines))
    cloud_note = _upload_and_log(conn, fid, src, contract.customer, progress=progress)
    conn.commit()

    piece_note = f"，另存逐片明细 {lines} 行" if lines else ""
    return ImportResult(
        True, fid,
        f"{src.name}：已入库合同，"
        f"客户 {contract.customer or '未提供'}，价档 {len(contract.price_rows)} 行"
        f"{piece_note}。{no_no_note}",
        fmt=fmt, doc_kind="contract", order_id=order_id, parsed=True, cloud_note=cloud_note)


def save_contract_pieces(conn, src: Path, fmt: str, order_id, file_id) -> int:
    """合同表体是**逐片明细**时，把明细另存成料单，挂同一份文件。返回存了几行。

    2026-09-07 补：真实签回的合同有两种表体——大合同那种尺寸档（「6米以内具体尺寸见料单」），
    和一行一片玻璃的逐片明细。后者这两单（米兰之窗、金昌达）客户**只给了合同一份文件**，
    明细就写在合同里；合同那条路把它并成配置行进价表，明细本身要是不落库，
    核对与提料单就没料可用。故同一份文件既存合同也存料单，共用一个 file_id、不重复归档。

    尺寸档合同读不出逐片明细（rows 为空），这里就什么都不做，行为与从前一致。
    Excel 经 `column_map`（2026-12-15）：表头记过的照读，没记过的问一次模型、记下来（第三笔，用户「没见过的也问」）；
    合同那一读刚问过的这里不再花钱（同一份提示词这个进程里只问一次）。
    """
    try:
        if fmt.startswith("pdf"):
            from bll.parsers.pdf_contract import parse_material_list_pdf, read_other

            ml = parse_material_list_pdf(src)
            if not any(s.lines for s in ml.sheets):
                _c, ml = read_other(src)      # 别家的合同 PDF（2026-12-17）：照原样摆格子认出来的逐片
        else:
            from bll.formats import column_map

            ml = column_map.read_material(src, conn=conn, fmt=fmt).ml
    except Exception:  # noqa: BLE001 - 合同已经入库，明细读不出不该把整次导入拖黄
        return 0
    if ml is None:
        return 0
    n = sum(len(s.lines) for s in ml.sheets)
    if not n:
        return 0
    stores.save_material_list(conn, ml, order_id=order_id, file_id=file_id)
    return n


def _import_material(conn, src: Path, fmt: str, order_id, source_id, *,
                     ml, customer: str = "", progress=None) -> ImportResult:
    """入库一份料单。`ml` 是 _sniff_xls 已经解析好的对象（不重复解析）。"""
    fid = stores.register_file(conn, src_path=src, kind="material_xls", order_id=order_id)
    _tag_file(conn, fid, doc_kind="material_list", source_id=source_id, src=src,
              customer=customer)
    stores.save_material_list(conn, ml, order_id=order_id, file_id=fid)
    readout.save_readout(conn, fid, readout.material_snapshot(ml))
    n = sum(len(s.lines) for s in ml.sheets)
    cloud_note = _upload_and_log(conn, fid, src, _customer_of(conn, order_id) or customer,
                                 progress=progress)
    conn.commit()

    price_note = "带单价" if ml.has_price else "无单价（下车间版）"
    # 解析器的 `warnings`（如公式格没缓存值导致数字读成空）**必须带给用户**——
    # 报「已入库」却不说数字缺了，等于把失真藏起来（铁律 3，2026-08-30）。
    # 2026-10-15 用户「检查所有页面上的提醒文字，全删」：开头那个「注意：」标签删了，读成空的事实照说
    warn_note = ("　" + "；".join(ml.warnings)) if ml.warnings else ""
    return ImportResult(
        True, fid,
        f"{src.name}：已入库料单，{len(ml.sheets)} 张分表共 {n} 行，{price_note}。"
        f"{warn_note}",
        fmt=fmt, doc_kind="material_list", order_id=order_id, parsed=True, cloud_note=cloud_note)


def _import_wl_quietly(conn, src: Path, fmt: str, order_id, source_id, *, kind: str,
                       customer: str = "", progress=None) -> ImportResult:
    """只登记档案那条路上按内容认出的表头 / 提料单（2026-12-12 复核）：照样读成快照入库（`_import_wl_doc`）；
    读不成就照认出的类型只登记（不照文件名记成料单），原因只进日志——这条路本来就只说登记了。"""
    try:
        return _import_wl_doc(conn, src, fmt, order_id, source_id, kind=kind, customer=customer, progress=progress)
    except Exception as exc:  # noqa: BLE001 - 读不成只是少一份快照，登记照旧
        import sys

        print(f"[import] {src.name} 认出是{'批次采购计划表' if kind == 'procure_plan' else '玻璃提料单'}，"
              f"读快照出错: {exc!r}", file=sys.stderr, flush=True)
        return _register_only(conn, src, fmt, kind, order_id, source_id, asked_to_parse=False,
                              customer=customer, progress=progress)


def _import_wl_doc(conn, src: Path, fmt: str, order_id, source_id, *, kind: str,
                   customer: str = "", progress=None) -> ImportResult:
    """入库一份总包订单包的《批次材料采购计划表》/《玻璃提料单》（2026-12）。

    ProcurePlan / GlassTakeoff 还没有业务表（未入契约名册），这一轮只落 files 行 +
    `files.parsed_json` 快照（照 xls_material / pdf_task_sheet 调用方的写法落 parsed_json）；
    「从文件读出来的信息」面板与收件箱后续要读的就是那份快照。表头在 `_wl_kind_of` 已认过，
    解析器读不出的格照旧留空、如实写进 warnings（铁律 3）。

    2026-12-12：按内容开表（`fmt` 交给解析器）；同一份文件从前（认得这两种单据之前）被当成料单 / 合同 /
    任务单读进库的那几行一并拿掉（`reparse.drop_misread`）——提料单文件名带「提料」，老版本把它当料单解，
    再导一次只换了类型与快照，那份假料单还挂在这一单上、照样进核对与报价。
    """
    from bll.sources.reparse import drop_misread

    doc_kind = kind
    if kind == "procure_plan":
        from bll.parsers.procure_plan import parse_procure_plan

        parsed = parse_procure_plan(str(src), fmt)
        file_kind = "procure_plan_xls"
    else:
        from bll.parsers.glass_takeoff import parse_glass_takeoff

        parsed = parse_glass_takeoff(str(src), fmt)
        file_kind = "glass_takeoff_xls"
    fid = stores.register_file(conn, src_path=src, kind=file_kind, order_id=order_id)
    dropped = drop_misread(conn, fid)
    conn.execute("UPDATE files SET kind = ?, parse_status = 'parsed' WHERE id = ?", (file_kind, fid))
    _tag_file(conn, fid, doc_kind=doc_kind, source_id=source_id, src=src,
              customer=customer)
    readout.save_readout(conn, fid, _wl_snapshot(kind, parsed))
    cloud_note = _upload_and_log(conn, fid, src, _customer_of(conn, order_id) or customer,
                                 progress=progress)
    conn.commit()
    warn_note = ("　" + "；".join(parsed.warnings)) if parsed.warnings else ""
    drop_note = f"　这份文件从前当成别的单据读进库的 {dropped} 份内容已经拿掉。" if dropped else ""
    return ImportResult(
        True, fid,
        f"{src.name}：已入库{_wl_what(kind, parsed)}。{warn_note}{drop_note}",
        fmt=fmt, doc_kind=doc_kind, order_id=order_id, parsed=True, cloud_note=cloud_note)


def _import_task_sheets(conn, src: Path, fmt: str, doc_kind: str,
                        order_id, source_id, *, customer: str = "",
                        progress=None) -> ImportResult:
    from bll.parsers.pdf_task_sheet import SEMI_SAID, finished_only, parse_task_sheets

    # 半成品单片明细（A片 / B片）不当成品任务单存（2026-12-07，见 pdf_task_sheet 文件头）
    parsed, semi = finished_only(parse_task_sheets(src))
    if semi and not parsed:
        res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                             asked_to_parse=False, customer=customer, progress=progress)
        res.message = f"{src.name}：这份是{SEMI_SAID}，已只登记档案。"
        return res
    # **既没有任务单号、也没有一行明细的页不存**（2026-10-04 W09，复核后收窄）：解析器每页出一张，
    # 原先抬头认出来就存，于是一份价目表 PDF 一次存出 32 张 0 行的空壳任务单（32 页一个任务单号
    # 都没有）。**带任务单号的页一张都不丢**，哪怕没有明细：真实多页任务单的「加工要求 / 备注」
    # 与送货地址常常只印在最后一页，那一页正是 0 行明细（ReportServer.pdf 里 JX260814015.1
    # 第 207 页、JX260817010.1 第 237 页……），丢了它这一单的备注就整段没了。
    sheets = [ts for ts in parsed
              if getattr(ts, "lines", None) or str(getattr(ts, "task_no", "") or "").strip()]
    dropped = len(parsed) - len(sheets)
    if not sheets:
        res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                             asked_to_parse=False, customer=customer, progress=progress)
        res.message = f"{src.name}：这份 PDF 里没读出生产任务单，已只登记档案。"
        return res

    fid = stores.register_file(conn, src_path=src, kind="task_sheet_pdf", order_id=order_id)
    _tag_file(conn, fid, doc_kind="task_sheet", source_id=source_id, src=src,
              customer=customer)
    # 按订单号挂单（2026-09-05 拍板：JX 号只采用不生成；2026-10-23 起它是唯一的号）：没指定哪一单时，
    # 每张任务单按「任务单号去掉 .n 后缀」认出订单号，库里有就挂上、没有就按 LKD 来源建单。
    adopted: set[int] = set()
    created = 0
    adopt = _adopt_enabled() and order_id is None
    for ts in sheets:
        oid = order_id
        if adopt:
            oid, was_new = adopt_order_for_sheet(conn, ts)
            created += int(was_new)
            if oid is not None:
                adopted.add(oid)
        stores.save_task_sheet(conn, ts, order_id=oid, file_id=fid)
    fill_note = _fill_order_no_from_sheets(conn, order_id, sheets) if order_id is not None else ""
    readout.save_readout(conn, fid, readout.task_sheet_snapshot(sheets))
    file_order = order_id if order_id is not None else (next(iter(adopted)) if len(adopted) == 1 else None)
    if file_order is not None and order_id is None:
        conn.execute("UPDATE files SET order_id = ? WHERE id = ? AND (doc_kind IS NULL OR doc_kind <> ?)",
                     (file_order, fid, _KB_KIND))
    cloud_note = _upload_and_log(conn, fid, src, _customer_of(conn, file_order) or customer,
                                 progress=progress)
    conn.commit()

    # 备注在这里才真正「接住」（用户反馈第 19、1 条）：拆槽位回填 + 给话术库播种。
    # 以前这两步只有 CLI 调过，所以 remark_slots_json 是死列、话术库是空表。
    remarks_note = _backfill_remarks(conn)

    adopt_note = ""
    if adopted:
        adopt_note = f"按订单号归到 {len(adopted)} 单（新建 {created} 单）。"
    empty_note = f"另有 {dropped} 页没有订单号也没有明细，没有存。" if dropped else ""
    if semi:
        empty_note += f"另有 {semi} 页是{SEMI_SAID}。"
    return ImportResult(
        True, fid,
        f"{src.name}：已入库生产任务单 {len(sheets)} 张。{empty_note}{adopt_note}{fill_note}{remarks_note}",
        fmt=fmt, doc_kind="task_sheet", order_id=file_order, parsed=True, cloud_note=cloud_note)


def _adopt_enabled() -> bool:
    """config/app.yaml 的 order_no.adopt_from_task_sheets（缺省 true）。"""
    try:
        rule = load_app_config().get("order_no") or {}
        return bool(rule.get("adopt_from_task_sheets", True))
    except Exception:  # noqa: BLE001
        return True


def sheet_order_no(ts) -> str:
    """一张生产任务单的订单号：任务单号 JX260801001.1 去掉 `.n` → JX260801001；不是订单号形态回空串。"""
    from bll.store.order_ops import is_order_no, normalize_order_no

    base = normalize_order_no(getattr(ts, "task_no", "") or "")
    return base if is_order_no(base) else ""


def _some_nos(nos: list[str], keep: int = 3) -> str:
    """几个订单号摆进一句话：多了只列前几个、后面写共几个（380 页的任务单一份就有两百多个号）。"""
    if len(nos) <= keep:
        return "、".join(nos)
    return f"{'、'.join(nos[:keep])} 等，共 {len(nos)} 个"


def _fill_order_no_from_sheets(conn, order_id, sheets) -> str:
    """任务单导进了**指定的那一单**：那一单还没有订单号、这批任务单又只认出一个订单号，就填上（2026-10-23）。
    返回给人看的一句；什么都没做回空串。已经有号而和任务单上的不一样时照实说一句。"""
    from bll.store.order_ops import fill_order_no, find_order, order_numbers

    nos = list(dict.fromkeys(n for n in (sheet_order_no(ts) for ts in sheets) if n))
    if not nos:
        return ""
    # 这一单记着的全部号（2026-12-12 一个文件夹几个 JX 号）：任务单上的号是这个文件夹另记的那几个之一也算一样
    have = order_numbers(conn, order_id)
    if have:
        others = [n for n in nos if n not in have]
        return f"任务单上的订单号是 {_some_nos(others)}，与这一单的 {'、'.join(have)} 不一样。" if others else ""
    if len(nos) > 1:
        return f"任务单上有几个订单号（{_some_nos(nos)}），这一单的订单号没有填。"
    got = fill_order_no(conn, int(order_id), nos[0], note="导入生产任务单时照任务单上印的号填的")
    if got:
        conn.commit()
        return f"这一单的订单号已填上 {got}。"
    if find_order(conn, nos[0]) is not None:
        return f"任务单上的订单号 {nos[0]} 已经在另一单上了，这一单的订单号没有填。"
    return ""


def adopt_order_for_sheet(conn, ts) -> tuple[int | None, bool]:
    """任务单 JX260801001.1 → 订单号 JX260801001：库里有就挂上，没有就按 LKD 来源建单。
    不是订单号形态的任务单号不采用。返回 (order_id | None, 是否新建)。"""
    from bll.store.order_ops import adopt_order

    base = sheet_order_no(ts)
    if not base:
        return None, False
    oid, created = adopt_order(conn, base, customer=getattr(ts, "customer", ""),
                               project_name=getattr(ts, "project_name", ""),
                               order_date=getattr(ts, "order_date", ""),
                               source="lkd", external_ref="task_sheet")
    return oid, created


def _backfill_remarks(conn) -> str:
    """备注槽位回填（话术库播种 2026-10-08 随话术库撤了）。出错不许拖垮导入本身——档案已经入库了。"""
    from bll.remarks.backfill import backfill_all

    try:
        return backfill_all(conn)
    except Exception as exc:  # noqa: BLE001 - 任务单已经入库并提交了；回填出任何错都不许把导入拖黄（W09）
        import sys

        print(f"[import] 备注回填失败: {exc!r}", file=sys.stderr, flush=True)
        try:
            conn.rollback()          # 回填写了一半的不留着（任务单那部分早已提交）
        except Exception:  # noqa: BLE001
            pass
        return "（备注槽位这一步没跑成。）"


def _import_docx(conn, src: Path, doc_kind: str, order_id, source_id, *,
                 customer: str = "", progress=None, fmt: str = "docx") -> ImportResult:
    try:
        if fmt == "doc":
            from bll.parsers.doc_io import doc_full_text

            text = doc_full_text(src)
        else:
            from bll.parsers.docx_io import docx_full_text

            text = docx_full_text(src)
    except Exception:  # noqa: BLE001 - 读不了按普通登记走
        text = ""
    res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                         asked_to_parse=False, customer=customer, progress=progress)
    if text.strip():
        # 2026-09-28 铁律 12：只说登记了什么、明细为什么没入库；「请让对方给 Excel 版」删
        res.message = (f"{src.name}：已登记档案并读出 {len(text)} 字文字。"
                       "Word 里的表格结构还认不出料单的列，明细没有入库。")
    else:
        res.message = (f"{src.name}：已登记档案，但这份 Word 里没读出文字"
                       "（可能整页是图片）。")
    return res


# ---------------------------------------------------------------- 小工具

def _tag_file(conn, file_id: int, *, doc_kind: str, source_id, src: Path,
              customer: str = "") -> None:
    """补上 doc_kind / source_id / mtime / size（增量扫描与阶段判定都要用）。

    `customer` 非空才写——重复导入同一份文件时不把已有的客户标签抹成空串。
    """
    try:
        stat = src.stat()
        mtime, size = stat.st_mtime, stat.st_size
    except OSError:
        mtime, size = None, None
    # 知识库原件那一行不改（见文件头第 6 条）
    conn.execute(
        "UPDATE files SET doc_kind = ?, source_id = ?, mtime = ?, size_bytes = ?"
        " WHERE id = ? AND (doc_kind IS NULL OR doc_kind <> ?)",
        (doc_kind, source_id, mtime, size, file_id, _KB_KIND))
    customer = (customer or "").strip()
    if customer:
        conn.execute("UPDATE files SET customer = ? WHERE id = ? AND (doc_kind IS NULL OR doc_kind <> ?)",
                     (customer, file_id, _KB_KIND))


def _upload_and_log(conn, file_id: int, src: Path, customer: str, progress=None) -> str:
    """上云 + 记一笔变更日志。返回没上成云的中文原因（上成了是空串）。

    **2026-09-15 起不再在本机留备份**（用户「本机备份目录去掉」）：在此之前这里还会把原件
    复制进 `<data_root>/archive/<客户>/<项目>/<单号>/` 并回写 `archive_path`（`archive_on_import`
    可关）。云端为真之后那份备份只剩遗留问题——换机器看不见、换号后目录对不上、
    「打开所在文件夹」一族按它下假结论。现在记录里只有 `src_path` 与 `oss_key` 两条线。

    上云失败**不拦流程**：单机没配云存储的厂照样要能导入，`oss_key` 留空、日后补传；
    但**原因要带回去**，由 `import_paths` 汇总时点名说并叮嘱原件别删别搬（铁律 3）。
    """
    cloud_note = _upload_to_cloud(conn, file_id, progress=progress)
    # 变更日志（2026-09-07）：导入记一笔，挂在所属单号下；写失败不抛
    try:
        from bll.store import changelog

        row = conn.execute("SELECT order_id FROM files WHERE id = ?", (file_id,)).fetchone()
        changelog.record(conn, action="import_file", entity_kind="file", entity_id=file_id,
                         order_id=(row["order_id"] if row is not None else None),
                         new=Path(src).name, note=f"归到「{customer or '未分类'}」", commit=False)
    except Exception:  # noqa: BLE001
        pass
    return cloud_note


def _upload_to_cloud(conn, file_id: int, progress=None) -> str:
    """把这份文件传到 OSS（2026-09-06 所有文件上云）。

    返回**没上成的中文原因**（上成了返回空串）。失败绝不抛、不拦入库，
    但也绝不闷声——2026-09-12 起原因会跟着导入汇总说给人听。
    `progress` 只在给了的时候才往下传（几处用例把 `upload_file` 换成了不认这个参数的假件）。
    """
    try:
        from bll.store import blobs

        if progress is None:
            ok, said = blobs.upload_file(conn, file_id)
        else:
            ok, said = blobs.upload_file(conn, file_id, progress=progress)
        return "" if ok else said
    except Exception as exc:  # noqa: BLE001 - 上云是锦上添花，任何异常都不该拦住入库
        import sys

        print(f"[import] 文件 {file_id} 上云失败（已入库，可重传）: {exc!r}",
              file=sys.stderr, flush=True)
        return "上云时出错了，文件已入库"


def _link_customer(conn, customer: str) -> None:
    """合同里的客户名顺手建档（客户维度原先是空的）。"""
    if not (customer or "").strip():
        return
    try:
        from bll.sources.store import upsert_customer

        upsert_customer(conn, customer.strip())
    except Exception:  # noqa: BLE001 - 建档失败不该拦住入库
        pass


def _customer_of(conn, order_id) -> str:
    if not order_id:
        return ""
    row = conn.execute("SELECT customer FROM orders WHERE id = ?", (order_id,)).fetchone()
    return (row["customer"] if row else "") or ""


def order_no_of(conn, order_id) -> str:
    """这一单的订单号（没有返回空串，调用方显示「未提供」）。判据只有一处：`order_ops.order_no_of`。"""
    from bll.store.order_ops import order_no_of as _of

    return _of(conn, order_id)
