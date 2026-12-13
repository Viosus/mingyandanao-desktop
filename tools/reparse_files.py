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

料单沿用文件原有的挂单；合同挂哪一单走 `importer.contract_order_id`，与 `_import_contract` 同一条规矩：
这份文件原先挂哪一单就还挂那一单，没挂过才另立一单（订单号空着）。2026-10-23 之前**合同挂哪一单由合同号决定**
（为挡「甲客户的单上挂着乙客户的合同」——金昌达的合同 PDF 当初被当成任务单导进了廊坊顺捷那一单）；
用户「只用订单号」之后合同上的合同号彻底不读，那一支没了。改挂会在结果里逐条说明。

边界（照 CLAUDE.md 数据口径）
- 只读写 ERPF 自己的 `erpf_*` 表，**综合管理系统的表一张不碰**；
- **知识库原件一份都不碰**（2026-11-08，`customer_overview.is_kb_original`）：`--list` 不列、`--id` 点名了也跳过；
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
    """判这份文件是什么。返回 (doc_kind, 已解析对象, 格式)；认不出 doc_kind 为空串。

    判据只此一份在 `bll/sources/reparse.classify`（2026-10-14：明言AI 的 file_parse 也用它）。那边认得生产任务单 PDF，
    **这份工具照旧只重解析合同与料单**——任务单交回空串，行为与原先逐字相同。
    总包订单包的表头 / 提料单（2026-12）照交回，由 `_reparse_wl` 办。"""
    from bll.sources.reparse import classify

    kind, parsed, fmt = classify(path)
    if kind == "task_sheet":
        return "", None, fmt
    return kind, parsed, fmt


def _drop_phantom_task_sheets(conn, file_id: int) -> int:
    """删掉这份文件从前被误判成生产任务单时留下的空壳。返回删了几张（实现在 `bll/sources/reparse`）。"""
    from bll.sources.reparse import drop_phantom_task_sheets

    return drop_phantom_task_sheets(conn, file_id)


def _drop_stale_bindings(conn, file_id: int, order_id) -> int:
    """删掉这份文件挂在**别的单**下的旧解析结果。返回删了几条（实现在 `bll/sources/reparse`）。

    `save_contract` / `save_material_list` 的去重键都带 order_id，改挂之后旧单下那份
    不会自己消失——真实踩到：金昌达合同从 347 改挂到 350，347 下面还留着一份合同
    和 3 行明细。改挂必须连带清干净，否则一份文件在两张单上各算一次钱。"""
    from bll.sources.reparse import drop_stale_bindings

    return drop_stale_bindings(conn, file_id, order_id)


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
    if doc_kind in ("procure_plan", "glass_takeoff"):
        return _reparse_wl(conn, row, path, doc_kind, parsed, apply=apply, why=why)
    if not doc_kind and not can_auto_parse(fmt):
        return "skip", f"#{fid} {path.name}：{fmt} 按规矩不自动解析，只留档案"
    if not doc_kind:
        return "fail", f"#{fid} {path.name}：还是读不出是什么单据（格式 {fmt}），没动它"

    order_id = row["order_id"]
    if doc_kind == "contract":
        n = len(parsed.price_rows)
        note = f"合同，价档 {n} 行"          # 合同号 2026-10-23 起不读
    else:
        n = sum(len(s.lines) for s in parsed.sheets)
        note = f"料单 {n} 行"
    if not apply:
        tail = f"　[{why}]" if why else ""      # 取件说了什么也印出来（从云端取回 / 读的是本机那份）
        return "ok", f"#{fid} {path.name}：会重判为{note}（{_where(conn, order_id)}）{tail}"

    kind = ("contract_pdf" if fmt.startswith("pdf") else "contract_xls") \
        if doc_kind == "contract" else "material_xls"
    dropped = 0
    moved = ""
    if doc_kind == "contract":
        # 合同挂哪一单走 `importer.contract_order_id`，与 `_import_contract` 同一条规矩（2026-10-23 起
        # 合同号不读：这份文件挂在哪一单就还挂那一单）。原先按**合同号**定，为的是挡「甲客户的单上挂着
        # 乙客户的合同」——真实踩到：金昌达的合同 PDF 当初被当成任务单导进了廊坊顺捷那一单。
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
            moved = f"；从单 {was or '未挂单'} 改挂到单 {order_id}"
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
                  f"（{_where(conn, order_id)}）{moved}{tail}")


def _reparse_wl(conn, row, path: Path, doc_kind: str, parsed, *, apply: bool, why: str) -> tuple[str, str]:
    """总包订单包的表头 / 提料单（2026-12-12 补：原先落到料单那一支、取 `parsed.sheets` 当场抛）。

    试跑只说会怎么判；`--apply` 走 `bll/sources/reparse.parse_registered`（与明言AI 的 file_parse 同一条路：
    重写类型与快照、拿掉从前当成料单读进库的那几行）。提料单的 PDF 版不读明细、只留档案，但那一行照样改记成玻璃提料单、
    拿掉从前误读进库的那几行（2026-12-12 复核：原先这里一律按「跳过」算、一个字不改，老版本照文件名记成料单的那几份
    在列清单里看着就是没得改的）。"""
    from bll.sources.importer import _wl_what  # noqa: PLC2701 - 与导入同一句

    fid = int(row["id"])
    if parsed is None:
        return _reparse_pdf_takeoff(conn, row, path, apply=apply, why=why)
    if not apply:
        tail = f"　[{why}]" if why else ""
        return "ok", f"#{fid} {path.name}：会重判为{_wl_what(doc_kind, parsed)}（{_where(conn, row['order_id'])}）{tail}"
    from bll.sources.reparse import parse_registered

    out = parse_registered(conn, fid)
    return out.status, f"#{fid} {out.said}"


def _reparse_pdf_takeoff(conn, row, path: Path, *, apply: bool, why: str) -> tuple[str, str]:
    """玻璃提料单的 PDF 版：不读明细。这一行已经是玻璃提料单、名下也没有误读进库的内容 = 没得改（skip）；
    不是的，试跑说会怎么改（ok），`--apply` 走 `parse_registered`（改记成玻璃提料单、拿掉误读的那几行、记一笔更改）。"""
    from bll.sources.reparse import misread_count, parse_registered
    from bll.store.customer_overview import doc_kind_zh

    fid = int(row["id"])
    old = str(row["doc_kind"] or "")
    misread = misread_count(conn, fid)
    if old == "glass_takeoff" and not misread:
        return "skip", f"#{fid} {path.name}：玻璃提料单的 PDF 版不读明细，只留档案"
    if not apply:
        bits = []
        if old != "glass_takeoff":
            bits.append(f"单据类型会从「{doc_kind_zh(old)}」改成「玻璃提料单」")
        if misread:
            bits.append(f"从前当成别的单据读进库的 {misread} 份内容会拿掉")
        tail = f"　[{why}]" if why else ""
        return "ok", (f"#{fid} {path.name}：玻璃提料单的 PDF 版不读明细；" + "，".join(bits)
                      + f"（{_where(conn, row['order_id'])}）{tail}")
    out = parse_registered(conn, fid)
    return ("ok" if out.status == "skip" else out.status), f"#{fid} {out.said}"


def _where(conn, order_id) -> str:
    """结果那句里「挂在哪一单」：订单号（没有写「订单号未提供」），没挂单写「未挂单」。
    原先印的是「合同号 <订单 id>」——那个数是库里的编号，不是号（2026-10-23 顺手改）。"""
    if not order_id:
        return "未挂单"
    from bll.store.order_ops import order_said_of

    return f"{order_said_of(conn, order_id)}，编号 {order_id}"


def _rows(conn, ids: list[int]):
    from bll.store.customer_overview import is_kb_original

    sql = ("SELECT id, order_id, src_path, archive_path, kind, doc_kind, parse_status"
           " FROM files ORDER BY id")
    # 知识库原件一份都不碰（2026-11-08）：点名了编号也不碰——重解析会把它改成料单 / 合同、挂到某一单上，
    # 原件就跑到业务那一边去了
    rows = [r for r in conn.execute(sql).fetchall() if not is_kb_original(r)]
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
             f" 订单编号={row['order_id'] or '—'} 文件{here}")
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
