"""客户沟通记录的存取（bll/store/chat_records.py）。

2026-10-04 卡顿与瘦身第五波：导入聊天记录那一整条（微信 txt / CSV 解析、按文件幂等导入）删了——界面上
2026-09-08 起就没有入口，只剩这里的四条用例在调，用例一起删了。留下的是还在用的那几样：
明言AI 记沟通要点（`add_message` + `normalize_stamp`），以及 `customer_overview.chat_part` 读的
`list_messages`（倒序）/ `count_messages`（按客户名单 / 按单号）——D2 之后生产路径不再走 chat_part
（资源页都传 include_chat=False），那边删了这两个就跟着删。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import chat_records, db  # noqa: E402


def test_add_message_lists_newest_first_and_counts_by_name_and_order():
    conn = db.connect(":memory:")
    from bll.store.order_ops import create_order

    oid, _no = create_order(conn, customer="山东冠鲁玻璃", contract_no="N1")
    chat_records.add_message(conn, customer="冠鲁", sender="张三", content="料单发你了",
                             sent_at="2026-09-01 10:23:45")
    chat_records.add_message(conn, customer="冠鲁", sender="李四", content="收到，下午回你",
                             sent_at="2026-09-02 09:06:00", order_id=oid)
    chat_records.add_message(conn, customer="乙客户", sender="王五", content="无关",
                             sent_at="2026-09-03 08:00:00")

    rows = chat_records.list_messages(conn, ["冠鲁"], limit=50)
    assert [r["content"] for r in rows] == ["收到，下午回你", "料单发你了"]      # 倒序
    assert rows[0]["sender"] == "李四" and rows[0]["source"] == "manual"
    assert chat_records.count_messages(conn, ["冠鲁"]) == 2
    assert chat_records.count_messages(conn, [], order_id=oid) == 1
    assert len(chat_records.list_messages(conn, [], limit=50)) == 3             # 名单为空 = 全部客户
    assert len(chat_records.list_messages(conn, [], limit=1)) == 1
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
