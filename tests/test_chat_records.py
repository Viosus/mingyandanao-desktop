"""客户沟通记录的存取（bll/store/chat_records.py）。

2026-10-04 卡顿与瘦身第五波：导入聊天记录那一整条（微信 txt / CSV 解析、按文件幂等导入）删了——界面上
2026-09-08 起就没有入口，只剩这里的四条用例在调，用例一起删了。
2026-10-05 第五波收尾：读的那两样 `list_messages` / `count_messages`（原先给 `customer_overview.chat_part` 读）
随 `build_overview` 的 `include_chat` 形参一起删了。留下的是明言AI 还在用的那几样：记沟通要点
（`add_message`，时间先过 `normalize_stamp`）与「归到某一单」（`order_ops.bind_chat_messages` 直接改这张表）。
用例按 AI 那两条路的写法走，写进去的东西直接查表看。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import chat_records, db  # noqa: E402


def test_add_message_writes_one_row_and_the_ai_can_bind_it_to_an_order():
    """明言AI「记沟通要点」那条路：时间先过 `normalize_stamp`，再 `add_message` 写一行（source 照传）；
    「归到某一单」那条路（`order_ops.bind_chat_messages`）改的正是这一行的 order_id。"""
    from bll.store.order_ops import bind_chat_messages, create_order

    conn = db.connect(":memory:")
    oid, no = create_order(conn, customer="山东冠鲁玻璃", order_no="JX260901001")
    stamp = chat_records.normalize_stamp("2026/9/1 10:23")
    first = chat_records.add_message(conn, customer="  冠鲁 ", sender=" 张三 ", content="料单发你了",
                                     sent_at=stamp, source="ai")
    second = chat_records.add_message(conn, customer="冠鲁", sender="李四", content="收到，下午回你",
                                      sent_at="2026-09-02 09:06:00", order_id=oid)
    assert first > 0 and second > first

    rows = {r["id"]: dict(r) for r in conn.execute(
        "SELECT id, customer_id, order_id, customer, sender, message_type, content, attachment_path,"
        " sent_at, source, source_ref FROM chat_messages")}
    assert rows[first] == {"id": first, "customer_id": None, "order_id": None, "customer": "冠鲁",
                           "sender": "张三", "message_type": "text", "content": "料单发你了",
                           "attachment_path": "", "sent_at": "2026-09-01 10:23:00", "source": "ai",
                           "source_ref": ""}
    assert rows[second]["order_id"] == oid and rows[second]["source"] == "manual"   # 缺省 source

    said = bind_chat_messages(conn, oid, [first])
    assert f"归到订单号「{no}」" in said
    got = conn.execute("SELECT order_id FROM chat_messages WHERE id = ?", (first,)).fetchone()[0]
    assert got == oid
    assert "取消" in bind_chat_messages(conn, None, [first])
    assert conn.execute("SELECT order_id FROM chat_messages WHERE id = ?", (first,)).fetchone()[0] is None
    conn.close()


def test_add_message_needs_a_customer():
    conn = db.connect(":memory:")
    with pytest.raises(ValueError):
        chat_records.add_message(conn, customer="  ", sender="s", content="c",
                                 sent_at="2026-09-01 10:00:00")
    conn.close()


def test_normalize_stamp_takes_both_shapes_and_rejects_bad_dates():
    """明言AI 记要点时校验时间用的（`bll/ai/tools._add_chat_note`）。"""
    assert chat_records.normalize_stamp("2026/9/1 10:23") == "2026-09-01 10:23:00"
    assert chat_records.normalize_stamp("2026-09-01 10:23:45") == "2026-09-01 10:23:45"
    assert chat_records.normalize_stamp("2026-13-40 10:00") is None
    assert chat_records.normalize_stamp("昨天") is None


def test_the_import_pipeline_is_gone():
    """导入聊天记录 2026-10-04 删了：别让它半截长回来（要重新接，从 git 历史里取整条）。"""
    for name in ("import_chat_file", "parse_chat_text", "parse_chat_csv", "MESSAGE_TYPE_ZH",
                 "classify_content", "ChatImportResult"):
        assert not hasattr(chat_records, name), name
