"""本厂资料：厂里开出去的单据上「我方」那几样，按公司下发（2026-09-28）。

由来
----
用户：「这个软件不只是给锦绣前程用的，注意写死的内容的边界，不能影响到别的公司使用」，
随后对下面这两件拍板「现在就做」：

- 四份单据模板（加工承揽合同 / 订单 / 订货明细 / Word 大合同）把锦绣前程的厂名、地址、电话、
  开户行、账号、行号、诉讼法院直接印在格子里——换一家厂装上，导出的合同落款和**收款账号**
  都是锦绣前程的；
- 加工要求末尾那段固定话术（此单价含税 / 发货前付清余款 / 如需代办运输运费另计）与
  「中空玻璃没写交期默认 12 天」是代码缺省——别的厂不改配置，就按锦绣前程的规矩出合同。

现在
----
- 模板上这几格是 `{{company_*}}` 占位格（`TEMPLATE_KEYS`），由这里按本厂资料填，
  **模板一打开就先填**（`fill_workbook`），后面的排版、行高估算看到的就是填好的字——
  锦绣前程那份资料填出来，与原先写死在模板里的一字不差。
- 本厂资料 = `config/company.yaml`（查找顺序同别的配置：数据盘那份优先）。用公司账号的机器
  **登录时随另外四份配置一起取回**（`bll/auth/provision._BUNDLE`，服务器按公司放在各家的
  私有目录里）；已经登录过、升级上来还没有这一份的机器，第一次用到时顺手去取一次
  （`ensure_profile`，一个进程只试一次）；没用公司账号的机器照 `config/company.example.yaml`
  填一份放进数据盘的 config 目录。
- 缺哪一格就空着并说清（铁律 3），**绝不拿别家的顶上**。下发的那份带 `server_id` 时要与
  登录的公司对得上，对不上整份拒收（`bll/auth/company_provision.company_matches`）。
- 合同话术：本厂资料的 `contract_wording` > `formats.yaml` 里的老位置 > 空（`contract_wording`）。
  老位置留着当后备：已经装好的锦绣前程机器上，那份 formats.yaml 里写的就是它自己的话术。

诉讼法院是唯一有缺省的一格：它嵌在合同备注的一句话中间（「协商不成，可向…起诉」），
空着这句话就断了。缺省写「供方所在地人民法院」——对哪一家都成立，不编一个具体的法院，
并且在结果里说一句。

2026-09-28 铁律 12（界面上不写提示）：`Filled.note()` 只说缺了哪几格、诉讼法院用的是缺省、
去服务器取没取到；原先每句后面都接一段「用公司账号的机器到设置页「账号与权限」点「刷新配置」
取回……」（`HOW_TO_GET`），删了。
"""

from __future__ import annotations

import re
import sys
import threading
from dataclasses import dataclass, field

from bll.config import load_company_config

#: 模板上的占位符 → (company.yaml 里的字段, 缺了时怎么称呼)。
#: 模板里出现了这张表之外的 `{{company_xxx}}` 也认：取 company.yaml 的 `xxx` 那一格
#: （模板加一格就能用，同 `exports_contract_xls.build_values` 的口径）。
TEMPLATE_KEYS: dict[str, tuple[str, str]] = {
    "company_name": ("name", "厂名"),
    "company_address": ("address", "地址"),
    "company_phone": ("phone", "电话"),
    "company_bank_name": ("bank_name", "开户行"),
    "company_bank_account": ("bank_account", "账号"),
    "company_bank_code": ("bank_code", "开户行行号"),
    "company_word_bank_name": ("word_bank_name", "Word 大合同上的开户行"),
    "company_word_bank_account": ("word_bank_account", "Word 大合同上的账号"),
    "company_court": ("court", "诉讼法院"),
}
#: 没写就退回的那一格：Word 大合同的户头与 Excel 合同是同一个时不用写两遍
_FALLBACK = {"word_bank_name": "bank_name", "word_bank_account": "bank_account"}
#: 诉讼法院没配时印的那句（对哪一家都成立，不编具体法院）
COURT_DEFAULT = "供方所在地人民法院"
#: 合同话术的键（与 formats.yaml 老位置同名）。`order_date_today`（2026-10-16）：合同（2026-10-19 起含订单）的订货时间
#: 填开单当天；`order_numbered`（2026-10-19）：订单「备注」栏的加工要求按「1、2、3」编号；
#: `deposit_percent` / `deposit_round_to`（2026-10-20）：合同原件没写预付定金时按合计的百分之几补一笔、四舍五入取整到多少元
#: （只管加工承揽合同与 Word 大合同；订单与对账单不补），算在 `exports_contract_xls.default_deposit`
WORDING_KEYS = ("price_note", "before_price", "tail", "drop_when_ship", "insulated_lead_days", "insulated_marks",
                "order_date_today", "order_numbered", "deposit_percent", "deposit_round_to")

_PLACEHOLDER_RE = re.compile(r"\{\{\s*(company_[a-z_]+)\s*\}\}")

#: 测试全程关掉（tests/conftest.py 的会话级兜底），别让用例去敲公司服务器
FETCH_ENABLED = True
_fetch_lock = threading.Lock()
_fetch_tried = False
_fetch_said = ""


def is_company_key(key) -> bool:
    """这个占位符是不是本厂那几格（不问模型、不进缺漏确认窗，由这里填）。"""
    return str(key or "").strip().startswith("company_")


def _text(value) -> str:
    text = "" if value is None else str(value).strip()
    return "" if text.upper().startswith("TODO") else text


def profile() -> dict:
    """本厂资料原样（读不出就是空的）。**不去服务器取**——要取用 `ensure_profile`。"""
    try:
        got = load_company_config() or {}
    except Exception as exc:  # noqa: BLE001 - 读不出就当没有，调用方会如实说缺
        print(f"[company] 本厂资料读不出来：{exc!r}", file=sys.stderr, flush=True)
        return {}
    return got if isinstance(got, dict) else {}


def value_of(name: str, prof: dict | None = None) -> str:
    """一格的值：占位的 TODO 当没有；Word 大合同的户头没写就用 Excel 合同那个。"""
    prof = profile() if prof is None else prof
    value = _text(prof.get(name))
    if not value and name in _FALLBACK:
        value = _text(prof.get(_FALLBACK[name]))
    return value


#: 认「这是我方自己的」用的那几格（收件箱的闸门 `bll/inbox/ai_read.own_values` 用的是同一组）
OWN_FIELDS = ("name", "short_name", "tax_id", "address", "phone", "bank_name", "bank_account")


def bare(text) -> str:
    """比「是不是本厂自己的」用：去空白与分隔符（账号有写成「5380 1201 …」「5380-1201-…」的）。"""
    import unicodedata

    return re.sub(r"[\s\-－—_/·.]", "", unicodedata.normalize("NFKC", str(text or "")))


def own_marks(fields=OWN_FIELDS, prof: dict | None = None) -> list[str]:
    """本厂资料里那几格去掉分隔符之后的样子（读不出就是空表；短于 4 个字的不要，免得误伤）。"""
    try:
        prof = profile() if prof is None else prof
        values = [value_of(k, prof) for k in fields]
    except Exception:  # noqa: BLE001 - 本厂资料读不出只是少一道拦截
        return []
    return [b for b in (bare(v) for v in values) if len(b) >= 4]


def ensure_profile() -> dict:
    """本厂资料；这台机器上还没有（连厂名都没有）时，**顺手去公司服务器取一次**。

    已经登录过、升级上来的机器，第一次出单据时在这里补上，不用人去点「刷新配置」。
    一个进程只试一次：取不到就记下原因（`fetch_said`），之后每张单据都照这句说，不再敲服务器。
    """
    global _fetch_tried, _fetch_said
    prof = profile()
    if value_of("name", prof) or not FETCH_ENABLED:
        return prof
    with _fetch_lock:
        if _fetch_tried:
            return profile()
        _fetch_tried = True
        try:
            from bll.auth.provision import fetch_company_profile

            ok, said = fetch_company_profile()
        except Exception as exc:  # noqa: BLE001 - 取不到就当没有，说一句
            print(f"[company] 去服务器取本厂资料出错：{exc!r}", file=sys.stderr, flush=True)
            ok, said = False, "去公司服务器取本厂资料时出错了。"
        _fetch_said = "" if ok else said
    return profile()


def fetch_said() -> str:
    """这个进程里去服务器取本厂资料没取到的原因（取到了、没去取都是空串）。"""
    return _fetch_said


def reset_fetch_state() -> None:
    """让下一次 `ensure_profile` 重新去取（测试用；登录 / 刷新配置之后也该调）。"""
    global _fetch_tried, _fetch_said
    with _fetch_lock:
        _fetch_tried = False
        _fetch_said = ""


def display_name() -> str:
    """本厂全称；没有就是空串。"""
    return value_of("name", ensure_profile())


# ---------------------------------------------------------------- 填模板

@dataclass
class Filled:
    """一张单据上本厂那几格填得怎么样：缺了哪几格、诉讼法院是不是用的缺省。"""

    missing: list[str] = field(default_factory=list)
    court_default: bool = False

    def note(self) -> str:
        """要说给人听的那句话；什么都不缺就是空串。"""
        parts: list[str] = []
        if self.missing:
            names = "、".join(dict.fromkeys(self.missing))
            parts.append(f"本厂资料里没有{names}，单据上这几格空着")
        if self.court_default:
            parts.append(f"本厂资料没配诉讼法院，合同备注里写的是「{COURT_DEFAULT}」")
        if not parts:
            return ""
        # 2026-09-28 铁律 12：只说缺了哪几格、去服务器取没取到（结果与原因），原先接在后面的
        # 「到设置页「账号与权限」点「刷新配置」取回…」那句怎么补（HOW_TO_GET）删了
        return "；".join(parts) + "。" + fetch_said()


def _value_for(key: str, prof: dict, filled: Filled | None) -> str:
    name, zh = TEMPLATE_KEYS.get(key, (key[len("company_"):], key[len("company_"):]))
    value = value_of(name, prof)
    if not value and name == "court":
        if filled is not None:
            filled.court_default = True
        return COURT_DEFAULT
    if not value and filled is not None:
        filled.missing.append(zh)
    return value


def template_values(prof: dict | None = None, filled: Filled | None = None,
                    keys=None) -> dict[str, str]:
    """占位符 → 值（给 Word 大合同那条路：它有自己的逐 run 替换）。

    `keys` 给了就只算这几个（缺了才记进 `filled`）；不给就是 `TEMPLATE_KEYS` 全部，不记缺。"""
    prof = ensure_profile() if prof is None else prof
    if keys is None:
        return {k: _value_for(k, prof, None) for k in TEMPLATE_KEYS}
    return {k: _value_for(k, prof, filled) for k in dict.fromkeys(keys)}


def fill_text(text: str, prof: dict | None = None, filled: Filled | None = None) -> str:
    """把一段文字里的 `{{company_*}}` 换成本厂资料。别的占位符原样留着。"""
    if not text or "{{" not in text:
        return text
    prof = ensure_profile() if prof is None else prof
    return _PLACEHOLDER_RE.sub(lambda m: _value_for(m.group(1), prof, filled), text)


def fill_sheet(ws, *, prof: dict | None = None, filled: Filled | None = None) -> Filled:
    """整张表的本厂占位格换成本厂资料。返回（或累加进）`Filled`。"""
    filled = Filled() if filled is None else filled
    prof = ensure_profile() if prof is None else prof
    for row in ws.iter_rows():
        for cell in row:
            value = cell.value
            if isinstance(value, str) and "{{" in value and _PLACEHOLDER_RE.search(value):
                cell.value = fill_text(value, prof, filled) or None
    return filled


def fill_workbook(wb, *, prof: dict | None = None, filled: Filled | None = None) -> Filled:
    """整个工作簿每一张表的本厂占位格。**模板一打开就调**，别等排完版再填。"""
    filled = Filled() if filled is None else filled
    prof = ensure_profile() if prof is None else prof
    for ws in wb.worksheets:
        fill_sheet(ws, prof=prof, filled=filled)
    return filled


def picture_text(text: str) -> str:
    """给模型看空白原版时，本厂那几格写成「（本厂）」：那是程序填的，不要模型抄，
    也用不着把本厂的开户行账号发给模型。"""
    return _PLACEHOLDER_RE.sub("（本厂）", str(text or ""))


# ---------------------------------------------------------------- 对账单的最低计费面积

#: 最低计费面积的上限（㎡）：比这大的当成配错了（没有厂按「不足 10 ㎡ 算 10 ㎡」计费）
_MAX_MIN_AREA = 10.0


def statement_min_area(prof: dict | None = None) -> float:
    """对账单的最低计费面积（㎡）：不足这么多的按这么多算。没配 / 配错一律 0（按实际面积算）。

    本厂资料 `statement.min_area_m2`。**只有真填过的本厂资料才算数**（同 `contract_wording`）。
    原先这是写死在对账单代码里的 0.5——那是原版那家厂的规矩，别的厂未必这么算，
    而它直接改对账单上的面积与金额（2026-09-28 挪过来）。
    """
    prof = ensure_profile() if prof is None else prof
    if not value_of("name", prof):
        return 0.0
    got = prof.get("statement")
    got = got.get("min_area_m2") if isinstance(got, dict) else None
    if isinstance(got, bool):
        return 0.0
    try:
        m = float(got)
    except (TypeError, ValueError):
        return 0.0
    return m if 0 < m <= _MAX_MIN_AREA else 0.0


# ---------------------------------------------------------------- 产品名称里的本厂缺省

#: 钢化程度只认这两种写法（写错了当没配：认不出的字不往要签章的产品名称里印）
TEMPER_DEFAULTS = ("钢化", "半钢化")
_FILM_COLOR_RE = re.compile(r"^[一-鿿]{1,4}$")


def product_name_defaults(prof: dict | None = None) -> dict:
    """产品名称（玻璃配置）里原件没写、本厂有缺省写法的两样（2026-10-23 比对组组7，用户拍板）：

    - `temper`：夹胶 / 中空玻璃原件一片都没写钢化程度时，每一片写它（「钢化」）；
    - `film_color`：胶片（PVB / SGP / EVA）原件没写颜色时，括号里写它（「透明」→「2.28PVB(透明)」）。

    本厂资料 `product_names` 段（`default_temper` / `film_color`）。没配、配错一律空串 = 照原件写、不补。
    **只有真填过的本厂资料才算数**（同 `contract_wording`）：那是一家厂自己的规矩，不随程序发给别的厂。
    程序照着补（`sheet_facts.canonical_config`），不交给模型猜（铁律 1）。
    """
    prof = ensure_profile() if prof is None else prof
    out = {"temper": "", "film_color": ""}
    if not value_of("name", prof):
        return out
    got = prof.get("product_names")
    if not isinstance(got, dict):
        return out
    temper = got.get("default_temper")
    if isinstance(temper, str) and temper.strip() in TEMPER_DEFAULTS:
        out["temper"] = temper.strip()
    color = got.get("film_color")
    if isinstance(color, str) and _FILM_COLOR_RE.match(color.strip()):
        out["film_color"] = color.strip()
    return out


# ---------------------------------------------------------------- 报价口径

#: 报价那一段的数字项（本厂资料 `quote.*`）：键 → (下限, 上限)；超出范围、写错、写成布尔一律当没配
_QUOTE_NUMBERS = {
    "min_area_m2": (0, _MAX_MIN_AREA),        # 起算面积：单片不足这么多的按这么多算
    "start_price": (0, 10_000_000),           # 整单起步价（元）
    "max_discount_percent": (0, 100),         # 销售在列表价上最多让几个百分点（底价 = 列表价 × (1 − 这个 / 100)）
}


def quote_settings(prof: dict | None = None) -> dict:
    """报价口径（本厂资料 `quote` 段，2026-10-21 独立报价功能）。

    `min_area_m2`、`start_price`、`max_discount_percent`，没配 / 配错就不在返回里（调用方按「没有这一条」处理：
    不设起算面积、不设起步价、底价等于列表价）。报价单上的条款（有效期、付款…）跟报价单导出一起加，
    没有消费方之前不摆旋钮。
    **只有真填过的本厂资料才算数**（同 `contract_wording`）。只看本机这份、不去服务器取——
    报价一改参数就重算，不能每次都等网络。
    """
    prof = profile() if prof is None else prof
    got = prof.get("quote") if value_of("name", prof) else None
    got = got if isinstance(got, dict) else {}
    out: dict = {}
    for key, (lo, hi) in _QUOTE_NUMBERS.items():
        value = got.get(key)
        if value is None or isinstance(value, bool):
            continue
        try:
            num = float(value)
        except (TypeError, ValueError):
            continue
        if lo <= num <= hi and num == num:
            out[key] = num
    return out


# ---------------------------------------------------------------- 合同话术

def contract_wording(legacy: dict | None = None, *, fetch: bool = True) -> dict:
    """加工要求末尾的固定话术与中空默认交期：**本厂资料 > formats.yaml 里的老位置**，逐项取。

    两处都没写的那一项不在返回里——调用方拿代码里的中性缺省（空）垫底。
    `legacy` 是 formats.yaml 的 `contract_wording` 段（调用方读好传进来，这里不再读一遍）。

    **只有真填过的本厂资料才算数**（连厂名都没有的，就是随程序发的那份空白模板）：模板里那一段
    是空的，拿它盖过去，已经装好的机器上 formats.yaml 里原本写着的话术就被静默抹掉了。
    真资料里写了空的（`tail: []`、`insulated_lead_days: 0`）是那家厂明说「不要」，照办。
    `fetch=False`：只看本机这份、不去服务器取（规则窗保存时的提醒那种不该等网络的地方用）。
    """
    prof = ensure_profile() if fetch else profile()
    mine = prof.get("contract_wording") if value_of("name", prof) else None
    mine = mine if isinstance(mine, dict) else {}
    old = legacy if isinstance(legacy, dict) else {}
    out: dict = {}
    for key in WORDING_KEYS:
        for src in (mine, old):
            if key in src and src[key] is not None:
                out[key] = src[key]
                break
    return out
