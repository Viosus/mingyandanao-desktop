"""把一家公司生效的 AI 规则复制进另一家公司的库（2026-11-15，用户：「明之言的ai规则需要从锦绣前程这边复制」）。

规则在各家自己的库里（规则中心那几张表，`bll/rules/`），两家互不相通——这个工具是一次性把一家的规则抄一份给另一家，
抄完两边各管各的，以后谁改谁的。

    python tools/copy_company_rules.py --from <源 db.yaml> --to <目标 db.yaml>            # 只列计划，一个字不写
    python tools/copy_company_rules.py --from <源> --to <目标> --apply --by "开发机（某某账号）"

抄什么、不抄什么：
- 只抄**公司共享、正在生效**的那一版（`owner` 空、没关掉、有生效的那一版）；个人规则、等审的、关掉的不抄。
- 每条在目标库里新建一个身份（同一个 slug，随程序发的那几条的改法照旧盖住随包那条）+ 一版（标题、正文、用在哪、
  版式、阶段、级别、怎么执行、程序规则的参数逐字照抄），当场生效，记一笔审计「从 X 复制」。
- 目标库里已经有同名（同 slug）的公司规则：正文一样的跳过，不一样的**不动**、列出来给人看（不替那一家决定用哪一份）。
- 收件检查项的键是 `c<规则编号>`（`bll/inbox/custom_items`），抄过去编号变了：检查项本身照抄（新编号），
  别的规则里点名 `c<旧编号>` 的换成新编号；点名的那一项没抄过去的，那条规则不抄、列出来。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_ITEM_KEY_RE = re.compile(r"\bc(\d+)\b")
_VERSION_COLS = ("enforce", "type_code", "params_json", "title", "body", "feature", "layout", "stage", "doc_kind",
                 "priority", "source_text", "source_ref", "fingerprint")


def _load_cfg(path: str) -> dict:
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or str(data.get("engine") or "").lower() != "mysql":
        raise SystemExit(f"{path} 不是公司云库的 db.yaml")
    return data


def _connect(cfg: dict):
    from bll.store import db

    return db._open_mysql(cfg)


def _live_rules(conn) -> list[dict]:
    rows = conn.execute("SELECT id, slug, live_version_id FROM rules WHERE owner = '' AND closed = 0"
                        " AND live_version_id IS NOT NULL ORDER BY id").fetchall()
    out = []
    for r in rows:
        v = conn.execute("SELECT * FROM rule_versions WHERE id = ?", (int(r["live_version_id"]),)).fetchone()
        if v is None:
            continue
        out.append({"id": int(r["id"]), "slug": str(r["slug"]), **{c: v[c] for c in _VERSION_COLS}})
    return out


def _is_item(rule: dict) -> bool:
    return str(rule.get("body") or "").lstrip().startswith("收件规则·检查项")


def _item_refs(rule: dict) -> set[int]:
    text = f"{rule.get('title') or ''}\n{rule.get('body') or ''}"
    return {int(m.group(1)) for m in _ITEM_KEY_RE.finditer(text)}


def plan(src_rules: list[dict], dst) -> tuple[list[dict], list[str], list[str]]:
    """(要抄的, 跳过的说法, 不动 / 不抄的说法)。"""
    copy, same, held = [], [], []
    item_ids = {r["id"] for r in src_rules if _is_item(r)}
    for r in src_rules:
        if str(r.get("type_code") or "") == "drawing_standard":
            # 绘图标准只属于那一家（2026-12-02 用户拍板），不抄给别家
            held.append(f"「{r['title']}」是那一家自己的绘图标准，不抄")
            continue
        if str(r.get("type_code") or "") == "doc_template":
            # 出单格式只属于那一家（2026-12-03），模板文件也在那一家的文件桶里，不抄
            held.append(f"「{r['title']}」是那一家自己的出单格式，不抄")
            continue
        row = dst.execute("SELECT id, live_version_id FROM rules WHERE owner = '' AND slug = ?", (r["slug"],)).fetchone()
        if row is not None:
            live = None
            if row["live_version_id"] is not None:
                live = dst.execute("SELECT title, body FROM rule_versions WHERE id = ?",
                                   (int(row["live_version_id"]),)).fetchone()
            if live is not None and str(live["body"]) == str(r["body"]) and str(live["title"]) == str(r["title"]):
                same.append(f"「{r['title']}」目标库里已经一样，跳过")
            else:
                held.append(f"「{r['title']}」（{r['slug']}）目标库里已有同名的一条（编号 {int(row['id'])}），不动")
            continue
        missing = sorted(i for i in _item_refs(r) if i in item_ids or _looks_like_item_ref(r, i))
        missing = [i for i in missing if i not in item_ids]
        if missing:
            held.append(f"「{r['title']}」点名的检查项 c{missing[0]} 没在要抄的里面，不抄")
            continue
        copy.append(r)
    return copy, same, held


def _looks_like_item_ref(rule: dict, n: int) -> bool:
    """规则里的 `cN` 是不是在点名一项检查项（收件规则里才有，正文写成「（cN）」这种）。"""
    if str(rule.get("feature") or "") != "inbox":
        return False
    return f"（c{n}）" in str(rule.get("body") or "") or f"(c{n})" in str(rule.get("body") or "")


def apply(copies: list[dict], dst, *, by: str, src_name: str) -> list[str]:
    from bll import clock
    from bll.rules import store as rs
    from bll.rules.model import fingerprint

    shipped = rs._shipped_slugs()
    new_ids: dict[int, int] = {}
    done: list[str] = []
    # 检查项先抄（拿到新编号），点名它们的规则再抄、把 c<旧编号> 换成新的
    ordered = sorted(copies, key=lambda r: 0 if _is_item(r) else 1)
    try:
        for r in ordered:
            body, title = str(r["body"] or ""), str(r["title"] or "")
            if not _is_item(r) and new_ids:
                swap = lambda m: f"c{new_ids.get(int(m.group(1)), int(m.group(1)))}"  # noqa: E731
                if str(r.get("feature") or "") == "inbox":
                    body, title = _ITEM_KEY_RE.sub(swap, body), _ITEM_KEY_RE.sub(swap, title)
            now = clock.now_str()
            cur = dst.execute("INSERT INTO rules(slug, owner, closed, status, legacy_ids, created_by, created_at,"
                              " updated_at) VALUES(?, '', 0, 'pending', '', ?, ?, ?)", (r["slug"], by, now, now))
            rule_id = int(cur.lastrowid)
            cur = dst.execute(
                "INSERT INTO rule_versions(rule_id, version_no, enforce, type_code, params_json, title, body, feature,"
                " layout, stage, doc_kind, priority, source_text, source_ref, fingerprint, created_by, created_at)"
                " VALUES(?,1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rule_id, r["enforce"], r["type_code"], r["params_json"], title, body, r["feature"], r["layout"],
                 r["stage"], r["doc_kind"], int(r["priority"] or 2), r["source_text"], r["source_ref"],
                 fingerprint(title, body), by, now))
            version_id = int(cur.lastrowid)
            rs._make_live(dst, rule_id, version_id, by, shipped, note=f"从{src_name}复制（那边编号 {r['id']}）")
            if _is_item(r):
                new_ids[r["id"]] = rule_id
            done.append(f"「{title}」→ 编号 {rule_id}")
        dst.commit()
    except Exception:
        dst.rollback()
        raise
    return done


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="src", required=True, help="源公司的 db.yaml")
    ap.add_argument("--to", dest="dst", required=True, help="目标公司的 db.yaml")
    ap.add_argument("--from-name", default="锦绣前程", help="审计里写「从谁复制」")
    ap.add_argument("--apply", action="store_true", help="真写目标库（不带只列计划）")
    ap.add_argument("--by", default="", help="记在规则上的「谁抄的」")
    args = ap.parse_args(argv)
    src_cfg, dst_cfg = _load_cfg(args.src), _load_cfg(args.dst)
    if (src_cfg.get("host"), src_cfg.get("database")) == (dst_cfg.get("host"), dst_cfg.get("database")):
        print("源和目标是同一个库，停下")
        return 2
    src, dst = _connect(src_cfg), _connect(dst_cfg)
    try:
        rules = _live_rules(src)
        copies, same, held = plan(rules, dst)
        print(f"源库生效的公司规则 {len(rules)} 条：要抄 {len(copies)} 条，跳过 {len(same)} 条，不动 / 不抄 {len(held)} 条")
        by_feature: dict[str, int] = {}
        for r in copies:
            by_feature[str(r["feature"])] = by_feature.get(str(r["feature"]), 0) + 1
        print("  要抄的按用在哪：" + "、".join(f"{k} {v}" for k, v in sorted(by_feature.items())))
        for r in copies:
            print(f"  抄：[{r['feature']}/{r['enforce']}] {r['title']}（{r['slug']}）")
        for line in same + held:
            print("  " + line)
        if not args.apply:
            print("只列了计划，没写库（要写加 --apply）")
            return 0
        by = args.by or f"从{args.from_name}复制（2026-11-15）"
        done = apply(copies, dst, by=by, src_name=args.from_name)
        print(f"已写进目标库 {len(done)} 条：")
        for line in done:
            print("  " + line)
        return 0
    finally:
        src.close()
        dst.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
