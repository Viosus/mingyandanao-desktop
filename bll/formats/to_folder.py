"""整理页「放进云文件夹」（2026-11-02 用户：「给整理功能增加一个功能：把所有放进文件框的文件都打包放进一个云文件夹
或者创建一个新云文件夹再把东西放进去」）。电脑版 `activity/format_activity.py` 与网页版整理页（`web/server/routers/format.py`）
同一份；页上的字在 `bll/widgets/format_text.py`。零 Qt、不开连接、不碰界面——写库的一律在调用方给的连接上、后台线程里跑。

「云文件夹」= 资源页的订单文件夹（= 一单）。「要转的文件」框里的**全部**文件放进去；框底下「临时信息」那段字不是文件，
不放（它本来就不存库、不上传，2026-10-05 拍板）。分几种：

1. **本机文件**（从电脑上选的、拖进来的、粘贴的截图）：走 `importer.import_paths(order_id=那一单)`——与资源页把文件拖进
   文件夹、眼睛「新建订单文件夹」小窗同一条路：登记、上云、能解析的照常解析（料单、合同、任务单），落到了哪一单、
   哪几份没上成云，汇总那句由它说。框里勾了哪几张 Excel 表照样只读那几张（`sheet_pick.only`，同眼睛那块面板）。
2. **库里的文件**（资源页拖来的、「从这一单的文件里选」取回来的，框里记着它的编号）：**不按取回来的那份缓存再导一遍**
   （缓存按内容命名，再导一遍名字是一串哈希，库里也只会命中原来那一行），按编号看它现在在哪儿（五路并集，
   `customer_overview.file_orders`，与资源页列文件夹同一份清单）：
   - 本来就在这个文件夹里 → 不动，数一声；
   - 没在任何文件夹里（明言AI「让 AI 读」登记的这类散件）→ `order_ops.bind_files` 归到这一单（连带它解析出来的
     料单 / 合同 / 任务单，更改记录照记）；
   - **在别的文件夹里 → 不挪**，点名哪几份：一份文件在库里只有一行、只能归一单，挪过来那边就没了；一份任务单 PDF
     可能连着几十单，`bind_files` 会把它解析出来的任务单全拽过来。挪不挪由人在资源页「归到订单」自己定；
   - 库里已经没有了（删了）→ 点名，不放。
3. **新建文件夹**走 `order_ops.create_order`（客户必填、订单号可以空着、查重、只看标过「信息收集完全」的账号不能建，
   都在它里面）；建不成整趟不做，一份文件都不放。
4. **已有的那一单**：库里要真有、这个账号要看得见（`limits.can_see`），不然一份都不放。

返回 `Packed`：成没成、那一句结果、那一单的上下文（形状同整理页 `order_context`）。整理页拿它钉成这一页的当前单
（之后「存进本单」也存进这一单）。

**知识库原件不放进订单文件夹**（2026-11-08，`customer_overview.kb_original_ids`）：框里那一份要是知识库里的原件，
先剔掉再数（不新建、不挂单、不算进「本来就在 / 没在任何文件夹里」），照实说哪几份没放；剔完一份都不剩就整趟不做
（不新建一单、不说「已放进…」）。

**「转出来的文件」存进指定云文件夹**（同日用户：「同时也需要有直接把制作好的合同/订单/其他格式添加进指定云文件夹的功能」）：
`put_products_into_folder`。挑一单 / 新建一单与上面同一段（`_target`）；产物**不走导入**（导入会把转出来的合同当客户合同再解析一遍、
多出一份合同记录），走 `stores.register_export`、按每一份**它自己**的单据类型登记（同「存进本单」：converted / drawing_sheets 这些码
不改写成 export，交付阶段数的是 export）。`register_file` 命中已有那一行时**只补空着的 order_id**——这一份早先存进过别的单时库里照旧
留在那一单，所以登记完再看它落在哪一单：落在别处的点名「没有挪」，不报成「已存进」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

#: 一句 SQL 里 IN 最多带几个编号（Win7 那套 SQLite 上限 999）
_CHUNK = 900


def can_new_folder(ident=None) -> bool:
    """「新建文件夹」那一项 / 那颗键摆不摆：岗位用得了「新建订单」（`orders.new`）、又不是只看标过「信息收集完全」的账号
    （他建出来的单是「信息收集中」，自己看不见；`order_ops.create_order` 那道闸照旧在）。整理页「放进云文件夹」「存进云文件夹」、
    首页「收入文件夹」同一份（电脑版；网页版给 `ident`）。"""
    from bll.auth import features, limits

    return features.allowed("orders.new", ident) and not limits.confirmed_only(ident)


@dataclass
class BoxFile:
    """框里的一份：路径（库里的文件是取回来的那份，不拿它导入）、给人看的名字、库里的编号（本机文件是 None）。"""

    path: str
    name: str = ""
    file_id: int | None = None

    def shown(self) -> str:
        return str(self.name or Path(str(self.path)).name)


@dataclass
class Made:
    """「转出来的文件」里的一份：本机路径、单据类型（转换那一刻登记的码，照它存）、给人看的名字。"""

    path: str
    doc_kind: str = "export"
    name: str = ""

    def shown(self) -> str:
        return str(self.name or Path(str(self.path)).name)


@dataclass
class Packed:
    """放了一趟：成没成（那一单在不在、建没建成）、那一句结果、那一单的上下文、各种文件各几份。"""

    ok: bool
    said: str
    order: dict | None = None
    created: bool = False
    attached: int = 0
    already: int = 0
    elsewhere: list = field(default_factory=list)
    missing: list = field(default_factory=list)


def _dedupe(files) -> list[BoxFile]:
    """同一份放了两次只放一次：库里的按编号认，本机的按路径认（正反斜杠、大小写不分）。"""
    seen: set = set()
    out: list[BoxFile] = []
    for f in files or ():
        if f is None or not (f.path or f.file_id is not None):
            continue
        if f.file_id is not None:
            key = ("id", int(f.file_id))
        else:
            key = ("path", str(Path(str(f.path))).lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    return out


def kb_not_put_said(names) -> str:
    """框里有知识库原件、没有放进订单文件夹时那一句（2026-11-08，结果，不指路；样子同 `to_folder_missing`）。"""
    names = [str(n) for n in names]
    return f"{len(names)} 份是知识库里的原件，没有放进去：{'、'.join(names)}。"


def _drop_kb_originals(conn, files: list[BoxFile]) -> tuple[list[BoxFile], list[str]]:
    """剔掉框里的知识库原件（只看带库编号的那几份）：(剩下的, 剔掉的那几份的名字)。"""
    ids = [int(f.file_id) for f in files if f.file_id is not None]
    if not ids:
        return files, []
    from bll.store.customer_overview import kb_original_ids

    kb = kb_original_ids(conn, ids)
    if not kb:
        return files, []
    kept = [f for f in files if f.file_id is None or int(f.file_id) not in kb]
    dropped = [f.shown() for f in files if f.file_id is not None and int(f.file_id) in kb]
    return kept, dropped


def _order_row(conn, oid: int) -> dict | None:
    row = conn.execute("SELECT id, order_no, customer, project_name, status FROM orders WHERE id = ?",
                       (int(oid),)).fetchone()
    return dict(row) if row is not None else None


def context_of(row: dict) -> dict:
    """那一单的上下文（同整理页 `order_context` 的形状：order_id / order_no / customer / project）。"""
    return {"order_id": int(row["id"]), "order_no": str(row.get("order_no") or ""),
            "customer": str(row.get("customer") or ""), "project": str(row.get("project_name") or "")}


def _present_ids(conn, ids: list[int]) -> set[int]:
    found: set[int] = set()
    for start in range(0, len(ids), _CHUNK):
        chunk = ids[start:start + _CHUNK]
        holes = ",".join("?" * len(chunk))
        found.update(int(r["id"]) for r in conn.execute(f"SELECT id FROM files WHERE id IN ({holes})", chunk))
    return found


def _target(conn, *, order_id: int | None, new_order: dict | None):
    """放进哪一单：`new_order` 给了就新建（`create_order`），否则认 `order_id`（库里要真有、这个账号要看得见）。
    成了交回 (那一单的行, 开头那一句「已新建一单…」或空串, 是不是新建的)；不成交回一个 ok=False 的 `Packed`（原因在 said）。"""
    from bll import errtext
    from bll.widgets import format_text as ft

    head = ""
    created = False
    if new_order is not None:
        from bll.store.order_ops import create_order

        got = dict(new_order)
        try:
            oid, no = create_order(conn, customer=str(got.get("customer") or ""),
                                   order_no=str(got.get("order_no") or ""),
                                   project_name=str(got.get("project_name") or ""),
                                   order_date=str(got.get("order_date") or ""),
                                   delivery_date=str(got.get("delivery_date") or ""))
        except ValueError as exc:
            return Packed(False, ft.to_folder_not_created(errtext.said(exc)))
        created = True
        head = ft.folder_created(no)
    elif order_id is None:
        return Packed(False, ft.TO_FOLDER_NO_TARGET)
    else:
        oid = int(order_id)

    row = _order_row(conn, oid)
    if row is None:
        return Packed(False, ft.TO_FOLDER_GONE)
    if not created:
        from bll.auth import limits

        if not limits.can_see(conn, row):
            return Packed(False, limits.hidden_said() + "，没有放进去。")
    return row, head, created


def put_into_folder(conn, files, *, order_id: int | None = None, new_order: dict | None = None,
                    sheets: dict | None = None, progress=None) -> Packed:
    """把框里这几份放进一个云文件夹：`order_id` = 已有的那一单；`new_order` = 新建一单的那几格
    （customer / order_no / project_name / order_date / delivery_date，给了它就不看 order_id）。

    `progress(已传字节, 总字节, 正在传的文件名)` 只交给本机文件上云那一步（同 `import_paths`）。
    """
    from bll.widgets import format_text as ft

    files = _dedupe(files)
    if not files:
        return Packed(False, ft.TO_FOLDER_NOTHING)
    files, kb_names = _drop_kb_originals(conn, files)
    if not files:
        return Packed(False, kb_not_put_said(kb_names))

    got = _target(conn, order_id=order_id, new_order=new_order)
    if isinstance(got, Packed):
        return got
    row, head, created = got
    oid = int(row["id"])

    lines: list[str] = []
    if kb_names:
        lines.append(kb_not_put_said(kb_names))
    local = [f for f in files if f.file_id is None]
    lib = [f for f in files if f.file_id is not None]

    if local:
        from bll.formats import sheet_pick
        from bll.sources import importer

        fn = importer.import_paths            # 调用那一刻才取，用例 monkeypatch 得进来
        with sheet_pick.only(dict(sheets or {})):
            _results, summary, _parsed = fn(conn, [str(f.path) for f in local],
                                            customer=str(row.get("customer") or ""), order_id=oid,
                                            progress=progress)
        if summary:
            lines.append(str(summary))

    attached = already = 0
    elsewhere: list[str] = []
    missing: list[str] = []
    if lib:
        from bll.store import customer_overview, order_ops

        ids = sorted({int(f.file_id) for f in lib})
        present = _present_ids(conn, ids)
        where = customer_overview.file_orders(conn, ids)
        to_bind: list[int] = []
        for f in lib:
            fid = int(f.file_id)
            if fid not in present:
                missing.append(f.shown())
                continue
            orders = where.get(fid) or set()
            if oid in orders:
                already += 1
            elif not orders:
                to_bind.append(fid)
            else:
                elsewhere.append(f.shown())
        if to_bind:
            lines.append(order_ops.bind_files(conn, oid, to_bind))
            attached = len(to_bind)
        if already:
            lines.append(ft.to_folder_already(already))
        if elsewhere:
            lines.append(ft.to_folder_elsewhere(elsewhere))
        if missing:
            lines.append(ft.to_folder_missing(missing))

    said = head + " ".join(x for x in lines if x)
    return Packed(True, said or ft.to_folder_done(context_of(row)), order=context_of(row), created=created,
                  attached=attached, already=already, elsewhere=elsewhere, missing=missing)


def put_products_into_folder(conn, products, *, order_id: int | None = None, new_order: dict | None = None,
                             progress=None) -> Packed:
    """把「转出来的文件」里选中的几份存进一个云文件夹（`order_id` = 已有的那一单；`new_order` = 新建一单的那几格）。

    每一份按它自己的单据类型走 `stores.register_export`（登记 + 上云，同「存进本单」），登记完看它落在哪一单（见文件头末节）。
    `progress(已传字节, 总字节, 正在传的文件名)`：几份的字节进度按文件大小平移成一枚圈（同「存进本单」那一段）。
    """
    from bll.store import stores
    from bll.store.order_ops import order_said_of
    from bll.widgets import format_text as ft

    seen: set = set()
    todo: list[Made] = []
    for m in products or ():
        if m is None or not m.path:
            continue
        key = str(Path(str(m.path))).lower()
        if key in seen:
            continue
        seen.add(key)
        todo.append(m)
    if not todo:
        return Packed(False, ft.NO_PRODUCT_PICKED)

    got = _target(conn, order_id=order_id, new_order=new_order)
    if isinstance(got, Packed):
        return got
    row, head, created = got
    oid = int(row["id"])

    sizes = []
    for m in todo:
        try:
            sizes.append(int(Path(str(m.path)).stat().st_size))
        except OSError:
            sizes.append(0)
    total = sum(sizes)
    done_before = 0
    ok = 0
    failed: list[str] = []
    elsewhere: list[str] = []
    fn = stores.register_export                  # 调用那一刻才取，用例 monkeypatch 得进来
    for m, size in zip(todo, sizes):
        kwargs = {"order_id": oid, "doc_kind": str(m.doc_kind or "export")}
        if progress is not None:
            def shifted(sent, _one_total=0, *_a, base=done_before, who=m.shown()):
                progress(min(total, base + max(0, int(sent or 0))), total, who)

            kwargs["progress"] = shifted
        fid = fn(conn, str(m.path), **kwargs)
        if fid is None:
            failed.append(m.shown())
        else:
            landed = conn.execute("SELECT order_id FROM files WHERE id = ?", (int(fid),)).fetchone()
            if landed is not None and landed["order_id"] is not None and int(landed["order_id"]) == oid:
                ok += 1
            else:
                elsewhere.append(m.shown())
        done_before += size
        if progress is not None and total:
            progress(done_before, total, m.shown())  # 这份算完了（传没传都一样，圈别卡在半路）
    conn.commit()
    said = head + ft.products_saved(ok, order_said_of(conn, oid), failed, elsewhere)
    return Packed(True, said, order=context_of(row), created=created, attached=ok, elsewhere=elsewhere,
                  missing=failed)
