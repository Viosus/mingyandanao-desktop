# -*- coding: utf-8 -*-
"""「客户」页（activity/customers_activity.py）离屏测试：假 client、全程不联网（2026-09-25 P8a）。

照 spec §12 那一行逐项钉：没登录的说法与「去设置登录」、连不上时说「没取回来」而**绝不说「还没有」**、
两种空态、卡片与「加载更多（共 N 家）」、搜索防抖只发一次、新建 / 编辑（只发改了的）/ 删除、
带联系人保存前的重读与冲突、没保存就走的拦截、401 时草稿留着、「上次这家」的标题与非原话说明、
管理员的历史记录说法、点历史记录去会话记录、apply_params、换账号清空。
另加一条：conftest 缺省的「屏蔽联网」状态下直接建页进页，页面上说的是屏蔽的原因。

P8a 复核之后（修复者 B）每条修复各配一条回归，编号对 `p8a_fix_brief.md`：
B1 本机身份失效 ≠ 换了账号（草稿与列表留着、编辑区锁住说原因；含真窗口「去设置登录」那条路）、
B2 冲突时「仍然保存」按重读回来的那份对齐（手机上删掉的联系人不再带旧 id）、
B3 加载更多撞上排序变了就整段重取、B4 被挡下的「建档并关联」写在页面上并在草稿处理完后提醒
（含复核缺口：手上那一次建档关联成功、跳去「会话记录」时，被挡下的那一次不许跟着丢）、
B5 关联成功把确认那句带去「会话记录」（人已切走就不拽）、B6 新建超时不给「重试」给「刷新列表」、
B7 新客户没有 id 不说「已关联」、B8「已保存」不被藏着的列表吃掉、B9 置灰都说原因、
B10 `unsaved_reason`、B11 字符串编号、B12 卡片菜单是 table_menu 那一份、B13/B15 脏数据全剥净且
标签按纯文字画、B14 「上次这家」扫到 0 场时管理员的说法。

第二轮复核（customers 组，编号对 `rv2_summary.md`）文件末尾各一条：C4 开户行账号按子格合并、
C10「刷新列表」翻页查完并只认刚建的、C11 没交代清楚的新建熬过锁且再点保存先查、C12 / C13 电话查重
不串号不丢查、C14 总数变了整段重取、C15 超时说不确定（改客户给「重新读一遍」、关联给「看一眼」）、
C16 没删掉的话不被吃掉也不被顶掉、C18 锁着时菜单的删除也灰、C19 人不在时的冲突回来再问、
C28 卡片与角标提示按字面显示、C8 壳层补调进出门钩子时页面只取一次数、话不漏说。

第二轮核验之后再修（文件最末一段）：C11「刷新列表」说不准时再点保存不再永远只是再查一遍、C16 认不出的
客户编号不顶掉攒着的「没删掉」、C15 上一趟其实存上了而人之后又改了几格时不当成「别处改过」（「重新读
一遍」与直接「保存」两条路）且改已有客户的「不确定」熬过锁、C19 锁着时攒着的冲突不弹框。
另有一道全文件的闸门 `_no_slot_errors`：槽里抛的异常 Qt 只打堆栈不让用例变红，核验逮到
`_on_created_checked` 末尾一句 `self._start(job, …)` 每次「没存上」都抛 NameError、三条用例却全绿。

2026-09-28 铁律 12（界面上不写提示）之后改钉的几处：「去设置登录」「去团队共享看」两颗只为指路的键没了
（只说原因、不跳）；B9「置灰都说原因」反过来——灰着的键一颗都不挂悬停；空态只说事实；结果只说成没成与
原因，不接「点「X」」「到「会话记录」……」；确认框只剩问题 + 对象名 + 后果。**防重复建档的闸与那几句
事实一字不松**（「不确定存上没有」「再存会多建一家」，查过再点先提醒一次、再点才新建）。
2026-10-15 用户「检查所有页面上的提醒文字，全删」：确认框只剩问题 + 对象名（后果那半句删了）；
「再存会多建一家」那几句后果删了，**闸照旧**（查过再点先停一次、说一句结果，再点才新建）；
上次这家不再追「AI 整理，未对上原话」那一行。
"""

from __future__ import annotations

import dataclasses
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from activity import brain_tasks  # noqa: E402
from activity import customers_activity as ca  # noqa: E402
from activity.customers_activity import CustomersActivity  # noqa: E402
from bll import clock  # noqa: E402
from bll.brain import customer_flow, present, sync_view  # noqa: E402
from bll.brain.errors import (  # noqa: E402
    EXPIRED_MSG,
    NO_SESSION_MSG,
    TIMEOUT_MSG,
    BrainError,
    offline_msg,
)
from bll.brain.models import (  # noqa: E402
    Customer,
    CustomerPage,
    MeetingDetail,
    MeetingPage,
    PhoneHit,
    Recap,
)
from bll.brain.settings import defaults  # noqa: E402
from ui.widgets.brain import customer_editor as ce  # noqa: E402
from tests.probes_brain import (  # noqa: E402
    extra_value,
    header_text,
    phone_note,
    section_texts,
    tab_titles,
    trigger_action,
)
from tests import probes_shell as ps  # noqa: E402
from tests.probes_pages import history_view, is_locked  # noqa: E402
from tests import probes_brain as pb  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])


def _spin(cond, timeout_s: float = 5.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    _app.processEvents()
    return cond()


@pytest.fixture(autouse=True)
def _settle_threads():
    yield
    brain_tasks.wait_all(3000)
    _app.processEvents()


@pytest.fixture(autouse=True)
def _no_slot_errors(monkeypatch):
    """槽里抛的异常 Qt 只往 stderr 打一段堆栈、把它吞掉，用例照样是绿的（第二轮核验逮到的：
    `_on_created_checked` 末尾留着一句 `self._start(job, …)`，每次「没存上」都抛 NameError，
    三条用例跑的时候都打着堆栈、全是绿的）。这里把 sys.excepthook 接住，任何一条用例的槽里
    抛过异常就判红。"""
    caught = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: caught.append(exc))
    yield caught
    brain_tasks.wait_all(3000)
    _app.processEvents()
    assert not caught, "槽里抛了异常：" + "; ".join(
        f"{t.__name__}: {v}" for t, v, _tb in caught)


# ════════════════════════════════════════════════════════════════════ 假服务器

def _sample_customers():
    return {
        1: {"id": 1, "name": "山东冠鲁", "short_name": "冠鲁", "company_type": "门窗厂",
            "enterprise_nature": "民企", "owner_username": "sales01",
            "last_contact_at": "2026-09-23 10:36:00", "updated_at": "2026-09-23 10:40:00",
            "contacts": [{"id": 11, "name": "王总", "role": "总经理", "is_primary": True,
                          "phone": "13800138000", "decision_role": "决策者"}]},
        2: {"id": 2, "name": "金昌达", "company_type": "幕墙公司", "owner_username": "sales02",
            "updated_at": "2026-09-01 09:00:00", "contacts": []},
        3: {"id": 3, "name": "米兰之窗", "updated_at": "2026-08-01 09:00:00",
            "contacts": [{"id": 31, "name": "赵经理"}, {"id": 32, "name": "钱工"}]},
    }


_RECAP = {
    "meetings_scanned": 3,
    "concerns": [{"meeting_id": 7, "started_at": "2026-09-23 10:36:00", "kind": "concern",
                  "text": "担心交期赶不上", "start_ms": 192000, "is_verbatim": True},
                 {"meeting_id": 6, "started_at": "2026-09-18 14:02:00", "kind": "interest",
                  "text": "✅ **重点** 在意膜的品牌", "start_ms": 5000, "is_verbatim": False}],
    "promises": [],
    "open_questions": [{"meeting_id": 7, "text": "定金比例", "is_verbatim": True}],
    "cues": [],
    "todos_open": [{"id": 90, "meeting_id": 7, "kind": "todo", "title": "发两套报价",
                    "meeting_started_at": "2026-09-23 10:36:00"}],
}


class FakeBrain:
    """同 `BrainClient` 的那几个方法；记下每次调用；`fail[方法名]` 放一个 BrainError 就让它抛。"""

    def __init__(self, customers=None) -> None:
        self.lock = threading.Lock()
        self.calls = []
        self.customers = customers if customers is not None else _sample_customers()
        self.meetings = {1: [{"id": 7, "customer_id": 1, "started_at": "2026-09-23 10:36:00",
                              "status": "analyzed", "share_state": "private",
                              "visit_purpose": "报价跟进", "contact_name": "王总",
                              "title": "中空玻璃报价", "title_source": "ai"},
                             {"id": 6, "customer_id": 1, "started_at": "2026-09-18 14:02:00",
                              "status": "transcribing", "share_state": "private"}]}
        self.recaps = {1: _RECAP}
        self.fail = {}
        self.lookup_hits = []
        self.next_id = 100
        #: get_customer 第二次起给回来的 updated_at（模拟手机上刚改过）
        self.bump_on_reread = None
        #: 重读（第二次 get_customer）时顺手把这几个联系人 id 从那家客户上删掉（模拟手机上删了人）
        self.drop_on_reread = ()
        #: 重读（第二次 get_customer）时这几格换成手机上刚改的值（不动 updated_at 以外的别的）
        self.reread_patch = {}
        self._gets = {}
        #: 方法名 → 先睡几秒再回（模拟请求在路上）
        self.delay = {}
        #: 列表按这个 id 顺序排（模拟服务器按最近联系倒序、两次请求之间顺序变了）；None = 插入顺序
        self.order = None
        #: 新建时服务器回来的那一份不带 id
        self.create_no_id = False
        #: 新建时服务器其实存上了、却超时了（客户端拿到的是 timeout）
        self.create_then_fail = None
        #: PATCH 时像真服务器那样查联系人 id：不属于这家的回 400
        self.strict_contacts = False
        #: 新建时服务器记的建档时间；None = 当下（北京时间）
        self.created_at = None
        #: PATCH 时服务器其实改上了、回应却没到（客户端拿到的是这个错）
        self.update_then_fail = None

    def factory(self):
        return self

    def close(self) -> None:
        pass

    def _rec(self, name, *args):
        with self.lock:
            self.calls.append((name,) + args)
        wait = self.delay.get(name)
        if wait:
            time.sleep(wait)
        err = self.fail.get(name)
        if err is not None:
            raise err

    def called(self, name):
        with self.lock:
            return [c for c in self.calls if c[0] == name]

    def list_customers(self, q="", limit=None, offset=0):
        self._rec("list_customers", q, limit, offset)
        rows = list(self.customers.values())
        if self.order is not None:
            rank = {cid: i for i, cid in enumerate(self.order)}
            rows.sort(key=lambda c: rank.get(c.get("id"), len(rank)))
        items = [c for c in rows if not q or q in (c.get("name") or "")]
        return CustomerPage.from_api({"items": items[offset:offset + (limit or 50)],
                                      "total": len(items)})

    def get_customer(self, cid):
        self._rec("get_customer", cid)
        if cid not in self.customers:
            raise BrainError("not_found", "要找的记录不存在，可能已经被删掉了。", status=404)
        n = self._gets[cid] = self._gets.get(cid, 0) + 1
        if n == 2 and self.reread_patch:
            self.customers[cid].update(self.reread_patch)
        if n >= 2 and self.bump_on_reread:
            self.customers[cid]["updated_at"] = self.bump_on_reread
            self.customers[cid]["short_name"] = "手机上改过的简称"
            if self.drop_on_reread:
                self.customers[cid]["contacts"] = [
                    x for x in self.customers[cid]["contacts"] if x.get("id") not in self.drop_on_reread]
        return Customer.from_api(self.customers[cid])

    def create_customer(self, payload):
        with self.lock:
            self.calls.append(("create_customer", payload))
        wait = self.delay.get("create_customer")
        if wait:
            time.sleep(wait)
        if self.fail.get("create_customer") is not None:
            raise self.fail["create_customer"]
        cid = self.next_id
        self.next_id += 1
        # 建档时间照服务器：北京时间、秒级（`db.now_ts`）；「刷新列表」靠它认「刚才建的」（C10）
        body = dict(payload, id=cid, updated_at="2026-09-25 10:00:00",
                    created_at=self.created_at or clock.now_str())
        self.customers[cid] = body
        if self.create_then_fail is not None:
            raise self.create_then_fail            # 服务器存上了，回应没到客户端
        if self.create_no_id:
            return Customer.from_api(dict(payload))
        return Customer.from_api(body)

    def update_customer(self, cid, patch):
        self._rec("update_customer", cid, patch)
        if self.strict_contacts and "contacts" in patch:
            mine = {x.get("id") for x in self.customers[cid].get("contacts", [])}
            for x in patch["contacts"]:
                if x.get("id") is not None and x["id"] not in mine:
                    raise BrainError("invalid", f"联系人 id {x['id']} 不属于该客户", status=400)
            kept = []
            for x in patch["contacts"]:
                if x.get("id") is None:
                    x = dict(x, id=self.next_id)
                    self.next_id += 1
                kept.append(x)
            patch = dict(patch, contacts=kept)
        if "bank_info" in patch:
            # 服务器那边 bank_info 是一格、整格替换（`_clean_bank_info`）
            bank = patch["bank_info"] or {}
            patch = {k: v for k, v in patch.items() if k != "bank_info"}
            patch["bank_info"] = dict(bank) if bank else None
        self.customers[cid].update(patch)
        self.customers[cid]["updated_at"] = "2026-09-25 11:00:00"
        if self.update_then_fail is not None:
            raise self.update_then_fail             # 服务器改上了，回应没到客户端
        return Customer.from_api(self.customers[cid])

    def delete_customer(self, cid):
        self._rec("delete_customer", cid)
        self.customers.pop(cid, None)

    def list_meetings(self, customer_id=None, limit=None, offset=0):
        self._rec("list_meetings", customer_id, limit, offset)
        items = self.meetings.get(customer_id, [])
        return MeetingPage.from_api({"items": items[:limit or 50], "total": len(items)})

    def customer_recap(self, cid, meetings=None):
        self._rec("customer_recap", cid)
        return Recap.from_api(self.recaps.get(cid, {"meetings_scanned": 0}))

    def lookup_by_phone(self, phone, limit=20):
        self._rec("lookup_by_phone", phone)
        return [PhoneHit.from_api(h) for h in self.lookup_hits]

    def patch_meeting(self, mid, **kw):
        self._rec("patch_meeting", mid, kw)
        return MeetingDetail.from_api({"id": mid, **kw})


def _page(fake=None, *, admin=False, monkeypatch=None, page_size=None):
    if monkeypatch is not None:
        monkeypatch.setattr(CustomersActivity, "_detect_admin", lambda self: admin)
    page = CustomersActivity()
    page.client_factory = (fake or FakeBrain()).factory
    page._confirm_dialogs = False           # noqa: SLF001
    page._exec_dialogs = False              # noqa: SLF001
    page.confirm_answers = {}
    if page_size is not None:
        page._settings = dataclasses.replace(page._settings,        # noqa: SLF001
                                             customer_page_size=page_size)
    navs = []
    page.navigate.connect(lambda key, params: navs.append((key, params)))
    page.navs = navs
    page.resize(1000, 760)
    return page


def _enter(page):
    page.on_enter()
    assert pb.wait_idle(page, 5000)


def _open(page, cid):
    assert page.open_customer(cid)
    assert pb.wait_idle(page, 5000)
    assert page.showing_detail()


# ════════════════════════════════════════════════════════════════════ 列表

def test_blocked_network_shows_the_reason_not_an_empty_list() -> None:
    """conftest 缺省把联网屏蔽了：不注入 client 直接建页进页，说的是屏蔽的原因，不是「还没有客户」。"""
    page = CustomersActivity()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    msg = pb.list_state(page).message()
    assert msg.startswith(ca.LIST_FAILED) and "测试不联网" in msg
    assert "还没有" not in msg
    assert page.count_text() == "" and page.more_text() == ""
    assert pb.list_state(page).action_text() == ""            # 断网：重试没用，不摆键
    assert ps.card_keys(page.grid()) == []
    # AI / 首页要新建客户：如实回原因，不打开编辑区
    out = page.apply_params({"focus": "new"})
    assert "测试不联网" in out and not page.showing_detail()
    pb.wait_idle(page, 3000)


def test_logged_out_says_why_without_a_jump() -> None:
    """没登录：只说原因，不摆「去设置登录」（2026-09-28 铁律 12：只为指路的跳转键删了）。"""
    fake = FakeBrain()
    fake.fail["list_customers"] = BrainError("no_session", NO_SESSION_MSG)
    page = _page(fake)
    _enter(page)
    msg = pb.list_state(page).message()
    assert msg == ca.LIST_FAILED + NO_SESSION_MSG
    assert "没有你名下" not in msg and page.count_text() == ""
    assert pb.list_state(page).action_text() == ""
    navs = list(page.navs)
    trigger_action(pb.list_state(page))
    assert page.navs == navs                                    # 没有键：不跳


def test_offline_says_not_fetched_and_never_empty() -> None:
    fake = FakeBrain()
    fake.fail["list_customers"] = BrainError("offline", offline_msg("106.15.230.133"))
    page = _page(fake)
    _enter(page)
    msg = pb.list_state(page).message()
    assert msg.startswith("客户列表没取回来：连不上明言大脑服务器")
    assert "还没有" not in msg and page.count_text() == "" and page.more_text() == ""
    assert pb.list_state(page).action_text() == "重试"
    fake.fail.clear()
    trigger_action(pb.list_state(page))
    assert pb.wait_idle(page, 5000)
    assert ps.card_keys(page.grid()) == [1, 2, 3] and page.count_text() == "3"


def test_both_empty_variants_and_the_query_variant(monkeypatch) -> None:
    """空态只说事实（2026-09-28 铁律 12：原先接「点「新建客户」录入第一家……」，标题行下面还挂一句
    可见范围的说明，都删了）。"""
    page = _page(FakeBrain(customers={}), monkeypatch=monkeypatch, admin=False)
    _enter(page)
    assert pb.list_state(page).message() == customer_flow.NO_CUSTOMERS_SALES == "没有你名下的客户。"
    assert page.count_text() == "0"
    assert pb.list_state(page).action_text() == ""

    admin = _page(FakeBrain(customers={}), monkeypatch=monkeypatch, admin=True)
    _enter(admin)
    assert pb.list_state(admin).message() == customer_flow.NO_CUSTOMERS_ADMIN == "没有客户。"

    page2 = _page(FakeBrain(), monkeypatch=monkeypatch, admin=False)
    _enter(page2)
    pb.search_box(page2).setText("不存在的")
    page2._search_now()                                       # noqa: SLF001 - 回车同此
    assert pb.wait_idle(page2, 5000)
    assert pb.list_state(page2).message() == customer_flow.empty_query_text("不存在的") \
        == "没有找到和「不存在的」匹配的客户。"
    # 标题行下面那句说明整个没了：页面上找不到它
    for w in page2.findChildren(QLabel):
        assert "和手机上是同一份" not in w.text() and "能看到全部销售" not in w.text()


def test_cards_and_load_more_with_total(monkeypatch) -> None:
    fake = FakeBrain()
    page = _page(fake, page_size=2, monkeypatch=monkeypatch, admin=True)
    _enter(page)
    assert ps.card_keys(page.grid()) == [1, 2]
    assert page.more_text() == "加载更多（共 3 家）" and page.count_text() == "3"
    items = page.grid().card_model().items()
    first = items[0]
    assert first.kind == "customer" and first.title == "山东冠鲁"
    assert first.lines == ("冠鲁 · 门窗厂", "主联系人 王总 13800138000")
    assert first.footer == "最近联系 2026-09-23 · 归属 sales01"      # 管理员才看得见归属
    assert items[1].footer.startswith("从未联系")
    page.refresh()                                              # 从头取的途中「加载更多」藏起来
    assert pb.list_state(page).is_loading() and page.more_text() == ""
    assert pb.wait_idle(page, 5000)
    assert page.more_text() == "加载更多（共 3 家）"
    page.load_more()
    assert page.more_text() == ca.MORE_BUSY and not page.buttons()["more"].isEnabled()
    assert page.buttons()["more"].toolTip() == ""                # 键上的字就是进度，不挂悬停
    assert pb.wait_idle(page, 5000)
    assert fake.called("list_customers")[-1][1:] == ("", 2, 2)
    assert ps.card_keys(page.grid()) == [1, 2, 3] and page.more_text() == ""
    assert pb.list_state(page).isHidden()


def test_search_is_debounced_into_one_request() -> None:
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    before = len(fake.called("list_customers"))
    page.show()
    box = pb.search_box(page)
    box.setFocus()
    # 一个字一个字地打（QTest.keyClicks 打中文在 PySide6 离屏上会让进程直接退出，这里照样发 textEdited）
    for text in ("冠", "冠鲁"):
        box.setText(text)
        box.textEdited.emit(text)
        _app.processEvents()
    assert len(fake.called("list_customers")) == before        # 还在防抖，一个请求都没发
    assert _spin(lambda: len(fake.called("list_customers")) > before, 3.0)
    assert pb.wait_idle(page, 5000)
    sent = fake.called("list_customers")[before:]
    assert [c[1] for c in sent] == ["冠鲁"]                    # 两个字只发了一次
    assert ps.card_keys(page.grid()) == [1]
    # 回车立刻问
    QTest.keyClick(pb.search_box(page), Qt.Key.Key_Return)
    assert pb.wait_idle(page, 5000)
    assert fake.called("list_customers")[-1][1] == "冠鲁"
    page.hide()


def test_card_menu_lists_actions_without_exec() -> None:
    """卡片菜单是 table_menu 那一份（复制、全选、问 AI）+ 本页的两项；原来的三项一项不少、顺序不变。"""
    page = _page()
    _enter(page)
    texts = page.show_card_menu(1)
    mine = [t for t in texts if t in ("打开", ca.FIND_ORDERS_TEXT, ca.DELETE_MENU_TEXT)]
    assert mine == ["打开", ca.FIND_ORDERS_TEXT, ca.DELETE_MENU_TEXT]
    assert "全选" in texts and "问 AI" in texts
    # 一张都没指着：该灰的全灰着（2026-09-28 铁律 12 起不说为什么，菜单也不开悬停）
    page.show_card_menu(999)
    menu = page._last_menu                                       # noqa: SLF001
    acts = {a.text(): a for a in menu.actions() if not a.isSeparator()}
    for key in ("打开", ca.FIND_ORDERS_TEXT, ca.DELETE_MENU_TEXT):
        assert not acts[key].isEnabled(), key
    for key in (ca.FIND_ORDERS_TEXT, ca.DELETE_MENU_TEXT):
        # 没设过悬停：Qt 缺省回的是项的名字（去掉末尾的「…」），不是一句原因
        assert key.startswith(acts[key].toolTip()), (key, acts[key].toolTip())
    assert not menu.toolTipsVisible()


# ════════════════════════════════════════════════════════════════════ 新建 / 编辑 / 删除

def test_create_customer_posts_the_payload_and_goes_back() -> None:
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    assert page.new_customer()
    ed = page.editor()
    assert page.showing_detail() and page._detail_title.text() == ca.NEW_TITLE  # noqa: SLF001
    assert history_view(page).isHidden() and page.recap_view().isHidden()
    assert page.buttons()["delete"].isHidden() and page.buttons()["orders"].isHidden()
    page.save()                                               # 没填名称：拦下、说手机端那句
    assert pb.detail_state(page).message() == "客户名称不能为空"
    assert not fake.called("create_customer")
    ed.edit("name").setText("新来的客户")
    row = ed.add_contact()
    row.edit("phone").setText("13900000000")
    page.save()                                               # 联系人没填姓名
    # 那句由 bll/brain/drafts.CONTACT_NAME_REQUIRED 给（手机端原文，它后半句的去留归 bll 那一波）
    from bll.brain.drafts import CONTACT_NAME_REQUIRED

    assert pb.detail_state(page).message() == CONTACT_NAME_REQUIRED
    row.edit("name").setText("孙总")
    ed._company_chips.click("散客")                                # noqa: SLF001
    page.save()
    assert pb.wait_idle(page, 5000)
    payload = fake.called("create_customer")[0][1]
    assert payload["name"] == "新来的客户" and payload["company_type"] == "散客"
    assert payload["contacts"][0]["name"] == "孙总"
    assert not page.showing_detail()
    assert pb.list_state(page).message().startswith("已新建客户「新来的客户」")


def test_edit_sends_only_the_changed_field() -> None:
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    ed = page.editor()
    assert ed.edit("name").text() == "山东冠鲁" and not ed._last_contact.isHidden() \
        and ed._last_contact.text() == "最近联系 2026-09-23"  # noqa: SLF001
    assert page._detail_title.text() == "山东冠鲁"
    page.save()                                               # 一格没改
    assert pb.detail_state(page).message() == ca.NOTHING_TO_SAVE
    assert not fake.called("update_customer")
    ed.edit("short_name").setText("冠鲁门窗")
    page.save()
    assert pb.wait_idle(page, 5000)
    assert fake.called("update_customer") == [("update_customer", 1, {"short_name": "冠鲁门窗"})]
    assert len(fake.called("get_customer")) == 1               # 没带联系人：不重读
    assert not page.showing_detail()
    assert pb.list_state(page).message().startswith("已保存「山东冠鲁」")


def test_unknown_enum_value_survives_a_save() -> None:
    """服务器上的「幕墙公司」不在电脑版清单里：多摆一颗保住，改别的时它不进 PATCH、也不被清掉。"""
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 2)
    chips = page.editor()._company_chips                          # noqa: SLF001
    assert chips.value() == "幕墙公司" and extra_value(chips) == "幕墙公司"
    page.editor().edit("industry").setText("幕墙")
    page.save()
    assert pb.wait_idle(page, 5000)
    assert fake.called("update_customer")[0][2] == {"industry": "幕墙"}


def test_delete_asks_first_then_deletes() -> None:
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.confirm_answers = {"delete": False}
    page.delete_customer()
    assert page.last_confirm[0] == "delete" and "山东冠鲁" in page.last_confirm[2]
    # 确认框只剩问题 + 对象名 + 删了之后怎样（铁律 12）
    assert page.last_confirm[2] == "删除客户「山东冠鲁」？"           # 2026-10-15 后果那半句删了
    assert not fake.called("delete_customer") and page.showing_detail()
    page.confirm_answers = {"delete": True}
    page.delete_customer()
    assert pb.wait_idle(page, 5000)
    assert fake.called("delete_customer") == [("delete_customer", 1)]
    assert not page.showing_detail()
    assert pb.list_state(page).message().startswith("已删除「山东冠鲁」")
    assert 1 not in ps.card_keys(page.grid())


def test_contacts_change_rereads_and_asks_on_conflict() -> None:
    fake = FakeBrain()
    fake.bump_on_reread = "2026-09-25 09:59:00"               # 手机上刚改过
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().contact_rows()[0].edit("role").setText("董事长")
    page.confirm_answers = {"conflict": False}                  # 重新载入
    page.save()
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm[0] == "conflict"
    assert len(fake.called("get_customer")) == 2 and not fake.called("update_customer")
    assert page.showing_detail()
    assert page.editor().edit("short_name").text() == "手机上改过的简称"
    assert page.editor().contact_rows()[0].edit("role").text() == "总经理"
    assert pb.detail_state(page).message() == ca.RELOADED_TEXT
    assert page.last_confirm[2] == ca.CONFLICT_BODY and ca.CONFLICT_BODY.endswith("？")   # 只剩问题
    assert "不保存" not in ca.CONFLICT_BODY and "不覆盖" not in ca.CONFLICT_BODY

    # 再改一次、这回「仍然保存」：照发（不再重读一遍卡住）
    page.editor().contact_rows()[0].edit("role").setText("董事长")
    fake.bump_on_reread = "2026-09-25 10:30:00"
    page.confirm_answers = {"conflict": True}
    page.save()
    assert pb.wait_idle(page, 5000)
    sent = fake.called("update_customer")
    assert len(sent) == 1 and sent[0][2]["contacts"][0]["role"] == "董事长"
    assert sent[0][2]["contacts"][0]["id"] == 11                 # 全量清单，带 id
    assert not page.showing_detail()


def test_unsaved_guard_on_back_and_on_opening_another() -> None:
    page = _page()
    _enter(page)
    _open(page, 1)
    page.editor().edit("industry").setText("门窗")
    page.confirm_answers = {"discard": False}                   # 继续编辑
    page._on_back()                                             # noqa: SLF001
    assert page.showing_detail() and page.last_confirm[0] == "discard"
    assert page.editor().edit("industry").text() == "门窗"
    assert not page.open_customer(2)
    assert page.editor().edit("name").text() == "山东冠鲁"
    page.confirm_answers = {"discard": True}                    # 放弃改动
    assert page.open_customer(2)
    assert pb.wait_idle(page, 5000)
    assert page.editor().edit("name").text() == "金昌达"
    # 没改动时返回不问
    page.last_confirm = None
    page._on_back()                                             # noqa: SLF001
    assert not page.showing_detail() and page.last_confirm is None


def test_401_on_save_keeps_the_draft() -> None:
    fake = FakeBrain()
    fake.fail["update_customer"] = BrainError("expired", EXPIRED_MSG, status=401)
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().edit("short_name").setText("冠鲁门窗")
    page.save()
    assert pb.wait_idle(page, 5000)
    assert page.showing_detail()
    assert page.editor().edit("short_name").text() == "冠鲁门窗"
    assert pb.detail_state(page).message() == ca.SAVE_FAILED + EXPIRED_MSG
    assert pb.detail_state(page).action_text() == ""               # 只说原因（不摆「去设置登录」、不给重试）
    assert page.buttons()["save"].isEnabled()                   # 写完了，键放开
    assert page.is_dirty()


def test_relogin_as_the_same_user_keeps_the_draft_and_saves(monkeypatch) -> None:
    """401 之后到设置页重新登录同一个账号（令牌换了）：草稿还在，「登录过期」那句收回，再存就存上了。"""
    from bll.brain import session

    who = {"now": ("tok-a", "sales01", "")}
    monkeypatch.setattr(session, "current_session", lambda: who["now"])
    fake = FakeBrain()
    fake.fail["update_customer"] = BrainError("expired", EXPIRED_MSG, status=401)
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().edit("short_name").setText("冠鲁门窗")
    page.save()
    assert pb.wait_idle(page, 5000)
    assert pb.detail_state(page).message() == ca.SAVE_FAILED + EXPIRED_MSG
    who["now"] = ("tok-a2", "sales01", "")
    fake.fail.clear()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert page.showing_detail() and page.editor().edit("short_name").text() == "冠鲁门窗"
    assert pb.detail_state(page).isHidden()
    page.save()
    assert pb.wait_idle(page, 5000)
    assert fake.called("update_customer")[-1] == ("update_customer", 1, {"short_name": "冠鲁门窗"})
    assert not page.showing_detail()


def test_buttons_are_disabled_while_loading_and_say_nothing() -> None:
    """客户还没取回来时保存 / 删除灰着；灰着不说为什么（2026-09-28 铁律 12），状态条说正在取。"""
    fake = FakeBrain()
    gate = threading.Event()
    real = fake.get_customer

    def slow(cid):
        gate.wait(3)
        return real(cid)

    fake.get_customer = slow
    page = _page(fake)
    _enter(page)
    page.open_customer(1)
    save = page.buttons()["save"]
    assert not save.isEnabled() and save.toolTip() == ""
    assert not page.buttons()["delete"].isEnabled() and page.buttons()["delete"].toolTip() == ""
    assert pb.detail_state(page).message() == ca.DETAIL_LOADING
    gate.set()
    assert pb.wait_idle(page, 5000)
    assert save.isEnabled()


# ════════════════════════════════════════════════════════════════════ 历史记录 / 上次这家

def test_recap_titles_notes_and_not_verbatim_line() -> None:
    page = _page()
    _enter(page)
    _open(page, 1)
    rv = page.recap_view()
    # 开头那句只说数据（手机端原文后半句「见客户前扫一眼。条目只读，请核对后再用。」是提示）
    assert header_text(rv) == "按最近 3 场已复盘的记录整理"
    concerns = section_texts(rv, "concerns")
    assert concerns[0] == "担心交期赶不上\n疑虑 · 2026-09-23 · 03:12"
    # 非原话：不标 mm:ss；服务器文本过了 plain()（剥掉 emoji 与粗体记号）。
    # 2026-10-15 界面上不说 AI 怎么干的活：原先追的那行「AI 整理，未对上原话」不摆了
    assert concerns[1].endswith("在意膜的品牌\n在意 · 2026-09-18"), concerns[1]
    assert present.NOT_VERBATIM_NOTE not in "\n".join(concerns)
    assert "**" not in concerns[1] and "00:05" not in concerns[1]
    assert section_texts(rv, "promises") == [present.RECAP_EMPTY["promises"]]
    assert section_texts(rv, "todos_open") == ["发两套报价\n2026-09-23"]
    texts = rv.all_texts()
    for key in present.RECAP_ORDER:
        assert present.RECAP_TITLES[key] in texts
    assert not any("可能已谈定" in t for t in texts)                # 副标不摆（铁律 12）
    assert all(r.toolTip() == "" for r in rv.rows())              # 每一条不挂「去「会话记录」看……」
    # 点一条去会话记录那一场
    rv.rows()[0].click()
    assert page.navs[-1] == ("meetings", {"meeting_id": 7})


def test_recap_failure_says_not_fetched_with_retry() -> None:
    fake = FakeBrain()
    fake.fail["customer_recap"] = BrainError("timeout", "明言大脑服务器太久没有回应，请稍后重试。")
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    sp = page.recap_view().state_panel()
    assert sp.message().startswith("上次这家没取回来：明言大脑服务器太久没有回应")
    assert sp.action_text() == "重试"
    assert section_texts(page.recap_view(), "concerns") == []


def test_history_rows_click_to_meetings_and_the_admin_wording(monkeypatch) -> None:
    fake = FakeBrain()
    page = _page(fake, monkeypatch=monkeypatch, admin=False)
    _enter(page)
    _open(page, 1)
    hv = history_view(page)
    rows = pb.row_texts(hv)
    assert rows[0].startswith("中空玻璃报价 2026-09-23 10:36 · 报价跟进 · 和 王总 谈")
    assert rows[1].endswith("转写中")                           # 不是已复盘的才标状态
    assert fake.called("list_meetings")[0][1:3] == (1, defaults().timeline_limit)
    hv._rows[1].click()                                           # noqa: SLF001
    assert page.navs[-1] == ("meetings", {"meeting_id": 6})

    _open(page, 3)                                              # 没挂记录的一家
    assert hv.state_panel().message() == ce.HISTORY_NONE_TEXT == "你录的记录里没有挂在这家名下的"
    assert hv.state_panel().action_text() == ""
    assert all(not r.toolTip() for r in hv.findChildren(QPushButton))

    # 管理员：同一句事实（「你录的」已经说清范围）；原先另写一段括号说明、摆一颗「去团队共享看」，
    # 2026-09-28 铁律 12 删掉（只为指路的跳转键）
    admin = _page(fake, monkeypatch=monkeypatch, admin=True)
    _enter(admin)
    _open(admin, 3)
    sp = history_view(admin).state_panel()
    assert sp.message() == ce.HISTORY_NONE_TEXT
    assert sp.action_text() == ""
    navs = list(admin.navs)
    trigger_action(sp)
    assert admin.navs == navs


def test_find_orders_goes_to_resources_with_the_customer_name() -> None:
    page = _page()
    _enter(page)
    _open(page, 1)
    btn = page.buttons()["orders"]
    assert not btn.isHidden() and btn.isEnabled()
    btn.click()
    assert page.navs[-1] == ("orders", {"customer": "山东冠鲁"})
    assert page.showing_detail()                                 # 切页不丢编辑区


def test_refresh_never_rebuilds_the_open_editor() -> None:
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().edit("name").setText("我正在改的名字")
    page.refresh()
    assert pb.wait_idle(page, 5000)
    assert page.editor().edit("name").text() == "我正在改的名字"
    assert len(fake.called("get_customer")) == 1                # 客户本身不重取
    assert len(fake.called("list_meetings")) == 2               # 只重取历史记录与回看
    assert len(fake.called("customer_recap")) == 2


def test_phone_lookup_notes_a_hit_on_another_customer() -> None:
    fake = FakeBrain()
    fake.lookup_hits = [{"customer_id": 3, "customer_name": "米兰之窗", "contact_id": 31,
                         "contact_name": "赵经理", "phone": "13700000000"},
                        {"customer_id": 1, "customer_name": "山东冠鲁", "contact_id": 11,
                         "contact_name": "王总"}]
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    row = page.editor().add_contact()
    row.edit("phone").setText("13700000000")
    row.edit("phone").editingFinished.emit()
    assert pb.wait_idle(page, 5000)
    assert fake.called("lookup_by_phone") == [("lookup_by_phone", "13700000000")]
    assert phone_note(row) == "这个号码已是「米兰之窗」的联系人 赵经理"   # 本家的那条不提
    row.edit("phone").setText("123")                              # 不足 6 位：不查
    row.edit("phone").editingFinished.emit()
    assert pb.wait_idle(page, 3000)
    assert len(fake.called("lookup_by_phone")) == 1 and phone_note(row) == ""


# ════════════════════════════════════════════════════════════════════ apply_params

def test_apply_params_new_prefills_and_links_a_meeting() -> None:
    fake = FakeBrain()
    page = _page(fake)
    out = page.on_enter({"focus": "new", "name": "录音里的客户", "phone": "13600000000",
                         "link_meeting_id": 42})
    assert out.startswith(ca.NEW_OPENED) and "记录 #42" in out and "补上姓名" in out
    assert page.showing_detail()
    ed = page.editor()
    assert ed.edit("name").text() == "录音里的客户"
    assert ed.contact_rows()[0].edit("phone").text() == "13600000000"
    assert not page.is_dirty()                                  # 预填的不算人改的
    ed.contact_rows()[0].edit("name").setText("周总")
    page.save()
    assert pb.wait_idle(page, 5000)
    assert fake.called("patch_meeting") == [("patch_meeting", 42, {"customer_id": 100})]
    assert page.navs[-1] == ("meetings", {
        "meeting_id": 42, "notice": "已新建客户「录音里的客户」并把记录 #42 关联到这家"})


def test_apply_params_customer_id_and_keyword() -> None:
    fake = FakeBrain()
    page = _page(fake)
    out = page.on_enter({"customer_id": 2})
    assert out == "正在打开客户 #2……"
    assert pb.wait_idle(page, 5000)
    assert page.editor().edit("name").text() == "金昌达"
    assert page.apply_params({"customer_id": "abc"}).startswith("客户编号「abc」认不出")
    out = page.apply_params({"keyword": "米兰"})
    assert "米兰" in out
    assert pb.wait_idle(page, 5000)
    assert not page.showing_detail() and pb.search_box(page).text() == "米兰"
    assert ps.card_keys(page.grid()) == [3]
    assert page.apply_params({"whatever": 1}) == "已打开「客户」页"
    # 认不得的 focus：照常进页、照常取列表
    page2 = _page(fake)
    before = len(fake.called("list_customers"))
    assert page2.on_enter({"focus": "somewhere"}) == "已打开「客户」页"
    assert pb.wait_idle(page2, 5000)
    assert len(fake.called("list_customers")) == before + 1


def test_apply_params_with_a_dirty_editor_keeps_the_draft() -> None:
    page = _page()
    _enter(page)
    _open(page, 1)
    page.editor().edit("industry").setText("门窗")
    out = page.apply_params({"focus": "new"})
    assert "改动还没保存" in out and "山东冠鲁" in out
    assert page.editor().edit("industry").text() == "门窗"
    assert page.last_confirm is None                            # 不弹窗


def test_home_card_focus_new_opens_a_blank_editor() -> None:
    page = _page()
    out = page.on_enter({"focus": "new"})
    assert out == ca.NEW_OPENED and page.showing_detail()
    assert page.editor().edit("name").text() == ""


# ════════════════════════════════════════════════════════════════════ 换账号

def test_account_change_clears_the_data(monkeypatch) -> None:
    from bll.brain import session

    who = {"now": ("tok-a", "sales01", "")}
    monkeypatch.setattr(session, "current_session", lambda: who["now"])
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    assert ps.card_keys(page.grid()) == [1, 2, 3]
    _open(page, 1)
    page.editor().edit("industry").setText("门窗")

    # 同一个人重新登录（令牌换了）：草稿留着
    who["now"] = ("tok-a2", "sales01", "")
    page.on_identity_changed()
    assert page.showing_detail() and page.editor().edit("industry").text() == "门窗"

    # 换了一个人：清空、回列表、重取，草稿不许留给下一个账号
    who["now"] = ("tok-b", "sales02", "")
    calls = len(fake.called("list_customers"))
    page.on_enter()
    assert not page.showing_detail()
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("list_customers")) == calls + 1
    assert "账号换了" in pb.list_state(page).message()           # 丢了草稿要说一句
    assert page.editor().edit("industry").text() == ""


# ════════════════════════════════════════════════════════════════════ 纯文字（B13 / B15）

#: 服务器来的脏客户名：emoji + Markdown 粗体 + HTML 标签
DIRTY = "✅ **山东冠鲁** <b>重点</b>"
#: 剥过记号之后（HTML 标签不是记号，文字照留，只是不许被当成富文本画）
DIRTY_SHOWN = "山东冠鲁 <b>重点</b>"


def _rich_labels(root) -> list:
    """装着「<」的标签（服务器来的 `<b>` 之类）都得按纯文字画；返回不是的那几个。"""
    bad = []
    for lab in root.findChildren(QLabel):
        if "<" in lab.text() and lab.textFormat() != Qt.TextFormat.PlainText:
            bad.append(f"{lab.objectName() or '未命名'}「{lab.text()[:30]}」")
    return bad


def test_populated_page_text_is_plain(monkeypatch) -> None:
    """客户名换成带 emoji、Markdown、HTML 的脏数据：卡片、详情标题、历史记录、菜单、删除确认都剥干净，
    `<b>` 不许被当富文本画；**编辑框里保留原值**（剥过的话一保存就把服务器上的客户数据改写了）。"""
    from tests.test_plain_text_ui import _offenders, _visible_texts

    fake = FakeBrain()
    c1 = fake.customers[1]
    c1["name"] = DIRTY
    c1["short_name"] = "## 冠鲁"
    c1["owner_username"] = "sales**01**"
    c1["contacts"][0].update(name="王总 ✅", phone="13800138000 ✅")
    fake.meetings[1][0].update(title="✅ **中空玻璃报价** <b>b</b>", visit_purpose="报价跟进✅",
                               contact_name="王总 **")
    page = _page(fake, monkeypatch=monkeypatch, admin=True)
    _enter(page)
    found = list(_visible_texts(page))
    cards = page.grid().card_model().items()
    found += [("卡片", " ".join((i.title, *i.lines, i.footer, i.tooltip, *map(str, i.copy_values))))
              for i in cards]
    assert cards[0].title == DIRTY_SHOWN and cards[0].footer.endswith("归属 sales01")
    page.show_card_menu(1)
    found += [("菜单", a.text()) for a in page._last_menu.actions()]        # noqa: SLF001
    found += [("菜单提示", a.toolTip()) for a in page._last_menu.actions()]  # noqa: SLF001
    _open(page, 1)
    found += list(_visible_texts(page))
    found += [("回看", t) for t in page.recap_view().all_texts()]
    found += [("历史记录", t) for t in pb.row_texts(history_view(page))]
    assert page._detail_title.text() == DIRTY_SHOWN                         # noqa: SLF001
    assert page.editor().edit("name").text() == DIRTY                # 编辑框里是原值
    page.confirm_answers = {"delete": False}
    page.delete_customer()
    found.append(("删除确认", page.last_confirm[2]))
    assert DIRTY_SHOWN in page.last_confirm[2]
    page.editor().edit("industry").setText("门窗")
    found.append(("退出提醒", page.unsaved_reason()))
    assert any("上次他关心的" in t for _w, t in found)
    assert not _offenders(found), "\n".join(_offenders(found))
    assert not _rich_labels(page), _rich_labels(page)


def test_delete_confirm_body_is_drawn_as_plain_text() -> None:
    """真弹一次删除确认框（定时器读完就关）：正文剥过记号，而且按纯文字画（`<b>` 不当富文本）。"""
    from PySide6.QtCore import QTimer

    fake = FakeBrain()
    fake.customers[1]["name"] = DIRTY
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page._confirm_dialogs = True                              # noqa: SLF001
    seen = []

    def grab():
        dlg = QApplication.activeModalWidget()
        if dlg is None:
            seen.append(None)
            return
        lab = dlg.findChild(QLabel, "confirmBody")
        seen.append((lab.text(), lab.textFormat()))
        dlg.reject()

    QTimer.singleShot(80, grab)
    assert page.confirm_delete(DIRTY) is False
    assert seen and seen[0] is not None
    text, fmt = seen[0]
    assert fmt == Qt.TextFormat.PlainText
    assert "✅" not in text and "**" not in text and DIRTY_SHOWN in text


# ════════════════════════════════════════════════════════════════════ B1 本机身份失效 ≠ 换了账号

LOST = "离线太久了，需要回连一次公司账号服务。"


def _who(monkeypatch, start=("tok-a", "sales01", "")):
    from bll.brain import session

    who = {"now": start}
    monkeypatch.setattr(session, "current_session", lambda: who["now"])
    return who


def test_b1_identity_lost_keeps_the_draft_and_locks_the_editor(monkeypatch) -> None:
    """R2#1：身份失效时本机取不到账号名（空串），设置页每露面一次就通知一次。原先当成「换了账号」：
    草稿清掉、还说「账号换了」。现在草稿留着、编辑区锁住并说原因，登录回同一个账号接着存。"""
    who = _who(monkeypatch)
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().edit("short_name").setText("改过的简称")
    who["now"] = ("", "", LOST)
    page.on_leave()
    page.on_identity_changed()                                  # 设置页露面时壳层就这么调
    assert page.showing_detail() and is_locked(page)
    assert page.editor().edit("short_name").text() == "改过的简称" and page.is_dirty()
    assert "账号换了" not in page._pending_notice              # noqa: SLF001
    st = pb.detail_state(page)
    # 原因说在状态条上（结果）；不摆「去设置登录」（铁律 12）
    assert st.message() == ca.LOCKED_DETAIL + LOST and st.action_text() == ""
    assert "改动还留在这里" in st.message() and "重新登录" not in ca.LOCKED_DETAIL
    ed = page.editor()
    assert not ed.isEnabled() and pb.disabled_reason(ed) == ca.locked_reason(LOST)
    save = page.buttons()["save"]
    assert not save.isEnabled() and save.toolTip() == ""          # 灰着不说为什么
    btns = ed.findChildren(QPushButton)
    assert btns and all(b.toolTip() == "" for b in btns)
    # 还没登录就回到这一页：照样留着、照样锁着，不去服务器取
    before = len(fake.calls)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert page.showing_detail() and is_locked(page) and len(fake.calls) == before
    # 登录回同一个账号（令牌换了）：解锁、原因收回、草稿还在、存得上
    who["now"] = ("tok-a2", "sales01", "")
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert not is_locked(page) and ed.isEnabled() and pb.detail_state(page).isHidden()
    add = [b for b in ed.findChildren(QPushButton) if b.text() == ce.ADD_CONTACT_TEXT][0]
    assert add.isEnabled() and add.toolTip() == ""               # 放开了；本来就不挂说明
    page.save()
    assert pb.wait_idle(page, 5000)
    assert fake.called("update_customer")[-1] == ("update_customer", 1, {"short_name": "改过的简称"})


def test_b1_identity_lost_on_the_list_keeps_the_cards(monkeypatch) -> None:
    who = _who(monkeypatch)
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    assert ps.card_keys(page.grid()) == [1, 2, 3]
    who["now"] = ("", "", LOST)
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert ps.card_keys(page.grid()) == [1, 2, 3]              # 数据留着
    assert pb.list_state(page).message() == ca.LOCKED_LIST + LOST
    assert pb.list_state(page).action_text() == ""
    calls = len(fake.called("list_customers"))
    who["now"] = ("tok-a2", "sales01", "")
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert not is_locked(page) and len(fake.called("list_customers")) == calls + 1
    assert pb.list_state(page).isHidden()


def test_b1_lost_then_someone_else_logs_in_drops_the_draft(monkeypatch) -> None:
    """锁着的时候不能把「上一个账号是谁」也忘了：失效之后换了个人登录，照样要认出换了人、清掉草稿。"""
    who = _who(monkeypatch)
    page = _page(FakeBrain())
    _enter(page)
    _open(page, 1)
    page.editor().edit("industry").setText("门窗")
    who["now"] = ("", "", LOST)
    page.on_identity_changed()
    assert page.showing_detail() and page.editor().edit("industry").text() == "门窗"
    who["now"] = ("tok-b", "sales02", "")
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert not page.showing_detail() and not is_locked(page)
    assert "账号换了" in pb.list_state(page).message()
    assert page.editor().edit("industry").text() == ""


def test_b1_going_to_settings_to_log_in_keeps_the_draft(monkeypatch) -> None:
    """真窗口：存的时候发现没身份 → 人自己切去设置页 → 设置页露面通知身份变了。原先草稿当场就没了。
    （2026-09-28 铁律 12 起状态条上不再摆「去设置登录」，人从侧栏过去；这条钉的是切过去之后草稿还在。）"""
    from activity.main_window import MainWindow

    who = _who(monkeypatch)
    monkeypatch.setattr(CustomersActivity, "_detect_admin", lambda self: False)
    fake = FakeBrain()
    win = MainWindow()
    win.show()
    try:
        page = win._pages["customers"]                        # noqa: SLF001
        page.client_factory = fake.factory
        page._confirm_dialogs = False                         # noqa: SLF001
        win._go("customers")                                  # noqa: SLF001
        assert pb.wait_idle(page, 5000)
        _open(page, 1)
        page.editor().edit("short_name").setText("改过的简称")
        who["now"] = ("", "", LOST)
        fake.fail["update_customer"] = BrainError("no_session", LOST)
        page.save()
        assert pb.wait_idle(page, 5000)
        assert pb.detail_state(page).message() == ca.SAVE_FAILED + LOST
        assert pb.detail_state(page).action_text() == ""
        win._go("settings")                                   # noqa: SLF001 - 人从侧栏切过去
        _app.processEvents()
        assert win.current_page_key() == "settings"
        assert page.showing_detail() and is_locked(page)
        assert page.editor().edit("short_name").text() == "改过的简称"
    finally:
        win.close()


# ════════════════════════════════════════════════════════════════════ B2 冲突时「仍然保存」

def test_b2_overwrite_realigns_against_the_fresh_copy() -> None:
    """R1#3：手机上删了联系人 11，这边改的正是他。原先「仍然保存」照发旧 PATCH（带 id 11），
    服务器回 400、再点再 400。现在拿重读回来的那份对齐：11 去掉 id 当新建发；
    手机上改的简称（人这边没碰过）不拿打开时的旧值盖回去。"""
    fake = FakeBrain()
    fake.bump_on_reread = "2026-09-25 09:59:00"
    fake.drop_on_reread = (11,)
    fake.strict_contacts = True
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().contact_rows()[0].edit("role").setText("董事长")
    page.editor().edit("industry").setText("门窗")
    page.confirm_answers = {"conflict": True}
    page.save()
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm[0] == "conflict"
    sent = fake.called("update_customer")
    assert len(sent) == 1, pb.detail_state(page).message()
    patch = sent[0][2]
    assert "id" not in patch["contacts"][0] and patch["contacts"][0]["role"] == "董事长"
    assert patch["industry"] == "门窗"
    assert "short_name" not in patch                             # 手机上改的，人没碰过
    assert not page.showing_detail()
    assert pb.list_state(page).message().startswith("已保存「山东冠鲁」")


def test_b2_overwrite_patch_keeps_ids_that_still_exist() -> None:
    from bll.brain.models import Customer as C

    original = C.from_api(_sample_customers()[3])
    fresh = C.from_api(dict(_sample_customers()[3], short_name="手机上改的",
                            contacts=[{"id": 31, "name": "赵经理"}]))
    draft = ca.CustomerDraft.from_customer(original)
    draft.contacts[1].role = "工程师"                              # 钱工（32）手机上已经删了
    out = ca.overwrite_patch(draft, original, fresh)
    assert set(out) == {"contacts"}
    assert out["contacts"][0]["id"] == 31 and "id" not in out["contacts"][1]


# ════════════════════════════════════════════════════════════════════ B3 加载更多时顺序变了

def test_b3_load_more_refetches_when_the_order_shifted() -> None:
    """R1#2：两次请求之间 3 号刚录了一场排到了最前面，offset 2 那一页回来的是已有的 2 号——
    原先拼上去一行都不多，「加载更多（共 3 家）」点多少次都一样（卡死），3 号永远出不来。"""
    fake = FakeBrain()
    page = _page(fake, page_size=2)
    _enter(page)
    assert ps.card_keys(page.grid()) == [1, 2]
    fake.order = [3, 1, 2]
    page.load_more()
    assert pb.wait_idle(page, 5000)
    assert fake.called("list_customers")[-1][1:] == ("", 4, 0)     # 已有 2 家 + 一页 2 家，从头取
    assert ps.card_keys(page.grid()) == [3, 1, 2]
    assert page.more_text() == "" and page.count_text() == "3"


# ════════════════════════════════════════════════════════════════════ B4 被挡下的「建档并关联」

def test_b4_new_request_while_dirty_is_said_on_the_page_and_offered_later() -> None:
    """R2#5：人点出来的跳转，壳层丢掉返回值——只回返回值等于一声不吭。现在理由写在编辑区（警告色），
    请求记下来，放弃改动回到列表时提醒「现在去新建？」，点了就接着建、存好照样去关联。"""
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().edit("industry").setText("门窗")
    said = page.apply_params({"focus": "new", "name": "新客户甲", "link_meeting_id": 7})
    assert "改动还没保存" in said
    st = pb.detail_state(page)
    assert "记录 #7" in st.message() and "新客户甲" in st.message() and "改动还没保存" in st.message()
    assert st.property("tone") == "warn"
    assert page.editor().edit("industry").text() == "门窗"
    page.confirm_answers = {"discard": True}
    page._on_back()                                             # noqa: SLF001
    assert not page.showing_detail()
    lst = pb.list_state(page)
    assert "刚才要为记录 #7 建档" in lst.message() and lst.action_text() == ca.OFFER_ACTION
    trigger_action(lst)
    assert page.showing_detail() and page.editor().edit("name").text() == "新客户甲"
    page.save()
    assert pb.wait_idle(page, 5000)
    assert fake.called("patch_meeting") == [("patch_meeting", 7, {"customer_id": 100})]


def test_b4_new_request_while_saving_is_offered_after_the_save() -> None:
    fake = FakeBrain()
    fake.delay["update_customer"] = 0.4
    page = _page(fake)
    _enter(page)
    _open(page, 2)
    page.editor().edit("short_name").setText("金")
    page.save()
    said = page.apply_params({"focus": "new", "name": "新客户甲", "link_meeting_id": 7})
    assert ca.SAVING in said                    # 照实说在做的是哪一件（C16）
    assert "记录 #7" in pb.detail_state(page).message()
    assert pb.wait_idle(page, 5000)
    assert not page.showing_detail()
    msg = pb.list_state(page).message()
    assert msg.startswith("已保存「金昌达」") and "刚才要为记录 #7 建档" in msg
    assert pb.list_state(page).action_text() == ca.OFFER_ACTION


def _leaves_on_navigate(page):
    """像壳层那样：页面请求跳去别的页时，壳层当场（同步）调这一页的 on_leave。"""
    page.navigate.connect(lambda key, _params: page.on_leave() if key != page.page_key else None)


@every_row("while_saving", [True, False])
def test_b4_offer_survives_a_linked_create_that_jumps_to_meetings(while_saving) -> None:
    """复核缺口：正在「为记录 #7 建档」（存的途中 / 草稿没存）又来一次「为记录 #9 建档」被挡下；
    #7 存好、关联成功、跳去「会话记录」。原先跳之前 `_leave_detail` 就把 #9 那一次取走、说给马上要
    离开的列表听，回到客户页时列表重取把状态条清空——「刚才要为记录 #9 建档」一个字都不剩。"""
    fake = FakeBrain()
    page = _page(fake)
    _leaves_on_navigate(page)
    page.on_enter({"focus": "new", "name": "新客户甲", "link_meeting_id": 7})
    if while_saving:
        fake.delay["create_customer"] = 0.4
        page.save()
        said = page.apply_params({"focus": "new", "name": "新客户乙", "link_meeting_id": 9})
        assert ca.SAVING in said                    # 照实说在做的是哪一件（C16）
    else:
        page.editor().edit("tax_no").setText("91370000")           # 草稿有改动、还没存
        said = page.apply_params({"focus": "new", "name": "新客户乙", "link_meeting_id": 9})
        assert "改动还没保存" in said
        page.save()
    assert pb.wait_idle(page, 5000)
    assert page.navs[-1] == ("meetings", {"meeting_id": 7,
                                          "notice": "已新建客户「新客户甲」并把记录 #7 关联到这家"})
    page.on_enter()                                              # 人从「会话记录」回到客户页
    assert pb.wait_idle(page, 5000)
    lst = pb.list_state(page)
    assert "刚才要为记录 #9 建档" in lst.message(), lst.message()
    assert lst.action_text() == ca.OFFER_ACTION
    assert "关联" not in lst.message().split("刚才要")[0]        # #7 的确认那句带走了，这边不留
    trigger_action(lst)
    assert page.showing_detail() and page.editor().edit("name").text() == "新客户乙"
    page.save()
    assert pb.wait_idle(page, 5000)
    assert fake.called("patch_meeting")[-1] == ("patch_meeting", 9, {"customer_id": 101})


def test_b4_offer_after_a_linked_create_when_the_page_stays_on_screen() -> None:
    """同上，但跳转没把本页撤下来（本页拎在单独窗口里，壳层切的是主窗口的栈）：
    本页还露着，那一趟收尾时就在列表上提醒 #9，不用等下次进页。"""
    fake = FakeBrain()
    fake.delay["create_customer"] = 0.4
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户甲", "link_meeting_id": 7})
    page.save()
    page.apply_params({"focus": "new", "name": "新客户乙", "link_meeting_id": 9})
    assert pb.wait_idle(page, 5000)
    assert page.navs[-1][0] == "meetings"
    lst = pb.list_state(page)
    assert "刚才要为记录 #9 建档" in lst.message() and lst.action_text() == ca.OFFER_ACTION


# ════════════════════════════════════════════════════════════════════ B5 关联成功的确认

def test_b5_linked_notice_goes_along_and_is_not_left_behind() -> None:
    """R2#8：确认那句跟着跳到「会话记录」（notice），客户页上不留一份——原先它滞留在客户页，
    下次进客户页才冒出来。"""
    fake = FakeBrain()
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户甲", "link_meeting_id": 7})
    page.save()
    assert pb.wait_idle(page, 5000)
    assert page.navs[-1] == ("meetings", {"meeting_id": 7,
                                          "notice": "已新建客户「新客户甲」并把记录 #7 关联到这家"})
    page.on_leave()                                              # 外壳切页
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert "关联" not in pb.list_state(page).message()


def test_b5_link_success_after_leaving_does_not_yank_the_user() -> None:
    """人点完保存就切去别的页了：不拽他去「会话记录」，那句话留在客户页，回来时看得到。"""
    fake = FakeBrain()
    fake.delay["create_customer"] = 0.4
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户丁", "link_meeting_id": 9})
    page.save()
    page.on_leave()
    assert pb.wait_idle(page, 5000)
    assert fake.called("patch_meeting") == [("patch_meeting", 9, {"customer_id": 100})]
    assert not any(k == "meetings" for k, _p in page.navs)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert pb.list_state(page).message().startswith("已新建客户「新客户丁」并把记录 #9 关联到这家")


# ════════════════════════════════════════════════════════════════════ B6 新建超时 / 断连

def test_b6_create_timeout_offers_a_list_check_instead_of_retry() -> None:
    """R2#11：服务器其实存上了、回应没到。原先说「没存上」+「重试」，重试就多建一家。"""
    fake = FakeBrain()
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户乙"})
    fake.create_then_fail = BrainError("timeout", TIMEOUT_MSG)
    page.save()
    assert pb.wait_idle(page, 5000)
    st = pb.detail_state(page)
    assert st.message().startswith("不确定存上没有") and st.action_text() == ca.UNSURE_ACTION
    assert page.showing_detail() and page.editor().edit("name").text() == "新客户乙"
    trigger_action(st)
    assert pb.wait_idle(page, 5000)
    assert fake.called("list_customers")[-1][1] == "新客户乙"
    # 结论照说；原先接的「确认是这家就点「返回客户列表」……」删了（铁律 12），「再存会多建一家」那半句后果
    # 2026-10-15 也删了（闸照旧）
    assert "已经有 1 家叫「新客户乙」" in st.message() and "再存会多建一家" not in st.message()
    assert "点「" not in st.message()
    assert len(fake.called("create_customer")) == 1
    assert page.editor().edit("name").text() == "新客户乙"        # 草稿一个字不动


def test_b6_create_offline_and_not_there_says_save_again() -> None:
    fake = FakeBrain()
    fake.fail["create_customer"] = BrainError("offline", offline_msg("106.15.230.133"))
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户丙"})
    page.save()
    assert pb.wait_idle(page, 5000)
    st = pb.detail_state(page)
    assert st.action_text() == ca.UNSURE_ACTION
    fake.fail.clear()
    trigger_action(st)
    assert pb.wait_idle(page, 5000)
    assert st.message() == "列表里没有叫「新客户丙」的客户，刚才没存上。"    # 结论，不接「可以再点「保存」」


# ════════════════════════════════════════════════════════════════════ B7 新客户没有 id

def test_b7_created_without_an_id_does_not_claim_the_link() -> None:
    """R2#12：服务器回来的新客户没有 id。原先根本没去关联，却说「并把记录 #7 关联到了这家」还跳过去。"""
    fake = FakeBrain()
    fake.create_no_id = True
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户丙", "link_meeting_id": 7})
    page.save()
    assert pb.wait_idle(page, 5000)
    assert not fake.called("patch_meeting")
    assert not any(k == "meetings" for k, _p in page.navs)
    msg = pb.list_state(page).message()
    assert "没能把记录 #7 关联过去" in msg and "关联到了这家" not in msg
    assert "请到" not in msg and "本场信息" not in msg              # 结果 + 原因，不指路（铁律 12）


# ════════════════════════════════════════════════════════════════════ B8 「已保存」别被藏着的列表吃掉

def test_b8_saved_notice_survives_leaving_mid_save() -> None:
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 2)
    page.editor().edit("short_name").setText("金")
    fake.delay["update_customer"] = 0.4
    page.save()
    page.on_leave()                                              # 点完保存马上切走
    assert pb.wait_idle(page, 5000)
    assert fake.called("update_customer")
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert pb.list_state(page).message().startswith("已保存「金昌达」")


# ════════════════════════════════════════════════════════════════════ B9 写的途中键都灰着
# 2026-09-28 铁律 12 取代了 B9 原先那半条「置灰都说原因」：灰着就是灰着，不挂悬停。
# 另一半照留——双击卡片不许一声不吭，那是人刚做的一下，说结果（没打开 + 为什么）。

def test_b9_new_button_and_double_click_during_a_list_delete() -> None:
    """R2#9：列表上删客户在路上时，「新建客户」亮着、点了没反应；双击卡片也一声不吭。"""
    fake = FakeBrain()
    fake.delay["delete_customer"] = 0.5
    page = _page(fake)
    _enter(page)
    page.delete_customer(2)
    new = page.buttons()["new"]
    assert not new.isEnabled() and new.toolTip() == ""
    item = page.grid().card_model().items()[0]
    page.grid().open_requested.emit(item)                        # 双击
    assert pb.list_state(page).message() == ca.BUSY_OPEN == "没打开：正在保存或删除。"
    assert not page.showing_detail()
    assert pb.wait_idle(page, 5000)
    assert new.isEnabled() and new.toolTip() == ""


def test_b9_the_greyed_editor_says_nothing_on_hover() -> None:
    """R2#10 的新口径：写的途中编辑区整块置灰，里面每颗键都灰着、一颗都不挂悬停；原因只记在编辑区上
    （`disabled_reason()`），写完放开。"""
    fake = FakeBrain()
    fake.delay["update_customer"] = 0.4
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    ed = page.editor()
    add = [b for b in ed.findChildren(QPushButton) if b.text() == ce.ADD_CONTACT_TEXT][0]
    assert add.toolTip() == ""
    ed.edit("short_name").setText("冠鲁门窗")
    page.save()
    assert not ed.isEnabled() and pb.disabled_reason(ed) == ca.WRITING_REASON
    btns = ed.findChildren(QPushButton)
    assert len(btns) > 3 and all(b.toolTip() == "" for b in btns)
    assert pb.wait_idle(page, 5000)
    assert ed.isEnabled() and pb.disabled_reason(ed) == "" and add.toolTip() == ""


# ════════════════════════════════════════════════════════════════════ B10 退出时提醒没保存的草稿

def test_b10_unsaved_reason_names_the_draft() -> None:
    page = _page()
    _enter(page)
    assert page.unsaved_reason() == ""
    _open(page, 1)
    assert page.unsaved_reason() == ""
    page.editor().edit("industry").setText("门窗")
    assert page.unsaved_reason() == "客户「山东冠鲁」的改动还没保存"
    page.confirm_answers = {"discard": True}
    assert page.new_customer()
    assert page.unsaved_reason() == ""
    page.editor().edit("tax_no").setText("91370000")
    assert page.unsaved_reason() == "新建的客户还没保存"


# ════════════════════════════════════════════════════════════════════ B11 客户编号是字符串

def test_b11_customer_id_as_a_string_and_an_unreadable_one() -> None:
    fake = FakeBrain()
    page = _page(fake)
    assert page.on_enter({"customer_id": "1"}) == "正在打开客户 #1……"
    assert pb.wait_idle(page, 5000)
    assert page.editor().edit("name").text() == "山东冠鲁"
    # 认不出：照常列出客户并说一句，页面不许一片空白
    page2 = _page(fake)
    said = page2.on_enter({"customer_id": "abc"})
    assert said.startswith("客户编号「abc」认不出")
    assert pb.wait_idle(page2, 5000)
    assert ps.card_keys(page2.grid()) == [1, 2, 3]
    assert "客户编号「abc」认不出" in pb.list_state(page2).message()


# ════════════════════════════════════════════════════════════════════ B14 「上次这家」扫到 0 场

def test_b14_recap_with_nothing_scanned_says_one_true_sentence_to_everyone(monkeypatch) -> None:
    """A6 的接线：一场都没扫到时整块只说一句实话。管理员原先多补半句「服务器只给你看你自己录的」，
    那半句是说明（2026-09-28 铁律 12 删）——「你录的」三个字已经说清范围，管理员与销售同一句。"""
    fake = FakeBrain()
    admin = _page(fake, monkeypatch=monkeypatch, admin=True)
    _enter(admin)
    _open(admin, 3)                                              # 3 号的回看：meetings_scanned = 0
    rv = admin.recap_view()
    assert header_text(rv) == present.RECAP_NONE_SCANNED
    # 整块只说一句话（标题「上次这家」之外就这一句），不许有「都完成了」
    said = [lab.text() for lab in rv.findChildren(QLabel)
            if lab.text() and lab.isVisibleTo(rv) and lab.text() != present.RECAP_TITLE]
    assert said == [present.RECAP_NONE_SCANNED], said
    assert not any("都完成了" in t for t in said + rv.all_texts())
    for key in present.RECAP_ORDER:
        assert section_texts(rv, key) == [], key                  # 五段一段都不摆

    sales = _page(fake, monkeypatch=monkeypatch, admin=False)
    _enter(sales)
    _open(sales, 3)
    assert header_text(sales.recap_view()) == present.RECAP_NONE_SCANNED


# ════════════════════════════════════════════════════════════════════ B12 卡片菜单

def test_b12_right_click_and_the_menu_entry_show_the_same_menu() -> None:
    """R3#3：网格装的是 table_menu 那一份（`test_every_card_grid_has_a_row_menu`）；右键 / 「···」
    弹的与 `show_card_menu`（自检、Win7 排查调它）是同一份。"""
    from PySide6.QtCore import QTimer

    from ui.widgets.table_menu import RowMenu

    page = _page()
    _enter(page)
    grid = page.grid()
    assert any(isinstance(c, RowMenu) for c in grid.children())
    page.show()
    try:
        _app.processEvents()
        ps.relayout(grid)
        _app.processEvents()
        rect = grid.card_rect(1)
        assert rect.isValid()
        shown = []

        def grab():
            popup = QApplication.activePopupWidget()
            shown.append(None if popup is None
                         else [a.text() for a in popup.actions() if not a.isSeparator()])
            if popup is not None:
                popup.close()

        QTimer.singleShot(0, grab)
        grid.customContextMenuRequested.emit(rect.center())      # 右键 / 「···」都发它
        _app.processEvents()
        assert shown and shown[0] is not None
        direct = page.show_card_menu(1)

        def strip(xs):
            return [x for x in xs if not x.startswith("复制")]

        assert strip(shown[0]) == strip(direct)
    finally:
        page.hide()


def test_b12_card_menu_actions_do_what_they_say() -> None:
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)

    def acts():
        page.show_card_menu(1)
        return {a.text(): a for a in page._last_menu.actions() if not a.isSeparator()}  # noqa: SLF001

    acts()[ca.FIND_ORDERS_TEXT].trigger()
    assert page.navs[-1] == ("orders", {"customer": "山东冠鲁"})
    page.confirm_answers = {"delete": False}
    acts()[ca.DELETE_MENU_TEXT].trigger()
    assert page.last_confirm[0] == "delete" and not fake.called("delete_customer")
    acts()["打开"].trigger()
    assert pb.wait_idle(page, 5000)
    assert page.showing_detail() and page.editor().edit("name").text() == "山东冠鲁"


# ════════════════════════════════════════════════════════════════════ 第二轮复核（customers 组）
# 编号对 `rv2_summary.md`：每条一条回归，修之前都是红的（C8 那一条除外：页面这一半本来就对，
# 缺的是壳层补调钩子，这里钉住「补调之后页面行为正确」）。

_HIT_MILAN = {"customer_id": 3, "customer_name": "米兰之窗", "contact_id": 31,
              "contact_name": "赵经理", "phone": "13700000000"}
_HIT_MILAN_NOTE = "这个号码已是「米兰之窗」的联系人 赵经理"


def test_c4_bank_only_save_keeps_the_account_changed_on_the_phone() -> None:
    """C4 / C17：开户银行与银行账号在服务器上是同一格 bank_info（整格替换）。手机上刚改了账号，
    电脑上只改开户行：原先不重读、照发整格，账号被打开时的旧值悄悄盖回去，一句话都没有。"""
    fake = FakeBrain()
    fake.customers[1]["bank_info"] = {"bank": "工行", "account": "6222"}
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    assert page.editor().edit("bank_account").text() == "6222"
    fake.reread_patch = {"bank_info": {"bank": "工行", "account": "6222 0000 1111"},
                         "updated_at": "2026-09-25 09:59:00"}     # 手机上刚改了账号
    page.editor().edit("bank_name").setText("建行")
    page.save()
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("get_customer")) == 2                  # 带 bank_info：先重读
    assert fake.called("update_customer") == [
        ("update_customer", 1, {"bank_info": {"bank": "建行", "account": "6222 0000 1111"}})]
    assert fake.customers[1]["bank_info"] == {"bank": "建行", "account": "6222 0000 1111"}
    assert page.last_confirm is None                              # 只带开户行账号：不弹冲突框
    assert pb.list_state(page).message().startswith("已保存「山东冠鲁」")


def test_c4_overwrite_patch_merges_bank_info_by_part() -> None:
    """C4：冲突时点「仍然保存」也一样——人只改了开户行，账号用重读回来的那份，不拿打开时的旧值盖回去。"""
    from bll.brain.models import Customer as C

    base = dict(_sample_customers()[3], bank_info={"bank": "工行", "account": "6222"})
    original = C.from_api(base)
    fresh = C.from_api(dict(base, bank_info={"bank": "工行", "account": "9999"},
                            updated_at="2026-09-25 09:59:00"))
    draft = ca.CustomerDraft.from_customer(original)
    draft.bank_name = "建行"
    assert ca.overwrite_patch(draft, original, fresh) == {
        "bank_info": {"bank": "建行", "account": "9999"}}
    draft.bank_name, draft.bank_account = "工行", "9999"          # 人改成的样子正好就是服务器上那份
    assert ca.overwrite_patch(draft, original, fresh) == {}


def test_c10_check_created_reads_every_page_before_saying_not_saved() -> None:
    """C10：服务器按最近联系倒序，刚建的那家从没联系过、排在最后。第一页被名字里含这个词、联系过的
    别家占满时，原先只看第一页就说「刚才没存上，可以再点保存」——人再存就多出一家。"""
    fake = FakeBrain()
    fake.customers[21] = {"id": 21, "name": "新客户乙分店", "contacts": []}
    fake.customers[22] = {"id": 22, "name": "新客户乙总部", "contacts": []}
    page = _page(fake, page_size=2)
    page.on_enter({"focus": "new", "name": "新客户乙"})
    fake.create_then_fail = BrainError("timeout", TIMEOUT_MSG)
    page.save()
    assert pb.wait_idle(page, 5000)
    trigger_action(pb.detail_state(page))                          # 「刷新列表」
    assert pb.wait_idle(page, 5000)
    offsets = [c[3] for c in fake.called("list_customers") if c[1] == "新客户乙"]
    assert offsets == [0, 2]                                       # 翻到了第二页
    msg = pb.detail_state(page).message()
    assert "已经有 1 家叫「新客户乙」" in msg and "多建一家" not in msg, msg
    assert "没存上" not in msg


def test_c10_an_old_namesake_is_not_taken_for_the_one_just_saved(monkeypatch) -> None:
    """C10 反方向：列表里本来就有同名的（自己名下的老客户，或管理员看得到的别的销售名下的），
    刚才那次其实没存上。原先说「多半刚才已经存上了…别再点保存」，人放弃了草稿——客户根本没建。"""
    _who(monkeypatch)                                              # 本机登录的是 sales01
    fake = FakeBrain()
    fake.customers[21] = {"id": 21, "name": "新客户乙", "owner_username": "sales01",
                          "created_at": "2026-01-05 09:00:00", "contacts": []}
    fake.customers[22] = {"id": 22, "name": "新客户乙", "owner_username": "sales02",
                          "created_at": clock.now_str(), "contacts": []}
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户乙"})
    fake.fail["create_customer"] = BrainError("offline", offline_msg("106.15.230.133"))
    page.save()
    assert pb.wait_idle(page, 5000)
    trigger_action(pb.detail_state(page))
    assert pb.wait_idle(page, 5000)
    msg = pb.detail_state(page).message()
    assert "都不是刚才建的" in msg and "刚才没存上" in msg, msg
    assert "1 家不在你名下" in msg and "再存会多建一家" not in msg


def test_c11_unsure_create_survives_the_lock_and_save_checks_first(monkeypatch) -> None:
    """C11：「不确定存上没有」被身份失效的锁顶掉，解锁时原先一并收回，保存键亮着、再点就建出第二家。
    现在解锁时那句话回来；人再点保存先去查、不直接再发一次新建；查过「已经有了」还点，先提醒一次。"""
    who = _who(monkeypatch)
    fake = FakeBrain()
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户乙"})
    fake.create_then_fail = BrainError("timeout", TIMEOUT_MSG)
    page.save()
    assert pb.wait_idle(page, 5000)
    st = pb.detail_state(page)
    unsure = st.message()
    assert unsure.startswith("不确定存上没有")
    who["now"] = ("", "", LOST)                                   # 离线太久：锁住，锁的原因顶掉那句
    page.on_identity_changed()
    assert is_locked(page) and st.message().startswith(ca.LOCKED_DETAIL)
    who["now"] = ("tok-a2", "sales01", "")                        # 登录回同一个账号：那句话要回来
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert not is_locked(page)
    assert st.message() == unsure and st.action_text() == ca.UNSURE_ACTION
    fake.create_then_fail = None
    page.save()                                                   # 不直接再发一次新建：先去查
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("create_customer")) == 1
    assert "已经有 1 家叫「新客户乙」" in st.message(), st.message()
    page.save()                                                   # 查过、已经有了：先提醒一次
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("create_customer")) == 1 and st.message() == ca.FOUND_SAVE_TEXT
    assert st.message().startswith("没存：") and "多建一家" not in st.message()   # 结果 + 原因（2026-10-15 后果删了）
    page.save()                                                   # 再点才真的再建一家（人自己定）
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("create_customer")) == 2


def test_c12_an_old_numbers_result_is_not_written_under_the_new_number() -> None:
    """C12：号码 A 失焦交出去查，人接着把框里改成 B、还没离开焦点。A 的结果回来时原先照样写在
    B 那一行下面（「A 已是某家的联系人」摆在 B 底下）。"""
    fake = FakeBrain()
    fake.lookup_hits = [_HIT_MILAN]
    fake.delay["lookup_by_phone"] = 0.2
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    row = page.editor().add_contact()
    box = row.edit("phone")
    box.setText("13700000000")
    box.editingFinished.emit()                                    # A 交出去查
    box.setText("13911112222")                                    # 人接着改成 B（textEdited 只在人打字时发）
    box.textEdited.emit("13911112222")
    assert pb.wait_idle(page, 5000)
    assert phone_note(row) == ""                                 # A 的结果不许写在 B 下面
    fake.lookup_hits = []
    box.editingFinished.emit()                                    # B 失焦：B 自己去查
    assert pb.wait_idle(page, 5000)
    assert [c[1] for c in fake.called("lookup_by_phone")] == ["13700000000", "13911112222"]
    assert phone_note(row) == ""


def test_c13_a_lookup_dropped_by_leaving_is_rechecked_on_return() -> None:
    """C13：查重在路上时切走页面，结果被作废，而那一行交出去那一刻就记成「查过了」——回来再失焦
    判成没改过、不再查，提醒静默没了。现在回到页面补查；结果回来时人已经回来了就当场补查。"""
    fake = FakeBrain()
    fake.lookup_hits = [_HIT_MILAN]
    fake.delay["lookup_by_phone"] = 0.2
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    row = page.editor().add_contact()
    row.edit("phone").setText("13700000000")
    row.edit("phone").editingFinished.emit()
    page.on_leave()                                               # 查的途中切走：结果作废
    assert pb.wait_idle(page, 5000)
    assert phone_note(row) == "" and len(fake.called("lookup_by_phone")) == 1
    page.on_enter()                                               # 回来：补查
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("lookup_by_phone")) == 2
    assert phone_note(row) == _HIT_MILAN_NOTE
    # 切走又马上回来（结果回来时人已经在这一页了）：当场补查
    row2 = page.editor().add_contact()
    row2.edit("phone").setText("13700000000")
    row2.edit("phone").editingFinished.emit()
    page.on_leave()
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    assert phone_note(row2) == _HIT_MILAN_NOTE


def test_c14_load_more_refetches_when_the_total_changed() -> None:
    """C14：第一页取回之后手机上删掉了第一页里的一家，offset 整体前移一位：下一页回来全是新行、不重复，
    原先照拼——中间那家被跳过、删掉的那家还摆着，总数恰好对上，「加载更多」不再露出来，它永远出不来。"""
    fake = FakeBrain()
    fake.customers[4] = {"id": 4, "name": "北京江河", "contacts": []}
    page = _page(fake, page_size=2)
    _enter(page)
    assert ps.card_keys(page.grid()) == [1, 2] and page.more_text() == "加载更多（共 4 家）"
    fake.customers.pop(1)                                         # 手机上删了第一页里的那一家
    page.load_more()
    assert pb.wait_idle(page, 5000)
    assert fake.called("list_customers")[-1][1:] == ("", 4, 0)    # 从头整段重取
    assert ps.card_keys(page.grid()) == [2, 3, 4]
    assert page.count_text() == "3" and page.more_text() == ""


def test_c15_update_timeout_offers_a_reread_and_says_it_is_saved() -> None:
    """C15：改已有客户时超时，服务器其实改上了。原先说「没存上」+「重试」；现在说不确定、给「重新读一遍」，
    读回来已经是人要的样子就说「已经存上了」，一个请求都不重发。"""
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().edit("short_name").setText("冠鲁门窗")
    fake.update_then_fail = BrainError("timeout", TIMEOUT_MSG)
    page.save()
    assert pb.wait_idle(page, 5000)
    st = pb.detail_state(page)
    assert st.message().startswith("不确定存上没有") and st.action_text() == ca.REREAD_ACTION
    assert "没存上：" not in st.message()
    fake.update_then_fail = None
    trigger_action(st)
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("update_customer")) == 1                # 只读、不重存
    assert not page.showing_detail()
    assert pb.list_state(page).message().startswith("已经存上了「山东冠鲁」")


def test_c15_saving_again_after_a_landed_timeout_is_not_a_conflict() -> None:
    """C15：带联系人的保存超时、其实存上了；人直接又点「保存」。原先重读发现改动时间变了（被自己刚才
    那次改的），弹「这家客户在别处（手机上）改过」——选「重新载入」还说「你刚才的改动没有保存」。"""
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().contact_rows()[0].edit("role").setText("董事长")
    fake.update_then_fail = BrainError("offline", offline_msg("106.15.230.133"))
    page.save()
    assert pb.wait_idle(page, 5000)
    assert pb.detail_state(page).action_text() == ca.REREAD_ACTION
    fake.update_then_fail = None
    page.save()                                                    # 人直接又点了保存
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm is None                               # 不许把自己那次说成「手机上改过」
    assert len(fake.called("update_customer")) == 1
    assert pb.list_state(page).message().startswith("已经存上了「山东冠鲁」")


def test_c15_reread_after_a_timeout_that_did_not_land_says_save_again() -> None:
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().edit("short_name").setText("冠鲁门窗")
    fake.fail["update_customer"] = BrainError("timeout", TIMEOUT_MSG)   # 请求没到服务器
    page.save()
    assert pb.wait_idle(page, 5000)
    st = pb.detail_state(page)
    assert st.action_text() == ca.REREAD_ACTION
    fake.fail.clear()
    trigger_action(st)
    assert pb.wait_idle(page, 5000)
    assert st.message() == ca.UPDATE_NOT_SAVED and st.action_text() == "重试"
    assert page.showing_detail() and page.editor().edit("short_name").text() == "冠鲁门窗"
    trigger_action(st)
    assert pb.wait_idle(page, 5000)
    assert fake.called("update_customer")[-1] == ("update_customer", 1, {"short_name": "冠鲁门窗"})


def test_c15_link_timeout_says_unsure_not_failed() -> None:
    """C15：建档成功、关联那一步超时。原先说「没能把记录 #7 关联过去：…超时」，而服务器可能已经改上了。"""
    fake = FakeBrain()
    fake.fail["patch_meeting"] = BrainError("timeout", TIMEOUT_MSG)
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户戊", "link_meeting_id": 7})
    page.save()
    assert pb.wait_idle(page, 5000)
    msg = pb.list_state(page).message()
    assert "不确定记录 #7 关联上没有" in msg and "看一眼" not in msg, msg    # 结果 + 原因，不指路
    assert "没能把记录" not in msg


def test_c16_list_delete_failure_after_leaving_is_kept() -> None:
    """C16：列表上删客户，人删完马上切走，没删成。原先那句「没删掉」说给藏着的列表，回来一重取就清空了。"""
    fake = FakeBrain()
    fake.delay["delete_customer"] = 0.2
    fake.fail["delete_customer"] = BrainError("offline", offline_msg("106.15.230.133"))
    page = _page(fake)
    _enter(page)
    page.delete_customer(2)
    page.on_leave()
    assert pb.wait_idle(page, 5000)
    page.on_enter()
    assert pb.wait_idle(page, 5000)
    st = pb.list_state(page)
    assert "没删掉「金昌达」" in st.message(), st.message()
    assert st.property("tone") == "warn"
    assert ps.card_keys(page.grid()) == [1, 2, 3]


def test_c16_offer_after_a_failed_list_delete_does_not_cover_the_failure() -> None:
    """C16：删除在路上时来了一次被挡下的新建。原先回话说「正在往明言大脑存改动」（其实在删）；
    收尾时「现在去新建？」整句顶掉了「没删掉：…」。"""
    fake = FakeBrain()
    fake.delay["delete_customer"] = 0.2
    fake.fail["delete_customer"] = BrainError("offline", offline_msg("106.15.230.133"))
    page = _page(fake)
    _enter(page)
    page.delete_customer(2)
    said = page.apply_params({"focus": "new", "name": "新客户己"})
    assert ca.DELETING in said and "存改动" not in said, said
    assert pb.wait_idle(page, 5000)
    st = pb.list_state(page)
    assert "没删掉" in st.message() and "刚才要新建客户「新客户己」" in st.message(), st.message()
    assert st.action_text() == ca.OFFER_ACTION


def test_c18_card_menu_delete_is_greyed_while_locked(monkeypatch) -> None:
    """C18：本机身份失效锁住时，编辑区的删除键灰着，卡片菜单里的「删除客户…」原先照样亮着。
    （2026-09-28 铁律 12 起两处都灰着不说为什么。）"""
    who = _who(monkeypatch)
    page = _page(FakeBrain())
    _enter(page)
    who["now"] = ("", "", LOST)
    page.on_identity_changed()
    assert is_locked(page)
    page.show_card_menu(1)
    acts = {a.text(): a for a in page._last_menu.actions() if not a.isSeparator()}  # noqa: SLF001
    delete = acts[ca.DELETE_MENU_TEXT]
    assert not delete.isEnabled() and delete.text().startswith(delete.toolTip())   # 悬停只是名字


def test_c19_conflict_while_away_is_asked_on_return() -> None:
    """C19：人点完保存就切去别的页，重读发现冲突。原先确认框当场弹在他正在操作的页面上，缺省键和 Esc
    都是「重新载入」——在别处按一下回车草稿就没了。现在编辑区上写明，回到这一页再问。"""
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    fake.bump_on_reread = "2026-09-25 09:59:00"
    fake.delay["get_customer"] = 0.2
    page.editor().contact_rows()[0].edit("role").setText("董事长")
    page.save()
    page.on_leave()                                                # 点完保存就切走了
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm is None                               # 人不在这一页：不弹
    st = pb.detail_state(page)
    assert st.message() == ca.CONFLICT_DEFERRED and st.action_text() == ca.CONFLICT_DECIDE_ACTION
    assert not fake.called("update_customer") and page.is_dirty()
    page.confirm_answers = {"conflict": True}
    page.on_enter()                                                # 回来了：这时才问
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm is not None and page.last_confirm[0] == "conflict"
    sent = fake.called("update_customer")
    assert len(sent) == 1 and sent[0][2]["contacts"][0]["role"] == "董事长"


def _rendered_tip(text: str) -> str:
    """照 Qt 显示悬停提示的办法把它变成人看到的字（同会话记录页那条用例）。"""
    from PySide6.QtGui import QTextDocument
    from PySide6.QtGui import Qt as GuiQt

    if not GuiQt.mightBeRichText(text):
        return text
    doc = QTextDocument()
    doc.setHtml(text)
    return doc.toPlainText()


def test_c28_card_and_count_tooltips_show_markup_literally() -> None:
    """C28：卡片提示把客户名当富文本画（`<b>` 变粗体、几行挤成一行）——管理员看得到全部销售起的名字，
    是跨账号的界面注入；数目角标的提示把人搜的词也当富文本画。"""
    fake = FakeBrain()
    fake.customers[1]["name"] = "山东冠鲁 <b>重点</b>"
    page = _page(fake)
    _enter(page)
    card = page.grid().card_model().items()[0]
    shown = _rendered_tip(card.tooltip)
    assert "山东冠鲁 <b>重点</b>" in shown, shown                  # 字面的 <b>
    assert shown.count("\n") >= 2, shown                           # 换行还在
    assert _rendered_tip("山东冠鲁 <b>重点</b>") == "山东冠鲁 重点"  # 不转义的话 Qt 真会画成加粗
    pb.search_box(page).setText("<b>重点</b>")
    page._search_now()                                             # noqa: SLF001
    assert pb.wait_idle(page, 5000)
    assert page.count_text() == "1"
    assert "<b>重点</b>" in _rendered_tip(page._count.toolTip())   # noqa: SLF001


def test_c8_window_hooks_enter_once_and_leave_keeps_the_notice() -> None:
    """C8 / C37 / C38（页面那一半）：壳层把本页拎进单独窗口（本页不是当前页）时补调一次
    `on_enter(None)`，关窗放回栈里时补调一次 `on_leave()`。直接调这两个钩子模拟：进门只取一次列表；
    窗里点完保存就关窗，结果回来时不重取、不拽人，「已保存」攒着，下次进页一起说。"""
    fake = FakeBrain()
    page = _page(fake)
    assert page.on_enter(None) == ""                              # open_in_window 补的那一次
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("list_customers")) == 1 and ps.card_keys(page.grid()) == [1, 2, 3]
    _open(page, 2)
    page.editor().edit("short_name").setText("金")
    fake.delay["update_customer"] = 0.2
    page.save()
    page.on_leave()                                               # 关窗：_return_page 补的那一次
    assert pb.wait_idle(page, 5000)
    assert fake.called("update_customer") and not page.showing_detail()
    assert len(fake.called("list_customers")) == 1                # 藏着不重取
    assert page.navs == []
    page.on_enter(None)
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("list_customers")) == 2                # 再进门取一次，只一次
    assert pb.list_state(page).message().startswith("已保存「金昌达」")
    # 建档并关联：窗里点完保存就关窗，回来不拽人去「会话记录」
    page.on_enter({"focus": "new", "name": "新客户庚", "link_meeting_id": 7})
    fake.delay["create_customer"] = 0.2
    page.save()
    page.on_leave()
    assert pb.wait_idle(page, 5000)
    assert fake.called("patch_meeting")
    assert not any(k == "meetings" for k, _p in page.navs)
    page.on_enter(None)
    assert pb.wait_idle(page, 5000)
    assert pb.list_state(page).message().startswith("已新建客户「新客户庚」并把记录 #7 关联到这家")


# ════════════════════════════════════════════════════════════════════ 第二轮核验之后（customers 组再修）

def _lying_list(fake, *, total):
    """按名字查时服务器报了总数、却一行都不给（查的途中有人删了客户，COUNT 与分页对不上）。"""
    real = fake.list_customers

    def lying(q="", limit=None, offset=0):
        if not q:
            return real(q=q, limit=limit, offset=offset)
        fake._rec("list_customers", q, limit, offset)             # noqa: SLF001
        return CustomerPage.from_api({"items": [], "total": total})

    fake.list_customers = lying


@every_row("case", ["incomplete", "no_created_at"])
def test_c11_a_check_that_cannot_tell_does_not_trap_the_save(case) -> None:
    """核验 new_problems 2：「刷新列表」的结论是「没能确认」「看不出是不是刚才那一次」时，标志停在
    「不确定」，之后每次点保存都只是再查一遍、永远发不出新建——而那句话写的是「再决定要不要重存」。
    现在查过、说不准的，再点保存先提醒一次（不再查），再点才真的新建（人自己定）。"""
    fake = FakeBrain()
    if case == "incomplete":
        _lying_list(fake, total=5)
    else:
        fake.customers[21] = {"id": 21, "name": "新客户乙", "contacts": []}   # 服务器没给建档时间
    page = _page(fake)
    page.on_enter({"focus": "new", "name": "新客户乙"})
    fake.fail["create_customer"] = BrainError("offline", offline_msg("106.15.230.133"))
    page.save()
    assert pb.wait_idle(page, 5000)
    st = pb.detail_state(page)
    trigger_action(st)                                           # 「刷新列表」：说不准
    assert pb.wait_idle(page, 5000)
    assert "没能确认" in st.message() or "看不出" in st.message(), st.message()   # 说不准（后果 2026-10-15 删了）
    assert "多建一家" not in st.message(), st.message()
    fake.fail.clear()
    checks = len(fake.called("list_customers"))
    page.save()                                                   # 查过了：先提醒一次，不再查
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("list_customers")) == checks
    assert len(fake.called("create_customer")) == 1
    assert st.message() == ca.UNDECIDED_SAVE_TEXT, st.message()
    page.save()                                                   # 再点才真的新建
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("create_customer")) == 2


def test_c16_an_unreadable_customer_id_does_not_eat_the_failed_delete() -> None:
    """核验对 C16 的缺口：攒着「没删掉」时 AI 带一个认不出的客户编号打开本页，`_bad_customer_id`
    整句赋值把那句顶掉了（列表上只剩「客户编号认不出」，还沿用着警告色）。现在接在后面说。"""
    fake = FakeBrain()
    fake.delay["delete_customer"] = 0.2
    fake.fail["delete_customer"] = BrainError("offline", offline_msg("106.15.230.133"))
    page = _page(fake)
    _enter(page)
    page.delete_customer(2)
    page.on_leave()
    assert pb.wait_idle(page, 5000)
    page.on_enter({"customer_id": "abc"})
    assert pb.wait_idle(page, 5000)
    st = pb.list_state(page)
    assert "没删掉「金昌达」" in st.message(), st.message()
    assert "客户编号「abc」认不出" in st.message(), st.message()
    assert st.property("tone") == "warn"


def _landed_then_edited(fake, page, *, add_contact=False):
    """带联系人的保存超时、服务器其实改上了；人接着又改了一格简称。"""
    _enter(page)
    _open(page, 1)
    page.editor().contact_rows()[0].edit("role").setText("董事长")
    if add_contact:
        page.editor().add_contact(name="赵会计", phone="13911112222")
    fake.update_then_fail = BrainError("offline", offline_msg("106.15.230.133"))
    page.save()
    assert pb.wait_idle(page, 5000)
    assert pb.detail_state(page).action_text() == ca.REREAD_ACTION
    fake.update_then_fail = None
    page.editor().edit("short_name").setText("冠鲁门窗")


def test_c15_reread_after_a_landed_timeout_and_later_edits_is_not_a_conflict() -> None:
    """核验对 C15 的缺口：带联系人的保存超时、其实存上了，人接着又改了一格简称，再点「重新读一遍」。
    原先把自己上一趟的落地当成「别处（手机上）改过」弹框，缺省的「重新载入」还说「你刚才的改动没有
    保存」——而职务已经存上了，之后改的简称反而丢了。现在说清上一趟存上了、之后的还没存，给「保存」。"""
    fake = FakeBrain()
    page = _page(fake)
    _landed_then_edited(fake, page)
    fake.customers[1]["industry"] = "幕墙"                       # 手机上又改了人没碰过的一格
    st = pb.detail_state(page)
    trigger_action(st)                                           # 「重新读一遍」
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm is None                              # 不许把自己那一趟说成「手机上改过」
    assert st.message() == ca.LANDED_THEN_EDITED and st.action_text() == ca.SAVE_TEXT
    ed = page.editor()
    assert ed.edit("short_name").text() == "冠鲁门窗"             # 之后改的那一格留着
    assert ed.contact_rows()[0].edit("role").text() == "董事长"
    assert ed.edit("industry").text() == "幕墙"                   # 手机上改的换上来了
    assert len(fake.called("update_customer")) == 1
    trigger_action(st)                                           # 「保存」
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm is None
    assert fake.called("update_customer")[-1] == ("update_customer", 1, {"short_name": "冠鲁门窗"})
    assert fake.customers[1]["industry"] == "幕墙"                # 没被打开时的旧值盖回去
    assert pb.list_state(page).message().startswith("已保存「山东冠鲁」")


def test_c15_saving_after_a_landed_timeout_and_later_edits_sends_only_the_later_edits() -> None:
    """同上，人不点「重新读一遍」、直接又点「保存」：先读一遍认出上一趟落地了，只发之后改的那一格；
    上一趟新加、已经有了 id 的联系人认回 id，不删了重建。"""
    fake = FakeBrain()
    fake.strict_contacts = True                                   # 服务器给新联系人发 id
    page = _page(fake)
    _landed_then_edited(fake, page, add_contact=True)
    assert [x["id"] for x in fake.customers[1]["contacts"]] == [11, 100]
    page.save()
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm is None
    sent = fake.called("update_customer")
    assert len(sent) == 2 and sent[-1] == ("update_customer", 1, {"short_name": "冠鲁门窗"})
    assert [x["id"] for x in fake.customers[1]["contacts"]] == [11, 100]
    assert pb.list_state(page).message().startswith("已保存「山东冠鲁」")


def test_c15_later_contact_edits_after_a_landed_timeout_go_out_without_a_conflict() -> None:
    """同上，之后改的是联系人（又加了一位）：联系人整份替换，照样认出上一趟落地了、不弹框；发出去的清单里
    上一趟的改动还在，新加的那位不带 id。反过来手机上删了人时，认不了、照旧问人（不在这里替他定）。"""
    fake = FakeBrain()
    fake.strict_contacts = True
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().contact_rows()[0].edit("role").setText("董事长")
    fake.update_then_fail = BrainError("timeout", TIMEOUT_MSG)
    page.save()
    assert pb.wait_idle(page, 5000)
    fake.update_then_fail = None
    page.editor().add_contact(name="孙出纳")
    page.save()
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm is None
    sent = fake.called("update_customer")
    assert len(sent) == 2
    assert [(x.get("id"), x["name"], x["role"]) for x in sent[-1][2]["contacts"]] == [
        (11, "王总", "董事长"), (None, "孙出纳", None)]
    assert pb.list_state(page).message().startswith("已保存「山东冠鲁」")
    # 手机上把王总删了：服务器上的联系人不是上一趟留下的样子，照旧问人
    fake2 = FakeBrain()
    page2 = _page(fake2)
    _enter(page2)
    _open(page2, 3)
    page2.editor().contact_rows()[0].edit("role").setText("经理")
    fake2.update_then_fail = BrainError("timeout", TIMEOUT_MSG)
    page2.save()
    assert pb.wait_idle(page2, 5000)
    fake2.update_then_fail = None
    fake2.customers[3]["contacts"] = [x for x in fake2.customers[3]["contacts"] if x["id"] != 32]
    fake2.customers[3]["updated_at"] = "2026-09-25 11:30:00"
    page2.editor().add_contact(name="孙出纳")
    page2.confirm_answers = {"conflict": False}
    page2.save()
    assert pb.wait_idle(page2, 5000)
    assert page2.last_confirm is not None and page2.last_confirm[0] == "conflict"
    assert len(fake2.called("update_customer")) == 1


def test_c15_update_unsure_survives_the_lock_and_save_rereads_first(monkeypatch) -> None:
    """同 C11 那一条：改已有客户超时的「不确定存上没有」被身份失效的锁顶掉，解锁时原先一并收回；
    人再点保存就把同一份改动又发一遍。现在解锁时那句话回来，再点保存先读一遍。"""
    who = _who(monkeypatch)
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    page.editor().edit("short_name").setText("冠鲁门窗")
    fake.update_then_fail = BrainError("timeout", TIMEOUT_MSG)
    page.save()
    assert pb.wait_idle(page, 5000)
    st = pb.detail_state(page)
    unsure = st.message()
    assert unsure.startswith("不确定存上没有")
    who["now"] = ("", "", LOST)
    page.on_identity_changed()
    assert is_locked(page) and st.message().startswith(ca.LOCKED_DETAIL)
    who["now"] = ("tok-a2", "sales01", "")
    page.on_identity_changed()
    assert pb.wait_idle(page, 5000)
    assert st.message() == unsure and st.action_text() == ca.REREAD_ACTION
    fake.update_then_fail = None
    page.save()                                                   # 先读一遍：已经存上了，不再发
    assert pb.wait_idle(page, 5000)
    assert len(fake.called("update_customer")) == 1
    assert pb.list_state(page).message().startswith("已经存上了「山东冠鲁」")


def test_c19_a_deferred_conflict_is_not_asked_while_locked(monkeypatch) -> None:
    """核验对 C19 记下的一条（不是那次修复引入的）：冲突攒着、人回来时本机身份正好失效锁着，框照样弹，
    选「仍然保存」就在没身份的时候发写请求。现在锁着不问；解锁后编辑区上说明，点「现在决定」再问。"""
    who = _who(monkeypatch)
    fake = FakeBrain()
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    fake.bump_on_reread = "2026-09-25 09:59:00"
    fake.delay["get_customer"] = 0.2
    page.editor().contact_rows()[0].edit("role").setText("董事长")
    page.save()
    page.on_leave()
    assert pb.wait_idle(page, 5000)
    assert pb.detail_state(page).message() == ca.CONFLICT_DEFERRED
    fake.delay.clear()
    page.confirm_answers = {"conflict": True}
    who["now"] = ("", "", LOST)
    page.on_enter()                                               # 回来了，但锁着
    assert pb.wait_idle(page, 5000)
    assert is_locked(page) and page.last_confirm is None
    assert not fake.called("update_customer")
    who["now"] = ("tok-a2", "sales01", "")
    page.on_identity_changed()                                    # 登录回同一个账号
    assert pb.wait_idle(page, 5000)
    st = pb.detail_state(page)
    assert st.message() == ca.CONFLICT_DEFERRED and st.action_text() == ca.CONFLICT_DECIDE_ACTION
    trigger_action(st)                                           # 「现在决定」
    assert pb.wait_idle(page, 5000)
    assert page.last_confirm is not None and page.last_confirm[0] == "conflict"
    sent = fake.called("update_customer")
    assert len(sent) == 1 and sent[0][2]["contacts"][0]["role"] == "董事长"


# ════════════════════════════════════════════════════════════════════ 双端同步（2026-09-27 单向 S5 #3；2026-10-03 改双向）

def _fake_task(cancels=None):
    """`_start` 被打桩时回的东西：页面往它的 `progress` 上接一个槽，「停止」叫它的 `cancel`。"""
    from types import SimpleNamespace

    return SimpleNamespace(progress=SimpleNamespace(connect=lambda _f: None),
                           cancel=lambda: cancels.append(1) if cancels is not None else None)


def _review(server=(), local=(), *, admin=True):
    """一份读好的两边（`sync_read_job` 在线程里交回来的那个）。"""
    from bll.brain.models import Customer
    from bll.brain.sync_customers import Snapshot, build_plan, column_limits, load_params

    snap = Snapshot(server=[Customer.from_api(c) for c in server], local=[dict(r) for r in local],
                    runner="admin01", admin=admin)
    params, limits = load_params(), column_limits()
    return ca.SyncReview(snapshot=snap, plan=build_plan(snap, params=params, limits=limits),
                         params=params, limits=limits)


def _capture_start(page, monkeypatch, cancels=None):
    started = []

    def fake_start(job, label, on_done, *, finished=None, writes=False, quit_note=""):
        started.append({"job": job, "label": label, "on_done": on_done, "finished": finished,
                        "writes": writes, "quit_note": quit_note})
        return _fake_task(cancels)

    monkeypatch.setattr(page, "_start", fake_start)
    return started


def test_sync_button_is_there_with_its_accessible_name_and_lit_with_a_session() -> None:
    page = _page(FakeBrain())
    btn = page.buttons()["sync"]
    assert btn.accessibleName() == ca.SYNC_LABEL == "双端同步"
    assert ps.icon_name(btn) == "sync"
    _enter(page)                      # 进页时按此刻的会话重算亮不亮（假 client 是建页之后才注入的）
    assert btn.isEnabled() and btn.toolTip() == ca.SYNC_LABEL      # 只有图标：悬停就是名字（铁律 12）


def test_sync_button_is_grey_without_a_session_and_a_forced_call_says_why() -> None:
    """不注入 client：conftest 断着网，键灰着（2026-09-28 铁律 12 起不说为什么，悬停只剩名字）；
    硬调也不跑，把 `from_login` 说的原因当结果说在列表上（和列表那句同源）。"""
    page = CustomersActivity()
    btn = page.buttons()["sync"]
    assert not btn.isEnabled()
    assert btn.toolTip() == ca.SYNC_LABEL
    said = page.sync_both()                                       # 硬调也不跑，只说原因
    assert said.startswith(ca.SYNC_FAILED) and "测试不联网" in said
    assert pb.list_state(page).message() == said
    assert pb.wait_idle(page, 3000)


def test_clicking_sync_reads_first_and_writes_only_after_the_review_is_confirmed(monkeypatch) -> None:
    from bll.brain.sync_customers import ApplyResult

    page = _page(FakeBrain())
    _enter(page)
    started = _capture_start(page, monkeypatch)
    stages = []
    page.stage_changed.connect(lambda: stages.append(1))
    QTest.mouseClick(page.buttons()["sync"], Qt.MouseButton.LeftButton)
    assert len(started) == 1 and started[0]["job"] is ca.sync_read_job
    assert started[0]["writes"] is False                          # 第一段只读：一个字不写
    btn = page.buttons()["sync"]
    assert not btn.isEnabled() and btn.toolTip() == ca.SYNC_LABEL
    assert pb.list_state(page).is_loading() and pb.list_state(page).action_text() == ca.SYNC_STOP_ACTION
    assert page.sync_both() == ca.SYNC_RUNNING                    # 正在读时再叫：只回一句，不动状态条
    assert len(started) == 1
    review = _review(server=[{"id": 1, "name": "山东冠鲁", "contacts": []}])
    started[0]["on_done"](review, None)
    started[0]["finished"]()
    _app.processEvents()                                           # 清单窗是排队开的
    dlg = page.sync_dialog
    assert dlg is not None and len(started) == 1                   # 清单开着：还没有写的那一段
    assert tab_titles(dlg) == ["只在手机端（1）"]
    assert page.finish_sync_review(True).startswith(ca.SYNCING)
    assert len(started) == 2 and started[1]["writes"] is True     # 写操作：结果永远不丢
    assert started[1]["quit_note"] == ca.SYNC_QUIT_TEXT
    result = ApplyResult(local_created=1, message="电脑端新建 1 家、补改了 0 家的格子；手机端新建 0 家、补改了 0 家的格子。")
    started[1]["on_done"](result, None)
    started[1]["finished"]()
    assert pb.list_state(page).message() == result.message
    assert stages == [1]                                          # 本机客户表变了，壳层阶段要重算
    assert btn.isEnabled() and page.sync_dialog is None


def test_closing_the_review_writes_nothing(monkeypatch) -> None:
    page = _page(FakeBrain())
    _enter(page)
    started = _capture_start(page, monkeypatch)
    page.sync_both()
    started[0]["on_done"](_review(local=[{"id": 5, "name": "米兰之窗"}]), None)
    started[0]["finished"]()
    _app.processEvents()
    assert page.sync_dialog is not None
    assert page.finish_sync_review(False) == ca.SYNC_DROPPED
    assert len(started) == 1 and pb.list_state(page).message() == ca.SYNC_DROPPED
    assert page.buttons()["sync"].isEnabled()


def test_nothing_to_review_writes_quietly_and_keeps_the_write_running(monkeypatch) -> None:
    """没有要人看的：不弹清单，直接起写的那一段（只补记来历）。读的那一段的收尾晚到，不许把正在写的那一段
    当成做完了（复核：原先键亮了、「停止」不管用了、还能再起一趟）。"""
    from bll.brain.sync_customers import ApplyResult

    page = _page(FakeBrain())
    _enter(page)
    started = _capture_start(page, monkeypatch)
    page.sync_both()
    started[0]["on_done"](_review(), None)                         # 两边都空：没有要人看的
    _app.processEvents()
    assert page.sync_dialog is None and len(started) == 2 and started[1]["writes"] is True
    started[0]["finished"]()                                       # 读的那一段这时才收尾
    assert not page.buttons()["sync"].isEnabled() and page.sync_both() == ca.SYNC_RUNNING
    assert len(started) == 2
    started[1]["on_done"](ApplyResult(message=sync_view.SYNC_NOTHING), None)
    started[1]["finished"]()
    assert pb.list_state(page).message() == sync_view.SYNC_NOTHING
    assert page.buttons()["sync"].isEnabled()


def test_a_read_that_lands_after_an_account_switch_is_dropped(monkeypatch) -> None:
    """复核：读到一半换了账号，读回来的那一份原先照样弹给下一个人。"""
    page = _page(FakeBrain())
    _enter(page)
    cancels = []
    started = _capture_start(page, monkeypatch, cancels)
    page.sync_both()
    page._account = ("fp-a", "sales01")                          # noqa: SLF001
    monkeypatch.setattr(page, "_session_now", lambda: ("fp-b", "sales02", ""))
    page._check_account()                                        # noqa: SLF001
    assert cancels == [1]                                        # 在路上的那一趟叫停
    started[0]["on_done"](_review(local=[{"id": 5, "name": "米兰之窗"}]), None)
    started[0]["finished"]()
    _app.processEvents()
    assert page.sync_dialog is None and not page._sync_waiting()  # noqa: SLF001
    assert page.buttons()["sync"].isEnabled()


def test_stopping_after_the_last_page_still_writes_nothing(monkeypatch) -> None:
    """复核：最后一页已经在路上、或者正在算清单时按「停止」，原先照样弹清单（或照缺省写一趟）。"""
    from bll.brain.errors import BrainError as _BE

    calls = {"n": 0}

    def cancel_after_snapshot() -> bool:
        calls["n"] += 1
        return calls["n"] > 1                                    # 翻页时没停、读完之后才喊停

    fake = FakeBrain()
    with pytest.raises(_BE) as ei:
        ca.sync_read_job(fake, cancel_after_snapshot, lambda text: None)
    assert ei.value.kind == "cancelled"


def test_stop_cancels_the_running_part(monkeypatch) -> None:
    page = _page(FakeBrain())
    _enter(page)
    cancels = []
    _capture_start(page, monkeypatch, cancels)
    page.sync_both()
    trigger_action(pb.list_state(page))                            # 「停止」
    assert cancels == [1]


def test_sync_failure_is_one_chinese_sentence_and_does_not_touch_the_stage(monkeypatch) -> None:
    page = _page(FakeBrain())
    _enter(page)
    started = _capture_start(page, monkeypatch)
    stages = []
    page.stage_changed.connect(lambda: stages.append(1))
    page.sync_both()
    started[0]["on_done"](None, BrainError("server", "明言大脑服务器太忙"))
    started[0]["finished"]()
    msg = pb.list_state(page).message()
    assert msg == f"{ca.SYNC_FAILED}明言大脑服务器太忙" and "Error" not in msg
    assert stages == [] and page.buttons()["sync"].isEnabled()


def test_a_review_that_lands_while_away_waits_for_the_person(monkeypatch) -> None:
    page = _page(FakeBrain())
    _enter(page)
    started = _capture_start(page, monkeypatch)
    page.sync_both()
    page.on_leave()                                               # 人切走了
    started[0]["on_done"](_review(local=[{"id": 5, "name": "米兰之窗"}]), None)
    started[0]["finished"]()
    _app.processEvents()
    assert page.sync_dialog is None                               # 人不在：不当场弹窗
    assert page.buttons()["sync"].isEnabled()                     # 再点就丢掉这一份、重读
    monkeypatch.undo()                                            # 回来时列表真取一遍
    _enter(page)
    assert pb.list_state(page).message().endswith(ca.SYNC_READY)
    assert pb.list_state(page).action_text() == ca.SYNC_REVIEW_ACTION
    trigger_action(pb.list_state(page))                            # 「看清单」
    assert page.sync_dialog is not None
    page.finish_sync_review(False)


def test_a_write_result_that_lands_while_away_is_said_next_time(monkeypatch) -> None:
    from bll.brain.sync_customers import ApplyResult

    page = _page(FakeBrain())
    _enter(page)
    started = _capture_start(page, monkeypatch)
    page.sync_both()
    started[0]["on_done"](_review(server=[{"id": 1, "name": "山东冠鲁", "contacts": []}]), None)
    started[0]["finished"]()
    _app.processEvents()
    page.finish_sync_review(True)
    page.on_leave()                                               # 写着的时候人切走了
    result = ApplyResult(local_created=1, message="电脑端新建 1 家、补改了 0 家的格子；手机端新建 0 家、补改了 0 家的格子。")
    started[1]["on_done"](result, None)
    started[1]["finished"]()
    monkeypatch.undo()
    _enter(page)
    assert pb.list_state(page).message() == result.message


def test_sync_end_to_end_writes_the_sandbox_customers_table() -> None:
    """真跑两段：线程里自己开 `db.connect()`（conftest 把缺省库指到临时目录），假 client 的三家客户
    读回来、清单窗开出来（不 exec，替人点「同步」），写进本机表，结果回到列表的状态条上。"""
    from bll.store import db as db_mod

    page = _page(FakeBrain())
    _enter(page)
    stages = []
    page.stage_changed.connect(lambda: stages.append(1))
    assert page.sync_both().startswith(ca.SYNC_READING)
    assert pb.wait_idle(page, 8000)
    _app.processEvents()
    dlg = page.sync_dialog
    assert dlg is not None and tab_titles(dlg) == ["只在手机端（3）"]
    assert page.finish_sync_review(True).startswith(ca.SYNCING)
    assert pb.wait_idle(page, 8000)
    assert pb.list_state(page).message() == (
        "电脑端新建 3 家、补改了 0 家的格子；手机端新建 0 家、补改了 0 家的格子。")
    assert stages == [1] and page.buttons()["sync"].isEnabled()
    conn = db_mod.connect()
    try:
        rows = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM customers")}
    finally:
        conn.close()
    assert set(rows) == {"山东冠鲁", "金昌达", "米兰之窗"}
    assert rows["山东冠鲁"]["contact"] == "王总" and rows["山东冠鲁"]["source"] == "brain"


def test_a_pending_review_is_dropped_when_the_account_changes(monkeypatch) -> None:
    """换了人：上一个账号读的那份清单（手机端那一半是按他的权限读的）不留给下一个账号。"""
    page = _page(FakeBrain())
    _enter(page)
    started = _capture_start(page, monkeypatch)
    page.sync_both()
    page.on_leave()
    started[0]["on_done"](_review(local=[{"id": 5, "name": "米兰之窗"}]), None)
    started[0]["finished"]()
    assert page._sync_waiting()                                  # noqa: SLF001
    page._account = ("fp-a", "sales01")                          # noqa: SLF001
    monkeypatch.setattr(page, "_session_now", lambda: ("fp-b", "sales02", ""))
    page._check_account()                                        # noqa: SLF001
    assert not page._sync_waiting() and page._sync_phase == ""   # noqa: SLF001
