"""AI 收件箱的零模型取证：库里现成的数 + 备注正则 + 玻璃配置（2026-09-28）。

一单的证据从这几处来，全部是读、一行不写：
- `orders`（客户、项目、下单日）、`contracts` + 它那份文件的 `parsed_json`（订货时间、提货方式、项目）、
  `material_lists` / `material_lines`（逐行配置、宽高）、`task_sheets` / `task_lines`（业务员、包装、备注）、
  `customers`（客户资料：电话、地址、税号——只当兜底，见 `infer`）、`form_drafts` 里合同 / 订单表单
  已经答过的下单信息那一组（人填的）。
- 文件归属走 `customer_overview.order_file_marks`——与资源页进文件夹同一份五路并集。
- 2026-10-04 卡顿与瘦身：三种表单草稿（order / contract / 收件箱人工答案）一条查询（`_drafts`）；客户写法表
  `CustomerNames` 一轮一份（客户表只扫一趟，绝不跨轮，判据逐字同 `customer_overview.match_names`）。
- 备注正则走 `bll/remarks/slots.extract_slots`（`config/remark_slots.yaml`，铁律 4）。

**正则分两档用**（实测踩出来的，别合成一档）：带工序前缀的备注条目（「中空：…」）跑那道工序的全部正则；
没前缀的全局文字（合同加工要求多半是「1、精磨四边 2、钢化打3C标…」）只跑 `_FREE_TEXT_SAFE` 那几条——
`膜系号` 的正则 `[A-Z]{2,}[0-9]…` 在全文里会把 JX 合同号认成膜系号，`标位尺寸` 的 `\\d+*\\d+` 会把玻璃尺寸
认成标位，`孔径` 会把随便一个 Φ 数认成钻孔。合同条款（`terms_text`）是格式条文，整段不扫。

2026-10-21 照《下单信息表（新）》加的几项从哪来（零模型这一遍；模型那一遍另外读）：
- **交货日期**：合同 / 任务单上的交货时间；订单行上那一格只当兜底（同下单日期：它是从合同回填的，也可能是人敲的）。
- **价格**：合同价表有档、料单有单价就是「有」。**值只写「有」、不带数**：收件箱页签谁都看得见，单价金额是敏感字段。
- **夹层 / 中空**：玻璃配置读得出就定了——有胶片就是夹层、有间隔层就是中空，没有就是「否」（每种配置一条，多种配置不算冲突）。
- **钢化**：每一种配置都问（原先只在夹层 / 中空下面问，单片的钢不钢算在「加工」里）；正弯 / 反弯 / 弯钢的是「弯钢」。
  一片都没写钢不钢、配置读不出：一条占位的没收齐（`blank`，不和人答的比冲突）。
- **彩釉 / 粘附框 / 装U槽**：带那道工序前缀的备注条目（「彩釉：满版彩釉」「粘副框：…」「U槽：…」）就是「是」；
  没前缀的全文里只算「提到了」（`text_patterns` 的 hint）。配置里写着「彩釉」的那一种是「是」，没写不推「否」。
- **原片要求**：带「切割」前缀的条目里写了原片厂家，或全文里「信义原片」这种品牌紧跟「原片」——「是」，品牌记进具体。
- **中空铝条颜色 / 做法**：中空那一条的「间隔条」拆成两项（「黑色铝条」归颜色、「折弯」归做法）；表单的「中空铝条」归颜色。

2026-12-12 订单包那三项（批次采购计划表、玻璃提料单导入时存的快照，`bll/sources/importer._wl_snapshot`）：
- **计划到货时间**：一份计划表一条；**发运地**：几张提料单照行的先后合起来一条（几张写的不一样不算冲突）。
- 文件夹里有哪几种单据另交一串记号（`checklist.DOC_KINDS_KEY`）：这三项只在有那两种单据的单子上问，别的单结论不变。
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field

from bll.inbox import glass_spec
from bll.inbox.checklist import DOC_KINDS_KEY, INFERRED, RECEIVED, ROWS_ASPECT, Evidence, merge_parts

#: 没前缀的全文里也能放心跑的 (工序, 槽位)；其余只跑在带那道工序前缀的条目上
_FREE_TEXT_SAFE = {
    ("磨边", "磨法"), ("钢化", "打标"), ("钢化", "钢化态"), ("均质", "均质要求"),
    ("夹层", "胶片厚度"), ("夹层", "颜色"), ("中空", "间隔条"), ("中空", "结构胶"),
    ("中空", "充氩"), ("中空", "胶深"), ("中空", "飞边"), ("膜系", "膜面"),
    ("彩釉", "满釉"),
}

#: (工序, 槽位) → (收件箱的项, 侧面)
_SLOT_ITEMS = {
    ("磨边", "磨法"): ("edge", ""),
    ("钢化", "打标"): ("mark", ""),
    ("钢化", "标位尺寸"): ("mark_position", "size"),
    ("钢化", "正反标"): ("mark_position", "side"),
    ("钢化", "钢化态"): ("temper", ""),
    ("均质", "均质要求"): ("heat_soak", ""),
    ("夹层", "胶片厚度"): ("film_thickness", ""),
    ("夹层", "颜色"): ("film_color", ""),
    ("中空", "间隔条"): ("spacer_color", ""),
    ("中空", "结构胶"): ("sealant", ""),
    ("中空", "充氩"): ("gas", ""),
    ("中空", "胶深"): ("seal_depth", ""),
    ("中空", "飞边"): ("fly_edge", ""),
    ("中空", "U槽"): ("u_channel", ""),
    ("膜系", "膜系号"): ("coating", "series"),
    ("膜系", "膜面"): ("coating", "surface"),
    ("彩釉", "满釉"): ("frit_pattern", ""),
    ("彩釉", "色号"): ("frit_color", ""),
    ("粘副框", "副框来源"): ("adhesive_frame", ""),
    ("切割", "原片厂家"): ("raw_glass", ""),
}

#: 带这道工序前缀的备注条目本身就是「这一单要做这道工序」（2026-10-21）：前缀 → (项, 「是」那一个选项)
_PREFIX_ITEMS = {"彩釉": ("frit", "是"), "粘副框": ("adhesive_frame", "是（附图纸）"), "U槽": ("u_channel", "是（附图纸）")}
#: 一条带前缀的条目整条就是否定（「彩釉：无」「U槽：不需要」）
_PREFIX_NEGATED_RE = re.compile(r"^\s*[：:]?\s*(?:无|否|没有|不需要|不要|不做|不用)\s*[。；;，,]?\s*$")
#: 读到了这一项，那一项就是「是」（2026-10-21）：彩釉图案、彩釉色号 → 彩釉
_IMPLIES = {"frit_pattern": ("frit", "是"), "frit_color": ("frit", "是")}
#: 「间隔条」那一格拆成两项：做法（折弯 / 插脚）与颜色（其余的照同义词归）
_SPACER_METHOD_RE = re.compile(r"(折弯|插脚|插角)")

_SLOT_PROCESSES = sorted({p for p, _ in _SLOT_ITEMS} | {"打孔", "包装"})

#: 表单里答的这几项是这一项的哪个侧面（2026-10-21 起表单的「中空铝条」归「中空铝条颜色」，不再是铝条的一个侧面）
_FORM_ASPECTS = {"film_type": "type"}

#: 命中处**紧挨着**的否定词（「不打3C标」「不充氩气」「无需均质处理」「不含返利」「非异形」）。只认紧挨着的：
#: 「不锈钢，打CCC」里的「不」隔着「锈钢，」，不算否定
_NEGATED_RE = re.compile(r"(?:不|无|非|未|免|没有|无需|不需|不需要|不含|不做|不用|不要)\s*(?:做|要|需|用|进行|打)?\s*$")
#: 否定跟在后面（「返利：无」「返利否」「均质：不需要」）
_NEGATED_AFTER_RE = re.compile(r"^\s*[：:]?\s*(?:无|否|没有|不需要|不要|不做|不用)")
#: 命中处前面是条件句（「如需代办运输运费另计」是合同固定话术，不是这一单的回答）
_CONDITIONAL_RE = re.compile(r"(?:如需|如要|若需|如果需要|如果|若)\s*$")
#: 没前缀的全文里认膜面，周围得提到膜 / Low-E（「彩釉在室内第2面」不是膜面）
_COATING_NEAR_RE = re.compile(r"膜|low-?e", re.IGNORECASE)

# 「国产1.52SGP」这种写法：国产 / 进口与胶种中间可以夹着厚度（金昌达那份真合同就是这么写的）
_FILM_TYPE_RE = re.compile(r"(进口|国产)?\s*(?:\d+(?:\.\d+)?\s*(?:mm)?\s*)?(PVB|SGP)", re.IGNORECASE)
_DATE_RE = re.compile(r"(20\d{2})\s*[-./年]\s*(\d{1,2})\s*[-./月]\s*(\d{1,2})")


@dataclass
class OrderData:
    """一单要看的全部行（`load` 一次取齐，之后纯计算）。"""

    order: dict
    files: list = field(default_factory=list)
    contracts: list = field(default_factory=list)
    lists: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    sheets: list = field(default_factory=list)
    task_lines: list = field(default_factory=list)
    customer: dict | None = None
    drafts: dict = field(default_factory=dict)       # form_key → values
    canonical_customer: dict = field(default_factory=dict)   # 客户名写法 → 标准名
    #: 这一单的人工答案（`form_drafts` 里 form_key="inbox" 那一行，口径同 `answers.load`：只留是字典的格；
    #: 读不出是 {}）。None = 没跟着 `load` 一起读（调用方自己造的 OrderData），`service.evaluate` 就照旧另读一趟
    answers: dict | None = None
    #: 模型读后记录（`ai_read.known_facts` 一次取齐、按 spec_version 放）：{版本: {指纹: 记录}}。
    #: **一次 evaluate 取一次**，`model_evidence` 与 `pending_files` 共用，后台那一单接着用它数还没读的
    facts: dict = field(default_factory=dict)
    #: 放进文件夹「已制合同」那一格的成品合同（`files.doc_kind = contract_final`，2026-10-19）：有就是「完单」。
    #: **不在 `files` 里**（它不是客户资料，`_NOT_CUSTOMER_DOC_KINDS` 挡着）——不取证、不交给 AI 读；只管卡片上那一句
    final_files: list = field(default_factory=list)
    #: 订单状态的基线（`form_drafts` 里 form_key="order-status" 那一行，`bll/inbox/status_sync`，2026-10-24）：标「信息收集完全」
    #: 那一刻的文件 id 与人工答案键、补充了几次。跟三种草稿同一条查询读进来；None = 没跟着 `load` 读（自己造的 OrderData），
    #: `status_sync.sync` 就自己查一趟；读了没有是 {}
    status_base: dict | None = None
    #: 审单里逐片、逐层选的钢化（`form_drafts` 里 form_key="inbox-temper" 那一行，`bll/inbox/temper_pick`，2026-12-07）：
    #: 跟三种草稿同一条查询读进来；None = 没跟着 `load` 读（自己造的 OrderData），`service.evaluate` 就自己查一趟
    temper_picks: dict | None = None

    def file_name(self, file_id) -> str:
        for f in self.files:
            if f.get("id") == file_id:
                return _name_of(f)
        return ""


def _name_of(row: dict) -> str:
    from bll.ai.tools import name_of   # 文件显示名的取法只此一份

    return name_of(row) or f"文件 #{row.get('id')}"


def sheet_source(sheet: dict) -> str:
    """一张生产任务单（`task_sheets` 那一行）当出处时的叫法：「生产任务单 <订单号>（第 N 页）」。

    2026-10-23 用户「合同号和任务单号都弃用，只用订单号」：任务单号不再当号上屏，去掉分单序就是订单号；
    认不出订单号的只写「生产任务单」（加页码）。与核对那边 `bll/check/rules.task_sheet_label` 同一个说法。
    """
    from bll.store.order_ops import is_order_no, normalize_order_no

    raw = str(sheet.get("task_no") or "").strip()
    no = normalize_order_no(raw) if raw and is_order_no(raw) else ""
    page = sheet.get("page_no")
    tail = f"（第 {int(page)} 页）" if isinstance(page, (int, float)) and page else ""
    return f"生产任务单 {no}{tail}" if no else f"生产任务单{tail}"


def _rows(conn: sqlite3.Connection, sql: str, params) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params)]


def _in(ids) -> str:
    return ",".join("?" * len(ids))


#: 客户资料改过之后（资源页刷新、人点一单重算时由 `activity/inbox_board` 调 `forget_customer_names`）加一：
#: 手上的 `CustomerNames` 下一次用时整份重读
_CUSTOMER_GEN = [0]
#: 客户资料（`customers` 表）当出处时写的名字（`customer_link.fill_archive` 认它：从客户资料来的不写回客户资料）
CUSTOMER_SOURCE = "客户资料"


def forget_customer_names() -> None:
    """客户资料可能改过了：正在用的客户写法表下一次用时重读（不跨这一刻）。"""
    _CUSTOMER_GEN[0] += 1


class CustomerNames:
    """客户写法表（标准名 + 简称 + 别名）：`customers` 整表**只读一次**，同一轮里的每一单共用（2026-10-04 卡顿与瘦身）。

    原先每一单 `evidence.load` 都整表扫两趟（`customers.get_customer` 认不出标准名时一趟、`match_names` 一趟），
    按客户写的收件规则再按每个着落的客户名各扫一趟；共库上一趟几十毫秒、整表一百多行。
    **只活一轮**（`InboxWorker._work` 一轮一份；界面线程那条 `service.evaluate` 一次一份），绝不跨轮：
    客户资料别的机器、客户同步随时在改，过期的别名会认错标准名、造出假冲突。这台机器上改了客户资料，
    资源页刷新 / 人点一单时 `forget_customer_names` 让手上这份下一次用时重读。
    判据**逐字照** `customer_overview.match_names`（只认精确相等）；`tests/test_inbox_perf_round.py` 拿两边逐个名字比着。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._variants: list | None = None
        self._gen = -1
        self._rows: dict = {}

    def _all(self) -> list:
        if self._variants is None or self._gen != _CUSTOMER_GEN[0]:
            from bll.store import customer_overview

            gen = _CUSTOMER_GEN[0]
            # 先读到手再换：读的时候抛了，别留着一张「已经换过代」的旧表（下一次用时照样重读）
            got = customer_overview._customer_variants(self._conn)   # noqa: SLF001 - 同一份读法
            self._variants, self._gen, self._rows = got, gen, {}
        return self._variants

    def variants(self) -> list:
        """整份客户名册 `[(标准名, {标准名, 简称, 别名…})]`（给 `customer_link` 推简写用；同一轮读一次）。"""
        return list(self._all())

    def match(self, name: str) -> list[str]:
        """同 `customer_overview.match_names`：用户给的那个写法排第一，其余按字排。传空返回空表。"""
        name = (name or "").strip()
        if not name:
            return []
        names = {name}
        for _std, variants in self._all():
            if name in variants:
                names |= variants
                break
        others = sorted(n for n in names if n and n.strip() and n != name)
        return [name, *others]

    def customer(self, name: str) -> dict | None:
        """同 `customers.get_customer(conn, name)`：先按标准名取那一行，取不到再按简称 / 别名（精确）认。
        同一轮里同一个名字只取一次。"""
        name = (name or "").strip()
        if not name:
            return None
        self._all()                                   # 换过一代就连行一起重取
        if name not in self._rows:
            row = self._conn.execute("SELECT * FROM customers WHERE name = ?", (name,)).fetchone()
            if row is None:
                names = self.match(name)
                if len(names) > 1:
                    row = self._conn.execute(f"SELECT * FROM customers WHERE name IN ({_in(names)})"
                                             " ORDER BY id LIMIT 1", names).fetchone()
            self._rows[name] = dict(row) if row is not None else None
        got = self._rows[name]
        return dict(got) if got is not None else None


#: 一单要读的三种表单草稿（下单信息那一组在 order / contract，人工答案在 inbox）
def _draft_keys() -> tuple:
    """三种草稿 + 订单状态的基线（第四个，2026-10-24）+ 逐片选的钢化（第五个，2026-12-07）；`_apply_drafts` 按下标取，
    所以只许往后加。"""
    from bll.inbox.answers import FORM_KEY
    from bll.inbox.status_sync import FORM_KEY as STATUS_FORM_KEY
    from bll.inbox.temper_pick import FORM_KEY as TEMPER_FORM_KEY

    return ("order", "contract", FORM_KEY, STATUS_FORM_KEY, TEMPER_FORM_KEY)


def _drafts(conn: sqlite3.Connection, oid: int) -> dict:
    """三种草稿一次取齐：{form_key: values}。口径同 `forms.load_draft`（`COALESCE(order_id, -1)` 那样比单号、
    一个 form_key 取第一行、JSON 坏了当没有）。读不出就抛，调用方当没有。"""
    keys = _draft_keys()
    out: dict = {}
    rows = conn.execute(f"SELECT form_key, values_json FROM form_drafts WHERE form_key IN ({_in(keys)})"
                        " AND COALESCE(order_id, -1) = COALESCE(?, -1)", [*keys, oid]).fetchall()
    for row in rows:
        key = str(row["form_key"])
        if key in out:
            continue
        try:
            values = json.loads(row["values_json"] or "{}")
        except ValueError:
            values = {}
        out[key] = values if isinstance(values, dict) else {}
    return out


def load(conn: sqlite3.Connection, order_id: int, *, files: list | None = None,
         names: CustomerNames | None = None) -> OrderData | None:
    """一单要看的行。订单不在返回 None。`files` 给了就不再查（批量算指纹时已经取过）。
    `names`：这一轮的客户写法表（后台一轮一份）；不给就这一次现建一份。"""
    from bll.store import customer_overview

    order = conn.execute("SELECT * FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    if order is None:
        return None
    data = OrderData(order=dict(order))
    if files is None:
        files = customer_overview.order_file_marks(conn, [order_id]).get(int(order_id), [])
    data.files = list(files)
    fids = [int(f["id"]) for f in data.files]
    if fids:
        extra = _rows(conn, f"SELECT id, parsed_json, archive_path FROM files WHERE id IN ({_in(fids)})", fids)
        by_id = {int(r["id"]): r for r in extra}
        for f in data.files:
            got = by_id.get(int(f["id"])) or {}
            f.setdefault("parsed_json", got.get("parsed_json") or "{}")
            f.setdefault("archive_path", got.get("archive_path") or "")
    oid = int(order_id)
    # 已制合同（2026-10-19）：只认挂在这一单上的那几行；一条查询，有就是「完单」
    data.final_files = _rows(conn, "SELECT id, sha256, src_path, archive_path, oss_key, created_at FROM files"
                                   " WHERE order_id = ? AND doc_kind = ? ORDER BY id DESC",
                             (oid, customer_overview.FINAL_CONTRACT_KIND))
    data.contracts = _rows(conn, "SELECT * FROM contracts WHERE order_id = ? ORDER BY id", (oid,))
    data.lists = _rows(conn, "SELECT * FROM material_lists WHERE order_id = ? ORDER BY id", (oid,))
    list_ids = [int(r["id"]) for r in data.lists]
    if list_ids:
        data.lines = _rows(conn, f"SELECT * FROM material_lines WHERE material_list_id IN ({_in(list_ids)})"
                                 " ORDER BY material_list_id, id", list_ids)
    data.sheets = _rows(conn, "SELECT * FROM task_sheets WHERE order_id = ? ORDER BY id", (oid,))
    sheet_ids = [int(r["id"]) for r in data.sheets]
    if sheet_ids:
        data.task_lines = _rows(conn, f"SELECT * FROM task_lines WHERE task_sheet_id IN ({_in(sheet_ids)})"
                                      " ORDER BY task_sheet_id, id", sheet_ids)
    name = str(data.order.get("customer") or "").strip()
    if name:
        try:
            names = names if names is not None else CustomerNames(conn)
            data.customer = names.customer(name)
            canon = (data.customer or {}).get("name") or name
            for n in names.match(name) or [name]:
                data.canonical_customer[str(n)] = str(canon)
        except Exception:  # noqa: BLE001 - 客户资料读不出只是少一条兜底
            data.customer = None
    # 三种草稿一条查询（原先 order / contract 各一趟、`answers.load` 再一趟）
    try:
        got = _drafts(conn, oid)
    except Exception:  # noqa: BLE001 - 草稿读不出只是少一个来源；人工答案同 `answers.load`：看的时候读不出当没人填过
        got = {}
    _apply_drafts(data, got)
    return data


def _apply_drafts(data: OrderData, got: dict) -> None:
    """把 `_drafts` 取回来的那一份摆进 `data`（下单信息两种草稿 + 人工答案；口径同 `answers.load`）。"""
    keys = _draft_keys()
    data.drafts = {key: got[key] for key in ("order", "contract") if got.get(key)}
    data.answers = {str(k): v for k, v in (got.get(keys[2]) or {}).items() if isinstance(v, dict)}
    base = got.get(keys[3])
    data.status_base = dict(base) if isinstance(base, dict) else {}
    from bll.inbox import temper_pick

    data.temper_picks = temper_pick.normalize(got.get(keys[4]))


def refresh_drafts(conn: sqlite3.Connection, data: OrderData) -> bool:
    """重读这一单的三种草稿（一条查询），换进 `data`；返回跟手上那一份比变没变。

    后台那一单读文件要几秒到几分钟，这期间人可能在页签上填了 / 免了一项（`answers.fill` 不叫 recheck）。
    读完再交结论之前重读一次，别拿读之前那份答案盖掉人刚填的（2026-10-04 复核）。读不出就当没变、手上那份照用。

    散件（2026-12-12，「审几个文件」那一页：没有订单、有审单键）：人工答案按审单键存（`loose_answers`），重读那一份。"""
    key = str(getattr(data, "audit_key", "") or "")
    if key and (data.order or {}).get("id") is None:
        from bll.inbox import loose_answers

        try:
            got_loose = loose_answers.load(conn, key, strict=True)
        except Exception:  # noqa: BLE001 - 读不出：手上那份照用
            return False
        moved = got_loose != (data.answers or {})
        data.answers = got_loose
        return moved
    try:
        got = _drafts(conn, int(data.order.get("id")))
    except Exception:  # noqa: BLE001 - 读不出：手上那份照用
        return False
    before = (dict(data.drafts), data.answers, data.temper_picks)
    _apply_drafts(data, got)
    return (dict(data.drafts), data.answers, data.temper_picks) != before


# ---------------------------------------------------------------- 收证据

def _parsed(f: dict) -> dict:
    try:
        got = json.loads(f.get("parsed_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return (got.get("fields") or {}) if isinstance(got, dict) else {}


def _dispatch_codes(f: dict) -> list[str]:
    """一张提料单快照里写着的发运地：照行的先后、去重（`importer._wl_snapshot` 的 `lines` 每行一格；
    没有逐行的老快照用 `fields` 里那一串）。读不出回空表。"""
    try:
        got = json.loads(f.get("parsed_json") or "{}")
    except (TypeError, ValueError):
        return []
    if not isinstance(got, dict):
        return []
    lines = got.get("lines")
    if isinstance(lines, list) and lines:
        raw = [ln.get("dispatch") for ln in lines if isinstance(ln, dict)]
    else:
        raw = (got.get("fields") or {}).get("dispatch") if isinstance(got.get("fields"), dict) else None
        raw = raw if isinstance(raw, list) else [raw]
    return merge_parts(str(x).strip() for x in raw if x is not None and str(x).strip())


def note_lines(notes_json) -> list[str]:
    """料单表尾备注的每一行。`material_lists.notes_json` 存的是 **{工作表名: [备注…]}**（`stores.save_material_list`，
    导出时要写回各自那张表），老数据也有拍平成一串的——两种都认。

    2026-09-28 复核抓到：先前把它当列表遍历，字典遍历出来的是**工作表名**，于是真料单的表尾备注
    （「中空：充氩气；包装：防雨膜+标准木箱」这类）一条都没扫到、交给模型的也只是一串表名；
    测试里造料单时写的是列表，所以一直是绿的。
    """
    try:
        got = json.loads(notes_json or "[]") if isinstance(notes_json, str) else (notes_json or [])
    except ValueError:
        return []
    if isinstance(got, dict):
        items = [n for notes in got.values() for n in (notes if isinstance(notes, list) else [notes])]
    elif isinstance(got, list):
        items = got
    else:
        items = [got]
    return [str(n).strip() for n in items if str(n or "").strip()]


def norm_date(text: str) -> str:
    m = _DATE_RE.search(str(text or ""))
    if not m:
        return ""
    y, mo, d = m.groups()
    return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"


def _ev(key: str, value, **kw) -> Evidence | None:
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    return Evidence(key=key, value=text, **kw)


#: 「价格」那一项只写有没有（单价金额是敏感字段，收件箱页签谁都看得见）
PRICE_KEY = "price"
PRICE_YES = "有"


def _price(source: str, file_id) -> Evidence:
    return Evidence(PRICE_KEY, PRICE_YES, source=source, file_id=file_id, norm=PRICE_YES)


def collect(data: OrderData, settings: dict) -> list[Evidence]:
    """这一单的全部零模型证据（推断另在 `infer` 里做）。"""
    out: list[Evidence] = []

    def add(ev: Evidence | None) -> None:
        if ev is not None:
            out.append(ev)

    o = data.order
    canon = data.canonical_customer

    def cust(key_name: str) -> str:
        return canon.get(key_name, key_name)

    # ---- 订单信息
    add(_ev("customer", o.get("customer"), source="订单信息 · 客户", norm=_cnorm(cust(str(o.get("customer") or "")))))
    add(_ev("project_name", o.get("project_name"), source="订单信息 · 项目名称"))
    # 订单行上的日期只当兜底：新建合同号时缺省就填当天（order_ops.create_order），未必是客户下单那天——
    # 当成「已收到」的话，合同上写的真订货时间一来就成了「有冲突」（2026-09-28 复核抓到）
    add(_ev("order_date", o.get("order_date"), kind=INFERRED, fallback=True, source="订单信息 · 下单日期",
            rule="订单上登记的日期",          # 2026-10-15：「未必是客户下单那天」这半句提醒删了（铁律 12 延伸）
            norm=norm_date(o.get("order_date") or "")))
    add(_ev("delivery_date", o.get("delivery_date"), kind=INFERRED, fallback=True, source="订单信息 · 交货日期",
            rule="订单上登记的日期", norm=norm_date(o.get("delivery_date") or "")))

    # ---- 合同
    for c in data.contracts:
        name = data.file_name(c.get("file_id"))
        src = f"合同《{name}》" if name else "合同"
        fields = {}
        for f in data.files:
            if f.get("id") == c.get("file_id"):
                fields = _parsed(f)
        cust_name = str(c.get("customer") or fields.get("customer") or "")
        add(_ev("customer", cust_name, source=f"{src} · 需方", file_id=c.get("file_id"),
                norm=_cnorm(cust(cust_name))))
        add(_ev("project_name", fields.get("project_name"), source=f"{src} · 项目名称", file_id=c.get("file_id")))
        date = c.get("order_date") or fields.get("order_date")
        add(_ev("order_date", date, source=f"{src} · 订货时间", file_id=c.get("file_id"), norm=norm_date(date or "")))
        due = c.get("delivery_date") or fields.get("delivery_date")
        add(_ev("delivery_date", due, source=f"{src} · 交货时间", file_id=c.get("file_id"),
                norm=norm_date(due or "")))
        pick = fields.get("pickup_method")
        add(_ev("transport", pick, source=f"{src} · 提货方式", quote=str(pick or ""), file_id=c.get("file_id")))
        if (c.get("price_rows_json") or "[]") not in ("[]", ""):
            try:
                n = len(json.loads(c.get("price_rows_json") or "[]"))
            except ValueError:
                n = 0
            if n:
                add(_ev("product_detail", f"合同价表 {n} 档", source=src, file_id=c.get("file_id")))
                add(_price(f"{src} · 价表", c.get("file_id")))
        req = str(c.get("requirements_text") or fields.get("requirements_text") or "")
        out.extend(scan_text(req, source=f"{src} · 加工要求", file_id=c.get("file_id"), settings=settings))

    # ---- 料单
    names_by_list = {int(m["id"]): data.file_name(m.get("file_id")) for m in data.lists}
    for m in data.lists:
        name = names_by_list[int(m["id"])]
        src = f"料单《{name}》" if name else "料单"
        add(_ev("project_name", m.get("project_name"), source=f"{src} · 项目名称", file_id=m.get("file_id")))
        text = "\n".join(note_lines(m.get("notes_json")))
        out.extend(scan_text(text, source=f"{src} · 表尾备注", file_id=m.get("file_id"), settings=settings))
    remarks = sorted({str(ln.get("remark") or "").strip() for ln in data.lines} - {""})
    if remarks:
        out.extend(scan_text("\n".join(remarks), source="料单 · 备注列", file_id=None, settings=settings))
    out.extend(_from_lines(data))

    # ---- 这一单有哪几种单据（2026-12-12，`checklist.DOC_KINDS_KEY`）：清单上带 `only_with_docs` 的项照它判问不问。
    # 不是哪一项的证据（清单上没有这个键），判定、摆证据都碰不到它
    for kind in sorted({str(f.get("doc_kind") or "").strip() for f in data.files} - {""}):
        out.append(Evidence(DOC_KINDS_KEY, kind))

    # ---- 批次采购计划表 / 玻璃提料单（2026-12，快照见 `bll/sources/importer._wl_snapshot`；2026-12-12 收成通用的三项）：
    # 计划到货时间一份计划表一条（按日子比，`ItemSpec.date`）；发运地几张提料单合起来一条（照先后、去重，
    # `ItemSpec.merge`：几张提料单各写各的不是冲突）。「玻璃配置在合同范围」零模型不替它判，只有读文件那一半照原文答
    sites: list[str] = []
    site_files: list = []
    for f in data.files:
        kind = str(f.get("doc_kind") or "")
        if kind == "procure_plan":
            name = data.file_name(f.get("id"))
            fields = _parsed(f)
            src = f"批次采购计划表《{name}》" if name else "批次采购计划表"
            add(_ev("plan_arrival_date", fields.get("arrival_date"), source=f"{src} · 计划到货时间",
                    file_id=f.get("id"), norm=norm_date(fields.get("arrival_date") or "")))
        elif kind == "glass_takeoff":
            codes = _dispatch_codes(f)
            if codes:
                site_files.append(f)
                sites = merge_parts(sites + codes)
    if sites:
        if len(site_files) == 1:
            name = data.file_name(site_files[0].get("id"))
            src, fid = (f"玻璃提料单《{name}》" if name else "玻璃提料单"), site_files[0].get("id")
        else:
            src, fid = f"玻璃提料单（{len(site_files)} 份）", None
        add(_ev("dispatch_site", "、".join(sites), source=f"{src} · 发运地", file_id=fid))

    # ---- 任务单
    for s in data.sheets:
        src = sheet_source(s)
        add(_ev("salesman", s.get("salesman"), source=f"{src} · 业务员", file_id=s.get("file_id")))
        cust_name = str(s.get("customer") or "")
        add(_ev("customer", cust_name, source=f"{src} · 客户", file_id=s.get("file_id"), norm=_cnorm(cust(cust_name))))
        add(_ev("project_name", s.get("project_name"), source=f"{src} · 项目", file_id=s.get("file_id")))
        add(_ev("order_date", s.get("order_date"), source=f"{src} · 下单日期", file_id=s.get("file_id"),
                norm=norm_date(s.get("order_date") or "")))
        add(_ev("delivery_date", s.get("delivery_date"), source=f"{src} · 交货日期", file_id=s.get("file_id"),
                norm=norm_date(s.get("delivery_date") or "")))
        pack = str(s.get("packaging") or "").strip()
        if pack:
            out.extend(scan_packaging(pack, source=f"{src} · 包装", file_id=s.get("file_id"),
                                      settings=settings, whole=True))
        out.extend(scan_text(str(s.get("remark_raw") or ""), source=f"{src} · 备注",
                             file_id=s.get("file_id"), settings=settings))
    reqs = sorted({str(t.get("process_req") or "").strip() for t in data.task_lines} - {""})
    if reqs:
        out.extend(scan_text("\n".join(reqs), source="任务单 · 加工要求列", file_id=None, settings=settings))

    # ---- 客户资料：开票信息（其余客户资料只当兜底，在 infer 里）
    # 2026-12-03：照文件里读到的那一份同样拼（`invoice.from_customer`，带「税号 / 开户行 / 账号」字样），税号、账号、开户行
    # 有一样就交（原先只认税号）；同一家比税号 / 账号（`checklist._same_invoice`），写法不一样不再算冲突
    from bll.inbox import invoice

    cu = data.customer or {}
    inv = invoice.from_customer(cu)
    if inv:
        add(_ev("invoice_info", inv, source=CUSTOMER_SOURCE))

    # ---- 合同 / 订单表单里人答过的
    keymap = settings.get("form_draft_keys") or {}
    for form_key, values in data.drafts.items():
        form_zh = "合同表单" if form_key == "contract" else "订单表单"
        for fkey, item in keymap.items():
            val = str((values or {}).get(fkey) or "").strip()
            if not val:
                continue
            src = f"{form_zh}（人填）"
            if item == "packaging":
                # 表单的选项写「铁架、裸片」，问卷写「铁架裸片」：走同一个包装读法，别把写法不同当冲突
                out.extend(scan_packaging(val, source=src, file_id=None, settings=settings, whole=True))
                continue
            add(_ev(str(item), val, source=src, aspect=_FORM_ASPECTS.get(str(item), "")))
        sm = str((values or {}).get("salesman") or "").strip()
        if sm:
            add(_ev("salesman", sm, source=f"{form_zh}（人填）"))
    return out


def _cnorm(name: str) -> str:
    from bll.inbox.checklist import norm_text

    return norm_text(name)


# ---------------------------------------------------------------- 料单逐行

def config_groups(lines: list[dict]) -> list[tuple[str, list[dict]]]:
    """按玻璃配置分组（保持第一次出现的顺序）。"""
    groups: dict[str, list[dict]] = {}
    for ln in lines:
        groups.setdefault(str(ln.get("product_config") or "").strip(), []).append(ln)
    return list(groups.items())


def _joined(values) -> str:
    """一种配置里几层同样的值收成「18Ar×2」（三玻两腔两个腔一样厚），不一样的并列。"""
    counts: dict[str, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return "、".join(f"{v}×{n}" if n > 1 else v for v, n in counts.items())


def note_row(row: dict) -> bool:
    """玻璃编号、配置、宽高、数量全空的一行：料单里的纯说明行（「以上为洞口尺寸」「续上行」「合计」这种），不是一片玻璃。

    2026-10-04 复核抓到：这种行原先也算进加工与尺寸——「加工」判成「没收齐：1 行没写玻璃配置」、
    「尺寸」判成「1 行没写宽高」，整单恒算缺，按加工设条件的收件规则也一条套不上（控制项没收齐）。
    只认**五样全空**：配置空着但写了宽高或数量的，是一片真玻璃没写配置，照旧算没收齐。
    **写了玻璃编号的不是说明行**（2026-10-04 第二轮复核，真实导入实跑）：xls 料单解析只收「序号是数字、玻璃编号不空」
    的行，那条路上根本产不出编号也空的说明行——编号齐全、其余四格空着的「3 | BL-3 | … | 尺寸待复测」是一片还没定
    尺寸的真玻璃，按说明行丢掉就是尺寸、加工两项（都在判不得名单里）从「没收齐」静默翻成「已收到」，状态片能一路落到
    「齐了」。"""
    return (not str(row.get("glass_no") or "").strip()
            and not str(row.get("product_config") or "").strip()
            and not row.get("width_mm") and not row.get("height_mm") and not row.get("qty"))


def _from_lines(data: OrderData) -> list[Evidence]:
    out: list[Evidence] = []
    rows = data.lines or []
    size_rows = rows or data.task_lines
    if rows:
        out.append(Evidence("product_detail", f"料单 {len(rows)} 行（{len(data.lists)} 份）",
                            source="料单"))
        if any(r.get("unit_price") not in (None, "") for r in rows):
            out.append(_price("料单 · 单价", None))
    elif data.task_lines:
        out.append(Evidence("product_detail", f"任务单明细 {len(data.task_lines)} 行", source="任务单"))
    # 纯说明行不进加工与尺寸的判定（`note_row`）；产品明细那一行的「N 行」照旧按原样数
    size_rows = [r for r in size_rows if not note_row(r)]
    if size_rows:
        out.append(rows_evidence(size_rows, source="料单" if rows else "任务单"))

    for config, group in config_groups([r for r in rows if not note_row(r)]):
        n = len(group)
        base = dict(source="料单 · 玻璃配置", quote=config, scope=config or "（没写配置）", lines=n)
        out.extend(config_evidence(config, n, base))
    return out


def rows_evidence(size_rows: list[dict], *, source: str, kind: str = RECEIVED, **more) -> Evidence:
    """「尺寸」那一项按行报：每一行都要有宽、高、数量，少一样就是没收齐（2026-10-19 用户：「不能出现 5 片中只有一片缺失参数，
    但是由于其他 4 片有，就没有核查出来」）。`size_rows` 里每行是 dict，键 `width_mm` / `height_mm` / `qty`（料单 / 任务单的行），
    也可以是模型读出的行（`ai_read._product_evidence` 先摊成同样的键）。侧面恒 `ROWS_ASPECT`：别的文件盖不住。
    值照旧「4 / 5 行有宽高」「5 行都有宽高」；没写什么写进 `partial`（「1 行没写宽高；1 行没写数量」）。"""
    n = len(size_rows)
    bad_size = [r for r in size_rows if not r.get("width_mm") or not r.get("height_mm")]
    bad_qty = [r for r in size_rows if not r.get("qty")]
    notes = []
    if bad_size:
        notes.append(f"{len(bad_size)} 行没写宽高")
    if bad_qty:
        notes.append(f"{len(bad_qty)} 行没写数量")
    value = f"{n - len(bad_size)} / {n} 行有宽高" if bad_size else f"{n} 行都有宽高"
    return Evidence("sizes", value, kind=kind, source=source, partial="；".join(notes), aspect=ROWS_ASPECT, **more)


def config_evidence(config: str, n: int, base: dict, *, unreadable_partial: bool = True) -> list[Evidence]:
    """一种玻璃配置能读出的几项：加工、钢化、均质、膜系、铝条、充气、胶片厚度 / 类别 / 颜色（`glass_spec.read`，零模型）。
    `base` = 每条证据都带的那几格（出处、原文、按哪种配置分组、几行；AI 读来的另带 kind / file_id / by_model）。

    料单逐行（`_from_lines`）与 AI 读到的产品配置（`ai_read.product_configs`，2026-10-15 用户「要补」）共用这一份读法。
    `unreadable_partial`：读不出的配置记一条「加工：没收齐」（料单：那几行确实是玻璃、只是没写清）；AI 读来的读不出就不记
    ——那多半根本不是玻璃配置（「钢化玻璃」「付款方式」这种名字），记成没收齐会让「加工」恒算缺。"""
    out: list[Evidence] = []
    spec = glass_spec.read(config)
    if spec.not_glass:
        return out                  # 不是玻璃的那几行（铝单板、副框、木箱…，2026-12-08）：不拿它问加工、钢化
    if spec.unreadable:
        if unreadable_partial:
            # 读不出的那几行：加工、夹层、中空、钢化都没着落（占位：不和人答的比冲突，2026-10-21）
            why = f"{n} 行{spec.unreadable}"
            out.append(Evidence("process", f"读不出：{config or '空'}", partial=why, blank=True, **base))
            for key in ("laminated", "insulated", "temper"):
                out.append(Evidence(key, "读不出", partial=why, blank=True, **base))
        return out
    proc = spec.process
    if proc:
        out.append(Evidence("process", proc, **base))
    # 夹层 / 中空：读得出的配置里有没有胶片、有没有间隔层就是定论（2026-10-21 下单信息表（新）的两道「否 / 是」）
    out.append(Evidence("laminated", "是" if spec.films else "否", **base))
    out.append(Evidence("insulated", "是" if spec.spacers else "否", **base))
    # 钢化：每一种玻璃都问（2026-10-21 起「钢化」是必查的一项，不再只在夹层 / 中空下面问）
    tempers = [glass_spec.temper_label(p) for p in spec.panes]
    known = sorted(set(t for t in tempers if t))
    if known:
        partial = "有几片没写钢不钢" if "" in tempers else ""
        out.append(Evidence("temper", "+".join(known), partial=partial, **base))
    else:
        # 这一组一片都没写钢不钢（「6+12A+6」「6mm白玻」）：是没写，不是「不钢化」——「不钢 / 非钢化」`glass_spec` 另有读法。
        # 别的组的完整值盖不住它（`_covered` 按配置分组），合同加工要求整单写了「钢化」才盖得住。
        # 值不许带「钢」字：单选题的值会按选项归一，「没写钢不钢」里的「不钢」会被认成选项「不钢化」（探针实见）
        out.append(Evidence("temper", "没写", partial=f"{n} 行没写钢不钢", blank=True, **base))
    if "彩釉" in spec.config:
        out.append(Evidence("frit", "是", **base))
    if any(p.homogenized for p in spec.panes):
        out.append(Evidence("heat_soak", "是", **base))
    coats = [p.coat for p in spec.panes if p.coat]
    if coats:
        shown = "、".join(dict.fromkeys(
            "Low-E（没写几银）" if c == "?" else ("镀膜" if c == "镀膜" else f"{c}Low-E") for c in coats))
        out.append(Evidence("coating", shown, aspect="coat", partial="膜系号、膜面没写",
                            needs=(("series", "膜系号"), ("surface", "膜面")), **base))
        # 膜系号、膜面记号就写在配置里的（大公司的产品描述：「…镀膜(BJ42N9/TB)#2」，2026-11-29）：那两样算写了
        series, faces = glass_spec.coating_marks(spec.config)
        if series:
            out.append(Evidence("coating", "、".join(series), aspect="series", **base))
        if faces:
            out.append(Evidence("coating", "、".join(faces), aspect="surface", **base))
    if spec.spacers:
        widths = _joined(f"{glass_spec.fmt_mm(s.mm)}{'Ar' if s.argon else 'A'}" if s.mm is not None
                         else ("没写宽度（充氩）" if s.argon else "没写宽度") for s in spec.spacers)
        out.append(Evidence("spacer", widths, aspect="width", **base))
        if all(s.argon for s in spec.spacers):
            out.append(Evidence("gas", "氩气", **base))
        elif any(s.argon for s in spec.spacers):
            out.append(Evidence("gas", "一腔充氩一腔不充", off_option=True, **base))
    if spec.films:
        thick = _joined(glass_spec.fmt_mm(f.thickness_mm) if f.thickness_mm is not None else "没写厚度"
                        for f in spec.films)
        out.append(Evidence("film_thickness", thick, **base))
        kinds = sorted({f.kind for f in spec.films if f.kind})
        origins = {f.origin for f in spec.films}
        if not kinds:
            pass                            # 胶片没写是 PVB 还是 SGP（「/3.04mm透明/」，2026-11-29）：类别不记，不猜
        elif "" in origins:
            out.append(Evidence("film_type", "、".join(kinds), aspect="type",
                                partial="国产还是进口没写", **base))
        else:
            shown = "、".join(dict.fromkeys(f"{f.origin}{f.kind}" for f in spec.films))
            out.append(Evidence("film_type", shown, aspect="type", **base))
        colors = [f.color for f in spec.films if f.color]
        if colors:
            out.append(Evidence("film_color", "、".join(dict.fromkeys(colors)), **base))
    return out


# ---------------------------------------------------------------- 文字

def scan_text(text: str, *, source: str, file_id, settings: dict, by_model: bool = False) -> list[Evidence]:
    """一段文字里读得出的项（零模型）。"""
    from bll.remarks.slots import extract_slots
    from bll.remarks.split import split_remark_block

    text = str(text or "").strip()
    if not text:
        return []
    out: list[Evidence] = []
    try:
        entries = split_remark_block(text)
    except Exception:  # noqa: BLE001 - 词表读坏时整段当一条全局文字
        entries = []
    if not entries:
        from schemas.order import RemarkEntry

        entries = [RemarkEntry(process="", process_raw="", text=text)]
    from bll.inbox import checklist

    specs = {s.key: s for s in checklist.load_specs(settings)}
    synonyms = settings.get("synonyms") or {}
    negations = settings.get("negations") or {}

    def keep(key: str, value: str, body: str, pos: int, *, fixed: bool = False,
             end: int | None = None) -> tuple[str, bool] | None:
        """一处命中收不收、收成什么。返回 (值, 是不是否定改写的)；不收返回 None。

        - 条件句（「如需代办运输运费另计」）不收：那是固定话术，不是这一单的回答；
        - 紧挨着否定词（「不打3C标」「不充氩气」「无需均质处理」「不含返利」「非异形」）：翻成问卷上那个
          否定选项（`negations`），没有否定选项的项就不收；
        - 单选题的值归不上问卷选项就不收（「反弯」不是钢化选项，「防火玻璃」不是马克选项）——零模型这一遍
          只收认得准的，认不准的留给人和模型（2026-09-28 复核抓到的一整串误读）。
        """
        before = body[:max(0, pos)]
        after = body[end:] if end is not None and pos >= 0 else ""
        if _CONDITIONAL_RE.search(before):
            return None
        if _NEGATED_RE.search(before) or _NEGATED_AFTER_RE.search(after):
            neg = negations.get(key)
            return (str(neg), True) if neg else None
        spec = specs.get(key)
        if not fixed and spec is not None and spec.kind == "choice" and not checklist.match_option(spec, value, synonyms):
            return None
        return value, False

    for entry in entries:
        body = str(entry.text or "")
        prefixed = _PREFIX_ITEMS.get(str(entry.process or ""))
        if prefixed is not None and prefixed[0] in specs:
            # 「彩釉：满版彩釉」这一条本身就说了要做彩釉；整条是「无 / 不需要」就是否
            key, yes = prefixed
            neg = negations.get(key) if _PREFIX_NEGATED_RE.match(body) else ""
            value = str(neg) if neg else yes
            out.append(Evidence(key, value, source=source, quote=body[:80], file_id=file_id, norm=value,
                                by_model=by_model))
        processes = [entry.process] if entry.process else _SLOT_PROCESSES
        for proc in processes:
            try:
                slots = extract_slots(proc, body)
            except Exception:  # noqa: BLE001
                slots = {}
            for slot, val in slots.items():
                if not entry.process and (proc, slot) not in _FREE_TEXT_SAFE:
                    continue
                pos = body.find(str(val))
                if proc == "打孔":
                    got = keep("cnc", "是（附图纸）", body, pos, fixed=True, end=pos + len(str(val)))
                    if got is not None:
                        out.append(Evidence("cnc", f"要钻铣（{body[:30]}）" if not got[1] else got[0], source=source,
                                            quote=body[:80], file_id=file_id, norm=got[0], by_model=by_model))
                    continue
                item = _SLOT_ITEMS.get((proc, slot))
                if item is None:
                    continue
                key, aspect = item
                if (proc, slot) == ("切割", "原片厂家"):
                    # 「切割：信义原片…」：指定了原片，品牌记进具体（只认带「切割」前缀的条目，见 `_FREE_TEXT_SAFE`）
                    if key in specs and keep(key, "是", body, pos, fixed=True, end=pos + len(str(val))) == ("是", False):
                        out.append(Evidence(key, "是", source=source, quote=_around(body, str(val)), file_id=file_id,
                                            norm="是", detail=str(val), by_model=by_model))
                    continue
                if (proc, slot) == ("中空", "间隔条"):
                    m = _SPACER_METHOD_RE.search(str(val))
                    if m and "spacer_method" in specs:
                        got = keep("spacer_method", m.group(1), body, pos, end=pos + len(str(val)))
                        if got is not None:
                            out.append(Evidence("spacer_method", got[0], source=source, quote=_around(body, str(val)),
                                                file_id=file_id, by_model=by_model))
                if (proc, slot) == ("膜系", "膜面") and not entry.process \
                        and not _COATING_NEAR_RE.search(body[max(0, pos - 12): pos + len(str(val)) + 4]):
                    continue                  # 没前缀的全文里「室内第2面」可能是彩釉面、标签面，不是膜面
                got = keep(key, str(val), body, pos, end=pos + len(str(val)))
                if got is None:
                    continue
                shown = f"第{val}面" if (proc, slot) == ("膜系", "膜面") and not got[1] else got[0]
                out.append(Evidence(key, shown, source=source, quote=_around(body, str(val)),
                                    file_id=file_id, aspect=aspect, by_model=by_model))
                implied = _IMPLIES.get(key)
                if implied is not None and not got[1] and implied[0] in specs:
                    # 写明了彩釉图案 / 色号，就是要做彩釉（「1、彩釉：满版彩釉 2、…」整段没前缀时，光凭「彩釉」两个字只算提到了）
                    out.append(Evidence(implied[0], implied[1], source=source, quote=_around(body, str(val)),
                                        file_id=file_id, norm=implied[1], by_model=by_model))
        for m in _FILM_TYPE_RE.finditer(body):
            origin, kind = m.group(1) or "", m.group(2).upper()
            out.append(Evidence("film_type", f"{origin}{kind}", source=source, quote=_around(body, m.group(0)),
                                file_id=file_id, aspect="type", by_model=by_model,
                                partial="" if origin else "国产还是进口没写"))
        for name, rule in (settings.get("text_patterns") or {}).items():
            rule = rule if isinstance(rule, dict) else {"regex": str(rule)}
            try:
                m = re.search(str(rule.get("regex") or ""), body)
            except re.error:
                continue
            if not m or not m.group(0):
                continue
            snippet = _around(body, m.group(0))
            hit = m.group(1) if m.groups() else m.group(0)
            key = str(rule.get("item") or name)
            got = keep(key, str(rule.get("value") or hit), body, m.start(), fixed=bool(rule.get("value")),
                       end=m.end())
            if got is None:
                continue
            value, negated = got
            detail = str(hit).strip() if (rule.get("detail") and not negated) else ""
            if rule.get("hint") and not negated:
                # 只是「提到了」：可推断、请确认，原文片段摆给人看。**兜底**——人一答、别处一写就让位，
                # 不与人填的答案打成冲突（「客户提供已切磨打孔好的原片」里的打孔，人答了「否」就是否）
                out.append(Evidence(key, value, kind=INFERRED, fallback=True, source=source, quote=snippet,
                                    file_id=file_id, rule=f"原文提到「{hit}」：{snippet}", by_model=by_model))
            else:
                out.append(Evidence(key, value, source=source, quote=snippet, file_id=file_id,
                                    by_model=by_model, detail=detail, norm=value if detail else ""))
        out.extend(scan_packaging(body, source=source, file_id=file_id, settings=settings, by_model=by_model))
    return out


def scan_packaging(text: str, *, source: str, file_id, settings: dict, whole: bool = False,
                   by_model: bool = False) -> list[Evidence]:
    """包装：原文常把「防雨膜」「标准木箱」分开写，按选项里 + 号两边的词都出现来认。

    `whole=True`：这一格整格就是包装（任务单的包装栏），认不出选项也照原文收、标「对不上问卷选项」；
    否则（一段加工要求里）认不出选项就不收——一段话里的「木箱」未必是在说这一单怎么包。
    """
    words = settings.get("packaging_words") or {}
    spec = (settings.get("items") or {}).get("packaging") or {}
    options = [str(o) for o in (spec.get("options") or [])]
    text = str(text or "")
    found = packaging_parts(text, options, words)

    best, best_n = "", 0
    for opt in options:
        parts = [p for p in opt.split("+") if p]
        if parts and all(p in found for p in parts) and len(parts) > best_n:
            best, best_n = opt, len(parts)
    if best:
        return [Evidence("packaging", best, source=source, quote=text[:80], file_id=file_id,
                         norm=best, by_model=by_model)]
    if whole and text.strip():
        return [Evidence("packaging", text.strip(), source=source, quote=text[:80], file_id=file_id,
                         off_option=True, by_model=by_model)]
    return []


def packaging_parts(text: str, options, words: dict) -> set[str]:
    """原文里出现了哪几样包装（选项 + 号两边那些词）。**长的词优先、占过的字不再算**：
    「全封闭木箱」里含着「木箱」，只按字面包含来认，就会把「防雨膜+全封闭木箱」认成「防雨膜+标准木箱」
    （2026-09-28 复核抓到）。"""
    table: list[tuple[str, str]] = []
    for opt in options:
        for part in (p for p in str(opt).split("+") if p):
            for w in [part] + [str(x) for x in (words.get(part) or [])]:
                if w and (w, part) not in table:
                    table.append((w, part))
    table.sort(key=lambda wp: len(wp[0]), reverse=True)
    taken = [False] * len(text)
    found: set[str] = set()
    for w, part in table:
        start = text.find(w)
        while start >= 0:
            span = range(start, start + len(w))
            if not any(taken[i] for i in span):
                for i in span:
                    taken[i] = True
                found.add(part)
            start = text.find(w, start + 1)
    return found


def _around(text: str, hit: str, width: int = 24) -> str:
    """原文片段：命中处前后各 `width` 个字。"""
    i = text.find(hit)
    if i < 0:
        return text[: width * 2]
    return text[max(0, i - width): i + len(hit) + width].strip()


# ---------------------------------------------------------------- 兜底用的原始值（给 infer）

def drawing_files(data: OrderData) -> list[dict]:
    """这一单名下的图纸文件：单据类型是图纸，或文件本身是 DWG / DXF。"""
    out = []
    for f in data.files:
        kind = str(f.get("kind") or "").lower()
        if str(f.get("doc_kind") or "") == "drawing" or kind in ("dwg", "dxf"):
            out.append(f)
    return out


__all__ = ["OrderData", "load", "collect", "scan_text", "scan_packaging", "config_groups",
           "drawing_files", "norm_date", "note_row", "RECEIVED", "INFERRED"]
