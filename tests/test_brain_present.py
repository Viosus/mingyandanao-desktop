# -*- coding: utf-8 -*-
"""「客户」「会话记录」两页上的字（bll/brain/present.py）：与手机端逐字对照、缺值写未提供、
服务器自由文本过 plain()（2026-09-25 P8a）。"""

from __future__ import annotations

from datetime import datetime

import pytest

from bll.brain import present as P
from bll.brain.models import Customer, MeetingDetail, MeetingSummary, Recap


# ── 纯文字闸门 ─────────────────────────────────────────────────────────────

def test_plain_strips_markdown_boxes_and_emoji_but_keeps_words_and_digits() -> None:
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in

    raw = ("# 记录 #12\n## 纪要\n**重点** ✅ 报价 380 元/㎡\n- [ ] 回电王总\n- [x] 发料单\n"
           "##没空格的标题\n落单的 ** 星号 🆗 ┌ ⚠️ → 箭头")
    out = P.plain(raw)
    for marker in _MARKDOWN_MARKERS:
        assert marker not in out, marker
    assert _pictograph_in(out) == ""
    assert "（未完成）回电王总" in out and "（已完成）发料单" in out
    assert "重点" in out and "380 元/㎡" in out and "记录 #12" in out
    assert "没空格的标题" in out
    assert P.plain(None) == "" and P.plain("") == ""


# ── 时间 ──────────────────────────────────────────────────────────────────

def test_clock_and_duration() -> None:
    assert P.clock(0) == "00:00" and P.clock(65_432) == "01:05" and P.clock(6_000_000) == "100:00"
    assert P.clock(None) == "" and P.clock(True) == "" and P.clock(-5) == "00:00"
    assert P.duration_text("2026-09-23 10:00:00", "2026-09-23 10:12:07") == "12 分 7 秒"
    assert P.duration_text("2026-09-23 10:00:00", "2026-09-23 10:00:42") == "42 秒"
    # 没有结束时间、认不出、倒过来：一律未提供，绝不拿「现在」当结束
    assert P.duration_text("2026-09-23 10:00:00", None) == "未提供"
    assert P.duration_text("昨天", "2026-09-23 10:00:00") == "未提供"
    assert P.duration_text("2026-09-23 10:00:00", "2026-09-23 09:00:00") == "未提供"


def test_month_key_and_when_label() -> None:
    today = datetime(2026, 9, 25, 9, 0)
    assert P.month_key("2026-09-23 10:36:00", today=today) == "9月"
    assert P.month_key("2025-12-01 08:00:00", today=today) == "2025年12月"
    assert P.month_key("", today=today) == "时间未提供"
    assert P.month_key("2026-09-23 10:36:00")                 # 不给 today 走北京时间，不抛
    assert P.when_label("2026-09-23 10:36:00") == "9月23日 10:36"
    assert P.when_label(None) == "未提供"
    assert P.minute_label("2026-09-23 10:36:59") == "2026-09-23 10:36"


# ── 状态与性质 ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("status", "label", "tone"), [
    ("recording", "录音中", "accent"), ("stopped", "录音超时已停", "warn"),
    ("transcribing", "转写中", "neutral"), ("analyzed", "已复盘", "done"),
    ("failed", "失败", "error"), ("weird", "未知状态", "neutral"), ("", "未知状态", "neutral"),
])
def test_status_labels_and_tones(status, label, tone) -> None:
    assert P.status_label(status) == label
    assert P.status_tone(status) == tone


def test_local_share_state_and_note_mode() -> None:
    assert P.status_label("recording", "local") == "只存手机，未上传"
    assert P.status_tone("recording", "local") == "warn"
    assert P.status_label("transcribing", mode="note") == "整理中"
    assert P.status_label("analyzed", mode="note") == "已整理"
    assert P.status_label("stopped", mode="note") == "未整理"
    assert [label for _v, label in P.STATUS_FILTERS] == ["全部", "录音中", "转写中", "已复盘", "失败"]


def test_kind_labels_and_ai_judged_suffix() -> None:
    assert P.kind_label("business") == "生意洽谈"
    assert P.kind_label("social") == "人情往来"
    assert P.kind_label("mixed") == "生意+人情"
    assert P.kind_label(None) == "性质未判定" and P.kind_label("odd") == "性质未判定"
    detail = MeetingDetail.from_api({"conversation_kind": {"kind": "social", "inferred": True}})
    assert P.kind_text(detail.conversation_kind) == "人情往来（AI 判定）"
    assert P.kind_text({"kind": "mixed", "inferred": False}) == "生意+人情"
    assert P.kind_text("business") == "生意洽谈"
    assert P.kind_text(None) == "性质未判定"


# ── 客户 ──────────────────────────────────────────────────────────────────

def test_customer_name_fallbacks() -> None:
    assert P.customer_name_for({"customer_id": 3, "customer_name": "冠鲁"}) == "冠鲁"
    assert P.customer_name_for({"customer_id": 3}, {3: "金昌达"}) == "金昌达"
    assert P.customer_name_for({"customer_id": 3}) == "客户 #3"
    assert P.customer_name_for({"customer_id": None}) == "未关联客户"
    assert P.customer_name_for(MeetingSummary.from_api({"customer_id": True})) == "未关联客户"


def test_last_contact_and_card_lines() -> None:
    assert P.last_contact_label("2026-09-23 10:36:00") == "最近联系 2026-09-23"
    assert P.last_contact_label(None) == "从未联系"
    c = Customer.from_api({"name": "冠鲁", "short_name": "冠鲁", "company_type": "门窗厂",
                           "contacts": [{"id": 1, "name": "王总", "phone": "138", "is_primary": True},
                                        {"id": 2, "name": "李工"}]})
    assert P.customer_card_lines(c) == ["冠鲁 · 门窗厂", "主联系人 王总 138"]
    c2 = Customer.from_api({"name": "甲", "contacts": [{"name": "a"}, {"name": "b"}]})
    assert P.customer_card_lines(c2) == ["联系人 2 人"]
    assert P.customer_card_lines(Customer.from_api({"name": "乙"})) == ["暂无联系人"]


# ── 列表 ──────────────────────────────────────────────────────────────────

def _m(**kw) -> MeetingSummary:
    return MeetingSummary.from_api(kw)


def test_meta_line_tags_and_titles() -> None:
    phone = _m(id=5, segment_kind="phone", contact_name="王总", mode="imported")
    assert P.meta_line(phone) == "电话录音 · 和 王总 谈"
    assert P.meta_line(phone, orphan_of=3) == "电话录音（挂在记录 #3 之下） · 和 王总 谈"
    assert P.meta_line(_m(id=6)) == ""
    m = _m(id=7, visit_purpose="报价跟进", conversation_kind="social", mode="imported")
    assert P.tags(m) == ["报价跟进", "人情往来", "导入录音"]
    assert P.tags(phone) == []                                 # 电话录音不重复标「导入录音」
    assert P.tags(_m(mode="note")) == ["笔记"]
    titled = _m(title="厨房玻璃尺寸", started_at="2026-09-23 10:36:00", tags=["报价"])
    assert P.display_title(titled, "冠鲁") == "厨房玻璃尺寸"
    assert P.title_sub(titled, "冠鲁") == "冠鲁 · 2026-09-23 10:36"
    assert P.display_title(_m(), "冠鲁") == "冠鲁"
    assert P.title_sub(_m(started_at="2026-09-23 10:36:00"), "冠鲁") == "2026-09-23 10:36"
    assert P.topic_tags(titled) == ["报价"]
    assert P.open_label(_m(status="analyzed")) == "查看解析" and P.open_label(_m()) == "查看"


def test_group_children_nests_and_marks_orphans() -> None:
    items = [_m(id=10), _m(id=11, parent_meeting_id=10), _m(id=12, parent_meeting_id=99), _m(id=13)]
    rows = [(m.id, depth, orphan) for m, depth, orphan in P.group_children(items)]
    assert rows == [(10, 0, None), (11, 1, None), (12, 0, 99), (13, 0, None)]


def test_matches_filters_by_status_and_keyword() -> None:
    m = _m(id=1, status="analyzed", customer_id=3, contact_name="王总", visit_purpose="报价跟进",
           title="厨房", tags=["钢化"])
    assert P.matches(m, "", "")
    assert P.matches(m, "王总") and P.matches(m, "钢化") and P.matches(m, "金昌达", "", {3: "金昌达"})
    assert not P.matches(m, "", "failed")
    assert not P.matches(m, "不存在")


def test_timeline_label_and_status() -> None:
    m = _m(started_at="2026-09-23 10:36:10", visit_purpose="初次拜访", conversation_kind="business",
           contact_name="王总", status="analyzed")
    assert P.timeline_label(m) == "2026-09-23 10:36 · 初次拜访 · 生意洽谈 · 和 王总 谈"
    assert P.timeline_status(m) == ""
    assert P.timeline_status(_m(status="stopped")) == "录音超时已停"   # 手机端这里会漏出英文 stopped


# ── 回看 ──────────────────────────────────────────────────────────────────

def test_recap_constants_are_the_mobile_wording() -> None:
    assert [P.RECAP_TITLES[k] for k in P.RECAP_ORDER] == \
        ["上次他关心的", "我承诺的", "上次没谈定的", "关系线索", "未完成待办"]
    assert P.OPEN_QUESTIONS_NOTE == "上次记到的未确认疑点，可能已谈定"
    assert P.NOT_VERBATIM_NOTE == "AI 整理，未对上原话"
    assert P.PHONE_TAG == "电话"
    assert P.recap_header(Recap.from_api({"meetings_scanned": 3})).startswith("按最近 3 场")
    assert P.recap_header(None).startswith("按最近几场")


def test_recap_meta_shows_clock_only_when_verbatim() -> None:
    base = {"started_at": "2026-09-23 10:00:00", "start_ms": 192_000}
    assert P.recap_item_meta({**base, "kind": "interest", "is_verbatim": True,
                              "segment_kind": "phone"}) == "在意 · 2026-09-23 · 电话 · 03:12"
    assert P.recap_item_meta({**base, "kind": "concern", "is_verbatim": False}) == "疑虑 · 2026-09-23"
    assert P.recap_item_meta({**base, "kind": "promise", "is_verbatim": True}) == "2026-09-23 · 03:12"
    recap = Recap.from_api({"cues": [{"text": "孩子考上了", "kind": "cue", "is_verbatim": True}]})
    assert P.recap_item_meta(recap.cues[0]) == ""              # 没日期没时间：一个字不编


# ── 详情 ──────────────────────────────────────────────────────────────────

def test_debrief_sections_are_seven_in_order_and_missing_is_honest() -> None:
    d = {"confirmed": {"ok": True, "missing": [], "content": "**客户要** 8+12A+8"},
         "script_review": {"ok": False, "missing": ["转写太短"], "content": ""}}
    secs = P.debrief_sections(d)
    assert [s.title for s in secs] == ["已确认需求", "未确认疑点", "遗漏沟通点", "话术点评",
                                       "风险把控", "改进建议", "补充学习"]
    assert secs[0].ok and secs[0].content == "客户要 8+12A+8" and secs[0].missing_text == ""
    # 整节缺失 = 缺料；字照手机端 meeting_detail.dart（R1#10）
    assert not secs[1].ok and secs[1].missing_text == "这一节资料不全，内容仅供参考。"
    assert secs[3].missing_text == "资料不全：转写太短"
    assert len(P.debrief_sections(None)) == 7


def test_highlights_signals_and_decisions() -> None:
    hs = P.highlight_rows([
        {"kind": "concern", "text": "怕 **自爆**", "start_ms": 61_000, "is_verbatim": True},
        {"kind": "question", "text": "交期没定", "start_ms": 90_000, "is_verbatim": False},
        {"kind": "interest", "text": "  "},
    ])
    assert [(h.tag, h.text, h.clock, h.note) for h in hs] == [
        ("疑虑", "怕 自爆", "01:01", ""),
        ("未决", "交期没定", "", "AI 整理，未对上原话，请回听核实"),
    ]
    sig = P.signal_rows([{"label": "谈了交期", "evidence": "月底前", "start_ms": 5000}])
    assert (sig[0].tag, sig[0].text, sig[0].clock) == ("谈了交期", "月底前", "00:05")
    dec = P.decision_rows({"decisions": [{"text": "下周送样", "source": "promise", "start_ms": None},
                                         {"text": "回电", "source": "todo", "start_ms": 1000}]})
    assert [(d.tag, d.text, d.clock) for d in dec] == [("承诺", "下周送样", ""), ("待办", "回电", "00:01")]
    assert P.minutes_topics({"topics": [{"title": "## 交期", "detail": "月底"}]}) == [("交期", "月底")]


def test_facts_groups_fill_missing_with_unknown() -> None:
    groups = P.facts_groups({"project_name": "歇甲庄", "deposit_yuan": 19000,
                             "quoted": [{"unit_price_yuan_per_m2": 380}, {}]},
                            customer_name="冠鲁")
    assert [g for g, _rows in groups] == ["客户信息", "商务条款"]
    info = dict(groups[0][1])
    terms = dict(groups[1][1])
    assert info["客户名称"] == "冠鲁" and info["项目"] == "歇甲庄"
    assert info["联系人"] == "未提供" and info["预算"] == "未提供"
    assert terms["定金"] == "19000 元" and terms["报价"] == "380 元/㎡（共 2 条）"
    assert terms["交货时间"] == "未提供"
    empty = dict(P.facts_groups(None)[1][1])
    assert set(empty.values()) == {"未提供"}
    rows = P.facts_item_rows({"items": [{"spec_text_raw": "8+12A+8", "width_mm": 1200,
                                         "height_mm": None, "qty": 4}]})
    assert rows == [("明细 1 · 8+12A+8", "1200 × 未提供 mm · 4 片")]


def test_transcript_lines_roles_and_call_breaks() -> None:
    segs = [{"start_ms": 0, "text": "你好", "speaker": "0"},
            {"start_ms": 70_000, "text": "**价格**呢", "speaker": "1"},
            {"start_ms": None, "text": "（无时间）", "speaker": "1"}]
    roles = {"labels": {"0": "sales", "1": "customer"}, "inferred": True}
    breaks = [{"kind": "phone", "start_ms": 60_000, "end_ms": 190_000, "contact_name": "李工",
               "child_meeting_id": 44}]
    lines = P.transcript_lines(segs, roles, breaks)
    assert [(ln.kind, ln.clock, ln.speaker) for ln in lines] == [
        ("segment", "00:00", "销售（AI 推断）"), ("break", "01:00", ""),
        ("segment", "01:10", "客户（AI 推断）"), ("segment", "", "客户（AI 推断）")]
    assert lines[1].text == "第 01:00 起有一通电话（约 3 分钟），现场录音中断，对方是 李工"
    assert lines[1].child_meeting_id == 44
    assert lines[2].text == "价格呢"
    plainer = P.transcript_lines([{"start_ms": 0, "text": "嗯", "speaker": "2"}])
    assert plainer[0].speaker == "说话人3"
    assert P.transcript_lines([{"start_ms": 0, "text": "嗯"}])[0].speaker == ""
    assert P.call_break_label({"start_ms": 0}) == "第 00:00 起有一通来电或语音通话（时长未知），现场录音中断"
    assert P.chapter_range({"start_ms": 190_000, "end_ms": 465_000}) == "03:10–07:45"
    assert P.chapter_range({"start_ms": None}) == ""


def test_share_state_wording_is_true_on_a_desktop() -> None:
    assert P.share_state_label("local") == "只在录音的手机上，还没上传"
    assert "这台手机" not in P.share_state_label("local")
    assert P.share_state_label("private") == "已上传，只有你看得见"
    assert P.share_state_label("shared") == "已共享给运营"
    assert P.share_action_label("private") == "共享给运营"
    assert P.share_action_label("shared") == "撤回共享"
    assert P.share_action_label("local") == ""


def test_attachment_and_card_helpers() -> None:
    assert P.extract_status_label({"extract_status": "done", "text_chars": 120}) == "已提取 120 字"
    assert P.extract_status_label({"extract_status": "failed", "extract_warning": "扫描件"}) \
        == "提取失败：扫描件"
    assert P.extract_status_label({"extract_status": "pending"}) == "提取中"
    assert P.size_text(2048) == "2 KB" and P.size_text(None) == "未提供"
    assert P.card_kind_label("missing_info") == "缺漏" and P.card_kind_label("x") == "提醒"
    card = {"body": "月底前", "rule_id": "manual", "payload": {"due_text": "9月30号前",
                                                              "owner_text": "我"}}
    assert P.todo_details(card) == ["原话：「月底前」", "手动加的", "时间要求：9月30号前", "谁来办：我"]
    assert P.download_progress_text(3_000_000) == "正在下载录音（3 MB）"
    assert P.download_progress_text(1_200_000, 4_000_000, "资料") == "正在下载资料（1.2 MB / 4 MB）"


def test_every_fixed_string_is_plain_text() -> None:
    """present 里摆着的每一句固定文案都过界面纯文字护栏。"""
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in

    texts = [v for k, v in vars(P).items() if k.isupper() and isinstance(v, str)]
    for d in (P.STATUS_LABELS, P.NOTE_STATUS_LABELS, P.KIND_LABELS, P.RECAP_TITLES, P.RECAP_EMPTY,
              P.SHARE_STATE_LABELS, P.CARD_KIND_LABELS, P.ATTACHMENT_KIND_LABELS):
        texts += list(d.values())
    texts += [t for _k, t in P.DEBRIEF_SECTIONS] + [t for _k, t in P.STATUS_FILTERS]
    for t in texts:
        assert _pictograph_in(t) == "", t
        assert not any(m in t for m in _MARKDOWN_MARKERS), t


# ── 2026-09-25 复核后的修复 ─────────────────────────────────────────────────

def test_recording_length_only_for_a_finished_realtime_recording() -> None:
    """R1#1：起止一减只有现场实时录音、已结束的场才约等于录音时长，其余一律未提供。"""
    span = {"started_at": "2026-09-23 10:36:12", "ended_at": "2026-09-23 10:44:28"}
    for status in ("analyzed", "transcribing", "failed"):
        assert P.recording_length_text({**span, "mode": "realtime", "status": status}) == "约 8 分 16 秒"
    for mode in ("imported", "local", "note", None, "odd"):          # 导入 / 只存手机 / 笔记 / 认不出
        assert P.recording_length_text({**span, "mode": mode, "status": "analyzed"}) == "未提供", mode
    for status in ("recording", "stopped", "odd", None):             # 还在录 / 超时被停 / 认不出
        assert P.recording_length_text({**span, "mode": "realtime", "status": status}) == "未提供"
    assert P.recording_length_text({"mode": "realtime", "status": "analyzed",
                                    "started_at": span["started_at"]}) == "未提供"
    assert P.recording_length_text(MeetingSummary.from_api({**span, "mode": "realtime",
                                                            "status": "analyzed"})) == "约 8 分 16 秒"
    # 原来的 duration_text 不动（别处还在用）
    assert P.duration_text(span["started_at"], span["ended_at"]) == "8 分 16 秒"


@pytest.mark.parametrize(("value", "text"), [
    (123456.5, "123456.5"), (603384.45, "603384.45"), (1234567.5, "1234567.5"),
    (1234.567, "1234.567"), (12345.67, "12345.67"), (19000.0, "19000"), (19000, "19000"),
    (0.1 + 0.2, "0.3"), (1e20, "100000000000000000000"), (-0.0, "0"),
])
def test_numbers_keep_every_digit_and_never_go_scientific(value, text) -> None:
    """R1#5：原先 `:g` 只留 6 位有效数字——603384.45 印成 603384、1234567.5 印成 1.23457e+06。"""
    assert P.number_text(value) == text
    assert "e" not in P.number_text(value).lower()


def test_money_and_sizes_in_facts_keep_their_digits() -> None:
    groups = P.facts_groups({"deposit_yuan": 603384.45,
                             "quoted": [{"unit_price_yuan_per_m2": 1234.567}]})
    terms = dict(groups[1][1])
    assert terms["定金"] == "603384.45 元" and terms["报价"] == "1234.567 元/㎡"
    rows = P.facts_item_rows({"items": [{"spec_text_raw": "8+12A+8", "width_mm": 1234567.5,
                                         "height_mm": 12345.67, "qty": 3}]})
    assert rows[0][1] == "1234567.5 × 12345.67 mm · 3 片"
    # NaN / 无穷大原先在 int(n) 那一步直接抛 ValueError / OverflowError，整页起不来
    bad = dict(P.facts_groups({"deposit_yuan": float("nan"),
                               "quoted": [{"unit_price_yuan_per_m2": float("inf")}]})[1][1])
    assert bad["定金"] == "未提供" and bad["报价"] == "谈到了报价，单价未说清"


def test_recap_that_scanned_nothing_says_one_true_sentence() -> None:
    """R1#9：扫了 0 场不许说「待办都完成了」「没记到承诺」；管理员多半句。"""
    assert P.recap_scanned(Recap.from_api({"meetings_scanned": 0})) == 0
    assert P.recap_scanned(Recap.from_api({})) is None and P.recap_scanned(True) is None
    assert P.recap_none_scanned_text() == "你录的记录里还没有这家已复盘的。"
    admin = P.recap_none_scanned_text(is_admin=True)
    assert admin.startswith("你录的记录里还没有这家已复盘的。") and "服务器只给你看你自己录的" in admin
    assert "0 场" not in P.recap_header(0)


def test_mobile_wording_for_attachments_and_debrief() -> None:
    """R1#10：照 attachment_tile.dart / meeting_detail.dart。"""
    label = P.extract_status_label
    assert label({"extract_status": "pending"}) == "提取中"
    assert label({"extract_status": "running"}) == "提取中"
    assert label({"extract_status": "done", "text_chars": 0}) == "已提取"
    assert label({"extract_status": "done", "text_chars": True}) == "已提取"
    assert label({"extract_status": "done", "text_chars": 12}) == "已提取 12 字"
    assert label({"extract_status": "odd"}) == "状态未知" and label({}) == "状态未知"
    # 大小按 1000 进位（formatBytes），MB 一位小数去尾零
    assert [P.size_text(n) for n in (512, 999, 1000, 1499, 1500, 20480, 999_499, 1_000_000,
                                     3_400_000, 12_000_000)] == \
        ["512 B", "999 B", "1 KB", "1 KB", "2 KB", "20 KB", "999 KB", "1 MB", "3.4 MB", "12 MB"]
    assert P.size_text(-1) == "未提供" and P.size_text(float("nan")) == "未提供"
    sec = P.debrief_sections({"missed": {"ok": False, "missing": ["**转写** 太短", "没谈价"]}})[2]
    assert sec.missing_text == "资料不全：转写 太短；没谈价"


def test_unknown_codes_are_never_shown_raw() -> None:
    """R3#7：认不出的码说人话，不把服务器的英文码摆上界面。"""
    assert P.status_label("odd") == "未知状态"
    assert P.status_label("odd", mode="note") == "未知状态"
    assert P.timeline_status(_m(status="odd")) == "未知状态"
    assert P.recap_kind_label("odd") == "其他" and P.recap_kind_label(None) == ""
    assert P.attachment_kind_label("odd") == "文件" and P.attachment_kind_label(None) == "文件"
    assert P.speaker_label("spk_A") == "说话人（未编号）"
    assert P.speaker_label("1") == "说话人2"
    hs = P.highlight_rows([{"kind": "odd", "text": "原话", "is_verbatim": True}])
    assert hs[0].tag == "其他"
    ds = P.decision_rows({"decisions": [{"text": "送样", "source": "odd"}, {"text": "回电"}]})
    assert [d.tag for d in ds] == ["其他", ""]
    for text in (P.status_label("odd"), P.recap_kind_label("odd"), P.attachment_kind_label("odd"),
                 P.speaker_label("spk_A"), hs[0].tag, ds[0].tag, P.extract_status_label({"extract_status": "odd"})):
        assert "odd" not in text and "spk" not in text


DIRTY = "✅ **山东冠鲁** <b>重点</b>"


def test_customer_text_is_plained_before_it_reaches_a_label() -> None:
    """R3#5：客户名、简称、类型、联系人都是人填的，拼进界面文字之前先过 plain()。"""
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in

    c = Customer.from_api({"name": DIRTY, "short_name": DIRTY, "company_type": "**门窗厂**",
                           "contacts": [{"name": "✅ 王总", "phone": "`138`", "is_primary": True}]})
    m = _m(customer_id=3, customer_name=DIRTY, contact_name="**王总**", visit_purpose="✅ 报价跟进",
           started_at="2026-09-23 10:36:10", title="**厨房** ✅", tags=["✅ 钢化", "**交期**"],
           conversation_kind="business", status="odd")
    outs = (P.customer_card_lines(c) + [P.customer_name_for(m), P.customer_name_for({"customer_id": 3},
                                                                                  {3: DIRTY}),
            P.timeline_label(m), P.timeline_status(m), P.last_contact_label("✅ 2026-09-23"),
            P.display_title(m, DIRTY), P.title_sub(m, DIRTY), P.meta_line(m)]
            + P.tags(m) + P.topic_tags(m))
    for text in outs:
        assert _pictograph_in(text) == "", text
        assert not any(mk in text for mk in _MARKDOWN_MARKERS), text
    assert P.customer_name_for(m) == "山东冠鲁 <b>重点</b>"      # 尖括号交给 QLabel 的纯文本格式
    assert P.customer_card_lines(c)[1] == "主联系人 王总 138"
    assert P.timeline_label(m) == "2026-09-23 10:36 · 报价跟进 · 生意洽谈 · 和 王总 谈"
    assert P.matches(m, "厨房") and P.matches(m, "山东冠鲁")


# ── 2026-09-25 第二轮复核（C6 / C7） ─────────────────────────────────────────

def test_download_progress_and_the_attachment_row_say_the_same_size() -> None:
    """复核 C6：资料那一行按 1000 进位写「3.4 MB」，点「打开」后进度按 1024 写「0.0 / 3.2 MB」，
    同一份文件在同一页上是两个数。两处共用 size_text，总大小那一截与那一行逐字相同。"""
    for total in (3_400_000, 12_000_000, 512_000, 999, 3_000_000):
        row = P.size_text(total)
        text = P.download_progress_text(0, total, "资料")
        assert text.endswith(f" / {row}）"), (total, text, row)
    assert P.download_progress_text(1_700_000, 3_400_000, "资料") == "正在下载资料（1.7 MB / 3.4 MB）"
    assert P.download_progress_text(250_000) == "正在下载录音（250 KB）"


def test_copied_minutes_lose_the_quote_mark_but_keep_blank_lines_between_sections() -> None:
    """复核 C7：服务器 `meeting_share.summary_text` 拼出的纪要，第三行固定是「> 本纪要由系统…」，
    「复制纪要」号称纯文字却把「> 」原样带进了微信；标题剥掉时连前面那个空行一起吃掉，
    「## 纪要」「## 高亮时刻」和上一节正文贴在一起、分不出段。"""
    raw = ("# 记录 #8\n\n> 本纪要由系统按录音自动整理，未经双方确认。\n\n"
           "日期：2026-09-20 10:00:00 · 客户：冠鲁 · 销售：张三\n主题：报价跟进\n\n"
           "## 纪要\n- 价格：370 元\n定下的事（原话，可回听）：\n- [01:23] 下周送样\n\n"
           "## 高亮时刻\n- 关注：[00:45] 怕自爆\n\n## 会后待办\n- [ ] 回电\n- [x] 发报价\n\n"
           "## 复盘\n### 已确认需求\n内容A\n### 下一步\n内容B\n")
    out = P.plain(raw)
    assert out == ("记录 #8\n\n本纪要由系统按录音自动整理，未经双方确认。\n\n"
                   "日期：2026-09-20 10:00:00 · 客户：冠鲁 · 销售：张三\n主题：报价跟进\n\n"
                   "纪要\n· 价格：370 元\n定下的事（原话，可回听）：\n· [01:23] 下周送样\n\n"
                   "高亮时刻\n· 关注：[00:45] 怕自爆\n\n会后待办\n· （未完成）回电\n· （已完成）发报价\n\n"
                   "复盘\n已确认需求\n内容A\n下一步\n内容B")
    assert not any(line.lstrip().startswith(">") for line in out.splitlines())
    # 叠几层的引用、只有一个 > 的空引用行都剥；「>500㎡」里的 > 是大于号，是正文，不许动
    assert P.plain("> > 双层引用\n>\n> 下一行") == "双层引用\n\n下一行"
    assert P.plain(">500㎡ 的按 370 元") == ">500㎡ 的按 370 元"


def test_a_greater_than_sign_before_a_number_is_not_taken_for_a_quote_mark() -> None:
    """C7 修完之后核验者复现（2026-09-25）：行首「> 」一律当引用记号剥，销售在笔记里写的
    「> 500㎡ 以上的单要走审批」（大于 500）被剥成「500㎡ 以上的单要走审批」，「> 3 片起送」
    剥成「3 片起送」——意思整个变了。服务器纪要里 `> ` 只出现在第三行那句免责声明
    （`meeting_share.summary_text`，后面跟的是字），笔记原文却是原样摆进纪要的。
    `> ` 后面紧跟一个数（可带正负号、货币符号、小数点、全角数字）就说不准是记号还是大于号，
    照 sanitize「只剥确定是格式的记号」的口径（D3）不剥：留一个 `>` 顶多难看，剥了就是改数的意思。"""
    for text in ("> 500㎡ 以上的单要走审批", "> 3 片起送", "> 1.5 米以上加收", "> ¥500 的单",
                 "> -5℃ 以下不发货", "> .5 毫米算超差", "> ５００㎡"):
        assert P.plain(text) == text, text
    # 中间隔了几个空格也认得（连续空格收成一个是 sanitize 本来的行为，不是这里剥的）
    assert P.plain(">   1.5 米以上加收") == "> 1.5 米以上加收"
    # 叠了几层时，只留贴着数字的那一层
    assert P.plain("> > 500㎡ 走审批") == "> 500㎡ 走审批"
    # 后面跟的是字、是列表、是空行的，照旧是引用记号，照剥
    assert P.plain("> 本纪要由系统按录音自动整理") == "本纪要由系统按录音自动整理"
    assert P.plain("> - 5 片先发") == "· 5 片先发"
    assert P.plain("> 第 3 批") == "第 3 批"
    # 数字后面跟「、」，或者跟「.」「)」再跟空白的，是有序列表的序号，不是大于号
    assert P.plain("> 1. 先发样\n> 2、再报价\n> 3) 回电") == "1. 先发样\n2、再报价\n3) 回电"
    # 纪要里摆着的笔记原文：免责声明那行剥掉，笔记里那句「> 500㎡」一字不动
    raw = ("# 记录 #9\n\n> 本纪要由系统按录音自动整理，未经双方确认。\n\n"
           "## 笔记原文\n\n> 500㎡ 以上的单要走审批\n单价 370 元")
    assert P.plain(raw) == ("记录 #9\n\n本纪要由系统按录音自动整理，未经双方确认。\n\n"
                            "笔记原文\n\n> 500㎡ 以上的单要走审批\n单价 370 元")


def test_a_bare_quote_line_is_stripped_under_crlf_too() -> None:
    """C7 的同一个病换成 CRLF（核验者列的缺口）：只有一个 `>` 的空引用行后面是 `\\r` 不是行尾，
    原先认不出、`>` 原样留在界面上。换行保持原样，只剥记号。"""
    out = P.plain("> 甲\r\n>\r\n> 乙")
    assert ">" not in out, repr(out)
    assert out.replace("\r\n", "\n") == "甲\n\n乙"
