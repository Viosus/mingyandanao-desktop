# -*- coding: utf-8 -*-
"""客户草稿：校验文案、全空行丢掉、主联系人只一个、PATCH 只发改动、联系人全量、未知枚举值保住
（手机端 customer_edit.dart 把它清成 null 的毛病不许再犯）（2026-09-25 P8a）。
第二轮复核：开户行账号按子格与重读的那份合并（C4 / C17）、「已经存上了」按内容认（C15）。"""

from __future__ import annotations

from bll.brain.drafts import CONTACT_NAME_REQUIRED, NAME_REQUIRED, ContactDraft, CustomerDraft
from bll.brain.models import Customer

_SERVER = {
    "id": 3, "name": "山东冠鲁", "short_name": "冠鲁", "company_type": "幕墙公司",   # 本地清单里没有
    "enterprise_nature": "民企", "industry": "建材", "tax_no": "9137",
    "bank_info": {"bank": "工行", "account": "6222"}, "address": "济南",
    "updated_at": "2026-09-20 10:00:00",
    "contacts": [
        {"id": 11, "name": "王总", "role": "总经理", "decision_role": "拍板人",     # 本地清单里没有
         "is_primary": True, "phone": "13800138000", "wechat": None, "note": None},
        {"id": 12, "name": "李工", "role": None, "decision_role": "技术负责人",
         "is_primary": False, "phone": None, "wechat": "ligong", "note": "管图纸"},
    ],
}


def _original() -> Customer:
    return Customer.from_api(_SERVER)


def test_validation_texts_are_the_mobile_ones() -> None:
    d = CustomerDraft()
    assert d.validate() == NAME_REQUIRED == "客户名称不能为空"
    d.name = "  冠鲁  "
    assert d.validate() == ""
    d.add_contact(phone="138")
    # 2026-09-28 铁律 12：只说原因，手机端原文后半句「请补上或删掉那一行」是下一步，删
    assert d.validate() == CONTACT_NAME_REQUIRED == "有联系人没填姓名"


def test_blank_contact_rows_are_dropped_silently() -> None:
    d = CustomerDraft(name="冠鲁")
    d.add_contact()
    d.add_contact(decision_role="决策者")                    # 只点了角色、一个字没填：也算空行
    d.add_contact(name="王总")
    assert d.validate() == ""
    assert [c["name"] for c in d.to_create_payload()["contacts"]] == ["王总"]


def test_set_primary_keeps_at_most_one() -> None:
    d = CustomerDraft.from_customer(_original())
    d.set_primary(1)
    assert [c.is_primary for c in d.contacts] == [False, True]
    d.set_primary(None)
    assert [c.is_primary for c in d.contacts] == [False, False]
    d.set_primary(9)
    assert not any(c.is_primary for c in d.contacts)


def test_create_payload_has_no_ids_and_nulls_for_empty() -> None:
    d = CustomerDraft(name="冠鲁", company_type="门窗厂", bank_name=" ", bank_account="")
    d.add_contact(id=99, name="王总", is_primary=True)
    body = d.to_create_payload()
    assert body["name"] == "冠鲁" and body["company_type"] == "门窗厂"
    assert body["bank_info"] is None and body["short_name"] is None
    assert body["contacts"] == [{"name": "王总", "role": None, "phone": None, "wechat": None,
                                 "note": None, "decision_role": None, "is_primary": True}]


def test_untouched_draft_has_no_diff_and_unknown_enums_survive() -> None:
    original = _original()
    d = CustomerDraft.from_customer(original)
    assert d.company_type == "幕墙公司"                        # 没被清成 None
    assert d.contacts[0].decision_role == "拍板人"
    assert d.diff_patch(original) == {}
    assert not d.is_dirty(original)


def test_diff_sends_only_changed_scalars() -> None:
    original = _original()
    d = CustomerDraft.from_customer(original)
    d.short_name = "冠鲁玻璃"
    d.address = "  "                                            # 清空 → null
    patch = d.diff_patch(original)
    assert patch == {"short_name": "冠鲁玻璃", "address": None}
    assert "company_type" not in patch                         # 未知值没动，就不进 PATCH


def test_bank_info_goes_as_one_object() -> None:
    original = _original()
    d = CustomerDraft.from_customer(original)
    d.bank_account = "6222 0000"
    assert d.diff_patch(original) == {"bank_info": {"bank": "工行", "account": "6222 0000"}}
    d.bank_name, d.bank_account = "", ""
    assert d.diff_patch(original) == {"bank_info": None}


def test_contacts_only_when_changed_and_then_the_full_list_with_ids() -> None:
    original = _original()
    d = CustomerDraft.from_customer(original)
    d.contacts[1].note = "管图纸和下单"
    patch = d.diff_patch(original)
    assert set(patch) == {"contacts"}
    full = patch["contacts"]
    assert [c.get("id") for c in full] == [11, 12]             # 全量、带 id（服务器按 id 就地改）
    assert full[0]["decision_role"] == "拍板人"                 # 没动的那一位原样跟着回去
    assert full[1]["note"] == "管图纸和下单"
    assert d.contacts_changed(original)


def test_new_and_removed_contacts_are_expressed_by_the_full_list() -> None:
    original = _original()
    d = CustomerDraft.from_customer(original)
    d.remove_contact(1)
    d.add_contact(name="赵会计", phone="139")
    full = d.diff_patch(original)["contacts"]
    assert [(c.get("id"), c["name"]) for c in full] == [(11, "王总"), (None, "赵会计")]
    assert "id" not in full[1]                                  # 新加的不带 id；缺席的 12 由服务器删


def test_new_customer_dirty_check() -> None:
    d = CustomerDraft()
    assert not d.is_dirty(None)
    d.add_contact()                                             # 只加了一行空的
    assert not d.is_dirty(None)
    d.industry = "建材"
    assert d.is_dirty(None)


def test_contact_draft_round_trip() -> None:
    c = ContactDraft.from_contact(_original().contacts[1])
    assert c.to_payload() == {"id": 12, "name": "李工", "role": None, "phone": None,
                              "wechat": "ligong", "note": "管图纸", "decision_role": "技术负责人",
                              "is_primary": False}
    assert "id" not in c.to_payload(with_id=False)
    assert ContactDraft.from_contact(None).is_blank()


# ════════════════════════════════════════════════════════════════════ 第二轮复核（customers 组）

def test_c4_bank_info_takes_the_untouched_half_from_fresh() -> None:
    """C4 / C17：开户银行与银行账号在服务器上是同一格（整格替换）。人只改了开户银行时，账号用重读回来的
    那份（手机上可能刚改过），不拿打开时的旧值盖回去；没给 fresh 时照旧（= 打开时的）。"""
    original = _original()                                      # 工行 / 6222
    fresh = Customer.from_api(dict(_SERVER, bank_info={"bank": "工行", "account": "6222 9999"}))
    d = CustomerDraft.from_customer(original)
    d.bank_name = "建行"
    assert d.diff_patch(original) == {"bank_info": {"bank": "建行", "account": "6222"}}
    assert d.diff_patch(original, fresh=fresh) == {"bank_info": {"bank": "建行", "account": "6222 9999"}}
    assert d.merged_bank_info(original, fresh) == {"bank": "建行", "account": "6222 9999"}
    d.bank_name = ""                                            # 人把开户行清空了
    assert d.diff_patch(original, fresh=fresh) == {"bank_info": {"bank": None, "account": "6222 9999"}}
    gone = Customer.from_api(dict(_SERVER, bank_info=None))     # 手机上两格都清了
    assert d.merged_bank_info(original, gone) is None


def test_c15_settled_on_matches_contacts_by_content_not_id() -> None:
    """C15：保存超时、其实存上了——服务器上新加的那位已经有了 id，草稿里还没有；按内容比才认得出
    「已经是人要的样子」。人一格没改也算（本来就没有要存的）。"""
    original = _original()
    d = CustomerDraft.from_customer(original)
    d.add_contact(name="赵会计", phone="139")
    d.short_name = "冠鲁玻璃"
    landed = dict(_SERVER, short_name="冠鲁玻璃", updated_at="2026-09-25 11:00:00",
                  contacts=_SERVER["contacts"] + [{"id": 99, "name": "赵会计", "phone": "139"}])
    assert d.settled_on(original, Customer.from_api(landed))
    assert not d.settled_on(original, original)
    assert not d.settled_on(original, Customer.from_api(dict(landed, short_name="别处改的")))
    assert CustomerDraft.from_customer(original).settled_on(original, original)
    d2 = CustomerDraft.from_customer(original)
    d2.bank_name = "建行"                                       # 开户行改上了、账号手机上又改了一次：也算
    both = Customer.from_api(dict(_SERVER, bank_info={"bank": "建行", "account": "7777"}))
    assert d2.settled_on(original, both)


def test_c15_rebase_after_a_landed_save_keeps_only_the_later_edits() -> None:
    """C15 延伸（第二轮核验逮到的）：带联系人的保存超时、其实存上了，人接着又改了一格。原先重读时把自己
    上一趟的落地当成「别处改过」弹冲突框。`rebase_after`：上一趟（sent）确实落地了，就以服务器现在
    那份为底，只叠上人在那一趟之后又改的格子；没碰过的格子（手机上改的）用服务器的。"""
    original = _original()
    sent = CustomerDraft.from_customer(original)
    sent.contacts[0].role = "董事长"                             # 上一趟：改了王总的职务、加了赵会计
    sent.add_contact(name="赵会计", phone="139")
    landed = dict(_SERVER, updated_at="2026-09-25 11:00:00", industry="幕墙",   # 手机上又改了行业
                  contacts=[dict(_SERVER["contacts"][0], role="董事长"), _SERVER["contacts"][1],
                            {"id": 99, "name": "赵会计", "phone": "139"}])
    fresh = Customer.from_api(landed)
    # 那一趟之后一格没改：就是服务器上那一份，一格都不用再存
    same = CustomerDraft.from_customer(original)
    same.contacts[0].role = "董事长"
    same.add_contact(name="赵会计", phone="139")
    out = same.rebase_after(sent, original, fresh)
    assert out is not None and out.diff_patch(fresh) == {}
    assert [c.id for c in out.contacts] == [11, 12, 99]
    # 之后又改了简称：只多这一格；手机上改的行业不被打开时的旧值盖回去
    later = CustomerDraft.from_customer(original)
    later.contacts[0].role = "董事长"
    later.add_contact(name="赵会计", phone="139")
    later.short_name = "冠鲁门窗"
    out = later.rebase_after(sent, original, fresh)
    assert out is not None and out.diff_patch(fresh) == {"short_name": "冠鲁门窗"}
    assert out.industry == "幕墙"
    # 之后又加了一位联系人：赵会计认回服务器给的 99（不删了重建），新加的那位不带 id
    later.add_contact(name="孙出纳")
    out = later.rebase_after(sent, original, fresh)
    assert out is not None
    full = out.diff_patch(fresh)["contacts"]
    assert [(c.get("id"), c["name"]) for c in full] == [(11, "王总"), (12, "李工"), (99, "赵会计"),
                                                        (None, "孙出纳")]
    # 之后把上一趟改的那一格又改回去了：那一格也算「之后的改动」
    back = CustomerDraft.from_customer(original)
    back.add_contact(name="赵会计", phone="139")
    out = back.rebase_after(sent, original, fresh)
    assert out is not None and out.diff_patch(fresh)["contacts"][0]["role"] == "总经理"


def test_c15_rebase_after_refuses_what_it_cannot_explain() -> None:
    """认不了就返回 None（页面照旧走冲突 / 没存上那条路）：上一趟没落地；或者服务器上的联系人
    不是上一趟留下的样子（别处改过）而人之后又改了联系人——这时拿人这份整份发出去会盖掉别人的改动。"""
    original = _original()
    sent = CustomerDraft.from_customer(original)
    sent.short_name = "冠鲁玻璃"
    assert sent.rebase_after(sent, original, original) is None           # 没落地
    phone_changed = Customer.from_api(dict(
        _SERVER, short_name="冠鲁玻璃", updated_at="2026-09-25 11:00:00",
        contacts=[_SERVER["contacts"][0]]))                               # 手机上删了李工
    later = CustomerDraft.from_customer(original)
    later.short_name = "冠鲁玻璃"
    later.add_contact(name="孙出纳")
    assert later.rebase_after(sent, original, phone_changed) is None
    # 之后没碰联系人：用服务器上那一份（手机上删掉的不被加回来）
    later2 = CustomerDraft.from_customer(original)
    later2.short_name = "冠鲁玻璃"
    later2.address = "青岛"
    out = later2.rebase_after(sent, original, phone_changed)
    assert out is not None and out.diff_patch(phone_changed) == {"address": "青岛"}
    # 开户行账号按子格：之后只改了账号，开户行用服务器上的
    sent_b = CustomerDraft.from_customer(original)
    sent_b.bank_name = "建行"
    fresh_b = Customer.from_api(dict(_SERVER, bank_info={"bank": "建行", "account": "6222"},
                                     updated_at="2026-09-25 11:00:00"))
    later_b = CustomerDraft.from_customer(original)
    later_b.bank_name, later_b.bank_account = "建行", "7777"
    out = later_b.rebase_after(sent_b, original, fresh_b)
    assert out is not None and out.diff_patch(fresh_b) == {"bank_info": {"bank": "建行", "account": "7777"}}
