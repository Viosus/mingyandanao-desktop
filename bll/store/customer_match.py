"""客户名怎么对上客户档案（2026-10-25 用户三条里的第 2、3 条）。

用户原话：「在识别客户名称的时候自动从客户的数据库里找对应，找不到名字就先推测是否是某个客户的简写，不是简写就自动新建客户。」
「散户的名称格式是地区+姓名，遇到这个格式的输入时自动问用户这是不是客户名称。」

判法全是程序的（铁律 1，不问模型），一个名字只落四种之一（`resolve`）：
- **exact**：逐字等于某一家的标准名 / 简称 / 别名（同 `customer_overview.match_names` 的口径，只认精确相等）；
- **abbrev**：对不上，但去掉开头的地名与「有限公司 / 玻璃 / 幕墙」这类公司字样之后剩下的核心字（`core`）是某一家名字里
  连着的一截（「冠鲁」对「山东冠鲁建设集团有限公司」），或者反过来某一家的核心字是这个名字里的一截（档案里只记了「冠鲁」，
  合同上写全称）。**只对上一家才算简写**（`customer`）；对上几家是 **ambiguous**（`candidates` 摆出来让人定，一个都不替人挑）；
- **walkin**：对不上任何一家，而名字是「地区 + 姓名」的散户写法（开头是地名表里的地名或「X 市 / X 县 / X 区」，后面两到四个字、
  第一个字是常见的姓、不带公司字样）——**先问人**，不自动建档；
- **new**：对不上、也不像散户写法 → 由调用方自动建档（`customer_link.apply`）；
- **junk**：不是客户名（名字里带「测试 / 样品」、一个汉字都没有、去掉公司字样只剩一两个字、是本厂自己）。

地名表在 `bll/store/cn_places.py`（参考数据），公司字样、测试词、开关在 `config/app.yaml` 的 `customer_match` 段
（`DEFAULTS` 同值；铁律 4）。纯函数，不连库：客户名册由调用方给（`customer_overview._customer_variants` 那一份形状：
`[(标准名, {标准名, 简称, 别名…})]`）。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

EXACT = "exact"
ABBREV = "abbrev"
AMBIGUOUS = "ambiguous"
WALKIN = "walkin"
NEW = "new"
JUNK = "junk"

#: `config/app.yaml` 的 `customer_match` 段的代码层缺省（模板同值，`tests/test_customer_match.py` 钉着）
DEFAULTS: dict = {
    "enabled": True,
    "auto_create": True,
    "min_core_chars": 2,
    "generic_words": ["股份有限公司", "有限责任公司", "有限公司", "集团公司", "分公司", "总公司", "集团", "公司", "厂",
                      "玻璃", "幕墙", "门窗", "建材", "装饰", "装修", "工程", "科技", "商行", "商贸", "贸易", "实业",
                      "制品", "中心", "合作社", "建设", "建筑", "家居", "新材料", "材料", "国际", "发展", "节能", "工业",
                      "工贸", "经贸", "技术", "深加工", "加工", "安装", "钢化", "中空", "夹胶", "门业", "窗业", "店"],
    "junk_words": ["测试", "样品", "备片", "样例", "示例", "test", "待定", "未知", "临时"],
    "extra_places": [],
}

_HAN = re.compile(r"[一-鿿]")
#: 名字开头带行政后缀的地名：「青县」「张店区」「沧州市」（一到三个字 + 后缀）
_ADMIN_SUFFIX = "市县区镇乡旗州"
_ADMIN_PLACE_RE = re.compile(r"^([一-鿿]{1,3}(?:市|县|区|镇|乡|旗|州))")
#: 括号与常见分隔，归一时去掉
_PUNCT_RE = re.compile(r"[\s()（）\[\]【】·・,，.。、;；:：\-—_/\\|'\"“”‘’]+")


@dataclass
class Match:
    """`resolve` 的结果。"""

    name: str                      # 问的那个名字（原样）
    kind: str                      # exact / abbrev / ambiguous / walkin / new / junk
    customer: str = ""             # 对上的那一家的标准名（exact / abbrev）
    candidates: list = field(default_factory=list)   # ambiguous：可能是哪几家（标准名）
    why: str = ""                  # junk：为什么不是客户名；walkin：认出的地区与姓名
    place: str = ""                # walkin：地区
    person: str = ""               # walkin：姓名


def load_params(cfg: dict | None = None) -> dict:
    """`customer_match` 段逐项覆盖缺省。不传 cfg 就现读 app.yaml（铁律 4）；读坏按缺省。"""
    if cfg is None:
        try:
            from bll.config import load_app_config

            cfg = load_app_config() or {}
        except Exception:  # noqa: BLE001 - 配置坏了按缺省走
            cfg = {}
    section = (cfg or {}).get("customer_match") if isinstance(cfg, dict) else None
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    if isinstance(section, dict):
        for key in DEFAULTS:
            if section.get(key) is not None:
                out[key] = section[key]
    out["enabled"] = _truthy(out["enabled"])
    out["auto_create"] = _truthy(out["auto_create"])
    try:
        out["min_core_chars"] = max(1, min(10, int(out["min_core_chars"])))
    except (TypeError, ValueError):
        out["min_core_chars"] = DEFAULTS["min_core_chars"]
    for key in ("generic_words", "junk_words", "extra_places"):
        raw = out[key]
        out[key] = ([str(x).strip() for x in raw if str(x).strip()] if isinstance(raw, (list, tuple))
                    else list(DEFAULTS[key]))
    return out


def _truthy(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "no", "off", "否", "")
    return bool(value)


def norm(name) -> str:
    """比较用的写法：NFKC、去空白与括号标点、casefold。"""
    s = unicodedata.normalize("NFKC", str(name or ""))
    return _PUNCT_RE.sub("", s).casefold()


def places(params: dict | None = None) -> tuple[str, ...]:
    from bll.store.cn_places import all_places

    return all_places((params or {}).get("extra_places") or ())


def place_prefix(name: str, params: dict | None = None) -> str:
    """名字开头的地名（地名表里最长的那个，或「X 市 / X 县 / X 区」）；没有回空串。可能连着两级（「河北沧州…」）只认第一级。"""
    text = norm(name)
    for p in places(params):
        if text.startswith(p.casefold()) and len(text) > len(p):
            # 地名后面紧跟着行政后缀（「沧州市李强」）：连后缀一起算地名
            tail = text[len(p):]
            if tail and tail[0] in _ADMIN_SUFFIX and len(tail) > 1:
                return text[:len(p) + 1]
            return p
    got = _ADMIN_PLACE_RE.match(text)
    if got and len(text) > len(got.group(1)):
        return got.group(1)
    return ""


def _without_generic(text: str, params: dict) -> str:
    words = sorted({norm(w) for w in params.get("generic_words") or () if norm(w)}, key=len, reverse=True)
    for w in words:
        text = text.replace(w, "")
    return text


def strip_places(text: str, params: dict | None = None) -> str:
    """去掉开头连着的几级地名（「河北沧州青县」）。**去掉之后剩下的核心字不够 `min_core_chars` 个汉字就不去**：
    「金昌达」开头两个字正好是甘肃的「金昌」，去了只剩一个「达」——那是名字不是地名（实测踩到）。"""
    params = params or DEFAULTS
    floor = int(params.get("min_core_chars") or 2)
    out = text
    for _ in range(3):
        p = place_prefix(out, params)
        if not p:
            break
        rest = out[len(p):]
        if len(_HAN.findall(_without_generic(rest, params))) < floor:
            break
        out = rest
    return out


def core(name: str, params: dict | None = None) -> str:
    """一个名字的核心字：去掉开头的地名、去掉公司字样（长词先去）。「山东冠鲁建设集团有限公司」→「冠鲁」。"""
    params = params or DEFAULTS
    return _without_generic(strip_places(norm(name), params), params)


def is_junk(name: str, params: dict | None = None, *, own=()) -> str:
    """不是客户名的理由；是客户名回空串。`own`：本厂自己的名字（几种写法），逐字相等或核心字相同的不当客户。"""
    params = params or DEFAULTS
    raw = str(name or "").strip()
    text = norm(raw)
    if not text:
        return "空着"
    if not _HAN.search(text):
        return "名字里没有汉字"
    for w in params.get("junk_words") or ():
        if w and norm(w) in text:
            return f"名字里带「{w}」"
    mine = {norm(o) for o in own if str(o or "").strip()}
    if text in mine or (core(raw, params) and core(raw, params) in {core(o, params) for o in own if str(o).strip()}):
        return "是本厂自己"
    if len(_HAN.findall(core(raw, params))) < 2:
        # 去掉地名与公司字样只剩一个字或一个字都不剩（「玻璃公司A」「山东玻璃有限公司」）：认不出是哪一家，不建档、不推简写
        return "去掉地名与公司字样之后不到两个字"
    return ""


def walkin_pattern(name: str, params: dict | None = None) -> tuple[str, str]:
    """「地区 + 姓名」的散户写法：回 (地区, 姓名)；不是回 ("", "")。
    地名后面两到三个字（复姓打头的许四个字）、全是汉字、不带公司字样、本身不是地名。

    **只看格式，不看第一个字是不是常见的姓**（2026-10-26 真跑「沧州多智军」：「多」不在常见姓里，第一版因此没问、直接建了档——
    用户的口径是「格式是地区+姓名」）。代价是「廊坊顺捷」这种地名加两个字的公司简称也会被问一句是不是客户名称；问一句比
    悄悄建一户档案轻。"""
    from bll.store.cn_places import COMPOUND_SURNAMES

    params = params or DEFAULTS
    raw = norm(name)
    place = place_prefix(raw, params)
    if not place:
        return "", ""
    rest = raw[len(place):]
    if not all(_HAN.match(ch) for ch in rest):
        return "", ""
    if len(rest) == 4 and not any(rest.startswith(c) for c in COMPOUND_SURNAMES):
        return "", ""
    if not (2 <= len(rest) <= 4):
        return "", ""
    if any(norm(w) and norm(w) in rest for w in params.get("generic_words") or ()):
        return "", ""
    if place_prefix(rest, params) or rest.casefold() in {p.casefold() for p in places(params)}:
        return "", ""
    return place, rest


def _abbrev_hits(name: str, variants, params: dict) -> list[str]:
    """按核心字对上的那几家（标准名，去重、按名册顺序）。"""
    floor = int(params.get("min_core_chars") or 2)
    mine = core(name, params)
    full = norm(name)
    hits: list[str] = []
    for std, writings in variants or ():
        std = str(std or "")
        if not std:
            continue
        found = False
        for w in writings or ():
            w_full = norm(w)
            if not w_full:
                continue
            if len(mine) >= floor and mine in w_full:
                found = True
                break
            theirs = core(w, params)
            if len(theirs) >= floor and theirs in full:
                found = True
                break
        if found and std not in hits:
            hits.append(std)
    return hits


def resolve(name: str, variants, params: dict | None = None, *, own=()) -> Match:
    """一个客户名落在哪一种（见文件头）。`variants` = `[(标准名, {写法…})]`。"""
    params = params or load_params()
    raw = str(name or "").strip()
    text = norm(raw)
    # 逐字对上档案的先算（档案里登记过的名字就是客户，哪怕它看着像测试名、像地名）
    for std, writings in variants or ():
        if text and any(norm(w) == text for w in writings or ()):
            return Match(raw, EXACT, customer=str(std))
    why = is_junk(raw, params, own=own)
    if why:
        return Match(raw, JUNK, why=why)
    if not params.get("enabled", True):
        return Match(raw, NEW)
    hits = _abbrev_hits(raw, variants, params)
    if len(hits) == 1:
        return Match(raw, ABBREV, customer=hits[0])
    if len(hits) > 1:
        return Match(raw, AMBIGUOUS, candidates=hits)
    place, person = walkin_pattern(raw, params)
    if place:
        return Match(raw, WALKIN, why=f"像是「地区 + 姓名」的散户写法（{place} + {person}）", place=place, person=person)
    return Match(raw, NEW)


# ---------------------------------------------------------------- 写别名（唯一会写库的一处）

def add_alias(conn, customer_name: str, alias: str) -> bool:
    """给客户档案加一个别名（写进 `customers.aliases_json`）；已经有了、或别名就是标准名 / 简称回 False。不提交以外的事。"""
    import json

    alias = " ".join(str(alias or "").split())
    row = conn.execute("SELECT id, name, short_name, aliases_json FROM customers WHERE name = ?",
                       (str(customer_name or "").strip(),)).fetchone()
    if row is None or not alias:
        return False
    if alias in (str(row["name"] or ""), str(row["short_name"] or "")):
        return False
    try:
        aliases = json.loads(row["aliases_json"] or "[]")
    except (TypeError, ValueError):
        aliases = []
    if not isinstance(aliases, list):
        aliases = []
    if alias in [str(a) for a in aliases]:
        return False
    aliases.append(alias)
    from bll import clock

    conn.execute("UPDATE customers SET aliases_json = ?, updated_at = ? WHERE id = ?",
                 (json.dumps(aliases, ensure_ascii=False), clock.now_str(), int(row["id"])))
    conn.commit()
    return True


__all__ = ["Match", "DEFAULTS", "EXACT", "ABBREV", "AMBIGUOUS", "WALKIN", "NEW", "JUNK",
           "load_params", "norm", "core", "is_junk", "walkin_pattern", "place_prefix", "resolve", "add_alias"]
