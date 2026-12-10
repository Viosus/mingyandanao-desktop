"""报价借核对框那一套读法读 PDF、扫描件、图片（2026-12-07）。

由来
----
用户：「有人反映报价功能里面有大量条目读不出来的情况……加强功能本身的读取功能」。拿真文件跑下来，报价读不出的大头是
**所有 PDF 和图片**（原先一律「报不了价」）：厂里合同另存的 PDF、生产任务单 PDF（ReportServer）、员工尺寸表打成的 PDF、
扫描的下单资料、聊天截图、手写单照片。核对框 2026-11-04 起就有一套「什么文件都读成逐片行」的读法
（`bll/check/from_files.read_box`：合同 PDF 读逐片、任务单 PDF、打成 PDF 的料单、Word 的表、扫描件与图片摆正之后抄字
再由程序认表、矢量图纸 PDF 上的玻璃），天天在核对页上用。**报价不另写一份**，这里只把它读出来的东西换成报价条目。

两件事
------
- `items_from_read_box(path, name)`：`read_box([path])` 一份文件 → 条目。料单行、合同上的逐片明细、任务单行照抄（出处「原件」）；
  合同只有价档、没有逐片时，一档一条、按那一档的面积报（`total_area_m2`，备注写那一档）；图纸上读出的玻璃出处「图纸」。
  **扫描件、图片抄出来的**（`BoxFile.by_model`）每一格出处写「扫描件」/「图片」——报价页那一条要人勾过才算数
  （`service.NEEDS_LOOK`，同 2026-08-27「扫描件识别结果必须人工逐项核对」；界面上不说 AI 怎么干的活，出处只写是什么原件）。
  抄出来的表程序认不出表头时，再按 `grid_items` 认一遍。
- `items_from_inbox_cache(conn, path, name)`：扫描件、图片先看**审单读过没有**——审单的读后记录按文件内容存在公司库
  （`inbox.facts_store`，键是文件的 sha256），这份内容别的单里读过，「尺寸」那几条直接拿来用（出处「审单」，要人勾），
  一个模型都不叫、一分钱不花。读过但没读出尺寸的不算（照旧往下读）。

纯 bll、零 Qt。模型只在 `read_box` 读扫描件、图片那一步（视觉抄字；开关是 check_rules.yaml 的 `visual` 段），这里不另调。
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from bll.quote_core.model import QuoteItem, Source
from bll.quote_core.num import D

FROM_TEXT = "原件"
FROM_DRAWING = "图纸"
FROM_SCAN = "扫描件"
FROM_IMAGE = "图片"
FROM_AUDIT = "审单"
GUESSED = "程序推"


def _log(msg: str) -> None:
    print(f"[quote.box_items] {msg}", file=sys.stderr, flush=True)


def _status_of(box, path: str) -> str:
    """这份文件读出来的格子出处：抄出来的写「扫描件」/「图片」，别的「原件」。"""
    for f in box.files:
        if getattr(f, "by_model", False):
            return FROM_IMAGE if str(getattr(f, "fmt", "")) == "image" else FROM_SCAN
    return FROM_TEXT


def _item(key: str, *, no="", config="", w=None, h=None, qty=None, remark="", area=None, src: Source,
          status: str) -> QuoteItem:
    width, height = D(w), D(h)
    q = None
    try:
        q = int(qty) if qty is not None and float(qty) == int(float(qty)) and int(float(qty)) > 0 else None
    except (TypeError, ValueError):
        q = None
    st: dict[str, str] = {}
    for name, present in (("glass_no", bool(no)), ("config", bool(config)), ("width", width is not None),
                          ("height", height is not None), ("qty", q is not None)):
        if present:
            st[name] = status
    total = D(area) if area is not None and q is None else None
    if total is not None and total > 0:
        st["area"] = status
    else:
        total = None
    return QuoteItem(key=key, glass_no=str(no or "").strip(), config=str(config or "").strip(), width_mm=width,
                     height_mm=height, qty=q, total_area_m2=total, remark=str(remark or "").strip(),
                     source=src, status=st)


def _size_key(it: QuoteItem) -> tuple:
    """(编号, 短边, 长边)：宽高两个方向都认。"""
    import re

    w = int(round(float(it.width_mm))) if it.width_mm is not None else None
    h = int(round(float(it.height_mm))) if it.height_mm is not None else None
    sides = sorted(v for v in (w, h) if v is not None)
    return (re.sub(r"\s+", "", it.glass_no or "").upper(), *sides)


def _fill_configs(items: list[QuoteItem], box, *, name: str, key_prefix: str, status: str) -> int:
    """料单行没有配置的，照同一张表按表头再读一遍补上（2026-12-08 真跑撞到）。

    核对框认表只把「配置 / 玻璃配置」那一列当配置（`piece_table._map_header_cell` 故意收得紧，核对页照它比），
    扫描的下单资料写在「产品名称」那一列、信义外协单拆成「种类 + 厚度」两列，读出来的行一格配置都没有、报价算不出。
    这里拿同一份文件的表交给 `grid_items` 认一遍，**同一张表**（表名一样）里编号与宽高（两个方向都认）对得上的才补：
    料单那边与表这边这个编号尺寸的行数一样，按先后一行对一行（信义外协单同一个编号同一个尺寸常有两行——一樘中空的两片，
    一片带膜系号一片不带）；行数不一样、配置又不止一种的不补（不猜）。拼出来的配置照它标「程序推」。回补了几行。"""
    from bll.quote.grid_items import items_from_grid, with_headers

    table: dict[tuple, list[QuoteItem]] = {}
    for f in box.files:
        for sheet, grid in with_headers(list(getattr(f, "grids", None) or [])):
            got, _said = items_from_grid(grid, name=name, sheet=sheet, key_prefix=f"{key_prefix}c", status=status)
            for g in got:
                if g.config and g.width_mm is not None and g.height_mm is not None:
                    table.setdefault((sheet, *_size_key(g)), []).append(g)
    if not table:
        return 0
    lacking: dict[tuple, list[QuoteItem]] = {}
    for it, sheet in _lacking_with_sheet(items, box):
        lacking.setdefault((sheet, *_size_key(it)), []).append(it)
    filled = 0
    for key, mine in lacking.items():
        theirs = table.get(key) or []
        if not theirs:
            continue
        if len(theirs) == len(mine):
            pairs = list(zip(mine, theirs))
        elif len({g.config for g in theirs}) == 1:
            pairs = [(it, theirs[0]) for it in mine]
        else:
            continue
        for it, g in pairs:
            it.config = g.config
            it.status["config"] = g.status.get("config", status)
            filled += 1
    return filled


def _lacking_with_sheet(items: list[QuoteItem], box):
    """料单行按读出的先后对回它在哪一张表（`items_from_box` 一行一条、先后与 `box.material_lists` 一样）。"""
    k = 0
    for ml in box.material_lists or []:
        for sheet in ml.sheets:
            for _ln in sheet.lines:
                if k >= len(items):
                    return
                it = items[k]
                k += 1
                if not it.config and it.width_mm is not None and it.height_mm is not None:
                    yield it, str(sheet.sheet_name or "")


def items_from_box(box, *, name: str, key_prefix: str = "B") -> tuple[list[QuoteItem], list[str]]:
    """`read_box` 读出来的一个框 → (条目, 要人看的那几句)。几样来源各算各的：料单行（含合同逐片）先，没有才用任务单行，
    都没有才用合同价档；图纸上的玻璃另算（调用方按编号并）。"""
    from bll.quote.inputs import fill_processes, process_text

    status = _status_of(box, name)
    items: list[QuoteItem] = []
    problems: list[str] = []

    def add(item: QuoteItem) -> None:
        items.append(fill_processes(item, process_text(item)))

    for ml in box.material_lists or []:
        for sheet in ml.sheets:
            last_cfg = ""
            for ln in sheet.lines:
                n = len(items) + 1
                where = (f"「{name}」{sheet.sheet_name} 第 {ln.seq} 行" if ln.seq and sheet.sheet_name
                         else f"「{name}」第 {n} 行")
                given = D(ln.piece_area_m2)
                cfg = str(ln.product_config or "").strip()
                carried = not cfg and bool(last_cfg) and (ln.width_mm is not None or ln.height_mm is not None)
                it = _item(f"{key_prefix}{n}", no=ln.glass_no, config=cfg or (last_cfg if carried else ""),
                           w=ln.width_mm, h=ln.height_mm, qty=ln.qty, remark=ln.remark,
                           src=Source("sheet", f"{name}#{key_prefix}{n}", where), status=status)
                if carried:
                    # 配置那一格是合并格（打成 PDF 的尺寸表只有每组第一行有字，2026-11-09 武清）：往下带、标「程序推」要人勾
                    it.status["config"] = GUESSED
                if cfg:
                    last_cfg = cfg
                if (it.width_mm is None or it.height_mm is None) and given is not None:
                    it.piece_area_m2 = given
                    it.status["area"] = status
                add(it)
    if items:
        _fill_configs(items, box, name=name, key_prefix=key_prefix, status=status)
    if not items:
        for ts in box.task_sheets or []:
            for ln in ts.lines:
                n = len(items) + 1
                page = f"第 {ts.page_no} 页" if ts.page_no else ""
                add(_item(f"{key_prefix}{n}", no=ln.glass_no, config=ts.product_name, w=ln.width_mm,
                          h=ln.height_mm, qty=ln.qty, remark=ln.process_req,
                          src=Source("sheet", f"{name}#{key_prefix}{n}", f"「{name}」生产任务单{page}"),
                          status=status))
    if not items:
        for c in box.contracts or []:
            for tier in c.price_rows or []:
                n = len(items) + 1
                add(_item(f"{key_prefix}{n}", config=tier.product_config, area=tier.area_m2, remark=tier.size_tier,
                          src=Source("sheet", f"{name}#{key_prefix}{n}", f"「{name}」合同价档"), status=status))
        if items:
            problems.append(f"「{name}」只有合同价档、没有逐片尺寸，按每一档的面积报。")
    if not items:
        from bll.quote.grid_items import items_from_grids

        for f in box.files:
            grids = list(getattr(f, "grids", None) or [])
            if grids:
                got, said = items_from_grids(grids, name=name, key_prefix=key_prefix, status=status)
                if got:
                    for it in got:
                        add(it)
                    problems.extend(said)
                    break
    return items, problems


def drawing_items(box, *, name: str, key_prefix: str = "BD") -> list[QuoteItem]:
    """框里图纸上程序读出的玻璃（矢量图纸 PDF、标题式编号那一种）→ 条目（出处「图纸」，要人勾）。"""
    from bll.check.box_content import drawing_pieces
    from bll.quote.inputs import fill_processes, process_text

    out: list[QuoteItem] = []
    for d in box.drawings_as_read():
        for p in drawing_pieces(d):
            n = len(out) + 1
            it = _item(f"{key_prefix}{n}", no=p.get("no"), config=p.get("config"), w=p.get("width"),
                       h=p.get("height"), qty=p.get("qty"),
                       src=Source("drawing", f"{name}#{p.get('no')}", f"图纸「{name}」编号 {p.get('no')}"),
                       status=FROM_DRAWING)
            out.append(fill_processes(it, process_text(it)))
    return out


def items_from_read_box(path, name: str = "", *, should_stop=None, key_prefix: str = "B", ctx: list | None = None
                        ) -> tuple[list[QuoteItem], list[str]]:
    """一份文件交给核对框那一套读法读 → (条目, 要人看的那几句)。不抛。
    `ctx` 给了就往里记 (料单那一类条目, 抄出来 / 读出来的字, 表)，读完一批照本厂「没标宽高的尺寸照书写先后」摆（`size_order`）。"""
    from bll import errtext
    from bll.check.from_files import read_box

    p = Path(str(path))
    shown = name or p.name
    try:
        box = read_box([str(p)], should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 读崩了说人话，不拖垮整份报价
        _log(f"读不了 {p}: {exc!r}")
        return [], [f"「{shown}」读不出来：{errtext.said(exc)}"]
    items, problems = items_from_box(box, name=shown, key_prefix=key_prefix)
    if ctx is not None:
        ctx.append((list(items), "\n".join(str(getattr(f, "text", "") or "") for f in box.files),
                    [g for f in box.files for g in (getattr(f, "grids", None) or [])]))
    if not items:
        items = drawing_items(box, name=shown, key_prefix=key_prefix + "D")
    if not items:
        note = next((str(f.note or "").strip() for f in box.files if str(f.note or "").strip()), "")
        problems.insert(0, f"「{shown}」里没读出逐片明细" + (f"：{note}" if note else "。"))
    return items, problems


# ---------------------------------------------------------------- 审单读过的（不花模型）

def file_sha256(path) -> str:
    h = hashlib.sha256()
    try:
        with open(str(path), "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def items_from_inbox_cache(conn, path, name: str = "", *, key_prefix: str = "A", ctx: list | None = None
                           ) -> tuple[list[QuoteItem], list[str]]:
    """这份文件的内容审单读过（任何一单里），就拿它读出的「尺寸」那几条。没读过 / 没读出尺寸回 ([], [])。不抛。
    `ctx` 给了就往里记 (条目, 审单抄下的原文片段, [])，读完一批照本厂「没标宽高的尺寸照书写先后」摆（`size_order`）。"""
    if conn is None:
        return [], []
    sha = file_sha256(path)
    if not sha:
        return [], []
    try:
        from bll.inbox import facts_store, products
        from bll.inbox.config import inbox_settings

        ver = int((inbox_settings() or {}).get("spec_version") or 1)
        got = facts_store.get(conn, sha, ver)
    except Exception as exc:  # noqa: BLE001 - 取不到就当没读过
        _log(f"审单记录取不到 {path}: {exc!r}")
        return [], []
    if not got or not got.get("ok"):
        return [], []
    shown = name or Path(str(path)).name
    rows = [it for it in got.get("items") or [] if isinstance(it, dict) and it.get("key") in products.PRODUCT_KEYS]
    pieces = products.from_items(rows, source=f"《{shown}》", review=True, file_name=shown)
    items, said = items_from_pieces(pieces, name=shown, key_prefix=key_prefix)
    if ctx is not None and items:
        ctx.append((list(items), pieces_text(pieces), []))
    return items, said


def pieces_text(pieces) -> str:
    """审单读到的那几行抄下来的原文片段（照书写先后摆宽高时拿它认「原文怎么写的」）。"""
    return "\n".join(str(getattr(p, "quote", "") or "") for p in pieces or [] if str(getattr(p, "quote", "") or "").strip())


def items_from_pieces(pieces, *, name: str, key_prefix: str = "A", status: str = FROM_AUDIT
                      ) -> tuple[list[QuoteItem], list[str]]:
    """审单的逐行尺寸（`inbox.products.Piece`）→ 条目。只要带宽高的那几行（只有产品名的、价档不要）。"""
    from bll.quote.inputs import fill_processes, process_text

    items: list[QuoteItem] = []
    for p in pieces or []:
        if not getattr(p, "row", False) or not p.has_size:
            continue
        n = len(items) + 1
        remark = str(getattr(p, "sides", "") or "")
        if remark:
            remark = f"各边 {remark}"
        where = str(getattr(p, "source", "") or "") or f"《{name}》"
        it = _item(f"{key_prefix}{n}", no=p.no, config=p.name, w=p.width, h=p.height,
                   qty=_qty(p.qty), remark=remark,
                   src=Source("paste", f"{name}#{key_prefix}{n}", f"审单读到的{where}第 {n} 行"), status=status)
        items.append(fill_processes(it, process_text(it)))
    return items, []


def _qty(text):
    try:
        v = float(str(text or "").strip())
    except ValueError:
        return None
    return int(v) if v == int(v) and v > 0 else None
