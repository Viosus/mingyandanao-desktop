"""合同上的产品名称、客户、项目对 ERP 的哪一条（2026-11-17）。

判据只在这里，**确定性、不猜**（铁律 1 / 3）：
- **产品**：名称归一（NFKC 全半角、大小写、去空白、`L0W` 写成 `low`）之后**逐字相等、恰好一个**才算对上；没有或几个 = 摆候选
  （按「+」拆成层、按相同层数排最像的几条；一层都对不上时按字面相近排，2026-11-18），交给人挑。ERP 产品名的写法与我们转出的产品名称同一套（「12mm超白双银Low-e钢化+
  12Ar(结)+…」），差的多是大小写与括号全半角，归一之后多数对得上。
- **客户**：先认合同上带的 ERP 客户编号（本机客户资料 `customers.customer_no`，插件从 ERP 同步来的）；再按名称——ERP 档案的
  全称或简称归一后逐字相等、恰好一家才算；否则摆候选（名称互相包含的）。
- **项目**：这个客户名下项目名称归一后逐字相等、恰好一个才算；否则摆这个客户名下全部项目让人挑（也可以空着）。

人挑过的记进公司库 `form_drafts`（零 DDL、公司共享），键 `erp-map:<种类>:<归一名的 sha1 前 16 位>`，一条一行（两台电脑同时记
不同的名字互不覆盖），下次同一个名字直接对上。记的是 ERP 那一条的编号与名字，ERP 里那一条停用 / 删了就当没记过（重新问）。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

MAP_PREFIX = "erp-map"
_SPACE = re.compile(r"\s+")


def norm(text) -> str:
    """比较用的归一写法：NFKC（全角括号字母变半角）、大小写不分、去空白、L0W（零）当 LOW。"""
    s = unicodedata.normalize("NFKC", str(text or "")).casefold()
    s = _SPACE.sub("", s)
    return s.replace("l0w", "low")


def _layers(name: str) -> list[str]:
    return [p for p in norm(name).split("+") if p]


def _score(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    rest = list(b)
    hit = 0
    for layer in a:
        if layer in rest:
            rest.remove(layer)
            hit += 1
    return hit / max(len(a), len(b))


def map_key(kind: str, name: str, scope: str = "") -> str:
    digest = hashlib.sha1(f"{scope}|{norm(name)}".encode("utf-8")).hexdigest()[:16]
    return f"{MAP_PREFIX}:{kind}:{digest}"


def remembered(conn, kind: str, name: str, scope: str = "") -> dict:
    """人挑过的那一条（{id, name}）；没记过回 {}。"""
    if conn is None or not str(name or "").strip():
        return {}
    from bll.forms import load_draft

    values, _when = load_draft(conn, map_key(kind, name, scope))
    return values if isinstance(values, dict) and values.get("id") not in (None, "") else {}


def remember(conn, kind: str, name: str, chosen_id, chosen_name: str, scope: str = "") -> None:
    """记下人挑的那一条（同一个名字再挑一次就换掉）。"""
    from bll.forms import save_draft
    from bll.store.changelog import actor_name

    save_draft(conn, map_key(kind, name, scope),
               {"name": str(name or ""), "id": chosen_id, "chosen": str(chosen_name or ""), "by": actor_name()},
               title=f"ERP 对应：{name}")


def match_product(name: str, catalog: list[dict], *, conn=None, limit: int = 8) -> dict:
    """{"item": 对上的产品或 None, "candidates": [最像的几条], "how": exact / remembered / ""}。"""
    want = norm(name)
    if not want:
        return {"item": None, "candidates": [], "how": ""}
    by_id = {p.get("ItemID"): p for p in catalog}
    memo = remembered(conn, "p", name)
    if memo and memo.get("id") in by_id:
        return {"item": by_id[memo["id"]], "candidates": [], "how": "remembered"}
    exact = [p for p in catalog if norm(p.get("ItemName")) == want]
    if len(exact) == 1:
        return {"item": exact[0], "candidates": [], "how": "exact"}
    if exact:
        return {"item": None, "candidates": exact[:limit], "how": ""}
    layers = _layers(name)
    scored = sorted(((_score(layers, _layers(p.get("ItemName"))), p) for p in catalog), key=lambda x: -x[0])
    found = [p for s, p in scored[:limit] if s > 0]
    if not found:                       # 层一层都对不上（多一个字、括号写法不同）：按字相近排几条给人挑
        found = _near(want, catalog, limit)
    return {"item": None, "candidates": found, "how": ""}


def _near(want: str, catalog: list[dict], limit: int, floor: float = 0.6) -> list[dict]:
    """归一之后字面相近（difflib 的相似度不低于 `floor`）的几条，最像的在前。只当候选，从不当「对上了」。"""
    from difflib import SequenceMatcher

    scored = []
    for p in catalog:
        ratio = SequenceMatcher(None, want, norm(p.get("ItemName"))).ratio()
        if ratio >= floor:
            scored.append((ratio, p))
    scored.sort(key=lambda x: -x[0])
    return [p for _r, p in scored[:limit]]


def match_customer(name: str, customer_no: str, catalog: list[dict], *, conn=None, limit: int = 8) -> dict:
    """{"item": 对上的客户或 None, "candidates": […], "how": number / exact / remembered / ""}。"""
    no = str(customer_no or "").strip()
    if no:
        for c in catalog:
            if c.get("CTNo") == no:
                return {"item": c, "candidates": [], "how": "number"}
    want = norm(name)
    if not want:
        return {"item": None, "candidates": [], "how": ""}
    by_no = {c.get("CTNo"): c for c in catalog}
    memo = remembered(conn, "c", name)
    if memo and memo.get("id") in by_no:
        return {"item": by_no[memo["id"]], "candidates": [], "how": "remembered"}
    exact = [c for c in catalog if want in (norm(c.get("CTName")), norm(c.get("CTFName")))]
    if len(exact) == 1:
        return {"item": exact[0], "candidates": [], "how": "exact"}
    if exact:
        return {"item": None, "candidates": exact[:limit], "how": ""}
    near = [c for c in catalog if norm(c.get("CTName")) and (want in norm(c.get("CTName")) or norm(c.get("CTName")) in want)]
    return {"item": None, "candidates": near[:limit], "how": ""}


def match_project(name: str, ct_no: str, projects: list[dict], *, conn=None) -> dict:
    """{"item": 对上的项目或 None, "candidates": 这个客户名下全部项目, "how": exact / remembered / ""}。"""
    want = norm(name)
    by_code = {p.get("ProjectCode"): p for p in projects}
    memo = remembered(conn, "j", name, scope=str(ct_no or ""))
    if want and memo and memo.get("id") in by_code:
        return {"item": by_code[memo["id"]], "candidates": [], "how": "remembered"}
    exact = [p for p in projects if want and norm(p.get("ProjectName")) == want]
    if len(exact) == 1:
        return {"item": exact[0], "candidates": [], "how": "exact"}
    return {"item": None, "candidates": exact or list(projects), "how": ""}
