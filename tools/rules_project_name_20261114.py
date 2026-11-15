"""项目名称里的批次与部位不写——公司库规则「需方和项目名称怎么认（本厂）」加一句（2026-11-14，比对组天津武清那一单：
尺寸表的文件名是「〈工程名〉第一批〈立面〉，〈部位〉」，程序照文件名写进了项目名称，员工合同只写工程名；用户拍板「去掉，只写工程名」，
写进锦绣前程公司库、当场生效）。

只改这一条的正文：在「文件名、表格标题上的工程名照原样抄…」那一句后面加一句批次与部位不写，依据那一行末尾接上来历。
版式、用在哪、级别照原样。写之前核眼前生效的那一版正文里有那一句、没有等审的一版，对不上就不写、说出来。
要这台电脑上登录着有「审核确认」的公司账号（`store.confirm_now` 的闸门）；没有就只交成待确认，照实说。

用法（先看再写）：
    .venv\\Scripts\\python.exe tools\\rules_project_name_20261114.py
    .venv\\Scripts\\python.exe tools\\rules_project_name_20261114.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SLUG = "比对组-需方和项目名称怎么认"
#: 新的一句接在这一句后面（2026-11-01 比对组组10 加的那一句）
ANCHOR = ("- 文件名、表格标题上的工程名照原样抄，只去掉末尾说这份单据是什么的那几个字（「下单汇总」「下单表」「料单」「订单」）；"
          "工程名本身带着的「玻璃」二字照留（「〈工程名〉玻璃下单汇总」写「〈工程名〉玻璃」）。")
NEW_LINE = ("- 文件名、表格标题里的批次（「第一批」「第N批」）和跟在它后面的立面、部位（「东立面」「下沉庭院」这类）不是项目名称，"
            "连同中间的逗号一起不写（「〈工程名〉第一批〈立面〉，〈部位〉」写「〈工程名〉」）；工程名本身照原样抄。")
BASIS_TAIL = ("；2026-11-14 比对组天津武清那一单（尺寸表的文件名是「〈工程名〉第一批〈立面〉，〈部位〉」，程序照文件名整段写进了项目名称，"
              "员工合同只写工程名；用户拍板去掉批次与部位）")


def _by() -> str:
    from bll.auth import service

    who = service.shown_name() or "未登录"
    return f"开发机（{who}账号）：项目名称里的批次与部位不写（2026-11-14 天津武清）"


def new_body(body: str) -> str | None:
    """改好的正文；眼前那一版里没有那一句、或已经加过了回 None。"""
    text = str(body or "")
    if ANCHOR not in text or NEW_LINE in text:
        return None
    text = text.replace(ANCHOR, ANCHOR + "\n" + NEW_LINE, 1)
    lines = text.split("\n")
    for k, line in enumerate(lines):
        if line.startswith("依据："):
            lines[k] = line.rstrip().rstrip("。") + BASIS_TAIL + "。"
            break
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="真写（缺省只读）")
    args = ap.parse_args()
    from bll.knowledge.model import Page, layout_zh
    from bll.rules import store
    from bll.store import db

    conn = db.connect()
    try:
        rule = store.find_slot(conn, "", SLUG)
        if rule is None or rule.live is None:
            print("公司库里没有这一条、或它没有生效的那一版，没写。")
            return 1
        live = rule.live
        body = new_body(live.body)
        why = []
        if rule.pending is not None:
            why.append("有一版等审的改法挂着（交一版就把它顶掉了）")
        if body is None:
            why.append("眼前那一版里没有要接在后面的那一句，或者已经加过了")
        print(f"rule:{rule.id}「{live.title}」第 {getattr(live, 'no', '?')} 版，{layout_zh(live.layout)}")
        if why:
            print("不写：" + "；".join(why))
            return 1
        print("要加的一句：\n  " + NEW_LINE)
        if not args.apply:
            print("只读：一个字没写。真写带 --apply。")
            return 0
        by = _by()
        page = Page(slug=rule.slug, title=live.title, body=body, kind="rule", feature=live.feature,
                    layout=live.layout, stage=live.stage, priority=int(live.priority or 2), owner=rule.owner)
        ok, said, ref = store.propose(conn, page, base=f"rule:{rule.id}", updated_by=by)
        print(said)
        if ok and str(ref).startswith("ver:"):
            print(store.confirm_now(conn, ref, updated_by=by)[1])
        from bll.knowledge.sources import refresh_snapshot
        from bll.rules.store import _me

        print(refresh_snapshot(conn, owner=_me())[1])
    finally:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
