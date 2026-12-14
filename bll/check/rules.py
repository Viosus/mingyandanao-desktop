"""跨文件核对规则库：首批 10 条确定性规则（注册表 RULES 供 engine 调度）。

定位：每条规则 `fn(ctx, params) -> list[CheckFinding]`；ctx 见 bll/check/engine.py 的
CheckContext，params 为 config/check_rules.yaml 里该规则的整段配置（含 severity/容差/词表）。

口径（2026-08-26 拍板）：
- 容差/词表/开关全部来自 YAML，Python 内不写死业务数字；YAML 缺参数时产出
  info 级「参数未配置」发现并跳过该项，不猜默认值；
  （唯一的例外是 `AREA_FORMULA_DEFAULTS`，2026-10-04：那一份**规则自己不用**，只给识别表自检
  补缺——自检与规则共用 `area_off` 那一句判据，读不到 YAML 时不能就此不查。值与模板逐个相同。）
- 缺件（无合同/无任务单等）→ info 级「未提供，无法核对」发现，绝不静默放行；
- 发现的 message 用中文人话，expected/actual 原值回显，where 指明文件/表/行/单号；
- 流程↔备注映射复用 config/remark_slots.yaml 的 flow_to_remark；
  备注拆条复用 bll/remarks/split.py 的 split_remark_block（同一套确定性核心）。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from bll.config import load_remark_slots
from bll.formats.glass_no_marks import base_of as _no_base
from bll.numfmt import fmt_num
from bll.parsers.format_sheet import box_of
from bll.remarks.split import split_remark_block
from schemas.order import CheckFinding, MaterialLine, MaterialList, TaskSheet

if TYPE_CHECKING:  # 仅供类型标注，避免与 engine 的运行时循环导入
    from bll.check.engine import CheckContext

# 浮点噪声保护（非业务容差；业务容差全在 YAML）
_EPS = 1e-9


# ---------------------------------------------------------------- 公共小工具

def _sev(params: dict, default: str = "error") -> str:
    """这条发现算几级。

    **`default` 不是可有可无的装饰**（2026-09-15 放行前审实测复现）：厂里机器上的
    `config/check_rules.yaml` 是**装机那天**由 `first_run_setup.py` 从模板铺出来的，
    之后覆盖安装一律**原样保留**（`installer/erpf.iss` 注释里写明了，故意不写
    `[UninstallDelete]`）。于是**新版里新增的规则段，在所有升级上来的机器上一行都读不到**
    ——`engine` 对缺失的段按 `{}` 处理，缺省又是 `"error"`，一条设计成「提醒」的规则
    就在真实现场变成了「错误」，而 `workflow/stages.py` 看见 error 就把核对阶段判成
    blocked、写「先处理错误再往下走」，这一单卡住进不了报价。
    仓库里没有 `check_rules.yaml`，测试与离屏自检永远回落到新模板，所以这件事
    **只在升级态发生，全套测试都是绿的**。
    结论：**凡是缺省不该是 error 的规则，必须在代码里也写一份缺省**，不能只写在 YAML 里。
    """
    return str(params.get("severity") or default)


def _source_of(src) -> tuple[str, str]:
    """从契约对象取 (源文件路径, 来源类型)。取不到就留空，**不猜**（铁律 3）。

    `src` 是产出这条发现的那份单据（MaterialList / TaskSheet / Contract）。
    用户反馈第 4 条要能从一条发现点开出问题的那份文件，靠的就是这两个值——
    落库时按 source_file 回查 files.id（见 bll/store/stores.save_check_report）。
    """
    if src is None:
        return "", ""
    kind = {"MaterialList": "material_list", "TaskSheet": "task_sheet",
            "Contract": "contract"}.get(type(src).__name__, "")
    return str(getattr(src, "source_file", "") or ""), kind


def _finding(rule_id: str, params: dict, message: str, *,
             expected: str = "", actual: str = "", where: str = "",
             src=None, default_severity: str = "error") -> CheckFinding:
    source_file, source_kind = _source_of(src)
    return CheckFinding(rule_id=rule_id, severity=_sev(params, default_severity),
                        message=message,
                        expected=expected, actual=actual, where=where,
                        source_file=source_file, source_kind=source_kind)


def _info(rule_id: str, message: str, *, where: str = "", src=None) -> CheckFinding:
    """缺件/缺参数的如实说明：固定 info 级，actual 标「未提供」。"""
    source_file, source_kind = _source_of(src)
    return CheckFinding(rule_id=rule_id, severity="info", message=message,
                        expected="", actual="未提供", where=where,
                        source_file=source_file, source_kind=source_kind)


def _missing_param(rule_id: str, key: str) -> CheckFinding:
    # 2026-09-28 铁律 12：只说哪个参数没配、核不了；「请补全…」删（出处那一格仍写着 yaml）
    return _info(rule_id, f"规则参数「{key}」未配置，此项无法核对。",
                 where="config/check_rules.yaml")


def _tally(ctx, rule_id: str, *, compared: int, unit: str,
           skipped: int = 0, note: str = "") -> None:
    """记一笔「这条规则这一次真比了多少项」（2026-09-15）。

    只有**真的逐项比过**才记。发现列表里只有「对不上的」，所以零条发现有两种截然
    不同的含义——「比了 75 行行行都对」和「那几列压根没值、一项都没比」。核对报告
    要正面说「这些是对上的」，就必须能把这两种分开（铁律 3）。

    `skipped` 是**缺值跳过、没参与比对**的项数，不是「比过且没问题」的项数。
    报告里它会原样说出来：「75 行里 3 行缺尺寸没比」。

    写在 `ctx.tally` 上而不是改规则返回值：十条规则、两个入口、几十个用例都按
    `fn(ctx, params) -> list[CheckFinding]` 写着，改签名的代价远大于这件事本身。
    `ctx` 可能是测试里手搓的轻量对象，没有 tally 属性时**静默不记**——
    少一行报告说辞，总比让核对整个抛异常好。
    """
    bag = getattr(ctx, "tally", None)
    if not isinstance(bag, dict):
        return
    cur = bag.setdefault(rule_id, {"compared": 0, "skipped": 0, "unit": unit, "note": ""})
    cur["compared"] += int(compared)
    cur["skipped"] += int(skipped)
    cur["unit"] = unit
    if note:
        cur["note"] = (cur["note"] + "；" + note) if cur["note"] else note


def _num(params: dict, key: str) -> float | None:
    v = params.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def _fmt(v: float | int | None) -> str:
    """把一个数写成给运营看的样子。缺值说「未提供」，绝不写 0（铁律 3）。

    **不要退回 `f"{v:g}"`**（2026-09-15 修）：`%g` 是 6 位**有效数字**，于是
    ① 122 万的合同合计印成「1.23457e+06 元」——科学计数法不是人话（铁律 6）；
    ② 622384.45 与 622384.00 都印成「622384」，「金额不自觉」那句话会当着人的面
       摆出两个一模一样的数，看着像系统在胡说。金额差 4 毛钱也是差。
    小数留三位（面积够用、尺寸 4653.8 这种原样保留），整数不拖 `.0`。
    **`_fmt` 不参与出处字符串**（`_ml_where` / `_ts_where` 里一次都没调），
    所以改它对忽略签名零影响——这一点在动手前实查过。
    2026-10-04 起写法本身收进 `bll/numfmt.fmt_num`（这一波收成的那一份），这里只留「3 位、缺值说未提供」
    这一处的口径；nan / inf 也说「未提供」（原先印成「nan」）。
    """
    return fmt_num(v, 3) or "未提供"


#: area-formula 三个容差在代码里的缺省，**与 config/check_rules.example.yaml 同值**（铁律 4：
#: 升级上来的机器读不到新增的段）。核对规则自己缺参数时照旧报「参数未配置」（2026-08-26 口径不动）；
#: 这一份只给识别表自检（`bll/parsers/scan_selfcheck`）用——自检不出核对发现，读不到参数时不能就此不查。
AREA_FORMULA_DEFAULTS = {"material_piece_tol": 0.001, "task_piece_tol": 0.01, "line_total_tol": 0.01}


def area_formula_params(cfg: dict | None = None) -> dict:
    """area-formula 那一段的三个容差：现读 `check_rules.yaml`（`rules.area-formula`），缺的按代码缺省补。"""
    if cfg is None:
        try:
            from bll.config import load_check_rules

            cfg = load_check_rules() or {}
        except Exception:  # noqa: BLE001 - 配置坏了按缺省查，不让自检整个瘫掉
            cfg = {}
    # 哪一层写坏了（不是字典）都按缺省查——自检拿它取容差，不能因为配置写坏整个抛异常
    rules_cfg = cfg.get("rules") if isinstance(cfg, dict) else None
    section = rules_cfg.get("area-formula") if isinstance(rules_cfg, dict) else None
    if not isinstance(section, dict):
        section = {}
    out = dict(AREA_FORMULA_DEFAULTS)
    for key in AREA_FORMULA_DEFAULTS:
        got = _num(section, key)
        if got is not None:
            out[key] = got
    return out


def area_off(expect: float, written: float, tol: float, rel: float = 0.0) -> bool:
    """写着的面积和按尺寸算出来的差得超没超容差：|写的 − 算的| > max(tol, |算的| × rel)。

    **核对规则 area-formula 与识别表自检共用这一句**（2026-10-04 卡顿与瘦身第五波，审计 F11-7）：
    自检原先自己写了一份公式、容差是 max(0.01㎡, 1%)，文件头还写着「与核对引擎同一套口径」——
    4㎡ 的一片宽松 40 倍，Excel 读进来的行算不平也被默认勾上，存进料单之后核对页再报错误。
    `rel` 只给视觉识别 / 手写那条路（`scan_selfcheck`），核对规则恒为 0。
    """
    limit = max(tol, abs(expect) * rel) if rel > 0 else tol
    return abs(written - expect) > limit + _EPS


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║ 下面两个函数的返回值 = `check_findings.where_text`，而 `check_dismissals`   ║
# ║ 的忽略签名是 `(rule_id, where_text)` 两列（`bll/check/dismiss.py:36-39`）。 ║
# ║ **改动一个字符 = 现场已经忽略过的发现在下一次重跑时全部复活**，而且是静默的 ║
# ║ ——不报错、不红测试、没有任何提示。共库上又不能给 check_dismissals 加列      ║
# ║ （erpf_app 无 ALTER），所以换稳定签名这条路也走不通。                        ║
# ║                                                                          ║
# ║ 2026-09-14 用户报「位置列看不懂」（这里塞的是 60 字符绝对路径）时，解法是    ║
# ║ **在显示层重排**（`bll/check/present.split_where`），这两句一个字没动。      ║
# ║ 看着像待修的不一致（cross_box.py:110 已经用 `Path(...).name` 只取文件名），  ║
# ║ 但那是显示口径，不是这里。要改先读 `tests/test_check_where_signature.py`。   ║
# ╚══════════════════════════════════════════════════════════════════════════╝

def _ml_where(ml: MaterialList, sheet_name: str, glass_no: str, seq: int | None) -> str:
    src = ml.source_file or ml.project_name or "料单"
    row = f"玻璃编号 {glass_no}" if glass_no else f"第 {seq} 行"
    return f"料单「{src}」/{sheet_name}/{row}"


#: 生产任务单在出处里的开头（2026-10-23 起；之前是「任务单 <任务单号>」）
TASK_SHEET_PREFIX = "生产任务单"


def task_sheet_label(ts: TaskSheet) -> str:
    """一张生产任务单给人看的叫法：订单号 + 页码（2026-10-23 用户「合同号和任务单号都弃用，只用订单号」）。

    任务单号 `JX260801004.1` 去掉分单序就是订单号；同一单的几张分单靠页码分开。
    认不出订单号（不是 JX 号的形态）时用文件名，都没有就只写「生产任务单」——任务单号本身不再上屏。
    """
    from bll.store.order_ops import is_order_no, normalize_order_no

    raw = str(ts.task_no or "").strip()
    no = normalize_order_no(raw) if raw and is_order_no(raw) else ""
    page = f"（第 {int(ts.page_no)} 页）" if ts.page_no else ""
    if no:
        return f"{TASK_SHEET_PREFIX} {no}{page}"
    name = Path(str(ts.source_file or "").replace("\\", "/")).name
    if name:
        return f"{TASK_SHEET_PREFIX}「{name}」{page}"
    return f"{TASK_SHEET_PREFIX}{page}"


def _ts_where(ts: TaskSheet, glass_no: str = "", seq: int | None = None) -> str:
    # 2026-10-23：上面那块框里说的事照旧成立——这一改让「任务单 <任务单号>」那一族的老签名对不上了。
    # 用户拍板任务单号不再当号用，所以换成订单号 + 页码（页码进出处，双击直接停到那一页）；
    # 老签名由 `dismiss.apply_dismissals` 按「订单号 + 后半截」认回来（`dismiss.task_where_key`），
    # 已忽略的发现不会因为这一改复活。
    src = task_sheet_label(ts)
    if glass_no:
        return f"{src}/楼层编号 {glass_no}"
    if seq is not None:
        return f"{src}/订序 {seq}"
    return src


# 楼层编号的修饰后缀分隔（·直梯 / ，直梯 / 、飞边 等），关联匹配前剥掉。
# 2026-11-05 加「；」「;」：转出来的合同编号写成「B-1；异形」「DBL-03；飞边」（`ai_form.tidy_glass_no`，员工合同也这么写），
# 真模型跑组9 时合同对图纸 14 片一片都没对上——图纸那边是「B-1」
_GLASS_NO_DECOR_RE = re.compile(r"[·，、,；;\s].*$")


def norm_glass_no(text: str) -> str:
    """玻璃编号（=任务单"楼层编号"）剥掉修饰后缀。**关联匹配的唯一口径**——
    料单、任务单、跨框比对、库里的关联查询（`bll/store/stores.py`）都用这一个。
    2026-12-07：先去掉「/异形/3孔2夹/图4/飞边/粘附框」这类记号（`glass_no_marks`：只认名单上的，编号本身带的斜杠不拆），
    再剥修饰后缀。"""
    return _GLASS_NO_DECOR_RE.sub("", _no_base((text or "").strip()))


def _material_glass_nos(ctx: CheckContext) -> set[str]:
    return {
        norm_glass_no(ln.glass_no)
        for ml in ctx.material_lists for sheet in ml.sheets for ln in sheet.lines
        if norm_glass_no(ln.glass_no)
    }


def _matched_task_sheets(ctx: CheckContext) -> list[TaskSheet]:
    """与料单关联得上的任务单：任一楼层编号（剥修饰后）能在料单玻璃编号里找到。

    全厂任务单混库时（ReportServer 整月导出），绝大多数任务单属于别的工程；
    拿它们对本工程料单核图号/片数只会刷噪声（2026-08-26 实测 471 条误报踩坑）。
    """
    mat = _material_glass_nos(ctx)
    if not mat:
        return []
    out: list[TaskSheet] = []
    for ts in ctx.task_sheets:
        for ln in ts.lines:
            if norm_glass_no(ln.glass_no) in mat:
                out.append(ts)
                break
    return out


def _scoped_task_sheets(ctx: CheckContext, params: dict) -> list[TaskSheet] | None:
    """按规则的 scope 参数取任务单集合：matched=只取关联单；all=全部。缺参返回 None。"""
    scope = str(params.get("scope") or "")
    if scope == "all":
        return list(ctx.task_sheets)
    if scope == "matched":
        return _matched_task_sheets(ctx)
    return None


# ---------------------------------------------------------------- 2 area-formula

def check_area_formula(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """单件面积 = 宽×高/1e6；行总面积 = 单件×数量。料单/任务单逐行核。"""
    rule_id = "area-formula"
    if not ctx.material_lists and not ctx.task_sheets:
        return [_info(rule_id, "料单与任务单均未提供，无法核对面积公式")]
    mat_tol = _num(params, "material_piece_tol")
    task_tol = _num(params, "task_piece_tol")
    total_tol = _num(params, "line_total_tol")
    missing = [k for k, v in (("material_piece_tol", mat_tol), ("task_piece_tol", task_tol),
                              ("line_total_tol", total_tol)) if v is None]
    if missing:
        return [_missing_param(rule_id, k) for k in missing]

    findings: list[CheckFinding] = []
    n_cmp = n_skip = 0          # 逐行记：这一行到底比没比过（给核对报告的「对得上的」那一节）
    for ml in ctx.material_lists:
        for sheet in ml.sheets:
            for ln in sheet.lines:
                where = _ml_where(ml, sheet.sheet_name, ln.glass_no, ln.seq)
                touched = False
                if ln.width_mm is not None and ln.height_mm is not None and ln.piece_area_m2 is not None:
                    touched = True
                    expect = ln.width_mm * ln.height_mm / 1e6
                    if area_off(expect, ln.piece_area_m2, mat_tol):
                        findings.append(_finding(
                            rule_id, params,
                            # 2026-12-02 用户「越简洁越好」：一句话说该是多少、表上写的多少
                            f"单件面积不对：{_fmt(ln.width_mm)}×{_fmt(ln.height_mm)} 应为 {expect:.3f}㎡，"
                            f"表上写 {_fmt(ln.piece_area_m2)}㎡",
                            expected=f"{expect:.3f}", actual=_fmt(ln.piece_area_m2), where=where, src=ml))
                if ln.piece_area_m2 is not None and ln.qty is not None and ln.total_area_m2 is not None:
                    touched = True
                    expect_total = ln.piece_area_m2 * ln.qty
                    if area_off(expect_total, ln.total_area_m2, total_tol):
                        findings.append(_finding(
                            rule_id, params,
                            f"行总面积不对：{_fmt(ln.piece_area_m2)}㎡ × {ln.qty} 片应为 {expect_total:.3f}㎡，"
                            f"表上写 {_fmt(ln.total_area_m2)}㎡",
                            expected=f"{expect_total:.3f}", actual=_fmt(ln.total_area_m2), where=where, src=ml))
                n_cmp, n_skip = (n_cmp + 1, n_skip) if touched else (n_cmp, n_skip + 1)
    for ts in ctx.task_sheets:
        for ln in ts.lines:
            if ln.width_mm is not None and ln.height_mm is not None and ln.area_m2 is not None:
                n_cmp += 1
                expect = ln.width_mm * ln.height_mm / 1e6
                if area_off(expect, ln.area_m2, task_tol):
                    findings.append(_finding(
                        rule_id, params,
                        f"单件面积不对：{_fmt(ln.width_mm)}×{_fmt(ln.height_mm)} 应为 {expect:.2f}㎡，"
                        f"表上写 {_fmt(ln.area_m2)}㎡",
                        expected=f"{expect:.2f}", actual=_fmt(ln.area_m2),
                        where=_ts_where(ts, ln.glass_no, ln.seq), src=ts))
            else:
                n_skip += 1
    _tally(ctx, rule_id, compared=n_cmp, skipped=n_skip, unit="行")
    return findings


def check_material_dup(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """同一份料单里，同一个玻璃编号出现在不止一行（2026-09-15 加）。

    真事，用户手写的那份核对范本第（二）节头一条就是它：山东冠鲁那一单的料单里
    **BL-503 与 BL-504 在「1-玻璃单」和「4-南立面玻璃」上各写了一遍**，尺寸数量
    单价逐字相同——多出来的 8 片 / 85.94㎡ / 31798.41 元，而合同的 370 元/㎡ 那一档
    写的正是含重复的 189.30㎡。也就是说重复已经跟着报价走进合同了。
    在此之前**十条规则一条都查不出来**：面积逐行都算得平，价档也逐档对得上
    （两边都含着那份重复），核对页于是报「没有要处理的」。

    判据：编号归一（`norm_glass_no`）后**同一个编号、同一个尺寸**落在同一份料单的
    两行以上。**同一个编号下写着几种不同尺寸的，不算写重**（2026-09-16 用户报
    「两批玻璃虽然工艺相同，但是尺寸不同，会被认为成同一批玻璃订单被填写了两次」）
    ——原先只按编号判，那两批被指成「写了两遍」还把第二批算成「多出来的片数」。
    尺寸不同就是两片不同的玻璃，这件事从数上就能确定，不用人再判；这类编号只在
    计数说明里如实说一句「按不同批次算」，不出发现。尺寸没写全的行分不出是不是
    同一批，照旧提醒并说明「没写全尺寸」。
    **不判对错、不替人决定删哪一行**——真实厂里确实有「同一个编号分两批下」的排法，
    所以默认只到提醒级（`config/check_rules.yaml` 可改），措辞是「看看是不是写了两遍」。
    手上 5 份真实料单里只有冠鲁这一单（及其分单副本，同一个工程）命中，
    另外三份零命中；**对照样本只有这么多，别把它当成已经验过不误报**。

    **箱号不同不算写重**（2026-11-29 用户拍板）：大公司的加工单（南玻那种）一箱一行，同一个标签、同一个尺寸
    在几个箱里各有一行——真样本 79 行全是这样，原先 7 个标签报 7 条「写了两遍」。照「单据格式」读出来的行
    备注里记着箱号（`format_sheet.box_of`）：同一组的每一行都写了箱号时按箱号分开看，箱号不一样的不提醒，
    **同一个箱号下还有两行的照旧提醒**（并把箱号印出来）；有一行没写箱号就分不出，整组照旧提醒。
    没写全尺寸的那一组不按箱号分（分不出是不是同一批的还是尺寸）。按箱分开、没报的编号在计数说明里说一句。
    """
    rule_id = "material-dup"
    if not ctx.material_lists:
        return [_info(rule_id, "料单未提供，无法核对料单内的编号重复")]

    findings: list[CheckFinding] = []
    n_no = 0
    n_multi_size = 0
    n_by_box = 0
    for ml in ctx.material_lists:
        # 编号 → 尺寸 → 落在哪几行。尺寸键 None = 这一行宽或高没写。
        seen: dict[str, dict[tuple | None, list]] = {}
        for sheet in ml.sheets:
            for ln in sheet.lines:
                key = norm_glass_no(ln.glass_no or "")
                if key:
                    seen.setdefault(key, {}).setdefault(_size_key(ln), []).append((sheet, ln))
        n_no += len(seen)
        for key, by_size in seen.items():
            if len([s for s in by_size if s is not None]) > 1:
                n_multi_size += 1
            groups: list[tuple] = []
            split = False
            for size, rows in by_size.items():
                parts = _box_parts(rows) if size is not None else [("", rows)]
                split = split or len(parts) > 1
                groups += [(size, box, part) for box, part in parts]
            n_by_box += 1 if split else 0
            for size, box, hits in groups:
                if len(hits) < 2:
                    continue
                sheets = [sh.sheet_name for sh, _ in hits]
                # 「多出来的那几行」= 第二次起。片数 / 面积 / 金额各自只在**每一行都有值**
                # 时才给，缺一行就不给——宁可少说一个数，也不把缺值加成 0（铁律 3）。
                extra = [ln for _, ln in hits[1:]]
                qty = (sum(ln.qty for ln in extra)
                       if all(ln.qty is not None for ln in extra) else None)
                area = (sum(ln.total_area_m2 for ln in extra)
                        if all(ln.total_area_m2 is not None for ln in extra) else None)
                money = None
                if all(ln.unit_price is not None and ln.total_area_m2 is not None
                       for ln in extra):
                    money = sum(ln.total_area_m2 * ln.unit_price for ln in extra)
                same = len({(ln.width_mm, ln.height_mm, ln.qty, ln.unit_price)
                            for _, ln in hits}) == 1
                where_txt = "、".join(f"「{n}」" for n in sheets)
                if size is None:
                    label = f"玻璃编号「{key}」"
                    why = "没写全尺寸"
                else:
                    in_box = f"，箱号 {box}" if box else ""
                    label = f"玻璃编号「{key}」（{_fmt(size[0])}×{_fmt(size[1])}{in_box}）"
                    why = "尺寸、数量、单价都一样" if same else "尺寸一样、数量或单价不一样"
                # 2026-12-02 收短：一句话说写了几次、哪儿不一样、多出多少；缺值的那一样不写（铁律 3），
                # 一样都没有就停在「为什么」上（2026-09-28 铁律 12：不接「请确认…」）
                bits = []
                if qty is not None:
                    bits.append(f"{qty} 片")
                if area is not None:
                    bits.append(f"{area:.2f}㎡")
                if money is not None:
                    bits.append(f"按料单单价 {money:.2f} 元")
                tail = f"，多出 {'、'.join(bits)}。" if bits else "。"
                findings.append(_finding(
                    rule_id, params,
                    f"{label}写了 {len(hits)} 次（{where_txt}），{why}{tail}",
                    expected="同一个编号、同一个尺寸只写一行",
                    actual=f"出现 {len(hits)} 次：{'、'.join(sheets)}",
                    where=_ml_where(ml, sheets[0], key, None), src=ml,
                    # **缺省写在这里、不只写在 YAML 里**：升级上来的机器读的是装机那天铺下的
                    # check_rules.yaml，里面根本没有 material-dup 这一段（见 _sev 的说明）。
                    default_severity="warning"))
    # 编号相同、尺寸不同的那些**说在明处**：报告第一节会把这句接在「比了 N 个玻璃编号」后面，
    # 读的人才知道这条规则看见了它们、而且是有意不报的。
    notes = []
    if n_multi_size:
        notes.append(f"其中 {n_multi_size} 个编号下写着几种不同尺寸，按不同批次算、不算写重")
    if n_by_box:
        notes.append(f"{n_by_box} 个编号按箱分了几行、箱号不同，不算写重")
    _tally(ctx, rule_id, compared=n_no, unit="个玻璃编号", note="；".join(notes))
    return findings


def _box_parts(rows: list) -> list[tuple[str, list]]:
    """同一个编号、同一个尺寸的几行按箱号分开：[(箱号, 那几行)]。

    每一行都写了箱号才分——箱号不一样的是同一种玻璃装了几箱、一箱一行；有一行没写就分不出，
    整组放在一起（箱号给空串），往提醒那一边错。箱号比的时候全角半角、大小写不分。
    """
    boxes = [box_of(ln.remark) for _, ln in rows]
    if len(rows) < 2 or not all(boxes):
        return [("", rows)]
    parts: dict[str, tuple[str, list]] = {}
    for row, box in zip(rows, boxes):
        parts.setdefault(box.casefold(), (box, []))[1].append(row)
    return list(parts.values())


def _size_key(ln: MaterialLine) -> tuple | None:
    """料单行的尺寸键：宽、高都写了才有；缺一个就是 None（「没写全尺寸」）。

    逐字相等，不带容差——同一份料单是同一个人写的，同一片玻璃不会一行 4653.8
    一行 4654；差了哪怕 0.1 也按两片不同的玻璃算，往「不指人写重」那一边错。
    """
    if ln.width_mm is None or ln.height_mm is None:
        return None
    return (ln.width_mm, ln.height_mm)


# ---------------------------------------------------------------- 3 perimeter-formula

def check_perimeter_formula(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """任务单行：周长 = round(2×(宽+高)/1000, 2)。"""
    rule_id = "perimeter-formula"
    if not ctx.task_sheets:
        return [_info(rule_id, "任务单未提供，无法核对周长公式")]
    tol = _num(params, "tol")
    if tol is None:
        return [_missing_param(rule_id, "tol")]
    findings: list[CheckFinding] = []
    n_cmp = n_skip = 0
    for ts in ctx.task_sheets:
        for ln in ts.lines:
            if ln.width_mm is None or ln.height_mm is None or ln.perimeter_m is None:
                n_skip += 1
                continue
            n_cmp += 1
            expect = round(2 * (ln.width_mm + ln.height_mm) / 1000, 2)
            if abs(expect - ln.perimeter_m) > tol + _EPS:
                findings.append(_finding(
                    rule_id, params,
                    f"周长与 2×(宽+高) 不符：按 {_fmt(ln.width_mm)}×{_fmt(ln.height_mm)} "
                    f"应为 {expect:.2f}m，表中写的是 {_fmt(ln.perimeter_m)}m",
                    expected=f"{expect:.2f}", actual=_fmt(ln.perimeter_m),
                    where=_ts_where(ts, ln.glass_no, ln.seq), src=ts))
    _tally(ctx, rule_id, compared=n_cmp, skipped=n_skip, unit="行")
    return findings


# ---------------------------------------------------------------- 4 contract-vs-material

def check_contract_vs_material(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """合同价档面积对账带价料单；合同合计金额与定金余款自洽。"""
    rule_id = "contract-vs-material"
    c = ctx.contract
    if c is None:
        return [_info(rule_id, "合同未提供，无法核对合同与料单的面积金额")]
    area_tol = _num(params, "area_tol")
    amount_tol = _num(params, "amount_tol")
    missing = [k for k, v in (("area_tol", area_tol), ("amount_tol", amount_tol)) if v is None]
    if missing:
        return [_missing_param(rule_id, k) for k in missing]

    findings: list[CheckFinding] = []
    # 2026-10-23：纸面合同号不再读（Contract 没有这一格了），合同按文件认
    where_c = f"合同 {c.source_file}" if c.source_file else "合同"
    if not getattr(ctx, "money_ok", True):
        # 看不到单价与金额的人（2026-11-24）：价档是按单价归的组、合计自洽与定金余款句句是钱，整条只说一句没核
        return [_info(rule_id, "看不到单价与金额，合同的价档、金额这次没核", where=where_c, src=c)]

    # 一、价档面积 vs 带价料单按单价分组
    priced = [ml for ml in ctx.material_lists if ml.has_price]
    if not priced:
        findings.append(_info(rule_id, "带价料单未提供，无法核对合同价档面积", where=where_c, src=c))
    else:
        groups: dict[float, float] = {}
        n_lines = n_lines_used = 0
        for ml in priced:
            for sheet in ml.sheets:
                for ln in sheet.lines:
                    n_lines += 1
                    if ln.unit_price is None or ln.total_area_m2 is None:
                        continue
                    n_lines_used += 1
                    key = round(ln.unit_price, 2)
                    groups[key] = groups.get(key, 0.0) + ln.total_area_m2
        n_tier = n_tier_skip = 0
        # 料单只按单价归组，所以合同上同一个单价的几个价档（不同配置、同价）也要先加在一起再比——
        # 逐档比的话每一档都拿去对整组的面积，一份自洽的合同报出几条「必改」（金昌达：19mm 与 10mm 都是 610）
        tiers: dict[float, list] = {}
        for row in c.price_rows:
            if row.unit_price is None or row.area_m2 is None:
                n_tier_skip += 1
                continue
            n_tier += 1
            tiers.setdefault(round(row.unit_price, 2), []).append(row)
        for key, rows in tiers.items():
            area = sum(r.area_m2 for r in rows)
            what = "、".join(r.product_config or "（没写配置）" for r in rows)
            if key not in groups:
                findings.append(_finding(
                    rule_id, params,
                    f"合同价档 {_fmt(key)} 元/㎡（{what}）"
                    f"在带价料单里找不到同单价的行",
                    expected=f"料单中该价档面积合计 {_fmt(area)}㎡", actual="料单无此单价",
                    where=where_c, src=c))
            elif abs(groups[key] - area) > area_tol + _EPS:
                said = f"合同写 {_fmt(area)}㎡" + (f"（{len(rows)} 个同价价档相加）" if len(rows) > 1 else "")
                findings.append(_finding(
                    rule_id, params,
                    f"价档 {_fmt(key)} 元/㎡ 面积对不上：{said}，"
                    f"带价料单同价行合计 {groups[key]:.3f}㎡",
                    expected=_fmt(area), actual=f"{groups[key]:.3f}", where=where_c, src=c))
        # 记一笔：几个价档真对过、料单那边几行喂进了归组。数字全是刚数出来的，不反推。
        _tally(ctx, rule_id, compared=n_tier, skipped=n_tier_skip, unit="个价档",
               note=f"料单 {n_lines_used}/{n_lines} 行带单价参与归组，"
                    f"合计 {sum(groups.values()):.2f}㎡")

    # 一·附：附加计费行（粘附框按米、切边按个）**没有任何规则在看**（2026-09-15 补）。
    # 它们的金额进了下面那条「合计自洽」的加法，于是加得平就算过了；可这几行本身
    # 对不对——156.55 米粘附框、4 个切边到底是不是这一单该有的——从来没人问过。
    # 料单是按片记的，压根没有「米」和「个」这两种量，**核不了就说核不了**（铁律 3）。
    # 用户手写的那份核对范本第（三）节列的正是这两行。收成一条，不按行刷屏。
    # 2026-11-24 起附加计费认全了（木箱、运费、按个按米的，`bll/parsers/extra_rows`）：没写金额的那几行（`unpriced_extras`）也点名
    unpriced = list(getattr(c, "unpriced_extras", []) or [])
    extras_all = list(c.extra_rows) + unpriced
    if extras_all:
        names = "、".join(r.name or "（没写名目）" for r in extras_all)
        findings.append(_info(
            rule_id,
            # 2026-09-28 铁律 12：只说数量没核这件事；「要人工确认」是下一步，删。
            # 2026-12-02 收短：「写着金额的已经算进合计自洽那一步」是讲程序怎么算的，删
            f"附加计费行核不了：合同上 {len(extras_all)} 行（{names}），料单按片记，数量没核",
            where=where_c, src=c))

    # 二、合同金额自洽：Σ价档金额 + Σ附加金额 == 合计
    tier_amounts = [r.amount for r in c.price_rows]
    fee_amounts = [r.amount for r in c.extra_rows]
    if c.total_amount is None:
        findings.append(_info(rule_id, "合同合计金额未提供，无法核对金额自洽", where=where_c, src=c))
    elif not c.price_rows:
        # 一个价档都没读出来时不报「应为 0 元」（2026-11-24）：那是没读出来，不是合同加不平
        findings.append(_info(rule_id, "合同里没读出价档，无法核对合计金额自洽", where=where_c, src=c))
    elif any(a is None for a in tier_amounts + fee_amounts):
        findings.append(_info(rule_id, "合同价档/附加行有金额未提供，无法核对合计金额自洽", where=where_c, src=c))
    else:
        tiers_sum, fees_sum = sum(tier_amounts), sum(fee_amounts)
        total_calc = tiers_sum + fees_sum
        _tally(ctx, rule_id, compared=0, unit="个价档",
               note=f"合计金额 {_fmt(c.total_amount)} 元与各行相加核过")
        gap = c.total_amount - total_calc
        old_import = getattr(c, "fees_complete", None) is False and gap > 0
        if abs(gap) > amount_tol + _EPS:
            if old_import and not unpriced:
                # 按库里那一单核对、合同是 2026-11-24 之前导进来的（`Contract.fees_complete is False`）：那时木箱、运费这类
                # 附加计费读不出来，合计比各行相加**多**出来的那一截多半就是它们——核不了，不报假的「金额不自洽」。
                # 合计比各行相加**少**照旧报（读漏的附加计费只会让合计更大）。先导进来的不重解析（2026-11-24 用户拍板）
                findings.append(_info(
                    rule_id,
                    f"这份合同导进来时还读不出附加计费，合计没核（合计比各行相加多 {_fmt(gap)} 元）",
                    where=where_c, src=c))
            elif unpriced:
                # 有附加计费没写金额：差额多半就是它们，核不了，不报「不自洽」（2026-11-24）
                findings.append(_info(
                    rule_id,
                    f"附加计费「{'、'.join(r.name or '（没写名目）' for r in unpriced)}」没写金额，合计没核"
                    f"（合计比各行相加{'多' if gap > 0 else '少'} {_fmt(abs(gap))} 元）",
                    where=where_c, src=c))
            else:
                # 2026-12-02 收短：「各价档 1200 元 + 运费 500 元，应为 1700 元，合同写 2000 元」
                parts = f"各价档 {_fmt(tiers_sum)} 元"
                if c.extra_rows:
                    names = "、".join(r.name or "（没写名目）" for r in c.extra_rows)
                    parts += f" + {names} {_fmt(fees_sum)} 元"
                findings.append(_finding(
                    rule_id, params,
                    f"合同金额不自洽：{parts}，应为 {_fmt(total_calc)} 元，合同写 {_fmt(c.total_amount)} 元",
                    expected=_fmt(total_calc), actual=_fmt(c.total_amount), where=where_c, src=c))

    # 三、定金 + 余款 == 合计
    if c.deposit is None and c.balance_due is None:
        pass  # 合同未采用定金模式，无此项可核
    elif c.deposit is None or c.balance_due is None:
        findings.append(_info(rule_id, "定金或余款只写了一项，另一项未提供，无法核对付款拆分", where=where_c, src=c))
    elif c.total_amount is None:
        findings.append(_info(rule_id, "合同合计金额未提供，无法核对定金＋余款", where=where_c, src=c))
    else:
        paid = c.deposit + c.balance_due
        _tally(ctx, rule_id, compared=0, unit="个价档",
               note=f"定金 {_fmt(c.deposit)} ＋ 余款 {_fmt(c.balance_due)} 核过")
        if abs(paid - c.total_amount) > amount_tol + _EPS:
            findings.append(_finding(
                rule_id, params,
                f"定金＋余款与合计不符：{_fmt(c.deposit)} ＋ {_fmt(c.balance_due)} ＝ {_fmt(paid)} 元，"
                f"合同合计写的是 {_fmt(c.total_amount)} 元",
                expected=_fmt(c.total_amount), actual=_fmt(paid), where=where_c, src=c))
    return findings


# ---------------------------------------------------------------- 5 flow-remark-consistency

def _base_task_no(task_no: str) -> str:
    """任务单号去掉分单序：JX260802001.3 → JX260802001。"""
    return (task_no or "").split(".", 1)[0]


def check_flow_remark(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """任务单 工艺流程 ↔ 备注条目 双向一致（映射用 remark_slots 的 flow_to_remark）。

    分单口径（2026-08-26 实测踩坑）：同一订单的分单（.1/.2/…）共享同一个备注块，
    而工艺流程按分单裁剪——备注里的彩釉条目可能对应同订单另一张分单的彩釉工序。
    故反向检查（备注条目→流程须有工序）按「同底单号所有分单的流程并集」判定；
    正向检查（流程工序→备注须有条目）仍按本张分单判。
    """
    rule_id = "flow-remark-consistency"
    if not ctx.task_sheets:
        return [_info(rule_id, "任务单未提供，无法核对流程与备注一致性")]
    slots = load_remark_slots()
    f2r = {str(k): str(v) for k, v in (slots.get("flow_to_remark") or {}).items()}
    if not f2r:
        return [_info(rule_id, "remark_slots 配置缺少 flow_to_remark 映射，无法核对",
                      where="config/remark_slots.yaml")]
    exempt = {str(x) for x in (params.get("reverse_exempt") or [])}
    forward_required = {str(x) for x in (params.get("forward_required") or [])}
    if not forward_required:
        return [_missing_param(rule_id, "forward_required")]
    reverse: dict[str, set[str]] = {}
    for step, prefix in f2r.items():
        reverse.setdefault(prefix, set()).add(step)

    # 分单组流程并集（底单号 → 该订单全部分单的工序合集），反向检查用
    group_flows: dict[str, set[str]] = {}
    for ts in ctx.task_sheets:
        group_flows.setdefault(_base_task_no(ts.task_no), set()).update(ts.process_flow)

    findings: list[CheckFinding] = []
    for ts in ctx.task_sheets:
        where = _ts_where(ts)
        entries = split_remark_block(ts.remark_raw)
        remark_procs = {e.process for e in entries if e.process}
        flow_set = group_flows.get(_base_task_no(ts.task_no)) or set(ts.process_flow)
        # 正向：流程有工序 → 备注应有对应前缀条目。
        # 只查 forward_required 里的前缀：常规工序（切割/磨边/钢化…）的备注行
        # 经常整行省略，属正常；缺彩釉/中空等参数条目才是真问题（380 页实测口径）。
        reported_prefixes: set[str] = set()
        for step in ts.process_flow:
            prefix = f2r.get(step)
            if (prefix and prefix in forward_required
                    and prefix not in remark_procs and prefix not in reported_prefixes):
                reported_prefixes.add(prefix)
                findings.append(_finding(
                    rule_id, params,
                    f"工艺流程有「{step}」，但备注里没有「{prefix}：」条目",
                    expected=f"备注含「{prefix}：…」", actual="备注无此条目",
                    where=where, src=ts))
        # 反向：备注有工序条目 → 流程应有对应工序（豁免词表见 YAML）
        for proc in sorted(remark_procs):
            if proc in exempt or proc not in reverse:
                continue
            if not (reverse[proc] & flow_set):
                steps = "／".join(sorted(reverse[proc]))
                findings.append(_finding(
                    rule_id, params,
                    f"备注里有「{proc}：」条目，但工艺流程缺少对应工序（{steps}）",
                    expected=f"流程含 {steps} 之一",
                    actual=f"流程为 {'、'.join(ts.process_flow) or '（空）'}",
                    where=where, src=ts))
    return findings


# ---------------------------------------------------------------- 6 config-flow-consistency

def check_config_flow(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """产品名称关键词 → 工艺流程须含所列工序之一（关键词表在 YAML）。"""
    rule_id = "config-flow-consistency"
    if not ctx.task_sheets:
        return [_info(rule_id, "任务单未提供，无法核对产品名称与流程一致性")]
    kw_map = params.get("keyword_flow") or {}
    if not kw_map:
        return [_missing_param(rule_id, "keyword_flow")]
    flow_order = [str(s) for s in (params.get("flow_order") or [])]
    if not flow_order:
        return [_missing_param(rule_id, "flow_order")]
    order_pos = {step: i for i, step in enumerate(flow_order)}

    findings: list[CheckFinding] = []
    for ts in ctx.task_sheets:
        name = ts.product_name or ""
        if not name:
            continue
        flow_set = set(ts.process_flow)
        # 上游豁免：流程从主链中段开始（客户带料/半成品接续），首工序之前的
        # 上游工序要求不查——玻璃进厂前已完成上游加工，产品名称仍是完整配置。
        flow_positions = [order_pos[s] for s in flow_set if s in order_pos]
        first_pos = min(flow_positions) if flow_positions else 0
        for kw, req in kw_map.items():
            kw = str(kw)
            req_steps = [req] if isinstance(req, str) else [str(x) for x in (req or [])]
            if not req_steps or kw not in name or (set(req_steps) & flow_set):
                continue
            req_positions = [order_pos[s] for s in req_steps if s in order_pos]
            if req_positions and max(req_positions) < first_pos:
                continue  # 该要求整体在首工序上游，豁免
            steps = "／".join(req_steps)
            findings.append(_finding(
                rule_id, params,
                f"产品名称含「{kw}」，但工艺流程缺少对应工序（{steps}）",
                expected=f"流程含 {steps} 之一",
                actual=f"流程为 {'、'.join(ts.process_flow) or '（空）'}",
                where=_ts_where(ts), src=ts))
    return findings


# ---------------------------------------------------------------- 7 packaging-consistency

def check_packaging(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """单头"包装方式" ↔ 备注"包装："条 不得矛盾（互斥词组在 YAML）。"""
    rule_id = "packaging-consistency"
    if not ctx.task_sheets:
        return [_info(rule_id, "任务单未提供，无法核对包装方式")]
    groups = params.get("conflict_groups") or []
    if not groups:
        return [_missing_param(rule_id, "conflict_groups")]
    findings: list[CheckFinding] = []
    for ts in ctx.task_sheets:
        head = ts.packaging or ""
        entries = split_remark_block(ts.remark_raw)
        remark_text = "；".join(e.text for e in entries if e.process == "包装")
        if not head or not remark_text:
            continue  # 两处都在才谈得上交叉核对；单处缺失不算矛盾
        for group in groups:
            words = [str(w) for w in (group or [])]
            head_hits = {w for w in words if w in head}
            remark_hits = {w for w in words if w in remark_text}
            if head_hits and remark_hits and not (head_hits & remark_hits):
                findings.append(_finding(
                    rule_id, params,
                    f"包装方式两处矛盾：单头写「{head}」，备注包装条写「{remark_text}」",
                    expected=f"单头（{head}）与备注一致", actual=remark_text,
                    where=_ts_where(ts), src=ts))
    return findings


# ---------------------------------------------------------------- 8 incoming-material

def check_incoming_material(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """备注含"玻璃由客户提供"语义时，工艺流程不应含切割等工序（正则词表在 YAML）。

    触发词必须限定玻璃/原片语境：380 页实测，"××由客户提供"绝大多数说的是
    标签/釉料/油墨/附框/毛细管/珍珠棉等辅料，一刀切按来料判会出 43 条误报
    （2026-08-26 踩坑，故从 contains 关键词改为 trigger_patterns 正则）。
    """
    rule_id = "incoming-material"
    if not ctx.task_sheets:
        return [_info(rule_id, "任务单未提供，无法核对来料与流程")]
    patterns = [str(p) for p in (params.get("trigger_patterns") or [])]
    forbidden = [str(s) for s in (params.get("forbidden_flow") or [])]
    if not patterns:
        return [_missing_param(rule_id, "trigger_patterns")]
    if not forbidden:
        return [_missing_param(rule_id, "forbidden_flow")]
    compiled: list[re.Pattern[str]] = []
    for p in patterns:
        try:
            compiled.append(re.compile(p))
        except re.error:
            # 2026-09-28 铁律 12：「请修正配置」删，只说哪条写错、核不了
            return [_info(rule_id, f"trigger_patterns 里的正则写法有误：{p}，此项无法核对。",
                          where="config/check_rules.yaml")]
    findings: list[CheckFinding] = []
    for ts in ctx.task_sheets:
        text = ts.remark_raw or ""
        hit = next((m.group(0) for pat in compiled if (m := pat.search(text)) is not None), None)
        if hit is None:
            continue
        bad = [s for s in ts.process_flow if s in forbidden]
        if bad:
            findings.append(_finding(
                rule_id, params,
                # 2026-09-28 铁律 12：「请确认是否应去掉」删，只说两处的矛盾
                f"备注提到「{hit}」（玻璃由客户提供），但工艺流程仍含「{'、'.join(bad)}」。",
                expected=f"流程不含 {'、'.join(forbidden)}",
                actual=f"流程为 {'、'.join(ts.process_flow)}",
                where=_ts_where(ts), src=ts))
    return findings


# ---------------------------------------------------------------- 9 drawing-ref

# 提取口径：加工要求列写"图号：XXX"（冒号中英文都认；允许"飞边图号：XXX"等前缀写法）
_DRAWING_RE = re.compile(r"图号[：:]\s*([A-Za-z0-9\-]+)")


def drawing_refs_in(text: str) -> list[str]:
    """一段"加工要求"里引用的图号（按出现顺序，不去重）。

    公开出来是给跨框比对（`bll/check/cross_box.py`）用的——图号的提取口径
    **只能有一份**，两处各写一个正则迟早会出现「这条规则认得、那条认不得」。
    """
    return [m.group(1) for m in _DRAWING_RE.finditer(text or "")]


def check_drawing_ref(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """任务单行"加工要求"引用的图号须存在于料单 drawing_no / frame_drawing_no。"""
    rule_id = "drawing-ref"
    if not ctx.task_sheets:
        return [_info(rule_id, "任务单未提供，无法核对图号引用")]
    if not ctx.material_lists:
        return [_info(rule_id, "料单未提供，无法核对任务单的图号引用")]
    scoped = _scoped_task_sheets(ctx, params)
    if scoped is None:
        return [_missing_param(rule_id, "scope")]
    if not scoped:
        # 2026-09-28 铁律 12：「如需…把规则的 scope 改为 all」是教人改配置，删
        return [_info(rule_id, "所提供料单与任务单关联不上（楼层编号在料单玻璃编号里都找不到），"
                               "图号引用未核对")]
    refs: list[tuple[str, str]] = []
    for ts in scoped:
        for ln in ts.lines:
            for no in drawing_refs_in(ln.process_req):
                refs.append((no, _ts_where(ts, ln.glass_no, ln.seq), ts))
    if not refs:
        return []
    known: set[str] = set()
    for ml in ctx.material_lists:
        for sheet in ml.sheets:
            for ln in sheet.lines:
                for v in (ln.drawing_no, ln.frame_drawing_no):
                    v = (v or "").strip()
                    if v and v != "-":
                        known.add(v)
    findings: list[CheckFinding] = []
    for no, where, src in refs:
        if no not in known:
            findings.append(_finding(
                rule_id, params,
                f"任务单引用图号「{no}」，在料单的加工图编号里找不到",
                expected="料单 drawing_no / frame_drawing_no 含该图号", actual=f"图号 {no} 未找到",
                where=where, src=src))
    return findings


# ---------------------------------------------------------------- 10.5 drawing-crossref

def check_drawing_crossref(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """图纸文件 ↔ 料单加工图编号的双向核对（2026-08-30，用户第 9 条）。

    与 drawing-ref 的分工：那条对的是**任务单与料单两份文字单据**里的图号；
    这条才真正打开图纸文件——图号是图纸与单据之间唯一的连接键，
    图纸不参与核对等于这半边永远没人对过。

    双向：
    - 料单点名的图号，在给来的图纸里找不到 → 提醒（图可能没给全）；
    - 图纸里读出的图号，料单里没有这一号 → 提醒（图可能给错了工程）。
    读不出内容的图纸（手绘照片、没转换的 DWG）**如实说没参与**，不猜图里有什么。
    """
    rule_id = "drawing-crossref"
    if not ctx.drawings:
        # 2026-09-28 铁律 12：「（把图纸导入…后重跑）」是下一步，删
        return [_info(rule_id, "没有图纸参与本次核对，图号对不上号这半边查不了")]
    if not ctx.material_lists:
        return [_info(rule_id, "料单未提供，图纸上的图号没有可比对的对象")]

    findings: list[CheckFinding] = []
    readable = [d for d in ctx.drawings if getattr(d, "readable", False)]
    skipped = [d for d in ctx.drawings if not getattr(d, "readable", False)]
    for d in skipped:
        name = Path(str(getattr(d, "path", ""))).name or "（未知文件）"
        findings.append(_info(
            rule_id, f"图纸「{name}」读不出文字内容（{getattr(d, 'note', '') or '格式原因'}），"
                     "本次没参与图号核对", where=f"图纸 {name}"))
    if not readable:
        return findings

    # 图纸里读出的号（含文件名里带的号——编号图常把图号写在文件名上）
    drawn: dict[str, str] = {}
    for d in readable:
        name = Path(str(d.path)).name
        for no in getattr(d, "drawing_nos", []) or []:
            drawn.setdefault(str(no).strip(), name)

    listed: dict[str, str] = {}
    for ml in ctx.material_lists:
        for sheet in ml.sheets:
            for ln in sheet.lines:
                for v in (ln.drawing_no, ln.frame_drawing_no):
                    v = (v or "").strip()
                    if v and v != "-":
                        listed.setdefault(
                            v, _ml_where(ml, sheet.sheet_name, ln.glass_no, ln.seq))

    for no, where in sorted(listed.items()):
        if no not in drawn:
            findings.append(_finding(
                rule_id, params,
                f"图号「{no}」料单里有，图纸里没有",
                expected=f"某张图纸含图号 {no}", actual="图纸里未找到", where=where))
    if not listed:
        # 料单一个加工图编号都没读出来（2026-11-09 武清：员工的尺寸表只有配置 / 编号 / 尺寸，没有「加工图编号」这一列）：
        # 图纸上读出的图号（节点图图框里的 WS3-106 这类）没有可比的，逐个报「料单里没有这一号」全是假话。
        # 说「没读出」不说「没写」（2026-11-09 复核 checkui-5）：逐片表体那种版式（`piece_table`）不读加工图编号那一列，
        # 表上真写了的时候「没写」是替原件说话（铁律 3）
        if drawn:
            findings.append(_info(rule_id, f"料单里没读出加工图编号，图纸上的 {len(drawn)} 个图号没得比"))
        return findings
    for no, fname in sorted(drawn.items()):
        if no not in listed:
            findings.append(_finding(
                rule_id, params,
                # 2026-12-02 收短：不再猜「图可能给错了工程，或料单漏了行」
                f"图号「{no}」图纸「{fname}」里有，料单里没有",
                expected=f"料单 drawing_no / frame_drawing_no 含 {no}",
                actual="料单里未找到", where=f"图纸 {fname}"))
    return findings


# ---------------------------------------------------------------- 10 qty-reconcile

def check_qty_reconcile(ctx: CheckContext, params: dict) -> list[CheckFinding]:
    """Σ料单片数 == Σ关联任务单片数（scope 同 drawing-ref；分批下单会误报，默认提醒级）。"""
    rule_id = "qty-reconcile"
    if not ctx.material_lists or not ctx.task_sheets:
        return [_info(rule_id, "料单与任务单未同时提供，无法对账片数")]
    scoped = _scoped_task_sheets(ctx, params)
    if scoped is None:
        return [_missing_param(rule_id, "scope")]
    if not scoped:
        # 2026-09-28 铁律 12：「如需…把规则的 scope 改为 all」是教人改配置，删
        return [_info(rule_id, "所提供料单与任务单关联不上（楼层编号在料单玻璃编号里都找不到），"
                               "片数未对账")]
    m_qty = sum(ln.qty for ml in ctx.material_lists for sheet in ml.sheets
                for ln in sheet.lines if ln.qty is not None)
    t_qty = sum(ln.qty for ts in scoped for ln in ts.lines if ln.qty is not None)
    _tally(ctx, rule_id, compared=m_qty, unit="片",
           note=f"料单 {m_qty} 片 对 关联任务单 {t_qty} 片")
    if m_qty != t_qty:
        return [_finding(
            rule_id, params,
            # 2026-12-02 收短：「（分批下单时两侧不等属正常）」是替结果找原因，删（同跨框合计片数那条）
            f"片数对不上：料单合计 {m_qty} 片，关联任务单合计 {t_qty} 片",
            expected=f"{m_qty}", actual=f"{t_qty}",
            where="料单 × 关联任务单 汇总")]
    return []


# ---------------------------------------------------------------- 注册表
# 顺序即报告内发现的呈现顺序。
# 2026-09-15 用户拍板删掉 rescale-gate（复尺闸门）：那条发现每次核对都置顶，
# 而现场复尺本来就是口头确认的事，顶在最上面反而把真问题挤下去（原话「这一栏删掉就行」）。
# 料单表尾备注照旧解析与落库（bll/exports.py 仍在用），只是不再据它出发现。

RULES: dict[str, Callable[["CheckContext", dict], list[CheckFinding]]] = {
    "area-formula": check_area_formula,
    "material-dup": check_material_dup,
    "perimeter-formula": check_perimeter_formula,
    "contract-vs-material": check_contract_vs_material,
    "flow-remark-consistency": check_flow_remark,
    "config-flow-consistency": check_config_flow,
    "packaging-consistency": check_packaging,
    "incoming-material": check_incoming_material,
    "drawing-ref": check_drawing_ref,
    "drawing-crossref": check_drawing_crossref,
    "qty-reconcile": check_qty_reconcile,
}


# ---------------------------------------------------------------- 规则的中文名

#: 规则 id → 中文名。用户反馈第 9 条原话：「规则的名字不是中文实在难懂」。
#: 界面上给人看的一律是这里的中文名，`rule_id` 只留在数据里供筛选与追溯。
#: 范式照抄 `bll/pricing/engine.py` 的 `rule_kind_zh()`：**认不出的 id 原样返回，
#: 绝不编一个好听的名字**——那会让人以为系统认识这条规则（铁律 3）。
RULE_TITLES: dict[str, str] = {
    "area-formula": "面积算得平不平",
    "material-dup": "料单里编号重不重",
    "perimeter-formula": "周长算得平不平",
    "contract-vs-material": "合同与料单对账",
    "flow-remark-consistency": "工序与备注对不对得上",
    "config-flow-consistency": "玻璃配置与工序对不对得上",
    "packaging-consistency": "包装说明闭环",
    "incoming-material": "来料裁剪",
    "drawing-ref": "单据图号闭环",
    "drawing-crossref": "图纸对图号",
    "qty-reconcile": "片数对账",
    # 跨核对框比对（bll/check/cross_box.py，2026-09-11）。实现不在 RULES 注册表里
    # ——那些按角色对，这些按框对——但**中文名册只有这一份**，界面查名字只查这里。
    # 2026-09-15 改名（只改显示文字，rule_id 一个字母没动，忽略签名不受影响）：
    # 这五个原先叫「两框逐片对不上」「两框合计对不上」…——**规则名替结论说了话**，
    # 和下面 box-nothing-to-compare 那条 2026-09-14 的留档是同一个毛病，只是当时
    # 只修了那一条。核对报告的「对得上的」那一节把它照出来了：一行写着
    # 「两框抬头对不上：比了 1 个抬头字段，都对」，自己跟自己打架。
    # 规则名是「在查什么」（同上面那十条：面积算得平不平、合同与料单对账），
    # 判词由级别列与报告分节承担。
    "box-piece-diff": "两框逐片对账",
    "box-config-diff": "两框配置写法",
    # 2026-12-05：按读出来的结构比（代号先照术语库写成标准写法），判法在 bll/check/glass_diff.py
    "box-glass-diff": "两框逐片是不是同一种玻璃",
    "box-total-diff": "两框合计对账",
    "box-drawing-diff": "两框图号对账",
    "box-head-diff": "两框抬头对不对得上",
    # 2026-09-23：整份就是文字的文件（txt / 聊天记录 / md / 日志…）逐行对账
    "box-text-diff": "两框文本逐行对账",
    # 2026-11-24：两个框各自那一份带钱的单据（合同、订单、对账单）金额对不对得上（`bll/check/box_money.py`）
    "box-money-diff": "两框金额对账",
    # 2026-12-14：两张图（照片、扫描件、PDF 图纸）叠起来逐处比（`bll/check/picture_diff.py`）
    "box-picture-diff": "两框图纸逐处比对",
    # 2026-09-14：「这一项根本没得比」单独一个名字。在此之前这类说明挂的是
    # box-piece-diff，于是「两框逐片对不上」这个名字顶在一条写着「…没得比」的
    # 说明上——规则名替结论说了话，而且说反了。定义见 cross_box.NOCOMPARE_ID。
    "box-nothing-to-compare": "两框没得比",
    # 2026-09-14 通用表格比对（`bll/check/generic_diff.py`）：认不出是什么单据时
    # 退到「按某一列对齐、逐列比」这条路，和玻璃行业无关。
    "table-row-missing": "这边有那边没有",
    "table-value-diff": "同一行的值对不上",
    "table-column-diff": "两边的列不一样",
    "table-key-dup": "对齐用的那一列有重复",
    # AI 核对（bll/check/ai_review.py，2026-09-16）：AI 只做语义判断，每条都标「需人工核实」
    "ai-semantic": "AI 语义比对",
    "ai-mapping": "AI 认表",
}


def rule_title(rule_id: str, *, config: dict | None = None) -> str:
    """规则的中文名。`config` 里写了 `title:` 就用它（现场可改），否则用内置名册。

    **内置中文名恒有兜底**——配置坏了也不该让界面倒回一串英文 id。
    """
    if config:
        custom = str((config.get(rule_id) or {}).get("title") or "").strip()
        if custom:
            return custom
    return RULE_TITLES.get(rule_id, rule_id)
