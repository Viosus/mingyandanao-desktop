"""批六：锦绣前程公司库里交给模型的几条规则跟着程序改（2026-12-08，用户「照着推荐做吧」；真跑之后改保守，见下面「真跑照出来的」）。

程序那一半在同一笔里写死了（逐条在 `docs/claude/平台/25-规则中心.md` 四之二十二）：
- 编号后面的记号怎么连、什么先后（`glass_no_marks`），弯钢半径挪到编号下一行写「R〈数〉」、原件表格里写着的半径由程序接上；
- 一片玻璃里的字序「厚度mm + 颜色 + 镀膜 + 弯 + 钢化程度 + 均质」（`sheet_facts.pane_order`）；
- 项目名称去掉「第N批」连同后面的立面、部位（`form_check.trim_project_name`）；
- 「回厂」= 代办运输、包装那一行写「送至客户工厂」，和之前的订单一起送写「与前面订单一起送至〈地点〉」；
- 膜玻由客户出写「膜玻客户提供」；客户自带标只写「打客户自带标」；中空那一行照原件补胶深、U 槽、粘附框由客户提供，
  丁基胶、打胶要求、结构胶的牌子拿掉（`ai_form._film_glass_line` / `_own_mark_line` / `_insulating_from_source` / `_clean_insulating`；
  其中 `_film_glass_line` 与 `_clean_insulating` 回放证明不了，2026-12-09 用户拍板删了，见 `rules_pending_20261209.py`）；
- 膜面原件没写时的本厂缺省：两条程序规则（下面新加的，单层 Low-E「在室外看第二面」、多层「在每个单片的外视第2面」），
  程序照员工的写法接在「膜系」那一行后面（`program.face_line`）；
- 生产加工单整理成订货明细：认得出是哪家的单据就由程序照最终表的列名直接摆（`final_sheet.program_rows`）；

要做的（逐条核「眼前生效的那一版还是照着写的那一版」，有人改过、有等审的一版就跳过那一条、说出来，不盖人家改的）：
- **新加** 两条程序规则：原件没写膜面时的本厂缺省（单层 / 多层 Low-E 各一条，`when_missing` + `lowe_one` / `lowe_many`），
  程序照员工的写法接在「膜系」那一行后面。1.29.0 及以前的程序也认这一类型，只是补成单独一行「膜面：在室外看第二面；」。
- **换成新一版**：26（记号改用「/」、补异形与孔数，模型要的线索——飞边常写在备注里、料单「加工图」那一列写着副框粘接图的就是带副框、
  没写的照写——一句不少）、73（一片里的字序交给程序）。
- **不动**：33、34、36、38、39、40、64、74、75、76、77（见下面「真跑照出来的」）。
- 取代没跑过的 `rules_glass_no_marks_20261207.py`（那份只把规则 26 的分隔改成「/」，删了）。

**真跑照出来的（2026-12-08，沙箱 + 测试 key，比对组 13 组各两遍，套上第一版的改动）**：第一版把 38 删成一句、删 39 / 64、
26 / 36 / 75 / 76 / 77 只留几句，组4、组7、大合同1 两遍都错，组8、武清加工图各错一遍，与员工合同的差异多了一截（组8 11 条变 34 条）——
- 38 删成一句之后模型不知道加工要求里该有哪几行：图纸上的通用说明（「同封样」「禁止玻璃留字」「附框与玻璃间…」）整句抄进来，
  中空那一行与膜系那一行反而不写了（武清加工图因此丢了「黑色结构胶」，产品名称跟着丢了「(结)」）；
- 36 删掉的「A×B=N块 照写的先后填」那一句程序管不到「1600×9000×13」这种（程序规则只认两个数），大合同1 宽高全写反了；
- 26 删掉的线索（飞边常写在备注里、没写的照写、料单「加工图」那一列写着副框粘接图的就是带副框）是模型认「哪几片」用的，
  组7 飞边接错了片、组8 把「副框粘接加工图三」整句抄进了编号；
- 39（报价单两列价）、64（生产加工单整理成订货明细）、77（「回厂」）管的那几单不在比对组里，量不了，照旧留着；
  64 程序只接了认得出格式的生产加工单，认不出的还靠它；75、76 改短的那几句没有量过单独的效果，一并不动。
第二次真跑（不删、只换 26 / 34 / 73 / 74）：组4、组7、大合同1、武清加工图都回到两遍全对；组8 一遍漏写了聊天里说的膜面——74 改成
「底单没写的不写，程序补」之后模型拿不准就不写，产品名称没法照膜面从室外往室内排——另一遍项目名称多带了文件名的尾巴（第一次真跑同样的
34 两遍都对，算模型的起伏）。于是 34、74 也不动：膜面的本厂缺省由新加的两条程序规则兜着，模型照旧照 74 写，写了程序就不再补。
第三次真跑（只换 26 / 73、新加两条程序规则）：13 组里 12 组两遍全对，与员工合同的差异回到每周真跑的样子；组1 一遍漏了手写清单的
一行（改动之前的每周真跑同样漏过，只跑一遍时没有第二遍可比）。
程序那一半同一天补了三处（不管规则怎么写都该守住的）：重新分组按编号本身找记号（`mark_regroup`）、「飞边」断在两行里照样算提过
（`ai_form._drop_unsaid_fly`）、编号里抄进来的「副框粘接加工图…」当粘附框（`glass_no_marks`）；对照员工合同时编号照同一套记号写法比
（`contract_diff`，「；」与「/」不算不一样）；第三次真跑又照出表格里接半径那一步把图纸清单里拱形平板玻璃的弧边「R3616」
接到了编号下面，改成随手写的「R数」要这一行写着「弯」才算、接完再按图上的弧边拿掉一遍（`ai_form._row_radius` / `_drop_edge_radius`）。

**2026-12-08 已写**（用户「可以」）：73 → ver:180，新加 87（jx-face-default-one，ver:181）、88（jx-face-default-many，ver:182），当场确认；
26 等等审的 ver:177 定了再跑一次（再跑时 73、87、88 会显示成「跳过」：眼前生效的已经不是照着写的那一版 / 已经有了）。

**缺省只读**：连公司库、逐条打印要做什么，一个字不写。`--apply` 才写，而且要这台电脑上登录着有「审核确认」的公司账号
（`store.confirm_now` 的闸门；没有就只交成待确认，照实说）。

`patch_snapshot(pages)`：同一份改动套在本机快照的页上（沙箱真跑、回放对比用，`run_compare_groups --snapshot-patch
rules_hardcode_20261208`），不碰公司库。

用法（先看再写）：
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_hardcode_20261208.py
    .venv\\Scripts\\python.exe -X utf8 tools\\rules_hardcode_20261208.py --apply
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FORMS4 = "contract,order,statement,detail"
SOURCE_TEXT = "照着推荐做吧（2026-12-08 批六：程序接管了的规则删掉或只留一句、写死进程序）"

#: 删掉：{规则编号: (照着写的那一版, 去哪儿了)}——2026-12-08 真跑之后一条都不删（见文件头「真跑照出来的」）
DELETE: dict[int, tuple[int, str]] = {}

#: 换成新一版：{规则编号: (照着写的那一版, 标题, 正文)}
NEW_VERSIONS = {
    26: (144, "编号一栏写这一片的形状与记号", """把玻璃的形状和这一片的加工记号写在编号一栏（glass_no），接在编号后面、用「/」隔开，先后由程序排：
- 圆形玻璃写「飞边」和「圆D=〈直径〉」（直径照原件的数，每块玻璃不同）；异形玻璃写「异形」。
- 下料单、图纸上写了这一片有飞边的（「单边飞边」「飞边加涂黑」这类，常写在那一行的备注里），编号后面接「飞边」，例「DBL-03/飞边」；没写飞边的那几片编号照写。
- 带副框（粘附框）的那几片——料单「加工图」那一列写着「副框粘接加工图…」、或底单说这几片粘附框 / 粘副框的——编号后面接「粘附框」，不写加工图的名字，例「〈编号〉/飞边/粘附框」「〈编号〉/粘附框」；不写在编号前面。
- 底单或图纸写明这一片打孔、给了孔数的（备注、加工图说明里的「〈数〉孔」），编号后面接「〈数〉孔」；只说打孔见图纸、没给孔数的不接。
- 只接底单或图纸上真写出来的那几样，没写的一样都不添；数字照原件抄，不自己数、不推算。
依据：原有那一条（圆形玻璃）；2026-10-23 比对组组7（下料单备注写着单边飞边加涂黑的两片，员工合同编号写这两片带飞边）；2026-10-27 比对组组8（料单「加工图」那一列每一片都是副框粘接加工图，员工合同编号写粘附框）；2026-12-07 用户拍板编号后面的记号一律用「/」，员工合同上的「；」照认。"""),
    73: (161, "玻璃配置（产品名称）的本厂写法", """产品名称照随程序发的「玻璃配置写全称」那一条写，另外几样是本厂的写法：
- 半径列或备注里写了半径的那几片，和同一个配置的平板分成两种产品名称、各自一组。
- 中空层：「(暖边)」写在中空层后面「12Ar暖边」；「黑色铝条」写「黑铝」（程序也照「产品名称的本厂写法」那一条改）。原件把 Low-E 敲成「L0W-E」的照原件写。
- 底单写「超级节能膜」、说明里写了它是无银膜的，写「无银Low-e」。
- 聊天里的夹胶简写，例「15+瓷白+15双白玻夹胶」写成「15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻」：夹胶里只写了颜色的「瓷白」「乳白」是胶片，写成「PVB（瓷白）」「PVB（乳白）」；瓷白胶片外本厂再配一层「PVB（透明）」；写出了 PVB 就不再写「夹胶」二字。
- 一般格式例："12mm超白钢化均质+1.52SGP(透明)+12mm超白双银Low-E钢化均质+24Ar暖边(结)+12mm超白钢化均质+1.52SGP(透明)+12mm超白钢化均质"
依据：2026-10-13 ALA 一单（黑色铝条写黑铝）；2026-10-19 比对组组5（半径列有数的单独一组）、组7（夹胶简写）；2026-10-27 比对组组8（暖边写在中空层后面、L0W-E 照写）。2026-11-14 落进公司库；2026-12-08 一片里的字序（厚度mm + 颜色 + 镀膜 + 弯 + 钢化程度 + 均质）交给程序排。"""),
}

#: 新加的程序规则：(slug, 类型, 参数, 版式)
FACE_DETECT = ["膜面", "外视", "室外看"]
NEW_PROGRAM = [
    ("jx-face-default-one", "when_missing",
     {"name": "膜面", "detect": FACE_DETECT, "value": "在室外看第二面", "mode": "fill", "when": "lowe_one"}, FORMS4),
    ("jx-face-default-many", "when_missing",
     {"name": "膜面", "detect": FACE_DETECT, "value": "在每个单片的外视第2面", "mode": "fill", "when": "lowe_many"}, FORMS4),
]


def _by() -> str:
    from bll.auth import service

    who = service.shown_name() or "未登录"
    return f"开发机（{who}账号）：程序写死进程序之后规则跟着改（2026-12-08 批六）"


def plan(conn) -> list[tuple[str, str, str, bool]]:
    """[(做什么, 哪一条, 说明, 能不能做)]——能不能做 = 眼前生效的那一版正是照着写的那一版、没有等审的一版、没关。"""
    from bll.rules import program, store

    out = []

    def state(rule, vid) -> tuple[bool, str]:
        ok = rule is not None and not rule.closed and rule.live_version_id == vid and rule.pending is None
        if ok:
            return True, ""
        if rule is None:
            return False, "（跳过：公司库里没有这一条）"
        return False, (f"（跳过：眼前生效的是 ver:{rule.live_version_id}"
                       f"{'、有等审的一版 ver:' + str(rule.pending_version_id) if rule.pending is not None else ''}"
                       f"{'、已关' if rule.closed else ''}，照着写的是 ver:{vid}）")

    for rid, (vid, why) in DELETE.items():
        rule = store.get_rule(conn, rid)
        ok, note = state(rule, vid)
        title = rule.live.title if rule is not None and rule.live is not None else ""
        out.append(("删掉", f"rule:{rid}", f"「{title}」：{why}{note}", ok))
    for rid, (vid, title, body) in NEW_VERSIONS.items():
        rule = store.get_rule(conn, rid)
        ok, note = state(rule, vid)
        old = len(rule.live.body) if rule is not None and rule.live is not None else 0
        out.append(("换成新一版", f"rule:{rid}", f"「{title}」正文 {old} 字改成 {len(body)} 字{note}", ok))
    for slug, type_code, params, _layout in NEW_PROGRAM:
        have = store.find_slot(conn, "", slug)
        title, _body = program.render(type_code, params)
        out.append(("新加程序规则", slug, f"「{title}」" + ("（跳过：已经有了）" if have else ""), have is None))
    return out


def _confirm(conn, said: list[str], ok: bool, s: str, ref, by: str) -> None:
    from bll.rules import store

    said.append(s)
    if ok and str(ref or "").startswith("ver:"):
        said.append(store.confirm_now(conn, ref, updated_by=by)[1])


def apply(conn, steps) -> list[str]:
    from bll.knowledge.model import Page
    from bll.rules import program, store

    by = _by()
    said: list[str] = []
    ok_refs = {(what, who) for what, who, _w, ok in steps if ok}
    dels = [who for what, who in ok_refs if what == "删掉"]
    if dels:
        said.append(store.delete(conn, sorted(dels), updated_by=by))
    for rid, (_vid, title, body) in NEW_VERSIONS.items():
        if ("换成新一版", f"rule:{rid}") not in ok_refs:
            continue
        rule = store.get_rule(conn, rid)
        live = rule.live
        page = Page(slug=rule.slug, title=title, body=body, kind="rule", feature=live.feature, layout=live.layout,
                    stage=live.stage, priority=int(live.priority or 2), owner=rule.owner)
        ok, s, ref = store.propose(conn, page, base=f"rule:{rid}", updated_by=by, source_text=SOURCE_TEXT)
        _confirm(conn, said, ok, s, ref, by)
    for slug, type_code, params, layout in NEW_PROGRAM:
        if ("新加程序规则", slug) not in ok_refs:
            continue
        title, body = program.render(type_code, params)
        page = Page(slug=slug, title=title, body=body, kind="rule", feature="format", layout=layout, owner="",
                    extra={"enforce": "program", "type_code": type_code, "params": dict(params)})
        ok, s, ref = store.propose(conn, page, updated_by=by, source_text=SOURCE_TEXT)
        _confirm(conn, said, ok, s, ref, by)
    return said


def patch_snapshot(pages: list[dict]) -> list[dict]:
    """同一份改动套在本机快照的页上（沙箱真跑、回放对比用）：删掉的拿掉，新一版换标题与正文，新加的接在后面。不碰公司库。"""
    from bll.rules import program

    gone = {f"rule:{rid}" for rid in DELETE}
    out = [copy.deepcopy(p) for p in pages if p.get("id") not in gone]
    for p in out:
        rid = p.get("db_id")
        if str(p.get("id", "")).startswith("rule:") and rid in NEW_VERSIONS:
            _vid, title, body = NEW_VERSIONS[rid]
            p["title"], p["body"] = title, body
    base = {"feature": "format", "stage": "global", "doc_kind": "", "customer": "", "match_terms": [], "kind": "rule",
            "priority": 2, "owner": "", "status": "confirmed", "source": "db", "source_ref": "", "heading_path": "",
            "file_id": None, "updated_at": "2026-12-08 00:00:00", "updated_by": "沙箱：rules_hardcode_20261208"}
    n = 9100
    for slug, type_code, params, layout in NEW_PROGRAM:
        n += 1
        title, body = program.render(type_code, params)
        out.append({**base, "slug": slug, "title": title, "body": body, "layout": layout, "id": f"rule:{n}",
                    "db_id": n, "extra": {"enforce": "program", "type_code": type_code, "params": dict(params),
                                          "rule_id": n, "version_id": n, "fingerprint": ""}})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="真写（缺省只读）")
    args = ap.parse_args()
    from bll.store import db

    st = db.connection_status()
    print(f"库：{st.get('database') or st.get('path')}（{'公司云库' if st.get('cloud') else '不是公司云库：' + str(st.get('reason') or '')}）")
    conn = db.connect()
    try:
        steps = plan(conn)
        for what, who, why, ok in steps:
            print(f"{'  ' if ok else '× '}{what} {who} {why}")
        if not args.apply:
            print("只读：一个字没写。真写带 --apply。")
            return 0
        for s in apply(conn, steps):
            print(s)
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
