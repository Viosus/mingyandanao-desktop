r"""把已登记的文件**重新解析**一遍（取件经 `blobs.materialize`，云端为真），结果绑回原有的
file_id 与单号（2026-09-07）。

为什么要有这个工具
------------------
解析器修好之后，库里那些「当初没读出来」的文件不会自己变好：`files` 行还在、
`contracts` / `material_lists` 还是空的。而且原件常常已经不在原路径上了
（真实情况：三份单据的 `src_path` 在 `F:\custom_app\...`，那块盘早就不在），
用户在界面上重导也找不到文件——当时**归档副本一直在**，所以最初是拿归档副本重解析。
2026-09-12 起取件改走 `blobs.materialize`（云端对象为真、本机只是缓存：真库 79 份里 78 份
本机没有实体，只看归档副本等于什么都没做），2026-09-15 起导入也不再写归档副本。

所以这个工具做的是「把这份文件取回来重解析、结果写回原来那条档案」，而**不是**再导入一遍：
- 不新建 `files` 行（重新 import_file 会因 src_path 不同而多出一条同 sha 的重复档案）；
- 不重新归档；已在云端的不重传（文件一个字节没变，没必要）。**例外**：`--apply` 时，还没上云、
  本机又有本体（或取件网址）的那几份，`materialize` 取件第一步会先补传并回填 `files.oss_key`
  （本机有实体时连带 `mtime` / `size_bytes`）。**`--list` 与 `--dry-run` 不补传、一个字都不写库**
  （2026-09-25 P9：原先它们也走补传，却打印「一个字都不写」），没上云的只读本机那份；
- `save_*` 按 (order_id, file_id) 覆盖重写，跑几遍结果都一样。

一并清掉**误判留下的空壳**：合同 PDF 从前被当成生产任务单，会留下一张 0 明细行的
任务单；这份文件重判成合同后，那张空壳任务单跟着删（只删由这份文件产生的）。

料单沿用文件原有的挂单；**合同挂哪一单由合同号决定**，与 `_import_contract` 同一条规矩
（它根本不理传进来的 order_id）。否则会留下「甲客户的单上挂着乙客户的合同」——真实踩到：
金昌达的合同 PDF 当初被当成任务单导进了廊坊顺捷那一单。改挂会在结果里逐条说明。

边界（照 CLAUDE.md 数据口径）
- 只读写 ERPF 自己的 `erpf_*` 表，**综合管理系统的表一张不碰**；
- 不删业务数据，除了上面那种「由本工具重判的文件自己产生的空壳任务单」；
- `materialize` 取不到的（没上云本机也没有、云存储没配好、云端没取回来、哈希对不上），
  把它给的那句原因原样报出来（「取不到文件：…」），跳过，不猜。

用法
    python tools/reparse_files.py --list                 看库里每份文件现在判成什么
    python tools/reparse_files.py --dry-run [--id N …]   只说会怎么改，库一个字都不写（不补传）
    python tools/reparse_files.py --apply   [--id N …]   真改（逐份打印结果）
不给 --id 就是全部「可自动解析」的文件。退出码：0 正常 / 1 有文件没处理成 / 2 连不上库。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _say(text: str) -> None:
    print(text, flush=True)


def _connect():
    from bll.store import db, dbapi

    try:
        return db.connect()
    except dbapi.DbUnavailable as exc:
        _say(str(exc))
        sys.exit(2)


#: 试跑 / 列清单遇到「还没上云、只有取件网址」的行时的说明：`--apply` 会从网址取件并补传，
#: 试跑不去取（取了就得落缓存、补传就得写库）——这一行按「跳过」算，不算「没处理成」
URL_DEFERRED = "只有取件网址：试跑与列清单不去取（--apply 时从网址取件并补传）"


def _readable_copy(conn, row, *, may_upload: bool) -> tuple[Path | None, str]:
    """这份文件在本机哪儿能读到，**需要时从云端取回**。返回 (路径, 中文说明)；取不到路径为 None。

    2026-09-12 改走 `blobs.materialize`：在此之前只看 `archive_path` / `src_path`，
    于是**只在云端那些文件一律判成「找不到」**——真库 79 份里 78 份本机没有实体，
    重解析等于什么都没做。取件不改归档、不回写 `archive_path`。

    **`may_upload=False`（`--list` / `--dry-run`）一个字都不写库**（2026-09-25 P9 验收查出）：
    `materialize` 对还没上云、本机又有本体或取件网址的那几份，第一步会先补传并回填
    `files.oss_key`（连带 `mtime` / `size_bytes`）再提交——而试跑当着人的面打印「一个字都不写」，
    这是「验证动作改了生产数据」的同一类事故。所以试跑遇到没上云的只读本机那份（只读、不补传），
    本机也没有就如实说取不到；只有 `--apply` 才走补传。已在云端的行照常经 `materialize` 取件
    （那条路零写库，只往本机缓存目录落一份）。
    """
    from bll.store import blobs

    if not may_upload:
        full = blobs._full_row(conn, dict(row))  # noqa: SLF001 - 同仓工具，与取件同一套判据
        if not str(full.get("oss_key") or "").strip():
            local = blobs._local_path_of(full)   # noqa: SLF001
            if local:
                return Path(local), "这份还没上云；试跑只读本机那份、不补传（--apply 时才补传）"
            src = str(full.get("src_path") or "").strip().lower()
            if src.startswith(("http://", "https://")):
                # 只有取件网址：--apply 会从网址取件并补传，试跑不去取——这不是「没处理成」
                return None, URL_DEFERRED
            return None, "这份还没上云，本机也找不到；试跑不补传、不下载（--apply 时会补传或说清原因）"
    path, said = blobs.materialize(conn, dict(row))
    if not path:
        return None, said
    return Path(path), said


def _classify(path: Path) -> tuple[str, object, str]:
    """判这份文件是什么。返回 (doc_kind, 已解析对象, 格式)；认不出 doc_kind 为空串。"""
    from bll.parsers.registry import detect_format
    from bll.sources.importer import _sniff_xls  # noqa: PLC2701 - 同仓工具，共用同一套判据
    from bll.sources.scanner import can_auto_parse, classify_doc_kind

    fmt = detect_format(path)
    if not can_auto_parse(fmt):
        return "", None, fmt
    if fmt in ("xls", "xlsx"):
        kind, parsed = _sniff_xls(path, classify_doc_kind(path.name))
        return kind, parsed, fmt
    if fmt == "pdf_text":
        from bll.parsers.pdf_contract import is_contract_pdf, parse_contract_pdf

        if is_contract_pdf(path):
            return "contract", parse_contract_pdf(path), fmt
    return "", None, fmt


def _drop_phantom_task_sheets(conn, file_id: int) -> int:
    """删掉这份文件从前被误判成生产任务单时留下的空壳。返回删了几张。"""
    ids = [int(r[0]) for r in conn.execute(
        "SELECT id FROM task_sheets WHERE file_id = ?", (file_id,)).fetchall()]
    for tid in ids:
        conn.execute("DELETE FROM task_lines WHERE task_sheet_id = ?", (tid,))
        conn.execute("DELETE FROM task_sheets WHERE id = ?", (tid,))
    return len(ids)


def _drop_stale_bindings(conn, file_id: int, order_id) -> int:
    """删掉这份文件挂在**别的单**下的旧解析结果。返回删了几条。

    `save_contract` / `save_material_list` 的去重键都带 order_id，改挂之后旧单下那份
    不会自己消失——真实踩到：金昌达合同从 347 改挂到 350，347 下面还留着一份合同
    和 3 行明细。改挂必须连带清干净，否则一份文件在两张单上各算一次钱。

    比对在 Python 侧做，不写 `order_id IS NOT ?`——那是 SQLite 专有写法，MySQL 上 1064
    （见 `bll/store/stores.py::_order_scope`）。
    """
    dropped = 0
    for row in conn.execute("SELECT id, order_id FROM material_lists WHERE file_id = ?",
                            (file_id,)).fetchall():
        if row["order_id"] != order_id:
            conn.execute("DELETE FROM material_lines WHERE material_list_id = ?", (row["id"],))
            conn.execute("DELETE FROM material_lists WHERE id = ?", (row["id"],))
            dropped += 1
    for row in conn.execute("SELECT id, order_id FROM contracts WHERE file_id = ?",
                            (file_id,)).fetchall():
        if row["order_id"] != order_id:
            conn.execute("DELETE FROM contracts WHERE id = ?", (row["id"],))
            dropped += 1
    return dropped


def _reparse_one(conn, row, *, apply: bool) -> tuple[str, str]:
    """重解析一份文件。返回 (ok / skip / fail, 中文说明)。

    `skip` 是**按规矩不该解析**的（扫描件与图片永远不自动入库，CLAUDE.md 铁律：
    qwen-vl 实测会把供需方认反、编造公司名），不是失败，不进失败计数。
    """
    from bll import readout
    from bll.sources.importer import contract_order_id, save_contract_pieces
    from bll.sources.scanner import can_auto_parse
    from bll.store import stores

    fid = int(row["id"])
    path, why = _readable_copy(conn, row, may_upload=apply)
    if path is None and why == URL_DEFERRED:
        return "skip", f"#{fid} {why}"
    if path is None:
        return "fail", f"#{fid} 取不到文件：{why or row['src_path']}"

    doc_kind, parsed, fmt = _classify(path)
    if not doc_kind and not can_auto_parse(fmt):
        return "skip", f"#{fid} {path.name}：{fmt} 按规矩不自动解析，只留档案"
    if not doc_kind:
        return "fail", f"#{fid} {path.name}：还是读不出是什么单据（格式 {fmt}），没动它"

    order_id = row["order_id"]
    if doc_kind == "contract":
        n = len(parsed.price_rows)
        note = f"合同「{parsed.contract_no or '未提供合同号'}」，价档 {n} 行"
    else:
        n = sum(len(s.lines) for s in parsed.sheets)
        note = f"料单 {n} 行"
    if not apply:
        tail = f"　[{why}]" if why else ""      # 取件说了什么也印出来（从云端取回 / 读的是本机那份）
        return "ok", f"#{fid} {path.name}：会重判为{note}（合同号 {order_id or '未挂单'}）{tail}"

    kind = ("contract_pdf" if fmt.startswith("pdf") else "contract_xls") \
        if doc_kind == "contract" else "material_xls"
    dropped = 0
    moved = ""
    if doc_kind == "contract":
        # 合同挂哪一单由**合同号**决定，与 `_import_contract` 同一条规矩。沿用文件原有的
        # 挂单会留下「甲客户的单上挂着乙客户的合同」：真实踩到——金昌达的合同 PDF 当初被
        # 当成任务单导进了廊坊顺捷那一单。
        #
        # 2026-09-08 改走 `importer.contract_order_id`（与导入链路同一份口径）：**无号合同
        # 不再每跑一次 --apply 就新建一张单**。原先它落到 upsert_order 的无条件 INSERT，
        # 反复 --apply 就反复新建、UPDATE files 改挂过去、_drop_stale_bindings 把上一张单下
        # 的合同删掉——一路留空壳单（CLAUDE.md 记的 340 张空壳单是同类事故）。
        # 无号时按「认文件（这份文件现在挂在哪一单）→ 认传进来的 order_id」收敛，
        # 对本工具而言 files.order_id 就是那个「当前单」，所以重跑幂等。
        was = order_id
        order_id, _no_no = contract_order_id(conn, path, parsed, order_id)
        if was != order_id:
            conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (order_id, fid))
            moved = f"；从单 {was or '未挂单'} 改挂到按合同号定的单 {order_id}"
        stale = _drop_stale_bindings(conn, fid, order_id)
        if stale:
            moved += f"，清掉旧单下的陈行 {stale} 条"
        stores.save_contract(conn, parsed, order_id=order_id, file_id=fid)
        pieces = save_contract_pieces(conn, path, fmt, order_id, fid)
        if pieces:
            note += f"，另存逐片明细 {pieces} 行"
        # 读数快照也一并刷新（2026-09-08）：提货方式与条款原文只存在这里，
        # 合同表单与「从文件读出来的信息」面板都指着它
        readout.save_readout(conn, fid, readout.contract_snapshot(parsed, piece_lines=pieces))
        dropped = _drop_phantom_task_sheets(conn, fid)
    else:
        stores.save_material_list(conn, parsed, order_id=order_id, file_id=fid)
        readout.save_readout(conn, fid, readout.material_snapshot(parsed))
    conn.execute("UPDATE files SET kind = ?, doc_kind = ?, parse_status = 'parsed'"
                 " WHERE id = ?", (kind, doc_kind, fid))
    conn.commit()
    tail = f"；顺带删掉误判留下的空壳任务单 {dropped} 张" if dropped else ""
    return "ok", (f"#{fid} {path.name}：已重判为{note}"
                  f"（合同号 {order_id or '未挂单'}）{moved}{tail}")


def _rows(conn, ids: list[int]):
    sql = ("SELECT id, order_id, src_path, archive_path, kind, doc_kind, parse_status"
           " FROM files ORDER BY id")
    rows = conn.execute(sql).fetchall()
    if ids:
        return [r for r in rows if int(r["id"]) in ids]
    # 不指定就跳过云端图纸这类明摆着不用解析的
    return [r for r in rows if str(r["kind"] or "") != "url"]


def list_files(conn) -> int:
    counts = {t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
              for t in ("contracts", "material_lists", "material_lines",
                        "task_sheets", "task_lines")}
    _say("库里现有：" + "、".join(f"{k} {v} 行" for k, v in counts.items()))
    _say("")
    for row in _rows(conn, []):
        got, why = _readable_copy(conn, row, may_upload=False)
        if got is not None:
            here = "有"
        elif why == URL_DEFERRED:
            here = "只有取件网址（列清单不去取，--apply 时取）"
        else:
            here = f"**取不到**（{why}）"
        _say(f"#{int(row['id']):>3} 判类={str(row['doc_kind'] or '—'):<14}"
             f" 存法={str(row['kind'] or '—'):<14} 状态={str(row['parse_status'] or '—'):<11}"
             f" 合同号={row['order_id'] or '—'} 文件{here}")
        _say(f"      {row['src_path']}")
    return 0


def reparse(conn, ids: list[int], *, apply: bool) -> int:
    rows = _rows(conn, ids)
    if not rows:
        _say("没有要处理的文件。")
        return 0
    _say(("真改：" if apply else "试跑（库一个字都不写、不补传；已在云端的会取到本机缓存来读）：")
         + f"{len(rows)} 份文件")
    failed = 0
    for row in rows:
        status, note = _reparse_one(conn, row, apply=apply)
        _say(("  ! " if status == "fail" else "  ") + note)
        failed += int(status == "fail")
    if apply:
        counts = {t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
                  for t in ("contracts", "material_lists", "material_lines",
                            "task_sheets", "task_lines")}
        _say("改完，库里现有：" + "、".join(f"{k} {v} 行" for k, v in counts.items()))
    if failed:
        _say(f"有 {failed} 份没处理成（上面带 ! 的），请人工看一眼。")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--id", action="append", type=int, default=[])
    args = p.parse_args(argv)

    if not (args.list or args.dry_run or args.apply):
        p.print_help()
        return 1
    conn = _connect()
    try:
        if args.list:
            return list_files(conn)
        return reparse(conn, args.id, apply=args.apply)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
