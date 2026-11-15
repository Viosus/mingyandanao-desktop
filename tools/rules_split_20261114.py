"""长规则拆小、写死的交给程序——公司库里那一半（2026-11-14，用户：「把建议的事情做了。定期和我确认哪些东西应该写死。
长规则拆小这个事情是一个大工程，现在该做了。」）。逐条去哪儿了在 `docs/claude/平台/25-规则中心.md` 四之十七。

取代两份没跑过的脚本：`rules_restructure_20261105.py`（11-05 归类那一半，要等各台电脑都升到 1.13.0；用户 2026-11-14
答「都升了，可以删」）与 `rules_project_name_20261114.py`（项目名称的批次部位不写，那一句并进了下面规则 34 的新一版）。

要做的（逐条核「眼前生效的那一版还是照着写的那一版」，有人改过、有等审的一版就跳过那一条、说出来，不盖人家改的）：
- **删掉**和随程序发的那一条重复的（删掉之后由随包同 slug 的那一条接上，或者说的事已经由随包规则、程序写死了）：
  21、22、32、35、37、65、68（随包一字不差或更全）；25、63（挪进随包「加工要求：每家厂都一样的写法」，程序做了）；
  8（随包「玻璃配置写全称」接上通用的那一半，本厂那一半新加一条）。删，不是关（2026-11-05 用户「重复的规则就删掉」）。
- **换成新一版**：38「加工要求规则按此顺序」5142 字拆成它（总的先后与骨架）+ 三条小的（膜系与膜面、钢化与彩釉、中空），
  程序写死的那几样（磨边、打孔开夹、均质、夹层的胶片、包装与提货、编号）只留一句；34 只留本厂那一半，加上项目名称的
  批次与部位不写（2026-11-14 天津武清那一单，用户拍板）；36 只留本厂那一半（表头写明的程序照表头摆正）。
- **新加**：「玻璃配置（产品名称）的本厂写法」（规则 8 的本厂那一半）；三条加工要求的小规则；一条填表那一步的
  「送货地点与提货方式（本厂）」（「回厂」原先写在规则 38 里，可那一条交给的是整理加工要求那一步，决定提货方式的
  填表那一步看不到）；三条程序规则：产品名称里厚度后面的「C」写「超白」、「黑色铝条」写「黑铝」（`config_word`），
  合同的加工要求不编号（`req_numbering`）。
- 规则 40（编号怎么认）不动：底下挂着一份每日合同分析交的等审改法（ver:117）。

**缺省只读**：连公司库、逐条打印要做什么，一个字不写。`--apply` 才写，而且要这台电脑上登录着有「审核确认」的公司账号
（`store.confirm_now` 的闸门；没有就只交成待确认，照实说）。新的三条程序规则要 1.15.0 及以上的程序才认（老版本「AI 规矩」
页签上写「认不出这一种程序规则」、照旧由模型照规则写，规则 38 / 8 的新一版里那几样都还留着一句）。

`patch_snapshot(pages)`：同一份改动套在本机快照（`<data_root>/knowledge/pages.json` 那种 dict 列表）上，给沙箱真跑对比用，
不碰公司库。

用法（先看再写）：
    .venv\\Scripts\\python.exe tools\\rules_split_20261114.py
    .venv\\Scripts\\python.exe tools\\rules_split_20261114.py --apply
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

#: 删掉：{规则编号: (眼前生效的那一版应是哪一版（版本的 id）, 随包同 slug 的那一条（没有就空着）, 去哪儿了)}
DELETE = {
    21: (141, "fmt-customer-on-stamp", "随包「需方常常只写在红色印章上」（同一个 slug，一字不差）"),
    22: (142, "fmt-delivery-date", "随包「交货时间原件没写就填 null」（同一个 slug，更全：工期 N 天程序算）"),
    32: (98, "不写入合同的玻璃", "随包「不写进单据的玻璃」（同一个 slug）"),
    35: (99, "比对组-玻璃肋也要做", "随包「玻璃肋也是这一单要做的玻璃」（同一个 slug）"),
    37: (101, "比对组-改过的单子与手写记号", "随包「改过的单子、手写记号与按尺寸分档的报价」（同一个 slug；按记号分组、按档取价程序也做）"),
    65: (104, "jx-chat-unit-price", "随包「聊天里报的玻璃单价照填每一行」（同一个 slug，更全：木箱按个）"),
    68: (116, "fmt-drawing-requirements", "随包「图纸上的加工要求从哪儿来」（同一个 slug）"),
    25: (143, "", "「一样都不许漏」在随包「加工要求：每家厂都一样的写法」里；固定那几句程序贴"),
    63: (114, "", "不钢化不写钢化、出厂价是自提在随包里；交期按天数、订单编号程序做；夹层那一行程序写"),
    8: (140, "fmt-product-config-full-name", "随包「玻璃配置写全称」（同一个 slug）接上通用的那一半，本厂那一半新加「玻璃配置（产品名称）的本厂写法」"),
}

R38_TITLE = "加工要求规则按此顺序"
R38_BODY = """加工要求一样一行，不编号。只写底单（下单资料、委外单、报价单、聊天记录、临时信息、图纸）里**真有的**那几样，照下面的先后排；底单没有的那一样整行不写——不写「无」「不充气」「不做」，也不要照着这里的字补。「〈〉」里换成这一单底单上写的；后面「——」那半句是说明，不抄。
膜系〈膜系号〉，膜面在室外看第〈几〉面；〈膜玻谁提供〉； ——只有配置里有膜系号或 Low-E 才写
〈原片品牌〉原片；精磨四边。 ——底单写了原片品牌才写前半句
钢化：〈正弯 / 反弯〉，〈钢化标〉；
打孔、开夹见图纸。 ——图纸上画了孔或门夹才有这一行
彩釉：〈低温 / 高温〉〈边部 / 满版〉彩釉见图纸，彩釉面在室外看第〈几〉面； ——只有底单写了彩釉、烤漆、烤黑油才写
均质：〈哪一种玻璃 / 哪几片〉均质处理； ——只有底单或配置写了均质才有这一行
夹层：〈胶片类型〉〈颜色〉胶片； ——配置里有夹胶（PVB、SGP、EVA）才有这一行；底单写了夹胶玻璃的封边要求（「封靓边」这类）接在后面
中空：〈铝条〉，〈结构胶〉，〈胶深〉，〈充氩气〉，〈粘附框由客户提供〉，〈装U槽见图纸〉；〈飞边见图纸，飞边涂黑〉； ——只有配置里有中空层（A、Ar、暖边、铝条）才写
〈包装〉，〈提货〉。 ——每一份都写这一行
磨边那一行（矩形一律「精磨四边。」，原件提到异形时在确认窗里问）、打孔开夹、均质、夹层的胶片那半句、包装与提货那一行，每一份都要有：你照底单写一句，程序照原件、产品名称、图纸和本厂写法改。「项目名称：」「成品质量符合国标。」「此单价含税…。」由程序贴，你不写；编号、先后、同一样不写两遍也由程序管。一单里几种玻璃要求不一样的（包装也算），每一种自己的那几样分开交（照「这一单有几种玻璃」那几句），是哪一种由程序写上。
提货那半句：写「回厂」的写「送至客户工厂」；底单说和之前下的订单一起送的写「与前面订单一起送至〈地点〉」。
膜系膜面、钢化标与彩釉、中空这几样本厂怎么写，见「加工要求：膜系与膜面（本厂）」「加工要求：钢化与彩釉（本厂）」「加工要求：中空（本厂）」三条。
依据：2026-09-18 ~ 11-14 比对组十几单的员工合同（逐条的来历在那三条里）。用户拍板：不编号（2026-10-16、10-19）、项目名称与质量价格那几行由程序贴、矩形默认精磨四边、出现异形才问、夹层照员工写（2026-10-23）、贴膜归包装与箱子写「〈箱〉包装」（2026-10-26、10-27）。2026-11-14 拆成这一条和三条小的，程序写死的那几样只留一句。"""

R34_TITLE = "需方和项目名称怎么认（本厂）"
R34_BODY = """`customer`（需方）、`project_name`（项目名称）照随程序发的「需方和项目名称是两样东西，别混」那一条认，本厂另外几样：
- 本厂（供方）是锦绣前程玻璃有限责任公司，合同表上已经印好，需方永远不会是这一家；名字里带「锦绣前程」的兄弟公司（如青岛锦绣前程节能玻璃有限公司）是另一家公司，可以是需方。
- 文件名、表格标题上的工程名带着的「玻璃」二字照留（「〈工程名〉玻璃下单汇总」写「〈工程名〉玻璃」）。
- 文件名、表格标题里的批次（「第一批」「第N批」）和跟在它后面的立面、部位（「东立面」「下沉庭院」这类）不是项目名称，连同中间的逗号一起不写（「〈工程名〉第一批〈立面〉，〈部位〉」写「〈工程名〉」）；工程名本身照原样抄。
- 委外单上「项目：」后面常写成「日期（品牌）日期 木箱 验货」这样的批次说明，括号里的是品牌，不是项目名，project_name 填 null；单号后面括号里的名字（「单号（某某）」这种）也是客户的品牌，不是项目名。
- 原件上只有聊天截图里发言人的名字、没有开票资料、落款、委托方这些线索的，customer 填 null。
依据：2026-10-16 ~ 11-01 比对组的员工合同；2026-11-14 比对组天津武清那一单（尺寸表的文件名带着批次与部位，员工合同只写工程名；用户拍板去掉）。2026-11-05 规则归类时认需方、项目名称的通用线索挪进了随包那一条。"""

R36_TITLE = "宽和高没标明的怎么填（本厂）"
R36_BODY = """逐片明细的 height_mm（高度）和 width_mm（宽度），表头写明了高、宽的照表头（程序也会照表头摆正）；本厂另外几样：
- 表头写「长」「宽」（「长（L）」「宽（W）」）的，长填高度、宽填宽度。
- 写成「〈编号〉:〈A〉*〈B〉*〈厚度〉mm」的（带编号、第三个数是厚度，图纸上每块玻璃旁边常这么标——不管是从 CAD、图纸 PDF 还是截图里读出来的），前一个是宽、后一个是高。
- 写成「〈A〉×〈B〉=〈N〉块」、只有两个数又没标哪个是宽哪个是高的（手写清单、聊天记录、临时信息里常这么写），照写的先后填：前一个填高度，后一个填宽度。手写清单旁边随手画的示意线、标的长度不改这个顺序。
依据：2026-10-16 比对组两单（员工开的合同），用户拍板「有图纸按图上的横竖，手写和聊天里没标的按书写顺序前高后宽」；2026-10-24 电动门一单（用户：「长是指高」）。"""

#: 换成新一版：{规则编号: (眼前生效的那一版应是哪一版, 新标题, 新正文)}
NEW_VERSIONS = {
    38: (152, R38_TITLE, R38_BODY),
    34: (151, R34_TITLE, R34_BODY),
    36: (118, R36_TITLE, R36_BODY),
}

#: 新加的几条发给模型的规则：(slug, 标题, 正文, 版式)
NEW_RULES = [
    ("jx-product-config-style", "玻璃配置（产品名称）的本厂写法", """产品名称照随程序发的「玻璃配置写全称」那一条写，另外几样是本厂的写法：
- 每一片按「厚度mm + 颜色 + 镀膜 + 弯 + 钢化程度 + 均质」连着写：「8mm超白弯半钢化」「10mm白玻弯钢化均质」「6mm超白双银Low-E钢化」「8mm超白无银Low-e弯半钢化」，不写成「弯半钢化双银Low-E」。
- 半径列或备注里写了半径的那几片，和同一个配置的平板分成两种产品名称、各自一组。
- 中空层：「(暖边)」写在中空层后面「12Ar暖边」；「黑色铝条」写「黑铝」（程序也照「产品名称的本厂写法」那一条改）。原件把 Low-E 敲成「L0W-E」的照原件写。
- 底单写「超级节能膜」、说明里写了它是无银膜的，写「无银Low-e」。
- 聊天里的夹胶简写，例「15+瓷白+15双白玻夹胶」写成「15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻」：夹胶里只写了颜色的「瓷白」「乳白」是胶片，写成「PVB（瓷白）」「PVB（乳白）」；瓷白胶片外本厂再配一层「PVB（透明）」；写出了 PVB 就不再写「夹胶」二字。
- 一般格式例："12mm超白钢化均质+1.52SGP(透明)+12mm超白双银Low-E钢化均质+24Ar暖边(结)+12mm超白钢化均质+1.52SGP(透明)+12mm超白钢化均质"
依据：2026-10-13 ALA 一单（黑色铝条写黑铝）；2026-10-19 比对组组5（镀膜写在弯、钢化程度前面，半径列有数的单独一组）、组7（夹胶简写）；2026-10-27 比对组组8（暖边写在中空层后面、L0W-E 照写）。2026-11-05 规则归类时从「玻璃配置写全称」那一条里拆出来的本厂那一半，2026-11-14 落进公司库。""", FORMS4),
    ("jx-req-coating", "加工要求：膜系与膜面（本厂）", """- 膜系号照底单写，只写在「膜系」那一行（产品名称里只写镀膜的种类，程序会把产品名称里的膜系号拿掉）。底单没有膜系号、写的是「〈品牌〉单银〈数〉」「Low-e〈品牌〉〈数〉」这种的，膜系写「膜系〈品牌〉单银〈数〉」；聊天里换了牌子的（「用甲的，不用乙的」）以聊天里说的为准。
- 膜面：底单写了在第几面（如「镀膜在外视第4面」）就照它写（「膜面在室外看第四面」）；底单没写才用本厂默认：单层 Low-E 写「在室外看第二面」，多层 Low-E 写「每个单片的外视第2面」（只有一片镀膜时程序照产品名称算那一片朝中空层的那一面，核一遍）。
- 膜玻谁提供：底单写了「膜玻我司提供」这类的写「膜玻客户提供」（下单资料是客户出的，「我司」指客户）；底单没提膜玻谁提供的不写（副框、附框由客户提供写在中空那一行，不是膜玻）。
依据：2026-10-13 ALA 一单（「镀膜在外视第4面」）；2026-10-19 比对组组5（膜系号只写在膜系行，用户拍板 2A）；2026-10-27 比对组组8（原件没提膜玻谁提供）；2026-10-28 比对组组9（只有一片镀膜、在夹胶的里片，员工写第四面）。2026-11-14 从「加工要求规则按此顺序」拆出来。""", FORMS4),
    ("jx-req-temper-glaze", "加工要求：钢化与彩釉（本厂）", """- 钢化：只写弯的方向（正弯 / 反弯，不是弯钢的不写）和钢化标；钢化程度（半钢、全钢）在产品名称里，表面应力、弓形波形这类不写。底单没提弯向也没提钢化标的，不写钢化这一行（程序会在确认窗里问钢化标）。
- 钢化标：客户自己的标只写「打客户自带标」，那个标在第几面、位置、尺寸、颜色、网号都不写；打 CCC 标的写「打CCC标+代码」，底单写了颜色、位置的照写在后面；底单明说只打 CCC 的写「打CCC标」；聊天里我方问打本厂的标还是客户自己的、客户回「你们的就行」「咱们的就行」的，是本厂的 CCC 标。
- 彩釉：写成「彩釉：」开头的一行，例「彩釉：低温边部彩釉见图纸；」。低温釉还是高温釉照底单写；只在边上一圈的写「边部」、整面的写「满版」；高度、入钢尺寸、哪几条边这些细节不写，写「见图纸」；彩釉在第几面底单或图纸写明了才写后半句「彩釉面在室外看第〈几〉面」。
依据：2026-10-16 比对组三单（客户自带标只写一句、彩釉）；2026-10-25 用户「正常打标就是钢化打CCC标+代码」。什么算客户自己的标、「正常打标」是本厂的 CCC 标、哪些算彩釉，见随程序发的「加工要求：每家厂都一样的写法」。2026-11-14 从「加工要求规则按此顺序」拆出来。""", FORMS4),
    ("jx-req-insulating", "加工要求：中空（本厂）", """- 中空那一行照「中空：〈铝条〉，〈结构胶〉，〈胶深〉，〈充氩气〉，〈粘附框由客户提供〉，〈装U槽见图纸〉；」写：铝条写颜色、暖边这类，结构胶写颜色，胶深底单写了的照写（如「胶深8mm」，没写不写），底单说粘附框 / 附框由客户提供的写「粘附框由客户提供」，有 U 槽写「装U槽见图纸」；丁基胶、打胶要求、品牌不写。
- 飞边（中空合片之后有一片伸出来的那条边）写在这一行末尾、另起半句「飞边见图纸」，底单写了涂黑的接「飞边涂黑」，例「中空：折弯铝条，黑色结构胶，充氩气；飞边见图纸，飞边涂黑；」；哪几片有飞边写在编号里。
- 程序管的、你写不写都一样：暖边写「暖边条」、「Ar」写「充氩气」、「A」不写；结构胶只写了牌号、或只是粘附框用的，写「黑色结构胶」；底单没写铝条或结构胶的按本厂写法补。
依据：2026-10-23 比对组组7（「中空：折弯铝条，黑色结构胶，充氩气；飞边见图纸，飞边涂黑；」）；2026-10-27 比对组组8（暖边条、粘附框由客户提供）；用户拍板胶深底单写了就写（9B）、粘附框由客户提供写进中空那一行（12B）。2026-11-14 从「加工要求规则按此顺序」拆出来。""", FORMS4),
    ("jx-delivery-place", "送货地点与提货方式（本厂）", """`delivery_mode`（提货方式）、`delivery_place`（送到哪儿）照随程序发的「提货方式只在原文明确说了才回答」那一条认，本厂另外两样：
- 写「回厂」的是送回下单那一家的工厂：提货方式填「代办运输」。
- 底单说和之前下的订单一起送的（「与已下单 2 套玻璃一起送货某某工厂」这类），送货地点照原件写那一家工厂。
依据：2026-10-19 比对组组6（委外订货单写和已下的单一起送货，员工写「与前面订单一起送至〈那一家〉工厂」）。「回厂」原先写在「加工要求规则按此顺序」里，那一条交给的是整理加工要求那一步，决定提货方式的填表那一步看不到，2026-11-14 挪到这里。""", FORMS4),
]

#: 新加的程序规则：(slug, 类型, 参数, 版式)
NEW_PROGRAM = [
    ("jx-config-word-c", "config_word", {"find": "C", "replace": "超白", "where": "after_thickness"}, FORMS4),
    ("jx-config-word-black-spacer", "config_word", {"find": "黑色铝条", "replace": "黑铝", "where": "anywhere"}, FORMS4),
    ("jx-req-no-numbering", "req_numbering", {"how": "none"}, "contract"),
]


def _by() -> str:
    from bll.auth import service

    who = service.shown_name() or "未登录"
    return f"开发机（{who}账号）：长规则拆小、写死的交给程序（2026-11-14）"


def plan(conn) -> list[tuple[str, str, str, bool]]:
    """[(做什么, 哪一条, 说明, 能不能做)]——能不能做 = 眼前生效的那一版正是照着写的那一版、没有等审的一版。"""
    from bll.rules import store

    out = []
    for rid, (vid, _slug, why) in DELETE.items():
        rule = store.get_rule(conn, rid)
        ok = (rule is not None and not rule.closed and rule.live_version_id == vid and rule.pending is None)
        state = "" if ok else (f"（跳过：眼前生效的是 ver:{getattr(rule, 'live_version_id', None)}"
                               f"{'、有等审的一版' if rule is not None and rule.pending is not None else ''}"
                               f"{'、已关' if rule is not None and rule.closed else ''}，照着写的是 ver:{vid}）")
        out.append(("删掉", f"rule:{rid}", why + state, ok))
    for rid, (vid, title, body) in NEW_VERSIONS.items():
        rule = store.get_rule(conn, rid)
        ok = rule is not None and not rule.closed and rule.live_version_id == vid and rule.pending is None
        old = len(rule.live.body) if rule is not None and rule.live is not None else 0
        out.append(("换成新一版", f"rule:{rid}", f"「{title}」正文 {old} 字改成 {len(body)} 字"
                    + ("" if ok else "（跳过：有人改过或有等审的一版）"), ok))
    for slug, title, body, _layout in NEW_RULES:
        have = store.find_slot(conn, "", slug)
        out.append(("新加一条", slug, f"「{title}」{len(body)} 字" + ("（跳过：已经有了）" if have else ""), have is None))
    from bll.rules import program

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
        ok, s, ref = store.propose(conn, page, base=f"rule:{rid}", updated_by=by)
        _confirm(conn, said, ok, s, ref, by)
    for slug, title, body, layout in NEW_RULES:
        if ("新加一条", slug) not in ok_refs:
            continue
        page = Page(slug=slug, title=title, body=body, kind="rule", feature="format", layout=layout, owner="")
        ok, s, ref = store.propose(conn, page, updated_by=by)
        _confirm(conn, said, ok, s, ref, by)
    for slug, type_code, params, layout in NEW_PROGRAM:
        if ("新加程序规则", slug) not in ok_refs:
            continue
        title, body = program.render(type_code, params)
        page = Page(slug=slug, title=title, body=body, kind="rule", feature="format", layout=layout, owner="",
                    extra={"enforce": "program", "type_code": type_code, "params": dict(params)})
        ok, s, ref = store.propose(conn, page, updated_by=by)
        _confirm(conn, said, ok, s, ref, by)
    return said


def patch_snapshot(pages: list[dict]) -> list[dict]:
    """同一份改动套在本机快照的页上（沙箱真跑对比用）：删掉的拿掉，新一版换正文，新加的接在后面。不碰公司库。"""
    from bll.rules import program

    out = [copy.deepcopy(p) for p in pages if p.get("id") not in {f"rule:{rid}" for rid in DELETE}]
    for p in out:
        rid = p.get("db_id")
        if p.get("id", "").startswith("rule:") and rid in NEW_VERSIONS:
            _vid, title, body = NEW_VERSIONS[rid]
            p["title"], p["body"] = title, body
    base = {"feature": "format", "stage": "global", "doc_kind": "", "customer": "", "match_terms": [], "kind": "rule",
            "priority": 2, "owner": "", "status": "confirmed", "source": "db", "source_ref": "", "heading_path": "",
            "file_id": None, "updated_at": "2026-11-14 00:00:00", "updated_by": "沙箱：rules_split_20261114"}
    n = 9000
    for slug, title, body, layout in NEW_RULES:
        n += 1
        out.append({**base, "slug": slug, "title": title, "body": body, "layout": layout, "id": f"rule:{n}",
                    "db_id": n, "extra": {"enforce": "prompt", "type_code": "", "params": {}, "rule_id": n,
                                          "version_id": n, "fingerprint": ""}})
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
