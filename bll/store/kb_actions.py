"""「常用功能」：`kb_entries` 里 kind='action' 的那几条（2026-09-24 收成一份）。

这是全仓「插件」的可维护形态：不做真正的脚本插件（与「规则 > AI、人在环」冲突且维护成本高），
退化成「记下来的常用操作」——一条记录绑一个页面与参数，点了就跳过去；没绑页面的那条，
它的正文当一句话交给 AI。**写入口只有一处**：记录库（知识库）页给条目绑页面
（doc 21 §六-12：这一对关系断了不会报错，只是读的地方从此永远是空的）。

在此之前同一条 SQL 抄在两处（`ui/widgets/index_panel._fill_actions`、
`ui/widgets/chat_side_panel._fill_actions`）。2026-09-24 改版索引栏退休，读的地方变成
Ctrl+K 快速跳转、对话功能栏、对话输入框上方的快捷 chip——三处读同一份，所以收到这里。

纯 bll、零 Qt。`action_json` 解析不了的条目当作「没绑页面」，不抛。
"""

from __future__ import annotations

import json


def list_actions(conn, *, limit: int = 10) -> list[dict]:
    """最近改过的常用功能：[{title, body, page, params}]，`page` 为空 = 没绑页面（交给 AI）。

    表不存在、列不对这类读不出来的情况照实抛给调用方（「列不出」不等于「没有」）。
    """
    rows = conn.execute(
        "SELECT title, body, action_json FROM kb_entries"
        " WHERE kind = 'action' ORDER BY updated_at DESC LIMIT ?", (int(limit),)).fetchall()
    out = []
    for r in rows:
        try:
            action = json.loads(r["action_json"] or "{}")
        except (TypeError, ValueError):
            action = {}
        if not isinstance(action, dict):
            action = {}
        params = action.get("params") or {}
        out.append({
            "title": str(r["title"] or ""),
            "body": str(r["body"] or ""),
            "page": str(action.get("page") or ""),
            "params": dict(params) if isinstance(params, dict) else {},
        })
    return out
