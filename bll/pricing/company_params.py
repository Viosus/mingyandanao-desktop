"""成本模型系数、舍入口径、起算面积 / 起步价 / 让价上限：按公司存在公司库里，工厂自己在设置里改（2026-12-03）。

由来
----
用户 2026-12-03 问「换公司的时候能不能用通用的维护方法」，查下来价表格子早就按公司存在公司库里，而这几样不是：
- 成本模型系数（利润系数按厚度 × 长边那张表、取材率、破损率、镀膜 ÷0.7、宽长上限）与舍入口径存在**每台电脑**的
  `config/pricing.yaml`，随程序发的模板里写的还是锦绣前程价格表上的数——别的厂装上就照锦绣前程的利润系数算、一句话不说，
  同一台电脑换公司登录系数还是上一家的；
- 起算面积 / 起步价 / 让价上限在服务器上的本厂资料（`company.yaml` 的 `quote`），厂里自己改不了。
用户拍板：「三处不行的地方都需要行，工厂不能自己改不了各种价格」；谁能改：「管理员 + 授权的人」（`caps.PRICE_EDIT`）。

存在哪（零 DDL）
---------------
公司库 `price_rules` 里成本模型那本的**一行**：名字 `ROW_NAME`，`condition_json` = `{"params_of": "quote", "params": {...},
"history": [...]}`。**没有 `charge`**——它不是价表格子：`cost_model.load_cost_cells`、`price_updates.book_cells`、
`merge_seed` 都不碰它（它们只认带 charge 的行）。还没有成本模型那本的厂，第一次保存时先建那一本（空的）。

`params` 三段：
- `rounding`：policy（exact 照员工 Excel 面积不取整 / area_first 面积先取整）、area_decimals、amount_decimals、area_step_m2；
- `cost_model`：enabled、density_t_per_m3、breakage_rate、yield_rate_default / min / max、coating_markup_divisor、
  max_width_mm、max_length_mm、tier_round（价表上没有的间隔条宽度 / 胶片厚度往上 / 往下靠一档，或不靠）、profit（利润系数表）；
- `quote`：min_area_m2、start_price、max_discount_percent。

2026-12-04（报价改版，用户一次给的八条）：利润系数不再按厚度 × 长边查表，改成报价时那一个框（`cost.py`）——这里只留
**缺省利润系数**（框里先填它）；另加三道阀门（薄于多少按多少算、厚于多少交给人、胶片超过多长要拼接）与「没写颜色按」。
这五格存在那一行 `condition_json` 顶层的 **`params_ext`**（不进 `params`）：1.27.0 及以前的客户端存表单时只换 `params`、
而且按它认得的格子重建，放进 `params` 会被它们一存就抹掉；它们的利润系数表（`params.cost_model.profit`）新客户端存的时候原样带过去，
还没升级的电脑照旧按它算。

读的先后（`effective`）
---------------------
每一段每一格：**公司库这一行写了的** > 这台电脑的 `pricing.yaml`（老机器装机那天铺的；随包模板只留通用结构，各家的数都空着）
/ 本厂资料 `quote` 段。利润系数表整张算一格（公司库写了就整张用公司库的）。读不出公司库就当没有、照本机的算，不拦报价。

改（`save`）
-----------
只给有「维护价格」的人（管理员恒有，单机模式恒有）。先核（`problems`），核不过一格都不写；改了哪几项记进那一行的 `history`
（哪天、谁、改了哪几项的名字，**不记价钱**）。更改记录（change_log）不记：它谁都看得到（同价表格子改价那条口径）。

纯 bll、零 Qt（铁律 9）；会上屏的话只说结果与原因（铁律 12）。电脑版设置页与网页版设置页同一份。
"""

from __future__ import annotations

import copy
import json
import logging

log = logging.getLogger(__name__)

ROW_NAME = "成本模型系数"
PARAMS_OF = "quote"
HISTORY_KEEP = 50

#: 表单那几格：(段, 键, 名字, 种类)。种类：num 数（可空）、int 整数、choice 下拉、bool 开关
FIELDS = (
    ("cost_model", "enabled", "用成本模型自动算价", "bool"),
    ("cost_model", "density_t_per_m3", "玻璃密度（吨/m³）", "num"),
    ("cost_model", "breakage_rate", "破损率系数", "num"),
    ("cost_model", "yield_rate_default", "取材率", "num"),
    ("cost_model", "yield_rate_min", "取材率下限", "num"),
    ("cost_model", "yield_rate_max", "取材率上限", "num"),
    ("cost_model", "coating_markup_divisor", "镀膜系数（表价 ÷ 它）", "num"),
    ("cost_model", "max_width_mm", "短边上限（mm）", "num"),
    ("cost_model", "max_length_mm", "长边上限（mm）", "num"),
    # 名字不超过 12 个字（2026-12-04 本厂参数成了报价页上的一页，铁律 12 的名字长度照查）
    ("cost_model", "tier_round", "价表缺档时", "choice"),
    # 2026-12-04：存在 `params_ext`（见文件头）
    ("cost_model", "profit_default", "缺省利润系数", "num"),
    ("cost_model", "thin_as_mm", "薄于多少按多少算（mm）", "num"),
    ("cost_model", "thick_manual_above_mm", "厚于多少交给人（mm）", "num"),
    ("cost_model", "film_splice_over_mm", "超过多长拼接胶片（mm）", "num"),
    ("cost_model", "unnamed_glass", "没写颜色按", "choice"),
    ("rounding", "policy", "面积怎么算", "choice"),
    ("rounding", "area_decimals", "面积保留几位", "int"),
    ("rounding", "amount_decimals", "金额保留几位", "int"),
    ("rounding", "area_step_m2", "面积进位步长（㎡）", "num"),
    ("quote", "min_area_m2", "起算面积（㎡）", "num"),
    ("quote", "start_price", "整单起步价（元）", "num"),
    ("quote", "max_discount_percent", "让价上限（%）", "num"),
)
#: 下拉的几项：(码, 名字)
CHOICES = {
    ("cost_model", "tier_round"): (("up", "往上靠一档"), ("down", "往下靠一档"), ("none", "不靠，算不出")),
    ("rounding", "policy"): (("exact", "面积不取整（照员工的 Excel）"), ("area_first", "面积先取整再乘单价")),
    ("cost_model", "unnamed_glass"): (("超白", "超白"), ("白玻", "白玻")),
}
#: 存在 `params_ext` 的那几格（2026-12-04，见文件头）
EXT_KEYS = frozenset({"profit_default", "thin_as_mm", "thick_manual_above_mm", "film_splice_over_mm", "unnamed_glass"})
#: 利润系数表的列：(键, 名字)
PROFIT_COLUMNS = (("thickness_min", "厚度下限mm"), ("thickness_max", "厚度上限mm"),
                  ("length_min_mm", "长边下限mm"), ("length_max_mm", "长边上限mm"), ("factor", "利润系数"))
SECTIONS = ("rounding", "cost_model", "quote")
#: 取值范围（核的时候用）：(下限, 上限, 下限开不开)
_RANGES = {
    "density_t_per_m3": (0, 10, True), "breakage_rate": (0, 1, True), "yield_rate_default": (0, 1, True),
    "yield_rate_min": (0, 1, True), "yield_rate_max": (0, 1, True), "coating_markup_divisor": (0, 10, True),
    "max_width_mm": (0, 100000, True), "max_length_mm": (0, 100000, True), "area_decimals": (0, 6, False),
    "amount_decimals": (0, 6, False), "area_step_m2": (0, 100, False), "min_area_m2": (0, 100, False),
    "start_price": (0, 10_000_000, False), "max_discount_percent": (0, 100, False),
    "profit_default": (0, 1, True), "thin_as_mm": (0, 100, False), "thick_manual_above_mm": (0, 1000, False),
    "film_splice_over_mm": (0, 100000, False),
}

#: 结果那几句（铁律 12）
SAVED = "已存进公司库，全公司下一次报价起按新的算。"
UNCHANGED = "和原来一样，没有改。"
NO_DB = "连不上公司库，没有存。"


def _label(section: str, key: str) -> str:
    for s, k, name, _kind in FIELDS:
        if s == section and k == key:
            return name
    return key


def _kind(section: str, key: str) -> str:
    for s, k, _name, kind in FIELDS:
        if s == section and k == key:
            return kind
    return "num"


def _cond(raw) -> dict:
    try:
        got = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


# ---------------------------------------------------------------- 读

def is_params_row(row: dict) -> bool:
    """price_rules 的一行是不是「成本模型系数」这一行（不是价表格子、也不是加价规则）。"""
    return _cond((row or {}).get("condition_json")).get("params_of") == PARAMS_OF


def _cost_book(conn) -> int | None:
    from bll.pricing.cost_model import COST_BOOK_NAME

    row = conn.execute("SELECT id FROM price_books WHERE name = ? ORDER BY id DESC LIMIT 1",
                       (COST_BOOK_NAME,)).fetchone()
    return None if row is None else int(row["id"])


def _row(conn) -> tuple[int, dict] | None:
    """公司库里那一行：(编号, condition_json)。没有回 None。"""
    book = _cost_book(conn)
    if book is None:
        return None
    for r in conn.execute("SELECT id, condition_json FROM price_rules WHERE price_book_id = ? AND name = ?"
                          " ORDER BY id DESC", (book, ROW_NAME)):
        cond = _cond(r["condition_json"])
        if cond.get("params_of") == PARAMS_OF and not cond.get("charge"):
            return int(r["id"]), cond
    return None


def stored(conn) -> dict:
    """公司库里存着的那一份（三段；没有就是空的）。读不出当没有。"""
    try:
        got = _row(conn)
    except Exception as exc:  # noqa: BLE001 - 读不出就照本机的算，不拦报价
        log.warning("读成本模型系数失败：%r", exc)
        return {}
    if got is None:
        return {}
    return _clean(_merged(got[1]))


def _merged(cond: dict) -> dict:
    """那一行的 `params` 与 `params_ext`（2026-12-04）合成一份三段的。"""
    params = cond.get("params") if isinstance(cond.get("params"), dict) else {}
    out = {sec: dict(v) for sec, v in params.items() if isinstance(v, dict)}
    ext = cond.get("params_ext") if isinstance(cond.get("params_ext"), dict) else {}
    for sec, v in ext.items():
        if isinstance(v, dict):
            out.setdefault(sec, {}).update(v)
    return out


def machine() -> dict:
    """这台电脑上的那一份：pricing.yaml 的 rounding / cost_model + 本厂资料的 quote 段。"""
    try:
        from bll.config import load_pricing_config

        cfg = load_pricing_config() or {}
    except Exception:  # noqa: BLE001 - 配置坏了当没有
        cfg = {}
    out = {"rounding": dict(cfg.get("rounding") or {}) if isinstance(cfg.get("rounding"), dict) else {},
           "cost_model": dict(cfg.get("cost_model") or {}) if isinstance(cfg.get("cost_model"), dict) else {},
           "quote": {}}
    try:
        from bll.company import quote_settings

        out["quote"] = dict(quote_settings())
    except Exception as exc:  # noqa: BLE001 - 本厂资料读不出就当没配
        log.warning("本厂资料的报价口径读不出来：%r", exc)
    return out


def effective(conn=None) -> dict:
    """报价用的那一份（见文件头「读的先后」）。`cost_model` 里多一格 `_where`（计算明细里写系数是从哪儿来的）。"""
    base = machine()
    db = stored(conn) if conn is not None else {}
    out = {}
    for sec in SECTIONS:
        merged = dict(base.get(sec) or {})
        mine = db.get(sec) or {}
        merged.update({k: v for k, v in mine.items() if v is not None})
        out[sec] = merged
    out["cost_model"]["_where"] = "公司库 成本模型系数" if db.get("cost_model") else "pricing.yaml cost_model"
    return out


def form_values(conn) -> dict:
    """设置页表单摆的：现在报价用的那一份（三段，去掉 `_where`）+ 这一份是不是已经存进了公司库。"""
    eff = effective(conn)
    eff["cost_model"].pop("_where", None)
    eff["_stored"] = bool(stored(conn))
    return eff


# ---------------------------------------------------------------- 核

def _num(value):
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        v = float(str(value).replace(",", "").replace("，", "").strip())
    except (TypeError, ValueError):
        raise ValueError(str(value)) from None
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(str(value))
    return int(v) if v == int(v) and abs(v) < 1e12 else v


def _clean(params: dict) -> dict:
    """只留认得的段与键；数照数存、空的不存。认不出的值原样丢掉（`problems` 负责说哪一格不对）。"""
    out: dict = {}
    for sec in SECTIONS:
        got = params.get(sec)
        if not isinstance(got, dict):
            continue
        clean: dict = {}
        for s, key, _name, kind in FIELDS:
            if s != sec or key not in got:
                continue
            v = got[key]
            if kind == "bool":
                if isinstance(v, bool):
                    clean[key] = v
                elif str(v).strip().lower() in ("1", "true", "yes", "是", "开"):
                    clean[key] = True
                elif str(v).strip().lower() in ("0", "false", "no", "否", "关"):
                    clean[key] = False
            elif kind == "choice":
                codes = [c for c, _n in CHOICES[(sec, key)]]
                if str(v or "").strip() in codes:
                    clean[key] = str(v).strip()
            else:
                try:
                    n = _num(v)
                except ValueError:
                    continue
                if n is not None:
                    clean[key] = int(n) if kind == "int" else n
        if sec == "cost_model" and isinstance(got.get("profit"), list):
            rows = []
            for row in got["profit"]:
                if not isinstance(row, dict):
                    continue
                r = {}
                for key, _name in PROFIT_COLUMNS:
                    try:
                        n = _num(row.get(key))
                    except ValueError:
                        n = None
                    if n is not None:
                        r[key] = n
                if r.get("factor") is not None:
                    rows.append(r)
            clean["profit"] = rows
        if clean:
            out[sec] = clean
    return out


def problems(params: dict) -> list[str]:
    """核一份交来的（表单上填的）：空列表 = 可以存。"""
    bad: list[str] = []
    for sec in SECTIONS:
        got = params.get(sec) if isinstance(params.get(sec), dict) else {}
        for s, key, name, kind in FIELDS:
            if s != sec or key not in got:
                continue
            v = got[key]
            if kind in ("bool",):
                continue
            if kind == "choice":
                if str(v or "").strip() not in [c for c, _n in CHOICES[(sec, key)]]:
                    bad.append(f"「{name}」不认得「{v}」。")
                continue
            try:
                n = _num(v)
            except ValueError:
                bad.append(f"「{name}」要是数。")
                continue
            if n is None:
                continue
            if kind == "int" and n != int(n):
                bad.append(f"「{name}」要是整数。")
                continue
            lo, hi, open_lo = _RANGES.get(key, (None, None, False))
            if lo is not None and (n <= lo if open_lo else n < lo):
                bad.append(f"「{name}」要大于 {lo}。" if open_lo else f"「{name}」不能小于 {lo}。")
            elif hi is not None and n > hi:
                bad.append(f"「{name}」不能大于 {hi}。")
        if sec == "cost_model":
            try:
                lo_y, hi_y = _num(got.get("yield_rate_min")), _num(got.get("yield_rate_max"))
            except ValueError:
                lo_y = hi_y = None
            if lo_y is not None and hi_y is not None and lo_y > hi_y:
                bad.append("「取材率下限」大于「取材率上限」。")
            for i, row in enumerate(got.get("profit") or [], 1):
                if not isinstance(row, dict):
                    continue
                vals = {}
                for key, name in PROFIT_COLUMNS:
                    try:
                        vals[key] = _num(row.get(key))
                    except ValueError:
                        bad.append(f"利润系数第 {i} 行「{name}」要是数。")
                        vals[key] = None
                if not any(v is not None for v in vals.values()):
                    continue
                f = vals.get("factor")
                if f is None or not 0 < f <= 1:
                    bad.append(f"利润系数第 {i} 行「利润系数」要在 0 到 1 之间。")
                for lo_k, hi_k, word in (("thickness_min", "thickness_max", "厚度"),
                                         ("length_min_mm", "length_max_mm", "长边")):
                    a, b = vals.get(lo_k), vals.get(hi_k)
                    if a is not None and b is not None and a > b:
                        bad.append(f"利润系数第 {i} 行{word}下限大于上限。")
    return bad


def changed_labels(old: dict, new: dict) -> list[str]:
    """两份之间改了哪几项（名字，给历史与结果那一句用；不带价钱）。"""
    out: list[str] = []
    for s, key, name, _kind in FIELDS:
        a = (old.get(s) or {}).get(key)
        b = (new.get(s) or {}).get(key)
        if a != b:
            out.append(name)
    if ((old.get("cost_model") or {}).get("profit") or []) != ((new.get("cost_model") or {}).get("profit") or []):
        out.append("利润系数表")
    return out


# ---------------------------------------------------------------- 改

def _actor() -> str:
    try:
        from bll.pricing.price_updates import _actor as who  # noqa: PLC2701 - 同一份「谁改的」

        return who()
    except Exception:  # noqa: BLE001
        return ""


def ensure_cost_book(conn) -> int:
    """成本模型那本；还没有就建一本空的（新公司第一次存系数 / 加第一格时）。不提交，调用方提交。"""
    from bll.pricing.cost_model import COST_BOOK_NAME

    book = _cost_book(conn)
    if book is not None:
        return book
    cur = conn.execute("INSERT INTO price_books(name, customer_id, valid_from, valid_to, enabled, note)"
                       " VALUES(?, NULL, '', '', 1, ?)", (COST_BOOK_NAME, "在设置里建的"))
    return int(cur.lastrowid)


def save(conn, params: dict, *, note: str = "") -> tuple[bool, str]:
    """把表单上那一份存进公司库（整份替换那一行的 params）。回 (成没成, 一句)。"""
    from bll.pricing.books import NO_PRICE_EDIT, can_edit_prices

    if not can_edit_prices():
        return False, NO_PRICE_EDIT
    bad = problems(params or {})
    if bad:
        return False, bad[0]
    new = _clean(params or {})
    got = _row(conn)
    old = _clean(_merged(got[1]) if got else {})
    # 利润系数表 2026-12-04 起表单上没有了：存着的照原样带过去（还没升级的电脑照它算）
    old_profit = (old.get("cost_model") or {}).get("profit")
    if old_profit is not None and "profit" not in ((params or {}).get("cost_model") or {}):
        new.setdefault("cost_model", {})["profit"] = old_profit
    if got is not None and new == old:
        return False, UNCHANGED
    from bll import clock

    labels = changed_labels(old if got else {}, new) or ["全部"]
    cond = copy.deepcopy(got[1]) if got else {"params_of": PARAMS_OF}
    cond["params_of"] = PARAMS_OF
    cond.pop("charge", None)
    ext = {k: v for k, v in (new.get("cost_model") or {}).items() if k in EXT_KEYS}
    base = {sec: {k: v for k, v in vals.items() if not (sec == "cost_model" and k in EXT_KEYS)}
            for sec, vals in new.items()}
    cond["params"] = {sec: vals for sec, vals in base.items() if vals}
    if ext:
        cond["params_ext"] = {"cost_model": ext}
    else:
        cond.pop("params_ext", None)
    hist = [h for h in (cond.get("history") or []) if isinstance(h, dict)]
    entry = {"at": clock.now_str()[:16], "by": _actor(), "changed": labels}
    if note:
        entry["note"] = note
    hist.append(entry)
    cond["history"] = hist[-HISTORY_KEEP:]
    text = json.dumps(cond, ensure_ascii=False)
    if got is None:
        book = ensure_cost_book(conn)
        conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq, note)"
                     " VALUES(?,?,?,?,?,1,0,?)", (book, ROW_NAME, "params", 0, text, "成本模型系数"))
    else:
        conn.execute("UPDATE price_rules SET condition_json = ? WHERE id = ?", (text, got[0]))
    conn.commit()
    return True, f"{SAVED}改了：{'、'.join(labels)}。"


def history_lines(conn) -> list[str]:
    """改动记录，新的在前：「2026-12-03 10:30 张三：改了取材率、利润系数表」。"""
    got = _row(conn)
    if got is None:
        return []
    out = []
    for h in reversed([h for h in (got[1].get("history") or []) if isinstance(h, dict)]):
        what = "、".join(str(x) for x in (h.get("changed") or []))
        note = f"（{h['note']}）" if h.get("note") else ""
        out.append(f"{h.get('at') or ''} {h.get('by') or ''}：改了{what}{note}".strip())
    return out
