"""客户沟通记录的存取（2026-09-04 建；接单页「沟通记录」页签那一路）。

定位
----
客户公司此前没有一个地方管客户的聊天记录、图纸、料单（用户原话）。ERPF 自己**不采集微信**——微信侧
归兄弟项目（明言大脑 / 小程序，见 docs/工厂考察答案_修改需求映射.md ⑤-B1）。

现在谁在用（2026-10-04 卡顿与瘦身第五波核过，2026-10-05 收尾再核一遍）：
- 明言AI 的「记沟通要点」（`bll/ai/tools._add_chat_note` → `add_message`，时间先过 `normalize_stamp`）；
- 明言AI 的「归到哪一单」（`bll/store/order_ops.bind_chat_messages`，直接改表）；
- （原先还有若依 CRM 跟进记录的只读镜像 `bll/erp_link/follow_ups.py`，自己写表，`source='crm_follow_up'`；
  2026-10-14 随若依弃用删了，已经镜像进来的老行照常显示。）

**读沟通记录的 `list_messages` / `count_messages`（连同 `_where`）2026-10-05 删了**（第五波收尾）：它们原先给
`customer_overview.chat_part`（资源页概况里那一段沟通记录）读，`chat_part` 第五波 B 路删了之后只剩用例在调
（AI 工具一处都不调）；资源页那三处 `include_chat=False` 去掉、`build_overview` 的 `include_chat` 形参删掉的
同一笔跟着删。

**导入聊天记录那一整条 2026-10-04 删了**：「导入聊天记录」与沟通记录页签 2026-09-08 起就不在任何布局里
（D2 当天连页面上那个页签一起删了），`import_chat_file` / `parse_chat_text` / `parse_chat_csv` 与它们独用的
小件（txt 两种行形态、CSV 表头别名、utf-8 / gb18030 两试、幂等键）从此只剩用例在调；`MESSAGE_TYPE_ZH`
一处都没人用。要重新接「导入聊天记录」，从 git 历史里取（最后一版在 2026-10-04 之前）。

口径
----
- 表 `chat_messages`（bll/store/db.py）：一条消息一行。`customer` 存客户名文本
  （与 orders.customer 同口径，按名字关联）；`customer_id` 对得上客户档案才填。
- 导入用的消息类型标记词表（`workbench.chat_import.type_markers` 与读它的 `type_markers` / `_DEFAULT_MARKERS`）
  第五波合并那一笔连同模板里那一格一起删了（`tests/test_config_templates_all_read.py` 的墓碑钉着）。
"""

from __future__ import annotations

import re
import sqlite3

_STAMP_RE = re.compile(
    r"^(?P<date>\d{4}[-/.]\d{1,2}[-/.]\d{1,2})[ T](?P<time>\d{1,2}:\d{2}(?::\d{2})?)$")


# ---------------------------------------------------------------- 时间

def _norm_time(date: str, time: str) -> str | None:
    """`2026/9/1` + `10:23` → `2026-09-01 10:23:00`。日期时间不合法返回 None。"""
    try:
        y, m, d = (int(x) for x in re.split(r"[-/.]", date))
        parts = [int(x) for x in time.split(":")]
        hh, mm = parts[0], parts[1]
        ss = parts[2] if len(parts) > 2 else 0
    except (ValueError, IndexError):
        return None
    if not (1 <= m <= 12 and 1 <= d <= 31 and 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        return None
    return f"{y:04d}-{m:02d}-{d:02d} {hh:02d}:{mm:02d}:{ss:02d}"


def normalize_stamp(text: str) -> str | None:
    """「2026/9/1 10:23」→「2026-09-01 10:23:00」；认不出返回 None（AI 记沟通要点时校验用）。"""
    m = _STAMP_RE.match(str(text or "").strip())
    return _norm_time(m.group("date"), m.group("time")) if m else None


# ---------------------------------------------------------------- 存取

def add_message(conn: sqlite3.Connection, *, customer: str, sender: str, content: str,
                sent_at: str, message_type: str = "text", attachment_path: str = "",
                customer_id: int | None = None, order_id: int | None = None,
                source: str = "manual") -> int:
    """手工记一条（非导入通道；无 source_ref，不参与去重）。

    **聊天附件本期没有上云（2026-09-12 拍板，写在这里免得以为已经做了）**：
    `attachment_path` 是一条本机路径，不是 `files` 表里的一行，因此走不到
    `blobs.upload_file`——后果是这些截图/语音只在这台机器上有，换台机器打不开、AI 也读不到。
    要做的话得给 `chat_messages` 加列（存 file_id 或 oss_key），而共库上 `erpf_app`
    **没有 ALTER 权限**，必须先请管理员执行 DDL，所以不在这一轮里。
    """
    customer = (customer or "").strip()
    if not customer:
        raise ValueError("客户名不能为空")
    cur = conn.execute(
        "INSERT INTO chat_messages(customer_id, order_id, customer, sender, message_type,"
        " content, attachment_path, sent_at, source, source_ref) VALUES(?,?,?,?,?,?,?,?,?,'')",
        (customer_id, order_id, customer, (sender or "").strip(), message_type or "text",
         content or "", attachment_path or "", sent_at or "", source))
    conn.commit()
    return int(cur.lastrowid)

