"""客户沟通记录的解析与导入（bll/store/chat_records.py）。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import chat_records, db  # noqa: E402

_WECHAT_TXT = """\
这一行在任何头行之前，认不出
2026-09-01 10:23:45 张三
今天的料单发你了
第二行也是这条的正文
2026-09-01 10:24 李四：收到，下午回你
2026/9/2 9:05:00 张三
[图片]
2026-09-02 09:06 张三：[语音]
2026-13-40 10:00 坏日期
"""


def test_parse_wechat_txt_two_shapes_and_markers():
    res = chat_records.parse_chat_text(_WECHAT_TXT)
    assert res.fmt == "txt"
    assert res.unparsed == 2                     # 头行前的一行 + 坏日期那行
    assert [m.sent_at for m in res.messages] == [
        "2026-09-01 10:23:45", "2026-09-01 10:24:00", "2026-09-02 09:05:00", "2026-09-02 09:06:00"]
    assert res.messages[0].sender == "张三"
    assert res.messages[0].content == "今天的料单发你了\n第二行也是这条的正文"
    assert res.messages[1].sender == "李四" and res.messages[1].content == "收到，下午回你"
    assert res.messages[2].message_type == "image"
    assert res.messages[3].message_type == "voice"
    assert res.messages[0].message_type == "text"


def test_parse_csv_chinese_header():
    text = "时间,发送人,内容,附件\n2026-09-01 10:00,张三,料单,D:/x/a.jpg\n坏时间,李四,内容,\n"
    res = chat_records.parse_chat_csv(text)
    assert res.fmt == "csv" and res.unparsed == 1
    assert len(res.messages) == 1
    m = res.messages[0]
    assert m.sent_at == "2026-09-01 10:00:00" and m.sender == "张三"
    assert m.attachment_path == "D:/x/a.jpg"

    with pytest.raises(ValueError, match="时间"):
        chat_records.parse_chat_csv("发送人,内容\n张三,x\n")


def test_import_is_idempotent_and_reports_unparsed(tmp_path):
    conn = db.connect(":memory:")
    from bll.sources.store import upsert_customer

    cid = upsert_customer(conn, "山东冠鲁玻璃", aliases=["冠鲁"])
    f = tmp_path / "微信聊天.txt"
    f.write_text(_WECHAT_TXT, encoding="utf-8")

    res = chat_records.import_chat_file(conn, f, customer="冠鲁")
    assert res.ok and res.added == 4 and res.skipped == 0 and res.unparsed == 2
    assert "4 条" in res.message and "2 行认不出" in res.message
    rows = chat_records.list_messages(conn, ["冠鲁"], limit=50)
    assert len(rows) == 4
    assert rows[0]["sent_at"] == "2026-09-02 09:06:00"       # 倒序
    assert all(r["customer_id"] == cid for r in rows)        # 别名对到了档案

    again = chat_records.import_chat_file(conn, f, customer="冠鲁")
    assert again.ok and again.added == 0 and again.skipped == 4
    assert "之前已经导入过" in again.message and "0 条" not in again.message
    assert chat_records.count_messages(conn, ["冠鲁"]) == 4

    # 补带单号再导：不重复插，旧记录补挂到单号
    from bll.store.order_ops import create_order

    oid, _no = create_order(conn, customer="山东冠鲁玻璃", contract_no="N1")
    third = chat_records.import_chat_file(conn, f, customer="冠鲁", order_id=oid)
    assert third.added == 0 and "4 条已有记录补挂到了当前合同号" in third.message
    assert chat_records.count_messages(conn, ["冠鲁"], order_id=oid) == 4

    # 同一份文件归给另一个客户是另一回事（群聊里两家都在）
    other = chat_records.import_chat_file(conn, f, customer="乙客户")
    assert other.added == 4 and chat_records.count_messages(conn, ["乙客户"]) == 4
    conn.close()


def test_import_requires_customer_and_handles_gbk(tmp_path):
    conn = db.connect(":memory:")
    f = tmp_path / "gbk.txt"
    f.write_bytes("2026-09-01 10:00 张三：你好\n".encode("gb18030"))

    res = chat_records.import_chat_file(conn, f, customer="")
    assert not res.ok and "先选一个客户" in res.message

    res = chat_records.import_chat_file(conn, f, customer="某客户")
    assert res.ok and res.added == 1
    assert chat_records.list_messages(conn, ["某客户"])[0]["content"] == "你好"

    empty = tmp_path / "空.txt"
    empty.write_text("没有任何头行\n", encoding="utf-8")
    res = chat_records.import_chat_file(conn, empty, customer="某客户")
    assert not res.ok and "没读出任何一条" in res.message
    conn.close()
