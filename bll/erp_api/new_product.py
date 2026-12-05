"""在 ERP 里新建产品（2026-11-18，第 4 期最后一块）。零 Qt。

用户 2026-11-18：「新建产品要做」。ERP（LKD）的产品是**按层**定义的：每一层（玻璃 / 中空 / 夹层）挂着半成品编号 CItemNo、
半成品名 CItemName、厚度、颜色、强化（ItemGSType）、膜面、胶片、充气、封胶、胶深、**工序**（Wip）。建错一个，车间就按错的结构排产。

**只拿 ERP 现成的层来拼，不自己编任何一层的属性**（铁律 3）。2026-11-18 读过真 ERP 的层（`/BaseItem/Line?itemid=`）：组合产品里每一片
玻璃那一层和同名单片产品那一层的编号、名字、颜色、强化一模一样，**只有工序不同**（在中空里多「中空」、在夹胶里多「夹层合片,夹层下架」），
所以每一层都从**结构一样的现成组合产品**里拿（那一层在那个组合里的工序就是对的）：
1. 产品名按「+」拆成各层（`match.leaves`：分组括号去掉；玻璃 / 中空 / 夹层——中空认「12A」「16Ar…」，夹层认 PVB / SGP / EVA）。
   **夹层中空**（既有夹层又有中空）：中空隔开的每一段里带胶片的那几层是一组，ERP 存成一层「虚拟」（LvlID 1，名字编号是这一组各层接起来）
   下面挂这一组的各层（LvlID 2，层号 AA / A1 / AB…，ERP 按层号认上下级，新建时不交上级编号）——11-18 读过真库 0404 那几个就是这样；
2. 样板 = ERP 里各层种类、先后都一样、同名层最多、层的分组与编号是按 ERP 规矩拼出来的那个现成产品（同样多取最近建的）；
   产品类别（FKind）、计价面积系数、加工天数、中空类型跟它；
3. 每一层：与样板那一层同名就用样板的；不同名就到「各层种类一样、同一位置是这一层」的现成产品里找（最多看 `DONORS` 个），拿那一层；
   还找不到，再到**任何**含这一层、而且这一层在**同一种位置**上的现成产品里找（最多读 `DONORS_WIDE` 个，2026-11-24 用户：「产品也要能
   新建」——原先只认结构一模一样的，换个厚度、换个膜就建不出来）。位置 = (这一层的种类, 产品里有没有中空, 这片玻璃是不是挨着胶片)，
   `layer_position`：ERP 的工序跟着位置走（中空里多「中空」、夹胶里多「夹层合片,夹层下架」，11-18 读真库核过），同一种位置上拿来的
   那一层工序就是对的；单片产品、只夹胶的产品里的那一层不拿去做中空（位置不同）。
   哪一层哪儿都找不到 → 不建、说清是哪一层（2026-11-24 拍板：不替 ERP 建半成品）；**2026-12-04 改了**：人在窗里给那一层挑了
   「新建这一层」（`picks` 里那一层交的是一份挑法 {"kind": …, 各格}，见 `new_layer`），就照样板同一位置那一层的整行、换上挑的几格、
   照 ERP 的拼法拼编号名字、照 ERP 窗里的改法改工序（`new_layer.build`）；拼出来的这一层 ERP 里同一种位置上已经有了就拿现成的那一层。
   中空层的胶深跟样板（胶深是产品的事，不跟着捐层的那个产品走）；
4. 名字、编号照 ERP 产品定义窗的拼法（`app/controller/BaseItems.js` 保存那一段，照真库最近建的产品核过）：
   编号 = 各层半成品编号「+」接（一组外面套括号）、去掉 mm、有中空接「-胶深」；CompileItemName = 同样拼法的名字去掉 mm、接「-胶深」；
   快速查询 = 各片玻璃厚度「+」接；名字 = 各层半成品名「+」接、**不套括号**（真库里夹层中空的名字套括号的写法不一，平着写最好对得上合同）；
   打印名称同名字、夹层那一层「字母+PVB」写「PVB」；胶深：合同上写了（「胶深18mm」）而 ERP 胶深字典里有这一档就用它；
**逐层挑**（2026-12-02 用户：「录入erp的时候没法新建产品名称」；拍板「逐层从 ERP 半成品里挑」）：合同上某一层的写法 ERP 里
   一个都没有（「12Ar暖边(结)」对 ERP 的「12A暖边(结)」这种差几个字的）不再整份作废——那一层记进 `missing`，`layer_options`
   零请求从产品清单的名字里收**同一种位置**上 ERP 用过的层名、按相近度排好交给人挑；人挑了（`picks`）就按挑的那个名字去拿层，
   拿法照旧（样板 → 同结构 → 同一种位置，工序跟着位置走，ERP 里不多出没配工序的半成品）。名字一律照 ERP 规矩用各层拼，
   和合同上写的不一样不再拒收（原先「拼出来的名字…对不上」整份作废，用户报的正是这一句）；拼出来的名字 ERP 里已有启用着的
   产品时用那一个（`order_push.choose_new_product`）。
**2026-12-04 第二回**（用户：「新建产品的问题发了新版也没解决」，截图是挑了下拉里的「12mm白玻钢化镀膜」又被说成「ERP 里没有现成的这一层」）：
   - **认层名不看「无处理」**（`layer_key`）：ERP 拼一层的名字只去掉**第一个**「无处理」（`new_layer._glass_name`），拼产品名时去掉**全部**
     （`erp_names`）——原始名字里有两个「无处理」的那一层（两面膜面都挑了「无处理」这种），产品名里写「12mm白玻钢化镀膜」、层上存的是
     「12mm白玻无处理钢化镀膜」，下拉照产品名摆得出、按层名一个都对不上。比层名一律两边都去掉「无处理」。
   - **下拉里挑的读不到就说实话、拿掉**：照产品名摆出来的层名，读那几个产品的层都不叫这个名字（还有人手改过产品名的可能），这一层
     的挑法拿掉、这个名字记进 `dead` 不再摆（换一层重拼时带着），那一句说的是「只在产品名称里出现过」，不再说「哪个产品里都没有」。
   - **合同上那一层 ERP 里没有、照 ERP 字典拼得回合同上的写法**（`_auto_layer`：`new_layer.from_text` 只认字典里逐字出现在写法里的、
     认不出的那几格空着，拼出来的名字与合同上那一层归一后**一模一样**才算）：不用人点就当这一层挑了「新建这一层」（记进 `picks`、
     `created`），窗里那一层写「名字（新建）」、底下的产品名照拼；拼不回原样的照旧空着等人挑。录单窗遇到有新拼的层一律开窗给人看
     （`erp_push_dialog._new_product`），不会悄悄多出一个半成品。
   - 一层找不到时把读过哪几个产品、它们那个位置上叫什么记进运行记录（`logging` WARNING），真 ERP 上再出这一句能对着查。
5. 建之前查一遍（整份重取产品清单）有没有同名的，有就用它；`/BaseItem/VerifyWipSort` {Wips, Xtype: baseitem} 核工序先后；
   POST `/BaseItem/Add`（表单，同 ERP 产品定义窗那一下；层里的整数格交整数，交 1.0 ERP 整份拒掉、产品那一行却存下——11-18 实测，
   建到一半的那一个当场删掉）→ 回 {success, ItemId}（ERP 建出来就是启用的；不是就启用 `/BaseItem/Placed`）→ 回读各层核对。
   删除（建到一半、测试收尾用）：先 Placed F，再 `/BaseItem/Delete`（那一行 JSON）。
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from bll.erp_api import catalog, new_layer
from bll.erp_api.match import GAS
from bll.erp_api.session import ErpError

log = logging.getLogger(__name__)

DONORS = 4
#: 结构不一样、同一种位置上有这一层的现成产品最多读几个（每个一次 `/BaseItem/Line`）
DONORS_WIDE = 8
TEMPLATE_TRIES = 5
LAYER_MODEL_PATH = "/app/model/BaseItemDtl.js"
ZK_TYPES = ("单腔", "双腔", "三腔")
VIRTUAL = "虚拟"
_GAS = GAS                                       # 中空层：判据只在 `match.GAS`（认胶深管不管这个产品也用它）
_FILM = re.compile(r"PVB|SGP|EVA|胶片", re.I)
_HJ = re.compile(r"胶深\s*(\d+(?:\.\d+)?)\s*mm", re.I)
_LETTERS = "ABCDEFGHIJ"


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _key(text) -> str:
    from bll.erp_api import match

    return match.product_key(text)


#: ERP 拼名字时去掉的那几个字（层名去掉第一个、产品名去掉全部，见文件头 2026-12-04 第二回）
_NO_TREATMENT = "无处理"


def layer_name(text) -> str:
    """一层摆出来的名字：去掉「无处理」（与产品名里那一截同一个写法，下拉里不会出现同一层两种写法）。"""
    return _s(text).replace(_NO_TREATMENT, "")


def layer_key(text) -> str:
    """比层名用的写法：去掉「无处理」再归一（产品名里那一截与层上存的 CItemName 都用它比）。"""
    return _key(layer_name(text))


def _fmt(value) -> str:
    from bll.numfmt import fmt_num

    return _s(fmt_num(value))


def split_layers(name: str) -> list[str] | None:
    """产品名拆成各层（`match.leaves`）；有一层是空的回 None。"""
    from bll.erp_api import match

    parts = match.leaves(name)
    return parts if parts and all(parts) else None


def kind_of(part: str) -> str:
    if _GAS.match(part):
        return "中空"
    if _FILM.search(part):
        return "夹层"
    return "玻璃"


def structure(parts: list[str]) -> tuple:
    return tuple(kind_of(p) for p in parts)


def layer_position(kinds, index: int) -> tuple:
    """第 index 层（从 0 数）在产品里的位置：(种类, 产品里有没有中空, 这片玻璃是不是挨着胶片)。
    ERP 那一层的工序跟着它走（见文件头第 3 条），所以只拿同一种位置上的层。"""
    kinds = list(kinds)
    kind = kinds[index]
    laminated = kind == "玻璃" and any(0 <= j < len(kinds) and kinds[j] == "夹层" for j in (index - 1, index + 1))
    return kind, "中空" in kinds, laminated


def units(kinds) -> list[list[int]] | None:
    """各层怎么分组（下标）：夹层中空里中空隔开的每一段带胶片的是一组，别的一层一个；排不成的（胶片在两头、两片胶片挨着、
    一段里不止一片玻璃却没胶片）回 None。只有夹层没有中空的、只有中空的：一层一个（真库 2946 / 1603 就是平的）。"""
    kinds = list(kinds)
    if not ("中空" in kinds and "夹层" in kinds):
        return [[i] for i in range(len(kinds))]
    out: list = []
    seg: list = []

    def flush() -> bool:
        if not seg:
            return False
        ks = [kinds[i] for i in seg]
        if "夹层" in ks:
            if ks[0] != "玻璃" or ks[-1] != "玻璃" or any(a == b for a, b in zip(ks, ks[1:])):
                return False
        elif len(seg) != 1:
            return False
        out.append(list(seg))
        return True

    for i, k in enumerate(kinds):
        if k == "中空":
            if not flush():
                return None
            seg.clear()
            out.append([i])
        else:
            seg.append(i)
    return out if flush() else None


def glue_depth(requirements) -> str:
    """合同加工要求里写的胶深（「胶深18mm」里的 18）；没写回空串。"""
    req = "；".join(_s(x) for x in requirements) if isinstance(requirements, (list, tuple)) else _s(requirements)
    hj = _HJ.search(req)
    return _fmt(hj.group(1)) if hj else ""


def _hj_num(layer: dict) -> str:
    m = re.match(r"^(\d+(?:\.\d+)?)", _s(layer.get("ItemHJPly")))
    return m.group(1) if m else ""


def _suffix(rows: list[dict]) -> str:
    """ERP 拼编号时接在后面的「-胶深」：取最后一个中空层的胶深（ERP 保存那一段就是逐层覆盖、留最后一个）。"""
    hj = ""
    for r in rows:
        if _s(r.get("LayType")) == "中空":
            hj = _hj_num(r) or hj
    return f"-{hj}" if hj else ""


def _ordered(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: int(r.get("FLine") or 0))


def leaf_rows(rows: list[dict]) -> list[dict]:
    """各层里真有东西的那几层（不算夹层中空的虚拟层），按 FLine 排。"""
    return [r for r in _ordered(rows) if _s(r.get("LayType")) != VIRTUAL]


def _row_units(rows: list[dict]) -> list | None:
    """层按 ERP 存的样子分组：[(虚拟那一行或 None, [层…])…]；排得不对（下一级的层前面没有虚拟层、虚拟层下面没有层）回 None。"""
    out: list = []
    for r in _ordered(rows):
        if _s(r.get("LayType")) == VIRTUAL:
            out.append((r, []))
        elif int(r.get("LvlID") or 1) > 1:
            if not out or out[-1][0] is None:
                return None
            out[-1][1].append(r)
        else:
            out.append((None, [r]))
    return out if all(kids for _v, kids in out) else None


def erp_names(rows: list[dict]) -> dict:
    """照 ERP 产品定义窗的拼法，由各层（含虚拟层）算出名字、打印名称、编号、CompileItemName、快速查询、厚度。"""
    leafs = leaf_rows(rows)
    grouped_no, grouped_name = [], []
    for virtual, kids in _row_units(rows) or [(None, [r]) for r in leafs]:
        nos, names = [_s(k.get("CItemNo")) for k in kids], [_s(k.get("CItemName")) for k in kids]
        if virtual is not None:
            grouped_no.append("(" + "+".join(nos) + ")")
            grouped_name.append("(" + "+".join(names) + ")")
        else:
            grouped_no.extend(nos)
            grouped_name.extend(names)
    name = "+".join(_s(r.get("CItemName")) for r in leafs).replace("无处理", "")
    fname = "+".join(re.sub(r"[A-Za-z]PVB", "PVB", _s(r.get("CItemName"))) if _s(r.get("LayType")) == "夹层"
                     else _s(r.get("CItemName")) for r in leafs).replace("无处理", "")
    suffix = _suffix(leafs)
    glass = [r for r in leafs if _s(r.get("LayType")) == "玻璃"]
    return {
        "itemname": name, "itemfname": fname,
        "itemno": "+".join(grouped_no).replace("mm", "") + suffix,
        "CompileItemName": "+".join(grouped_name).replace("无处理", "").replace("mm", "") + suffix,
        "kscx": "+".join(_fmt(r.get("Ply")) for r in glass), "pnum": len(glass),
        "ply": _fmt(sum(float(r.get("Ply") or 0) for r in glass)),
        "tply": _fmt(sum(float(r.get("Ply") or 0) for r in leafs)),
    }


@dataclass
class ProductDraft:
    """要建的那个产品：名字、各层（ERP 层的整行，已改好层号，含夹层中空的虚拟层）、表单那几格、照着哪个现成产品建的。
    `parts`：合同上的各层；`chosen`：{层号: 用的 ERP 层名}（找到了的）；`missing`：{层号: 合同上那一层}（ERP 里没找到、要人挑的）；
    `picks`：人挑的 {层号: ERP 层名，或「新建这一层」的挑法 dict}；`created`：{层号: 新拼的那一层的名字}（ERP 里原先没有的，2026-12-04）；
    `bases`：{层号: 样板那一层的整行}（「新建这一层」照它建、照它预填）；`kind_no`：样板的产品类别（读 ProDict 用）；
    `seen_rows`：这一趟读过的现成层（核这家 ERP 的拼法参数用，`new_layer.rules`）；`dicts`：读过的字典（`new_layer.Dicts`，没读过是 None）。"""
    name: str
    layers: list = field(default_factory=list)
    form: dict = field(default_factory=dict)
    template: str = ""
    kind: str = ""
    problems: list = field(default_factory=list)
    parts: list = field(default_factory=list)
    chosen: dict = field(default_factory=dict)
    missing: dict = field(default_factory=dict)
    picks: dict = field(default_factory=dict)
    created: dict = field(default_factory=dict)
    bases: dict = field(default_factory=dict)
    kind_no: str = ""
    seen_rows: list = field(default_factory=list)
    dicts: object = None
    #: 合同上写的胶深 ERP 胶深字典里没有（「18mm」）：窗里摆「新建胶深」，人勾了录的时候先在 ERP 里加这一档（`datadict`，2026-12-04）
    glue_missing: str = ""
    #: {层号: {层名的 `layer_key`…}}：照产品名摆出来、读层却读不到的名字（下拉里不再摆；换一层重拼时带着，2026-12-04 第二回）
    dead: dict = field(default_factory=dict)

    def summary(self) -> str:
        if self.problems or not self.form:
            return ""
        return f"照「{self.template}」建，类别「{self.kind or '未提供'}」，编号「{self.form['itemno']}」"


def _lines_of(session, item_id) -> list[dict]:
    return catalog.records(session.get_json("/BaseItem/Line", {"itemid": item_id}))


def _conforms(item: dict, rows: list[dict], groups: list) -> bool:
    """这个现成产品能不能当样板：层按 ERP 规矩分组（与要建的那个分法一样）、名字的各层就是它存的各层、编号是按各层拼出来的。"""
    found = _row_units(rows)
    if found is None or [len(kids) for _v, kids in found] != [len(g) for g in groups] \
            or any((v is not None) != (len(g) > 1) for (v, _k), g in zip(found, groups)):
        return False
    names = erp_names(rows)
    return _key(names["itemname"]) == _key(item.get("ItemName")) and names["itemno"] == _s(item.get("ItemNo"))


def _tag_rows(layers: list[dict], groups: list, virtuals: list[dict]) -> list[dict]:
    """按分组排出要交的各层：顶层玻璃 / 虚拟层 A、B、C…，中空 1、2…；一组里的玻璃接上级的字母 + A、B…，胶片 + 1、2…；
    LvlID 1 / 2、FLine 从 1 数、上级编号与本行编号交 0（ERP 新建时按层号认上下级）；一组最后一层 EndTag T（ERP 拼名字时套右括号用）。"""
    out: list = []
    top_glass = top_gap = vi = 0
    for group in groups:
        first = layers[group[0]]
        if len(group) == 1 and _s(first.get("LayType")) == "中空":
            top_gap += 1
            out.append(dict(first, ItemTag=str(top_gap), LvlID=1, EndTag=""))
            continue
        tag = _LETTERS[top_glass]
        top_glass += 1
        if len(group) == 1:
            out.append(dict(first, ItemTag=tag, LvlID=1, EndTag=""))
            continue
        kids = [layers[i] for i in group]
        glass = [k for k in kids if _s(k.get("LayType")) == "玻璃"]
        out.append(dict(virtuals[vi], ItemTag=tag, LvlID=1, EndTag="",
                        CItemNo="+".join(_s(k.get("CItemNo")) for k in kids),
                        CItemName="+".join(_s(k.get("CItemName")) for k in kids),
                        Ply=round(sum(float(k.get("Ply") or 0) for k in kids), 4),
                        GPly=round(sum(float(k.get("Ply") or 0) for k in glass), 4), PieceNum=len(glass)))
        vi += 1
        g_n = f_n = 0
        for n, kid in enumerate(kids):
            if _s(kid.get("LayType")) == "玻璃":
                sub = tag + _LETTERS[g_n]
                g_n += 1
            else:
                f_n += 1
                sub = tag + str(f_n)
            out.append(dict(kid, ItemTag=sub, LvlID=2, EndTag="T" if n == len(kids) - 1 else ""))
    for i, row in enumerate(out):
        row.update({"FID": 0, "ItemID": 0, "FLine": i + 1, "PreID": 0, "ColorSelect": True, "PlySelect": True})
    return out


def _wide_donor(session, products: list[dict], shape: tuple, index: int, want: str, lay_type: str,
                *, known: dict, trace: list | None = None) -> dict | None:
    """同一种位置上有这一层的现成产品里拿那一层（`layer_position`；最近建的先看，最多读 `DONORS_WIDE` 个）。样板自己别的位置上
    有这一层也算（它的层已经读过，在 `known` 里：{ItemID: 层}，不再读一遍）。`want` 是 `layer_key`。
    `trace`：读过、名字对得上却没拿成的产品记进去（「产品名 → 那个位置上存的层名 / 层的种类」，找不到时写进运行记录）。"""
    where = layer_position(shape, index)
    seen = 0
    for item in sorted(products, key=lambda it: -int(it.get("ItemID") or 0)):
        if _s(item.get("Placed") or "T") == "F":
            continue
        their = split_layers(item.get("ItemName"))
        if their is None:
            continue
        kinds = structure(their)
        spots = [j for j, part in enumerate(their) if layer_key(part) == want and layer_position(kinds, j) == where]
        if not spots:
            continue
        rows = known.get(item.get("ItemID"))
        if rows is None:
            if seen >= DONORS_WIDE:
                break
            seen += 1
            rows = known[item.get("ItemID")] = _lines_of(session, item.get("ItemID"))
        got = leaf_rows(rows)
        if len(got) != len(their):
            if trace is not None:
                trace.append(f"{_s(item.get('ItemName'))}：存了 {len(got)} 层、名字是 {len(their)} 层")
            continue
        for j in spots:
            if layer_key(got[j].get("CItemName")) == want and _s(got[j].get("LayType")) == lay_type:
                return dict(got[j])
        if trace is not None:
            trace.append(f"{_s(item.get('ItemName'))}：第 {spots[0] + 1} 层存的是「{_s(got[spots[0]].get('CItemName'))}」"
                         f"（{_s(got[spots[0]].get('LayType'))}）")
    return None


def layer_options(products: list[dict], parts: list[str], index: int, skip=()) -> list[str]:
    """第 index 层（从 0 数）能挑的 ERP 层名：产品清单里**同一种位置**（`layer_position`）上用过的层名（零请求，按名字拆），
    最像合同上那一层的在前（同一个厚度的先，再按字面相近度）。停用的产品不算。`skip`：读过、读不到的那几个（`layer_key`）不摆。"""
    from difflib import SequenceMatcher

    if not parts or not 0 <= index < len(parts):
        return []
    shape = structure(parts)
    where = layer_position(shape, index)
    want = layer_key(parts[index])
    thick = re.match(r"^\s*(\d+(?:\.\d+)?)", _s(parts[index]))
    skip = set(skip or ())
    seen: dict = {}
    for item in products:
        if _s(item.get("Placed") or "T") == "F":
            continue
        their = split_layers(item.get("ItemName"))
        if their is None:
            continue
        kinds = structure(their)
        for j, part in enumerate(their):
            key = layer_key(part)
            if layer_position(kinds, j) == where and key not in seen and key not in skip:
                seen[key] = layer_name(part)

    def score(key: str) -> tuple:
        same = bool(thick) and re.match(rf"^{re.escape(thick.group(1))}(?!\d)", key) is not None
        return (0 if same else 1, -SequenceMatcher(None, want, key).ratio())

    return [seen[k] for k in sorted(seen, key=score)]


def _pick_name(value) -> str:
    """一层的挑法摆出来的名字：挑的 ERP 层名；「新建这一层」那一份没有名字（拼了才有）回空串。"""
    return "" if isinstance(value, dict) else _s(value)


def norm_picks(picks, n: int) -> dict:
    """人挑的几层归一：{层号(int): ERP 层名 str 或「新建这一层」的挑法 dict}；层号超出、空着的不要。"""
    out: dict = {}
    for k, v in (picks or {}).items():
        try:
            i = int(k)
        except (TypeError, ValueError):
            continue
        if not 0 <= i < n:
            continue
        if isinstance(v, dict):
            kind = _s(v.get("kind"))
            if kind in new_layer.FIELDS:
                spec = {"kind": kind}
                for f in new_layer.FIELDS[kind]:
                    got = v.get(f)
                    if (kind, f) in new_layer.MULTI:
                        got = [got] if isinstance(got, str) else list(got or [])
                        spec[f] = [_s(x) for x in got if _s(x)]
                    else:
                        spec[f] = _s(got)
                out[i] = spec
        elif _s(v):
            out[i] = _s(v)
    return out


def layer_dicts(session, draft: "ProductDraft") -> "new_layer.Dicts":
    """这一份草稿要用的 ERP 字典（读一次记在草稿上；按了停止照抛）。"""
    if draft.dicts is None or getattr(draft.dicts, "kind_no", "") != draft.kind_no:
        draft.dicts = new_layer.load(session, draft.kind_no)
    return draft.dicts


def layer_rules(draft: "ProductDraft", dicts) -> list:
    """照样板与读过的现成层核出来的拼法参数（`new_layer.rules`）。"""
    rows = list(draft.seen_rows) or [dict(r) for r in draft.bases.values()]
    return new_layer.rules(rows, dicts)


def catalog_layer_names(products: list[dict]) -> list[tuple[str, str]]:
    """产品清单里启用着的产品各层的名字 [(种类, 名字)…]（零请求，按名字拆；拼法分不出时当旁证，`new_layer.name_votes`）。"""
    out, seen = [], set()
    for item in products or []:
        if _s(item.get("Placed") or "T") == "F":
            continue
        for part in split_layers(item.get("ItemName")) or []:
            key = (kind_of(part), _s(part))
            if key not in seen:
                seen.add(key)
                out.append(key)
    return out


def _new_layer(session, draft: "ProductDraft", products: list[dict], shape: tuple, index: int, spec: dict,
               known: dict) -> dict | str:
    """第 index 层照挑法新拼一层（`new_layer.build`，照样板同一位置那一层）；拼出来的名字 ERP 里同一种位置上已经有了就拿那一层。"""
    base = draft.bases.get(index)
    if base is None:
        return "样板里没有这一层"
    dicts = layer_dicts(session, draft)
    rows = [dict(r) for rows_ in known.values() for r in leaf_rows(rows_)]
    combos = new_layer.rules(rows, dicts)
    built = new_layer.build(base, spec, dicts, combos, catalog_layer_names(products))
    if isinstance(built, str):
        return built
    existing = _wide_donor(session, products, shape, index, layer_key(built.get("CItemName")), _s(base.get("LayType")),
                           known=known)
    if existing is not None:
        if _s(existing.get("LayType")) == "中空" and _s(base.get("ItemHJPly")):
            existing["ItemHJPly"] = _s(base.get("ItemHJPly"))
        return existing
    draft.created[index] = layer_name(built.get("CItemName"))
    return built


def _auto_spec(session, draft: "ProductDraft", products: list[dict], index: int, part: str, known: dict) -> dict | None:
    """合同上第 index 层 ERP 里哪个产品都没有：照 ERP 字典拼得回合同上的写法，就交回那一份「新建这一层」的挑法（文件头 2026-12-04
    第二回）。只认字典里逐字出现在写法里的（`new_layer.from_text` 不给样板那一层），认不出的那几格空着；拼出来的名字与合同上那一层
    归一后（大小写、全半角、空白、「无处理」）一模一样才算，差一个字回 None（交给人挑）。读字典没成（不是按了停止）也回 None。"""
    base = draft.bases.get(index)
    if base is None:
        return None
    kind = _s(base.get("LayType"))
    if kind not in new_layer.FIELDS or kind != kind_of(part):
        return None
    try:
        dicts = layer_dicts(session, draft)
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        return None
    spec = new_layer.from_text(kind, part, dicts)
    if new_layer.problems(dicts, kind, spec):
        return None
    rows = [dict(r) for rows_ in known.values() for r in leaf_rows(rows_)]
    got = new_layer.resolve(kind, spec, dicts, new_layer.rules(rows, dicts), catalog_layer_names(products))
    if isinstance(got, str) or layer_key(got[1]) != layer_key(part):
        return None
    return norm_picks({index: spec}, index + 1).get(index)


def plan_product(session, name: str, products: list[dict], *, requirements=None,
                 hj_values: list | None = None, picks: dict | None = None, dicts=None,
                 dead: dict | None = None) -> ProductDraft:
    """照 ERP 现成的产品拼出要建的那个产品（只读 ERP，不写）。拼不成的理由在 `problems` 里（一条一句、不带句号）。
    `products`：产品清单（`catalog.products`）；`hj_values`：ERP 胶深字典里有的几档（「8mm」…，None = 不核）；
    `picks`：人逐层挑的 {层号: ERP 层名}（合同上那一层的写法 ERP 里没有时，见文件头「逐层挑」）；
    `dicts`：上一份草稿读过的字典（同一个产品类别就接着用，换一层不再读一遍）；
    `dead`：上一份草稿记下的读不到的层名（`ProductDraft.dead`，接着不摆）。"""
    draft = ProductDraft(name=_s(name))
    parts = split_layers(name)
    if parts is None:
        draft.problems.append(f"「{name}」里有一层是空的")
        return draft
    draft.parts = list(parts)
    draft.picks = norm_picks(picks, len(parts))
    draft.dead = {int(k): set(v) for k, v in (dead or {}).items() if str(k).lstrip("-").isdigit()}
    shape = structure(parts)
    groups = units(shape)
    if "玻璃" not in shape or groups is None:
        draft.problems.append(f"「{name}」各层排不成一个产品（玻璃、胶片、中空的先后不对）")
        return draft
    want = [layer_key(_pick_name(draft.picks.get(i)) or p) for i, p in enumerate(parts)]
    peers = []
    for item in products:
        their = split_layers(item.get("ItemName"))
        if their is None or structure(their) != shape:
            continue
        same = sum(1 for a, b in zip(want, (layer_key(x) for x in their)) if a == b)
        peers.append((same, item, their))
    if not peers:
        draft.problems.append(f"ERP 里没有结构是「{'+'.join(shape)}」的现成产品可以照着建")
        return draft
    peers.sort(key=lambda t: (-t[0], -int(t[1].get("ItemID") or 0)))   # 同样多时取最近建的（照现在的规矩拼的）
    template = None
    for _same, item, _their in peers[:TEMPLATE_TRIES]:
        rows = _lines_of(session, item.get("ItemID"))
        if _conforms(item, rows, groups):
            template = (item, rows)
            break
    if template is None:
        draft.problems.append("ERP 里结构一样的现成产品，层的分组或编号都不是按 ERP 的规矩拼的，没法照着拼")
        return draft
    t_item, t_rows = template
    t_leaves = leaf_rows(t_rows)
    known = {t_item.get("ItemID"): t_rows}         # 读过的产品的层（同一种位置上找层时不再读一遍）
    virtuals = [r for r in _ordered(t_rows) if _s(r.get("LayType")) == VIRTUAL]
    draft.template, draft.kind = _s(t_item.get("ItemName")), _s(t_item.get("KindName"))
    draft.kind_no = _s(t_item.get("FKind"))
    if dicts is not None and getattr(dicts, "kind_no", None) == draft.kind_no:
        draft.dicts = dicts
    draft.bases = {i: dict(row) for i, row in enumerate(t_leaves)}
    layers = []
    for i, part in enumerate(parts):
        spec = draft.picks.get(i)
        if isinstance(spec, dict):                  # 人挑了「新建这一层」（2026-12-04）
            got = _new_layer(session, draft, products, shape, i, spec, known)
            if isinstance(got, str):
                draft.missing[i] = part
                draft.problems.append(f"第 {i + 1} 层新建不了：{got}")
            else:
                layers.append(got)
                draft.chosen[i] = layer_name(got.get("CItemName"))
            continue
        if layer_key(t_leaves[i].get("CItemName")) == want[i]:
            layers.append(dict(t_leaves[i]))
            draft.chosen[i] = layer_name(t_leaves[i].get("CItemName"))
            continue
        found = None
        trace: list = []
        lay_type = _s(t_leaves[i].get("LayType"))
        donors = [it for _n, it, their in peers if layer_key(their[i]) == want[i] and it is not t_item][:DONORS]
        for it in donors:
            rows = known.get(it.get("ItemID"))
            if rows is None:
                rows = known[it.get("ItemID")] = _lines_of(session, it.get("ItemID"))
            got = leaf_rows(rows)
            if len(got) == len(parts) and layer_key(got[i].get("CItemName")) == want[i]                     and _s(got[i].get("LayType")) == lay_type:
                found = dict(got[i])
                break
            if len(got) == len(parts):
                trace.append(f"{_s(it.get('ItemName'))}：第 {i + 1} 层存的是「{_s(got[i].get('CItemName'))}」"
                             f"（{_s(got[i].get('LayType'))}）")
        if found is None:
            found = _wide_donor(session, products, shape, i, want[i], lay_type, known=known, trace=trace)
        if found is None and not spec:              # 人没挑：照 ERP 字典拼得回合同上的写法就当挑了「新建这一层」
            auto = _auto_spec(session, draft, products, i, part, known)
            got = _new_layer(session, draft, products, shape, i, auto, known) if auto is not None else None
            if isinstance(got, dict):
                draft.picks[i] = auto
                layers.append(got)
                draft.chosen[i] = layer_name(got.get("CItemName"))
                continue
        if found is None:
            draft.missing[i] = part
            if spec:                                # 照产品名摆出来的、读层读不到：记下不再摆，挑法拿掉
                draft.dead.setdefault(i, set()).add(want[i])
                draft.picks.pop(i, None)
                draft.problems.append(f"第 {i + 1} 层「{layer_name(spec)}」只在 ERP 的产品名称里出现过，"
                                      f"读那几个产品存的层都不叫这个名字")
            else:
                draft.problems.append(f"第 {i + 1} 层「{part}」ERP 里没有现成的这一层（哪个产品里都没有在同一种位置上的）")
            log.warning("新建产品「%s」第 %d 层「%s」没找到（照着建的「%s」）：%s", draft.name, i + 1,
                        layer_name(spec) if spec else part, draft.template,
                        "；".join(trace) if trace else "同一种位置上没有叫这个名字的产品")
        else:
            if _s(found.get("LayType")) == "中空" and _s(t_leaves[i].get("ItemHJPly")):
                found["ItemHJPly"] = _s(t_leaves[i].get("ItemHJPly"))     # 胶深是产品的事，不跟着捐层的那个产品走
            layers.append(found)
            draft.chosen[i] = layer_name(found.get("CItemName"))
    draft.seen_rows = [dict(r) for rows in known.values() for r in leaf_rows(rows)]
    if draft.problems:
        return draft
    hj = glue_depth(requirements)
    if hj and any(_s(r.get("LayType")) == "中空" for r in layers):
        value = f"{hj}mm"
        if hj_values is not None and value not in hj_values:
            draft.glue_missing = value
            draft.problems.append(f"合同上写的胶深 {value} ERP 胶深里没有这一档")
            return draft
        for row in layers:
            if _s(row.get("LayType")) == "中空":
                row["ItemHJPly"] = value
    rows = _tag_rows(layers, groups, virtuals)
    names = erp_names(rows)
    # 名字照 ERP 规矩用各层拼，和合同上写的不一样不拒收（2026-12-02）：窗里摆出来，人看着拼出来的名字点了才建
    hollow = sum(1 for r in layers if _s(r.get("LayType")) == "中空")
    zk = ZK_TYPES[hollow - 1] if _s(t_item.get("ZKType")) and 0 < hollow <= len(ZK_TYPES) else ""
    draft.layers = rows
    draft.form = dict(names, fkind=_s(t_item.get("FKind")), pmjrate=_fmt(t_item.get("PMJRate")) or "0", fmemo="",
                      itemid="", jgdays=_fmt(t_item.get("JGDays")) or "0", MaterialCode="", ZKType=zk,
                      GPItemCode="", CTStandard1="", CTStandard2="")
    if not draft.form["fkind"]:
        draft.problems.append(f"样板产品「{draft.template}」读不出产品类别")
    return draft


def hj_options(session) -> list[str] | None:
    """ERP 胶深字典里有的几档（层上写的那个，「8mm」「10mm」…）；读不出回 None（不核）。
    字典一行 {FName: "12mm", Code: "12", Name: "12mm(12)"}，产品编号后面接的是 Code；Code 和 FName 里的数不一样的那几档
    （真库有一档「7mm(14)」）不算——照层上的胶深拼出来的编号会和 ERP 自己拼的不一样。"""
    try:
        rows = catalog.records(session.get_json("/DataDict/DefinePro", {"dicttype": "ddItemHJPly", "p": "p"}))
    except ErpError:
        return None
    out = []
    for r in rows:
        name, code = _s(r.get("FName")), _s(r.get("Code"))
        m = re.match(r"^(\d+(?:\.\d+)?)mm$", name)
        if m and m.group(1) == code:
            out.append(name)
    return out or None


def _same(item: dict, name: str, glue: str) -> bool:
    """同一个产品：名字一样，编号带胶深的（中空产品照合同胶深建的）胶深也一样——ERP 里同一个名字按胶深各建一个（2026-12-04）。"""
    from bll.erp_api.match import glue_of

    return _key(item.get("ItemName")) == _key(name) and (not glue or glue_of(item.get("ItemNo")) == glue)


def find_named(session, name: str, glue: str = "") -> dict | None:
    """ERP 里（整份重取）已经有这个名字（`glue`：连同这个胶深）的启用产品就交回它。"""
    for item in catalog.products(session, refresh=True):
        if _same(item, name, glue):
            return item
    return None


def _rows_named(session, name: str, fkind: str, glue: str = "") -> list[dict]:
    """这一类下面（启用的、停用的、作废的都算）叫这个名字（`glue`：连同这个胶深）的产品那几行（列表那一行的整份字段）。"""
    rows = catalog.records(session.get_json("/BaseItem/List", {"kind": fkind, "often": -1, "ctNo": "", "Placed": "All"}))
    return [r for r in rows if _same(r, name, glue)]


def delete_product(session, row: dict) -> None:
    """删掉一个产品（停用之后照 ERP 前端那样交整行 JSON 给 /BaseItem/Delete）。只给「刚才这一下建出来的」用。"""
    if _s(row.get("Placed")) == "T":
        session.post_form("/BaseItem/Placed", {"itemid": row.get("ItemID"), "placed": "F",
                                               "ItemName": row.get("ItemName"), "ItemNo": row.get("ItemNo")})
        row = dict(row, Placed="F")
    session.post_json("/BaseItem/Delete", row)


def _typed(value, blank):
    """照 ERP 层模型那一格的类型交（int 格交 1.0 ERP 不收：「Input string '1.0' is not a valid integer」，11-18 实测）。"""
    if isinstance(blank, bool):
        return bool(value)
    if isinstance(blank, int):
        try:
            return int(round(float(value)))
        except (TypeError, ValueError):
            return blank
    if isinstance(blank, float):
        try:
            return float(value)
        except (TypeError, ValueError):
            return blank
    return value


def _undo_half_made(session, name: str, fkind: str, before: set) -> int:
    """建到一半（ERP 存了产品那一行、层没存进去——11-18 实测过）的那一个删掉；回删了几个。只删这一下新冒出来、一层都没有的。"""
    gone = 0
    for row in _rows_named(session, name, fkind):
        if row.get("ItemID") in before or _lines_of(session, row.get("ItemID")):
            continue
        try:
            delete_product(session, row)
            gone += 1
        except ErpError:
            pass
    return gone


def create_product(session, draft: ProductDraft, *, memo: str = "") -> tuple[dict, bool]:
    """建这个产品（ERP 建出来就是启用的；不是就启用）。返回 (产品那一行 {ItemID, ItemNo, ItemName, KindName…}, 这一次是不是新建的)；
    同名的启用产品已经有了就用它；同名的停用 / 作废着就不另建、说清。"""
    if draft.problems or not draft.layers:
        raise ErpError("产品没有建：" + ("；".join(draft.problems) or "没有层") + "。", code="plan")
    name, fkind = draft.form["itemname"], draft.form["fkind"]
    from bll.erp_api.match import glue_of

    glue = glue_of(draft.form.get("itemno"))          # 照合同胶深建的中空产品：同名不同胶深的不算已经有了
    existing = find_named(session, name, glue)
    if existing:
        return existing, False
    same_name = _rows_named(session, name, fkind)       # 同名的全部（别的胶深的也在）：建到一半删的时候一个都不碰
    before_rows = [r for r in same_name if _same(r, name, glue)]
    if before_rows:
        no = _s(before_rows[0].get("ItemNo"))
        raise ErpError(f"ERP 里有一个同名的产品「{name}」（编号 {no}）没有启用，没有另建。", code="plan")
    from bll.erp_api.approve import plain
    from bll.erp_api.order_push import model_fields

    blank = model_fields(session.get_text(LAYER_MODEL_PATH))
    if "UseNum" not in blank or "LayType" not in blank:
        raise ErpError("读不出 ERP 产品各层的格式，产品没有建。", code="data")
    layers = []
    for row in draft.layers:
        body = dict(blank)
        body.update({k: (_typed(v, blank[k]) if k in blank else v) for k, v in row.items() if v is not None})
        layers.append(body)
    wips = "^".join(f"{r['ItemTag']}`{_s(r.get('Wip'))}" for r in layers if _s(r.get("LayType")) == "玻璃")
    try:
        session.post_form("/BaseItem/VerifyWipSort", {"Wips": wips, "Xtype": "baseitem"})
    except ErpError as exc:
        if exc.code != "refused":
            raise
        raise ErpError(f"产品「{name}」的工序 ERP 说先后不对（{plain(str(exc))}），没有建。", code="refused") from exc
    form = dict(draft.form, fmemo=_s(memo), line=json.dumps(layers, ensure_ascii=False))
    try:
        got = session.post_form("/BaseItem/Add", form) or {}
    except ErpError as exc:
        if exc.code not in ("refused", "data"):
            raise
        undone = _undo_half_made(session, name, fkind, {r.get("ItemID") for r in same_name})
        tail = "，建到一半的那一个已经删掉" if undone else ""
        raise ErpError(f"ERP 没建成产品「{name}」（{plain(str(exc))}）{tail}。", code="refused") from exc
    item_id = int(got.get("ItemId") or 0) if isinstance(got, dict) else 0
    if not item_id:
        raise ErpError(f"ERP 没给新产品「{name}」的编号，不确定建上没有。", code="verify")
    back = _ordered(_lines_of(session, item_id))
    if [_s(r.get("CItemName")) for r in back] != [_s(r.get("CItemName")) for r in layers] \
            or [_s(r.get("Wip")) for r in back] != [_s(r.get("Wip")) for r in layers] \
            or [_s(r.get("ItemTag")) for r in back] != [_s(r.get("ItemTag")) for r in layers]:
        rows = [r for r in _rows_named(session, name, fkind) if r.get("ItemID") == item_id]
        tail = "，没有启用"
        if rows:
            try:
                delete_product(session, rows[0])
                tail = "，已经删掉"
            except ErpError:
                pass
        raise ErpError(f"ERP 里新建的产品「{name}」各层和要建的对不上{tail}。", code="verify")
    row = next((r for r in _rows_named(session, name, fkind) if r.get("ItemID") == item_id), {})
    if _s(row.get("Placed")) != "T":
        try:
            session.post_form("/BaseItem/Placed", {"itemid": item_id, "placed": "T", "ItemName": name,
                                                   "ItemNo": draft.form["itemno"]})
        except ErpError as exc:
            if exc.code != "refused":
                raise
            raise ErpError(f"ERP 建了产品「{name}」、没有启用（{plain(str(exc))}）。", code="refused") from exc
    item = {"ItemID": item_id, "ItemNo": _s(row.get("ItemNo")) or draft.form["itemno"], "ItemName": name,
            "KindName": draft.kind, "FKind": fkind, "PMJRate": draft.form["pmjrate"], "JGDays": draft.form["jgdays"],
            "ZKType": draft.form["ZKType"], "ItemFName": draft.form["itemfname"]}
    catalog.remember_product(session.host, item)
    return item, True
