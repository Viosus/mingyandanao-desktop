r"""开发机补原件工具：给公司库里**还没挂原件**的知识页补上原来那一份文件（2026-11-08，计划第四节「其余补法」、第二节末）。

用户 2026-11-07：「现在知识库所有的知识都没有储存原来的格式……所以需要 oss 的一个新分区存储」。新版导入的每一份都当场存原件；
发版之前就在公司库里的那几十页（「从文件导入」/ `.erpfkb.md` 进来的）要有人拿手上的原件补上，这个工具就是那一趟。
**不随安装包发**（安装包里的 tools 只有装机向导）。计划与落库都在 `bll/knowledge/backfill.py`，这里只读参数、核公司与桶、打印。

用法（缺省只列计划，库与云存储一个字都不写；加 --apply 才写）
    python tools/kb_attach_originals.py --company <公司标识> --bucket <桶名> --dir <放原件的文件夹> [--dir …]
    python tools/kb_attach_originals.py … --map <页编号>=<文件>     人指定：这一页的原件就是这一份（可以给好几个）
    python tools/kb_attach_originals.py … --note                     补记原件指纹（挂原件的时候两张分类表还没建的那几页）
    python tools/kb_attach_originals.py … --relink                   原件那一行被老版本删掉 / 改掉的：按记着的指纹从云上找回来挂上
    python tools/kb_attach_originals.py … --copy-legacy              挂着资源页业务文件的老页：拷一份进知识库分区
几样可以一起给；一起 --apply 时先按文件补、再拷老原件、再挂回、最后补记指纹，每一步都照上一步写完之后的样子重列。

几道闸（都在动库之前；对不上什么都不做，退出码 2）：
- `--company` 必须正是这台电脑登录的公司（令牌里的公司）、`--bucket` 必须正是它配的云存储桶——登录时几份配置一起取回，
  其中一份没取成时本机还留着上一家的那一份，补原件就是把这一家的文件放进别家的桶；程序认不出桶是谁家的，只能对人说的；
- 连上的必须是公司云数据库（`data_root` 写错时程序会静默开一个本机空库，2026-09-11 那一次）；
- 外协、看不到公司知识库、岗位用不了「公司知识」「行业通识」的不行；`--apply` 还要「维护知识库」。

认哪一页（`backfill.plan_files` 交给 `originals.plan_backfill`）：认法 ①～④（内容指纹、原件指纹、来历文件名——只差 .doc / .docx / .wps
也算、同名同文）再加标准号（文件名里任何位置的「GbT 11944」「GB_T 15763.3」「GB-T 15763.2」「GBT+15763.1」都认，
`originals.standard_code`）与归一标题；**只认唯一**；要点页跟着全文页；同一份内容放在两个文件夹里只算一份；
来历逐字写着 .doc、手上 .doc 与另存的 .docx 都有的用 .doc。来历写的名字和配上的文件不是逐字同一个的那几行（.doc 页配另存的 .docx）
摆出来历写的名字，列完计划先看这几行。

退出码：0 正常 / 1 `--apply` 时有几行没做成（挂上了、原件却还没上云的也算，那一行说原因）/ 2 闸门没过、参数不对、连不上库。
全程不回显任何密钥。
import 这个模块不做任何事（不改 import 路径、不连库、不联网）：用例拿它的函数逐个换掉碰外面的那几样再跑 `main`。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _ensure_import_path() -> None:
    """直接 `python tools/kb_attach_originals.py` 时把仓库根放进 import 路径（只在 `main` 里做）。"""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------- 碰外面的那几样（用例逐个换掉）

def _say(text: str) -> None:
    print(text, flush=True)


def _identity():
    """这台电脑现在是谁（令牌里的公司就在这里面）。"""
    from bll.auth import service

    return service.current_identity()


def _oss_config():
    """这台电脑配的云存储（不要求可用）与配置里写的公司标识（有的话）。"""
    from bll.config import load_oss_config
    from bll.store import oss

    raw = load_oss_config() or {}
    return oss.OssConfig.from_dict(raw), str(raw.get("server_id") or "").strip()


def _oss_client():
    from bll.store import oss

    return oss.load_client()


def _connect():
    from bll.store import db

    return db.connect()


def _cloud_refusal(conn) -> str:
    """连上的是不是公司云数据库；不是回那一句（照 `db.connection_status` 说原因），空串 = 是。"""
    from bll.store import db, dbapi

    if dbapi.is_mysql(conn):
        return ""
    try:
        reason = str(db.connection_status(conn).get("reason") or "")
    except Exception:  # noqa: BLE001 - 说不出原因也照样不放行
        reason = ""
    reason = reason.strip().rstrip("。")
    return f"现在连的不是公司云数据库（{reason or '未提供'}），什么都没做。"


def _where(conn) -> str:
    """连的是哪个库（摆在计划的第一行，人对一眼）。"""
    from bll.store import db, dbapi

    if not dbapi.is_mysql(conn):
        return "本机库"
    try:
        st = db.connection_status(conn)
    except Exception:  # noqa: BLE001
        return "未提供"
    return f"{st.get('host') or '未提供'} / {st.get('database') or '未提供'}"


def _read_text(path):
    """认法 ④ 要的全文：同「从文件导入」读这一份的那一套（`doc_import.from_file`）；读不出回 None。"""
    from bll.knowledge.doc_import import from_file

    got = from_file(path)
    return got.page.body if got.ok and got.page is not None else None


# ---------------------------------------------------------------- 参数

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kb_attach_originals.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--company", default="", metavar="公司标识", help="这台电脑登录的公司（对不上什么都不做）")
    p.add_argument("--bucket", default="", metavar="桶名", help="这台电脑配的云存储桶（对不上什么都不做）")
    p.add_argument("--dir", action="append", default=[], metavar="文件夹",
                   help="放原件的文件夹，连子文件夹一起看；可以给好几个")
    p.add_argument("--map", action="append", default=[], metavar="页编号=文件", help="人指定这一页的原件；可以给好几个")
    p.add_argument("--note", action="store_true", help="补记原件指纹")
    p.add_argument("--relink", action="store_true", help="按记着的原件指纹从云上找回原件、重新挂上")
    p.add_argument("--copy-legacy", action="store_true", help="挂着资源页业务文件的老页：拷一份进知识库分区")
    p.add_argument("--apply", action="store_true", help="真写（缺省只列计划，一个字不写）")
    return p


# ---------------------------------------------------------------- 打印

def _page(p) -> str:
    return f"「{p.title}」（编号 {p.db_id}）"


def _pages(pages) -> str:
    head = "、".join(_page(p) for p in pages[:3])
    return head + (f" 等 {len(pages)} 页" if len(pages) > 3 else "")


def _pairing_line(row) -> str:
    from bll.knowledge import backfill
    from bll.store.customer_overview import size_text

    size = f"（{size_text(row.size)}）" if row.size is not None else ""
    if row.page is None:
        return f"「{row.name}」{size}：{row.said or '没配上。'}"
    parts = [f"「{row.name}」{size}配给{_page(row.page)}", f"认法：{backfill.how_zh(row.how)}"]
    if row.followers:
        parts.append("要点页一起挂：" + "、".join(f"编号 {p.db_id}" for p in row.followers))
    if row.source_name:
        parts.append(f"来历写的是「{row.source_name}」")
    return "　".join(parts)


def _relink_line(row) -> str:
    if row.file_id is not None:
        return f"{_pages(row.pages)}：库里还在那一行原件（编号 {row.file_id}），挂回去"
    if row.key:
        return f"{_pages(row.pages)}：云上找着「{row.key}」，取回来重新登记一行挂上"
    return f"{_pages(row.pages)}：{row.said or '找不回来。'}"


def _legacy_line(row) -> str:
    if row.said:
        return f"{_pages(row.pages)}：{row.said}"
    return f"{_pages(row.pages)}：挂着资源页那一份「{row.name}」（文件编号 {row.file_id}），拷一份进知识库分区"


def _note_line(row) -> str:
    return f"{_pages(row.pages)}：记上原件「{row.name or '未提供'}」的指纹"


def _apply_each(title: str, rows, act, label) -> int:
    """逐行照计划写，逐行说结果；返回没做成的行数。一行要写的都没有就什么都不说。"""
    if rows:
        _say(f"{title}，写：")
    bad = 0
    for row in rows:
        ok, said = act(row)
        _say(f"  {label(row)}：{said}")
        bad += 0 if ok else 1
    return bad


# ---------------------------------------------------------------- 主流程

def _reload(conn):
    from bll.knowledge import backfill

    lib, why = backfill.load_library(conn)
    if why:
        _say(why)
    return lib


def _run(conn, client, args, files, maps, *, who: str) -> int:
    from bll.knowledge import backfill

    lib, why = backfill.load_library(conn)
    if why:
        _say(why)
        return 2
    _say(f"公司「{args.company}」　桶「{args.bucket}」　库：{_where(conn)}")
    _say(f"公司知识共 {len(lib.pages)} 页，其中没挂原件的 {len(lib.missing)} 页。")
    if lib.truncated:
        _say(f"公司知识页超过 {backfill.PAGE_LIMIT} 页，只看了最新的 {backfill.PAGE_LIMIT} 页。")
    if not getattr(lib.shelf, "ok", False):
        _say(lib.shelf.said)
    bad = 0
    taken: set[int] = set()

    if args.dir or args.map:
        rows = backfill.plan_files(conn, lib, files, maps=maps, read_text=_read_text)
        paired = [r for r in rows if r.page is not None]
        _say(f"按文件补原件：{len(rows)} 份文件，配上 {len(paired)} 份。")
        for row in rows:
            _say("  " + _pairing_line(row))
        odd = [r for r in paired if r.source_name]
        if odd:
            _say(f"其中 {len(odd)} 份配上的文件和来历写的名字不是同一个，先看这几行："
                 + "、".join(f"「{r.name}」" for r in odd))
        if args.apply:
            bad += _apply_each("按文件补原件", paired,
                               lambda r: backfill.apply_pairing(conn, r, client=client, updated_by=who),
                               lambda r: f"「{r.name}」")
            lib = _reload(conn)
            if lib is None:
                return 1
        else:
            taken |= {p.db_id for r in paired for p in (r.page, *r.followers)}

    if args.copy_legacy:
        rows = backfill.plan_legacy(conn, lib, skip=taken)
        todo = [r for r in rows if not r.said]
        _say(f"老原件拷进知识库分区：{len(rows)} 份，能拷 {len(todo)} 份。")
        for row in rows:
            _say("  " + _legacy_line(row))
        if args.apply:
            bad += _apply_each("老原件拷进知识库分区", todo,
                               lambda r: backfill.apply_legacy(conn, r, client=client, updated_by=who),
                               lambda r: _pages(r.pages))
            lib = _reload(conn)
            if lib is None:
                return 1
        else:
            taken |= {p.db_id for r in todo for p in r.pages}

    if args.relink:
        if not getattr(lib.shelf, "ok", False):
            _say("重新挂回：两张分类表读不出（见上），没有记着的原件指纹可推，这一步做不了。")
        else:
            rows = backfill.plan_relink(conn, lib, client, skip=taken)
            todo = [r for r in rows if r.file_id is not None or r.key]
            _say(f"重新挂回：{len(rows)} 份原件缺了，找得回 {len(todo)} 份。")
            for row in rows:
                _say("  " + _relink_line(row))
            if args.apply:
                bad += _apply_each("重新挂回", todo,
                                   lambda r: backfill.apply_relink(conn, r, client=client, updated_by=who),
                                   lambda r: _pages(r.pages))
                lib = _reload(conn)
                if lib is None:
                    return 1
            else:
                taken |= {p.db_id for r in todo for p in r.pages}

    if args.note:
        if not getattr(lib.shelf, "ok", False):
            _say("补记原件指纹：两张分类表读不出（见上），记不进去，这一步做不了。")
        else:
            rows = backfill.plan_note(lib, skip=taken)
            _say(f"补记原件指纹：{sum(len(r.pages) for r in rows)} 页要记。")
            for row in rows:
                _say("  " + _note_line(row))
            if args.apply and rows:
                done, total, said = backfill.apply_note(conn, rows, updated_by=who)
                _say(f"补记原件指纹，写：记上 {done} 页（要记 {total} 页）。" + (f" {said}" if said else ""))
                bad += total - done

    if not args.apply:
        _say("以上只是计划，库与云存储一个字都没写（加 --apply 才写）。")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    _ensure_import_path()
    args = _parser().parse_args(argv)
    if not (args.dir or args.map or args.note or args.relink or args.copy_legacy):
        _say("没给要做什么：--dir、--map、--note、--relink、--copy-legacy 至少给一样。")
        return 2

    from bll import errtext
    from bll.knowledge import backfill, originals

    files, problems = backfill.collect_files(args.dir)
    maps, map_problems = backfill.parse_maps(args.map)
    if problems or map_problems:
        for line in [*problems, *map_problems]:
            _say(line)
        _say("参数不对，什么都没做。")
        return 2
    ident = _identity()
    cfg, cfg_company = _oss_config()
    why = backfill.company_refusal(ident, cfg, company=args.company, bucket=args.bucket, cfg_company=cfg_company)
    if why:
        _say(why)
        return 2
    why = backfill.access_refusal(write=args.apply)
    if why:
        _say(f"{why.rstrip('。')}，什么都没{'写' if args.apply else '做'}。")
        return 2
    if args.apply and (files or maps or args.relink or args.copy_legacy) and not originals.settings()["enabled"]:
        _say("知识库原件的开关关着（knowledge.yaml 的 originals.enabled），什么都没写。")
        return 2
    try:
        conn = _connect()
    except OSError as exc:
        _say(f"连不上公司数据库：{errtext.said(exc).rstrip('。')}。")
        return 2
    try:
        why = _cloud_refusal(conn)
        if why:
            _say(why)
            return 2
        client = _oss_client()
        if client is None:
            _say("云存储没配好，什么都没做。")
            return 2
        who = f"补原件工具（{getattr(ident, 'username', '') or '未提供'}）"
        return _run(conn, client, args, files, maps, who=who)
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - 关不上就算了
            pass


if __name__ == "__main__":
    raise SystemExit(main())
