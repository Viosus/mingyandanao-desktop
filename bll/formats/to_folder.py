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

**「转出来的文件」存进云文件夹**（同日用户：「同时也需要有直接把制作好的合同/订单/其他格式添加进指定云文件夹的功能」）：
`_put_products`（2026-11-23 起只经 `put_all_into_folder` 走：整理页两颗并成一颗「存进文件夹」，电脑版、网页版同一条；
原先单独的 `put_products_into_folder` 删了）。挑一单 / 新建一单与上面同一段（`_target`）；产物**不走导入**（导入会把转出来的合同当客户合同再解析一遍、
多出一份合同记录），走 `stores.register_export`、按每一份**它自己**的单据类型登记（同「存进本单」：converted / drawing_sheets 这些码
不改写成 export，交付阶段数的是 export）。`register_file` 命中已有那一行时**只补空着的 order_id**——这一份早先存进过别的单时库里照旧
留在那一单，所以登记完再看它落在哪一单：落在别处的点名「没有挪」，不报成「已存进」。

**新建那一扇预填客户与交货日期**（2026-11-23 用户：「在整理功能中，如果已经在转格式的时候填写过客户信息和交期，
就自动在此界面中新建文件夹的操作中填写」）：`new_folder_prefill`。来源是「转出来的文件」每一份上记着的
**真印出去的那一份**（`render_plan` 挂回的 `final_data / final_values`，含人在缺漏确认窗里补的；电脑版 `_product_rows[i]["erp"]`、
网页版 `Product.erp`，同「录入 ERP…」那一份）。看哪几份：这一趟要存的那几份转出来的单据（2026-11-23 两颗并成一颗之后
就是页面上的全部；原先分「框里的文件对应的那几份」`prefill_for_box` 与「选中的那几份」两头）。
口径：只带客户（需方）与交货日期两格；**几份说法不一样的那一格空着**（不替人挑）；交货日期认得出日子才写成 YYYY-MM-DD
（那一格只收日期，`create_order` 也只收这一种），写着一句约定的空着；只是预填，人照样能改，建单那道闸照旧在 `create_order`。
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


#: 新建那一扇从转出来的单据里带哪几格（键同 `create_order` 的形参与 `FormResult.data`）
PREFILL_KEYS = ("customer", "delivery_date")


def _prefill_value(key: str, form: dict) -> str:
    """一份转出来的单据上这一格写的什么：先看 `data` 再看 `values`（同 `erp_entry.draft_from_form`）；交货日期换成 YYYY-MM-DD，认不出回空。"""
    raw = ""
    for part in ("data", "values"):
        got = form.get(part) if isinstance(form, dict) else None
        if isinstance(got, dict) and str(got.get(key) or "").strip():
            raw = str(got.get(key)).strip()
            break
    if key == "delivery_date" and raw:
        from bll import dates

        return dates.iso(dates.parse(raw))
    return raw


def _same_key(value: str) -> str:
    """比两份说的是不是同一个：NFKC、去空白（全角半角、多一个空格不算两种说法）。"""
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", value).split())


def new_folder_prefill(forms) -> dict:
    """新建那一扇的预填（见文件头末节）：`forms` = 几份转出来的单据真印出去的那一份（`{"data", "values"}`，None 跳过）。
    交回 `PREFILL_KEYS` 那几格；没有、或几份说法不一样的那一格是空串。零 IO。"""
    out = {key: "" for key in PREFILL_KEYS}
    for key in PREFILL_KEYS:
        seen: dict[str, str] = {}
        for form in forms or ():
            if not isinstance(form, dict):
                continue
            value = _prefill_value(key, form)
            if value:
                seen.setdefault(_same_key(value), value)
        if len(seen) == 1:
            out[key] = next(iter(seen.values()))
    return out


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
    """「转出来的文件」里的一份：本机路径、单据类型（转换那一刻登记的码，照它存）、给人看的名字。
    `was` = 这一份改名之前叫过的路径（2026-11-23：人在整理页给它改过名；库里登记着的还是老路径，存的时候按它认回那一行）。"""

    path: str
    doc_kind: str = "export"
    name: str = ""
    was: list = field(default_factory=list)
    #: 库里登记着它的那一行内容为准、不拿 `path` 这一份去换（网页版：人在 Excel 页的工作副本里改、存回的是库里那一行，
    #: 服务器上 `path` 还是转出来时的老内容）。电脑版就地改 `path`，照缺省 False
    keep_row: bool = False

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
    #: 转出来的文件里改过（内容或名字）、就地更新了的几份（2026-11-23）
    updated: int = 0
    #: 这一趟之后在这一单里的产物：现在的路径 → 库里的编号（页面记下来：下次再存认得出、「修改」按编号回传）
    product_ids: dict = field(default_factory=dict)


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


def _truthy(value) -> bool:
    """新建那几格里「不公开」那一格：电脑版交 bool，网页版交 "1" / ""（几格表的值都是字）。"""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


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
                                   delivery_date=str(got.get("delivery_date") or ""),
                                   private=_truthy(got.get("private")))     # 2026-12-08「不公开」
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


def _sizes(paths) -> list[int]:
    out = []
    for p in paths:
        try:
            out.append(int(Path(str(p)).stat().st_size))
        except OSError:
            out.append(0)
    return out


def _put_box(conn, row: dict, files: list[BoxFile], *, sheets: dict | None, progress) -> tuple[list[str], dict]:
    """框里这几份放进那一单（`row`）：本机文件走导入、库里的散件归过来（在别的单里的不挪）。
    交回 (几句结果, {attached, already, elsewhere, missing})。"""
    from bll.widgets import format_text as ft

    oid = int(row["id"])
    lines: list[str] = []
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
    return lines, {"attached": attached, "already": already, "elsewhere": elsewhere, "missing": missing}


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

    lines: list[str] = []
    if kb_names:
        lines.append(kb_not_put_said(kb_names))
    more, box = _put_box(conn, row, files, sheets=sheets, progress=progress)
    lines.extend(more)

    said = head + " ".join(x for x in lines if x)
    return Packed(True, said or ft.to_folder_done(context_of(row)), order=context_of(row), created=created,
                  attached=box["attached"], already=box["already"], elsewhere=box["elsewhere"],
                  missing=box["missing"])


def _dedupe_made(products) -> list[Made]:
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
    return todo


def _path_forms(path) -> list[str]:
    """同一条本机路径在库里可能记成的几种写法（原样、反斜杠、正斜杠）。"""
    raw = str(path or "")
    if not raw:
        return []
    forms = [raw, str(Path(raw)), Path(raw).as_posix()]
    return list(dict.fromkeys(f for f in forms if f))


def registered_rows(conn, path, was=()) -> list[dict]:
    """库里登记着这一份产物（现在的路径，或改名之前的路径）的那几行，新的在前；知识库原件不算。
    整理页「修改」也问它（按编号在应用里打开、保存时回传到这一行）。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    forms: list[str] = []
    for p in [path, *(was or ())]:
        forms.extend(_path_forms(p))
    forms = list(dict.fromkeys(forms))
    if not forms:
        return []
    holes = ",".join("?" * len(forms))
    rows = conn.execute(
        f"SELECT id, order_id, sha256, src_path FROM files WHERE src_path IN ({holes})"
        " AND (doc_kind IS NULL OR doc_kind <> ?) ORDER BY id DESC", (*forms, KB_ORIGINAL_KIND)).fetchall()
    return [dict(r) for r in rows]


def _put_products(conn, row: dict, todo: list[Made], *, progress, base: int = 0, total: int | None = None) -> dict:
    """转出来的这几份存进那一单（`row`）。交回 {stored, updated, already, failed, elsewhere, ids}。

    一份一份看库里登记着它没有（按现在的路径与改名之前的路径认，2026-11-23）：
    - 这一单里已经有它 → 就地更新（改过名换名字、改过内容重新上云，`stores.update_export`）；一个字没变算「本来就在」；
    - 登记过、还没挂单（转换那一刻登记的那一行）→ 挂到这一单上，改过的一并更新——不另登记一行；
    - 别的情形照旧走 `stores.register_export`（没登记过的新登记；早先存进了别的单的那一份库里照旧留在那一单，点名「没有挪」）。
    `progress(已传字节, 总字节, 名字)`：几份的字节进度按文件大小平移成一枚圈；`base` / `total` 让框里那一半排在前面。
    """
    from bll.store import stores

    oid = int(row["id"])
    sizes = _sizes(m.path for m in todo)
    whole = int(total) if total is not None else sum(sizes)
    done_before = int(base)
    out = {"stored": 0, "updated": 0, "already": 0, "failed": [], "elsewhere": [], "ids": {}}
    fn = stores.register_export                  # 调用那一刻才取，用例 monkeypatch 得进来
    for m, size in zip(todo, sizes):
        kwargs: dict = {}
        if progress is not None:
            def shifted(sent, _one_total=0, *_a, start=done_before, who=m.shown()):
                progress(min(whole, start + max(0, int(sent or 0))), whole, who)

            kwargs["progress"] = shifted
        rows = registered_rows(conn, m.path, m.was)
        here = next((r for r in rows if r["order_id"] is not None and int(r["order_id"]) == oid), None)
        free = next((r for r in rows if r["order_id"] is None), None)
        target = here or free
        if target is not None:
            did = stores.update_export(conn, int(target["id"]), str(m.path), order_id=oid,
                                       content=not m.keep_row, **kwargs)
            if not did:
                out["failed"].append(m.shown())
            else:
                out["ids"][str(m.path)] = int(target["id"])
                if here is None:
                    out["stored"] += 1                # 原先没挂单：这一下才进了这个文件夹
                elif did == "same":
                    out["already"] += 1
                else:
                    out["updated"] += 1
        else:
            fid = fn(conn, str(m.path), order_id=oid, doc_kind=str(m.doc_kind or "export"), **kwargs)
            if fid is None:
                out["failed"].append(m.shown())
            else:
                landed = conn.execute("SELECT order_id FROM files WHERE id = ?", (int(fid),)).fetchone()
                if landed is not None and landed["order_id"] is not None and int(landed["order_id"]) == oid:
                    out["stored"] += 1
                    out["ids"][str(m.path)] = int(fid)
                else:
                    out["elsewhere"].append(m.shown())
        done_before += size
        if progress is not None and whole:
            progress(min(whole, done_before), whole, m.shown())  # 这份算完了（传没传都一样，圈别卡在半路）
    conn.commit()
    return out


def put_all_into_folder(conn, files, products, *, order_id: int | None = None, new_order: dict | None = None,
                        sheets: dict | None = None, progress=None) -> Packed:
    """整理页那一颗「存进文件夹」（2026-11-23 用户：「只显示一个“存进文件夹”按钮，默认存储所有页面上的文件
    （如果已经转出来了文件就一起存储，没转出来就只存储放进去的文件）」）：框里的文件（`files`，`BoxFile`）与
    转出来的文件（`products`，`Made`）一起放进同一个云文件夹——一次挑单 / 建单（`_target`），框里那一半照
    `put_into_folder`（`_put_box`）、转出来那一半照 `_put_products`。两样都空才算没东西可存。

    `progress(已传字节, 总字节, 名字)`：两半的字节合成一枚圈（框里的本机文件在前、转出来的在后）。
    """
    from bll.store.order_ops import order_said_of
    from bll.widgets import format_text as ft

    files = _dedupe(files)
    kb_names: list[str] = []
    if files:
        files, kb_names = _drop_kb_originals(conn, files)
    todo = _dedupe_made(products)
    if not files and not todo:
        return Packed(False, kb_not_put_said(kb_names) if kb_names else ft.SAVE_NOTHING)

    got = _target(conn, order_id=order_id, new_order=new_order)
    if isinstance(got, Packed):
        return got
    row, head, created = got
    oid = int(row["id"])

    lines: list[str] = []
    if kb_names:
        lines.append(kb_not_put_said(kb_names))
    box = {"attached": 0, "already": 0, "elsewhere": [], "missing": []}
    box_total = sum(_sizes(f.path for f in files if f.file_id is None))
    whole = box_total + sum(_sizes(m.path for m in todo))
    if files:
        box_progress = None
        if progress is not None:
            def box_progress(sent, _total=0, who="", *_a):
                progress(min(box_total, max(0, int(sent or 0))), whole, who)

        more, box = _put_box(conn, row, files, sheets=sheets, progress=box_progress)
        lines.extend(more)
    put = {"stored": 0, "updated": 0, "already": 0, "failed": [], "elsewhere": [], "ids": {}}
    if todo:
        put = _put_products(conn, row, todo, progress=progress, base=box_total, total=whole)
        made_said = ft.products_put(stored=put["stored"], updated=put["updated"], already=put["already"],
                                    where=order_said_of(conn, oid), failed=put["failed"],
                                    elsewhere=put["elsewhere"])
        if made_said:
            lines.append(made_said)

    said = head + " ".join(x for x in lines if x)
    return Packed(True, said or ft.to_folder_done(context_of(row)), order=context_of(row), created=created,
                  attached=box["attached"] + put["stored"], already=box["already"] + put["already"],
                  elsewhere=list(box["elsewhere"]) + list(put["elsewhere"]),
                  missing=list(box["missing"]) + list(put["failed"]),
                  updated=put["updated"], product_ids=put["ids"])
