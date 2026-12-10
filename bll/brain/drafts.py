# -*- coding: utf-8 -*-
"""客户编辑的草稿：校验、新建的请求体、只发改动的 PATCH（2026-09-25 P8a）。

两条必须守的口径
----------------
1. **服务器给的、本地清单里没有的枚举值原样带回去**。手机端 `customer_edit.dart` 有个毛病：
   客户类型 / 企业性质不在本地清单里就读成 null，下一次保存把服务器上的值清掉了（决策角色同理）。
   这里草稿收的就是服务器原值，只要人没动它，它就不进 PATCH；人动了别的联系人、
   联系人清单整份重发时，它也原样跟着回去。
2. **`contacts` 是全量语义**（服务器 v0.7.1）：带 id 的按 id 就地改、不带 id 的新建、
   清单里缺席的删掉。所以**只有联系人真有改动时 PATCH 里才带 contacts，而且带完整清单**
   ——只带改了的那一个，其余的就全被服务器删了。

3. **开户银行与银行账号在服务器上是同一格 `bank_info`，整格替换**（P8a 第二轮复核 C4 / C17）：
   编辑区里是分开的两格，人只改了开户银行，照发整格就会把账号的旧值（打开时那份）一起发回去，
   手机上刚改的账号被悄悄改回去。所以两个子格分开算：**人改过的子格用草稿的值，没改过的用
   重读回来的那份（fresh）的值**，拼成整格再发（`merged_bank_info`，`diff_patch(fresh=)` 与页面的
   `overwrite_patch` 都走它）。页面那边：patch 里有 `bank_info` 就像联系人一样先重读一次。
4. **「已经存上了」要能认出来**（C15）：保存超时之后再读一遍，服务器上那份已经是人要改成的样子
   （`settled_on`）就说「已经存上了」，不进冲突框。联系人比内容不比 id——上一趟其实存上了时，
   新加的那几位在服务器上已经有了 id，草稿里还没有。
5. **上一趟其实落地了、人之后又改了几格，不许当成「别处改过」**（第二轮核验对 C15 的延伸）：
   重读时改动时间变了是自己那一趟改的，原先弹「在别处改过」，缺省的「重新载入」还说「你刚才的改动
   没有保存」，把之后改的那几格丢了。`rebase_after`：认得出上一趟（sent）落地了，就以服务器现在那份
   为底、只叠上那一趟之后又改的格子（没碰过的格子用服务器的，手机上改的留着；上一趟新加、已经有了
   id 的联系人按内容认回 id，不删了重建）；认不了（没落地，或联系人被别处改过而人之后又改了联系人）
   返回 None，页面照旧走冲突那条路。

文案照手机端：「客户名称不能为空」「有联系人没填姓名」（手机端原文后半句「请补上或删掉那一行」
是下一步，2026-09-28 铁律 12 删）；
整行全空的联系人静默丢掉（手机端同口径：点了「添加联系人」又没填，不该拦着人保存）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from bll.brain.models import Contact, Customer

NAME_REQUIRED = "客户名称不能为空"
CONTACT_NAME_REQUIRED = "有联系人没填姓名"

#: 客户上的自由文本字段（草稿属性名 = 服务器键名）
_TEXT_FIELDS = ("short_name", "staff_size_text", "industry", "source_channel", "tax_no",
                "address", "credit_note",
                # 开票信息三格（契约 v0.31）：与上面同一套「只发改了的、空串归 null」
                "invoice_title", "invoice_address", "invoice_phone")
#: 客户上的枚举字段（值原样保住，见文件头第 1 条）
_ENUM_FIELDS = ("company_type", "enterprise_nature")
#: 联系人上的自由文本字段
_CONTACT_TEXT = ("name", "role", "phone", "wechat", "note")


def _clean(v: Any) -> Optional[str]:
    """去首尾空白，空的当没有（与服务器 `_clean_str` 同口径：空串归 null）。"""
    if v is None:
        return None
    text = str(v).strip()
    return text or None


@dataclass
class ContactDraft:
    #: 服务器上的联系人 id；新加的一行为 None
    id: Optional[int] = None
    name: str = ""
    #: 职务（自由文本）
    role: str = ""
    phone: str = ""
    wechat: str = ""
    note: str = ""
    #: 决策角色；服务器给什么留什么，None = 没标
    decision_role: Optional[str] = None
    is_primary: bool = False

    @classmethod
    def from_contact(cls, c: Optional[Contact]) -> "ContactDraft":
        if c is None:
            return cls()
        return cls(id=c.id, name=c.name or "", role=c.role or "", phone=c.phone or "",
                   wechat=c.wechat or "", note=c.note or "", decision_role=c.decision_role,
                   is_primary=bool(c.is_primary))

    def is_blank(self) -> bool:
        """五个文字格都空（决策角色与主联系人不算内容，同手机端）。"""
        return all(_clean(getattr(self, k)) is None for k in _CONTACT_TEXT)

    def to_payload(self, *, with_id: bool = True) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if with_id and self.id is not None:
            out["id"] = int(self.id)
        for k in _CONTACT_TEXT:
            out[k] = _clean(getattr(self, k))
        out["decision_role"] = _clean(self.decision_role)
        out["is_primary"] = bool(self.is_primary)
        return out


def _contact_key(c: Dict[str, Any]) -> tuple:
    return (c.get("id"), *(c.get(k) for k in _CONTACT_TEXT), c.get("decision_role"),
            bool(c.get("is_primary")))


def _original_contacts(original: Customer) -> List[Dict[str, Any]]:
    return [ContactDraft.from_contact(c).to_payload() for c in original.contacts]


#: 编辑区的两格 → bank_info 里的两个子格
_BANK_PARTS = (("bank_name", "bank"), ("bank_account", "account"))
#: 草稿上除联系人以外的每一格（开户行与账号按子格各算一格）
_SCALAR_ATTRS = ("name",) + _TEXT_FIELDS + _ENUM_FIELDS + tuple(a for a, _k in _BANK_PARTS)


def _align_contacts(rows: List["ContactDraft"], fresh: Any) -> List["ContactDraft"]:
    """人这份联系人清单对齐到服务器上那一份（`rebase_after` 用）：id 还在的照带；没 id 的，服务器上有
    一位内容一模一样、又没被别人认走的，就认它的 id——上一趟新加的那几位已经落地、有了 id，
    不带 id 再发一遍，服务器就把它们删了重建（内容对、id 全换了）。认不出的照旧不带 id（当新建）。"""
    have = [c for c in (getattr(fresh, "contacts", None) or []) if c.id is not None]
    alive = {c.id for c in have}
    taken = {c.id for c in rows if c.id in alive}
    pool = [c for c in have if c.id not in taken]
    out: List[ContactDraft] = []
    for c in rows:
        cid = c.id if c.id in alive else None
        if cid is None and not c.is_blank():
            key = c.to_payload(with_id=False)
            for f in pool:
                if ContactDraft.from_contact(f).to_payload(with_id=False) == key:
                    cid = f.id
                    pool.remove(f)
                    break
        out.append(ContactDraft(id=cid, name=c.name, role=c.role, phone=c.phone, wechat=c.wechat,
                                note=c.note, decision_role=c.decision_role, is_primary=c.is_primary))
    return out


def bank_info_of(c: Any) -> Optional[Dict[str, Optional[str]]]:
    """一家客户（或草稿）现在的 bank_info 整格；两格都空 = None（与服务器 `_clean_bank_info` 同口径）。"""
    out = {key: _clean(getattr(c, attr, None)) for attr, key in _BANK_PARTS}
    if all(v is None for v in out.values()):
        return None
    return out


@dataclass
class CustomerDraft:
    name: str = ""
    short_name: str = ""
    #: 枚举：服务器给什么留什么（None = 没选）
    company_type: Optional[str] = None
    enterprise_nature: Optional[str] = None
    staff_size_text: str = ""
    industry: str = ""
    source_channel: str = ""
    tax_no: str = ""
    #: 开户银行 / 银行账号（服务器那边是一格 bank_info {bank, account}）
    bank_name: str = ""
    bank_account: str = ""
    address: str = ""
    credit_note: str = ""
    #: 开票信息三格（契约 v0.31）
    invoice_title: str = ""
    invoice_address: str = ""
    invoice_phone: str = ""
    contacts: List[ContactDraft] = field(default_factory=list)

    # ---------------------------------------------------------------- 建

    @classmethod
    def from_customer(cls, c: Optional[Customer]) -> "CustomerDraft":
        """从服务器上的一家客户建草稿；None = 新建（一格都是空的）。"""
        if c is None:
            return cls()
        return cls(
            name=c.name or "", short_name=c.short_name or "",
            company_type=c.company_type, enterprise_nature=c.enterprise_nature,
            staff_size_text=c.staff_size_text or "", industry=c.industry or "",
            source_channel=c.source_channel or "", tax_no=c.tax_no or "",
            bank_name=c.bank_name or "", bank_account=c.bank_account or "",
            address=c.address or "", credit_note=c.credit_note or "",
            invoice_title=c.invoice_title or "", invoice_address=c.invoice_address or "",
            invoice_phone=c.invoice_phone or "",
            contacts=[ContactDraft.from_contact(x) for x in c.contacts],
        )

    # ---------------------------------------------------------------- 改

    def add_contact(self, **kw: Any) -> ContactDraft:
        row = ContactDraft(**kw)
        self.contacts.append(row)
        return row

    def set_primary(self, index: Optional[int]) -> None:
        """把第 index 位设成主联系人，其余一律取消——**至多一个**。index 越界或 None = 都不是主联系人。"""
        for i, c in enumerate(self.contacts):
            c.is_primary = (index is not None and i == index)

    # ---------------------------------------------------------------- 校验与请求体

    def filled_contacts(self) -> List[ContactDraft]:
        """要交给服务器的联系人（整行全空的静默丢掉）。"""
        return [c for c in self.contacts if not c.is_blank()]

    def validate(self) -> str:
        """通过返回空串；不通过返回那句中文（手机端原文）。"""
        if _clean(self.name) is None:
            return NAME_REQUIRED
        for c in self.filled_contacts():
            if _clean(c.name) is None:
                return CONTACT_NAME_REQUIRED
        return ""

    def _bank_info(self) -> Optional[Dict[str, Optional[str]]]:
        return bank_info_of(self)

    def merged_bank_info(self, original: Customer, fresh: Any) -> Optional[Dict[str, Optional[str]]]:
        """要发的 bank_info 整格（文件头第 3 条）：人改过的子格（与打开时那份 `original` 比）用草稿的，
        没改过的用重读回来的那份 `fresh` 的——手机上刚改的那一半不许被打开时的旧值盖回去。"""
        out: Dict[str, Optional[str]] = {}
        for attr, key in _BANK_PARTS:
            mine = _clean(getattr(self, attr))
            if mine != _clean(getattr(original, attr, None)):
                out[key] = mine
            else:
                out[key] = _clean(getattr(fresh, attr, None))
        if all(v is None for v in out.values()):
            return None
        return out

    def _contacts_payload(self, *, with_id: bool) -> List[Dict[str, Any]]:
        return [c.to_payload(with_id=with_id) for c in self.filled_contacts()]

    def to_create_payload(self) -> Dict[str, Any]:
        """新建的请求体：所有字段 + 联系人（**不带 id**——新客户没有旧联系人可对应）。"""
        out: Dict[str, Any] = {"name": _clean(self.name)}
        for k in _TEXT_FIELDS:
            out[k] = _clean(getattr(self, k))
        for k in _ENUM_FIELDS:
            out[k] = _clean(getattr(self, k))
        out["bank_info"] = self._bank_info()
        out["contacts"] = self._contacts_payload(with_id=False)
        return out

    def diff_patch(self, original: Customer, *, fresh: Any = None) -> Dict[str, Any]:
        """与服务器上那一份比，**只放改了的字段**；没改动返回空 dict（页面说「没有改动」）。

        联系人：清单（去掉全空行后）与原来的不一样，才带 `contacts`，而且带**完整清单**（带 id）。
        `bank_info`：两格里人改了哪一格就带整格；给了 `fresh`（保存前重读回来的那份）时，
        人没改过的那一格取 fresh 的值（文件头第 3 条），没给就取草稿里的（= 打开时的）。
        """
        patch: Dict[str, Any] = {}
        if _clean(self.name) != _clean(original.name):
            patch["name"] = _clean(self.name)
        for k in _TEXT_FIELDS + _ENUM_FIELDS:
            new, old = _clean(getattr(self, k)), _clean(getattr(original, k, None))
            if new != old:
                patch[k] = new
        if self._bank_info() != bank_info_of(original):
            patch["bank_info"] = (self._bank_info() if fresh is None
                                  else self.merged_bank_info(original, fresh))
        new_contacts = self._contacts_payload(with_id=True)
        old_contacts = _original_contacts(original)
        if [_contact_key(c) for c in new_contacts] != [_contact_key(c) for c in old_contacts]:
            patch["contacts"] = new_contacts
        return patch

    def settled_on(self, original: Customer, fresh: Any) -> bool:
        """重读回来的那份 `fresh` 是不是**已经**是人要改成的样子（只看人改过的那几格，文件头第 4 条）。

        人一格没改返回 True（本来就没有要存的）。联系人按内容比、不比 id：上一趟其实存上了时，
        新加的那几位在服务器上已经有了 id，草稿里还没有，比 id 就永远「没存上」。
        """
        for key in self.diff_patch(original):
            if key == "contacts":
                want = [c.to_payload(with_id=False) for c in self.filled_contacts()]
                have = [ContactDraft.from_contact(c).to_payload(with_id=False)
                        for c in (getattr(fresh, "contacts", None) or [])]
                if want != have:
                    return False
            elif key == "bank_info":
                if self.merged_bank_info(original, fresh) != bank_info_of(fresh):
                    return False
            elif _clean(getattr(self, key)) != _clean(getattr(fresh, key, None)):
                return False
        return True

    def rebase_after(self, sent: "CustomerDraft", original: Customer,
                     fresh: Customer) -> Optional["CustomerDraft"]:
        """上一趟保存（`sent`，对打开时那份 `original` 发的）超时、其实已经落地，人之后又改了几格
        （self = 现在的草稿）：以服务器现在那份 `fresh` 为底、只叠上**那一趟之后**又改的格子（文件头第 5 条）。

        认不了返回 None（页面照旧走「冲突 / 没存上」那条路）：
        - 上一趟没落地（`sent.settled_on` 不成立）；
        - 人在那一趟之后又改了联系人，而服务器上的联系人不是那一趟留下的样子（别处改过）——
          联系人是整份替换，拿人这份发出去就把别人的改动盖掉了，这得问人，不能在这里替他定。
        """
        if not sent.settled_on(original, fresh):
            return None
        out = CustomerDraft.from_customer(fresh)
        for attr in _SCALAR_ATTRS:
            if _clean(getattr(self, attr)) != _clean(getattr(sent, attr)):
                setattr(out, attr, getattr(self, attr))    # 那一趟之后又改过：以人现在这份为准
        mine = [c.to_payload(with_id=False) for c in self.filled_contacts()]
        then = [c.to_payload(with_id=False) for c in sent.filled_contacts()]
        if mine == then:
            return out                                      # 之后没碰联系人：用服务器上现在那一份
        have = [ContactDraft.from_contact(c).to_payload(with_id=False)
                for c in (getattr(fresh, "contacts", None) or [])]
        if have != then:
            return None
        out.contacts = _align_contacts(self.contacts, fresh)
        return out

    def is_dirty(self, original: Optional[Customer]) -> bool:
        """有没有没保存的改动。新建时（original 为 None）只要填了任何一格就算。"""
        if original is None:
            empty = CustomerDraft()
            return (self.to_create_payload() != empty.to_create_payload())
        return bool(self.diff_patch(original))
