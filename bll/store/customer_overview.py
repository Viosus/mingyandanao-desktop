"""客户工作台的聚合读取：按全局检索条件把订单、文件一次取齐；「一单有哪些文件」只认这里。

定位（2026-09-04；2026-09-05 改全局检索）
------------------------------------------
对应「运营统一工作台」需求里的 `GET /api/customer/overview`：运营人员不登任何
控制台，客户相关的东西在**同一个页面**看完、点完。ERPF 现在的主数据层是同一份 SQL
（sqlite / MySQL 由 bll/store/dbapi 适配），这一层只是纯函数；日后服务端照原样调它，
只把 `files[].src_path/archive_path` 换成带时效的签名链接——页面结构不用改。

口径
----
- **客户按名字关联**：orders / task_sheets / files / chat_messages 都存客户名文本
  （同 CONVENTIONS），customers 档案只是附加信息。精确命中用 `resolve_customer`
  （标准名 / 简称 / 别名 / 单据里出现过的名字，**只认相等**）；没命中按包含匹配。
- **几个页签共用一份条件**（bll/store/order_filter.LedgerFilter，用户第 1 条）：
  - 台账：任务单表按全部条件筛，日期 = 制单日期；
  - 文件：客户条件走三路并集（文件自带客户标签 / 订单挂的 / 任务单来源文件；第四路「客户资料源」——链接过的
    客户文件夹 `files.source_id` → 资料源表——2026-10-05 拿掉：入口 09-15 撤了、读写 10-04 删了，那天实测公司库里
    资料源 0 行、带 source_id 的文件 0 行，表随后由用户自己删，这条子查询留着就是连库时引用一张要删的表），
    单号条件走五路并集（文件挂单号 / 它解析出的任务单、料单、合同挂单号），
    任务单号 / 项目 / 业务员 / 等级经 task_sheets 反查，**日期 = 文件登记时间**。
  **导出产物不算文件**（doc_kind 在 `_NOT_CUSTOMER_DOC_KINDS` 里的是交付页与台账的事）。
  例外（2026-11-21 用户「存进云文件夹之后要在文件夹里看得到这份文件」）：资源页文件夹的「文件」页签
  列本系统出的产物（`FOLDER_SKIP_KINDS` 只把已制合同留给专门那一页签），别处照旧不列。
  沟通记录那一段 2026-10-04 删了（第五波 B5）：资源页那张沟通记录表随 D2 删掉之后，`chat_part` 与
  `include_chat=True` 那条路只剩测试在用（AI 工具一处都不调），连同 `workbench.chat_limit` 一起删了。
  `include_chat` 形参 2026-10-05 也删了（第五波收尾：资源页那三处 `include_chat=False` 去掉之后再没人传它），
  `chat_records` 里只给那一段读的 `list_messages` / `count_messages` 同一笔删。
- **「一单有哪些文件」只此一份：`order_file_rows`**（2026-10-04 第五波 W21，F11-3）。五路并集
  （`_FILE_REFS` + files.order_id）减去本系统出的产物（`_NOT_CUSTOMER_DOC_KINDS`），与资源页进文件夹列的
  （`_files_where`）、收件箱的（`order_file_marks`）同一份清单。此前六处各写一份 SQL：AI 的 order_files 与
  「从文件读出来的信息」面板只认 files.order_id、核对页挑文件只排除 export / ledger、整理页那扇不筛、
  订单概况与底栏只排除 export——同一单问出三四种答案。最凶的一种：**一份任务单 PDF 采用了几单时
  files.order_id 是空的**（importer 那条），资源页文件夹里列着它，AI 却说「这一单名下没有登记任何文件」，
  两扇挑文件的窗也挑不到它。要连本系统出的产物一起看的传 `include_outputs=True`：AI 的 order_files /
  get_order、面板、整理页那扇挑文件的窗（整理页「存进本单（云文件夹）」存进来的转格式产物与图纸文字清单，
  别的页面一处都列不出来，2026-10-04 复核）；核对页那扇不带、资源页文件夹 2026-11-21 起带
  （`FOLDER_SKIP_KINDS`：只把已制合同留给专门那一页签）。订单概况照同一份判据数三格：
  `files`（客户资料文件）、`exports`（只数导出文书 export，资源页概况那句「导出的订单文书」说的就是它）、
  `outputs`（四种产物都算）；`files + outputs` = AI 那份清单的份数。
- **所属订单那一格按五路并集写**（2026-09-24 资源页）：文件自己没挂单号、只经它解析出来的
  任务单 / 料单 / 合同进了某一单的，「所属订单」写那一单，不写「未归属」——同一份文件在
  那一单的文件夹里列着、那一格却说它哪一单都不属于，是自己打自己的脸。按单号收窄时只写
  收窄的那几单（它就是经这几单被列出来的）；没收窄时写所有够得着它的单。五路一路都够不着
  的才空着（界面写「未归属」）。「在这一单里」与「写哪一单」共用 `_FILE_REFS` 一份清单。
- **单据类型码一律翻成中文**（`doc_kind_zh`）：插件写进来的、我们没见过的码写「未知类型」，
  **不把英文码原样交出去**——表格、卡片、复制出来的字都从这一格取，翻不出时三处说同一句人话
  （CLAUDE.md 2026-09-11「翻不出就说人话、别显示原码」）。不改表结构（`erpf_app` 没有 ALTER）。
- **文件名的取法只此一份**：`bll/ai/tools.name_of`（归档名 → 原始路径名 → 云端对象键最后一截），
  取不出写「未提供」（2026-10-04 第五波 W21：原先这里自己按「原始路径名 → 归档名」再写一份）。
- 预览分类按后缀名查 config/app.yaml 的 `workbench.preview`（铁律 4）。
- `order` = 订单号框**精确**等于某一单 order_no 的那一单（2026-10-23 起只认订单号）；没有就是 None，**不编**（铁律 3）。
- 旧签名 `build_overview(conn, customer_name, order_id=...)` 保留为兼容入口（内部转成条件对象）。
- **知识库原件业务那一边看不见**（2026-11-08，`KB_ORIGINAL_KIND` / `is_kb_original` / `kb_original_ids`）：
  拖进「公司知识」「行业通识」的原件也是 `files` 的一行（不挂单、不带客户），资源页、收件箱、Ctrl+K、底栏一处都不列
  （`_NOT_CUSTOMER_DOC_KINDS`，`_files_where` 连带上产物时也排除）；按编号读的闸 `hidden_file_ids` 对它另有四条
  （外协、看不到知识库、岗位两段都没有、没有一页他看得见的知识页引用它），`hidden_file_said` 按原因说。
- **少往返共库（2026-10-04 卡顿与瘦身）**：资源页每次刷新都在界面线程上调这里，共库一次往返
  40～60 毫秒。文件只取用得着的那几列（`_FILE_COLS`，不再拉 parsed_json）；订单概况那几个数一句取齐
  （第五波起是七个：文件多了一格 outputs）；同一份条件的订单行可以由调用方交进来；
  客户名册可以把这一趟已经取过的 `customer_choices` 交给 `customer_name_index`。缺省全是老行为。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from bll import clock
from bll.config import load_app_config
from bll.store.order_filter import LedgerFilter, build_task_sheet_where

DEFAULT_FILE_LIMIT = 500

_DEFAULT_PREVIEW: dict[str, tuple[str, ...]] = {
    "pdf": ("pdf",),
    "image": ("png", "jpg", "jpeg", "bmp", "gif", "webp"),
    "cad": ("dwg", "dxf"),
    "excel": ("xls", "xlsx"),
    "docx": ("docx",),
}

#: 不算「客户资料」的 doc_kind：交付物与台账导出
#: 这些是**我们自己导出来的**产物，不是客户给的资料——客户台账不列它们。
#: 新增一种导出时记得加进来（2026-09-15 补 drawing_sheets 时踩到：不加的话
#: 自己导的图纸文字清单会出现在「客户资料」里，看着像客户传来的件）。
#: **全仓只此一份**（2026-10-04 第五波 W21）：底栏的文件数（`stores.order_stats_text`）与 Ctrl+K 的
#: 文件组（`bll/search/quick.py`）原先各抄一份，前者一直只排除 export——台账、图纸清单、转格式产物
#: 都被数成了「客户来的单据」。
#: 2026-10-19 多一种 `contract_final`（已制合同，见 `FINAL_CONTRACT_KIND`）：员工开好、放进订单文件夹专门那一格的
#: 成品合同。它是厂里自己出的，不是客户给的资料——不进「文件」页签、不进 AI 收件箱的取证与读文件（读了会把
#: 自己开的合同当成客户提供的信息）、不进 Ctrl+K 的文件组与底栏的文件数；只在文件夹「已制合同」页签里列。
#: 2026-11-08 多一种 `kb_original`（知识库原件，见 `KB_ORIGINAL_KIND`）：哪一单都不是、哪个客户都不是，业务那一边
#: 一处都不列（资源页、收件箱、Ctrl+K、底栏）；`_files_where` 连「带上产物」「明说排除哪几种」时也照样排除它。
#: 加了它之后 `order_file_marks` 一句 SQL 带 5×(190+6)=980 个参数，还在老 SQLite 的 999 以内。
KB_ORIGINAL_KIND = "kb_original"
#: 外协资料（2026-12-07 用户第 8 条，见 `bll/store/outsource_tab.py`）：直接放进订单文件夹「外协」页签的文件——发给外协看的图纸、
#: 外协单这些。同已制合同那样不是客户给的资料：审单、核对、收件箱、Ctrl+K 都不碰，也不在「文件」页签里列（`FOLDER_SKIP_KINDS`）。
#: 加了它之后 `order_file_marks` 一句 SQL 带 5×(190+7)=985 个参数，还在老 SQLite 的 999 以内。
OUTSOURCE_FILE_KIND = "outsource_file"
_NOT_CUSTOMER_DOC_KINDS = ("export", "ledger", "drawing_sheets", "converted", "contract_final",
                           KB_ORIGINAL_KIND, OUTSOURCE_FILE_KIND)

#: 已制合同的单据类型码（2026-10-19 用户：「专门设计一个放已经制好的合同的地方」）。放进去的那一刻收件箱卡片写
#: 「完单」（`bll/inbox/service.LEVEL_DONE`）；每天后台拿它和按现有规则转出来的那一份逐格对照、总结规则
#: （`bll/rules/contract_learn.py`）。判「这一单有没有已制合同」一律按这个码，不按文件名。
FINAL_CONTRACT_KIND = "contract_final"

#: 文件夹「文件」页签列什么（2026-11-21 用户：「存进云文件夹」之后要在文件夹里看得到这份文件）：本系统出的产物照列
#: （整理页转出来的、台账、图纸文字清单），只把已制合同留给专门那一页签——它不进「文件」页签是 2026-10-19 的口径，没动。
FOLDER_SKIP_KINDS = (FINAL_CONTRACT_KIND, OUTSOURCE_FILE_KIND)

#: 核对页「从这一单的文件里选」那扇窗不列的：只有导出文书与台账（它 2026-09-11 立的口径「不含导出产物与台账」，
#: f460897 的 SQL 也只排除这两样）。转格式产物与图纸文字清单照列——是人从客户单据转出来、存进本单的，
#: 核对时正可能要拿它比；2026-10-04 第五波第一版连它们一起不列，等于拿掉一样原有的能力，复核改回来。
CHECK_PICKER_SKIPS = ("export", "ledger")

DOC_KIND_ZH = {
    "contract": "合同", "material_list": "料单", "task_sheet": "任务单",
    # 底单（2026-09-11 用户第 4 条）：厂里留存的那一联原始单据——分单是按它拆的
    # （见 bll/check/rules.py「同底单号所有分单」），既不是客户料单也不是生产任务单，
    # 此前只能标「未分类」。关键词表在 config/sources.yaml 的 doc_kinds（铁律 4）。
    "base_sheet": "底单",
    "drawing": "图纸", "quote": "报价", "export": "导出产物", "ledger": "台账导出",
    # 图纸文字清单（2026-09-15）：单列一种码而不是混进 export——交付阶段的完成判定
    # 数的就是 export，导一份清单就会把交付判成 done。
    "drawing_sheets": "图纸文字清单",
    # 格式页「提取文字 / 整理成 Excel」的产物（2026-09-16）：同上，单列一种码不混进 export
    "converted": "转格式产物",
    # 已制合同（2026-10-19）：员工开好的成品合同，放在订单文件夹「已制合同」页签里；见 FINAL_CONTRACT_KIND
    "contract_final": "已制合同",
    # 外协资料（2026-12-07）：直接放进订单文件夹「外协」页签的文件；见 OUTSOURCE_FILE_KIND
    "outsource_file": "外协资料",
    # 客户加工标准（2026-10-25）：客户自带的技术要求 / 验收标准，收件箱逐条对国标（`bll/inbox/standards`）
    "customer_standard": "客户加工标准",
    # 知识库原件（2026-11-08，见 KB_ORIGINAL_KIND）：只登记在这里给更改记录、确认卡这类按码翻中文的地方用——
    # 业务那一边列不出它，也**不在 EDITABLE_DOC_KINDS 里**（`stores.set_doc_kind` 两个方向都拒）
    "kb_original": "知识库原件",
    "customer_list": "客户资料表",
    # 下面两个不是 ERPF 写的：插件 erp-assistant 直接往共库 erpf_files 里写的 doc_kind
    # （2026-09-11 实查共库，12 行；全仓搜 customer_source 零命中）。没有这两行的话
    # 「单据类型」那一列原样显示英文码 customer_source / other，违反铁律 6。
    # 只做**显示**翻译，不替它改判语义——这批件具体是底单还是料单，由人在「改单据类型」里定。
    "customer_source": "客户来件", "other": "其他",
    "unknown": "未分类", "": "未分类",
    # 五局订单包（2026-12，zr 接单侧；bll/sources/importer._wl_kind_of 判、_import_wl_doc 写）：
    # 表头与提料单只由程序判档写码，不进 EDITABLE_DOC_KINDS（人不用改）
    "procure_plan": "批次采购计划表", "glass_takeoff": "玻璃提料单",
}
#: 单据类型码不在 DOC_KIND_ZH 里时的说法（2026-09-24）。与 AI 工具 order_files / recent_files
#: 对同一份文件的说法一字不差（bll/ai/tools.py、file_tools.py 写的就是「未知类型」）：人在资源页
#: 看到的与问 AI 听到的是同一句话。**不用「其他」**——那是已知码 `other` 的译名，插件明确标成
#: 「其他」的件与我们根本认不出的码会被说成一回事。
UNKNOWN_DOC_KIND_ZH = "未知类型"
#: 「改单据类型」能改成的那几种（导出产物 / 台账导出 / 转格式产物是系统自己写的，不给人改）。
#: 资源页那扇选单与 AI 的 file_set_kind 共用这一份（2026-10-14 从 activity/orders_activity 挪来）。
#: 「已制合同」也在里面（2026-10-19）：员工先把成品合同当「合同」导进了文件夹的，右键改成它就挪进专门那一格。
EDITABLE_DOC_KINDS = ("contract", "material_list", "task_sheet", "base_sheet",
                      "drawing", "quote", "contract_final", "customer_standard", "unknown")


def doc_kind_zh(code) -> str:
    """单据类型码 → 中文。空码是「未分类」；翻不出（插件新写进来的码）是「未知类型」，
    **绝不返回英文码本身**（2026-09-24 以前是 `DOC_KIND_ZH.get(code, code)`：卡片那边另写了一道
    判断改成「其他」，表格与复制出来的字却原样是英文码——同一份文件三处说两样话）。"""
    key = str(code or "").strip()
    zh = DOC_KIND_ZH.get(key)
    return zh if zh else UNKNOWN_DOC_KIND_ZH


def _cell(row, key: str):
    """一行（dict / sqlite3.Row / dbapi.Row / 带属性的对象）里某一格的值；没有这一格回 None。"""
    if row is None:
        return None
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return getattr(row, key, None)


def is_kb_original(row) -> bool:
    """这一行 `files` 是不是知识库原件（2026-11-08）。**判据只此一处**：按 `doc_kind` 认，与 SQL 那边
    `doc_kind = 'kb_original'` 逐字一样（不 strip、不折大小写）。还停在 1.13.0 的 Win7 改过单据类型的那一行
    从此按业务文件看待——知识库那一边核对原件时也不再认它（计划第二节第 6 条）。"""
    return str(_cell(row, "doc_kind") or "") == KB_ORIGINAL_KIND


#: 一句 `IN (…)` 里最多带几个文件编号（老 SQLite 一句最多 999 个参数，后面还要拼别的条件）
_KB_CHUNK = 800


def kb_original_ids(conn: sqlite3.Connection, ids) -> set[int]:
    """这几份里哪几份是知识库原件（2026-11-08）。一批一条 `IN (…)` 查询；空的、认不出的编号不查。"""
    picked: set[int] = set()
    for i in ids or ():
        try:
            picked.add(int(i))
        except (TypeError, ValueError):
            continue
    wanted = sorted(picked)
    found: set[int] = set()
    for start in range(0, len(wanted), _KB_CHUNK):
        chunk = wanted[start:start + _KB_CHUNK]
        holes = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT id FROM files WHERE id IN ({holes}) AND doc_kind = ?",
                              (*chunk, KB_ORIGINAL_KIND)):
            found.add(int(_cell(r, "id")))
    return found


PREVIEW_ZH = {
    "pdf": "应用内预览", "image": "应用内预览", "cad": "用 CAD 打开",
    "excel": "Excel 编辑页", "docx": "文字预览", "other": "系统程序打开",
}


# ---------------------------------------------------------------- 配置

def _workbench_cfg() -> dict:
    try:
        cfg = load_app_config().get("workbench")
    except Exception:  # noqa: BLE001 - 配置坏了用缺省，不让页面瘫掉
        cfg = None
    return cfg if isinstance(cfg, dict) else {}


def _int_cfg(key: str, default: int) -> int:
    value = _workbench_cfg().get(key)
    try:
        return max(1, int(value)) if value is not None else default
    except (TypeError, ValueError):
        return default


def file_limit() -> int:
    return _int_cfg("file_limit", DEFAULT_FILE_LIMIT)


def preview_table() -> dict[str, tuple[str, ...]]:
    """预览分类 → 扩展名集合（小写、不带点）。配置缺失回落缺省。"""
    raw = _workbench_cfg().get("preview")
    if not isinstance(raw, dict) or not raw:
        return dict(_DEFAULT_PREVIEW)
    out: dict[str, tuple[str, ...]] = {}
    for kind, exts in raw.items():
        if isinstance(exts, (list, tuple)):
            cleaned = tuple(str(e).strip().lower().lstrip(".") for e in exts
                            if str(e).strip())
            if cleaned:
                out[str(kind)] = cleaned
    return out or dict(_DEFAULT_PREVIEW)


def preview_kind(name: str, table: dict[str, tuple[str, ...]] | None = None) -> str:
    """pdf / image / cad / excel / docx / other。

    `table` 是调用方已经读好的 `preview_table()`（2026-10-04 卡顿与瘦身）：`_files` 一次列几百份，
    原先逐行各读一遍 app.yaml；现在每次列文件读一遍、逐行共用，配置仍是「每次使用现读」（铁律 4）。"""
    suffix = Path(str(name or "")).suffix.lower().lstrip(".")
    if not suffix:
        return "other"
    for kind, exts in (table if table is not None else preview_table()).items():
        if suffix in exts:
            return kind
    return "other"


def size_text(size) -> str:
    """字节数 → 「1.2 MB」；缺值显示「未提供」（铁律 3）。"""
    if size is None:
        return "未提供"
    try:
        n = int(size)
    except (TypeError, ValueError):
        return "未提供"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


# ---------------------------------------------------------------- 客户名

def _customer_variants(conn: sqlite3.Connection) -> list[tuple[str, set[str]]]:
    """customers 档案：[(标准名, {标准名, 简称, 别名…})]。"""
    out: list[tuple[str, set[str]]] = []
    for row in conn.execute("SELECT name, short_name, aliases_json FROM customers"):
        try:
            aliases = json.loads(row["aliases_json"] or "[]")
        except (TypeError, ValueError):
            aliases = []
        variants = {str(row["name"] or ""), str(row["short_name"] or ""),
                    *(str(a) for a in (aliases if isinstance(aliases, list) else []))}
        variants.discard("")
        out.append((str(row["name"] or ""), variants))
    return out


def match_names(conn: sqlite3.Connection, name: str) -> list[str]:
    """一个客户的所有写法：标准名 + 简称 + 别名。传空返回空表（= 全部）。

    **只认精确相等**（标准名 / 简称 / 别名之一等于 name），不做「包含匹配」回落——
    用在这里，「玻璃公司A」会把「玻璃公司AB」的档案与订单并进来。
    """
    name = (name or "").strip()
    if not name:
        return []
    names = {name}
    for _std, variants in _customer_variants(conn):
        if name in variants:
            names |= variants
            break
    others = sorted(n for n in names if n and n.strip() and n != name)
    return [name, *others]          # 用户填的那个名字排第一（筛选描述用它）


def resolve_customer(conn: sqlite3.Connection, text: str) -> list[str]:
    """检索栏客户文本的**精确命中**判定：命中返回名单（含别名），没命中返回空表。

    命中 = 等于某档案的标准名 / 简称 / 别名，或等于订单 / 任务单 / 文件 / 沟通记录里
    出现过的客户名（没建档的客户也能精确选中）。
    """
    text = (text or "").strip()
    if not text:
        return []
    names = match_names(conn, text)
    if len(names) > 1:
        return names
    for table in ("customers", "orders", "task_sheets", "files", "chat_messages"):
        column = "name" if table == "customers" else "customer"
        if conn.execute(f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1", (text,)).fetchone():
            return names
    return []


def customer_choices(conn: sqlite3.Connection) -> list[str]:
    """客户名册：档案 + 订单 + 任务单 + 文件 + 沟通记录里出现过的客户名并集（补全器用）。"""
    rows = conn.execute(
        "SELECT name AS n FROM customers WHERE TRIM(name) <> ''"
        " UNION SELECT DISTINCT customer FROM orders WHERE TRIM(customer) <> ''"
        " UNION SELECT DISTINCT customer FROM task_sheets WHERE TRIM(customer) <> ''"
        " UNION SELECT DISTINCT customer FROM files WHERE TRIM(customer) <> ''"
        " UNION SELECT DISTINCT customer FROM chat_messages WHERE TRIM(customer) <> ''"
        " ORDER BY 1")
    return [str(r[0]) for r in rows]


def customer_name_index(conn: sqlite3.Connection, choices: list[str] | None = None) -> dict[str, str]:
    """每种写法 → 标准名。档案里的简称 / 别名折到标准名**优先**（任务单里也常写别名，
    不能让它把别名映射成自己）；名册里其余的名字指向自己。

    `choices` 是调用方这一趟已经取过的 `customer_choices(conn)`（2026-10-04 卡顿与瘦身：资源页
    每次刷新原先把那条五表 UNION 跑两遍）；不给就自己取一遍，老调用方不变。"""
    index: dict[str, str] = {}
    for std, variants in _customer_variants(conn):
        for v in variants:
            index.setdefault(v, std)
    for name in (customer_choices(conn) if choices is None else choices):
        index.setdefault(name, name)
    return index


def _in_clause(column: str, names) -> tuple[str, list]:
    names = list(names or [])
    if not names:
        return "", []
    return f"{column} IN ({','.join('?' * len(names))})", names


# ---------------------------------------------------------------- 各段

def _customer_card(conn: sqlite3.Connection, name: str, names) -> dict:
    if not name:
        return {"id": None, "name": "全部客户", "short_name": "", "aliases": [],
                "note": "", "found": False, "all": True}
    clause, params = _in_clause("name", names)
    row = conn.execute(
        f"SELECT id, name, short_name, aliases_json, note, crm_customer_id FROM customers"
        f" WHERE {clause} ORDER BY id LIMIT 1", params).fetchone() if clause else None
    if row is None:
        return {"id": None, "name": name, "short_name": "", "aliases": [],
                "note": "", "found": False, "all": False}
    try:
        aliases = json.loads(row["aliases_json"] or "[]")
    except (TypeError, ValueError):
        aliases = []
    return {"id": int(row["id"]), "name": row["name"], "short_name": row["short_name"] or "",
            "aliases": [str(a) for a in aliases] if isinstance(aliases, list) else [],
            "note": row["note"] or "", "found": True, "all": False,
            "crm_customer_id": row["crm_customer_id"]}


def _customer_conds(f: LedgerFilter, table: str) -> tuple[list[str], list]:
    """客户维度在某张表上的条件（精确名单优先，其次包含匹配）。"""
    conds: list[str] = []
    params: list = []
    if f.customer_names:
        clause, p = _in_clause("customer", f.customer_names)
        conds.append(clause)
        params += p
    elif f.customer:
        conds.append("customer LIKE ?")
        params.append(f"%{f.customer}%")
    return conds, params


def order_summary(conn: sqlite3.Connection, order_id: int) -> dict:
    """订单概况页签（2026-09-07 用户第 6 条）：一单名下各类单据的数量。缺值为 0，不编。

    文件那三格照 `order_file_rows` 那一份判据数（2026-10-04 第五波 W21，五路并集）：
    - `files` = 资源页这一单文件夹里列的那几份（不含本系统出的产物）——资源页概况的「客户资料文件」；
    - `exports` = 其中**导出文书**（doc_kind 是 export）——资源页概况的「导出的订单文书」。
      **只数 export**（2026-10-04 复核）：第一版把台账、图纸文字清单、转格式产物也算进这一格，
      资源页那句「导出的订单文书：N 份」就把转出来的 txt 与图纸清单说成了订单文书；
    - `outputs` = 本系统出的四种产物都算（导出文书、台账、图纸文字清单、转格式产物）。
    `files + outputs` 就是 AI 工具 order_files 列出来的份数——get_order 叫模型「用 order_files 列出这 N 份」，
    两处数不一样，模型就会对着少了几份的清单说「找不到」。原先两格只认 files.order_id、只排除 export：
    经任务单才挂上这一单的 PDF 不算、台账与转格式产物却算成「客户资料文件」。
    """
    oid = int(order_id)
    # 几个数一句 SQL 取齐（2026-10-04 卡顿与瘦身：原先六条各一次往返共库，每进一次文件夹就是六次）。
    # 标量子查询在 SQLite 与 MySQL 上写法一致；文件三格的 WHERE 就是 `order_file_rows` 用的那一份。
    f = LedgerFilter(order_ids=(oid,))
    mine_conds, mine_params = _files_where(f)
    every_conds, every_params = _files_where(f, include_outputs=True)
    parts = [f"({sql}) AS {key}" for key, sql in _SUMMARY_COUNTS]
    parts.append(f"(SELECT COUNT(*) FROM files WHERE {' AND '.join(mine_conds)}) AS files")
    parts.append(f"(SELECT COUNT(*) FROM files WHERE {' AND '.join(every_conds)}) AS every_file")
    parts.append(f"(SELECT COUNT(*) FROM files WHERE {' AND '.join(every_conds)} AND doc_kind = ?)"
                 " AS export_file")
    params = ([oid] * len(_SUMMARY_COUNTS) + mine_params + every_params
              + every_params + ["export"])
    row = conn.execute("SELECT " + ", ".join(parts), params).fetchone()
    files = int(row["files"] or 0)
    return {
        "task_sheets": int(row["task_sheets"] or 0),
        "material_lists": int(row["material_lists"] or 0),
        "contracts": int(row["contracts"] or 0),
        "files": files,
        "quotes": int(row["quotes"] or 0),
        "exports": int(row["export_file"] or 0),
        "outputs": max(0, int(row["every_file"] or 0) - files),
    }


#: 订单概况里直接按 `order_id = ?` 数的那四个数：(键, 数它的那条子查询)。
#: 文件那三格不在这里——它们照 `_files_where` 的五路并集数（见 `order_summary`）。
_SUMMARY_COUNTS: tuple[tuple[str, str], ...] = (
    ("task_sheets", "SELECT COUNT(*) FROM task_sheets WHERE order_id = ?"),
    ("material_lists", "SELECT COUNT(*) FROM material_lists WHERE order_id = ?"),
    ("contracts", "SELECT COUNT(*) FROM contracts WHERE order_id = ?"),
    ("quotes", "SELECT COUNT(*) FROM quotes WHERE order_id = ?"),
)


def list_orders(conn: sqlite3.Connection, f: LedgerFilter) -> list[dict]:
    """按检索条件列订单——订单页签主表用（2026-09-07「订单为主、任务单为详情」）。

    与 build_overview 里的 orders 是同一条 SQL。单独暴露是为了让接单页在「单号框已精确锁定
    当前单」时，用去掉单号条件的过滤再取一次：否则一点某行，列表就缩成那一单，用户看不到全部订单。
    """
    return _orders(conn, f)


#: 订单的「有效日期」：下单日期；ERP 镜像来的 340 单下单日期是空的，按进入本系统的时间兜底
#: （2026-09-07 用户第 7 条拍板）。SUBSTR / COALESCE / NULLIF 在 SQLite 与 MySQL 里写法一致。
_ORDER_DATE_EXPR = "COALESCE(NULLIF(order_date, ''), SUBSTR(created_at, 1, 10))"


def _orders(conn: sqlite3.Connection, f: LedgerFilter) -> list[dict]:
    conds, params = _customer_conds(f, "orders")
    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20，bll/auth/limits.py；判据 2026-10-24 改成 `visible_sql`）：
    # 别的状态的单一律不列。那一截是常量、不带参数
    from bll.auth import limits

    # 2026-11-01 起还有文件夹范围（和谁相关）：两样都在 `orders_where` 里
    cond = limits.orders_where()
    if cond:
        conds.append(cond)
    if f.order_ids is not None:
        if f.order_ids:
            conds.append(f"id IN ({','.join('?' * len(f.order_ids))})")
            params += list(f.order_ids)
        else:
            conds.append("0 = 1")
    # 业务员 / 等级 / 项目名称也筛订单（2026-10-12：业务员换成下拉之后才发现，这几格原先只筛文件与
    # 任务单计数，选了业务员订单文件夹一单都不少）：留下名下有对得上的任务单的单；项目名称另认订单自己那一格。
    # 「任务单号」那一格 2026-10-23 随只用订单号删了
    sheet = {k: getattr(f, k) for k in ("salesman", "quality_grade") if str(getattr(f, k) or "").strip()}
    if sheet:
        swhere, sparams = build_task_sheet_where(**sheet)
        conds.append(f"id IN (SELECT order_id FROM task_sheets {swhere} AND order_id IS NOT NULL)")
        params += sparams
    project = str(f.project_name or "").strip()
    if project:
        conds.append("(project_name LIKE ? OR id IN (SELECT order_id FROM task_sheets"
                     " WHERE project_name LIKE ? AND order_id IS NOT NULL))")
        params += [f"%{project}%", f"%{project}%"]
    # 日期范围也筛订单（此前只筛任务单；resolve_filters 已把格式校验过）
    for value, op in ((f.date_from, ">="), (f.date_to, "<=")):
        v = str(value or "").strip()
        if v:
            conds.append(f"{_ORDER_DATE_EXPR} {op} ?")
            params.append(v)
    where = f" WHERE {' AND '.join(conds)}" if conds else ""
    # 不公开的文件夹（2026-12-08，`order_private.py`）：同一句里带出主人（列得出来的只会是自己的那几单），卡片、表格、
    # 文件夹那一行标「不公开」。标量子查询、不多一次往返（进文件夹的往返预算，`tests/test_folder_entry_budget.py`）；
    # 那个键是常量（`order_private.FORM_KEY`），不走参数（这句已经排好了参数列表）
    from bll.store.order_private import FORM_KEY as _PRIVATE_KEY

    rows = [dict(r) for r in conn.execute(
        "SELECT id, order_no, customer, project_name, status, order_date,"
        " delivery_date, created_at, updated_at, source,"
        f" (SELECT title FROM form_drafts WHERE form_key = '{_PRIVATE_KEY}' AND order_id = orders.id) AS private_owner"
        f" FROM orders{where}"
        " ORDER BY updated_at DESC, id DESC", params)]
    for r in rows:
        if not str(r.get("private_owner") or "").strip():
            r.pop("private_owner", None)
    # 一份合同分几单录进 ERP 的文件夹多记的几个 JX 号（2026-12-07 第 2 条）：卡片、表格、概况都摆（`card_text.order_no_text`）
    from bll.store.order_ops import extra_nos_by_order

    extras = extra_nos_by_order(conn, [r["id"] for r in rows]) if rows else {}
    for r in rows:
        if extras.get(int(r["id"])):
            r["order_nos_extra"] = extras[int(r["id"])]
    return rows


#: 一份文件除了自己的 files.order_id，还会经「由它解析出来的单据」挂到某一单上——这四处
#: 引用加上 files.order_id，就是「这份文件归哪一单」的五路并集。
#: 按单号列文件用它取「在这一单里」，「所属订单」那一格用它查「经哪一单被列出来」（2026-09-24）。
#: 两处**共用这一份清单**：本仓反复吃过「两处各写一份判据，修了一处另一处还错着」的亏——
#: 列的时候经任务单进了这一单、写的时候却说它哪一单都不属于，就是这么来的。
#: 将来多一种单据引用文件，只加这里一行。
_FILE_REFS: tuple[tuple[str, str], ...] = (
    ("task_sheets", "file_id"),
    ("material_lists", "file_id"),
    ("contracts", "file_id"),
    ("contracts", "scan_file_id"),
)


def visible_files_cond(alias: str = "") -> tuple[str, list]:
    """订单文件夹有看不见的账号（只看标过「信息收集完全」的，2026-10-20；有文件夹范围的，2026-11-01；`bll/auth/limits.py`）：
    一份文件要经五路并集（`_FILE_REFS` + files.order_id）挂在一个**他看得见**的单上才列；没归到任何文件夹的、
    只挂在他看不见的单上的都不列。没有限制时回 `("", [])`。`alias` = 查询里 files 表的别名（空 = 直接写列名，拼进
    `FROM files` 的查询）。看得见的那一截是 `limits.orders_where` 的常量（不带参数），参数列表恒为空、留着是为调用方的形状不变。"""
    from bll.auth import limits

    if not limits.filtering():
        return "", []
    # 判据只在 `limits.files_where` 一处（2026-11-02 起外协人员只看发给自己的那几份，别的有限制的人照五路并集）
    return limits.files_where(alias), []


def hidden_file_ids(conn: sqlite3.Connection, ids, rows=None, *, kb_vouched=None) -> set[int]:
    """这几份文件里，只看标过「信息收集完全」的文件夹的账号**看不见**的那几份（2026-10-20）：挂在至少一单上（五路并集）、
    而挂着的单没有一单是已确认的。**没挂任何单的不算看不见**——那是他自己刚放进对话、还没归档的文件，
    按编号读它（AI 的 read_file 这一族）不拦；列表（资源页「所有文件」、Ctrl+K、AI 找文件）照 `visible_files_cond` 只列已确认的。
    没有这条限制时恒为空集。

    **外协人员例外**（2026-11-04 安全评估 B1）：他不能导入、也没有明言AI，压根不会有「自己刚放进对话的」文件——
    没发给他的一律看不见，没挂任何单的也算。原先照上面那条放行，外协在网页上按编号一份份枚举
    `/api/files/{n}/content` 就能读到别人放进对话的附件、还没归档的合同与报价原件。

    **知识库原件**（2026-11-08，`is_kb_original`）在「没有限制就返回空」**之前**先判，四条有一条就看不见：
    外协人员；看不到公司知识库（`limits.can_view_kb`）；岗位「公司知识」「行业通识」两段都用不了；
    **没有一页他看得见的知识页引用它**——公司共享的页或他自己的个人页，而且那一页所在的页签他的岗位用得了
    （行业通识 = 参考资料 + 单据写「行业通识」，要 `kb.industry`；别的页要 `kb.pages`）。
    `knowledge_pages` 那张表还没建时只看前三条（判不出引用关系，不替它把原件全藏起来）。
    `rows`：调用方手上已有的这几行（带 `id` 与 `doc_kind`）；交了而里面一份原件都没有，就不为原件多查一次库。
    `kb_vouched`（2026-11-08 终审）：调用方**担保**这几份原件各有一页他看得见的知识页引用着（知识库页签刷新时交它列着的页
    挂着的原件，`originals.describe(pages_visible=True)`）——第四条就不再查库（刷新至多三趟往返）；前三条照判。"""
    from bll.auth import limits

    ids = sorted({int(i) for i in ids or [] if i is not None})
    if not ids:
        return set()
    hidden: set[int] = _hidden_kb(conn, ids, rows, kb_vouched)
    seen, seen_params = visible_files_cond()
    if not seen:
        return hidden
    if limits.is_outsourcer():
        attached = "1 = 1"
    else:
        attached = " OR ".join(["order_id IS NOT NULL"] + [
            f"id IN (SELECT {col} FROM {table} WHERE {col} IS NOT NULL AND order_id IS NOT NULL)"
            for table, col in _FILE_REFS])
    for start in range(0, len(ids), _REACH_CHUNK):
        chunk = ids[start:start + _REACH_CHUNK]
        holes = ",".join("?" * len(chunk))
        hits = conn.execute(
            f"SELECT id FROM files WHERE id IN ({holes}) AND ({attached}) AND NOT {seen}",
            (*chunk, *seen_params)).fetchall()
        hidden.update(int(r["id"] if hasattr(r, "keys") else r[0]) for r in hits)
    return hidden


#: 知识库原件看得到知识库、只是没有一页他看得见的知识页引用它时说的那句（2026-11-08，结果，不指路）
KB_ORIGINAL_HIDDEN_SAID = "这份原件不在你能看的知识页里"


def hidden_file_said(conn=None, fid=None) -> str:
    """「这份文件在你看不到的订单文件夹里（…）」：括号里同 `limits.hidden_tail` 照实际有的几样说。

    给了 `conn` 与 `fid`、那一份又是**知识库原件**（2026-11-08）时按原因说：外协、看不到公司知识库、岗位两段都用不了的
    说「这个账号看不到公司知识库」；看得到知识库、只是没有一页他看得见的页引用它的说 `KB_ORIGINAL_HIDDEN_SAID`。
    两个参数都可以不给（照旧那一句；`tests/test_outsource_shares.py` 就是不带参数调的）。判不出时照旧那一句，永不抛。"""
    from bll.auth import limits

    if conn is not None and fid is not None:
        said = _kb_hidden_said(conn, fid)
        if said:
            return said
    tail = limits.hidden_tail()
    why = tail[len("不在你能看的范围里"):]
    return "这份文件在你看不到的订单文件夹里" + why


# ---------------------------------------------------------------- 知识库原件看不看得见（2026-11-08）

def _has_cell(row, key: str) -> bool:
    keys = getattr(row, "keys", None)
    if callable(keys):
        try:
            return key in keys()
        except Exception:  # noqa: BLE001 - 行的样子认不出就当没有这一格（照查库那条路走）
            return False
    return hasattr(row, key)


def _kb_among(conn: sqlite3.Connection, ids: list[int], rows) -> set[int]:
    """这几份里的知识库原件。调用方交了行（带 id 与 doc_kind）的就照行判，没交到的才查库——
    交的行里一份原件都没有、又全交到了，就一条查询都不多跑。"""
    want = set(ids)
    known: dict[int, object] = {}
    for r in rows or ():
        rid = _cell(r, "id")
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            continue
        if rid in want and _has_cell(r, "doc_kind"):
            known[rid] = r
    kb = {rid for rid, r in known.items() if is_kb_original(r)}
    rest = [i for i in ids if i not in known]
    if rest:
        kb |= kb_original_ids(conn, rest)
    return kb


def _kb_closed() -> bool:
    """这个人根本看不到知识库原件：外协人员、看不到公司知识库、岗位「公司知识」「行业通识」两段都用不了。"""
    from bll.auth import features, limits

    if limits.is_outsourcer() or not limits.can_view_kb():
        return True
    return not (features.allowed("kb.pages") or features.allowed("kb.industry"))


def _kb_seen_via_pages(conn: sqlite3.Connection, kb_ids) -> set[int] | None:
    """这几份原件里，至少有一页**他看得见**的知识页引用着的那几份（`knowledge_pages.file_id`）。
    看得见 = 公司共享的页或他自己的个人页，不是规则 / 用户记忆 / 规则样本（那几类不在这两个页签里），
    而且那一页的页签他的岗位用得了（行业通识要 `kb.industry`，别的页要 `kb.pages`）。
    `knowledge_pages` 那张表还没建交 None（调用方只看前三条）；没有那张表的权限当一页都看不见（藏起来）；
    别的库错照抛（同这个模块别的查询）。"""
    from bll.auth import features
    from bll.knowledge import store as kstore
    from bll.knowledge.model import INDUSTRY_DOC_KIND, MEMORY_KIND, REFERENCE, RULE_KIND, SAMPLE_KIND
    from bll.knowledge.sources import current_owner_name

    pages_ok = features.allowed("kb.pages")
    industry_ok = features.allowed("kb.industry")
    if not (pages_ok or industry_ok):
        return set()
    industry = "(kind = ? AND TRIM(doc_kind) = ?)"
    if pages_ok and industry_ok:
        tab, tab_params = "", []
    elif pages_ok:
        tab, tab_params = f" AND NOT {industry}", [REFERENCE, INDUSTRY_DOC_KIND]
    else:
        tab, tab_params = f" AND {industry}", [REFERENCE, INDUSTRY_DOC_KIND]
    me = current_owner_name()
    ids = sorted({int(i) for i in kb_ids})
    seen: set[int] = set()
    for start in range(0, len(ids), _KB_CHUNK):
        chunk = ids[start:start + _KB_CHUNK]
        holes = ",".join("?" * len(chunk))
        sql = (f"SELECT DISTINCT file_id FROM knowledge_pages WHERE file_id IN ({holes})"
               " AND (owner = '' OR owner = ?) AND kind NOT IN (?, ?, ?)" + tab)
        try:
            hits = conn.execute(sql, (*chunk, me, RULE_KIND, MEMORY_KIND, SAMPLE_KIND, *tab_params)).fetchall()
        except Exception as exc:  # noqa: BLE001 - 只认「表没建」「没权限」两种，别的照抛
            if kstore.is_missing_table(exc):
                return None
            if kstore.is_denied(exc):
                import logging

                logging.getLogger(__name__).warning("知识库原件判不出引用（没有知识页那张表的权限），一律藏起来")
                return set()
            raise
        for r in hits:
            got = _cell(r, "file_id")
            if got is not None:
                seen.add(int(got))
    return seen


def _hidden_kb(conn: sqlite3.Connection, ids: list[int], rows, vouched=None) -> set[int]:
    """`hidden_file_ids` 里知识库原件那一半（见它的文件说明）。`vouched`：调用方担保「有一页他看得见的知识页引用着」的那几份
    （第四条不用再查）。"""
    kb = _kb_among(conn, ids, rows)
    if not kb:
        return set()
    if _kb_closed():
        return set(kb)
    rest = set(kb) - {int(i) for i in vouched or ()}
    if not rest:
        return set()
    seen = _kb_seen_via_pages(conn, rest)
    if seen is None:
        return set()
    return rest - seen


def _kb_hidden_said(conn: sqlite3.Connection, fid) -> str:
    """一份知识库原件看不见时按原因说的那一句；不是原件、或原件这一半放行了（那就是订单那一半藏的），回空串。"""
    from bll.auth import limits

    try:
        fid = int(fid)
        if not kb_original_ids(conn, [fid]):
            return ""
        if _kb_closed():
            return limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN]
        seen = _kb_seen_via_pages(conn, {fid})
        if seen is not None and fid not in seen:
            return KB_ORIGINAL_HIDDEN_SAID
    except Exception as exc:  # noqa: BLE001 - 说法判不出就照旧那一句，这一句永远不许抛
        import logging

        logging.getLogger(__name__).warning("判不出原件看不见的原因：%r", exc)
    return ""


def _files_where(f: LedgerFilter, *, include_outputs: bool = False,
                 skip_kinds: tuple[str, ...] | None = None) -> tuple[list[str], list]:
    """文件列表的 WHERE（条件 + 参数）。条件恒不为空（什么都不筛时是 `1 = 1`），调用方直接
    `' AND '.join` 拼进 WHERE。

    `include_outputs=True`：本系统出的产物（`_NOT_CUSTOMER_DOC_KINDS`）也算——只给
    `order_file_rows(include_outputs=True)` 与订单概况的 `exports` / `outputs` 两格用；资源页、收件箱、
    核对页那扇挑文件的窗都不带它（2026-10-04 第五波 W21）。
    `skip_kinds`：明说要排除哪几种（给了就只排除这几种，`include_outputs` 不再看）——只有核对页那扇窗用
    （`CHECK_PICKER_SKIPS`）。
    **知识库原件不论哪种都排除**（2026-11-08）：它哪一单的文件都不是，带上产物、明说排除哪几种都轮不到它。
    写成常量拼进去、不走参数（`KB_ORIGINAL_KIND` 是代码里的码、不带 `%`）：调用方拼参数的样子一个都不变。
    """
    conds: list[str] = []
    params: list = []
    kinds = tuple(skip_kinds) if skip_kinds is not None else (() if include_outputs else _NOT_CUSTOMER_DOC_KINDS)
    kinds = tuple(k for k in kinds if k != KB_ORIGINAL_KIND)       # 原件下面单独一条，这里不重复
    if kinds:
        not_kinds = ",".join("?" * len(kinds))
        conds.append(f"doc_kind NOT IN ({not_kinds})")
        params += list(kinds)
    conds.append(f"(doc_kind IS NULL OR doc_kind <> '{KB_ORIGINAL_KIND}')")

    if f.order_ids is not None:
        if f.order_ids:
            holes = ",".join("?" * len(f.order_ids))
            # 单号维度：文件自己挂在单号下，或它解析出的任务单 / 料单 / 合同挂在单号下
            parts = [f"order_id IN ({holes})"] + [
                f"id IN (SELECT {col} FROM {table} WHERE order_id IN ({holes}) AND {col} IS NOT NULL)"
                for table, col in _FILE_REFS]
            conds.append("(" + " OR ".join(parts) + ")")
            params += list(f.order_ids) * (1 + len(_FILE_REFS))
        else:
            conds.append("0 = 1")

    if f.customer_names:
        names = list(f.customer_names)
        holes = ",".join("?" * len(names))
        conds.append(
            f"(customer IN ({holes})"
            f" OR order_id IN (SELECT id FROM orders WHERE customer IN ({holes}))"
            f" OR id IN (SELECT file_id FROM task_sheets"
            f"           WHERE file_id IS NOT NULL AND customer IN ({holes})))")
        params += names * 3
    elif f.customer:
        like = f"%{f.customer}%"
        conds.append(
            "(customer LIKE ?"
            " OR order_id IN (SELECT id FROM orders WHERE customer LIKE ?)"
            " OR id IN (SELECT file_id FROM task_sheets WHERE file_id IS NOT NULL AND customer LIKE ?))")
        params += [like, like, like]

    if f.has_sheet_conds():
        sheet_where, sheet_params = f.sheet_only_where()
        conds.append(
            f"(id IN (SELECT file_id FROM task_sheets {sheet_where} AND file_id IS NOT NULL)"
            + (" OR order_id IN (SELECT id FROM orders WHERE project_name LIKE ?)" if f.project_name else "")
            + ")")
        params += sheet_params
        if f.project_name:
            params.append(f"%{f.project_name}%")

    # 文件的时间 = 登记时间（created_at 形如 2026-09-04 21:18:02）
    if f.date_from:
        conds.append("created_at >= ?")
        params.append(f.date_from)
    if f.date_to:
        conds.append("created_at <= ?")
        params.append(f.date_to + " 23:59:59")
    seen, seen_params = visible_files_cond()
    if seen:
        conds.append(seen)
        params += seen_params
    if not conds:
        # 连产物一起要、又什么都不筛：一个条件都没有，拼出来就是「WHERE 」——SQL 当场语法错
        # （2026-10-04 复核：现在没有调用方这么传，`order_file_rows` 与订单概况恒带单号；兜一句以防将来）
        conds.append("1 = 1")
    return conds, params


def _order_label_text(order_no, project_name) -> str:
    """文件所属那一单的显示名：「订单号 · 项目名」，缺哪样就不写哪样；两样都缺写「订单号：未提供」
    ——那一单是在的，空着的话界面会写成「未归属」，说它哪一单都不属于（2026-09-24）。"""
    text = " · ".join(str(x) for x in (order_no, project_name) if x)
    return text or "订单号：未提供"


#: 补查所属订单名时一次最多带几个 id（老 SQLite 一句 SQL 最多 999 个参数，Win7 那套 Python 3.8
#: 带的正是老版本；file_limit 可以在配置里调大）
_LABEL_CHUNK = 500
#: 查「经哪一单够得着」时一次最多带几个文件 id：一句 SQL 里四路各带一遍，四倍之后仍在 999 以内
_REACH_CHUNK = 240


def _reaching_orders(conn: sqlite3.Connection, file_ids, scope) -> dict[int, list[int]]:
    """自己没挂单号的那几份文件，经 `_FILE_REFS` 四路各被哪几单够着：`{文件 id: [订单 id…]}`。

    `scope` 不是 None 时只认这几单：按单号收窄时文件就是经这几单被列出来的，写成别的单
    会让人以为串了单。一个分块一句 SQL（四路 UNION ALL），**不逐行查**——资源页不按单号列文件时
    一次几百份，逐行查就是几百次往返共库（2026-09-24）。
    """
    found: dict[int, set] = {}
    ids = sorted({int(i) for i in file_ids})
    for start in range(0, len(ids), _REACH_CHUNK):
        chunk = ids[start:start + _REACH_CHUNK]
        holes = ",".join("?" * len(chunk))
        sql = " UNION ALL ".join(
            f"SELECT {col} AS fid, order_id AS oid FROM {table}"
            f" WHERE order_id IS NOT NULL AND {col} IN ({holes})"
            for table, col in _FILE_REFS)
        for hit in conn.execute(sql, chunk * len(_FILE_REFS)):
            oid = int(hit["oid"])
            if scope is None or oid in scope:
                found.setdefault(int(hit["fid"]), set()).add(oid)
    return {fid: sorted(oids) for fid, oids in found.items()}


def file_orders(conn: sqlite3.Connection, file_ids) -> dict[int, set[int]]:
    """这几份文件各在哪几单里（五路并集：files.order_id + `_FILE_REFS` 四路）：`{文件 id: {订单 id…}}`。
    一单都不在的文件不出现在结果里。整理页「放进云文件夹」（2026-11-02，`bll/formats/to_folder.py`）用它分
    「本来就在这个文件夹里 / 没在任何文件夹里 / 在别的文件夹里」——判「在不在一单里」与资源页列文件夹同一份清单。"""
    ids = sorted({int(i) for i in file_ids or () if i is not None})
    out: dict[int, set[int]] = {}
    for start in range(0, len(ids), _REACH_CHUNK):
        chunk = ids[start:start + _REACH_CHUNK]
        holes = ",".join("?" * len(chunk))
        for hit in conn.execute(f"SELECT id, order_id FROM files WHERE order_id IS NOT NULL AND id IN ({holes})",
                                chunk):
            out.setdefault(int(hit["id"]), set()).add(int(hit["order_id"]))
    for fid, oids in _reaching_orders(conn, ids, None).items():
        out.setdefault(int(fid), set()).update(int(o) for o in oids)
    return out


#: 按订单取文件时一次最多带几单：一句 SQL 里五路各带一遍（外加排除的那几种单据类型），
#: 五倍之后仍在老 SQLite 的 999 个参数以内
_MARK_CHUNK = 190

_MARK_COLS = "f.id AS id, f.sha256 AS sha256, f.created_at AS created_at, f.doc_kind AS doc_kind," \
             " f.kind AS kind, f.src_path AS src_path, f.oss_key AS oss_key"


def order_file_marks(conn: sqlite3.Connection, order_ids) -> dict[int, list[dict]]:
    """每一单**五路并集**下的文件（不含导出 / 台账这类不是客户资料的）：
    `{订单 id: [{"id", "sha256", "created_at", "doc_kind", "kind", "src_path", "oss_key"}…]}`，
    每单内按文件 id 升序、不重复。

    AI 收件箱（2026-09-28）算「这一单的文件变没变」的指纹、取证时列文件都走它——判据与资源页
    进文件夹列的是**同一份** `_FILE_REFS`，不另写一份。一个分块一句 SQL（五路 UNION ALL），
    不逐单查：资源页一次列几十单，逐单查就是几十次往返共库。
    """
    ids = sorted({int(i) for i in order_ids or []})
    found: dict[int, dict[int, dict]] = {oid: {} for oid in ids}
    not_kinds = list(_NOT_CUSTOMER_DOC_KINDS)
    not_holes = ",".join("?" * len(not_kinds))
    for start in range(0, len(ids), _MARK_CHUNK):
        chunk = ids[start:start + _MARK_CHUNK]
        holes = ",".join("?" * len(chunk))
        parts = [f"SELECT f.order_id AS oid, {_MARK_COLS} FROM files f"
                 f" WHERE f.order_id IN ({holes}) AND f.doc_kind NOT IN ({not_holes})"]
        params: list = chunk + not_kinds
        for table, col in _FILE_REFS:
            parts.append(f"SELECT t.order_id AS oid, {_MARK_COLS} FROM {table} t"
                         f" JOIN files f ON f.id = t.{col}"
                         f" WHERE t.order_id IN ({holes}) AND f.doc_kind NOT IN ({not_holes})")
            params += chunk + not_kinds
        for row in conn.execute(" UNION ALL ".join(parts), params):
            r = dict(row)
            oid = int(r.pop("oid"))
            if oid in found:
                found[oid].setdefault(int(r["id"]), r)
    return {oid: [rows[k] for k in sorted(rows)] for oid, rows in found.items()}


#: `_files` 真正读的那几列（2026-10-04 卡顿与瘦身）：原先 `SELECT *`，连 parsed_json（读出来的整份
#: 快照）一起从共库拉回来再扔掉，每次刷新多传几百 KB。**加一格输出就要在这里加一列**——
#: tests/test_folder_entry_budget.py 拿 `SELECT *` 的结果逐格比着。
_FILE_COLS = ("id, order_id, sha256, src_path, archive_path, kind, doc_kind, size_bytes, mtime,"
              " customer, oss_key, created_at")


def order_file_rows(conn: sqlite3.Connection, order_id: int, *, include_outputs: bool = False,
                    columns: str = _FILE_COLS, skip_kinds: tuple[str, ...] | None = None) -> list[dict]:
    """这一单名下有哪些文件——**判据只此一份**（2026-10-04 第五波 W21，见文件头）。

    五路并集：文件自己挂着这一单（files.order_id），或由它解析出来的任务单 / 料单 / 合同（含扫描件
    那一列）挂着这一单（`_FILE_REFS`）；缺省不含本系统出的产物（`_NOT_CUSTOMER_DOC_KINDS`）。
    WHERE 就是资源页进这一单文件夹列文件用的那一份（`_files_where`），只是不限条数、按 id 升序。

    - `include_outputs=True`：连本系统出的产物一起列。AI 的 order_files / get_order 有意要报导出文书，
      「从文件读出来的信息」面板有意把导出文书也列出来（`bll/readout.py`），整理页那扇挑文件的窗也带它
      ——整理页「存进本单（云文件夹）」存进来的转格式产物与图纸文字清单，Ctrl+K、交付页都不列，
      换一台机器只有那扇窗挑得回来（2026-10-04 复核）；**资源页文件夹 2026-11-21 起列**（用户「存进云文件夹
      之后要在文件夹里看得到这份文件」，调用方传 `FOLDER_SKIP_KINDS`，只把已制合同留给专门那一页签）。
    - `skip_kinds`：明说排除哪几种。核对页那扇窗传 `CHECK_PICKER_SKIPS`——只不列导出文书与台账
      （它 2026-09-11 立的口径），转格式产物与图纸文字清单照列。
    - `columns`：要多取几列（面板要 parse_status / parsed_json）就自己给列名，判据不变。

    返回 dict 的列表，每份文件只出现一次。
    """
    conds, params = _files_where(LedgerFilter(order_ids=(int(order_id),)),
                                 include_outputs=include_outputs, skip_kinds=skip_kinds)
    sql = f"SELECT {columns} FROM files WHERE {' AND '.join(conds)} ORDER BY id"
    return [dict(r) for r in conn.execute(sql, params)]


def _files(conn: sqlite3.Connection, f: LedgerFilter, orders: list[dict],
           limit: int, *, skip_kinds: tuple[str, ...] | None = None) -> list[dict]:
    conds, params = _files_where(f, skip_kinds=skip_kinds)
    sql = (f"SELECT {_FILE_COLS} FROM files WHERE {' AND '.join(conds)}"
           " ORDER BY id DESC LIMIT ?")
    params.append(max(1, int(limit)))
    table = preview_table()

    order_label = {
        int(o["id"]): _order_label_text(o.get("order_no"), o.get("project_name"))
        for o in orders}
    rows = [dict(r) for r in conn.execute(sql, params)]
    # 自己没挂单号的文件：经五路并集的另外四路够得着哪一单（见文件头「所属订单那一格」）。
    # 按单号收窄时只认收窄的那几单；列表为空的真没有任何一单够得着它，才写「未归属」。
    scope = set(int(i) for i in f.order_ids) if f.order_ids else None
    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20，bll/auth/limits.py）：文件自己挂的那一单他看不见时当它没挂，
    # 照另外四路写；另外四路够着的单也只写他看得见的——「所属订单」那一格不许冒出他看不见的合同号
    from bll.auth import limits

    limited = limits.filtering()      # 2026-12-08 起也去掉别人不公开的文件夹（`order_private.py`）
    shown = (limits.visible_order_ids(conn, [r["order_id"] for r in rows if r.get("order_id") is not None])
             if limited else None)

    def own(r) -> int | None:
        oid = r.get("order_id")
        if oid is None or (shown is not None and int(oid) not in shown):
            return None
        return int(oid)

    reached = _reaching_orders(conn, [int(r["id"]) for r in rows if own(r) is None], scope)
    if limited:
        ok = limits.visible_order_ids(conn, {o for oids in reached.values() for o in oids})
        reached = {fid: [o for o in oids if o in ok] for fid, oids in reached.items()}
    # 所属订单不在 orders 里的（没按单号收窄时 orders 本来就不全），一次补查齐。
    # 2026-09-24 以前是逐行各查一次、且只取合同号：资源页不按单号列文件时就是几百次
    # 往返共库，而同一份文件在两条路上显示成「JX-1 · 歇甲庄」与「JX-1」两个样子。
    wanted = {own(r) for r in rows if own(r) is not None}
    for oids in reached.values():
        wanted.update(oids)
    missing = sorted(wanted - set(order_label))
    for start in range(0, len(missing), _LABEL_CHUNK):
        chunk = missing[start:start + _LABEL_CHUNK]
        holes = ",".join("?" * len(chunk))
        for hit in conn.execute(
                f"SELECT id, order_no, project_name FROM orders WHERE id IN ({holes})", chunk):
            order_label[int(hit["id"])] = _order_label_text(hit["order_no"], hit["project_name"])
    out: list[dict] = []
    for row in rows:
        oid = own(row)
        if oid is not None:
            label = order_label.get(int(oid), "")
        else:
            # 同一份文件被好几单够着（合同在甲单、任务单在乙单）就都写上：只写一单是说了一半
            label = "、".join(order_label[o] for o in reached.get(int(row["id"]), ())
                             if order_label.get(o))
        out.append(_shape_file(row, label, table))
    return out


def _shape_file(row: dict, label: str, table) -> dict:
    """一条 files 行摆给界面的那一份（文件夹「文件」页签与「已制合同」页签同一个形状，2026-10-19 抽出来）。
    `table` = `preview_table()`（判「怎么看」用）。"""
    from bll.ai.tools import name_of   # 文件名的取法只此一份（见文件头）

    src, archive = str(row.get("src_path") or ""), str(row.get("archive_path") or "")
    file_name = name_of(row) or "未提供"
    kind = preview_kind(file_name, table)
    return {
        "id": int(row["id"]),
        "file_name": file_name,
        "doc_kind": str(row.get("doc_kind") or ""),
        "doc_kind_zh": doc_kind_zh(row.get("doc_kind")),
        "kind": str(row.get("kind") or ""),
        "preview_kind": kind,
        "preview_zh": PREVIEW_ZH.get(kind, PREVIEW_ZH["other"]),
        "size_bytes": row.get("size_bytes"),
        "size_text": size_text(row.get("size_bytes")),
        "created_at": str(row.get("created_at") or ""),
        # 文件自己的修改时间（epoch 秒，REAL；没量到是 None）。2026-09-24 起透传：资源页的
        # 文件卡片页脚写「…修改」用它，**原值交出去、不在这里换算**——换成哪个时区的
        # 墙上时间是 bll/widgets/card_text 的事（按厂里的北京时间），0 / 负数 / 乱值也由那边判缺。
        "mtime": row.get("mtime"),
        "src_path": src,
        "archive_path": archive,
        "sha256": str(row.get("sha256") or ""),
        "oss_key": str(row.get("oss_key") or ""),   # 让文件页签/预览知道哪份在云上（2026-09-06）
        "order_id": row.get("order_id"),
        "order_label": label or "",
        "customer": str(row.get("customer") or ""),
    }


def final_contract_rows(conn: sqlite3.Connection, order_id: int) -> list[dict]:
    """这一单文件夹「已制合同」页签里列的那几份（2026-10-19）：`files.order_id` 是这一单、单据类型是
    `FINAL_CONTRACT_KIND` 的行，新的在前，形状同「文件」页签那一份（`_shape_file`）。
    只认挂在这一单上的（成品合同是人放进这个文件夹的，不走五路并集）。
    每一份多三格录 ERP 录到哪儿（2026-12-12 一个文件夹几份已制合同各录一次，`erp_entry.attach_states`）：
    `erp_status`（pending / filled / done / 空）、`erp_nos`（录出来的号）、`erp_waiting`（录完了审核没走完）；多一条查询，
    只在有已制合同时跑。"""
    rows = [dict(r) for r in conn.execute(
        f"SELECT {_FILE_COLS} FROM files WHERE order_id = ? AND doc_kind = ? ORDER BY id DESC",
        (int(order_id), FINAL_CONTRACT_KIND))]
    if not rows:
        return []
    hit = conn.execute("SELECT order_no, project_name FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    label = _order_label_text(hit["order_no"], hit["project_name"]) if hit is not None else ""
    table = preview_table()
    shaped = [_shape_file(r, label, table) for r in rows]
    from bll import erp_entry

    return erp_entry.attach_states(conn, int(order_id), shaped)


def rows_by_ids(conn: sqlite3.Connection, order_id: int, ids) -> list[dict]:
    """这一单文件夹里按编号点名的几份（「外协」页签用，2026-12-07，`bll/store/outsource_tab.py`）：照给的先后，
    形状同「文件」页签（`_shape_file`）；库里没有的编号不出现。"""
    want = [int(i) for i in ids or () if i is not None]
    if not want:
        return []
    got: dict[int, dict] = {}
    for start in range(0, len(want), _LABEL_CHUNK):
        part = want[start:start + _LABEL_CHUNK]
        for r in conn.execute(f"SELECT {_FILE_COLS} FROM files WHERE id IN ({','.join('?' * len(part))})", part):
            got[int(r["id"])] = dict(r)
    hit = conn.execute("SELECT order_no, project_name FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    label = _order_label_text(hit["order_no"], hit["project_name"]) if hit is not None else ""
    table = preview_table()
    return [_shape_file(got[i], label, table) for i in want if i in got]


def _sheet_stats(conn: sqlite3.Connection, f: LedgerFilter) -> tuple[int, str]:
    from bll.store.order_filter import build_task_sheet_where

    where, params = build_task_sheet_where(**f.sheet_kwargs())
    row = conn.execute(
        f"SELECT COUNT(*) AS n, MAX(order_date) AS last_at FROM task_sheets {where}",
        params).fetchone()
    return int(row["n"] or 0), str(row["last_at"] or "")


# ---------------------------------------------------------------- 入口

def build_overview(conn: sqlite3.Connection, customer_name: str = "", *,
                   order_id: int | None = None, filters: LedgerFilter | None = None,
                   orders: list[dict] | None = None,
                   skip_kinds: tuple[str, ...] | None = None) -> dict:
    """按全局检索条件取总览。结构见文件头；所有缺值都是空串 / None，界面自己写「未提供」。

    兼容入口：不传 `filters` 时按 `customer_name`（精确名单）+ `order_id`（单号不属于该客户
    时按没选处理，不编）转成条件对象。

    - `orders`：调用方这一趟已经按**同一份条件**列过的订单行，给了就不再查一遍 orders 表
      （2026-10-04 卡顿与瘦身，缺省 = 老行为）。
    - `skip_kinds`：文件列表明说排除哪几种单据类型（给了就只排除这几种，缺省的那套产物排除不再看）。
      文件夹「文件」页签传 `FOLDER_SKIP_KINDS`——本系统出的产物照列、只把已制合同留给专门那一页签
      （2026-11-21 用户「存进云文件夹之后要在文件夹里看得到这份文件」）。

    不取沟通记录：那一段 2026-10-04 删了（第五波 B5），返回里没有 `chat` 与 `stats.message_count`；
    原先留着的 `include_chat` 形参 2026-10-05 随资源页那三处 `include_chat=False` 一起删了，
    再传它就是 TypeError——不许让调用方以为取到了沟通记录。
    """
    if filters is None:
        name = (customer_name or "").strip()
        names = tuple(match_names(conn, name)) if name else ()
        order_ids = None
        order_no = ""
        if order_id is not None:
            row = conn.execute("SELECT order_no, customer FROM orders WHERE id = ?",
                               (int(order_id),)).fetchone()
            belongs = row is not None and (not names or str(row["customer"] or "") in names)
            if belongs:
                order_ids = (int(order_id),)
                order_no = str(row["order_no"] or "")
        filters = LedgerFilter(customer_names=names, order_ids=order_ids, order_no=order_no)
    f = filters

    head_name = f.customer_names[0] if f.customer_names else f.customer
    customer = _customer_card(conn, head_name, f.customer_names)
    orders = _orders(conn, f) if orders is None else [dict(o) for o in orders]
    order = None
    if f.order_no:
        # 「当前单」精确命中：订单号（折过再比；2026-10-23 起不再认单据号）
        from bll.store.order_ops import normalize_order_no

        wanted = normalize_order_no(f.order_no)
        # 这个文件夹另记的号也认（2026-12-12 一个文件夹几个 JX 号，`_orders` 带上的 `order_nos_extra`）
        order = next((o for o in orders if wanted and (str(o.get("order_no") or "") == wanted
                                                        or wanted in (o.get("order_nos_extra") or []))), None)
    files = _files(conn, f, orders, file_limit(), skip_kinds=skip_kinds)
    sheet_count, last_order_date = _sheet_stats(conn, f)

    return {
        "customer": customer,
        "order": order,
        "filters": f,
        "match_names": list(f.customer_names),
        "stats": {
            "order_count": len(orders),
            "sheet_count": sheet_count,
            "file_count": len(files),
            "last_order_date": last_order_date,
        },
        "orders": orders,
        "files": files,
        "generated_at": clock.now_str(),
    }
