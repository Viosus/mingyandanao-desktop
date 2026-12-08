"""整理页填表那条路上的「闸门」逐道关掉放回放，量它们到底是帮了忙还是误伤了模型。零模型、零联网。

由来（2026-12-07）：用户「我担心的是现在的工作流弱化了大模型语义理解的能力」「我只是发现有些低级的错误，比如不是玻璃的
识别成玻璃，产品名称换个顺序就读不懂了」。程序在模型交回 JSON 之后、落地之前有几十步会改、清、补模型的答案（落地前核对、
配置名那道闸、写法整理逐句核、照原件补行、照表头摆宽高……）。回归网只判最后印出来的对不对，「程序推翻了模型、而模型其实
是对的」从来没量过。这里拿回放库（`docs/比对组/回放`，真跑时录下的模型回答）放给程序，每次只关一道：

- 基线：闸门全开放一遍（冷、热各一遍，热的那一遍当参照；最后再放一遍核放得稳不稳）；另放一遍「数数」——每道闸门包一层，
  交进去与交出来不一样就算它动了一次（哪怕最后印出来的一样）。
- 每道闸：换成「什么都不做」（原样交回 / 一格不清 / 一行不补）放一遍，硬数据对着这一组现行标准（`docs/比对组/标准`，
  `tools/compare_facts.py`）判，再对员工那份合同逐行比（`bll/rules/contract_diff`，加工要求的写法只有这一路量得到）。
  - 关掉后更差 = 闸门帮了忙；关掉后更好 = 闸门误伤；
  - 关掉之后后面问模型的话变了（回放里按「同一处、按先后」认上了录下来的老回答）、程序多问了一次、崩了 = 放不了，单列，不当结论。

偏差（报告开头照写）：回放库里的答法是闸门开着时收进来的、标准是这些组现在的样子（很多就是照闸门的效果定的），
所以误伤会被少算；写在 `_build` 里的内联代码与回放库里根本没走到的几步（跑两遍、复查）这里量不了。

只读：不改生产代码、不改回放库与标准；产出只落 `build/gate_audit/`。

用法
----
    .venv\\Scripts\\python.exe -X utf8 tools\\gate_audit.py run [--group g3] [--jobs 6] [--gate verify,config_safe]
    .venv\\Scripts\\python.exe -X utf8 tools\\gate_audit.py report         # 只按 build/gate_audit/raw 重写报告
"""

from __future__ import annotations

import argparse
import inspect
import json
import shutil
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import os

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
#: 放回放用哪一份程序：`run` 缺省把 HEAD 的 bll / config / templates / schemas 抽到 `build/gate_audit/code`，子进程先认它——
#: 这棵树上常有别的会话在改 bll（2026-12-07 第一轮跑到一半 sheet_facts 被改了），一轮里前后几盘用的程序不一样就没法比
CODE_ENV = "GATE_AUDIT_CODE"
if os.environ.get(CODE_ENV):
    sys.path.insert(0, os.environ[CODE_ENV])

#: 输出目录：缺省 `build/gate_audit/`；两个会话同时跑各设一个 `GATE_AUDIT_OUT`（相对路径照仓库根算），不然 raw、work、code
#: 互相盖（2026-12-08 claude-25 量 12-07 的名册、claude-db 量批六那几道）。子进程继承这个环境变量，落在同一处
OUT_ENV = "GATE_AUDIT_OUT"
OUT = (ROOT / os.environ[OUT_ENV]) if os.environ.get(OUT_ENV) else ROOT / "build" / "gate_audit"
RAW = OUT / "raw"
WORK = OUT / "work"
CODE = OUT / "code"

# ---------------------------------------------------------------- 闸门名册

#: 什么都不做的几种样子
def _none(*_a, **_k):
    return None


def _empty_list(*_a, **_k):
    return []


def _zero(*_a, **_k):
    return 0


def _false(*_a, **_k):
    return False


def _true(*_a, **_k):
    return True


def _empty_str(*_a, **_k):
    return ""


def _no_value(*_a, **_k):
    return (None, "")


def _no_dates(*_a, **_k):
    return ("", "")


def _no_set(*_a, **_k):
    return set()


def _no_set_pair(*_a, **_k):
    return (set(), 0)


#: 每一道：key、中文名、类别（清 = 清掉模型的值 / 拒 = 不收模型的改写 / 改 = 程序改写模型的值 / 补 = 程序补上模型没写的 / 整步）、
#: 在哪儿（模块:名字）、关掉时换成什么（`noop`：可调用；或 ("arg", 参数名) = 原样交回那个参数；("arg_tuple", 参数名, 第二格)；
#: ("special", 名字)）、怎么算「动了」（("ret",) 返回值非空 / ("ret0_vs", 参数名) 返回值或其第一格 ≠ 那个参数 /
#: ("mut", [参数名…]) 那几个参数前后不一样 / ("cleared",) 返回的 `.cleared` / ("ret_attr", 属性) …）、备注
#: 回放里从没触发、也没补出回放的闸：登记在这里，写明为什么、用户怎么定的（CLAUDE.md 铁律 14 第 5 条，2026-12-08 用户逐组拍板）。
#: 报告里「一次都没动过」那一句只点没登记的；新出现一道没登记的，要么补一盘回放，要么交用户定、登进来。
UNPROVEN: dict[str, str] = {
    # 量法量不出、闸本身管的是真出过的事——留着（用户 2026-12-08）
    "check_walkin": "只在确认窗里问一句、不改值，硬数据与加工要求都不变，这个量法量不出；比对组里也没有「地区+姓名」的需方",
    "lead_delivery": "给别的厂用的本厂缺省；锦绣前程本厂资料配的 0 天（10-16 拍板），这台回放用的是它的资料，恒不动",
    "ensure_ccc": "能对的只有组11，那一单另一种玻璃写着不打钢化标，效果隔不出来",
    "drop_laminate_line": "只会整行拿掉，量法只数对上员工那份的行；草稿盘（build/gate_audit_tapes/drafts/g10）里员工没有的行 2 → 1",
    "drop_edge_radius": "11-17 真出过；补的草稿盘里它动了，但关掉后写法整理那一步问法变了、回放判「放不了」，要真跑才量得了",
    # 没有真出过的错、也补不出——用户 2026-12-08 拍板留着，真撞上了再说
    "check_identity": "10-23 起合同号那一半不查了；需方 / 项目名称照抄空白原版上印的字，留档里没有真出过的错",
    "clean_insulating": "批六（12-08）写死；连规则删短之后的三次真跑都没触发",
    "film_glass_line": "批六（12-08）写死；连规则删短之后的三次真跑都没触发",
    "face_default_ok": "批六（12-08）写死；连规则删短之后的三次真跑都没触发",
    # 比对组里没有这种原件——用户 2026-12-08 拍板加组真跑补回放（组5 烟台国晶 12-08 加进比对组 g5，`deposit_in_source` 真跑就补上了）
    "unify_autofill": "g5 两盘真跑录音里它都动了，但关掉后 18 行拖出来的配置原样进写法整理那一步的问法、回放判「放不了」，要关着它真跑才量得了",
    "money_in_plain": "g5 模型交回的是「4万定金」（`cn_money` 认不出整句）、定金由 deposit_in_source 照原文填；照 10-19 的错样手改成「4万」它会动，"
                      "但关掉之后 deposit_in_source 照样填 40000，两道互为替补，没有它单独起作用的真实原件",
    "deposit_asks": "待补：要原件里写着两个不一样的定金（g5 只有聊天里一处「4万定金」）",
    "hole_line": "待补：要图纸上数得出孔与门夹（电动门那一单，原件这台电脑上找不到了）",
}

GATES: list[dict] = [
    # ---- 落地前核对（form_check）
    dict(key="verify", name="落地前逐格核对（整个）", kind="清", target="bll.formats.form_check:verify",
         noop=("special", "verify"), acted=("cleared",), note="宽高数量单价回原文查、面积金额算术、合同号、提货方式、需方…查不过的清空"),
    dict(key="check_items", name="核对·逐片的数（回原文 / 算术）", kind="清", target="bll.formats.form_check:_check_items",
         noop=_none, acted=("mut", ["obj"])),
    dict(key="check_identity", name="核对·合同号 / 需方照抄表上印的字", kind="清", target="bll.formats.form_check:_check_identity",
         noop=_none, acted=("mut", ["obj"])),
    dict(key="check_speaker", name="核对·需方是聊天发言人 / 昵称", kind="清", target="bll.formats.form_check:_check_speaker",
         noop=_none, acted=("mut", ["obj"])),
    dict(key="check_walkin", name="核对·需方像散户写法（只问不清）", kind="清", target="bll.formats.form_check:_check_walkin",
         noop=_none, acted=("mut_or_asks", ["obj"])),
    dict(key="check_delivery", name="核对·提货方式要原文明说", kind="清", target="bll.formats.form_check:_check_delivery",
         noop=_none, acted=("mut", ["obj"])),
    dict(key="check_project", name="核对·项目名称（工地 / 尾巴 / 泛称）", kind="清", target="bll.formats.form_check:_check_project",
         noop=_none, acted=("mut", ["obj"])),
    dict(key="check_not_self", name="核对·需方填成本厂", kind="清", target="bll.formats.form_check:_check_not_self",
         noop=_none, acted=("mut", ["obj"])),
    # ---- 产品名称（sheet_facts）
    dict(key="config_safe", name="配置名那道闸（模型改写的产品名称不收）", kind="拒", target="bll.formats.sheet_facts:_config_safe",
         noop=_empty_str, acted=("ret",)),
    dict(key="canonical_config", name="产品名称由程序写（补 mm、颜色钢化程度…，整个不做）", kind="改",
         target="bll.formats.sheet_facts:canonical_config", noop=("arg_tuple", "config", []), acted=("ret0_vs", "config")),
    dict(key="drop_unsaid_silver", name="几银只认原配置写着的", kind="改", target="bll.formats.sheet_facts:_drop_unsaid_silver",
         noop=("arg_tuple", "dst", []), acted=("ret0_vs", "dst")),
    dict(key="source_marks", name="产品名称补 (结) / (透明)", kind="补", target="bll.formats.sheet_facts:source_marks",
         noop=("arg_tuple", "config", []), acted=("ret0_vs", "config")),
    dict(key="unify_autofill", name="拖出来的配置按第一行统一", kind="改", target="bll.formats.sheet_facts:unify_autofill",
         noop=_empty_list, acted=("mut", ["rows"])),
    dict(key="canonical_items", name="逐片产品名称过程序写法（_canonical_items）", kind="改",
         target="bll.formats.ai_form:_canonical_items", noop=_none, acted=("mut", ["items"])),
    dict(key="temper_conflicts", name="同一种玻璃两处钢化程度不一样：先照图纸印", kind="改",
         target="bll.formats.ai_form:_temper_conflicts", noop=_empty_list, acted=("mut_or_ret", ["items"])),
    dict(key="orient_items", name="产品名称照膜面从室外往室内倒", kind="改", target="bll.formats.ai_form:_orient_items",
         noop=_none, acted=("mut", ["items"])),
    dict(key="drawing_configs", name="产品名称照加工图上认出的配置写", kind="改", target="bll.formats.ai_form:_drawing_configs",
         noop=_empty_list, acted=("ret",)),
    # ---- 逐片的行与尺寸
    dict(key="use_program_rows", name="Excel 逐片由程序读、换掉模型交的", kind="改", target="bll.formats.ai_form:_use_program_rows",
         noop=_empty_list, acted=("mut", ["obj"])),
    dict(key="restore_rows", name="照原件表补回模型漏的行", kind="补", target="bll.formats.row_guard:restore_rows",
         noop=_empty_list, acted=("ret",)),
    dict(key="cancelled_drop", name="客户说不做的那几块拿掉", kind="清", target="bll.formats.cancelled_pieces:drop",
         noop=_zero, acted=("ret",)),
    dict(key="size_orient", name="照表头摆正宽高", kind="改", target="bll.formats.size_orient:orient",
         noop=_no_set, acted=("ret",)),
    dict(key="orient_by_writing", name="没标宽高的照书写先后摆（程序规则）", kind="改",
         target="bll.formats.size_orient:orient_by_writing", noop=_no_set_pair, acted=("ret_idx", 1)),
    dict(key="drop_edge_radius", name="编号下面的弧边半径不当弯钢半径", kind="清", target="bll.formats.ai_form:_drop_edge_radius",
         noop=_empty_list, acted=("ret",)),
    dict(key="mark_regroup", name="手写记号重新分组 + 程序落档", kind="改", target="bll.formats.mark_regroup:run",
         noop=("special", "mark_regroup"), acted=("ret_idx_attr", 1, "done")),
    dict(key="tidy_glass_no", name="编号后面的记号排先后 / 接「；粘附框」", kind="改", target="bll.formats.ai_form:tidy_glass_no",
         noop=("arg", "no"), acted=("ret0_vs", "no")),
    dict(key="mark_rows_from_grids", name="表格同一行写着副框 / 飞边的编号接记号", kind="补",
         target="bll.formats.ai_form:_mark_rows_from_grids", noop=_none, acted=("mut", ["obj"])),
    dict(key="drop_unsaid_fly", name="原件没提飞边，「；飞边」拿掉", kind="清", target="bll.formats.ai_form:_drop_unsaid_fly",
         noop=_none, acted=("mut", ["obj"])),
    dict(key="apply_drawing_features", name="图上数的孔 / 门夹 / 尺寸并进逐片", kind="补",
         target="bll.formats.ai_form:_apply_drawing_features", noop=_none, acted=("mut", ["obj"])),
    # ---- 钱
    dict(key="fill_flat_unit_price", name="原文只报一个价、程序填单价", kind="补", target="bll.formats.ai_form:_fill_flat_unit_price",
         noop=_none, acted=("mut", ["obj"])),
    dict(key="fill_tier_prices", name="按尺寸分档的价由程序落档（填 / 改 / 清）", kind="改",
         target="bll.formats.ai_form:_fill_tier_prices", noop=_none, acted=("mut", ["obj"])),
    dict(key="area_asks", name="原件面积 / 金额与算出来的对不上：清空问人", kind="清", target="bll.formats.ai_form:_area_asks",
         noop=_none, acted=("mut", ["items"])),
    dict(key="money_in_plain", name="「4万」读成 40000", kind="改", target="bll.formats.ai_form:_money_in_plain",
         noop=_none, acted=("mut", ["obj"])),
    dict(key="deposit_asks", name="定金两处不一样问人 / 临时信息压原件", kind="清", target="bll.formats.ai_form:_deposit_asks",
         noop=_empty_list, acted=("mut_or_ret", ["obj", "data"])),
    dict(key="deposit_in_source", name="模型没抄定金、原件只有一处：程序填", kind="补",
         target="bll.formats.ai_form:_deposit_in_source", noop=_no_value, acted=("ret_idx_notnone", 0)),
    dict(key="vet_frame_extras", name="副框行：没价不列、米数要原文写", kind="清", target="bll.formats.ai_form:_vet_frame_extras",
         noop=_none, acted=("mut", ["extras"])),
    dict(key="ensure_frame_extras", name="副框米数由程序按边算 / 补行", kind="补", target="bll.formats.ai_form:_ensure_frame_extras",
         noop=_none, acted=("mut", ["extras"])),
    dict(key="ensure_box_extras", name="原件写了木箱价、模型漏了：补一行", kind="补",
         target="bll.formats.ai_form:_ensure_box_extras", noop=_none, acted=("mut", ["extras"])),
    dict(key="vet_count_extras", name="按个收的个数只认原文（模型代填的清掉）", kind="清",
         target="bll.formats.ai_form:_vet_count_extras", noop=_none, acted=("mut", ["extras", "obj"])),
    # ---- 日期
    dict(key="delivery_from_lead", name="「工期 N 天」算交货时间", kind="补", target="bll.formats.ai_form:_delivery_from_lead",
         noop=_no_dates, acted=("ret_idx", 0)),
    dict(key="lead_delivery", name="中空没写交期：本厂缺省天数", kind="补", target="bll.formats.ai_form:_lead_delivery",
         noop=_no_dates, acted=("ret_idx", 0)),
    # ---- 加工要求（硬数据里没有这一格；只有对员工合同逐行比量得到）
    dict(key="wording_pass", name="写法整理整步（连带复查也不跑）", kind="整步", target="bll.formats.wording_pass:run",
         noop=("special", "wording_pass"), acted=("ret_attr", "requirements_changed"),
         also=[("bll.formats.rule_review:enabled_for", _false)]),
    dict(key="vet_line", name="写法整理·逐句核（没依据的那一截拿掉）", kind="清", target="bll.formats.wording_pass:_vet_line",
         noop=("arg_tuple", "line", ""), acted=("ret0_vs", "line")),
    dict(key="pack_line", name="写法整理·包装提货那一行由程序定型", kind="改", target="bll.formats.wording_pass:pack_line",
         noop=("special", "pack_line"), acted=("ret_idx", 1)),
    dict(key="ensure_grind", name="写法整理·磨边那一行没写就补", kind="补", target="bll.formats.wording_pass:_ensure_grind",
         noop=("arg", "out"), acted=("ret0_vs", "out")),
    dict(key="ensure_ccc", name="写法整理·「正常打标」补 CCC", kind="补", target="bll.formats.wording_pass:_ensure_ccc_mark",
         noop=("arg_tuple", "lines", ""), acted=("ret_idx", 1)),
    dict(key="tidy_requirements", name="加工要求·整理（_tidy_requirements）", kind="改",
         target="bll.formats.ai_form:_tidy_requirements", noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="drop_product_lines", name="加工要求·照抄的产品名称那几行拿掉", kind="清",
         target="bll.formats.ai_form:_drop_product_lines", noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="drop_spec_sheet", name="加工要求·规格单那几行拿掉", kind="清", target="bll.formats.ai_form:_drop_spec_sheet",
         noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="lowe_face_line", name="加工要求·膜面照产品名称算", kind="改", target="bll.formats.ai_form:_lowe_face_line",
         noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="strip_gap_widths", name="加工要求·中空层宽度拿掉", kind="清", target="bll.formats.ai_form:_strip_gap_widths",
         noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="program_apply", name="程序执行的规则（原件没写就补 / 问）", kind="补", target="bll.rules.program:apply",
         noop=("special", "program_apply"), acted=("ret_attr_vs", "requirements", "requirements")),
    dict(key="tidy_insulating", name="加工要求·中空那一行收口", kind="改", target="bll.formats.ai_form:_tidy_insulating",
         noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="struct_mark_items", name="中空写了结构胶：产品名称写 (结)", kind="补", target="bll.formats.ai_form:_struct_mark_items",
         noop=_false, acted=("mut", ["items"])),
    dict(key="drop_laminate_line", name="加工要求·没夹胶不写「夹层：」", kind="清", target="bll.formats.ai_form:_drop_laminate_line",
         noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="laminate_line", name="加工要求·夹层那一行由程序写", kind="补", target="bll.formats.ai_form:_laminate_line",
         noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="hole_line", name="加工要求·「打孔、开夹见图纸。」", kind="补", target="bll.formats.ai_form:_hole_line",
         noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="heat_soak_line", name="加工要求·均质那一行照产品名称写", kind="改", target="bll.formats.ai_form:_heat_soak_line",
         noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="apply_wording", name="加工要求·贴本厂固定话术", kind="补", target="bll.formats.ai_form:_apply_wording",
         noop=("arg", "text"), acted=("ret0_vs", "text")),
    dict(key="merge_lines", name="加工要求·同一样不写两遍", kind="改", target="bll.formats.req_assemble:merge_lines",
         noop=("special", "merge_lines"), acted=("ret0_vs", "lines")),
    # ---- 批六（2026-12-08，用户对第 16 条拍板「照着推荐做吧」：程序接管了的规则写死进程序；铁律 14 第 5 条补进名册）
    dict(key="back_to_factory", name="原文写「回厂」：提货方式代办运输、包装写送至客户工厂", kind="改",
         target="bll.formats.form_check:says_back_to_factory", noop=_false, acted=("ret",)),
    dict(key="clean_insulating", name="加工要求·中空那一行不写丁基胶 / 打胶要求 / 结构胶牌子", kind="清",
         target="bll.formats.ai_form:_clean_insulating", noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="face_default_ok", name="几种镀膜玻璃算出来的膜面不一样：本厂缺省膜面不补", kind="拒",
         target="bll.formats.ai_form:_face_default_ok", noop=_true, acted=("ret_false",)),
    dict(key="insulating_from_source", name="加工要求·原件写了的胶深 / U 槽 / 粘附框由客户提供补进中空那一行", kind="补",
         target="bll.formats.ai_form:_insulating_from_source", noop=("arg", "requirements"),
         acted=("ret0_vs", "requirements")),
    dict(key="film_glass_line", name="加工要求·膜玻由客户出的写「膜玻客户提供」", kind="补",
         target="bll.formats.ai_form:_film_glass_line", noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="own_mark_line", name="加工要求·客户自带标只写「打客户自带标」", kind="改",
         target="bll.formats.ai_form:_own_mark_line", noop=("arg", "requirements"), acted=("ret0_vs", "requirements")),
    dict(key="trim_project_name", name="项目名称去掉照文件名抄来的尾巴（日期、尾巴词；批六加的「第N批」连同后面的部位）", kind="清",
         target="bll.formats.form_check:trim_project_name", noop=("arg", "text"), acted=("ret0_vs", "text")),
    dict(key="together_to", name="包装那一行·和前面的订单一起送", kind="改",
         target="bll.formats.wording_pass:_together_to", noop=_false, acted=("ret",)),
    dict(key="pane_order", name="产品名称一片里的字序（厚度 颜色 镀膜 弯 钢化 均质）", kind="改",
         target="bll.formats.sheet_facts:pane_order", noop=("arg", "layer"), acted=("ret0_vs", "layer")),
]

#: 回放库里根本没走到、或写在函数里面拆不出来的几步：报告里照列，不当结论
NOT_MEASURED = [
    ("跑两遍比一比 / 合议（twice.settle、twice_vote）", "回放库 78 盘全是只跑一遍录的（跑两遍关），这几步一次都没走到；要真跑。"),
    ("复查改错（rule_review.accept_change）", "写法整理跑成了就不跑复查（`wording.replace_review` 缺省开），回放里一次都没走到。"),
    ("合计对不上清空（_totals 里那几句）", "写在 `_totals` 里、和算合计是同一个函数；关掉等于不算合计，量不出闸门本身。"),
    ("程序算价（price_fill.fill_items）", "这是算数不是闸门；关掉面积金额就全空。"),
    ("订货时间填开单当天", "`_build` 里的内联代码（本厂资料 `order_date_today`）。"),
    ("图纸来的提货方式不采信", "`fill_doc_form` 里的内联代码。"),
    ("提货方式认不出两个框都空", "`_build` 里的内联代码（`_delivery_mode`）。"),
    ("写法整理·行里的数原件没有整行拿掉", "`wording_pass._vet_each` 里的内联代码。"),
    ("写法整理·磨边那一行一律改成本厂写法 / 异形改问人", "`wording_pass._vet_each` 里的内联代码。"),
    ("写法整理·固定话术与项目名称那几行拿掉", "`wording_pass._vet_each` 里的内联代码。"),
    ("合同原件的钱加得平就照原件（_totals_from_contract / _keep_prices_if_they_add_up）", "只在 Excel 合同原件那条路上，回放库里没有这一种。"),
]


# ---------------------------------------------------------------- 换函数（能放回）

class Patcher:
    """换一个函数时把**所有**引用着同一个对象的模块属性一起换（`from X import f` 在别的模块里绑下的那一份也换），能整个放回。"""

    def __init__(self) -> None:
        self._undo: list[tuple[object, str, object]] = []

    def set(self, obj, name, value) -> None:
        self._undo.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def replace_everywhere(self, orig, repl) -> int:
        hit = 0
        for mname, mod in list(sys.modules.items()):
            if mod is None or not (mname.startswith("bll.") or mname.startswith("bll")):
                continue
            try:
                attrs = vars(mod)
            except TypeError:
                continue
            for attr, val in list(attrs.items()):
                if val is orig:
                    self.set(mod, attr, repl)
                    hit += 1
        return hit

    def undo(self) -> None:
        while self._undo:
            obj, name, old = self._undo.pop()
            setattr(obj, name, old)


def _resolve(target: str):
    mod_name, attr = target.split(":")
    mod = __import__(mod_name, fromlist=["x"])
    return mod, attr, getattr(mod, attr)


def _bind(orig, a, k) -> dict:
    try:
        b = inspect.signature(orig).bind(*a, **k)
        b.apply_defaults()
        return dict(b.arguments)
    except (TypeError, ValueError):
        return {}


def _noop_for(gate: dict, orig):
    noop = gate["noop"]
    if callable(noop):
        return noop
    tag = noop[0]
    if tag == "arg":
        name = noop[1]
        return lambda *a, **k: _bind(orig, a, k).get(name)
    if tag == "arg_tuple":
        name, second = noop[1], noop[2]
        return lambda *a, **k: (_bind(orig, a, k).get(name), type(second)() if isinstance(second, list) else second)
    which = noop[1]
    if which == "verify":
        from bll.formats.form_check import VerifyReport

        return lambda *a, **k: VerifyReport()
    if which == "mark_regroup":
        from bll.formats.mark_regroup import Regroup

        def regroup_off(obj, **_k):
            res = Regroup()
            res.why = "闸门关掉（量法）"
            return obj, res
        return regroup_off
    if which == "wording_pass":
        from bll.formats.wording_pass import Result

        return lambda *a, **k: Result()
    if which == "program_apply":
        from bll.rules.program import Applied

        return lambda *a, **k: Applied(requirements=str(_bind(orig, a, k).get("requirements") or ""))
    if which == "merge_lines":
        return lambda lines, *a, **k: list(lines)
    if which == "pack_line":
        def pack_off(lines, *a, **k):
            got = [str(x).strip() for x in (lines or []) if str(x).strip()]
            return ("\n".join(got), "")
        return pack_off
    raise ValueError(f"不认得的 noop：{noop}")


def _snap(v) -> str:
    try:
        return json.dumps(v, ensure_ascii=False, sort_keys=True, default=lambda o: f"<{type(o).__name__}>")
    except Exception:  # noqa: BLE001
        return repr(v)


def _units(ret) -> int:
    if isinstance(ret, bool):
        return int(ret)
    if isinstance(ret, int):
        return ret
    if isinstance(ret, (list, set, tuple, dict)):
        return len(ret)
    return 1 if ret else 0


def _counter(gate: dict, orig, tally: dict):
    """包一层：交进去与交出来不一样就记一次。算的时候出了错只记下、不影响转换。"""
    spec = gate["acted"]
    key = gate["key"]

    def wrapper(*a, **k):
        bound = _bind(orig, a, k)
        before = {}
        if spec[0] in ("mut", "mut_or_ret", "mut_or_asks"):
            before = {n: _snap(bound.get(n)) for n in spec[1]}
        asks_before = None
        if spec[0] == "mut_or_asks":
            rep = bound.get("rep")
            asks_before = _snap(getattr(rep, "asks", None))
        ret = orig(*a, **k)
        try:
            acted, units = False, 0
            kind = spec[0]
            if kind == "ret":
                acted, units = bool(ret), _units(ret)
            elif kind == "cleared":
                units = int(getattr(ret, "cleared", 0) or 0)
                acted = units > 0
            elif kind == "ret0_vs":
                got = ret[0] if isinstance(ret, tuple) else ret
                acted = _snap(got) != _snap(bound.get(spec[1]))
                units = int(acted)
            elif kind == "ret_idx":
                v = ret[spec[1]] if isinstance(ret, tuple) and len(ret) > spec[1] else None
                acted, units = bool(v), _units(v)
            elif kind == "ret_idx_notnone":
                v = ret[spec[1]] if isinstance(ret, tuple) and len(ret) > spec[1] else None
                acted = v is not None
                units = int(acted)
            elif kind == "ret_idx_attr":
                v = ret[spec[1]] if isinstance(ret, tuple) and len(ret) > spec[1] else None
                acted = bool(getattr(v, spec[2], False))
                units = int(acted)
            elif kind == "ret_attr":
                acted = bool(getattr(ret, spec[1], False))
                units = int(acted)
            elif kind == "ret_false":
                acted = ret is False
                units = int(acted)
            elif kind == "ret_attr_vs":
                acted = (_snap(getattr(ret, spec[1], None)) != _snap(bound.get(spec[2]))
                         or bool(getattr(ret, "asks", None)))
                units = int(acted)
            elif kind in ("mut", "mut_or_ret", "mut_or_asks"):
                after = {n: _snap(bound.get(n)) for n in spec[1]}
                acted = after != before
                if kind == "mut_or_ret" and ret:
                    acted = True
                if kind == "mut_or_asks":
                    rep = bound.get("rep")
                    if _snap(getattr(rep, "asks", None)) != asks_before:
                        acted = True
                units = int(acted)
            row = tally.setdefault(key, {"calls": 0, "acted": 0, "units": 0})
            row["calls"] += 1
            row["acted"] += int(acted)
            row["units"] += units
        except Exception as exc:  # noqa: BLE001
            tally.setdefault(key, {"calls": 0, "acted": 0, "units": 0}).setdefault("count_errors", []).append(repr(exc)[:200])
        return ret

    wrapper.__wrapped_gate__ = key
    return wrapper


# ---------------------------------------------------------------- 一盘（子进程）

def _child(tape_dir: Path, work: Path, gate_keys: list[str]) -> dict:
    import tempfile

    import compare_facts
    import compare_replay as cr
    import llm_cassette
    import measure_doc_fill as mdf
    import run_compare_groups as rcg

    mdf.TAPE = None
    meta = json.loads((tape_dir / "meta.json").read_text(encoding="utf-8-sig"))
    tape = json.loads((tape_dir / "tape.json").read_text(encoding="utf-8-sig"))
    key = str(meta.get("组") or tape_dir.parent.name)
    out: dict = {"组": key, "名字": tape_dir.name, "回放该是": meta.get("回放该是"), "跳过": "", "变体": {}}
    import bll

    out["bll"] = str(Path(bll.__file__).parent)
    changed = cr.inputs_changed(meta)
    if changed:
        out["跳过"] = "输入文件和录的时候不一样了：" + "、".join(changed)
        return out
    groups = rcg.load_groups()
    g = groups.get(key) or {}
    spec = dict(meta.get("spec") or {})
    spec["expect"] = list(g.get("expect") or [])
    spec["human"] = list(g.get("human") or [])
    expects = spec["expect"]
    sandbox = work / "沙箱"
    sandbox.mkdir(parents=True, exist_ok=True)
    switches = {k: v for k, v in (meta.get("开关") or {}).items()
                if k in ("source_first", "form_model", "second_model", "twice_on", "direct_pdf", "text_model")}
    company, snap = tape_dir / "company.yaml", tape_dir / "pages.json"
    mdf.set_up_sandbox(sandbox, company=company if company.is_file() else None,
                       snapshot=snap if snap.is_file() else None,
                       llm=dict(meta.get("模型配置") or {}), formats=mdf.formats_for(**switches))
    tmp = work / "tmp"
    tmp.mkdir(exist_ok=True)
    tempfile.tempdir = str(tmp)

    from bll.ai import llm_client
    from bll.formats import parsex, twice
    from bll.rules import contract_diff

    gates = {gt["key"]: gt for gt in GATES}
    humans = spec["human"]
    human_keys: dict[int, list[str] | None] = {}

    def human_req(n: int) -> list[str] | None:
        """员工那份合同的加工要求（比较键）；没有员工合同、读不出回 None。"""
        if n in human_keys:
            return human_keys[n]
        got = None
        if humans:
            try:
                doc = contract_diff.read_contract(str(rcg.GROUP_DIR / humans[min(n, len(humans) - 1)]))
                if doc.ok and doc.requirements:
                    got = [contract_diff.line_key(x) for x in doc.requirements if contract_diff.line_key(x)]
            except Exception:  # noqa: BLE001
                got = None
        human_keys[n] = got
        return got

    def ours_req(path: str) -> list[str] | None:
        try:
            doc = contract_diff.read_contract(path)
        except Exception:  # noqa: BLE001
            return None
        if not doc.ok:
            return None
        return [contract_diff.line_key(x) for x in doc.requirements if contract_diff.line_key(x)]

    def run_variant(name: str, *, off: str = "", count: bool = False) -> dict:
        p = Patcher()
        twice.reset_unavailable()
        llm_client.reset_param_memo()
        parsex.forget()
        p.set(parsex, "_BLOCKED", "" if tape.get("文档解析") else "回放的这一盘里没有文档解析的结果。")
        player = llm_cassette.Player(tape)
        player.install(p.set)
        tally: dict = {}
        hits = 0
        try:
            if count:
                for gt in GATES:
                    mod, attr, orig = _resolve(gt["target"])
                    hits += p.replace_everywhere(orig, _counter(gt, orig, tally))
            if off:
                gt = gates[off]
                mod, attr, orig = _resolve(gt["target"])
                hits += p.replace_everywhere(orig, _noop_for(gt, orig))
                for target, repl in gt.get("also") or []:
                    m2, a2, o2 = _resolve(target)
                    hits += p.replace_everywhere(o2, repl)
        except Exception:  # noqa: BLE001
            p.undo()
            return {"崩了": "换函数时出错：" + traceback.format_exc()[-600:]}
        vdir = work / "v" / name
        vdir.mkdir(parents=True, exist_ok=True)
        log: list[str] = []
        rec_out: dict = {"换了几处": hits}
        t0 = time.time()
        try:
            recs = rcg.convert(spec, vdir, say=lambda *a: log.append(" ".join(str(x) for x in a)))
            prods = []
            for r in recs:
                n = r["n"]
                exp = expects[n] if n < len(expects) else None
                problems = compare_facts.check(exp, r.get("facts")) if exp else []
                hk = human_req(n)
                ok_path = str(r.get("out") or "")
                ours = ours_req(ok_path) if hk is not None and ok_path.endswith(".xlsx") and Path(ok_path).is_file() else None
                other = [ln for ln in (r.get("diff") or []) if not str(ln).startswith("加工要求")]
                prods.append({"n": n, "判": r.get("判"), "指纹": r.get("指纹"), "problems": problems,
                              "facts": r.get("facts"), "diff_other": other, "对照说明": r.get("对照说明"),
                              "req_human": hk, "req_ours": ours,
                              "requirements": r.get("requirements"), "asks": r.get("asks"), "没出来": r.get("没出来")})
            rec_out["产物"] = prods
        except BaseException as exc:  # noqa: BLE001
            rec_out["崩了"] = repr(exc)[:400]
            rec_out["log"] = log[-15:] + [traceback.format_exc()[-1500:]]
        finally:
            p.undo()
        rec_out.update({"misses": list(player.misses), "unused": player.unused(), "档": list(player.tiers),
                        "秒": round(time.time() - t0, 2)})
        if count:
            rec_out["tally"] = tally
        shutil.rmtree(vdir, ignore_errors=True)
        return rec_out

    out["变体"]["基线·冷"] = run_variant("base_cold")
    out["变体"]["基线"] = run_variant("base")
    out["变体"]["数数"] = run_variant("count", count=True)
    for gk in gate_keys:
        out["变体"][gk] = run_variant(f"off_{gk}", off=gk)
    out["变体"]["基线·收尾"] = run_variant("base_end")
    return out


# ---------------------------------------------------------------- 分析

_RANK = {"对": 0, "问人": 1, "已知": 2, "错": 2}


def _plevel(problems: list[dict]) -> dict:
    """{(哪儿, 项): (级, 应为, 实际)}"""
    out = {}
    for p in problems or []:
        k = (str(p.get("哪儿")), str(p.get("项")))
        out[k] = (str(p.get("级")), p.get("应为"), p.get("实际"))
    return out


def _bad_tiers(tiers: list) -> int:
    return sum(1 for t in tiers or [] if t >= 2)


def _nearest(line: str, pool) -> str:
    """另一边写的、和这一行最像的那一行（给例子看「那里写成了什么」）；没有像的回空。"""
    import difflib

    best, score = "", 0.0
    for cand in pool or ():
        s = difflib.SequenceMatcher(None, line, cand).ratio()
        if s > score:
            best, score = cand, s
    return best if score >= 0.4 else "（没有这一行）"


def _norm_marks(facts):
    """编号后面记号的分隔写法归一：「B-1/异形」与「B-1；异形」当一样（2026-12-07 第二轮跑到一半，别的会话把 g4 / g7 / g8 / g9 的
    标准改成了「/」，HEAD 的程序还印「；」——分隔写法跟闸门帮不帮忙无关，两边一起归一再比）。"""
    import copy
    import re

    if not isinstance(facts, dict):
        return facts
    out = copy.deepcopy(facts)
    for r in out.get("逐片") or []:
        if isinstance(r, dict) and isinstance(r.get("编号"), str):
            r["编号"] = re.sub(r"/(?=[^\x00-\x7F])", "；", r["编号"])
    return out


def rejudge(raws: list[dict]) -> None:
    """拿现在的标准（分隔写法归一）把每一盘每个变体的硬数据重判一遍，就地改 `problems`；标准抄一份进 `build/gate_audit/标准快照`。"""
    import compare_facts
    import run_compare_groups as rcg

    snap = OUT / "标准快照"
    shutil.rmtree(snap, ignore_errors=True)
    shutil.copytree(rcg.GROUP_DIR / rcg.EXPECT_DIR_NAME, snap)
    groups = rcg.load_groups()
    for raw in raws:
        expects = [_norm_marks(e) for e in (groups.get(raw.get("组")) or {}).get("expect") or []]
        for var in (raw.get("变体") or {}).values():
            for p in var.get("产物") or []:
                n = int(p.get("n", 0))
                exp = expects[n] if n < len(expects) else None
                p["problems"] = compare_facts.check(exp, _norm_marks(p.get("facts"))) if exp else []
                p["判"] = compare_facts.verdict(p["problems"]) if exp else compare_facts.NO_EXPECT


def analyze(raws: list[dict]) -> dict:
    gates = {gt["key"]: gt for gt in GATES}
    per_gate: dict[str, dict] = {k: {"动了几次": 0, "动了几盘": 0, "调用": 0, "帮了": [], "误伤": [],
                                     "放不了": [], "员工合同·帮了": [], "员工合同·误伤": [], "问人变化": [],
                                     "加工要求·对上员工（开 / 关）": [0, 0], "加工要求·员工没有的（开 / 关）": [0, 0],
                                     "员工合同·别的差异变了": [], "问人那几问变了": [],
                                     "盘数": 0, "没变化": 0} for k in gates}
    tape_notes: list[str] = []
    for raw in raws:
        tag = f"{raw.get('组')}/{raw.get('名字')}"
        if raw.get("跳过"):
            tape_notes.append(f"{tag}：跳过（{raw['跳过']}）")
            continue
        v = raw.get("变体") or {}
        base = v.get("基线") or {}
        if base.get("崩了") or not base.get("产物"):
            tape_notes.append(f"{tag}：基线就放不动（{base.get('崩了') or '没出产物'}），这一盘不算")
            continue
        sig = lambda var: [p.get("指纹") for p in (var or {}).get("产物") or []]  # noqa: E731
        stable = sig(base) == sig(v.get("基线·冷")) == sig(v.get("基线·收尾")) == sig(v.get("数数"))
        if not stable:
            tape_notes.append(f"{tag}：同一盘放几遍硬数据不一样（冷 {sig(v.get('基线·冷'))} / 热 {sig(base)} / "
                              f"数数 {sig(v.get('数数'))} / 收尾 {sig(v.get('基线·收尾'))}），这一盘的结论存疑")
        base_bad = _bad_tiers(base.get("档"))
        tally = (v.get("数数") or {}).get("tally") or {}
        base_prods = {p["n"]: p for p in base.get("产物") or []}
        for gk, row in per_gate.items():
            t = tally.get(gk) or {}
            row["调用"] += int(t.get("calls", 0))
            row["动了几次"] += int(t.get("acted", 0))
            row["动了几盘"] += int(bool(t.get("acted")))
            var = v.get(gk)
            if var is None:
                continue
            row["盘数"] += 1
            why = ""
            if var.get("崩了"):
                why = "崩了：" + str(var["崩了"])[:160]
            elif var.get("misses"):
                why = "程序多问了模型：" + "；".join(var["misses"][:2])
            elif _bad_tiers(var.get("档")) > base_bad:
                why = "后面问模型的话变了（回放认上的是录下来的老回答）"
            elif not var.get("产物"):
                why = "一份产物都没出"
            if why:
                row["放不了"].append({"盘": tag, "为什么": why})
                continue
            changed = False
            for p in var.get("产物") or []:
                bp = base_prods.get(p["n"])
                if bp is None:
                    continue
                b_lv, o_lv = _plevel(bp.get("problems")), _plevel(p.get("problems"))
                for k in sorted(set(b_lv) | set(o_lv)):
                    b = b_lv.get(k, ("对", None, None))
                    o = o_lv.get(k, ("对", None, None))
                    if _RANK.get(b[0], 0) == _RANK.get(o[0], 0) and b[2] == o[2]:
                        continue
                    changed = True
                    item = {"盘": tag, "组": raw.get("组"), "产物": p["n"], "哪儿": k[0], "项": k[1],
                            "标准": o[1] if o[1] is not None else b[1],
                            "闸门开着印的": b[2] if b[0] != "对" else "（对）",
                            "关掉后印的（≈模型原来答的）": o[2] if o[0] != "对" else "（对）",
                            "开": b[0], "关": o[0]}
                    if _RANK.get(o[0], 0) > _RANK.get(b[0], 0):
                        row["帮了"].append(item)
                    elif _RANK.get(o[0], 0) < _RANK.get(b[0], 0):
                        row["误伤"].append(item)
                    else:
                        item["说明"] = "开关两边都不对，只是错法不一样"
                        row["问人变化"].append(item)
                hk = bp.get("req_human")
                on, off = bp.get("req_ours"), p.get("req_ours")
                if hk is not None and on is not None and off is not None:
                    hset, sons, soff = set(hk), set(on), set(off)
                    m_on, m_off = sons & hset, soff & hset
                    row["加工要求·对上员工（开 / 关）"][0] += len(m_on)
                    row["加工要求·对上员工（开 / 关）"][1] += len(m_off)
                    row["加工要求·员工没有的（开 / 关）"][0] += len(sons - hset)
                    row["加工要求·员工没有的（开 / 关）"][1] += len(soff - hset)
                    for ln in sorted(m_on - m_off):
                        changed = True
                        row["员工合同·帮了"].append({"盘": tag, "组": raw.get("组"), "产物": p["n"],
                                                 "开着才对上员工的一行": ln,
                                                 "关掉后那里写的": _nearest(ln, soff - hset)})
                    for ln in sorted(m_off - m_on):
                        changed = True
                        row["员工合同·误伤"].append({"盘": tag, "组": raw.get("组"), "产物": p["n"],
                                                 "关掉后才对上员工的一行": ln,
                                                 "开着时那里写的": _nearest(ln, sons - hset)})
                    if sons != soff:
                        changed = True
                bd, od = set(bp.get("diff_other") or []), set(p.get("diff_other") or [])
                if bd != od:
                    changed = True
                    row["员工合同·别的差异变了"].append({"盘": tag, "组": raw.get("组"), "产物": p["n"],
                                                   "开着才有": sorted(bd - od)[:4], "关掉才有": sorted(od - bd)[:4]})
                if (bp.get("asks") or []) != (p.get("asks") or []):
                    changed = True
                    row["问人那几问变了"].append({"盘": tag, "组": raw.get("组"), "产物": p["n"],
                                              "开着才问": sorted(set(bp.get("asks") or []) - set(p.get("asks") or []))[:6],
                                              "关掉才问": sorted(set(p.get("asks") or []) - set(bp.get("asks") or []))[:6]})
            if not changed:
                row["没变化"] += 1
    return {"闸门": per_gate, "盘": tape_notes}


def _distinct(items: list[dict], keys: tuple[str, ...]) -> list[dict]:
    seen, out = set(), []
    for it in items:
        k = tuple(str(it.get(x)) for x in keys)
        if k in seen:
            continue
        seen.add(k)
        n = sum(1 for j in items if tuple(str(j.get(x)) for x in keys) == k)
        out.append({**it, "几盘": n})
    return out


def _short(v, n: int = 60) -> str:
    s = "（空）" if v is None else str(v)
    s = s.replace("\n", " ／ ").replace("|", "｜")
    return s if len(s) <= n else s[: n - 1] + "…"


def write_report(result: dict, raws: list[dict], seconds: float) -> Path:
    gates = {gt["key"]: gt for gt in GATES}
    lines = ["# 整理页填表闸门审计：逐道关掉放回放", "",
             f"跑于 {time.strftime('%Y-%m-%d %H:%M')}（本机时间），回放库 {len(raws)} 盘，每盘基线 3 遍 + 数数 1 遍 + 每道闸各 1 遍，"
             f"共用时 {seconds / 60:.1f} 分钟。零模型、零联网（放的是录下来的回答）。",
             "程序：" + ((OUT / "程序.txt").read_text(encoding="utf-8") if (OUT / "程序.txt").is_file() else "工作树") + "。", "",
             "## 先看偏差（读结论之前）", "",
             "- **误伤会被少算**：回放库里的答法是闸门开着时收进来的；标准是这些组现在的样子，很多格子就是照闸门的效果定的"
             "（标准写「空着」= 程序该清空问人）。关掉一道闸后变「对」才算误伤，这个门槛对闸门有利。",
             "- **「关掉后印的」≈ 模型原来答的**：关掉一道，别的闸门照开着，所以那一栏是「只少这一道」的结果，不全是模型原话。",
             "- **硬数据只有逐片（编号、产品名称、高宽数量单价）、附加计费、片数、合计、定金、需方 / 项目名称 / 提货方式 / 交货时间**；"
             "加工要求的写法只能靠对员工那份合同逐行比（「员工合同」两列），没有员工合同的组（订单组1、大合同1）量不到。",
             "- **放不了**：关掉之后后面问模型的话变了（写法整理那一步的问法里带着前面改过的产品名称），回放只能拿录下来的老回答顶，"
             "这几盘不当结论，要真跑才量得了。",
             "- 判对错用的是跑报告那一刻 `docs/比对组/标准` 的样子（抄在 `build/gate_audit/标准快照`），编号后面记号的分隔「/」「；」当一样"
             "（第二轮跑到一半别的会话把 g4 / g7 / g8 / g9 的标准改成了「/」）。",
             "- 同一组 6 盘常是同一份原件的几种答法，同一个毛病会在几盘里各出现一次；「几格」按（组、产物、哪儿、项）去重。", ""]
    per0 = result["闸门"]
    hk0 = ("组", "产物", "哪儿", "项")
    harm_total = sum(len(_distinct(r["误伤"], hk0)) for r in per0.values())
    req_harm_total = sum(len(_distinct(r["员工合同·误伤"], ("组", "产物", "关掉后才对上员工的一行"))) for r in per0.values())
    base_bad = []
    for raw in raws:
        for p in ((raw.get("变体") or {}).get("基线") or {}).get("产物") or []:
            if p.get("problems"):
                base_bad.append(f"{raw.get('组')}/{raw.get('名字')}（{p.get('判')}：" + "；".join(
                    f"{x.get('哪儿')}的{x.get('项')}" for x in p["problems"][:3]) + "）")
    top = sorted(((len(_distinct(r["帮了"], hk0)), k) for k, r in per0.items() if r["帮了"]), reverse=True)[:8]
    blocked = sorted(((len(r["放不了"]), k) for k, r in per0.items() if r["放不了"]), reverse=True)
    silent_all = [k for k, r in per0.items() if r["盘数"] and r["动了几次"] == 0]
    silent = [k for k in silent_all if k not in UNPROVEN]
    listed = [k for k in silent_all if k in UNPROVEN]
    lines += ["## 结论", "",
              f"- **误伤：硬数据 {harm_total} 格，加工要求 {req_harm_total} 行。** 关掉任何一道闸，没有一格因此变对、没有一行加工要求因此对上员工那份。",
              f"- 但这个 0 有一半是结构性的：基线（闸门全开）放出来的 {sum(len(((r.get('变体') or {}).get('基线') or {}).get('产物') or []) for r in raws)} "
              f"份产物里只有 {len(base_bad)} 份不全对——{'；'.join(base_bad) or '无'}。硬数据上「关掉后变对」只可能出在这几格上；"
              "加工要求那一路对的是员工合同（独立于程序），那里的 0 更有分量。",
              "- 帮忙最多的几道（硬数据去重格数）：" + "、".join(f"{gates[k]['name']}（{n}）" for n, k in top) + "。",
              "- 放不了（关掉后写法整理那一步的问法变了，回放只能拿老回答顶，要真跑）：" +
              ("、".join(f"{gates[k]['name']}（{n} 盘）" for n, k in blocked) or "无") +
              "——产品名称那几道恰好都在这里，用户说的「产品名称换个顺序就读不懂」这一路回放量不到。",
              f"- 回放库里一次都没动过、也没登记原因的闸（{len(silent)} 道）：" + ("、".join(gates[k]["name"] for k in silent) or "无") +
              "。照铁律 14 第 5 条：补一盘回放，或者交用户定、登进 `UNPROVEN`。",
              f"- 一次都没动过、已登记原因的（{len(listed)} 道）：" +
              ("；".join(f"{gates[k]['name']}——{UNPROVEN[k]}" for k in listed) or "无") + "。", ""]
    lines += ["## 每道闸一行", "",
              "| 闸门 | 类别 | 动了几次（几盘） | 硬数据 帮 / 伤（格） | 两边都不对 | 加工要求对上员工的行 开 → 关 | 员工没有的行 开 → 关 | "
              "加工要求 帮 / 伤（行） | 放不了几盘 | 没变化几盘 |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    per = result["闸门"]
    hk = ("组", "产物", "哪儿", "项")
    eh_k = ("组", "产物", "开着才对上员工的一行")
    ex_k = ("组", "产物", "关掉后才对上员工的一行")
    order = sorted(per, key=lambda k: (-len(_distinct(per[k]["误伤"], hk)), -len(_distinct(per[k]["员工合同·误伤"], ex_k)),
                                        -per[k]["动了几次"]))
    for k in order:
        r, gt = per[k], gates[k]
        if not r["盘数"]:
            continue
        helped, harmed = _distinct(r["帮了"], hk), _distinct(r["误伤"], hk)
        both = _distinct(r["问人变化"], hk)
        eh, ex = _distinct(r["员工合同·帮了"], eh_k), _distinct(r["员工合同·误伤"], ex_k)
        mo, mf = r["加工要求·对上员工（开 / 关）"]
        xo, xf = r["加工要求·员工没有的（开 / 关）"]
        lines.append(f"| {gt['name']}（`{k}`） | {gt['kind']} | {r['动了几次']}（{r['动了几盘']}） | {len(helped)} / {len(harmed)} | "
                     f"{len(both)} | {mo} → {mf} | {xo} → {xf} | {len(eh)} / {len(ex)} | {len(r['放不了'])} | {r['没变化']} |")
    lines += ["", "- 「动了几次」：闸门全开时它交进去与交出来不一样的次数（一盘里可能被调好几次），哪怕最后印出来的一样。",
              "- 「加工要求对上员工的行」：每一盘每一份产物里，员工那份合同的加工要求有几行我们这份里一字不差（去编号、去空白、标点归一）"
              "也有，全部盘加起来；开 = 闸门开着，关 = 只关这一道。关掉后变多 = 这道闸把对的写法改掉了。",
              "- 「员工没有的行」：我们这份里员工那份没有的行数（多写的、写法不一样的都算）。", ""]

    def section(title: str, pick: str, cols: list[str], keys: tuple[str, ...], limit: int = 8) -> None:
        any_ = False
        for k in order:
            items = _distinct(per[k][pick], keys)
            if not items:
                continue
            if not any_:
                lines.extend([f"## {title}", ""])
                any_ = True
            lines.append(f"### {gates[k]['name']}（`{k}`）：{len(items)} 处")
            lines.append("")
            lines.append("| " + " | ".join(["组", "产物", *cols, "几盘"]) + " |")
            lines.append("|" + "---|" * (len(cols) + 3))
            for it in items[:limit]:
                lines.append("| " + " | ".join([str(it.get("组")), str(it.get("产物")),
                                                  *[_short(it.get(c)) for c in cols], str(it.get("几盘"))]) + " |")
            if len(items) > limit:
                lines.append(f"| … 另有 {len(items) - limit} 处（见 结果.json） | | | | |")
            lines.append("")
        if not any_:
            lines.extend([f"## {title}", "", "没有。", ""])

    cell_cols = ["哪儿", "项", "标准", "闸门开着印的", "关掉后印的（≈模型原来答的）"]
    section("误伤：关掉之后反而对了的格子（硬数据）", "误伤", cell_cols, ("组", "产物", "哪儿", "项"))
    section("帮忙：关掉之后变差的格子（硬数据）", "帮了", cell_cols, ("组", "产物", "哪儿", "项"))
    section("两边都不对、只是错法不一样", "问人变化", cell_cols, ("组", "产物", "哪儿", "项"), limit=5)
    section("加工要求误伤：关掉之后才对上员工那份的行", "员工合同·误伤", ["关掉后才对上员工的一行", "开着时那里写的"], ex_k)
    section("加工要求帮忙：开着才对上员工那份的行", "员工合同·帮了", ["开着才对上员工的一行", "关掉后那里写的"], eh_k)
    lines += ["## 放不了的（要真跑才量得了）", ""]
    any_ = False
    for k in order:
        bad = per[k]["放不了"]
        if bad:
            any_ = True
            whys = sorted({b["为什么"] for b in bad})
            groups = sorted({b["盘"].split("/")[0] for b in bad})
            lines.append(f"- {gates[k]['name']}（`{k}`）：{len(bad)} 盘（{'、'.join(groups)}）——{'；'.join(_short(w, 80) for w in whys[:3])}")
    if not any_:
        lines.append("- 没有。")
    lines += ["", "## 这里量不了的几步", ""]
    lines += [f"- {a}：{b}" for a, b in NOT_MEASURED]
    if result["盘"]:
        lines += ["", "## 回放本身的说明", ""] + [f"- {x}" for x in result["盘"]]
    lines += ["", "## 闸门名册（关掉时换成什么）", ""]
    for gt in GATES:
        lines.append(f"- `{gt['key']}` {gt['name']}：`{gt['target']}`（{gt['kind']}）" + (f"——{gt['note']}" if gt.get("note") else ""))
    path = OUT / "报告.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------- 入口

def _run_one(tape_dir: Path, gate_keys: list[str]) -> dict:
    tag = f"{tape_dir.parent.name}__{tape_dir.name}"
    work = WORK / tag
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    out_file = RAW / f"{tag}.json"
    cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "one", str(tape_dir), "--work", str(work),
           "--out", str(out_file), "--gate", ",".join(gate_keys)]
    env = dict(os.environ)
    if CODE.is_dir():
        env[CODE_ENV] = str(CODE)
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=env)
    shutil.rmtree(work, ignore_errors=True)
    try:
        return json.loads(out_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        res = {"组": tape_dir.parent.name, "名字": tape_dir.name,
               "跳过": f"子进程没交回结果（退出码 {proc.returncode}）：{(proc.stderr or '')[-600:]}", "变体": {}}
        out_file.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="整理页填表闸门审计（回放、零模型）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--group", default="")
    r.add_argument("--jobs", type=int, default=6)
    r.add_argument("--gate", default="")
    r.add_argument("--code", choices=("head", "worktree"), default="head",
                   help="放回放用的程序：head = HEAD 那一份（缺省），worktree = 工作树（含没提交的改动）")
    sub.add_parser("report")
    o = sub.add_parser("one")
    o.add_argument("tape_dir")
    o.add_argument("--work", required=True)
    o.add_argument("--out", required=True)
    o.add_argument("--gate", default="")
    args = ap.parse_args(argv)

    if args.cmd == "one":
        keys = [k for k in args.gate.split(",") if k]
        try:
            res = _child(Path(args.tape_dir), Path(args.work), keys)
        except BaseException:  # noqa: BLE001
            res = {"组": Path(args.tape_dir).parent.name, "名字": Path(args.tape_dir).name,
                   "跳过": "放的时候崩了：" + traceback.format_exc()[-1200:], "变体": {}}
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, default=str), encoding="utf-8")
        return 0

    import compare_replay as cr

    RAW.mkdir(parents=True, exist_ok=True)
    if args.cmd == "run":
        keys = [k.strip() for k in args.gate.split(",") if k.strip()] or [gt["key"] for gt in GATES]
        unknown = [k for k in keys if k not in {gt["key"] for gt in GATES}]
        if unknown:
            print("认不出这几道闸：" + "、".join(unknown))
            return 2
        tapes = [t for t in cr.tapes() if not args.group or t.parent.name in args.group.split(",")]
        shutil.rmtree(CODE, ignore_errors=True)
        if args.code == "head":
            CODE.mkdir(parents=True, exist_ok=True)
            head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT), capture_output=True,
                                  text=True).stdout.strip()
            arch = subprocess.run(["git", "archive", "HEAD", "bll", "config", "templates", "schemas"], cwd=str(ROOT),
                                  capture_output=True)
            import io
            import tarfile

            with tarfile.open(fileobj=io.BytesIO(arch.stdout)) as tar:
                tar.extractall(CODE)  # noqa: S202 - 自己仓库 HEAD 的内容
            (OUT / "程序.txt").write_text(f"HEAD {head}（bll / config / templates / schemas 抽自这个提交，工作树里没提交的改动不算）",
                                          encoding="utf-8")
        else:
            (OUT / "程序.txt").write_text("工作树（含没提交的改动）", encoding="utf-8")
        print(f"{len(tapes)} 盘 × {len(keys)} 道闸，{args.jobs} 个进程并着放；程序：{(OUT / '程序.txt').read_text(encoding='utf-8')}",
              flush=True)
        t0 = time.time()
        done = [0]

        def go(t):
            res = _run_one(t, keys)
            done[0] += 1
            print(f"  [{done[0]}/{len(tapes)}] {t.parent.name}/{t.name} {res.get('跳过') or ''}"[:200], flush=True)
            return res

        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            list(pool.map(go, tapes))
        seconds = time.time() - t0
        (OUT / "用时.txt").write_text(f"{seconds:.0f}", encoding="utf-8")
    else:
        try:
            seconds = float((OUT / "用时.txt").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            seconds = 0.0
    raws = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(RAW.glob("*.json"))]
    rejudge(raws)
    result = analyze(raws)
    (OUT / "结果.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    path = write_report(result, raws, seconds)
    print("报告：", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
