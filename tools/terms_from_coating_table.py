"""把知识库里的一页「膜系参数表」整理成归一词典的词条（2026-12-05）。

用户：「之前我给过了几家公司的编号含义文件，可否全部整理成归一词典。」两份里，上游大厂那一份（每家加工厂都一样）
写进了随程序发的 `config/terms.example.yaml`；一家厂自己的那一份（本厂 / 本集团的膜系号）不能随包发
（随包只写每家厂都一样的），放它自己的公司库——就是这个工具做的事。

膜系参数表长这样（知识库里导进来的全文，制表符分列）::

    类别                玻璃品种                   基片颜色  …
    第一类 单银LOW-E中空  6QCE01-40(T)+12A+6C超白   超白
                        6QCE11-40(T)+12A+6C       普白
    第三类 双银LOW-E中空  6QDE11-46+12A+6C          普白

每一行：「类别」那一格（空着就照上一行）写着单银 / 双银 / 三银 / 阳光膜 / 热反射，「玻璃品种」那一格里厚度后面那一串
字母加数字是膜系号。整理成「膜系号 是 单银Low-E 的一种」这样的上下位词条：核对时算一边笼统一边具体，整理页写产品名称时
写成几银，审单读配置时认成镀膜，原文里出现时摆给模型看（`bll/terms/library.py`）。

**只取表上并排印着的**：哪个号归哪一类照它所在那一行的「类别」，不照号的开头推别的号（铁律 3）。

用法（缺省只列计划，一个字不写）::

    python tools/terms_from_coating_table.py --title 性能参数报告
    python tools/terms_from_coating_table.py --title 性能参数报告 --apply        # 写进公司库的归一词典
    python tools/terms_from_coating_table.py --title 某某膜系参数表 --scope 某某   # 别家的写法（只在认得出是那家的单据时用）

`--apply` 要这台电脑登录着公司账号：有「维护 AI 规则」的当场生效，没有的存成待确认（闸门在 `bll/store/normalize_dict`）。
词典里已经有的号不再加。列计划时读本机的知识快照（不连库）；`--apply` 时从公司库里现读那一页。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: 「类别」那一格里的字 → 标准写法（`config/terms.example.yaml` 里那几个）
KINDS = (("三银", "三银Low-E"), ("双银", "双银Low-E"), ("单银", "单银Low-E"),
         ("阳光", "阳光控制镀膜"), ("热反射", "阳光控制镀膜"))
#: 膜系号：两个以上字母 + 两位以上数字，后面可带「-数字」与一个字母（「QFTBDE11-50Q」「XD54173-00」）
_CODE_RE = re.compile(r"(?<![A-Z0-9])[A-Z]{2,}\d{2,}(?:-\d+)?[A-Z]?(?![A-Z0-9])")
_THICK_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*")
#: 厚度后面、膜系号前面的基片代号（一到三个字母，后面隔着空白：「CH   XETN0087」）
_BASE_RE = re.compile(r"^[A-Z]{1,3}\s+")


def kind_of(cell: str) -> str:
    """「类别」那一格说的是哪一种镀膜；认不出回空串。"""
    text = str(cell or "")
    return next((std for word, std in KINDS if word in text), "")


def code_of(cell: str) -> str:
    """「玻璃品种 / 产品结构」那一格里镀膜那一片的膜系号；没有回空串。只看第一片（「+」前面那一截），
    而且号得在这一截的开头：厚度、可带一个基片代号（「6CH   XETN0087-T」），紧接着就是它——
    表尾说明里提到的「NFRC2001」这种夹在一句话里的不算。"""
    first = _THICK_RE.sub("", str(cell or "").upper().split("+")[0])
    first = _BASE_RE.sub("", first)
    m = _CODE_RE.match(first)
    return m.group(0) if m else ""


def entries_of(body: str) -> list[tuple[str, str]]:
    """一页参数表的全文 → [(膜系号, 它是哪一种镀膜)]，照表上的先后，同一个号只取第一次。
    一行里有一格认得出类别就换类别（空着照上一行）；有一格读得出膜系号、当前又有类别，就记一条。"""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    kind = ""
    for line in str(body or "").splitlines():
        cells = [c.strip() for c in line.split("\t")]
        if len(cells) < 2:
            continue
        said = next((k for k in (kind_of(c) for c in cells[:2]) if k), "")
        kind = said or kind
        code = next((c for c in (code_of(x) for x in cells[:4]) if c), "")
        if code and kind and code not in seen:
            seen.add(code)
            out.append((code, kind))
    return out


def _page_from_snapshot(title: str):
    from bll.knowledge import snapshot

    pages, _taken = snapshot.read()
    return next((p for p in pages if title in str(p.title or "") and "（要点）" not in str(p.title or "")), None)


def _page_from_db(conn, title: str):
    from bll.knowledge.sources import load_pages

    pages, _status = load_pages(conn, owner="")
    return next((p for p in pages if title in str(p.title or "") and "（要点）" not in str(p.title or "")), None)


def _known(conn, scope: str) -> set[str]:
    """词典里已经有的号（公司库的，不论状态；随程序发的）：这一家写法下的。"""
    from bll.terms import library as terms

    rows = terms.company_rows(conn)[0] if conn is not None else []
    return {terms.fold(r["term"]) for r in terms.listing(rows)
            if terms.fold(r.get("scope") or "") == terms.fold(scope)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="把知识库里的一页膜系参数表整理成归一词典的词条")
    parser.add_argument("--title", required=True, help="那一页标题里的字")
    parser.add_argument("--scope", default="", help="哪家的写法（本厂自己的膜系号不填）")
    parser.add_argument("--apply", action="store_true", help="写进公司库（缺省只列计划）")
    args = parser.parse_args(argv)

    from bll.terms import library as terms

    conn = None
    if args.apply:
        from bll.store import db

        try:
            conn = db.connect()
        except Exception as exc:  # noqa: BLE001
            print(f"连不上公司库，没有写：{exc}")
            return 2
    try:
        page = _page_from_db(conn, args.title) if conn is not None else _page_from_snapshot(args.title)
        if page is None:
            print(f"知识库里没找到标题带「{args.title}」的那一页。")
            return 2
        entries = entries_of(page.body)
        have = _known(conn, args.scope)
        fresh = [(code, kind) for code, kind in entries if terms.fold(code) not in have]
        print(f"「{page.title}」：读出 {len(entries)} 个膜系号，词典里已有 {len(entries) - len(fresh)} 个，"
              f"要加 {len(fresh)} 个" + (f"（{args.scope}的写法）" if args.scope else "（本厂的）") + "。")
        by_kind: dict[str, list[str]] = {}
        for code, kind in fresh:
            by_kind.setdefault(kind, []).append(code)
        for kind, codes in by_kind.items():
            print(f"  {kind}（{len(codes)} 个）：{'、'.join(codes)}")
        if not args.apply:
            print("只列了计划，一个字没写。加 --apply 才写进公司库。")
            return 0
        from bll.store import normalize_dict

        done = 0
        for code, kind in fresh:
            ok, said = normalize_dict.add(conn, terms.IS_A_KIND, code, kind, scope=args.scope)
            if not ok:
                print(f"  没写成 {code}：{said}")
                continue
            done += 1
            last = said
        print(f"写了 {done} 条。" + (f"最后一条：{last}" if done else ""))
        return 0
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    raise SystemExit(main())
