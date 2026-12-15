"""存储层写入/查询函数：把解析产物（pydantic 模型）落库、登记文件档案、保存核对结果。

约定：所有函数吃 sqlite3.Connection（由 db.connect() 给出，schema 已就绪），
调用方管事务边界；本层只做 SQL，不做业务校验（校验在 bll/check）。

2026-10-04（卡顿第二波 W10）：明细行一律成批写、成批读。共库每条语句 40～60 ms，原先一行一条：
75 行料单入库 78 条语句、380 张任务单读回 382 条。现在写明细走 `executemany`（`MySqlConn.executemany`
同样过翻译；翻出来的 `INSERT … VALUES(%s,…)` 能被 PyMySQL 认成一条多行 INSERT，测试锁着），
读明细按 `IN (…)` 每批至多 900 个 id（Win7 那套 Python 3.8 自带的 SQLite 一条语句最多 999 个参数）。
口径一个字没动：行的先后（按 id）、`_line_amount`、发现的 file_id 对照都照旧。

2026-11-08 知识库原件（用户：「现在知识库所有的知识都没有储存原来的格式……所以需要 oss 的一个新分区存储」）：
原件也登记在 `files`（`register_kb_original` / `find_kb_original`，`doc_kind = kind = 'kb_original'`）。
业务那几步一律不碰它：`register_file` 的去重与补单号、`order_of_file`（导合同「认文件」）、`_file_id_index`
（核对发现的 file_id 对照）都不认 kb 行；`set_doc_kind` 既不改 kb 行、也不许把哪一行改成原件。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

from bll.store import dbapi
from schemas.order import (
    CheckReport,
    Contract,
    ContractExtraRow,
    ContractPriceRow,
    MaterialLine,
    MaterialList,
    MaterialSheet,
    TaskLine,
    TaskSheet,
)


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


#: 一条 `IN (…)` 最多带多少个 id。Win7 版的 SQLite 每条语句至多 999 个参数，留出余量给别的条件。
IN_CHUNK = 900


def chunks(ids, size: int | None = None):
    """把 id 序列切成每段至多 `size` 个（缺省 `IN_CHUNK`，给 `IN (…)` 用）。空序列不产出任何段。"""
    seq = list(ids)
    step = max(1, int(size or IN_CHUNK))
    for i in range(0, len(seq), step):
        yield seq[i:i + step]


def holes(n: int) -> str:
    """`IN (?,?,…)` 里那一串占位符。"""
    return ",".join("?" * int(n))


def _files_src_paths(conn: sqlite3.Connection, file_ids) -> dict:
    """一批 file_id → 原件路径（原件没了用归档副本），一批一条语句。查不到的不进字典。"""
    wanted = sorted({int(f) for f in file_ids if f is not None})
    out: dict = {}
    for part in chunks(wanted):
        for row in conn.execute(
                f"SELECT id, src_path, archive_path FROM files WHERE id IN ({holes(len(part))})", part):
            out[int(row["id"])] = str(row["src_path"] or row["archive_path"] or "")
    return out


def _line_amount(line: MaterialLine) -> float | None:
    """行金额 = 总面积 × 单价。任一缺失就留空——绝不用 0 顶替（铁律 3）。

    库里存的是**算出来的**这一份，便于报价与导出直接取。契约里的 `MaterialLine.amount`
    装的是原件写着的那个（2026-09-28 起，只有厂里开的逐片表体才有），这里不读它——
    入库口径一直是算出来的，两者不混用。
    """
    if line.total_area_m2 is None or line.unit_price is None:
        return None
    # 2026-10-21：五入走报价算法那一份（`quote_core.num`，Decimal、五入同 Excel 的 ROUND）。
    # 原先 `round()` 是银行家舍入，2.675 舍成 2.67，和报价、员工 Excel 差一分。
    from bll.quote_core.num import D, q
    area, price = D(line.total_area_m2), D(line.unit_price)
    if area is None or price is None:
        return None
    return float(q(area * price, 2))


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


#: backfill_order 允许从单据回填的列。只补空着的格，绝不覆盖已有值（见函数注释）。
_ORDER_BACKFILL = ("customer", "project_name", "order_date", "delivery_date")


def insert_order(
    conn: sqlite3.Connection,
    *,
    customer: str = "",
    customer_raw: str = "",
    project_name: str = "",
    order_date: str = "",
    delivery_date: str = "",
) -> int:
    """另立一单（没有订单号——号由人填，或导入带号的生产任务单时填上）。返回 order_id。不提交。

    2026-10-23 起取代原先的 `upsert_order`（按合同号找已有单、没有再建）：纸面合同上的合同号彻底不读了
    （用户「只用订单号」），导入合同挂哪一单走 `importer.contract_order_id`（这份文件原来挂的单 →
    眼前打开的单 → 才另立一单），走到最后一步才来这里。**不再补 LS 临时号**：没有号就空着、界面写「未提供」。
    订货/交货时间照旧一起写进来（2026-09-08：合同表单的「签订日期 / 交期」取的是 `order.*`）。
    """
    values = {"customer": (customer or "").strip(),
              "project_name": (project_name or "").strip(),
              "order_date": (order_date or "").strip(),
              "delivery_date": (delivery_date or "").strip()}
    # 状态显式写「信息收集中」（2026-10-24 订单状态按阶段重做）：公司库那一列的缺省还是老的 'draft'（没有 ALTER），不能靠缺省
    cur = conn.execute(
        "INSERT INTO orders(customer, customer_raw, project_name, order_date, delivery_date, status)"
        " VALUES(?,?,?,?,?,'collecting')",
        (values["customer"], customer_raw or values["customer"],
         values["project_name"], values["order_date"], values["delivery_date"]),
    )
    return int(cur.lastrowid)


def backfill_order(conn: sqlite3.Connection, order_id: int, **values) -> list[str]:
    """给一张**已经存在**的订单补空着的列。返回真正补上的列名。

    只补空格、绝不覆盖：人在资源页改过的日期、先导的单据填过的客户名，都不许被后导的一份单据覆盖
    （同 `bll/sources/customers_xlsx` 的口径）。导入合同复用已有单时把订货/交货时间补上——否则合同表单的
    「签订日期 / 交期」永远是「未提供」（2026-09-08 用户报「导出订单有很多信息没读出来」查明的第一个根因）。
    """
    clean = {k: str(v or "").strip() for k, v in values.items() if k in _ORDER_BACKFILL}
    clean = {k: v for k, v in clean.items() if v}
    if not clean:
        return []
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    if row is None:
        return []
    fill = {k: v for k, v in clean.items() if not str(row[k] or "").strip()}
    if not fill:
        return []
    sets = ", ".join(f"{k} = ?" for k in fill)
    conn.execute(f"UPDATE orders SET {sets} WHERE id = ?", (*fill.values(), int(order_id)))
    return list(fill)


def order_of_file(conn: sqlite3.Connection, src_path: str | Path) -> int | None:
    """这份文件（按内容 sha256）之前已经挂在哪一单？没挂过返回 None。

    2026-09-08 拍板「认文件 + 认当前单」用的第一步：**同一份文件永远只对应一张单**。
    按 sha256 而不是路径找——同一份合同从共享盘导一次、又从下载目录导一次，
    路径不同但内容一样，那是同一份文件（`register_file` 的幂等键是 sha256+路径，
    路径变了就会多一条 files 行，所以这里不能跟着它按路径找）。
    知识库原件不算（2026-11-08）：同一份内容拖进过知识库，不等于它挂在哪一单上（还停在 1.13.0 的电脑能给原件挂单）。
    """
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    sha = file_sha256(src_path)
    row = conn.execute(
        "SELECT order_id FROM files WHERE sha256 = ? AND order_id IS NOT NULL"
        " AND (doc_kind IS NULL OR doc_kind <> ?)"
        " ORDER BY id LIMIT 1", (sha, KB_ORIGINAL_KIND)).fetchone()
    return int(row["order_id"]) if row is not None else None


def register_file(
    conn: sqlite3.Connection,
    *,
    src_path: str | Path,
    kind: str,
    order_id: int | None = None,
    archive_path: str = "",
    parse_status: str = "parsed",
    parsed_json: str = "{}",
) -> int:
    """登记文件档案（同 sha256+路径已登记则直接返回旧 id）。

    命中已有行时**只补空着的 order_id，不覆盖已有的**（2026-09-16 补，口径同原先的
    `register_url_file`——登记若依云端图纸网址的那一个，2026-10-14 随若依弃用删了）：
    格式页转出来的产物在转换那一刻就已经登记过一次（那时还没挂单），人再点「存进本单」时原先只拿到旧 id 就返回，单号一直是空的，界面却照样报
    「已存进合同号 X 名下并上云」——说了一件没发生的事。已经挂在别的单上的不动，
    那要由人去「改归属」，不该被一次导出悄悄改掉。

    **去重不认知识库原件**（2026-11-08）：撞上同 sha、同路径的原件行就另登记一行业务文件——原件那一行既不许被
    补上单号，也不许被 `register_export` / 导入接着改成别的单据类型（`set_doc_kind` 那道闸管不到这几条直写的 SQL）。
    """
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    sha = file_sha256(src_path)
    row = conn.execute(
        "SELECT id, order_id FROM files WHERE sha256 = ? AND src_path = ?"
        " AND (doc_kind IS NULL OR doc_kind <> ?)", (sha, str(src_path), KB_ORIGINAL_KIND)
    ).fetchone()
    if row is not None:
        fid = int(row["id"])
        if order_id is not None and row["order_id"] is None:
            conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (int(order_id), fid))
        return fid
    cur = conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, parse_status, parsed_json)"
        " VALUES(?,?,?,?,?,?,?)",
        (order_id, sha, str(src_path), archive_path, kind, parse_status, parsed_json),
    )
    return int(cur.lastrowid)


def register_export(
    conn: sqlite3.Connection,
    path: str | Path,
    *,
    order_id: int | None = None,
    doc_kind: str = "export",
    progress=None,
) -> int | None:
    """把一份**导出产物**登记进文件档案。登记不动摇导出本身：出错返回 None。

    `progress(已发字节, 总字节)`（2026-09-27 进度圈）只交给上云那一步；只在给了的时候才往下传
    （几处用例把 `blobs.upload_file` 换成了不认这个参数的假件）。

    为什么必须登记（2026-08-29 实测）：`files` 表里 doc_kind='export' 的记录
    是 0 条，而导出目录里躺着一堆文件——于是交付阶段的完成判定
    （`bll/workflow/stages._stage_deliver` 查的就是这个 doc_kind）**永远不会 done**。

    三条口径：
    - `kind` 恒为 "export"，**不带格式后缀**：图纸阶段用 `kind LIKE '%dxf%'`
      找图纸文件，叫 export_dxf 会把导出的编号图误认成客户图纸；
    - `doc_kind` 缺省 "export" = 给车间/客户的交付物，交付阶段数的就是它。
      接单页的「导出订单」（台账清单）传 "ledger"——那不是交付物，
      不能让导一份台账就把交付阶段标成做完（2026-09-04）；
    - 登记失败只进日志不抛——文件已经写到磁盘上了，导出就是成功的，
      不能因为记账失败把成功说成失败。
    """
    try:
        fid = register_file(conn, src_path=path, kind="export", order_id=order_id)
        try:
            stat = Path(path).stat()
            mtime, size = stat.st_mtime, stat.st_size
        except OSError:
            mtime, size = None, None
        conn.execute(
            "UPDATE files SET doc_kind = ?, mtime = ?, size_bytes = ?"
            " WHERE id = ?", (doc_kind or "export", mtime, size, fid))
        # 导出产物也上云（2026-09-12 补）：在此之前它只有一行本机路径，换台机器就打不开，
        # 而且路径一旦过期（数据盘搬家、导出目录改到别处）连补传都找不着本体。
        # 与登记失败同一条口径：**上不上得去都不影响导出本身**，失败只进日志。
        try:
            from bll.store import blobs

            if progress is None:
                ok, said = blobs.upload_file(conn, fid)
            else:
                ok, said = blobs.upload_file(conn, fid, progress=progress)
            if not ok:
                import sys

                print(f"[export] 导出文件 {fid} 没上成云（已登记，可补传）：{said}",
                      file=sys.stderr, flush=True)
        except Exception as exc:  # noqa: BLE001 - 上云是旁路，任何异常都不该拦住导出
            import sys

            print(f"[export] 上云失败 {path}: {exc!r}", file=sys.stderr, flush=True)
        conn.commit()
        return fid
    except (*dbapi.Error, OSError) as exc:
        import sys

        print(f"[export] 登记导出文件失败 {path}: {exc!r}", file=sys.stderr, flush=True)
        return None


def update_export(conn: sqlite3.Connection, file_id: int, path: str | Path, *,
                  order_id: int | None = None, progress=None, content: bool = True) -> str:
    """一份**已经登记过**的导出产物，人在整理页改过名 / 改过内容之后再存：就地换成现在这一份，不另登记一行
    （2026-11-23 用户：「在整理界面可以直接修改输出的文件，包括文件名，然后在保存的时候可以直接把修改好的文件存进云文件夹」）。

    另登记一行的话（`register_file` 按 sha + 路径认，内容一变就是新的一行），文件夹里同一份合同就有两行、名字一样、
    新旧各一份，人分不出哪一份是改过的。就地换：
    - 路径变了（改过名）→ `src_path` 换成新的（资源页显示的名字就是它的最后一截）；
    - `order_id` 给了、这一行还没挂单 → 挂上（已经挂着单的不动，同 `register_file`）；
    - 内容变了 → `sha256 / mtime / size_bytes` 换成新的、`oss_key` 清掉重新上云（云上的老对象不动——内容寻址，
      就是历史版本）；云存储没配好只是没上云（同 `register_export`：记账与上云都不拦存）。
    返回这一下做了什么：`"same"`（一个字没变）/ `"renamed"` / `"changed"`（内容换了，可能也改了名）/ `""`（没做成：
    库里没有这一行、读不了这份文件、它是知识库原件——原件只读）。改了就当场提交（同 `register_export`）。

    `content=False`：**库里那一行的内容为准，不拿 `path` 这一份去比、去换**——只挂单、只换名字。网页版用它：
    网页上「修改」是在 Excel 页的工作副本里改、存回库里那一行，服务器上 `path` 那一份还是转出来时的老内容，
    照它比就会把人刚改好的内容换回老的。电脑版 Excel 页就地改 `path` 这一份，照旧 `content=True`。
    """
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    try:
        row = conn.execute("SELECT id, order_id, sha256, src_path, doc_kind FROM files WHERE id = ?",
                           (int(file_id),)).fetchone()
        if row is None or str(row["doc_kind"] or "") == KB_ORIGINAL_KIND:
            return ""
        sha = file_sha256(path) if content else ""
        stat = Path(path).stat() if content else None
        did = "same"
        # 要改的几格攒成一句 UPDATE：中途出错不会留下「挂了单、名字没换」这种半截
        sets: list[str] = []
        params: list = []
        if order_id is not None and row["order_id"] is None:
            sets.append("order_id = ?")
            params.append(int(order_id))
        if str(row["src_path"] or "") != str(path):
            sets.append("src_path = ?")
            params.append(str(path))
            did = "renamed"
        changed = bool(content) and sha != str(row["sha256"] or "")
        if changed:
            sets += ["sha256 = ?", "mtime = ?", "size_bytes = ?", "oss_key = ''"]
            params += [sha, stat.st_mtime, stat.st_size]
            did = "changed"
        if sets:
            conn.execute(f"UPDATE files SET {', '.join(sets)} WHERE id = ?", (*params, int(file_id)))
            conn.commit()
        if changed:
            try:
                from bll.store import blobs

                ok, said = (blobs.upload_file(conn, int(file_id)) if progress is None
                            else blobs.upload_file(conn, int(file_id), progress=progress))
                if not ok:
                    import sys

                    print(f"[export] 改过的导出文件 {file_id} 没上成云（已登记，可补传）：{said}",
                          file=sys.stderr, flush=True)
            except Exception as exc:  # noqa: BLE001 - 上云是旁路，任何异常都不该拦住存
                import sys

                print(f"[export] 上云失败 {path}: {exc!r}", file=sys.stderr, flush=True)
        return did
    except (*dbapi.Error, OSError) as exc:
        import sys

        print(f"[export] 更新导出文件失败 {path}: {exc!r}", file=sys.stderr, flush=True)
        return ""


# ---------------------------------------------------------------- 知识库原件（2026-11-08）

#: 整份内容的 sha256（小写十六进制 64 位）
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")

#: 原件那几列（`find_kb_original` 交回的那一份）
_KB_COLS = ("id, sha256, src_path, archive_path, oss_key, kind, doc_kind, order_id, customer,"
            " mtime, size_bytes, parse_status, created_at")


def register_kb_original(conn: sqlite3.Connection, *, sha256: str, src_path: str,
                         size_bytes: int | None, mtime: float | None) -> int:
    """登记一份知识库原件：`files` 插一行，返回它的 id。**不提交**（调用方管事务边界，同 `register_file`）。

    这一行的样子（计划第二节「一行 files」）：`doc_kind = kind = 'kb_original'`（`customer_overview.KB_ORIGINAL_KIND`）——
    `kind` 不写按内容判出的 drawing / image：核对的 `from_db.load_drawings(conn, None)` 全库扫 `kind LIKE '%drawing%'`、
    阶段条全库数 `kind = 'image'`，写了原件就混进业务里去了。`order_id` 空、`customer` 空、`parse_status` 'registered'；
    `sha256` 是**整份内容**的哈希（上传时 `blobs.upload_file` 按它核：对不上不传）；`size_bytes` / `mtime` 记的是种子拷贝的样子；
    `src_path` 是种子拷贝的位置（`<data_root>/cache/kb/<桶>/<sha 前 16 位>/<原名>`，由调用方定）。
    **不去重**——先 `find_kb_original`，没有才来这里；**不写更改记录**（原件不是哪一单的事，知识页那边自己记来历）。
    指纹不像 sha256、路径空着：抛 ValueError（中文），调用方（`bll/knowledge/originals.register`）接住说一句。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    sha = str(sha256 or "").strip().lower()
    if not _SHA_RE.match(sha):
        raise ValueError("原件的内容指纹不对，没有登记。")
    src = str(src_path or "").strip()
    if not src:
        raise ValueError("原件放在本机哪儿没有给，没有登记。")
    size = int(size_bytes) if size_bytes is not None else None
    stamp = float(mtime) if mtime is not None else None
    cur = conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, archive_path, kind, parse_status, parsed_json,"
        " doc_kind, mtime, size_bytes, customer) VALUES(NULL,?,?,?,?,?,?,?,?,?,?)",
        (sha, src, "", KB_ORIGINAL_KIND, "registered", "{}", KB_ORIGINAL_KIND, stamp, size, ""))
    return int(cur.lastrowid)


def find_kb_original(conn: sqlite3.Connection, sha256: str) -> dict | None:
    """这份内容（整份 sha256）登记过的知识库原件——同一 sha 有几行时交最新那一行；没有、指纹不像 sha256 交 None。
    只认 `doc_kind = 'kb_original'` 的行：业务那一边同样内容的文件（资源页导进来的合同）不算。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    sha = str(sha256 or "").strip().lower()
    if not _SHA_RE.match(sha):
        return None
    row = conn.execute(
        f"SELECT {_KB_COLS} FROM files WHERE doc_kind = ? AND sha256 = ? ORDER BY id DESC LIMIT 1",
        (KB_ORIGINAL_KIND, sha)).fetchone()
    return dict(row) if row is not None else None


def save_material_list(
    conn: sqlite3.Connection,
    ml: MaterialList,
    *,
    order_id: int | None = None,
    file_id: int | None = None,
    replace: bool = True,
) -> int:
    """存一份料单。

    `replace=True`（缺省）**只按 file_id 去重**：同一份文件重复导入时先删旧的明细
    再重写，而不是又插一遍——原先重复导入会让明细行成倍增长。
    file_id 为空时无法判重，一律新建。

    2026-09-14 把 order_id 从去重键里拿掉（用户报「rds 里有脏数据」查出来的）。
    原先是 `(order_id, file_id)`，于是**同一份文件改挂到另一个单再导一次，键就变了
    → 不是把明细搬过去，而是再存一份**。真库 9-09 实际发生过一次，change_log 记全了：
    16:03 建单 395 导入 file 50 → 料单#13；16:46 建单 396 导入**同一个 file 50**
    → 料单#14；随后两个单都删掉，`delete_order` 按设计把两行的 order_id 都置成 NULL，
    两份明细塌缩成同一个键 (50, NULL)、从此互相看不见也删不掉对方，
    75 行明细在库里变成 150 行、每片算两遍。

    只按 file_id 的依据是 `files` 表自身：`register_file` 按 (sha256, 路径) 幂等、
    `files.order_id` 是单值列——一份文件只有一行、只能挂一个单，那它解析出来的明细
    就不该有第二份。语义＝**改挂是搬过去，不是复制一份**（2026-09-14 用户拍板）。
    `tools/reparse_files.py:115` 早就是这个写法，这次是把两处对齐。
    """
    if replace and file_id is not None:
        old = [int(r["id"]) for r in conn.execute(
            "SELECT id FROM material_lists WHERE file_id = ?", (file_id,)
        ).fetchall()]
        for part in chunks(old):
            conn.execute(f"DELETE FROM material_lines WHERE material_list_id IN ({holes(len(part))})", part)
            conn.execute(f"DELETE FROM material_lists WHERE id IN ({holes(len(part))})", part)
    # 表尾备注按**工作表分组**存（2026-08-29 补，用户反馈第 19 条）：
    # 「待现场复尺、尺寸无误后方可下单!」这类是**下生产的闸门条件**，
    # 之前解析出来只在内存里给核对规则用过，入库那一步直接丢掉，导出自然是空的。
    # 存成 {工作表名: [备注…]} 而不是拍平的一串——导出时要写回各自那张表的表尾。
    notes = {s.sheet_name: list(s.notes) for s in ml.sheets if s.notes}
    cur = conn.execute(
        "INSERT INTO material_lists(order_id, file_id, project_name, has_price,"
        " sheet_count, notes_json) VALUES(?,?,?,?,?,?)",
        (order_id, file_id, ml.project_name, 1 if ml.has_price else 0, len(ml.sheets),
         json.dumps(notes, ensure_ascii=False) if notes else ""),
    )
    list_id = int(cur.lastrowid)
    rows = [
        (
            list_id, sheet.sheet_name, line.seq, line.glass_no,
            line.product_config, line.width_mm, line.height_mm, line.qty,
            line.piece_area_m2, line.total_area_m2, line.unit_price,
            _line_amount(line),
            line.drawing_no, line.frame_drawing_no, line.remark,
        )
        for sheet in ml.sheets for line in sheet.lines
    ]
    if rows:
        conn.executemany(MATERIAL_LINE_INSERT, rows)
    return list_id


#: 料单明细的 INSERT（成批写；`tests/test_batched_writes.py` 盯着它翻成 MySQL 之后仍是 PyMySQL 认得的多行形态）
MATERIAL_LINE_INSERT = (
    "INSERT INTO material_lines(material_list_id, sheet_name, seq, glass_no,"
    " product_config, width_mm, height_mm, qty, piece_area_m2, total_area_m2,"
    " unit_price, amount, drawing_no, frame_drawing_no, remark)"
    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")


def save_contract(
    conn: sqlite3.Connection,
    c: Contract,
    *,
    order_id: int | None = None,
    file_id: int | None = None,
    replace: bool = True,
) -> int:
    """存一份合同。`replace=True` 按文件去重（同 `save_material_list` 的口径），重导不重复。

    2026-10-23 起合同上的合同号彻底不读（用户「只用订单号」），`contracts.contract_no` 恒空——
    原先有号的合同按 (order_id, contract_no) 去重那一支随之没了，一律按文件认身份。
    """
    if replace and file_id is not None:
        # 无号合同按文件认身份，**不带 order_id**（理由同 save_material_list 的
        # 2026-09-14 那段：一份文件只有一行 files，改挂是搬过去不是复制一份）
        conn.execute("DELETE FROM contracts WHERE file_id = ?", (file_id,))
    cur = conn.execute(
        "INSERT INTO contracts(order_id, file_id, supplier, customer,"
        " order_date, delivery_date, price_rows_json, extra_rows_json, total_area_m2,"
        " total_amount, deposit, balance_due, requirements_text)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            order_id, file_id, c.supplier, c.customer,
            c.order_date, c.delivery_date,
            _dump([r.model_dump() for r in c.price_rows]),
            _dump([r.model_dump() for r in c.extra_rows]),
            c.total_area_m2, c.total_amount, c.deposit, c.balance_due,
            c.requirements_text,
        ),
    )
    return int(cur.lastrowid)


def save_task_sheet(
    conn: sqlite3.Connection,
    ts: TaskSheet,
    *,
    order_id: int | None = None,
    file_id: int | None = None,
    replace: bool = True,
) -> int:
    """存一张生产任务单。

    `replace=True` 按 (file_id, page_no) 去重——同一份 PDF 的同一页重导时覆盖，
    而不是又插 380 张。task_no 不能单独当键：跨页任务单会有同号多页。
    """
    if replace and file_id is not None and ts.page_no is not None:
        old = [int(r["id"]) for r in conn.execute(
            "SELECT id FROM task_sheets WHERE file_id = ? AND page_no = ?",
            (file_id, ts.page_no),
        ).fetchall()]
        for part in chunks(old):
            conn.execute(f"DELETE FROM task_lines WHERE task_sheet_id IN ({holes(len(part))})", part)
            conn.execute(f"DELETE FROM task_sheets WHERE id IN ({holes(len(part))})", part)
    cur = conn.execute(
        "INSERT INTO task_sheets(order_id, file_id, page_no, task_no, quality_grade,"
        " customer, project_name, salesman, order_date, delivery_date, packaging,"
        " product_name, process_flow_json, remark_raw, total_qty, total_area_m2,"
        " total_perimeter_m)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            order_id, file_id, ts.page_no, ts.task_no, ts.quality_grade,
            ts.customer, ts.project_name, ts.salesman, ts.order_date,
            ts.delivery_date, ts.packaging, ts.product_name,
            _dump(ts.process_flow), ts.remark_raw, ts.total_qty,
            ts.total_area_m2, ts.total_perimeter_m,
        ),
    )
    sheet_id = int(cur.lastrowid)
    rows = [
        (
            sheet_id, line.seq, line.glass_no, line.width_mm, line.height_mm,
            line.qty, line.area_m2, line.perimeter_m, line.process_req,
            line.flow_card,
        )
        for line in ts.lines
    ]
    if rows:
        conn.executemany(TASK_LINE_INSERT, rows)
    return sheet_id


TASK_LINE_INSERT = (
    "INSERT INTO task_lines(task_sheet_id, seq, glass_no, width_mm, height_mm,"
    " qty, area_m2, perimeter_m, process_req, flow_card)"
    " VALUES(?,?,?,?,?,?,?,?,?,?)")


def save_check_report(
    conn: sqlite3.Connection,
    report: CheckReport,
    *,
    order_id: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO check_runs(order_id, passed, summary, checked_rules_json) VALUES(?,?,?,?)",
        (order_id, 1 if report.passed else 0, report.summary, _dump(report.checked_rules)),
    )
    run_id = int(cur.lastrowid)
    # 源文件路径 → files.id 的映射查一次就够（发现可能上百条，别每条都查库）
    file_ids = _file_id_index(conn)
    rows = []
    for f in report.findings:
        src = str(getattr(f, "source_file", "") or "")
        rows.append((run_id, f.rule_id, f.severity, f.message, f.expected, f.actual, f.where,
                     file_ids.get(_norm_path(src)),
                     str(getattr(f, "source_kind", "") or ""), src))
    # 一次成批写；行的先后就是 report.findings 的先后（id 递增），读回时再按严重程度排
    if rows:
        conn.executemany(CHECK_FINDING_INSERT, rows)
    return run_id


CHECK_FINDING_INSERT = (
    "INSERT INTO check_findings(check_run_id, rule_id, severity, message,"
    " expected, actual, where_text, file_id, source_kind, source_ref)"
    " VALUES(?,?,?,?,?,?,?,?,?,?)")


def _norm_path(path: str) -> str:
    """路径归一化后再比对。

    为什么要归一（2026-08-29）：契约里的 `source_file` 是解析时传进去的原样字符串，
    而 `files.src_path` 是导入时登记的——两者可能一个用 `/` 一个用 `\\`、
    大小写也可能不同（Windows 不区分）。不归一就永远对不上，
    每条发现的 file_id 都是空，第 4 条的「打开所属文件」就恒降级到订单级。
    """
    return str(path or "").replace("\\", "/").rstrip("/").casefold()


def _file_id_index(conn: sqlite3.Connection) -> dict[str, int]:
    """源文件路径（归一后）→ files.id。原件与归档副本都进索引。
    知识库原件不进（2026-11-08）：核对发现指着的是业务单据，对上一份原件的种子路径就成了「打开所属文件」打开知识库里的东西。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    index: dict[str, int] = {}
    for row in conn.execute("SELECT id, src_path, archive_path FROM files"
                            " WHERE doc_kind IS NULL OR doc_kind <> ?", (KB_ORIGINAL_KIND,)):
        for key in (row["src_path"], row["archive_path"]):
            norm = _norm_path(str(key or ""))
            if norm:
                index.setdefault(norm, int(row["id"]))
    return index


def order_stats_text(conn: sqlite3.Connection) -> str:
    """底栏统计文案：订单/任务单/文件数。

    「文件 N 份」数的是**客户来的单据**，不含我们自己出的产物——2026-08-29 起导出会登记进
    files 表，不排除的话每导一次这个数字就涨一，看着像凭空多了单据。排除名单只认
    `customer_overview._NOT_CUSTOMER_DOC_KINDS` 一份（2026-10-04 第五波 W21：原先这里只排除
    export，台账、图纸文字清单、转格式产物都被数成了客户来的单据）。这个数是**全库**的，
    不是哪一单的（那个看 `customer_overview.order_file_rows`）。
    """
    from bll.auth import limits
    from bll.store.customer_overview import _NOT_CUSTOMER_DOC_KINDS, visible_files_cond

    holes = ",".join("?" * len(_NOT_CUSTOMER_DOC_KINDS))
    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：三个数都只数他看得见的
    seen, seen_params = visible_files_cond()
    # 三个数一条语句取回（2026-10-04 W10：原先三条，共库上每条 40～60 ms）
    row = conn.execute(
        "SELECT (SELECT COUNT(*) FROM orders WHERE 1 = 1" + limits.order_clause() + ") AS o,"
        " (SELECT COUNT(*) FROM task_sheets WHERE 1 = 1" + limits.order_id_clause("order_id") + ") AS s,"
        " (SELECT COUNT(*) FROM files"
        f" WHERE (doc_kind IS NULL OR doc_kind NOT IN ({holes}))" + (f" AND {seen}" if seen else "") + ") AS f",
        (*_NOT_CUSTOMER_DOC_KINDS, *seen_params)).fetchone()
    orders, sheets, files = int(row["o"] or 0), int(row["s"] or 0), int(row["f"] or 0)
    return f"订单 {orders} 个，任务单 {sheets} 张，文件 {files} 份"


#: `set_doc_kind` 碰到知识库原件那一行（2026-11-08）：原件只读，改成别的类型它就跑到业务那一边去了
KB_KIND_LOCKED_SAID = "这一份是知识库里的原件，单据类型没有改。"
#: 要把哪一行改成「知识库原件」（2026-11-08）：原件只由知识库导入时登记（`register_kb_original`），不靠改类型变出来
KB_KIND_RESERVED_SAID = "「知识库原件」只在知识库导入时登记，单据类型没有改。"


def set_doc_kind(conn: sqlite3.Connection, file_id: int, doc_kind: str) -> str:
    """改一份文件的单据类型（2026-09-07 用户第 1 条「单据类型需要可以编辑」）。
    值只能是 customer_overview.DOC_KIND_ZH 里登记过的类型码；改动进变更日志。返回中文结果。

    知识库原件两个方向都拒（2026-11-08）：原件那一行不改（`KB_KIND_LOCKED_SAID`），哪一行都不许改成原件
    （`KB_KIND_RESERVED_SAID`）——「知识库原件」在 DOC_KIND_ZH 里只为了按码翻中文，不是一种能挑的类型。"""
    from bll.store import changelog
    from bll.store.customer_overview import DOC_KIND_ZH, FINAL_CONTRACT_KIND, KB_ORIGINAL_KIND, doc_kind_zh

    kind = (doc_kind or "").strip()
    if kind not in DOC_KIND_ZH:
        return f"「{kind or '（空）'}」不是已登记的单据类型，没有改。"
    if kind == KB_ORIGINAL_KIND:
        return KB_KIND_RESERVED_SAID
    row = conn.execute("SELECT doc_kind, order_id FROM files WHERE id = ?", (int(file_id),)).fetchone()
    if row is None:
        return f"没有 id 为 {file_id} 的文件。"
    old = str(row["doc_kind"] or "")
    if old == KB_ORIGINAL_KIND:
        return KB_KIND_LOCKED_SAID
    if old == kind:
        return f"单据类型还是「{DOC_KIND_ZH[kind]}」，没有改动。"
    # 旧值翻中文走 `doc_kind_zh`（2026-09-24 P6 复核）：原先是 `DOC_KIND_ZH.get(old, old)`，
    # 插件新写进来的码（如 plugin_new_code）翻不出就把英文码原样写进提示与更改记录（铁律 6）；
    # 与资源页表格、卡片、AI 工具同一句「未知类型」
    old_zh = doc_kind_zh(old)
    conn.execute("UPDATE files SET doc_kind = ? WHERE id = ?", (kind, int(file_id)))
    changelog.record(conn, action="set_doc_kind", entity_kind="file", entity_id=int(file_id),
                     order_id=row["order_id"], field="单据类型",
                     old=old_zh, new=DOC_KIND_ZH[kind], commit=False)
    conn.commit()
    if kind == FINAL_CONTRACT_KIND:
        # 回路账：已制合同不是程序出的那一份，当场记一笔（2026-12-15，`bll/loop_detours`；旁路，记不上不拦）
        from bll import loop_detours

        loop_detours.final_placed(conn, row["order_id"], old)
    return f"单据类型已从「{old_zh}」改成「{DOC_KIND_ZH[kind]}」。"


# ==================================================================
# 读接口
#
# 本层原先只写不读，各页面与 AI 工具各自手写 SQL——同一个查询在四五处重复，
# 改一个字段要满仓库找。2026-08-28 本想让这一组当唯一读入口（**返回 pydantic 契约对象**，
# 不是 dict），实际只有按单重建核对上下文那条路（bll/check/from_db.py）在用，见下一段。
#
# 2026-10-04（W22 清旧代码）：删掉 load_order / load_order_by_contract / load_orders /
# load_customers / load_check_run / load_files 六个——2026-08-28 写下以来没有一处业务代码调过，
# 页面各走各的查询，留着只会让人以为这里是唯一读口。现在这一组只剩按单重建核对上下文用的那几个
# （bll/check/from_db.py）。
# ==================================================================

def load_contract(
    conn: sqlite3.Connection,
    *,
    order_id: int | None = None,
    with_fees: bool = False,
) -> Contract | None:
    """读回一份合同为契约对象（价档/附加行从 JSON 还原）。

    `with_fees`（2026-11-24，按库里那一单核对 `check/from_db` 这么传）：再看这份合同那份文件的读数快照
    （`files.parsed_json` 的 `fees` 那一段，`bll/readout.contract_snapshot` 写的）——有就是照新认法读过附加计费的，
    没写金额的那几行（`unpriced_extras`，`contracts` 表里没有）从那儿放回来、`fees_complete=True`；没有就是
    2026-11-24 之前导进来的（木箱、运费这类可能没读出来），`fees_complete=False`。不给照旧（别处读合同的行为一个字不变）。"""
    if order_id is not None:
        row = conn.execute(
            "SELECT * FROM contracts WHERE order_id = ? ORDER BY id DESC LIMIT 1",
            (order_id,),
        ).fetchone()
    else:
        row = conn.execute("SELECT * FROM contracts ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return None
    contract = Contract(
        source_file=_src_path_of(conn, row["file_id"]),
        supplier=row["supplier"],
        customer=row["customer"],
        order_date=row["order_date"],
        delivery_date=row["delivery_date"],
        price_rows=[ContractPriceRow(**d) for d in json.loads(row["price_rows_json"] or "[]")],
        extra_rows=[ContractExtraRow(**d) for d in json.loads(row["extra_rows_json"] or "[]")],
        total_area_m2=row["total_area_m2"],
        total_amount=row["total_amount"],
        deposit=row["deposit"],
        balance_due=row["balance_due"],
        requirements_text=row["requirements_text"],
    )
    if with_fees:
        fees = _contract_fees(conn, row["file_id"])
        contract.fees_complete = fees is not None
        if fees is not None:
            contract.unpriced_extras = fees
    return contract


def _contract_fees(conn: sqlite3.Connection, file_id) -> list[ContractExtraRow] | None:
    """这份合同那份文件的读数快照里「附加计费读全了」那一段（`bll/readout.FEES_KEY`）：有就回没写金额的那几行
    （可能是空的），没有（老导入、没有快照、快照坏了）回 None。"""
    from bll.readout import FEES_KEY

    if not file_id:
        return None
    got = conn.execute("SELECT parsed_json FROM files WHERE id = ?", (int(file_id),)).fetchone()
    try:
        snap = json.loads(str(got["parsed_json"] or "") or "{}") if got is not None else {}
    except (TypeError, ValueError):
        return None
    fees = snap.get(FEES_KEY) if isinstance(snap, dict) else None
    if not isinstance(fees, dict):
        return None
    out: list[ContractExtraRow] = []
    for d in fees.get("unpriced") or []:
        if isinstance(d, dict):
            try:
                out.append(ContractExtraRow(**d))
            except (TypeError, ValueError):
                continue
    return out


def load_material_lists(
    conn: sqlite3.Connection,
    *,
    order_id: int | None = None,
    has_price: bool | None = None,
) -> list[MaterialList]:
    """读回料单为契约对象（按 sheet_name 还原分表结构，含表尾备注）。

    **表尾备注必须一起还原**（2026-08-29 补）：`notes_json` 那一列刚加上时只写了
    存的那一半，读这一半漏了，于是从库里重建 `CheckContext` 跑核对时，
    「待现场复尺、尺寸无误后方可下单!」这条**下生产的闸门条件**恒为空，
    当时靠它的 `rescale-gate` 规则一条都查不出来——实测导入时跑出 10 条，
    从库里跑出 0 条。存了读不回来，等于没存。**那条规则 2026-09-15 已按用户要求删掉**，
    但备注本身照旧要读回来（`bll/exports.py` 在用），这条教训不因规则消失而失效。
    """
    sql = "SELECT * FROM material_lists WHERE 1=1"
    params: list = []
    if order_id is not None:
        sql += " AND order_id = ?"
        params.append(order_id)
    if has_price is not None:
        sql += " AND has_price = ?"
        params.append(1 if has_price else 0)
    sql += " ORDER BY id"

    out: list[MaterialList] = []
    heads = conn.execute(sql, params).fetchall()
    # 明细与来源文件成批取（2026-10-04 W10：原先每份料单各查一次明细、一次文件）
    lines_by_list: dict[int, list] = {}
    for part in chunks([int(h["id"]) for h in heads]):
        for r in conn.execute(
            f"SELECT * FROM material_lines WHERE material_list_id IN ({holes(len(part))}) ORDER BY id",
            part,
        ):
            lines_by_list.setdefault(int(r["material_list_id"]), []).append(r)
    src_by_file = _files_src_paths(conn, [h["file_id"] for h in heads])
    for head in heads:
        sheets: dict[str, MaterialSheet] = {}
        for r in lines_by_list.get(int(head["id"]), ()):
            sheet = sheets.setdefault(r["sheet_name"], MaterialSheet(sheet_name=r["sheet_name"]))
            sheet.lines.append(MaterialLine(
                seq=r["seq"], glass_no=r["glass_no"], product_config=r["product_config"],
                width_mm=r["width_mm"], height_mm=r["height_mm"], qty=r["qty"],
                piece_area_m2=r["piece_area_m2"], total_area_m2=r["total_area_m2"],
                unit_price=r["unit_price"], drawing_no=r["drawing_no"],
                frame_drawing_no=r["frame_drawing_no"], remark=r["remark"],
            ))
        # 表尾备注按工作表分组存的（见 save_material_list），逐张还原回去
        notes = _load_json(head["notes_json"] if "notes_json" in head.keys() else "")
        if isinstance(notes, dict):
            for name, items in notes.items():
                sheet = sheets.get(str(name))
                if sheet is not None:
                    sheet.notes = [str(n) for n in (items or [])]
        out.append(MaterialList(
            project_name=head["project_name"],
            has_price=bool(head["has_price"]),
            # 来源文件也要还原：核对发现靠它回查「这条问题出在哪份文件」
            # （用户反馈第 4 条）。不还原的话每条发现的 file_id 都是空，
            # 右键「打开所属文件」永远降级到订单级。
            source_file=(src_by_file.get(int(head["file_id"]), "")
                         if head["file_id"] is not None else ""),
            sheets=list(sheets.values()),
        ))
    return out


def _src_path_of(conn: sqlite3.Connection, file_id) -> str:
    """file_id → 原件路径（原件没了就用归档副本）。查不到返回空串，不猜。"""
    if file_id is None:
        return ""
    row = conn.execute("SELECT src_path, archive_path FROM files WHERE id = ?",
                       (file_id,)).fetchone()
    if row is None:
        return ""
    return str(row["src_path"] or row["archive_path"] or "")


def _load_json(raw):
    """宽容地读一个 *_json 列。坏 JSON 返回 None，不让一条脏数据拖垮整次读取。"""
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def load_task_sheets(
    conn: sqlite3.Connection,
    *,
    order_id: int | None = None,
    task_no: str = "",
    keyword: str = "",
    limit: int = 500,
    with_lines: bool = True,
) -> list[TaskSheet]:
    """读回生产任务单为契约对象。with_lines=False 时只取单头（列表页更快）。"""
    sql = "SELECT * FROM task_sheets WHERE 1=1"
    params: list = []
    if order_id is not None:
        sql += " AND order_id = ?"
        params.append(order_id)
    if task_no:
        sql += " AND task_no = ?"
        params.append(task_no)
    if keyword:
        sql += (" AND (task_no LIKE ? OR customer LIKE ? OR project_name LIKE ?"
                " OR product_name LIKE ? OR salesman LIKE ?)")
        params += [f"%{keyword}%"] * 5
    sql += " ORDER BY task_no, page_no LIMIT ?"
    params.append(max(1, limit))

    out: list[TaskSheet] = []
    heads = conn.execute(sql, params).fetchall()
    # 一次性建好 file_id → 路径的索引：380 张任务单逐张回查会打 380 次库
    src_by_file = _files_src_paths(conn, [h["file_id"] for h in heads])
    # 明细也成批取（2026-10-04 W10：原先每张任务单一条，380 张就是 380 条）
    lines_by_sheet: dict[int, list] = {}
    if with_lines:
        for part in chunks([int(h["id"]) for h in heads]):
            for r in conn.execute(
                f"SELECT * FROM task_lines WHERE task_sheet_id IN ({holes(len(part))}) ORDER BY id",
                part,
            ):
                lines_by_sheet.setdefault(int(r["task_sheet_id"]), []).append(r)
    for head in heads:
        fid = head["file_id"]
        sheet = TaskSheet(
            source_file=src_by_file.get(int(fid), "") if fid is not None else "",
            page_no=head["page_no"], task_no=head["task_no"],
            quality_grade=head["quality_grade"], customer=head["customer"],
            project_name=head["project_name"], salesman=head["salesman"],
            order_date=head["order_date"], delivery_date=head["delivery_date"],
            packaging=head["packaging"], product_name=head["product_name"],
            process_flow=json.loads(head["process_flow_json"] or "[]"),
            remark_raw=head["remark_raw"], total_qty=head["total_qty"],
            total_area_m2=head["total_area_m2"], total_perimeter_m=head["total_perimeter_m"],
        )
        if with_lines:
            for r in lines_by_sheet.get(int(head["id"]), ()):
                sheet.lines.append(TaskLine(
                    seq=r["seq"], glass_no=r["glass_no"], width_mm=r["width_mm"],
                    height_mm=r["height_mm"], qty=r["qty"], area_m2=r["area_m2"],
                    perimeter_m=r["perimeter_m"], process_req=r["process_req"],
                    flow_card=r["flow_card"],
                ))
        out.append(sheet)
    return out


def backfill_task_sheet_orders(conn: sqlite3.Connection) -> str:
    """给历史任务单补 order_id（原先导入时没传，全表恒 NULL）。

    判据与核对引擎的软关联同源：任务单的楼层编号（剥掉「·1孔」这类修饰）
    只要与某订单料单的玻璃编号有交集，就归到那个订单。对不上的**保持 NULL**，
    不猜（铁律 3）。返回中文结果供 CLI/界面显示。
    """
    from bll.check.rules import norm_glass_no

    orphans = conn.execute(
        "SELECT id FROM task_sheets WHERE order_id IS NULL"
    ).fetchall()
    if not orphans:
        return "所有任务单都已归属订单，无需补录。"

    # 订单 → 该订单料单里的玻璃编号集合
    order_nos: dict[int, set[str]] = {}
    for r in conn.execute(
        "SELECT ml.order_id AS oid, l.glass_no AS gno FROM material_lines l"
        " JOIN material_lists ml ON ml.id = l.material_list_id"
        " WHERE ml.order_id IS NOT NULL AND l.glass_no != ''"
    ):
        norm = norm_glass_no(r["gno"])
        if norm:
            order_nos.setdefault(int(r["oid"]), set()).add(norm)
    if not order_nos:
        return f"有 {len(orphans)} 张任务单没有归属，但库里没有挂到订单的料单可供比对。"

    # 无归属任务单的楼层编号成批取（2026-10-04 W10：原先每张一条）
    orphan_ids = [int(row["id"]) for row in orphans]
    nos_by_sheet: dict[int, set[str]] = {}
    for part in chunks(orphan_ids):
        for r in conn.execute(
                f"SELECT task_sheet_id, glass_no FROM task_lines WHERE task_sheet_id IN ({holes(len(part))})",
                part):
            nos_by_sheet.setdefault(int(r["task_sheet_id"]), set()).add(norm_glass_no(r["glass_no"]))

    # 按归到的那一单分组写：一单一条 UPDATE … IN（PyMySQL 的 executemany 只把 INSERT 并成一条，
    # UPDATE 照样逐行一个来回）
    by_order: dict[int, list[int]] = {}
    for sheet_id in orphan_ids:
        nos = set(nos_by_sheet.get(sheet_id, ()))
        nos.discard("")
        if not nos:
            continue
        hit = next((oid for oid, pool in order_nos.items() if nos & pool), None)
        if hit is not None:
            by_order.setdefault(hit, []).append(sheet_id)
    linked = 0
    for hit, sheet_ids in by_order.items():
        for part in chunks(sheet_ids):
            conn.execute(f"UPDATE task_sheets SET order_id = ? WHERE id IN ({holes(len(part))})",
                         (hit, *part))
        linked += len(sheet_ids)
    conn.commit()
    rest = len(orphans) - linked
    if not linked:
        return f"{len(orphans)} 张任务单都没能与料单对上编号，仍无归属（可能属于别的工程）。"
    return f"已把 {linked} 张任务单归到对应订单；另有 {rest} 张没对上编号，保持无归属。"
