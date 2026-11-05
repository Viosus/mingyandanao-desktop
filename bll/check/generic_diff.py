"""两张**任意**的表按某一列对齐，逐列比——不认业务，只认表（2026-09-14）。

用户原话：「我想做的核对功能并不是和玻璃行业强绑定的，需要能核对任意两份文件」。

和 `bll/check/cross_box.py` 的关系
---------------------------------
`cross_box` 干的其实就是这件事，只是键写死成**玻璃编号**、比的列写死成
宽/高/数量/面积/配置/图号。本模块把同一套骨架抽成通用的：
**键列可指定（也可自动猜）、比对列 = 两边都有的其余列**。
比对逻辑上的那几条经验原样搬过来，一条都不是新发明：

- **一边有一边没有的键，多了就收成一条**（真实单据能差出几百个键，逐条列＝刷屏，
  同 `cross_box._one_sided`）；收成一条也要给总数与例子。
- **数字按容差比**，不是按字符比（`4653.8` 与 `4654` 在 1mm 容差内是同一片）。
- **文字过语义词表**（`bll/check/semantics.py`）：同义折平、上下位分开报——
  「镀膜」对「Low-E」是「一边更笼统」，不是「对不上」。

口径
----
- **键列猜不出就说，不硬猜**（铁律 3）。猜的依据端到界面上（「按《玻璃编号》列对的」），
  人可以改成别的列。
- **同一个键在一边出现多次**要如实说——重复键会让「对齐」这件事本身失去意义，
  这时逐值比对的结论不可信，必须先讲清楚。
- **只比两边都有的列**；只有一边有的列单独报一条，不当成「值对不上」。
- 产出的是标准 `CheckFinding`，**上层一律不用改**：分区、结论、详情条、忽略、
  定位（`bll/check/locate.py`）全都照旧吃这一份结构。
- 纯 bll 零 Qt、零模型。
"""

from __future__ import annotations

from collections import defaultdict

from bll.check.semantics import (
    BROADER,
    DIFFER,
    NARROWER,
    SAME,
    Vocabulary,
    load_params as semantic_params,
)
from bll.check.focus import column_aspects
from bll.check.table_read import GenericTable
from schemas.order import CheckFinding

#: 本模块的规则 id。与 `rules.RULES` / `cross_box.RULE_IDS` 分开注册：
#: 那些认业务，这些只认表。中文名在 `bll/check/rules.RULE_TITLES`。
RULE_IDS = ("table-row-missing", "table-value-diff", "table-column-diff", "table-key-dup")

#: 一边有一边没有的键，超过这个数就收成一条（同 cross_box 的刷屏闸门）
_DEFAULT_MAX_REPORT = 60
#: 收成一条时举几个例子。**话术参数不是业务限值**，不进 YAML（同 cross_box._SAMPLE_N）
_SAMPLE_N = 5
#: 数字比对的缺省相对容差（0 = 必须逐位相同）。真值取 YAML
_DEFAULT_NUM_TOL = 0.0


def _num(text: str):
    """格子里的字读成数，读不出 None。读法只此一份：`bll/numfmt.parse_num`（2026-10-04 第五波合并：
    原先只去半角逗号，「1，234」读不成数、退回按文字比，与另一边的「1,234」被报成「一边是数字、一边不是」）。"""
    from bll.numfmt import parse_num

    return parse_num(text)


def _norm_header(name: str) -> str:
    """列名比对前的归一：去空白与换行。真实表头里「数量\n（块）」是常事。"""
    return "".join(str(name or "").split()).lower()


def guess_key_column(left: GenericTable, right: GenericTable) -> tuple[str, str, str]:
    """猜按哪一列对齐。返回 (左表列名, 右表列名, 中文说明)；猜不出返回 ("", "", 原因)。

    判据三条，都看得见、可解释（不是玄学打分）：
    1. 两边**都有**这一列（列名归一后相同）；
    2. 这一列在两边都**基本不重复**（重复的键没法对齐）；
    3. 两边的值**对得上不少**（交集占少的那边越高越好）。

    **猜不出就如实说**，让人去界面上指一列——绝不随便挑第一列凑合（铁律 3）。
    """
    if not (left.ok and right.ok):
        return "", "", "有一边没读出表来，没法挑对齐的列。"
    right_by_norm = {_norm_header(h): h for h in right.headers}
    best = None
    for lh in left.headers:
        rh = right_by_norm.get(_norm_header(lh))
        if not rh:
            continue
        lv = [v.strip() for v in left.column(lh) if v.strip()]
        rv = [v.strip() for v in right.column(rh) if v.strip()]
        if not lv or not rv:
            continue
        ls, rs = set(lv), set(rv)
        uniq = min(len(ls) / len(lv), len(rs) / len(rv))       # 越接近 1 越不重复
        overlap = len(ls & rs) / min(len(ls), len(rs))          # 两边对得上多少
        score = uniq * overlap
        if best is None or score > best[0]:
            best = (score, lh, rh, uniq, overlap)
    # 2026-09-28 铁律 12：这几句上核对页（键那一格的悬停）——只说对齐没成与原因，
    # 「请指定按哪一列对」是下一步，删
    if best is None:
        return "", "", "两张表没有名字相同的列，没法自动对齐。"
    score, lh, rh, uniq, overlap = best
    if overlap < 0.2:
        return "", "", (f"最像键的是《{lh}》列，但两边的值只对得上 {overlap:.0%}"
                        "，不敢拿它当对齐依据。")
    note = f"按《{lh}》列对的（两边值对得上 {overlap:.0%}）。"
    if uniq < 0.9:
        note += "这一列里有重复值。"
    return lh, rh, note


def shared_columns(left: GenericTable, right: GenericTable) -> list[str]:
    """两张表**都有**的列（按左表的写法列出来）。界面上那个「按哪一列对」只能从这里选
    ——只有一边有的列当不了对齐键。"""
    if not (left.ok and right.ok):
        return []
    right_norm = {_norm_header(h) for h in right.headers}
    return [h for h in left.headers if _norm_header(h) in right_norm]


def resolve_key(left: GenericTable, right: GenericTable, wanted: str) -> tuple[str, str, str]:
    """把界面上选的那一列落到两边的真实列名。返回 (左列, 右列, 说不通时的中文原因)。

    选的列在某一边没有时**如实说并退回自动猜**——比当场拒绝有用
    （人多半只是把列名记岔了一个字），但绝不假装按他选的对了（铁律 3）。
    """
    wanted = (wanted or "").strip()
    if not wanted:
        return "", "", ""
    norm = _norm_header(wanted)
    lh = next((h for h in left.headers if _norm_header(h) == norm), "")
    rh = next((h for h in right.headers if _norm_header(h) == norm), "")
    if lh and rh:
        return lh, rh, ""
    missing = "右边" if lh else "左边"
    return "", "", f"你选的《{wanted}》列在{missing}那张表里没有，这次按自动猜的对。"


def _where(table: GenericTable, row_no: int, key_header: str, key: str) -> str:
    """出处。**写成 locate 认得的形状**：`表「路径」/工作表/第 N 行（键列=键值）`。

    `第 N 行` 是原件里的物理行号，`bll/check/locate.py` 直接拿它跳，
    不用像玻璃那条路那样回头重扫（通用读取器读表时行号就在手里）。
    """
    sheet = table.sheet_name or "表"
    tail = f"（{key_header}={key}）" if key else ""
    return f"表「{table.source}」/{sheet}/第 {row_no} 行{tail}"


def _finding(rule_id: str, severity: str, message: str, *, expected: str = "",
             actual: str = "", where: str = "", src: str = "", item: str = "",
             aspects=(), column: str = "") -> CheckFinding:
    """`item` / `aspects` / `column`：这一条说的是哪一行（键值）、哪几样、哪一列（核对要求按它筛，`bll/check/focus`）。"""
    return CheckFinding(rule_id=rule_id, severity=severity, message=message,
                        expected=expected, actual=actual, where=where,
                        source_file=src, source_kind="table", item=item, aspects=list(aspects), column=column)


def _one_sided(rule_id: str, severity: str, names: list[str], have: str, miss: str,
               table: GenericTable, index: dict, key_header: str,
               max_report: int) -> list[CheckFinding]:
    """一边有、另一边没有的键。多了收成一条——但**总数与例子一个不少**。"""
    if not names:
        return []
    src = table.source
    if len(names) > max_report:
        sample = "、".join(names[:_SAMPLE_N])
        return [_finding(
            rule_id, "warning",
            f"「{have}」有 {len(names)} 个《{key_header}》在「{miss}」里找不到"
            f"（例如 {sample} 等）——两边可能根本不是同一批东西。",
            where=f"{have} × {miss}", src=src)]
    out = []
    for name in names:
        row_no = index[name][0].row_no
        out.append(_finding(
            rule_id, severity,
            f"《{key_header}》「{name}」只有「{have}」里有，「{miss}」里找不到。",
            expected=f"{miss}：没有", actual=f"{have}：第 {row_no} 行",
            where=_where(table, row_no, key_header, name), src=src, item=name, aspects=("pieces",)))
    return out


def compare_tables(left: GenericTable, right: GenericTable, *,
                   left_label: str = "左边", right_label: str = "右边",
                   key_left: str = "", key_right: str = "", key_column: str = "",
                   vocab: Vocabulary | None = None,
                   cfg: dict | None = None,
                   ran: list[str] | None = None) -> tuple[list[CheckFinding], str]:
    """比两张表。返回 (发现, 这一次是怎么对齐的中文说明)。

    对齐键三级：`key_left`/`key_right`（两边列名不同时用）→ `key_column`
    （界面上那个选择器选的一个名字，两边同名）→ 都没给就自动猜。
    **猜不出就不比值**，只回一条说明——胡乱对齐出来的「差异」比不比更糟。

    `ran`：传一个列表进来，本函数会把**这一趟真正评过的规则 id** 追加进去
    （2026-09-15 放行前审加）。调用方原先一律照 `RULE_IDS` 全报，于是
    「两张表压根没对齐成」时，核对报告照样写「另有 3 条规则跑完没报问题」——
    那三条一行都没跑过。**「跑完没问题」和「根本没跑」必须分得出来**（铁律 3），
    而只有这里知道走到了哪一步，所以判据放在这儿、不由调用方猜。
    """
    def _ran(*ids: str) -> None:
        if ran is None:
            return
        for rid in ids:
            if rid not in ran:
                ran.append(rid)

    params = ((cfg or {}).get("generic") or {})
    max_report = int(params.get("max_report") or _DEFAULT_MAX_REPORT)
    num_tol = float(params.get("number_tol") or _DEFAULT_NUM_TOL)
    sev_diff = str(params.get("severity") or "error")
    # `semantics:` 段 2026-09-17 接上（在此之前那四项没有一处代码读）：
    # broader 与 narrower 从此各有各的严重度——「这边写得更具体」是替对方定死了口径，
    # 本来就比「这边写得更笼统」重。没写 narrower 就跟 broader 同值 = 接上之前的行为。
    sem = semantic_params(cfg, fallback_severity=str(params.get("severity_broader") or ""))
    sev_broader, sev_narrower = sem["severity_broader"], sem["severity_narrower"]
    vocab = (vocab or Vocabulary()).configured(sem)

    if not left.ok or not right.ok:
        which = left_label if not left.ok else right_label
        note = (left.note if not left.ok else right.note) or "没读出表格内容。"
        _ran("table-row-missing")       # 只走到「有没有表」这一步，别的一条都没评
        return [_finding("table-row-missing", "info",
                         f"「{which}」没读出可比对的表：{note}",
                         where=f"{left_label} × {right_label}")], note

    # 界面上选了某一列（`key_column`）就按它对；选的列有一边没有时如实说并退回自动猜
    fallback_note = ""
    if key_column and not (key_left and key_right):
        key_left, key_right, fallback_note = resolve_key(left, right, key_column)

    if not (key_left and key_right):
        key_left, key_right, why = guess_key_column(left, right)
        if not key_left:
            _ran("table-row-missing")   # 对不齐就没比值、没比列、没查重复键
            return [_finding("table-row-missing", "info", fallback_note + why,
                             where=f"{left_label} × {right_label}")], fallback_note + why
        how = fallback_note + why
    else:
        how = f"按《{key_left}》列对的（你指定的）。"

    if not sem["enabled"]:
        # 关了词典就**说在明处**：措辞与「没登录时词表装不上」那句同一族口径
        # ——不说的话，逐格结论看着像查过词典才判的（铁律 3）。
        how += "这一次没查语义词典（config 的 semantics.enabled 关着），文字只按字面比。"

    _ran(*RULE_IDS)                    # 对齐成功：下面四类判据都会走一遍
    li = _index(left, key_left)
    ri = _index(right, key_right)
    out: list[CheckFinding] = []

    # 重复键：先说清楚，后面的逐值结论才有意义
    for label, idx, table in ((left_label, li, left), (right_label, ri, right)):
        dups = {k: v for k, v in idx.items() if len(v) > 1}
        if dups:
            sample = "、".join(f"{k}（{len(v)} 行）" for k, v in list(dups.items())[:_SAMPLE_N])
            out.append(_finding(
                "table-key-dup", "warning",
                f"「{label}」里《{key_left if idx is li else key_right}》有 {len(dups)} 个值重复"
                # 2026-09-28 铁律 12：只说重复与后果；「下面…要当心」是指路加劝告，删
                f"（{sample}），重复的键没法一一对上。",
                where=label, src=table.source, aspects=("pieces",)))

    out += _one_sided("table-row-missing", sev_diff,
                      [k for k in li if k not in ri], left_label, right_label,
                      left, li, key_left, max_report)
    out += _one_sided("table-row-missing", sev_diff,
                      [k for k in ri if k not in li], right_label, left_label,
                      right, ri, key_right, max_report)

    # 只有一边有的列
    l_norm = {_norm_header(h): h for h in left.headers}
    r_norm = {_norm_header(h): h for h in right.headers}
    for label, mine, other, table in ((left_label, l_norm, r_norm, left),
                                      (right_label, r_norm, l_norm, right)):
        only = [mine[n] for n in mine if n not in other]
        if only:
            out.append(_finding(
                "table-column-diff", "warning",
                f"「{label}」比「{right_label if label == left_label else left_label}」"
                f"多了 {len(only)} 列：{'、'.join(only[:_SAMPLE_N])}"
                f"{' 等' if len(only) > _SAMPLE_N else ''}——这几列没得比。",
                where=label, src=table.source))

    shared = [(l_norm[n], r_norm[n]) for n in l_norm
              if n in r_norm and l_norm[n] != key_left]
    reported = 0
    for key in li:
        if key not in ri:
            continue
        lrow, rrow = li[key][0], ri[key][0]
        for lh, rh in shared:
            if reported >= max_report:
                break
            verdict, why = _cell_verdict(lrow.get(lh), rrow.get(rh), vocab, num_tol)
            if verdict == SAME:
                continue
            reported += 1
            sev = sev_diff
            if verdict == BROADER:
                sev = sev_broader
            elif verdict == NARROWER:
                sev = sev_narrower
            out.append(_finding(
                "table-value-diff", sev,
                # 2026-11-04 用户「语言太过机械」：不再套《》「」，一句人话（「玻璃编号 BL-2 的宽两边不一样：1500 对 1510」）
                f"{key_left} {key} 的{lh}两边不一样：{why}"
                if verdict == DIFFER else
                f"{key_left} {key} 的{lh}：{why}",
                expected=f"{left_label}：{lrow.get(lh) or '空着'}",
                actual=f"{right_label}：{rrow.get(rh) or '空着'}",
                # 出处写被查那一边（2026-11-04）：编号小的那框当范本、差异算在后一框头上（2026-09-16 口径），
                # 报告上那一行与双击打开的就是要改的那一份
                where=_where(right, rrow.row_no, key_right, key), src=right.source,
                item=key, aspects=sorted(column_aspects(lh)), column=lh))
    if reported >= max_report:
        out.append(_finding(
            "table-value-diff", "info",
            f"逐格差异只列了前 {max_report} 条，还有更多没列出来。",
            where=f"{left_label} × {right_label}"))
    return out, how


def _index(table: GenericTable, header: str) -> dict:
    idx: dict[str, list] = defaultdict(list)
    for row in table.rows:
        key = (row.get(header) or "").strip()
        if key:
            idx[key].append(row)
    return dict(idx)


def _cell_verdict(a: str, b: str, vocab: Vocabulary, num_tol: float) -> tuple[str, str]:
    """一个格子对一个格子。数字按容差，文字过语义词表。"""
    a, b = (a or "").strip(), (b or "").strip()
    if a == b:
        return SAME, ""
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        if abs(na - nb) <= num_tol:
            return SAME, ""
        return DIFFER, f"{a} 对 {b}"
    if (na is None) != (nb is None):
        return DIFFER, f"{a or '空着'} 对 {b or '空着'}（一边是数字、一边不是）"
    return vocab.compare(a, b)

