"""规则归类那一笔在公司库里的那一半（2026-11-05，用户：「把所有的规则做归类，把能通用于所有玻璃行业公司的规则写死，
把程序的逻辑相关的部分写死」）。分类表与每一条去哪儿在 `docs/claude/平台/25-规则中心.md` 四之十五。

**缺省只读**：连公司库、读规则中心、逐条打印要做什么（关哪几条、哪几条换成本厂那一半的新一版、新加哪一条），一个字不写。
`--apply` 才写，而且要再带 `--all-upgraded`——**每一台电脑都升到带这一笔的版本之后才能跑**：
关掉的那几条（和随包规则同一个 slug）关掉之后由随包那一条接上，而老版本的安装包里没有新的随包规则，
它们会退回老的那几条（「玻璃配置写全称」老的那一版只有两行），转出来的产品名称、加工要求会变差。

写之前逐条核「眼前生效的那一版还是我照着写的那一版」（版本号对得上），有人改过就跳过那一条、说出来，不盖人家改的。
`--personal` 另外关掉张浩雨个人的「加工要求按此顺序」（rule:70）——它和公司那一条、程序规则说的是一样的事；
个人的规则只有本人能定，没有这个参数不碰。

用法（先看再写）：
    .venv\\Scripts\\python.exe tools\\rules_restructure_20261105.py
    .venv\\Scripts\\python.exe tools\\rules_restructure_20261105.py --apply --all-upgraded
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BY = "开发机（张浩雨账号）：规则归类（2026-11-05）"

#: 整条都是每家厂一样的、随包里已经有同 slug 那一条的：关掉，随包那一条接上。{编号: (生效的那一版应是第几版, 去哪儿了)}
CLOSE_TO_SHIPPED = {
    21: (1, "随包「需方常常只写在红色印章上」一字不差"),
    22: (6, "随包「交货时间原件没写就填 null」（工期 N 天程序算）"),
    32: (4, "随包「不写进单据的玻璃」"),
    35: (2, "随包「玻璃肋也是这一单要做的玻璃」"),
    37: (3, "随包「改过的单子、手写记号与按尺寸分档的报价」（按记号分组、按档取价程序也做）"),
    65: (1, "随包「聊天里报的玻璃单价照填每一行」"),
    68: (1, "随包「图纸上的加工要求从哪儿来」"),
}
#: 说的事已经被随包规则或程序写死、没有本厂自己的东西的：关掉。
CLOSE_ABSORBED = {
    25: (4, "「一样都不许漏」挪进随包「加工要求：每家厂都一样的写法」；固定那几句程序贴"),
    63: (3, "不钢化不写钢化、出厂价是自提挪进随包；交期按天数、订单编号程序做"),
}
#: 产品名称：公司那一条（和随包同 slug）关掉、随包接上通用的那一半，本厂那一半新加一条
CLOSE_8 = (10, "随包「玻璃配置写全称」接上通用的那一半，本厂写法新加一条「玻璃配置（产品名称）的本厂写法」")

PRODUCT_STYLE_SLUG = "jx-product-config-style"
PRODUCT_STYLE_TITLE = "玻璃配置（产品名称）的本厂写法"
PRODUCT_STYLE_BODY = """产品名称照随程序发的「玻璃配置写全称」那一条写，另外几样是本厂的写法：
- 每一片按「厚度mm + 颜色 + 镀膜 + 弯 + 钢化程度 + 均质」连着写：「8mm超白弯半钢化」「10mm白玻弯钢化均质」「6mm超白双银Low-E钢化」「8mm超白无银Low-e弯半钢化」，不写成「弯半钢化双银Low-E」。
- 半径列或备注里写了半径的那几片，和同一个配置的平板分成两种产品名称、各自一组。
- 中空层：「16A黑色铝条(结)」写成「16A黑铝(结)」；「(暖边)」写在中空层后面「12Ar暖边」。
- 底单写「超级节能膜」、说明里写了它是无银膜的，写「无银Low-e」。
- 聊天里的夹胶简写，例「15+瓷白+15双白玻夹胶」写成「15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻」：夹胶里只写了颜色的「瓷白」「乳白」是胶片，写成「PVB（瓷白）」「PVB（乳白）」；瓷白胶片外本厂再配一层「PVB（透明）」；写出了 PVB 就不再写「夹胶」二字。
- 一般格式例："12mm超白钢化均质+1.52SGP(透明)+12mm超白双银Low-E钢化均质+24Ar暖边(结)+12mm超白钢化均质+1.52SGP(透明)+12mm超白钢化均质"
依据：2026-10-13 ALA 一单（黑色铝条写黑铝）；2026-10-19 比对组组5（镀膜写在弯、钢化程度前面，半径列有数的单独一组）、组7（夹胶简写）；2026-10-27 比对组组8（暖边写在中空层后面）。2026-11-05 规则归类时从「玻璃配置写全称」那一条里拆出来的本厂那一半。"""

#: 换成本厂那一半的新一版：{编号: (生效的那一版应是第几版, 新标题, 新正文)}
NEW_VERSIONS = {
    38: (11, "加工要求规则按此顺序", """加工要求一样一行，不编号（编号、先后、同一样不写两遍、几种玻璃写清是哪一种都由程序做）。照下面的样子写；底单没有的那一样整行不写，不写「无」「不充气」「不做」。「〈〉」里换成这一单底单上写的；后面「——」那半句是说明，不抄。
膜系〈膜系号〉，膜面在室外看第〈几〉面；〈膜玻谁提供〉； ——配置里有膜系号或 Low-E 才写
〈原片品牌〉原片；精磨四边。 ——底单写了原片品牌才写前半句
钢化：〈正弯 / 反弯〉，〈钢化标〉；
打孔、开夹见图纸。 ——图纸上画了孔或门夹（角上的缺口）才写；只有孔的写「打孔见图纸。」；孔数、门夹数程序写进编号和附加计费行，这一行不写数
彩釉：〈低温 / 高温〉〈边部 / 满版〉彩釉见图纸，彩釉面在室外看第〈几〉面； ——底单写了彩釉、烤漆、烤黑油才写
均质：〈哪一种玻璃 / 哪几片〉均质处理； ——程序照产品名称写这一行
夹层：〈胶片类型〉〈颜色〉胶片；〈封边〉； ——配置里有夹胶（PVB、SGP、EVA）就写；封边只有某一种要的，写在那一种下面
中空：〈铝条〉，〈结构胶〉，〈胶深〉，〈充氩气〉，〈粘附框由客户提供〉，〈装U槽见图纸〉；〈飞边见图纸，飞边涂黑〉； ——配置里有中空层（A、Ar、暖边、铝条）才写
〈包装〉，〈提货〉。 ——每一份都写这一行
各项本厂怎么写：
- 膜系、膜面：膜系号照底单写，只写在这一行。底单没有膜系号、写的是「〈品牌〉单银〈数〉」「Low-e〈品牌〉〈数〉」这种的，写「膜系〈品牌〉单银〈数〉」；聊天里换了牌子的以聊天里说的为准。膜面底单写了在第几面（如「镀膜在外视第4面」）就照它写（「膜面在室外看第四面」）；底单没写才用本厂默认：单层 Low-E 写「在室外看第二面」，多层 Low-E 写「每个单片的外视第2面」。底单写了「膜玻我司提供」这类的写「膜玻客户提供」（下单资料是客户出的，「我司」指客户）；底单没提膜玻谁提供的不写。
- 磨边：写「精磨四边。」；底单提到异形、把直边和异形边的磨法分开写的（「异形边粗磨」这类），写「精磨直边，异形边粗磨。」；前面不加「磨边：」；棱边宽度、对角线误差、抛光、砂轮修这类不写。
- 钢化：只写弯的方向（正弯 / 反弯，不是弯钢的不写）和钢化标。客户自己的标只写「打客户自带标」，那个标在第几面、位置、尺寸、颜色、网号都不写；打 CCC 标的写「打CCC标+代码」，底单写了颜色、位置的照写在后面；底单只写「正常打标」「打标」「打钢化标」、没说打谁的标的，也写「打CCC标+代码」；底单明说只打 CCC 的写「打CCC标」；不打的写「不打任何钢化标」。表面应力、弓形波形这类不写。
- 彩釉：只在边上一圈的写「边部」、整面的写「满版」；高度、入钢尺寸、哪几条边这些细节不写，写「见图纸」；彩釉在第几面底单或图纸写明了才写后半句。
- 夹层：照配置写胶片类型和颜色（「2.28PVB(透明)」写「夹层：PVB透明胶片；」，「1.52SGP(透明)」写「夹层：SGP透明胶片；」）；几种胶片的写一次、用「，」隔开；封边要求接在后面。胶片品牌、边部除胶这类不写。
- 中空：铝条写颜色、暖边这类（暖边写「暖边条」，不写「暖边铝条」）；结构胶写颜色，只写了牌号、没写颜色的写「黑色结构胶」；胶深底单写了的照写（如「胶深8mm」）；「Ar」写「充氩气」，「A」不写；底单说粘附框 / 附框由客户提供的写「粘附框由客户提供」；有 U 槽写「装U槽见图纸」；丁基胶、打胶要求、品牌不写。飞边（中空合片之后有一片伸出来的那条边）写在这一行末尾、另起半句「飞边见图纸」，底单写了涂黑的接「飞边涂黑」；哪几片有飞边写在编号里。
- 包装与提货写成一行「〈包装〉，〈提货〉。」，前面不加「包装：」「送货地点：」。包装写用什么包：贴膜、珍珠棉、铁架、裸片、箱子，几样一起用「+」连，贴膜写在最前（「双面贴膜」「室内面贴膜」，没说哪一面的写「贴膜」）、箱子写在最后写成「〈箱〉包装」（「双面贴膜+珍珠棉+木箱包装」）；只说了用箱子、没说材质的写「木箱包装」；防雨膜不写；底单没写包装的写「裸片」，只写了贴膜的贴膜代替「裸片」。提货写「自提」「工厂装柜」「送至〈地点〉」（地点照底单写的交货地点、送货地点；几份文件说的地点不一样时以聊天记录、临时信息里最后说的为准）「送货」「送至客户工厂」（写「回厂」的）「与前面订单一起送至〈地点〉」。例：「裸片，自提。」「珍珠棉+木箱包装，送至〈地点〉。」「双面贴膜，送至〈地点〉。」
- 程序自己贴、你不用写的几行：「项目名称：〈项目名〉」、「成品质量符合国标。」、「此单价含税〈含运费〉〈含自爆〉。」与后面那两句。
依据：2026-10-13 ALA 一单、2026-09-18 一单下单资料、2026-10-16 ~ 11-05 比对组十一单的员工合同。用户拍板：不编号（2026-10-16、2026-10-19 1A）、项目名称与质量价格那几行由程序贴、矩形默认精磨四边、出现异形才问、胶深底单写了就写（9B）、粘附框由客户提供写进中空那一行（12B）、膜系号只写在膜系行（2A）、送货地点以聊天里说的为准（8）、夹层照员工写（2026-10-23）、贴膜归包装与箱子写「〈箱〉包装」（2026-10-26）、箱子默认木箱防雨膜不写（2026-10-27）。2026-11-05 规则归类时每家厂都一样的那几条挪进随包「加工要求：每家厂都一样的写法」，程序做的不再写。"""),
    34: (6, "需方和项目名称怎么认（本厂）", """`customer`（需方）、`project_name`（项目名称）照随程序发的「需方和项目名称是两样东西，别混」那一条认，本厂另外一样：
- 本厂（供方）是锦绣前程玻璃有限责任公司，合同表上已经印好，需方永远不会是这一家；名字里带「锦绣前程」的兄弟公司（如青岛锦绣前程节能玻璃有限公司）是另一家公司，可以是需方。
依据：2026-10-16 ~ 11-01 比对组的员工合同。2026-11-05 规则归类时认需方、项目名称的通用线索（开票资料、委外单的委托方、聊天里的名字加手机号、发言人不是需方、工地与批次不是项目名、文件名上的工程名）挪进了随包那一条。"""),
    36: (3, "宽和高没标明的怎么填（本厂）", """逐片明细的 height_mm（高度）和 width_mm（宽度），表头写明了高、宽的照表头（程序也会照表头摆正）；本厂另外几样：
- 表头写「长」「宽」（「长（L）」「宽（W）」）的，长填高度、宽填宽度。
- 写成「〈编号〉:〈A〉*〈B〉*〈厚度〉mm」的（带编号、第三个数是厚度，图纸上每块玻璃旁边常这么标——不管是从 CAD、图纸 PDF 还是截图里读出来的），前一个是宽、后一个是高。
- 写成「〈A〉×〈B〉=〈N〉块」、只有两个数又没标哪个是宽哪个是高的（手写清单、聊天记录、临时信息里常这么写），照写的先后填：前一个填高度，后一个填宽度。手写清单旁边随手画的示意线、标的长度不改这个顺序。
依据：2026-10-16 比对组两单（员工开的合同），用户拍板「有图纸按图上的横竖，手写和聊天里没标的按书写顺序前高后宽」；2026-10-24 电动门一单（用户：「长是指高」）。"""),
}

#: 程序规则换参数：{编号: (生效的那一版应是第几版, 新参数, 为什么)}
PROGRAM_PARAMS = {
    30: (1, {"detect": ["暖边", "间隔条", "铝框", "折弯", "插角", "连续弯"], "mode": "fill", "name": "铝条",
             "value": "折弯铝条", "when": "insulated"},
         "认「原件写了铝条」只认种类（折弯、暖边、间隔条…），「黑铝」「黑铝条」只是颜色：比对组组11「16A黑铝」，员工写「中空：黑铝，折弯铝条，黑色结构胶；」"),
}

PERSONAL_CLOSE = {70: (10, "个人规则「加工要求按此顺序」：说的事公司那一条与程序规则（磨边、钢化标、铝条、结构胶的缺省）都管着")}


def _live_no(rule) -> int | None:
    return getattr(rule.live, "no", None) if rule is not None and rule.live is not None else None


def plan(conn, *, personal: bool) -> list[tuple[str, int, str, bool]]:
    """[(做什么, 规则编号, 说明, 能不能做)]——能不能做 = 眼前生效的那一版正是照着写的那一版。"""
    from bll.rules import store

    out = []
    groups = [("关掉（随包那一条接上）", CLOSE_TO_SHIPPED), ("关掉（挪进随包 / 程序做了）", CLOSE_ABSORBED),
              ("关掉（拆成随包通用 + 本厂一条）", {8: CLOSE_8})]
    if personal:
        groups.append(("关掉（个人规则）", PERSONAL_CLOSE))
    for what, table in groups:
        for rid, (no, why) in table.items():
            rule = store.get_rule(conn, rid)
            ok = rule is not None and not rule.closed and _live_no(rule) == no
            state = "" if ok else f"（跳过：眼前是第 {_live_no(rule)} 版 / {'已关' if rule and rule.closed else '在用'}，照着写的是第 {no} 版）"
            out.append((what, rid, why + state, ok))
    for rid, (no, title, body) in NEW_VERSIONS.items():
        rule = store.get_rule(conn, rid)
        ok = rule is not None and not rule.closed and _live_no(rule) == no and rule.pending is None
        old = len(rule.live.body) if rule is not None and rule.live is not None else 0
        state = "" if ok else "（跳过：有人改过或有等审的一版）"
        out.append(("换成本厂那一半", rid, f"「{title}」正文 {old} 字改成 {len(body)} 字{state}", ok))
    for rid, (no, params, why) in PROGRAM_PARAMS.items():
        rule = store.get_rule(conn, rid)
        ok = rule is not None and not rule.closed and _live_no(rule) == no and rule.pending is None
        out.append(("换参数", rid, why + ("" if ok else "（跳过：有人改过或有等审的一版）"), ok))
    have = store.find_slot(conn, "", PRODUCT_STYLE_SLUG)
    out.append(("新加一条", 0, f"「{PRODUCT_STYLE_TITLE}」{len(PRODUCT_STYLE_BODY)} 字"
                + ("（跳过：已经有了）" if have is not None else ""), have is None))
    return out


def apply(conn, steps, *, personal: bool) -> list[str]:
    from bll.knowledge.model import Page
    from bll.rules import store

    said = []
    todo = {rid for what, rid, _w, ok in steps if ok and what.startswith("关掉")}
    if todo:
        said.append(store.close(conn, [f"rule:{rid}" for rid in sorted(todo)], updated_by=BY))
    for rid, (_no, title, body) in NEW_VERSIONS.items():
        if not any(ok and r == rid and what == "换成本厂那一半" for what, r, _w, ok in steps):
            continue
        rule = store.get_rule(conn, rid)
        page = Page(slug=rule.slug, title=title, body=body, kind="rule", feature=rule.live.feature,
                    layout=rule.live.layout, stage=rule.live.stage, priority=int(rule.live.priority or 2), owner="")
        ok, s, ref = store.propose(conn, page, base=f"rule:{rid}", updated_by=BY)
        said.append(s)
        if ok and ref:
            said.append(store.confirm_now(conn, ref, updated_by=BY)[1])
    for rid, (_no, params, _why) in PROGRAM_PARAMS.items():
        if not any(ok and r == rid and what == "换参数" for what, r, _w, ok in steps):
            continue
        from bll.rules import program

        rule = store.get_rule(conn, rid)
        title, body = program.render("when_missing", params)
        page = Page(slug=rule.slug, title=title, body=body, kind="rule", feature=rule.live.feature,
                    layout=rule.live.layout, stage=rule.live.stage, priority=int(rule.live.priority or 2), owner="",
                    extra={"enforce": "program", "type_code": "when_missing", "params": dict(params)})
        ok, s, ref = store.propose(conn, page, base=f"rule:{rid}", updated_by=BY)
        said.append(s)
        if ok and ref:
            said.append(store.confirm_now(conn, ref, updated_by=BY)[1])
    if any(ok and what == "新加一条" for what, _r, _w, ok in steps):
        page = Page(slug=PRODUCT_STYLE_SLUG, title=PRODUCT_STYLE_TITLE, body=PRODUCT_STYLE_BODY, kind="rule",
                    feature="format", layout="forms", owner="")
        ok, s, ref = store.propose(conn, page, updated_by=BY)
        said.append(s)
        if ok and ref:
            said.append(store.confirm_now(conn, ref, updated_by=BY)[1])
    return said


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="真写（缺省只读）")
    ap.add_argument("--all-upgraded", action="store_true", help="确认每一台电脑都升到带这一笔的版本了")
    ap.add_argument("--personal", action="store_true", help="另外关掉张浩雨个人的「加工要求按此顺序」（rule:70）")
    args = ap.parse_args()
    if args.apply and not args.all_upgraded:
        print("没写：关掉的那几条由随包规则接上，老版本的安装包里没有新的随包规则——每一台电脑都升上来之后再带 --all-upgraded 跑。")
        return 2
    from bll.store import db

    conn = db.connect()
    try:
        steps = plan(conn, personal=args.personal)
        for what, rid, why, ok in steps:
            print(f"{'  ' if ok else '× '}{what} {'rule:' + str(rid) if rid else ''} {why}")
        if not args.apply:
            print("只读：一个字没写。真写带 --apply --all-upgraded。")
            return 0
        for s in apply(conn, steps, personal=args.personal):
            print(s)
    finally:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
