"""把一家公司知识库里指定的几页复制进另一家公司的库（2026-11-16，明之言对客演示准备）。

用户：「知识库可以从锦绣前程照搬」，看过清单后选「只拷公开与通用的」——国标原文、不带厂名的通用资料；
那一家自己的作业指导书 / 设备能力 / 内控标准 / 报价单 / 比对样例 / 客户档案 / 个人记忆一律不拷（不能出现那一家的数据）。

    python tools/copy_knowledge_pages.py --from <源 db.yaml> --to <目标 db.yaml> --ids 10 11 12          # 只列计划，一个字不写
    python tools/copy_knowledge_pages.py --from <源> --to <目标> --ids 10 11 12 --apply --by "某某（账号）"

抄什么、不抄什么（照 `tools/copy_company_rules.py` 的口径）：
- 只抄 `--ids` 点名的页，而且只抄**公司共享、已确认**的 `reference` / `doc` / `case`；
  规则（规则在规则中心，这张表里的旧规则行早就不读了，要抄用 copy_company_rules）、客户档案、样例、个人记忆、
  绑在某个客户上的页一律不抄、列出来。
  绑在客户上的页加 `--keep-customer` 才抄，照旧绑在同一个客户名上（2026-12-12：锦绣前程的「天津信义浮法镀膜线主推膜系
  热工参数表」绑在客户信义玻璃（天津）上，中融也做信义的单；绑着的要点页只在原文或问话提到这一家时才带，参考资料照旧按问题检索）。
  计划里每一页写明绑在哪个客户上。
- 页里（标题 / 正文 / 出处 / 匹配词 / 章节路径）还写着源头那一家的名字或代号（`--names`）的不抄、列出来——不替人改字。
- 目标库里已经有同名（同 slug）的公司共享页：一字不差的跳过，不一样的**不动**、列出来（不替那一家决定用哪一份）。
- 抄过去当场「已确认」；`file_id` 清空（那是源库里原件的编号，在目标库里指的是别的文件或者不存在）；
  `updated_by` 缺省**留空**——它会作为「谁录的」出现在电脑版知识库与手机纪要「相关知识」的出处里（App 上显示「XX 录入」），
  写「从某某复制」就把源头那一家的名字印到了另一家的界面上（2026-11-16 真踩到过，事后清掉）。要记就给 `--by` 一个本厂的名字。
  向量不在库里（各台电脑本机现补），不用管。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TABLE = "knowledge_pages"
#: 能抄的页种类：专业知识。规则 / 客户档案 / 样例 / 个人记忆是那一家自己的东西
ALLOWED_KINDS = ("reference", "doc", "case")
#: 缺省算作「源头那一家」的名字与代号（不区分大小写）
DEFAULT_NAMES = ("锦绣", "jxqc", "青县")
_TEXT_COLS = ("title", "body", "source_ref", "match_terms", "heading_path", "slug")


def _load_cfg(path: str) -> dict:
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or str(data.get("engine") or "").lower() != "mysql":
        raise SystemExit(f"{path} 不是公司云库的 db.yaml")
    return data


def _connect(cfg: dict):
    from bll.store import db

    return db._open_mysql(cfg)


def _named(row) -> str:
    return f"「{row['title']}」（编号 {row['id']}）"


def plan(src, dst, ids, *, names=DEFAULT_NAMES, keep_customer: bool = False) -> tuple[list[dict], list[str], list[str]]:
    """(要抄的页, 跳过的话, 不抄 / 不动的话)。只读，两个库一个字不写。"""
    copies: list[dict] = []
    same: list[str] = []
    held: list[str] = []
    low_names = [(n, n.lower()) for n in names if n]
    for pid in ids:
        row = src.execute(f"SELECT * FROM {TABLE} WHERE id = ?", (int(pid),)).fetchone()
        if row is None:
            held.append(f"不抄：源库没有编号 {pid} 的页")
            continue
        row = dict(row)
        if str(row.get("owner") or ""):
            held.append(f"不抄：{_named(row)} 是个人的页")
            continue
        kind = str(row.get("kind") or "")
        if kind not in ALLOWED_KINDS:
            held.append(f"不抄：{_named(row)} 是「{kind}」，只抄参考资料 / 文档 / 案例（规则用 copy_company_rules）")
            continue
        if str(row.get("status") or "") != "confirmed":
            held.append(f"不抄：{_named(row)} 还不是「已确认」")
            continue
        if str(row.get("customer") or "") and not keep_customer:
            held.append(f"不抄：{_named(row)} 绑在客户「{row['customer']}」上")
            continue
        blob = " ".join(str(row.get(c) or "") for c in _TEXT_COLS).lower()
        hit = [n for n, ln in low_names if ln in blob]
        if hit:
            held.append(f"不抄：{_named(row)} 写着「{'、'.join(hit)}」")
            continue
        dup = dst.execute(f"SELECT * FROM {TABLE} WHERE owner = '' AND slug = ?", (row["slug"],)).fetchone()
        if dup is not None:
            dup = dict(dup)
            if (dup.get("title"), dup.get("body")) == (row.get("title"), row.get("body")):
                same.append(f"跳过：{_named(row)} 目标库里已经有一字不差的一页（编号 {dup['id']}）")
            else:
                held.append(f"不动：{_named(row)} 目标库里已有同名的另一页（编号 {dup['id']}），不替那一家决定用哪一份")
            continue
        copies.append(row)
    return copies, same, held


def apply(copies: list[dict], dst, *, by: str) -> list[str]:
    """写进目标库：当场已确认、file_id 清空。一页出错整批回滚。"""
    from bll import clock

    done: list[str] = []
    try:
        for row in copies:
            now = clock.now_str()
            cur = dst.execute(
                f"INSERT INTO {TABLE}(slug, owner, feature, layout, stage, doc_kind, customer, match_terms, kind,"
                " title, body, priority, status, source_ref, heading_path, file_id, updated_at, updated_by)"
                " VALUES(?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?, ?, NULL, ?, ?)",
                (row["slug"], row["feature"], row["layout"], row["stage"], row["doc_kind"], row["customer"] or "",
                 row["match_terms"], row["kind"], row["title"], row["body"], int(row["priority"] or 2),
                 row["source_ref"], row["heading_path"], now, by))
            done.append(f"{_named(row)} → 编号 {int(cur.lastrowid)}")
        dst.commit()
    except Exception:
        dst.rollback()
        raise
    return done


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="src", required=True, help="源公司的 db.yaml")
    ap.add_argument("--to", dest="dst", required=True, help="目标公司的 db.yaml")
    ap.add_argument("--ids", nargs="+", type=int, required=True, help="要抄的页编号（源库里的）")
    ap.add_argument("--names", default=",".join(DEFAULT_NAMES), help="页里写着就不抄的名字 / 代号，逗号分隔")
    ap.add_argument("--keep-customer", action="store_true",
                    help="绑在某个客户上的页也抄，照旧绑在同一个客户名上（缺省不抄这种页）")
    ap.add_argument("--apply", action="store_true", help="真写目标库（不带只列计划）")
    ap.add_argument("--by", default="", help="记在页上的「谁录的」（会出现在界面的出处里；缺省留空，绝不写源头那一家）")
    args = ap.parse_args(argv)
    src_cfg, dst_cfg = _load_cfg(args.src), _load_cfg(args.dst)
    if (src_cfg.get("host"), src_cfg.get("database")) == (dst_cfg.get("host"), dst_cfg.get("database")):
        print("源和目标是同一个库，停下")
        return 2
    names = tuple(s.strip() for s in args.names.replace("，", ",").split(",") if s.strip())
    src, dst = _connect(src_cfg), _connect(dst_cfg)
    try:
        copies, same, held = plan(src, dst, args.ids, names=names, keep_customer=args.keep_customer)
        print(f"点名 {len(args.ids)} 页：要抄 {len(copies)} 页，跳过 {len(same)} 页，不抄 / 不动 {len(held)} 页")
        for row in copies:
            bound = f"，照旧绑在客户「{row['customer']}」上" if str(row.get("customer") or "") else ""
            print(f"  抄：[{row['kind']}] {_named(row)}，{len(str(row['body'] or ''))} 字{bound}")
        for line in same + held:
            print("  " + line)
        if not args.apply:
            print("只列了计划，没写库（要写加 --apply）")
            return 0
        by = args.by.strip()
        hit = [n for n in names if n.lower() in by.lower()]
        if hit:
            print(f"--by 里写着「{'、'.join(hit)}」：它会作为「谁录的」印在另一家的界面上，停下")
            return 2
        done = apply(copies, dst, by=by)
        print(f"已写进目标库 {len(done)} 页：")
        for line in done:
            print("  " + line)
        return 0
    finally:
        src.close()
        dst.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
