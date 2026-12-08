"""批六：锦绣前程公司库里交给模型的几条规则，程序接管了的那几句删掉（2026-12-08，用户「照着推荐做吧」）。

程序那一半在同一笔里写死了（逐条在 `docs/claude/平台/25-规则中心.md` 四之二十二）：
- 编号后面的记号怎么连、什么先后（`glass_no_marks`），弯钢半径挪到编号下一行写「R〈数〉」、原件表格里写着的半径由程序接上；
- 一片玻璃里的字序「厚度mm + 颜色 + 镀膜 + 弯 + 钢化程度 + 均质」（`sheet_facts.pane_order`）；
- 项目名称去掉「第N批」连同后面的立面、部位（`form_check.trim_project_name`）；
- 「回厂」= 代办运输、包装那一行写「送至客户工厂」，和之前的订单一起送写「与前面订单一起送至〈地点〉」；
- 膜玻由客户出写「膜玻客户提供」；客户自带标只写「打客户自带标」；中空那一行照原件补胶深、U 槽、粘附框由客户提供，
  丁基胶、打胶要求、结构胶的牌子拿掉（`ai_form._film_glass_line` / `_own_mark_line` / `_insulating_from_source` / `_clean_insulating`）；
- 膜面原件没写时的本厂缺省：两条程序规则（下面新加的，单层 Low-E「在室外看第二面」、多层「在每个单片的外视第2面」），
  程序照员工的写法接在「膜系」那一行后面（`program.face_line`）；
- 生产加工单整理成订货明细：认得出是哪家的单据就由程序照最终表的列名直接摆（`final_sheet.program_rows`）；
- 两列价取合同单价：程序读报价单只收「合同单价」、模型挑错的按乘面积对得上金额的那一列换（2026-10-19 起）。

要做的（逐条核「眼前生效的那一版还是照着写的那一版」，有人改过、有等审的一版就跳过那一条、说出来，不盖人家改的）：
- **删掉** 39（两列价）、64（生产加工单 → 最终表）：程序全接管了。删，不是关（2026-11-05 用户「重复的规则就删掉」）。
- **换成新一版**：26 / 33 / 34 / 36 / 38 / 73 / 74 / 75 / 76 / 77，程序接管的那几句拿掉，留给模型的照留（要读懂原文的：
  哪几片有记号、半径、膜系的牌子、钢化标是谁的、彩釉、夹胶简写、兄弟公司可以是需方、跟前面的单一起送到哪儿）。
  38 删成一句。36 留「〈编号〉:A*B*厚度 前宽后高」那一句（程序只在图纸 PDF 上认这种写法，截图、聊天里的还靠模型）。
- **不动** 40（编号怎么认）：「位置」那一列只在 Excel 由程序认，PDF、截图里的报价单还要模型照它认；它底下还可能挂着一份
  每日合同分析交的等审改法。
- **新加** 两条程序规则：原件没写膜面时的本厂缺省（单层 / 多层 Low-E 各一条，`when_missing` + `lowe_one` / `lowe_many`）。
  1.29.0 及以前的程序也认这一类型，只是把它补成单独一行「膜面：在室外看第二面；」（不接在膜系那一行后面）。
- 取代没跑过的 `rules_glass_no_marks_20261207.py`（那份只把规则 26 的分隔改成「/」；现在写法整个交给程序，那份删了）。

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

#: 删掉：{规则编号: (照着写的那一版, 去哪儿了)}
DELETE = {
    39: (102, "两列价取合同单价：程序读报价单只收「合同单价」，模型挑错的按乘面积对得上金额的那一列换"),
    64: (103, "生产加工单整理成订货明细：认得出是哪家的单据就由程序照最终表的列名直接摆（订货明细组1 逐格与员工那张一样）"),
}

#: 换成新一版：{规则编号: (照着写的那一版, 标题, 正文)}
NEW_VERSIONS = {
    26: (144, "编号一栏写这一片的形状与记号", """下料单、图纸、底单上写了这一片是异形、圆形（写「圆D=〈直径〉」）、打孔开夹、带飞边、带副框（粘附框）的，把这几样写进这一片的编号（glass_no）；怎么连、什么先后由程序排。
依据：原有那一条（圆形玻璃）；2026-10-23 比对组组7（飞边）、2026-10-27 比对组组8（粘附框）；2026-12-07 用户拍板编号后面的记号一律用「/」，2026-12-08 写法整个交给程序。"""),
    33: (150, "弯钢玻璃的半径写在编号下面", """底单逐片写了弯钢半径的（备注里「R=3256」「R3256」、半径列填着 1500），把半径写进这一片的编号（glass_no），这几片的产品名称写「弯」、和平板分成两组；半径挪到编号下一行、写成「R〈半径〉」由程序做，「正弯」「U型槽」不写进编号。
依据：2026-10-13 ALA 一单；2026-10-19 比对组组5（用户拍板 4A）。2026-12-08 半径的写法与位置交给程序。"""),
    34: (159, "需方和项目名称怎么认（本厂）", """`customer`（需方）、`project_name`（项目名称）照随程序发的「需方和项目名称是两样东西，别混」那一条认，本厂另外几样：
- 本厂（供方）是锦绣前程玻璃有限责任公司，合同表上已经印好，需方永远不会是这一家；名字里带「锦绣前程」的兄弟公司（如青岛锦绣前程节能玻璃有限公司）是另一家公司，可以是需方。
- 文件名、表格标题上的工程名带着的「玻璃」二字照留（「〈工程名〉玻璃下单汇总」写「〈工程名〉玻璃」）。
- 委外单上「项目：」后面常写成「日期（品牌）日期 木箱 验货」这样的批次说明，括号里的是品牌，不是项目名，project_name 填 null；单号后面括号里的名字（「单号（某某）」这种）也是客户的品牌，不是项目名。
- 原件上只有聊天截图里发言人的名字、没有开票资料、落款、委托方这些线索的，customer 填 null。
依据：2026-10-16 ~ 11-01 比对组的员工合同。2026-11-05 规则归类时认需方、项目名称的通用线索挪进了随包那一条；2026-12-08 项目名称里的批次与部位（2026-11-14 天津武清那一单）交给程序去掉。"""),
    36: (160, "宽和高没标明的怎么填（本厂）", """逐片明细的 height_mm（高度）和 width_mm（宽度）：写成「〈编号〉:〈A〉*〈B〉*〈厚度〉mm」的（带编号、第三个数是厚度，图纸上每块玻璃旁边常这么标——不管是从 CAD、图纸 PDF 还是截图里读出来的），前一个是宽、后一个是高。
依据：2026-10-16 比对组两单（员工开的合同），用户拍板「有图纸按图上的横竖」。表头写明了高宽的（「长」算高）、只写了两个数的照书写先后，2026-12-08 起都由程序摆（照表头摆正、程序规则「没标宽高的尺寸」）。"""),
    38: (158, "加工要求规则按此顺序", """加工要求一样一行，只写底单（下单资料、委外单、报价单、聊天记录、临时信息、图纸）里**真有的**那几样，底单没有的那一样整行不写（不写「无」「不充气」「不做」）；先后、编号、磨边、打孔开夹、均质、夹层、包装与提货、固定那几句都由程序排、由程序写，膜系与膜面、钢化与彩釉、中空本厂怎么写见那三条。
依据：2026-09-18 ~ 11-14 比对组十几单的员工合同；2026-11-14 拆成这一条和三条小的，2026-12-08 程序接管的那几样删掉，只留这一句。"""),
    73: (161, "玻璃配置（产品名称）的本厂写法", """产品名称照随程序发的「玻璃配置写全称」那一条写，另外几样是本厂的写法：
- 半径列或备注里写了半径的那几片，和同一个配置的平板分成两种产品名称、各自一组。
- 中空层：「(暖边)」写在中空层后面「12Ar暖边」；「黑色铝条」写「黑铝」（程序也照「产品名称的本厂写法」那一条改）。原件把 Low-E 敲成「L0W-E」的照原件写。
- 底单写「超级节能膜」、说明里写了它是无银膜的，写「无银Low-e」。
- 聊天里的夹胶简写，例「15+瓷白+15双白玻夹胶」写成「15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻」：夹胶里只写了颜色的「瓷白」「乳白」是胶片，写成「PVB（瓷白）」「PVB（乳白）」；瓷白胶片外本厂再配一层「PVB（透明）」；写出了 PVB 就不再写「夹胶」二字。
- 一般格式例："12mm超白钢化均质+1.52SGP(透明)+12mm超白双银Low-E钢化均质+24Ar暖边(结)+12mm超白钢化均质+1.52SGP(透明)+12mm超白钢化均质"
依据：2026-10-13 ALA 一单（黑色铝条写黑铝）；2026-10-19 比对组组5（半径列有数的单独一组）、组7（夹胶简写）；2026-10-27 比对组组8（暖边写在中空层后面、L0W-E 照写）。2026-11-14 落进公司库；2026-12-08 一片里的字序（厚度mm + 颜色 + 镀膜 + 弯 + 钢化程度 + 均质）交给程序排。"""),
    74: (162, "加工要求：膜系与膜面（本厂）", """- 膜系号照底单写，只写在「膜系」那一行（产品名称里只写镀膜的种类，程序会把产品名称里的膜系号拿掉）。底单没有膜系号、写的是「〈品牌〉单银〈数〉」「Low-e〈品牌〉〈数〉」这种的，膜系写「膜系〈品牌〉单银〈数〉」；聊天里换了牌子的（「用甲的，不用乙的」）以聊天里说的为准。
- 膜面：底单写了在第几面（如「镀膜在外视第4面」）就照它写（「膜面在室外看第四面」）；底单没写的不写，程序照产品名称和本厂缺省补。
依据：2026-10-13 ALA 一单（「镀膜在外视第4面」）；2026-10-19 比对组组5（膜系号只写在膜系行，用户拍板 2A）。2026-12-08 膜面的本厂缺省（两条程序规则）、「膜玻客户提供」交给程序。"""),
    75: (163, "加工要求：钢化与彩釉（本厂）", """- 钢化：只写弯的方向（正弯 / 反弯，不是弯钢的不写）和钢化标；钢化程度（半钢、全钢）在产品名称里，表面应力、弓形波形这类不写。底单没提弯向也没提钢化标的，不写钢化这一行（程序会在确认窗里问钢化标）。
- 钢化标：打 CCC 标的写「打CCC标+代码」，底单写了颜色、位置的照写在后面；底单明说只打 CCC 的写「打CCC标」；聊天里我方问打本厂的标还是客户自己的、客户回「你们的就行」「咱们的就行」的，是本厂的 CCC 标。客户自己的标由程序写「打客户自带标」。
- 彩釉：写成「彩釉：」开头的一行，例「彩釉：低温边部彩釉见图纸；」。低温釉还是高温釉照底单写；只在边上一圈的写「边部」、整面的写「满版」；高度、入钢尺寸、哪几条边这些细节不写，写「见图纸」；彩釉在第几面底单或图纸写明了才写后半句「彩釉面在室外看第〈几〉面」。
依据：2026-10-16 比对组三单（彩釉）；2026-10-25 用户「正常打标就是钢化打CCC标+代码」。哪些算彩釉，见随程序发的「加工要求：每家厂都一样的写法」。2026-12-08 客户自带标交给程序。"""),
    76: (164, "加工要求：中空（本厂）", """- 中空那一行照「中空：〈铝条〉，〈结构胶〉，〈充氩气〉；」写：铝条写颜色、暖边这类，结构胶写颜色。
- 飞边（中空合片之后有一片伸出来的那条边）写在这一行末尾、另起半句「飞边见图纸」，底单写了涂黑的接「飞边涂黑」，例「中空：折弯铝条，黑色结构胶，充氩气；飞边见图纸，飞边涂黑；」；哪几片有飞边写在编号里。
- 程序管的、你写不写都一样：暖边写「暖边条」、「Ar」写「充氩气」、「A」不写；结构胶只写颜色（牌子、型号、丁基胶、打胶要求不写）；底单写了的胶深、U 槽、粘附框由客户提供照原件补；底单没写铝条或结构胶的按本厂写法补。
依据：2026-10-23 比对组组7（「中空：折弯铝条，黑色结构胶，充氩气；飞边见图纸，飞边涂黑；」）；2026-10-27 比对组组8（暖边条）。2026-12-08 胶深、U 槽、粘附框由客户提供、丁基胶与打胶要求、结构胶的牌子交给程序。"""),
    77: (165, "送货地点与提货方式（本厂）", """`delivery_mode`（提货方式）、`delivery_place`（送到哪儿）照随程序发的「提货方式只在原文明确说了才回答」那一条认；底单说和之前下的订单一起送的（「与已下单 2 套玻璃一起送货某某工厂」这类），送货地点照原件写那一家工厂。
依据：2026-10-19 比对组组6（委外订货单写和已下的单一起送货，员工写「与前面订单一起送至〈那一家〉工厂」）。2026-12-08「回厂」= 代办运输交给程序。"""),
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
    return f"开发机（{who}账号）：程序接管了的规则删掉或只留一句（2026-12-08 批六）"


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
