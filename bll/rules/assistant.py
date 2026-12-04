"""对话里的规则助手（2026-10-09 规则中心第 ⑧ 件）。

用户拍板「规则助手放在明言AI 对话里」，并说「对话式的助手其实有权利问的细一些，让用户补充细节」。
对话那一侧（`bll/ai/kb_tools.skill_check` / `skill_propose`）在这里只做确定性的事，判断交给模型、决定交给人：

- **`check`（只读，不写库）**：把一份草稿和已生效的规则、等审的规则、程序护栏一起交给规则体检（`audit.run`，
  同一份问法，**查完不写缓存**——草稿每次都不一样，写进去只会把「AI 规矩」页签那一批挤出缓存），交回和这份草稿有关的那几条
  （矛盾 / 重复 / 与护栏相反）。改的是已有的哪一条时，那一条现在生效的那一版也放进同一次体检：草稿与它之间那一对不算
  （改法本来就和原来那一版不一样），它本来就有的冲突单列成「原来那一条就有的」——不然模型会为别人早就留下的冲突反复改、反复查。
  草稿已经带了程序执行的参数就当场校验（`program.validate`），对不上就不去体检、把类型目录交回去让模型问清楚。
  草稿是「原件没写就补一个缺省值 / 先问一句」那一类的，附上程序执行的规则那份类型目录（**只按字面认几个说法，当提醒、
  不当判定**：认错了只是多给一份目录，模型照样可以交成发给模型的规则，人照样在确认卡上看得见）。
- **`said_by_user`**：写规则的人的原话（`source_text`）只留档、永不发给模型；但它必须真是用户在这一段对话里说过的话，
  不是模型替他编的——空白、全角半角归一之后逐字在这个会话的用户发言里找得到才收，找不到存空（同引文回查那道闸的口径）。
  他分几句说的，模型会用「／」之类把几句接起来交（真 qwen 实测 3 次里 2 次这么交）：按 `_JOINERS` 切开、**每一段**都找得到才收。
- **`draft_key`**：交之前必须查过同一份草稿（chat_service 在弹确认卡之前按它拦，真 qwen 实测有一次没查就交了，
  交上去的那一版把用户没说过的范围与例子写了进去）。只看会变成规则的那几格：标题、正文（程序执行的看参数）、用在哪、改的是哪一条。
- **`with_base_scope`**：改已有的那一条、模型没给「用在哪」时照那一条原来的（原先缺省成「对话 · 各种单据」，
  一份只想改正文的提议会把一条合同规则悄悄挪到对话里去）。
- **`check(..., samples=)`**（2026-10-16「规则学习」第 ④ 件）：给了这段对话里放进来的单据，草稿里带着它们上的原话
  （`bll/rules/leak_check`）就点出来——只提醒不拦。照 ALA 那一单改规则时，示例里 ALA 的「信义原片」被模型抄到了另一单上。

纯 bll、零 Qt。
"""

from __future__ import annotations

import json
import re
import unicodedata

from bll import naming
from bll.knowledge.model import FEATURE_ZH, LAYOUT_ZH, RULE_KIND, STAGE_ZH, Page, slugify, validate_keys
from bll.rules import program

#: 草稿在体检那一批里的编号（不撞规则中心的 `rule:N` / `ver:N`、随包的 `shipped:…`、护栏的 `guard:…`）
DRAFT_ID = "draft:new"
#: 新提一条、模型没说用在哪时的缺省（`skill_propose` 与 `skill_check` 同一份，查的与交的才是同一个范围）
DEFAULT_FEATURE = "chat"
#: 模型把用户的几句原话接成一段时用的分隔（原话本身里的「/」也会被切开，切开之后每一段照样要逐字找得到）
_JOINERS = re.compile(r"[／/｜|\n；;…]+|\.{3,}")

#: 程序在钱、提货方式、交期上本来就怎么做（交给模型的，不上屏）。真 qwen 实测：模型照护栏那句「加法与面积由程序做」
#: 推出「原件没写金额时程序会算出来填上」，对用户说了一句不是事实的话。所以把实情直接交给它。
#: 改这里之前先对一遍代码：`ai_form._build` / `_totals`、`exports_statement_xls`、`ai_form._lead_delivery`、
#: `any_export._plan_asks`（缺漏确认窗问的是模板上的 `{{键}}`，表体行不在里面）、`assemble._keys_ok`。
PROGRAM_FACTS = {
    "合同、订单、订货明细每一行的面积与金额": (
        "原件写着的照印；原件没写面积、宽高数量都在的，程序按宽×高×数量÷1000000 算实际面积；原件给了单价、没写金额的，"
        "程序按面积×单价算（2026-10-12 起，程序规则）。模型自己不算。只有单价、没有尺寸也没有面积的行算不出，空着；"
        "按价档签的合同（合计取合同原件那一种），逐行算出来加不出原件的合计就不印逐行金额"),
    "合计数量、面积、金额": ("每一行都有才由程序加出来；有一行空着，合计就空着；原件写的合计和逐行加出来的对不上，两个都不印；"
                     "应结算货款 = 合计 − 定金，由程序算"),
    "程序规则（通用写法）": ("随程序发给每一家厂的那几条写法规则（日期写法、需方与项目名称、玻璃配置写全称、加工要求怎么排、"
                    "提货方式、合同抬头这类）不在 skill_list 里、改不了也关不掉，转格式时照样发给模型；本厂的规则和它们"
                    "说法不一样时以本厂的为准，只有提货方式只在原文明说时才填这一条推不翻"),
    "合同号那一格": ("合同、订单上印着「合同号」的那一格由程序填这一单的订单号（JX 开头，ERP 出的）；这一单还没有订单号就空着。"
                "原件上印的合同号不读、不问模型，规则也管不了这一格（2026-10-23 起只用订单号）"),
    "对账单每一行的面积与金额": "是表里的公式按高、宽、数量、单价算的",
    "提货方式": "原件明确写了才勾，没写两个框都空",
    "交货时间与加工要求末尾的固定话术": "中空玻璃、原件没写交期时按本厂资料配的天数补交货时间；固定话术按本厂资料补（都是配了才补）",
    "合同的订货时间": ("本厂资料配了「填开单当天」（order_date_today）时，加工承揽合同的订货时间由程序填转单那天的日期，"
                "原件上写的那个日子不用；没配就照原件抄（2026-10-16 起）"),
    "向人提问": ("转格式时模型不会问人；缺漏确认窗问的是：模板上一格一个值的空（需方、交货时间、业务经理这类）、"
              "程序执行的规则要问的那几项工序，以及程序自己拿不准的几样——产品名称有一层认不出、或同一种玻璃原文两处"
              "钢化程度说法不一样时问一句产品名称（下拉里摆几种写法），报价里落不进任何一档的那几种玻璃问单价，"
              "按个收的附加计费没写几个问个数，副框没写粘哪几条边问米数。出文件之前让人补；别的逐行的数不在窗里问"),
    "需方": ("程序只核不编：只在聊天发言人位置出现的名字（微信昵称，哪怕带着「玻璃」这类字）、只在文件名上或别的话里"
            "带到过的两三个字的简称，程序清掉、确认窗里问；单独写着的人名、带「公司 / 厂 / 店」的全称照模型填的印"),
    "没标宽高的两个数": ("本厂的「AI 规矩」里有「没标宽高的尺寸照书写先后」那一条程序规则（type=size_order）时，手写清单、聊天、"
                    "临时信息里只写了两个数的尺寸（「〈A〉×〈B〉=〈N〉块」）由程序照书写先后摆高和宽，模型填反了也照规则摆回来；"
                    "表头标明了宽高的照表头，同一对数原件别处的表上标明了宽高的、图纸上的两个数程序不动（照模型填的）；"
                    "没有那一条程序规则时由模型照文字规则填"),
    "单价按尺寸分档": ("原文按尺寸分档报了价（「5米内570元、5-7米770元」）时每一行由程序按最长边落档；一档前面写了是哪种玻璃的"
                  "只给那一种用；这种玻璃的几档都落不进（比最高一档还长）的行单价空着、确认窗里问，模型填什么都不采用"),
    "规则什么时候用得上": "规则只在「用在哪」那个功能里发给模型：用在核对的只在核对时带，转合同时不带；反过来也一样",
}

#: 「原件没写时补一个缺省值」的几种说法（只当提醒，见文件头）
_DEFAULT_WORDS = ("默认", "如无", "若无", "如没有", "若没有", "没写", "未写", "没有写", "缺省", "无特殊要求",
                  "没注明", "未注明", "没有注明")
#: 「先问一句」的几种说法
_ASK_WORDS = ("先提示", "先问", "提醒是否", "问一下", "确认是否", "问清")


def _fold(text) -> str:
    """比原话用：全角半角归一（NFKC），去掉所有空白。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def said_by_user(conn, session_id, text) -> str:
    """`text` 真是用户在这一段对话里说过的话就原样交回，不是（或读不出）就交回空串。"""
    want = str(text or "").strip()
    if not want or not session_id:
        return ""
    try:
        rows = conn.execute("SELECT content FROM chat_turns WHERE session_id = ? AND role = 'user' ORDER BY id",
                            (int(session_id),)).fetchall()
    except Exception:  # noqa: BLE001 - 读不出就当找不到：原话宁可不存，不许存一句没核过的
        return ""
    said = _fold("\n".join(str(r["content"] or "") for r in rows))
    folded = _fold(want)
    if folded and folded in said:
        return want
    parts = [_fold(p) for p in _JOINERS.split(want)]
    parts = [p for p in parts if p]
    return want if len(parts) > 1 and all(p in said for p in parts) else ""


#: 「用在哪」三格的中文叫法 → 代码。skill_list 交给模型看的是中文（「转格式」「各种单据」），模型照抄回来交
#: （2026-10-10 真 qwen 实测：feature 交了「转格式」，确认卡点了之后写入口拒收「适用只能是 any/chat/format…」）
_SCOPE_ZH = {"feature": FEATURE_ZH, "layout": LAYOUT_ZH, "stage": STAGE_ZH}


def _code_of(value, table: dict) -> str:
    text = str(value or "").strip()
    if text in table:
        return text
    return next((code for code, zh in table.items() if zh == text), text)


def with_base_scope(args: dict, base=None) -> dict:
    """改已有的那一条时，模型没给的「用在哪」「阶段」照那一条原来的（见文件头）；三格写成中文叫法的换回代码。
    不改调用方那一份。"""
    from bll.knowledge.model import norm_layout

    out = dict(args or {})
    if isinstance(out.get("layout"), (list, tuple)):
        out["layout"] = ",".join(str(x) for x in out["layout"])
    for key, table in _SCOPE_ZH.items():
        if not str(out.get(key) or "").strip():
            if base is not None:
                out[key] = getattr(base, key, "") or ""
        elif key == "layout":
            # 一条规则可以勾几种版式（2026-10-21）：「合同、订单」「contract,order」都认，归一成存的那种写法
            out[key] = norm_layout(out.get(key))
        else:
            out[key] = _code_of(out.get(key), table)
    if (str(out.get("enforce") or "") == "program" and str(out.get("type") or "") == naming.TYPE_CODE
            and str(out.get("feature") or "") not in ("format", "any")):
        # 起名的规则（2026-11-14）只在转出单据那一刻用（挑的现场是转格式）：「用在哪」写成对话的照样认不上，钉成转格式
        out["feature"] = "format"
    return out


def _ref_key(raw) -> str:
    ref = str(raw or "").strip()
    return f"rule:{ref}" if ref.isdigit() else ref


def draft_key(args: dict) -> str:
    """一份草稿的指纹：标题、正文（程序执行的看类型与参数）、用在哪、改的是哪一条。见文件头。"""
    a = with_base_scope(args or {})
    if str(a.get("enforce") or "") == "program":
        params = a.get("params") if isinstance(a.get("params"), dict) else {}
        what = ["program", str(a.get("type") or "when_missing"), params]
    else:
        what = ["prompt", _fold(a.get("title")), _fold(a.get("body"))]
    scope = [str(a.get(k) or "").strip() for k in ("feature", "layout")]
    return json.dumps(what + scope + [_ref_key(a.get("rule_id"))], ensure_ascii=False, sort_keys=True)


def catalog() -> dict:
    """程序执行的规则能做哪几种、参数怎么填（交给模型的，不上屏）。只此一份：类型与词表取自 `program`。"""
    return {
        "enforce": "program",
        # 「图纸的读法」（drawing_convention）由读图那一路交（`bll/dwg/convention_learn`），对话里不交，不摆；
        # 「绘图标准」（drawing_standard）在设置页那一组里看与改（`bll/dwg/draw/company`），同样不摆；
        # 「出单格式」（doc_template，2026-12-03）在设置页「出单格式」那一组里换与建（`bll/formats/company_templates`），也不摆
        "type": {code: zh for code, zh in program.TYPES.items()
                 if code not in ("drawing_convention", "drawing_standard", "doc_template")},
        "params（when_missing）": {
            "name": "这一项工序叫什么，最多 12 个字（如 磨边、钢化标、中空、结构胶）",
            "detect": "认这一项写没写的几个字，列表，每个最多 10 个字（如 [\"磨\"]、[\"CCC\", \"3C\", \"自带标\"]）",
            "value": "本厂的写法，最多 40 个字（如 精磨四边）；mode 是 ask_empty 时可以空着",
            "mode": dict(program.MODES),
            "when": dict(program.WHENS),
            "n": "when 是 small_piece 时要写的毫米数（1 到 10000）",
            "about": "when 是 mentions 时要写的那几个字，列表，每个最多 10 个字（如 [\"彩釉\", \"烤黑油\"]）：原件或加工要求里提到其中一个才用这一条",
            "bare": "true = 补的那一行照写法原样写、不接「工序名：」（「精磨四边。」）；不写 = 「磨边：精磨四边；」",
        },
        "params（config_default）": {
            "part": "产品名称（玻璃配置）里的哪一样：" + " / ".join(program.CONFIG_PARTS),
            "value": "钢化程度填 钢化 或 半钢化；胶片颜色填一个颜色，最多 4 个字（如 透明）",
            "管什么": ("夹胶或中空玻璃原件一片都没写钢化程度（也没说不钢化）时每一片写这个；胶片原件没写颜色时"
                    "在那一层胶片后面写「(颜色)」。只管产品名称，别的格子管不了"),
        },
        "params（field_default）": {
            "field": "合同上的哪一格：" + " / ".join(f"{k}（{zh}）" for k, (zh, _kind) in program.FIELD_DEFAULTS.items()),
            "value": "本厂的写法：天数那几格填一个数（如 3）；付款方式填一句，最多 30 个字（如 发货前付清全款）",
            "管什么": "原件没写这一格时，缺漏确认窗里预填这个（人可以改）；大合同（Word）上才有这几格",
        },
        "params（file_name）": {
            "pattern": ("转出来的单据起什么文件名（不带 .xlsx），由这几块拼成，别的字照写（最多 20 个）："
                        + "".join(f"〈{k}〉（{zh}）" for k, zh in naming.PIECES.items())
                        + "；如 〈两位年月日〉〈客户〉 写成 261031某某玻璃有限公司，〈两位年月日〉〈客户〉-〈项目〉 写成 261031某某玻璃有限公司-某某工程"),
            "管什么": ("转出来的合同、订单、对账单、订货明细起什么文件名；管哪几种看 layout（contract / order / statement / detail，"
                    "几种用逗号接，都管填 forms 或 any），feature 填 format。认不出的那一块不写、紧挨在它前面的字跟着不写；"
                    "同名的已经有了程序接「_2」。只管文件名，单据里的内容管不了"),
        },
        # 2026-11-14 加的两种（`program_more`）
        "params（config_word）": {
            "find": "产品名称里原件的写法，最多 8 个字、不带数字（如 C、黑色铝条）",
            "replace": "写成本厂的写法，最多 8 个字、不带数字（如 超白、黑铝）",
            "where": "after_thickness（厚度后面紧跟着的，如「6C」的 C）/ anywhere（哪里都算）",
            "管什么": "产品名称里某一种写法换成本厂的写法，只换字、数字一个不动；换完照常补 mm",
        },
        "params（req_numbering）": {
            "how": "none（加工要求不编号，模型编了的程序去掉）/ number（按「1、2、3」编号）",
            "管什么": "加工要求那一栏编不编号；管哪几种单据看 layout（contract / order…）",
        },
        # 2026-11-24 加的一种（`program_more`）
        "params（size_order）": {
            "first": "height（前一个数是高，后一个是宽）/ width（前一个数是宽，后一个是高）",
            "管什么": ("原件里只写了两个数、旁边没标宽高的尺寸（手写清单、聊天记录、临时信息里的「〈A〉×〈B〉=〈N〉块」）"
                    "照书写先后填高和宽；表头或旁边的字标明了宽高的、带厚度的三个数、图纸上读出来的不归它"),
        },
        "只管哪几种单据": ("when_missing：合同、不附明细的合同、订单（有加工要求那一栏的），layout 填 contract / order / forms；"
                     "file_name：看 layout 管哪几种单据"),
        "只管什么": ("加工要求那一栏里的一项工序（磨边、钢化标、中空、结构胶、膜面……）：原件的加工要求里没写这一项时，"
                   "往那一栏补一行或在缺漏确认窗里问。金额、单价、数量、面积、合计、定金、需方、订单号、日期、交期这些格子"
                   "它管不了"),
    }


def draft_page(args: dict) -> tuple[Page, list[str]]:
    """模型交来的草稿参数摆成一页（规则中心认的那种）。回 (页, 程序参数对不上的几句)。"""
    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    page = Page(slug=slugify(title) or "draft", title=title, body=body,
                feature=str(args.get("feature") or DEFAULT_FEATURE).strip() or DEFAULT_FEATURE,
                layout=str(args.get("layout") or "any").strip() or "any",
                stage=str(args.get("stage") or "global").strip() or "global",
                kind=RULE_KIND, priority=2, owner="", status="pending", source="db")
    page.id = DRAFT_ID
    bad: list[str] = []
    if str(args.get("enforce") or "") == "program":
        type_code = str(args.get("type") or "when_missing")
        params = args.get("params") if isinstance(args.get("params"), dict) else {}
        bad = program.validate(type_code, params)
        if not bad:
            page.title, page.body = program.render(type_code, params)
        page.extra = {"enforce": "program", "type_code": type_code, "params": dict(params)}
    return page, bad


def looks_like_default(body: str) -> bool:
    """正文像不像「原件没写就补一个缺省值 / 先问一句」（只按字面认，见文件头）。"""
    text = str(body or "")
    return any(w in text for w in _DEFAULT_WORDS + _ASK_WORDS)


def scope_zh(feature, layout) -> str:
    """「用在哪」写成人话（体检交回的草稿与确认卡上那一行同一份）。"""
    from bll.knowledge.model import layout_zh, norm_layout

    feature = str(feature or "").strip() or DEFAULT_FEATURE
    layout = norm_layout(layout)
    bits = [FEATURE_ZH.get(feature, feature)]
    if layout != "any":
        bits.append(layout_zh(layout))
    return " · ".join(bits)


def _scope(page: Page) -> str:
    return scope_zh(page.feature, page.layout)


def _sample_said(page: Page, base, samples) -> dict:
    """草稿里带没带样本单据上的原话（2026-10-16「规则学习」第 ④ 件，`bll/rules/leak_check`）：只提醒不拦。"""
    if not samples:
        return {}
    from bll.rules import leak_check

    exclude = [base.id] if base is not None else []
    if base is not None and getattr(base, "db_id", None) is not None:
        exclude.append(f"rule:{base.db_id}")
    try:
        found, notes = leak_check.check_drafts([("草稿", f"{page.title}\n{page.body}")], samples, exclude_ids=exclude)
    except Exception as exc:  # noqa: BLE001 - 只是提醒，查不了不拦体检
        import sys

        print(f"[rule-assistant] 查样本原话出错: {exc!r}", file=sys.stderr, flush=True)
        return {}
    out: dict = {}
    if found.get("草稿"):
        out["带着样本原话的"] = found["草稿"]
        out["带着样本原话的·说明"] = leak_check.SAID
    if notes:
        out["样本里没查的"] = notes
    return out


def check(conn, args: dict, owner: str = "", *, base=None, cfg: dict | None = None, llm_cfg: dict | None = None,
          chat_fn=None, should_stop=None, samples=()) -> dict:
    """查一份草稿（只读）。`base`：改的是已有的哪一条（规则中心那一条的 `Page`，或随程序发的那一条），没有就是新提一条。
    `samples`：这段对话里用户放进来的那几份单据（本机路径）——草稿里带着它们上的原话就点出来（只提醒不拦）。
    交回给模型看的一份 dict（不上屏）。永不抛。"""
    from bll.rules import audit

    page, bad = draft_page(with_base_scope(args, base))
    out: dict = {"草稿": {"标题": page.title, "正文": page.body, "用在哪": _scope(page)}}
    if (page.extra or {}).get("enforce") != "program":
        # 程序执行的规则正文由程序按参数写，不发给模型，不查
        out.update(_sample_said(page, base, samples))
    if base is not None:
        out["改的是"] = {"编号": base.id, "标题": base.title, "现在的正文": base.body}
        was = _scope(base)
        if was != _scope(page):
            # 真 qwen 实测（2026-10-10）：改 rule:2 的切割那一句，模型顺手把「各种单据」改成了「都适用」
            out["用在哪改了"] = f"原来是「{was}」，草稿改成了「{_scope(page)}」：用户没说要改范围，就别填 feature / layout"
    if bad:
        out["程序规则的参数对不上"] = bad
        out["程序执行的规则能做的"] = catalog()
        return out
    if not page.title or not page.body:
        out["说明"] = "草稿要有标题和正文"
        return out
    wrong = [b for b in validate_keys(page) if b.startswith(("「适用」", "「版式」", "「阶段」"))]
    if wrong:
        # 写入口会拒收的范围，在这里就说（不然要等确认卡点了之后才知道存不进去）
        out["用在哪对不上"] = wrong
        return out
    if (page.extra or {}).get("enforce") != "program" and looks_like_default(page.body):
        # 2026-10-16：原先括号里写「模型同时收到这句与护栏『原文没有就空着』」——10-15 护栏改了措辞（规则写明的缺省
        # 算提供了信息），这句话成了假的；这一类照样能交成写给模型的规则，交给程序只是更稳
        out["像是程序执行的那一类"] = ("正文像是「原件没写就补一个缺省值」或「先问一句」：这一类交给程序照着做更稳"
                                    "（写给模型的，模型偶尔照原文留空）。加工要求那一栏里的一项工序，"
                                    "问清楚工序名、认它的字、本厂写法、什么条件下才补、是补还是问，"
                                    "交成 enforce=program 的规则；程序管不了的（不是一项工序），照旧交成写给模型的规则。")
        out["程序执行的规则能做的"] = catalog()
    try:
        live, pending, why = audit.gather(conn, owner)
    except Exception as exc:  # noqa: BLE001
        out["体检"] = f"读不出已有的规则（{type(exc).__name__}），这一次没体检。"
        return out
    if why:
        out["公司库"] = why
    skip = getattr(base, "db_id", None)
    if skip is not None:
        original = next((p for p in live if p.db_id == skip), None)
        live = [p for p in live if p.db_id != skip]
        pending = [p for p in pending if p.db_id != skip]
    elif base is not None:
        original = next((p for p in live if p.slug == base.slug), None)
        live = [p for p in live if p.slug != base.slug]
    else:
        original = None
    # 改已有那一条时，它现在生效的那一版也放进同一次体检（还是一次模型调用）：草稿带着原来那一条的大半正文，
    # 原来就和别的规则打架的地方每查一次都会再报一遍，模型就为它们反复改草稿、反复查（2026-10-10 真 qwen 实测：
    # 一份只改切割那一句的改法查了 4 遍、来回近 7 分钟）。原来那一版也有的冲突单列成「原来那一条就有的」；
    # 草稿与原来那一版之间的那一对不算（改法本来就和原来不一样）
    batch_live = live + ([original] if original is not None else [])
    report = audit.run(batch_live, pending + [page], cfg=cfg, llm_cfg=llm_cfg, chat_fn=chat_fn,
                       should_stop=should_stop, remember=False)
    if not report.ok:
        out["体检"] = report.note or "这一次没体检成。"
        return out
    names = {p.id: p for p in live + pending}
    guards = {g.code: g.text for g in audit.guardrails()}
    base_id = original.id if original is not None else None
    already = {(f.b if f.a == base_id else f.a) for f in report.findings
               if base_id is not None and base_id in (f.a, f.b) and DRAFT_ID not in (f.a, f.b)}
    hits, old = [], []
    for f in report.findings:
        if DRAFT_ID not in (f.a, f.b):
            continue
        other = f.b if f.a == DRAFT_ID else f.a
        if other == base_id:
            continue
        if other in guards:
            hit = {"种类": f.kind, "另一边": "程序护栏：" + guards[other], "为什么": f.why}
        else:
            p = names.get(other)
            hit = {"种类": f.kind, "另一条": p.title if p is not None else other, "编号": other,
                   "正文": (p.body[:300] + ("…" if len(p.body) > 300 else "")) if p is not None else "",
                   "为什么": f.why}
        # 草稿里打架的是哪一句（体检摘的、程序逐字核过的）：每一对只报一条，理由可能说偏——2026-10-16 真千问跑
        # 「总结规则」，规则 9 草稿里真违反护栏的是「〈原片品牌〉原片」（原件没写品牌会被编一个），体检那一遍的理由却说成
        # 「质量要求一律写固定的一句」，规则助手照理由删掉了用户点名要的那一行、真毛病留着。给了原句，照它改
        quote = f.a_text if f.a == DRAFT_ID else f.b_text
        if quote:
            hit["草稿里打架的那一句"] = quote
        (old if other in already else hits).append(hit)
    out["体检"] = f"和已有的 {len(live)} 条、等审的 {len(pending)} 条、程序护栏一起看过（{report.model or '模型'}）"
    out["和它有关的"] = hits or "没有矛盾、重复或与护栏相反的"
    if old:
        out["原来那一条就有的"] = old
        out["原来那一条就有的·说明"] = ("这几处是改之前就有的冲突，不是这一次改出来的：照实告诉用户一句，"
                                    "别为它们反复改草稿、反复查（要一并改，由用户说）。")
    if any("另一边" in h for h in hits + old):
        out["程序本来就怎么做"] = PROGRAM_FACTS
    return out
