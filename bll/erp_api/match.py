"""合同上的产品名称、客户、项目对 ERP 的哪一条（2026-11-17）。

判据只在这里，**确定性、不猜**（铁律 1 / 3）：
- **产品**：名称归一（NFKC 全半角、大小写、去空白、`L0W` 写成 `low`、层外面的分组括号去掉）之后**逐字相等、恰好一个**才算对上；
  **中空产品而合同上写了胶深**（2026-12-04 用户：「胶深也需要能新建啊，所有在erp里可以新建的都需要能新建」）：ERP 里同一个名字按胶深
  各建一个（名字一样，编号末尾「-18」「-12」），所以认的是**名字 + 胶深**——编号末尾正是这个胶深的恰好一个才算；同名的胶深都不对，
  摆出来当候选、也能新建这个胶深的那一个（原先同名只有一个时不看胶深照用，胶深不对的产品就这么录出去了、也建不了对的）；没有或几个 = 摆候选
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

from bll.quote_core.glass_name import is_spacer_segment

MAP_PREFIX = "erp-map"
_SPACE = re.compile(r"\s+")
_GLUE_TAIL = re.compile(r"-(\d+(?:\.\d+)?)$")


def is_gas(leaf) -> bool:
    """产品的这一层是不是中空层（「12A」「16Ar…」「12空气」「9mm铝条氩气」「12mm暖边」）：产品里有这一层，合同上的胶深才是
    产品的事（`new_product` 认层也用它）。判据只在 `quote_core.glass_name.is_spacer_segment`（2026-12-07，原先这里一份正则只认
    「数字 + A / Ar / 空气 / 氩气」，「9mm铝条氩气」被当成一片玻璃）。"""
    return is_spacer_segment(str(leaf or ""))


def glue_of(item_no) -> str:
    """ERP 产品编号末尾的胶深（「T12(SY)+12Ar(结)+T12(SC)-14」里的 14）；没有回空串。"""
    m = _GLUE_TAIL.search(str(item_no or "").strip())
    return m.group(1) if m else ""


def glue_applies(name, glue) -> bool:
    """合同上的胶深管不管这个产品：写了胶深、产品里有中空层。"""
    return bool(str(glue or "").strip()) and any(is_gas(leaf) for leaf in leaves(name))


def product_scope(name, glue) -> str:
    """记人挑的产品时分开记的那一格（`remember` / `remembered` 的 scope）：胶深管得着的按胶深分开记，管不着的不分。"""
    return f"hj{str(glue).strip()}" if glue_applies(name, glue) else ""


def same_product(item: dict, name, glue="") -> bool:
    """ERP 这一条是不是「这个名字（胶深管得着时连胶深）」的产品。"""
    if product_key(item.get("ItemName")) != product_key(name):
        return False
    return not glue_applies(name, glue) or glue_of(item.get("ItemNo")) == str(glue).strip()


def norm(text) -> str:
    """比较用的归一写法：NFKC（全角括号字母变半角）、大小写不分、去空白、L0W（零）当 LOW。"""
    s = unicodedata.normalize("NFKC", str(text or "")).casefold()
    s = _SPACE.sub("", s)
    return s.replace("l0w", "low")


_GROUP_OPEN, _GROUP_CLOSE = "(（", ")）"


def leaves(name) -> list[str]:
    """产品名按「+」拆成各层，层外面套着的**分组括号**去掉（2026-11-18）：夹层中空在 ERP 里写成「(8mm…+1.52PVB(透明)+8mm…)+16A…」，
    名字里还常见只剩半边的「8mm超白钢化+1.52PVB(透明)+8mm超白钢化)+16A黑铝(结)+…」；层自己的括号（「1.52PVB(透明)」「(结)」）不动。"""
    out = []
    for token in str(name or "").split("+"):
        t = token.strip()
        if t[:1] in _GROUP_OPEN and t[1:2].isdigit():
            t = t[1:].strip()
        while t and t[-1] in _GROUP_CLOSE and (
                sum(t.count(c) for c in _GROUP_OPEN) < sum(t.count(c) for c in _GROUP_CLOSE)):
            t = t[:-1].strip()
        out.append(t)
    return out


def product_key(name) -> str:
    """比产品名用的写法：去掉分组括号再归一（`leaves` + `norm`）。"""
    return norm("+".join(leaves(name)))


def _layers(name: str) -> list[str]:
    return [p for p in product_key(name).split("+") if p]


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
    """记下人挑的那一条（同一个名字再挑一次就换掉）。

    记不下来（库这一下连不上、写不进）不拦：记住只是下次少挑一下，人这一下挑的照样生效。原先这里一抛，「录进 ERP」窗里
    挑客户 / 项目 / 产品的那一下就在 Qt 的槽里断掉——下拉看着换了，同名的几行没跟着换、销售合同没重挑（2026-11-26 查无反应的键）。"""
    from bll.forms import save_draft
    from bll.store.changelog import actor_name

    try:
        save_draft(conn, map_key(kind, name, scope),
                   {"name": str(name or ""), "id": chosen_id, "chosen": str(chosen_name or ""), "by": actor_name()},
                   title=f"ERP 对应：{name}")
    except Exception:  # noqa: BLE001 - 记不下来不拦这一下的挑选，原因进运行记录
        import logging

        logging.getLogger(__name__).warning("ERP 对应没记下：%s", name, exc_info=True)
        try:
            conn.rollback()                 # 写到一半断掉的那一句别留在事务里（之前的都已提交）
        except Exception:  # noqa: BLE001
            pass


def match_product(name: str, catalog: list[dict], *, conn=None, limit: int = 8, glue_depth: str = "") -> dict:
    """{"item": 对上的产品或 None, "candidates": [最像的几条], "how": exact / remembered / glue / ""}。
    同名的有几个（ERP 里同一个名字常按胶深各建一个，编号末尾「-8」「-10」）、合同上写了胶深（`glue_depth`，数）：编号末尾正是这个胶深的
    恰好一个就用它（how = glue）。"""
    want = product_key(name)
    if not want:
        return {"item": None, "candidates": [], "how": ""}
    glue = str(glue_depth or "").strip()
    strict = glue_applies(name, glue)
    by_id = {p.get("ItemID"): p for p in catalog}
    # 人挑过的：胶深管得着的先认按这个胶深记的；没分胶深记的那一条只在它的胶深正好对得上时才用
    for scope in ((product_scope(name, glue), "") if strict else ("",)):
        memo = remembered(conn, "p", name, scope)
        item = by_id.get(memo.get("id")) if memo else None
        if item is not None and (scope or not strict or glue_of(item.get("ItemNo")) == glue):
            return {"item": item, "candidates": [], "how": "remembered"}
    exact = [p for p in catalog if product_key(p.get("ItemName")) == want]
    if strict:
        same = [p for p in exact if glue_of(p.get("ItemNo")) == glue]
        if len(same) == 1:
            return {"item": same[0], "candidates": [], "how": "glue"}
        if same or exact:              # 同胶深的几个：人挑；同名的胶深都不对：摆出来，也能新建这个胶深的
            return {"item": None, "candidates": (same or exact)[:limit], "how": ""}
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
        ratio = SequenceMatcher(None, want, product_key(p.get("ItemName"))).ratio()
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
    # 停用的档案不自动对上（2026-12-04 复核：客户清单是整份取回的，停用的也在；对上它录的单 ERP 不收）——摆进候选让人挑
    live = [c for c in exact if str(c.get("Placed") or "T").strip() != "F"]
    if len(live) == 1:
        return {"item": live[0], "candidates": [], "how": "exact"}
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
